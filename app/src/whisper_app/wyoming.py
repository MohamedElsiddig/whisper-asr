"""Wyoming protocol framing (P10 S1, docs/plans/WYOMING-PLAN.md §2, §3.2): a small, capped reader and writer.

An event on the wire is a JSON header line, an optional `data_length` block of JSON (merged over the header's
`data`), then an optional `payload_length` block of raw bytes (PCM audio). The `wyoming` library reads both blocks
with an uncapped `readexactly`; on an unauthenticated port that is a memory DoS, so every length is checked
against its cap **before** anything is read or allocated.

Pure module: no app imports. The `wyoming` package is only a test dependency (the compatibility reference).
"""
import asyncio
import json
from dataclasses import dataclass, field

PROTOCOL_VERSION = "1.10.2"
MAX_HEADER_BYTES = 65_536
MAX_DATA_BYTES = 65_536
MAX_PAYLOAD_BYTES = 262_144

FRAME_CODES = ("header_too_large", "data_too_large", "payload_too_large", "bad_event")

# Fixed English sentences per `error` code: the text we send never carries an exception or worker message.
ERROR_TEXT = {
    "header_too_large": "The event header is too large.",
    "data_too_large": "The event data block is too large.",
    "payload_too_large": "The event payload is too large.",
    "bad_event": "The event could not be parsed.",
    "bad_format": "The audio format is not supported (16-bit PCM, 1 or 2 channels, 8-48 kHz).",
    "offline": "The transcription engine is offline.",
    "busy": "The transcription engine is busy; try again.",
    "model_missing": "The transcription model is not installed on the worker.",
    "timeout": "The transcription engine did not answer in time.",
    "error": "The transcription failed.",
    "no_vram": "The transcription engine has no free GPU memory right now; try again.",
    # stage MT: TTS-only codes (the STT wording above is never used for them)
    "engine_unavailable": "The speech engine is not available.",
    "text_too_long": "The text is too long to speak.",
}

# Fixed TTS sentences (stage MT): same codes, speech wording. `error_data(code, kind="tts")` picks these.
TTS_ERROR_TEXT = {
    **ERROR_TEXT,
    "offline": "The speech engine is offline.",
    "busy": "The speech engine is busy; try again.",
    "model_missing": "The voice model is not installed.",
    "timeout": "The speech engine did not answer in time.",
    "error": "The speech could not be made.",
    "unknown_voice": "That voice is not available.",
    "no_vram": "The speech engine has no free GPU memory right now; try again.",
}

ASR_LANGUAGES = {"en": ["en"], "ar": ["ar"], "auto": ["ar", "en"]}
WHISPER_URL = "https://github.com/openai/whisper"


class FrameError(Exception):
    """A frame that breaks a cap or the JSON shape. `.code` is the `error` code sent back before closing."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Event:
    type: str
    data: dict = field(default_factory=dict)
    payload: bytes = b""


def _length(header: dict, key: str, cap: int, code: str) -> int:
    v = header.get(key)
    if v is None:
        return 0
    if not isinstance(v, int) or isinstance(v, bool) or v < 0:
        raise FrameError("bad_event")
    if v > cap:
        raise FrameError(code)
    return v


def _json_object(raw: bytes) -> dict:
    try:
        obj = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError) as exc:   # RecursionError: deeply nested JSON
        raise FrameError("bad_event") from exc
    if not isinstance(obj, dict):
        raise FrameError("bad_event")
    return obj


async def read_event(reader: asyncio.StreamReader, *, max_header: int = MAX_HEADER_BYTES,
                     max_data: int = MAX_DATA_BYTES, max_payload: int = MAX_PAYLOAD_BYTES) -> Event | None:
    """One event, or None when the peer has gone (clean EOF, or EOF in the middle of an event).

    The server creates its reader with `limit=max_header + 1`, so an over-long header line raises
    LimitOverrunError inside `readuntil` before more than the cap is buffered. Lengths are checked before
    `readexactly`, so a huge `data_length`/`payload_length` never allocates or waits for its body."""
    try:
        line = await reader.readuntil(b"\n")
    except asyncio.IncompleteReadError:
        return None
    except (asyncio.LimitOverrunError, ValueError) as exc:
        raise FrameError("header_too_large") from exc
    if len(line) - 1 > max_header:
        raise FrameError("header_too_large")
    header = _json_object(line[:-1])
    if not isinstance(header.get("type"), str) or not header["type"]:
        raise FrameError("bad_event")
    data = header.get("data")
    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise FrameError("bad_event")
    data_length = _length(header, "data_length", max_data, "data_too_large")
    payload_length = _length(header, "payload_length", max_payload, "payload_too_large")
    try:
        if data_length:
            data = {**data, **_json_object(await reader.readexactly(data_length))}
        payload = await reader.readexactly(payload_length) if payload_length else b""
    except asyncio.IncompleteReadError:
        return None
    return Event(header["type"], data, payload)


def encode_event(type: str, data: dict | None = None, payload: bytes = b"") -> bytes:
    """The library's wire shape: `data` always in its own block, `version` in the header."""
    header: dict = {"type": type, "version": PROTOCOL_VERSION}
    body = b""
    if data:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        header["data_length"] = len(body)
    if payload:
        header["payload_length"] = len(payload)
    return json.dumps(header, ensure_ascii=False).encode("utf-8") + b"\n" + body + (payload or b"")


async def write_event(writer: asyncio.StreamWriter, type: str, data: dict | None = None,
                      payload: bytes = b"") -> None:
    writer.write(encode_event(type, data, payload))
    await writer.drain()


# ---------------------------------------------------------------- event builders
def info_languages(language: str) -> list[str]:
    """`info` languages are exactly the listener's language (auto -> both)."""
    return list(ASR_LANGUAGES[language])


def info_data(*, program_name: str, model_name: str, model_description: str, languages: list[str],
              version: str, model_attribution: dict | None = None, description: str | None = None) -> dict:
    """`info` for one listener (WYOMING-PLAN §2.3). `installed` is always true while the listener runs, so Home
    Assistant keeps the entity even when the engine is offline (a request then gets an `error`)."""
    return {
        "asr": [{
            "name": program_name,
            "attribution": {"name": "Whisper ASR console", "url": WHISPER_URL},
            "installed": True,
            "description": description or "Local Whisper via the Whisper ASR console",
            "version": version,
            "models": [{
                "name": model_name,
                "attribution": dict(model_attribution or {"name": "OpenAI", "url": WHISPER_URL}),
                "installed": True,
                "description": model_description,
                "version": None,
                "languages": list(languages),
            }],
            "supports_transcript_streaming": False,
            "requires_external_vad": True,
            "prefers_auto_gain_enabled": True,
            "prefers_noise_reduction_enabled": True,
        }],
        "tts": [], "handle": [], "intent": [], "wake": [], "mic": [], "snd": [],
    }


def tts_info_data(*, program_name: str, attribution: dict, description: str, version: str,
                  voices: list[dict]) -> dict:
    """`info` for one TTS listener (stage MT). Every TtsProgram/TtsVoice field is present: with wyoming >= 1.10 a
    voice missing `attribution`, `installed`, `description` or `version` makes Home Assistant find zero voices.
    `voices` items: {name, description, version, languages}; each gets the program's attribution and installed.
    Streaming synthesis is not offered (HA then sends one `synthesize` per answer)."""
    attr = {"name": str(attribution.get("name") or ""), "url": str(attribution.get("url") or "")}
    return {
        "asr": [],
        "tts": [{
            "name": program_name,
            "attribution": dict(attr),
            "installed": True,
            "description": description,
            "version": version,
            "voices": [{
                "name": v["name"],
                "attribution": dict(attr),
                "installed": True,
                "description": v["description"],
                "version": v.get("version") or version,
                "languages": list(v["languages"]),
                "speakers": None,
            } for v in voices],
            "supports_synthesize_streaming": False,
        }],
        "handle": [], "intent": [], "wake": [], "mic": [], "snd": [],
    }


def transcript_data(text: str, language: str | None) -> dict:
    out = {"text": text}
    if language:
        out["language"] = language
    return out


def error_data(code: str, text: str | None = None, kind: str = "stt") -> dict:
    """`error` data: the code and a fixed English sentence for it. Callers pass `text` only as another fixed
    sentence (e.g. EngineError.message), never an exception's or worker's text. Unknown codes become `error`.
    `kind="tts"` uses the speech wording (TTS_ERROR_TEXT) and ignores `text`."""
    table = TTS_ERROR_TEXT if kind == "tts" else ERROR_TEXT
    code = code if code in table else "error"
    return {"text": table[code] if kind == "tts" else (text or table[code]), "code": code}


def pong_data(text: str | None = None) -> dict:
    return {"text": text} if isinstance(text, str) else {}


__all__ = ["PROTOCOL_VERSION", "MAX_HEADER_BYTES", "MAX_DATA_BYTES", "MAX_PAYLOAD_BYTES", "FrameError", "Event",
           "read_event", "encode_event", "write_event", "info_languages", "info_data", "transcript_data",
           "error_data", "pong_data", "ERROR_TEXT", "TTS_ERROR_TEXT", "tts_info_data"]
