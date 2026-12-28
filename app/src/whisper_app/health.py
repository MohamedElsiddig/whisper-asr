"""Health of the default worker (the top pill), the public Health shape, metrics sampling, idle-setting sync
and fast polling while a model download runs."""
import asyncio
import json
import logging
import time
from datetime import datetime, timedelta, timezone

from . import API_LEVEL, __version__
from .db import Database
from .events import Broker
from .ids import now_iso
from .models import DISPLAY, MODELS, SIZES, WORKER_IDS
from .worker_client import (MODEL_REMOVE_FIELDS, TranscriptionWorker, WorkerAuthError, WorkerError, idle_block,
                            idle_mode)

log = logging.getLogger(__name__)
POLL_SEC = 10.0
FAST_POLL_SEC = 2.0     # #69: while a console is open the worker's changes show within 2 s
DOWNLOAD_POLL_SEC = 1.0
METRICS_KEEP_DAYS = 7
METRICS_EVERY_SEC = 10.0   # #69: one metrics row per 10 s however often the loop ticks


class HealthMonitor:
    def __init__(self, worker_fn, db: Database, broker: Broker, settings_fn, counts_fn,
                 max_upload_mb: int, ready_fn=None, restarts_fn=None):
        self.restarts_fn = restarts_fn  # -> {restarts_today, last_restart_at, restart_note, ...} of the default worker
        self.worker_fn = worker_fn      # -> client of the current default worker
        self.ready_fn = ready_fn        # async -> number of ready workers
        self.workers_ready = 0
        self.process_fn = None          # notes the default worker's pid/started_at (watchdog restart log)
        self.idle_floor_fn = None       # -> minutes the idle unload must not go below now (live sessions)
        self.setup_file: str | None = None   # run/worker-setup.json via the bind mount (P3.7)
        self.setup_mode: str = ""            # SETUP_MODE (decision 27); the status file can also say app-only
        self.mode_fn = None                  # -> SETUP_MODE as the host helper last read it from .env (decision 29)
        self.live_delay_fn = None            # model key -> measured live delay seconds (LiveManager)
        self.ytdlp_version_fn = None         # -> the cached `yt-dlp --version` (P3.8 S4 link import)
        self.features_fn = None              # -> {builtin_text_model, cloud_text_model, ...} (P3.8 S5)
        self.change_fn = None                # #69: (topic, keys) -> the console's change feed
        self.fast_fn = None                  # #69: -> True while at least one console is connected
        self.gpu_fn = None                   # #69: -> True when the default worker is an enabled GPU worker
        self._text_fp = None
        self._last_metrics = 0.0
        self._last_refresh = 0.0
        self.db = db
        self.broker = broker
        self.settings_fn = settings_fn  # -> dict with model_idle_unload_min
        self.counts_fn = counts_fn      # -> {"waiting", "running"}
        self.max_upload_mb = max_upload_mb
        self.started = time.monotonic()
        self.online = False
        self.auth_error = False
        self.error: str | None = "not checked yet"
        self.last: dict = {}
        self._last_prune = 0.0

    @property
    def worker(self) -> TranscriptionWorker:
        return self.worker_fn()

    def mark_offline(self, error: str, auth: bool = False) -> None:
        self.online, self.auth_error, self.error = False, auth, error

    async def refresh(self) -> bool:
        self._last_refresh = time.monotonic()
        try:
            self.last = await self.worker.health()
            self.online, self.auth_error, self.error = True, False, None
            if not self.db.get_setting("worker_ever_seen", False):
                self.db.set_setting("worker_ever_seen", True)
            if self.process_fn is not None:
                self.process_fn(self.last)
            self._note_text_model()
        except WorkerAuthError as e:
            self.mark_offline(str(e), auth=True)
        except WorkerError as e:
            self.mark_offline(str(e))
        return self.online

    @staticmethod
    def _text_fingerprint(block) -> tuple | None:
        """What a console shows of the built-in text model that is not progress: the band, the chosen and the
        resident model, and each row's installed / download state. Never free memory or bytes (they move all the time)."""
        if not isinstance(block, dict):
            return None
        rows = tuple((m.get("id"), bool(m.get("installed")), (m.get("download") or {}).get("status"))
                     for m in block.get("models") or [] if isinstance(m, dict))
        return (block.get("band"), block.get("model"), block.get("loaded"), block.get("n_ctx"),
                bool(block.get("evicted_whisper")), (block.get("download") or {}).get("status"), rows)

    def _note_text_model(self) -> None:
        fp = self._text_fingerprint(self.last.get("text_model"))
        prev, self._text_fp = self._text_fp, fp
        if prev is not None and fp is not None and fp != prev and self.change_fn is not None:
            self.change_fn("textmodel")

    def _default_probe_due(self) -> bool:
        """At the 2 s cadence only a GPU default worker is probed each tick; any other default keeps 10 s."""
        if self.poll_sec >= POLL_SEC or (self.gpu_fn is not None and self.gpu_fn()):
            return True
        return time.monotonic() - self._last_refresh >= POLL_SEC

    @property
    def poll_sec(self) -> float:
        """The full-tick interval: 2 s while a console is connected, else the old 10 s."""
        return FAST_POLL_SEC if self.fast_fn is not None and self.fast_fn() else POLL_SEC

    @property
    def model_missing(self) -> bool:
        return self.online and self.last.get("model_present") is False

    async def ensure_online(self) -> bool:
        """True when the worker can take a job (online and its model is present)."""
        if not self.online or self.model_missing:
            await self.refresh()
        return self.online and not self.model_missing

    def machine_label(self) -> str:
        """e.g. "Whisper large-v3-turbo · Apple M5 Max (MLX)" from the last worker health."""
        device, backend = self.last.get("device"), self.last.get("backend", "mlx")
        model = self.last.get("model", "large-v3-turbo")
        return f"Whisper {model} · {device} ({backend.upper()})" if device else f"Whisper {model}"

    async def sync_idle_setting(self) -> None:
        """Keep the default worker's idle unload in step with the app, each health tick.

        A worker with the per-kind `idle` block (MI, #64n–p) owns its own timers — the owner sets them in System →
        Workers and the worker persists them — so the legacy `idle_unload_min` is **never** pushed there (the old
        push reverted a whisper value set through the new key within one tick, QA W1). Only Live's transient floor
        is re-asserted: when `kinds.whisper.floor` differs from the Live floor the app wants now, `whisper_floor_min`
        is sent (review W2: a worker restart during Live, a close whose request failed, or a late close racing a new
        open). A legacy worker keeps the old push of `model_idle_unload_min`, held at the Live floor."""
        if idle_mode(self.last) == "worker":
            await self._sync_floor()
            return
        want = self.settings_fn()["model_idle_unload_min"]
        floor = self.idle_floor_fn() if self.idle_floor_fn else 0
        if floor and want < floor:
            want = floor                # a live session is open: keep the model loaded between windows
        # Only push to a worker that reported idle-unload support: our MLX worker, or a model-managing CUDA worker
        # (whose /health carries `idle_unload_min`). A plain OpenAI-compatible server is never POSTed /config.
        manages = self.last.get("backend") == "mlx" or self.last.get("idle_unload_min") is not None
        if self.online and manages and self.last.get("idle_unload_min") != want:
            try:
                self.last = await self.worker.set_config(want)
            except WorkerError as e:
                log.warning("could not push idle_unload_min to worker: %s", e)

    async def _sync_floor(self) -> None:
        """MI: re-assert Live's keep-warm floor on a worker with the `idle` block. An `idle: null` read (the worker
        could not build the block this time) says nothing about the floor, so nothing is sent then."""
        block = idle_block(self.last)
        if not self.online or block is None:
            return
        want = int(self.idle_floor_fn()) if self.idle_floor_fn else 0
        have = (block["kinds"].get("whisper") or {}).get("floor") or 0
        if have == want:
            return
        try:
            body = await self.worker.set_floor(want)
        except WorkerError as e:
            log.warning("could not re-assert the Live keep-warm floor (%s min) on the worker: %s", want, e)
            return
        if isinstance(body, dict) and idle_block(body) is not None:
            self.last["idle"] = body["idle"]          # so the next call does not send it again before the tick
        log.info("re-asserted the Live keep-warm floor on the worker: %s → %s min", have, want)

    def setup(self) -> dict:
        """Fresh-Mac setup state (P3.7): `missing` when the status file says so or no worker ever answered."""
        info: dict = {}
        if self.setup_file:
            try:
                with open(self.setup_file, encoding="utf-8") as f:
                    info = json.load(f)
            except FileNotFoundError:
                info = {}
            except (OSError, ValueError) as e:
                log.warning("unreadable worker setup status %s: %s", self.setup_file, e)
        ever = bool(self.db.get_setting("worker_ever_seen", False)) or self.online
        file_status = info.get("status") if info.get("status") in ("ready", "missing", "app-only") else None
        setup_mode = (self.mode_fn() if self.mode_fn else None) or self.setup_mode
        mode = "app-only" if setup_mode == "app-only" or file_status == "app-only" else (
            "full" if setup_mode == "full" else None)
        base = {"mode": mode, "file_status": file_status, "reason": info.get("reason"), "env": info.get("env"),
                "checked_at": info.get("checked_at"), "ever_answered": ever}
        if mode == "app-only" and not self.online:
            # decision 27: no local worker by choice; not an error (remote workers do the work)
            return {"status": "app-only", **base, "steps": []}
        missing = file_status == "missing" or (not ever and not self.online)
        return {"status": "missing" if missing else ("ready" if self.online or file_status == "ready" else "unknown"),
                **base, "steps": ["make setup-worker", "make up"] if missing else []}

    def models(self, health: dict | None = None) -> list[dict]:
        """The local models in the UI's shape: {key, model_id, name, size_bytes, installed, loaded, download,
        live_delay_sec}. From the worker's /health `models` (P3.7); an older worker only reports its default.
        `health`: another native worker's /health (the This machine card uses the builtin worker's)."""
        w = health if health is not None else (self.last if self.online else {})
        listed = {m.get("id"): m for m in w.get("models") or []}
        dl = w.get("download") or {}
        out = []
        for key, repo in MODELS.items():
            worker_id = WORKER_IDS[key]
            # a native worker lists the MLX repo id; a model-managing worker (our CUDA worker) its short id
            m = listed.get(repo) or listed.get(worker_id)
            if m is None and w.get("model_id") in (repo, worker_id):
                m = {"id": w.get("model_id"), "present": w.get("model_present"), "size_bytes": None,
                     "loaded": w.get("model_loaded")}
            installed = bool(m and m.get("present"))
            model_id = (m or {}).get("id") or repo
            entry = {"key": key, "model_id": model_id, "name": DISPLAY[key],
                     "size_bytes": (m or {}).get("size_bytes") or SIZES[key], "installed": installed,
                     "loaded": bool((m or {}).get("loaded")),
                     "download": dl if dl.get("model_id") in (repo, worker_id)
                     and dl.get("status") not in (None, "idle") else None,
                     "live_delay_sec": self.live_delay_fn(key) if self.live_delay_fn and installed else None}
            # #48: the worker's own remove state rides through verbatim (`disk_mb`, `can_remove` and the
            # `in_use`/`transcribing`/`downloading` sentence). Absent on a worker from before #48.
            for k in MODEL_REMOVE_FIELDS:
                if k in (m or {}):
                    entry[k] = m[k]
            out.append(entry)
        return out

    @staticmethod
    def _loaded_model(w: dict) -> str | None:
        """The model actually resident (display only). Clients report `loaded_model`; a worker that predates the
        field loads its one `model` while `model_loaded` says so. Never affects routing or jobs."""
        if "loaded_model" in w:
            return w["loaded_model"] or None
        return w.get("model") if w.get("model_loaded") else None

    def _mem_kind(self, w: dict) -> str | None:
        """`vram` for GPU memory, `unified` for the Mac's shared RAM (native MLX), None when unknown."""
        if w.get("mem_kind"):
            return w["mem_kind"]
        backend = w.get("backend", "mlx")
        return "vram" if backend == "cuda" else ("unified" if backend == "mlx" else None)

    def snapshot(self) -> dict:
        w = self.last
        setup = self.setup()
        error = None
        if not self.online and setup["status"] == "app-only":
            # app-only (decision 27): healthy when another worker is ready, else no worker can take jobs
            status, error = ("healthy", None) if self.workers_ready else ("worker_offline", "worker_offline")
        elif not self.online:
            status = "degraded" if self.auth_error else "worker_offline"
            error = "worker_auth" if self.auth_error else (
                "worker_not_setup" if setup["status"] == "missing" else "worker_offline")
        elif self.model_missing:
            status, error = "degraded", "model_not_found"
        else:
            status = "healthy"
        return {
            "status": status,
            "error": error,
            "workers_ready": self.workers_ready,
            "setup_detail": setup,
            "worker": {
                "online": self.online,
                "backend": w.get("backend", "mlx"),
                "model_present": bool(w.get("model_present", False)) if self.online else None,
                "model_id": w.get("model_id"),
                "model_loaded": bool(w.get("model_loaded")) if self.online else False,
                # the resident model (e.g. "large-v3-turbo-ar" while `model`/`model_id` stay the configured "large-v3-turbo")
                "loaded_model": self._loaded_model(w) if self.online else None,
                "busy": bool(w.get("busy")) if self.online else False,
                "device": w.get("device", ""), "runtime": w.get("runtime", "metal · mlx"),
                "model": w.get("model", "large-v3-turbo"), "model_path": w.get("model_path", ""),
                "dtype": w.get("dtype", "fp16"),
                "active_mem_bytes": w.get("active_mem_bytes", 0) if self.online else 0,
                "peak_mem_bytes": w.get("peak_mem_bytes", 0) if self.online else 0,
                "total_mem_bytes": w.get("total_mem_bytes", 0),
                # "unified" on the Mac (MLX RAM), "vram" for a worker that reports GPU memory (CUDA /api/system)
                "mem_kind": self._mem_kind(w),
                "gpu_name": w.get("gpu_name"),
                "idle_unload_min": w.get("idle_unload_min", self.settings_fn()["model_idle_unload_min"]),
                "last_used_at": w.get("last_used_at"), "uptime_sec": w.get("uptime_sec", 0) if self.online else 0,
                "error": "model_not_found" if self.model_missing else self.error,
                "suggested": w.get("suggested"), "download": w.get("download"),
                "models": self.models(), "loaded_models": w.get("loaded_models") or [],
                "models_dir": w.get("models_root"), "lmstudio": w.get("models_root_kind") == "lmstudio"
                if w.get("models_root_kind") else None, "setup": setup["status"] if setup["status"] in ("missing", "app-only") else "ready",
                **(self.restarts_fn() if self.restarts_fn else
                   {"restarts_today": 0, "last_restart_at": None, "restart_note": None, "last_restart_reason": None}),
            },
            "app": {"uptime_sec": round(time.monotonic() - self.started, 1), "version": __version__, "api": API_LEVEL},
            "queue": self.counts_fn(),
            "limits": {"max_upload_mb": self.max_upload_mb},
            # P3.8 S4: the dialog footer's number; null when yt-dlp is missing from the image.
            "ytdlp_version": self.ytdlp_version_fn() if self.ytdlp_version_fn else None,
            # P3.8 S5: what this machine can do for the text model (Built-in is Mac only, cloud needs a provider)
            "features": self.features_fn() if self.features_fn else {},
            "decoding": "greedy decode · anti-loop on",
        }

    def _sample_metrics(self) -> None:
        if not self.online or time.monotonic() - self._last_metrics < METRICS_EVERY_SEC:
            return
        self._last_metrics = time.monotonic()
        self.db.execute("INSERT INTO metrics(ts, active_mem_bytes, peak_mem_bytes, model_loaded) VALUES(?,?,?,?)",
                        (now_iso(), self.last.get("active_mem_bytes"), self.last.get("peak_mem_bytes"),
                         int(bool(self.last.get("model_loaded")))))
        if time.monotonic() - self._last_prune > 3600:
            cutoff = (datetime.now(timezone.utc) - timedelta(days=METRICS_KEEP_DAYS)).isoformat().replace("+00:00", "Z")
            self.db.execute("DELETE FROM metrics WHERE ts<?", (cutoff,))
            self._last_prune = time.monotonic()

    def publish(self) -> None:
        self.broker.publish("health", self.snapshot())

    @property
    def downloading(self) -> bool:
        """A Whisper download **or** a built-in text model download (#44) is running: poll /health every second
        so both progress bars move (the worker reports `text_model.download` in the same snapshot).

        An offline worker is never "downloading": `mark_offline()` keeps the last snapshot (so the card can still
        show what it last saw), and without this guard a download that was running when the worker went away left
        `run_forever()` refreshing and publishing at 1 Hz for as long as the worker stayed down."""
        if not self.online:
            return False
        if (self.last.get("download") or {}).get("status") == "running":
            return True
        return ((self.last.get("text_model") or {}).get("download") or {}).get("status") == "running"

    async def tick(self) -> None:
        was = self.online
        if self._default_probe_due():
            await self.refresh()
            await self.sync_idle_setting()
        if self.ready_fn is not None:
            self.workers_ready = await self.ready_fn()
        self._sample_metrics()
        if self.online != was:
            log.info("default worker %s", "online" if self.online else f"offline: {self.error}")
        self.publish()

    async def run_forever(self) -> None:
        last_full = 0.0
        while True:
            try:
                if time.monotonic() - last_full >= self.poll_sec:
                    await self.tick()
                    last_full = time.monotonic()
                elif self.downloading:            # download progress over SSE health, once a second
                    await self.refresh()
                    self.publish()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("health loop error")
            await asyncio.sleep(DOWNLOAD_POLL_SEC)
