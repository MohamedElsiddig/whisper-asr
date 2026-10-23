"""P3.8 S3: full-text search over transcripts (/api/search, docs/API-CONTRACT.md).

Word search only. `mode` exists so S7 (semantic/meaning search) can be added without changing the route;
anything but "words" is a 422 today rather than a silently different result set.
"""
from typing import Literal

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from .search import MAX_LIMIT, MAX_PER_RECORDING, MAX_QUERY_CHARS, SNIPPETS_PER_JOB, SearchError
from .services import Services


class SearchRequest(BaseModel):
    q: str = Field("", max_length=MAX_QUERY_CHARS)
    mode: str = "words"
    language: Literal["ar", "en"] | None = None
    since: str | None = None
    include_filtered: bool = False
    limit: int = Field(20, ge=1, le=MAX_LIMIT)
    cursor: str | None = None
    # "Show N more in this recording": one recording, more of its snippets (matched stays the full count)
    job_id: str | None = Field(None, max_length=64)
    per_recording: int = Field(SNIPPETS_PER_JOB, ge=1, le=MAX_PER_RECORDING)


def _svc(request: Request) -> Services:
    return request.app.state.services


def _err(status: int, message: str) -> JSONResponse:
    return JSONResponse({"error": message, "detail": message}, status_code=status)


def build_router() -> APIRouter:
    r = APIRouter(prefix="/api/search")

    @r.post("")
    async def search(request: Request, body: SearchRequest):
        """Matching lines grouped by recording: best 3 snippets per recording, recordings ordered by their
        best match (bm25). `job_id` + a larger `per_recording` is the console's "Show N more in this
        recording" call. `next_cursor` pages recordings."""
        if body.mode != "words":
            return _err(422, "mode must be words (semantic search is not available yet)")
        try:
            return _svc(request).search.query(q=body.q, language=body.language, since=body.since,
                                              include_filtered=body.include_filtered, limit=body.limit,
                                              cursor=body.cursor, job_id=body.job_id,
                                              per_recording=body.per_recording)
        except SearchError as e:
            return _err(e.status, str(e))

    @r.get("/status")
    async def status(request: Request):
        """Index coverage for the Search page's footer and the S7 slot (`meaning.enabled` is always false)."""
        return _svc(request).search.status()

    @r.post("/reindex", status_code=202)
    async def reindex(request: Request):
        """Rebuild the whole word index in the background. `started` is false when a run is already in flight
        (still 202: the index is being rebuilt either way)."""
        return JSONResponse({"started": _svc(request).start_search_reindex()}, status_code=202)

    return r
