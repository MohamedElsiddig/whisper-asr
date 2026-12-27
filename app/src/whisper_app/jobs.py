"""Job persistence and the public Job/JobDetail shapes (docs/API-CONTRACT.md)."""
import base64
import json
import os
import statistics
from datetime import datetime, timezone

from .db import JOB_COUNTS_SQL, SPEAKER_NAME_SQL, Database
from .ids import now_iso, ulid
from .models import TURBO_AR_TIMING_NOTE
from .rules import words_json

TERMINAL = ("done", "failed", "cancelled")
# P8: what the worker is asked to do with each chunk. 'transcribe' = write down what is said (every job before
# P8); 'translate' = Whisper's translate task, i.e. speech in any language -> English text.
TASKS = ("transcribe", "translate")
TASK_TRANSCRIBE, TASK_TRANSLATE = TASKS
SPEED_WINDOW = 20
# P10 MW2: a Home Assistant utterance kept in History (a 2-3 s voice command) is a finished job like any other,
# but it never counts towards Throughput (median speed, the speed series): it would swamp the meeting numbers.
SOURCE_HOMEASSISTANT = "homeassistant"
_THROUGHPUT = f"status='done' AND speed_x IS NOT NULL AND parent_id IS NULL AND source != '{SOURCE_HOMEASSISTANT}'"
MAX_MARKS = 500
MAX_MARK_NOTE = 500
_UNSET = object()      # "the caller did not pre-fetch the clean-up" (None = there is none)
# P3.8 S4: a link fetch cannot survive an app restart (its yt-dlp child died with the app and there is no audio
# to resume from), so boot recovery fails it with this copy; the owner adds the link again.
FETCH_INTERRUPTED = "The download was interrupted by a restart. Add the link again."


class MarksInvalid(ValueError):
    """Bad `marks` input (422)."""


def parse_marks(raw) -> list[dict]:
    """Validate owner marks (P3.5): a JSON string or a list of {t: seconds >= 0, note: string}; sorted by t."""
    if isinstance(raw, (str, bytes)):
        try:
            raw = json.loads(raw)
        except ValueError as e:
            raise MarksInvalid("marks must be JSON: [{\"t\": seconds, \"note\": text}]") from e
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise MarksInvalid("marks must be a list of {t, note}")
    if len(raw) > MAX_MARKS:
        raise MarksInvalid(f"at most {MAX_MARKS} marks")
    out = []
    for m in raw:
        if not isinstance(m, dict):
            raise MarksInvalid("each mark must be an object {t, note}")
        t, note = m.get("t"), m.get("note", "")
        if isinstance(t, bool) or not isinstance(t, (int, float)) or not 0 <= t < 7 * 24 * 3600:
            raise MarksInvalid("mark t must be seconds >= 0")
        if note is None:
            note = ""
        if not isinstance(note, str):
            raise MarksInvalid("mark note must be a string")
        note = " ".join(note.split())                    # one line: exports and the documents message are line-based
        if len(note) > MAX_MARK_NOTE:
            raise MarksInvalid(f"a mark note is at most {MAX_MARK_NOTE} characters")
        out.append({"t": round(float(t), 3), "note": note})
    return sorted(out, key=lambda m: m["t"])


def note_attach_stmts(note_id: str, job_id: str) -> list[tuple]:
    """P9: the job's part row (position = max + 1), run in the job's own transaction; attaching clears both
    "recording deleted" marks. Attaches nothing when the note is gone or trashed since the caller checked."""
    at = now_iso()
    return [("INSERT INTO note_sources(note_id, job_id, position, added_at)"
             " SELECT n.id, ?, (SELECT COALESCE(MAX(position), -1) + 1 FROM note_sources WHERE note_id=n.id), ?"
             " FROM notes n WHERE n.id=? AND n.deleted_at IS NULL", (job_id, at, note_id)),
            ("UPDATE notes SET recording_deleted_at=NULL, part_deleted_at=NULL WHERE id=? AND deleted_at IS NULL",
             (note_id,))]


class JobStore:
    def __init__(self, db: Database, default_speed_x: float):
        self.db = db
        self.default_speed_x = default_speed_x
        self.titles_fn = None   # set by Services: fills DocFile.title for documents saved before titles existed
        self.cleanup = None     # set by Services: CleanupService (summary / segments), P3.8 S5
        self.speakers = None    # set by Services: SpeakerService (the JobDetail speakers_list), P4

    # --- create / mutate ---
    def create(self, *, filename: str, source: str, size_bytes: int, audio_sec: float | None, language_req: str,
               prompt: str, audio_path: str | None, audio_mime: str | None, recorded_at: str | None = None,
               job_id: str | None = None, worker_req: str | None = None, channels: int = 1,
               marks: list[dict] | None = None, model_req: str | None = None, parent_id: str | None = None,
               vocabulary: bool = True, status: str = "queued", source_url: str | None = None,
               fetch_status: str | None = None, task: str = "transcribe", created_at: str | None = None,
               language_source: str | None = None, note_id: str | None = None,
               model_explicit: bool = False, translate_after: bool = False) -> str:
        """`translate_after`: Translate with = Text model, set at creation so the completion hook can't miss it.
        `model_explicit`: the request named the model. `parent_id`: an A/B compare run (hidden from lists; its result becomes a variant of the parent).
        `vocabulary`: 0 = an external API call (/v1, /openai/v1), which keeps its own prompt (P3.8 D5).
        `status="fetching"` (P3.8 S4): a link job that has no audio yet — the queue never picks it.
        `task` (P8): 'transcribe' (everything the console/API did before) or 'translate' (-> English).
        `audio_available` follows `audio_path`, so a fetching job cannot be played or retried as a file.
        `created_at`: the queue order (oldest first); a dictation translation's Large-v3 backup inherits its take's,
        so it runs next instead of waiting behind uploads that arrived meanwhile.
        `language_source`: 'model' when Auto was turned into Arabic by the dialect Turbo (#68); else set by the runner.
        `note_id` (P9): the job's part row joins the note in this same transaction."""
        job_id = job_id or ulid()
        self.db.transaction([(
            "INSERT INTO jobs(id, filename, source, size_bytes, audio_sec, language_req, prompt, status, created_at,"
            " recorded_at, audio_path, audio_mime, worker_req, channels, marks, model_req, parent_id, vocabulary,"
            " audio_available, source_url, fetch_status, task, language_source, model_explicit, translate_after)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (job_id, filename, source, size_bytes, audio_sec, language_req, prompt, status, created_at or now_iso(),
             recorded_at, audio_path, audio_mime, worker_req, channels, json.dumps(marks or [], ensure_ascii=False),
             model_req, parent_id, int(bool(vocabulary)), int(bool(audio_path)), source_url, fetch_status,
             TASK_TRANSLATE if task == TASK_TRANSLATE else TASK_TRANSCRIBE, language_source, int(model_explicit),
             int(translate_after))
        )] + (note_attach_stmts(note_id, job_id) if note_id else []))
        return job_id

    def create_finished(self, *, job_id: str, filename: str, source: str, size_bytes: int, audio_sec: float,
                        language_req: str, language: str | None, language_source: str | None, text: str,
                        audio_path: str, audio_mime: str, model: str | None, worker_id: str | None,
                        worker_label: str | None, transcribed_by: str | None, processing_sec: float,
                        vocabulary: bool, created_at: str | None = None) -> str:
        """A job that is already finished (P10 MW2: a Home Assistant utterance kept in History): the row (status
        done, progress 1), its one segment [0, audio_sec] and the counts, in one transaction. It never enters the
        queue, so no runner hook (variants, clean-up) runs for it."""
        at = created_at or now_iso()
        speed = round(audio_sec / processing_sec, 2) if processing_sec > 0 else None
        self.db.transaction([
            ("INSERT INTO jobs(id, filename, source, size_bytes, audio_sec, language_req, language_detected,"
             " language_source, prompt, status, progress, eta_sec, created_at, started_at, finished_at,"
             " processing_sec, speed_x, audio_path, audio_mime, audio_available, chunks_total, chunks_done,"
             " model_req, model, worker_id, worker_label, transcribed_by, vocabulary, task)"
             " VALUES(?,?,?,?,?,?,?,?,'','done',1,0,?,?,?,?,?,?,?,1,1,1,?,?,?,?,?,?,?)",
             (job_id, filename, source, size_bytes, round(audio_sec, 3), language_req, language, language_source,
              at, at, now_iso(), round(processing_sec, 3), speed, audio_path, audio_mime, model, model, worker_id,
              worker_label, transcribed_by, int(bool(vocabulary)), TASK_TRANSCRIBE)),
            (self._INSERT_SEG, self._seg_row(job_id, 0, {"start": 0.0, "end": round(audio_sec, 3), "text": text})),
            (self._COUNTS, (job_id,)),
        ])
        return job_id

    def set_marks(self, job_id: str, marks: list[dict]) -> None:
        self.update(job_id, marks=json.dumps(marks, ensure_ascii=False))

    def marks(self, job_id: str) -> list[dict]:
        r = self.db.one("SELECT marks FROM jobs WHERE id=?", (job_id,))
        return json.loads(r["marks"] or "[]") if r else []

    def update(self, job_id: str, **fields) -> None:
        if not fields:
            return
        cols = ", ".join(f"{k}=?" for k in fields)
        self.db.execute(f"UPDATE jobs SET {cols} WHERE id=?", (*fields.values(), job_id))

    def reset_chunks(self, job_id: str, bounds, chunks_total: int | None = None) -> None:
        """Fresh decode/plan: drop partial results and store the chunk plan (samples; a dict of lanes for 2 channels)."""
        total = chunks_total if chunks_total is not None else len(bounds) - 1
        self.db.transaction([
            ("DELETE FROM segments WHERE job_id=?", (job_id,)),
            ("UPDATE jobs SET chunk_bounds=?, chunks_total=?, chunks_done=0, segment_count=0, processing_sec=NULL,"
             " filtered_count=0, hidden_you=0, hidden_others=0, echo_found=0, mic_note=NULL,"
             " fallback_reason=NULL, vocab_skipped=NULL, model_parts=NULL"
             " WHERE id=?", (json.dumps(bounds), total, job_id))])

    _INSERT_SEG = ("INSERT INTO segments(job_id, idx, start, \"end\", text, speaker, filtered, filter_reason, chunk_end,"
                   " words) VALUES(?,?,?,?,?,?,?,?,?,?)")
    # kept/filtered counts, hidden per channel and mic_note (decision 30), after every change to a job's segments
    _COUNTS = JOB_COUNTS_SQL + " WHERE id=?"

    def _seg_row(self, job_id: str, idx: int, s: dict) -> tuple:
        return (job_id, idx, s["start"], s["end"], s["text"], s.get("speaker"), int(bool(s.get("filtered"))),
                s.get("filter_reason"), s.get("chunk_end"), words_json(s.get("words")))

    def append_chunk(self, job_id: str, segments: list[dict], chunks_done: int, wall_sec: float,
                     language: str | None, progress: float, extra: dict | None = None) -> None:
        """Persist one finished chunk (resume point after a restart). Filtered segments are kept, flagged."""
        stmts = [(self._INSERT_SEG, self._seg_row(job_id, s["idx"], s)) for s in segments]
        stmts.append(("UPDATE jobs SET chunks_done=?,"
                      " processing_sec=ROUND(COALESCE(processing_sec, 0)+?, 3), language_detected=COALESCE(?, language_detected),"
                      " progress=? WHERE id=?",
                      (chunks_done, round(wall_sec, 3), language, progress, job_id)))
        stmts += self._extra(job_id, extra)
        stmts.append((self._COUNTS, (job_id,)))
        self.db.transaction(stmts)

    @staticmethod
    def _extra(job_id: str, extra: dict | None) -> list[tuple]:
        """Other job columns written in the same transaction as a finished chunk (P6 usage + language)."""
        if not extra:
            return []
        return [(f"UPDATE jobs SET {', '.join(f'{k}=?' for k in extra)} WHERE id=?", (*extra.values(), job_id))]

    def replace_segments(self, job_id: str, segments: list[dict], **fields) -> None:
        """Swap a finished job's transcript for `segments` (a dictation translation: the English that was pasted)
        and update `fields` in the same transaction; counts are recomputed."""
        stmts = [("DELETE FROM segments WHERE job_id=?", (job_id,))]
        stmts += [(self._INSERT_SEG, self._seg_row(job_id, i, {**s, "filtered": False, "filter_reason": None}))
                  for i, s in enumerate(segments)]
        if fields:
            stmts.append((f"UPDATE jobs SET {', '.join(f'{k}=?' for k in fields)} WHERE id=?",
                          (*fields.values(), job_id)))
        stmts.append((self._COUNTS, (job_id,)))
        self.db.transaction(stmts)

    def set_filter_flags(self, job_id: str, flags: list[tuple[int, bool, str | None]]) -> None:
        """Refilter: (idx, filtered, reason) per segment, then recount. Text and times are never changed."""
        stmts = [("UPDATE segments SET filtered=?, filter_reason=? WHERE job_id=? AND idx=?",
                  (int(f), r, job_id, idx)) for idx, f, r in flags]
        stmts.append((self._COUNTS, (job_id,)))
        if self.speakers is not None:        # talk_sec counts kept lines only (can_enrol), so it follows the flags
            stmts.append((self.speakers._RECOUNT, (job_id,)))
        self.db.transaction(stmts)

    def merge_chunk(self, job_id: str, segments: list[dict], chunks_done: int, wall_sec: float,
                    language: str | None, progress: float, extra: dict | None = None) -> None:
        """Two channels: add a chunk's segments and re-merge everything by start time (then You before Others),
        renumbering idx so starts stay monotonic for the UI."""
        order = {"you": 0, "others": 1}
        merged = sorted(self.segments(job_id, include_filtered=True, words=True) + [dict(s) for s in segments],
                        key=lambda s: (s["start"], order.get(s.get("speaker"), 2), s["end"]))
        stmts = [("DELETE FROM segments WHERE job_id=?", (job_id,))]
        stmts += [(self._INSERT_SEG, self._seg_row(job_id, i, s)) for i, s in enumerate(merged)]
        stmts.append(("UPDATE jobs SET chunks_done=?, processing_sec=ROUND(COALESCE(processing_sec, 0)+?, 3),"
                      " language_detected=COALESCE(?, language_detected), progress=? WHERE id=?",
                      (chunks_done, round(wall_sec, 3), language, progress, job_id)))
        stmts += self._extra(job_id, extra)
        stmts.append((self._COUNTS, (job_id,)))
        self.db.transaction(stmts)

    def finish(self, job_id: str) -> None:
        self.db.execute("UPDATE jobs SET status='done', progress=1, eta_sec=0, error=NULL, finished_at=?,"
                        " speed_x=CASE WHEN processing_sec>0 THEN ROUND(audio_sec/processing_sec, 2) END"
                        " WHERE id=?", (now_iso(), job_id))

    def delete(self, job_id: str) -> None:
        self.db.execute("DELETE FROM jobs WHERE id=?", (job_id,))

    def recover_running(self) -> int:
        """Restart recovery: a job that was running when the app stopped goes back to the queue."""
        # finished chunks are kept (resume point), so progress stays at their share instead of jumping to 0
        cur = self.db.execute("UPDATE jobs SET status='queued', eta_sec=NULL, started_at=NULL,"
                              " progress=CASE WHEN chunks_total>0 THEN ROUND(1.0*COALESCE(chunks_done, 0)/chunks_total, 4)"
                              " ELSE 0 END WHERE status='running'")
        self.db.execute("UPDATE jobs SET docs_status='failed', docs_error='interrupted by restart'"
                        " WHERE docs_status='running'")
        # P3.8 S4: a link fetch has no audio to resume and its child process died with the app.
        self.db.execute("UPDATE jobs SET status='failed', fetch_status='failed', finished_at=?, error=?"
                        " WHERE status='fetching'", (now_iso(), FETCH_INTERRUPTED))
        return cur.rowcount

    # --- read ---
    def row(self, job_id: str):
        return self.db.one("SELECT * FROM jobs WHERE id=?", (job_id,))

    def queued(self) -> list:
        """Queued jobs, oldest first (bounded: the dispatcher only needs the head of the queue)."""
        return self.db.all("SELECT * FROM jobs WHERE status='queued' ORDER BY created_at, id LIMIT 200")

    def next_queued(self):
        return self.db.one("SELECT * FROM jobs WHERE status='queued' ORDER BY created_at, id LIMIT 1")

    def next_idx(self, job_id: str) -> int:
        return self.db.one("SELECT COALESCE(MAX(idx) + 1, 0) AS n FROM segments WHERE job_id=?", (job_id,))["n"]

    _SEG_FROM = (" FROM segments s LEFT JOIN job_speakers js ON js.job_id=s.job_id AND js.key=s.speaker_key"
                 " LEFT JOIN people p ON p.id=js.person_id WHERE s.job_id=?")
    _SEG_SPK = f', s.speaker_key AS speaker_key, s.speaker_manual AS speaker_manual, {SPEAKER_NAME_SQL} AS speaker_name'

    def segments(self, job_id: str, include_filtered: bool = False, words: bool = False) -> list[dict]:
        """Kept segments (what the UI, exports and documents use). include_filtered=True returns every stored
        segment with `filtered` / `filter_reason` (and chunk_end, used by refilter). A diarized line (P4) also
        carries `speaker_key`, `speaker_name` and `speaker_manual`; the keys are absent until speakers ran.
        `words=True` (P4 S2, internal readers only: merge_chunk, speakers) adds `words`, [[start, end], ...] or None."""
        cols = 's.idx, s.start, s."end", s.text, s.speaker'
        if include_filtered:
            cols += ", s.filtered, s.filter_reason, s.chunk_end"
        if words:
            cols += ", s.words"
        rows = self.db.all(f"SELECT {cols}{self._SEG_SPK}{self._SEG_FROM}"
                           + ("" if include_filtered else " AND s.filtered=0") + " ORDER BY s.idx", (job_id,))
        out = []
        for r in rows:
            d = dict(r)
            if include_filtered:
                d["filtered"] = bool(d["filtered"])
            if words:
                d["words"] = json.loads(d["words"]) if d["words"] else None
            if d["speaker_key"] is None:
                del d["speaker_key"], d["speaker_name"], d["speaker_manual"]
            else:
                d["speaker_manual"] = bool(d["speaker_manual"])
            out.append(d)
        return out

    def median_speed(self) -> float | None:
        rows = self.db.all(f"SELECT speed_x FROM jobs WHERE {_THROUGHPUT} ORDER BY finished_at DESC LIMIT ?",
                           (SPEED_WINDOW,))
        return statistics.median(r["speed_x"] for r in rows) if rows else None

    def speed(self) -> float:
        return self.median_speed() or self.default_speed_x

    def _queue_info(self) -> dict[str, tuple[int, float | None]]:
        """queue_position (1-based) and eta for each queued job, from one query."""
        speed = self.speed()
        running = self.db.one("SELECT eta_sec FROM jobs WHERE status='running' LIMIT 1")
        ahead = (running["eta_sec"] or 0.0) if running else 0.0
        info = {}
        rows = self.db.all("SELECT id, audio_sec FROM jobs WHERE status='queued' ORDER BY created_at, id")
        for pos, r in enumerate(rows, 1):
            own = (r["audio_sec"] or 0) / speed
            ahead += own
            info[r["id"]] = (pos, round(ahead, 1) if r["audio_sec"] else None)
        return info

    def to_public(self, r, queue_info: dict | None = None, cleanup=_UNSET) -> dict:
        if queue_info is None and r["status"] == "queued":
            queue_info = self._queue_info()
        pos, q_eta = (queue_info or {}).get(r["id"], (None, None))
        files = [{"lang": "en", **f} for f in json.loads(r["docs_files"] or "[]")]   # older files are English
        return {
            "id": r["id"], "filename": r["filename"], "source": r["source"], "size_bytes": r["size_bytes"],
            "audio_sec": r["audio_sec"], "language_req": r["language_req"], "language": r["language_detected"],
            "language_source": r["language_source"] or ("chosen" if r["language_req"] != "auto" else None),
            "language_confidence": r["language_confidence"] if "language_confidence" in r.keys() else None,
            "prompt": r["prompt"], "recorded_at": r["recorded_at"], "status": r["status"], "progress": round(r["progress"] or 0, 4),
            # P8: 'transcribe' (the spoken language) or 'translate' (-> English). Rows from before the column
            # read the schema default; an older row object without it still reports a transcription.
            "task": r["task"] if "task" in r.keys() and r["task"] in TASKS else TASK_TRANSCRIBE,
            "eta_sec": q_eta if r["status"] == "queued" else (r["eta_sec"] if r["status"] == "running" else None),
            "queue_position": pos if r["status"] == "queued" else None,
            "error": r["error"], "created_at": r["created_at"], "started_at": r["started_at"],
            "finished_at": r["finished_at"], "processing_sec": r["processing_sec"], "speed_x": r["speed_x"],
            "segment_count": r["segment_count"], "audio_available": bool(r["audio_available"]),
            "chunks_done": r["chunks_done"] or 0, "chunks_total": r["chunks_total"], "channels": r["channels"] or 1,
            "filtered_count": r["filtered_count"] or 0, "marks": json.loads(r["marks"] or "[]"),
            # decision 30 (2-channel jobs): no real speech on the mic; hidden = filtered segments per channel
            "mic_note": r["mic_note"] if r["status"] == "done" and (r["channels"] or 1) == 2 else None,
            "hidden_count": {"you": r["hidden_you"] or 0, "others": r["hidden_others"] or 0}
            if (r["channels"] or 1) == 2 else None,
            # P4 S5 (78-9): the "N lines hidden as call echo" note; in every job payload (SSE too) so a refilter
            # or a live update never drops it. Two-channel done jobs only (one indexed count).
            "echo_count": self.db.one("SELECT COUNT(*) AS n FROM segments WHERE job_id=? AND filtered=1"
                                      " AND filter_reason='echo'", (r["id"],))["n"]
            if (r["channels"] or 1) == 2 and r["status"] == "done" else None,
            "echo_found": r["echo_found"] or 0 if (r["channels"] or 1) == 2 and r["status"] == "done" else None,
            "model": r["model"], "model_requested": r["model_req"], "transcribed_by": r["transcribed_by"],
            # why `model` differs from `model_requested` (a Turbo translation runs on Large-v3); null = it doesn't
            "model_note": r["model_note"] if "model_note" in r.keys() else None,
            # #68: true only for a job the runner split (model_note carries the timing note); an HA utterance is never split
            "timestamps_approximate": r["model_note"] == TURBO_AR_TIMING_NOTE if "model_note" in r.keys() else False,
            # P11 MR: Parakeet routing. Null on every job that never asked for Parakeet (and on rows older than this).
            "fallback_reason": r["fallback_reason"] if "fallback_reason" in r.keys() else None,
            "vocab_skipped": r["vocab_skipped"] if "vocab_skipped" in r.keys() else None,
            "model_parts": (json.loads(r["model_parts"]) if "model_parts" in r.keys() and r["model_parts"] else None),
            "parent_id": r["parent_id"],
            # P6 cloud: null / false on a job that ran locally (docs/plans/CLOUD-PLAN.md 3.8)
            "cloud_provider": r["cloud_provider"] if "cloud_provider" in r.keys() else None,
            "cloud_model": r["cloud_model"] if "cloud_model" in r.keys() else None,
            "cloud_sent_sec": r["cloud_sent_sec"] if "cloud_sent_sec" in r.keys() else None,
            "cloud_requests": r["cloud_requests"] if "cloud_requests" in r.keys() else None,
            "cost_usd_est": r["cost_usd_est"] if "cost_usd_est" in r.keys() else None,
            "timestamps_approx": bool(r["timestamps_approx"]) if "timestamps_approx" in r.keys() else False,
            "error_code": r["error_code"] if "error_code" in r.keys() else None,
            "cloud_wait_until": (r["cloud_wait_until"] if "cloud_wait_until" in r.keys() and r["status"] == "queued"
                                 else None),
            # P3.8 S1: the vocabulary terms this job's prompt actually carried ([] when none / an API call)
            "vocab_used": json.loads(r["vocab_used"] or "[]"),
            # P3.8 S2: what the quiet-speech boost did (null = not measured: loud enough, boost off, or a job
            # from before the feature). Shape: boost.record() — levels in dBFS.
            "quiet": json.loads(r["quiet"]) if r["quiet"] else None,
            # P3.8 S4: the link import (null for a file/recording/API job). `error` carries the friendly
            # message when a fetch fails; fetch_* say what the fetch phase did even after the job moved on.
            "source_url": r["source_url"],
            "fetch_status": r["fetch_status"],
            "fetch_progress": round(r["fetch_progress"], 4) if r["fetch_progress"] is not None else None,
            "fetch_bytes": r["fetch_bytes"], "fetch_total": r["fetch_total"],
            "worker_id": r["worker_id"], "worker_label": r["worker_label"], "worker_requested": r["worker_req"],
            # P4: the speakers post-step (docs/API-CONTRACT.md "Speakers"); `force` is internal, never shown
            "speakers": self._speakers_view(r),
            "documents": {"status": r["docs_status"], "error": r["docs_error"],
                          "files": self.titles_fn(r["id"], files) if files and self.titles_fn else files,
                          "provider_label": r["docs_provider_label"], "model": r["docs_model"],
                          "doc_type": r["docs_type"], "generated_at": r["docs_at"] if files else None},
            # P3.8 S5: the cleaned copy (null = never cleaned up). `mode` is the view switch (D9).
            "cleanup": self._cleanup_view(r, cleanup),
        }

    @staticmethod
    def _speakers_view(r) -> dict:
        hint = json.loads(r["speakers_hint"]) if r["speakers_hint"] else None
        if hint:
            hint = {k: v for k, v in hint.items() if k in ("num", "min", "max", "mic_multi")} or None
        return {"status": r["speakers_status"] or "none", "error": r["speakers_error"],
                "model": r["speakers_model"], "at": r["speakers_at"], "count": r["speakers_count"], "hint": hint}

    def _cleanup_view(self, r, summary=_UNSET) -> dict | None:
        if summary is _UNSET:
            summary = self.cleanup.summary(r["id"]) if self.cleanup is not None else None
        return {**summary, "mode": r["cleanup_mode"] or "original"} if summary else None

    def public(self, job_id: str) -> dict | None:
        r = self.row(job_id)
        return self.to_public(r) if r else None

    def detail(self, job_id: str, include_filtered: bool = False) -> dict | None:
        r = self.row(job_id)
        if not r:
            return None
        segs = self.segments(job_id, include_filtered)
        if include_filtered:
            segs = [{k: v for k, v in s.items() if k != "chunk_end"} for s in segs]
        d = {**self.to_public(r), "segments": segs}
        # a dictation translation: the transcript as spoken (segments hold the English that was pasted)
        if self.speakers is not None:
            d["speakers_list"] = self.speakers.listing(job_id)
        d["source_text"] = r["source_text"] if "source_text" in r.keys() else None
        cleaned = self.cleanup.segments(job_id) if self.cleanup is not None else None
        if cleaned is not None:
            # the Original | Cleaned switch reads this; it must not refetch the whole job (design 38b)
            d["segments_cleaned"] = cleaned
        return d

    def list(self, *, q: str = "", status: str | None = None, language: str | None = None, since: str | None = None,
             limit: int = 50, cursor: str | None = None,
             exclude_sources: tuple[str, ...] = (), source: str | None = None) -> tuple[list[dict], str | None]:
        where, params = [], []
        if source:                                             # P8.1: only this source (applied before paging)
            where.append("source=?")
            params.append(source)
        if exclude_sources:                                    # P8.1: MCP never lists dictation jobs
            where.append(f"source NOT IN ({','.join('?' * len(exclude_sources))})")
            params += list(exclude_sources)
        if q:
            like = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            where.append("(filename LIKE ? ESCAPE '\\' OR prompt LIKE ? ESCAPE '\\' OR EXISTS ("
                         "SELECT 1 FROM segments s WHERE s.job_id=jobs.id AND s.text LIKE ? ESCAPE '\\'))")
            params += [like, like, like]
        if status:
            where.append("status=?")
            params.append(status)
        if language:
            where.append("(language_detected=? OR language_req=?)")
            params += [language, language]
        if since:
            where.append("created_at>=?")
            params.append(since)
        if cursor:
            c_at, c_id = decode_cursor(cursor)
            where.append("(created_at<? OR (created_at=? AND id<?))")
            params += [c_at, c_at, c_id]
        where.append("parent_id IS NULL")                      # A/B compare runs are shown as variants
        sql = "SELECT * FROM jobs" + (" WHERE " + " AND ".join(where) if where else "")
        sql += " ORDER BY created_at DESC, id DESC LIMIT ?"
        rows = self.db.all(sql, (*params, limit + 1))
        qi = self._queue_info()
        cleanups = self.cleanup.summaries([r["id"] for r in rows[:limit]]) if self.cleanup is not None else {}
        items = [self.to_public(r, qi, cleanups.get(r["id"])) for r in rows[:limit]]
        nxt = encode_cursor(rows[limit - 1]["created_at"], rows[limit - 1]["id"]) if len(rows) > limit else None
        return items, nxt

    def counts(self) -> dict:
        r = self.db.one("SELECT SUM(status='queued') AS waiting, SUM(status='running') AS running FROM jobs")
        return {"waiting": r["waiting"] or 0, "running": r["running"] or 0}

    def stats(self) -> dict:
        # "today" is local to the container TZ (set from the Mac's zone by `make init`).
        midnight = datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
        start = midnight.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        t = self.db.one("SELECT COUNT(*) AS jobs, COALESCE(SUM(CASE WHEN status='done' THEN audio_sec END), 0) AS sec,"
                        " SUM(status='failed') AS failed FROM jobs WHERE created_at>=? AND parent_id IS NULL", (start,))
        window = self.db.all(f"SELECT speed_x FROM jobs WHERE {_THROUGHPUT} ORDER BY finished_at DESC LIMIT ?",
                             (SPEED_WINDOW,))
        series = self.db.all(f"SELECT finished_at, speed_x FROM jobs WHERE {_THROUGHPUT}"
                             " ORDER BY finished_at DESC LIMIT 30")
        return {
            "today": {"audio_sec": round(t["sec"] or 0, 1), "jobs": t["jobs"] or 0, "failed": t["failed"] or 0},
            "throughput": {"median_speed_x": round(statistics.median(r["speed_x"] for r in window), 1)
                           if window else None, "window_jobs": len(window)},
            "speed_series": [{"t": r["finished_at"], "speed_x": r["speed_x"]} for r in reversed(series)],
        }


def encode_cursor(created_at: str, job_id: str) -> str:
    return base64.urlsafe_b64encode(f"{created_at}|{job_id}".encode()).decode().rstrip("=")


def decode_cursor(cursor: str) -> tuple[str, str]:
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)).decode()
        created_at, job_id = raw.split("|", 1)
        return created_at, job_id
    except (ValueError, UnicodeDecodeError) as e:
        raise ValueError("invalid cursor") from e


def remove_file(path: str | None) -> None:
    if path:
        try:
            os.remove(path)
        except FileNotFoundError:
            pass
