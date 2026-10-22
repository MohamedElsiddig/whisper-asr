"""Health of the default worker (the top pill), the public Health shape, metrics sampling, idle-setting sync
and fast polling while a model download runs."""
import asyncio
import logging
import time
from datetime import datetime, timedelta, timezone

from . import __version__
from .db import Database
from .events import Broker
from .ids import now_iso
from .worker_client import TranscriptionWorker, WorkerAuthError, WorkerError

log = logging.getLogger(__name__)
POLL_SEC = 10.0
DOWNLOAD_POLL_SEC = 1.0
METRICS_KEEP_DAYS = 7


class HealthMonitor:
    def __init__(self, worker_fn, db: Database, broker: Broker, settings_fn, counts_fn,
                 max_upload_mb: int, ready_fn=None, restarts_fn=None):
        self.restarts_fn = restarts_fn  # -> {restarts_today, last_restart_at, restart_note, ...} of the default worker
        self.worker_fn = worker_fn      # -> client of the current default worker
        self.ready_fn = ready_fn        # async -> number of ready workers
        self.workers_ready = 0
        self.process_fn = None          # notes the default worker's pid/started_at (watchdog restart log)
        self.idle_floor_fn = None       # -> minutes the idle unload must not go below now (live sessions)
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
        try:
            self.last = await self.worker.health()
            self.online, self.auth_error, self.error = True, False, None
            if self.process_fn is not None:
                self.process_fn(self.last)
        except WorkerAuthError as e:
            self.mark_offline(str(e), auth=True)
        except WorkerError as e:
            self.mark_offline(str(e))
        return self.online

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
        want = self.settings_fn()["model_idle_unload_min"]
        floor = self.idle_floor_fn() if self.idle_floor_fn else 0
        if floor and want < floor:
            want = floor                # a live session is open: keep the model loaded between windows
        if self.online and self.last.get("backend") == "mlx" and self.last.get("idle_unload_min") != want:
            try:
                self.last = await self.worker.set_config(want)
            except WorkerError as e:
                log.warning("could not push idle_unload_min to worker: %s", e)

    def snapshot(self) -> dict:
        w = self.last
        error = None
        if not self.online:
            status = "degraded" if self.auth_error else "worker_offline"
            error = "worker_auth" if self.auth_error else "worker_offline"
        elif self.model_missing:
            status, error = "degraded", "model_not_found"
        else:
            status = "healthy"
        return {
            "status": status,
            "error": error,
            "workers_ready": self.workers_ready,
            "worker": {
                "online": self.online,
                "backend": w.get("backend", "mlx"),
                "model_present": bool(w.get("model_present", False)) if self.online else None,
                "model_id": w.get("model_id"),
                "model_loaded": bool(w.get("model_loaded")) if self.online else False,
                "busy": bool(w.get("busy")) if self.online else False,
                "device": w.get("device", ""), "runtime": w.get("runtime", "metal · mlx"),
                "model": w.get("model", "large-v3-turbo"), "model_path": w.get("model_path", ""),
                "dtype": w.get("dtype", "fp16"),
                "active_mem_bytes": w.get("active_mem_bytes", 0) if self.online else 0,
                "peak_mem_bytes": w.get("peak_mem_bytes", 0) if self.online else 0,
                "total_mem_bytes": w.get("total_mem_bytes", 0),
                "idle_unload_min": w.get("idle_unload_min", self.settings_fn()["model_idle_unload_min"]),
                "last_used_at": w.get("last_used_at"), "uptime_sec": w.get("uptime_sec", 0) if self.online else 0,
                "error": "model_not_found" if self.model_missing else self.error,
                "suggested": w.get("suggested"), "download": w.get("download"),
                **(self.restarts_fn() if self.restarts_fn else
                   {"restarts_today": 0, "last_restart_at": None, "restart_note": None, "last_restart_reason": None}),
            },
            "app": {"uptime_sec": round(time.monotonic() - self.started, 1), "version": __version__},
            "queue": self.counts_fn(),
            "limits": {"max_upload_mb": self.max_upload_mb},
            "decoding": "greedy decode · anti-loop on",
        }

    def _sample_metrics(self) -> None:
        if not self.online:
            return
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
        return (self.last.get("download") or {}).get("status") == "running"

    async def tick(self) -> None:
        was = self.online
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
                if time.monotonic() - last_full >= POLL_SEC:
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
