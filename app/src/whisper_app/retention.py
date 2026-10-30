"""Retention: three independent windows (days; None = keep forever).

  audio_retention_days       audio of finished jobs (0 = right after transcription; the runner does that)
  transcript_retention_days  the whole job: segments, audio and the app's copies of documents
  document_retention_days    generated files in /data/docs only; documents.status goes back to "none"

Never touches OUTPUT_DIR (~/Downloads/whisper-asr, the owner's folder) or MCP source paths: only files
under the data directory are ever removed (see `safe_remove`).
"""
import asyncio
import json
import logging
import os
import shutil
from collections.abc import Collection
from datetime import datetime, timedelta, timezone

from .jobs import JobStore

log = logging.getLogger(__name__)
SWEEP_SEC = 3600
WINDOWS = ("audio_retention_days", "transcript_retention_days", "document_retention_days")
WINDOW_OF = {"audio": WINDOWS[0], "transcripts": WINDOWS[1], "documents": WINDOWS[2]}
_TERMINAL = "status IN ('done','failed','cancelled')"


def _cutoff(now: datetime, days: int) -> str:
    return (now - timedelta(days=days)).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def safe_remove(path: str | None, data_dir: str) -> None:
    """Remove a file or folder only if it lies inside the data directory."""
    if not path:
        return
    root = os.path.realpath(data_dir).rstrip("/") + "/"
    real = os.path.realpath(path)
    if not real.startswith(root):
        log.error("retention refused to delete outside %s: %s", data_dir, path)
        return
    if os.path.isdir(real):
        shutil.rmtree(real, ignore_errors=True)
    else:
        try:
            os.remove(real)
        except FileNotFoundError:
            pass


def plan(store: JobStore, windows: dict, now: datetime | None = None,
         skip: Collection[str] = ()) -> dict[str, list[str]]:
    """Job ids each window would act on now. A job deleted as a transcript isn't counted again. `skip`: jobs in use
    (a dictation translation holding its take's audio, `JobRunner.held_ids`) — left for the next sweep."""
    now = now or datetime.now(timezone.utc)
    a, t, d = (windows.get(k) for k in WINDOWS)
    out = {"transcripts": [], "audio": [], "documents": []}
    if t is not None:
        out["transcripts"] = [r["id"] for r in store.db.all(
            f"SELECT id FROM jobs WHERE {_TERMINAL} AND COALESCE(finished_at, created_at)<=?", (_cutoff(now, t),))]
    out["transcripts"] = [i for i in out["transcripts"] if i not in skip]
    gone = set(out["transcripts"]) | set(skip)
    if a is not None:
        out["audio"] = [r["id"] for r in store.db.all(
            f"SELECT id FROM jobs WHERE {_TERMINAL} AND audio_available=1 AND COALESCE(finished_at, created_at)<=?",
            (_cutoff(now, a),)) if r["id"] not in gone]
    if d is not None:
        out["documents"] = [r["id"] for r in store.db.all(
            "SELECT id FROM jobs WHERE docs_files!='[]' AND docs_status!='running'"
            " AND COALESCE(docs_at, finished_at, created_at)<=?", (_cutoff(now, d),)) if r["id"] not in gone]
    return out


def sweep(store: JobStore, windows: dict, *, data_dir: str, delete_job, publish,
          now: datetime | None = None, skip: Collection[str] = ()) -> dict[str, list[str]]:
    """Apply `plan`. `delete_job(id)` removes a whole job; `publish(id)` announces a changed job."""
    p = plan(store, windows, now, skip)
    for job_id in p["transcripts"]:
        delete_job(job_id)
    for job_id in p["audio"]:
        r = store.row(job_id)
        if r:
            safe_remove(r["audio_path"], data_dir)
            store.update(job_id, audio_available=0)
            publish(job_id)
    for job_id in p["documents"]:
        safe_remove(os.path.join(data_dir, "docs", job_id), data_dir)
        store.update(job_id, docs_files=json.dumps([]), docs_status="none", docs_error=None, docs_type=None)
        publish(job_id)
    for kind, ids in p.items():
        if ids:
            log.info("retention: deleted %s of %d job(s) (%s=%s)", kind, len(ids), WINDOW_OF[kind],
                     windows.get(WINDOW_OF[kind]))
    return p


async def run_forever(sweep_now) -> None:
    while True:
        try:
            sweep_now()
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("retention sweep failed")
        await asyncio.sleep(SWEEP_SEC)
