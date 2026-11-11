"""Item 6 routes (docs/API-CONTRACT.md "P8.1 — Remote server for Whisper Dictate"). Logic: dictate_remote.py.

  GET    /v1|/openai/v1/dictate/state     one read for the dictation app (`v1` key, password, loopback or open)
  POST   /v1|/openai/v1/dictate/pair      trade a pairing code for a `v1` key (exempt from the gate: the code is the credential)
  DELETE /v1|/openai/v1/dictate/pair      self-unpair: revoke the calling key (204; 409 not_a_key without one; 410 already_revoked for a dead wak_ key on an open server)
  POST   /api/dictate/pairings            the console makes a code
  GET    /api/dictate/pairings/{id}       waiting | paired | expired | cancelled (never the code, never a key)
  DELETE /api/dictate/pairings/{id}       cancel (idempotent)
  GET    /api/tls                         the console certificate's fingerprint (tls_info.py), null without `make tls`

/v1 refusals use the OpenAI error shape `{"error": {message, type, param, code}}`; /api ones `{error, detail, code}`.
"""
import json
import logging

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import JSONResponse

from . import dictate_remote as dr
from . import tls_info
from .api_keys import KEY_RE, ApiKeyError
from .auth import request_authorized, request_key_id, secret_from_headers
from .client_ip import request_client_ip
from .host_api import check_origin
from .openai_api import PREFIXES, oai_error
from .worker_dashboard import public_host
from .worker_setup import _iso, app_origin

log = logging.getLogger(__name__)
NO_STORE = {"Cache-Control": "no-store"}
MAX_BODY = 8 * 1024
DEFAULT_TLS_PORT = 8443


async def _object(request: Request) -> dict:
    """The JSON object body, read at most MAX_BODY bytes (a bigger one is refused before it is all read)."""
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > MAX_BODY:
        raise dr.PairError(413, "body_too_large", "the request body is too large")
    raw = b""
    async for chunk in request.stream():
        raw += chunk
        if len(raw) > MAX_BODY:
            raise dr.PairError(413, "body_too_large", "the request body is too large")
    try:
        data = json.loads(raw or b"{}")
    except ValueError:
        data = None
    if not isinstance(data, dict):
        raise dr.PairError(422, "bad_request", "the body must be a JSON object")
    return data


def _v1_error(e) -> JSONResponse:
    resp = oai_error(e.status, e.message, code=e.code)
    resp.headers["Cache-Control"] = "no-store"
    if e.status == 429:
        resp.headers["Retry-After"] = str(dr.PAIR_WINDOW_S)
    return resp


# ---------------------------------------------------------------- /v1
def build_router(prefix: str) -> APIRouter:
    r = APIRouter(prefix=prefix)

    def store(request: Request) -> dr.PairingStore:
        return request.app.state.dictate_pairings

    def denied(request: Request):
        return None if request_authorized(request, "v1") else oai_error(401, "invalid API key", code="invalid_api_key")

    @r.get("/dictate/state")
    async def get_state(request: Request):
        if (refusal := denied(request)) is not None:
            return refusal
        return JSONResponse(dr.state(request), headers=NO_STORE)

    @r.post("/dictate/pair", status_code=201)
    async def pair(request: Request):
        try:
            body = await _object(request)
            device = body.get("device")
            if not isinstance(device, dict):
                raise dr.PairError(422, "bad_device", "device must be an object with a name and a client")
            name = dr.clean_device(device.get("name"))          # a bad device is refused before the code is touched
            client = dr.check_client(device.get("client"))
            if not store(request).note_hit(request_client_ip(request)):
                raise dr.PairError(429, "rate_limited", "too many pairing attempts from this address; try again in a minute")
            item, key = store(request).pair(body.get("code"), name, client)
        except dr.PairError as e:
            return _v1_error(e)
        except ApiKeyError as e:                                 # 409 too_many_keys
            return _v1_error(e)
        return JSONResponse({"key": key, "key_id": item["id"], "name": item["name"], "scopes": item["scopes"],
                             "app": {"version": dr.__version__}}, status_code=201, headers=NO_STORE)

    @r.delete("/dictate/pair")
    async def unpair(request: Request):
        if (refusal := denied(request)) is not None:
            return refusal
        key_id = request_key_id(request)
        sent = secret_from_headers(request.scope["headers"])
        # no key id but a wak_ bearer: an open server lets a dead key through as anonymous; loopback trust skips
        # verification even for a live one, so only a key that really is dead gets 410
        if key_id is None and sent and KEY_RE.match(sent):
            live = request.app.state.services.api_keys.verify(sent, "v1")
            if live is None:
                return _v1_error(ApiKeyError(410, "already_revoked", "this key is already revoked or removed"))
            key_id = live["id"]
        try:
            request.app.state.services.api_keys.unpair(key_id)
        except ApiKeyError as e:
            return _v1_error(e)
        return Response(status_code=204, headers=NO_STORE)

    return r


def build_routers() -> list[APIRouter]:
    return [build_router(p) for p in PREFIXES]


# ---------------------------------------------------------------- the console
def _err(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse({"error": message, "detail": message, "code": code}, status_code=status, headers=NO_STORE)


def tls_dir(request: Request) -> str:
    return request.app.state.services.settings.tls_public_dir


def build_console_router() -> APIRouter:
    r = APIRouter()

    def store(request: Request) -> dr.PairingStore:
        return request.app.state.dictate_pairings

    @r.post("/api/dictate/pairings", status_code=201)
    async def create(request: Request):
        try:
            check_origin(request)
        except HTTPException:                                    # 403 from the cross-site check
            return _err(403, "cross_origin", "cross-origin request refused")
        try:
            body = await _object(request)
        except dr.PairError as e:
            return _err(e.status, e.code, e.message)
        label = body.get("name")
        if label is not None and not isinstance(label, str):
            return _err(422, "bad_request", "name must be text")
        origin, why = app_origin(request)
        if origin is None:
            return _err(409, "unreachable", why)
        p = store(request).create(label)
        return JSONResponse(
            {"id": p.id, "code": p.code, "expires_at": _iso(p.expires_at), "expires_in_s": dr.CODE_TTL_S,
             "app_url": origin, "plain_http": origin.startswith("http://"),
             "tls": tls_info.pairing_block(tls_dir(request)), "note": dr.NOTE_PLAIN_HTTP},
            status_code=201, headers=NO_STORE)

    @r.get("/api/dictate/pairings/{pid}")
    async def progress(request: Request, pid: str):
        p = store(request).get(pid)
        if p is None:
            return _err(404, "not_found", "no such pairing")
        return JSONResponse(store(request).view(p), headers=NO_STORE)

    @r.delete("/api/dictate/pairings/{pid}")
    async def cancel(request: Request, pid: str):
        try:
            check_origin(request)
        except HTTPException:
            return _err(403, "cross_origin", "cross-origin request refused")
        p = store(request).cancel(pid)
        if p is None:
            return _err(404, "not_found", "no such pairing")
        return JSONResponse(store(request).view(p), headers=NO_STORE)

    @r.get("/api/tls")
    async def tls(request: Request):
        settings = request.app.state.services.settings
        host = public_host(request) or "localhost"
        info = tls_info.read(tls_dir(request), host, settings.app_tls_port)
        return JSONResponse({"tls": info}, headers=NO_STORE)

    return r
