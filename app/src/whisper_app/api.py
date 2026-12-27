"""Console API (/api), per docs/API-CONTRACT.md."""
import asyncio
import json
import logging
import os
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictStr

from .auth import MAX_PASSWORD_LEN, MIN_PASSWORD_LEN, request_key_scope
from .cleanup import CleanupError
from .docs_gen.prompt_store import PromptInvalid, PromptStore
from .docs_gen.prompts import KINDS
from .docs_gen.service import DocsConflict, DocsNotFound
from .exports import content_disposition, to_json, to_srt, to_text, to_timestamped, to_vtt
from .client_ip import request_client_ip
from .host_api import check_origin
from .imports import LinkError
from .meetings import MeetingError, parse_meeting, parse_recorded_at
from .jobs import MarksInvalid, decode_cursor, parse_marks
from .live import MAX_WINDOW_SEC, LiveError
from .translate import TranslateRequest, translate
from .variants import VariantError
from .providers import (DEFAULT_BASE_URL, KINDS as PROVIDER_KINDS, ProviderError, ProviderInvalid, ProviderNeedsKey,
                        check_probe_url)
from .services import IngestError, Services
from .speakers import SpeakerError, parse_upload_fields

log = logging.getLogger(__name__)
SOURCES = ("upload", "record", "api", "mcp", "link", "homeassistant", "dictation", "meeting")   # P8.1 filter, P5
STATUSES = ("fetching", "queued", "running", "done", "failed", "cancelled")
SSE_KEEPALIVE_SEC = 15
UPLOAD_OPENAPI = {"requestBody": {"required": True, "content": {"multipart/form-data": {"schema": {
    "type": "object", "required": ["file"], "properties": {
        "file": {"type": "string", "format": "binary"}, "language": {"type": "string", "enum": ["ar", "en", "auto"]},
        "prompt": {"type": "string"}, "source": {"type": "string", "enum": ["upload", "record", "meeting"]},
        "recorded_at": {"type": "string", "description": "ISO 8601 with offset"},
        "meeting": {"type": "string", "description": "JSON, source=meeting only (docs/API-CONTRACT.md P5)"},
        "file_others": {"type": "string", "format": "binary",
                        "description": "mono audio for R (Others); channels=2 with a mono file (L = You)"},
        "worker_id": {"type": "string"}, "channels": {"type": "integer", "enum": [1, 2]},
        "marks": {"type": "string", "description": "JSON [{t: seconds, note: string}]"},
        "model": {"type": "string", "enum": ["turbo", "large-v3"]},
        "task": {"type": "string", "enum": ["transcribe", "translate"],
                 "description": "translate = Whisper's translate task (any language -> English); default transcribe"}
    }}}}}}
LIVE_AUDIO_OPENAPI = {"requestBody": {"required": True, "content": {"application/octet-stream": {"schema": {
    "type": "string", "format": "binary", "description": "float32 little-endian mono 16 kHz PCM"}}}}}


def _svc(request: Request) -> Services:
    return request.app.state.services


def _err(status: int, message: str, code: str | None = None) -> JSONResponse:
    body = {"error": message, "detail": message}
    if code:
        body["code"] = code                  # a machine-readable reason (model_not_installed, english_only)
    return JSONResponse(body, status_code=status)


def _password_error(changes: dict) -> str | None:
    """Validate the write-only access-password fields. Messages never repeat the submitted value."""
    given = "access_password" in changes
    clear = "access_password_clear" in changes
    if given and clear:
        return "send access_password or access_password_clear, not both"
    if given:
        value = changes["access_password"]
        if not isinstance(value, str):
            return "access_password must be a string"
        if value != value.strip():
            return "access_password must not start or end with whitespace"
        if not MIN_PASSWORD_LEN <= len(value) <= MAX_PASSWORD_LEN:
            return f"access_password must be {MIN_PASSWORD_LEN}..{MAX_PASSWORD_LEN} characters"
    if clear and not isinstance(changes["access_password_clear"], bool):
        return "access_password_clear must be true or false"
    return None


def _drop(up) -> None:
    """Remove the files of an upload that was refused."""
    for path in [up.path, *(p for p, _ in up.extra.values())]:
        if os.path.exists(path):
            os.remove(path)


def _job_or_404(svc: Services, job_id: str):
    r = svc.store.row(job_id)
    if r is None:
        raise HTTPException(404, "job not found")
    return r


class RetryBody(BaseModel):
    """Optional body of `POST /api/jobs/{id}/retry` (BUG-10): "Re-run as Arabic/English" without re-uploading."""
    model_config = ConfigDict(extra="forbid")

    language: Literal["ar", "en", "auto"] | None = None
    # P6: "Run on This Mac" after a cloud failure; any enabled worker (a cloud one needs its key)
    worker_id: str | None = Field(None, max_length=100)
    # P8.1: re-run on another model (a model key; checked like Compare: 422 bad_model, 409 english_only, ...)
    model: str | None = Field(None, max_length=100)


class NoteTemplate(BaseModel):
    """P9.2: one entry of the `note_templates` setting."""
    model_config = ConfigDict(extra="forbid")
    id: StrictStr = Field(..., pattern=r"^[A-Za-z0-9_-]{1,60}$")
    name: StrictStr = Field(..., min_length=1, max_length=60, pattern=r"\S")
    body: StrictStr = Field(..., max_length=5000)


class SettingsPatch(BaseModel):
    """Partial update. Retention windows accept null (= keep forever); the others must not be null."""
    audio_retention_days: int | None = Field(None, ge=0, le=36500)
    transcript_retention_days: int | None = Field(None, ge=0, le=36500)
    document_retention_days: int | None = Field(None, ge=0, le=36500)
    model_idle_unload_min: float | None = Field(None, ge=0, le=1440)
    default_language: Literal["ar", "en", "auto"] | None = None
    filler_filter: bool | None = None
    filler_call_rule: bool | None = None
    echo_filter: bool | None = None
    live_default: bool | None = None
    dictation_history: StrictBool | None = None            # P8.1: keep every dictation take (a non-boolean is a 422)
    dictation_live_preview: StrictBool | None = None       # P8.1 item 5: the streaming preview's master switch
    notes_auto_create: StrictBool | None = None            # P9: one note per finished console recording
    notes_auto_draft: StrictBool | None = None             # P9 auto notes: draft My notes / to-dos from the owner's voice
    note_templates: list[NoteTemplate] | None = Field(None, max_length=20)   # P9.2: the whole list is replaced
    speakers_auto: StrictBool | None = None                # P4: find speakers after every upload / recording / link
    speakers_min_sec: int | None = Field(None, ge=0, le=36000)   # P4: ...longer than this (default 60)
    live_latency: Literal["faster", "balanced", "accurate"] | None = None
    # P11 MR: `parakeet-v2` (English only) is accepted here; its aliases are not (the UI sends the key)
    final_model: Literal["turbo", "large-v3", "parakeet-v2", "cohere"] | None = None
    live_model: Literal["turbo", "large-v3", "parakeet-v2", "cohere"] | None = None
    parakeet_fallback_model: Literal["large-v3", "turbo", "cohere"] | None = None   # what runs when audio is not English
    # P3.8 S1: send the owner's vocabulary with final jobs and Live sessions; the prompt character budget
    vocabulary_on: bool | None = None
    vocabulary_budget_chars: int | None = Field(None, ge=20, le=4000)   # 20 > the "Names and terms: " prefix
    # P3.8 S2: quiet / whispered speech boost (design change 34). The target/ceiling/SNR values are the
    # numbers boost.py applies; `auto` is the default, `off` never measures, `always` skips the SNR gate.
    quiet_boost: Literal["auto", "off", "always"] | None = None
    quiet_target_rms: float | None = Field(None, gt=0, le=1)
    quiet_max_gain_db: float | None = Field(None, ge=0, le=60)
    quiet_min_snr_db: float | None = Field(None, ge=0, le=120)
    # P3.8 S4: link import (design change 36). Off hides "From a link"; the caps are minutes and megabytes.
    import_enabled: bool | None = None
    import_max_minutes: int | None = Field(None, ge=1, le=1440)
    import_max_mb: int | None = Field(None, ge=1, le=51200)
    # P3.8 S7: meaning search (design change 41). Off by default; the model is baked into the image, so
    # `embeddings.ALLOWED_MODELS` has exactly one legal value today (checked below) and a second one there is
    # all a future model needs.
    search_semantic: bool | None = None
    search_embed_model: str | None = Field(None, max_length=200)
    # P6: the worker new uploads, recordings and link imports use when none is picked (null = the local default).
    # Live, dictation, Home Assistant, MCP and /v1 never read it.
    job_default_worker: str | None = Field(None, max_length=100)
    # #70: hidden far-field switches for Home Assistant speech-to-text (no UI, no seed: unset = the env default).
    wyoming_enhance: StrictBool | None = None
    wyoming_denoise: StrictBool | None = None
    # Write-only: never returned by the API. Typed `Any` on purpose so a bad value is rejected by
    # _password_error() (below) instead of Pydantic echoing the secret in the 422 `detail`.
    access_password: Any = None
    access_password_clear: Any = None


class CompareRequest(BaseModel):
    model: str


class JobPatch(BaseModel):
    """PATCH /api/jobs/{id}: `marks` (P3.5) and the Original | Cleaned switch (P3.8 S5)."""
    marks: list[dict] | None = None
    cleanup_mode: Literal["original", "cleaned"] | None = None


class LiveCreate(BaseModel):
    channels: int = 1
    language: str = "auto"
    prompt: str = ""
    worker_id: str | None = None
    model: str | None = None


class LiveTranslate(BaseModel):
    text: str
    source: str | None = None


class PromptPut(BaseModel):
    text: str


class DocumentsRequest(BaseModel):
    provider_id: str | None = None
    # P3.8 S5: the console passes its current view, so a reload that reopens on Original cannot generate
    # documents from the cleaned copy (absent = follow the job's stored cleanup_mode).
    cleaned: bool | None = None
    lang: Literal["en", "ar"] = "en"     # "ar": the notes/requirements document only, in Arabic


class ProviderCreate(BaseModel):
    kind: Literal["anthropic", "openai", "opencode_zen", "opencode_go", "openai_compatible"]
    label: str | None = Field(None, max_length=80)
    base_url: str | None = Field(None, max_length=500)
    model: str | None = Field(None, max_length=200)
    api_key: str | None = Field(None, max_length=1000)
    is_default: bool = False
    enabled: bool = True


class ProviderCheck(BaseModel):
    """`POST /api/providers/check` (A65): a typed key, checked without saving it."""
    model_config = ConfigDict(extra="forbid")
    kind: Literal["anthropic", "openai", "opencode_zen", "opencode_go", "openai_compatible"]
    api_key: str = Field(..., min_length=1, max_length=512)
    base_url: str | None = Field(None, max_length=500)
    provider_id: str | None = Field(None, max_length=64)     # a saved custom provider: its saved base_url is used


class ProviderPatch(BaseModel):
    kind: Literal["anthropic", "openai", "opencode_zen", "opencode_go", "openai_compatible"] | None = None
    label: str | None = Field(None, max_length=80)
    base_url: str | None = Field(None, max_length=500)
    model: str | None = Field(None, max_length=200)
    api_key: str | None = Field(None, max_length=1000)
    is_default: bool | None = None
    enabled: bool | None = None


class HistoryClearRequest(BaseModel):
    """change 43 (P8 · clear all history): the one destructive call.

    Only the JSON literal `true` confirms: `StrictBool` refuses `"true"`, `"yes"`, `"1"`, `1` and every other
    loosely truthy value with a 422, and `extra="forbid"` refuses a field the client invented. So a typed or
    half-remembered request can never delete anything — a missing or `false` `confirm` is the 400 "are you sure"
    answer instead.
    """
    model_config = ConfigDict(extra="forbid")
    confirm: StrictBool = False
    include_notes: StrictBool = False        # P9 (79-11): also delete notes, folders, versions, AI rows, chats


def build_router() -> APIRouter:
    r = APIRouter(prefix="/api")

    # ---------------- jobs
    @r.post("/jobs", status_code=201, openapi_extra=UPLOAD_OPENAPI)
    async def create_job(request: Request):
        """multipart: file, language (ar|en|auto), prompt, source (upload|record), task (transcribe|translate).
        Streamed to disk."""
        svc = _svc(request)
        try:
            up = await svc.receive(request, extra_files=("file_others",))
            source = up.fields.get("source") or "upload"
            if request_key_scope(request) == "upload":     # #95: a share-sheet key sends a file (+ language/task), nothing else
                if set(up.fields) - {"language", "task", "source"} or up.extra or source != "upload":
                    _drop(up)
                    return _err(422, "an upload key may only send file, language and task (source=upload)", "upload_key_fields")
            if source not in ("upload", "record", "meeting"):
                _drop(up)
                return _err(422, "source must be upload, record or meeting")
            try:                                   # P5: refuse a bad field before anything is stored
                recorded_at = parse_recorded_at(up.fields.get("recorded_at"))
                if up.fields.get("meeting") and source != "meeting":
                    raise MeetingError(422, "meeting needs source=meeting", "invalid")
                # a meeting upload without the field still gets its (empty) row and the server-side matching
                meeting = parse_meeting(up.fields.get("meeting") or "{}") if source == "meeting" else None
                if "file_others" in up.extra:
                    await svc.merge_others(up, up.fields.get("channels") or 1)
            except (MeetingError, IngestError) as e:
                _drop(up)
                return _err(e.status, str(e), e.code)
            except BaseException:                  # OSError, a client disconnect: the files must not stay on disk
                _drop(up)
                raise
            job = await svc.ingest_upload(up, language=up.fields.get("language"), prompt=up.fields.get("prompt"),
                                          source=source, worker_id=up.fields.get("worker_id") or None,
                                          channels=up.fields.get("channels") or 1,
                                          marks=up.fields.get("marks") or None,
                                          model=up.fields.get("model") or None,
                                          task=up.fields.get("task") or None,
                                          speakers=parse_upload_fields(up.fields),
                                          note_id=up.fields.get("note_id") or None,     # P9 S8
                                          recorded_at=recorded_at)
        except IngestError as e:
            return _err(e.status, str(e), e.code)
        except SpeakerError as e:
            _drop(up)
            return _err(e.status, str(e), e.code)
        if meeting:
            try:                                   # the job is already queued: a meeting-row error must not become a 500
                svc.meetings.create_for_upload(job["id"], meeting)
                if recorded_at:
                    svc.meetings.auto_match(job["id"], meeting, recorded_at, job.get("audio_sec"))
            except Exception as e:                 # noqa: BLE001
                log.warning("meeting row failed: %s", type(e).__name__)
        svc.meetings.attach([job])
        return JSONResponse(job, status_code=201)

    @r.get("/jobs")
    async def list_jobs(request: Request, q: str = Query("", max_length=200), status: str | None = None,
                        language: str | None = None, since: str | None = None,
                        limit: int = Query(50, ge=1, le=200), cursor: str | None = None,
                        source: str | None = Query(None, max_length=40),
                        exclude_source: str | None = Query(None, max_length=40)):
        if status and status not in STATUSES:
            return _err(422, f"status must be one of {', '.join(STATUSES)}")
        if cursor:
            try:
                decode_cursor(cursor)
            except ValueError:
                return _err(422, "invalid cursor")
        if (source and source not in SOURCES) or (exclude_source and exclude_source not in SOURCES):
            return _err(422, f"source must be one of {', '.join(SOURCES)}")
        items, nxt = _svc(request).store.list(q=q, status=status, language=language, since=since, limit=limit,
                                              cursor=cursor, source=source or None,
                                              exclude_sources=(exclude_source,) if exclude_source else ())
        _svc(request).notes.attach(items)              # P9: Job.note, one joined query for the page
        _svc(request).meetings.attach(items)           # P5: Job.meeting summary
        return {"items": items, "next_cursor": nxt}

    @r.get("/jobs/{job_id}")
    async def get_job(request: Request, job_id: str, include_filtered: int = 0):
        d = _svc(request).store.detail(job_id, include_filtered=bool(include_filtered))
        if d is None:
            raise HTTPException(404, "job not found")
        _svc(request).notes.attach([d])
        _svc(request).meetings.attach([d])
        return d

    @r.patch("/jobs/{job_id}")
    async def patch_job(request: Request, job_id: str, body: JobPatch):
        svc = _svc(request)
        _job_or_404(svc, job_id)
        fields = body.model_dump(exclude_unset=True)
        if "marks" in fields:
            try:
                svc.store.set_marks(job_id, parse_marks(fields["marks"] or []))
            except MarksInvalid as e:
                return _err(422, str(e))
        if "cleanup_mode" in fields:
            try:
                svc.cleanup.set_mode(job_id, fields["cleanup_mode"])
            except CleanupError as e:
                return _err(e.status, str(e))
        return svc.runner.publish(job_id)

    # ---------------- A/B compare (P3.7, change 26); /compare is an alias of POST /variants
    @r.post("/jobs/{job_id}/variants", status_code=202)
    @r.post("/jobs/{job_id}/compare", status_code=202)
    async def compare(request: Request, job_id: str, body: CompareRequest):
        svc = _svc(request)
        try:
            return JSONResponse(await svc.variants.compare(job_id, body.model, svc.pool), status_code=202)
        except VariantError as e:
            return _err(e.status, str(e), e.code)

    @r.delete("/jobs/{job_id}/variants/{model}", status_code=204)
    async def delete_variant(request: Request, job_id: str, model: str):
        try:
            _svc(request).variants.delete(job_id, model)
        except VariantError as e:
            return _err(e.status, str(e))
        return Response(status_code=204)

    @r.get("/jobs/{job_id}/variants")
    async def variants(request: Request, job_id: str):
        try:
            return _svc(request).variants.list(job_id)
        except VariantError as e:
            return _err(e.status, str(e))

    @r.post("/jobs/{job_id}/variants/{model}/use")
    async def use_variant(request: Request, job_id: str, model: str):
        try:
            return await _svc(request).variants.use(job_id, model)
        except VariantError as e:
            return _err(e.status, str(e))
        except IngestError as e:
            return _err(e.status, str(e), e.code)

    @r.post("/jobs/{job_id}/refilter")
    async def refilter(request: Request, job_id: str):
        """Re-apply the current filter rules to the stored segments (no re-transcription)."""
        try:
            return await _svc(request).refilter(job_id)
        except IngestError as e:
            return _err(e.status, str(e), e.code)

    @r.post("/jobs/{job_id}/cancel")
    async def cancel_job(request: Request, job_id: str):
        job = _svc(request).cancel(job_id)          # a link fetch kills its child; queued/running as before
        if job is None:
            raise HTTPException(404, "job not found")
        return job

    @r.post("/jobs/{job_id}/retry", status_code=201)
    async def retry_job(request: Request, job_id: str, body: RetryBody | None = None):
        try:
            language = body.language if body is not None else None
            worker_id = body.worker_id if body is not None else None
            model = body.model if body is not None else None
            return JSONResponse(await _svc(request).retry(job_id, language=language, worker_id=worker_id, model=model),
                                status_code=201)
        except LinkError as e:                  # retrying a failed link job re-fetches: 502/429/403 are normal
            return JSONResponse(e.payload(), status_code=e.status)
        except IngestError as e:                # 503 while the history is being cleared (change 43)
            return _err(e.status, str(e), e.code)

    @r.delete("/jobs/{job_id}", status_code=204)
    async def delete_job(request: Request, job_id: str):
        if not _svc(request).delete(job_id):
            raise HTTPException(404, "job not found")
        return Response(status_code=204)

    @r.get("/jobs/{job_id}/audio")
    async def get_audio(request: Request, job_id: str):
        row = _job_or_404(_svc(request), job_id)
        if not row["audio_available"] or not row["audio_path"] or not os.path.exists(row["audio_path"]):
            return _err(410, "audio was deleted by the retention policy")
        return FileResponse(row["audio_path"], media_type=row["audio_mime"],
                            headers={"Cache-Control": "private, max-age=3600"})

    @r.get("/jobs/{job_id}/export.{fmt}")
    async def export(request: Request, job_id: str, fmt: str, timestamps: int = 0,
                     cleaned: int | None = Query(None, ge=0, le=1)):
        """`cleaned=1`/`0` picks the copy for this download; absent, the job's stored switch decides (D9).
        Cleaned files are named `…_cleaned`."""
        svc = _svc(request)
        row = _job_or_404(svc, job_id)
        if fmt not in ("txt", "srt", "vtt", "json"):
            raise HTTPException(404, "format must be txt, srt, vtt or json")
        segs, is_cleaned = svc.cleanup.segments_for_export(job_id, None if cleaned is None else bool(cleaned))
        marks = svc.store.marks(job_id)
        lang = row["language_detected"] or row["language_req"]
        stem = row["filename"].rsplit(".", 1)[0].replace(" ", "_") + ("_cleaned" if is_cleaned else "")
        if fmt == "txt":
            body = to_timestamped(segs, row["filename"], lang, marks=marks) if timestamps else to_text(segs)
            body = svc.meetings.export_header(job_id) + body     # P5: title, date, attendee names, action items
            media = "text/plain; charset=utf-8"
            name = f"{stem}_transcript_timestamps.txt" if timestamps else f"{stem}_transcript.txt"
        elif fmt == "srt":
            body, media, name = to_srt(segs, marks), "application/x-subrip; charset=utf-8", f"{stem}.srt"
        elif fmt == "vtt":
            body, media, name = to_vtt(segs, marks), "text/vtt; charset=utf-8", f"{stem}.vtt"
        else:
            detail = svc.store.detail(job_id)
            # the JSON export carries the copy it was asked for, once (no duplicate `segments_cleaned`)
            detail.pop("segments_cleaned", None)
            detail["meeting"] = svc.meetings.export_view(job_id)     # P5: names only, never emails
            if is_cleaned:
                detail["segments"] = segs
                detail["exported"] = "cleaned"
            body, media, name = to_json(detail), "application/json", f"{stem}.json"
        return Response(body, media_type=media, headers={"Content-Disposition": content_disposition(name)})

    # ---------------- live transcription (P3.5)
    def _live_err(e: LiveError) -> JSONResponse:
        return JSONResponse({"reason": e.reason, "error": str(e), "detail": str(e)}, status_code=e.status)

    @r.post("/live/sessions", status_code=201)
    async def live_create(request: Request, body: LiveCreate):
        try:
            out = await _svc(request).live.create(channels=body.channels, language=body.language,
                                                  prompt=body.prompt, worker_id=body.worker_id, model=body.model)
        except LiveError as e:
            return _live_err(e)
        return JSONResponse(out, status_code=201)

    @r.post("/live/sessions/{sid}/audio", openapi_extra=LIVE_AUDIO_OPENAPI)
    async def live_audio(request: Request, sid: str, channel: str = Query("L", pattern="^[LR]$"),
                         t0: float = Query(..., ge=0)):
        live = _svc(request).live
        limit = MAX_WINDOW_SEC * 16000 * 4
        try:
            live.get(sid)
            if int(request.headers.get("content-length") or 0) > limit:
                raise LiveError(413, "too_large", f"a window is at most {MAX_WINDOW_SEC} s")
            buf = bytearray()
            async for chunk in request.stream():
                buf += chunk
                if len(buf) > limit:
                    raise LiveError(413, "too_large", f"a window is at most {MAX_WINDOW_SEC} s")
            return await live.audio(sid, channel, t0, bytes(buf))
        except LiveError as e:
            return _live_err(e)

    @r.post("/live/sessions/{sid}/translate")
    async def live_translate(request: Request, sid: str, body: LiveTranslate):
        """#96 subtitles: a finished Live line into English by the Translate-with model, held for the session."""
        try:
            s = _svc(request).live.get(sid)
        except LiveError as e:
            return _live_err(e)
        if s.tr_off:
            return JSONResponse({"reason": "subtitles_off", "error": s.tr_off, "detail": s.tr_off}, status_code=409)
        return await translate(request, TranslateRequest(text=body.text, target="en", source=body.source), live=s)

    @r.delete("/live/sessions/{sid}", status_code=204)
    async def live_delete(request: Request, sid: str):
        if not await _svc(request).live.delete(sid):
            raise HTTPException(404, "live session not found or expired")
        return Response(status_code=204)

    # ---------------- documents
    @r.post("/jobs/{job_id}/documents")
    async def documents(request: Request, job_id: str, body: DocumentsRequest | None = None):
        svc = _svc(request)
        try:
            job = svc.docs.start(job_id, body.provider_id if body else None,
                                 cleaned=body.cleaned if body else None, lang=body.lang if body else "en")
        except DocsNotFound:
            raise HTTPException(404, "job not found")
        except DocsConflict as e:
            return _err(409, str(e))
        return job

    @r.get("/jobs/{job_id}/documents/{name}")
    async def document_file(request: Request, job_id: str, name: str):
        path = _svc(request).docs.file_path(job_id, name)
        if path is None:
            raise HTTPException(404, "document not found")
        media = "application/pdf" if name.endswith(".pdf") else "text/html; charset=utf-8"
        disp = "inline" if request.query_params.get("download") != "1" else "attachment"
        return FileResponse(path, media_type=media, headers={
            "Content-Disposition": content_disposition(name).replace("attachment", disp, 1),
            # Generated HTML is sanitised; CSP blocks scripts and external loads as a second line.
            "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; img-src data:"})

    # ---------------- history: clear all history (change 43, P8; design #43)
    @r.get("/history/summary")
    async def history_summary(request: Request):
        """What a clear would delete: `jobs`, `recordings` (audio still on disk), `transcripts` (a job with at
        least one stored segment), `documents` (files under /data/docs) and the bytes those audio/document
        files take. Cheap: COUNT queries plus one directory walk, never the rows themselves."""
        return await _svc(request).history.summary()

    @r.get("/history/clear")
    async def history_clear_status(request: Request):
        """The running or last clear: `state` (idle|running|done|failed), `done`/`total` (the sum of the three
        kinds; `done` is held one short of `total` until both indexes are empty), `per_kind`, `bytes_freed`
        and the failure message. The last result stays until the next clear starts."""
        return _svc(request).history.status()

    @r.post("/history/clear", status_code=202)
    async def history_clear(request: Request, body: HistoryClearRequest | None = None):
        """Start the clear in the background (202 with the summary it counted). 400 without `confirm`, 422 when
        `confirm` is anything but the JSON literal `true`, 409 while a job is queued/running/fetching (with
        `running_jobs`) or while a clear is already running."""
        check_origin(request)                     # CSRF: a browser POST from another site is refused
        svc = _svc(request)
        if body is None or not body.confirm:
            return _err(400, "confirm must be true: clearing the history cannot be undone")
        if svc.history.running:
            return _err(409, "a clear is already running")
        active = svc.history.active_jobs()
        if active:
            msg = (f"{active} job(s) are queued, running or fetching; clear the history once they finish")
            return JSONResponse({"error": msg, "detail": msg, "running_jobs": active}, status_code=409)
        summary = await svc.history.summary()
        if not svc.history.start(include_notes=body.include_notes):               # lost a race with another POST while the summary was read
            return _err(409, "a clear is already running")
        return JSONResponse({"started": True, "summary": summary}, status_code=202)

    # ---------------- health / stats / settings / events
    @r.get("/health")
    async def health(request: Request):
        svc = _svc(request)
        await svc.health.refresh()
        return svc.health.snapshot()

    @r.get("/stats")
    async def stats(request: Request):
        return _svc(request).store.stats()

    @r.get("/settings")
    async def get_settings(request: Request):
        return _svc(request).runtime_settings()

    @r.put("/settings")
    async def put_settings(request: Request, body: SettingsPatch, dry_run: int = 0):
        changes = body.model_dump(exclude_unset=True)
        error = None
        if "access_password" in changes or "access_password_clear" in changes:
            error = _password_error(changes)
        if error:
            return _err(422, error)
        for k in ("model_idle_unload_min", "default_language", "filler_filter", "filler_call_rule", "echo_filter", "live_default",
                  "live_latency", "final_model", "live_model", "parakeet_fallback_model", "vocabulary_on", "vocabulary_budget_chars",
                  "quiet_boost", "quiet_target_rms", "quiet_max_gain_db", "quiet_min_snr_db",
                  "import_enabled", "import_max_minutes", "import_max_mb",
                  "search_semantic", "search_embed_model", "wyoming_enhance", "wyoming_denoise", "dictation_history",
                  "dictation_live_preview", "notes_auto_create", "notes_auto_draft", "note_templates"):
            if k in changes and changes[k] is None:
                return _err(422, f"{k} cannot be null")
        if len({t["id"] for t in changes.get("note_templates") or []}) != len(changes.get("note_templates") or []):
            return _err(422, "note_templates ids must be unique")
        if changes.get("job_default_worker"):
            row = _svc(request).workers.row(changes["job_default_worker"])
            if row is None or not row["enabled"]:
                return _err(422, "job_default_worker must be an enabled worker (or null for the local default)")
        if "search_embed_model" in changes:
            if not _svc(request).embeddings.supported(changes["search_embed_model"]):
                return _err(422, "search_embed_model must be a model built into this image")
        if dry_run:
            changes.pop("access_password", None)
            changes.pop("access_password_clear", None)
            return _svc(request).retention_preview(changes)
        return await _svc(request).update_settings(changes)

    @r.get("/events")
    async def events(request: Request):
        svc = _svc(request)

        async def stream():
            q = None
            try:
                q = svc.broker.subscribe()      # inside the try: a response that never starts leaks nothing
                svc.changes.attach_loop()
                hello = svc.changes.hello()     # after subscribe: a change between the two arrives as an event too
                yield "retry: 3000\n\n"
                yield f"event: hello\ndata: {json.dumps(hello)}\n\n"
                yield f"event: health\ndata: {json.dumps(svc.health.snapshot(), ensure_ascii=False)}\n\n"
                while True:
                    try:
                        msg = await asyncio.wait_for(q.get(), SSE_KEEPALIVE_SEC)
                        if msg is None:          # close_all(): the access password changed, or the app is stopping
                            return
                        yield msg
                    except asyncio.TimeoutError:
                        yield ": keepalive\n\n"
            finally:
                if q is not None:
                    svc.broker.unsubscribe(q)

        return StreamingResponse(stream(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    # ---------------- providers
    @r.get("/providers")
    async def list_providers(request: Request):
        return _svc(request).providers.list()

    @r.post("/providers", status_code=201)
    async def create_provider(request: Request, body: ProviderCreate):
        try:
            p = _svc(request).providers.create(**body.model_dump())
            _svc(request).docs.clients.invalidate_models(p["id"])
            return JSONResponse(p, status_code=201)
        except ProviderInvalid as e:
            return _err(422, str(e))

    @r.patch("/providers/{pid}")
    async def patch_provider(request: Request, pid: str, body: ProviderPatch):
        try:
            fields = body.model_dump(exclude_unset=True)
            p = _svc(request).providers.update(pid, fields)
            if p is not None and any(k in fields for k in ("api_key", "base_url", "kind")):
                _svc(request).docs.clients.invalidate_models(pid)
        except ProviderInvalid as e:
            return _err(422, str(e))
        if p is None:
            raise HTTPException(404, "provider not found")
        return p

    @r.delete("/providers/{pid}", status_code=204)
    async def delete_provider(request: Request, pid: str):
        if not _svc(request).providers.delete(pid):
            raise HTTPException(404, "provider not found")
        return Response(status_code=204)

    @r.post("/providers/check")
    async def check_provider_key(request: Request, body: ProviderCheck):
        """A65: is this typed key accepted? A free model-list call with the key (never a completion), nothing saved,
        nothing cached, the key never logged or echoed, and a coarse answer (ok / key_rejected / unreachable).
        A custom endpoint is a saved provider (`provider_id`: its own saved URL) or, for one not saved yet, a typed
        `base_url` that must be http(s) and not link-local / metadata. 10 a minute per client (charged after the
        input is validated), then 429."""
        check_origin(request)
        svc = _svc(request)
        base_url = None
        if body.kind == "openai_compatible":
            if body.provider_id and body.base_url:
                return _err(422, "send provider_id or base_url, not both")
            if body.provider_id:
                row = svc.providers.row(body.provider_id)
                if row is None or row["kind"] != "openai_compatible":
                    return _err(422, "unknown provider")
                base_url = row["base_url"]
            elif body.base_url:
                # a lookup is work too: even a refused address is counted (generously) before it is resolved, and the
                # blocking getaddrinfo runs off the event loop
                if not svc.docs.clients.resolve_limiter.allow(request_client_ip(request)):
                    return _err(429, "too many key checks — wait a minute")
                try:
                    base_url = await asyncio.to_thread(check_probe_url, body.base_url)
                except ProviderInvalid as e:
                    return _err(422, str(e))
            else:
                return _err(422, "base_url or provider_id is required for openai_compatible")
        elif body.provider_id or body.base_url:
            return _err(422, "base_url and provider_id are only for a custom (openai_compatible) provider")
        clients = svc.docs.clients
        if not clients.check_limiter.allow(request_client_ip(request)):
            return _err(429, "too many key checks — wait a minute")
        if body.kind in ("opencode_zen", "opencode_go"):
            base_url = DEFAULT_BASE_URL[body.kind]
        return await clients.check_key(body.kind, body.api_key, base_url)

    @r.post("/providers/{pid}/test")
    async def test_provider(request: Request, pid: str):
        svc = _svc(request)
        row = svc.providers.row(pid)
        if row is None:
            raise HTTPException(404, "provider not found")
        try:
            await svc.docs.clients.test(dict(row))
        except ProviderError as e:
            return svc.providers.record_test(pid, False, str(e))
        return svc.providers.record_test(pid, True, None)

    @r.get("/providers/{pid}/models")
    async def provider_models(request: Request, pid: str, refresh: int = 0):
        """`pid` may also be `new:<kind>` (a built-in row not saved yet): the OpenCode lists are public, so the
        picker works before any key is added (decision 10a); other kinds answer 409 (key needed)."""
        svc = _svc(request)
        row = svc.providers.row(pid)
        if row is None and pid.startswith("new:") and pid[4:] in PROVIDER_KINDS:
            kind = pid[4:]
            row = {"id": pid, "kind": kind, "base_url": DEFAULT_BASE_URL.get(kind), "api_key": None, "model": ""}
        if row is None:
            raise HTTPException(404, "provider not found")
        if not row["base_url"] and row["kind"] == "openai_compatible":
            return _err(409, "set a base URL first")
        try:
            return await svc.docs.clients.list_models(dict(row), refresh=bool(refresh))
        except ProviderNeedsKey as e:
            return _err(409, str(e))
        except ProviderError as e:
            return _err(502, str(e))

    # ---------------- document prompts (task instructions; the locked suffix is read-only)
    def _prompts(request: Request) -> PromptStore:
        return _svc(request).docs.prompts

    def _kind(kind: str) -> None:
        if kind not in KINDS:
            raise HTTPException(404, "kind must be srs or translation")

    @r.get("/prompts")
    async def list_prompts(request: Request):
        return _prompts(request).list()

    @r.put("/prompts/{kind}")
    async def put_prompt(request: Request, kind: str, body: PromptPut):
        _kind(kind)
        try:
            return _prompts(request).put(kind, body.text)
        except PromptInvalid as e:
            return _err(422, str(e))

    @r.post("/prompts/{kind}/reset")
    async def reset_prompt(request: Request, kind: str):
        _kind(kind)
        return _prompts(request).reset(kind)

    @r.get("/prompts/{kind}/versions")
    async def prompt_versions(request: Request, kind: str):
        _kind(kind)
        return _prompts(request).versions(kind)

    @r.post("/prompts/{kind}/versions/{n}/restore")
    async def restore_prompt(request: Request, kind: str, n: int):
        _kind(kind)
        p = _prompts(request).restore(kind, n)
        if p is None:
            raise HTTPException(404, "version not found")
        return p

    return r

