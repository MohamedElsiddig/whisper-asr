"""change 43 (P8 · clear all history): start over in one action.

The app had no way to begin again — retention deletes by age, and a fresh start (handing the machine on,
after a bad import, before a demo) meant deleting files by hand. This is the one destructive action in the
app, so it is behind an explicit `confirm` (design #43, owner decision 43-b).

What a clear deletes, **in this order** (each step in batches of `BATCH`, the counts updated after every
batch so the Settings card's bar moves):

  1. documents   every file under `DATA_DIR/docs` (the per-job folders), then the folders
  2. transcripts `segments` of every job, plus its `segment_edits` and `vocab_candidates`
  3. audio       the files named by a job's `audio_path`
  4. jobs        every `jobs` row (segments/edits/candidates/cleanups/variants cascade)
  5. word index  `segments_fts` (`SearchIndex.delete_all`)
  6. meaning     the paragraph vectors (`EmbeddingIndex.delete_all`; the baked model cache stays)

Then the `docs/`, `uploads/`, `tmp/` and `imports/` contents that no job owns any more. `DATA_DIR` itself,
`app.db` and the schema are never touched.

**Kept** (design #43c): workers, settings, vocabulary, providers, document prompts and their versions, the
embedding model cache, the access password.

Safety rules, because this runs on the owner's data:

  * only paths **inside `DATA_DIR`** are ever removed — `OUTPUT_DIR` (`~/Downloads/whisper-asr`, the owner's own
    folder), MCP source paths and the worker's volume are out of reach by construction (`_unlink` / `_rmtree`
    refuse anything whose entry is outside, and a symlink is removed as a link: its target is never followed,
    touched or counted);
  * a single unlink/rmtree failure **stops the run**: the state becomes `failed`, the message names the path,
    what was already deleted is published as it is, and success is never reported;
  * nothing runs while a job is queued, running or fetching: the API answers 409 at the `POST` (a link download
    has a live yt-dlp child and a row that must not vanish underneath it), **new ingest is refused with 503
    while the clear runs** (`Services` guard, so a second tab or a `/v1` client cannot slip a job in), and **one
    rule** protects any job that was already in flight — its segments, line edits, candidates, audio and row are
    all left alone (`ACTIVE` / `_live_filter`), and the run ends `failed` instead of claiming a clean archive;
  * one clear at a time, in a worker thread (`asyncio.to_thread`), so `/api/health`, SSE and Live keep
    answering while it runs.

The counts and the last result stay in memory until the next clear starts, so `GET /api/history/clear` can
report `done` (with what was freed) or the partial result of a failure. `done`/`total` are the sum of the
three kinds. While an index still has rows the **last unit is held back in the batch** (never subtracted from a
published number), so the console never reads 100 % before the word and meaning indexes are empty and every
`per_kind` count only ever goes up (design #43, checklist §14).
"""
import asyncio
import logging
import os
import shutil
import threading
import time

from .ids import now_iso

log = logging.getLogger(__name__)
BATCH = 200                                  # items per delete batch (documents, jobs, index rows)
KINDS = ("recordings", "transcripts", "documents")     # the three the contract counts (`per_kind`)
# A job doing real work must never be swept away underneath it: `fetching` is a live yt-dlp download whose row
# and temp dir must survive until it ends (the contract's "queued/running", plus the download phase of P3.8 S4).
# This one tuple is the rule for **every** destructive step (transcripts, audio, job rows) — `_live_filter` turns
# it into SQL, so a step cannot drift from the others.
ACTIVE = ("queued", "running", "fetching")
DATA_SUBDIRS = ("docs", "uploads", "tmp", "imports")   # contents a clear empties (never app.db, never DATA_DIR)
# What a client gets while a clear is deleting: a new job must not be accepted into an archive being removed.
CLEARING_MESSAGE = "history is being cleared — try again in a moment"


def _status_filter(op: str) -> tuple[str, tuple]:
    marks = ",".join("?" * len(ACTIVE))
    return f"status {op} ({marks})", ACTIVE


def _live_sql() -> tuple[str, tuple]:
    """`("status IN (?,?,?)", ACTIVE)` — the set of live jobs (for a `NOT IN (…)` exclusion)."""
    return _status_filter("IN")


def _not_live_sql() -> tuple[str, tuple]:
    """`("status NOT IN (?,?,?)", ACTIVE)` — every row that may be touched."""
    return _status_filter("NOT IN")


class HistoryClearFailed(Exception):
    """A file or a row could not be deleted. The run stops and reports what it managed to do."""


def _inside(path: str, root: str) -> bool:
    """True when the **entry** `path` lives inside `root` (never following a symlink at `path` itself).

    Only the directory part is resolved: a link whose target is elsewhere (`-> /output/keepme.txt`) still has
    its entry inside the data directory, so the link can be removed while the target is never touched.
    """
    entry = os.path.abspath(path)
    parent = os.path.realpath(os.path.dirname(entry))
    base = os.path.realpath(root).rstrip("/")
    return parent == base or parent.startswith(base + "/")


class HistoryClear:
    """Counts what a clear would delete, then deletes it in the background (change 43)."""

    def __init__(self, *, settings, db, store, search, embeddings, broker=None, docs=None, cleanup=None,
                 runner=None, fetch=None, health=None):
        """Every collaborator is optional except the database, the job store and the two indexes, so the engine
        can be built and tested on its own. `docs` (DocumentService), `cleanup` (CleanupService), `runner`
        (JobRunner) and `fetch` (FetchManager) are only asked to forget a job before its row goes; `broker`
        announces the result over SSE and `health` is refreshed after it."""
        self.settings = settings
        self.db = db
        self.store = store
        self.search = search
        self.embeddings = embeddings
        self.broker = broker
        self.docs = docs
        self.cleanup = cleanup
        self.runner = runner
        self.fetch = fetch
        self.health = health
        self._lock = threading.Lock()
        self._working = threading.Event()        # the worker thread is still deleting (close() waits for it)
        self._task: asyncio.Task | None = None
        self._state = "idle"
        self._done = {k: 0 for k in KINDS}
        self._staged = {k: 0 for k in KINDS}     # deleted but not yet published (one flush per BATCH)
        self._targets = {k: 0 for k in KINDS}
        self._total = 0
        self._bytes = 0
        self._error: str | None = None
        self._started_at: str | None = None
        self._finished_at: str | None = None
        self._indexes_clear = True
        self._include_notes = False

    # --- state ---
    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    @property
    def deleting(self) -> bool:
        """True while the clear is actually removing things — the window in which new ingest is refused (503).

        State-based rather than task-based, so the tail of the run (announcing the result, refreshing health)
        does not keep accepting paused for a second after `done`.
        """
        with self._lock:
            return self._state == "running"

    def status(self) -> dict:
        """`GET /api/history/clear`: the current or last result. Never raises, never 500s."""
        with self._lock:
            per_kind = dict(self._done)
            total, freed = self._total, self._bytes
            state, error = self._state, self._error
            started, finished = self._started_at, self._finished_at
        return {"state": state, "done": sum(per_kind.values()), "total": total, "per_kind": per_kind,
                "bytes_freed": freed, "error": error, "started_at": started, "finished_at": finished}

    def active_jobs(self) -> int:
        """Jobs the clear must not run over (queued, running or fetching)."""
        marks = ",".join("?" * len(ACTIVE))
        return self.db.one(f"SELECT COUNT(*) AS n FROM jobs WHERE status IN ({marks})", ACTIVE)["n"]

    async def summary(self) -> dict:
        """What a clear would delete right now (off the event loop: it walks two directories)."""
        return await asyncio.to_thread(self._summary)

    # --- run ---
    def start(self, include_notes: bool = False) -> bool:
        """Start the clear in the background. False when one is already running (the caller answers 409).
        `include_notes` (P9, 79-11): also delete the notes, their folders, versions, AI rows, chats and index.

        The check and the task creation happen without an `await` in between, so two `POST`s can never both
        start a clear.
        """
        if self.running:
            return False
        with self._lock:
            self._include_notes = include_notes
            self._state = "running"
            self._done = {k: 0 for k in KINDS}
            self._staged = {k: 0 for k in KINDS}
            self._targets = {k: 0 for k in KINDS}
            self._total = 0
            self._bytes = 0
            self._error = None
            self._started_at = now_iso()
            self._finished_at = None
            self._indexes_clear = False
        self._task = asyncio.create_task(self._run(), name="history-clear")
        return True

    async def wait(self) -> None:
        """Await the running clear (tests). The task never raises on its own: failures land in the state."""
        task = self._task
        if task is not None and not task.done():
            await task

    async def close(self, timeout: float = 120.0) -> None:
        """App shutdown: stop the clear and wait for the worker thread, which cannot be interrupted."""
        task = self._task
        if task is not None and not task.done():
            task.cancel()
            try:
                await task
            except BaseException:                    # noqa: BLE001 - a cancelled task is the expected outcome
                pass
        deadline = time.monotonic() + timeout
        while self._working.is_set() and time.monotonic() < deadline:
            await asyncio.sleep(0.05)
        if self._working.is_set():
            log.warning("history clear: still deleting when the app stopped; the database is about to close")

    async def _run(self) -> None:
        try:
            await self._quiet_background()
            targets = await asyncio.to_thread(self._measure)
            with self._lock:
                self._targets = targets
                self._total = sum(targets.values())
            await asyncio.to_thread(self._delete_all)
        except asyncio.CancelledError:
            # The app is stopping: the thread cannot be interrupted, but its result must never read "done".
            self._finish("failed", "the app stopped while the history was being cleared")
            self._publish_status()
            raise
        except HistoryClearFailed as e:
            log.error("history clear stopped: %s", e)
            self._finish("failed", str(e))
        except Exception as e:                       # noqa: BLE001 - surfaced in the state, never a 500
            log.exception("history clear failed")
            self._finish("failed", f"the clear stopped: {type(e).__name__}: {e}")
        else:
            log.info("history clear: done, %d item(s), %d bytes freed", self._total, self._bytes)
            # Both indexes are empty (the thread returned): the held unit and the terminal state are published
            # in one lock section, so a poll can only ever see "running with the last unit still held" or the
            # finished result — never 100 % while the state still says running.
            self._finish("done", None, indexes_clear=True)
        await self._announce()

    def _finish(self, state: str, error: str | None, *, indexes_clear: bool = False) -> None:
        # One lock section for the whole terminal step: every path publishes what was really deleted (including
        # the batch that was still open, or the unit held back for the 100 % rule) *and* the state, so a reader
        # can never observe the two apart. A failed run must not report 0 for work it did.
        with self._lock:
            if indexes_clear:
                self._indexes_clear = True
            self._flush_locked(release=True)
            self._state = state
            self._error = error
            self._finished_at = now_iso()

    def _publish_status(self) -> None:
        if self.broker is not None:
            self.broker.publish("history", self.status())

    async def _announce(self) -> None:
        """Tell the console (SSE) and refresh the health snapshot: every page re-reads its own list.

        `/api/search/status` and `/api/index/status` are computed from the tables on every call, so an empty
        index is what they report next — nothing to refresh there.
        """
        self._publish_status()
        if self.health is not None:
            try:
                await self.health.refresh()
                self.health.publish()                # the KPI/queue counts in the snapshot just changed
            except Exception:                        # noqa: BLE001 - reporting must never fail a clear
                log.warning("history clear: health refresh failed", exc_info=True)

    async def _quiet_background(self) -> None:
        """Cancel the work that would write into what we are about to delete: document generation (its own task
        per job, which saves HTML/PDF into `DATA_DIR/docs`) and the meaning-index build. Both are awaited so
        nothing lands after the count."""
        tasks = getattr(self.docs, "tasks", None) or {}
        running = [t for t in list(tasks.values()) if not t.done()]
        for t in running:
            t.cancel()
        if running:
            await asyncio.gather(*running, return_exceptions=True)
        if self.embeddings is not None:
            self.embeddings.stop_build()
            await self.embeddings.drain()

    # --- counting ---
    def _summary(self) -> dict:
        """Cheap counts (no row materialisation) + two directory walks; a missing file is skipped, not raised.

        `recordings` = a job whose audio is still there, `transcripts` = a job with at least one stored segment,
        `documents` = one file under `DATA_DIR/docs`; `bytes` = the audio files (uploads) plus those documents.
        A row whose `audio_path` is outside `DATA_DIR` still counts here (the row says it has audio), while the
        clear's own denominator leaves it out — the run must not delete that file, so it never counts it either.
        """
        with self.db.locked():
            jobs = self.db.one("SELECT COUNT(*) AS n FROM jobs")["n"]
            recordings = self.db.one("SELECT COUNT(*) AS n FROM jobs WHERE audio_available=1"
                                     " AND audio_path IS NOT NULL")["n"]
            transcripts = self.db.one("SELECT COUNT(*) AS n FROM (SELECT 1 FROM segments GROUP BY job_id)")["n"]
            notes = self.db.one("SELECT COUNT(*) AS n FROM notes")["n"]
        uploads = os.path.join(self.settings.data_dir, "uploads")
        docs = os.path.join(self.settings.data_dir, "docs")
        _audio_files, audio_bytes = self._walk(uploads)
        documents, doc_bytes = self._walk(docs)
        return {"jobs": jobs, "recordings": recordings, "transcripts": transcripts,
                "documents": documents, "bytes": audio_bytes + doc_bytes, "notes": notes}

    @staticmethod
    def _walk(root: str) -> tuple[int, int]:
        """(file count, total size) under `root`; an unreadable entry is skipped (best effort).

        `lstat`, and `os.walk(followlinks=False)`: a symlink counts as the link entry it is, never as the file it
        points at — a link to a folder outside `DATA_DIR` must not add that folder's bytes to the total.
        """
        files = size = 0
        for folder, _dirs, names in os.walk(root, followlinks=False):
            for name in names:
                files += 1
                try:
                    size += os.lstat(os.path.join(folder, name)).st_size
                except OSError:
                    pass
        return files, size

    def _measure(self) -> dict:
        """The per-kind targets the progress bar counts against (same definitions as `_summary`).

        `recordings` counts only the rows whose audio this run can actually remove: a job whose `audio_path`
        points outside `DATA_DIR` is left alone, so it must not sit in the denominator for ever (the summary
        still reports it as a job with audio — it is one, it is just not ours to delete).
        """
        with self.db.locked():
            audio = self.db.all("SELECT audio_path FROM jobs WHERE audio_available=1"
                                " AND audio_path IS NOT NULL")
            transcripts = self.db.one("SELECT COUNT(*) AS n FROM (SELECT 1 FROM segments GROUP BY job_id)")["n"]
        recordings = sum(1 for r in audio if _inside(r["audio_path"], self.settings.data_dir))
        documents, _size = self._walk(os.path.join(self.settings.data_dir, "docs"))
        return {"recordings": recordings, "transcripts": transcripts, "documents": documents}

    # --- the deletion, in the design's order ---
    def _delete_all(self) -> None:
        self._working.set()
        try:
            self._delete_documents()
            self._delete_transcripts()
            self._delete_audio()
            if self._include_notes:
                self._delete_notes()       # before the jobs: the note_sources trigger then has nothing left to edit
            self._delete_jobs()
            self._clear_indexes()
            self._delete_leftovers()
        finally:
            self._working.clear()

    def _delete_documents(self) -> None:
        """Every file under `DATA_DIR/docs`, then the (now empty) per-job folders. The docs folder itself stays."""
        root = os.path.join(self.settings.data_dir, "docs")
        for dirpath, dirnames, filenames in os.walk(root, topdown=True):
            dirnames.sort()
            for name in sorted(filenames):
                self._count_bytes(self._unlink(os.path.join(dirpath, name)))
                self._stage("documents")
        self._flush()
        try:
            names = sorted(os.listdir(root))
        except OSError:
            return
        for name in names:
            path = os.path.join(root, name)
            if os.path.islink(path):
                self._count_bytes(self._unlink(path))     # a link is removed as a link, never followed
            elif os.path.isdir(path):
                self._rmtree(path)

    def _delete_transcripts(self) -> None:
        """Segments (+ the line edits and learned vocabulary candidates that belong to those jobs), by job.

        A live job is left out of the query (the same rule as the audio and the job rows), so a segment written
        by a job that was accepted mid-clear survives with its row — the run ends `failed` instead of leaving a
        hole in a transcript that is still being written.
        """
        live, live_params = _live_sql()
        while True:
            rows = self.db.all("SELECT DISTINCT job_id FROM segments WHERE job_id NOT IN"
                               f" (SELECT id FROM jobs WHERE {live}) LIMIT ?", (*live_params, BATCH))
            if not rows:
                self._flush()
                return
            ids = [r["job_id"] for r in rows]
            marks = ",".join("?" * len(ids))
            self.db.transaction([
                (f"DELETE FROM segment_edits WHERE job_id IN ({marks})", ids),
                (f"DELETE FROM vocab_candidates WHERE job_id IN ({marks})", ids),
                (f"DELETE FROM segments WHERE job_id IN ({marks})", ids),
            ])
            self._stage("transcripts", len(ids))

    def _delete_audio(self) -> None:
        """The job's own `audio_path`, one file each, paged by id so the row set never has to be materialised.

        A live job keeps its audio (the same rule as the transcripts and the job rows).
        """
        last = ""
        not_live, not_live_params = _not_live_sql()
        while True:
            rows = self.db.all("SELECT id, audio_path FROM jobs WHERE audio_available=1"
                               " AND audio_path IS NOT NULL AND id>?"
                               f" AND {not_live} ORDER BY id LIMIT ?", (last, *not_live_params, BATCH))
            if not rows:
                self._flush()
                return
            for r in rows:
                freed = self._unlink(r["audio_path"])
                last = r["id"]
                if freed is None:
                    # the entry is outside DATA_DIR (an MCP source, the owner's folder): nothing was removed,
                    # so this is not a recording this clear deleted — and it is not in the denominator either
                    continue
                self._count_bytes(freed)
                self._stage("recordings")

    def _delete_notes(self) -> None:
        """P9: every note (versions, AI rows, parts and chats cascade), the non-seeded folders, the all-notes chats
        and the notes index. The index goes first so the per-note delete trigger scans nothing."""
        self.db.transaction([("DELETE FROM notes_fts", ()), ("DELETE FROM notes", ()), ("DELETE FROM note_chats", ()),
                             ("DELETE FROM note_folders WHERE system IS NULL", ())])

    def _delete_jobs(self) -> None:
        """Every `jobs` row, paged by id: cleanups/variants/embeddings rows go with it (ON DELETE CASCADE).

        A live job is never deleted (the same rule as the transcripts and the audio), and the check runs before
        *and* after the rows: a job accepted while the clear was running (another tab, a `/v1` client whose
        request was already in flight) both keeps its row and stops the run as `failed` — the run must never
        claim a clean archive while a job is still working in it.
        """
        self._refuse_live_jobs()
        last = ""
        while True:
            rows = self.db.all("SELECT id, status FROM jobs WHERE id>? ORDER BY id LIMIT ?", (last, BATCH))
            if not rows:
                break
            last = rows[-1]["id"]
            ids = [r["id"] for r in rows if r["status"] not in ACTIVE]
            if not ids:
                continue
            for job_id in ids:
                self._forget(job_id)
            marks = ",".join("?" * len(ids))
            self.db.execute(f"DELETE FROM dictations WHERE job_id IN ({marks})", ids)   # P8.1: the `dictations` topic
            self.db.execute(f"DELETE FROM jobs WHERE id IN ({marks})", ids)
        self._refuse_live_jobs()

    def _refuse_live_jobs(self) -> None:
        """The one rule's failure half: if a live job exists, stop — never report success around it."""
        active = self.active_jobs()
        if active:
            raise HistoryClearFailed(
                f"{active} job(s) were accepted while the history was being cleared; the run stopped and left "
                "them untouched. Try again when they finish.")

    def _forget(self, job_id: str) -> None:
        """Stop the per-job work the app holds in memory before its row goes (same steps as Services.delete)."""
        helpers = [(self.runner, "forget"), (self.fetch, "forget"), (self.cleanup, "forget"), (self.docs, "remove")]
        for part, name in helpers:
            if part is None:
                continue
            forget = getattr(part, name, None)
            if forget is None:
                continue
            try:
                forget(job_id)
            except Exception:                        # noqa: BLE001 - a stale in-memory task must not stop a clear
                log.warning("history clear: forgetting %s failed", job_id, exc_info=True)

    def _clear_indexes(self) -> None:
        """The word index, then the meaning index (the model cache and the loaded model are kept)."""
        self.search.delete_all()
        self.embeddings.delete_all()

    def _delete_leftovers(self) -> None:
        """What is left in `docs/`, `uploads/`, `tmp/` and `imports/` now that no job owns any of it.

        Two live things are skipped on purpose: an open Live session's PCM (`tmp/live-*.f32`) and an upload
        streaming right now (`uploads/.upload-*.part`) — both belong to the page the owner still has open.
        """
        for name in DATA_SUBDIRS:
            root = os.path.join(self.settings.data_dir, name)
            try:
                entries = sorted(os.listdir(root))
            except OSError:
                continue
            for entry in entries:
                if name == "tmp" and entry.startswith(("live-", "preview-")):
                    continue
                if name == "uploads" and entry.startswith(".upload-"):
                    continue
                path = os.path.join(root, entry)
                if os.path.islink(path):                 # remove the entry itself, never what it points at
                    self._count_bytes(self._unlink(path))
                elif os.path.isdir(path):
                    self._rmtree(path)
                else:
                    self._count_bytes(self._unlink(path))

    # --- file helpers (the only places that remove anything) ---
    def _unlink(self, path: str | None) -> int | None:
        """Remove one entry inside `DATA_DIR` and return its size (0 when it was already gone).

        The **entry itself** is removed with `os.unlink`: for a symlink that is the link, never its target, so a
        link to `OUTPUT_DIR` or a host folder disappears from the data directory while the file it points at is
        left untouched. `lstat` is used throughout, so a link's size is its own (a few bytes), never the
        target's.

        Returns `None` when nothing was removed because the path's entry lies outside `DATA_DIR` (an MCP source,
        `OUTPUT_DIR`): such a path is logged, left alone and **not counted** by the caller. A missing file is
        success (retention may have removed it first) and counts as 0; any other failure stops the run.
        """
        if not path:
            return None
        if not _inside(path, self.settings.data_dir):
            log.warning("history clear: refusing to delete %s (outside %s)", path, self.settings.data_dir)
            return None
        try:
            size = os.lstat(path).st_size
        except FileNotFoundError:
            return 0
        except OSError as e:
            raise HistoryClearFailed(f"could not read {path}: {e.strerror or e}") from e
        try:
            os.unlink(path)
        except FileNotFoundError:
            return 0
        except OSError as e:
            raise HistoryClearFailed(f"could not delete {path}: {e.strerror or e}") from e
        return size

    def _rmtree(self, path: str) -> None:
        """Remove a folder inside `DATA_DIR` (its bytes counted first); a failure names the path.

        A symlink is never recursed into: it is removed as the one entry it is.
        """
        if not _inside(path, self.settings.data_dir):
            log.warning("history clear: refusing to delete %s (outside %s)", path, self.settings.data_dir)
            return
        if os.path.islink(path):
            self._count_bytes(self._unlink(path))
            return
        if not os.path.isdir(path):
            return
        _files, size = self._walk(path)
        try:
            shutil.rmtree(path)
        except OSError as e:
            raise HistoryClearFailed(f"could not delete {path}: {e.strerror or e}") from e
        self._count_bytes(size)

    def _count_bytes(self, size: int | None) -> None:
        if size:
            with self._lock:
                self._bytes += size

    def _stage(self, kind: str, n: int = 1) -> None:
        """Count n deleted items; publish every `BATCH` so the bar moves without a write per item.

        Items are only staged once the deletion succeeded, and `_flush` runs before any terminal state, so a
        run that dies half-way still reports the files it really removed — never 0.
        """
        if not n:
            return
        with self._lock:
            self._staged[kind] += n
            due = self._staged[kind] >= BATCH
        if due:
            self._flush()

    def _flush(self, *, release: bool = False) -> None:
        with self._lock:
            self._flush_locked(release)

    def _flush_locked(self, release: bool) -> None:
        """Publish the staged counts (each kind only ever goes up — nothing is ever subtracted).

        Called with `_lock` held. While the indexes still have rows, publishing the unit that would complete the
        count is **held back in the batch**: the bar must not read 100 % before the word and meaning indexes are
        empty (checklist §14), and holding it in staging keeps every published `per_kind` number monotonic.
        `release=True` publishes it — once both indexes are clear, and on any terminal state — so a finished or
        failed run reports exactly what it deleted.
        """
        staged = {k: n for k, n in self._staged.items() if n}
        if not staged:
            return
        publish = dict(staged)
        if not release and not self._indexes_clear and self._total:
            projected = {k: min(self._done[k] + publish.get(k, 0), self._targets[k]) for k in KINDS}
            if sum(projected.values()) >= self._total:
                for kind in KINDS:            # hold the unit of the kind that is finishing now
                    if publish.get(kind) and projected[kind] > self._done[kind]:
                        publish[kind] -= 1
                        break
        for kind, n in publish.items():
            if n:
                self._done[kind] = min(self._done[kind] + n, self._targets[kind])
        self._staged = {k: staged.get(k, 0) - publish.get(k, 0) for k in KINDS}
