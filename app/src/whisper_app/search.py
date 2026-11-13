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

P3.8 S7 adds `mode="meaning"`: a **hybrid** of those word hits and paragraph-window hits from
`embeddings.EmbeddingIndex` (design change 41). Word hits keep their snippet and `<mark>`; meaning hits are a
whole window with no words in common, and every hit says how it was found (`via`) and carries a 0..1
relevance in `score`. The two are merged into **one ranked list, best first** (the owner's answer to #41b);
`mode="words"` is untouched, so the old response is byte-identical. The word half of a meaning search is
**set-based, not per-recording**: one bm25-ranked read, one per-recording count, one (job, start) read for
the de-duplication, and snippets only for the recordings that land on the page — a broad query must not run
hundreds of FTS queries while the request is held. It is bounded to the best `MAX_WORD_JOBS` recordings.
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
from .embeddings import MAX_SNIPPET_CHARS, MEANING_MIN_SCORE, EmbedError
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
DELETE_BATCH = 200            # rows removed per statement by `delete_all` (change 43)
MAX_WORD_JOBS = 200           # recordings whose word hits are merged into one meaning search (bounded work)
MAX_WORD_RANK_ROWS = 2000     # bm25-ranked rows read to find those recordings (bm25 cannot be grouped)
MAX_WORD_STARTS = 5000        # (job, start) pairs read to de-duplicate word hits against paragraph windows
WORD_SCORE_FLOOR = 0.5        # a word hit always scores at least this, so an exact match is never buried

_MATCH = "segments_fts MATCH ?"
# Totals are one aggregate row; the page is one row per recording (LIMIT/OFFSET), never the match list.
_TOTALS_SQL = ("SELECT COUNT(*) AS total, COUNT(DISTINCT f.job_id) AS recordings"
               " FROM segments_fts f JOIN jobs j ON j.id=f.job_id WHERE {where}")
_PAGE_SQL = ("SELECT f.job_id AS job_id, COUNT(*) AS matched, MIN(j.created_at) AS created_at"
             " FROM segments_fts f JOIN jobs j ON j.id=f.job_id WHERE {where}"
             " GROUP BY f.job_id ORDER BY created_at DESC, f.job_id DESC LIMIT ? OFFSET ?")
# Meaning mode ranks recordings by relevance, not recency (design #41b: one list, best match first), so the
# word half is three bounded set queries instead of one snippet query per recording:
#   * bm25 ranking — SQLite refuses bm25() inside GROUP BY ("unable to use function bm25 in the requested
#     context"), so the rows are read best-first and a recording's best hit is its first appearance;
#   * an exact per-recording count (no auxiliary function, so GROUP BY is allowed);
#   * the (job, start) pairs of the candidate recordings, for the window de-duplication below.
_WORD_RANK_SQL = ("SELECT f.job_id AS job_id, bm25(segments_fts) AS score FROM segments_fts f"
                  " JOIN jobs j ON j.id=f.job_id WHERE {where} ORDER BY score ASC, f.job_id LIMIT ?")
_COUNT_BY_JOB_SQL = ("SELECT f.job_id AS job_id, COUNT(*) AS matched FROM segments_fts f"
                     " JOIN jobs j ON j.id=f.job_id WHERE {where} GROUP BY f.job_id")
_WORD_STARTS_SQL = ("SELECT f.job_id AS job_id, f.start AS start FROM segments_fts f"
                    " JOIN jobs j ON j.id=f.job_id WHERE {where} AND f.job_id IN ({ids})"
                    " ORDER BY f.job_id, f.start LIMIT ?")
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


def _meaning_snippet(text: str) -> str:
    """A paragraph window as display text: HTML-escaped, no `<mark>` (nothing word-matched), one line, and
    clipped at a word boundary — a 90 s window is far longer than the console's two-line clamp."""
    flat = " ".join((text or "").split())
    if len(flat) > MAX_SNIPPET_CHARS:
        cut = flat[:MAX_SNIPPET_CHARS].rsplit(" ", 1)[0] or flat[:MAX_SNIPPET_CHARS]
        flat = cut + SNIPPET_ELLIPSIS
    return html.escape(flat, quote=False)


def word_relevance(bm25: float) -> float:
    """A word hit's relevance, 0.5..1.0 (bm25 in SQLite is negative; lower = better).

    Meaning hits carry cosine similarity (0..1). Ranking them in one list needs one scale, and an exact
    word match must never sit below a vaguely similar paragraph, hence the floor.
    """
    x = max(0.0, -float(bm25))
    return round(WORD_SCORE_FLOOR + (1.0 - WORD_SCORE_FLOOR) * (x / (1.0 + x)), 6)


# ---------------------------------------------------------------- the index
class SearchIndex:
    def __init__(self, db: Database, store: JobStore):
        self.db = db
        self.store = store
        # P3.8 S7: the paragraph index, attached by Services. Every word-index write refreshes it too, so the
        # completion / refilter / variant / edit / delete hooks all keep meaning search current without a
        # second set of hooks (and without a circular import).
        self.embeddings = None
        self._running = False          # one backfill/reindex at a time (asyncio single-threaded, set before awaits)

    @property
    def busy(self) -> bool:
        """True while a backfill/reindex is indexing (the boot task or an explicit rebuild)."""
        return self._running

    # --- write ---
    def index_job(self, job_id: str, *, refresh_meaning: bool = True) -> int:
        """Replace a job's rows with its current stored segments (kept and filtered). Returns the row count.

        The read and the write happen under one lock: a completion index (in a thread) must never write flags
        it read before a concurrent refilter changed them. `refresh_meaning=False` is the word backfill's
        call: a word rebuild must not run the embedder over the whole archive too (the meaning index has its
        own build).
        """
        with self.db.locked():
            segs = self.store.segments(job_id, include_filtered=True)
            stmts: list[tuple[str, tuple]] = [("DELETE FROM segments_fts WHERE job_id=?", (job_id,))]
            stmts += [(_INSERT_FTS, (_normalise(s["text"]), job_id, s["idx"], s["start"], s.get("speaker_name") or s.get("speaker"),
                                     int(bool(s["filtered"])))) for s in segs]
            stmts.append(("UPDATE jobs SET search_indexed_at=? WHERE id=?", (now_iso(), job_id)))
            self.db.transaction(stmts)
        if refresh_meaning:
            self._refresh_meaning(job_id)
        return len(segs)

    def delete_job(self, job_id: str) -> None:
        """Drop a job's rows (services.delete, retention, and a compare run being folded into a variant)."""
        self.db.execute("DELETE FROM segments_fts WHERE job_id=?", (job_id,))
        if self.embeddings is not None:
            self.embeddings.delete_job(job_id)

    def delete_all(self) -> int:
        """Empty the whole word index and return the number of rows removed (change 43, clear all history).

        The table itself stays (it is part of the schema): only its rows go, in batches, so a large archive
        never holds the connection lock for long. `jobs.search_indexed_at` is reset right after the last batch
        under the same lock, so a later backfill rebuilds the index instead of believing it is already there —
        the same reason `EmbeddingIndex.delete_all` resets `embed_indexed_at`.
        """
        total = 0
        with self.db.locked():
            while True:
                cur = self.db.execute("DELETE FROM segments_fts WHERE rowid IN"
                                      " (SELECT rowid FROM segments_fts LIMIT ?)", (DELETE_BATCH,))
                if not cur.rowcount:
                    break
                total += cur.rowcount
            self.db.execute("UPDATE jobs SET search_indexed_at=NULL")
        if total:
            log.info("search: deleted %d index row(s) (clear all history)", total)
        return total

    def _refresh_meaning(self, job_id: str) -> None:
        """Keep the paragraph index in step with a job's segments (no-op while the mode is off).

        Called from `index_job`, i.e. already in a worker thread on every path that writes segments. A failure
        is logged, never raised: a word-index write must not fail because the embedder could not load.
        """
        if self.embeddings is None or not self.embeddings.enabled:
            return
        try:
            self.embeddings.index_job(job_id)
        except EmbedError as e:
            log.warning("embeddings: %s left unindexed: %s", job_id, e)
        except Exception:                              # noqa: BLE001 - see the docstring
            log.exception("embeddings: re-indexing %s failed", job_id)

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
                await asyncio.to_thread(self.index_job, job_id, refresh_meaning=False)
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
        meaning = (self.embeddings.status() if self.embeddings is not None else
                   {"enabled": False, "model": None, "jobs": 0, "chunks": 0, "size_bytes": 0,
                    "built_at": None, "building": None, "error": None})
        if self.embeddings is not None:
            meaning["state"] = self.embeddings.state(meaning)
        return {"words": {"jobs": r["jobs"], "segments": r["segments"], "indexed_at": last["at"]},
                "meaning": meaning}

    def _conditions(self, q: str, language: str | None, since: str | None, include_filtered: bool,
                    job_id: str | None, speaker: str | None = None) -> tuple[str, list]:
        """The MATCH expression + the joined WHERE clause shared by both modes (one source of truth for the
        filters, so a meaning search never answers with a language the caller excluded)."""
        match = escape_query(q)
        since = _check_since(since)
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
        if speaker:                       # P4: only lines whose resolved speaker is this person / you / an unnamed one
            who = {"you": "js.key='you'",
                   "unnamed": "js.key!='you' AND js.person_id IS NULL AND js.label IS NULL"}.get(speaker)
            where.append("EXISTS (SELECT 1 FROM segments s JOIN job_speakers js ON js.job_id=s.job_id"
                         " AND js.key=s.speaker_key WHERE s.job_id=f.job_id AND s.idx=f.idx AND "
                         + (who or "js.person_id=?") + ")")
            if who is None:
                params.append(speaker)
        return " AND ".join(where), params

    def _bounds(self, limit, per_recording, job_id) -> tuple[int, int]:
        limit = max(1, min(int(limit or DEFAULT_LIMIT), MAX_LIMIT))
        per_recording = max(1, min(int(per_recording or SNIPPETS_PER_JOB), MAX_PER_RECORDING))
        # One response never builds more than MAX_HITS snippets (with job_id there is only one recording).
        if (1 if job_id else limit) * per_recording > MAX_HITS:
            raise SearchError(422, f"limit x per_recording must be at most {MAX_HITS}")
        return limit, per_recording

    def query(self, *, q: str, mode: str = "words", language: str | None = None, since: str | None = None,
              include_filtered: bool = False, limit: int = DEFAULT_LIMIT, cursor: str | None = None,
              job_id: str | None = None, per_recording: int = SNIPPETS_PER_JOB, speaker: str | None = None) -> dict:
        """{hits, total, recordings, took_ms, next_cursor} — words only. `speaker` (P4): `<person_id>`, `you` or
        `unnamed` keeps only that speaker's lines (and so only recordings that have some); words mode only.

        `hits` is flat: up to `per_recording` snippets per recording (default 3, best first), recordings
        **newest first** — the console groups them by `job_id`. `job_id` restricts everything to one
        recording (the "Show N more" call: `per_recording` up to 50). `total` is matching segments across
        every recording (all pages); `recordings` is how many recordings match. `next_cursor` pages
        recordings, not snippets.

        `mode="meaning"` branches to the hybrid below; every other value is refused (never a silently
        different result set).
        """
        if speaker and mode != "words":
            raise SearchError(422, "the speaker filter works with word search only")
        if mode == "meaning":
            return self._query_meaning(q=q, language=language, since=since, include_filtered=include_filtered,
                                       limit=limit, cursor=cursor, job_id=job_id,
                                       per_recording=per_recording)
        if mode != "words":
            raise SearchError(422, "mode must be words or meaning")
        started = time.perf_counter()
        where_sql, params = self._conditions(q, language, since, include_filtered, job_id, speaker)
        offset = decode_cursor(cursor) if cursor else 0
        limit, per_recording = self._bounds(limit, per_recording, job_id)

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

    # --- meaning (P3.8 S7) ---
    @staticmethod
    def _job_hit(r) -> dict:
        """The fields every hit repeats so the console can group by recording without a second lookup."""
        return {"job_id": r["id"], "filename": r["filename"], "created_at": r["created_at"],
                "language": r["language_detected"] or r["language_req"],
                "model": r["model"] or r["model_req"], "audio_sec": r["audio_sec"]}

    def _query_meaning(self, *, q: str, language: str | None = None, since: str | None = None,
                       include_filtered: bool = False, limit: int = DEFAULT_LIMIT, cursor: str | None = None,
                       job_id: str | None = None, per_recording: int = SNIPPETS_PER_JOB) -> dict:
        """Hybrid word + meaning search: one ranked list (#41b), each hit saying how it was found.

        `via`/`chunk` are only added in this mode (`mode="words"` is unchanged), and `score` becomes a 0..1
        relevance for both kinds (`word_relevance` vs cosine) so "best match first" means one thing. A word hit
        inside a paragraph window wins: the window is dropped rather than showing the same words twice.
        `semantic` says whether the meaning half ran and, when it did not, why — a failed model never fails the
        request, it degrades to word matches, and a failed *rebuild* does not disable an index that still has
        vectors.

        Counts are honest about the bounds: `total` is the exact word count plus `by_meaning` (meaning hits in
        the result set, at most `per_recording` per recording, from the top `MAX_MEANING_JOBS` recordings by
        similarity); `recordings` is exact (the word count is SQL, the meaning-only ones are added).
        """
        started = time.perf_counter()
        where_sql, params = self._conditions(q, language, since, include_filtered, job_id)
        offset = decode_cursor(cursor) if cursor else 0
        limit, per_recording = self._bounds(limit, per_recording, job_id)

        word_totals = self.db.one(_TOTALS_SQL.format(where=where_sql), params)
        word_total, word_recordings = word_totals["total"], word_totals["recordings"]
        # The word half is ranked in **one** query per concern, never one per recording (a broad query would
        # otherwise run hundreds of FTS queries on the request): bm25 can only be read in the outer query of a
        # MATCH, so the ranking is "best rows first" and each recording's best hit is its first appearance.
        rank: dict[str, float] = {}
        cap = 1 if job_id else MAX_WORD_JOBS
        for r in self.db.all(_WORD_RANK_SQL.format(where=where_sql), [*params, MAX_WORD_RANK_ROWS]):
            if r["job_id"] not in rank:
                rank[r["job_id"]] = word_relevance(r["score"])
                if len(rank) >= cap:
                    break
        word_counts = {r["job_id"]: r["matched"]
                       for r in self.db.all(_COUNT_BY_JOB_SQL.format(where=where_sql), params)} if rank else {}

        emb = self.embeddings
        cands: list[dict] = []
        if emb is None or not emb.enabled:
            semantic = {"used": False, "reason": "off"}
        elif emb.building:
            semantic = {"used": False, "reason": "building"}
        else:
            st = emb.status()
            if st["error"] and st["chunks"] == 0:
                semantic = {"used": False, "reason": "error"}
            elif st["chunks"] == 0:
                semantic = {"used": False, "reason": "none"}
            else:
                try:
                    cands, _matched_windows = emb.candidates(
                        q=q, language=language, since=_check_since(since), job_id=job_id,
                        per_job=per_recording, min_score=MEANING_MIN_SCORE)
                    # a build error does not disable a good index: the windows that are there still answer
                    semantic = {"used": True, "indexed": st["chunks"]}
                except EmbedError as e:
                    log.warning("search: meaning half unavailable: %s", e)
                    semantic = {"used": False, "reason": "error"}

        ids = set(rank) | {c["job_id"] for c in cands}
        starts = self._word_starts(where_sql, params, ids)
        # a word hit inside a paragraph window says the same thing with a <mark>: the window is dropped before
        # ranking, so a duplicate can neither be counted nor pull a recording up the list
        windows: dict[str, list] = {}
        for c in cands:
            kept = [h for h in c["hits"]
                    if not any(h["start"] <= s <= h["end"] for s in starts.get(c["job_id"], []))]
            if kept:
                windows[c["job_id"]] = kept

        groups: dict[str, dict] = {}           # job_id -> {word, meaning[], matched, best}
        for jid, score in rank.items():
            groups[jid] = {"word": score, "meaning": windows.get(jid, []),
                           "matched": word_counts.get(jid, 0) + len(windows.get(jid, [])),
                           "best": max([score, *[h["score"] for h in windows.get(jid, [])]])}
        for jid, kept in windows.items():
            if jid not in groups:              # matched only by meaning
                groups[jid] = {"word": 0.0, "meaning": kept, "matched": len(kept),
                               "best": max(h["score"] for h in kept)}
        # `by_meaning` counts the windows a page can show (at most `per_recording` per recording)
        by_meaning = sum(min(len(g["meaning"]), per_recording) for g in groups.values())

        # one ranked list: best hit first; a tie keeps the newest recording first (the #35 order)
        meta = self._job_meta(set(groups))
        order = [jid for jid in groups if jid in meta]      # a recording deleted mid-request is skipped
        order.sort(key=lambda jid: (meta[jid]["created_at"] or "", jid), reverse=True)
        order.sort(key=lambda jid: -groups[jid]["best"])
        page = order[offset:offset + limit]
        # snippets, last: `_hits` runs one FTS query per recording — only for what the page actually shows
        by_job: dict[str, list] = {}
        for h in (self._hits(page, where_sql, params, word_counts, per_recording) if page else []):
            by_job.setdefault(h["job_id"], []).append(h)
        hits = []
        for jid in page:
            g = groups[jid]
            rows = [{**h, "via": "word", "chunk": None, "score": word_relevance(h["score"])}
                    for h in by_job.get(jid, [])]
            for h in g["meaning"]:
                rows.append({**meta[jid], "via": "meaning", "chunk": h["chunk"], "score": round(h["score"], 6),
                             "idx": h["idx"], "start": h["start"], "speaker": None,
                             "snippet": _meaning_snippet(h["text"]), "matched": g["matched"]})
            rows.sort(key=lambda h: (-h["score"], h["start"]))
            for h in rows[:per_recording]:
                h["matched"] = g["matched"]
                hits.append(h)
        meaning_only = sum(1 for jid in groups if jid not in word_counts)
        return {"hits": hits, "total": word_total + by_meaning, "recordings": word_recordings + meaning_only,
                "by_meaning": by_meaning, "mode": "meaning", "semantic": semantic,
                "took_ms": round((time.perf_counter() - started) * 1000, 1),
                "next_cursor": encode_cursor(offset + limit) if len(order) > offset + limit else None}

    def _word_starts(self, where_sql: str, params: list, ids: set[str]) -> dict[str, list[float]]:
        """Every matching word segment's start, for the candidate recordings only (bounded by
        `MAX_WORD_STARTS`): the paragraph windows use it to drop duplicates. One query, not one per id."""
        if not ids:
            return {}
        ids_sql = ",".join("?" * len(ids))
        out: dict[str, list[float]] = {}
        for r in self.db.all(_WORD_STARTS_SQL.format(where=where_sql, ids=ids_sql),
                             [*params, *ids, MAX_WORD_STARTS]):
            out.setdefault(r["job_id"], []).append(r["start"])
        return out

    def _job_meta(self, job_ids) -> dict[str, dict]:
        """Filename/date/language for the recordings on this page (one lookup, no per-hit query)."""
        ids = list(job_ids)
        if not ids:
            return {}
        return {r["id"]: self._job_hit(r)
                for r in self.db.all(_JOB_SQL.format(ids=",".join("?" * len(ids))), ids)}
