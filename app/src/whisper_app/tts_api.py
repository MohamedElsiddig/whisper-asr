"""Text-to-speech in the console and over the OpenAI shape (P10 stage MT, decisions #60b/60c; docs/API-CONTRACT.md
"Text-to-speech").

    GET    /api/tts/models                        the voice-model rows + the fixed sample sentences
    POST   /api/tts/models/{id}/download          202 started · 200 already there · 409 busy|downloading|not_supported|
                                                  refused · 503 host_offline · 404
    POST   /api/tts/models/{id}/download/cancel   the row · 409 not_downloading
    DELETE /api/tts/models/{id}[?force=1]         409 model_in_use {listeners, message} while an enabled listener uses
                                                  it; force=1 stops + disables them first -> {removed, stopped}
    POST   /api/tts/sample {model, voice}         audio/wav (24 kHz mono s16) of the fixed sentence in the voice's
                                                  language (the client never sends text); X-Audio-Sec, X-Gen-Ms
    POST   /v1/audio/speech                       {model: paradee|supertonic, input, voice, response_format: wav|pcm|mp3|opus|aac|flac}
           /openai/v1/audio/speech

Behind the access password like every route; the console's writes refuse a cross-site browser (`check_origin`). The
input text is never logged, stored or echoed (errors carry fixed sentences). Input that is not valid Unicode text
(e.g. a lone surrogate) is 400 `invalid_input` before any engine call. The first part's first audio may take
TTS_FIRST_BYTE_SEC (a cold engine load), every next block TTS_ENGINE_TIMEOUT_SEC. A WAV answer (and the sample) stops
between parts once the client has gone (nothing is sent back; logged as `outcome=client_gone`).
"""
import asyncio
import logging
import time

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, ConfigDict

from .host_api import check_origin
from .openai_api import PREFIXES, _authorized, oai_error
from .tts import (RATE, SAMPLE, audio_sec, encodable, max_chars, resolve_voice, speech_language, speech_text, split_parts,
                  stream_part, wav_bytes)
from .utterance import EngineError
from .voice_models import ENGINE_MODEL, REGISTRY, VoiceError, sample_text
from .worker_client import tts_first_byte_timeout, tts_timeout

log = logging.getLogger(__name__)

# EngineError code -> (HTTP status, API code)
ENGINE_STATUS = {"model_missing": (409, "model_missing"), "offline": (503, "offline"), "no_vram": (507, "no_vram"),
                 "timeout": (504, "timeout"), "busy": (409, "busy"), "engine_unavailable": (409, "not_supported"),
                 "text_too_long": (413, "text_too_long"), "error": (502, "error")}
ENGINE_TEXT = {"model_missing": "The voice model is not installed.", "offline": "The speech engine is offline.",
               "no_vram": "Not enough free GPU memory for the voice right now.",
               "timeout": "The speech engine did not answer in time.", "busy": "The speech engine is busy; try again.",
               "not_supported": "This worker has no text-to-speech — update the worker.",
               "text_too_long": "The text is too long to speak.", "error": "The speech could not be made."}


COMPANION_TOO_OLD = "The voice companion has no Arabic voice — update it (make tts-up)."


def _engine_text(code: str, model) -> str:
    if code == "not_supported" and model.engine == "supertonic":      # an old companion image, not a worker
        return COMPANION_TOO_OLD
    return ENGINE_TEXT[code]


class SampleBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model: str
    voice: str | None = None


class SpeechBody(BaseModel):
    model_config = ConfigDict(extra="ignore")      # OpenAI clients send `speed`, `instructions`, ...
    model: str
    input: str
    voice: str | None = None
    response_format: str = "wav"


def _error(status: int, code: str, message: str, **extra) -> JSONResponse:
    return JSONResponse({"error": message, "detail": message, "code": code, **extra}, status_code=status)


def _voice_error(e: VoiceError) -> JSONResponse:
    return _error(e.status, e.code, e.message, **e.extra)


def _model_for(name: str):
    """A registry id or an engine name ("paradee", "supertonic") -> the VoiceModel, or None."""
    if name in REGISTRY:
        return REGISTRY[name]
    mid = ENGINE_MODEL.get(name)
    return REGISTRY[mid] if mid else None


def _engine(svc, model):
    return {"paradee": svc.paradee, "supertonic": svc.supertonic}[model.engine]


class ClientGone(Exception):
    """The HTTP client disconnected while its WAV was being made: stop, send nothing."""


def _part_waits(i: int) -> tuple[float, float | None]:
    """(timeout between blocks, first-block timeout) for part number `i`: only a request's first part waits
    TTS_FIRST_BYTE_SEC for its first audio (the engine may be loading)."""
    return tts_timeout(), (tts_first_byte_timeout() if i == 0 else None)


async def _speak_all(engine, text: str, voice: str, request: Request | None = None) -> tuple[bytes, int, int]:
    """All PCM for `text` (split into parts), (pcm, parts, gen_ms). EngineError on failure; ClientGone when
    `request`'s client disconnected (checked before every part after the first)."""
    parts = split_parts(text, engine.max_part_chars)
    pcm = bytearray()
    t0 = time.monotonic()
    for i, part in enumerate(parts):
        if i and request is not None and await request.is_disconnected():
            raise ClientGone()
        async for chunk in stream_part(engine, part, voice, *_part_waits(i)):
            pcm += chunk
    return bytes(pcm[: len(pcm) - len(pcm) % 2]), len(parts), round((time.monotonic() - t0) * 1000)


def _gone(model_id: str, voice: str, chars: int, t0: float) -> Response:
    log.info("tts speech model=%s voice=%s chars=%d gen_ms=%d outcome=client_gone", model_id, voice, chars,
             round((time.monotonic() - t0) * 1000))
    return Response(status_code=499)


def build_router() -> APIRouter:
    r = APIRouter(prefix="/api/tts")

    def svc(request: Request):
        return request.app.state.services

    @r.get("/models")
    async def models(request: Request):
        return {"models": await svc(request).voice_models.rows(), "sample": dict(SAMPLE)}

    @r.post("/models/{mid}/download")
    async def download(request: Request, mid: str):
        check_origin(request)
        try:
            status, row = await svc(request).voice_models.download(mid)
        except VoiceError as e:
            return _voice_error(e)
        return JSONResponse(row, status_code=status)

    @r.post("/models/{mid}/download/cancel")
    async def cancel(request: Request, mid: str):
        check_origin(request)
        try:
            return await svc(request).voice_models.cancel(mid)
        except VoiceError as e:
            return _voice_error(e)

    @r.delete("/models/{mid}")
    async def delete(request: Request, mid: str, force: int = 0):
        check_origin(request)
        try:
            out = await svc(request).voice_models.delete(mid, force=bool(force))
        except VoiceError as e:
            return _voice_error(e)
        svc(request).tts_samples.clear(mid)
        return out

    @r.post("/sample")
    async def sample(request: Request, body: SampleBody):
        check_origin(request)
        model = _model_for(body.model)
        if model is None:
            return _error(404, "not_found", "No such voice model.")
        engine = _engine(svc(request), model)
        voices = engine.voices()
        if body.voice is not None and body.voice not in {v.name for v in voices}:
            return _error(422, "unknown_voice", "That voice is not available for this model.")
        voice, _src = resolve_voice(body.voice, voices, None)
        chosen = next((v for v in voices if v.name == voice), None)
        text = speech_text(sample_text(model, chosen), speech_language(chosen, model.languages))
        key = (model.id, model.revision, voice)
        hit = svc(request).tts_samples.get(key)
        if hit is None:
            t0 = time.monotonic()
            try:
                pcm, _parts, gen_ms = await _speak_all(engine, text, voice, request)
            except ClientGone:
                return _gone(model.id, voice, len(text), t0)
            except EngineError as e:
                status, code = ENGINE_STATUS.get(e.code, (502, "error"))
                return _error(status, code, _engine_text(code, model))
            hit = (wav_bytes(pcm), audio_sec(len(pcm)), gen_ms)
            svc(request).tts_samples.put(key, hit)
            log.info("tts sample model=%s voice=%s audio_sec=%.2f gen_ms=%d", model.id, voice, hit[1], gen_ms)
        wav, secs, gen_ms = hit
        return Response(wav, media_type="audio/wav",
                        headers={"X-Audio-Sec": f"{secs:.3f}", "X-Gen-Ms": str(gen_ms), "Cache-Control": "no-store"})

    return r


# OpenAI's other response formats (clients such as Chapper default to mp3): ffmpeg args + media type.
ENCODED = {
    "mp3": (["-c:a", "libmp3lame", "-b:a", "128k", "-f", "mp3"], "audio/mpeg"),
    "opus": (["-c:a", "libopus", "-b:a", "48k", "-f", "ogg"], "audio/ogg"),
    "aac": (["-c:a", "aac", "-b:a", "96k", "-f", "adts"], "audio/aac"),
    "flac": (["-c:a", "flac", "-f", "flac"], "audio/flac"),
}


async def _encode(pcm: bytes, fmt: str) -> bytes:
    """The whole answer (s16le mono at the TTS rate) through ffmpeg into `fmt`; raises RuntimeError on failure."""
    proc = await asyncio.create_subprocess_exec(
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "s16le", "-ar", str(RATE), "-ac", "1", "-i", "pipe:0",
        *ENCODED[fmt][0], "pipe:1",
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    out, err = await asyncio.wait_for(proc.communicate(pcm), timeout=60)
    if proc.returncode != 0 or not out:
        raise RuntimeError(err.decode(errors="replace")[-200:] or f"ffmpeg exit {proc.returncode}")
    return out


def build_speech_router(prefix: str) -> APIRouter:
    r = APIRouter(prefix=prefix)

    @r.post("/audio/speech")
    async def speech(request: Request, body: SpeechBody):
        svc = request.app.state.services
        if not _authorized(request):
            return oai_error(401, "invalid API key", code="invalid_api_key")
        model = _model_for(body.model)
        if model is None:
            return oai_error(404, "unknown model; use paradee or supertonic", "model", "model_not_found")
        if body.response_format not in ("wav", "pcm", *ENCODED):
            return oai_error(400, "response_format must be wav, pcm, mp3, opus, aac or flac", "response_format",
                             "unsupported_format")
        if not encodable(body.input):
            return oai_error(400, "input is not valid text", "input", "invalid_input")
        if len(body.input) > max_chars():
            return oai_error(413, f"input is longer than {max_chars()} characters", "input", "text_too_long")
        engine = _engine(svc, model)
        voices = engine.voices()
        short = [v.name for v in voices if body.voice and v.name.split("_", 1)[-1] == body.voice]
        if body.voice and body.voice not in {v.name for v in voices} and len(short) == 1:
            body.voice = short[0]                           # clients like Chapper send "heart" for "af_heart"
        if body.voice is not None and body.voice not in {v.name for v in voices}:
            names = ", ".join(v.name for v in voices)
            return oai_error(422, f"unknown voice; this model has: {names}", "voice", "unknown_voice")
        voice, _src = resolve_voice(body.voice, voices, None)
        chosen = next((v for v in voices if v.name == voice), None)
        text = speech_text(body.input, speech_language(chosen, model.languages))   # Arabic digits -> words
        try:
            if not split_parts(text, engine.max_part_chars):
                return oai_error(400, "input is empty", "input", "empty_input")
        except EngineError as e:                            # more parts than the cap: refused, never cut
            return _engine_oai_error(e, model)
        if body.response_format != "pcm":
            t0 = time.monotonic()
            try:
                pcm, parts, gen_ms = await _speak_all(engine, text, voice, request)
            except ClientGone:
                return _gone(model.id, voice, len(body.input), t0)
            except EngineError as e:
                return _engine_oai_error(e, model)
            log.info("tts speech model=%s voice=%s chars=%d parts=%d audio_sec=%.2f gen_ms=%d fmt=%s", model.id,
                     voice, len(body.input), parts, audio_sec(len(pcm)), gen_ms, body.response_format)
            headers = {"X-Audio-Sec": f"{audio_sec(len(pcm)):.3f}", "X-Gen-Ms": str(gen_ms)}
            if body.response_format == "wav":
                return Response(wav_bytes(pcm), media_type="audio/wav", headers=headers)
            try:
                data = await _encode(pcm, body.response_format)
            except RuntimeError as e:
                log.warning("tts speech encode %s failed: %s", body.response_format, e)
                return oai_error(500, f"could not encode {body.response_format}", "response_format", "encode_failed")
            return Response(data, media_type=ENCODED[body.response_format][1], headers=headers)
        return await _pcm_stream(engine, model, text, voice)

    return r


def _engine_oai_error(e: EngineError, model):
    status, code = ENGINE_STATUS.get(e.code, (502, "error"))
    return oai_error(status, _engine_text(code, model), None, code)


async def _pcm_stream(engine, model, text: str, voice: str):
    """Raw PCM (s16le 24 kHz mono), streamed part by part. The first block is awaited before the answer starts, so
    a failure before any audio is a proper error status; a failure later ends the stream early (logged)."""
    parts = split_parts(text, engine.max_part_chars)
    t0 = time.monotonic()
    gen = _pcm_parts(engine, parts, voice)
    try:
        first = await gen.__anext__()
    except StopAsyncIteration:
        first = b""
    except EngineError as e:
        await gen.aclose()
        return _engine_oai_error(e, model)
    except Exception:
        await gen.aclose()                             # any other failure before audio: never leave it open
        raise

    async def body():
        sent = len(first)
        outcome = "ok"
        try:
            if first:
                yield first
            async for chunk in gen:
                sent += len(chunk)
                yield chunk
        except EngineError as e:
            outcome = e.code
        finally:
            await gen.aclose()
            log.info("tts speech model=%s voice=%s chars=%d parts=%d audio_sec=%.2f gen_ms=%d outcome=%s", model.id,
                     voice, len(text), len(parts), audio_sec(sent), round((time.monotonic() - t0) * 1000), outcome)

    return StreamingResponse(body(), media_type="audio/pcm",
                             headers={"X-Sample-Rate": "24000", "X-Channels": "1", "X-Sample-Width": "2"})


async def _pcm_parts(engine, parts: list[str], voice: str):
    carry = b""
    for i, part in enumerate(parts):
        async for chunk in stream_part(engine, part, voice, *_part_waits(i)):
            data = carry + chunk
            cut = len(data) - len(data) % 2
            carry = data[cut:]
            if cut:
                yield data[:cut]


def build_speech_routers() -> list[APIRouter]:
    return [build_speech_router(p) for p in PREFIXES]


__all__ = ["build_router", "build_speech_routers"]
