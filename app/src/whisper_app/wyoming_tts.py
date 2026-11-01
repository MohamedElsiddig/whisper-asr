"""Wyoming text-to-speech listeners (P10 stage MT, decisions #60/60a-60d): text in, 24 kHz mono PCM out.

The accept path (allowlist before any byte, caps, idle timeout, lifetime cap, counters) is BaseListenerServer's.
The lifetime cap is checked between events, so one long `synthesize` is bounded by the per-part waits instead:
TTS_FIRST_BYTE_SEC for the first audio, then TTS_ENGINE_TIMEOUT_SEC per block, at most tts.MAX_PARTS parts.
Events: `describe` -> `info` with the engine's voices for the listener's language (all TtsProgram/TtsVoice
fields, or Home Assistant finds zero voices; DR-1: an LFM3 listener lists only its own language's voices, so Home
Assistant offers each port for one language), `ping` -> `pong`, `synthesize{text, voice{name}}` -> audio-start
(24000/2/1) when the first bytes exist, audio-chunk (<= 4096 bytes each), audio-stop. The streaming events
(`synthesize-start/-chunk/-stop`) are ignored: `info` says `supports_synthesize_streaming: false`, and a streaming
client still sends one `synthesize`.

Voice: Home Assistant's choice always wins when it names one of the listener's voices; none -> the listener's
default; an unknown name -> the default, and the ring keeps the requested name (<= 40 chars) as a note.
Text over TTS_MAX_CHARS -> `error{text_too_long}` (refused, never truncated); empty text -> start + stop. The
text is split into parts (tts.split_parts) and each part is spoken in turn, so a long answer starts after its
first sentence. An engine error before any audio (and a refused request: `text_too_long`, `bad_event`) -> `error{code}`, then
the connection is closed (Home Assistant's client may ignore the error and wait for audio-stop or EOF); after audio
started -> audio-stop, outcome `partial`, and the connection stays open.

Never logs, stores or returns the text: the ring and the `wyoming tts done` line carry chars, parts, voice and
timings only.
"""
import asyncio
import logging
import time
from contextlib import aclosing
from datetime import datetime, timezone

from .tts import (CHANNELS, RATE, WIDTH, max_chars, resolve_voice, speech_language, speech_text, split_parts,
                  stream_part, voices_for)
from .utterance import EngineError
from .worker_client import tts_first_byte_timeout, tts_timeout
from .wyoming import error_data, pong_data, tts_info_data
from .wyoming_server import BaseListenerServer

log = logging.getLogger("whisper_app.wyoming")

CHUNK_BYTES = 4096
MAX_REQUESTED_VOICE = 40


def engine_timeout() -> float:
    """TTS_ENGINE_TIMEOUT_SEC: the longest wait for the next audio bytes of a part (default 20 s)."""
    return tts_timeout()


def _requested_name(voice) -> str | None:
    if isinstance(voice, dict):
        name = voice.get("name")
        return name if isinstance(name, str) and name.strip() else None
    return None


def _note(name: str) -> str:
    """The unknown voice name HA asked for, as a short printable note (never the text)."""
    return "".join(c for c in name if c.isprintable())[:MAX_REQUESTED_VOICE]


class TtsListenerServer(BaseListenerServer):
    """A text-to-speech listener. `engine` is a tts.TtsEngine."""

    kind = "tts"

    def __init__(self, cfg, engine, *, max_chars_fn=max_chars, engine_timeout_sec: float | None = None,
                 first_byte_sec: float | None = None, chunk_bytes: int = CHUNK_BYTES, **kw):
        kw.pop("on_result", None)                 # History is for speech-to-text only
        kw.pop("max_stream_sec", None)
        super().__init__(cfg, engine, **kw)
        self.max_chars_fn = max_chars_fn
        self.engine_timeout_sec = engine_timeout_sec
        self.first_byte_sec = first_byte_sec
        frame = WIDTH * CHANNELS
        self.chunk_bytes = max(frame, chunk_bytes - chunk_bytes % frame)

    async def _serve(self, reader, writer, peer) -> None:
        async with aclosing(self._events(reader, writer, peer)) as events:
            async for ev in events:
                if ev.type == "describe":
                    await self._send(writer, "info", self._info())
                elif ev.type == "ping":
                    await self._send(writer, "pong", pong_data(ev.data.get("text")))
                elif ev.type == "synthesize":
                    if not await self._synthesize(writer, peer, ev.data):
                        return          # error{code} with no audio: close, a client may wait for audio-stop/EOF
                # synthesize-start/-chunk/-stop, audio-*, transcribe, ...: ignored

    def _voices(self):
        return voices_for(self.engine.voices(), self.cfg.language)

    def _info(self) -> dict:
        program = self.engine.program(self.cfg.name)
        voices = [{"name": v.name, "description": v.description, "version": v.version,
                   "languages": list(v.languages)} for v in self._voices()]
        return tts_info_data(program_name=self.cfg.name, attribution=program.get("attribution") or {},
                             description=program.get("description") or "", version=program.get("version") or "",
                             voices=voices)

    async def _synthesize(self, writer, peer, data: dict) -> bool:
        """Speak one request. False when it ended in `error{code}` before any audio: the caller then closes the
        connection, because Home Assistant's TTS client may ignore the error event and wait for audio-stop/EOF."""
        at, t0 = datetime.now(timezone.utc), time.monotonic()
        text = data.get("text")
        requested = _requested_name(data.get("voice"))
        voice, source = resolve_voice(requested, self._voices(), self.cfg.voice)
        entry = {"at": at.isoformat(timespec="milliseconds"), "peer": peer, "chars": 0, "voice": voice,
                 "voice_source": source, "parts": 0, "audio_sec": 0.0, "gen_ms": None, "first_audio_ms": None,
                 "engine": self.engine.engine, "outcome": "ok"}
        if source == "unknown":
            entry["requested_voice"] = _note(requested)
        if not isinstance(text, str):
            await self._finish(writer, entry, t0, error="bad_event")
            return False
        entry["chars"] = len(text)
        if len(text) > self.max_chars_fn():
            await self._finish(writer, entry, t0, error="text_too_long")
            return False
        try:
            language = self.cfg.language or speech_language(
                next((v for v in self._voices() if v.name == voice), None))
            parts = split_parts(speech_text(text, language), self.engine.max_part_chars)
        except EngineError as e:                            # more parts than the cap: refused, never cut
            await self._finish(writer, entry, t0, error=e.code)
            return False
        entry["parts"] = len(parts)
        if not parts:
            await self._send(writer, "audio-start", self._fmt())
            await self._send(writer, "audio-stop")
            await self._finish(writer, entry, t0, outcome="empty")
            return True
        sent = 0
        pending = bytearray()
        started = False
        try:
            for i, part in enumerate(parts):
                async for chunk in self._stream(part, voice, first=i == 0):
                    if not started:
                        await self._send(writer, "audio-start", self._fmt())
                        started = True
                        entry["first_audio_ms"] = round((time.monotonic() - t0) * 1000)
                    pending += chunk
                    while len(pending) >= self.chunk_bytes:
                        await self._send(writer, "audio-chunk", self._fmt(), bytes(pending[:self.chunk_bytes]))
                        sent += self.chunk_bytes
                        del pending[:self.chunk_bytes]
        except EngineError as e:
            code = e.code
        except (asyncio.CancelledError, ConnectionError, TimeoutError):
            raise
        except Exception as e:                              # noqa: BLE001 - never the message
            log.error("wyoming tts listener=%s engine failed (%s)", self.cfg.id, type(e).__name__)
            code = "error"
        else:
            code = None
        frame = WIDTH * CHANNELS
        tail = len(pending) - len(pending) % frame
        if tail:
            if not started:
                await self._send(writer, "audio-start", self._fmt())
                started = True
                entry["first_audio_ms"] = round((time.monotonic() - t0) * 1000)
            await self._send(writer, "audio-chunk", self._fmt(), bytes(pending[:tail]))
            sent += tail
        entry["audio_sec"] = round(sent / float(RATE * WIDTH * CHANNELS), 3)
        if code is None:
            if not started:
                await self._send(writer, "audio-start", self._fmt())
            await self._send(writer, "audio-stop")
            await self._finish(writer, entry, t0)
        elif started:
            await self._send(writer, "audio-stop")
            entry["error"] = code
            await self._finish(writer, entry, t0, outcome="partial")
        else:
            await self._finish(writer, entry, t0, error=code)
            return False
        return True

    def _stream(self, part: str, voice: str, *, first: bool = False):
        """One part's PCM, each next block within the engine timeout (else EngineError timeout). The first part's
        first block may take TTS_FIRST_BYTE_SEC (a cold LFM3 load); an explicit `engine_timeout_sec` without
        `first_byte_sec` governs both."""
        wait = self.engine_timeout_sec if self.engine_timeout_sec is not None else engine_timeout()
        if not first:
            return stream_part(self.engine, part, voice, wait)
        if self.first_byte_sec is not None:
            first_wait = self.first_byte_sec
        else:
            first_wait = wait if self.engine_timeout_sec is not None else tts_first_byte_timeout()
        return stream_part(self.engine, part, voice, wait, first_wait)

    async def _finish(self, writer, entry: dict, t0: float, *, outcome: str | None = None,
                      error: str | None = None) -> None:
        entry["gen_ms"] = round((time.monotonic() - t0) * 1000)
        if error is not None:
            entry["outcome"] = error
            await self._send(writer, "error", error_data(error, kind="tts"))
        elif outcome is not None:
            entry["outcome"] = outcome
        self.recent.add(entry)
        log.info("wyoming tts done listener=%s peer=%s chars=%d parts=%d audio_sec=%.2f gen_ms=%d voice=%s "
                 "outcome=%s", self.cfg.id, entry["peer"], entry["chars"], entry["parts"], entry["audio_sec"],
                 entry["gen_ms"], entry["voice"], entry["outcome"])

    @staticmethod
    def _fmt() -> dict:
        return {"rate": RATE, "width": WIDTH, "channels": CHANNELS}


__all__ = ["TtsListenerServer", "CHUNK_BYTES", "engine_timeout"]
