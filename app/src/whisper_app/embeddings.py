"""P3.8 S7: local meaning search — paragraph embeddings, built and searched on this machine.

The index answers "when will we start hiring" when nobody said *hiring*. It runs **on the CPU inside the app
container** (never on the GPU worker, where a second model would evict Whisper — P3.8 plan, owner decision D1),
behind `search_semantic` (off by default) and the model is baked into the app image at build time, so a running
container never reaches the network for it.

Why paragraphs and not lines: a single Whisper line ("Yeah, exactly.") carries almost no meaning on its own, so
consecutive **kept** segments are grouped into one window that ends at a real pause (>= 2 s), at a speaker change
(two-channel jobs) or at the 90 s cap. `paragraphs()` is a pure function over the stored segments, so the windows
can be tested without a model.

Storage is one row per window in `embeddings` (see `db.SCHEMA`): the text, its timestamps, the model name and the
L2-normalised float32 vector as a BLOB. Cosine similarity is then a dot product. Only kept (unfiltered) lines are
embedded: the word index keeps hidden lines behind `include_filtered`, but meaning search answers "what was said",
and a paragraph stitched from hidden filler would be noise. A refilter therefore rebuilds the job's windows, which
the existing `SearchIndex` hooks already trigger.

Everything is optional at runtime: when `search_semantic` is off, `index_job` is a no-op and search answers from
words only. When the model cannot be loaded (a build without network), the build records `error` and search keeps
serving word hits — it never fails a request.
"""
import asyncio
import contextlib
import heapq
import logging
import os
import threading
import time

import numpy as np

from .db import Database
from .events import current_origin
from .ids import now_iso
from .jobs import JobStore

log = logging.getLogger(__name__)

# The embedding model. 384 dimensions, multilingual (Arabic + English), ONNX through fastembed, ~240 MB in the
# image cache (downloaded once in `app/Dockerfile`). `intfloat/multilingual-e5-small` from the S7 brief is **not**
# in fastembed's supported-model list (0.9.0 ships e5-large only, 2.2 GB); this MiniLM is the model fastembed
# does ship at the same shape — multilingual, 384 dims, small enough to bake. Swapping it is one entry here.
DEFAULT_MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
# Exactly one model ships in the image, so `search_embed_model` has one legal value today and the switch in
# `Services.update_settings` (forget the loaded model) has nothing to do until a second entry is added here —
# then it becomes reachable and the status reports 0 chunks until the console rebuilds.
ALLOWED_MODELS = {DEFAULT_MODEL: 384}

GAP_SEC = 2.0                 # a pause this long ends a paragraph (the design's "gap >= 2 s")
MAX_WINDOW_SEC = 90.0         # a window never spans more than this, even without a pause
BATCH = 32                    # texts per embedder call (the brief's 32; also the progress granularity)
READ_BATCH = 2048             # rows scored per numpy batch while searching (bounded memory)
MEANING_MIN_SCORE = 0.2       # below this a window is not a match (tuned on this model: unrelated ~0.05-0.15,
                              # a real paraphrase 0.25-0.55, so a floor of 0.2 keeps the Arabic hits)
MAX_MEANING_JOBS = 200        # candidate recordings per search (the page order comes from their best window)
MAX_SNIPPET_CHARS = 400       # a 90 s window is long; the console clamps to two lines

# The model cache is baked at this path by app/Dockerfile (FASTEMBED_CACHE_PATH is fastembed's own variable).
CACHE_DIR = os.environ.get("FASTEMBED_CACHE_PATH") or "/models/fastembed"

_INSERT = ("INSERT INTO embeddings(job_id, chunk, idx, start, \"end\", text, model, dim, vec)"
           " VALUES(?,?,?,?,?,?,?,?,?)")


class EmbedError(Exception):
    """The embedder cannot run (not installed in this image, model files missing, inference failed)."""


class ModelUnavailable(EmbedError):
    """The model itself cannot be loaded — a build must stop, every job would fail the same way."""


# ---------------------------------------------------------------- windows
def paragraphs(segments: list[dict], *, gap: float = GAP_SEC, max_sec: float = MAX_WINDOW_SEC) -> list[dict]:
    """Group stored segments into paragraph windows: {idx, start, end, text}.

    A window closes before the segment that would make it longer than `max_sec` (so no window exceeds the
    cap), at a pause of `gap` seconds or more, or when the speaker changes. `idx` is the first segment's
    stored index — a stable key within the recording (the console keys a hit by it).
    """
    out: list[dict] = []
    cur: dict | None = None
    for s in segments:
        text = " ".join((s.get("text") or "").split())
        if not text:
            continue                                  # Whisper's empty lines carry no meaning
        start = float(s["start"])
        end = float(s.get("end") or start)
        speaker = s.get("speaker_key") or s.get("speaker")      # P4: a diarized change of speaker closes a window
        if cur is not None:
            pause = start - cur["end"]
            too_long = end - cur["start"] > max_sec
            other_speaker = speaker is not None and cur["speaker"] is not None and speaker != cur["speaker"]
            if pause >= gap or too_long or other_speaker:
                out.append(cur)
                cur = None
        if cur is None:
            cur = {"idx": int(s.get("idx") or 0), "start": start, "end": end, "speaker": speaker, "parts": [text]}
        else:
            cur["end"] = max(cur["end"], end)
            cur["parts"].append(text)
            cur["speaker"] = cur["speaker"] or speaker
    if cur is not None:
        out.append(cur)
    return [{"idx": c["idx"], "start": c["start"], "end": c["end"], "text": " ".join(c["parts"])} for c in out]


def _unit(vec) -> np.ndarray:
    """L2-normalised float32 (cosine similarity becomes a dot product; a zero vector stays zero)."""
    a = np.asarray(vec, dtype=np.float32)
    n = float(np.linalg.norm(a))
    return a / n if n else a


# ---------------------------------------------------------------- the embedder
class FastEmbedder:
    """fastembed/ONNX wrapper: `passages()` indexes, `query()` searches. CPU only, no network at runtime.

    `query_embed`/`passage_embed` are used rather than plain `embed` so fastembed applies whatever prefix the
    model's own config asks for (the e5 convention `query:`/`passage:` when it is an e5 model; none for the
    MiniLM we bake, which is a symmetric bi-encoder and is trained without prefixes).

    A failure to **load** the model raises `ModelUnavailable` (a build stops); a failure while embedding a
    batch raises `EmbedError` (one job is skipped). The model is baked into the image and the container runs
    with `HF_HUB_OFFLINE=1` (app/Dockerfile), so a cold cache fails here instead of quietly downloading ~240 MB.
    """

    def __init__(self, model: str = DEFAULT_MODEL, cache_dir: str | None = None):
        self.model = model
        self.dim = ALLOWED_MODELS.get(model, ALLOWED_MODELS[DEFAULT_MODEL])
        self.cache_dir = cache_dir or CACHE_DIR
        try:
            from fastembed import TextEmbedding
        except ImportError as e:                      # a build without the embedding extra
            raise ModelUnavailable("the local embedding model is not installed in this image") from e
        try:
            self._impl = TextEmbedding(model_name=model, cache_dir=self.cache_dir)
        except Exception as e:                        # noqa: BLE001 - onnxruntime raises its own types
            raise ModelUnavailable(f"the local embedding model could not be loaded: {e}") from e

    def passages(self, texts: list[str]) -> np.ndarray:
        try:
            return np.vstack([_unit(v) for v in self._impl.passage_embed(texts, batch_size=BATCH)])
        except Exception as e:                        # noqa: BLE001
            raise EmbedError(f"the local embedding model failed: {e}") from e

    def query(self, text: str) -> np.ndarray:
        try:
            return _unit(next(iter(self._impl.query_embed([text]))))
        except Exception as e:                        # noqa: BLE001
            raise EmbedError(f"the local embedding model failed: {e}") from e


# ---------------------------------------------------------------- the index
class EmbeddingIndex:
    """Paragraph vectors in SQLite, built by one background task, searched with numpy.

    `settings_fn()` returns the runtime settings (`search_semantic`, `search_embed_model`), the same dict the
    rest of the app reads, so enabling the mode needs no restart. `embedder_factory(model)` is injectable: the
    tests pass a fake and never touch the model or the network.
    """

    def __init__(self, db: Database, store: JobStore, settings_fn, embedder_factory=None):
        self.db = db
        self.store = store
        self.settings_fn = settings_fn
        self.embedder_factory = embedder_factory or FastEmbedder
        self.error: str | None = None
        self._embedder = None
        self._embedder_model: str | None = None
        self._embedder_lock = threading.Lock()
        self._infer = threading.Lock()           # one inference at a time (see `_embed`)
        self._cancel = threading.Event()
        self._task: asyncio.Task | None = None
        self._pending_full = False                    # a rebuild asked for while a build is running
        self._work = threading.Lock()                 # held by a build's worker thread (stop waits on it)
        self._done = 0
        self._total = 0
        self._model_bytes_cache: int | None = None
        self.change_fn = None                         # #69: (topic) -> the console's change feed

    def _changed(self) -> None:
        if self.change_fn is not None:
            self.change_fn("search_index")

    # --- settings ---
    @property
    def enabled(self) -> bool:
        return bool((self.settings_fn() or {}).get("search_semantic", False))

    @property
    def model(self) -> str:
        name = (self.settings_fn() or {}).get("search_embed_model") or DEFAULT_MODEL
        return name if name in ALLOWED_MODELS else DEFAULT_MODEL

    @property
    def dim(self) -> int:
        return ALLOWED_MODELS[self.model]

    @property
    def building(self) -> bool:
        return self._task is not None and not self._task.done()

    def state(self, st: dict | None = None) -> str:
        """The console's index state (design #41c): none | building | ready | error."""
        st = st or self.status()
        if st["building"]:
            return "building"
        if st["error"]:
            return "error"
        return "ready" if st["chunks"] else "none"

    def supported(self, model: str) -> bool:
        return model in ALLOWED_MODELS

    def embedder(self):
        """The cached embedder for the configured model (built once, in a thread; raises EmbedError)."""
        model = self.model
        with self._embedder_lock:
            if self._embedder is None or self._embedder_model != model:
                self._embedder = self.embedder_factory(model)
                self._embedder_model = model
            return self._embedder

    def forget_embedder(self) -> None:
        """Drop the loaded model (a model change, or the phone's memory pressure after a build)."""
        with self._embedder_lock:
            self._embedder = None
            self._embedder_model = None

    def _embed(self, method: str, arg):
        """Run one inference under a lock: a build and a search can overlap (two threads, one ONNX session and
        one tokenizer), and fastembed makes no thread-safety promise. Each call is a few milliseconds."""
        with self._infer:
            return getattr(self.embedder(), method)(arg)

    # --- write ---
    def index_job(self, job_id: str) -> int:
        """Embed one job's paragraphs and replace its rows. Returns the window count (0 when the mode is off).

        Kept segments only (see the module docstring); a job whose lines are all filtered clears its rows and
        still gets `embed_indexed_at`, so the boot backfill does not retry it forever.
        """
        if not self.enabled:
            return 0
        windows = paragraphs(self.store.segments(job_id))
        model, dim = self.model, self.dim
        vecs = self._embed("passages", [w["text"] for w in windows]) if windows else np.zeros((0, dim),
                                                                                             np.float32)
        if len(vecs) != len(windows) or (windows and vecs.shape[1] != dim):
            raise EmbedError("the embedder returned the wrong number or shape of vectors")
        stmts: list[tuple[str, tuple]] = [("DELETE FROM embeddings WHERE job_id=?", (job_id,))]
        stmts += [(_INSERT, (job_id, i, w["idx"], w["start"], w["end"], w["text"], model, dim,
                             np.asarray(vecs[i], dtype=np.float32).tobytes()))
                  for i, w in enumerate(windows)]
        stmts.append(("UPDATE jobs SET embed_indexed_at=? WHERE id=?", (now_iso(), job_id)))
        self.db.transaction(stmts)
        return len(windows)

    def delete_job(self, job_id: str) -> None:
        """Drop a job's vectors (delete, retention, a compare run folded into a variant). Never gated."""
        self.db.execute("DELETE FROM embeddings WHERE job_id=?", (job_id,))

    def _purge_orphans(self) -> int:
        cur = self.db.execute("DELETE FROM embeddings WHERE job_id NOT IN (SELECT id FROM jobs)")
        if cur.rowcount:
            log.info("embeddings: removed %d row(s) for deleted jobs", cur.rowcount)
        return cur.rowcount

    def delete_all(self) -> int:
        """Delete the whole index (the console's "Delete index"). A running build is stopped first.

        One transaction: the vectors and every job's `embed_indexed_at` go together, so the backfill can never
        see "no vectors but already indexed" (which would leave the index empty for good).
        """
        self._cancel.set()
        self.forget_embedder()                        # give the model's memory back
        with self.db.locked():
            row = self.db.one("SELECT COUNT(*) AS n FROM embeddings")
            self.db.transaction([("DELETE FROM embeddings", ()),
                                 ("UPDATE jobs SET embed_indexed_at=NULL", ())])
        self.error = None
        self._done = self._total = 0
        return row["n"] if row else 0

    # --- build ---
    def start(self, *, full: bool = False) -> bool:
        """Start the background build (incremental by default). False when the mode is off.

        A request that lands while a build is running is **queued** when it is a full rebuild (the drawer's
        `Rebuild index` must end in a fresh index) and ignored otherwise; the same idea as the word index's
        reindex queue.
        """
        if not self.enabled:
            return False
        if self.building:
            if full:
                self._pending_full = True
                return True
            return False
        self._task = asyncio.create_task(self._build(full=full), name="embed-build")
        self._task.add_done_callback(self._after_build)
        return True

    def _after_build(self, _task: asyncio.Task) -> None:
        """A rebuild asked for while this build was running starts now (never a silent no-op)."""
        if self._pending_full and self.enabled:
            self._pending_full = False
            self.start(full=True)

    def stop_build(self) -> bool:
        """Ask a running build to stop after the batch in flight. True when there was one."""
        if not self.building:
            self._pending_full = False
            return False
        self._cancel.set()
        self._pending_full = False
        return True

    async def drain(self, timeout: float = 30.0) -> bool:
        """Wait for the batch in flight to finish. False on timeout (a thread cannot be interrupted)."""
        deadline = time.monotonic() + timeout
        while self._work.locked() and time.monotonic() < deadline:
            await asyncio.sleep(0.05)
        return not self._work.locked()

    async def close(self) -> None:
        """Stop the build and wait for the batch in flight (a thread cannot be interrupted, and the DB is about
        to close underneath it)."""
        self._cancel.set()
        self._pending_full = False
        task = self._task
        if task is not None and not task.done():
            task.cancel()
            with contextlib.suppress(BaseException):
                await task
        self._task = None
        await self.drain()

    def _guarded(self, fn, *args):
        """Run a DB/model step in a worker thread while holding `_work`, so `close()` and `drain()` can wait for
        it — a lock held around the `await` would be released by the cancellation while the thread is still
        writing (or reading a DB that is about to close)."""
        with self._work:
            return fn(*args)

    def _todo(self, full: bool) -> list[str]:
        sql = "SELECT id FROM jobs WHERE status='done'"
        params: list = []
        if not full:
            # missing, behind a newer transcript (refilter/variant/edit), or rows built with another model
            sql += (" AND (embed_indexed_at IS NULL"
                    " OR (finished_at IS NOT NULL AND embed_indexed_at < finished_at)"
                    " OR EXISTS (SELECT 1 FROM embeddings e WHERE e.job_id=jobs.id AND e.model<>?))")
            params.append(self.model)
        return [r["id"] for r in self.db.all(sql + " ORDER BY created_at", params)]

    async def _build(self, *, full: bool) -> None:
        current_origin.set(None)                      # #69: started inside a request; the build's changes are nobody's
        self._cancel.clear()
        self.error = None
        self._changed()                               # building (the rows' own writes keep it moving)
        try:
            await self._build_jobs(full=full)
        finally:
            self._changed()                           # ready, stopped or failed

    async def _build_jobs(self, *, full: bool) -> None:
        try:
            await asyncio.to_thread(self._guarded, self._purge_orphans)
            ids = await asyncio.to_thread(self._guarded, self._todo, full)
            self._total, self._done = len(ids), 0
            for job_id in ids:
                if self._cancel.is_set():
                    log.info("embeddings: build stopped after %d of %d job(s)", self._done, self._total)
                    break
                try:
                    await asyncio.to_thread(self._guarded, self.index_job, job_id)
                except ModelUnavailable:
                    raise                             # the model itself: every job would fail
                except EmbedError as e:
                    # one job's text/vector failed — log it, count it, keep the rest of the archive going
                    log.warning("embeddings: %s was left unindexed: %s", job_id, e)
                except Exception:                     # noqa: BLE001 - one bad job must not stop the build
                    log.exception("embeddings: indexing %s failed", job_id)
                self._done += 1
                await asyncio.sleep(0)                # let the API serve between jobs
            else:
                log.info("embeddings: indexed %d job(s)%s", len(ids), " (full rebuild)" if full else "")
        except ModelUnavailable as e:
            self.error = str(e)
            log.error("embeddings: build failed: %s", e)
        except asyncio.CancelledError:
            raise
        except Exception as e:                        # noqa: BLE001 - surfaced in /api/search/status
            self.error = f"the index could not be built: {e}"
            log.exception("embeddings: build crashed")

    # --- read ---
    def _model_bytes(self) -> int | None:
        """The baked model's size on disk (the drawer's "… MB on disk"), walked once and cached.

        Symlinks are skipped: fastembed's cache keeps one real blob per file and links to it from the
        snapshot, so following them would count the model three times.
        """
        if self._model_bytes_cache is None:
            total = 0
            for root, _dirs, files in os.walk(CACHE_DIR):
                for name in files:
                    path = os.path.join(root, name)
                    if os.path.islink(path):
                        continue
                    try:
                        total += os.path.getsize(path)
                    except OSError:
                        pass
            self._model_bytes_cache = total or None
        return self._model_bytes_cache

    def status(self) -> dict:
        """What /api/search/status.meaning reports: coverage, size and the running build's progress.

        `jobs`/`chunks`/`size_bytes`/`building` are the contract's names; `recordings`/`paragraphs`/`bytes`/
        `done`/`total`/`progress` are the same numbers under the console's names (`web/src/lib/localIndex.ts`),
        so both readers get one answer.
        """
        model = self.model
        row = self.db.one("SELECT COUNT(DISTINCT e.job_id) AS jobs, COUNT(*) AS chunks,"
                          " COALESCE(SUM(LENGTH(e.vec) + LENGTH(CAST(e.text AS BLOB))), 0) AS bytes"
                          " FROM embeddings e JOIN jobs j ON j.id=e.job_id WHERE e.model=?", (model,))
        last = self.db.one("SELECT MAX(embed_indexed_at) AS at FROM jobs WHERE embed_indexed_at IS NOT NULL")
        jobs = row["jobs"] if row else 0
        chunks = row["chunks"] if row else 0
        size = row["bytes"] if row else 0
        building = {"done": self._done, "total": self._total} if self.building else None
        done, total = (self._done, self._total) if building else (jobs, jobs)
        return {"enabled": self.enabled, "model": model,
                "jobs": jobs, "chunks": chunks, "size_bytes": size,
                "recordings": jobs, "paragraphs": chunks, "bytes": size,
                "done": done, "total": total, "progress": round(done / total, 4) if total else 0.0,
                "model_bytes": self._model_bytes(), "eta_sec": None,
                "built_at": last["at"] if last else None,
                "building": building,
                "error": self.error}

    def candidates(self, *, q: str, language: str | None = None, since: str | None = None,
                   job_id: str | None = None, per_job: int = 3, min_score: float = MEANING_MIN_SCORE,
                   max_jobs: int = MAX_MEANING_JOBS) -> tuple[list[dict], int]:
        """Score every paragraph with the query vector: (recordings best first, how many windows matched).

        Each recording keeps its `per_job` best windows; recordings are ordered by their best window. Rows are
        read and scored in batches of `READ_BATCH`, so a large archive never materialises every vector at once
        (2048 x 384 floats = 3 MB per batch). The second value is the exact number of windows at or above
        `min_score` — the console's "· N by meaning".
        """
        vec = np.asarray(self._embed("query", q), dtype=np.float32)
        dim = self.dim
        where = ["j.status='done'", "e.model=?", "e.dim=?"]
        params: list = [self.model, dim]
        if language:
            where.append("(j.language_detected=? OR j.language_req=?)")
            params += [language, language]
        if since:
            where.append("j.created_at>=?")
            params.append(since)
        if job_id:
            where.append("e.job_id=?")
            params.append(job_id)
        sql = ("SELECT e.job_id, e.chunk, e.idx, e.start, e.\"end\", e.text, e.vec FROM embeddings e"
               " JOIN jobs j ON j.id=e.job_id WHERE " + " AND ".join(where) +
               " ORDER BY e.job_id, e.chunk LIMIT ? OFFSET ?")
        best: dict[str, list] = {}
        matched = 0
        offset = 0
        while True:
            rows = self.db.all(sql, [*params, READ_BATCH, offset])
            if not rows:
                break
            mat = np.vstack([np.frombuffer(r["vec"], dtype=np.float32) for r in rows])
            if mat.shape[1] != vec.shape[0]:
                raise EmbedError("the index was built with a different vector size")
            scores = mat @ vec
            for r, score in zip(rows, scores):
                score = float(score)
                if score < min_score:
                    continue
                matched += 1
                heap = best.setdefault(r["job_id"], [])
                item = (score, -r["chunk"], r["chunk"], r["idx"], r["start"], r["end"], r["text"])
                if len(heap) < per_job:
                    heapq.heappush(heap, item)
                elif item > heap[0]:
                    heapq.heapreplace(heap, item)
            offset += len(rows)
        out = [{"job_id": jid, "best": max(h[0] for h in heap),
                "hits": [{"chunk": h[2], "idx": h[3], "start": h[4], "end": h[5], "text": h[6], "score": h[0]}
                         for h in sorted(heap, reverse=True)]}
               for jid, heap in best.items()]
        out.sort(key=lambda r: (-r["best"], r["job_id"]))
        return out[:max_jobs], matched
