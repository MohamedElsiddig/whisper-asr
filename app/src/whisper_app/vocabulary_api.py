"""P3.8 S1: the owner's vocabulary (/api/vocabulary, docs/API-CONTRACT.md).

The console's Text tab and the prompt builder must never disagree about what is sent, so the meter
(`chars_used` / `budget` / `not_sent_ids`) is computed here by the same builder the jobs use.
"""
from fastapi import APIRouter, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from .exports import content_disposition
from .services import Services
from .vocabulary import MAX_NOTE, MAX_TERM, VocabularyError


class TermCreate(BaseModel):
    term: str = Field(..., max_length=MAX_TERM)
    kind: str | None = None
    lang: str | None = None
    note: str | None = Field(None, max_length=MAX_NOTE)
    enabled: bool = True


class TermPatch(BaseModel):
    """Partial update. `deleted: true` soft-deletes the row (the card's Undo is `deleted: false`, which
    returns the same Term); `DELETE /api/vocabulary/{id}` is the permanent delete."""
    term: str | None = Field(None, max_length=MAX_TERM)
    kind: str | None = None
    lang: str | None = None
    note: str | None = Field(None, max_length=MAX_NOTE)
    enabled: bool | None = None
    weight: int | None = None
    deleted: bool | None = None


class ImportRequest(BaseModel):
    text: str


def _svc(request: Request) -> Services:
    return request.app.state.services


def _err(status: int, message: str) -> JSONResponse:
    return JSONResponse({"error": message, "detail": message}, status_code=status)


def build_router() -> APIRouter:
    r = APIRouter(prefix="/api/vocabulary")

    @r.get("")
    async def list_terms(request: Request):
        """The saved terms (prompt order), the meter and the terms the prompt would drop."""
        return _svc(request).vocabulary.summary()

    @r.post("", status_code=201)
    async def add_term(request: Request, body: TermCreate):
        try:
            return JSONResponse(_svc(request).vocabulary.store.create(**body.model_dump()), status_code=201)
        except VocabularyError as e:
            return _err(e.status, str(e))

    @r.patch("/{vid}")
    async def patch_term(request: Request, vid: str, body: TermPatch):
        """Any field; `deleted: true` soft-deletes (204, like DELETE but undoable), `deleted: false` restores
        and returns the same Term. 404 only for an id that does not exist at all."""
        fields = body.model_dump(exclude_unset=True)
        store = _svc(request).vocabulary.store
        deleted = fields.pop("deleted", None)
        try:
            if deleted is True:
                if not store.soft_delete(vid):
                    return _err(404, "term not found")
                return Response(status_code=204)
            if deleted is False:
                row = store.restore(vid)
                if row is None:
                    return _err(404, "term not found")
                if fields:
                    row = store.update(vid, fields) or row
                return row
            row = store.update(vid, fields)
        except VocabularyError as e:
            return _err(e.status, str(e))
        if row is None:
            return _err(404, "term not found")
        return row

    @r.delete("/{vid}", status_code=204)
    async def delete_term(request: Request, vid: str):
        """Permanent: the row is gone (also for a soft-deleted one). The card uses PATCH {deleted: true}."""
        if not _svc(request).vocabulary.store.delete(vid):
            return _err(404, "term not found")
        return Response(status_code=204)

    @r.post("/import")
    async def import_terms(request: Request, body: ImportRequest):
        """One term per line (`term` or `term,kind,lang`); duplicates are skipped, never written twice."""
        try:
            return _svc(request).vocabulary.store.import_text(body.text)
        except VocabularyError as e:
            return _err(e.status, str(e))

    @r.get("/export")
    async def export_terms(request: Request, fmt: str = Query("txt", alias="format")):
        if fmt not in ("txt", "json"):
            return _err(422, "format must be txt or json")
        body, media, name = _svc(request).vocabulary.store.export(fmt)
        return Response(body, media_type=media, headers={"Content-Disposition": content_disposition(name)})

    return r
