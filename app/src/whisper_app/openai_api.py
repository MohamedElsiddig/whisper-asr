"""OpenAI- and Groq-compatible speech-to-text.

Served at /v1 (OpenAI layout, `base_url=http://localhost:9000/v1`) and /openai/v1 (Groq layout,
`GROQ_BASE_URL=http://localhost:9000/openai/v1`, e.g. for Hermes Agent). `model` large-v3-turbo / large-v3 picks
that local model (`parakeet` / `parakeet-tdt-0.6b-v2`: English only, P11, Whisper answers the rest with
`served_by_note` + `fallback_reason`); any other name ("whisper-1", ...) uses the final_model setting. Any bearer token is accepted
unless API_KEY is set (the app-wide access password is also accepted). Uploads stream to disk.

`POST …/audio/translations` (P8): speech in any language -> English. Owner, 29 Oct: Whisper transcribes, an
English take is returned as is, anything else is translated by the System → Wording text model, and Whisper
Large-v3's translate task is the backup (audio_translate.py). json / verbose_json add `served_by_note` saying
which path served it; a worker without Large-v3 is a 409 when the backup is needed.
"""
import hmac
import logging

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, PlainTextResponse

from .exports import to_flat_text, to_srt, to_vtt
from .jobs import TASK_TRANSCRIBE, TASK_TRANSLATE, TASKS, remove_file
from .models import DISPLAY, PARAKEET, lenient
from .services import IngestError, Services
from .dictation_cleanup import CleanupRequest, cleanup
from .translate import TranslateRequest, translate
from .audio_translate import TranslateFailed, _drop as drop_take, translate_audio

log = logging.getLogger(__name__)
MODEL_ID = "large-v3-turbo"
# the models' own names; lenient() also takes the keys turbo / large-v3 / parakeet-v2 and Parakeet's aliases
MODEL_NAMES = (MODEL_ID, "large-v3", DISPLAY[PARAKEET])
FORMATS = ("json", "text", "srt", "vtt", "verbose_json")
SYNC_TIMEOUT_SEC = 12 * 3600
PREFIXES = ("/v1", "/openai/v1")
UPLOAD_OPENAPI = {"requestBody": {"required": True, "content": {"multipart/form-data": {"schema": {
    "type": "object", "required": ["file"], "properties": {
        "file": {"type": "string", "format": "binary"}, "model": {"type": "string"},
        "language": {"type": "string"}, "prompt": {"type": "string"},
        "response_format": {"type": "string", "enum": list(FORMATS)}, "temperature": {"type": "number"},
        "timestamp_granularities[]": {"type": "array", "items": {"type": "string"}}}}}}}}


def oai_error(status: int, message: str, param: str | None = None, code: str | None = None) -> JSONResponse:
    kind = {401: "authentication_error", 413: "invalid_request_error", 507: "server_error"}.get(
        status, "invalid_request_error" if status < 500 else "server_error")
    return JSONResponse({"error": {"message": message, "type": kind, "param": param, "code": code}},
                        status_code=status)


def is_openai_path(path: str) -> bool:
    return any(path == p or path.startswith(p + "/") for p in PREFIXES)


def _authorized(request: Request, api_key: str) -> bool:
    if not api_key:
        return True  # any (or no) bearer token is accepted
    auth = request.headers.get("authorization", "")
    token = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
    if token and hmac.compare_digest(token.encode(), api_key.encode()):
        return True
    # Union: the optional app-wide access password (Basic or Bearer) already passed the ASGI guard.
    state = request.scope.get("state") or {}
    return bool(state.get("access_authed"))


def _language(value: str | None) -> str | None:
    """ar/en/auto pass through; omitted or any other ISO code is transcribed with auto-detection (never a 400).
    Omitted means auto (OpenAI/Groq semantics), independent of the console's default_language setting."""
    if not value or not value.strip():
        return "auto"
    v = value.strip().lower()
    return v if v in ("ar", "en", "auto") else "auto"


def _verbose(job: dict, segs: list[dict], text: str) -> dict:
    return {"task": job["task"] if job.get("task") in TASKS else TASK_TRANSCRIBE, "language": job["language"],
            "duration": job["audio_sec"], "text": text,
            "segments": [{"id": s["idx"], "seek": 0, "start": s["start"], "end": s["end"], "text": s["text"],
                          "tokens": [], "temperature": 0.0, "avg_logprob": 0.0, "compression_ratio": 0.0,
                          "no_speech_prob": 0.0} for s in segs]}


def _not_done(job: dict | None, task: str) -> JSONResponse | None:
    """The OpenAI error for a job that did not finish, else None."""
    if job is None:
        return oai_error(500, "job was deleted while waiting")
    if job["status"] == "done":
        return None
    if job["status"] in ("queued", "running"):
        # the message keeps its old wording for transcriptions ("transcription still running")
        return oai_error(504, f"{'translation' if task == TASK_TRANSLATE else 'transcription'} still "
                              f"{job['status']} after {SYNC_TIMEOUT_SEC} s", code="timeout")
    return oai_error(500, job["error"] or f"job {job['status']}", code=job["status"])


async def _audio(request: Request, task: str):
    """POST …/audio/transcriptions and …/audio/translations: one handler, one difference (the task)."""
    svc: Services = request.app.state.services
    if not _authorized(request, svc.settings.api_key):
        return oai_error(401, "invalid API key", code="invalid_api_key")
    if not await svc.worker_online():
        return oai_error(503, "transcription worker is offline (run `make up` on the Mac)", code="worker_offline")
    try:
        up = await svc.receive(request)
    except IngestError as e:
        return oai_error(e.status, str(e), "file", "file_too_large" if e.status == 413 else None)
    f = up.fields
    fmt = (f.get("response_format") or "json").strip()
    if fmt not in FORMATS:
        remove_file(up.path)
        return oai_error(400, f"response_format must be one of {', '.join(FORMATS)}", "response_format")
    # model: a local model name (large-v3-turbo, large-v3) picks it; anything else ("whisper-1", ...) uses the
    # final_model setting. temperature / timestamp_granularities[] are accepted and ignored.
    model = lenient(f.get("model"), svc.runtime_settings()["final_model"])
    language = _language(f.get("language"))
    if task == TASK_TRANSLATE and language == "en":
        language = "auto"          # "translate from English" is a client default, not a fact: detect the take
    try:
        # vocabulary=False: an API client keeps its own prompt; the owner's terms are not injected (P3.8 D5).
        # A translation starts as a transcription in the spoken language (owner 29 Oct, audio_translate.py).
        job = await svc.ingest_upload(up, language=language, prompt=f.get("prompt"),
                                      source="api", model=model, vocabulary=False, task=TASK_TRANSCRIBE)
    except IngestError as e:
        return oai_error(e.status, str(e), "file", e.code)
    if task != TASK_TRANSLATE:
        job = await svc.runner.wait_terminal(job["id"], SYNC_TIMEOUT_SEC)
        if (failed := _not_done(job, task)) is not None:
            return failed
        segs = svc.store.segments(job["id"])
    else:
        jid = job["id"]
        svc.runner.hold_audio(jid)   # audio retention 0 must not delete the take before a Large-v3 backup
        settled = False
        try:
            job = await svc.runner.wait_terminal(jid, SYNC_TIMEOUT_SEC)
            if (failed := _not_done(job, task)) is not None:
                return failed
            job, segs = await translate_audio(svc, job, SYNC_TIMEOUT_SEC)
            settled = True
        except TranslateFailed as e:
            return oai_error(e.status, str(e), code=e.code)
        finally:
            if not settled:          # one take = one row: a failed or abandoned translation leaves none
                drop_take(svc, jid)
            svc.runner.release_audio(jid)
        job = {**job, "task": TASK_TRANSLATE}
    text = to_flat_text(segs)
    if fmt == "text":
        return PlainTextResponse(text)
    if fmt == "srt":
        return PlainTextResponse(to_srt(segs), media_type="application/x-subrip")
    if fmt == "vtt":
        return PlainTextResponse(to_vtt(segs), media_type="text/vtt")
    # which path served a translation (text model / already English / Large-v3), PARAKEET-PLAN §4.2's /v1 name
    extra = {"served_by_note": job["model_note"]} if job.get("model_note") else {}
    if job.get("fallback_reason"):                    # P11: Parakeet was asked for and Whisper answered
        extra["fallback_reason"] = job["fallback_reason"]
    if fmt == "verbose_json":
        return {**_verbose(job, segs, text), **extra}
    return {"text": text, **extra}


def build_router(prefix: str) -> APIRouter:
    r = APIRouter(prefix=prefix)

    @r.get("/models")
    async def models():
        return {"object": "list", "data": [{"id": m, "object": "model", "owned_by": "local"} for m in MODEL_NAMES]}

    @r.post("/audio/transcriptions", openapi_extra=UPLOAD_OPENAPI)
    async def transcriptions(request: Request):
        return await _audio(request, TASK_TRANSCRIBE)

    @r.post("/audio/translations", openapi_extra=UPLOAD_OPENAPI)
    async def translations(request: Request):
        """Whisper translate task: any spoken language -> English text (P8 dictation, second key)."""
        return await _audio(request, TASK_TRANSLATE)

    @r.post("/text/translate")
    async def text_translate(request: Request, body: TranslateRequest):
        """P8 (2026-10-24, owner request): translate a text into a chosen target language.

        Whisper only translates *into English*; every other target is this route: transcribe first, then the
        selected text model (see docs/API-CONTRACT.md, "Dictation translation").

        The `API_KEY` check is the audio routes' own (code review W1): without it a LAN client could spend the
        owner's provider key on a cloud text model whenever `API_KEY` (and no access password) gates /v1.
        """
        svc = request.app.state.services
        if not _authorized(request, svc.settings.api_key):
            return oai_error(401, "invalid API key", code="invalid_api_key")
        return await translate(request, body)

    @r.post("/text/cleanup")
    async def text_cleanup(request: Request, body: CleanupRequest):
        """GS-3 (P8): clean up a dictated text before it is pasted (docs/API-CONTRACT.md "Dictation clean-up").

        Same auth as `/text/translate`: the password middleware plus the `API_KEY` check, before any model call."""
        svc = request.app.state.services
        if not _authorized(request, svc.settings.api_key):
            return oai_error(401, "invalid API key", code="invalid_api_key")
        return await cleanup(request, body)

    return r


def build_routers() -> list[APIRouter]:
    return [build_router(p) for p in PREFIXES]
