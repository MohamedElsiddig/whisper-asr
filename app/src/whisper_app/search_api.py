"""P3.8 S3/S7: search across transcripts (/api/search, docs/API-CONTRACT.md).

`mode="words"` is the FTS5 word search of S3 (byte-identical to what shipped). `mode="meaning"` (S7) is the
hybrid: the same word hits merged with paragraph-window hits from the local embedding index, one ranked list,
each hit saying how it was found. The index's own routes (`/index`, `/stop`, `/delete`, `/rebuild`) live here
too because they belong to the Search page's strip and drawer (design change 41c).

Both searches run in a worker thread: the meaning half loads the ONNX model (about a second) and scans every
stored vector, and neither may stall the event loop (SSE, health, Live audio all share it).
"""
import asyncio
from typing import Literal

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from .search import MAX_LIMIT, MAX_PER_RECORDING, MAX_QUERY_CHARS, SNIPPETS_PER_JOB, SearchError
from .services import Services


class SearchRequest(BaseModel):
    q: str = Field("", max_length=MAX_QUERY_CHARS)
    mode: str = "words"
    # The console's spelling of the same switch (`by=meaning` in the URL, `web/src/lib/search.ts`): either
    # one asks for the hybrid, and `mode` stays the canonical name in this contract.
    by_meaning: bool = False
    language: Literal["ar", "en"] | None = None
    since: str | None = None
    include_filtered: bool = False
    limit: int = Field(20, ge=1, le=MAX_LIMIT)
    cursor: str | None = None
    # "Show N more in this recording": one recording, more of its snippets (matched stays the full count)
    job_id: str | None = Field(None, max_length=64)
    per_recording: int = Field(SNIPPETS_PER_JOB, ge=1, le=MAX_PER_RECORDING)
    # P4: only this speaker's lines: a person id, `you` or `unnamed` (word search only, 422 with mode=meaning)
    speaker: str | None = Field(None, max_length=64)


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
        recording" call. `next_cursor` pages recordings.

        `mode: "meaning"` adds the meaning hits and ranks everything best-finest (`by_meaning`, `semantic`);
        while the index is off, building or broken the response is the word hits plus the reason.
        """
        try:
            mode = "meaning" if (body.by_meaning or body.mode == "meaning") else body.mode
            # Off the event loop: the meaning half loads/uses the ONNX model and scans every vector, and word
            # search can walk the whole FTS index. `SearchIndex.query` is pure DB work, so a thread is enough.
            return await asyncio.to_thread(
                _svc(request).search.query, q=body.q, mode=mode, language=body.language, since=body.since,
                include_filtered=body.include_filtered, limit=body.limit, cursor=body.cursor,
                job_id=body.job_id, per_recording=body.per_recording, speaker=body.speaker)
        except SearchError as e:
            return _err(e.status, str(e))

    @r.get("/status")
    async def status(request: Request):
        """Index coverage for the Search page's footer, the strip and the S7 drawer."""
        return _svc(request).search.status()

    @r.post("/reindex", status_code=202)
    async def reindex(request: Request):
        """Rebuild the whole word index in the background. `started` is false when a run is already in flight
        (still 202: the index is being rebuilt either way)."""
        return JSONResponse({"started": _svc(request).start_search_reindex()}, status_code=202)

    # ---- P3.8 S7: the meaning index (design change 41c/41d) ----
    @r.post("/index", status_code=202)
    async def build_index(request: Request):
        """Start the meaning index (incremental). 409 while `search_semantic` is off; idempotent — `started`
        is false when a build is already running, and the state says so either way."""
        svc = _svc(request)
        if not svc.embeddings.enabled:
            return _err(409, "search_semantic is off")
        started = svc.embeddings.start()
        return JSONResponse({"started": started, "state": svc.embeddings.state()}, status_code=202)

    @r.post("/rebuild", status_code=202)
    async def rebuild_index(request: Request):
        """Rebuild every job's paragraphs (a model change, or after the index was deleted). Stops a running
        build first, so `Rebuild` from the drawer always ends in a fresh index."""
        svc = _svc(request)
        if not svc.embeddings.enabled:
            return _err(409, "search_semantic is off")
        svc.embeddings.stop_build()
        started = svc.embeddings.start(full=True)
        return JSONResponse({"started": started, "state": svc.embeddings.state()}, status_code=202)

    @r.post("/stop")
    async def stop_index(request: Request):
        """Stop a running build after the batch in flight; the rows already written stay."""
        svc = _svc(request)
        stopped = svc.embeddings.stop_build()
        return {"stopped": stopped, "state": svc.embeddings.state()}

    @r.post("/delete")
    async def delete_index(request: Request):
        """Delete every vector (the drawer's `Delete index`). Allowed while the mode is off, so the owner can
        always get the disk space back."""
        svc = _svc(request)
        svc.embeddings.stop_build()
        await svc.embeddings.drain()          # never leave a batch in flight writing rows back in
        removed = svc.embeddings.delete_all()
        return {"chunks": removed, "state": svc.embeddings.state()}

    return r


def build_console_router() -> APIRouter:
    """The Search page's own index routes (design change 41c): `/api/index/status|build|stop` and
    `DELETE /api/index`. They are thin aliases of the `/api/search/*` routes above — one service, one set of
    rules — and they answer in the shape `web/src/lib/localIndex.ts` reads (`state`, `recordings`,
    `paragraphs`, `bytes`, `progress`, `model_bytes`)."""
    r = APIRouter(prefix="/api/index")

    @r.get("/status")
    async def index_status(request: Request):
        emb = _svc(request).embeddings
        st = emb.status()
        st["state"] = emb.state(st)
        return st

    @r.post("/build", status_code=202)
    async def build_index(request: Request):
        svc = _svc(request)
        if not svc.embeddings.enabled:
            return _err(409, "search_semantic is off")
        started = svc.embeddings.start()
        st = svc.embeddings.status()
        st["state"] = svc.embeddings.state(st)
        st["started"] = started
        return JSONResponse(st, status_code=202)

    @r.post("/stop")
    async def stop_index(request: Request):
        svc = _svc(request)
        stopped = svc.embeddings.stop_build()
        st = svc.embeddings.status()
        st["state"] = svc.embeddings.state(st)
        st["stopped"] = stopped
        return st

    @r.delete("", status_code=204)
    async def delete_index(request: Request):
        svc = _svc(request)
        svc.embeddings.stop_build()
        await svc.embeddings.drain()
        svc.embeddings.delete_all()
        return Response(status_code=204)

    return r
