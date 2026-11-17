"""P5 S3: /api/calendars and /api/calendar/events|now (docs/P5-MEETINGS-PLAN.md §7.5)."""
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from . import calendars
from .host_api import check_origin
from .imports import LinkError


class IcsCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["ics"]
    label: str | None = Field(None, max_length=80)
    url: str
    network: Literal["internet", "home"] = "internet"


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

    @r.post("/calendars", status_code=201)
    async def add_account(request: Request, body: IcsCreate):
        check_origin(request)
        try:
            return await cal(request).add_ics(body.url, body.label, body.network)
        except LinkError as e:
            return JSONResponse(e.payload(), status_code=e.status)

    @r.delete("/calendars/{account_id}", status_code=204)
    async def delete_account(request: Request, account_id: str):
        check_origin(request)
        if not cal(request).delete(account_id):
            raise HTTPException(404, "calendar not found")

    @r.post("/calendars/{account_id}/sync", status_code=202)
    async def sync_account(request: Request, account_id: str):
        check_origin(request)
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
