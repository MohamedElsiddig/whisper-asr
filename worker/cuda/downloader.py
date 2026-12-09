"""Model downloads for the CUDA worker: one at a time, cancellable, into the Hugging Face cache.

The actual fetch is `huggingface_hub.snapshot_download(...)` run in a **child process**, so
`POST /download/cancel` can terminate a slow download without touching the API process. One model may need
more than one repo — Parakeet brings its Silero VAD along — so the child gets the whole list of specs as
JSON and runs them in order (`models.download_specs`); the per-model `allow_patterns` keep a Parakeet
download to the file set its provider will load (the repo holds both, 3.17 GB together).
`HF_HUB_DISABLE_XET=1` keeps the child on the plain HTTP protocol, whose `.incomplete` blobs make
"bytes on disk / total from the Hub" an honest progress bar.

State (the native worker's shape, plus `phase`, `code`, `elapsed_s`):
    {status: idle|running|done|cancelled|failed, model_id, bytes, total, error, started_at, finished_at,
     phase, code, elapsed_s}
`phase` is `downloading`, `verifying` or `converting` while `status` is `running` (#68: a model with a
`models.Source` is hash-checked, converted to CTranslate2 float16 by `ct2convert.py` in a second cancellable
child, and its fp32 source is deleted only after a successful conversion), `failed` keeps the phase it failed in,
and it is null otherwise. `code` names a failure: `download_failed`, `checksum_mismatch` (everything removed) or
`conversion_failed` (the verified download is **kept**: `POST /download/convert` converts it again); null otherwise.
`elapsed_s` is the conversion's running time in whole seconds (live while `converting`, final afterwards), else null.
Cancelling while `converting` also keeps the verified download.
"""
import json
import logging
import os
import shutil
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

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


class NothingToConvert(RuntimeError):
    """`POST /download/convert` for a model with no kept source download (HTTP 409 `no_source`)."""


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

    def __init__(self, runner=None, converter=None):
        self._lock = threading.Lock()
        self._proc: subprocess.Popen | None = None
        self._cancel_requested = False      # set until the download thread stops; blocks a new start
        self._runner = runner or self._download_child
        self._converter = converter or self._convert_child     # `(model_id) -> (returncode, stderr)`
        self._state = {
            "status": "idle", "model_id": None, "bytes": 0, "total": None, "error": None,
            "started_at": None, "finished_at": None, "phase": None, "code": None, "elapsed_s": None,
        }
        self._convert_t0: float | None = None          # monotonic start of the conversion phase
        self._cancel_keep_source = False               # a cancel during `converting` keeps the verified download

    # ---------------------------------------------------------------- state
    def snapshot(self) -> dict:
        with self._lock:
            st = dict(self._state)
        if st["status"] == "running" and st["model_id"]:
            st["bytes"] = models.bytes_on_disk(models.repo_dir(st["model_id"]))
            if st["phase"] == "converting" and self._convert_t0 is not None:
                st["elapsed_s"] = int(time.monotonic() - self._convert_t0)
            if st["phase"] in ("verifying", "converting") and st["total"]:
                st["bytes"] = st["total"]       # the download is complete; the bar must not run past 100%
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
                               started_at=None, finished_at=None, phase=None, code=None, elapsed_s=None)

    def start(self, model_id: str, convert_only: bool = False) -> dict:
        """Start a download (and, for a model with a `Source`, its conversion). `convert_only` (`POST /download/convert`)
        skips the download: it re-checks and converts the kept source, and raises `NothingToConvert` without one."""
        known = models.resolve(model_id)
        if known is None:
            raise models.UnknownModel(f"unknown model: {model_id!r}; known: {', '.join(models.KNOWN)}")
        if convert_only and not models.source_convertible(known) and not models.present(known):
            raise NothingToConvert(f"no downloaded checkpoint of {known} to convert; download it first")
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
                                   started_at=_now(), finished_at=_now(), phase=None, code=None, elapsed_s=None)
                return dict(self._state)
            self._state.update(status="running", model_id=known, bytes=0, total=None, error=None,
                               started_at=_now(), finished_at=None, phase="verifying" if convert_only else "downloading",
                               code=None, elapsed_s=None)
            self._convert_t0 = None
            self._cancel_keep_source = False
        threading.Thread(target=self._run, args=(known, convert_only), daemon=True, name="download").start()
        return self.snapshot()

    def cancel(self) -> dict:
        with self._lock:
            if self._state["status"] != "running":
                raise DownloadBusy("no download is running")
            self._state["status"] = "cancelled"
            # `_download_child` may not have registered its process yet; the flag makes it terminate as soon as
            # it does, and keeps a new `start()` out until the download thread has really stopped.
            self._cancel_requested = True
            # Verifying (a convert retry, or the check right after the download) and converting keep the source: the
            # retry hashes it again before converting, so keeping it is never unsafe (owner: "Cancel keeps the download").
            self._cancel_keep_source = self._state["phase"] in ("verifying", "converting")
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
            self._remove_partial(model_id, keep_source=self._cancel_keep_source)
        with self._lock:
            kept = self._cancel_keep_source and models.source_convertible(model_id)
            self._state.update(bytes=models.bytes_on_disk(models.repo_dir(model_id)) if kept else 0,
                               finished_at=_now(), phase=None, code=None, elapsed_s=None)
        log.info("download of %s cancelled, %s", model_id,
                 "the verified download is kept" if kept else "partial files removed")
        return self.snapshot()

    # ---------------------------------------------------------------- internals
    @staticmethod
    def _remove_partial(model_id: str, keep_source: bool = False) -> None:
        """Delete a half-downloaded repo folder. A model that is present is never touched. `keep_source` (a conversion
        was cancelled or failed) removes only the conversion's own folders and keeps the verified download."""
        if model_id is None or models.present(model_id):
            return
        dest = models.repo_dir(model_id)
        root = os.path.realpath(models.MODELS_ROOT) + os.sep
        if not os.path.realpath(dest).startswith(root):
            return
        if keep_source and models.source(model_id) is not None:
            for name in (models.CONVERTING_DIR, models.STAGE_DIR, models.CONVERTED_DIR):
                shutil.rmtree(dest / name, ignore_errors=True)
            return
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
            if models.source(model_id) is not None:
                Downloader._remove_partial(model_id)       # nothing of an unverified checkpoint stays on disk
        return bad

    @staticmethod
    def _remove_files(model_id: str, names: list[str]) -> None:
        """Delete only the named files (the snapshot link and its blob), never the folder: the good set stays."""
        roots = [models.repo_dir(model_id)]
        if models.engine(model_id) == "cohere":        # its Silero VAD lives in another cache repo
            roots.append(Path(models.MODELS_ROOT) / f"models--{models.COHERE_VAD_REPO.replace('/', '--')}")
        for root in roots:
            for folder in [root, *sorted((root / "snapshots").glob("*"))]:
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
        return self._run_child([sys.executable, "-c", CHILD, json.dumps(specs), cache_root], env,
                               ", ".join(spec["repo_id"] for spec in specs))

    def _convert_child(self, model_id: str) -> tuple[int, str]:
        """Run `ct2convert.py` for a model with a `Source` on the CPU, in a child process (terminable)."""
        src = models.source(model_id)
        snap = models.source_snapshot(model_id)
        if snap is None:
            return 1, f"the downloaded checkpoint is missing (revision {src.revision})"
        meta = {"repo": models.repo(model_id), "revision": src.revision, "source_sha256": src.sha256,
                "quantization": src.quantization}
        env = {**os.environ, "CUDA_VISIBLE_DEVICES": ""}       # the card stays free for the loaded model
        return self._run_child([sys.executable, str(Path(__file__).with_name("ct2convert.py")), str(snap),
                                str(models.repo_dir(model_id)), json.dumps(meta)], env, model_id)

    def _run_child(self, argv: list[str], env: dict, what: str) -> tuple[int, str]:
        proc = subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, env=env)
        with self._lock:
            self._proc = proc
            cancelled = self._cancel_requested    # `cancel()` ran before the process was registered
        if cancelled:
            log.info("%s was cancelled before its process registered; terminating it", what)
            proc.terminate()
        try:
            _, err = proc.communicate()
        finally:
            with self._lock:
                self._proc = None
        return proc.returncode, err or ""

    def _set_phase(self, phase: str) -> None:
        with self._lock:
            if self._state["status"] == "running":
                self._state["phase"] = phase

    def _convert(self, model_id: str) -> tuple[int, str]:
        """The `converting` phase: the child converts, then the fp32 source is deleted. A failed conversion removes
        only its own partial folders and **keeps the verified download** (`POST /download/convert` converts it again);
        a cancelled one is cleaned by `_run`'s `finally`, also keeping the download."""
        self._convert_t0 = time.monotonic()
        self._set_phase("converting")
        log.info("convert %s to CTranslate2 %s on the CPU", model_id, models.source(model_id).quantization)
        code, err = self._converter(model_id)
        with self._lock:
            self._state["elapsed_s"] = int(time.monotonic() - self._convert_t0)
            self._convert_t0 = None
        if not self._still_running():
            if code == 0 and models.present(model_id):          # the converter finished before the cancel landed
                models.drop_source(model_id)
            return code, err
        if code == 0 and models.present(model_id):
            freed = models.drop_source(model_id)
            log.info("convert %s done; the fp32 source (%d MB) was deleted", model_id, freed // 1_000_000)
            return 0, ""
        self._remove_partial(model_id, keep_source=True)
        return code or 1, (err or "the converted model is incomplete").strip()

    def _run(self, model_id: str, convert_only: bool = False) -> None:
        specs = models.download_specs(model_id)
        try:
            # Every repo this model needs counts towards the progress bar's total (the VAD is 2 MB, so in
            # practice this is the ASR repo's figure).
            total = None
            if models.engine(model_id) == "cohere" and not convert_only:
                total = models.size_bytes(model_id)       # the Hub repos hold other quantisations: only 2 files are fetched
            else:
                for spec in ([] if convert_only else specs):
                    size = hub_total(spec["repo_id"])
                    if size:
                        total = (total or 0) + size
            with self._lock:
                if self._state["status"] != "running":
                    return
                self._state["total"] = total
            if convert_only:
                total = models.bytes_on_disk(models.repo_dir(model_id))     # the kept download: the bar's total
                with self._lock:
                    self._state["total"] = total
                log.info("convert-only %s from the kept download in %s", model_id, models.repo_dir(model_id))
            else:
                log.info("download %s (%s) -> %s", model_id, ", ".join(s["repo_id"] for s in specs),
                         models.repo_dir(model_id))
            code, err = (0, "") if convert_only else self._runner(specs, models.MODELS_ROOT)
            if code == 0 and self._still_running() and models.source(model_id) is not None:
                self._set_phase("verifying")
            bad = self._verify(model_id) if code == 0 and self._still_running() else []   # hash outside the lock
            if code == 0 and not bad and self._still_running() and models.source(model_id) is not None:
                code, err = self._convert(model_id)
            with self._lock:
                if self._state["status"] == "cancelled":
                    return
                if bad:
                    self._state.update(status="failed", finished_at=_now(), code="checksum_mismatch",
                                       error=f"sha256 mismatch, bad files removed: {', '.join(bad)}"[:500])
                elif code == 0 and models.present(model_id):
                    self._state.update(status="done", bytes=models.bytes_on_disk(models.repo_dir(model_id)),
                                       finished_at=_now(), phase=None, code=None)
                else:
                    failed = "conversion_failed" if self._state["phase"] == "converting" else "download_failed"
                    self._state.update(status="failed", finished_at=_now(), code=failed,
                                       error=(err or f"exit {code}").strip()[-500:])
                log.info("download %s finished: %s", model_id, self._state["status"])
        except Exception as exc:  # network, auth, disk: report it, never take the worker down
            log.exception("download %s failed", model_id)
            with self._lock:
                if self._state["status"] == "running":
                    self._state.update(status="failed", error=f"{type(exc).__name__}: {exc}"[:500],
                                       finished_at=_now(),
                                       code="conversion_failed" if self._state["phase"] == "converting"
                                       else "download_failed")
        finally:
            with self._lock:
                self._proc = None
                cancelling = self._cancel_requested
            if cancelling:
                # The child may have been terminated by `_download_child` and have written after `cancel()`'s
                # own cleanup, so check again before the next download can use the repo dir.
                self._remove_partial(model_id, keep_source=self._cancel_keep_source)
            with self._lock:
                self._cancel_requested = False      # only now may `start()` begin a new download
