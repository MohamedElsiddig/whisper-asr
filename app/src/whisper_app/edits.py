"""P3.8 S6: edit one transcript line (design change 39, docs/API-CONTRACT.md).

Only a **finished** job's **original** transcript is editable. Timestamps, speaker and marks never change;
the stored text does, so exports, Copy, documents and the word index read the saved line at once. A/B compare
runs (`parent_id`) are evidence, not a transcript the owner owns, so they are refused (404, like the console's
missing pencils). Live sessions are browser-side drafts with no job id, so there is nothing here to edit.

Every save is one row in `segment_edits`, which gives the console its one-step Undo (`previous` in the
response) and the history endpoint, and lets a clean-up know that its copy is out of date (cleanup.note_edit).
Undoing the last edit on a line also withdraws the vocabulary suggestion that edit produced (design 40b rule
4): the correction was a mistake, so it must not teach anything.

A candidate never blocks the save: learning runs after the line is stored and a failure is logged, not raised.
"""
import asyncio
import logging

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from .db import JOB_COUNTS_SQL
from .ids import now_iso

log = logging.getLogger(__name__)
MAX_LINE_CHARS = 2000        # one transcript line; the UI's field caps out far below this
MAX_EDITS_KEPT = 500         # edit history rows per job (the oldest are pruned; the console needs the last one)


class EditError(Exception):
    """A user-facing failure with an HTTP status (404 unknown job/line, 409 not finished, 422 bad text)."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def clean_line(text) -> str:
    """Validate a saved line: a string, one line (newlines and runs of spaces collapse), 1..2000 characters."""
    if not isinstance(text, str):
        raise EditError(422, "text must be a string")
    line = " ".join(text.split())
    if not line:
        raise EditError(422, "a line can't be empty")
    if len(line) > MAX_LINE_CHARS:
        raise EditError(422, f"a line is at most {MAX_LINE_CHARS} characters")
    return line


class EditService:
    def __init__(self, db, store, search, vocabulary, cleanup, publish, broker):
        """`search` = SearchIndex, `vocabulary` = Vocabulary (learning), `cleanup` = CleanupService (stale
        marks), `publish(job_id)` = runner.publish (SSE `job`), `broker` = the SSE Broker (`segments`)."""
        self.db, self.store, self.search = db, store, search
        self.vocabulary, self.cleanup = vocabulary, cleanup
        self.publish, self.broker = publish, broker

    def _segment(self, job_id: str, idx: int):
        """The stored line as read for this request (its start for a candidate, its text for Undo/the guard)."""
        return self.db.one('SELECT start, text FROM segments WHERE job_id=? AND idx=?', (job_id, idx))

    async def edit(self, job_id: str, idx: int, text) -> dict:
        """Save one line. Returns `{idx, text, previous, edited_at, candidates}` (SSE: `job` + `segments`)."""
        row = self.store.row(job_id)
        if row is None or row["parent_id"]:
            raise EditError(404, "job not found")
        if row["status"] != "done":
            raise EditError(409, "the transcript is not finished yet")
        new = clean_line(text)
        seg = self._segment(job_id, idx)
        if seg is None:
            raise EditError(404, "line not found")
        previous = seg["text"]
        if previous == new:                       # nothing changed: no edit row, no candidate, no stale mark
            return {"idx": idx, "text": new, "previous": previous, "edited_at": None, "candidates": []}
        last = self.db.one("SELECT before, after, undo FROM segment_edits WHERE job_id=? AND idx=?"
                           " ORDER BY id DESC LIMIT 1", (job_id, idx))
        # A one-step Undo is the previous text coming back — but not when the last save was itself an undo
        # (A->B, B->A, A->B: the third save is a redo, and it teaches again).
        undo = last is not None and not last["undo"] and last["after"] == previous and last["before"] == new
        at = now_iso()
        # The write is guarded on the text we read: two clients saving the same line cannot both succeed and
        # leave the second Undo pointing at text the owner never saw (review finding 4).
        saved = self.db.transaction_if(
            'UPDATE segments SET text=? WHERE job_id=? AND idx=? AND text=?', (new, job_id, idx, previous),
            [
                ("INSERT INTO segment_edits(job_id, idx, before, after, at, undo) VALUES(?,?,?,?,?,?)",
                 (job_id, idx, previous, new, at, int(undo))),
                (JOB_COUNTS_SQL + " WHERE id=?", (job_id,)),
                ("DELETE FROM segment_edits WHERE job_id=? AND id NOT IN (SELECT id FROM segment_edits"
                 " WHERE job_id=? ORDER BY id DESC LIMIT ?)", (job_id, job_id, MAX_EDITS_KEPT)),
            ])
        if not saved:
            raise EditError(409, "the line changed while you were editing it; reload the transcript")
        # The clean-up is out of date from here on. Note it before the (awaited) index write, so the window
        # where the stored copy still looks current is as small as possible (review finding 8).
        self.cleanup.note_edit(job_id, idx, previous, new)
        candidates = []
        try:
            if undo:
                # only the pair the undone edit (before -> after) produced is withdrawn — not every pending
                # suggestion of the line (review finding 1)
                self.vocabulary.withdraw(last["before"], last["after"])
            else:
                candidates = self.vocabulary.learn(job_id, idx, previous, new, start=seg["start"])
        except Exception:                     # the line is saved; a learning bug must never 500 the save
            log.exception("learning from an edit of %s line %d failed", job_id, idx)
        # The stored lines that segments_fts holds changed; a large transcript is rewritten off the event loop.
        # A failed re-index is logged, never fatal: the line is saved and the boot backfill can catch up.
        try:
            await asyncio.to_thread(self.search.index_job, job_id)
        except Exception:
            log.exception("search: re-indexing %s after a line edit failed", job_id)
        self.publish(job_id)
        self.broker.publish("segments", {"job_id": job_id, "segments": self.store.segments(job_id)})
        return {"idx": idx, "text": new, "previous": previous, "edited_at": at, "candidates": candidates}

    def history(self, job_id: str) -> list[dict]:
        """`[{idx, from, to, at}]` — every saved edit of this job, oldest first (for the console's state line)."""
        if self.store.row(job_id) is None:
            raise EditError(404, "job not found")
        rows = self.db.all("SELECT idx, before, after, at FROM segment_edits WHERE job_id=? ORDER BY id", (job_id,))
        return [{"idx": r["idx"], "from": r["before"], "to": r["after"], "at": r["at"]} for r in rows]


# ---------------------------------------------------------------- API (/api/jobs/{id}/segments, /edits)
class SegmentPatch(BaseModel):
    text: str


def _svc(request: Request):
    return request.app.state.services


def _err(status: int, message: str) -> JSONResponse:
    return JSONResponse({"error": message, "detail": message}, status_code=status)


def build_router() -> APIRouter:
    r = APIRouter(prefix="/api/jobs")

    @r.patch("/{job_id}/segments/{idx}")
    async def edit_segment(request: Request, job_id: str, idx: int, body: SegmentPatch):
        """Save one line of the original transcript (404 unknown job/line or an A/B run, 409 not finished,
        422 empty/too long). Returns the new text, the previous text (one-step Undo) and any suggestions."""
        try:
            return await _svc(request).edits.edit(job_id, idx, body.text)
        except EditError as e:
            return _err(e.status, str(e))

    @r.get("/{job_id}/edits")
    async def job_edits(request: Request, job_id: str):
        """`[{idx, from, to, at}]`, oldest first (an empty list for a job nobody edited)."""
        try:
            return _svc(request).edits.history(job_id)
        except EditError as e:
            return _err(e.status, str(e))

    return r
