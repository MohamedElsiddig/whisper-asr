"""P9 B1: /api/notes and /api/consent (docs/API-CONTRACT.md "P9 — Notes & Collaboration").

Bodies are parsed here (not by FastAPI) so every refusal keeps the contract's `{error, detail, code}` shape.
Route order matters: the fixed words (`folders`, `trash`) are registered before `/{note_id}`; `search` is registered before `/{note_id}`; `chats`
is never a note id (ids are ULIDs, so it answers 404 `note_not_found` until its stage lands).
"""
import asyncio
import json
from typing import Literal

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, StrictStr, ValidationError

from .host_api import check_origin
from .notes import NoteError

NO_STORE = {"Cache-Control": "no-store"}


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FolderCreate(_Strict):
    name: StrictStr


class FolderPatch(_Strict):
    name: StrictStr = ""
    position: StrictInt = Field(0, ge=0)


class NoteCreate(_Strict):
    title: StrictStr = ""
    body: StrictStr = ""
    folder_id: StrictStr | None = None
    job_id: StrictStr | None = None


class NotePatch(_Strict):
    title: StrictStr = ""
    body: StrictStr = ""
    folder_id: StrictStr = ""
    pinned: StrictBool = False
    base_updated_at: StrictStr | None = None


class VersionRestore(_Strict):
    base_updated_at: StrictStr | None = None


class SearchBody(_Strict):
    q: StrictStr = ""
    mode: Literal["words", "meaning"] = "words"
    folder: StrictStr | None = None
    limit: StrictInt = Field(20, ge=1, le=50)
    cursor: StrictStr | None = None


class ConsentBody(_Strict):
    acknowledged: Literal[True]
    client: Literal["console", "mac", "linux"] | None = None


def _err(e: NoteError) -> JSONResponse:
    return JSONResponse({"error": str(e), "detail": str(e), "code": e.code, **e.extra}, status_code=e.status,
                        headers=NO_STORE)


def _guard(request: Request) -> None:
    try:
        check_origin(request)
    except Exception as e:                          # HTTPException 403 from the cross-site check
        raise NoteError(403, "cross_origin", "cross-origin request refused") from e


async def _body(request: Request, model: type[BaseModel], *, optional: bool = False) -> dict:
    """The validated JSON object, only the fields the client sent."""
    raw = await request.body()
    if optional and not raw.strip():
        return {}
    try:
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError
        return model.model_validate(data).model_dump(exclude_unset=True)
    except ValidationError as e:
        first = e.errors()[0] if e.errors() else {}
        where = ".".join(str(x) for x in first.get("loc", ())) or "body"
        raise NoteError(422, "invalid", f"{where}: {first.get('msg', 'invalid')}") from e
    except ValueError as e:
        raise NoteError(422, "invalid", "the body must be a JSON object") from e


def _limit(raw: str | None) -> int:
    if raw is None:
        return 50
    if not raw.isdigit() or not 1 <= int(raw) <= 100:
        raise NoteError(422, "invalid", "limit must be a whole number from 1 to 100")
    return int(raw)


def build_router() -> APIRouter:
    r = APIRouter(prefix="/api")

    def notes(request: Request):
        return request.app.state.services.notes

    # ---- folders
    @r.get("/notes/folders")
    async def folders(request: Request):
        return JSONResponse(notes(request).folders(), headers=NO_STORE)

    @r.post("/notes/folders", status_code=201)
    async def folder_create(request: Request):
        try:
            _guard(request)
            body = await _body(request, FolderCreate)
            return JSONResponse(notes(request).create_folder(body["name"]), status_code=201, headers=NO_STORE)
        except NoteError as e:
            return _err(e)

    @r.patch("/notes/folders/{folder_id}")
    async def folder_patch(request: Request, folder_id: str):
        try:
            _guard(request)
            return JSONResponse(notes(request).update_folder(folder_id, await _body(request, FolderPatch)),
                                headers=NO_STORE)
        except NoteError as e:
            return _err(e)

    @r.delete("/notes/folders/{folder_id}")
    async def folder_delete(request: Request, folder_id: str, move_to: str | None = None):
        try:
            _guard(request)
            notes(request).delete_folder(folder_id, move_to)
        except NoteError as e:
            return _err(e)
        return Response(status_code=204, headers=NO_STORE)

    # ---- Trash (before /{note_id})
    @r.post("/notes/trash/empty")
    async def trash_empty(request: Request):
        try:
            _guard(request)
            return JSONResponse({"deleted": notes(request).empty_trash()}, headers=NO_STORE)
        except NoteError as e:
            return _err(e)

    @r.post("/notes/search")
    async def note_search(request: Request):
        try:
            body = await _body(request, SearchBody)
            items, nxt = await asyncio.to_thread(notes(request).search_notes, **body)
        except NoteError as e:
            return _err(e)
        except ValueError:                           # decode_cursor
            return _err(NoteError(422, "invalid", "invalid cursor"))
        return JSONResponse({"items": items, "next_cursor": nxt}, headers=NO_STORE)

    # ---- notes
    @r.get("/notes")
    async def note_list(request: Request):
        qp = request.query_params
        try:
            items, nxt = notes(request).listing(
                folder=qp.get("folder") or None, q=qp.get("q", "")[:200], pinned=qp.get("pinned") == "1",
                trash=qp.get("trash") == "1", limit=_limit(qp.get("limit")), cursor=qp.get("cursor") or None)
        except NoteError as e:
            return _err(e)
        except ValueError:                           # decode_cursor
            return _err(NoteError(422, "invalid", "invalid cursor"))
        return JSONResponse({"items": items, "next_cursor": nxt}, headers=NO_STORE)

    @r.post("/notes", status_code=201)
    async def note_create(request: Request):
        try:
            _guard(request)
            body = await _body(request, NoteCreate, optional=True)
            note = notes(request).create(**body)
            if body.get("job_id"):                  # an old recording: the same one auto-draft attempt a new one gets
                request.app.state.services.notes_ai.auto_draft(body["job_id"])
                note = notes(request).get(note["id"], voice=True)
            return JSONResponse(note, status_code=201, headers=NO_STORE)
        except NoteError as e:
            return _err(e)

    @r.get("/notes/{note_id}")
    async def note_get(request: Request, note_id: str):
        try:
            return JSONResponse(notes(request).get(note_id, voice=True), headers=NO_STORE)
        except NoteError as e:
            return _err(e)

    @r.patch("/notes/{note_id}")
    async def note_patch(request: Request, note_id: str):
        try:
            _guard(request)
            return JSONResponse(notes(request).patch(note_id, await _body(request, NotePatch)), headers=NO_STORE)
        except NoteError as e:
            return _err(e)

    @r.delete("/notes/{note_id}")
    async def note_delete(request: Request, note_id: str, forever: str | None = None):
        try:
            _guard(request)
            notes(request).delete(note_id, forever == "1")
        except NoteError as e:
            return _err(e)
        return Response(status_code=204, headers=NO_STORE)

    @r.delete("/notes/{note_id}/jobs/{job_id}")
    async def note_part_remove(request: Request, note_id: str, job_id: str):
        try:
            _guard(request)
            note = notes(request).remove_part(note_id, job_id)
        except NoteError as e:
            return _err(e)
        return Response(status_code=204, headers=NO_STORE) if note is None else JSONResponse(note, headers=NO_STORE)

    @r.post("/notes/{note_id}/restore")
    async def note_restore(request: Request, note_id: str):
        try:
            _guard(request)
            return JSONResponse(notes(request).restore(note_id), headers=NO_STORE)
        except NoteError as e:
            return _err(e)

    @r.get("/notes/{note_id}/versions")
    async def versions(request: Request, note_id: str):
        try:
            return JSONResponse(notes(request).versions(note_id), headers=NO_STORE)
        except NoteError as e:
            return _err(e)

    @r.get("/notes/{note_id}/versions/{n}")
    async def version_get(request: Request, note_id: str, n: int):
        try:
            return JSONResponse(notes(request).version(note_id, n), headers=NO_STORE)
        except NoteError as e:
            return _err(e)

    @r.post("/notes/{note_id}/versions/{n}/restore")
    async def version_restore(request: Request, note_id: str, n: int, body: VersionRestore | None = None):
        try:
            _guard(request)
            return JSONResponse(notes(request).restore_version(note_id, n, body.base_updated_at if body else None), headers=NO_STORE)
        except NoteError as e:
            return _err(e)

    # ---- consent (stored, never enforced server-side)
    @r.get("/consent")
    async def consent_get(request: Request):
        return JSONResponse(notes(request).consent(), headers=NO_STORE)

    @r.post("/consent")
    async def consent_post(request: Request):
        try:
            _guard(request)
            await _body(request, ConsentBody)
            return JSONResponse(notes(request).acknowledge(), headers=NO_STORE)
        except NoteError as e:
            return _err(e)

    @r.delete("/consent")
    async def consent_delete(request: Request):
        try:
            _guard(request)
            return JSONResponse(notes(request).reset_consent(), headers=NO_STORE)
        except NoteError as e:
            return _err(e)

    return r
