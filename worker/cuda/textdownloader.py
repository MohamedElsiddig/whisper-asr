"""Downloads for the built-in text model's GGUFs: one at a time, cancellable, sha256-verified.

Unlike the Whisper downloader (which hands a repo to `huggingface_hub` in a child process and lets the
Hub cache lay the files out), a GGUF is fetched **file by file** from the repo's `resolve/main/<file>` URL
into `TEXT_MODELS_DIR/<model_id>/`. That is what makes three things possible:

  - a `.part` file that `POST /text/download/cancel` can delete without touching anything else;
  - a real progress bar (`bytes` on disk / the pinned `total`, never a number read from the network);
  - a **sha256 check of the whole file before it is renamed into place**, from the pins in
    `textmodels.MODELS`. A truncated, swapped or half-written model can never look installed, because a
    mismatched upload is deleted and the download is reported failed.

State (same shape as the Whisper downloader, so the console keeps one progress component):

    {status: idle|running|done|cancelled|failed, model_id, bytes, total, error, started_at, finished_at}
"""
import hashlib
import logging
import os
import shutil
import threading
from datetime import datetime, timezone

import textmodels

log = logging.getLogger("asr-api.textdownload")

CHUNK = 1024 * 1024
HUB_URL = "https://huggingface.co/{repo}/resolve/main/{name}"

# Failure copy (approved mockup §4). The download row shows it verbatim.
CHECKSUM_ERROR = "Download failed — the file didn't match its checksum."
SIZE_ERROR = "Download failed — the file is not the size the model should be."


class TextDownloadBusy(RuntimeError):
    """Another text download is already running, or the last one is still stopping (HTTP 409)."""


class TextDownloadRefused(PermissionError):
    """This card cannot run the model, so downloading it would be a dead end (HTTP 409)."""


class _Cancelled(RuntimeError):
    """Internal: the download loop noticed `cancel()` and stopped."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class HttpTransport:
    """The real transport: stream one Hub URL. `close()` is what makes `cancel()` stop a slow download."""

    def __init__(self, timeout=(10, 60)):
        self.timeout = timeout
        self._response = None

    def open(self, url: str) -> tuple[int | None, "object"]:
        import requests
        response = requests.get(url, stream=True, timeout=self.timeout)
        response.raise_for_status()
        self._response = response
        length = response.headers.get("Content-Length")
        try:
            total = int(length) if length not in (None, "") else None
        except (TypeError, ValueError):
            total = None
        return total, response.iter_content(CHUNK)

    def close(self) -> None:
        response, self._response = self._response, None
        if response is not None:
            try:
                response.close()
            except Exception:  # noqa: BLE001 - closing a dead stream must never raise into a request
                log.debug("closing the download stream failed", exc_info=True)


class TextDownloader:
    """Owns the text download state. `transport(url) -> (total, chunks)` is `HttpTransport` here and a
    stub in tests, so the suite never touches the network."""

    def __init__(self, transport=None, card_total=None):
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._transport = transport or HttpTransport()
        self._card_total = card_total or (lambda: None)
        self._cancel_requested = False
        self._run_id = 0                     # which download the thread handle belongs to
        # Files this process already fetched, hashed and renamed: a failed 7B (two shards) retry then does
        # not re-download the 4 GB shard that was fine. In memory only, so a restart trusts nothing.
        self._verified: dict[str, set[str]] = {}
        self._state = dict(textmodels.IDLE_DOWNLOAD, started_at=None, finished_at=None)

    # ---------------------------------------------------------------- state
    def snapshot(self) -> dict:
        with self._lock:
            st = dict(self._state)
        if st["status"] == "running" and st["model_id"]:
            st["bytes"] = self._bytes(st["model_id"])
        return st

    @staticmethod
    def _bytes(model_id: str) -> int:
        """Everything this model has on disk, `.part` included, minus the checksum marker."""
        total = 0
        folder = textmodels.folder(model_id)
        for root, _dirs, files in os.walk(folder):
            for name in files:
                if name == textmodels.MARKER:
                    continue
                try:
                    total += os.path.getsize(os.path.join(root, name))
                except OSError:
                    pass
        return total

    # ---------------------------------------------------------------- control
    def start(self, model_id: str) -> dict:
        known = textmodels.get(model_id)          # raises UnknownTextModel (HTTP 400)
        self._gate(known)
        with self._lock:
            if self._state["status"] == "running":
                raise TextDownloadBusy(f"a text download is already running ({self._state['model_id']})")
            if self._cancel_requested:
                # The cancelled thread may still be writing into the same folder.
                raise TextDownloadBusy("the previous text download is still stopping")
            if textmodels.installed(model_id):
                size = textmodels.size_on_disk(model_id) or known.size_bytes
                self._state.update(status="done", model_id=model_id, bytes=size, total=known.size_bytes,
                                   error=None, started_at=_now(), finished_at=_now())
                return dict(self._state)
            self._state.update(status="running", model_id=model_id, bytes=0,
                               total=known.size_bytes, error=None,
                               started_at=_now(), finished_at=None)
            # A generation number, handed to the thread and stored under the lock: a run's own `finally`
            # and a `cancel()` in flight can both tell their run from a newer one (a thread handle alone
            # cannot once the previous run has cleared it).
            self._run_id += 1
            thread = threading.Thread(target=self._run, args=(model_id, self._run_id),
                                      daemon=True, name="text-download")
            self._thread = thread
        thread.start()
        return self.snapshot()

    def cancel(self) -> dict:
        with self._lock:
            if self._state["status"] != "running":
                raise TextDownloadBusy("no text download is running")
            self._state["status"] = "cancelled"
            self._cancel_requested = True
            model_id = self._state["model_id"]
            thread = self._thread
            run_id = self._run_id
        close = getattr(self._transport, "close", None)
        if callable(close):
            close()                         # aborts the in-flight stream read
        if thread is not None:
            thread.join(10)                 # it removes its own `.part`; this is only a bounded wait
        with self._lock:
            stale = self._run_id != run_id
        if stale:
            # A newer run took over while we waited: its `.part`, its bytes and its thread are not ours.
            log.warning("text download %s was cancelled after a newer run replaced it", model_id)
            return self.snapshot()
        if thread is not None and thread.is_alive():
            log.warning("text download %s still stopping after cancel", model_id)
        self._remove_partials(model_id)     # idempotent; covers a transport that was not cancellable
        with self._lock:
            if self._state["model_id"] == model_id and self._state["status"] == "cancelled":
                self._state.update(bytes=self._bytes(model_id), finished_at=_now())
        log.info("text download of %s cancelled, partial file removed", model_id)
        return self.snapshot()

    def remove(self, model_id: str, loaded: bool = False) -> dict:
        """Delete an installed model (and its marker). 409 while it is loaded or downloading."""
        textmodels.get(model_id)                      # unknown -> UnknownTextModel (400)
        with self._lock:
            if self._state["status"] == "running" and self._state["model_id"] == model_id:
                raise TextDownloadBusy(f"{model_id} is downloading")
            thread = self._thread
            stopping = self._cancel_requested
        if stopping and thread is not None and thread.is_alive():
            # A cancel that could not join is still writing: do not pull the folder out from under it.
            raise TextDownloadBusy(f"{model_id} is still stopping; try again in a moment")
        if loaded:
            raise TextDownloadBusy(f"{model_id} is loaded; unload it first")
        folder = textmodels.folder(model_id)
        if not folder.exists():
            raise FileNotFoundError(f"text_model_not_found: {folder}")
        shutil.rmtree(folder, ignore_errors=True)
        if folder.exists():
            # A read-only volume or a permission problem: never answer "removed" for a file that is still
            # there, because the console would then offer a download that is not needed.
            raise OSError(f"could not remove {folder} (volume read-only or not writable?)")
        with self._lock:
            self._verified.pop(model_id, None)
            if self._state["model_id"] == model_id:
                # The download row of a model that is gone is `idle`, not the last run's `done`.
                self._state = dict(textmodels.IDLE_DOWNLOAD, started_at=None, finished_at=None)
        log.info("text model %s removed (%s)", model_id, folder)
        return {"ok": True, "removed": model_id}

    # ---------------------------------------------------------------- internals
    def _gate(self, known: textmodels.TextModel) -> None:
        """Refuse a row this card can never run, in the card's own words (#44b/#47, mockup §4).

        `qwen3.5-9b-instruct needs at least 12 GB VRAM — this card has 8.0 GB.` The sentence is the row's
        own, and the app's `disabled_reason` says the same fact in the same words (#47 QA): it names the
        model and its own `min_total_mb` (the 9B rows read the 12 GB band), so adding a row needs no new
        copy here. Every row below its own floor is refused — a download that can never be used is a
        dead end of tens of gigabytes. A card whose memory cannot be read is not refused: the band is
        `unknown` and the console already says so.
        """
        need = textmodels.min_total_mb(known.id)
        try:
            total = self._card_total()
        except Exception:  # noqa: BLE001 - nvidia-smi trouble must not block a download
            log.warning("could not read the card's memory to gate %s", known.id, exc_info=True)
            return
        if total is None:
            return
        if int(total) >= need:
            return
        raise TextDownloadRefused(f"{known.label} needs at least {need / 1024:.0f} GB VRAM — this card has "
                                  f"{int(total) / 1024:.1f} GB.")

    @staticmethod
    def _unlink(path) -> None:
        """Delete a path, never raising: this is cleanup on a failure path."""
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass
        except OSError:
            log.warning("could not remove %s", path, exc_info=True)

    @staticmethod
    def _remove_partials(model_id: str) -> None:
        folder = textmodels.folder(model_id)
        try:
            names = os.listdir(folder)
        except OSError:
            return
        for name in names:
            if name.endswith(".part"):
                TextDownloader._unlink(os.path.join(folder, name))

    def _fetch(self, model_id: str, name: str, size: int, sha: str) -> None:
        """Stream one file into `<name>.part`, hash while writing, verify, then rename.

        Every way out except the rename deletes the `.part`: without that a network error or a full disk
        left the bigger part of a 2 GB model in the volume, and nothing would ever clean it up.
        """
        known = textmodels.get(model_id)
        dest = textmodels.folder(model_id) / name
        part = dest.with_suffix(dest.suffix + ".part")
        dest.parent.mkdir(parents=True, exist_ok=True)
        url = HUB_URL.format(repo=known.repo, name=name)
        try:
            _net_total, chunks = self._transport.open(url)
            digest = hashlib.sha256()
            written = 0
            with open(part, "wb") as fh:
                for chunk in chunks:
                    if self._cancel_requested:
                        raise _Cancelled()
                    if not chunk:
                        continue
                    fh.write(chunk)
                    fh.flush()      # the progress bar reads `st_size` from disk, so do not sit on bytes
                    digest.update(chunk)
                    written += len(chunk)
                    if written > size:
                        # The pinned size is the ceiling: a broken or endless stream must never fill the
                        # volume, and there is nothing to verify past this point anyway.
                        raise ValueError(f"{SIZE_ERROR} (expected {size} bytes, got more)")
            if self._cancel_requested:
                raise _Cancelled()
            if written != size:
                raise ValueError(f"{SIZE_ERROR} (expected {size} bytes, got {written})")
            actual = digest.hexdigest()
            if actual != sha:
                raise ValueError(f"{CHECKSUM_ERROR} (expected {sha[:12]}…, got {actual[:12]}…)")
            os.replace(part, dest)          # only a verified file ever gets its real name
        except BaseException:               # noqa: BLE001 - cancelled, network, disk, checksum: no leftovers
            self._unlink(part)
            raise

    def _run(self, model_id: str, run_id: int) -> None:
        known = textmodels.get(model_id)
        try:
            fetched = self._verified.setdefault(model_id, set())
            for name, size, sha in known.files:
                dest = textmodels.folder(model_id) / name
                if name in fetched and dest.is_file() and dest.stat().st_size == size:
                    log.info("text download %s: %s was already fetched (retrying the rest)", model_id, name)
                    continue
                log.info("text download %s: %s -> %s", model_id, name, textmodels.folder(model_id))
                self._fetch(model_id, name, size, sha)
                fetched.add(name)
            textmodels.record_checksums(model_id)
            self._verified.pop(model_id, None)     # done: a later re-download verifies from scratch
            with self._lock:
                # Only my own run may write the outcome: a stale run that ends after a newer one started would
                # otherwise report its own failure (or its own `done`) over the download that is running now.
                if self._run_id != run_id or self._state["status"] == "cancelled":
                    return
                if not textmodels.installed(model_id):
                    self._state.update(status="failed", finished_at=_now(),
                                       error=f"{SIZE_ERROR} (a file is missing after the download)")
                else:
                    self._state.update(status="done", bytes=self._bytes(model_id), finished_at=_now())
            log.info("text download %s finished: %s", model_id, self._state["status"])
        except _Cancelled:
            log.info("text download %s cancelled", model_id)
        except Exception as exc:  # noqa: BLE001 - network, disk, checksum: report it, never crash the worker
            log.warning("text download %s failed: %s: %s", model_id, type(exc).__name__, exc)
            with self._lock:
                if self._run_id != run_id:
                    # A newer run owns the state now; this failure is old news and must not be reported as theirs.
                    log.warning("text download %s: ignoring a late failure from an older run", model_id)
                elif self._state["status"] != "cancelled":
                    self._state.update(status="failed", error=f"{exc}"[:500], finished_at=_now())
        finally:
            with self._lock:
                cancelling = self._cancel_requested
            if cancelling:
                self._remove_partials(model_id)
            with self._lock:
                if self._run_id == run_id:
                    # Only my own run: clearing a newer one's handle would let `cancel()` join the wrong
                    # thread, and a newer run's cancel flag is not mine to reset.
                    self._thread = None
                    self._cancel_requested = False  # only now may `start()` begin a new download
