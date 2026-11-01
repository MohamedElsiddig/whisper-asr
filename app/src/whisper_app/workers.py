"""Workers (design change 11): storage, one client per worker, live status probes and per-job routing.

Kinds:
  native             our MLX worker contract (worker/worker.py; later cuda/cpu Docker workers)
  openai_compatible  any OpenAI-style STT server (e.g. the owner's RTX laptop container), used as-is

Tokens are stored in the DB (same protection as provider keys) and never returned in full.
"""
import asyncio
import logging
import os
import time
from urllib.parse import urlparse

from .db import Database
from .watchdog import RestartLog
from .ids import now_iso, ulid
from .worker_client import (OpenAICompatWorker, TranscriptionWorker, WorkerAuthError, WorkerBusy, WorkerClient,
                            WorkerError, WorkerModelMissing, WorkerOffline, idle_mode)

log = logging.getLogger(__name__)
KINDS = ("native", "openai_compatible")
FALLBACKS = ("wait", "next_ready")
BUILTIN_NAME = "This Mac"
# The app's own CUDA worker (worker/cuda, started by the host helper's `start_gpu`): an openai_compatible row the
# app registers for itself at GPU_WORKER_URL. It is not `builtin` in the DB (that flag is the native "This Mac"),
# so its address is what tells it apart from a row the owner added for another machine.
LOCAL_CUDA_NAME = "GPU worker (this machine)"
LOCAL_CUDA_URL = os.environ.get("GPU_WORKER_URL", "http://host.docker.internal:9000/v1").rstrip("/")


class WorkerInvalid(ValueError):
    """Bad input (422)."""


class WorkerConflict(Exception):
    """Not allowed in the current state (409)."""


def token_hint(token: str | None) -> str | None:
    return ("••••" + token[-4:]) if token else None


def _check_url(url: str) -> str:
    u = urlparse((url or "").strip())
    if u.scheme not in ("http", "https") or not u.netloc:
        raise WorkerInvalid("url must be an http(s) URL")
    return url.strip().rstrip("/")


class WorkerStore:
    def __init__(self, db: Database):
        self.db = db
        # Model-management capability is discovered by probes (our worker/cuda reports `models` plus the
        # `models_root`/`max_loaded` marker), not stored in the DB: `models_capable` on the row dicts below is
        # filled from this process's last probe.
        self._models_capable: dict[str, bool] = {}
        db.execute("""CREATE TABLE IF NOT EXISTS workers (
            id TEXT PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL, url TEXT NOT NULL, token TEXT,
            model TEXT, is_default INTEGER NOT NULL DEFAULT 0, enabled INTEGER NOT NULL DEFAULT 1,
            builtin INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL)""")

    def _view(self, r):
        if r is None:
            return None
        row = dict(r)
        row["models_capable"] = bool(self._models_capable.get(row["id"], False))
        return row

    def set_models_capable(self, wid: str, capable: bool) -> None:
        self._models_capable[wid] = bool(capable)

    def forget_capability(self, wid: str) -> None:
        self._models_capable.pop(wid, None)

    def rows(self):
        return [self._view(r) for r in
                self.db.all("SELECT * FROM workers ORDER BY builtin DESC, created_at, rowid")]

    def row(self, wid: str | None):
        return self._view(self.db.one("SELECT * FROM workers WHERE id=?", (wid,))) if wid else None

    def default(self):
        r = self.db.one("SELECT * FROM workers WHERE is_default=1")
        if r is not None:
            return self._view(r)
        rows = self.rows()
        return rows[0] if rows else None

    def disable_builtin(self) -> bool:
        """Disable the builtin worker and never leave it as the default (P7: it is a Mac-only MLX worker).

        The default moves to the first enabled non-builtin worker, else there is no default. Returns True when
        something changed, so callers can re-probe / notify once.
        """
        b = self.db.one("SELECT * FROM workers WHERE builtin=1")
        if b is None or (not b["enabled"] and not b["is_default"]):
            return False
        was_default = bool(b["is_default"])
        self.db.execute("UPDATE workers SET enabled=0 WHERE id=?", (b["id"],))
        if was_default:
            nxt = self.db.one("SELECT id FROM workers WHERE builtin=0 AND enabled=1 ORDER BY created_at LIMIT 1")
            self.db.execute("UPDATE workers SET is_default=0 WHERE is_default=1")
            if nxt is not None:
                self.db.execute("UPDATE workers SET is_default=1 WHERE id=?", (nxt["id"],))
        return True

    def seed_builtin(self, url: str, token: str, platform: str | None = None) -> None:
        """"This Mac" mirrors WORKER_URL / WORKER_TOKEN from .env on every boot (the worker reads the same .env).

        P7: it is a native MLX worker, so on Linux it must not be enabled. Disable it there (the row stays for
        the Mac case if the same database is ever opened on macOS) and never leave it as the default.
        """
        if platform == "linux":
            self.disable_builtin()
            return
        b = self.db.one("SELECT * FROM workers WHERE builtin=1")
        if b is None:
            first = self.db.one("SELECT COUNT(*) AS n FROM workers")["n"] == 0
            self.db.execute("INSERT INTO workers(id, name, kind, url, token, model, is_default, enabled, builtin,"
                            " created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                            (ulid(), BUILTIN_NAME, "native", url.rstrip("/"), token or None, None, int(first), 1, 1,
                             now_iso()))
        else:
            # enabled=1: a Linux boot may have disabled this row in the same database.
            self.db.execute("UPDATE workers SET url=?, token=?, kind='native', enabled=1 WHERE id=?",
                            (url.rstrip("/"), token or None, b["id"]))
        if self.db.one("SELECT COUNT(*) AS n FROM workers WHERE is_default=1")["n"] == 0:
            self.set_default(self.rows()[0]["id"])

    def seed_local_cuda_token(self, token: str) -> bool:
        """#50 S0: the local CUDA row takes WORKER_TOKEN from config when it has none, like "This Mac" does.

        The row this app registers for its own `worker/cuda` container (`_register_gpu`) is an
        `openai_compatible` row, so `WorkerPool.client` builds `OpenAICompatWorker(url, row["token"])` and sends
        `Authorization: Bearer <row token>`. `worker/setup.sh gpu-start` starts that worker with `WORKER_TOKEN`
        from `.env` — so the row has to carry the same value, or recreating the worker with a token locks the
        console out of its own GPU (`auth failed`, jobs and Live dead) until somebody pastes it in by hand.

        Rule: a **non-empty** token fills every `openai_compatible` row whose url is exactly LOCAL_CUDA_URL (the
        address this app registers itself) **only while that row has no token**. A token somebody typed into
        that row is never overwritten — `.env` and the row can disagree, and then the row wins with one warning
        (silently reverting an owner's value is worse than an `auth failed` they can see and fix). Rows at any
        other address — a worker added for another machine — are never touched. An empty token changes nothing:
        it never clears a stored one.
        """
        token = (token or "").strip()
        if not token:
            return False
        rows = self.db.all("SELECT id, token FROM workers WHERE kind='openai_compatible' AND url=?",
                           (LOCAL_CUDA_URL,))
        filled = [r["id"] for r in rows if not (r["token"] or "").strip()]
        disagree = [r["id"] for r in rows if (r["token"] or "").strip() and r["token"].strip() != token]
        for wid in filled:
            self.db.execute("UPDATE workers SET token=? WHERE id=?", (token, wid))
        if filled:
            # the value itself is never logged; the row id is enough to debug a mismatch
            log.info("local CUDA worker row %s: token filled from WORKER_TOKEN (.env)", ", ".join(filled))
        if disagree:
            # No override. Point at the disagreement instead of hiding it: with a different token the worker
            # answers 401 and the console shows `auth failed`.
            log.warning("local CUDA worker row %s has its own token, which differs from WORKER_TOKEN in .env; "
                        "keeping the row's value — make them the same or the console will answer auth failed",
                        ", ".join(disagree))
        return bool(filled)

    def validate(self, *, name, kind, url, model=None) -> dict:
        if kind not in KINDS:
            raise WorkerInvalid(f"kind must be one of {', '.join(KINDS)}")
        name = (name or "").strip()
        if not name or len(name) > 80:
            raise WorkerInvalid("name must be 1-80 characters")
        model = (model or "").strip() or None
        if model and len(model) > 200:
            raise WorkerInvalid("model is too long")
        return {"name": name, "kind": kind, "url": _check_url(url), "model": model}

    def create(self, *, name, kind, url, token=None, model=None, is_default=False, enabled=True):
        v = self.validate(name=name, kind=kind, url=url, model=model)
        wid = ulid()
        self.db.execute("INSERT INTO workers(id, name, kind, url, token, model, is_default, enabled, builtin,"
                        " created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                        (wid, v["name"], v["kind"], v["url"], (token or "").strip() or None, v["model"], 0,
                         int(enabled), 0, now_iso()))
        if is_default:
            self.set_default(wid)
        return self.row(wid)

    def update(self, wid: str, fields: dict):
        r = self.row(wid)
        if r is None:
            return None
        if r["builtin"] and any(k in fields and fields[k] is not None for k in ("kind", "url", "token")):
            raise WorkerInvalid("This Mac is managed by .env (WORKER_URL / WORKER_TOKEN)")
        v = self.validate(name=fields.get("name") or r["name"], kind=fields.get("kind") or r["kind"],
                          url=fields.get("url") or r["url"],
                          model=fields["model"] if "model" in fields else r["model"])
        upd = dict(v)
        if fields.get("token") is not None:
            upd["token"] = fields["token"].strip() or None        # "" clears the token
        if fields.get("enabled") is not None:
            if not fields["enabled"] and r["is_default"]:
                raise WorkerConflict("the default worker can't be disabled; make another worker the default first")
            upd["enabled"] = int(bool(fields["enabled"]))
        cols = ", ".join(f"{k}=?" for k in upd)
        self.db.execute(f"UPDATE workers SET {cols} WHERE id=?", (*upd.values(), wid))
        if ("kind" in upd and upd["kind"] != r["kind"]) or ("url" in upd and upd["url"] != r["url"]):
            self.forget_capability(wid)           # a different server: re-discover its model list on the next probe
        if fields.get("is_default"):
            self.set_default(wid)
        return self.row(wid)

    def set_default(self, wid: str) -> None:
        self.db.transaction([("UPDATE workers SET is_default=0", ()),
                             ("UPDATE workers SET is_default=1, enabled=1 WHERE id=?", (wid,))])

    def delete(self, wid: str) -> bool:
        r = self.row(wid)
        if r is None:
            return False
        if r["builtin"]:
            raise WorkerConflict("This Mac is built in and can't be removed (disable it instead)")
        if r["is_default"]:
            raise WorkerConflict("the default worker can't be removed; make another worker the default first")
        self.db.execute("DELETE FROM workers WHERE id=?", (wid,))
        self.forget_capability(wid)
        return True

    def routing(self) -> dict:
        return {"fallback": self.db.get_setting("worker_fallback", "next_ready")}

    def set_routing(self, fallback: str) -> dict:
        if fallback not in FALLBACKS:
            raise WorkerInvalid("fallback must be wait or next_ready")
        self.db.set_setting("worker_fallback", fallback)
        return self.routing()


def _status_from_native(h: dict) -> str:
    if h.get("model_present") is False:
        return "model_missing"
    return "busy" if h.get("busy") else "ready"


def _engine_label(model: str) -> str:
    """The engine and model for a job's `transcribed_by`: "Whisper large-v3" for Whisper, "Parakeet TDT 0.6B v2" for
    Parakeet (P11, `parakeet-tdt-0.6b-v2` on the wire); a name that already says "whisper" is kept as is."""
    low = model.lower()
    if low.startswith("parakeet"):
        return "Parakeet TDT 0.6B v2" if "0.6b-v2" in low else model
    return model if "whisper" in low else f"Whisper {model}"


def machine_label(row, probe: dict | None, model: str | None = None) -> str:
    """For documents: "Whisper large-v3-turbo · Apple M5 Max (MLX)" / "... · RTX 4070 (OpenAI-compatible)".
    `model` = the model this job used (native repo or model-managing worker id; P3.7/P7)."""
    p = probe or {}
    if row["kind"] == "native":
        device, backend = p.get("device"), (p.get("backend") or "mlx").upper()
        model = model or p.get("model") or "large-v3-turbo"
        label = _engine_label(model) if model.lower().startswith("parakeet") else f"Whisper {model}"
        return f"{label} · {device} ({backend})" if device else label
    model = model or row["model"] or p.get("model") or "whisper"
    model = _engine_label(model)
    return f"{model} · {p.get('device') or row['name']} (OpenAI-compatible)"


class NoWorker:
    """Client of a pool with no worker row at all (a fresh Linux install: the builtin is a Mac-only worker).

    Every call raises WorkerOffline, which HealthMonitor, `ready_count` and JobRunner already treat as
    "not reachable": the app boots, /api/health says worker_offline and jobs stay queued until a worker is added.
    """
    reason = "no worker is configured (add one in System → Workers)"

    async def health(self, fresh: bool = False) -> dict:
        raise WorkerOffline(self.reason)

    async def set_config(self, idle_unload_min: float) -> dict:
        raise WorkerOffline(self.reason)

    # MI (#64n–p): the per-kind idle timers, Live's floor and the idle-only TTS stop
    async def set_idle(self, **kinds) -> dict:
        raise WorkerOffline(self.reason)

    async def set_floor(self, minutes: int) -> dict:
        raise WorkerOffline(self.reason)

    async def tts_unload(self, if_idle: bool = False) -> dict:
        raise WorkerOffline(self.reason)

    async def unload(self) -> dict:
        raise WorkerOffline(self.reason)

    async def transcribe(self, *a, **kw) -> dict:
        raise WorkerOffline(self.reason)

    async def detect(self, *a, **kw) -> dict:
        raise WorkerOffline(self.reason)

    async def probe(self) -> dict:
        raise WorkerOffline(self.reason)

    async def models(self) -> list:
        raise WorkerOffline(self.reason)

    async def download(self, *a, **kw) -> dict:
        raise WorkerOffline(self.reason)

    async def cancel_download(self, *a, **kw) -> dict:
        raise WorkerOffline(self.reason)

    # #44 stage 3: the built-in text model's worker routes
    async def text_context(self, *a, **kw) -> dict:
        raise WorkerOffline(self.reason)

    async def text_generate(self, *a, **kw) -> str:
        raise WorkerOffline(self.reason)

    async def text_download(self, *a, **kw) -> dict:
        raise WorkerOffline(self.reason)

    async def text_cancel_download(self, *a, **kw) -> dict:
        raise WorkerOffline(self.reason)

    async def text_unload(self, *a, **kw) -> dict:
        raise WorkerOffline(self.reason)

    async def text_delete(self, *a, **kw) -> dict:
        raise WorkerOffline(self.reason)

    # #49: the custom-model routes. A pool with no worker row would otherwise answer the card with an
    # AttributeError (a 500); every call has to fail as "not reachable" like its siblings.
    async def text_custom_inspect(self, *a, **kw) -> dict:
        raise WorkerOffline(self.reason)

    async def text_custom_add(self, *a, **kw) -> tuple[int, dict]:
        raise WorkerOffline(self.reason)

    async def text_custom_delete(self, *a, **kw) -> dict:
        raise WorkerOffline(self.reason)

    async def aclose(self) -> None:
        pass


class WorkerPool:
    def __init__(self, store: WorkerStore, *, tmp_dir: str, probe_ttl: float = 5.0,
                 builtin_client: TranscriptionWorker | None = None, transport=None):
        self.store = store
        self.tmp_dir = tmp_dir
        self.ttl = probe_ttl
        self.builtin_client = builtin_client   # injected in tests; otherwise built from the row
        self.transport = transport             # httpx transport for openai_compatible (tests)
        self.no_worker = NoWorker()            # returned when the DB has no worker row (fresh Linux install)
        self._clients: dict[str, tuple[tuple, TranscriptionWorker]] = {}
        self.restarts = RestartLog(store.db)
        self.setup_state_fn = lambda: "ready"   # Services: setup state (missing / app-only: builtin row not_set_up)
        # BUG-12: the host's platform word ("darwin" | "linux" | "unknown"), from the host helper's detection.
        self.platform_fn = lambda: "unknown"
        self._gates: dict[str, "WorkerGate"] = {}
        self._probes: dict[str, tuple[float, dict]] = {}

    def gate(self, wid: str) -> "WorkerGate":
        if wid not in self._gates:
            self._gates[wid] = WorkerGate()
        return self._gates[wid]

    def batch_client(self, row):
        """The client the batch runner uses: calls go through the worker's live/batch arbiter."""
        return GatedWorker(self.client(row), self.gate(row["id"]))

    # --- clients ---
    def client(self, row) -> TranscriptionWorker:
        if row is None:                     # no worker row at all: everything reports offline, nothing crashes
            return self.no_worker
        if row["builtin"] and self.builtin_client is not None:
            return self.builtin_client
        key = (row["kind"], row["url"], row["token"], row["model"])
        cached = self._clients.get(row["id"])
        if cached and cached[0] == key:
            return cached[1]
        if cached:
            asyncio.ensure_future(cached[1].aclose())
        if row["kind"] == "native":
            c = WorkerClient(row["url"], row["token"] or "")
        else:
            c = OpenAICompatWorker(row["url"], row["token"], row["model"], tmp_dir=self.tmp_dir,
                                   transport=self.transport)
        self._clients[row["id"]] = (key, c)
        return c

    def default_client(self) -> TranscriptionWorker:
        return self.client(self.store.default())

    async def aclose(self) -> None:
        for _, c in self._clients.values():
            await c.aclose()
        if self.builtin_client is not None:
            await self.builtin_client.aclose()

    # --- probes (cached) ---
    async def probe(self, row, force: bool = False) -> dict:
        hit = self._probes.get(row["id"])
        if hit and not force and time.monotonic() - hit[0] < self.ttl:
            return hit[1]
        info = await self._probe(row)
        self._probes[row["id"]] = (time.monotonic(), info)
        return info

    async def _probe(self, row) -> dict:
        base = {"status": "offline", "device": None, "model_line": None, "latency_ms": None, "error": None,
                "backend": None, "model": None, "models": None, "models_capable": False, "last_seen_at": None}
        prev = self._probes.get(row["id"], (0, {}))[1]
        base["last_seen_at"] = prev.get("last_seen_at")
        base["idle_mode"] = prev.get("idle_mode")     # MI: a failed probe keeps the last known mode (Live's warm)
        t0 = time.monotonic()
        try:
            client = self.client(row)
            if row["kind"] == "native":
                h = await client.health()
                self.restarts.note_process(row["id"], h)
                listed = h.get("models")
                info = {"status": _status_from_native(h), "device": h.get("device"),
                        "backend": h.get("backend", "mlx"), "model": h.get("model"),
                        "models": listed, "models_capable": bool(listed),
                        "model_line": " · ".join(x for x in (h.get("device"), h.get("model"),
                                                             f"{(h.get('backend') or 'mlx').upper()} "
                                                             f"{h.get('dtype', '')}".strip()) if x),
                        "health": h, "idle_mode": idle_mode(h)}
            else:
                p = await client.probe()
                listed = p.get("model_info")
                info = {"status": "ready", "device": p.get("device"), "backend": "openai_compatible",
                        "model": p.get("default_model") or row["model"], "models": listed,
                        "models_capable": bool(p.get("models_capable")),
                        "model_line": " · ".join(x for x in (p.get("device"), row["model"] or p.get("default_model"),
                                                             "OpenAI-compatible") if x),
                        "idle_mode": idle_mode(p)}   # MI: Live's keep-warm when /health fails (`cached_idle_mode`)
            info["latency_ms"] = round((time.monotonic() - t0) * 1000)
            info["last_seen_at"] = now_iso()
            self.store.set_models_capable(row["id"], info["models_capable"])
            return {**base, **info}
        except WorkerAuthError as e:
            return {**base, "status": "auth_failed", "error": str(e)}
        except WorkerModelMissing as e:
            return {**base, "status": "model_missing", "error": str(e)}
        except WorkerBusy as e:
            return {**base, "status": "busy", "error": str(e)}
        except WorkerError as e:
            return {**base, "status": "offline", "error": str(e)}

    async def model_installed(self, row, model_id: str | None) -> bool | None:
        """True/False when the worker lists that model (native repo id or model-managing worker id); None when
        unknown (offline, plain OpenAI-compatible server, older native worker)."""
        if row is None or not model_id:
            return None
        probe = await self.probe(row)
        if probe.get("status") in ("offline", "auth_failed"):
            # The worker cannot say what it has, so the job queues and the worker decides when it comes back.
            # (Answering "not downloaded" here rejected every upload during a worker restart, and a 50 ms
            # probe-cache hit could flip the same upload between 409 and 201.)
            return None
        h = probe.get("health") or {}
        listed = probe.get("models") or h.get("models") or []
        for m in listed:
            if m.get("id") == model_id:
                return bool(m.get("present"))
        if row["kind"] == "native":
            if h.get("model_id") == model_id:
                return bool(h.get("model_present", True))
            # A worker from before P3.7 (no `models` in /health) ignores X-Options `model` and would silently use
            # its own model, so any other model counts as not available until the worker is restarted.
            return False if "models" not in h else None
        return None       # a plain server uses its configured model; nothing to check

    def mark(self, wid: str, status: str, error: str | None = None) -> None:
        """Remember a failure seen during a job (so routing skips the worker until the next probe)."""
        prev = self._probes.get(wid, (0, {}))[1]
        self._probes[wid] = (time.monotonic(), {**prev, "status": status, "error": error})

    def cached_idle_mode(self, wid: str) -> str | None:
        """MI: the idle mode (`worker_client.idle_mode`) from the last good probe of a worker, without a request;
        None when it was never read (a failed probe keeps the last known one)."""
        return self._probes.get(wid, (0, {}))[1].get("idle_mode")

    def forget_probe(self, wid: str) -> None:
        self._probes.pop(wid, None)

    def forget(self, wid: str) -> None:
        self._probes.pop(wid, None)
        self.store.forget_capability(wid)
        c = self._clients.pop(wid, None)
        if c:
            asyncio.ensure_future(c[1].aclose())

    # --- public shape ---
    def available(self, row) -> bool:
        """BUG-12: False for the builtin native "This Mac" worker on a host known not to be a Mac: it is an MLX
        worker, it can never run there, so no list offers it. Unknown platform keeps the old behaviour."""
        if not row["builtin"]:
            return True
        try:
            platform = self.platform_fn()
        except Exception:                                   # noqa: BLE001 - an unreadable file is "unknown"
            return True
        return platform in (None, "unknown", "darwin")

    def to_public(self, row, probe: dict) -> dict:
        ok = self.available(row)
        setup = self.setup_state_fn() if row["builtin"] and probe["status"] == "offline" else "ready"
        not_set_up = bool(row["enabled"]) and setup in ("missing", "app-only")
        return {"id": row["id"], "name": row["name"], "kind": row["kind"], "url": row["url"],
                "has_token": bool(row["token"]), "token_hint": token_hint(row["token"]), "model": row["model"],
                "is_default": bool(row["is_default"]), "enabled": bool(row["enabled"]), "builtin": bool(row["builtin"]),
                "status": "not_set_up" if not_set_up else probe["status"] if row["enabled"] else "offline",
                "device": probe.get("device"), "model_line": probe.get("model_line"),
                "latency_ms": probe.get("latency_ms"), "last_seen_at": probe.get("last_seen_at"),
                # app-only (decision 27): "not set up (app-only mode)" without the connection error
                "error": None if setup == "app-only" and not_set_up else probe.get("error"),
                # P7 dual-model: a worker that manages models per request (native, or our CUDA worker)
                "models_capable": bool(probe.get("models_capable")),
                "models": probe.get("models") or None,
                "status_note": "app-only mode" if setup == "app-only" and not_set_up else None,
                # BUG-12: false (+ reason "not_this_platform") for the Mac-only builtin row on a Linux host
                "available": ok, "reason": None if ok else "not_this_platform"}

    async def public(self, row, force: bool = False) -> dict:
        return self.to_public(row, await self.probe(row, force))

    async def list_public(self) -> list[dict]:
        rows = self.store.rows()
        probes = await asyncio.gather(*(self.probe(r) for r in rows))
        return [self.to_public(r, p) for r, p in zip(rows, probes)]

    async def ready_count(self, force: bool = False) -> int:
        rows = [r for r in self.store.rows() if r["enabled"]]
        probes = await asyncio.gather(*(self.probe(r, force) for r in rows))
        return sum(p["status"] == "ready" for p in probes)

    # --- routing ---
    def target(self, requested_id: str | None):
        r = self.store.row(requested_id)
        if r is not None and r["enabled"]:
            return r
        return self.store.default()

    async def pick(self, requested_id: str | None, busy: set[str]):
        """(row, client) to run a job on now, or None to keep it queued.
        The requested (else default) worker is used when it is ready. If it is busy, the job waits for it.
        If it is offline / model missing / auth failed and routing is next_ready, the next ready worker in list
        order is used instead."""
        target = self.target(requested_id)
        if target is None:
            return None
        st = "busy" if target["id"] in busy else (await self.probe(target))["status"]
        if st == "ready":
            return target, self.batch_client(target)
        if st == "busy" or self.store.routing()["fallback"] != "next_ready":
            return None
        for r in self.store.rows():
            if r["id"] == target["id"] or not r["enabled"] or r["id"] in busy:
                continue
            if (await self.probe(r))["status"] == "ready":
                log.info("routing: %s is %s, falling back to %s", target["name"], st, r["name"])
                return r, self.batch_client(r)
        return None


class WorkerGate:
    """App-side arbiter for one worker (the native worker serves one request at a time).

    batch: waits its turn; yields to live slices that are already waiting (live has priority over the *next*
           batch call), but a batch call in flight is never interrupted.
    live:  never waits for batch: if a batch call is in flight -> LiveBusy (the API answers 409 busy)."""

    def __init__(self):
        self._lock = asyncio.Lock()
        self.holder: str | None = None          # "batch" | "live"
        self.live_waiting = 0
        self._live_done = asyncio.Event()
        self._live_done.set()

    @property
    def busy_with_batch(self) -> bool:
        return self._lock.locked() and self.holder == "batch"

    async def acquire_batch(self) -> None:
        while True:
            await self._live_done.wait()            # live slices first
            await self._lock.acquire()
            if self.live_waiting:                    # a live slice arrived meanwhile: let it go first
                self._lock.release()
                await asyncio.sleep(0)
                continue
            self.holder = "batch"
            return

    async def acquire_live(self) -> None:
        if self.busy_with_batch:
            raise LiveBusy("the worker is transcribing a batch chunk")
        self.live_waiting += 1
        self._live_done.clear()
        try:
            await self._lock.acquire()               # only ever waits for another live slice
        finally:
            self.live_waiting -= 1
            if not self.live_waiting:
                self._live_done.set()
        self.holder = "live"

    def release(self) -> None:
        self.holder = None
        self._lock.release()


class LiveBusy(Exception):
    pass


class GatedWorker:
    """Wraps a worker client: every batch transcribe/detect goes through the worker's gate."""

    def __init__(self, client, gate: WorkerGate):
        self._c, self.gate = client, gate

    def __getattr__(self, name):
        return getattr(self._c, name)

    async def transcribe(self, *a, **kw):
        await self.gate.acquire_batch()
        try:
            return await self._c.transcribe(*a, **kw)
        finally:
            self.gate.release()

    async def detect(self, *a, **kw):
        await self.gate.acquire_batch()
        try:
            return await self._c.detect(*a, **kw)
        finally:
            self.gate.release()
