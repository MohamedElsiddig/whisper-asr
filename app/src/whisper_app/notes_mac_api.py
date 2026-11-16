"""P9 B5: `POST /v1/notes/append` and `DELETE /v1/notes/append/{entry_id}` (+ `/openai/v1`), scope `v1`.

Gate: the /v1 gate decides first (password, "Require a key", loopback trust). On top, a request that is not local needs
a paired `wak_` key even in open mode; the key is also who owns the entry (Undo is the same key only). Local = loopback,
or Docker's gateway while APP_BIND is loopback (Docker Desktop shows the host's own calls as the gateway), so the
owner's unpaired Mac app works; with APP_BIND=0.0.0.0 the gateway is no longer trusted. Errors are OpenAI-shaped.
"""
import functools
import json
import os

from fastapi import APIRouter, Request, Response

from .auth import is_loopback, request_key_id
from .dictations import ID_RE
from .notes import NoteError
from .openai_api import PREFIXES, _authorized, oai_error
from .wyoming_listeners import default_gateway

MAX_REQUEST_BYTES = 1_000_000


@functools.cache
def _gateway() -> str | None:
    return default_gateway()


def _local(peer: str) -> bool:
    """This machine's own caller: loopback, or Docker's gateway while the app is published on loopback only (Docker
    Desktop delivers the host's `localhost` calls from the gateway). Like lm_proxy.py's `_extra_allowed`."""
    if is_loopback(peer):
        return True
    return is_loopback((os.environ.get("APP_BIND") or "127.0.0.1").strip()) and bool(peer) and peer == _gateway()


def _refuse(request: Request):
    """None when the caller may use the routes, else the 401."""
    peer = (request.scope.get("client") or ("", 0))[0]
    if _authorized(request) and (_local(peer) or request_key_id(request) is not None):
        return None
    return oai_error(401, "invalid or missing API key: pair this app first", code="invalid_api_key")


def _fail(e: NoteError):
    return oai_error(e.status, str(e), code=e.code)


async def _append_body(request: Request) -> tuple[str, str | None]:
    raw = await request.body()
    if len(raw) > MAX_REQUEST_BYTES:
        raise NoteError(413, "too_long", "the request is too large")
    try:
        body = json.loads(raw)
    except ValueError:
        body = None
    if not isinstance(body, dict):
        raise NoteError(422, "invalid", "the body must be a JSON object with text and optionally dictation_id")
    text, take = body.get("text"), body.get("dictation_id")
    if not isinstance(text, str) or not text.strip():
        raise NoteError(422, "invalid", "text is required")
    if take is not None and not isinstance(take, str):
        raise NoteError(422, "invalid", "dictation_id must be a string")
    return text, take if take and ID_RE.match(take) else None       # a bad id is treated as absent, like the header


def build_router(prefix: str) -> APIRouter:
    r = APIRouter(prefix=prefix)

    @r.post("/notes/append")
    async def append(request: Request):
        if (denied := _refuse(request)) is not None:
            return denied
        try:
            text, take = await _append_body(request)
            return request.app.state.services.notes_mac.append(text, key_id=request_key_id(request), dictation_id=take)
        except NoteError as e:
            return _fail(e)

    @r.delete("/notes/append/{entry_id}")
    async def undo(request: Request, entry_id: str):
        if (denied := _refuse(request)) is not None:
            return denied
        try:
            request.app.state.services.notes_mac.undo(entry_id, key_id=request_key_id(request))
        except NoteError as e:
            return _fail(e)
        return Response(status_code=204)

    return r


def build_routers() -> list[APIRouter]:
    return [build_router(p) for p in PREFIXES]
