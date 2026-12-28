"""Text-to-speech runtime (stage MT, B3): LFM3-Audio served by a supervised `llama-server` child.

Two locks, on purpose:

- **`gpu`** is the worker's existing `_model_lock` (the one Whisper and the text model share). It is held
  **only** while this runtime decides whether the card has room and starts the child — the seconds a load
  takes. A sentence being spoken never holds it, so a transcription is not queued behind speech.
- **`_speak`** is this runtime's own lock. It serialises `speak()` (llama-server runs with `-np 1`, one slot)
  and every lifecycle change of the child (load, unload, delete, idle unload), so the child is never stopped
  under a stream that is still reading from it.

Lock order is always `_speak` → `gpu`. Code that already holds `gpu` (the transcription's VRAM pre-flight)
only ever *tries* `_speak` (`evict_if_idle`), so the two can never deadlock.

VRAM: a load needs `vram_mb + 300` MB free. When it is short, the idle built-in text model is dropped (the
`evict_text` callback, the same move a transcription makes); Whisper is **never** evicted for speech. Still
short → `VRAMInsufficient` (507). A card whose free memory cannot be read is loaded anyway: unlike the text
model, an allocation failure here kills the child, not the worker, and is reported as 502.

Restarts: the restart delay is slept **before** the GPU lock is taken (`LlamaServer.backoff()`), so a crashing
child never queues a transcription behind its backoff. The ready wait (`TTS_READY_TIMEOUT_S`, default 60 s)
does hold the GPU lock: the child is allocating VRAM then. `shutdown()` aborts a start in either phase.

Failures: the crash history (`llamaserver.FailureLog`) belongs to this runtime, not to one supervisor, so an
idle unload, a model switch or an eviction neither hides a `failed` state nor resets the restart budget. Only
the owner's explicit unload (or delete) clears it.

Privacy: the input text is sent to the child and nowhere else. It is never logged (errors are logged by type
only), and the child's own output is drained and dropped once it is ready (`llamaserver.py`).
"""
import contextlib
import http.client
import json
import logging
import os
import signal
import socket
import struct
import threading
import time
import weakref

import llamaserver
import ttsmodels
from llamaserver import ChildFailed, ChildTimeout
from modelcache import VRAMInsufficient

log = logging.getLogger("asr-api.ttsruntime")

DEFAULT_BINARY = "/opt/llama/llama-server"
DEFAULT_PORT = 10480
CTX = 8192
MAX_CHARS = 600
DEFAULT_SEED = 424242            # the seed L1c measured (deterministic per seed)
SEED_MAX = 2 ** 31 - 1
SAMPLE_RATE = 24000
CHANNELS = 1
BITS = 16
READ_TIMEOUT_S = 120.0           # one slow sentence, not a stalled child forever
HEADER_MAX_BYTES = 64 * 1024     # a WAV header with a LIST chunk is ~100 bytes; refuse anything absurd
CHUNK = 8192
READY_TIMEOUT_S = 60.0           # `TTS_READY_TIMEOUT_S`: the child's model load, GPU lock held
WAVE_FORMAT_PCM = 1
WAVE_FORMAT_EXTENSIBLE = 0xFFFE
# KSDATAFORMAT_SUBTYPE_PCM: {00000001-0000-0010-8000-00aa00389b71}, as stored little-endian in a WAV file.
_SUBFORMAT_PCM = bytes.fromhex("0100000000001000800000aa00389b71")


class TtsError(RuntimeError):
    """Base for the errors the routes map to a status."""


class TtsNotSupported(TtsError):
    """This image has no llama-server binary (HTTP 503 `not_supported`)."""


class TtsModelMissing(TtsError):
    """The weights are not on disk (HTTP 404 on load, 409 on speak: `model_missing`)."""


class TtsBusy(TtsError):
    """The GPU or the TTS slot stayed busy past the wait (HTTP 409 `busy`)."""


class TtsBadRequest(ValueError):
    """A request field is wrong: `code` + `status` (400 / 413 / 422) and a message that never echoes text."""

    def __init__(self, code: str, message: str, status: int = 422):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


class TtsBadAudio(ChildFailed):
    """The child answered something that is not 24 kHz mono 16-bit WAV (HTTP 502)."""


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        return float(raw)
    except ValueError:
        log.warning("%s=%r is not a number; using %g", name, raw, default)
        return default


def _env_int(name: str, default: int) -> int:
    return int(_env_float(name, float(default)))


def validate(text, voice, lang, seed, model_id=None) -> tuple[str, str, str, int, str]:
    """`(text, voice, lang, seed, model_id)` or `TtsBadRequest`. The text is never put in a message."""
    resolved = ttsmodels.resolve(model_id)
    if resolved is None:
        raise TtsBadRequest("unknown_model", f"unknown tts model; known: {', '.join(ttsmodels.ids())}", 400)
    known = ttsmodels.get(resolved)
    if not isinstance(text, str) or not text.strip():
        raise TtsBadRequest("empty_text", "text must be a non-empty string")
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        # A lone surrogate (a broken client's half of an emoji) cannot be sent to the child as JSON UTF-8.
        raise TtsBadRequest("invalid_text", "text must be valid Unicode (it contains an unpaired surrogate)") \
            from None
    max_chars = _env_int("TTS_MAX_CHARS", MAX_CHARS)
    if len(text) > max_chars:
        raise TtsBadRequest("text_too_long", f"text is {len(text)} characters; the limit is {max_chars}", 413)
    if voice not in known.voices:
        raise TtsBadRequest("unknown_voice", f"voice must be one of {', '.join(known.voices)}")
    if lang not in known.languages:
        raise TtsBadRequest("unknown_lang", f"lang must be one of {', '.join(known.languages)}")
    if seed is None:
        seed = DEFAULT_SEED
    if isinstance(seed, bool) or not isinstance(seed, int) or not 0 <= seed <= SEED_MAX:
        raise TtsBadRequest("invalid_seed", f"seed must be an integer between 0 and {SEED_MAX}")
    return text, voice, lang, seed, resolved


def _read_exact(resp, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        part = resp.read(n - len(buf))
        if not part:
            break
        buf.extend(part)
    return bytes(buf)


def read_wav_header(resp) -> None:
    """Consume a RIFF/WAVE header up to (and including) the `data` chunk id + size, and check the format.

    The `data` size (and RIFF size) of a **streamed** response is bogus (L1c), so neither is trusted: the PCM
    simply runs until the connection ends. `fmt ` must say PCM 24000 Hz, 1 channel, 16 bits.
    """
    head = _read_exact(resp, 12)
    if len(head) != 12 or head[:4] != b"RIFF" or head[8:12] != b"WAVE":
        raise TtsBadAudio("the TTS child did not answer with a WAV stream")
    consumed = 12
    fmt = None
    while True:
        chunk = _read_exact(resp, 8)
        if len(chunk) != 8:
            raise TtsBadAudio("the TTS child's WAV stream ended inside its header")
        cid, size = chunk[:4], struct.unpack("<I", chunk[4:])[0]
        consumed += 8
        if cid == b"data":
            break
        body_len = size + (size & 1)
        consumed += body_len
        if consumed > HEADER_MAX_BYTES:
            raise TtsBadAudio("the TTS child's WAV header is too large")
        body = _read_exact(resp, body_len)
        if len(body) != body_len:
            raise TtsBadAudio("the TTS child's WAV stream ended inside its header")
        if cid == b"fmt ":
            if size < 16:
                raise TtsBadAudio("the TTS child's WAV format chunk is malformed")
            fmt = struct.unpack("<HHIIHH", body[:16])
            if fmt[0] == WAVE_FORMAT_EXTENSIBLE:
                # cbSize, valid bits, channel mask, then the 16-byte sub-format GUID that says what it really is.
                if size < 40 or body[24:40] != _SUBFORMAT_PCM:
                    raise TtsBadAudio("the TTS child's WAV stream is not PCM")
    if fmt is None:
        raise TtsBadAudio("the TTS child's WAV stream has no format chunk")
    audio_format, channels, rate, _byte_rate, _align, bits = fmt
    if audio_format not in (WAVE_FORMAT_PCM, WAVE_FORMAT_EXTENSIBLE):
        raise TtsBadAudio("the TTS child's WAV stream is not PCM")
    if (rate, channels, bits) != (SAMPLE_RATE, CHANNELS, BITS):
        raise TtsBadAudio(f"the TTS child answered {rate} Hz / {channels} ch / {bits} bit, "
                          f"expected {SAMPLE_RATE} / {CHANNELS} / {BITS}")


class TtsStream:
    """Iterator over raw PCM (s16le, 24 kHz, mono) from one `/tts` response. Always even-length chunks.

    `close()` is idempotent and safe from another thread: it shuts the socket down (which wakes a blocked
    read) and releases the TTS slot exactly once. A stream that ends early is logged by exception type only.
    A stream dropped without `close()` (a caller bug) is closed when it is collected, so the slot is not lost.
    `evicted_text` says whether *this* request dropped the idle text model to make room.
    """

    sample_rate = SAMPLE_RATE

    def __init__(self, conn, resp, on_close, on_error=None, evicted_text=False):
        self._conn, self._resp = conn, resp
        self._on_close, self._on_error = on_close, on_error
        self._carry = b""
        self._done = False
        self._lock = threading.Lock()
        self.bytes = 0
        self.evicted_text = bool(evicted_text)
        # The finalizer holds the pieces, never `self`, so it does not keep the stream alive.
        self._finalizer = weakref.finalize(self, TtsStream._release, conn, on_close)
        self._finalizer.atexit = False

    def __iter__(self):
        return self

    def __next__(self) -> bytes:
        while True:
            if self._done:
                raise StopIteration
            try:
                read1 = getattr(self._resp, "read1", None)
                data = read1(CHUNK) if read1 else self._resp.read(CHUNK)
            except Exception as exc:  # noqa: BLE001 - a cut stream ends the audio; never raise into the server
                if not self._done:
                    log.warning("tts stream ended early: %s", type(exc).__name__)
                    if self._on_error:
                        self._on_error()
                self.close()
                raise StopIteration from None
            if not data:
                self.close()
                raise StopIteration
            data = self._carry + data
            even = len(data) & ~1
            self._carry = data[even:]
            if even:
                self.bytes += even
                return data[:even]

    def close(self) -> None:
        with self._lock:
            if self._done:
                return
            self._done = True
        self._finalizer.detach()
        sock = getattr(self._conn, "sock", None)
        if sock is not None:
            with contextlib.suppress(OSError):
                sock.shutdown(socket.SHUT_RDWR)
        with contextlib.suppress(Exception):
            self._conn.close()
        self._on_close()

    @staticmethod
    def _release(conn, on_close) -> None:
        """The `weakref.finalize` path: a stream garbage-collected unclosed still gives the slot back."""
        log.warning("tts stream was dropped without close(); releasing the slot")
        with contextlib.suppress(Exception):
            conn.close()
        on_close()


_FROM_ENV = object()                      # `idle_unload_min` not given: read TTS_IDLE_UNLOAD_MIN (None = never)


def _minutes(value) -> float | None:
    """None or <= 0 → None ("never"); otherwise the minutes as a float."""
    if value is None:
        return None
    value = float(value)
    return None if value <= 0 else value


class TtsRuntime:
    def __init__(self, gpu_lock: threading.Lock, idle_unload_min=_FROM_ENV, binary: str | None = None,
                 port: int | None = None, free_mb=None, evict_text=None, evict_speech=None, holders=None,
                 ready_timeout_s: float | None = None, wait_s: float | None = None,
                 server_factory=None):
        self.gpu = gpu_lock
        # Minutes, or None for "never" (MI): no idle timer, but Whisper, the text model or LM Studio may still stop
        # an idle child when they need the card (owner Q1 = A) — never one that is speaking.
        self.idle_unload_min = _minutes(_env_float("TTS_IDLE_UNLOAD_MIN", 30.0) if idle_unload_min is _FROM_ENV
                                        else idle_unload_min)
        self._clock = time.monotonic              # idle comparisons; a test may swap in a fake clock
        self._wall = time.time                    # display only (`last_used_at`)
        self._used_wall: float | None = None
        self.speaking = False                     # a sentence is streaming (hint for /health; `_speak` guarantees)
        self.binary = binary or os.environ.get("LLAMA_SERVER_BIN") or DEFAULT_BINARY
        self.port = int(port or _env_int("LLAMA_TTS_PORT", DEFAULT_PORT))
        self._free_mb = free_mb or (lambda: None)
        self._evict_text = evict_text or (lambda: False)
        # 2026-10-30: the owner's pipeline (voice → STT → answer → TTS) needs the speech model to step aside too;
        # on 8 GB the TTS child never fits beside a resident large Whisper model, and refusing the sentence is worse than the
        # next dictation's reload.
        self._evict_speech = evict_speech or (lambda: False)
        self._holders = holders or (lambda: [])
        self.ready_timeout_s = float(ready_timeout_s if ready_timeout_s is not None
                                     else _env_float("TTS_READY_TIMEOUT_S", READY_TIMEOUT_S))
        self.wait_s = float(wait_s if wait_s is not None else _env_float("TTS_WAIT_S", 60.0))
        self._factory = server_factory or self._make_server
        self._speak = threading.Lock()
        self._meta = threading.Lock()
        self._server: llamaserver.LlamaServer | None = None
        self._model_id: str | None = None
        self._used: float | None = None
        self._history = llamaserver.FailureLog()  # survives every supervisor this runtime replaces (W5)
        self._closed = False                      # set by shutdown(): no new child after that
        self._orphans: list[int] = []             # cached /proc scan (see orphan_pids)
        self._orphans_at = 0.0

    # ---------------------------------------------------------------- capability
    def supported(self) -> tuple[bool, str | None]:
        if os.path.isfile(self.binary) and os.access(self.binary, os.X_OK):
            return True, None
        return False, "This worker image has no llama-server binary, so it cannot speak (TTS needs the MT image)."

    # ---------------------------------------------------------------- child
    def _args(self, model_id: str) -> list[str]:
        return ["-m", str(ttsmodels.model_path(model_id)), "-mm", str(ttsmodels.mmproj_path(model_id)),
                "-c", str(CTX), "-ngl", "999", "-np", "1",
                "--host", "127.0.0.1", "--port", str(self.port), "--no-webui"]

    def _make_server(self, model_id: str) -> llamaserver.LlamaServer:
        return llamaserver.LlamaServer(self.binary, self._args(model_id), self.port, name="tts llama-server",
                                       ready_timeout_s=self.ready_timeout_s, history=self._history)

    def _stop_locked(self, reason: str) -> bool:
        """Stop the child. Caller holds `_speak`."""
        server = self._server
        if server is None:
            return False
        stopped = server.stop(reason)
        with self._meta:
            self._server, self._model_id, self._used, self._used_wall = None, None, None, None
        if stopped:
            log.info("tts model unloaded (%s)", reason)
        return stopped

    @contextlib.contextmanager
    def hold(self, timeout: float):
        """Own the TTS slot (no speech, no lifecycle change) for a short critical section, or `TtsBusy`."""
        if not self._speak.acquire(timeout=max(0.0, timeout)):
            raise TtsBusy("busy: the TTS model is speaking right now")
        try:
            yield
        finally:
            self._speak.release()

    def _ensure_loaded(self, model_id: str) -> bool:
        """Start the child for `model_id` if it is not running. Caller holds `_speak`.

        Returns True when this call dropped the idle text model to make room.
        """
        ok, reason = self.supported()
        if not ok:
            raise TtsNotSupported(reason)
        known = ttsmodels.get(model_id)
        if not ttsmodels.installed(model_id):
            raise TtsModelMissing(f"{known.label} is not downloaded")
        with self._meta:
            server, current = self._server, self._model_id
        if server is not None and current == model_id and server.running():
            with self._meta:
                self._stamp()
            return False
        if self._closed:
            raise ChildFailed("the worker is shutting down")
        target = server if server is not None and current == model_id else self._factory(model_id)
        target.backoff()                          # restart delay + budget, *before* the GPU lock (W3)
        if self._closed:
            raise ChildFailed("the worker is shutting down")
        if not self.gpu.acquire(timeout=max(0.0, self.wait_s)):
            raise TtsBusy("busy: the GPU is transcribing right now")
        evicted = False
        try:
            if server is not None and server is not target:
                self._stop_locked(f"switching to {model_id}")
            blocked = target.blocked()
            if blocked:
                raise ChildFailed(blocked)        # before any VRAM work: nothing would start anyway
            need = known.need_mb
            if not target.running():
                free = self._free_mb()
                if free is not None and free < need:
                    # The idle built-in text model steps aside, exactly as it does for a transcription.
                    if self._evict_text():
                        evicted = True
                        free = self._free_mb()
                if free is not None and free < need:
                    # …and then Whisper: on 8 GB a spoken reply never fits beside a resident large Whisper model (owner's
                    # pipeline, 2026-10-30). The next dictation reloads it; refusing the sentence is worse.
                    if self._evict_speech():
                        free = self._free_mb()
                if free is not None and free < need:
                    raise VRAMInsufficient(need, free, self._holders())
                if free is None:
                    log.info("tts: the card's free memory could not be read; starting the child anyway")
            if target is not server:
                # Installed (and `_used` stamped) before it starts, so a failed start is neither invisible
                # nor mistaken for "idle since 1970" by the idle reaper (W5).
                with self._meta:
                    self._server, self._model_id = target, model_id
                    self._stamp()
            target.ensure_running()              # crash check + start, or ChildFailed/Timeout
            with self._meta:
                self._stamp()
        finally:
            self.gpu.release()
        return evicted

    # ---------------------------------------------------------------- public lifecycle
    def load(self, model_id: str | None = None) -> tuple[dict, bool]:
        """`(stats, evicted_text_model)`: load the child now (the console's Load button)."""
        resolved = ttsmodels.resolve(model_id)
        if resolved is None:
            raise TtsBadRequest("unknown_model", f"unknown tts model; known: {', '.join(ttsmodels.ids())}", 400)
        with self.hold(self.wait_s):
            evicted = self._ensure_loaded(resolved)
        return self.stats(), evicted

    def unload(self, reason: str = "requested", timeout: float = 5.0) -> bool:
        """The owner's unload: stop the child and forget its failures (a `failed` state is cleared)."""
        with self.hold(timeout):
            return self.unload_held(reason)

    def unload_held(self, reason: str) -> bool:
        """`unload` for a caller that already owns the slot through `hold()` (the owner's delete).

        Also kills an **untracked** child: on 2026-10-30 `/health` said `tts: None` while
        `/opt/llama/llama-server` still held 3,070 MiB, so every "unload the voice model" answered success and
        freed nothing."""
        stopped = self._stop_locked(reason)
        self._history.clear()
        killed = self.kill_orphans(reason)
        return stopped or bool(killed)

    def unload_if_idle(self, reason: str) -> bool | None:
        """`POST /tts/unload?if_idle=1`: stop the child unless the slot is held. Never waits.

        Returns None while a sentence is being spoken (or the child is starting/stopping) — the route answers
        409 `speaking` — else whether something was stopped. Unlike the owner's plain unload it keeps the crash
        history: this is a "make room" request, not "forget the failures".
        """
        if not self._speak.acquire(blocking=False):
            return None
        try:
            stopped = self._stop_locked(reason)
            killed = self.kill_orphans(reason)
            return stopped or bool(killed)
        finally:
            self._speak.release()

    def evict_if_idle(self, reason: str) -> bool:
        """Stop the child only when nothing is speaking; never waits (callers may hold the GPU lock).

        A child this runtime is not tracking counts as stopped: it holds the card just the same, and it is not
        speaking for anybody (nothing can reach it — the runtime has no supervisor for it)."""
        if not self._speak.acquire(blocking=False):
            return False
        try:
            stopped = self._stop_locked(reason)
            killed = self.kill_orphans(reason)
            return stopped or bool(killed)
        finally:
            self._speak.release()

    def tts_holder(self) -> dict | None:
        """`{"name": "tts:<id>", "mb": vram_mb}` while the child runs (for every 507's `holders`), else None."""
        model_id = self.loaded_model()
        if model_id is None:
            return None
        return {"name": f"tts:{model_id}", "mb": ttsmodels.get(model_id).vram_mb}

    def _stamp(self) -> None:
        """Record a use now. Caller holds `_meta`."""
        self._used = self._clock()
        self._used_wall = self._wall()

    def set_idle_minutes(self, minutes: float | None) -> None:
        """Apply an already validated setting (None = never). The idle clock is **not** reset."""
        self.idle_unload_min = _minutes(minutes)
        log.info("tts idle unload set to %s", "never" if self.idle_unload_min is None
                 else f"{self.idle_unload_min:g} min")

    def _idle_s(self) -> float | None:
        """Seconds since the last use, or None when no child is tracked. Caller holds `_meta`."""
        if self._server is None:
            return None
        if self._used is None:                   # never stamped: count it as just used, not "idle since boot"
            self._used = self._clock()
        return self._clock() - self._used

    def maybe_idle_unload(self) -> bool:
        minutes = self.idle_unload_min
        if minutes is None or minutes <= 0:
            return False
        with self._meta:
            idle_s = self._idle_s()
        if idle_s is None or idle_s < minutes * 60:
            return False
        if not self._speak.acquire(blocking=False):
            return False
        try:
            with self._meta:
                idle_s = self._idle_s()
            if idle_s is None or idle_s < minutes * 60:
                return False
            return self._stop_locked(f"idle {idle_s / 60:.1f} min")
        finally:
            self._speak.release()

    def shutdown(self) -> None:
        """Worker shutdown: stop the child without waiting for a stream, the slot or the GPU lock.

        `LlamaServer.stop()` aborts a start that is in its backoff or its ready wait, and `_closed` keeps a load
        that was about to begin from starting another child.
        """
        self._closed = True
        with self._meta:
            server = self._server
        if server is not None:
            server.stop("worker shutdown")

    # ---------------------------------------------------------------- speech
    def speak(self, text, voice, lang, seed=None, model_id=None) -> TtsStream:
        """Validate, auto-load, post to the child, check the WAV header, and hand back a PCM stream.

        The TTS slot is held until the stream is closed (by the route, at the end or on a disconnect). The
        stream's `evicted_text` says whether this request dropped the idle text model.
        """
        text, voice, lang, seed, model_id = validate(text, voice, lang, seed, model_id)
        if not self._speak.acquire(timeout=max(0.0, self.wait_s)):
            raise TtsBusy("busy: the TTS model is speaking right now")
        released = False
        t0 = time.time()
        self.speaking = True

        def done():
            nonlocal released
            if released:
                return
            released = True
            with self._meta:
                if self._server is not None:
                    self._stamp()              # the idle time counts from the end of the sentence
            self.speaking = False
            log.info("tts: %d chars, voice=%s lang=%s, %.2fs", len(text), voice, lang, time.time() - t0)
            self._speak.release()

        try:
            evicted = self._ensure_loaded(model_id)
            conn, resp = self._post({"input": text, "voice": voice, "lang": lang, "seed": seed,
                                     "response_format": "wav", "stream": True})
            try:
                read_wav_header(resp)
            except (OSError, http.client.HTTPException) as exc:
                # The child died (or hung up) between the status line and the `data` chunk: a 502, not a 500.
                with contextlib.suppress(Exception):
                    conn.close()
                self._check_child()
                log.warning("tts child failed inside the WAV header: %s", type(exc).__name__)
                raise ChildFailed("the TTS child stopped answering") from exc
            except Exception:
                with contextlib.suppress(Exception):
                    conn.close()
                raise
            return TtsStream(conn, resp, on_close=done, on_error=self._check_child, evicted_text=evicted)
        except BaseException:
            done()
            raise

    def _check_child(self) -> None:
        with self._meta:
            server = self._server
        if server is not None:
            server.note_crash()

    def _post(self, payload: dict):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=READ_TIMEOUT_S)
        try:
            conn.request("POST", "/tts", body=body,
                         headers={"Content-Type": "application/json", "Accept": "audio/wav"})
            resp = conn.getresponse()
        except (OSError, http.client.HTTPException) as exc:
            conn.close()
            self._check_child()
            log.warning("tts request to the child failed: %s", type(exc).__name__)
            raise ChildFailed("the TTS child did not answer") from exc
        if resp.status != 200:
            with contextlib.suppress(Exception):
                resp.read(2048)                   # discarded unread: it may echo the input
            conn.close()
            log.warning("tts child answered HTTP %d", resp.status)
            raise ChildFailed(f"the TTS child answered HTTP {resp.status}")
        return conn, resp

    # ---------------------------------------------------------------- info
    def loaded_model(self) -> str | None:
        with self._meta:
            server, model_id = self._server, self._model_id
        return model_id if server is not None and server.running() else None

    def child_pid(self) -> int | None:
        """The pid of the child this runtime supervises, while that process is alive (None when it has no
        supervisor, or its child has died). Liveness, not readiness, so a starting child is never mistaken for an
        orphan and a dead one never hides a live untracked process."""
        with self._meta:
            server = self._server
        return server.pid() if server is not None else None

    def _is_tts_child(self, argv: list[bytes], name: str) -> bool:
        """A `llama-server` launched with **this runtime's port** (W6, bug batch).

        The binary name alone also matches any other llama-server in the container (the built-in text
        model's, L13), and the kill would SIGKILL it; the TTS child is the one started with `--port <ours>`.
        """
        args = [p.decode("utf-8", "replace") for p in argv if p]
        if not any(os.path.basename(a) == name for a in args):
            return False
        port = str(self.port)
        for i, a in enumerate(args):
            if a == "--port" and i + 1 < len(args) and args[i + 1] == port:
                return True
            if a == f"--port={port}":
                return True
        return False

    def orphan_pids(self, max_age: float = 3.0) -> list[int]:
        """`llama-server` processes on this machine that this runtime is **not** tracking.

        The live failure this exists for (2026-10-30): `/health` said `tts: None, loaded: []` while
        `/opt/llama/llama-server` still held 3,070 MiB — a stop that did not take, or a supervisor dropped while
        its child lived. Nothing would ever free that card. `/proc` inside the container lists only this
        container's processes, so the scan cannot see another service's child; it is cached because `/health` is
        polled."""
        now = time.monotonic()
        if max_age > 0 and now - self._orphans_at < max_age:
            return list(self._orphans)
        tracked = self.child_pid()
        name = os.path.basename(self.binary)
        found: list[int] = []
        with contextlib.suppress(OSError):
            for entry in os.listdir("/proc"):
                if not entry.isdigit() or int(entry) == tracked:
                    continue
                try:
                    with open(f"/proc/{entry}/cmdline", "rb") as fh:
                        argv = fh.read(4096).split(b"\0")
                except OSError:
                    continue
                if self._is_tts_child(argv, name):
                    found.append(int(entry))
        self._orphans, self._orphans_at = sorted(found), now
        return list(self._orphans)

    def kill_orphans(self, reason: str) -> list[int]:
        """SIGKILL every untracked child. Callers hold `_speak`, so nothing can be starting one right now."""
        pids = self.orphan_pids(max_age=0)
        for pid in pids:
            with contextlib.suppress(OSError):
                os.kill(pid, signal.SIGKILL)
        if pids:
            log.warning("tts: killed %d untracked llama-server process(es) %s (%s)", len(pids), pids, reason)
        self._orphans, self._orphans_at = [], time.monotonic()
        return pids

    def idle_state(self) -> dict:
        """The tts kind's facts for `/health` → `idle` (`_meta` only). `busy` = the slot is held right now."""
        model_id = self.loaded_model()
        now = self._clock()
        with self._meta:
            used, wall = self._used, self._used_wall
        loaded = model_id is not None
        return {
            "models": [model_id] if loaded else [],
            "loaded": loaded,
            "busy": self.speaking or self._speak.locked(),
            "vram_mb": ttsmodels.get(model_id).vram_mb if loaded else None,
            "idle_for_s": (now - used) if loaded and used is not None else None,
            "last_used_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(wall)) if loaded and wall else None,
        }

    def stats(self) -> dict:
        ok, reason = self.supported()
        with self._meta:
            server, model_id, used = self._server, self._model_id, self._used_wall
        if not ok:
            st = {"state": "not_supported", "since": None, "reason": reason, "restarts": 0}
        elif server is None:
            spent = self._history.count(time.monotonic() - llamaserver.RESTART_WINDOW_S) > llamaserver.MAX_RESTARTS
            st = {"state": "failed" if spent else "stopped", "since": None,
                  "reason": self._history.reason if spent else None, "restarts": 0}
        else:
            if server.state()["state"] != "failed":
                server.blocked()                  # a fresh supervisor on a spent history reports `failed`
            st = server.state()
            if st["state"] == "ready" and not server.running():
                st = dict(st, state="crashed")
        return {
            "state": st["state"],
            "pid": self.child_pid(),
            "model": model_id if server is not None else None,
            "since": st["since"],
            "restarts": st["restarts"],
            "reason": st["reason"],
            "port": self.port,
            "idle_unload_min": self.idle_unload_min,
            "last_used_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(used)) if used else None,
        }
