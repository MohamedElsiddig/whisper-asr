"""Model downloads for the CUDA worker: one at a time, cancellable, into the Hugging Face cache.

The actual fetch is `huggingface_hub.snapshot_download(...)` run in a **child process**, so
`POST /download/cancel` can terminate a slow download without touching the API process. One model may need
more than one repo — Parakeet brings its Silero VAD along — so the child gets the whole list of specs as
JSON and runs them in order (`models.download_specs`); the per-model `allow_patterns` keep a Parakeet
download to the file set its provider will load (the repo holds both, 3.17 GB together).
`HF_HUB_DISABLE_XET=1` keeps the child on the plain HTTP protocol, whose `.incomplete` blobs make
"bytes on disk / total from the Hub" an honest progress bar.

State (same shape as the native worker's):
    {status: idle|running|done|cancelled|failed, model_id, bytes, total, error, started_at, finished_at}
"""
import json
import logging
import os
import shutil
import subprocess
import sys
import threading
from datetime import datetime, timezone

import models

log = logging.getLogger("asr-api.download")

# The child's whole body: the download specs (JSON) and the cache root arrive as argv, so nothing of ours
# is imported there. `models.download_specs()` already carries each repo's `allow_patterns`.
CHILD = (
    "import json, sys\n"
    "from huggingface_hub import snapshot_download\n"
    "specs = json.loads(sys.argv[1])\n"
    "for spec in specs:\n"
    "    snapshot_download(cache_dir=sys.argv[2], **spec)\n"
)


class DownloadNotAllowed(PermissionError):
    """The repo is not in `WHISPER_DOWNLOAD_ALLOWLIST` (HTTP 403)."""


class DownloadBusy(RuntimeError):
    """Another download is already running (HTTP 409)."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def hub_total(repo: str) -> int | None:
    """Download size from the Hub's file metadata; None when the Hub cannot be asked."""
    try:
        from huggingface_hub import HfApi
        info = HfApi().model_info(repo, files_metadata=True)
        return sum((s.size or 0) for s in (info.siblings or [])) or None
    except Exception as exc:  # noqa: BLE001 - offline: the download still runs, just without a total
        log.warning("could not read the size of %s from the Hub: %s", repo, exc)
        return None


class Downloader:
    """Owns the download state. `runner(specs, cache_root) -> (returncode, stderr)` performs one model's
    downloads (`[{"repo_id": ..., "allow_patterns": [...]}, ...]`); it is a child process here and a stub
    in tests."""

    def __init__(self, runner=None):
        self._lock = threading.Lock()
        self._proc: subprocess.Popen | None = None
        self._cancel_requested = False      # set until the download thread stops; blocks a new start
        self._runner = runner or self._download_child
        self._state = {
            "status": "idle", "model_id": None, "bytes": 0, "total": None, "error": None,
            "started_at": None, "finished_at": None,
        }

    # ---------------------------------------------------------------- state
    def snapshot(self) -> dict:
        with self._lock:
            st = dict(self._state)
        if st["status"] == "running" and st["model_id"]:
            st["bytes"] = models.bytes_on_disk(models.repo_dir(st["model_id"]))
        return st

    # ---------------------------------------------------------------- control
    def busy_with(self, model_id: str) -> bool:
        """True while `model_id` is downloading, or while its cancelled child may still be writing.

        A model DELETE checks this (a folder being written into must not be removed); `_cancel_requested`
        covers the window between `cancel()` and the child really stopping, where `status` already reads
        `cancelled` but files are still arriving.
        """
        with self._lock:
            if self._state["model_id"] != model_id:
                return False
            return self._state["status"] == "running" or self._cancel_requested

    def forget(self, model_id: str) -> None:
        """Reset the state after this model's files were deleted, so `/health.download` stops describing
        bytes that are gone (`done`/`failed`/`cancelled` only: a running download is refused by the caller)."""
        with self._lock:
            if self._state["model_id"] != model_id or self._state["status"] == "running":
                return
            self._state.update(status="idle", model_id=None, bytes=0, total=None, error=None,
                               started_at=None, finished_at=None)

    def start(self, model_id: str) -> dict:
        known = models.resolve(model_id)
        if known is None:
            raise models.UnknownModel(f"unknown model: {model_id!r}; known: {', '.join(models.KNOWN)}")
        if not models.downloadable(known):
            # Name every repo the download needs: a Parakeet model also brings its Silero VAD, so "the model
            # is in the list" is not enough and the message has to say what is missing.
            raise DownloadNotAllowed(
                f"model_id not allowed; needs {', '.join(models.download_repos(known))}; "
                f"allowed: {', '.join(models.download_allowlist())}")

        dest = models.repo_dir(known)
        with self._lock:
            if self._state["status"] == "running":
                raise DownloadBusy(f"a download is already running ({self._state['model_id']})")
            if self._cancel_requested:
                # A cancelled download's child may still be starting/writing into the same repo dir.
                raise DownloadBusy("the previous download is still cancelling")
            # Never re-download or touch a model that is already usable.
            if models.present(known):
                size = models.bytes_on_disk(dest)
                self._state.update(status="done", model_id=known, bytes=size, total=size, error=None,
                                   started_at=_now(), finished_at=_now())
                return dict(self._state)
            self._state.update(status="running", model_id=known, bytes=0, total=None, error=None,
                               started_at=_now(), finished_at=None)
        threading.Thread(target=self._run, args=(known,), daemon=True, name="download").start()
        return self.snapshot()

    def cancel(self) -> dict:
        with self._lock:
            if self._state["status"] != "running":
                raise DownloadBusy("no download is running")
            self._state["status"] = "cancelled"
            # `_download_child` may not have registered its process yet; the flag makes it terminate as soon as
            # it does, and keeps a new `start()` out until the download thread has really stopped.
            self._cancel_requested = True
            model_id = self._state["model_id"]
            proc = self._proc
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(10)
            except subprocess.TimeoutExpired:
                proc.kill()
        with self._lock:
            cleaned_by_thread = not self._cancel_requested   # `_run` already removed the partial files
        if not cleaned_by_thread:            # still cancelling, so `start()` is refused: safe to remove here
            self._remove_partial(model_id)
        with self._lock:
            self._state.update(bytes=0, finished_at=_now())
        log.info("download of %s cancelled, partial files removed", model_id)
        return self.snapshot()

    # ---------------------------------------------------------------- internals
    @staticmethod
    def _remove_partial(model_id: str) -> None:
        """Delete a half-downloaded repo folder. A model that is present is never touched."""
        if model_id is None or models.present(model_id):
            return
        dest = models.repo_dir(model_id)
        root = os.path.realpath(models.MODELS_ROOT) + os.sep
        if os.path.realpath(dest).startswith(root):
            shutil.rmtree(dest, ignore_errors=True)

    def _still_running(self) -> bool:
        with self._lock:
            return self._state["status"] == "running"

    @staticmethod
    def _verify(model_id: str) -> list[str]:
        """Pinned files that do not hash to their sha256 (Parakeet); a bad folder is deleted, never kept.

        A model whose files fail the check must not stay on disk looking `present()`, so the folder goes and
        the owner is told to download again. A cancelled download is skipped by the caller.
        """
        try:
            bad = models.verify_sha256(model_id)
        except Exception:  # noqa: BLE001 - an unreadable file is a failed check, not a crashed thread
            log.exception("sha256 check of %s failed", model_id)
            bad = ["unreadable"]
        if bad:
            log.error("download %s: sha256 mismatch on %s; removing those files", model_id, ", ".join(bad))
            Downloader._remove_files(model_id, bad)
        return bad

    @staticmethod
    def _remove_files(model_id: str, names: list[str]) -> None:
        """Delete only the named files (the snapshot link and its blob), never the folder: the good set stays."""
        root = models.repo_dir(model_id)
        folders = [root, *sorted((root / "snapshots").glob("*"))]
        for folder in folders:
            for name in names:
                link = folder / name
                if "/" in name or not (link.is_symlink() or link.is_file()):
                    continue
                try:
                    blob = link.resolve()
                    link.unlink()
                    if blob != link and blob.is_file() and root.resolve() in blob.parents:
                        blob.unlink()          # the cache blob behind the link, so the next download refetches it
                except OSError:
                    log.warning("could not remove %s", link, exc_info=True)

    def _download_child(self, specs: list[dict], cache_root: str) -> tuple[int, str]:
        """Run one model's downloads in a child process (terminable from `cancel`)."""
        env = {**os.environ, "HF_HUB_DISABLE_XET": "1"}
        proc = subprocess.Popen(
            [sys.executable, "-c", CHILD, json.dumps(specs), cache_root],
            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, env=env,
        )
        with self._lock:
            self._proc = proc
            cancelled = self._cancel_requested    # `cancel()` ran before the process was registered
        if cancelled:
            log.info("download %s was cancelled before its process registered; terminating it",
                     ", ".join(spec["repo_id"] for spec in specs))
            proc.terminate()
        try:
            _, err = proc.communicate()
        finally:
            with self._lock:
                self._proc = None
        return proc.returncode, err or ""

    def _run(self, model_id: str) -> None:
        specs = models.download_specs(model_id)
        try:
            # Every repo this model needs counts towards the progress bar's total (the VAD is 2 MB, so in
            # practice this is the ASR repo's figure).
            total = None
            for spec in specs:
                size = hub_total(spec["repo_id"])
                if size:
                    total = (total or 0) + size
            with self._lock:
                if self._state["status"] != "running":
                    return
                self._state["total"] = total
            log.info("download %s (%s) -> %s", model_id, ", ".join(s["repo_id"] for s in specs),
                     models.repo_dir(model_id))
            code, err = self._runner(specs, models.MODELS_ROOT)
            bad = self._verify(model_id) if code == 0 and self._still_running() else []   # hash outside the lock
            with self._lock:
                if self._state["status"] == "cancelled":
                    return
                if bad:
                    self._state.update(status="failed", finished_at=_now(),
                                       error=f"sha256 mismatch, bad files removed: {', '.join(bad)}"[:500])
                elif code == 0 and models.present(model_id):
                    self._state.update(status="done", bytes=models.bytes_on_disk(models.repo_dir(model_id)),
                                       finished_at=_now())
                else:
                    self._state.update(status="failed", finished_at=_now(),
                                       error=(err or f"exit {code}").strip()[-500:])
                log.info("download %s finished: %s", model_id, self._state["status"])
        except Exception as exc:  # network, auth, disk: report it, never take the worker down
            log.exception("download %s failed", model_id)
            with self._lock:
                if self._state["status"] == "running":
                    self._state.update(status="failed", error=f"{type(exc).__name__}: {exc}"[:500],
                                       finished_at=_now())
        finally:
            with self._lock:
                self._proc = None
                cancelling = self._cancel_requested
            if cancelling:
                # The child may have been terminated by `_download_child` and have written after `cancel()`'s
                # own cleanup, so check again before the next download can use the repo dir.
                self._remove_partial(model_id)
            with self._lock:
                self._cancel_requested = False      # only now may `start()` begin a new download
