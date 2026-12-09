"""One short utterance -> text (P10 S1, docs/WYOMING-PLAN.md §3.4): the engine behind a Wyoming listener.

Mirrors the Live path (`live.LiveManager._transcribe_window`, not refactored): the worker is used through its
WorkerGate as *live* (never waits behind a batch chunk in flight -> LiveBusy), a silent utterance never reaches the
worker, and the result goes through the same segment cleaning and filler rules. There is no language detection:
`auto` without a language hint sends no language and no prompt (Whisper decides, and a Latin-only prompt cannot
push it into translating).

One deadline (`timeout_sec`) covers the whole request: the temp file, the worker choice (probe + gate) and the
call. The temp file is removed even when the request is cancelled mid-write (listener stopped).

Engines share one small interface (`Engine.transcribe(EngineRequest) -> EngineResult`). `ParakeetEngine` (P11 S3)
wraps the Whisper one: Turbo answers a language-free first pass (the language check), English goes to Parakeet,
anything else keeps Turbo's text; see its docstring.

Before its one worker call the engine asks `gpu_share.prepare_speech` to make room (BUG-7): a Home Assistant
chat model the listener's worker cannot fit next to is freed first, exactly as on the job and Live paths.

Never logs the text, the prompt or a worker's error message.
"""
import asyncio
import logging
import os
import re
import time
from dataclasses import dataclass, replace
from typing import Protocol

import numpy as np

from .audio import SAMPLE_RATE
from .channels import span_silent
from .fillers import apply_filters, is_filler_text, normalise
from .ids import ulid
from .models import (COHERE, PARAKEET, PROMPTABLE, TURBO_AR, TURBO_AR_FALLBACK, WORKER_IDS, check_fallback, models_capable, supports,
                     worker_id_for)
from .rules import clean_segments
from .vocabulary import BUDGET_CHARS, build_prompt
from .worker_client import (WorkerAuthError, WorkerBusy, WorkerError, WorkerModelMissing, WorkerModelNotInstalled,
                            WorkerOffline, WorkerTimeout, WorkerVramInsufficient)
from .workers import LiveBusy, is_cloud
from .wyoming import ERROR_TEXT

log = logging.getLogger(__name__)

MAX_UTTERANCE_SEC = 30
MIN_UTTERANCE_SEC = 0.3
ENGINE_TIMEOUT_SEC = 20
CONVERT_TIMEOUT_SEC = 10
MIN_RATE, MAX_RATE = 8000, 48000

ENGINE_CODES = ("offline", "busy", "model_missing", "timeout", "error", "bad_format",
                # stage MT (text-to-speech engines)
                "no_vram", "engine_unavailable", "text_too_long")
# Probe statuses that rule a worker out; `busy` is not one (the native worker reports busy while any call runs,
# so the gate decides: a batch chunk in flight -> skip, another live call -> wait).
UNUSABLE = ("offline", "auth_failed", "model_missing")


class EngineError(Exception):
    """A failed utterance. `.code` is the Wyoming `error` code; `.message` its fixed sentence from
    wyoming.ERROR_TEXT (never worker text)."""

    def __init__(self, code: str):
        if code not in ENGINE_CODES:
            code = "error"
        super().__init__(code)
        self.code = code
        self.message = ERROR_TEXT[code]


@dataclass
class AudioFormat:
    rate: int
    width: int
    channels: int

    @property
    def bytes_per_sec(self) -> int:
        return self.rate * self.width * self.channels

    @property
    def max_bytes(self) -> int:
        """Bytes in MAX_UTTERANCE_SEC of this format, whole frames only."""
        return MAX_UTTERANCE_SEC * self.bytes_per_sec

    def check(self) -> "AudioFormat":
        ok = all(isinstance(v, int) and not isinstance(v, bool) for v in (self.rate, self.width, self.channels)) \
            and self.width == 2 and self.channels in (1, 2) and MIN_RATE <= self.rate <= MAX_RATE
        if not ok:
            raise EngineError("bad_format")
        return self


@dataclass
class EngineRequest:
    pcm: np.ndarray                  # 16 kHz mono float32
    language: str | None             # "en" / "ar", None = Whisper decides
    model: str = "turbo"             # model key: "turbo" | "large-v3"
    worker_id: str | None = None     # None = the default worker
    vocabulary: bool = True
    fallback_model: str | None = None   # Parakeet listeners: "turbo" | "large-v3" (None = Turbo)
    # #70 far-field: `pcm` may be the enhanced audio. `raw_rms` = the RAW audio's 1-s RMS (the filler rules stay
    # calibrated on it); `speech` = farfield's verdict, which replaces the -44 dBFS pre-gate (None = the old gate).
    raw_rms: np.ndarray | None = None
    speech: bool | None = None
    boost_db: float = 0.0            # the gain farfield applied: a boosted clip gets Whisper's no-speech check


@dataclass
class EngineResult:
    text: str
    language: str | None
    engine: str = "whisper"
    model: str | None = None
    worker_id: str | None = None
    worker_name: str | None = None
    fallback_from: str | None = None  # the worker asked for, when another one answered
    audio_sec: float = 0.0
    latency_ms: int = 0
    silent: bool = False
    # P11 S3 (Parakeet routing); None / absent for a plain Whisper listener
    model_requested: str | None = None   # what the listener asked for ("parakeet-v2"); `model` answered
    fallback_reason: str | None = None   # "not_english" | "timeout" | "unavailable" when the fallback answered
    language_probability: float | None = None
    p_en: float | None = None            # the worker's P(en) for a language-free pass
    dropped: str | None = None           # #70: "no_speech" when Whisper's own no-speech check removed segments


class Engine(Protocol):
    async def transcribe(self, req: EngineRequest) -> EngineResult: ...


# ---------------------------------------------------------------- audio
async def to_mono16k(raw: bytes, fmt: AudioFormat) -> np.ndarray:
    """s16le PCM of `fmt` -> 16 kHz mono float32. 16000/2/1 is a numpy cast; anything else goes through ffmpeg
    (in the image), which downmixes and resamples."""
    fmt.check()
    frame = fmt.width * fmt.channels
    raw = raw[:len(raw) - len(raw) % frame]
    if not raw:
        return np.zeros(0, dtype=np.float32)
    if (fmt.rate, fmt.channels) == (SAMPLE_RATE, 1):
        return np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    proc = await asyncio.create_subprocess_exec(
        "ffmpeg", "-nostdin", "-hide_banner", "-v", "error", "-f", "s16le", "-ar", str(fmt.rate),
        "-ac", str(fmt.channels), "-i", "pipe:0", "-ac", "1", "-ar", str(SAMPLE_RATE), "-f", "f32le", "pipe:1",
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    try:
        out, _ = await asyncio.wait_for(proc.communicate(raw), CONVERT_TIMEOUT_SEC)
    except asyncio.TimeoutError:
        raise EngineError("error") from None
    finally:
        if proc.returncode is None:              # timed out or cancelled: never leave ffmpeg running
            try:
                proc.kill()
            except ProcessLookupError:
                pass
            await asyncio.shield(proc.wait())
    if proc.returncode != 0:
        log.warning("wyoming: audio conversion failed (ffmpeg exit %s)", proc.returncode)
        raise EngineError("error")
    out = out[:len(out) - len(out) % 4]
    return np.frombuffer(out, dtype="<f4").copy()


# #70: Whisper's own no-speech check on audio the far-field step boosted by at least this much. The boost can lift a
# TV or a piece of music into Whisper's hearing, where it answers a stock phrase ("Thank you.", "شكرا", "موسيقى").
# A segment is dropped when the model's own no_speech_prob is
#   - above HALLUC_NO_SPEECH_HARD: it is sure there is no speech, whatever it printed; or
#   - above HALLUC_NO_SPEECH (Whisper's default threshold) AND the text is one of those stock phrases.
# Thresholds from the QA corpus (664 speech clips in every condition, 245 boosted segments; 30 boosted TV/music
# segments): speech reaches no_speech_prob 0.75 (only at -35 dB attenuation + 24 dB gain, 0.66 for far-field
# clips) and never a stock phrase; every TV/music segment is above 0.66 and is a stock phrase. avg_logprob is not
# used (and an answer that is only an interjection or a stretched letter is dropped whatever its score: turbo-ar
# answers "آه." / "آآآآ" to TV with scores under the bar): Arabic hallucinations sit at -0.5..-0.7 while real speech reaches -0.94, so it cannot separate them.
HALLUC_MIN_BOOST_DB = 6.0
HALLUC_NO_SPEECH = 0.6
HALLUC_NO_SPEECH_HARD = 0.8
HALLUC_PHRASES = {"شكرا", "شكرا لكم", "موسيقى", "الموسيقى", "music", "thanks", "thank you", "bye"}


_LATIN_INTERJECTION = re.compile(r"(?:a+h+|o+h+|h+m+|m+|u+h+|u+m+|e+h+|h+a+h*)")      # ah / ahh / oh / hmm / mmm / uh / um / ha
_ARABIC_INTERJECTION = re.compile(r"[اهء]+")          # آه / اه / ههه / اااا (after normalise(): alef variants are one letter)


def is_interjection(text: str) -> bool:
    """True when the answer is only a sigh or a stretched letter: "آه." / "آآآآآآ." / "hmm" / "mmm" / "aaaa".
    A real command is never only that (an interjection next to real words, "اه شغل النور", is not matched)."""
    t = normalise(text)
    tokens = t.split()
    if not tokens:
        return False
    return all(_ARABIC_INTERJECTION.fullmatch(w) or _LATIN_INTERJECTION.fullmatch(w) or re.fullmatch(r"(.)\1{2,}", w)
               for w in tokens)


def hallucinated(seg: dict) -> bool:
    text = str(seg.get("text", ""))
    if is_interjection(text):
        return True                        # on a boosted clip, whatever the score (turbo-ar scores these low)
    nsp = seg.get("no_speech_prob")
    if not isinstance(nsp, (int, float)):
        return False                       # a worker that sends no scores: nothing to judge by
    if nsp > HALLUC_NO_SPEECH_HARD:
        return True
    return nsp > HALLUC_NO_SPEECH and (normalise(text) in HALLUC_PHRASES or is_filler_text(text))


def _silent(req: EngineRequest, rms: np.ndarray | None, dur: float, pcm: np.ndarray | None = None) -> bool:
    """The pre-gate: farfield's verdict when the request carries one (#70), else the 1-s -44 dBFS rule."""
    if req.speech is not None:
        return not req.speech
    return span_silent(rms if rms is not None else rms_seconds(pcm), 0.0, dur)


def rms_seconds(a: np.ndarray) -> np.ndarray:
    """1-s RMS windows (the last partial second included), as live._rms_seconds."""
    n = -(-len(a) // SAMPLE_RATE)
    out = np.zeros(n, dtype=np.float32)
    for i in range(n):
        blk = a[i * SAMPLE_RATE:(i + 1) * SAMPLE_RATE]
        out[i] = float(np.sqrt(np.mean(blk.astype(np.float64) ** 2))) if blk.size else 0.0
    return out


# ---------------------------------------------------------------- Whisper
class WhisperEngine:
    """Whisper on the app's workers (native MLX or the CUDA worker), one live call per utterance."""

    def __init__(self, pool, settings_fn, vocabulary, tmp_dir: str, *, timeout_sec: float = ENGINE_TIMEOUT_SEC,
                 gpu_share=None):
        self.pool = pool                 # workers.WorkerPool
        self.settings_fn = settings_fn   # -> runtime settings (filler_filter, filler_call_rule)
        self.vocabulary = vocabulary     # vocabulary.Vocabulary | None
        self.tmp_dir = tmp_dir
        self.timeout_sec = timeout_sec
        self.gpu_share = gpu_share       # BUG-7: the speech-side GPU decision (None in tests that do not need it)

    async def transcribe(self, req: EngineRequest, *, timeout_sec: float | None = None) -> EngineResult:
        """`timeout_sec` overrides the engine's deadline for this one call (Parakeet routing shares one budget)."""
        t0 = time.monotonic()
        pcm = np.asarray(req.pcm, dtype=np.float32)[:MAX_UTTERANCE_SEC * SAMPLE_RATE]
        dur = len(pcm) / SAMPLE_RATE
        rms = req.raw_rms[:max(1, int(np.ceil(dur)))] if req.raw_rms is not None else rms_seconds(pcm)
        if dur < MIN_UTTERANCE_SEC or _silent(req, rms, dur):
            return EngineResult(text="", language=req.language, model=req.model, audio_sec=round(dur, 3),
                                latency_ms=self._ms(t0), silent=True)
        path = os.path.join(self.tmp_dir, f"wy-{ulid()}.f32")
        prompt = self._prompt(req)
        run, fallback_reason = req, None          # #68: what really runs (the dialect Turbo may not be downloaded yet)
        write = asyncio.ensure_future(asyncio.to_thread(self._write, path, pcm))
        try:
            async with asyncio.timeout(self.timeout_sec if timeout_sec is None else timeout_sec):
                try:
                    await asyncio.shield(write)      # a cancel here leaves the thread writing: see _cleanup
                except OSError as e:                 # disk full, tmp dir gone, ...: callers only see EngineError
                    raise EngineError("error") from e
                row, gate, fallback_from = await self._acquire(req.worker_id)
                try:
                    run, fallback_reason = await self._resolve_turbo_ar(row, req)
                    if run is not req:
                        prompt = self._prompt(run)         # Large-v3 answering takes the Dictionary again
                    # BUG-7: a voice command is a third transcription path — the same speech-side decision
                    # before this worker loads the model (Home Assistant keeps its chat model resident).
                    await self._make_room(row, run, dur)
                    out = await self._call(row, path, run, prompt, dur)
                finally:
                    gate.release()
        except TimeoutError as e:
            raise EngineError("timeout") from e
        finally:
            self._cleanup(write, path)
        raw_segs, dropped = list(out.get("segments") or []), None
        if req.boost_db >= HALLUC_MIN_BOOST_DB and run.model != PARAKEET:
            kept = [x for x in raw_segs if not hallucinated(x)]
            dropped = "no_speech" if len(kept) < len(raw_segs) else None
            raw_segs = kept
        text = self._text(raw_segs, dur, rms, tidy=req.model == PARAKEET)
        echo = bool(text) and is_prompt_echo(text, prompt)
        if echo:
            text = ""
        language = req.language or (out.get("language") if isinstance(out.get("language"), str) else None)
        prob = out.get("language_probability")
        probs = out.get("language_probs") if isinstance(out.get("language_probs"), dict) else {}
        p_en = probs.get("en")
        if p_en is None and language == "en" and isinstance(prob, (int, float)) and not isinstance(prob, bool):
            p_en = prob                                  # a worker that sends only the top language's probability
        return EngineResult(text=text, language=language, model=run.model, worker_id=row["id"],
                            worker_name=row["name"], fallback_from=fallback_from, audio_sec=round(dur, 3),
                            latency_ms=self._ms(t0), silent=echo or (dropped is not None and not text),
                            model_requested=req.model if fallback_reason else None, fallback_reason=fallback_reason,
                            dropped=dropped,
                            language_probability=float(prob) if isinstance(prob, (int, float))
                            and not isinstance(prob, bool) else None,
                            p_en=float(p_en) if isinstance(p_en, (int, float)) and not isinstance(p_en, bool)
                            else None)

    async def _resolve_turbo_ar(self, row, req: EngineRequest) -> tuple[EngineRequest, str | None]:
        """#68 (68b4 A): a listener on the dialect Turbo whose model is not downloaded on this worker is answered by
        Large-v3 (`fallback_reason: "not_downloaded"`) instead of `engine_unavailable`. Only when the worker lists the row
        (it can run it once downloaded); a worker that never can keeps refusing in `_call`. An unknown answer (offline,
        no list) tries the dialect Turbo."""
        if req.model != TURBO_AR or not supports(row, TURBO_AR):
            return req, None
        if await self.pool.model_installed(row, WORKER_IDS[TURBO_AR]) is False:
            return replace(req, model=TURBO_AR_FALLBACK), "not_downloaded"
        return req, None

    async def turbo_ar_state(self, worker_id: str | None = None) -> tuple[bool, str | None, bool]:
        """(ready, reason, fallback_ready) for the listener card: is the dialect Turbo usable on this listener's
        worker? Reason `offline`, `not_supported` (a native Mac worker, a plain server, a cloud worker), `addon_missing`
        (a model-managing worker that does not list the row: a worker from before #68), `not_downloaded` (listed,
        not on disk: Large-v3 answers meanwhile). `fallback_ready` is false only when Large-v3 is known not installed."""
        row = self.pool.target(worker_id)
        if row is not None and is_cloud(row):
            row = self.pool.store.default()
        if row is None:
            return False, "offline", False
        probe = await self.pool.probe(row)
        if probe.get("status") in ("offline", "auth_failed"):
            return False, "offline", False
        fb_ready = await self.pool.model_installed(row, worker_id_for(row, TURBO_AR_FALLBACK)) is not False
        if not (probe.get("models_capable") or models_capable(row)) or row["kind"] == "native":
            return False, "not_supported", fb_ready
        listed = probe.get("models") or (probe.get("health") or {}).get("models") or []
        entry = next((m for m in listed if m.get("id") == WORKER_IDS[TURBO_AR]), None)
        if entry is None:
            return False, "addon_missing", fb_ready
        return (True, None, fb_ready) if entry.get("present") else (False, "not_downloaded", fb_ready)

    def _cleanup(self, write: asyncio.Future, path: str) -> None:
        """Remove the temp file now, or, while the write thread still runs (cancelled mid-write), as soon as it
        ends. Synchronous, so a cancellation cannot interrupt it."""
        if write.done():
            if not write.cancelled():
                write.exception()                    # retrieved (already raised to the caller if it failed)
            self._remove(path)
            return

        def done(f: asyncio.Future) -> None:
            if not f.cancelled():
                f.exception()
            self._remove(path)

        write.add_done_callback(done)

    # --- worker choice (as WorkerPool.pick, but live: never waits behind a batch chunk) ---
    def _candidates(self, worker_id: str | None) -> list:
        target = self.pool.target(worker_id)
        if target is not None and is_cloud(target):      # utterances (Wyoming, dictation) are always local
            target = self.pool.store.default()
        if target is None:
            return []
        rows = [target]
        if self.pool.store.routing()["fallback"] == "next_ready":
            rows += [r for r in self.pool.store.rows()
                     if r["enabled"] and r["id"] != target["id"] and not is_cloud(r)]   # never fall back to cloud
        return rows

    async def _acquire(self, worker_id: str | None):
        """(row, gate, fallback_from) with the gate held as live. A row is skipped when its gate holds a batch
        chunk or its probe says offline / auth_failed / model_missing; a probe `busy` is usable (the gate waits
        behind another live call, within the request's deadline). No usable row -> offline; rows exist but all
        are busy with a batch chunk -> busy (immediately, no waiting)."""
        rows = self._candidates(worker_id)
        if not rows:
            raise EngineError("offline")
        target, busy = rows[0], False
        for row in rows:
            gate = self.pool.gate(row["id"])
            if gate.busy_with_batch:
                busy = True
                continue
            if (await self.pool.probe(row))["status"] in UNUSABLE:
                continue
            try:
                await gate.acquire_live()
            except LiveBusy:
                busy = True
                continue
            if row["id"] != target["id"]:
                log.info("wyoming: %s unavailable, using %s", target["name"], row["name"])
            return row, gate, (target["id"] if row["id"] != target["id"] else None)
        raise EngineError("busy" if busy else "offline")

    def _prompt(self, req: EngineRequest) -> str:
        """No language (auto without a hint) -> no prompt. Otherwise the owner's vocabulary terms, composed as Live
        and jobs do (vocabulary.plan): the Arabic lead-in is decided on the user's prompt alone, which a listener
        does not have, so an empty prompt with Latin-only terms gets no lead-in."""
        if not req.language or not PROMPTABLE.get(req.model, True):     # Parakeet and turbo-ar take no word list
            return ""
        terms, budget = [], BUDGET_CHARS
        if req.vocabulary and self.vocabulary is not None:
            terms, budget = self.vocabulary.terms(), self.vocabulary.budget()
        return build_prompt("", terms, req.language, budget)[0]

    async def _make_room(self, row, req: EngineRequest, dur: float,
                         short_by: tuple[int | None, int | None] | None = None) -> None:
        """BUG-7: the speech-side GPU decision the job and Live paths make, before this worker loads the model.

        Best effort, never a reason to fail the utterance: `prepare_speech` is bounded (`SPEECH_LOCK_TIMEOUT_SEC`,
        so a clean-up's load never delays a voice command), only frees `may_unload` models by instance id, and
        swallows its own failures; the guard here covers one injected by a caller or added later. The request's own
        `timeout_sec` still bounds the whole utterance."""
        if self.gpu_share is None:
            return
        try:
            await self.gpu_share.prepare_speech(worker_id=row["id"], model_id=worker_id_for(row, req.model),
                                                task="wyoming", audio_s=dur, short_by=short_by)
        except Exception:
            log.warning("wyoming: the speech-side decision failed — transcribing anyway", exc_info=True)

    async def _call(self, row, path: str, req: EngineRequest, prompt: str, dur: float) -> dict:
        """One worker call; the caller's deadline (`timeout_sec`) bounds it."""
        if req.model in (PARAKEET, TURBO_AR, COHERE) and not supports(row, req.model):    # never silently run another model
            raise EngineError("engine_unavailable")
        client = self.pool.client(row)
        model = worker_id_for(row, req.model)
        try:
            try:
                out = await client.transcribe(path, req.language, prompt, dur, model=model)
            except WorkerVramInsufficient as first:
                # BUG-11: a 507 is retried once after freeing what GPU sharing allows (the make-room is capped
                # well under the utterance deadline, which still bounds the whole call)
                log.warning("wyoming: %s is short of GPU memory (need %s MB, %s MB free) — freeing and retrying once",
                            row["name"], first.need_mb, first.free_mb)
                await self._make_room(row, req, dur, short_by=(first.need_mb, first.free_mb))
                out = await client.transcribe(path, req.language, prompt, dur, model=model)
        except WorkerTimeout as e:
            raise EngineError("timeout") from e
        except WorkerVramInsufficient as e:
            raise EngineError("no_vram") from e
        except (WorkerOffline, WorkerAuthError, WorkerModelMissing) as e:
            self.pool.mark(row["id"], "auth_failed" if isinstance(e, WorkerAuthError) else
                           "model_missing" if isinstance(e, WorkerModelMissing) else "offline", str(e))
            raise EngineError("offline") from e
        except WorkerBusy as e:
            raise EngineError("busy") from e
        except WorkerModelNotInstalled as e:
            raise EngineError("model_missing") from e
        except WorkerError as e:
            raise EngineError("error") from e
        return out if isinstance(out, dict) else {}

    def _text(self, raw: list[dict], dur: float, rms: np.ndarray, tidy: bool = False) -> str:
        """`tidy` (Parakeet answers only) drops a stray mid-sentence period between segments; Whisper's text is joined as is."""
        segs = clean_segments(sorted(raw, key=lambda x: float(x["start"])), max_end=dur)
        st = self.settings_fn()
        flagged = apply_filters(segs, chunk_end=None, rms=rms, stereo=False,
                                filler_on=bool(st.get("filler_filter", True)),
                                call_rule_on=bool(st.get("filler_call_rule", True)))
        texts = [x["text"].strip() for x in flagged if not x["filtered"] and x["text"].strip()]
        return join_segments(texts) if tidy else " ".join(texts).strip()

    def has_terms(self, req: EngineRequest) -> bool:
        """True when this request would send the owner's Dictionary terms (listener's Dictionary on and non-empty)."""
        return bool(req.vocabulary and self.vocabulary is not None and self.vocabulary.terms())

    @staticmethod
    def _write(path: str, a: np.ndarray) -> None:
        a.astype("<f4").tofile(path)

    @staticmethod
    def _remove(path: str) -> None:
        try:
            os.remove(path)
        except FileNotFoundError:
            pass

    @staticmethod
    def _ms(t0: float) -> int:
        return round((time.monotonic() - t0) * 1000)


# ---------------------------------------------------------------- Parakeet routing (P11 S3)
PARAKEET_TIMEOUT_SEC = 6          # Parakeet's own deadline for one command (inside the 20 s budget)
PARAKEET_COLD_SEC = 10            # ... when the worker reports Parakeet not loaded (first command after idle)
# Parakeet failures that leave Turbo's first-pass text as the answer; `timeout` is its own fallback_reason.
PARAKEET_FALLBACK_CODES = ("timeout", "model_missing", "busy", "offline", "no_vram", "engine_unavailable", "error")


class ParakeetEngine:
    """A Home Assistant English command on Parakeet v2 with Whisper as the safety net (plan: P11 "HA command").

    The listener is English only, so there is no language check (owner, 1 Nov: Turbo check + Parakeet cost p50 0.92 s
    against 0.37 s for Turbo alone). A silent / too-short command answers empty from the first call, without a worker.
    1. Parakeet runs directly (language en, no prompt) for min(deadline, what is left of the budget): 6 s, or
       PARAKEET_COLD_SEC (10 s) when the worker's /health says Parakeet is not loaded (the first command after idle).
    2. Timeout -> Whisper (the listener's fallback model) with language en and the Dictionary prompt when the listener has
       terms, `fallback_reason` timeout. Not installed / busy / offline / 507 / any other failure -> the same with
       `unavailable`. A Whisper failure on the fallback is the command's error.
    3. The fallback model not installed -> Parakeet gets the rest of the budget and its failure is the command's error.

    One budget (`budget_sec`) covers the whole command. The result's `model` is the model that answered and
    `model_requested` the listener's. There is no `not_english` path and no language probability."""

    def __init__(self, whisper: WhisperEngine, *, budget_sec: float = ENGINE_TIMEOUT_SEC,
                 parakeet_sec: float = PARAKEET_TIMEOUT_SEC, cold_sec: float = PARAKEET_COLD_SEC):
        self.whisper = whisper
        self.budget_sec = budget_sec
        self.parakeet_sec = parakeet_sec
        self.cold_sec = cold_sec

    async def transcribe(self, req: EngineRequest) -> EngineResult:
        t0 = time.monotonic()
        fb = check_fallback(req.fallback_model, "turbo")
        pk = replace(req, model=PARAKEET, language="en", vocabulary=False)
        pcm = np.asarray(req.pcm, dtype=np.float32)[:MAX_UTTERANCE_SEC * SAMPLE_RATE]
        dur = len(pcm) / SAMPLE_RATE
        if dur < MIN_UTTERANCE_SEC or _silent(req, None, dur, pcm):
            return self._done(await self.whisper.transcribe(pk, timeout_sec=self.budget_sec), t0, None)   # no probe
        if await self._fallback_missing(req.worker_id, fb):
            return self._done(await self.whisper.transcribe(pk, timeout_sec=self._left(t0)), t0, None)
        wait = min(await self._deadline(req.worker_id), self._left(t0))
        reason = "timeout"
        if wait > 0:
            try:
                return self._done(await self.whisper.transcribe(pk, timeout_sec=wait), t0, None)
            except EngineError as e:
                if e.code not in PARAKEET_FALLBACK_CODES:
                    raise
                log.info("wyoming: Parakeet did not answer (%s) - using %s", e.code, fb)
                reason = "timeout" if e.code == "timeout" else "unavailable"
        out = await self.whisper.transcribe(replace(req, model=fb, language="en"),
                                            timeout_sec=max(self._left(t0), 1.0))
        return self._done(out, t0, reason)

    async def _deadline(self, worker_id: str | None) -> float:
        """6 s, or 10 s when the worker says Parakeet is not resident (a cold load after idle)."""
        try:
            pool = self.whisper.pool
            row = pool.target(worker_id)
            probe = await pool.probe(row) if row is not None else {}
            listed = probe.get("models") or (probe.get("health") or {}).get("models") or []
            entry = next((m for m in listed if m.get("id") == WORKER_IDS[PARAKEET]), None)
            return self.cold_sec if entry is not None and entry.get("loaded") is False else self.parakeet_sec
        except Exception:                                   # noqa: BLE001 - a hint only
            return self.parakeet_sec

    async def state(self, worker_id: str | None = None, fallback: str | None = None) -> tuple[bool, str | None, bool]:
        """(ready, reason, fallback_ready) for the listener card: is Parakeet usable on this listener's worker? Reason
        `offline` (no answer), `not_supported` (a plain server), `addon_missing` (a CUDA or native worker whose
        /health lists no Parakeet at all: an older worker), `model_missing` (listed, not downloaded). The fallback is
        ready unless its model is known not to be installed. A fallback that is ready keeps the listener amber."""
        pool = self.whisper.pool
        row = pool.target(worker_id)
        if row is None:
            return False, "offline", False
        probe = await pool.probe(row)
        if probe.get("status") in ("offline", "auth_failed"):
            return False, "offline", False
        fb = check_fallback(fallback, "turbo")
        fb_ready = await pool.model_installed(row, worker_id_for(row, fb)) is not False
        capable = bool(probe.get("models_capable") or models_capable(row))
        if not capable:
            return False, "not_supported", fb_ready
        listed = probe.get("models") or (probe.get("health") or {}).get("models") or []
        entry = next((m for m in listed if m.get("id") == WORKER_IDS[PARAKEET]), None)
        if entry is None:
            return False, "addon_missing", fb_ready
        return (True, None, fb_ready) if entry.get("present") else (False, "model_missing", fb_ready)

    async def _fallback_missing(self, worker_id: str | None, fb: str) -> bool:
        pool = self.whisper.pool
        row = pool.target(worker_id)
        return row is not None and await pool.model_installed(row, worker_id_for(row, fb)) is False

    def _left(self, t0: float) -> float:
        return self.budget_sec - (time.monotonic() - t0)

    @staticmethod
    def _done(res: EngineResult, t0: float, reason: str | None) -> EngineResult:
        return replace(res, model_requested=PARAKEET, fallback_reason=reason,
                       latency_ms=round((time.monotonic() - t0) * 1000))


def join_segments(texts: list[str]) -> str:
    """Segments joined with a space. Parakeet may end a segment with "." in the middle of a sentence ("Set the
    thermostat. to 21 degrees."): a single trailing period before a segment that starts lowercase is dropped."""
    out = ""
    for t in texts:
        if out and out.endswith(".") and not out.endswith("..") and t[:1].islower():
            out = out[:-1]
        out = f"{out} {t}" if out else t
    return out.strip()


_WORDS_RE = re.compile(r"[^\w]+", re.UNICODE)


def _norm(s: str) -> str:
    return " ".join(_WORDS_RE.sub(" ", s.casefold()).split())


def is_prompt_echo(text: str, prompt: str) -> bool:
    """Whisper sometimes answers a short or quiet utterance with its prompt (or a piece of it). True when the
    cleaned text, case-insensitive and ignoring punctuation, equals the prompt or is a whole-word run inside it."""
    t, p = _norm(text), _norm(prompt or "")
    return bool(t) and bool(p) and f" {t} " in f" {p} "


__all__ = ["MAX_UTTERANCE_SEC", "MIN_UTTERANCE_SEC", "ENGINE_TIMEOUT_SEC", "EngineError", "AudioFormat",
           "EngineRequest", "EngineResult", "Engine", "to_mono16k", "WhisperEngine", "ParakeetEngine",
           "is_prompt_echo"]
