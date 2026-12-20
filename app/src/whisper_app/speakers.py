"""P4 Speakers (stage S1, docs/plans/P4-SPEAKERS-PLAN.md section 4): who spoke which line of a finished transcript.

A post-transcription step with its own small queue: the job is `done` and usable at once; the step then finds the
speakers (an engine behind the `SpeakerEngine` interface), stores the raw turns, aligns them to the stored
segments, numbers the speakers "Speaker N" by first appearance and publishes the result. A failure never fails the
job. The real ONNX engine is plugged in after the S0 spike; tests use a fake (`tests/speaker_fakes.py`).

Segments keep `speaker` (the channel: you / others / null) and gain `speaker_key` (`s1`, `s2`, ... or `you`).
Display name, one rule everywhere (db.SPEAKER_NAME_SQL): this recording's rename, else the person's name, else
"You", else "Speaker N". Voiceprints are biometric: a vector never leaves this module's SQL (not in any API,
export, event or log line).
"""
import asyncio
import bisect
import json
import logging
import os
import threading
from dataclasses import dataclass
from typing import Protocol

import numpy as np

from .audio import SAMPLE_RATE, decode_to_pcm
from .channels import split_stereo
from .db import SPEAKER_NAME_SQL
from .ids import now_iso
from .jobs import remove_file
from .rules import words_json

log = logging.getLogger(__name__)

AUTO_SOURCES = ("upload", "record", "link")      # owner 10 Nov (4): off for api / mcp / dictation / homeassistant
MAX_NAME = 80
MAX_SPEAKERS_HINT = 20
LANES = ("mono", "you", "others")
CHANNEL_LANE = {None: "mono", "you": "you", "others": "others"}
NEAR_SEC = 1.0                # a line with no overlapping turn takes the nearest turn within this gap
SPLIT_MIN_SEC = 1.0           # a piece of a line shorter than this joins its neighbour (backchannels stay in the line)
WORD_MIN_SEC = 0.02          # a shorter word time is a Whisper repeat artefact, not a real gap
SPLIT_EPS = 1e-6              # 1.0 s must not compute as 0.9999999
SPLIT_STEP = 0.1              # split_line samples the active speaker at this step
SPLIT_SNAP_WORDS = 3          # a cut moves to punctuation within this many words
PUNCT = ".,?!\u2026\u060c\u061f\u061b"   # . , ? ! ... Arabic comma, question mark, semicolon
CLOSERS = "\"'\u201d\u2019)]}\u00bb"       # a quote or bracket after the mark: `."` `،)`
CARRY_MIN_SEC = 1.0           # a re-run maps a new cluster to an old speaker only on at least this much shared time
# shortcut: set from the real-engine run (TitaNet-S, 82 min / 4 voices: different voices' centroids 0.18-0.49, same voice
# across windows >= 0.6); no EER measured yet, re-check on enrolled voices. Both are read-only constants.
MIN_ENROL_SEC = 20.0          # least speech of one speaker that can become a voiceprint (a centroid uses up to 30 s)
VOICE_MATCH_THRESHOLD = 0.65  # cosine at or above which an enrolled person is recognised (a false match is worse than a miss)


class SpeakerError(Exception):
    """A user-facing failure with an HTTP status and a machine-readable code."""

    def __init__(self, status: int, message: str, code: str | None = None):
        super().__init__(message)
        self.status, self.code = status, code


# ---------------------------------------------------------------- the engine interface
@dataclass
class Turn:
    start: float
    end: float
    key: str                  # the engine's own cluster id; the service turns it into a job-local key


@dataclass
class Diarization:
    turns: list[Turn]
    centroids: dict[str, np.ndarray]     # per cluster id: the cluster's mean voice vector (L2-normalised)
    model: str                           # stored with every vector, so vector spaces never mix
    dim: int


@dataclass
class Embedding:
    vec: np.ndarray          # one L2-normalised voice vector for the whole clip
    model: str
    dim: int
    speech_sec: float        # speech the engine found in it (not the clip length)


class SpeakerEngine(Protocol):
    name: str

    def embed(self, pcm: np.ndarray) -> Embedding:
        """16 kHz mono float32 PCM of ONE speaker (a voice sample) -> its voice vector. Blocking (CPU)."""
        ...

    def diarize(self, pcm: np.ndarray, *, num: int | None = None, min_speakers: int | None = None,
                max_speakers: int | None = None) -> Diarization:
        """16 kHz mono float32 PCM -> turns (one speaker at a time) + a centroid per cluster. Blocking (CPU).
        `pcm` is a read-only memory map of the lane (about 4 MB per minute is paged in, not loaded): slice it
        and process windows of at most ~30 minutes, then merge; never copy the whole array."""
        ...


# ---------------------------------------------------------------- pure helpers
def clean_name(value, what: str = "name") -> str:
    """A person / speaker name: a string, one line, 1..80 characters (422 otherwise)."""
    if not isinstance(value, str):
        raise SpeakerError(422, f"{what} must be a string")
    name = " ".join(value.split())
    if not name:
        raise SpeakerError(422, f"{what} can't be empty")
    if len(name) > MAX_NAME:
        raise SpeakerError(422, f"{what} is at most {MAX_NAME} characters")
    return name


def parse_hint(raw: dict | None) -> dict:
    """Validate a run hint {num?, min?, max?, mic_multi?} (422 `bad_hint`). Unknown keys are refused."""
    raw = raw or {}
    extra = set(raw) - {"num", "min", "max", "mic_multi"}
    if extra:
        raise SpeakerError(422, f"unknown hint field: {sorted(extra)[0]}", "bad_hint")
    out: dict = {}
    for k in ("num", "min", "max"):
        v = raw.get(k)
        if v is None:
            continue
        if isinstance(v, bool) or not isinstance(v, int) or not 1 <= v <= MAX_SPEAKERS_HINT:
            raise SpeakerError(422, f"{k} must be a whole number 1..{MAX_SPEAKERS_HINT}", "bad_hint")
        out[k] = v
    if "min" in out and "max" in out and out["min"] > out["max"]:
        raise SpeakerError(422, "min can't be above max", "bad_hint")
    if "num" in out and ("min" in out or "max" in out):
        raise SpeakerError(422, "num can't be combined with min or max", "bad_hint")
    mm = raw.get("mic_multi")
    if mm is not None:
        if not isinstance(mm, bool):
            raise SpeakerError(422, "mic_multi must be true or false", "bad_hint")
        out["mic_multi"] = mm
    return out


def parse_upload_fields(fields: dict) -> dict | None:
    """The multipart form of POST /api/jobs: `speakers` (auto | off), `num_speakers`, `min_speakers`,
    `max_speakers`, `mic_multi`. None = nothing asked (the default rules decide)."""
    mode = fields.get("speakers")
    if mode is not None and mode not in ("auto", "off"):
        raise SpeakerError(422, "speakers must be auto or off")
    raw: dict = {}
    for form, k in (("num_speakers", "num"), ("min_speakers", "min"), ("max_speakers", "max")):
        if fields.get(form) not in (None, ""):
            try:
                raw[k] = int(fields[form])
            except ValueError as e:
                raise SpeakerError(422, f"{form} must be a whole number", "bad_hint") from e
    if fields.get("mic_multi") not in (None, ""):
        raw["mic_multi"] = str(fields["mic_multi"]).lower() in ("1", "true", "yes")
    hint = parse_hint(raw)
    if mode is None and not hint:
        return None
    return {"mode": mode or "auto", "hint": hint}


def align(segments: list[dict], turns: dict[str, list[tuple[float, float, str]]],
          fixed: dict[str, str]) -> dict[int, str | None]:
    """segment idx -> speaker key. A line takes the speaker with the largest time overlap among the turns of its
    own lane (mono, or the you / others channel); no overlap -> the nearest turn within NEAR_SEC, else None.
    `fixed` maps a lane that was not diarized to its one speaker (a call's `you`)."""
    index = {}
    for lane, ts in turns.items():
        ts = sorted(ts)
        index[lane] = (ts, [t[0] for t in ts], max((t[1] - t[0] for t in ts), default=0.0))
    out: dict[int, str | None] = {}
    for s in segments:
        lane = CHANNEL_LANE.get(s.get("speaker"), "mono")
        if lane not in index:
            out[s["idx"]] = fixed.get(lane)
            continue
        ts, starts, longest = index[lane]
        a, b = s["start"], s["end"]
        overlap: dict[str, float] = {}
        gap: tuple[float, str] | None = None
        for i in range(bisect.bisect_left(starts, a - longest - NEAR_SEC), len(ts)):
            ts0, te, key = ts[i]
            if ts0 > b + NEAR_SEC:
                break
            ov = min(b, te) - max(a, ts0)
            if ov > 0:
                overlap[key] = overlap.get(key, 0.0) + ov
            else:
                g = max(ts0 - b, a - te, 0.0)
                if g <= NEAR_SEC and (gap is None or g < gap[0]):
                    gap = (g, key)
        out[s["idx"]] = max(overlap, key=overlap.get) if overlap else (gap[1] if gap else None)
    return out


def split_line(seg: dict, turns: list[tuple[float, float, str]]) -> list[tuple[float, float, str, str]]:
    """Cut one line where the speaker changes: [(start, end, text, key)] pieces, or [] when it stays whole.
    The active speaker at each 0.1 s is the covering turn that started latest (the one who cut in); a run shorter
    than SPLIT_MIN_SEC joins its longer neighbour. With word times (`seg["words"]`, one per
    `text.split()` word: P4 S2) each cut is the word gap nearest the turn change and that gap is the piece boundary.
    Without them, or when the counts differ (an edit, a repeat-collapse), the text is cut at the same time fraction,
    moved to nearby punctuation, else to a space. Every piece needs >= 2 words."""
    a, b = seg["start"], seg["end"]
    own = [t for t in turns if t[1] > a and t[0] < b]
    if b - a < 2 * SPLIT_MIN_SEC - SPLIT_EPS or len({t[2] for t in own}) < 2:
        return []
    active: list[str | None] = []
    for i in range(int((b - a) / SPLIT_STEP)):
        t = a + (i + 0.5) * SPLIT_STEP
        cover = [x for x in own if x[0] <= t < x[1]]
        active.append(max(cover, key=lambda x: x[0])[2] if cover else (active[-1] if active else None))
    first = next((k for k in active if k), None)
    if first is None:
        return []
    runs: list[list] = []                       # [key, start, end]
    for i, k in enumerate(active):
        k = k or first
        if runs and runs[-1][0] == k:
            runs[-1][2] = a + (i + 1) * SPLIT_STEP
        else:
            runs.append([k, a + i * SPLIT_STEP, a + (i + 1) * SPLIT_STEP])
    runs[0][1], runs[-1][2] = a, b
    while len(runs) > 1:
        i = min(range(len(runs)), key=lambda j: runs[j][2] - runs[j][1])
        if runs[i][2] - runs[i][1] >= SPLIT_MIN_SEC - SPLIT_EPS:
            break
        nb = [j for j in (i - 1, i + 1) if 0 <= j < len(runs)]
        j = max(nb, key=lambda j: runs[j][2] - runs[j][1])
        lo, hi = sorted((i, j))
        runs[lo:hi + 1] = [[runs[j][0], runs[lo][1], runs[hi][2]]]
        for k in range(len(runs) - 1, 0, -1):       # neighbours with one speaker are one run
            if runs[k][0] == runs[k - 1][0]:
                runs[k - 1][2] = runs.pop(k)[2]
    if len(runs) < 2:
        return []
    words = seg["text"].split()
    wt = seg.get("words")
    gaps = {}
    if wt and len(wt) == len(words):
        # A zero-length word (a Whisper repeat) or a time going backwards gives a bogus gap: only gaps between
        # two sound, ordered words count.
        gaps = {i: (wt[i - 1][1] + wt[i][0]) / 2 for i in range(1, len(words))
                if all(w[1] - w[0] >= WORD_MIN_SEC for w in (wt[i - 1], wt[i])) and wt[i][0] >= wt[i - 1][1]}
    cuts = [min(gaps, key=lambda i: abs(gaps[i] - r[2])) for r in runs[:-1]] if gaps else []
    if cuts and cuts == sorted(set(cuts)):
        for r, c in zip(runs, cuts):
            r[2] = gaps[c]
        for r, prev in zip(runs[1:], runs):
            r[1] = prev[2]
        if any(r[2] - r[1] < SPLIT_MIN_SEC - SPLIT_EPS for r in runs):
            return []                                # the gap moved a boundary: a piece under 1 s is not a split
    else:
        cuts = _text_cuts(words, runs, a, b)         # no usable word gap: S1
        if cuts is None:
            return []
    bounds = [0, *cuts, len(words)]
    if any(y - x < 2 for x, y in zip(bounds, bounds[1:])):
        return []
    return [(r[1], r[2], " ".join(words[x:y]), r[0]) for r, x, y in zip(runs, bounds, bounds[1:])]


def _text_cuts(words: list[str], runs: list[list], a: float, b: float) -> list[int] | None:
    """S1: the word index each run boundary cuts before, by time fraction of the text (None = no cut possible)."""
    ends = [sum(len(w) + 1 for w in words[:i]) - 1 for i in range(1, len(words))]   # char index of the space after word i
    cuts = []
    for r in runs[:-1]:
        want = (r[2] - a) / (b - a) * len(" ".join(words))
        near = min(range(len(ends)), key=lambda i: abs(ends[i] - want), default=None)
        if near is None:
            return None
        punct = [i for i in range(max(near - SPLIT_SNAP_WORDS, 0), min(near + SPLIT_SNAP_WORDS, len(ends) - 1) + 1)
                 if words[i].rstrip(CLOSERS)[-1:] in PUNCT]
        cuts.append(1 + (min(punct, key=lambda i: abs(ends[i] - want)) if punct else near))
    return cuts


def carry_over(old: list[tuple[str, float, float, str]], new: list[tuple[str, float, float, str]]) -> dict[str, str]:
    """Re-run: map each new cluster key to an old speaker key by shared turn time, so renames survive.
    Turns are (lane, start, end, key). Greedy by largest overlap, one-to-one (shortcut: not the optimal Hungarian
    assignment, which can differ only when two speakers swap; upgrade if QA sees it)."""
    shared: dict[tuple[str, str], float] = {}
    for lane in {t[0] for t in new}:
        o = sorted(t for t in old if t[0] == lane)
        starts = [t[1] for t in o]
        longest = max((t[2] - t[1] for t in o), default=0.0)
        for _, a, b, nk in (t for t in new if t[0] == lane):
            for i in range(bisect.bisect_left(starts, a - longest), len(o)):
                _, oa, ob, ok = o[i]
                if oa >= b:
                    break
                ov = min(b, ob) - max(a, oa)
                if ov > 0:
                    shared[(nk, ok)] = shared.get((nk, ok), 0.0) + ov
    mapping: dict[str, str] = {}
    used: set[str] = set()
    for (nk, ok), sec in sorted(shared.items(), key=lambda kv: -kv[1]):
        if sec >= CARRY_MIN_SEC and nk not in mapping and ok not in used:
            mapping[nk] = ok
            used.add(ok)
    return mapping


def _load(path: str) -> np.ndarray:
    """A lane's PCM as a read-only memory map (an 80-minute file is ~300 MB; it is never held in RAM)."""
    return np.memmap(path, dtype="<f4", mode="r") if os.path.getsize(path) else np.zeros(0, dtype="<f4")


def _unit(v) -> np.ndarray:
    a = np.asarray(v, dtype=np.float32)
    n = float(np.linalg.norm(a))
    return a / n if n else a


# ---------------------------------------------------------------- the service
class SpeakerService:
    def __init__(self, db, store, search, runner, broker, settings_fn, tmp_dir: str, engine: SpeakerEngine | None = None, people=None):
        """`store` = JobStore, `search` = SearchIndex (re-indexed after every speaker change), `runner` = JobRunner
        (publish, retention hold), `settings_fn()` = runtime settings, `engine` = None until the real one exists."""
        self.db, self.store, self.search, self.runner, self.broker = db, store, search, runner, broker
        self.settings_fn, self.tmp_dir, self.engine = settings_fn, tmp_dir, engine
        self._queue: asyncio.Queue[str] = asyncio.Queue()
        self._task: asyncio.Task | None = None
        self.people = people           # PeopleService: its `forget_gen` tells a running step to drop fingerprints
        self.after_run = None          # tests: awaited with the job id after a run ended
        self.on_done = None            # S4b: called (sync) with the job id after a step succeeded
        self._stopping = False
        self._engine_lock = threading.Lock()   # one engine / apply call at a time (diarize, embed)
        self._working = threading.Event()      # a worker thread (engine / apply) is running
        self._due: set[str] = set()            # jobs audio_due() found eligible, for on_complete to reuse
        self.busy = lambda job_id: False       # services: a refilter / clean-up holds this job's idx across awaits

    # --- lifecycle ---
    def start(self) -> None:
        """Requeue steps a restart interrupted, then work the queue (one at a time, CPU heavy)."""
        for r in self.db.all("SELECT id FROM jobs WHERE speakers_status IN ('queued','running') ORDER BY created_at"):
            self.store.update(r["id"], speakers_status="queued")
            self._queue.put_nowait(r["id"])
        self._task = asyncio.create_task(self._loop(), name="speakers")

    async def stop(self) -> None:
        """Cancel the loop, then wait for a thread that cannot be interrupted, so it never touches a closed DB."""
        self._stopping = True
        if hasattr(self.engine, "abort"):
            self.engine.abort()                                # kill a running child process, don't wait out its 100 s
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        for _ in range(1200):                                  # up to 2 minutes
            if not self._working.is_set():
                return
            await asyncio.sleep(0.1)
        log.warning("speakers: a step was still running when the app stopped")

    async def _thread(self, fn, *args, **kw):
        """Run blocking work off the loop, flagged so stop() can wait for it."""
        def call():
            with self._engine_lock:
                self._working.set()
                try:
                    return fn(*args, **kw)
                finally:
                    self._working.clear()
        return await asyncio.to_thread(call)

    async def _loop(self) -> None:
        while True:
            job_id = await self._queue.get()
            try:
                await self._run(job_id)
            except asyncio.CancelledError:
                raise
            except Exception:                                  # noqa: BLE001 - the queue must keep going
                log.exception("speakers: step for %s crashed", job_id)
            if self.after_run is not None:
                await self.after_run(job_id)

    # --- when a step runs ---
    def _wanted(self, r) -> bool:
        """The source / length rules: a plain transcription nothing has decided yet that would get a step.
        `force` (the upload said speakers=auto) skips the source / length rules."""
        if r["parent_id"] or r["speakers_status"] or (r["task"] or "transcribe") != "transcribe":
            return False
        if r["speakers_hint"] and json.loads(r["speakers_hint"]).get("force"):
            return True
        s = self.settings_fn()
        return bool(s["speakers_auto"]) and r["source"] in AUTO_SOURCES and (r["audio_sec"] or 0) >= s["speakers_min_sec"]

    def eligible(self, r) -> bool:
        """Runs by itself after transcription: the engine exists, the audio is there and the job is wanted."""
        return self.engine is not None and bool(r["audio_available"] and r["audio_path"]) and self._wanted(r)

    def pending_ids(self) -> set[str]:
        """Jobs whose audio a speakers step still needs (retention must not delete it): queued or running in the
        DB, plus those the runner found due a moment before on_complete queued them."""
        return {r["id"] for r in self.db.all(
            "SELECT id FROM jobs WHERE speakers_status IN ('queued','running')")} | self._due

    def audio_due(self, r) -> bool:
        """Runner hook (audio retention 0): is a step due for this finished job? The answer is kept for
        on_complete, so eligibility is decided once."""
        due = self.eligible(r)
        if due:
            self._due.add(r["id"])
        return due

    def init_job(self, job_id: str, asked: dict | None) -> None:
        """A new job's own request (the upload form): speakers=off -> skipped; auto/hint -> forced with the hint."""
        if asked is None:
            return
        if asked["mode"] == "off" or self.engine is None:
            self.store.update(job_id, speakers_status="skipped", speakers_error="off" if asked["mode"] == "off" else "no_engine")
        else:
            self.store.update(job_id, speakers_hint=json.dumps({**asked["hint"], "force": True}))

    def on_complete(self, job_id: str) -> None:
        """Runner hook (after `done`): queue the step when it is eligible. Never raises."""
        due = job_id in self._due
        self._due.discard(job_id)
        r = self.store.row(job_id)
        if r is not None and (due or self.eligible(r)):
            self._enqueue(job_id)
        elif r is not None and self.engine is None and self._wanted(r):
            # the "engine isn't installed" strip: an auto job that would have run says why it didn't
            self.store.update(job_id, speakers_status="skipped", speakers_error="no_engine")
            self.runner.publish(job_id)

    def _enqueue(self, job_id: str) -> None:
        self.store.update(job_id, speakers_status="queued", speakers_error=None)
        self._queue.put_nowait(job_id)
        self.runner.publish(job_id)

    def request_run(self, job_id: str, raw_hint: dict | None) -> dict:
        """POST /api/jobs/{id}/speakers/run: run or re-run now. 404, 409 not_done / audio_gone / running /
        no_engine, 422 bad_hint."""
        r = self._done_job(job_id)
        hint = parse_hint(raw_hint)
        if r["speakers_status"] in ("queued", "running"):
            raise SpeakerError(409, "speakers are already being found", "running")
        if self.engine is None:
            raise SpeakerError(409, "no speaker engine is installed", "no_engine")
        if not self._audio_ok(r):
            raise SpeakerError(409, "the audio was deleted, so speakers can't be found again", "audio_gone")
        self.store.update(job_id, speakers_hint=json.dumps(hint) if hint else None)
        self._enqueue(job_id)
        return self.store.public(job_id)

    @staticmethod
    def _audio_ok(r) -> bool:
        return bool(r["audio_available"] and r["audio_path"] and os.path.exists(r["audio_path"]))

    def _done_job(self, job_id: str):
        r = self.store.row(job_id)
        if r is None or r["parent_id"]:
            raise SpeakerError(404, "job not found")
        if r["status"] != "done":
            raise SpeakerError(409, "the transcript is not finished yet", "not_done")
        return r

    # --- the step ---
    async def _run(self, job_id: str) -> None:
        r = self.store.row(job_id)
        if r is None or r["status"] != "done" or r["speakers_status"] != "queued":
            return
        self.store.update(job_id, speakers_status="running")
        self.runner.publish(job_id)
        gen = self.people.forget_gen if self.people is not None else 0
        cancelled = False
        try:
            if self.engine is None or not self._audio_ok(r):
                code = "no_engine" if self.engine is None else "audio_gone"
                self.store.update(job_id, speakers_status="skipped", speakers_error=code)
                return
            hint = {k: v for k, v in json.loads(r["speakers_hint"] or "{}").items() if k != "force"}
            pcm = await self._lane_pcm(r, bool(hint.get("mic_multi")))
            kw = {"num": hint.get("num"), "min_speakers": hint.get("min"), "max_speakers": hint.get("max")}
            results = {lane: await self._thread(self.engine.diarize, p, **kw) for lane, p in pcm.items()}
            await self._thread(self._apply, job_id, r, results, gen)
            await self._thread(self.search.index_job, job_id)
            self.broker.publish("segments", {"job_id": job_id, "segments": self.store.segments(job_id)})
            if self.on_done is not None:
                self.on_done(job_id)
        except asyncio.CancelledError:
            cancelled = True                                         # shutdown: keep the audio, a restart retries
            if not self._working.is_set():
                self.store.update(job_id, speakers_status="queued")  # picked up again by start()
            raise
        except Exception as e:                                       # noqa: BLE001 - never fails the job
            log.exception("speakers: %s failed", job_id)
            self.store.update(job_id, speakers_status="failed", speakers_error=type(e).__name__)
        finally:
            self._drop_pcm(os.path.join(self.tmp_dir, f"spk-{job_id}"))
            if not cancelled:
                self._finish_audio(job_id)
                self.runner.publish(job_id)

    def _finish_audio(self, job_id: str) -> None:
        """Audio retention 0 deleted nothing while this step was due (runner.keep_audio_for); do it now."""
        r = self.store.row(job_id)
        if (r is not None and r["status"] == "done" and not r["parent_id"] and self.runner.retention_days() == 0
                and job_id not in self.runner.held_ids()):
            remove_file(r["audio_path"])
            self.store.update(job_id, audio_available=0)

    async def _lane_pcm(self, r, mic_multi: bool) -> dict[str, np.ndarray]:
        base = os.path.join(self.tmp_dir, f"spk-{r['id']}")
        try:
            if (r["channels"] or 1) == 2:
                await split_stereo(r["audio_path"], base + ".L.f32", base + ".R.f32")
                files = {"others": base + ".R.f32", **({"you": base + ".L.f32"} if mic_multi else {})}
            else:
                await decode_to_pcm(r["audio_path"], base + ".f32")
                files = {"mono": base + ".f32"}
            return {lane: _load(p) for lane, p in files.items()}
        except BaseException:
            self._drop_pcm(base)
            raise

    @staticmethod
    def _drop_pcm(base: str) -> None:
        for p in (base + ".L.f32", base + ".R.f32", base + ".f32"):
            remove_file(p)

    def _apply(self, job_id: str, r, results: dict[str, Diarization], gen: int = 0) -> None:
        """Under the DB lock: refuse after shutdown began, and drop the fingerprints when Forget all voices ran
        while the engine worked (a forgotten voice must never come back)."""
        with self.db.locked():
            if self._stopping:
                raise asyncio.CancelledError
            if self.people is not None and gen != self.people.forget_gen:
                for dz in results.values():
                    dz.centroids = {}
            self._apply_locked(job_id, r, results)

    def _apply_locked(self, job_id: str, r, results: dict[str, Diarization]) -> None:
        """Turns -> keys -> job_speakers + speaker_turns + segments.speaker_key, in one transaction."""
        segs = self.store.segments(job_id, include_filtered=True, words=True)
        call = (r["channels"] or 1) == 2
        old_turns = [(t["lane"], t["start"], t["end"], t["key"]) for t in self.db.all(
            'SELECT lane, start, "end", key FROM speaker_turns WHERE job_id=?', (job_id,))]
        old = {s["key"]: s for s in self.db.all("SELECT * FROM job_speakers WHERE job_id=?", (job_id,))}
        # clusters: (lane, engine key) -> first start, talk time, centroid
        clusters: dict[tuple[str, str], dict] = {}
        for lane, dz in results.items():
            for t in dz.turns:
                c = clusters.setdefault((lane, t.key), {"first": t.start, "sec": 0.0})
                c["first"] = min(c["first"], t.start)
                c["sec"] += max(t.end - t.start, 0.0)
            for k, v in dz.centroids.items():
                if (lane, k) in clusters:
                    clusters[(lane, k)]["vec"] = _unit(v)
        model = next(iter(results.values())).model if results else None
        dim = next(iter(results.values())).dim if results else None
        # the owner's own side: a call's mic lane is one fixed speaker `you`, unless it was diarized too
        # (several people at one mic): then its largest cluster is `you`
        you_cluster = None
        if call and "you" in results:
            mine = [k for k in clusters if k[0] == "you"]
            you_cluster = max(mine, key=lambda k: clusters[k]["sec"], default=None)
        order = sorted((k for k in clusters if k != you_cluster), key=lambda k: (clusters[k]["first"], k))
        provisional = {k: f"p{i}" for i, k in enumerate(order, 1)}
        if you_cluster:
            provisional[you_cluster] = "you"
        new_turns = [(lane, t.start, t.end, provisional[(lane, t.key)]) for lane, dz in results.items()
                     for t in dz.turns if (lane, t.key) in provisional]
        carried = carry_over([t for t in old_turns if t[3] != "you"], [t for t in new_turns if t[3] != "you"])
        final: dict[str, str] = {}            # provisional key -> final key
        taken = set(carried.values())
        n = 0
        for k in order:
            p = provisional[k]
            if p in carried:
                final[p] = carried[p]
            else:
                while f"s{(n := n + 1)}" in taken:
                    pass
                final[p] = f"s{n}"
                taken.add(final[p])
        final["you"] = "you"
        turns = [(lane, a, b, final[k]) for lane, a, b, k in new_turns]
        # speaker rows
        rows: dict[str, dict] = {}
        for k in order + ([you_cluster] if you_cluster else []):
            key = final[provisional[k]]
            rows[key] = {"lane": k[0], "first": clusters[k]["first"], "vec": clusters[k].get("vec"),
                         **{f: None for f in ("label", "person_id", "match", "match_score", "suggested_name",
                                              "suggested_quote", "suggest_state")}}
        if call and "you" not in rows:
            rows["you"] = {"lane": "you", "first": -1.0, "vec": None, **{f: None for f in (
                "label", "person_id", "match", "match_score", "suggested_name", "suggested_quote", "suggest_state")}}
        carried_keys = set(carried.values()) | {"you"}
        for key, row in rows.items():                       # a re-run keeps what the owner decided
            o = old.get(key) if key in carried_keys else None
            if o is not None:
                row["label"], row["suggested_name"] = o["label"], o["suggested_name"]
                row["suggested_quote"], row["suggest_state"] = o["suggested_quote"], o["suggest_state"]
                if o["match"] == "manual":
                    row["person_id"], row["match"] = o["person_id"], "manual"
        self._recognise(rows, model, dim)
        # lines
        by_lane: dict[str, list] = {}
        for lane, a, b, key in turns:
            by_lane.setdefault(lane, []).append((a, b, key))
        fixed = {"you": "you"} if call and "you" not in results else {}
        orig = segs
        idle = not self.busy(job_id)
        segs = self._join_pieces(job_id, segs, idle)
        keys = align(segs, by_lane, fixed)
        chosen = {}
        for s in segs:
            key, manual = keys[s["idx"]], 0
            if s.get("speaker_manual") and (s.get("speaker_key") is None
                                            or (s["speaker_key"] in rows and s["speaker_key"] in carried_keys)):
                key, manual = s.get("speaker_key"), 1
            elif s["split_part"] and s.get("speaker_key") in rows and s["speaker_key"] in carried_keys:
                key = s["speaker_key"]                  # an unjoined piece keeps its cut-time speaker, not whole-line overlap
            chosen[s["idx"]] = (key, manual)
        line_stmts, changed = self._lines(job_id, orig, segs, keys, chosen, by_lane, idle)
        ordinals = {k: i for i, k in enumerate(sorted((k for k in rows if k != "you"),
                                                      key=lambda k: (rows[k]["first"], k)), 1)}
        stmts = [("DELETE FROM speaker_turns WHERE job_id=?", (job_id,)),
                 ("DELETE FROM job_speakers WHERE job_id=?", (job_id,))]
        stmts += [("INSERT OR REPLACE INTO speaker_turns(job_id, lane, start, \"end\", key) VALUES(?,?,?,?,?)",
                   (job_id, lane, a, b, key)) for lane, a, b, key in turns]
        for key, row in rows.items():
            vec = row["vec"]
            stmts.append(("INSERT INTO job_speakers(job_id, key, lane, label, person_id, match, match_score, ordinal,"
                          " model, dim, centroid, suggested_name, suggested_quote, suggest_state)"
                          " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                          (job_id, key, row["lane"], row["label"], row["person_id"], row["match"], row["match_score"],
                           ordinals.get(key, 0), model if vec is not None else None,
                           dim if vec is not None else None,
                           np.asarray(vec, dtype="<f4").tobytes() if vec is not None else None,
                           row["suggested_name"], row["suggested_quote"], row["suggest_state"])))
        stmts += line_stmts
        stmts.append((self._RECOUNT, (job_id,)))
        stmts.append(("UPDATE jobs SET speakers_status='done', speakers_error=NULL, speakers_model=?, speakers_at=?,"
                      " speakers_count=? WHERE id=?", (getattr(self.engine, "name", model), now_iso(), len(rows), job_id)))
        self.db.transaction(stmts)
        self._stale(job_id, changed)

    def _stale(self, job_id: str, changed: bool) -> None:
        """Lines were cut or joined: a stored clean-up no longer lines up (same note as a variant swap)."""
        cleanup = getattr(self.store, "cleanup", None)
        if changed and cleanup is not None:
            cleanup.mark_stale(job_id, "transcript")

    def _join_pieces(self, job_id: str, segs: list[dict], idle: bool = True) -> list[dict]:
        """With `idle` False (a refilter / clean-up holds the idx) nothing joins. Put unedited split pieces (consecutive split_part 1..n) back into one line so a re-run decides again.
        Adds `old` (the stored idx values the line covers), `split_part` and `edited` to every line."""
        parts = {r["idx"]: r["split_part"] for r in self.db.all(
            "SELECT idx, split_part FROM segments WHERE job_id=? AND split_part IS NOT NULL", (job_id,))}
        edited = {r["idx"] for r in self.db.all("SELECT DISTINCT idx FROM segment_edits WHERE job_id=?", (job_id,))}
        lines = [dict(s, old=[s["idx"]], split_part=parts.get(s["idx"]), edited=s["idx"] in edited) for s in segs]
        out: list[dict] = []
        for s in lines:
            g = out[-1] if out else None
            if idle and g is not None and s["split_part"] and g["split_part"] and g["group"][-1]["split_part"] + 1 == s["split_part"]:
                g["group"].append(s)
            else:
                out.append(dict(s, group=[s]))
        done = []
        for g in out:
            grp = g.pop("group")
            if len(grp) > 1 and not any(x["edited"] or x.get("speaker_manual") or x["filtered"] for x in grp):
                done.append({**grp[0], "end": grp[-1]["end"], "text": " ".join(x["text"] for x in grp),
                             "old": [i for x in grp for i in x["old"]], "split_part": None,
                             "words": None if any(x.get("words") is None for x in grp)
                             else [w for x in grp for w in x["words"]]})
            else:
                done += grp
        return done

    def _lines(self, job_id: str, orig: list[dict], segs: list[dict], keys: dict, chosen: dict, by_lane: dict,
               idle: bool = True):
        """Statements that rewrite the segment rows: speaker keys, pieces where the speaker changes (split_line),
        idx renumbered 0..n-1 (the merge_chunk pattern), and the idx-keyed rows that follow the lines
        (segment_edits, vocab_candidates). Returns (statements, whether the lines changed)."""
        rows = []                                       # (line, start, end, text, key, manual, split_part, words)
        for s in segs:
            key, manual = chosen.get(s["idx"], (keys[s["idx"]], 0))
            lane = CHANNEL_LANE.get(s.get("speaker"), "mono")
            cut = [] if not idle or manual or s["filtered"] or s["edited"] or s["split_part"] or lane not in by_lane \
                else split_line(s, by_lane[lane])
            if cut:
                wt = s.get("words") if len(s.get("words") or []) == len(s["text"].split()) else None
                pos = 0
                for n, (a, b, t, k) in enumerate(cut, 1):       # each piece takes its share of the word times
                    c = len(t.split())
                    rows.append((s, a, b, t, k, 0, n, wt[pos:pos + c] if wt else None))
                    pos += c
            else:
                rows.append((s, s["start"], s["end"], s["text"], key, manual, s["split_part"], s.get("words")))
        new_idx: dict[int, int] = {}
        for i, r in enumerate(rows):
            for old in r[0]["old"]:
                new_idx.setdefault(old, i)
        stmts = [("DELETE FROM segments WHERE job_id=?", (job_id,))]
        stmts += [(self._INSERT_LINE, (job_id, i, a, b, t, s.get("speaker"), int(s["filtered"]), s.get("filter_reason"),
                                       s.get("chunk_end"), k, m, part, words_json(w)))
                  for i, (s, a, b, t, k, m, part, w) in enumerate(rows)]
        for table in ("segment_edits", "vocab_candidates"):
            have = [r["idx"] for r in self.db.all(f"SELECT DISTINCT idx FROM {table} WHERE job_id=?", (job_id,))]
            moved = [(o, new_idx[o]) for o in have if o in new_idx and new_idx[o] != o]
            if moved:
                case = " ".join("WHEN ? THEN ?" for _ in moved)
                stmts.append((f"UPDATE {table} SET idx=CASE idx {case} END WHERE job_id=? AND idx IN ({','.join('?' * len(moved))})",
                              (*[x for m in moved for x in m], job_id, *[o for o, _ in moved])))
        stmts.append((self.store._COUNTS, (job_id,)))
        changed = [(r[1], r[2], r[3]) for r in rows] != [(s["start"], s["end"], s["text"]) for s in orig]
        return stmts, changed

    _INSERT_LINE = ('INSERT INTO segments(job_id, idx, start, "end", text, speaker, filtered, filter_reason, chunk_end,'
                    ' speaker_key, speaker_manual, split_part, words) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)')

    _RECOUNT = ('UPDATE job_speakers SET talk_sec=COALESCE((SELECT ROUND(SUM(s."end"-s.start), 3) FROM segments s'
                ' WHERE s.job_id=job_speakers.job_id AND s.speaker_key=job_speakers.key AND s.filtered=0), 0)'
                ' WHERE job_id=?')

    def _recognise(self, rows: dict[str, dict], model: str | None, dim: int | None) -> None:
        """Enrolled people (recognise=1, same model + dim) matched to clusters by cosine: best score first, one
        person per speaker and one speaker per person. A person the owner already set by hand is left alone."""
        if model is None:
            return
        prints = self.db.all("SELECT v.person_id, v.vec FROM voiceprints v JOIN people p ON p.id=v.person_id"
                             " WHERE p.recognise=1 AND v.model=? AND v.dim=?", (model, dim))
        if not prints:
            return
        pairs = []
        for key, row in rows.items():
            if row["vec"] is None or row["match"] == "manual":
                continue
            for p in prints:
                score = float(np.dot(row["vec"], _unit(np.frombuffer(p["vec"], dtype="<f4"))))
                if score >= VOICE_MATCH_THRESHOLD:
                    pairs.append((score, key, p["person_id"]))
        used_people = {r["person_id"] for r in rows.values() if r["match"] == "manual"}
        done: set[str] = set()
        for score, key, pid in sorted(pairs, reverse=True):
            if key not in done and pid not in used_people:
                rows[key].update(person_id=pid, match="auto", match_score=round(score, 4))
                done.add(key)
                used_people.add(pid)

    def match_me(self) -> dict[str, tuple[str, float]]:
        """Past recordings: the stored fingerprints (no audio) against the voiceprints of the person marked This is me
        (same model + dim, >= VOICE_MATCH_THRESHOLD). {job_id: (speaker key, score)}: the best still-unassigned speaker of a
        job that has no one linked to the owner yet. A manual choice, or a speaker linked to someone else, is never touched."""
        me = self.db.one("SELECT id FROM people WHERE is_me=1")
        prints = me and self.db.all("SELECT model, dim, vec FROM voiceprints WHERE person_id=?", (me["id"],))
        if me and not self.db.one("SELECT 1 FROM people WHERE id=? AND recognise=1", (me["id"],)):
            return {}                                       # recognition off: same as the live run
        if not prints:
            return {}
        vecs = [(p["model"], p["dim"], _unit(np.frombuffer(p["vec"], dtype="<f4"))) for p in prints]
        have, best = set(), {}
        for r in self.db.all("SELECT job_id, key, person_id, match, model, dim, centroid FROM job_speakers"
                             " WHERE person_id=? OR key='you' OR (person_id IS NULL AND COALESCE(match,'')!='manual'"
                             " AND centroid IS NOT NULL)", (me["id"],)):
            if r["person_id"] or r["key"] == "you":         # a call's You lane already is the owner
                have.add(r["job_id"])
                continue
            try:
                c = _unit(np.frombuffer(r["centroid"], dtype="<f4"))
            except ValueError:                              # a malformed blob skips that speaker only
                continue
            for m, d, v in vecs:
                if (m, d) == (r["model"], r["dim"]) and v.shape == c.shape:
                    score = float(np.dot(c, v))
                    if score >= VOICE_MATCH_THRESHOLD and score > best.get(r["job_id"], ("", 0.0))[1]:
                        best[r["job_id"]] = (r["key"], score)
        return {j: kv for j, kv in best.items() if j not in have}

    async def apply_me(self, found: dict[str, tuple[str, float]]) -> list[str]:
        """Record `match_me` results the way a speakers run does (match auto + score), then refresh each job's index."""
        me, changed = self.db.one("SELECT id FROM people WHERE is_me=1"), []
        for job_id, (key, score) in found.items():
            hit = me and self.db.execute(
                "UPDATE job_speakers SET person_id=?, match='auto', match_score=? WHERE job_id=? AND key=?"
                " AND person_id IS NULL AND COALESCE(match,'')!='manual'", (me["id"], round(score, 4), job_id, key)).rowcount
            if hit:
                changed.append(job_id)
                await asyncio.to_thread(self.search.index_job, job_id)     # no full segments push: only names changed
                self.runner.publish(job_id)
        return changed

    def realign(self, job_id: str) -> None:
        """After the transcript was swapped (a variant became the main one): lines are new rows with no speaker, so
        align them again from the stored turns. Manual per-line choices are lost with the old lines (shortcut)."""
        with self.db.locked():   # the read and the rewrite are one step: another writer must not renumber between
            turns: dict[str, list] = {}
            for t in self.db.all('SELECT lane, start, "end", key FROM speaker_turns WHERE job_id=?', (job_id,)):
                turns.setdefault(t["lane"], []).append((t["start"], t["end"], t["key"]))
            have = {r["key"] for r in self.db.all("SELECT key FROM job_speakers WHERE job_id=?", (job_id,))}
            if not have:
                return
            segs = self.store.segments(job_id, include_filtered=True, words=True)
            orig = segs
            idle = not self.busy(job_id)
            segs = self._join_pieces(job_id, segs, idle)
            keys = align(segs, turns, {"you": "you"} if "you" in have and "you" not in turns else {})
            stmts, changed = self._lines(job_id, orig, segs, keys, {}, turns, idle)
            self.db.transaction(stmts + [(self._RECOUNT, (job_id,))])
            self._stale(job_id, changed)

    # --- reading ---
    def listing(self, job_id: str) -> list[dict]:
        """JobSpeaker[]: no vector ever (only `can_enrol`)."""
        rows = self.db.all(
            f"SELECT js.*, p.name AS person_name, p.is_me AS person_is_me, {SPEAKER_NAME_SQL} AS name,"
            " (SELECT COUNT(*) FROM segments s WHERE s.job_id=js.job_id AND s.speaker_key=js.key AND s.filtered=0)"
            " AS segs, EXISTS(SELECT 1 FROM voiceprints v WHERE v.person_id=js.person_id AND v.job_id=js.job_id)"
            " AS remembered FROM job_speakers js LEFT JOIN people p ON p.id=js.person_id WHERE js.job_id=?"
            " ORDER BY js.ordinal, js.key", (job_id,))
        job = self.db.one("SELECT audio_available, audio_path FROM jobs WHERE id=?", (job_id,)) if rows else None
        audio = bool(job) and self._audio_ok(job)     # one stat per listing, the same check Find speakers makes
        return [self._view(r, audio) for r in rows]

    @staticmethod
    def _view(r, audio: bool) -> dict:
        pending = r["suggest_state"] == "pending" and r["suggested_name"]
        return {"key": r["key"], "lane": r["lane"], "ordinal": r["ordinal"], "name": r["name"], "label": r["label"],
                "person": {"id": r["person_id"], "name": r["person_name"], "is_me": bool(r["person_is_me"])}
                if r["person_id"] else None,
                "match": r["match"], "match_score": r["match_score"], "talk_sec": r["talk_sec"],
                "segments": r["segs"],
                "can_enrol": r["centroid"] is not None and r["talk_sec"] >= MIN_ENROL_SEC,
                # why not: short wins (a re-run can't help); no fingerprint needs Find speakers again, which needs audio
                "enrol_block": "short" if r["talk_sec"] < MIN_ENROL_SEC else None if r["centroid"] is not None
                else "no_fingerprint" if audio else "audio_gone",
                "remembered": bool(r["remembered"]),
                "suggestion": {"name": r["suggested_name"], "quote": r["suggested_quote"]} if pending else None}

    def get(self, job_id: str, key: str) -> dict:
        for s in self.listing(job_id):
            if s["key"] == key:
                return s
        raise SpeakerError(404, "speaker not found")

    # --- editing (rename / merge / reassign / suggestions) ---
    async def _changed(self, job_id: str, *, renumber: bool = False) -> None:
        """After any speaker edit: talk time, numbering, the count, the word index, SSE."""
        stmts = [(self._RECOUNT, (job_id,))]
        if renumber:
            stmts += self._renumber(job_id)
        stmts.append(("UPDATE jobs SET speakers_count=(SELECT COUNT(*) FROM job_speakers WHERE job_id=?) WHERE id=?",
                      (job_id, job_id)))
        self.db.transaction(stmts)
        await asyncio.to_thread(self.search.index_job, job_id)
        self.runner.publish(job_id)
        self.broker.publish("segments", {"job_id": job_id, "segments": self.store.segments(job_id)})

    def _renumber(self, job_id: str) -> list[tuple]:
        """"Speaker N" by first appearance (earliest turn or line) among the speakers except `you`."""
        first: dict[str, float] = {}
        for r in self.db.all("SELECT key, MIN(start) AS t FROM speaker_turns WHERE job_id=? GROUP BY key", (job_id,)):
            first[r["key"]] = r["t"]
        for r in self.db.all("SELECT speaker_key AS key, MIN(start) AS t FROM segments WHERE job_id=?"
                             " AND speaker_key IS NOT NULL GROUP BY speaker_key", (job_id,)):
            first[r["key"]] = min(first.get(r["key"], r["t"]), r["t"])
        keys = [r["key"] for r in self.db.all("SELECT key FROM job_speakers WHERE job_id=? AND key!='you'", (job_id,))]
        keys.sort(key=lambda k: (first.get(k, float("inf")), k))
        return [("UPDATE job_speakers SET ordinal=? WHERE job_id=? AND key=?", (i, job_id, k))
                for i, k in enumerate(keys, 1)]

    def _speaker_row(self, job_id: str, key: str):
        self._done_job(job_id)
        r = self.db.one("SELECT * FROM job_speakers WHERE job_id=? AND key=?", (job_id, key))
        if r is None:
            raise SpeakerError(404, "speaker not found")
        return r

    async def patch_speaker(self, job_id: str, key: str, changes: dict, people) -> dict:
        """`label` (this recording only; null clears), `person_id` (null unlinks), `person_name` (finds or creates
        the person, links, clears the label). One save renames every line at once."""
        self._speaker_row(job_id, key)
        if not changes:
            raise SpeakerError(422, "nothing to change")
        sets: dict = {}
        if "label" in changes:
            sets["label"] = None if changes["label"] in (None, "") else clean_name(changes["label"], "label")
        if "person_id" in changes:
            pid = changes["person_id"]
            if pid is not None and not people.exists(pid):
                raise SpeakerError(404, "person not found")
            sets.update(person_id=pid, match="manual", match_score=None)   # an unlink is a decision too: never re-matched
        if "person_name" in changes:
            sets.update(person_id=people.find_or_create(clean_name(changes["person_name"], "person_name")),
                        match="manual", match_score=None, label=None)
        self.db.execute(f"UPDATE job_speakers SET {', '.join(f'{k}=?' for k in sets)} WHERE job_id=? AND key=?",
                        (*sets.values(), job_id, key))
        await self._changed(job_id)
        return self.get(job_id, key)

    async def merge(self, job_id: str, sources: list[str], into: str) -> list[dict]:
        self._speaker_row(job_id, into)
        if not sources or len(set(sources)) != len(sources) or into in sources or "you" in sources:
            raise SpeakerError(422, "from must list other speakers (not `you`, not the target), once each")
        for k in sources:
            self._speaker_row(job_id, k)
        marks = ",".join("?" * len(sources))
        self.db.transaction([
            (f"UPDATE segments SET speaker_key=? WHERE job_id=? AND speaker_key IN ({marks})", (into, job_id, *sources)),
            (f"UPDATE speaker_turns SET key=? WHERE job_id=? AND key IN ({marks})", (into, job_id, *sources)),
            (f"DELETE FROM job_speakers WHERE job_id=? AND key IN ({marks})", (job_id, *sources))])
        await self._changed(job_id, renumber=True)
        return self.listing(job_id)

    def _new_key(self, job_id: str) -> str:
        n = 0
        for r in self.db.all("SELECT key FROM job_speakers WHERE job_id=? UNION SELECT key FROM speaker_turns"
                             " WHERE job_id=?", (job_id, job_id)):
            if r["key"][:1] == "s" and r["key"][1:].isdigit():
                n = max(n, int(r["key"][1:]))
        return f"s{n + 1}"

    async def reassign(self, job_id: str, idx: int, key: str | None) -> dict:
        """One line to another speaker (`"new"` creates one in the line's lane); marks it `speaker_manual`."""
        self._done_job(job_id)
        seg = self.db.one("SELECT speaker FROM segments WHERE job_id=? AND idx=?", (job_id, idx))
        if seg is None:
            raise SpeakerError(404, "line not found")
        stmts = []
        if key == "new":
            key = self._new_key(job_id)
            stmts.append(("INSERT INTO job_speakers(job_id, key, lane, ordinal) VALUES(?,?,?,0)",
                          (job_id, key, CHANNEL_LANE.get(seg["speaker"], "mono"))))
        elif key is not None and self.db.one("SELECT 1 FROM job_speakers WHERE job_id=? AND key=?", (job_id, key)) is None:
            raise SpeakerError(404, "speaker not found")
        stmts.append(("UPDATE segments SET speaker_key=?, speaker_manual=1 WHERE job_id=? AND idx=?", (key, job_id, idx)))
        self.db.transaction(stmts)
        await self._changed(job_id, renumber=True)
        line = next(s for s in self.store.segments(job_id, include_filtered=True) if s["idx"] == idx)
        return {"speaker_key": None, "speaker_name": None, "speaker_manual": True, **line}

    # --- A87: a name heard in a self-introduction (produced by speaker_names.py) ---
    def set_suggestion(self, job_id: str, key: str, name: str, quote: str) -> None:
        """Store a suggested name for a speaker. Never applied by itself; a dismissed one is not suggested again."""
        r = self.db.one("SELECT suggest_state, label, person_id FROM job_speakers WHERE job_id=? AND key=?", (job_id, key))
        if r is None or r["suggest_state"] in ("dismissed", "accepted") or r["label"] or r["person_id"]:
            return
        self.db.execute("UPDATE job_speakers SET suggested_name=?, suggested_quote=?, suggest_state='pending'"
                        " WHERE job_id=? AND key=?", (clean_name(name, "name"), " ".join(quote.split())[:300], job_id, key))
        self.runner.publish(job_id)

    def _pending(self, job_id: str, key: str):
        r = self._speaker_row(job_id, key)
        if r["suggest_state"] != "pending" or not r["suggested_name"]:
            raise SpeakerError(404, "no suggestion for this speaker", "no_suggestion")
        return r

    async def accept_suggestion(self, job_id: str, key: str) -> dict:
        """Use = the normal rename (label for this recording)."""
        r = self._pending(job_id, key)
        self.db.execute("UPDATE job_speakers SET label=?, suggest_state='accepted' WHERE job_id=? AND key=?",
                        (r["suggested_name"], job_id, key))
        await self._changed(job_id)
        return self.get(job_id, key)

    def dismiss_suggestion(self, job_id: str, key: str) -> dict:
        self._pending(job_id, key)
        self.db.execute("UPDATE job_speakers SET suggest_state='dismissed' WHERE job_id=? AND key=?", (job_id, key))
        self.runner.publish(job_id)
        return self.get(job_id, key)
