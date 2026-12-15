"""Live transcription sessions (P3.5, change 23; docs/API-CONTRACT.md "Live transcription").

The browser sends overlapping windows (step + ~2 s overlap) of 16 kHz mono float32 PCM per channel with their
absolute start time `t0`. Each window is transcribed on the session's worker through its WorkerGate as *live*
(never waits for a batch chunk in flight -> LiveBusy -> 409), and the result is folded into per-channel state:

  * segments fully inside already-final time are dropped;
  * a segment straddling the final boundary has its repeated words removed (word match by time + similarity);
  * the trailing segment of the newest window is tentative (`final: false`). When the next window arrives it is
    dropped if that window re-covers it (re-transcribed with more context), else promoted to final.

The response carries only what changed: newly final segments plus the current tentative one (the client merges).

Language (decision 2a for live): with `auto`, the language is detected without the prompt on the speech so far. It is
fixed for the session at 10 s of speech when confident (p >= 0.8), else at 30 s (p >= 0.5; otherwise auto per window).
The Arabic lead-in applies to a Latin-only prompt. Until then only a confident provisional detection is used; when
unsure each window is auto-detected by Whisper without the prompt.

Filters: the filler rules (fillers.apply_filters) and, on calls, the mic voiced-island gate on L and the silence
gate on R; a silent mono window is not sent either.

Sessions idle for IDLE_EXPIRE_SEC expire. While a session is open on a native or model-managing worker its idle
unload is held at >= WARM_MIN minutes, so the model stays loaded; it goes back to the setting when the last session
ends. A worker with per-kind idle timers (MI) gets that as its transient `whisper_floor_min`, never as a setting.

The model is the session's choice, else `live_model` (default Turbo), mapped per worker (`worker_id_for`) — the same
rule on the Mac and on a model-managing GPU worker, where the one resident model is swapped when they differ.
Cohere (CUDA worker only) is a Live model too: Turbo still does the language check and every window under
COHERE_MIN_SEC (or before the language is a fixed or provisional (sure) ar/en); Cohere gets the rest with an explicit language and no prompt.

Vocabulary (P3.8 S1): the owner's terms are snapshotted when the session is created (terms + budget), so a
change made during a recording reaches the **next** session. The Arabic lead-in is still decided per window on
the detected language and the user's own prompt only, so Arabic terms cannot suppress it.
"""
import asyncio
import logging
import os
import re
import time
from dataclasses import dataclass, field
from difflib import SequenceMatcher, get_close_matches

import numpy as np

from .audio import SAMPLE_RATE
from .channels import GATE_RMS, mic_threshold, span_silent, voiced_islands
from .config import LANGS
from .fillers import apply_filters, normalise
from .ids import ulid
from .models import (COHERE, COHERE_MIN_SEC, DEFAULT_MODEL, DISPLAY, LANGUAGES, ModelInvalid, check_model,
                     english_only_live_message, models_capable, supports, used_name, worker_id_for)
from .jobs import remove_file
from .rules import clean_segments
from .vocabulary import BUDGET_CHARS, build_prompt
from .worker_client import (WorkerAuthError, WorkerBusy, WorkerError, WorkerModelMissing, WorkerModelNotInstalled,
                            WorkerOffline, WorkerStatusError, WorkerVramInsufficient, idle_mode)
from . import boost
from .workers import LiveBusy, is_cloud

log = logging.getLogger(__name__)

IDLE_EXPIRE_SEC = 120
SWEEP_EVERY_SEC = 15
MAX_SESSIONS = 8
MAX_WINDOW_SEC = 30
MIN_WINDOW_SEC = 0.3
MAX_PROMPT = 2000
WARM_MIN = 3                 # idle-unload floor (minutes) while a session is open: > IDLE_EXPIRE_SEC
DETECT_SPEECH_SEC = 10       # first chance to fix the language: only when confident (DETECT_FIX_PROB)
DETECT_MAX_SPEECH_SEC = 30   # otherwise keep collecting up to this much speech (as batch 2a), then decide
DETECT_FIX_PROB = 0.8        # QA round 6: NR2 (Arabic + English terms) fixed "en" at p=0.68 on 10 s and translated
DETECT_MIN_SPEECH_SEC = 2    # provisional detection needs at least this much
DETECT_MIN_PROB = 0.5
AUTO_LANGS = ("ar", "en")    # BUG-10: Auto only ever fixes Arabic or English
DETECT_UNVERIFIED_PROB = 0.6 # a worker that sends no probability: its ar/en guess is plausible, never "sure"
SPEECH_RMS = 0.01            # a 1-s stretch at or above this counts as speech for detection (chunking.SPEECH_RMS_MIN)
TOL = 0.3                    # seconds of timestamp slack when comparing to the final boundary
BOUNDARY_TRIM_SEC = 1.0      # a line starting this close after the boundary may still repeat its last words
PROMOTE_SLACK = 0.05         # a tentative line starting this much before the next window's t0 is kept
KEEP_COMMITTED = 20
MIC_HISTORY_SEC = 600        # L channel: 1-s RMS history used for the adaptive mic threshold
SPEAKER = {"L": "you", "R": "others"}
STEP_SEC = {"faster": 2.5, "balanced": 4.0, "accurate": 6.0}   # web/src/lib/liveWindow.ts
RTT_EMA = 0.2                # smoothing of the measured window round trip per model


class LiveError(Exception):
    """A user-facing error with an HTTP status and a short machine reason."""

    def __init__(self, status: int, reason: str, message: str):
        super().__init__(message)
        self.status, self.reason = status, reason


def _rms_seconds(a: np.ndarray) -> np.ndarray:
    """1-s RMS windows of a window's samples (the last partial second included)."""
    n = -(-len(a) // SAMPLE_RATE)
    out = np.zeros(n, dtype=np.float32)
    for i in range(n):
        blk = a[i * SAMPLE_RATE:(i + 1) * SAMPLE_RATE]
        out[i] = float(np.sqrt(np.mean(blk.astype(np.float64) ** 2))) if blk.size else 0.0
    return out


_TOKEN = re.compile(r"\S+")


def _words(text: str) -> list[str]:
    return _TOKEN.findall(text or "")


def _fold(w: str) -> str:
    """normalise() plus the Arabic forms engines disagree on: alef maqsura/ya, ta marbuta/ha."""
    return normalise(w).replace("ى", "ي").replace("ة", "ه")


def _norm_words(words: list[str], ref: list[str] | None = None) -> list[str]:
    """Folded words; with `ref`, one of the first 12 words that is a near-spelling (ratio >= 0.8) of a ref word
    becomes that ref word, so two engines wording the overlap slightly differently still match. Words with a
    digit never match fuzzily ("10:30" vs "10:35")."""
    out = [_fold(w) for w in words]
    if ref is not None:
        known = list(dict.fromkeys(ref))
        for i, w in enumerate(out[:12]):               # only the start of the window can begin the boundary match
            if w not in known and len(w) >= 3 and not any(c.isdigit() for c in w):
                near = get_close_matches(w, [r for r in known if not any(c.isdigit() for c in r)], n=1, cutoff=0.8)
                if near:
                    out[i] = near[0]
    return out


def trim_repeated_prefix(prev_text: str, text: str, min_size: int = 2) -> tuple[str, bool]:
    """Remove the words at the start of `text` that repeat the end of `prev_text` (the overlap re-heard).
    Returns (remaining text, matched). A match is a run of >= `min_size` equal words (1 if `text` is a single
    word) that ends within 2 words of the end of `prev_text` and starts within 3 words of the start of `text`."""
    prev_w, new_w = _words(prev_text), _words(text)
    if not prev_w or not new_w:
        return text, False
    # shortcut: fuzzy only per word spelling (see _norm_words); an overlap reworded with different words ("a" vs
    # "the") is still kept twice; upgrade to timestamp-based trimming if seen.
    a = _norm_words(prev_w[-40:])
    b = _norm_words(new_w, a)
    sm = SequenceMatcher(None, a, b, autojunk=False)
    best = None
    for blk in sm.get_matching_blocks():
        if blk.size == 0:
            continue
        ends_prev = len(a) - (blk.a + blk.size) <= 2
        starts_new = blk.b <= 3
        big = blk.size >= min_size or len(b) == 1
        if ends_prev and starts_new and big and (best is None or blk.size > best.size):
            best = blk
    if best is None:
        return text, False
    return " ".join(new_w[best.b + best.size:]), True


def _similar(a: str, b: str) -> float:
    return SequenceMatcher(None, normalise(a), normalise(b), autojunk=False).ratio()


@dataclass
class ChannelState:
    speaker: str | None
    final_until: float = 0.0
    committed: list[dict] = field(default_factory=list)     # most recent final segments (for de-dup)
    tentative: dict | None = None
    rms_hist: list[float] = field(default_factory=list)      # 1-s RMS of audio seen so far (mic gate + boost)
    seen_until: float = 0.0                                  # audio time already added to rms_hist / detection
    peak: float = 0.0                                        # loudest raw sample seen (boost clipping guard)
    gain_db: float = 0.0                                     # P3.8 S2: this lane's locked gain
    quiet: dict | None = None                                # ... and what it did (None until measured)
    boost_locked: bool = False                               # measured once per session: never again
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    def _commit(self, s: dict) -> dict:
        prev_start = self.committed[-1]["start"] if self.committed else 0.0
        s = {**s, "start": round(max(s["start"], prev_start), 3)}
        s["end"] = round(max(s["end"], s["start"]), 3)
        self.committed.append(s)
        del self.committed[:-KEEP_COMMITTED]
        self.final_until = max(self.final_until, s["end"])
        return {**s, "final": True}

    def _dedup(self, s: dict) -> dict | None:
        """A segment that starts before the final boundary: drop it or keep only its new words."""
        if s["end"] <= self.final_until + TOL:
            return None                                      # fully inside final time
        if s["start"] >= self.final_until - TOL:
            # Starts at (or just after) the boundary, but Whisper's timestamps are coarse: the window can still
            # re-hear the final line's last words. Trim a repeated run of >= 2 words (QA round 6, NR1 27.4 s).
            if self.committed and s["start"] < self.final_until + BOUNDARY_TRIM_SEC:
                rest, matched = trim_repeated_prefix(self.committed[-1]["text"], s["text"], 2)
                if matched:
                    return {**s, "text": rest.strip()} if rest.strip() else None
            return s
        overlapping = [c for c in self.committed if c["end"] > s["start"] - TOL]
        prev_text = " ".join(c["text"] for c in overlapping[-3:]) or (self.committed[-1]["text"]
                                                                       if self.committed else "")
        # how many of its words fall in final time, by time: ~1 word -> a 1-word match is enough
        span = max(1e-6, s["end"] - s["start"])
        overlap_words = len(_words(s["text"])) * (self.final_until - s["start"]) / span
        rest, matched = trim_repeated_prefix(prev_text, s["text"], 1 if overlap_words >= 0.5 else 2)
        if matched:
            if not rest.strip():
                return None
            return {**s, "start": max(s["start"], self.final_until), "text": rest.strip()}
        if any(_similar(c["text"], s["text"]) >= 0.75 for c in overlapping):
            return None                                      # the same line rendered again
        if (self.final_until - s["start"]) / span >= 0.8:
            return None                                      # mostly old time and no new words recognisable
        return {**s, "start": max(s["start"], self.final_until)}

    def merge(self, t0: float, segs: list[dict]) -> list[dict]:
        """Fold one window's segments (absolute times, in order) into the state; return what changed."""
        out = []
        prev, self.tentative = self.tentative, None
        # The new window can't re-hear the start of the previous tentative line: keep it (a repeat of its tail is
        # trimmed below). Otherwise it is dropped and re-transcribed with more context.
        if prev is not None and prev["start"] < t0 - PROMOTE_SLACK:
            out.append(self._commit(prev))
        fresh = [d for d in (self._dedup(s) for s in segs) if d is not None]
        for s in fresh[:-1]:
            out.append(self._commit(s))
        if fresh:
            last = fresh[-1]
            self.tentative = {**last, "start": round(last["start"], 3), "end": round(last["end"], 3)}
            out.append({**self.tentative, "final": False})
        return out


@dataclass
class LiveSession:
    id: str
    channels: int
    language_req: str
    prompt: str
    worker_id: str
    model: str = "turbo"                 # model key (P3.7: settings live_model, or a per-session override)
    terms: list[str] = field(default_factory=list)   # vocabulary snapshot (P3.8 S1), in prompt order
    vocab_budget: int = BUDGET_CHARS
    language: str | None = None          # fixed language (after detection, or chosen)
    provisional: str | None = None       # detected on < DETECT_SPEECH_SEC of speech
    speech: list[np.ndarray] = field(default_factory=list)
    speech_sec: float = 0.0
    last_used: float = 0.0
    lanes: dict[str, ChannelState] = field(default_factory=dict)
    # P3.8 S2 quiet boost: the settings snapshot for the session, and what it did (locked once measured)
    boost: dict = field(default_factory=dict)        # boost.options() at creation
    vram_retried: bool = False                       # BUG-11: the one 507 retry of this session is spent
    quiet: dict | None = None                        # the headline record (the lane boosted most)
    gain_db: float = 0.0
    # P8.1 item 5 (dictation preview): the same engine with its own language-check schedule. The defaults are
    # Live's, so a Live session behaves exactly as before.
    detect_min_sec: float = DETECT_MIN_SPEECH_SEC     # first detection at this much speech
    detect_fix_sec: float = DETECT_SPEECH_SEC         # fixed here when confident (p >= DETECT_FIX_PROB)
    detect_max_sec: float = DETECT_MAX_SPEECH_SEC     # fixed here whatever the probability
    detect_after_first: float | None = None           # after an unfixed detection: the next one at this speech
    detect_next: float = 0.0
    hold_for_language: bool = False                   # no words until the language is known (Auto)
    pcm_prefix: str = "live"                          # temp file name prefix
    # #96 subtitles: the text-model hold of this session, and why subtitles went off (transcription won the GPU)
    tr_token: dict | None = None
    tr_off: str | None = None
    tr_lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    @property
    def current_language(self) -> str | None:
        return self.language or self.provisional


class LiveManager:
    def __init__(self, pool, tmp_dir: str, settings_fn, health, clock=time.monotonic, vocabulary=None,
                 gpu_share=None, text_models=None):
        self.text_models = text_models   # #96: ends the session's subtitle hold
        self.pool = pool                 # workers.WorkerPool
        self.tmp_dir = tmp_dir
        self.settings_fn = settings_fn   # -> runtime settings (filler rules, model_idle_unload_min)
        self.health = health             # HealthMonitor (idle setting of the default worker)
        self.clock = clock
        self.vocabulary = vocabulary     # vocabulary.Vocabulary | None (terms snapshotted per session)
        self.gpu_share = gpu_share       # BUG-7: the speech-side GPU decision (None in tests that do not need it)
        self.sessions: dict[str, LiveSession] = {}
        self.rtt: dict[str, float] = {}  # model key -> smoothed seconds per window round trip (worker part)

    def live_delay_sec(self, model: str) -> float | None:
        """Measured live delay for a model: the current Live speed step + the smoothed window round trip
        (null until a live window ran with that model since the app started)."""
        rtt = self.rtt.get(model)
        if rtt is None:
            return None
        step = STEP_SEC.get(self.settings_fn().get("live_latency", "balanced"), 4.0)
        return round(step + rtt, 1)

    # --- sessions ---
    def active_on(self, worker_id: str | None) -> bool:
        return any(s.worker_id == worker_id for s in self.sessions.values())

    def idle_floor(self, worker_id: str | None) -> float:
        """Minimum idle-unload minutes for a worker right now (0 = no live session holds it warm)."""
        return WARM_MIN if worker_id and self.active_on(worker_id) else 0

    async def create(self, *, channels, language, prompt, worker_id, model=None) -> dict:
        """A session snapshots the vocabulary here (terms + budget): terms added while it records reach the
        next session. The prompt itself is composed per window, when the language is known."""
        if str(channels) not in ("1", "2"):
            raise LiveError(422, "invalid", "channels must be 1 or 2")
        language = (language or "auto").strip().lower()
        if language not in LANGS:
            raise LiveError(422, "invalid", "language must be one of ar, en, auto")
        try:
            model = check_model(model, self.settings_fn()["live_model"], allow_cohere=True)
        except ModelInvalid as e:
            raise LiveError(422, "invalid", str(e)) from e
        if model != COHERE and LANGUAGES.get(model) and language not in LANGUAGES[model]:
            # P11: Parakeet reads English only and Live never falls back to another model (Auto is a guess too)
            raise LiveError(422, "english_only", english_only_live_message())
        prompt = (prompt or "").strip()
        if len(prompt) > MAX_PROMPT:
            raise LiveError(422, "invalid", f"prompt must be at most {MAX_PROMPT} characters")
        if worker_id:
            r = self.pool.store.row(worker_id)
            if r is None or not r["enabled"]:
                raise LiveError(422, "invalid", f"unknown or disabled worker: {worker_id}")
            if is_cloud(r):             # P6: Live is always local, audio never goes to a cloud provider
                raise LiveError(422, "cloud_not_allowed", f"{r['name']} is a cloud worker: Live runs on a local worker")
        self.sweep()
        if len(self.sessions) >= MAX_SESSIONS:
            raise LiveError(429, "too_many", f"at most {MAX_SESSIONS} live sessions at a time")
        row = self.pool.target(worker_id)
        if row is None:
            raise LiveError(503, "offline", "no transcription worker is configured")
        status = (await self.pool.probe(row))["status"]
        if status in ("offline", "auth_failed", "model_missing"):
            raise LiveError(503, "offline", f"worker {row['name']} is {status.replace('_', ' ')}")
        row = self.pool.store.row(row["id"]) or row      # capability from that probe
        # The requested model (per-session, else `live_model`, default Turbo) is used on every worker that takes a
        # model per request. A model-managing GPU worker (our CUDA worker, WHISPER_MAX_LOADED=1) can only keep one
        # model resident, so switching evicts the other: a few seconds once, and the next batch job reloads its own.
        if not supports(row, model):
            raise LiveError(409, "model_missing", f"{DISPLAY[model]} isn't available on {row['name']}")
        if await self.pool.model_installed(row, worker_id_for(row, model)) is False:
            raise LiveError(409, "model_missing", f"{DISPLAY[model]} isn't downloaded on {row['name']}")
        if model == COHERE and await self.pool.model_installed(row, worker_id_for(row, DEFAULT_MODEL)) is False:
            # Turbo does the language check and the short windows (same wording as a Cohere job in services.py)
            raise LiveError(409, "model_missing", f"Cohere uses {DISPLAY[DEFAULT_MODEL]} to pick the language; "
                                                  f"download {DISPLAY[DEFAULT_MODEL]}")
        sid = ulid()
        s = LiveSession(id=sid, channels=int(channels), language_req=language, prompt=prompt, worker_id=row["id"],
                        model=model, language=None if language == "auto" else language, last_used=self.clock())
        if self.vocabulary is not None:
            s.terms, s.vocab_budget = self.vocabulary.terms(), self.vocabulary.budget()
        s.boost = boost.options(self.settings_fn())     # P3.8 S2: the policy for this session, fixed at start
        s.lanes = {ch: ChannelState(SPEAKER[ch] if s.channels == 2 else None)
                   for ch in (("L", "R") if s.channels == 2 else ("L",))}
        if model == COHERE:
            log.info("live %s: Cohere session; windows under %.0f s and the language check run on %s", sid,
                     COHERE_MIN_SEC, DISPLAY[DEFAULT_MODEL])
        first_here = not self.active_on(row["id"])
        self.sessions[sid] = s
        if first_here:
            if self.gpu_share is not None:
                # BUG-7: the same speech-side decision before the first window loads this session's model — a
                # chat model Home Assistant left resident would otherwise make that load fail.
                await self.gpu_share.prepare_speech(worker_id=row["id"], model_id=worker_id_for(row, model),
                                                    task="live")
            await self._warm(row["id"])
        log.info("live session %s on %s: %d channel(s), language %s, model %s", sid, row["name"], s.channels,
                 language, model)
        return {"session_id": sid, "language": s.current_language, "worker_id": row["id"],
                "model": used_name(row, model), "gain_db": s.gain_db, "quiet": s.quiet}

    async def delete(self, sid: str) -> bool:
        s = self.sessions.pop(sid, None)
        if s is None:
            return False
        await self._end(s, "closed")
        return True

    def get(self, sid: str) -> LiveSession:
        s = self.sessions.get(sid)
        if s is None or self.clock() - s.last_used > IDLE_EXPIRE_SEC:
            raise LiveError(404, "not_found", "live session not found or expired")
        return s

    def sweep(self) -> list[str]:
        """Expire sessions idle for IDLE_EXPIRE_SEC (their temp files are removed; warm hold released)."""
        now = self.clock()
        gone = [sid for sid, s in self.sessions.items() if now - s.last_used > IDLE_EXPIRE_SEC]
        for sid in gone:
            s = self.sessions.pop(sid)
            asyncio.ensure_future(self._end(s, "expired"))
        return gone

    async def _end(self, s: LiveSession, why: str) -> None:
        for ch in s.lanes:
            remove_file(self._pcm(s, ch))
        remove_file(self._pcm(s, "detect"))
        s.tr_off = s.tr_off or "the live session ended."     # a translate still holding the model releases it itself
        await self._release_subtitles(s)
        log.info("live session %s %s", s.id, why)
        if not self.active_on(s.worker_id):
            await self._warm(s.worker_id)

    async def _release_subtitles(self, s: LiveSession) -> None:
        token, s.tr_token = s.tr_token, None
        if token is not None and self.text_models is not None:
            await self.text_models.end_run(token)

    def _cached_idle_mode(self, row) -> str | None:
        """The idle mode the app last read for this worker without a request: the health loop's last read for
        the default worker, else the pool's probe cache."""
        if row["is_default"] and self.health is not None and self.health.last:
            mode = idle_mode(self.health.last)
            if mode is not None:
                return mode
        return self.pool.cached_idle_mode(row["id"])

    async def run_forever(self) -> None:
        while True:
            await asyncio.sleep(SWEEP_EVERY_SEC)
            try:
                self.sweep()
            except Exception:
                log.exception("live sweep failed")

    async def close_all(self) -> None:
        for sid in list(self.sessions):
            s = self.sessions.pop(sid)
            for ch in (*s.lanes, "detect"):
                remove_file(self._pcm(s, ch))

    async def _warm(self, worker_id: str) -> None:
        """Hold the worker's Whisper warm while a session is open there, and let go when the last one closes.

        A worker with the per-kind `idle` block (MI, #64n–p) gets the transient `whisper_floor_min` (WARM_MIN while
        a session is open, 0 after the last one) and never the legacy `idle_unload_min`, which it would persist as
        the owner's whisper setting. A legacy worker keeps the old push: the effective minutes (setting, or the
        live floor).

        The mode comes from a fresh `/health`; when that read fails (review W1: a 3 s timeout must not leave Whisper
        unloadable mid-Live, or a stale floor after the close) it comes from the app's cached read of that worker,
        and when nothing is known the floor is tried anyway — a pre-MI worker refuses the key with a 400 and then
        gets the legacy push. The health tick re-asserts the default worker's floor (`sync_idle_setting`)."""
        row = self.pool.store.row(worker_id)
        if row is None or (row["kind"] != "native" and not models_capable(row)):
            return
        client = self.pool.client(row)
        try:
            mode = idle_mode(await client.health())
        except WorkerError as e:
            mode = self._cached_idle_mode(row)
            log.warning("live: could not read %s (%s); keep-warm uses its last known idle mode (%s)", row["name"],
                        e, mode or "unknown")
        if mode != "legacy":
            try:
                await client.set_floor(int(self.idle_floor(worker_id)))
                return
            except WorkerStatusError as e:
                if mode == "worker":
                    log.warning("live: %s refused the keep-warm floor: %s", row["name"], e)
                    return
                log.info("live: %s has no keep-warm floor (%s); using the legacy idle_unload_min", row["name"], e)
            except WorkerError as e:
                log.warning("live: could not set the keep-warm floor on %s: %s", row["name"], e)
                return
        if row["is_default"]:
            await self.health.sync_idle_setting()
            return
        want = max(float(self.settings_fn()["model_idle_unload_min"]), self.idle_floor(worker_id))
        try:
            await client.set_config(want)
        except WorkerError as e:
            log.warning("live: could not set idle unload on %s: %s", row["name"], e)

    # --- audio ---
    def _pcm(self, s: LiveSession, name: str) -> str:
        return os.path.join(self.tmp_dir, f"{s.pcm_prefix}-{s.id}.{name}.f32")

    @staticmethod
    def parse_pcm(body: bytes) -> np.ndarray:
        if not body or len(body) % 4:
            raise LiveError(422, "invalid", "body must be raw float32 little-endian PCM (a multiple of 4 bytes)")
        if len(body) > MAX_WINDOW_SEC * SAMPLE_RATE * 4:
            raise LiveError(413, "too_large", f"a window is at most {MAX_WINDOW_SEC} s")
        a = np.frombuffer(body, dtype="<f4")
        if not np.isfinite(a).all():
            raise LiveError(422, "invalid", "PCM contains NaN or infinite samples")
        return a

    async def audio(self, sid: str, channel: str, t0: float, body: bytes) -> dict:
        s = self.get(sid)
        if channel not in s.lanes:
            raise LiveError(422, "invalid", "channel must be L" + (" or R" if s.channels == 2 else " (mono session)"))
        if not (t0 >= 0 and t0 < 24 * 3600):
            raise LiveError(422, "invalid", "t0 must be seconds >= 0")
        pcm = self.parse_pcm(body)
        s.last_used = self.clock()
        lane = s.lanes[channel]
        async with lane.lock:
            segs = await self._transcribe_window(s, lane, channel, t0, pcm)
            if sid not in self.sessions:
                raise LiveError(404, "not_found", "live session was closed")
            out = lane.merge(t0, segs)
        s.last_used = self.clock()
        return {"segments": [{"start": x["start"], "end": x["end"], "text": x["text"], "speaker": lane.speaker,
                              "final": x["final"]} for x in out],
                "language": s.current_language, "gain_db": s.gain_db, "quiet": s.quiet}

    def _spans(self, s: LiveSession, lane: ChannelState, channel: str, t0: float, pcm: np.ndarray,
               rms: np.ndarray) -> list[tuple[float, float]]:
        """Window-relative spans to send: everything, or nothing for a silent window; L on a call: voiced islands
        (decision 21) with the threshold adapted to the mic's history."""
        dur = len(pcm) / SAMPLE_RATE
        if span_silent(rms, 0.0, dur):
            return []
        if s.channels == 2 and channel == "L":
            hist = np.asarray(lane.rms_hist[-MIC_HISTORY_SEC:] or rms.tolist(), dtype=np.float32)
            return voiced_islands(rms, 0.0, dur, mic_threshold(hist))
        return [(0.0, dur)]

    def _note_audio(self, s: LiveSession, lane: ChannelState, t0: float, pcm: np.ndarray) -> None:
        """Add the part of the window not seen before to the lane's RMS history and the detection buffer."""
        dur = len(pcm) / SAMPLE_RATE
        new_from = max(0.0, lane.seen_until - t0)
        if new_from >= dur:
            return
        fresh = pcm[int(new_from * SAMPLE_RATE):]
        lane.seen_until = max(lane.seen_until, t0 + dur)
        r = _rms_seconds(fresh)
        # Every lane keeps its 1-s RMS history: the mic gate on L uses it, and the quiet boost measures on it.
        lane.rms_hist.extend(float(x) for x in r)
        del lane.rms_hist[:-MIC_HISTORY_SEC]
        if fresh.size:
            lane.peak = max(lane.peak, float(np.abs(fresh).max()))
        if s.language is None and s.speech_sec < DETECT_MAX_SPEECH_SEC:
            for i, v in enumerate(r):
                if v >= SPEECH_RMS:
                    blk = fresh[i * SAMPLE_RATE:(i + 1) * SAMPLE_RATE]
                    s.speech.append(blk)
                    s.speech_sec += len(blk) / SAMPLE_RATE

    def _lock_boost(self, s: LiveSession, lane: ChannelState) -> float:
        """P3.8 S2: this lane's gain, measured once from the speech seen so far and then locked for the session.

        Measured on the **raw** window statistics (never on boosted audio, so the decision cannot feed on
        itself). Nothing is boosted until BOOST_MIN_SPEECH_SEC of speech is in; after that the same gain is
        applied to every window, so the level never pumps between overlapping windows.
        """
        if lane.boost_locked or s.boost.get("mode") == "off":
            return lane.gain_db
        m = boost.measure_rms(lane.rms_hist, lane.peak)
        if m["speech_sec"] < boost.BOOST_MIN_SPEECH_SEC:
            return 0.0
        opts = boost.options(s.boost)          # already resolved at creation; tolerant of an empty snapshot
        p = boost.plan(m, opts)
        lane.gain_db = p["gain_db"]
        lane.quiet = boost.record(m, p, opts["mode"])
        lane.boost_locked = True
        # The session's headline is the lane that was boosted most (L/"you" on a tie: the mic is the one
        # that matters); a call recording carries the per-lane records under `lanes`, keyed by speaker
        # exactly as a job's record is (you / others), not by channel letter.
        locked = [(ch, ln) for ch, ln in s.lanes.items() if ln.quiet is not None]
        _, best = max(locked, key=lambda kv: kv[1].gain_db)
        s.gain_db, s.quiet = best.gain_db, dict(best.quiet)
        if s.channels == 2:
            s.quiet["lanes"] = {ln.speaker or "mono": dict(ln.quiet) for _, ln in locked}
        if s.gain_db:
            log.info("live %s: quiet speech boosted %+.1f dB (speech %.0f -> %.0f dBFS, background %s, peak %.0f dBFS)",
                     s.id, s.gain_db, s.quiet["rms_before"], s.quiet["rms_after"],
                     "n/a" if s.quiet["snr_db"] is None else f"{s.quiet['snr_db']:.0f} dB", s.quiet["peak"])
        else:
            log.info("live %s: quiet boost: %s", s.id, s.quiet["reason"])
        return lane.gain_db

    async def _language(self, s: LiveSession, client, model: str | None = None) -> str | None:
        """Fixed language, else a (provisional) detection on the speech collected so far (no prompt)."""
        if s.language is not None:
            return s.language
        if s.speech_sec < max(s.detect_min_sec, s.detect_next):
            return s.provisional
        path = self._pcm(s, "detect")
        speech = np.concatenate(s.speech)[: DETECT_MAX_SPEECH_SEC * SAMPLE_RATE]
        await asyncio.to_thread(self._write, path, speech)
        try:
            det = await client.detect(path, 0, len(speech) * 4, model=model)
        except (WorkerOffline, WorkerBusy, WorkerAuthError, WorkerModelMissing, WorkerVramInsufficient):
            raise
        except WorkerError as e:
            log.warning("live %s: language detection failed (%s)", s.id, e)
            det = {}
        lang, prob = self._ar_en(det)
        ok = bool(lang) and prob is not None and prob >= DETECT_MIN_PROB
        sure = ok and prob >= DETECT_FIX_PROB
        if (s.speech_sec >= s.detect_fix_sec and sure) or s.speech_sec >= s.detect_max_sec:
            s.language = lang if ok else None
            s.speech = []
            if s.language:
                log.info("live %s: language fixed to %s (p=%.2f) on %.0f s of speech", s.id, lang, prob,
                         len(speech) / SAMPLE_RATE)
            elif lang:
                # unsure after the full window: still Arabic or English only (W6) — the better of the two by the
                # worker's probabilities; Whisper's own free detection could pick id/de.
                s.language = lang
                log.warning("live %s: detection unsure (%s, p=%s); fixed to the better of ar/en", s.id, lang, prob)
            else:
                # no ar/en evidence at all: stop detecting; Whisper auto-detects per window
                s.language = ""
                log.warning("live %s: detection gave no ar/en answer; auto per window", s.id)
        else:
            # Only a confident provisional result is forced on windows; when unsure, Whisper auto-detects per
            # window without the prompt (a wrong forced language translates instead of transcribing).
            s.provisional = lang if sure else None
            if s.detect_after_first is not None:
                s.detect_next = s.detect_after_first
        return s.language or s.provisional

    @staticmethod
    def _ar_en(det: dict) -> tuple[str | None, float | None]:
        """`(language, probability)` restricted to Arabic/English from one detection: the worker's top-5
        probabilities when it sends them (the better of the two, at its real probability), else its single
        answer when that is ar/en (an absent probability counts as `DETECT_UNVERIFIED_PROB`), else nothing."""
        probs = det.get("probs")
        if isinstance(probs, dict) and probs:
            best = max(AUTO_LANGS, key=lambda lg: float(probs.get(lg) or 0.0))
            p = float(probs.get(best) or 0.0)
            return (best, p) if p > 0 else (None, None)
        lang, prob = det.get("language"), det.get("probability")
        if lang not in AUTO_LANGS:
            return None, None
        return lang, DETECT_UNVERIFIED_PROB if prob is None else float(prob)

    @staticmethod
    def _write(path: str, a: np.ndarray) -> None:
        a.astype("<f4").tofile(path)

    async def _with_room(self, s: LiveSession, row, model: str, dur: float, call):
        """`await call()`; on the session's first 507 free what GPU sharing allows and call once more (BUG-11).

        Once per session: a second 507 (or any later one) propagates as before. The make-room is capped at
        `SHORT_RETRY_MAX_SEC` inside `prepare_speech`, so a window is never held for a clean-up's load."""
        # The session's gate is held here (acquire_live): the make-room below is bounded (8 s cap, and a held
        # domain lock gives up after 2 s), so the retry delays only this window, never another session's.
        try:
            return await call()
        except WorkerVramInsufficient as first:
            if s.vram_retried or self.gpu_share is None or is_cloud(row):
                raise
            s.vram_retried = True
            # shortcut: a translate mid-call via Ollama/cloud (no VRAM here) also turns subtitles off; rare, refine if reported
            if s.tr_token is not None or s.tr_lock.locked():  # #96: transcription wins; subtitles go off
                s.tr_off = "not enough GPU memory for the text model."
                await self._release_subtitles(s)
            log.warning("live %s: short of GPU memory (need %s MB, %s MB free) — freeing and retrying once",
                        s.id, first.need_mb, first.free_mb)
            try:
                await self.gpu_share.prepare_speech(worker_id=row["id"], model_id=model, task="live", audio_s=dur,
                                                    short_by=(first.need_mb, first.free_mb))
            except Exception:                                # noqa: BLE001 - a decision never fails the window
                log.warning("live %s: the decision after a 507 failed", s.id, exc_info=True)
            return await call()

    async def _transcribe_window(self, s: LiveSession, lane: ChannelState, channel: str, t0: float,
                                 pcm: np.ndarray, try_gate: bool = False) -> list[dict]:
        """One window -> its kept segments (absolute times). `try_gate` (dictation preview, P8.1 item 5): take the
        worker only when it is fully free (`try_acquire_live`), else LiveError 409 busy at once."""
        dur = len(pcm) / SAMPLE_RATE
        if dur < MIN_WINDOW_SEC:
            return []
        rms = _rms_seconds(pcm)                            # raw: the gates and filters keep their calibration
        self._note_audio(s, lane, t0, pcm)                 # raw statistics: the boost measures on these
        gain = self._lock_boost(s, lane)
        if gain:                                           # one gain for the session, so no pumping
            pcm = boost.gain_samples(pcm, gain)            # what Whisper hears; `rms` stays on the raw scale
        spans = self._spans(s, lane, channel, t0, pcm, rms)
        if not spans:
            return []
        row = self.pool.store.row(s.worker_id)
        if row is None or not row["enabled"]:
            raise LiveError(503, "offline", "the session's worker was removed or disabled")
        client, gate = self.pool.client(row), self.pool.gate(row["id"])
        cohere = s.model == COHERE                         # Cohere reads sure ar/en spans >= 4 s; Turbo the rest
        model = worker_id_for(row, DEFAULT_MODEL if cohere else s.model)
        path = self._pcm(s, channel)
        await asyncio.to_thread(self._write, path, pcm)
        if try_gate:
            if not await gate.try_acquire_live():
                raise LiveError(409, "busy", "the worker is busy")
        else:
            try:
                await gate.acquire_live()
            except LiveBusy as e:
                raise LiveError(409, "busy", str(e)) from e
        t_start = time.monotonic()
        ran = DEFAULT_MODEL if cohere else s.model          # the model key of the call in flight (for the 409 text)
        try:
            language = await self._language(s, client, model)
            # Before any detection the prompt is held back: Auto + a Latin-only prompt makes Whisper translate
            # (decision 2a). Unsure after 10 s of speech (language ""): the prompt is used as given, as in batch.
            # The session's vocabulary snapshot is appended (P3.8 S1); the lead-in is decided on the user prompt.
            if s.hold_for_language and not language and s.language != "":
                return []                                  # preview in Auto: no words before the language check
            prompt = build_prompt(s.prompt, s.terms, language, s.vocab_budget)[0] \
                if language or s.language == "" else ""
            raw = []
            for a, b in spans:
                sa, sb = int(a * SAMPLE_RATE), int(b * SAMPLE_RATE)
                use_co = cohere and language in ("ar", "en") and b - a >= COHERE_MIN_SEC
                m, pr = (worker_id_for(row, COHERE), "") if use_co else (model, prompt)
                ran = COHERE if use_co else DEFAULT_MODEL if cohere else s.model
                part = await self._with_room(s, row, m, (sb - sa) / SAMPLE_RATE, lambda m=m, pr=pr: client.transcribe(
                    path, language or None, pr, (sb - sa) / SAMPLE_RATE,
                    start_byte=sa * 4, length=(sb - sa) * 4, model=m))
                span = b - a
                raw += [{**sg, "start": min(float(sg["start"]), span) + a, "end": min(float(sg["end"]), span) + a}
                        for sg in part.get("segments") or []]
        except (WorkerOffline, WorkerAuthError, WorkerModelMissing) as e:
            self.pool.mark(row["id"], "auth_failed" if isinstance(e, WorkerAuthError) else
                           "model_missing" if isinstance(e, WorkerModelMissing) else "offline", str(e))
            raise LiveError(503, "offline", str(e)) from e
        except WorkerBusy as e:
            raise LiveError(409, "busy", str(e)) from e
        except WorkerModelNotInstalled as e:
            raise LiveError(409, "model_missing", f"{DISPLAY[ran]} isn't downloaded on {row['name']}") from e
        except WorkerError as e:
            raise LiveError(502, "error", str(e)) from e
        finally:
            gate.release()
        took = time.monotonic() - t_start
        if not try_gate:                                   # the live delay shown to the owner is Live's own
            prev = self.rtt.get(s.model)
            self.rtt[s.model] = took if prev is None else prev + RTT_EMA * (took - prev)
        segs = clean_segments(sorted(raw, key=lambda x: x["start"]), max_end=dur)
        st = self.settings_fn()
        stereo = s.channels == 2
        if stereo:
            segs = [dict(x, speaker=lane.speaker) for x in segs]
        # chunk_end=None: every window "ends", and the chunk-end rule would drop real "Thanks everyone" lines
        flagged = apply_filters(segs, chunk_end=None, rms=rms, stereo=stereo, filler_on=bool(st["filler_filter"]),
                                call_rule_on=bool(st["filler_call_rule"]))
        kept = [x for x in flagged if not x["filtered"]]
        if len(kept) != len(flagged):
            log.info("live %s %s: filtered %d segment(s)", s.id, channel, len(flagged) - len(kept))
        return [{"start": round(t0 + x["start"], 3), "end": round(t0 + x["end"], 3), "text": x["text"]}
                for x in kept]


__all__ = ["LiveManager", "LiveError", "ChannelState", "trim_repeated_prefix", "GATE_RMS"]
