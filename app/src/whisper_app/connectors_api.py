"""P9.2: /api/connectors and POST /api/notes/{id}/send (docs/API-CONTRACT.md "P9.2 — Connectors and templates").

Behind the access password like every /api route (no `wak_` key opens /api), every write refuses a cross-site browser
request. The send is reachable only from here: nothing in the assistant, MCP or /v1 imports `connectors`.
"""
from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse
from typing import Literal

from pydantic import Field, StrictBool, StrictInt, StrictStr

from .client_ip import request_client_ip
from .connectors import CLIENT_ID_RE, KINDS, Connectors
from .notes import NoteError
from .notes_api import NO_STORE, _body, _err, _guard, _Strict
from .providers import CheckLimiter


class ConnectorCreate(_Strict):
    kind: StrictStr
    label: StrictStr = ""
    secret: StrictStr
    config: dict = {}


class ConnectorPatch(_Strict):
    label: StrictStr = ""
    secret: StrictStr = ""
    config: dict = {}
    enabled: StrictBool = True


class Issue(_Strict):
    title: StrictStr
    body: StrictStr


class SendBody(_Strict):
    connector_id: StrictStr
    target: StrictStr = ""
    client_send_id: StrictStr
    message: StrictStr | None = None
    issues: list[Issue] | None = None
    what: Literal["summary", "todos", "next_steps"] | None = None   # a label for the log, never text
    items: StrictInt | None = Field(None, ge=1, le=100)              # message sends only: what the log counts


def build_router() -> APIRouter:
    r = APIRouter(prefix="/api")
    limiter = CheckLimiter()                          # 10 tests a minute per client, as /providers/check

    def conns(request: Request) -> Connectors:
        return request.app.state.services.connectors

    @r.get("/connectors")
    async def connectors_list(request: Request):
        return JSONResponse(conns(request).listing(), headers=NO_STORE)

    @r.post("/connectors", status_code=201)
    async def connector_create(request: Request):
        try:
            _guard(request)
            b = await _body(request, ConnectorCreate)
            if b["kind"] not in KINDS:
                raise NoteError(422, "invalid", f"kind must be one of {', '.join(KINDS)}")
            return JSONResponse(conns(request).create(b["kind"], b.get("label"), b["secret"], b.get("config", {})),
                                status_code=201, headers=NO_STORE)
        except NoteError as e:
            return _err(e)

    @r.patch("/connectors/{cid}")
    async def connector_patch(request: Request, cid: str):
        try:
            _guard(request)
            return JSONResponse(conns(request).update(cid, await _body(request, ConnectorPatch)), headers=NO_STORE)
        except NoteError as e:
            return _err(e)

    @r.delete("/connectors/{cid}")
    async def connector_delete(request: Request, cid: str):
        try:
            _guard(request)
            conns(request).delete(cid)
        except NoteError as e:
            return _err(e)
        return Response(status_code=204, headers=NO_STORE)

    @r.post("/connectors/{cid}/test")
    async def connector_test(request: Request, cid: str):
        try:
            _guard(request)
            conns(request).row(cid)                    # 404 before it is counted
            if not limiter.allow(request_client_ip(request)):
                raise NoteError(429, "rate_limited", "too many tests: wait a minute")
            return JSONResponse(await conns(request).test(cid), headers=NO_STORE)
        except NoteError as e:
            return _err(e)

    @r.get("/connectors/{cid}/targets")
    async def connector_targets(request: Request, cid: str):
        try:
            return JSONResponse(await conns(request).targets(cid), headers=NO_STORE)
        except NoteError as e:
            return _err(e)

    @r.post("/notes/{note_id}/send")
    async def note_send(request: Request, note_id: str):
        try:
            _guard(request)
            b = await _body(request, SendBody)
            if not CLIENT_ID_RE.fullmatch(b["client_send_id"]):
                raise NoteError(422, "invalid", "client_send_id must be 8 to 64 letters, digits, _ or -")
            return JSONResponse(await conns(request).send(note_id, b), headers=NO_STORE)
        except NoteError as e:
            return _err(e)

    return r
