"""Wyoming STT listeners (P10 S1, docs/plans/WYOMING-PLAN.md §2–3): one TCP port per listener, served in the app process.

A connection is checked against the listener's allowlist before a byte is read (denied -> closed with nothing
written), then capped (per listener and across listeners) and closed after `idle_sec` without an event, or when a
write cannot be delivered within `idle_sec` (a peer that never reads). Events:
`describe` -> `info`, `ping` -> `pong`, `transcribe` -> language hint (used by `auto` listeners only),
`audio-start/-chunk/-stop` -> one utterance (cut at 30 s) -> the engine -> `transcript` or `error{code}`. Anything
else is ignored, as the spec requires. A connection may carry several requests. A stream that never sends
`audio-stop` is finished (its first 30 s transcribed) and closed once it has sent 2x30 s past the cut, or 2x30 s
of wall clock after it started.

MW2 adds the stored listeners and the manager that starts/stops them (wyoming_listeners.py); this module gives it
ListenerConfig.from_row, ListenerServer, ConnBudget, RecentRing and the `on_result` hook. MW2 also caps a
connection's lifetime (`max_conn_sec`, default 300 s): a peer that keeps a connection open with pings is closed
once it is reached (counted in `closed_lifetime`), and `extra_allowed` lets the manager trust Docker's gateway
when the ports are published on loopback only.

MT splits the server: BaseListenerServer is the accept path every listener shares (bind, allowlist before any
byte, caps, idle, lifetime, counters, `_events()`); SttListenerServer (alias ListenerServer) is speech-to-text;
wyoming_tts.TtsListenerServer is text-to-speech.

Logging: only the `wyoming conn|deny|cap|close|done` lines below (plus failures by exception type); `deny`, `cap`
and `close` are rate-limited per peer (one line per DENY_LOG_SEC, with the count suppressed meanwhile). Denied and
refused connections are counted on the server (`denied`, `last_denied`, `refused_cap`, `closed_lifetime`), not put
in the ring. Never transcript text, never a worker's error text, at any level. The text lives only in the
in-memory ring (`heard`, next to its `chars` count) and in History for a listener with `keep_in_history`.
"""
import asyncio
import errno
import ipaddress
import json
import logging
import re
import time
from collections import deque
from dataclasses import dataclass, field
from contextlib import aclosing
from datetime import datetime, timezone
from typing import Awaitable, Callable

import numpy as np

from . import __version__, farfield
from .models import COHERE, DISPLAY, PARAKEET, TURBO_AR
from .utterance import MAX_UTTERANCE_SEC, rms_seconds, AudioFormat, Engine, EngineError, EngineRequest, EngineResult, to_mono16k
from .wyoming import (MAX_HEADER_BYTES, FrameError, error_data, info_data, info_languages, pong_data, read_event,
                      transcript_data, write_event)

log = logging.getLogger("whisper_app.wyoming")

MAX_CONN_PER_LISTENER = 4
MAX_CONN_TOTAL = 16
IDLE_SEC = 30
MAX_CONN_SEC = 300               # a connection is closed this long after it was accepted (MW2)
RECENT_MAX = 20
DENY_LOG_SEC = 60                # at most one deny/cap line per peer per this many seconds
DENY_LOG_PEERS = 256             # peers remembered by the rate limiter (oldest forgotten first)
CLOSE_SEC = 2                    # a close that cannot flush within this is aborted
MAX_STREAM_SEC = 2 * MAX_UTTERANCE_SEC   # wall clock from audio-start before an unstopped stream is finished
LANGUAGES = ("en", "ar", "auto")
MODEL_DESCRIPTION = {"turbo": "Whisper Large-v3 Turbo", "large-v3": "Whisper Large-v3",
                     PARAKEET: "NVIDIA Parakeet TDT 0.6B v2 (English)",
                     TURBO_AR: "Whisper Large-v3 Turbo fine-tuned on Arabic dialects (Arabic only)",
                     COHERE: "Cohere Transcribe 2 (no prompt)"}
# Parakeet v2 is CC-BY-4.0: credit NVIDIA in `info` (what Home Assistant shows for the model)
PARAKEET_ATTRIBUTION = {"model_attribution": {"name": "NVIDIA (CC-BY-4.0)",
                                              "url": "https://huggingface.co/nvidia/parakeet-tdt-0.6b-v2"},
                        "description": "Local Parakeet v2 (Whisper fallback) via the Whisper ASR console"}


# ---------------------------------------------------------------- config
@dataclass
class ListenerConfig:
    id: str
    name: str
    port: int
    language: str = "en"                     # stt: en | ar | auto; tts: en | ar
    type: str = "stt"                        # stt | tts (tts is served from MT on)
    enabled: bool = True
    engine: str = "whisper"
    model: str = "turbo"                     # whisper: turbo | large-v3
    worker_id: str | None = None             # None = the default worker
    fallback_model: str | None = None        # parakeet: turbo | large-v3 (what answers when Parakeet cannot)
    allow: list[str] = field(default_factory=list)
    allow_any: bool = False
    keep_in_history: bool = False
    vocabulary: bool = True
    voice: str | None = None                 # tts only

    @classmethod
    def from_row(cls, row) -> "ListenerConfig":
        """A stored row (dict or sqlite3.Row). `allow` may be a list or its JSON text; flags may be 0/1."""
        r = dict(row)
        return cls(id=str(r["id"]), name=str(r["name"]), port=int(r["port"]), language=r.get("language") or "en",
                   type=r.get("type") or "stt", voice=r.get("voice") or None,
                   enabled=bool(r.get("enabled", True)), engine=r.get("engine") or "whisper",
                   model=r.get("model") or "turbo", worker_id=r.get("worker_id") or None,
                   fallback_model=r.get("fallback_model") or None, allow=_allow_list(r.get("allow")),
                   allow_any=bool(r.get("allow_any", False)), keep_in_history=bool(r.get("keep_in_history", False)),
                   vocabulary=bool(r.get("vocabulary", True)))


def _allow_list(value) -> list[str]:
    """`allow` as stored: a list of strings, or its JSON text. Anything else (bad JSON, not a list, a non-string
    item) -> [] (fail closed: loopback only)."""
    if isinstance(value, str):
        try:
            value = json.loads(value) if value.strip() else []
        except ValueError:
            return []
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(a, str) for a in value):
        return []
    return list(value)


def peer_allowed(ip: str | None, allow: list[str], allow_any: bool) -> bool:
    """Loopback (IPv4, IPv6, IPv4-mapped IPv6) is always allowed; otherwise `allow_any` or an allowlist entry (IP or
    CIDR, host bits ignored). An empty allowlist without `allow_any` means loopback only. Unparseable -> denied.

    IPv4 and IPv4-mapped IPv6 are one address: a mapped peer is matched as IPv4, and an IPv4 peer also matches an
    IPv6 entry that covers its mapped form (`::ffff:192.168.1.0/120`, `::/0`)."""
    try:
        addr = ipaddress.ip_address((ip or "").split("%", 1)[0])
    except ValueError:
        return False
    if addr.version == 6 and addr.ipv4_mapped is not None:
        addr = addr.ipv4_mapped
    if addr.is_loopback or allow_any:
        return True
    forms = [addr] if addr.version == 6 else [addr, ipaddress.IPv6Address(f"::ffff:{addr}")]
    for entry in allow or []:
        try:
            net = ipaddress.ip_network(str(entry).strip(), strict=False)
        except ValueError:
            continue
        if any(a.version == net.version and a in net for a in forms):
            return True
    return False


def hint_language(value) -> str | None:
    """A `transcribe` language ("en", "en-US", "ar_SA") -> "en" / "ar"; anything else -> None (Whisper decides)."""
    if not isinstance(value, str):
        return None
    base = value.strip().lower().replace("_", "-").split("-", 1)[0]
    return base if base in ("en", "ar") else None


def hint_code(value) -> str | None:
    """A `transcribe` language as its base code ("en-US" -> "en", "fr" -> "fr"), for the log and Recent only; anything
    that is not 2-3 letters -> None. Unlike `hint_language` it keeps languages the app does not serve."""
    if not isinstance(value, str):
        return None
    base = value.strip().lower().replace("_", "-").split("-", 1)[0]
    return base if re.fullmatch(r"[a-z]{2,3}", base) else None


# ---------------------------------------------------------------- shared limits and the ring
class ConnBudget:
    """Connections across listeners (MW2 shares one; a listener without one gets its own)."""

    def __init__(self, total: int = MAX_CONN_TOTAL):
        self.total = total
        self.in_use = 0

    def try_acquire(self) -> bool:
        if self.in_use >= self.total:
            return False
        self.in_use += 1
        return True

    def release(self) -> None:
        self.in_use = max(0, self.in_use - 1)


class RecentRing:
    """The last requests of one listener, in memory only (the text never reaches a log or the DB here)."""

    def __init__(self, maxlen: int = RECENT_MAX):
        self._items: deque[dict] = deque(maxlen=maxlen)
        self.on_change: Callable[[], None] | None = None     # #69: a Recent entry or a counter moved

    def touch(self) -> None:
        if self.on_change is not None:
            try:
                self.on_change()
            except Exception:                                # noqa: BLE001 - a feed problem never fails a request
                log.exception("recent-ring change hook failed")

    def add(self, entry: dict) -> None:
        self._items.append(dict(entry))
        self.touch()

    def list(self) -> list[dict]:
        return [dict(e) for e in reversed(self._items)]

    def __len__(self) -> int:
        return len(self._items)


@dataclass
class UtteranceRecord:
    """What the History hook (MW2, `keep_in_history`) receives for one successful, non-empty utterance."""
    at: datetime
    peer: str
    pcm: np.ndarray                  # 16 kHz mono float32, as sent to the engine
    result: EngineResult
    language_req: str | None


OnResult = Callable[[ListenerConfig, UtteranceRecord], Awaitable[None]]


@dataclass
class _Request:
    hint: str | None = None
    hint_code: str | None = None         # #68: Home Assistant's language as sent, reduced to its base code (any language)
    fmt: AudioFormat | None = None
    audio: bytearray = field(default_factory=bytearray)
    extra: int = 0                       # bytes received past the 30 s cut
    started: float | None = None         # monotonic, at audio-start / the first chunk


class _PeerLogLimiter:
    """At most one log line per (kind, peer) per `every` seconds; returns how many were suppressed before it."""

    def __init__(self, every: float = DENY_LOG_SEC, max_peers: int = DENY_LOG_PEERS):
        self.every, self.max_peers = every, max_peers
        self._seen: dict[tuple, list] = {}          # key -> [last_logged, suppressed]

    def allow(self, key: tuple) -> int | None:
        now = time.monotonic()
        hit = self._seen.get(key)
        if hit is not None and now - hit[0] < self.every:
            hit[1] += 1
            return None
        suppressed = hit[1] if hit is not None else 0
        self._seen.pop(key, None)
        if len(self._seen) >= self.max_peers:
            self._seen.pop(next(iter(self._seen)))
        self._seen[key] = [now, 0]
        return suppressed


# ---------------------------------------------------------------- the server
class BaseListenerServer:
    """What every Wyoming listener shares (MT split it out of the STT server): bind + error states, the allowlist
    (and `extra_allowed`) checked before any byte, the per-listener cap and the shared ConnBudget, the idle timeout,
    the `max_conn_sec` lifetime cap, the per-peer log limiter, the counters and `_close`/`_send`. Subclasses read
    events with `_events()` and set `kind` ("stt" | "tts", picks the `error` wording)."""

    kind = "stt"

    def __init__(self, cfg: ListenerConfig, engine, *, host: str = "0.0.0.0",
                 max_conn: int = MAX_CONN_PER_LISTENER, budget: ConnBudget | None = None, idle_sec: float = IDLE_SEC,
                 recent: RecentRing | None = None, peer_of: Callable[[asyncio.StreamWriter], str] | None = None,
                 version: str = __version__, max_conn_sec: float = MAX_CONN_SEC,
                 extra_allowed: list[str] | None = None):
        self.cfg, self.engine, self.host = cfg, engine, host
        self.max_conn, self.idle_sec, self.version = max_conn, idle_sec, version
        self.max_conn_sec = max_conn_sec
        # checked like cfg.allow (the manager adds Docker's gateway here when the ports are published on loopback)
        self.extra_allowed = list(extra_allowed or [])
        self.budget = budget if budget is not None else ConnBudget()
        self.recent = recent if recent is not None else RecentRing()
        self.peer_of = peer_of or _peername
        self.state = "off"                     # listening | error | off
        self.reason: str | None = None         # port_in_use | bind_failed (state error)
        self.connections = 0
        self.denied = 0                        # connections refused by the allowlist
        self.last_denied: dict | None = None   # {at, peer} of the latest one
        self.refused_cap = 0                   # connections refused by the listener or global cap
        self.closed_lifetime = 0               # connections closed at max_conn_sec
        self._server: asyncio.Server | None = None
        self._tasks: set[asyncio.Task] = set()
        self._stopping = False
        self._log_limit = _PeerLogLimiter()

    # --- lifecycle ---
    @property
    def port(self) -> int:
        if self._server is not None and self._server.sockets:
            return self._server.sockets[0].getsockname()[1]
        return self.cfg.port

    async def start(self) -> None:
        """Bind and listen. A bind failure leaves state `error` with a reason instead of raising."""
        if self._server is not None:
            return
        self._stopping = False
        try:
            self._server = await asyncio.start_server(self._on_connect, self.host, self.cfg.port,
                                                      limit=MAX_HEADER_BYTES + 1)
        except OSError as e:
            self.state = "error"
            self.reason = "port_in_use" if e.errno == errno.EADDRINUSE else "bind_failed"
            log.warning("wyoming listener=%s port=%s could not listen (%s)", self.cfg.id, self.cfg.port, self.reason)
            return
        self.state, self.reason = "listening", None

    async def stop(self) -> None:
        self._stopping = True                  # a connection accepted from now on is closed at once
        server, self._server = self._server, None
        if server is not None:
            server.close()
        tasks = [t for t in self._tasks if t is not asyncio.current_task()]
        for t in tasks:
            t.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        if server is not None:
            await server.wait_closed()
        self.state, self.reason = "off", None

    # --- one connection ---
    async def _on_connect(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        if self._stopping:
            await self._close(writer)
            return
        port = self.port
        try:
            peer = self.peer_of(writer)
        except Exception:                                   # noqa: BLE001 - an unknown peer is denied
            peer = None
        if not peer_allowed(peer, [*self.cfg.allow, *self.extra_allowed], self.cfg.allow_any):
            self.denied += 1
            self.recent.touch()
            self.last_denied = {"at": datetime.now(timezone.utc).isoformat(timespec="milliseconds"), "peer": peer}
            suppressed = self._log_limit.allow(("deny", peer))
            if suppressed is not None:
                log.info("wyoming deny listener=%s port=%s peer=%s suppressed=%d", self.cfg.id, port, peer,
                         suppressed)
            await self._close(writer)
            return
        scope = "listener" if self.connections >= self.max_conn else None
        if scope is None and not self.budget.try_acquire():
            scope = "global"
        if scope is not None:                                # over a cap: closed before reading a byte
            self.refused_cap += 1
            self.recent.touch()
            suppressed = self._log_limit.allow(("cap", peer))
            if suppressed is not None:
                log.info("wyoming cap listener=%s port=%s peer=%s scope=%s suppressed=%d", self.cfg.id, port, peer,
                         scope, suppressed)
            await self._close(writer)
            return
        self.connections += 1
        task = asyncio.current_task()
        self._tasks.add(task)
        log.info("wyoming conn listener=%s port=%s peer=%s", self.cfg.id, port, peer)
        try:
            await self._serve(reader, writer, peer)
        except asyncio.CancelledError:
            pass
        except (ConnectionError, asyncio.IncompleteReadError):
            pass
        except TimeoutError:                                # a write the peer never read: drop the connection
            writer.transport.abort()
        except Exception as e:                              # noqa: BLE001 - never the message (may carry text)
            log.error("wyoming listener=%s peer=%s connection failed (%s)", self.cfg.id, peer, type(e).__name__)
        finally:
            self._tasks.discard(task)
            self.connections -= 1
            self.budget.release()
            await self._close(writer)

    @staticmethod
    async def _close(writer: asyncio.StreamWriter) -> None:
        """Close; a close that cannot flush (the peer stopped reading) is aborted instead of waiting."""
        try:
            writer.close()
            await asyncio.wait_for(writer.wait_closed(), CLOSE_SEC)
        except TimeoutError:
            writer.transport.abort()
        except (ConnectionError, OSError):
            pass

    async def _send(self, writer: asyncio.StreamWriter, type: str, data: dict | None = None,
                    payload: bytes = b"") -> None:
        """One event, delivered within `idle_sec` (else TimeoutError: the connection is dropped)."""
        await asyncio.wait_for(write_event(writer, type, data, payload), self.idle_sec)

    async def _events(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, peer: str):
        """The connection's events until EOF, idle timeout, the lifetime cap or a bad frame (answered with
        `error{code}`). The caller returns when this ends; the connection is then closed."""
        deadline = time.monotonic() + self.max_conn_sec
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                self._lifetime_closed(peer)
                return
            try:
                ev = await asyncio.wait_for(read_event(reader), min(self.idle_sec, left))
            except asyncio.TimeoutError:
                if time.monotonic() >= deadline:
                    self._lifetime_closed(peer)
                return
            except FrameError as e:
                await self._send(writer, "error", error_data(e.code, kind=self.kind))
                return
            if ev is None:
                return
            yield ev

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, peer: str) -> None:
        raise NotImplementedError

    def _lifetime_closed(self, peer: str | None) -> None:
        """The connection reached max_conn_sec (e.g. a peer keeping it open with pings): counted, logged per peer
        at most once per DENY_LOG_SEC; the caller returns and the connection is closed (its budget released)."""
        self.closed_lifetime += 1
        self.recent.touch()
        suppressed = self._log_limit.allow(("close", peer))
        if suppressed is not None:
            log.info("wyoming close listener=%s peer=%s reason=lifetime suppressed=%d", self.cfg.id, peer,
                     suppressed)


class SttListenerServer(BaseListenerServer):
    """A speech-to-text listener: audio in, `transcript` out (MW1)."""

    kind = "stt"

    def __init__(self, cfg: ListenerConfig, engine: Engine, *, on_result: OnResult | None = None,
                 max_stream_sec: float = MAX_STREAM_SEC, enhance_fn: Callable[[], dict] | None = None, **kw):
        super().__init__(cfg, engine, **kw)
        self.enhance_fn = enhance_fn         # #70: -> {enhance, denoise}; None = on, denoise off (the defaults)
        self.on_result = on_result
        self.max_stream_sec = max_stream_sec

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, peer: str) -> None:
        req = _Request()
        async with aclosing(self._events(reader, writer, peer)) as events:
            async for ev in events:
                if ev.type == "describe":
                    await self._send(writer, "info", self._info())
                elif ev.type == "ping":
                    await self._send(writer, "pong", pong_data(ev.data.get("text")))
                elif ev.type == "transcribe":
                    req = _Request(hint=hint_language(ev.data.get("language")),
                                   hint_code=hint_code(ev.data.get("language")))
                elif ev.type == "audio-start":
                    req.fmt, req.audio, req.extra, req.started = _format(ev.data), bytearray(), 0, time.monotonic()
                    if req.fmt is None:
                        await self._send(writer, "error", error_data("bad_format"))
                        return
                elif ev.type == "audio-chunk":
                    if req.fmt is None:                          # no audio-start: the first chunk sets the format
                        req.fmt, req.started = _format(ev.data), time.monotonic()
                    if req.fmt is None or not _same_format(req.fmt, ev.data):
                        await self._send(writer, "error", error_data("bad_format"))
                        return
                    room = req.fmt.max_bytes - len(req.audio)    # past 30 s the stream is cut, not refused
                    if room > 0:
                        req.audio += ev.payload[:room]
                    req.extra += max(0, len(ev.payload) - max(room, 0))
                    if req.extra > 2 * req.fmt.max_bytes or \
                            time.monotonic() - (req.started or time.monotonic()) > self.max_stream_sec:
                        await self._finish(writer, peer, req)    # no audio-stop coming: answer the first 30 s, close
                        return
                elif ev.type == "audio-stop":
                    await self._finish(writer, peer, req)
                    req = _Request()
                # anything else (select-program, transcript-*, ...) is ignored

    async def _finish(self, writer: asyncio.StreamWriter, peer: str, req: _Request) -> None:
        at, t0 = datetime.now(timezone.utc), time.monotonic()
        fmt = req.fmt or AudioFormat(16000, 2, 1)
        language = self.cfg.language if self.cfg.language in ("en", "ar") else req.hint
        # #68: the listener's language always wins; Home Assistant's own hint is only recorded, with a mismatch flag
        mismatch = bool(req.hint_code) and self.cfg.language in ("en", "ar") and req.hint_code != self.cfg.language
        audio_sec = len(req.audio) / fmt.bytes_per_sec
        result, pcm, code, level = None, None, None, None
        try:
            pcm = await to_mono16k(bytes(req.audio), fmt)        # RAW: what History keeps
            heard, extra, level = await self._enhance(pcm)
            result = await self.engine.transcribe(EngineRequest(pcm=heard, language=language, model=self.cfg.model,
                                                                worker_id=self.cfg.worker_id,
                                                                vocabulary=self.cfg.vocabulary,
                                                                fallback_model=self.cfg.fallback_model, **extra))
        except EngineError as e:
            code = e.code
        except Exception as e:                              # noqa: BLE001 - logged by type only
            log.error("wyoming listener=%s engine failed (%s)", self.cfg.id, type(e).__name__)
            code = "error"
        if result is not None and result.dropped and level is not None:
            level["dropped"] = result.dropped                # #70: Whisper's no-speech check removed segments
        if result is not None:
            outcome = "silent" if result.silent else "ok"
        else:
            outcome = code
        latency_ms = round((time.monotonic() - t0) * 1000)
        text = result.text if result is not None else None
        worker = result.worker_name if result is not None else None
        log.info("wyoming done listener=%s peer=%s audio_sec=%.2f latency_ms=%d engine=%s model=%s worker=%s "
                 "outcome=%s chars=%d language=%s language_hint=%s%s%s%s", self.cfg.id, peer, audio_sec, latency_ms,
                 result.engine if result is not None else self.cfg.engine,
                 (result.model if result is not None else None) or self.cfg.model, worker, outcome,
                 len(text or ""), language, req.hint_code, " hint_mismatch" if mismatch else "",
                 f" fallback={result.fallback_reason}" if result is not None and result.fallback_reason else "",
                 _level_log(level))
        self.recent.add(self._entry(peer, allowed=True, outcome=outcome, at=at, audio_sec=audio_sec,
                                    language=(result.language if result is not None else None) or language,
                                    result=result, latency_ms=latency_ms, text=text, hint=req.hint_code,
                                    mismatch=mismatch, level=level))
        if result is not None:
            await self._send(writer, "transcript", transcript_data(result.text, result.language or language))
        else:
            await self._send(writer, "error", error_data(code))
        if outcome == "ok" and text and self.on_result is not None:
            try:
                await self.on_result(self.cfg, UtteranceRecord(at=at, peer=peer, pcm=pcm, result=result,
                                                               language_req=language))
            except Exception as e:                          # noqa: BLE001 - the transcript is already delivered
                log.error("wyoming listener=%s history hook failed (%s)", self.cfg.id, type(e).__name__)

    async def _enhance(self, pcm: np.ndarray) -> tuple[np.ndarray, dict, dict]:
        """#70: (audio for the engine, extra EngineRequest fields, `level`). Runs once, before any engine (also its
        fallback). Off or failed -> the raw audio and no extra fields, so the engine behaves exactly as before."""
        try:
            opts = self.enhance_fn() if self.enhance_fn is not None else {"enhance": True, "denoise": False}
            if not opts.get("enhance", True):
                return pcm, {}, {**farfield.level_of(farfield.off_record()), "dropped": None}
            t0 = time.perf_counter()
            out, rec = await asyncio.to_thread(farfield.enhance, pcm, farfield.options(opts.get("denoise", False)))
            rec["ms"] = round((time.perf_counter() - t0) * 1000, 1)     # the whole step, thread hop included
            return (out, {"raw_rms": rms_seconds(pcm), "speech": rec["speech"], "boost_db": float(rec["gain_db"] or 0.0)},
                    {**farfield.level_of(rec), "dropped": None})
        except Exception as e:                              # noqa: BLE001 - never fails the request; by type only
            log.error("wyoming listener=%s enhance failed (%s)", self.cfg.id, type(e).__name__)
            return pcm, {}, {**farfield.level_of(farfield.off_record("error")), "dropped": None}

    def _entry(self, peer, *, allowed: bool, outcome: str, at: datetime | None = None, audio_sec: float = 0.0,
               language: str | None = None, result: EngineResult | None = None, latency_ms: int | None = None,
               text: str | None = None, hint: str | None = None, mismatch: bool = False,
               level: dict | None = None) -> dict:
        return {"at": (at or datetime.now(timezone.utc)).isoformat(timespec="milliseconds"), "peer": peer,
                "allowed": allowed, "audio_sec": round(audio_sec, 3), "language": language,
                "engine": result.engine if result is not None else (self.cfg.engine if allowed else None),
                # the model that answered (Parakeet routing: may be the fallback) and what the listener asked for
                "model": ((result.model if result is not None else None) or self.cfg.model) if allowed else None,
                "model_requested": (result.model_requested if result is not None else None) or
                                   (self.cfg.model if allowed else None),
                "fallback_reason": result.fallback_reason if result is not None else None,
                "language_probability": (round(result.language_probability, 3)
                                         if result is not None and result.language_probability is not None
                                         else None),
                "worker": result.worker_name if result is not None else None,
                "fallback_from": result.fallback_from if result is not None else None,
                "latency_ms": latency_ms, "outcome": outcome,
                # what was heard (memory only: never logged, never stored outside History) and its length
                "chars": len(text or ""), "heard": text, "gpu": None,
                # #68: what Home Assistant's `transcribe` asked for (en / ar / null) and whether the listener's
                # fixed language overrode it
                "language_hint": hint, "language_mismatch": mismatch,
                # #70: how loud the audio arrived and what the far-field step did (numbers only; null when not run)
                "level": level}

    def _info(self) -> dict:
        model = self.cfg.model
        if self.cfg.engine == "parakeet":              # P11 S3: Home Assistant lists Parakeet v2, English only
            return info_data(program_name=self.cfg.name, model_name=DISPLAY.get(model, model),
                             model_description=MODEL_DESCRIPTION[PARAKEET], languages=info_languages("en"),
                             version=self.version, **PARAKEET_ATTRIBUTION)
        return info_data(program_name=self.cfg.name, model_name=DISPLAY.get(model, model),
                         model_description=MODEL_DESCRIPTION.get(model, model),
                         languages=info_languages(self.cfg.language if self.cfg.language in LANGUAGES else "auto"),
                         version=self.version)


def _level_log(level: dict | None) -> str:
    """The numbers of `level` for the `wyoming done` line (never audio or text)."""
    if not level:
        return ""
    if level.get("reason") in ("off", "error"):
        return f" enh={level['reason']}"
    return (f" in_dbfs={level['in_dbfs']} peak_dbfs={level['peak_dbfs']} snr_db={level['snr_db']} "
            f"gain_db={level['gain_db']} denoise_db={level['denoise_db']} enh_ms={level['ms']} enh={level['reason']}"
            + (f" dropped={level['dropped']}" if level.get("dropped") else ""))


def _peername(writer: asyncio.StreamWriter) -> str | None:
    info = writer.get_extra_info("peername")
    return info[0] if info else None


def _format(data: dict) -> AudioFormat | None:
    try:
        return AudioFormat(data.get("rate"), data.get("width"), data.get("channels")).check()
    except EngineError:
        return None


def _same_format(fmt: AudioFormat, data: dict) -> bool:
    """A chunk may omit its format fields; the ones it carries must match audio-start."""
    return all(k not in data or data[k] == getattr(fmt, k) for k in ("rate", "width", "channels"))


# MW1/MW2 name: the STT server
ListenerServer = SttListenerServer


__all__ = ["ListenerConfig", "BaseListenerServer", "SttListenerServer", "ListenerServer", "ConnBudget", "RecentRing", "UtteranceRecord", "OnResult",
           "peer_allowed", "hint_language", "MAX_CONN_SEC", "IDLE_SEC", "MAX_CONN_PER_LISTENER", "MAX_CONN_TOTAL",
           "RECENT_MAX"]
