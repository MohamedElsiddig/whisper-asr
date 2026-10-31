"""/api/workers (design change 11): list with live status, CRUD, test, models, routing, model download,
model unload and model removal."""
import time
from typing import Literal

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from .services import IdleError, IngestError, Services
from .worker_client import OpenAICompatWorker, WorkerClient, WorkerError
from .workers import WorkerConflict, WorkerInvalid

Kind = Literal["native", "openai_compatible"]


class WorkerCreate(BaseModel):
    name: str = Field(..., max_length=80)
    kind: Kind
    url: str = Field(..., max_length=500)
    token: str | None = Field(None, max_length=1000)
    model: str | None = Field(None, max_length=200)
    is_default: bool = False
    enabled: bool = True


class WorkerPatch(BaseModel):
    name: str | None = Field(None, max_length=80)
    kind: Kind | None = None
    url: str | None = Field(None, max_length=500)
    token: str | None = Field(None, max_length=1000)
    model: str | None = Field(None, max_length=200)
    is_default: bool | None = None
    enabled: bool | None = None


class WorkerTest(BaseModel):
    kind: Kind
    url: str = Field(..., max_length=500)
    token: str | None = Field(None, max_length=1000)
    model: str | None = Field(None, max_length=200)


class RoutingBody(BaseModel):
    fallback: Literal["wait", "next_ready"]


class DownloadBody(BaseModel):
    model_id: str | None = Field(None, max_length=200)


# MI (#64n–p): integer minutes 1–1440 or "never". Strict: booleans, floats (5.0 too), numeric strings, 0, negatives
# and null are refused. Checked by hand rather than by a pydantic model so the 422 says, in the contract's shape,
# which field is wrong and what it takes (QA): {"error": "invalid_idle", "field"?: …, "detail": …}.
IDLE_FIELDS = ("whisper", "text", "tts")
IDLE_VALUE_DETAIL = 'use a whole number of minutes 1–1440, or "never"'


class IdleBodyError(Exception):
    def __init__(self, detail: str, field: str | None = None):
        super().__init__(detail)
        self.body = {"error": "invalid_idle", **({"field": field} if field else {}), "detail": detail}


def _idle_value_ok(v) -> bool:
    return v == "never" if isinstance(v, str) else type(v) is int and 1 <= v <= 1440


def idle_changes(raw) -> dict:
    """`PUT /api/workers/{id}/idle`'s body → `{kind: IdleValue}` (only the kinds sent), or `IdleBodyError`."""
    if not isinstance(raw, dict):
        raise IdleBodyError("send a JSON object such as {\"whisper\": 5}")
    if not raw:
        raise IdleBodyError("send at least one of whisper, text, tts")
    for key in raw:
        if key not in IDLE_FIELDS:
            raise IdleBodyError(f"unknown setting {key!r}; use whisper, text or tts", field=str(key))
    for key in IDLE_FIELDS:
        if key in raw and not _idle_value_ok(raw[key]):
            raise IdleBodyError(IDLE_VALUE_DETAIL, field=key)
    return {k: raw[k] for k in IDLE_FIELDS if k in raw}


def _err(status: int, message: str) -> JSONResponse:
    return JSONResponse({"error": message, "detail": message}, status_code=status)


def _svc(request: Request) -> Services:
    return request.app.state.services


async def _test_client(client, kind: str) -> dict:
    """{ok, latency_ms, models?, device?, error?} for a saved or unsaved worker."""
    t0 = time.monotonic()
    try:
        if kind == "native":
            h = await client.health()
            out = {"ok": h.get("model_present", True) is not False, "device": h.get("device"),
                   "models": [h["model_id"]] if h.get("model_id") else None}
            if not out["ok"]:
                out["error"] = "model_not_found"
        else:
            p = await client.probe()
            out = {"ok": True, "device": p.get("device"), "models": p.get("models")}
    except WorkerError as e:
        out = {"ok": False, "error": str(e)}
    out["latency_ms"] = round((time.monotonic() - t0) * 1000)
    return out


def build_router() -> APIRouter:
    r = APIRouter(prefix="/api/workers")

    @r.get("")
    async def list_workers(request: Request):
        svc = _svc(request)
        return {"workers": await svc.pool.list_public(), "routing": svc.workers.routing()}

    @r.post("", status_code=201)
    async def create_worker(request: Request, body: WorkerCreate):
        svc = _svc(request)
        try:
            row = svc.workers.create(**body.model_dump())
        except WorkerInvalid as e:
            return _err(422, str(e))
        svc.runner.notify()
        return JSONResponse(await svc.pool.public(row, force=True), status_code=201)

    @r.put("/routing")
    async def put_routing(request: Request, body: RoutingBody):
        svc = _svc(request)
        out = svc.workers.set_routing(body.fallback)
        svc.runner.notify()
        return out

    @r.post("/test")
    async def test_unsaved(request: Request, body: WorkerTest):
        svc = _svc(request)
        url = body.url.strip().rstrip("/")
        if not url.startswith(("http://", "https://")):
            return _err(422, "url must be an http(s) URL")
        client = (WorkerClient(url, body.token or "") if body.kind == "native" else
                  OpenAICompatWorker(url, body.token, body.model, tmp_dir=svc.tmp, transport=svc.pool.transport))
        try:
            return await _test_client(client, body.kind)
        finally:
            await client.aclose()

    @r.patch("/{wid}")
    async def patch_worker(request: Request, wid: str, body: WorkerPatch):
        svc = _svc(request)
        try:
            row = svc.workers.update(wid, body.model_dump(exclude_unset=True))
        except WorkerInvalid as e:
            return _err(422, str(e))
        except WorkerConflict as e:
            return _err(409, str(e))
        if row is None:
            raise HTTPException(404, "worker not found")
        svc.pool.forget_probe(wid)
        svc.runner.notify()
        return await svc.pool.public(row, force=True)

    @r.delete("/{wid}", status_code=204)
    async def delete_worker(request: Request, wid: str):
        svc = _svc(request)
        try:
            if not svc.workers.delete(wid):
                raise HTTPException(404, "worker not found")
        except WorkerConflict as e:
            return _err(409, str(e))
        svc.pool.forget(wid)
        return Response(status_code=204)

    @r.post("/{wid}/test")
    async def test_worker(request: Request, wid: str):
        svc = _svc(request)
        row = svc.workers.row(wid)
        if row is None:
            raise HTTPException(404, "worker not found")
        out = await _test_client(svc.pool.client(row), row["kind"])
        svc.pool.forget_probe(wid)
        return out

    @r.get("/{wid}/models")
    async def worker_models(request: Request, wid: str):
        svc = _svc(request)
        row = svc.workers.row(wid)
        if row is None:
            raise HTTPException(404, "worker not found")
        client = svc.pool.client(row)
        try:
            if row["kind"] == "native":
                h = await client.health()
                # P3.7: the worker lists its known models (id, name, size, present, loaded); older workers don't
                detail = h.get("models") or ([{"id": h["model_id"], "name": h.get("model"), "present":
                                               h.get("model_present", True), "loaded": h.get("model_loaded")}]
                                             if h.get("model_id") else [])
                return {"models": [m["id"] for m in detail if m.get("present")], "detail": detail,
                        "models_root": h.get("models_root"), "models_root_kind": h.get("models_root_kind")}
            return {"models": await client.models()}
        except WorkerError as e:
            return _err(502, str(e))

    @r.post("/{wid}/download", status_code=202)
    async def download(request: Request, wid: str, body: DownloadBody | None = None):
        svc = _svc(request)
        try:
            res = await svc.start_download(wid, body.model_id if body else None)
        except IngestError as e:
            return _err(e.status, str(e))
        return JSONResponse(res, status_code=202)

    @r.post("/{wid}/download/cancel")
    async def cancel_download(request: Request, wid: str):
        svc = _svc(request)
        try:
            return await svc.cancel_download(wid)
        except IngestError as e:
            return _err(e.status, str(e))

    @r.post("/{wid}/models/{model_id:path}/unload")
    async def unload_model(request: Request, wid: str, model_id: str):
        """Drop one resident model on a worker that supports it (the console's Unload button).

        The worker's answer passes through: `200 {ok, unloaded, was_loaded, freed_mb, models}` (also when it
        was not resident — a second click must not fail), `404` an unknown id, `409` while the GPU is busy.
        A worker without the per-model route (the native Mac worker today) is 409.
        """
        svc = _svc(request)
        try:
            return await svc.unload_model(wid, model_id)
        except IngestError as e:
            return _err(e.status, str(e))

    @r.get("/{wid}/idle")
    async def get_idle(request: Request, wid: str):
        """Unload when idle, per kind (#64n–p): the worker's timers (`mode: worker`) or, on a legacy worker, the
        whisper value it reports (`mode: legacy`). docs/API-CONTRACT.md → "Idle unload per kind"."""
        try:
            return await _svc(request).worker_idle(wid)
        except IdleError as e:
            return JSONResponse(e.body, status_code=e.status)

    @r.put("/{wid}/idle")
    async def put_idle(request: Request, wid: str):
        """Set one or more kinds; answers the GET shape re-read from the worker. A bad body is a 422 naming the
        field (`idle_changes`), checked before the worker is looked up or called."""
        try:
            raw = await request.json()
        except ValueError:
            return JSONResponse(IdleBodyError("send a JSON object such as {\"whisper\": 5}").body, status_code=422)
        try:
            changes = idle_changes(raw)
        except IdleBodyError as e:
            return JSONResponse(e.body, status_code=422)
        try:
            return await _svc(request).set_worker_idle(wid, changes)
        except IdleError as e:
            return JSONResponse(e.body, status_code=e.status)

    @r.delete("/{wid}/models/{model_id:path}")
    async def delete_model(request: Request, wid: str, model_id: str):
        """Remove one model's own cache folder on a worker that supports it (#48, the console's Remove button).

        The worker's answer passes through untouched: `200 {ok, removed, freed_mb, freed_bytes, models}`,
        `409` (`busy` mid-transcription, `model_loaded`, or `downloading`), `404 model_not_found`, `500` when
        the volume refuses the unlink. A worker without the route (the native Mac worker today) is 409, so the
        console never shows a removal that did not happen.
        """
        svc = _svc(request)
        try:
            return await svc.delete_model(wid, model_id)
        except IngestError as e:
            return _err(e.status, str(e))

    return r
