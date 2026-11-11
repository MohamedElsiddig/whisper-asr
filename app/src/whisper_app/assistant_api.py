"""P8.1 item 4: the assistant's routes (docs/API-CONTRACT.md "P8.1 — Assistant key").

  POST /v1|/openai/v1/assistant                 a spoken command -> AssistantReply (200, or 202 while it runs)
  GET  /v1|/openai/v1/assistant/{id}            poll the same task
  POST /v1|/openai/v1/assistant/{id}/cancel     cancel it
  POST /v1|/openai/v1/assistant/confirm         answer a confirm / choose card {token, accept}
  GET|PUT /api/dictation/assistant              the console's settings (on / off, long-summary minutes, documents)
  POST /api/dictations/{id}/ask[/confirm]       Ask again from the console (routes live in dictations_api.py)

The /v1 routes have the other `/v1/text/*` routes' auth. Bodies are parsed here so every refusal keeps the contract's
`{error, code, detail}` shape. A command is never logged.
"""
import json
import logging

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from . import assistant as asst
from .assistant_intents import MAX_COMMAND_CHARS
from .auth import request_key_id
from .dictations import text_id
from .host_api import check_origin
from .openai_api import PREFIXES, _authorized, oai_error

log = logging.getLogger(__name__)
NO_STORE = {"Cache-Control": "no-store"}
ASK_KEYS = {"text", "language", "speak", "wait_sec", "timeout_sec"}


def _err(status: int, code: str, detail: str) -> JSONResponse:
    return JSONResponse({"error": detail, "code": code, "detail": detail}, status_code=status, headers=NO_STORE)


def _fail(e: asst.AssistantError) -> JSONResponse:
    return _err(e.status, e.code, e.detail)


async def _object(request: Request) -> dict:
    raw = await request.body()
    if not raw.strip():
        return {}
    try:
        body = json.loads(raw)
    except ValueError:
        body = None
    if not isinstance(body, dict):
        raise asst.AssistantError(422, "bad_request", "the body must be a JSON object")
    return body


def _number(value, default: float, lo: float, hi: float, code: str, name: str) -> float:
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not lo <= value <= hi:
        raise asst.AssistantError(422, code, f"{name} must be from {lo:g} to {hi:g}")
    return float(value)


def check_text(raw) -> str:
    if not isinstance(raw, str) or not raw.strip():
        raise asst.AssistantError(422, "text_required", "text must not be empty")
    text = " ".join(raw.split())
    if len(text) > MAX_COMMAND_CHARS:
        raise asst.AssistantError(413, "text_too_long", f"text must be at most {MAX_COMMAND_CHARS} characters")
    return text


def check_ask(body: dict) -> tuple[str, str | None, bool, float, float]:
    extra = set(body) - ASK_KEYS
    if extra:
        raise asst.AssistantError(422, "bad_request", f"unknown field: {sorted(extra)[0]}")
    text = check_text(body.get("text"))
    language = body.get("language")
    if language is not None and language not in ("auto", "en", "ar"):
        raise asst.AssistantError(422, "bad_request", "language must be auto, en or ar")
    speak = body.get("speak", False)
    if not isinstance(speak, bool):
        raise asst.AssistantError(422, "bad_request", "speak must be true or false")
    wait = _number(body.get("wait_sec"), asst.WAIT_DEFAULT, 0, asst.WAIT_MAX, "bad_wait", "wait_sec")
    timeout = _number(body.get("timeout_sec"), asst.TIMEOUT_DEFAULT, asst.TIMEOUT_MIN, asst.TIMEOUT_MAX, "bad_timeout",
                      "timeout_sec")
    return text, language, speak, wait, timeout


def check_confirm(body: dict) -> tuple[str, bool, float]:
    extra = set(body) - {"token", "accept", "wait_sec"}
    if extra:
        raise asst.AssistantError(422, "bad_request", f"unknown field: {sorted(extra)[0]}")
    token, accept = body.get("token"), body.get("accept")
    if not isinstance(token, str) or not token or len(token) > 200:
        raise asst.AssistantError(422, "bad_request", "token is required")
    if not isinstance(accept, bool):
        raise asst.AssistantError(422, "bad_request", "accept must be true or false")
    return token, accept, _number(body.get("wait_sec"), asst.WAIT_DEFAULT, 0, asst.WAIT_MAX, "bad_wait", "wait_sec")


def _reply(result: tuple[dict, int]) -> JSONResponse:
    body, status = result
    return JSONResponse(body, status_code=status, headers=NO_STORE)


# ---------------------------------------------------------------- /v1
def build_router(prefix: str) -> APIRouter:
    r = APIRouter(prefix=prefix)

    def guard(request: Request):
        return None if _authorized(request) else oai_error(401, "invalid API key", code="invalid_api_key")

    @r.post("/assistant")
    async def ask(request: Request):
        if (denied := guard(request)) is not None:
            return denied
        svc = request.app.state.services
        key_id = request_key_id(request)
        try:
            text, language, speak, wait, timeout = check_ask(await _object(request))
            entry = svc.dictations.known(request.headers, key_id)
            return _reply(await svc.assistant.ask(text, language=language, speak=speak, wait_sec=wait,
                                                  timeout_sec=timeout, key_id=key_id,
                                                  take_id=text_id(request.headers), entry=entry))
        except asst.AssistantError as e:
            return _fail(e)

    @r.post("/assistant/confirm")
    async def confirm(request: Request):
        if (denied := guard(request)) is not None:
            return denied
        svc = request.app.state.services
        try:
            token, accept, wait = check_confirm(await _object(request))
            return _reply(await svc.assistant.confirm(token, accept, key_id=request_key_id(request),
                                                      take_id=text_id(request.headers), wait_sec=wait))
        except asst.AssistantError as e:
            return _fail(e)

    @r.get("/assistant/{task_id}")
    async def poll(request: Request, task_id: str):
        if (denied := guard(request)) is not None:
            return denied
        try:
            body = request.app.state.services.assistant.get(task_id, request_key_id(request))
        except asst.AssistantError as e:
            return _fail(e)
        return JSONResponse(body, status_code=202 if body["status"] == "running" else 200, headers=NO_STORE)

    @r.post("/assistant/{task_id}/cancel")
    async def cancel(request: Request, task_id: str):
        if (denied := guard(request)) is not None:
            return denied
        try:
            body = await request.app.state.services.assistant.cancel(task_id, request_key_id(request))
        except asst.AssistantError as e:
            return _fail(e)
        return JSONResponse(body, headers=NO_STORE)

    return r


def build_routers() -> list[APIRouter]:
    return [build_router(p) for p in PREFIXES]


# ---------------------------------------------------------------- the console
async def ask_again(request: Request, entry_id: str) -> JSONResponse:
    from .dictations_api import _write_guard
    svc = request.app.state.services
    try:
        _write_guard(request)
        row = svc.dictations.row(entry_id)
        if row is None:
            raise asst.AssistantError(404, "not_found", "dictation not found")
        if row["mode"] != "assistant":
            raise asst.AssistantError(409, "mode_unsupported", "only an assistant entry can be asked again")
        if svc.dictations.is_running(row) or svc.assistant.busy_entry(entry_id):
            raise asst.AssistantError(409, "running", "this dictation is still being worked on")
        body = await _object(request)
        if set(body) - {"text"}:
            raise asst.AssistantError(422, "bad_request", f"unknown field: {sorted(set(body) - {'text'})[0]}")
        view = svc.dictations.view_one(entry_id)
        spoken = ((view or {}).get("text") or {}).get("command")
        text = check_text(body["text"] if "text" in body else spoken)
        reply = await svc.assistant.ask(text, language=None, speak=False, wait_sec=asst.WAIT_DEFAULT,
                                        timeout_sec=asst.TIMEOUT_DEFAULT, key_id=None, take_id=entry_id, entry=row,
                                        store_command=text != spoken, replace=True)
        return _reply(reply)
    except asst.AssistantError as e:
        return _fail(e)
    except Exception as e:                                  # HTTPException 403 from check_origin, DictationError
        status = getattr(e, "status", None) or getattr(e, "status_code", None)
        code = getattr(e, "code", "cross_origin" if status == 403 else "error")
        if status is None:
            raise
        return _err(status, code, str(getattr(e, "detail", None) or e))


async def ask_confirm(request: Request, entry_id: str) -> JSONResponse:
    from .dictations_api import _write_guard
    svc = request.app.state.services
    try:
        _write_guard(request)
        token, accept, wait = check_confirm(await _object(request))
        return _reply(await svc.assistant.confirm(token, accept, key_id=None, take_id=entry_id, wait_sec=wait))
    except asst.AssistantError as e:
        return _fail(e)
    except Exception as e:
        status = getattr(e, "status", None) or getattr(e, "status_code", None)
        if status is None:
            raise
        return _err(status, getattr(e, "code", "cross_origin"), str(getattr(e, "detail", None) or e))


def build_settings_router() -> APIRouter:
    r = APIRouter(prefix="/api/dictation/assistant")

    async def view(request: Request) -> dict:
        a = request.app.state.services.assistant
        return {"settings": a.settings(), "model": a.model_info(),
                "speech": {"en": await a._speech("en"), "ar": await a._speech("ar")}, "commands": asst.commands()}

    @r.get("")
    async def get_settings(request: Request):
        return JSONResponse(await view(request), headers=NO_STORE)

    @r.put("")
    async def put_settings(request: Request):
        try:
            check_origin(request)
        except Exception:                                    # HTTPException 403 from the cross-site check
            return _err(403, "cross_origin", "cross-origin request refused")
        try:
            request.app.state.services.assistant.save_settings(await _object(request))
        except asst.AssistantError as e:
            return _fail(e)
        return JSONResponse(await view(request), headers=NO_STORE)

    return r
