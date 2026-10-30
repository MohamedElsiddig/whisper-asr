"""P10 MW2: Home Assistant (Wyoming) listeners (docs/API-CONTRACT.md "Home Assistant (Wyoming) listeners").

    GET    /api/wyoming                          overview: bind, ports, published, warnings, limits, presets, listeners
    POST   /api/wyoming/listeners                create (201) and start it if enabled
    GET    /api/wyoming/listeners/{id}           one listener (404)
    PATCH  /api/wyoming/listeners/{id}           partial update; restarts only that listener (422 code + field)
    DELETE /api/wyoming/listeners/{id}           stop + remove (204)
    POST   /api/wyoming/listeners/{id}/start     enabled = 1, (re)start (also retries a port that was in use)
    POST   /api/wyoming/listeners/{id}/stop      enabled = 0, stop
    POST   /api/wyoming/listeners/{id}/test      stt: describe + 1 s silence; tts: describe + the sample sentence
                                                 (kind "tts", audio_url); over loopback (409 when not listening)
    GET    /api/wyoming/listeners/{id}/test.wav  the last tts Test's audio, from memory (404 when none)

Stage MT: every listener carries `engine_state` ({ready, reason} for tts, null for stt) and the overview gains
`engines.tts` (Paradee companion + LFM3 worker state).

Behind the access password like every `/api`; the writes refuse a cross-site browser request (`check_origin`, 403).
Errors: `{error, detail, code, field?}`.
"""
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt

from .host_api import check_origin
from .wyoming_listeners import MAX_ALLOW, ListenerInvalid


TEXT_MAX = 1000   # generous: realistic bad values reach the store and get its `code` + `field`


class ListenerBody(BaseModel):
    """Create (POST) and partial update (PATCH): only the fields sent are applied. The store re-checks everything
    (ListenerInvalid -> 422 with `code` and `field`)."""
    model_config = ConfigDict(extra="forbid")

    type: str | None = Field(None, max_length=TEXT_MAX)
    name: str | None = Field(None, max_length=TEXT_MAX)
    enabled: StrictBool | None = None
    port: StrictInt | None = None
    language: str | None = Field(None, max_length=TEXT_MAX)
    engine: str | None = Field(None, max_length=TEXT_MAX)
    model: str | None = Field(None, max_length=TEXT_MAX)
    worker_id: str | None = Field(None, max_length=TEXT_MAX)
    fallback_model: str | None = Field(None, max_length=TEXT_MAX)
    voice: str | None = Field(None, max_length=TEXT_MAX)
    allow: list[str] | None = Field(None, max_length=MAX_ALLOW + 1)
    allow_any: StrictBool | None = None
    keep_in_history: StrictBool | None = None
    vocabulary: StrictBool | None = None


# Fields where an explicit JSON null means nothing (no "unset" state): POST and PATCH both drop the null, so it is
# the same as leaving the field out. Null stays meaningful for worker_id (the default worker), voice, model and
# fallback_model, where the store decides what it means.
NULL_IS_ABSENT = ("enabled", "allow_any", "keep_in_history", "vocabulary", "allow", "type", "name", "port",
                  "language", "engine")


def _sent(body: ListenerBody) -> dict:
    """The fields the client sent, minus explicit nulls on NULL_IS_ABSENT fields."""
    return {k: v for k, v in body.model_dump(exclude_unset=True).items()
            if not (v is None and k in NULL_IS_ABSENT)}


def _error(status: int, code: str, message: str, field: str | None = None) -> JSONResponse:
    body = {"error": message, "detail": message, "code": code}
    if field is not None:
        body["field"] = field
    return JSONResponse(body, status_code=status)


def _invalid(e: ListenerInvalid) -> JSONResponse:
    return _error(422, e.code, e.message, e.field)


def _not_found() -> JSONResponse:
    return _error(404, "not_found", "listener not found")


def build_router() -> APIRouter:
    r = APIRouter(prefix="/api/wyoming")

    def svc(request: Request):
        return request.app.state.services

    async def info(request: Request, lid: str) -> dict | None:
        row = svc(request).wyoming_listeners.row(lid)
        if row is None:
            return None
        return (await svc(request).wyoming.with_engine_states([svc(request).wyoming.public(row)]))[0]

    @r.get("")
    async def overview(request: Request):
        ov = svc(request).wyoming.overview()
        ov["listeners"] = await svc(request).wyoming.with_engine_states(ov["listeners"])
        ov["engines"] = {"tts": await svc(request).voice_models.engines_state()}
        return ov

    @r.post("/listeners", status_code=201)
    async def create(request: Request, body: ListenerBody):
        check_origin(request)
        try:
            row = svc(request).wyoming_listeners.create(_sent(body))
        except ListenerInvalid as e:
            return _invalid(e)
        await svc(request).wyoming.apply(row["id"])
        return JSONResponse(await info(request, row["id"]), status_code=201)

    @r.get("/listeners/{lid}")
    async def get_one(request: Request, lid: str):
        out = await info(request, lid)
        return out if out is not None else _not_found()

    @r.patch("/listeners/{lid}")
    async def patch(request: Request, lid: str, body: ListenerBody):
        check_origin(request)
        try:
            row = svc(request).wyoming_listeners.update(lid, _sent(body))
        except ListenerInvalid as e:
            return _invalid(e)
        if row is None:
            return _not_found()
        await svc(request).wyoming.apply(lid)
        return await info(request, lid)

    @r.delete("/listeners/{lid}", status_code=204)
    async def delete(request: Request, lid: str):
        check_origin(request)
        if not svc(request).wyoming_listeners.delete(lid):
            return _not_found()
        await svc(request).wyoming.remove(lid)
        return Response(status_code=204)

    async def _set_enabled(request: Request, lid: str, enabled: bool):
        check_origin(request)
        try:
            row = svc(request).wyoming_listeners.set_enabled(lid, enabled)
        except ListenerInvalid as e:                    # e.g. the stored port left a changed WYOMING_PORTS range
            return _invalid(e)
        if row is None:
            return _not_found()
        await svc(request).wyoming.apply(lid)
        return await info(request, lid)

    @r.post("/listeners/{lid}/start")
    async def start(request: Request, lid: str):
        return await _set_enabled(request, lid, True)

    @r.post("/listeners/{lid}/stop")
    async def stop(request: Request, lid: str):
        return await _set_enabled(request, lid, False)

    @r.post("/listeners/{lid}/test")
    async def self_test(request: Request, lid: str):
        check_origin(request)
        if svc(request).wyoming_listeners.row(lid) is None:
            return _not_found()
        try:
            return await svc(request).wyoming.self_test(lid)
        except LookupError as e:
            reason = str(e).strip("'")
            code = "engine_unavailable" if reason == "engine_unavailable" else "not_listening"
            suffix = f" ({reason})" if reason and reason != "not_listening" else ""
            return _error(409, code, "the listener is not listening" + suffix)

    @r.get("/listeners/{lid}/test.wav")
    async def test_wav(request: Request, lid: str):
        wav = svc(request).wyoming.test_wav(lid)
        if wav is None:
            return _error(404, "not_found", "no test audio for this listener")
        return Response(wav, media_type="audio/wav", headers={"Cache-Control": "no-store"})

    return r
