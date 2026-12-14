"""OpenAI- and Groq-compatible speech-to-text.

Served at /v1 (OpenAI layout, `base_url=http://localhost:9000/v1`) and /openai/v1 (Groq layout,
`GROQ_BASE_URL=http://localhost:9000/openai/v1`, e.g. for Hermes Agent). `model` large-v3-turbo / large-v3 picks
that local model (`parakeet` / `parakeet-tdt-0.6b-v2`: English only, P11, Whisper answers the rest with
`served_by_note` + `fallback_reason`); any other name ("whisper-1", ...) uses the final_model setting. Any bearer token is accepted
unless a key is required (the "Require a key on /v1" switch, or the API_KEY env) — then a `v1` API key or the
app-wide access password is needed (see api_keys.py). Uploads stream to disk.

`POST …/audio/translations` (P8): speech in any language -> English. Owner, 29 Oct: Whisper transcribes, an
English take is returned as is, anything else is translated by the System → Text & documents text model, and Whisper
Large-v3's translate task is the backup (audio_translate.py). json / verbose_json add `served_by_note` saying
which path served it; a worker without Large-v3 is a 409 when the backup is needed.
"""
import json
import logging
import time

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, PlainTextResponse

from .auth import request_authorized, request_key_id
from .exports import to_flat_text, to_srt, to_vtt
from .jobs import TASK_TRANSCRIBE, TASK_TRANSLATE, TASKS, remove_file
from .models import (COHERE, DISPLAY, PARAKEET, TRANSLATE_MODEL, TURBO_AR, WORKER_IDS, job_default, lenient,
                     turbo_ar_translate_message)
from . import dictations_api
from .dictations import SOURCE as DICTATION_SOURCE, parse_take
from .services import IngestError, Services
from .dictation_cleanup import CleanupRequest, cleanup
from .dictation_edit import EditRequest, edit as edit_text
from .translate import TranslateRequest, translate
from .audio_translate import TranslateFailed, _drop as drop_take, translate_audio

log = logging.getLogger(__name__)
MODEL_ID = "large-v3-turbo"
# the models' own names; lenient() also takes the keys turbo / large-v3 / parakeet-v2 and Parakeet's aliases
MODEL_NAMES = (MODEL_ID, "large-v3", DISPLAY[PARAKEET], WORKER_IDS[COHERE], WORKER_IDS[TURBO_AR])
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


def _authorized(request: Request) -> bool:
    """One check for every /v1 handler: the gate (auth.AccessAuthMiddleware: access password, API key with scope
    v1, the "Require a key" switch, loopback trust) already decided; see auth.request_authorized."""
    return request_authorized(request, "v1")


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
    code = job.get("error_code") or ""
    if code.startswith("worker_4"):      # the worker rejected the request (WorkerRejected): its 4xx and message
        return oai_error(int(code[7:]), job["error"], code="worker_rejected")
    return oai_error(500, job["error"] or f"job {job['status']}", code=job["status"])


def _failure(job: dict | None) -> tuple[str, str]:
    """(code, message) a dictation entry records for a job that did not finish well."""
    if job is None:
        return "deleted", "the job was deleted while waiting"
    return job.get("error_code") or job["status"], job.get("error") or f"job {job['status']}"


async def _audio(request: Request, task: str):
    """POST …/audio/transcriptions and …/audio/translations: one handler, one difference (the task).

    P8.1: a call with `X-Dictation-Id` is a dictation take. Without the header (or with "Keep dictation history"
    off, where only the job's source changes) everything below is exactly what it was before; with history on the
    answer carries `X-Dictation-Id` once an entry exists."""
    svc: Services = request.app.state.services
    if not _authorized(request):
        return oai_error(401, "invalid API key", code="invalid_api_key")
    take = parse_take(request.headers, translations=task == TASK_TRANSLATE)
    cap = svc.dictations.capture(take, request_key_id(request)) if take and svc.dictations.keep() else None
    response = await _audio_take(request, svc, task, take, cap)
    if cap is not None and cap.attached:
        if isinstance(response, dict):
            response = JSONResponse(response)
        response.headers["X-Dictation-Id"] = cap.id
    return response


async def _audio_take(request: Request, svc: Services, task: str, take, cap):
    if not await svc.worker_online():
        if cap is not None:                                  # the take is kept as a failed job with its audio
            return await _offline_take(request, svc, take, cap)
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
    # Cohere / turbo-ar only by their explicit name (a dictation take stays on Turbo / Large-v3)
    model = lenient(f.get("model"), job_default(svc.runtime_settings()["final_model"]),
                    allow_ar=not take, allow_cohere=not take)
    # Cohere only transcribes: under Translate with = Text model it is fine, Whisper's translate can't use it
    if task == TASK_TRANSLATE and (model == TURBO_AR or (
            model == COHERE and svc.text_models.config()["translate_engine"] == "whisper")):
        remove_file(up.path)
        msg = turbo_ar_translate_message() if model == TURBO_AR else (
            f"{DISPLAY[COHERE]} can't translate: use /v1/audio/transcriptions, or another model to translate")
        return oai_error(400, msg, "model", "task_unsupported")
    language = _language(f.get("language"))
    if task == TASK_TRANSLATE and language == "en":
        language = "auto"          # "translate from English" is a client default, not a fact: detect the take
    try:
        # no dictation entry: refuse before transcribing. An entry keeps the take as its transcript, so it runs first
        if cap is None and task == TASK_TRANSLATE and svc.text_models.config()["translate_engine"] == "whisper":
            await svc.check_installed(TRANSLATE_MODEL, None, TASK_TRANSLATE)
        # vocabulary=False: an API client keeps its own prompt; the owner's terms are not injected (P3.8 D5).
        # A translation starts as a transcription in the spoken language (owner 29 Oct, audio_translate.py).
        job = await svc.ingest_upload(up, language=language, prompt=f.get("prompt"),
                                      source=DICTATION_SOURCE if take else "api", model=model, vocabulary=False,
                                      task=TASK_TRANSCRIBE, display_name=take.display_name if take else None)
    except IngestError as e:
        remove_file(up.path)                 # idempotent: ingest_upload already did, the pre-check above did not
        param = {"model_unsupported": "model", "model_not_installed": "model",
                 "language_unsupported": "language"}.get(e.code, "file")
        return oai_error(e.status, str(e), param, e.code)
    if cap is not None:
        cap.attach(job["id"])
    if task != TASK_TRANSLATE:
        reason = "cancelled"                 # the request went away unless the code below says otherwise
        try:
            job = await svc.runner.wait_terminal(job["id"], SYNC_TIMEOUT_SEC)
            reason = "timeout"
            if (failed := _not_done(job, task)) is not None:
                if cap is not None and (job is None or job["status"] not in ("queued", "running")):
                    cap.fail("transcribe", *_failure(job))
                return failed
            if cap is not None:
                cap.transcribed(job)
                cap.commit()
            segs = svc.store.segments(job["id"])
        finally:
            if cap is not None and cap.attached and not cap.finished and not cap.primary:
                # a client Retry that timed out or went away: its new job must not be left behind (the entry keeps
                # the old one); a first take stays and resolves from its job on read
                cap.fail("transcribe", reason, "the retry did not finish" if reason == "timeout"
                         else "the request went away")
    else:
        jid = job["id"]
        svc.runner.hold_audio(jid)   # audio retention 0 must not delete the take before a Large-v3 backup
        settled = False
        # P8.1: a dictation entry keeps its first take as the transcript when the English step fails
        keep = cap is not None and cap.primary
        try:
            job = await svc.runner.wait_terminal(jid, SYNC_TIMEOUT_SEC)
            if (failed := _not_done(job, task)) is not None:
                if cap is not None and (job is None or job["status"] not in ("queued", "running")):
                    cap.fail("transcribe", *_failure(job))
                return failed
            if cap is not None:
                cap.transcribed(job)
            job, segs = await translate_audio(svc, job, SYNC_TIMEOUT_SEC, keep=keep)
            settled = True
            if cap is not None:
                cap.translated(job.get("model_note"))
                cap.commit()
        except TranslateFailed as e:
            if cap is not None:
                cap.fail("translate", e.code or str(e.status), str(e))
            return oai_error(e.status, str(e), code=e.code)
        finally:
            if not settled:          # one take = one row: a failed or abandoned translation leaves none
                if cap is not None and not cap.finished:
                    cap.fail("translate", "cancelled", "the request went away")
                drop_take(svc, jid, keep)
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
    if cap is not None and cap.attached:
        extra["dictation_id"] = cap.id                # P8.1 (additive; text / srt / vtt bodies are unchanged)
    if fmt == "verbose_json":
        return {**_verbose(job, segs, text), **extra}
    return {"text": text, **extra}


async def _offline_take(request: Request, svc: Services, take, cap):
    """The worker is offline: read the body anyway, keep the audio as a failed job, and still answer today's 503."""
    offline = oai_error(503, "transcription worker is offline (run `make up` on the Mac)", code="worker_offline")
    try:
        up = await svc.receive(request)
    except IngestError as e:
        return oai_error(e.status, str(e), "file", "file_too_large" if e.status == 413 else None)
    f = up.fields
    model = lenient(f.get("model"), job_default(svc.runtime_settings()["final_model"]))
    language = _language(f.get("language"))
    try:
        job = await svc.ingest_upload(up, language=language, prompt=f.get("prompt"), source=DICTATION_SOURCE,
                                      model=model, vocabulary=False, task=TASK_TRANSCRIBE,
                                      display_name=take.display_name, failed=("worker offline", "worker_offline"))
    except IngestError as e:
        return oai_error(e.status, str(e), "file", e.code)
    cap.attach(job["id"])
    cap.fail("transcribe", "worker_offline", "worker offline")
    return offline


def _text_result(result) -> tuple[dict | None, dict | None]:
    """(the answer, the error body) of a /text/* handler's return value (a dict, or a JSONResponse)."""
    if isinstance(result, JSONResponse):
        body = json.loads(result.body)
        return (body, None) if result.status_code < 400 else (None, _error_of(result.status_code, body))
    return result, None


def _error_of(status: int, body: dict) -> dict:
    code = body.get("code") or {409: "no_text_model", 502: "model_failed", 504: "timeout"}.get(status, "bad_request")
    return {"code": code, "error": body.get("error") if isinstance(body.get("error"), str) else None}


def _note(svc: Services, entry, kind: str, result, t0: float, style: str | None = None,
          selection: str | None = None, instruction: str | None = None) -> None:
    """Store what a /text/* call answered in its dictation entry. Never changes or fails the answer."""
    try:
        ok, err = _text_result(result)
        if kind == "translate":
            svc.dictations.note_translate(entry["id"], ok, err, time.monotonic() - t0, style)
        elif kind == "edit":
            svc.dictations.note_edit(entry["id"], selection, ok, err, instruction=instruction)
        else:
            svc.dictations.note_cleanup(entry["id"], ok, err)
    except Exception as e:                                  # noqa: BLE001 - history never breaks the take
        log.warning("dictation: could not store the %s result (%s)", kind, type(e).__name__)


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
        if not _authorized(request):
            return oai_error(401, "invalid API key", code="invalid_api_key")
        entry, t0 = svc.dictations.known(request.headers, request_key_id(request)), time.monotonic()
        result = await translate(request, body, entry)
        if entry is not None:                                # P8.1: the answer is unchanged; the entry keeps it
            _note(svc, entry, "translate", result, t0, None if body.style == "auto" else body.style)
        return result

    @r.post("/text/cleanup")
    async def text_cleanup(request: Request, body: CleanupRequest):
        """GS-3 (P8): clean up a dictated text before it is pasted (docs/API-CONTRACT.md "Dictation clean-up").

        Same auth as `/text/translate`: the password middleware plus the `API_KEY` check, before any model call."""
        svc = request.app.state.services
        if not _authorized(request):
            return oai_error(401, "invalid API key", code="invalid_api_key")
        entry, t0 = svc.dictations.known(request.headers, request_key_id(request)), time.monotonic()
        result = await cleanup(request, body, entry)
        if entry is not None:
            _note(svc, entry, "cleanup", result, t0)
        return result

    @r.post("/text/edit")
    async def text_edit(request: Request, body: EditRequest):
        """P8.1 item 3: rewrite a selected text by a spoken instruction (docs/API-CONTRACT.md "P8.1 — Edit by
        voice"). Same auth as `/text/cleanup`; the answer is text only, the server never runs anything."""
        svc = request.app.state.services
        if not _authorized(request):
            return oai_error(401, "invalid API key", code="invalid_api_key")
        entry, t0 = svc.dictations.known(request.headers, request_key_id(request)), time.monotonic()
        result = await edit_text(request, body, entry)
        if entry is not None:
            used = " ".join(body.instruction.split()) if isinstance(body.instruction, str) else None
            _note(svc, entry, "edit", result, t0, selection=body.text if isinstance(body.text, str) else None,
                  instruction=used or None)
        return result

    # P8.1: the dictation apps' three calls (docs/API-CONTRACT.md "Client routes"); same gate as the audio routes
    @r.get("/dictations")
    async def dictations_list(request: Request):
        if not _authorized(request):
            return oai_error(401, "invalid API key", code="invalid_api_key")
        return await dictations_api.v1_list(request)

    @r.get("/dictations/{entry_id}")
    async def dictations_get(request: Request, entry_id: str):
        if not _authorized(request):
            return oai_error(401, "invalid API key", code="invalid_api_key")
        return await dictations_api.v1_get(request, entry_id)

    @r.post("/dictations/{entry_id}/report")
    async def dictations_report(request: Request, entry_id: str):
        if not _authorized(request):
            return oai_error(401, "invalid API key", code="invalid_api_key")
        return await dictations_api.v1_report(request, entry_id)

    # P8.1 item 5: the streaming preview ("P8.1 — Streaming preview"); same gate as the audio routes
    @r.get("/dictations/preview/status")
    async def dictation_preview_status(request: Request):
        if not _authorized(request):
            return oai_error(401, "invalid API key", code="invalid_api_key")
        return await dictations_api.v1_preview_status(request)

    @r.post("/dictations/{take_id}/preview")
    async def dictation_preview_open(request: Request, take_id: str):
        if not _authorized(request):
            return oai_error(401, "invalid API key", code="invalid_api_key")
        return await dictations_api.v1_preview_open(request, take_id)

    @r.post("/dictations/{take_id}/preview/audio")
    async def dictation_preview_audio(request: Request, take_id: str):
        if not _authorized(request):
            return oai_error(401, "invalid API key", code="invalid_api_key")
        return await dictations_api.v1_preview_audio(request, take_id)

    @r.delete("/dictations/{take_id}/preview")
    async def dictation_preview_close(request: Request, take_id: str):
        if not _authorized(request):
            return oai_error(401, "invalid API key", code="invalid_api_key")
        return await dictations_api.v1_preview_close(request, take_id)

    return r


def build_routers() -> list[APIRouter]:
    return [build_router(p) for p in PREFIXES]
