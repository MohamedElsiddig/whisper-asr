"""Text-to-speech core (P10 stage MT, docs/plans/WYOMING-PLAN.md, decisions #60, 60a-60d): the engine interface, the
part splitter, voice resolution and the WAV wrapper shared by the Wyoming TTS listener, the console's sample and
`/v1/audio/speech`.

Engines (`tts_paradee.ParadeeEngine`, `tts_supertonic.SupertonicEngine`) stream raw PCM s16le 24 kHz mono for one *part* at a
time; callers split the text with `split_parts` first so a long answer starts speaking after its first sentence.
Errors are `utterance.EngineError(code)` with a fixed sentence, never an engine's own text.

Never logs the text.
"""
import asyncio
import os
import re
import struct
from dataclasses import dataclass
from typing import AsyncIterator, Protocol

from .tts_markdown import strip_markdown
from .tts_en_numbers import english_decimals
from .tts_emoji import strip_emoji
from .ar_numbers import normalize as _ar_normalize
from .utterance import EngineError

RATE, WIDTH, CHANNELS = 24000, 2, 1
# Owner default (60c): text longer than this is refused (`text_too_long`), never truncated. Env TTS_MAX_CHARS.
DEFAULT_MAX_CHARS = 5000
MAX_PARTS = 40

# Fixed sample sentences per language (owner default 60b: the Arabic one is the owner's). The console's sample and
# a listener's Test always speak these; a client never sends its own sample text.
SAMPLE = {"en": "Hello, I'm your Home Assistant voice. The kitchen light is on.",
          "ar": "مرحبًا، أنا صوت مساعدك المنزلي. ضوء المطبخ مُضاء."}

ENGINE_STATE_REASONS = ("model_missing", "offline", "not_supported", "loading")


def max_chars() -> int:
    """TTS_MAX_CHARS (default 5000); a bad or non-positive value falls back to the default."""
    try:
        v = int(os.environ.get("TTS_MAX_CHARS", DEFAULT_MAX_CHARS))
    except ValueError:
        return DEFAULT_MAX_CHARS
    return v if v > 0 else DEFAULT_MAX_CHARS


@dataclass(frozen=True)
class TtsVoice:
    name: str
    description: str
    languages: tuple[str, ...]
    version: str
    default: bool = False


class TtsEngine(Protocol):
    engine: str            # "paradee" | "supertonic"
    model_id: str          # "paradee-8m-v1.2" | "supertonic-3"
    rate: int              # 24000
    width: int             # 2
    channels: int          # 1
    max_part_chars: int    # paradee 350

    def voices(self) -> list[TtsVoice]: ...

    def program(self, listener_name: str) -> dict: ...  # {"attribution": {"name","url"}, "description", "version"}

    async def state(self) -> tuple[bool, str | None]: ...  # (ready, reason)

    def synthesize(self, part: str, voice: str) -> AsyncIterator[bytes]: ...  # PCM s16le 24 kHz mono


def encodable(text) -> bool:
    """True when `text` is a str that encodes as UTF-8 (False for e.g. a lone surrogate from JSON "\\ud800")."""
    if not isinstance(text, str):
        return False
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


# ---------------------------------------------------------------- speech text
def speech_text(text: str, language: str | None) -> str:
    """The text as it is spoken: Markdown formatting and emoji are removed for every language (tts_markdown, tts_emoji); for Arabic ("ar", "ar-SA"), digits become words (ar_numbers: times, dates, money,
    gender agreement). Call it BEFORE `split_parts`, so a part never cuts a number. English decimals are read with "point" (tts_en_numbers). Any other language, or text
    without digits, comes back unchanged; it never raises and never logs the text."""
    text = strip_emoji(strip_markdown(text))
    if isinstance(language, str) and language.strip().lower().split("-")[0].split("_")[0] == "ar":
        return _ar_normalize(text)
    if isinstance(language, str) and language.strip().lower().split("-")[0].split("_")[0] == "en":
        return english_decimals(text)
    return text


def speech_language(voice: "TtsVoice | None", model_languages: tuple[str, ...] = ()) -> str | None:
    """The language a voice speaks (its first), else the model's first, for `speech_text` where no listener
    language exists (the REST endpoints)."""
    if voice is not None and voice.languages:
        return voice.languages[0]
    return model_languages[0] if model_languages else None


# ---------------------------------------------------------------- splitting
_SENTENCE = re.compile(r"[^.!?…؟\n]*(?:[.!?…؟]+[\"'”’)\]]*|\n+|$)")
_CLAUSE = re.compile(r"[^،,;؛]*(?:[،,;؛]+|$)")


def _pieces(text: str, pattern: re.Pattern) -> list[str]:
    return [m.group(0) for m in pattern.finditer(text) if m.group(0)]


def _by_spaces(piece: str, max_chars: int) -> list[str]:
    out: list[str] = []
    cur = ""
    for word in piece.split():
        while len(word) > max_chars:          # one "word" longer than a part: hard cut
            if cur:
                out.append(cur)
                cur = ""
            out.append(word[:max_chars])
            word = word[max_chars:]
        if not word:
            continue
        if cur and len(cur) + 1 + len(word) > max_chars:
            out.append(cur)
            cur = word
        else:
            cur = f"{cur} {word}" if cur else word
    if cur:
        out.append(cur)
    return out


def _fit(piece: str, max_chars: int) -> list[str]:
    """One sentence -> pieces of at most max_chars: clauses first, then spaces."""
    piece = piece.strip()
    if len(piece) <= max_chars:
        return [piece] if piece else []
    out: list[str] = []
    for clause in _pieces(piece, _CLAUSE):
        clause = clause.strip()
        if not clause:
            continue
        out.extend([clause] if len(clause) <= max_chars else _by_spaces(clause, max_chars))
    return out


def split_parts(text: str, max_chars: int, max_parts: int = MAX_PARTS) -> list[str]:
    """Text -> parts of at most `max_chars` characters, packed greedily from whole sentences (ends . ! ? … ؟ and
    new lines), a too-long sentence split at ، , ; then at spaces. Never returns an empty or blank part. Text that
    needs more than `max_parts` parts is refused with EngineError("text_too_long") — never silently cut (callers
    cap the text first with TTS_MAX_CHARS, so with the engines' part sizes this is a backstop)."""
    if max_chars < 1:
        raise ValueError("max_chars must be >= 1")
    pieces: list[str] = []
    for sentence in _pieces(text or "", _SENTENCE):
        pieces.extend(_fit(sentence, max_chars))
    parts: list[str] = []
    cur = ""
    for p in pieces:
        if cur and len(cur) + 1 + len(p) > max_chars:
            parts.append(cur)
            cur = p
        else:
            cur = f"{cur} {p}" if cur else p
    if cur:
        parts.append(cur)
    parts = [p for p in parts if p.strip()]
    if len(parts) > max_parts:
        raise EngineError("text_too_long")
    return parts


# ---------------------------------------------------------------- voices
def voices_for(voices, language: str | None) -> list[TtsVoice]:
    """The voices that speak `language` (a listener speaks one language).
    No language, or none tagged with it -> every voice, so a listener never ends up with nothing to offer."""
    match = [v for v in voices if language in v.languages]
    return match if match else list(voices)


def language_default(voices, language: str | None) -> str | None:
    """The default voice for `language`: the engine's default when it speaks it, else the first that does."""
    vs = voices_for(voices, language)
    return next((v.name for v in vs if v.default), vs[0].name if vs else None)


def resolve_voice(requested: str | None, voices: list[TtsVoice], default: str | None) -> tuple[str, str]:
    """(voice, source). Home Assistant's choice always wins when it names one of the engine's voices (`ha`); none
    -> the listener's default (`default`); an unknown name -> the default (`unknown`, the caller notes the name).
    The default falls back to the engine's own default voice, then its first one."""
    names = [v.name for v in voices]
    fallback = default if default in names else next((v.name for v in voices if v.default),
                                                      names[0] if names else (default or ""))
    if isinstance(requested, str) and requested.strip():
        if requested in names:
            return requested, "ha"
        return fallback, "unknown"
    return fallback, "default"


# ---------------------------------------------------------------- WAV
def wav_bytes(pcm: bytes, rate: int = RATE, width: int = WIDTH, channels: int = CHANNELS) -> bytes:
    """A canonical 44-byte-header PCM WAV around `pcm` (a trailing partial frame is dropped)."""
    frame = width * channels
    pcm = pcm[: len(pcm) - len(pcm) % frame] if frame else pcm
    header = b"RIFF" + struct.pack("<I", 36 + len(pcm)) + b"WAVE" + b"fmt " + struct.pack(
        "<IHHIIHH", 16, 1, channels, rate, rate * frame, frame, width * 8) + b"data" + struct.pack("<I", len(pcm))
    return header + pcm


# ---------------------------------------------------------------- streaming
async def stream_part(engine: "TtsEngine", part: str, voice: str, timeout: float, first_timeout: float | None = None):
    """One part's PCM from `engine`, each next block within `timeout` seconds (else EngineError timeout); the first
    block within `first_timeout` when given (a request's first part: the engine may still be loading). The engine's
    stream is always closed, also when the caller stops early."""
    gen = engine.synthesize(part, voice)
    it = gen.__aiter__()
    wait = timeout if first_timeout is None else max(timeout, first_timeout)
    try:
        while True:
            try:
                chunk = await asyncio.wait_for(it.__anext__(), wait)
            except StopAsyncIteration:
                return
            except TimeoutError:
                raise EngineError("timeout") from None
            wait = timeout
            if chunk:
                yield chunk
    finally:
        aclose = getattr(gen, "aclose", None)
        if aclose is not None:
            try:
                await aclose()
            except Exception:                           # noqa: BLE001 - closing a stream that already failed
                pass


def audio_sec(n_bytes: int, rate: int = RATE, width: int = WIDTH, channels: int = CHANNELS) -> float:
    return round(n_bytes / float(rate * width * channels), 3)


__all__ = ["TtsVoice", "TtsEngine", "encodable", "split_parts", "voices_for", "language_default", "resolve_voice",
           "wav_bytes", "audio_sec", "SAMPLE", "RATE", "WIDTH", "CHANNELS", "DEFAULT_MAX_CHARS", "MAX_PARTS",
           "max_chars", "ENGINE_STATE_REASONS", "stream_part", "speech_text", "speech_language"]
