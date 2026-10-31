"""GS-1: the GPU sharing card (docs/API-CONTRACT.md "GPU sharing (shared base)", plan §3.9).

    GET  /api/gpu-share                     policy, may-unload list, domain, memory, footprints, recent decisions
    PUT  /api/gpu-share                     {policy?, may_unload?, rule?, protected?, worker?, margin_mb?, min_resident_sec?} (422)
    GET  /api/gpu-share/lmstudio            LM Studio's models with their loaded instances (dropdown + Loaded now)
    POST /api/gpu-share/lmstudio/unload     {instance_id, force?, confirm?} → {freed_mb, sec} | 409 | 422

Behind the access password like every `/api` route; the two writes also refuse a cross-site browser request
(`check_origin`). Opening the card reads the worker's `/health` and LM Studio's list once — never a model call.
"""
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt

from .gpu_share import MAY_UNLOAD_MAX, MODEL_KEY_MAX, PROTECTED_MAX, GpuShareError
from .host_api import check_origin


class GpuSharePatch(BaseModel):
    """Partial: only what the card changed. Every value is re-checked by `GpuShare.update` (422)."""
    model_config = ConfigDict(extra="forbid")

    policy: str | None = Field(None, max_length=16)
    may_unload: list[str] | None = Field(None, max_length=MAY_UNLOAD_MAX)
    rule: str | None = Field(None, max_length=16)
    protected: list[str] | None = Field(None, max_length=PROTECTED_MAX)
    worker: str | None = Field(None, max_length=64)
    margin_mb: StrictInt | None = None
    min_resident_sec: StrictInt | None = None


class LmUnload(BaseModel):
    """`force` stops a model LM Studio may be answering with (the reply in progress stops), so it needs `confirm`."""
    model_config = ConfigDict(extra="forbid")

    instance_id: str = Field(..., min_length=1, max_length=MODEL_KEY_MAX)
    force: StrictBool = False
    confirm: StrictBool = False


def _err(e: GpuShareError) -> JSONResponse:
    return JSONResponse({"error": str(e), "detail": str(e), "code": e.code}, status_code=e.status)


def build_router() -> APIRouter:
    r = APIRouter(prefix="/api/gpu-share")

    def share(request: Request):
        return request.app.state.services.gpu_share

    @r.get("")
    async def get_state(request: Request):
        return await share(request).state()

    @r.put("")
    async def put_state(request: Request, body: GpuSharePatch):
        check_origin(request)
        try:
            share(request).update(body.model_dump(exclude_unset=True))
        except GpuShareError as e:
            return _err(e)
        return await share(request).state()

    @r.get("/lmstudio")
    async def lm_models(request: Request):
        try:
            return await share(request).lm_models()
        except GpuShareError as e:
            return _err(e)

    @r.post("/lmstudio/unload")
    async def lm_unload(request: Request, body: LmUnload):
        check_origin(request)
        try:
            return await share(request).unload_lm(body.instance_id, force=body.force, confirm=body.confirm)
        except GpuShareError as e:
            return _err(e)

    return r
