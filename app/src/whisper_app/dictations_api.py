"""P8.1: the dictation history routes (docs/API-CONTRACT.md "P8.1 — Dictation history").

  /api/dictations…            the console (access password): list, get, retranscribe, cleanup, delete, clear
  /v1|/openai/v1/dictations…  the dictation apps (a `v1` key or the password): the last few, one, and the report

Bodies are parsed here (not by FastAPI) so every refusal keeps its own contract shape: `{error, detail, code}` on
/api, the OpenAI `{"error": {...}}` on /v1.
"""
import json
import logging
import re
from typing import Annotated, Literal

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator, StrictBool, StrictFloat, StrictInt, StrictStr, ValidationError

from . import dictations_rerun
from .dictation_preview import MAX_PUSH_SEC, PUSH_MS, PreviewError
from .auth import request_key_id
from .dictation_cleanup import ACCEPTED_STYLES, TIMEOUT_MAX_SEC, TIMEOUT_MIN_SEC
from .dictations import (CLIENTS, DELIVERED, MODES, PASTE_STATUSES, PASTE_VIA, REPORT_ASSISTANT, REPORT_CLEANUP, REPORT_EDIT,
                         PASTE_REASONS, EDIT_VIA,
                         STATUSES, DictationError)
from .host_api import check_origin

log = logging.getLogger(__name__)
# finite and sane: NaN / Infinity would be stored and then break every JSON answer that carries the entry
Number = (Annotated[StrictFloat, Field(allow_inf_nan=False, ge=0, le=86400)]
          | Annotated[StrictInt, Field(ge=0, le=86400)])
LANGS = ("ar", "en", "auto")
CLIENT_FILTER = (*CLIENTS, "other")


# ---------------------------------------------------------------- bodies
class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PasteReport(_Strict):
    status: Literal[*PASTE_STATUSES]
    via: Literal[*PASTE_VIA] | None = None
    reason: Literal[*PASTE_REASONS] | None = None
    error: StrictStr | None = None


class CleanupReport(_Strict):
    status: Literal[*REPORT_CLEANUP]
    sec: Number | None = None


class EditReport(_Strict):
    status: Literal[*REPORT_EDIT] | None = None
    via: StrictStr | None = None          # an unknown value is ignored (never fails the report), see below

    @model_validator(mode="after")
    def _something(self):
        if self.via is not None and self.via not in EDIT_VIA:
            self.via = None                   # a newer client's way of reading the selection: dropped, not stored
            return self
        if self.status is None and self.via is None:
            raise ValueError("edit needs a status or a via")
        return self


class AssistantReport(_Strict):
    outcome: Literal[*REPORT_ASSISTANT]


class Report(_Strict):
    assistant: AssistantReport | None = None
    paste: PasteReport | None = None
    delivered: Literal[*DELIVERED] | None = None
    cleanup: CleanupReport | None = None
    edit: EditReport | None = None
    total_sec: Number | None = None


class RetranscribeBody(_Strict):
    model: StrictStr | None = None
    language: StrictStr | None = None
    worker_id: StrictStr | None = None
    cleanup: StrictBool | None = None
    style: Literal[*ACCEPTED_STYLES] | None = None


class EditBody(_Strict):
    instruction: StrictStr | None = None


class CleanupBody(_Strict):
    style: Literal[*ACCEPTED_STYLES] | None = None
    timeout_sec: Number | None = None


async def _object(request: Request, *, missing_ok: bool = False) -> dict | None:
    """The JSON object body (None when missing and `missing_ok`); anything else is 422 `bad_request`."""
    raw = await request.body()
    if not raw.strip():
        if missing_ok:
            return None
        return {}
    try:
        body = json.loads(raw)
    except ValueError as e:
        raise DictationError(422, "bad_request", "the body must be a JSON object") from e
    if not isinstance(body, dict):
        raise DictationError(422, "bad_request", "the body must be a JSON object")
    return body


def _parse(model: type[BaseModel], body: dict):
    try:
        return model.model_validate(body)
    except ValidationError as e:
        first = e.errors()[0] if e.errors() else {}
        where = ".".join(str(x) for x in first.get("loc", ()))
        raise DictationError(422, "bad_request", f"{where or 'body'}: {first.get('msg', 'invalid')}") from e


# ---------------------------------------------------------------- /v1 (the dictation apps)
def _v1_error(e: DictationError) -> JSONResponse:
    from .openai_api import oai_error
    return oai_error(e.status, str(e), code=e.code)


def _v1_limit(value: str | None, default: int, top: int) -> int:
    if value is None:
        return default
    if not value.isdigit() or not 1 <= int(value) <= top:
        raise DictationError(422, "bad_request", f"limit must be a whole number from 1 to {top}")
    return int(value)


async def v1_list(request: Request):
    svc = request.app.state.services
    try:
        limit = _v1_limit(request.query_params.get("limit"), 5, 20)
        client = request.query_params.get("client")
        if client is not None and client not in CLIENT_FILTER:
            raise DictationError(422, "bad_request", f"client must be one of {', '.join(CLIENT_FILTER)}")
    except DictationError as e:
        return _v1_error(e)
    items = svc.dictations.list_recent(request_key_id(request), limit, client)
    return JSONResponse({"items": items, "keep_history": svc.dictations.keep()},
                        headers={"Cache-Control": "no-store"})


async def v1_get(request: Request, entry_id: str):
    svc = request.app.state.services
    view = svc.dictations.view_one(entry_id) if svc.dictations.visible(entry_id, request_key_id(request)) else None
    if view is None:
        return _v1_error(DictationError(404, "dictation_not_found", "dictation not found"))
    return JSONResponse(view, headers={"Cache-Control": "no-store"})


async def v1_report(request: Request, entry_id: str):
    svc = request.app.state.services
    try:
        check_origin(request)
    except Exception:                                   # HTTPException 403 from the cross-site check
        return _v1_error(DictationError(403, "cross_origin", "cross-origin request refused"))
    try:
        body = _parse(Report, await _object(request))
        return JSONResponse(svc.dictations.report(entry_id, request_key_id(request), body.model_dump(exclude_none=True)),
                            headers={"Cache-Control": "no-store"})
    except DictationError as e:
        return _v1_error(e)


# ---------------------------------------------------------------- /v1 streaming preview (P8.1 item 5)
def _preview_error(e: PreviewError) -> JSONResponse:
    err = {"message": str(e), "type": "invalid_request_error" if e.status < 500 else "server_error", "param": None,
           "code": e.code}
    if e.reason:
        err["reason"] = e.reason
    body = {"error": err, **({"reason": e.reason} if e.reason else {})}
    return JSONResponse(body, status_code=e.status, headers=NO_STORE)


async def v1_preview_open(request: Request, take_id: str):
    svc = request.app.state.services
    try:
        check_origin(request)
    except Exception:
        return _v1_error(DictationError(403, "cross_origin", "cross-origin request refused"))
    try:
        body = await _object(request)
        out, created = await svc.dictation_preview.create(take_id, request_key_id(request), body)
    except DictationError as e:
        return _v1_error(e)
    except PreviewError as e:
        return _preview_error(e)
    return JSONResponse(out, status_code=201 if created else 200, headers=NO_STORE)


async def v1_preview_audio(request: Request, take_id: str):
    svc = request.app.state.services
    try:
        check_origin(request)
    except Exception:
        return _v1_error(DictationError(403, "cross_origin", "cross-origin request refused"))
    try:
        raw = request.query_params.get("offset", "0")
        if not re.fullmatch(r"[0-9]{1,9}", raw):
            raise PreviewError(422, "bad_request", "offset must be a whole number of samples")
        kind = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
        if kind != "audio/l16":
            raise PreviewError(422, "bad_audio", "Content-Type must be audio/L16; rate=16000")
        if "rate=" in (request.headers.get("content-type") or "").replace(" ", "") and \
                "rate=16000" not in (request.headers.get("content-type") or "").replace(" ", ""):
            raise PreviewError(422, "bad_audio", "the rate must be 16000")
        svc.dictation_preview.get(take_id, request_key_id(request))          # 404 before the body is read
        limit = MAX_PUSH_SEC * 16000 * 2
        declared = request.headers.get("content-length") or "0"
        if declared.isascii() and declared.isdigit() and int(declared) > limit:
            raise PreviewError(413, "push_too_large", f"a push carries at most {MAX_PUSH_SEC} s of audio")
        chunks, size = [], 0
        async for part in request.stream():            # a chunked body has no Content-Length: stop reading at the cap
            size += len(part)
            if size > limit:
                raise PreviewError(413, "push_too_large", f"a push carries at most {MAX_PUSH_SEC} s of audio")
            chunks.append(part)
        body = svc.dictation_preview.parse_audio(b"".join(chunks))
        out = await svc.dictation_preview.push(take_id, request_key_id(request), int(raw), body)
    except PreviewError as e:
        return _preview_error(e)
    return JSONResponse(out, headers=NO_STORE)


async def v1_preview_close(request: Request, take_id: str):
    svc = request.app.state.services
    try:
        check_origin(request)
    except Exception:
        return _v1_error(DictationError(403, "cross_origin", "cross-origin request refused"))
    try:
        svc.dictation_preview.close(take_id, request_key_id(request))
    except PreviewError as e:
        return _preview_error(e)
    return Response(status_code=204, headers=NO_STORE)


async def v1_preview_status(request: Request):
    """What a client may ask before opening: the master switch (the Mac's Settings row greys out without it)."""
    pv = request.app.state.services.dictation_preview
    return JSONResponse({"enabled": pv.enabled(), "push_ms": PUSH_MS}, headers=NO_STORE)


# ---------------------------------------------------------------- /api (the console)
NO_STORE = {"Cache-Control": "no-store"}


def _err(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse({"error": message, "detail": message, "code": code}, status_code=status, headers=NO_STORE)


def _write_guard(request: Request) -> None:
    """A console write: same-site only, and none while "Clear all history" runs."""
    try:
        check_origin(request)
    except Exception as e:                              # HTTPException 403
        raise DictationError(403, "cross_origin", "cross-origin request refused") from e
    if request.app.state.services.history.deleting:
        raise DictationError(503, "history_clearing", "history is being cleared — try again in a moment")


def _query(request: Request) -> dict:
    qp = request.query_params
    out: dict = {}
    q = qp.get("q", "")
    if len(q) > 200:
        raise DictationError(422, "bad_request", "q must be at most 200 characters")
    out["q"] = q
    for name, allowed in (("status", STATUSES), ("client", CLIENT_FILTER), ("mode", MODES)):
        value = qp.get(name)
        if value is not None and value not in allowed:
            raise DictationError(422, "bad_request", f"{name} must be one of {', '.join(allowed)}")
        out[name] = value
    out["since"] = qp.get("since") or None
    out["cursor"] = qp.get("cursor") or None
    out["limit"] = _v1_limit(qp.get("limit"), 50, 100)
    return out


def build_router() -> APIRouter:
    r = APIRouter(prefix="/api/dictations")

    @r.get("")
    async def list_all(request: Request):
        svc = request.app.state.services
        try:
            items, nxt = svc.dictations.search(**_query(request))
        except DictationError as e:
            return _err(e.status, e.code, str(e))
        return JSONResponse({"items": items, "next_cursor": nxt, "keep_history": svc.dictations.keep(),
                             "total": svc.dictations.total()}, headers=NO_STORE)

    @r.post("/clear")
    async def clear(request: Request):
        svc = request.app.state.services
        try:
            _write_guard(request)
            body = await _object(request, missing_ok=True)
            if body is not None and (set(body) - {"confirm"} or ("confirm" in body and not isinstance(body["confirm"], bool))):
                raise DictationError(422, "bad_request", "the body is {\"confirm\": true}")
            if not body or body.get("confirm") is not True:
                raise DictationError(400, "confirm_required", "confirm must be true: clearing cannot be undone")
            return JSONResponse({"deleted": await svc.dictations.clear()}, headers=NO_STORE)
        except DictationError as e:
            return _err(e.status, e.code, str(e))

    @r.get("/{entry_id}")
    async def get_one(request: Request, entry_id: str):
        view = request.app.state.services.dictations.view_one(entry_id)
        if view is None:
            return _err(404, "not_found", "dictation not found")
        return JSONResponse(view, headers=NO_STORE)

    @r.delete("/{entry_id}")
    async def delete_one(request: Request, entry_id: str):
        try:
            _write_guard(request)
            request.app.state.services.dictations.delete(entry_id)
        except DictationError as e:
            return _err(e.status, e.code, str(e))
        return Response(status_code=204, headers=NO_STORE)

    @r.post("/{entry_id}/retranscribe", status_code=202)
    async def retranscribe(request: Request, entry_id: str):
        svc = request.app.state.services
        try:
            _write_guard(request)
            body = _parse(RetranscribeBody, await _object(request))
            if body.language is not None and body.language not in LANGS:
                raise DictationError(422, "bad_language", "language must be ar, en or auto")
            view = await dictations_rerun.retranscribe(
                svc, entry_id, model=body.model, language=body.language, worker_id=body.worker_id or None,
                do_cleanup=bool(body.cleanup), style=body.style)
        except DictationError as e:
            return _err(e.status, e.code, str(e))
        return JSONResponse(view, status_code=202, headers=NO_STORE)

    @r.post("/{entry_id}/cleanup")
    async def cleanup(request: Request, entry_id: str):
        svc = request.app.state.services
        try:
            _write_guard(request)
            body = _parse(CleanupBody, await _object(request))
            if body.timeout_sec is not None and not TIMEOUT_MIN_SEC <= body.timeout_sec <= TIMEOUT_MAX_SEC:
                raise DictationError(422, "bad_request",
                                     f"timeout_sec must be from {TIMEOUT_MIN_SEC:g} to {TIMEOUT_MAX_SEC:g}")
            view = await dictations_rerun.reclean(svc, entry_id, body.style, body.timeout_sec)
        except DictationError as e:
            return _err(e.status, e.code, str(e))
        return JSONResponse(view, headers=NO_STORE)

    @r.post("/{entry_id}/ask")
    async def ask_again(request: Request, entry_id: str):
        """P8.1 item 4: run the assistant command again (the stored one or an edited one). The answer is stored on
        the entry and returned as an AssistantReply; nothing is pasted anywhere."""
        from . import assistant_api
        return await assistant_api.ask_again(request, entry_id)

    @r.post("/{entry_id}/ask/confirm")
    async def ask_confirm(request: Request, entry_id: str):
        from . import assistant_api
        return await assistant_api.ask_confirm(request, entry_id)

    @r.post("/{entry_id}/edit")
    async def reedit(request: Request, entry_id: str):
        """Re-run the edit on the stored original (owner Q6: the result is stored, nothing is pasted)."""
        svc = request.app.state.services
        try:
            _write_guard(request)
            body = _parse(EditBody, await _object(request))
            view = await dictations_rerun.reedit(svc, entry_id, body.instruction)
        except DictationError as e:
            return _err(e.status, e.code, str(e))
        return JSONResponse(view, headers=NO_STORE)

    return r
