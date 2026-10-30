"""P10 MP: /api/lm-proxy — the LM Studio conversation proxy's settings, key and self-test (no UI yet).

    GET   /api/lm-proxy        ProxyState (never the key, never the LM Studio token)
    PATCH /api/lm-proxy        enabled, allow_mcp, allow_load, model_mode, model, allow, allow_any -> ProxyState;
                               turning it on the first time creates the key and answers it once as `key`
    POST  /api/lm-proxy/key    a new key {key, key_hint, created_at}, shown once; the old one stops working at once
    POST  /api/lm-proxy/test   {listening, upstream_ok, models, auth, latency_ms, error}

Behind the access password like every `/api`; the writes refuse a cross-site browser request (`check_origin`, 403).
Errors: `{error, detail, code, field?}`; a 422 never repeats the value that was sent.
"""
import json

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from .host_api import check_origin
from .lm_proxy import ProxyInvalid

MAX_BODY = 16 * 1024
NO_STORE = {"Cache-Control": "no-store"}        # an answer that carries a key is never cached


def _error(status: int, code: str, message: str, field: str | None = None) -> JSONResponse:
    body = {"error": message, "detail": message, "code": code}
    if field is not None:
        body["field"] = field
    return JSONResponse(body, status_code=status)


def build_router() -> APIRouter:
    r = APIRouter(prefix="/api/lm-proxy")

    def mgr(request: Request):
        return request.app.state.services.lm_proxy

    @r.get("")
    async def state(request: Request):
        return mgr(request).state()

    @r.patch("")
    async def patch(request: Request):
        check_origin(request)
        raw = await request.body()
        if len(raw) > MAX_BODY:
            return _error(413, "body_too_large", "the request body is too large")
        try:
            fields = json.loads(raw or b"{}")
        except ValueError:
            fields = None
        if not isinstance(fields, dict):
            return _error(422, "bad_value", "the body must be a JSON object")
        try:
            created = await mgr(request).update(fields)
        except ProxyInvalid as e:
            return _error(422, e.code, e.message, e.field)
        await mgr(request).apply()
        out = mgr(request).state()
        if created is None:
            return out
        out["key"] = created
        return JSONResponse(out, headers=NO_STORE)

    @r.post("/key")
    async def rotate(request: Request):
        check_origin(request)
        return JSONResponse(await mgr(request).rotate_key(), headers=NO_STORE)

    @r.post("/test")
    async def self_test(request: Request):
        check_origin(request)
        return await mgr(request).self_test()

    return r
