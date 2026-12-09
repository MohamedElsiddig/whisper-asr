"""P8.1 item 5: the streaming dictation preview (docs/API-CONTRACT.md "P8.1 — Streaming preview").

While a take is listening the client appends its new 16 kHz mono PCM every ~0.4 s. The server keeps the take's audio
in memory and re-transcribes the unfinished tail on the take's worker with **Live's engine** (`live.LiveManager.
_transcribe_window`, `ChannelState.merge`: window, de-dup, the trailing line that may still change), answering each
push with the words so far. The preview is best effort and the lowest priority:

  * at most one run in flight per take, started only when there is new speech, >= MIN_GAP_SEC after the last one;
  * a run takes the worker only when it is fully free (`WorkerGate.try_acquire_live`); otherwise it is skipped and
    the answer says `busy` (never an error, never a wait): Home Assistant, Live and batch jobs go first;
  * a push waits at most WAIT_SEC for its run, so a slow run never stalls the client's cadence.

The text is never stored and never logged (lengths, run times and reasons only). The history gets a small record
(`steps.preview`, via the stash below) with no text. A failed preview never touches the take: the client uploads
the whole recording at release exactly as before.
"""
import asyncio
import logging
import re
import time
from dataclasses import dataclass, field

import numpy as np

from .audio import SAMPLE_RATE
from .config import LANGS
from .ids import ulid
from .jobs import remove_file
from .live import MAX_PROMPT, SPEECH_RMS, ChannelState, LiveError, LiveSession
from .models import (LANGUAGES, TURBO_AR, ModelInvalid, check_model, job_default, supports, used_name, worker_id_for)
from .workers import is_cloud
from . import boost

log = logging.getLogger(__name__)

ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
PUSH_MS = 400                  # the client's cadence
MIN_AUDIO_SEC = 1.0            # the first window (QA measures 0.6-0.8 too)
MIN_GAP_SEC = 0.6              # between the starts of two runs
MAX_WINDOW_SEC = 12.0          # a run never re-reads more than this
WAIT_SEC = 0.8                 # a push waits this long for its run, then answers with the newest text
IDLE_SEC = 30                  # no push for this long: swept
MAX_OPEN_SEC = 900             # a take is never open longer than this (a take is at most 300 s)
MAX_SESSIONS = 4
MAX_PER_KEY = 2                # open previews one key (one device) may hold
MAX_PUSH_SEC = 5               # one push carries at most this much audio
MAX_TAKE_SEC = 305             # the buffer cap (the take limit + 5 s)
MAX_RUNS = 900                 # runs per take (a 300 s take at ~1 run/0.6 s is 500)
PAUSED_AFTER_SEC = 5           # continuous `busy` for this long is "paused" in the history record
STASH_TTL_SEC = 600
SWEEP_EVERY_SEC = 10
DETECT_FIRST_SEC = 1.5         # Auto: the language check (speech seconds) ...
DETECT_SECOND_SEC = 6.0        # ... and the one retry, which fixes it whatever the probability
MODES = ("dictate", "translate", "edit")
REASONS = ("cloud", "english_only", "model", "model_missing", "preview_off", "too_many", "vram")


class PreviewError(Exception):
    """A refusal: HTTP status, the contract's `code`, and for 409 preview_unavailable its `reason`."""

    def __init__(self, status: int, code: str, message: str, reason: str | None = None):
        super().__init__(message)
        self.status, self.code, self.reason = status, code, reason


@dataclass
class Preview:
    id: str
    key_id: str | None
    model: str
    language_req: str
    mode: str
    live: LiveSession
    lane: ChannelState
    opened: float
    last_used: float
    buf: bytearray = field(default_factory=bytearray)      # s16le mono 16 kHz
    seq: int = 0
    finals: list[str] = field(default_factory=list)
    tentative: str = ""
    task: asyncio.Task | None = None
    prepare: asyncio.Task | None = None
    run_started: float = -1e9
    run_audio: int = 0                                    # samples the last run saw
    runs: int = 0
    busy: bool = False
    busy_skips: int = 0
    busy_since: float | None = None
    paused: bool = False
    first_text_sec: float | None = None
    error: str | None = None
    closed: bool = False

    @property
    def samples(self) -> int:
        return len(self.buf) // 2

    @property
    def audio_sec(self) -> float:
        return self.samples / SAMPLE_RATE


class PreviewManager:
    def __init__(self, live, pool, tmp_dir: str, settings_fn, gpu_share=None, batch_active=None,
                 clock=time.monotonic):
        self.live = live                     # live.LiveManager: the shared window engine
        self.pool = pool
        self.tmp_dir = tmp_dir
        self.settings_fn = settings_fn
        self.gpu_share = gpu_share
        self.batch_active = batch_active or (lambda worker_id: False)   # a batch job is running on this worker
        self.clock = clock
        self.sessions: dict[str, Preview] = {}
        self.stash: dict[tuple[str, str | None], tuple[float, dict]] = {}       # take id -> (when, history record), read once

    # --- settings ---
    def enabled(self) -> bool:
        return bool(self.settings_fn().get("dictation_live_preview", True))

    # --- open ---
    async def create(self, take_id: str, key_id: str | None, body: dict) -> tuple[dict, bool]:
        """(the 201 body, created). The same id twice with the same key -> the same session (created False)."""
        if not ID_RE.match(take_id or ""):
            raise PreviewError(422, "bad_id", "take id must be 8-64 characters of A-Z a-z 0-9 _ -")
        model_in, language, prompt, mode = self._body(body)
        self.sweep()
        if (old := self._existing(take_id, key_id)) is not None:
            return self._opened(old), False
        try:
            row, model = await self._check(model_in, language, key_id)
        except PreviewError as e:
            if e.reason:
                self._stash(take_id, key_id, {"status": "unavailable", "reason": e.reason})
            raise
        # the awaits above let another open in: check again, and insert with no await in between
        if (old := self._existing(take_id, key_id)) is not None:
            return self._opened(old), False
        self._room(key_id)
        now = self.clock()
        s = LiveSession(id=ulid(), channels=1, language_req=language, prompt=prompt, worker_id=row["id"],
                        model=model, language=None if language == "auto" else language, last_used=now,
                        detect_min_sec=DETECT_FIRST_SEC, detect_fix_sec=DETECT_FIRST_SEC,
                        detect_max_sec=DETECT_SECOND_SEC, detect_after_first=DETECT_SECOND_SEC,
                        hold_for_language=language == "auto", pcm_prefix="preview")
        s.boost = boost.options(self.settings_fn())
        lane = ChannelState(None)
        s.lanes = {"L": lane}
        p = Preview(id=take_id, key_id=key_id, model=model, language_req=language, mode=mode, live=s, lane=lane,
                    opened=now, last_used=now)
        self.sessions[take_id] = p
        if self.gpu_share is not None:
            # BUG-7 rule, in the background: the press never waits for it; the first run awaits it
            p.prepare = asyncio.create_task(self._prepare(row, model), name="preview-prepare")
        log.info("dictation preview %s opened: model %s, language %s, mode %s", take_id, model, language, mode)
        return self._opened(p, used_name(row, model)), True

    def _existing(self, take_id: str, key_id: str | None) -> Preview | None:
        """The open session of this id (touched), None when there is none; another key's id is 404."""
        old = self.sessions.get(take_id)
        if old is None:
            return None
        if old.key_id != key_id:
            raise PreviewError(404, "preview_not_found", "preview not found, closed or expired")
        old.last_used = self.clock()
        return old

    def _room(self, key_id: str | None) -> None:
        if len(self.sessions) >= MAX_SESSIONS or sum(p.key_id == key_id for p in self.sessions.values()) >= MAX_PER_KEY:
            raise PreviewError(409, "preview_unavailable", "too many open previews", "too_many")

    @staticmethod
    def _body(body: dict) -> tuple[str | None, str, str, str]:
        extra = set(body) - {"model", "language", "prompt", "mode"}
        if extra:
            raise PreviewError(422, "bad_request", f"unknown field: {sorted(extra)[0]}")
        for k in ("model", "language", "prompt", "mode"):
            if body.get(k) is not None and not isinstance(body[k], str):
                raise PreviewError(422, "bad_request", f"{k} must be a string")
        prompt = (body.get("prompt") or "").strip()
        if len(prompt) > MAX_PROMPT:
            raise PreviewError(422, "bad_request", f"prompt must be at most {MAX_PROMPT} characters")
        mode = body.get("mode") or "dictate"
        if mode not in MODES:
            raise PreviewError(422, "bad_request", f"mode must be one of {', '.join(MODES)}")
        language = (body.get("language") or "auto").strip().lower()
        return body.get("model"), language if language in LANGS else "auto", prompt, mode

    async def _check(self, model_in: str | None, language: str, key_id: str | None = None):
        """(worker row, model key) or a 409 preview_unavailable / 503 worker_offline."""
        def no(reason: str, msg: str):
            return PreviewError(409, "preview_unavailable", msg, reason)

        if not self.enabled():
            raise no("preview_off", "Live preview is turned off in the console")
        self._room(key_id)
        default = job_default(self.settings_fn()["final_model"])
        try:
            if check_model(model_in, default, allow_ar=True) == TURBO_AR:
                raise no("model", "this model has no preview")
            model = check_model(model_in, default)
        except ModelInvalid:
            model = default
        row = self.pool.target(None)
        if row is None:
            raise PreviewError(503, "worker_offline", "no transcription worker is configured")
        if is_cloud(row):
            raise no("cloud", "the worker is a cloud worker: no live preview")
        if LANGUAGES.get(model) and language not in LANGUAGES[model]:
            raise no("english_only", f"{model} reads English only")
        status = (await self.pool.probe(row))["status"]
        if status in ("offline", "auth_failed"):
            raise PreviewError(503, "worker_offline", f"worker {row['name']} is {status.replace('_', ' ')}")
        row = self.pool.store.row(row["id"]) or row
        if status == "model_missing" or not supports(row, model):
            raise no("model_missing" if status == "model_missing" else "model", "model not available on the worker")
        if await self.pool.model_installed(row, worker_id_for(row, model)) is False:
            raise no("model_missing", "the model isn't downloaded on the worker")
        return row, model

    async def _prepare(self, row, model: str) -> None:
        try:
            await self.gpu_share.prepare_speech(worker_id=row["id"], model_id=worker_id_for(row, model),
                                                task="dictation-preview")
        except Exception:                                    # noqa: BLE001 - a decision never fails a preview
            log.warning("dictation preview: the GPU decision failed", exc_info=True)

    def _opened(self, p: Preview, name: str | None = None) -> dict:
        return {"preview": "on", "model": name or p.model, "language": self._language(p), "push_ms": PUSH_MS,
                "max_sec": MAX_TAKE_SEC}

    @staticmethod
    def _language(p: Preview) -> str | None:
        return p.live.current_language or None

    # --- push ---
    def get(self, take_id: str, key_id: str | None) -> Preview:
        p = self.sessions.get(take_id)
        if p is None or p.key_id != key_id:
            raise PreviewError(404, "preview_not_found", "preview not found, closed or expired")
        return p

    async def push(self, take_id: str, key_id: str | None, offset: int, body: bytes) -> dict:
        p = self.get(take_id, key_id)
        if p.error:
            raise PreviewError(502, "worker_failed", p.error)
        self._append(p, offset, body)
        now = p.last_used = self.clock()
        task = self._maybe_start(p, now)
        task = task or p.task
        if task is not None and not task.done():
            await asyncio.wait({task}, timeout=WAIT_SEC)       # never cancelled: the run finishes on its own
        if p.error:
            raise PreviewError(502, "worker_failed", p.error)
        return self.view(p)

    @staticmethod
    def parse_audio(body: bytes) -> bytes:
        if not body or len(body) % 2:
            raise PreviewError(422, "bad_audio", "body must be s16le mono samples (an even number of bytes)")
        if len(body) > MAX_PUSH_SEC * SAMPLE_RATE * 2:
            raise PreviewError(413, "push_too_large", f"a push carries at most {MAX_PUSH_SEC} s of audio")
        return body

    def _append(self, p: Preview, offset: int, body: bytes) -> None:
        n, m = p.samples, len(body) // 2
        if offset + m > MAX_TAKE_SEC * SAMPLE_RATE:
            raise PreviewError(413, "too_long", f"a preview holds at most {MAX_TAKE_SEC} s")
        if offset + m <= n:
            return                                             # a retry of audio already held
        if offset > n:
            p.buf.extend(bytes((offset - n) * 2))              # a gap: silence
            n = offset
        p.buf.extend(body[(n - offset) * 2:])

    def _speech_now(self, p: Preview) -> bool:
        """The newest second holds speech (a silent pause starts no run)."""
        tail = np.frombuffer(bytes(p.buf[-SAMPLE_RATE * 2:]), dtype="<i2").astype(np.float32) / 32768.0
        return bool(tail.size) and float(np.sqrt(np.mean(tail.astype(np.float64) ** 2))) >= SPEECH_RMS

    def _worker_busy(self, p: Preview) -> bool:
        wid = p.live.worker_id
        return bool(self.batch_active(wid)) or not self.pool.gate(wid).free

    def _maybe_start(self, p: Preview, now: float) -> asyncio.Task | None:
        if p.closed or p.error or (p.task is not None and not p.task.done()) or p.runs >= MAX_RUNS:
            return None
        if p.audio_sec < MIN_AUDIO_SEC or p.samples - p.run_audio < SAMPLE_RATE // 5:
            return None
        if now - p.run_started < MIN_GAP_SEC:
            return None
        if not self._speech_now(p):
            self._note_busy(p, False, now)
            return None
        p.run_started = now
        if self._worker_busy(p):                               # the worker is not free: skip this beat
            p.busy_skips += 1
            self._note_busy(p, True, now)
            return None
        p.task = asyncio.create_task(self._run(p), name="preview-run")
        return p.task

    @staticmethod
    def _note_busy(p: Preview, busy: bool, now: float) -> None:
        p.busy = busy
        if not busy:
            p.busy_since = None
        elif p.busy_since is None:
            p.busy_since = now
        elif now - p.busy_since >= PAUSED_AFTER_SEC:
            p.paused = True

    # --- one run ---
    async def _run(self, p: Preview) -> None:
        n = p.samples
        try:
            if p.prepare is not None:
                await asyncio.shield(p.prepare)
            t_end = n / SAMPLE_RATE
            t0 = round(max(p.lane.final_until, t_end - MAX_WINDOW_SEC), 3)
            a = np.frombuffer(bytes(p.buf[int(t0 * SAMPLE_RATE) * 2:n * 2]), dtype="<i2").astype(np.float32) / 32768.0
            segs = await self.live._transcribe_window(p.live, p.lane, "L", t0, a, try_gate=True)
            if p.closed:
                return
            self._fold(p, p.lane.merge(t0, segs))
            p.run_audio = n
            p.runs += 1
            self._note_busy(p, False, self.clock())
        except LiveError as e:
            if e.reason == "busy":
                p.busy_skips += 1
                self._note_busy(p, True, self.clock())
            else:
                p.error = f"{e.reason}: the preview stopped"
                log.warning("dictation preview %s stopped: %s (%s)", p.id, e.reason, e.status)
        except Exception as e:                                 # noqa: BLE001 - a preview never takes the app down
            p.error = "the preview stopped"
            log.warning("dictation preview %s failed: %s", p.id, type(e).__name__)
        finally:
            remove_file(self.live._pcm(p.live, "L"))
            remove_file(self.live._pcm(p.live, "detect"))

    def _fold(self, p: Preview, out: list[dict]) -> None:
        """Merge output -> committed words and the trailing line. Only lengths are logged."""
        tentative = p.tentative if not out else ""      # nothing changed (a silent window): the line stays shown
        for seg in out:
            if seg["final"]:
                p.finals.append(seg["text"].strip())
            else:
                tentative = seg["text"].strip()
        p.tentative = tentative
        p.seq += 1
        if p.first_text_sec is None and (tentative or any(p.finals)):
            p.first_text_sec = round(self.clock() - p.opened, 2)

    def view(self, p: Preview) -> dict:
        return {"seq": p.seq, "stable": " ".join(t for t in p.finals if t), "tentative": p.tentative,
                "language": self._language(p), "busy": p.busy, "audio_sec": round(p.audio_sec, 2)}

    # --- close, sweep, stash ---
    def close(self, take_id: str, key_id: str | None) -> None:
        self._end(self.get(take_id, key_id), "closed")

    def _end(self, p: Preview, why: str) -> None:
        self.sessions.pop(p.id, None)
        p.closed = True
        self._stash(p.id, p.key_id, self._record(p))
        if p.prepare is not None and not p.prepare.done():
            p.prepare.cancel()
        # an in-flight run finishes on its own (it removes its files); nothing new starts
        if p.task is None or p.task.done():
            for name in ("L", "detect"):
                remove_file(self.live._pcm(p.live, name))
        p.buf = bytearray()
        log.info("dictation preview %s %s: %d runs, %d busy skips", p.id, why, p.runs, p.busy_skips)

    def _record(self, p: Preview) -> dict:
        """The history record: no text, ever."""
        rec: dict = {"model": p.model, "language": self._language(p), "runs": p.runs, "busy_skips": p.busy_skips,
                     "sec": round(self.clock() - p.opened, 1)}
        if p.error:
            rec.update(status="failed", reason="worker_failed")
        elif p.paused:
            rec["status"] = "paused"
        elif p.first_text_sec is not None:
            rec["status"] = "shown"
        else:
            rec.update(status="unavailable", reason="no_text")
        if p.first_text_sec is not None:
            rec["first_text_sec"] = p.first_text_sec
        return rec

    def _stash(self, take_id: str, key_id: str | None, rec: dict) -> None:
        now = self.clock()
        self.stash = {k: v for k, v in self.stash.items() if now - v[0] < STASH_TTL_SEC}
        self.stash[(take_id, key_id)] = (now, rec)

    def pop_stash(self, take_id: str, key_id: str | None = None) -> dict | None:
        """The finished preview's record for the take's history entry (once, for the key that ran it)."""
        item = self.stash.pop((take_id, key_id), None)
        return item[1] if item and self.clock() - item[0] < STASH_TTL_SEC else None

    def sweep(self) -> list[str]:
        now = self.clock()
        gone = [i for i, p in self.sessions.items()
                if now - p.last_used > IDLE_SEC or now - p.opened > MAX_OPEN_SEC]
        for i in gone:
            self._end(self.sessions[i], "expired")
        return gone

    async def run_forever(self) -> None:
        while True:
            await asyncio.sleep(SWEEP_EVERY_SEC)
            try:
                self.sweep()
            except Exception:                                  # noqa: BLE001
                log.exception("preview sweep failed")

    def active_on(self, worker_id: str | None) -> int:
        """Previews running on this worker (the Restart / Stop guard counts them)."""
        return sum(1 for p in self.sessions.values() if p.live.worker_id == worker_id)

    async def close_all(self) -> None:
        runs = [p.task for p in self.sessions.values() if p.task is not None and not p.task.done()]
        for p in list(self.sessions.values()):
            self._end(p, "shutdown")
        for t in runs:
            t.cancel()
        if runs:
            await asyncio.gather(*runs, return_exceptions=True)


__all__ = ["PreviewManager", "PreviewError"]
