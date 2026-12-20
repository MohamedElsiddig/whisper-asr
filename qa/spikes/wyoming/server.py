#!/usr/bin/env python3
"""P10 S0a (L3): minimal Wyoming STT server for the spike — throwaway, never merged.

Stage: `docs/plans/LAPTOP-GUIDE.md` §L3 (`docs/plans/WYOMING-PLAN.md` §2, §3.5, §5.1, §9 S0a). Two listeners,
10310 `en` and 10312 `ar`, capped framing, `info` advertising exactly the listener's language, and
collected PCM forwarded as a WAV to the live CUDA worker (`POST /v1/audio/transcriptions`,
`model=large-v3`, `language=<listener>`, `Authorization: Bearer $WORKER_TOKEN`).

This is deliberately not the app's protocol code (that is `MW1`, Mac-built): it exists to measure
the wire, the caps and — on the laptop — the peer address a LAN client is seen as.

Caps (all enforced before allocating):

| what | cap |
|---|---|
| header line | 4 KiB |
| additional `data` block | 16 KiB |
| one event's payload | 64 KiB |
| one utterance | 30 s (16 kHz · 2 B · 1 ch = 960 000 B) |
| connections per listener | 4 |

Logging is exactly two lines, and nothing else, ever:

    conn peer=<ip> port=<port> listener=<en|ar>
    done listener=<en|ar> chars=<n> secs=<f>          (+ ` err=<code>` only on a failure)

Never the transcript text, never the token, never the audio. `chars` is the length of the text we
hand back; `secs` is `audio-stop` → `transcript` (the latency a pipeline actually feels).

Environment: `WORKER_URL` (default `http://host.docker.internal:9000`) and `WORKER_TOKEN` (required;
a missing token is exit 64, never a silent unauthenticated run).

Exit: 0 on Ctrl-C, 64 a missing `WORKER_TOKEN` (SIGTERM stops it with 143 — it is `docker stop`).
"""

from __future__ import annotations

import asyncio
import io
import json
import os
import sys
import time
import uuid
import wave
import urllib.error
import urllib.request

MAX_HEADER_BYTES = 4096
MAX_DATA_BYTES = 16384
MAX_PAYLOAD_BYTES = 65536
MAX_UTTERANCE_SEC = 30
MAX_CONNS_PER_LISTENER = 4

SAMPLE_RATE = 16000
SAMPLE_WIDTH = 2
CHANNELS = 1
MAX_PCM_BYTES = MAX_UTTERANCE_SEC * SAMPLE_RATE * SAMPLE_WIDTH * CHANNELS  # 960 000

READ_TIMEOUT = 30.0
WORKER_TIMEOUT = 20.0
MODEL = "large-v3"
VERSION = "1.10.2"

LISTENERS = ((10310, "en"), (10312, "ar"))


def log(line: str) -> None:
    """The only way this process writes to stdout."""
    sys.stdout.write(line + "\n")
    sys.stdout.flush()


class FrameError(Exception):
    """A frame that breaks a cap or the JSON shape; carries the `error` code to send back."""


class WorkerError(Exception):
    """The worker did not answer usably; carries the `error` code to send back."""


class Event:
    __slots__ = ("type", "data", "payload")

    def __init__(self, type_: str, data: dict, payload: bytes) -> None:
        self.type = type_
        self.data = data
        self.payload = payload


async def read_event(reader: asyncio.StreamReader) -> Event:
    """One event: header line, optional data block, optional payload — each capped first."""
    header_raw = await reader.readuntil(b"\n")
    # `readuntil` returns the separator too: the JSON itself is what the 4 KiB cap bounds.
    if len(header_raw) - 1 > MAX_HEADER_BYTES:
        raise FrameError("header_too_large")
    try:
        header = json.loads(header_raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise FrameError("bad_event") from exc
    if not isinstance(header, dict) or not isinstance(header.get("type"), str):
        raise FrameError("bad_event")

    data_length = header.get("data_length") or 0
    payload_length = header.get("payload_length") or 0
    if not isinstance(data_length, int) or isinstance(data_length, bool) or not 0 <= data_length <= MAX_DATA_BYTES:
        raise FrameError("data_too_large")
    if not isinstance(payload_length, int) or isinstance(payload_length, bool) or not 0 <= payload_length <= MAX_PAYLOAD_BYTES:
        raise FrameError("payload_too_large")

    data = header.get("data") or {}
    if not isinstance(data, dict):
        raise FrameError("bad_event")

    if data_length:
        block = await reader.readexactly(data_length)
        try:
            extra = json.loads(block.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise FrameError("bad_event") from exc
        if not isinstance(extra, dict):
            raise FrameError("bad_event")
        data = {**data, **extra}

    payload = await reader.readexactly(payload_length) if payload_length else b""
    return Event(header["type"], data, payload)


async def write_event(writer: asyncio.StreamWriter, type_: str, data: dict | None = None, payload: bytes = b"") -> None:
    """The library's shape: `data` in its own block, payload after it."""
    header: dict[str, object] = {"type": type_, "version": VERSION}
    body = b""
    if data is not None:
        body = json.dumps(data, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        header["data_length"] = len(body)
    if payload:
        header["payload_length"] = len(payload)
    writer.write(json.dumps(header, separators=(",", ":")).encode("utf-8") + b"\n" + body + payload)
    await writer.drain()


def info_data(language: str) -> dict:
    """`info` for one listener: `languages` is exactly this listener's language."""
    return {
        "asr": [
            {
                "name": f"Whisper {language.upper()} (spike)",
                "attribution": {"name": "Whisper ASR console (spike)", "url": "https://github.com/openai/whisper"},
                "installed": True,
                "description": "Local Whisper via the live CUDA worker (S0a spike)",
                "version": VERSION,
                "models": [
                    {
                        "name": MODEL,
                        "attribution": {"name": "OpenAI", "url": "https://github.com/openai/whisper"},
                        "installed": True,
                        "description": "Whisper Large-v3",
                        "version": MODEL,
                        "languages": [language],
                    }
                ],
                "supports_transcript_streaming": False,
                "requires_external_vad": True,
                "prefers_auto_gain_enabled": True,
                "prefers_noise_reduction_enabled": True,
            }
        ],
        "tts": [],
        "handle": [],
        "intent": [],
        "wake": [],
        "mic": [],
        "snd": [],
    }


def wav_bytes(pcm: bytes) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(CHANNELS)
        handle.setsampwidth(SAMPLE_WIDTH)
        handle.setframerate(SAMPLE_RATE)
        handle.writeframes(pcm)
    return buffer.getvalue()


def _multipart(fields: dict[str, str], content: bytes) -> tuple[str, bytes]:
    boundary = "----wyomingspike" + uuid.uuid4().hex
    parts: list[bytes] = []
    for name, value in fields.items():
        parts.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode("utf-8")
        )
    parts.append(
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="utterance.wav"\r\n'
        f"Content-Type: audio/wav\r\n\r\n".encode("utf-8")
        + content
        + b"\r\n"
    )
    parts.append(f"--{boundary}--\r\n".encode("utf-8"))
    return boundary, b"".join(parts)


def _post_worker(wav: bytes, language: str) -> str:
    """Blocking worker call; runs in a thread so the event loop (and `/health` of this spike) stays live."""
    worker_url = (os.environ.get("WORKER_URL") or "http://host.docker.internal:9000").rstrip("/")
    token = os.environ.get("WORKER_TOKEN") or ""
    boundary, body = _multipart({"model": MODEL, "language": language, "response_format": "json"}, wav)
    request = urllib.request.Request(
        worker_url + "/v1/audio/transcriptions",
        data=body,
        method="POST",
        headers={
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "Authorization": f"Bearer {token}",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=WORKER_TIMEOUT) as response:
            raw = response.read()
    except urllib.error.HTTPError as exc:
        # The body can echo the audio or an upstream message: never log it, only the status.
        raise WorkerError(f"http_{exc.code}") from exc
    except TimeoutError as exc:
        raise WorkerError("timeout") from exc
    except (urllib.error.URLError, OSError) as exc:
        raise WorkerError("unreachable") from exc
    try:
        parsed = json.loads(raw or b"{}")
    except ValueError as exc:
        raise WorkerError("bad_response") from exc
    text = parsed.get("text") if isinstance(parsed, dict) else None
    if not isinstance(text, str):
        raise WorkerError("bad_response")
    return text


async def transcribe(pcm: bytes, language: str) -> str:
    return await asyncio.to_thread(_post_worker, wav_bytes(pcm), language)


async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter, port: int, language: str) -> None:
    total = 0
    state = {"audio": bytearray(), "rate": SAMPLE_RATE, "width": SAMPLE_WIDTH, "channels": CHANNELS}

    def reset() -> None:
        state["audio"] = bytearray()
        state["rate"] = SAMPLE_RATE
        state["width"] = SAMPLE_WIDTH
        state["channels"] = CHANNELS

    try:
        while True:
            try:
                event = await asyncio.wait_for(read_event(reader), READ_TIMEOUT)
            except asyncio.TimeoutError:
                return
            except (asyncio.IncompleteReadError, ConnectionResetError, BrokenPipeError):
                return
            except asyncio.LimitOverrunError:
                await write_event(writer, "error", {"text": "header_too_large", "code": "header_too_large"})
                return
            except FrameError as exc:
                await write_event(writer, "error", {"text": str(exc), "code": str(exc)})
                return

            if event.type == "describe":
                await write_event(writer, "info", info_data(language))
            elif event.type == "ping":
                await write_event(writer, "pong", event.data or {})
            elif event.type == "transcribe":
                # HA opens one connection per request, but a connection may carry several: reset here.
                reset()
            elif event.type == "audio-start":
                reset()
                rate = event.data.get("rate")
                width = event.data.get("width")
                channels = event.data.get("channels")
                if rate != SAMPLE_RATE or width != SAMPLE_WIDTH or channels != CHANNELS:
                    await write_event(writer, "error", {"text": "bad_format", "code": "bad_format"})
                    return
            elif event.type == "audio-chunk":
                if event.data.get("width") != SAMPLE_WIDTH or event.data.get("channels") != CHANNELS:
                    await write_event(writer, "error", {"text": "bad_format", "code": "bad_format"})
                    return
                if len(state["audio"]) + len(event.payload) > MAX_PCM_BYTES:
                    # Checked before extending: nothing past the 30 s cap is ever buffered.
                    await write_event(writer, "error", {"text": "utterance_too_long", "code": "utterance_too_long"})
                    return
                state["audio"].extend(event.payload)
                if len(state["audio"]) > MAX_PCM_BYTES:
                    await write_event(writer, "error", {"text": "utterance_too_long", "code": "utterance_too_long"})
                    return
            elif event.type == "audio-stop":
                started = time.monotonic()
                pcm = bytes(state["audio"])
                if not pcm:
                    text = ""  # silence: no engine call, an empty transcript
                else:
                    try:
                        text = await transcribe(pcm, language)
                    except WorkerError as exc:
                        log(f"done listener={language} chars=0 secs={time.monotonic() - started:.3f} err={exc}")
                        await write_event(writer, "error", {"text": str(exc), "code": str(exc)})
                        return
                secs = time.monotonic() - started
                total = len(text)
                log(f"done listener={language} chars={total} secs={secs:.3f}")
                await write_event(writer, "transcript", {"text": text, "language": language})
                reset()
            # anything else (select-program, transcript-start, …) is ignored, as the spec requires.
    except (ConnectionResetError, BrokenPipeError):
        return
    finally:
        try:
            writer.close()
        except OSError:
            pass
        _connections[port] -= 1


_connections: dict[int, int] = {port: 0 for port, _ in LISTENERS}


async def accept(reader: asyncio.StreamReader, writer: asyncio.StreamWriter, port: int, language: str) -> None:
    if _connections[port] >= MAX_CONNS_PER_LISTENER:
        writer.close()  # over the cap: close before reading a byte, do not log anything
        return
    _connections[port] += 1
    peer = writer.get_extra_info("peername") or ("?", 0)
    log(f"conn peer={peer[0]} port={port} listener={language}")
    await handle(reader, writer, port, language)


async def main() -> int:
    if not (os.environ.get("WORKER_TOKEN") or ""):
        # Fail closed: an unauthenticated listener would answer 401 to every request, not measure anything.
        sys.stderr.write("WORKER_TOKEN is required\n")
        return 64
    servers = []
    for port, language in LISTENERS:
        # `limit` only bounds readuntil: the header line cap is enforced above, in read_event.
        servers.append(
            await asyncio.start_server(
                lambda r, w, p=port, lang=language: accept(r, w, p, lang),
                host="0.0.0.0",
                port=port,
                limit=MAX_HEADER_BYTES + 1,
            )
        )
    await asyncio.gather(*(server.serve_forever() for server in servers))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(asyncio.run(main()))
    except KeyboardInterrupt:
        sys.exit(0)
