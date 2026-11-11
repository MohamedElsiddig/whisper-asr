"""/api/keys — API keys per client (api_keys.py). Behind the access password like every `/api`; the writes refuse a
cross-site browser request (`check_origin`, 403). No key (not even a valid one) opens these routes.

    GET    /api/keys               {keys: [Key], require: {v1, mcp}, scopes, limits}      (never a hash or a key)
    PUT    /api/keys/require       {v1?: bool, mcp?: bool} -> the same body as GET
    POST   /api/keys               {name, scopes} -> 201 {key, item}; `key` is shown ONCE (Cache-Control: no-store)
    POST   /api/keys/{id}/rotate   -> {key, item}; the old secret stops working at once
    PATCH  /api/keys/{id}          {name?, scopes?} -> Key
    DELETE /api/keys/{id}          revoke -> Key; `?purge=1` deletes an already revoked key -> {id, deleted: true}

Key = {id, name, prefix, scopes, created_at, last_used_at, revoked_at, legacy, uses_24h, uses_7d, paired}
(paired = {device, client} for a key made by a dictation pairing code (item 6), else null)
(uses_24h = today, UTC; uses_7d = the last 7 UTC days; both include what is not written yet).
require.<scope> = {on, source: "setting" | "env" | "default"}.
Errors: `{error, detail, code, field?}`; a 422 never repeats the value that was sent.
"""
import json

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from .api_keys import MAX_KEYS, MAX_NAME, REQUIRE_SETTINGS, SCOPES, ApiKeyError
from .host_api import check_origin

MAX_BODY = 8 * 1024
NO_STORE = {"Cache-Control": "no-store"}


def _error(status: int, code: str, message: str, field: str | None = None) -> JSONResponse:
    body = {"error": message, "detail": message, "code": code}
    if field is not None:
        body["field"] = field
    return JSONResponse(body, status_code=status, headers=NO_STORE)


async def _body(request: Request) -> dict:
    too_big = ApiKeyError(413, "body_too_large", "the request body is too large")
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > MAX_BODY:
        raise too_big                                   # refused before a byte is read
    raw = b""
    async for chunk in request.stream():                # a chunked body is cut off at the limit too
        raw += chunk
        if len(raw) > MAX_BODY:
            raise too_big
    try:
        data = json.loads(raw or b"{}")
    except ValueError:
        data = None
    if not isinstance(data, dict):
        raise ApiKeyError(422, "bad_value", "the body must be a JSON object")
    return data


def build_router() -> APIRouter:
    r = APIRouter(prefix="/api/keys")

    def keys(request: Request):
        return request.app.state.services.api_keys

    def listing(request: Request) -> dict:
        k = keys(request)
        return {"keys": k.list(), "require": k.require_state(), "scopes": list(SCOPES),
                "limits": {"max_keys": MAX_KEYS, "max_name": MAX_NAME}}

    @r.get("")
    async def list_keys(request: Request):
        return JSONResponse(listing(request), headers=NO_STORE)

    @r.put("/require")
    async def require(request: Request):
        check_origin(request)
        try:
            data = await _body(request)
            unknown = [k for k in data if k not in REQUIRE_SETTINGS]
            if unknown or not data:
                raise ApiKeyError(422, "unknown_field", "send v1 and/or mcp as true or false")
            for scope, on in data.items():
                keys(request).set_required(scope, on)
        except ApiKeyError as e:
            return _error(e.status, e.code, e.message)
        return JSONResponse(listing(request), headers=NO_STORE)

    @r.post("")
    async def create(request: Request):
        check_origin(request)
        try:
            data = await _body(request)
            item, key = keys(request).create(data.get("name"), data.get("scopes"))
        except ApiKeyError as e:
            return _error(e.status, e.code, e.message)
        return JSONResponse({"key": key, "item": item}, status_code=201, headers=NO_STORE)

    @r.post("/{key_id}/rotate")
    async def rotate(request: Request, key_id: str):
        check_origin(request)
        try:
            item, key = keys(request).rotate(key_id)
        except ApiKeyError as e:
            return _error(e.status, e.code, e.message)
        return JSONResponse({"key": key, "item": item}, headers=NO_STORE)

    @r.patch("/{key_id}")
    async def patch(request: Request, key_id: str):
        check_origin(request)
        try:
            data = await _body(request)
            if any(k not in ("name", "scopes") for k in data):
                raise ApiKeyError(422, "unknown_field", "only name and scopes can change")
            item = keys(request).update(key_id, data.get("name"), data.get("scopes"))
        except ApiKeyError as e:
            return _error(e.status, e.code, e.message)
        return JSONResponse(item, headers=NO_STORE)

    @r.delete("/{key_id}")
    async def delete(request: Request, key_id: str, purge: str | None = None):
        check_origin(request)
        try:
            if purge in ("1", "true"):
                keys(request).purge(key_id)
                return JSONResponse({"id": key_id, "deleted": True}, headers=NO_STORE)
            return JSONResponse(keys(request).revoke(key_id), headers=NO_STORE)
        except ApiKeyError as e:
            return _error(e.status, e.code, e.message)

    return r
