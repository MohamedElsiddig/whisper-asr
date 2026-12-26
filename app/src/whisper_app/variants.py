"""A/B compare (P3.7, change 26): re-transcribe a finished job's stored audio with another model, kept as a
*variant* next to the main transcript; never overwriting and never deleting the original.

A compare run is a hidden child job (jobs.parent_id) that goes through the normal queue, so it gets the same
worker routing, gate, chunking, detect/language, filters, watchdog and restart recovery. It uses the parent's
language (fixed), prompt, channels and worker, so only the model differs. When it finishes, its segments (with
filter flags) move into `variants` and the child row and its audio link are removed.

"Use" swaps: the variant becomes the main transcript and the previous main transcript is stored as a variant
(the very first main transcript is flagged `is_original` and can't be overwritten by a later compare). The
current filter rules are then re-applied to the new main transcript.
"""
import json
import logging
import os
import re
import shutil
from collections import Counter
from difflib import SequenceMatcher

from .workers import is_cloud
from .db import Database
from .fillers import normalise
from .ids import now_iso, ulid
from .jobs import TASK_TRANSCRIBE, TASK_TRANSLATE
from .models import (DEFAULT_MODEL, DISPLAY, LANGUAGES, ModelInvalid, check_model, english_only_message, english_only_unknown_message,
                     TURBO_AR, TURBO_AR_TIMING_NOTE, arabic_only_message, for_task, supports, turbo_ar_translate_message, worker_id_for)

log = logging.getLogger(__name__)
MAX_CHANGES = 500
MAX_NAMES = 20
RARE_MIN_LEN = 4


SPEAKER_KEYS = ("speaker_key", "speaker_name", "speaker_manual")    # P4: belong to the lines, not to a saved variant


class VariantError(Exception):
    def __init__(self, status: int, message: str, code: str | None = None):
        super().__init__(message)
        self.status = status
        self.code = code            # english_only | model_not_installed where a client needs the reason


# ---------------------------------------------------------------- word diff
_TOKEN = re.compile(r"\S+")


def _tokens(segs: list[dict]) -> tuple[list[str], list[str], list[float]]:
    """(original tokens, normalised tokens, segment start of each token); punctuation-only tokens dropped."""
    orig, norm, at = [], [], []
    for s in segs:
        for t in _TOKEN.findall(s.get("text") or ""):
            n = normalise(t)
            if n:
                orig.append(t.strip(".,!?،؛:;\"'()[]«»…"))
                norm.append(n)
                at.append(s["start"])
    return orig, norm, at


def _namey(tok: str, norm: str, counts: Counter) -> bool:
    """A capitalised token (Latin) or a rare one (seen once across both transcripts, >= 4 letters): likely a
    name or a term, where a difference matters most."""
    return (tok[:1].isalpha() and tok[:1].isupper()) or (counts[norm] == 1 and len(norm) >= RARE_MIN_LEN)


def word_diff(main: list[dict], variant: list[dict]) -> dict:
    a, an, at = _tokens(main)
    b, bn, bt = _tokens(variant)
    sm = SequenceMatcher(None, an, bn, autojunk=False)
    matched = sum(blk.size for blk in sm.get_matching_blocks())
    total = max(len(an), len(bn))
    counts = Counter(an + bn)
    names, changes = [], []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        ma, vb = " ".join(a[i1:i2]), " ".join(b[j1:j2])
        t = at[i1] if i1 < len(at) else (bt[j1] if j1 < len(bt) else None)
        if len(changes) < MAX_CHANGES:
            changes.append({"t": t, "main": ma, "variant": vb})
        if any(_namey(x, y, counts) for x, y in zip(a[i1:i2], an[i1:i2])) or \
                any(_namey(x, y, counts) for x, y in zip(b[j1:j2], bn[j1:j2])):
            names.append({"t": t, "main": ma, "variant": vb})
    return {"words_main": len(an), "words_variant": len(bn),
            "diff_pct": round(100.0 * (1 - matched / total), 1) if total else 0.0,
            "changed_words": total - matched, "names_changed": len(names), "names": names[:MAX_NAMES],
            "changes": changes}


# ---------------------------------------------------------------- storage and flow
class VariantService:
    def __init__(self, db: Database, store, runner, broker, uploads_dir: str, data_dir: str, refilter, settings_fn,
                 on_delete=None, cleanup=None):
        self.db, self.store, self.runner, self.broker = db, store, runner, broker
        self.uploads, self.data_dir = uploads_dir, data_dir
        self.refilter = refilter          # async job_id -> dict (Services.refilter)
        self.settings_fn = settings_fn
        self.on_delete = on_delete        # job_id -> None, before a compare run's job row goes (search index rows)
        self.cleanup = cleanup            # CleanupService: a swap invalidates the stored cleaned copy (#46g)
        self.after_swap = None            # job_id -> None, right after a transcript swap (P4: realign the speakers)
        db.execute("""CREATE TABLE IF NOT EXISTS variants (
            job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE, model TEXT NOT NULL,
            segments TEXT NOT NULL, language TEXT, audio_sec REAL, processing_sec REAL, speed_x REAL,
            transcribed_by TEXT, worker_label TEXT, source TEXT NOT NULL, is_original INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL, PRIMARY KEY (job_id, model))""")

    # --- helpers ---
    def main_model(self, r) -> str:
        return r["model"] or r["model_req"] or DEFAULT_MODEL

    def _row(self, job_id: str):
        r = self.store.row(job_id)
        if r is None or r["parent_id"]:
            raise VariantError(404, "job not found")
        return r

    def _variant(self, job_id: str, model: str):
        return self.db.one("SELECT * FROM variants WHERE job_id=? AND model=?", (job_id, model))

    def runs(self, job_id: str) -> list:
        # only A/B compare runs: a dictation translation's hidden Large-v3 backup is a child too (source 'translate')
        return self.db.all("SELECT * FROM jobs WHERE parent_id=? AND source='compare' ORDER BY created_at", (job_id,))

    def _remove_run(self, run) -> None:
        self.runner.forget(run["id"])
        self._remove_audio(run["audio_path"])
        if self.on_delete is not None:
            self.on_delete(run["id"])
        self.store.delete(run["id"])

    def _remove_audio(self, path: str | None) -> None:
        root = os.path.realpath(self.data_dir) + os.sep
        if path and os.path.realpath(path).startswith(root):
            try:
                os.remove(path)
            except FileNotFoundError:
                pass

    # --- compare ---
    async def compare(self, job_id: str, model, pool=None) -> dict:
        r = self._row(job_id)
        try:
            model = check_model(model, allow_ar=True, allow_cohere=True)  # #68 / #93: dialect Turbo and Cohere may be variants
        except ModelInvalid as e:
            raise VariantError(422, str(e)) from e
        if r["status"] != "done":
            raise VariantError(409, "only finished jobs can be compared")
        if not r["audio_available"] or not r["audio_path"] or not os.path.exists(r["audio_path"]):
            raise VariantError(409, "audio is no longer available (deleted by retention)")
        if model == self.main_model(r):
            raise VariantError(409, f"the main transcript already uses {model}")
        if model == TURBO_AR and (r["task"] or TASK_TRANSCRIBE) == TASK_TRANSLATE:
            raise VariantError(409, turbo_ar_translate_message(), "task_unsupported")
        if for_task(model, r["task"] or TASK_TRANSCRIBE)[1]:
            # Owner 29 Oct: Turbo can't translate; a Large-v3 stand-in would only duplicate the main transcript.
            raise VariantError(409, f"{DISPLAY[model]} can't translate; this transcript is an English translation")
        langs = LANGUAGES.get(model)
        parent_lang = r["language_detected"] or (r["language_req"] if r["language_req"] != "auto" else None)
        if langs and parent_lang not in (langs or ()):
            # P11: an English-only model needs a recording known to be English — unknown counts as not (review W3: it
            # could otherwise run on Whisper and be stored as the Parakeet variant)
            if model == TURBO_AR:             # #68: Arabic only; unknown counts as not Arabic
                raise VariantError(409, arabic_only_message(), "language_unsupported")
            raise VariantError(409, english_only_message() if parent_lang else english_only_unknown_message(),
                               "english_only")
        # P6 (decision 7A): a compare of a cloud job runs on the local default, so it is a local-vs-cloud A/B and the
        # audio is not sent out a second time
        worker_req = r["worker_id"] or r["worker_req"]
        if pool is not None and is_cloud(pool.store.row(worker_req)):
            worker_req = None
        if pool is not None:
            wrow = pool.target(worker_req)
            if wrow is not None:
                await pool.probe(wrow)                 # discovers whether this worker manages models
                wrow = pool.store.row(wrow["id"]) or wrow
                if not supports(wrow, model):
                    raise VariantError(409, f"{DISPLAY[model]} isn't available on {wrow['name']}", "model_not_installed")
                if await pool.model_installed(wrow, worker_id_for(wrow, model)) is False:
                    raise VariantError(409, f"{DISPLAY[model]} isn't downloaded on {wrow['name']}; download it in "
                                            "System → Models", "model_not_installed")
        old = self._variant(job_id, model)
        if old is not None and old["is_original"]:
            raise VariantError(409, f"the original {model} transcript is kept as a variant; use it instead")
        for run in self.runs(job_id):
            if run["model_req"] == model:
                if run["status"] in ("queued", "running"):
                    raise VariantError(409, f"a {model} compare is already {run['status']}")
                self._remove_run(run)                       # a failed/cancelled earlier attempt
        run_id = ulid()
        ext = os.path.splitext(r["audio_path"])[1]
        dest = os.path.join(self.uploads, run_id + ext)
        try:
            os.link(r["audio_path"], dest)
        except OSError:
            shutil.copyfile(r["audio_path"], dest)
        # the parent's language, fixed: only the model differs between the two transcripts
        lang = r["language_detected"] or r["language_req"]
        self.store.create(job_id=run_id, filename=r["filename"], source="compare", size_bytes=r["size_bytes"],
                          audio_sec=r["audio_sec"], language_req=lang,
                          prompt=r["prompt"], audio_path=dest, audio_mime=r["audio_mime"],
                          recorded_at=r["recorded_at"], worker_req=worker_req,
                          channels=r["channels"] or 1, model_req=model, parent_id=job_id,
                          vocabulary=bool(r["vocabulary"]), task=r["task"] or TASK_TRANSCRIBE)
        log.info("compare %s with %s queued as %s", job_id, model, run_id)
        self.runner.notify()
        self.publish(job_id)
        return {**self._run_public(self.store.row(run_id)), "job_id": job_id}

    def on_complete(self, run_id: str) -> None:
        """Runner hook: a finished compare run becomes a variant of its parent."""
        run = self.store.row(run_id)
        if run is None or not run["parent_id"] or run["source"] != "compare":
            return
        parent = self.store.row(run["parent_id"])
        if parent is None:
            self._remove_run(run)
            return
        segs = self.store.segments(run_id, include_filtered=True)
        self.db.execute(
            "INSERT INTO variants(job_id, model, segments, language, audio_sec, processing_sec, speed_x, transcribed_by,"
            " worker_label, source, is_original, created_at) VALUES(?,?,?,?,?,?,?,?,?,?,0,?)"
            " ON CONFLICT(job_id, model) DO UPDATE SET segments=excluded.segments, language=excluded.language,"
            " audio_sec=excluded.audio_sec, processing_sec=excluded.processing_sec, speed_x=excluded.speed_x,"
            " transcribed_by=excluded.transcribed_by, worker_label=excluded.worker_label, source=excluded.source,"
            " created_at=excluded.created_at",
            (parent["id"], run["model_req"], json.dumps(segs, ensure_ascii=False), run["language_detected"],
             run["audio_sec"], run["processing_sec"], run["speed_x"], run["transcribed_by"], run["worker_label"],
             "compare", now_iso()))
        self._remove_run(run)
        log.info("compare %s: %s variant stored (%d segments)", parent["id"], run["model_req"], len(segs))
        self.publish(parent["id"])

    def publish(self, job_id: str) -> None:
        self.broker.publish("variants", {"job_id": job_id})

    # --- read ---
    def _kept(self, segs: list[dict]) -> list[dict]:
        return [{k: s.get(k) for k in ("idx", "start", "end", "text", "speaker")} for s in segs if not s.get("filtered")]

    @staticmethod
    def _run_public(x) -> dict:
        """A compare run in the UI's Variant shape (status queued | running | failed | cancelled)."""
        return {"model": x["model_req"], "status": x["status"], "progress": round(x["progress"] or 0, 4),
                "eta_sec": x["eta_sec"], "processing_sec": x["processing_sec"], "speed_x": x["speed_x"],
                "error": x["error"], "run_id": x["id"]}

    def list(self, job_id: str) -> dict:
        """{variants: [Variant]} (finished ones first, then runs in progress or failed), plus `main`."""
        r = self._row(job_id)
        main_segs = self.store.segments(job_id)
        rows = self.db.all("SELECT * FROM variants WHERE job_id=? ORDER BY created_at", (job_id,))
        out = []
        for v in rows:
            segs = self._kept(json.loads(v["segments"]))
            out.append({"model": v["model"], "status": "done", "progress": 1.0, "eta_sec": None,
                        "processing_sec": v["processing_sec"], "speed_x": v["speed_x"], "error": None,
                        "segments": segs, "source": v["source"], "is_original": bool(v["is_original"]),
                        "created_at": v["created_at"], "language": v["language"], "audio_sec": v["audio_sec"],
                        "transcribed_by": v["transcribed_by"], "worker_label": v["worker_label"],
                        "segment_count": len(segs), "diff": word_diff(main_segs, segs)})
        running = [self._run_public(x) for x in self.runs(job_id)]
        return {"job_id": job_id, "variants": out + running,
                "main": {"model": self.main_model(r), "transcribed_by": r["transcribed_by"], "speed_x": r["speed_x"],
                         "processing_sec": r["processing_sec"], "audio_sec": r["audio_sec"],
                         "language": r["language_detected"], "segment_count": r["segment_count"],
                         "is_original": not any(v["is_original"] for v in rows)},
                "runs": running}

    # --- use ---
    async def use(self, job_id: str, model) -> dict:
        r = self._row(job_id)
        try:
            model = check_model(model, allow_ar=True, allow_cohere=True)  # #68 / #93: dialect Turbo and Cohere may be variants
        except ModelInvalid as e:
            raise VariantError(422, str(e)) from e
        if r["status"] != "done":
            raise VariantError(409, "only finished jobs can switch transcripts")
        v = self._variant(job_id, model)
        if v is None:
            if any(x["model_req"] == model for x in self.runs(job_id)):
                raise VariantError(409, f"the {model} variant isn't finished")
            raise VariantError(404, f"no {model} variant for this job")
        main_model = self.main_model(r)
        main_is_original = not self.db.one("SELECT 1 FROM variants WHERE job_id=? AND is_original=1", (job_id,))
        current = self.store.segments(job_id, include_filtered=True)
        new = json.loads(v["segments"])
        stmts = [("DELETE FROM variants WHERE job_id=? AND model=?", (job_id, model)),
                 ("INSERT INTO variants(job_id, model, segments, language, audio_sec, processing_sec, speed_x,"
                  " transcribed_by, worker_label, source, is_original, created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)"
                  " ON CONFLICT(job_id, model) DO UPDATE SET segments=excluded.segments, language=excluded.language,"
                  " processing_sec=excluded.processing_sec, speed_x=excluded.speed_x, source=excluded.source,"
                  " transcribed_by=excluded.transcribed_by, is_original=MAX(is_original, excluded.is_original)",
                  (job_id, main_model, json.dumps([{k: v for k, v in s.items() if k not in SPEAKER_KEYS} for s in current],
                                                  ensure_ascii=False), r["language_detected"], r["audio_sec"],
                   r["processing_sec"], r["speed_x"], r["transcribed_by"], r["worker_label"], "previous",
                   int(main_is_original), now_iso())),
                 ("DELETE FROM segments WHERE job_id=?", (job_id,)),
                 # edits and vocab links are keyed by the old lines' idx: on the new lines they would be wrong (the
                 # cleaned copy goes stale for the same reason, below)
                 ("DELETE FROM segment_edits WHERE job_id=?", (job_id,)),
                 ("DELETE FROM vocab_candidates WHERE job_id=?", (job_id,))]
        stmts += [(self.store._INSERT_SEG, self.store._seg_row(job_id, i, s)) for i, s in enumerate(new)]
        # #68: the timing note follows the main transcript (only the dialect Turbo's lines are estimated)
        note = TURBO_AR_TIMING_NOTE if model == TURBO_AR else (
            None if r["model_note"] == TURBO_AR_TIMING_NOTE else r["model_note"])
        stmts.append(("UPDATE jobs SET model=?, transcribed_by=?, speed_x=?, processing_sec=?,"
                      " language_detected=COALESCE(?, language_detected), model_note=? WHERE id=?",
                      (model, v["transcribed_by"], v["speed_x"], v["processing_sec"], v["language"], note, job_id)))
        stmts.append((self.store._COUNTS, (job_id,)))
        self.db.transaction(stmts)
        if self.after_swap is not None:             # P4: the new lines get their speakers from the stored turns
            self.after_swap(job_id)
        log.info("job %s: %s is now the main transcript (%s kept as a variant)", job_id, model, main_model)
        refilter = await self.refilter(job_id)          # current filter rules on the new main transcript
        # #46g: the cleaned copy was written from the previous transcript, so its lines no longer line up.
        # Mark it stale (reason `transcript`) instead of silently showing a misaligned pair; the copy stays.
        if self.cleanup is not None:
            self.cleanup.mark_stale(job_id, "transcript")
        self.publish(job_id)
        return {**self.store.public(job_id), "previous_model": main_model, "refilter": refilter["after"]}

    def delete(self, job_id: str, model) -> None:
        """Remove a variant (or cancel its run). The original transcript is never deleted (409)."""
        self._row(job_id)
        try:
            model = check_model(model, allow_ar=True, allow_cohere=True)  # #68 / #93: dialect Turbo and Cohere may be variants
        except ModelInvalid as e:
            raise VariantError(422, str(e)) from e
        runs = [x for x in self.runs(job_id) if x["model_req"] == model]
        v = self._variant(job_id, model)
        if v is None and not runs:
            raise VariantError(404, f"no {model} variant for this job")
        if v is not None and v["is_original"]:
            raise VariantError(409, "the original transcript is never deleted (use it, or keep it as a variant)")
        for run in runs:
            if run["status"] == "running":
                self.runner.cancel(run["id"])
            self._remove_run(run)
        if v is not None:
            self.db.execute("DELETE FROM variants WHERE job_id=? AND model=?", (job_id, model))
        self.publish(job_id)
