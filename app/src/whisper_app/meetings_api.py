"""P5: meetings, attendees and action-item routes (docs/API-CONTRACT.md "P5 — Meetings, calendars, action items").

Writes pass the same cross-site check as every other console write (`check_origin`); a refusal is `{error, detail, code}`.
"""
import asyncio
import os
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictFloat, StrictInt, StrictStr

from . import transcript_import as ti
from .host_api import check_origin
from .jobs import decode_cursor
from .meetings import STATUSES, MeetingError
from .uploads import UploadError, receive_upload


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class EventRef(_Strict):
    account_id: StrictStr
    uid: StrictStr
    starts_at: StrictStr


class MeetingPut(_Strict):
    title: StrictStr | None = None
    platform: StrictStr | None = None
    event: EventRef | None = None


class AttendeeCreate(_Strict):
    name: StrictStr
    email: StrictStr | None = None


class AttendeePatch(_Strict):
    name: StrictStr | None = None
    email: StrictStr | None = None
    is_self: StrictBool | None = None


class ItemCreate(_Strict):
    text: StrictStr
    assignee_id: StrictStr | None = None
    due: StrictStr | None = None
    t_sec: StrictInt | StrictFloat | None = None


class ItemPatch(_Strict):
    text: StrictStr | None = None
    assignee_id: StrictStr | None = None
    status: StrictStr | None = None
    due: StrictStr | None = None
    t_sec: StrictInt | StrictFloat | None = None
    position: StrictInt | None = Field(None, ge=0)


class Extract(_Strict):
    # "from" is a keyword: the body field is read through its alias
    source: Literal["document", "notes"] = Field(alias="from")


class NameRow(_Strict):
    speaker_key: StrictStr = Field(max_length=64)
    attendee_id: StrictStr | None = None
    name: StrictStr | None = Field(None, max_length=ti.SPEAKER_NAME_MAX * 2)


class NamesApply(_Strict):
    mapping: list[NameRow] = Field(max_length=64)


def _err(e: MeetingError) -> JSONResponse:
    return JSONResponse({"error": str(e), "detail": str(e), "code": e.code}, status_code=e.status)


def build_router() -> APIRouter:
    r = APIRouter(prefix="/api")

    def meetings(request: Request):
        return request.app.state.services.meetings

    # every write checks the origin first; a MeetingError becomes the contract's shape in `run`
    def run(fn, *args, status: int = 200, **kw):
        try:
            out = fn(*args, **kw)
        except MeetingError as e:
            return _err(e)
        if out is None:
            return Response(status_code=204)
        return JSONResponse(out, status_code=status)

    @r.get("/jobs/{job_id}/meeting")
    async def meeting_get(request: Request, job_id: str):
        if request.app.state.services.store.row(job_id) is None:
            return _err(MeetingError(404, "job not found", "job_not_found"))
        return run(meetings(request).get, job_id)

    @r.put("/jobs/{job_id}/meeting", dependencies=[Depends(check_origin)])
    async def meeting_put(request: Request, job_id: str, body: MeetingPut):
        return run(meetings(request).update, job_id, body.model_dump(exclude_unset=True))

    @r.delete("/jobs/{job_id}/meeting", dependencies=[Depends(check_origin)])
    async def meeting_delete(request: Request, job_id: str):
        return run(meetings(request).unlink, job_id)

    @r.post("/jobs/{job_id}/meeting/attendees", status_code=201, dependencies=[Depends(check_origin)])
    async def attendee_add(request: Request, job_id: str, body: AttendeeCreate):
        return run(meetings(request).add_attendee, job_id, body.name, body.email, status=201)

    @r.patch("/jobs/{job_id}/meeting/attendees/{aid}", dependencies=[Depends(check_origin)])
    async def attendee_patch(request: Request, job_id: str, aid: str, body: AttendeePatch):
        return run(meetings(request).update_attendee, job_id, aid, body.model_dump(exclude_unset=True))

    @r.delete("/jobs/{job_id}/meeting/attendees/{aid}", dependencies=[Depends(check_origin)])
    async def attendee_delete(request: Request, job_id: str, aid: str):
        return run(meetings(request).delete_attendee, job_id, aid)

    @r.post("/jobs/{job_id}/meeting/transcript-file", dependencies=[Depends(check_origin)])
    async def transcript_file(request: Request, job_id: str):
        """multipart `file` (.vtt / .docx / .txt, <= 10 MB): stores the entries, answers the names proposal."""
        svc = request.app.state.services
        if svc.store.row(job_id) is None:
            return _err(MeetingError(404, "job not found", "job_not_found"))
        try:
            up = await receive_upload(request, svc.tmp, ti.MAX_FILE_BYTES)
        except UploadError as e:
            return _err(MeetingError(e.status, str(e), "upload_refused"))
        try:
            if up.path is None:
                raise MeetingError(422, "send the transcript as a multipart `file`", "invalid")
            data = await asyncio.to_thread(Path(up.path).read_bytes)
            entries = await asyncio.to_thread(ti.parse_file, up.filename, data)
            await asyncio.to_thread(ti.store_entries, svc, job_id, entries)
            return await asyncio.to_thread(ti.names, svc, job_id)
        except MeetingError as e:
            return _err(e)
        finally:
            if up.path and os.path.exists(up.path):
                os.unlink(up.path)

    @r.get("/jobs/{job_id}/meeting/names")
    async def names_get(request: Request, job_id: str):
        try:
            return await asyncio.to_thread(ti.names, request.app.state.services, job_id)
        except MeetingError as e:
            return _err(e)

    @r.post("/jobs/{job_id}/meeting/names/apply", dependencies=[Depends(check_origin)])
    async def names_apply(request: Request, job_id: str, body: NamesApply):
        try:
            return await ti.apply_names(request.app.state.services, job_id, body.model_dump()["mapping"])
        except MeetingError as e:
            return _err(e)

    @r.get("/jobs/{job_id}/action-items")
    async def items_get(request: Request, job_id: str):
        try:
            return {"items": meetings(request).items(job_id)}
        except MeetingError as e:
            return _err(e)

    @r.post("/jobs/{job_id}/action-items", status_code=201, dependencies=[Depends(check_origin)])
    async def item_add(request: Request, job_id: str, body: ItemCreate):
        return run(meetings(request).add_item, job_id, **body.model_dump(), status=201)

    @r.post("/jobs/{job_id}/action-items/extract", dependencies=[Depends(check_origin)])
    async def items_extract(request: Request, job_id: str, body: Extract):
        try:
            return await meetings(request).extract(job_id, body.source)
        except MeetingError as e:
            return _err(e)

    @r.get("/action-items")
    async def items_all(request: Request, status: str | None = None, assignee: str | None = Query(None, max_length=120),
                        limit: int = Query(50, ge=1, le=100), cursor: str | None = None):
        if status and status not in STATUSES:
            return _err(MeetingError(422, "status must be open or done", "invalid"))
        if cursor:
            try:
                decode_cursor(cursor)
            except ValueError:
                return _err(MeetingError(422, "invalid cursor", "invalid"))
        return meetings(request).list_all(status, assignee, limit, cursor)

    @r.patch("/action-items/{item_id}", dependencies=[Depends(check_origin)])
    async def item_patch(request: Request, item_id: str, body: ItemPatch):
        return run(meetings(request).update_item, item_id, body.model_dump(exclude_unset=True))

    @r.delete("/action-items/{item_id}", dependencies=[Depends(check_origin)])
    async def item_delete(request: Request, item_id: str):
        return run(meetings(request).delete_item, item_id)

    return r
