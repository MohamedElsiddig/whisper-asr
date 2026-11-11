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
    GET    /api/wyoming/network                  P10 MW3: who can reach the listeners (state, addresses, last apply)
    POST   /api/wyoming/network                  apply local | lan through the host helper (202 id), wait, dry run
    DELETE /api/wyoming/network/pending          drop a change that waits for running jobs (204 / 404)

Stage MT: every listener carries `engine_state` ({ready, reason} for tts, null for stt) and the overview gains
`engines.tts` (the Paradee and Supertonic companion state).

Behind the access password like every `/api`; the writes refuse a cross-site browser request (`check_origin`, 403).
Errors: `{error, detail, code, field?}`.
"""
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt

from . import wyoming_network as wn
from .host import HostError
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


class NetworkBody(BaseModel):
    """POST /api/wyoming/network. `ports` is checked by wyoming_network.validate (422 `invalid_ports` + field)."""
    model_config = ConfigDict(extra="forbid")

    mode: str | None = Field(None, max_length=TEXT_MAX)
    bind: str | None = Field(None, max_length=TEXT_MAX)
    ports: Any = None
    wait: StrictBool = False
    check_only: StrictBool = False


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


def _net_error(e: wn.NetworkError) -> JSONResponse:
    """`{error, detail, code, field?}` plus the extra keys of that refusal (`ids`, `count`, `reserved`, `reason`)."""
    body = {"error": e.message, "detail": e.message, "code": e.code}
    if e.field is not None:
        body["field"] = e.field
    body.update(e.extra)
    return JSONResponse(body, status_code=e.status)


def network_view(svc) -> dict:
    """GET /api/wyoming/network (and the `network` of a POST's answer)."""
    host, net = svc.host, svc.wyoming.net
    h = host.host_file()
    act = host.latest_network()
    pending = host.network_pending()
    platform = host.platform()
    warnings = []
    if platform == "darwin":
        warnings.append("mac_peer_hidden")        # owner default: a Mac LAN apply is allowed, with this warning
    elif platform == "unknown":
        warnings.append("peer_unknown")
    if not isinstance(h.get("interfaces"), list):
        warnings.append("addresses_unknown")      # no helper yet, or one from before MW3
    if net.bad_ports:
        warnings.append("bad_port_range")
    if net.bind == "0.0.0.0":
        warnings.append("all_addresses")       # set by hand in .env; the console never offers it, but can leave it
    return {
        "state": wn.state(net, h, act, pending),
        "bind": net.bind, "bind_all": net.bind == "0.0.0.0",
        "ports": {"from": net.port_from, "to": net.port_to}, "published": net.published,
        "platform": platform, "peer_visible": platform == "linux", "helper": {"online": host.online()},
        "addresses": wn.addresses(h), "default_ports": wn.default_ports(), "reserved_ports": net.reserved_ports,
        "warnings": warnings, "jobs_running": host.jobs_running(),
        "action": host.action_view(act) if act else None,
        "pending": pending, "last_applied": host.last_applied_network(), "fallback": host.fallback(),
    }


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
        # clean-up batch: the far-field boost switch (#70), the value the listeners use now (saved wins over the env default)
        ov["farfield"] = {"enhance": bool(svc(request).farfield_options()["enhance"]),
                          "from": "saved" if svc(request).db.has_setting("wyoming_enhance") else "default"}
        return ov

    @r.post("/ar-switch/seen")
    async def ar_switch_seen(request: Request):
        """#68 (68b3 A): the owner dismissed the one-time "Assist AR now uses ..." note. Remembered on the server, so it
        is gone on every device. 404 `not_found` when no switch ever ran. Idempotent."""
        check_origin(request)
        seen = svc(request).wyoming_listeners.mark_ar_switch_seen()
        return seen if seen is not None else _error(404, "not_found", "no switch to dismiss")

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

    # --- P10 MW3: network access ---
    @r.get("/network")
    async def get_network(request: Request):
        return network_view(svc(request))

    @r.post("/network", status_code=202)
    async def set_network(request: Request, body: NetworkBody):
        check_origin(request)
        s = svc(request)
        host, net = s.host, s.wyoming.net
        try:
            plan = wn.validate(body.mode, body.bind, body.ports, net)
            h = host.host_file()
            if not body.check_only and wn.same_as_running(plan, net, h):
                return JSONResponse({"changed": False, "network": network_view(s)}, status_code=200)
            if not host.online():
                raise wn.NetworkError(503, "helper_offline", "the host helper is offline (it starts with make up)")
            if host.platform() == "unknown":
                raise wn.NetworkError(409, "platform_unknown", "this machine hasn't been detected yet; try again")
            if wn.restart_needed(net, h):
                # the helper's rollback restores the .env it finds; one the app never ran with is not a safe restore
                raise wn.NetworkError(409, "env_differs_from_running", ".env holds network settings this app isn't "
                                      "running with (edited by hand, or a restart never happened); restart the app "
                                      "(make up) first, then apply")
            wn.check_on_host(plan, h)
            ids = wn.outside_range(s.wyoming_listeners.rows(), plan)
            if ids:
                raise wn.NetworkError(409, "listeners_outside_range",
                                      f"{len(ids)} listener(s) use a port outside {plan.ports}; move or stop them "
                                      "first", "ports", ids=ids)
            if not body.check_only:
                if host.network_pending() is not None:
                    raise wn.NetworkError(409, "already_pending", "a change already waits for the running jobs")
                n = host.jobs_running()
                busy = host.busy()
                if body.wait and (n or busy is not None):   # it waits for running jobs and a busy helper alike
                    host.set_network_pending(plan.mode, plan.bind, plan.port_from, plan.port_to)
                    return JSONResponse({"pending": True, "network": network_view(s)}, status_code=202)
                if busy is not None:
                    raise wn.NetworkError(409, "helper_busy", f"another action is running ({busy['action']})")
                if n:
                    raise wn.NetworkError(409, "jobs_running", f"{n} job(s) are transcribing; restarting the app "
                                          "would interrupt them", count=n)
            aid = host.start_network(plan.mode, plan.bind, plan.ports, check_only=body.check_only)
        except wn.NetworkError as e:
            return _net_error(e)
        except HostError as e:
            return _error(e.status, e.code or "helper_error", str(e))
        return JSONResponse({"id": aid, "network": network_view(s)}, status_code=202)

    @r.delete("/network/pending", status_code=204)
    async def drop_pending(request: Request):
        check_origin(request)
        if not svc(request).host.clear_network_pending():
            return _error(404, "not_found", "no network change is waiting")
        return Response(status_code=204)

    @r.get("/listeners/{lid}/test.wav")
    async def test_wav(request: Request, lid: str):
        wav = svc(request).wyoming.test_wav(lid)
        if wav is None:
            return _error(404, "not_found", "no test audio for this listener")
        return Response(wav, media_type="audio/wav", headers={"Cache-Control": "no-store"})

    return r
