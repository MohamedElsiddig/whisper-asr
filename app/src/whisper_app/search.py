"""P3.8 S3: full-text search over stored transcript segments (SQLite FTS5).

The index is a standalone FTS5 table (`segments_fts`, see `db.SCHEMA`) because `segments` is WITHOUT
ROWID and cannot be the external-content table. One row per stored segment — kept and filtered — with the
`filtered` flag, so the owner can search what Whisper hid without leaving the index behind.

Everything that changes a job's segments re-indexes that job through `index_job`: the runner's completion
hook, `Services.refilter` (also used by an A/B variant swap) and `Services.delete`/retention. Deleted jobs
also leave the index through `delete_job`, so the index never holds rows for a job that is gone.

Ordering notes (the approved spec #35: **newest recordings first**, best match within a recording):
  * recordings are paged in SQL by `jobs.created_at DESC` (one grouped row per recording, `LIMIT/OFFSET`),
    so a broad prefix never materialises every matching row;
  * each recording's snippets are the best `per_recording` (default 3), from one query per recording on the
    page, and are returned as flat hits (the console groups them by `job_id`).
  * SQLite only allows bm25()/snippet() in the outermost query of a MATCH (never in a subquery, GROUP BY
    or window function), which is why the per-recording snippet query is separate.
"""
import asyncio
import base64
import html
import logging
import re
import time
import unicodedata
from datetime import datetime, timezone

from .db import Database
from .jobs import JobStore
from .ids import now_iso

log = logging.getLogger(__name__)
DEFAULT_LIMIT = 20
MAX_LIMIT = 50
MAX_QUERY_CHARS = 200
MIN_TOKEN = 2
SNIPPETS_PER_JOB = 3          # default snippets per recording (the console's "3 + Show N more")
MAX_PER_RECORDING = 50
MAX_HITS = 500                # hard cap on one response's snippets (recordings on the page x per_recording)
SNIPPET_TOKENS = 12
SNIPPET_ELLIPSIS = "…"
MARK_OPEN, MARK_CLOSE = "\x01", "\x02"   # private markers from snippet(); html-escaped, then swapped for <mark>

_MATCH = "segments_fts MATCH ?"
# Totals are one aggregate row; the page is one row per recording (LIMIT/OFFSET), never the match list.
_TOTALS_SQL = ("SELECT COUNT(*) AS total, COUNT(DISTINCT f.job_id) AS recordings"
               " FROM segments_fts f JOIN jobs j ON j.id=f.job_id WHERE {where}")
_PAGE_SQL = ("SELECT f.job_id AS job_id, COUNT(*) AS matched, MIN(j.created_at) AS created_at"
             " FROM segments_fts f JOIN jobs j ON j.id=f.job_id WHERE {where}"
             " GROUP BY f.job_id ORDER BY created_at DESC, f.job_id DESC LIMIT ? OFFSET ?")
_SNIPPET_SQL = ("SELECT f.idx AS idx, f.start AS start, f.speaker AS speaker,"
                " snippet(segments_fts, 0, ?, ?, '" + SNIPPET_ELLIPSIS + "', " + str(SNIPPET_TOKENS) + ") AS snip,"
                " bm25(segments_fts) AS score FROM segments_fts f JOIN jobs j ON j.id=f.job_id"
                " WHERE {where} AND f.job_id=? ORDER BY score ASC, f.idx ASC LIMIT ?")
_JOB_SQL = ("SELECT id, filename, created_at, language_detected, language_req, model, model_req, audio_sec"
            " FROM jobs WHERE id IN ({ids})")
_INSERT_FTS = ("INSERT INTO segments_fts(text, job_id, idx, start, speaker, filtered)"
               " VALUES(?,?,?,?,?,?)")


class SearchError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


# ---------------------------------------------------------------- query text
def escape_query(q: str) -> str:
    """Turn user text into an FTS5 expression: each word a quoted prefix query (`"budget"*`).

    FTS5 operators (`AND`, `OR`, `NEAR`, `-`, `"`, `*`, parentheses, `:`) never reach the parser: the input
    is split on anything that is not a letter/digit, and each remaining token is quoted. Diacritics are
    dropped first, so a query typed with Arabic harakat still splits into whole words (a combining mark is
    not a word character) and matches the index, which is normalised the same way. Tokens under two
    characters are dropped (a one-letter prefix matches most of the archive); a query left with none is a
    400, never a silent empty result.
    """
    tokens = [t for t in re.split(r"[^\w]+", _normalise(q or ""), flags=re.UNICODE) if len(t) >= MIN_TOKEN]
    if not tokens:
        raise SearchError(400, f"q must contain at least one word of {MIN_TOKEN} or more characters")
    return " ".join('"' + t.replace('"', '""') + '"*' for t in tokens)


def _normalise(text: str) -> str:
    """Strip combining marks (Arabic harakat, Latin accents) before indexing.

    unicode61 treats a combining mark as a word separator, so "مُحَمَّد" would be indexed as four
    one-letter fragments and never match "محمد" — `remove_diacritics` only applies inside a token. Removing
    the marks first is what makes a diacritised transcript findable; Whisper's Arabic output carries them
    rarely, so the stored snippet reads the same as the transcript. Letters themselves are not folded
    (أ/ا, ي/ى, ة/ه are matched as written) — a deliberate limit, not an accident.
    """
    return "".join(ch for ch in text if unicodedata.category(ch) != "Mn")


def _escape_html(raw: str) -> str:
    """Escape a snippet, then restore only the two markers snippet() added (never any other markup)."""
    return html.escape(raw, quote=False).replace(MARK_OPEN, "<mark>").replace(MARK_CLOSE, "</mark>")


def encode_cursor(offset: int) -> str:
    """Opaque cursor: the number of recordings already shown (offset, not a segment id)."""
    return base64.urlsafe_b64encode(f"o:{offset}".encode()).decode().rstrip("=")


def decode_cursor(cursor: str) -> int:
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)).decode()
        kind, value = raw.split(":", 1)
        offset = int(value)
        if kind != "o" or offset < 0:
            raise ValueError
        return offset
    except (ValueError, UnicodeDecodeError) as e:
        raise SearchError(422, "invalid cursor") from e


def _check_since(since: str | None) -> str | None:
    """Validate `since` and put it in the same shape as `jobs.created_at` (UTC, `…Z`), so the SQL string
    comparison is a time comparison whatever offset the caller sent."""
    if not since:
        return None
    try:
        when = datetime.fromisoformat(since.replace("Z", "+00:00"))
    except ValueError as e:
        raise SearchError(422, "since must be an ISO 8601 timestamp") from e
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return when.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


# ---------------------------------------------------------------- the index
class SearchIndex:
    def __init__(self, db: Database, store: JobStore):
        self.db = db
        self.store = store
        self._running = False          # one backfill/reindex at a time (asyncio single-threaded, set before awaits)

    @property
    def busy(self) -> bool:
        """True while a backfill/reindex is indexing (the boot task or an explicit rebuild)."""
        return self._running

    # --- write ---
    def index_job(self, job_id: str) -> int:
        """Replace a job's rows with its current stored segments (kept and filtered). Returns the row count.

        The read and the write happen under one lock: a completion index (in a thread) must never write flags
        it read before a concurrent refilter changed them.
        """
        with self.db.locked():
            segs = self.store.segments(job_id, include_filtered=True)
            stmts: list[tuple[str, tuple]] = [("DELETE FROM segments_fts WHERE job_id=?", (job_id,))]
            stmts += [(_INSERT_FTS, (_normalise(s["text"]), job_id, s["idx"], s["start"], s.get("speaker"),
                                     int(bool(s["filtered"])))) for s in segs]
            stmts.append(("UPDATE jobs SET search_indexed_at=? WHERE id=?", (now_iso(), job_id)))
            self.db.transaction(stmts)
        return len(segs)

    def delete_job(self, job_id: str) -> None:
        """Drop a job's rows (services.delete, retention, and a compare run being folded into a variant)."""
        self.db.execute("DELETE FROM segments_fts WHERE job_id=?", (job_id,))

    def _purge_orphans(self) -> int:
        """Rows whose job is gone (a delete that bypassed the hooks, or a crash mid-delete)."""
        cur = self.db.execute("DELETE FROM segments_fts WHERE job_id NOT IN (SELECT id FROM jobs)")
        if cur.rowcount:
            log.info("search: removed %d index row(s) for deleted jobs", cur.rowcount)
        return cur.rowcount

    async def backfill(self, *, force: bool = False) -> int:
        """Index every finished job that is missing or behind (force = rebuild all). Own task, never blocks boot."""
        if self._running:
            log.info("search: a backfill is already running, skipping")
            return 0
        self._running = True
        try:
            await asyncio.to_thread(self._purge_orphans)
            sql = "SELECT id FROM jobs WHERE status='done'"
            if not force:
                sql += (" AND (search_indexed_at IS NULL"
                        " OR (finished_at IS NOT NULL AND search_indexed_at < finished_at))")
            ids = [r["id"] for r in self.db.all(sql + " ORDER BY created_at")]
            for job_id in ids:
                await asyncio.to_thread(self.index_job, job_id)
                await asyncio.sleep(0)          # let the API serve between jobs
            log.info("search: indexed %d job(s)%s", len(ids), " (full rebuild)" if force else "")
            return len(ids)
        finally:
            self._running = False

    # --- read ---
    def status(self) -> dict:
        r = self.db.one("SELECT COUNT(DISTINCT f.job_id) AS jobs, COUNT(*) AS segments"
                        " FROM segments_fts f JOIN jobs j ON j.id=f.job_id")
        last = self.db.one("SELECT MAX(search_indexed_at) AS at FROM jobs")
        return {"words": {"jobs": r["jobs"], "segments": r["segments"], "indexed_at": last["at"]},
                "meaning": {"enabled": False}}

    def query(self, *, q: str, language: str | None = None, since: str | None = None,
              include_filtered: bool = False, limit: int = DEFAULT_LIMIT, cursor: str | None = None,
              job_id: str | None = None, per_recording: int = SNIPPETS_PER_JOB) -> dict:
        """{hits, total, recordings, took_ms, next_cursor}.

        `hits` is flat: up to `per_recording` snippets per recording (default 3, best first), recordings
        **newest first** — the console groups them by `job_id`. `job_id` restricts everything to one
        recording (the "Show N more" call: `per_recording` up to 50). `total` is matching segments across
        every recording (all pages); `recordings` is how many recordings match. `next_cursor` pages
        recordings, not snippets.
        """
        started = time.perf_counter()
        match = escape_query(q)
        since = _check_since(since)
        offset = decode_cursor(cursor) if cursor else 0
        limit = max(1, min(int(limit or DEFAULT_LIMIT), MAX_LIMIT))
        per_recording = max(1, min(int(per_recording or SNIPPETS_PER_JOB), MAX_PER_RECORDING))
        # One response never builds more than MAX_HITS snippets (with job_id there is only one recording).
        if (1 if job_id else limit) * per_recording > MAX_HITS:
            raise SearchError(422, f"limit x per_recording must be at most {MAX_HITS}")

        where = [_MATCH, "j.status='done'"]
        params: list = [match]
        if not include_filtered:
            where.append("f.filtered=0")
        if language:
            where.append("(j.language_detected=? OR j.language_req=?)")
            params += [language, language]
        if since:
            where.append("j.created_at>=?")
            params.append(since)
        if job_id:
            where.append("f.job_id=?")
            params.append(job_id)
        where_sql = " AND ".join(where)

        # 1. totals: one aggregate row, whatever the query matches
        totals = self.db.one(_TOTALS_SQL.format(where=where_sql), params)
        total, recordings = totals["total"], totals["recordings"]

        # 2. the page: one grouped row per recording, newest first, LIMIT/OFFSET in SQL (never the match list)
        rows = self.db.all(_PAGE_SQL.format(where=where_sql), [*params, limit + 1, offset])
        page = rows[:limit]
        page_ids = [r["job_id"] for r in page]
        counts = {r["job_id"]: r["matched"] for r in page}
        hits = self._hits(page_ids, where_sql, params, counts, per_recording)
        next_cursor = encode_cursor(offset + limit) if len(rows) > limit else None
        return {"hits": hits, "total": total, "recordings": recordings, "took_ms":
                round((time.perf_counter() - started) * 1000, 1), "next_cursor": next_cursor}

    def _hits(self, job_ids: list[str], where_sql: str, params: list, counts: dict[str, int],
              per_recording: int = SNIPPETS_PER_JOB) -> list[dict]:
        """Flat hits: up to `per_recording` snippets per recording, best first, recordings in page order. The
        console groups them by `job_id` (the design's "3 snippets + Show N more" card, which asks again with
        `job_id` + a larger `per_recording`); `matched` is always the recording's full count."""
        if not job_ids:
            return []
        jobs = {r["id"]: r for r in self.db.all(_JOB_SQL.format(ids=",".join("?" * len(job_ids))), job_ids)}
        out = []
        for job_id in job_ids:
            r = jobs.get(job_id)
            if r is None:                              # deleted between the two queries: skip it
                continue
            rows = self.db.all(_SNIPPET_SQL.format(where=where_sql),
                               [MARK_OPEN, MARK_CLOSE, *params, job_id, per_recording])
            for row in rows:
                out.append({
                    "job_id": job_id, "filename": r["filename"], "created_at": r["created_at"],
                    "language": r["language_detected"] or r["language_req"],
                    "model": r["model"] or r["model_req"], "audio_sec": r["audio_sec"],
                    "matched": counts.get(job_id, len(rows)), "score": round(row["score"], 9),
                    "idx": row["idx"], "start": row["start"], "speaker": row["speaker"],
                    "snippet": _escape_html(row["snip"]),
                })
        return out
