"""P5 S3: /api/calendars and /api/calendar/events|now (docs/plans/P5-MEETINGS-PLAN.md §7.5); P12 S3: device-held accounts,
`oauth/config|start|finish` and `PUT /calendars/{id}/events` (docs/API-CONTRACT.md "P12")."""
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from . import calendars
from .host_api import check_origin
from .imports import LinkError


class AccountCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["ics", "microsoft", "google"]
    label: str | None = Field(None, max_length=80)
    url: str | None = None
    network: Literal["internet", "home"] = "internet"
    held: Literal["server", "device"] = "server"
    account_hint: str | None = Field(None, max_length=254)
    device: str | None = Field(None, max_length=64)


class Person(BaseModel):
    name: str
    email: str | None = None


class Attendee(Person):
    response: Literal["accepted", "tentative", "declined", "none"]
    is_organizer: bool
    is_self: bool | None = None


class DeviceEvent(BaseModel):
    uid: str = Field(min_length=1, max_length=500)
    starts_at: str
    ends_at: str
    title: str
    all_day: bool
    status: Literal["confirmed", "tentative", "cancelled", "declined"]
    organizer: Person | None = None
    attendees: list[Attendee]
    conference_url: str | None = None
    platform: Literal["meet", "teams", "zoom", "webex", "facetime", "other"] | None = None
    online_meeting_id: str | None = None


class OAuthStart(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: Literal["microsoft", "google"]
    redirect_uri: str


class OAuthFinish(BaseModel):
    model_config = ConfigDict(extra="forbid")
    flow_id: str
    url: str


def _err(e: LinkError) -> JSONResponse:
    return JSONResponse(e.payload(), status_code=e.status)


def _when(value: str, name: str) -> datetime:
    try:
        return calendars.to_utc(value)
    except ValueError:
        raise HTTPException(422, f"{name} must be an ISO 8601 time") from None


def build_router() -> APIRouter:
    r = APIRouter(prefix="/api")

    def cal(request: Request) -> calendars.Calendars:
        return request.app.state.services.calendars

    @r.get("/calendars")
    async def list_accounts(request: Request):
        return {"accounts": cal(request).accounts()}

    @r.get("/calendars/oauth/config")
    async def oauth_config(request: Request):
        return JSONResponse(cal(request).oauth.config(), headers={"Cache-Control": "no-store"})

    @r.post("/calendars/oauth/start", status_code=201)
    async def oauth_start(request: Request, body: OAuthStart):
        check_origin(request)
        try:
            return cal(request).oauth.start(body.provider, body.redirect_uri)
        except LinkError as e:
            return _err(e)

    @r.post("/calendars/oauth/finish", status_code=201)
    async def oauth_finish(request: Request, body: OAuthFinish):
        check_origin(request)
        try:
            account, created = await cal(request).oauth.finish(body.flow_id, body.url)
        except LinkError as e:
            return _err(e)
        return JSONResponse(account, status_code=201 if created else 200)

    @r.post("/calendars", status_code=201)
    async def add_account(request: Request, body: AccountCreate):
        check_origin(request)
        try:
            if body.kind == "ics":
                if body.url is None or body.held != "server":
                    raise LinkError(422, "invalid", "An ICS calendar needs a link and is held on the server.")
                return await cal(request).add_ics(body.url, body.label, body.network)
            hint, device = (body.account_hint or "").strip(), (body.device or "").strip()
            if body.held != "device" or not hint or not device:
                raise LinkError(422, "invalid", "Use held \"device\" with an account_hint and a device name "
                                                "(or oauth/start for a server-held account).")
            account, created = cal(request).add_device(body.kind, body.label, hint, device)
            return JSONResponse(account, status_code=201 if created else 200)
        except LinkError as e:
            return _err(e)

    @r.put("/calendars/{account_id}/events", status_code=204)
    async def put_events(request: Request, account_id: str):
        check_origin(request)
        held = cal(request).held(account_id)
        if held is None:
            return _err(LinkError(404, "account_not_found", "That calendar doesn't exist."))
        if held != "device":
            return _err(LinkError(409, "not_device", "Only a calendar held on a device takes pushed events."))
        too_large = _err(LinkError(413, "too_large", "That push is larger than 5 MB."))
        raw = bytearray()
        async for chunk in request.stream():                # the cap holds while reading, not after
            raw += chunk
            if len(raw) > calendars.MAX_BYTES:
                return too_large
        try:
            events = json.loads(raw)["events"]
            if not isinstance(events, list):
                raise TypeError
            if len(events) > calendars.MAX_EVENTS:
                raise LinkError(422, "too_many", f"At most {calendars.MAX_EVENTS} events.")
            if any(isinstance(e, dict) and len(e.get("attendees") or []) > calendars.MAX_ATTENDEES for e in events):
                raise LinkError(422, "too_many", f"At most {calendars.MAX_ATTENDEES} attendees per event.")
            cal(request).put_events(account_id, [DeviceEvent.model_validate(e).model_dump() for e in events])
        except LinkError as e:
            return _err(e)
        except sqlite3.IntegrityError:                                      # deleted since held() above
            return _err(LinkError(404, "account_not_found", "That calendar doesn't exist."))
        except (ValueError, KeyError, TypeError, RecursionError, ValidationError):          # nothing of the body is echoed
            return _err(LinkError(422, "invalid", "The events aren't the DeviceEvent shape."))

    @r.delete("/calendars/{account_id}", status_code=204)
    async def delete_account(request: Request, account_id: str):
        check_origin(request)
        if not cal(request).delete(account_id):
            raise HTTPException(404, "calendar not found")

    @r.post("/calendars/{account_id}/sync", status_code=202)
    async def sync_account(request: Request, account_id: str):
        check_origin(request)
        if cal(request).held(account_id) == "device":
            return _err(LinkError(409, "held_on_device", "The desktop app syncs this calendar; use its Sync now."))
        if cal(request).start_sync(account_id) is None:
            raise HTTPException(404, "calendar not found")
        return {"status": "syncing"}

    @r.get("/calendar/events")
    async def events(request: Request, start: str | None = Query(None, alias="from"), to: str | None = None):
        now = datetime.now(timezone.utc)
        lo = _when(start, "from") if start else now - calendars.WINDOW_BACK
        hi = _when(to, "to") if to else now + calendars.WINDOW_FWD
        found = calendars.events_between(request.app.state.services.db, lo, hi)
        return {"items": [calendars.public_event(e) for e in found]}

    @r.get("/calendar/now")
    async def now(request: Request, margin_min: int = Query(5, ge=0, le=60)):
        found = calendars.now_events(request.app.state.services.db, margin_min)
        return {"items": [calendars.public_event(e) for e in found]}

    return r
