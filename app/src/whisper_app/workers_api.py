"""/api/workers (design change 11): list with live status, CRUD, test, models, routing, model download,
model unload and model removal."""
import time
from typing import Literal

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from .cloud_stt import CATALOGUE, PROVIDERS, CloudSTTWorker
from .services import IdleError, IngestError, Services
from .worker_client import OpenAICompatWorker, WorkerClient, WorkerError
from .workers import WorkerConflict, WorkerInvalid, WorkerStore, cloud_provider, is_cloud

Kind = Literal["native", "openai_compatible", "cloud"]


class WorkerCreate(BaseModel):
    name: str = Field(..., max_length=80)
    kind: Kind
    url: str | None = Field(None, max_length=500)          # cloud: ignored, derived from `provider`
    token: str | None = Field(None, max_length=1000)
    model: str | None = Field(None, max_length=200)
    is_default: bool = False
    enabled: bool = True
    provider: str | None = Field(None, max_length=40)       # cloud: "groq" | "openai"
    key_from_provider: str | None = Field(None, max_length=80)   # cloud openai: copy the saved Documents key


class WorkerPatch(BaseModel):
    name: str | None = Field(None, max_length=80)
    kind: Kind | None = None
    url: str | None = Field(None, max_length=500)
    token: str | None = Field(None, max_length=1000)
    model: str | None = Field(None, max_length=200)
    is_default: bool | None = None
    enabled: bool | None = None
    provider: str | None = Field(None, max_length=40)
    key_from_provider: str | None = Field(None, max_length=80)


class WorkerTest(BaseModel):
    kind: Kind
    url: str | None = Field(None, max_length=500)
    token: str | None = Field(None, max_length=1000)
    model: str | None = Field(None, max_length=200)
    provider: str | None = Field(None, max_length=40)
    key_from_provider: str | None = Field(None, max_length=80)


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


def _conflict(e: WorkerConflict) -> JSONResponse:
    return JSONResponse({"error": e.code or str(e), "detail": str(e)}, status_code=409)


def _not_applicable(what: str) -> JSONResponse:
    msg = f"{what} is not available on a cloud worker"
    return JSONResponse({"error": "not_applicable", "detail": msg}, status_code=409)


def _svc(request: Request) -> Services:
    return request.app.state.services


def _is_cloud_id(svc: Services, wid: str) -> bool:
    return is_cloud(svc.workers.row(wid))


def _saved_openai_key(svc: Services, provider: str | None, ref: str) -> str:
    """The key of the saved Documents provider `ref`, copied server-side (it never reaches the browser). Only the
    real OpenAI provider's key may go to OpenAI: a custom endpoint's key must not be sent to another host."""
    if provider != "openai":
        raise WorkerInvalid("key_from_provider is only for an OpenAI cloud worker")
    p = svc.providers.row(ref)
    if p is None or p["kind"] != "openai":
        raise WorkerInvalid("key_from_provider must name a saved OpenAI provider")
    if not p["api_key"]:
        raise WorkerInvalid("that provider has no API key saved")
    return p["api_key"]


def catalogue() -> dict:
    """Static: the providers and models a cloud worker can use, with capabilities and prices (no network)."""
    out = []
    for pid, info in PROVIDERS.items():
        models = [{"id": m, "segments": c["segments"], "translate": c["translate"], "prompt": c["prompt"],
                   "max_sec": c["max_sec"], "usd_per_hour": c["usd_per_hour"], "min_billed_sec": c["min_billed_sec"],
                   **({"deprecated": True} if c.get("deprecated") else {})}
                  for (p, m), c in CATALOGUE.items() if p == pid]
        out.append({"id": pid, "label": info["label"], "base_url": info["base_url"], "region": info["region"],
                    "max_upload_mb": info["max_upload_mb"], "format": info["format"],
                    "privacy_note": f"Audio leaves this machine. It is sent to {info['label']} ({info['region']}) "
                                    "for transcription and billed to your key.",
                    "models": models})
    return {"providers": out}


async def _test_client(client, kind: str) -> dict:
    """{ok, latency_ms, models?, device?, error?} for a saved or unsaved worker."""
    t0 = time.monotonic()
    try:
        if isinstance(client, CloudSTTWorker):            # GET {base}/models with the key: free, never raises
            return await client.test()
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


async def _test_unsaved_cloud(svc: Services, body: WorkerTest):
    provider = (body.provider or "").strip().lower()
    if provider not in PROVIDERS:
        return _err(422, f"provider must be one of {', '.join(PROVIDERS)}")
    model = (body.model or "").strip()
    if not model:
        return _err(422, "model is required for a cloud worker")
    try:
        token = _saved_openai_key(svc, provider, body.key_from_provider) if body.key_from_provider else body.token
    except WorkerInvalid as e:
        return _err(422, str(e))
    client = CloudSTTWorker(provider, token, model, tmp_dir=svc.tmp, transport=svc.pool.transport)
    try:
        return await _test_client(client, "cloud")
    finally:
        await client.aclose()


def build_router() -> APIRouter:
    r = APIRouter(prefix="/api/workers")

    @r.get("/cloud/catalogue")
    async def cloud_catalogue():
        return catalogue()

    @r.get("")
    async def list_workers(request: Request):
        svc = _svc(request)
        return {"workers": await svc.pool.list_public(), "routing": svc.workers.routing()}

    @r.post("", status_code=201)
    async def create_worker(request: Request, body: WorkerCreate):
        svc = _svc(request)
        fields = body.model_dump()
        ref = fields.pop("key_from_provider")
        try:
            if ref and fields["kind"] != "cloud":
                raise WorkerInvalid("key_from_provider is only for a cloud worker")
            if ref:
                fields["token"] = _saved_openai_key(svc, (fields["provider"] or "").lower(), ref)
            row = svc.workers.create(**fields)
        except WorkerInvalid as e:
            return _err(422, str(e))
        except WorkerConflict as e:
            return _conflict(e)
        svc.runner.notify()
        out = await svc.pool.public(row, force=True)
        warn = WorkerStore.model_warning(cloud_provider(row), row["model"])
        return JSONResponse({**out, **({"warning": warn} if warn else {})}, status_code=201)

    @r.put("/routing")
    async def put_routing(request: Request, body: RoutingBody):
        svc = _svc(request)
        out = svc.workers.set_routing(body.fallback)
        svc.runner.notify()
        return out

    @r.post("/test")
    async def test_unsaved(request: Request, body: WorkerTest):
        svc = _svc(request)
        if body.kind == "cloud":
            return await _test_unsaved_cloud(svc, body)
        url = (body.url or "").strip().rstrip("/")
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
        fields = body.model_dump(exclude_unset=True)
        ref = fields.pop("key_from_provider", None)
        try:
            if ref:
                cur = svc.workers.row(wid)
                if cur is not None and cur["kind"] != "cloud":
                    raise WorkerInvalid("key_from_provider is only for a cloud worker")
                prov = (fields.get("provider") or (cur or {}).get("provider") or "").lower()
                fields["token"] = _saved_openai_key(svc, prov, ref)
            row = svc.workers.update(wid, fields)
        except WorkerInvalid as e:
            return _err(422, str(e))
        except WorkerConflict as e:
            return _conflict(e) if e.code else _err(409, str(e))
        if row is None:
            raise HTTPException(404, "worker not found")
        svc.pool.forget_probe(wid)
        svc.runner.notify()
        out = await svc.pool.public(row, force=True)
        warn = WorkerStore.model_warning(cloud_provider(row), row["model"])
        return {**out, **({"warning": warn} if warn else {})}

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
        if is_cloud(row):                       # the model list of a provider is GET /api/workers/cloud/catalogue
            return _not_applicable("a model list")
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
        if _is_cloud_id(svc, wid):
            return _not_applicable("downloading models")
        try:
            res = await svc.start_download(wid, body.model_id if body else None)
        except IngestError as e:
            return _err(e.status, str(e))
        return JSONResponse(res, status_code=202)

    @r.post("/{wid}/download/convert", status_code=202)
    async def convert_download(request: Request, wid: str, body: DownloadBody | None = None):
        """#68 "Retry conversion": convert the kept, verified download of the dialect Turbo again (no download).
        409 when the worker has nothing kept to convert, or is already working."""
        svc = _svc(request)
        if _is_cloud_id(svc, wid):
            return _not_applicable("converting a model")
        try:
            res = await svc.start_download(wid, body.model_id if body else None, convert=True)
        except IngestError as e:
            return _err(e.status, str(e))
        return JSONResponse(res, status_code=202)

    @r.post("/{wid}/download/cancel")
    async def cancel_download(request: Request, wid: str):
        svc = _svc(request)
        if _is_cloud_id(svc, wid):
            return _not_applicable("downloading models")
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
        if _is_cloud_id(svc, wid):
            return _not_applicable("unloading a model")
        try:
            return await svc.unload_model(wid, model_id)
        except IngestError as e:
            return _err(e.status, str(e))

    @r.get("/{wid}/idle")
    async def get_idle(request: Request, wid: str):
        """Unload when idle, per kind (#64n–p): the worker's timers (`mode: worker`) or, on a legacy worker, the
        whisper value it reports (`mode: legacy`). docs/API-CONTRACT.md → "Idle unload per kind"."""
        if _is_cloud_id(_svc(request), wid):
            return _not_applicable("idle unload")
        try:
            return await _svc(request).worker_idle(wid)
        except IdleError as e:
            return JSONResponse(e.body, status_code=e.status)

    @r.put("/{wid}/idle")
    async def put_idle(request: Request, wid: str):
        """Set one or more kinds; answers the GET shape re-read from the worker. A bad body is a 422 naming the
        field (`idle_changes`), checked before the worker is looked up or called."""
        if _is_cloud_id(_svc(request), wid):
            return _not_applicable("idle unload")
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
        if _is_cloud_id(svc, wid):
            return _not_applicable("removing a model")
        try:
            return await svc.delete_model(wid, model_id)
        except IngestError as e:
            return _err(e.status, str(e))

    return r
