"""/api/host (decision 29): the "This machine" card and its actions through the host helper."""
from urllib.parse import urlparse

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

from .host import ACTIONS, STOPPING_ACTIONS, HostError
from .services import Services

# make dev: the Vite dev server proxies /api with changeOrigin, so its pages send this Origin with Host = the app
DEV_ORIGINS = ("http://localhost:5173", "http://127.0.0.1:5173")


class ActionBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: str
    reuse_env: bool | None = None
    force: bool | None = None          # A76: "Stop anyway" for stop/restart while a job runs


def _svc(request: Request) -> Services:
    return request.app.state.services


def _err(status: int, message: str, code: str | None = None) -> JSONResponse:
    body = {"error": message, "detail": message}
    if code:                                   # P10 MW3: e.g. 409 not_cancellable for a running network change
        body["code"] = code
    return JSONResponse(body, status_code=status)


def check_origin(request: Request) -> None:
    """CSRF: a browser POST from another site carries its Origin; only same-origin (or no Origin: curl, tests,
    server-side clients) may act on the host."""
    origin = request.headers.get("origin")
    if origin is None:
        return
    if origin in DEV_ORIGINS:
        return
    u = urlparse(origin)
    host = request.headers.get("host", "")
    if u.scheme in ("http", "https") and u.netloc and u.netloc.lower() == host.lower():
        return
    raise HTTPException(403, "cross-origin request refused")


def build_router() -> APIRouter:
    r = APIRouter(prefix="/api/host")

    @r.get("")
    async def host_info(request: Request):
        return await _svc(request).host.info()

    @r.post("/actions", status_code=202)
    async def start_action(request: Request, body: ActionBody):
        check_origin(request)
        if body.action not in ACTIONS:
            return _err(422, f"action must be one of {', '.join(ACTIONS)}")
        if body.reuse_env is not None and body.action != "setup":
            return _err(422, "reuse_env is only for setup")
        if body.force is not None and body.action not in STOPPING_ACTIONS:
            return _err(422, "force is only for stop and restart")
        try:
            aid = _svc(request).host.start(body.action, bool(body.reuse_env), bool(body.force))
        except HostError as e:
            return _err(e.status, str(e), e.code)
        return JSONResponse({"id": aid}, status_code=202)

    @r.get("/actions/{aid}")
    async def get_action(request: Request, aid: str):
        a = _svc(request).host.action(aid)
        if a is None:
            raise HTTPException(404, "action not found")
        return a

    @r.post("/actions/{aid}/cancel", status_code=202)
    async def cancel_action(request: Request, aid: str):
        check_origin(request)
        try:
            return JSONResponse(_svc(request).host.cancel(aid), status_code=202)
        except HostError as e:
            return _err(e.status, str(e), e.code)

    return r
