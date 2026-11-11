"""#50 S1: setting a worker up on *another* machine, by pairing it with this app.

The owner picks a target in the console; the app prints **one command and one code** and waits. On the other
machine the owner runs that command (`worker/agent/install.sh`, served by `GET /api/worker/install.sh`), which
checks the machine, installs and starts the worker, and calls back here. This app never opens a connection to
that machine and holds no credentials for it (owner decision 50a = C, no SSH in v1).

Wire contract (S1; the web card is S2):

    POST /api/workers/setup                 -> 201 {id, code, expires_at, command, app_url, ...}
    GET  /api/workers/setup/{id}            -> live progress for the wizard (50i polling, 1 s)
    POST /api/workers/setup/{id}/cancel     -> stop waiting; the code dies, the machine keeps what it installed
    POST /api/worker/pair                   -> the agent's callback (code first time, then its issued token)
    GET  /api/worker/install.sh             -> the agent script itself (text/x-shellscript, no caching)
    GET  /api/worker/bundle.tar.gz          -> (#50 S3) the worker files a Mac without a worker installs; only with
                                               the token a live Mac setup was issued; byte-stable per image

Pairing: the first callback consumes the code and gets a **freshly generated worker token** (never the app's own
`WORKER_TOKEN`, never the code again). Every later callback authenticates with that token
(`X-Worker-Token` or `Authorization: Bearer`), so the code is single use and short lived (30 min). Neither the
code nor the token is ever logged, and the progress payload never carries them.

A setup lives in memory only: a code is good for 30 minutes and used once, and a restart of this container can
only cancel a setup that is already in flight — the agent then exits with "that code isn't valid any more" and
nothing is left half-registered (a worker row is created only when the app has reached the worker itself).
"""
import asyncio
import gzip
import hashlib
import hmac
import io
import logging
import os
import secrets
import tarfile
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from urllib.parse import urlparse

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel, Field

from .auth import is_loopback
from .client_ip import request_client_ip
from .ids import ulid
from .worker_client import OpenAICompatWorker, WorkerAuthError, WorkerClient, WorkerError, WorkerOffline
from .worker_dashboard import safe_host
from .workers import WorkerInvalid

log = logging.getLogger(__name__)

CODE_TTL_S = 30 * 60          # the design's "Expires in 29:41"
LOG_LINES = 4                 # the wizard shows the last four lines (50c)
MAX_LINE = 300
MAX_SETUPS = 20               # bounded memory; finished/expired ones are pruned first
PAIR_LIMIT = 30               # pairing calls per address per window (a wrong code must not be brute-forced)
PAIR_WINDOW_S = 60
PAIR_TRACKED_MAX = 2048       # addresses remembered at once (W3: an IPv6 scan must not grow the table)
MAX_LOG_LINES = 8             # what one callback may add to the log tail (the card shows the last 4)
VERIFY_TIMEOUT_S = 12.0
VERIFY_TRIES = 2

STEP_NAMES = (
    "Checking the machine",
    "Installing the worker",
    "Starting the worker",
    "Reaching it from this app",
    "Downloading the model",
    "Testing the connection",
)

# The agent's own phases (worker/agent/install.sh) -> (the phase this API reports, the step that becomes current).
# "checking" is the agent's first callback, before it has installed anything: the API has no separate phase for it
# (the enum in the S1 contract starts at `waiting`), so it reports `installing` with step 1 current.
AGENT_PHASES = {
    "checking": ("installing", 1),
    "installing": ("installing", 2),
    "starting": ("starting", 3),
    "registering": ("registering", 4),
    "downloading": ("downloading", 5),
    "testing": ("testing", 6),
    "ready": ("done", 6),
    "failed": ("failed", None),
    "cancelled": ("cancelled", None),
}
RUNNING_PHASES = ("waiting", "installing", "starting", "registering", "downloading", "testing")
TERMINAL_PHASES = ("done", "failed", "cancelled")      # frozen: a finished setup can never be reopened (D3)
TARGET_KINDS = {"nvidia": "openai_compatible", "mac": "native"}
MACHINE_FIELDS = ("hostname", "os", "arch", "gpu", "docker", "python")

# No I/O in the alphabet: a copied code that reads as a pair can still be typed back correctly.
CODE_LETTERS = "ABCDEFGHJKLMNPQRSTUVWXYZ"
CODE_CHARS = CODE_LETTERS + "23456789"

LOOPBACK_MESSAGE = (
    "this app is only reachable on 127.0.0.1, so a worker on another machine cannot call it back — set "
    "APP_BIND=0.0.0.0 in .env and run `make up` (or `make up-tls`), then print a new command")
UNREACHABLE_HOST_MESSAGE = (
    "open this page at the app's LAN address (for example http://192.168.1.50:8010), not localhost — the command "
    "must contain an address the other machine can reach")
PLAIN_HTTP_NOTE = ("Plain HTTP on your LAN: the code pairs that one machine with this app and expires in 30 "
                   "minutes. Nothing leaves your network.")
ALIAS_HOSTS = {"host.docker.internal", "gateway.docker.internal", "0.0.0.0", "::"}


def _clean(text, limit: int = MAX_LINE) -> str:
    """One log/error line: no control characters, collapsed spaces, capped."""
    if text is None:
        return ""
    if not isinstance(text, str):
        text = str(text)
    out = "".join(ch if ch.isprintable() or ch == " " else " " for ch in text)
    return " ".join(out.split())[:limit]


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def new_code() -> str:
    """`KITE-7M42`: four letters, a dash, four letters/digits."""
    word = "".join(secrets.choice(CODE_LETTERS) for _ in range(4))
    tail = "".join(secrets.choice(CODE_CHARS) for _ in range(4))
    return f"{word}-{tail}"


def new_token(worker_token: str = "") -> str:
    """An app-issued worker token: 43 URL-safe characters, never equal to this app's own WORKER_TOKEN."""
    while True:
        token = secrets.token_urlsafe(32)
        if not worker_token or not hmac.compare_digest(token.encode(), worker_token.encode()):
            return token


def _split_host(raw: str) -> tuple[str, str]:
    """`host[:port]` from a Host header -> (validated host, validated port or ""). Both empty when unusable."""
    raw = (raw or "").strip()
    if not raw:
        return "", ""
    port = ""
    if raw.startswith("["):
        host, _, rest = raw[1:].partition("]")
        port = rest[1:] if rest.startswith(":") else ""
    elif raw.count(":") == 1:
        host, port = raw.split(":", 1)
    else:
        host = raw
    host = safe_host(host)
    if port and not (port.isdigit() and 0 < int(port) < 65536):
        return "", ""
    return host, port


def app_origin(request: Request) -> tuple[str | None, str]:
    """(the app's URL as another machine must reach it, "") or (None, the sentence explaining why not).

    Refused up front (the design's `fail-loopback`) rather than left to time out:
      * the printed URL is loopback or a container alias — that machine can never call it back;
      * the app is published on loopback only (`APP_BIND`, see also the warning in main.py) **and** the request
        did not come through a proxy — a front proxy (the optional TLS container) is what makes a loopback-bound
        app reachable, so its presence is taken as evidence and the forwarded host is used instead.
    """
    # The bind is checked first: an app published only on loopback is the common cause, and it is the one whose
    # fix the owner can act on (the host check below would blame the address bar instead). Only an *actual*
    # `X-Forwarded-Host` counts as evidence of a proxy: `X-Forwarded-For`/`X-Real-IP` are one header any client
    # can invent, while the host we would print comes from `X-Forwarded-Host` in the first place.
    proxied = bool((request.headers.get("x-forwarded-host") or "").strip())
    bind = (os.environ.get("APP_BIND") or "127.0.0.1").strip()
    if is_loopback(bind) and not proxied:
        return None, LOOPBACK_MESSAGE
    raw = (request.headers.get("x-forwarded-host") or request.headers.get("host") or "").split(",")[0].strip()
    host, port = _split_host(raw)
    if not host or is_loopback(host) or host.lower() in ALIAS_HOSTS:
        return None, UNREACHABLE_HOST_MESSAGE
    scheme = (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower()
    if scheme not in ("http", "https"):
        scheme = request.url.scheme if request.url.scheme in ("http", "https") else "http"
    return f"{scheme}://{host}{':' + port if port else ''}", ""


def row_url(target: str, url: str) -> str:
    """The worker row's URL from what the agent reports (its root): `/v1` for the OpenAI-compatible CUDA worker."""
    u = (url or "").strip().rstrip("/")
    if not u.lower().startswith(("http://", "https://")):
        raise WorkerInvalid("url must be an http(s) URL")
    if target == "nvidia" and not u.lower().endswith("/v1"):
        u += "/v1"
    return u


def _port_of(url: str) -> int:
    u = urlparse(url)
    return u.port or (443 if u.scheme == "https" else 80)


def _shown(url: str) -> str:
    u = urlparse(url)
    return u.netloc or url


def _named(info: dict, keys) -> bool:
    """True when one of `keys` carries a value in `info` (present-but-`null` is not evidence of a worker)."""
    return any(info.get(k) is not None for k in keys)


def _verify_failed(reason: str | None, url: str, why: str | None) -> str:
    """One sentence for the four ways `_verify` can fail — they have four different fixes (W2/W3)."""
    shown = _shown(url)
    tail = f" ({why})" if why else ""
    if reason == "auth":
        return (f"The worker at {shown} refused the token this app issued{tail} — check that WORKER_TOKEN in "
                "worker/cuda/.env on that machine is the token this app issued, then print a new command.")
    if reason == "server":
        return (f"The worker at {shown} answered with an error{tail} — check its own log on that machine "
                "(docker compose -f worker/cuda/docker-compose.yaml logs), then run the command again.")
    if reason == "not_a_worker":
        return (f"Something answers at {shown}, but it does not look like a worker{tail} — check that the address "
                "is the worker's own port and not another service, then print a new command.")
    return (f"The worker runs on that machine, but this app can't reach it at {shown}{tail}. Open port "
            f"{_port_of(url)} on that machine's firewall, or check that both machines are on the same network.")


@dataclass
class Setup:
    id: str
    target: str
    name: str
    code: str | None
    created: float
    expires_at: float
    phase: str = "waiting"        # the API enum (AGENT_PHASES values)
    step: int = 1                 # 1..6, never moves backwards
    detail: str | None = None     # the current step's live line
    pct: int | None = None
    token: str | None = None      # issued once, kept server-side, never rendered
    started_at: float | None = None
    machine: dict = field(default_factory=dict)
    log: deque = field(default_factory=lambda: deque(maxlen=LOG_LINES))
    error: str | None = None
    worker_id: str | None = None
    worker_url: str | None = None
    worker_status: str | None = None
    cancelled: bool = False


class WorkerSetupStore:
    """The pairing codes and their progress (in memory, see the module docstring)."""

    def __init__(self, services):
        self.svc = services
        self._setups: dict[str, Setup] = {}
        self._lock = threading.Lock()
        self._hits: dict[str, deque] = {}

    # --- lifecycle ---------------------------------------------------------------------------------------------
    def create(self, target: str, name: str | None) -> Setup:
        now = time.time()
        with self._lock:
            self._prune(now)
            code = new_code()
            while any(s.code == code for s in self._setups.values()):
                code = new_code()      # a live duplicate would let one code claim the wrong setup
            s = Setup(id=ulid(), target=target, name=_clean(name, 80) or _default_name(target),
                      code=code, created=now, expires_at=now + CODE_TTL_S)
            self._setups[s.id] = s
        log.info("worker setup %s created for %s (code expires in %d min)", s.id, target, CODE_TTL_S // 60)
        return s

    def get(self, sid: str) -> Setup | None:
        return self._setups.get(sid)

    def cancel(self, sid: str) -> Setup | None:
        with self._lock:
            s = self._setups.get(sid)
            if s is None:
                return None
            if s.phase not in TERMINAL_PHASES:      # a finished setup is already over: Cancel changes nothing
                s.cancelled = True
                s.code = None          # the command already printed in the owner's window is dead
                s.phase = "cancelled"
                s.detail = None
                s.pct = None
        log.info("worker setup %s cancelled", sid)
        return s

    def _prune(self, now: float) -> None:
        """Keep the store bounded (D2): dropped when stale, then finished-first, then oldest.

        A *waiting* setup is evicted too when the cap is reached: its code dies with it (a later callback gets
        401 "not valid"), which is the honest trade for bounded memory — 20 concurrent setups is already far
        beyond what one owner starts.
        """
        for sid, s in list(self._setups.items()):
            if now > s.expires_at + 6 * 3600:
                del self._setups[sid]
        if len(self._setups) < MAX_SETUPS:
            return
        # finished setups first, then the oldest waiting/installing ones
        for s in sorted(self._setups.values(), key=lambda x: (x.phase in RUNNING_PHASES, x.created)):
            if len(self._setups) < MAX_SETUPS:
                break
            del self._setups[s.id]
            log.info("worker setup %s evicted (the store keeps %d setups at most)", s.id, MAX_SETUPS)

    # --- the agent's two credentials ---------------------------------------------------------------------------
    def note_hit(self, ip: str) -> bool:
        """Rate limit per address: False when this caller must wait (a wrong code is not free to guess)."""
        now = time.time()
        with self._lock:
            q = self._hits.get(ip)
            if q is None:
                q = self._hits[ip] = deque()
            while q and now - q[0] > PAIR_WINDOW_S:
                q.popleft()
            if len(q) >= PAIR_LIMIT:
                return False
            q.append(now)
            # W3: bound the *table*, not only each window. An entry whose newest hit is outside the window is
            # dead as a whole (that is what a source address that stopped calling looks like), so pruning by
            # `v[-1]` — not by "empty" — is what keeps a scan from many addresses from growing this.
            if len(self._hits) > PAIR_TRACKED_MAX:
                for key in [k for k, v in self._hits.items() if not v or now - v[-1] > PAIR_WINDOW_S]:
                    del self._hits[key]
                while len(self._hits) > PAIR_TRACKED_MAX:
                    self._hits.pop(next(iter(self._hits)))     # the oldest address inserted
            return True

    def claim(self, code: str) -> tuple["Setup | None", int, str]:
        """(setup, 200, "") on the first callback for a code — the code is consumed and a token issued."""
        code = (code or "").strip().upper()
        if not code:
            return None, 401, "a pairing code is required"
        now = time.time()
        with self._lock:
            match = None
            for s in self._setups.values():
                if s.code and hmac.compare_digest(s.code.encode(), code.encode()):
                    match = s
                    break
            if match is None:
                return None, 401, "that pairing code is not valid"
            if match.cancelled:
                return None, 409, "this setup was cancelled in the app"
            if now >= match.expires_at:
                return None, 401, "that pairing code has expired — print a new command in the app"
            if match.token:
                return None, 409, "that pairing code has already been used"
            match.token = new_token(getattr(self.svc.settings, "worker_token", "") or "")
            match.started_at = now
        log.info("worker setup %s paired (worker token issued)", match.id)
        return match, 200, ""

    def by_token(self, token: str) -> tuple["Setup | None", int, str]:
        token = (token or "").strip()
        if not token:
            return None, 401, "a pairing token is required"
        for s in list(self._setups.values()):
            if s.token and hmac.compare_digest(s.token.encode(), token.encode()):
                if s.cancelled:
                    return None, 409, "this setup was cancelled in the app"
                return s, 200, ""
        return None, 401, "unknown pairing token"

    # --- the agent's progress ----------------------------------------------------------------------------------
    async def apply(self, s: Setup, body: "PairBody") -> dict:
        """Store one callback; `ready` also verifies the worker and creates/updates its row."""
        if body.machine:
            s.machine = {k: _clean(v, 200) for k, v in body.machine.model_dump().items() if v}
        if body.log:
            lines = body.log if isinstance(body.log, list) else str(body.log).splitlines()
            # the posted body is capped as well: a caller can add at most MAX_LOG_LINES lines of 2*MAX_LINE
            # characters each, and only the tail of those is kept (the card shows 4)
            for line in [str(x)[:MAX_LINE * 2] for x in lines[-MAX_LOG_LINES:]]:
                text = _clean(line)
                if text:
                    s.log.append(text)
        phase = (body.phase or "").strip().lower()
        if not phase:
            return {}                              # a heartbeat: machine/log only
        if phase not in AGENT_PHASES:
            raise ValueError(f"phase must be one of {', '.join(AGENT_PHASES)}")
        api_phase, step = AGENT_PHASES[phase]
        s.started_at = s.started_at or time.time()
        if s.phase in TERMINAL_PHASES:              # done / failed / cancelled: a new setup is needed (D3)
            return {}
        if step is not None and step < s.step:      # a stale report never moves the card backwards
            return {}
        s.detail = _clean(body.detail) or None
        s.pct = body.pct if isinstance(body.pct, int) and 0 <= body.pct <= 100 else None
        if step is not None and api_phase != "done":
            # `ready` is not progress yet: step 6 is only reached once this app has verified the worker, so a
            # failed verification lands on `max(step, 4)` instead of jumping past the steps it never did.
            s.step = max(s.step, step)
        if phase in ("failed", "cancelled"):
            s.phase = api_phase
            s.detail = None
            s.pct = None
            s.error = _clean(body.error, 500) or _clean(body.detail, 500) or "the setup stopped on that machine"
            return {"verified": False, "error": s.error}
        if api_phase == "done":
            return await self._finish(s, body.url)
        s.phase = api_phase
        return {}

    async def _finish(self, s: Setup, url: str | None) -> dict:
        """The worker says it is ready: verify it *from this app* before it becomes a row (design 50d/50i)."""
        kind = TARGET_KINDS[s.target]
        if not url:
            s.phase, s.step = "failed", max(s.step, 4)
            s.error = "the install script reported the worker ready without saying where it is"
            return {"verified": False, "error": s.error}
        try:
            target_url = row_url(s.target, url)
        except WorkerInvalid:
            s.phase, s.step = "failed", max(s.step, 4)
            s.error = f"that is not an address this app can use: {_clean(url, 120)}"
            return {"verified": False, "error": s.error}
        ok, reason, why = await self._verify(kind, target_url, s.token or "")
        if not ok:
            # `step` never goes backwards: a `ready` that arrives at step 6 (after `testing`) fails at step 6,
            # not back at 4.
            s.phase, s.step = "failed", max(s.step, 4)
            s.detail, s.pct = None, None
            s.error = _verify_failed(reason, target_url, why)
            return {"verified": False, "error": s.error}
        name = s.name or _default_name(s.target)
        try:
            row = self.svc.workers.row(s.worker_id) if s.worker_id else None
            if row is None:
                row = self.svc.workers.create(name=name, kind=kind, url=target_url, token=s.token,
                                              is_default=False)
            else:
                row = self.svc.workers.update(row["id"], {"name": name, "kind": kind, "url": target_url,
                                                          "token": s.token})
        except WorkerInvalid as e:
            s.phase, s.step = "failed", 5
            s.error = f"this app could not save the worker: {e}"
            return {"verified": False, "error": s.error}
        s.worker_id, s.worker_url, s.worker_status = row["id"], target_url, "ready"
        s.phase, s.step, s.detail, s.pct, s.error = "done", 6, None, None, None
        self.svc.pool.forget_probe(row["id"])
        self.svc.runner.notify()
        log.info("worker setup %s: %s worker %s is ready", s.id, kind, row["id"])
        return {"verified": True, "worker": self.worker_view(s), "error": None}

    async def _verify(self, kind: str, url: str, token: str) -> tuple[bool, str | None, str | None]:
        """(ok, reason, detail) — a token-authenticated probe from this app, twice (the worker may be starting).

        `reason`, when not ok, is one of `auth` (it answered but refused the token this app issued, W2),
        `unreachable` (nothing on that port), `server` (it answered with an error) or `not_a_worker` (something
        answers, but neither `/v1/models` nor a worker `/health` did, W3) — reachable is not the same as being a
        worker, and the four cases get four different sentences.
        """
        reason, detail = "unreachable", None
        for attempt in range(1, VERIFY_TRIES + 1):
            client = (WorkerClient(url, token) if kind == "native"
                      else OpenAICompatWorker(url, token, None, tmp_dir=self.svc.tmp,
                                              transport=self.svc.pool.transport))
            try:
                if kind == "native":
                    h = await asyncio.wait_for(client.health(), VERIFY_TIMEOUT_S)
                    if not _named(h, ("online", "model", "device", "backend", "model_present", "models",
                                      "model_id")):
                        return False, "not_a_worker", "its /health is not a worker's health"
                else:
                    p = await asyncio.wait_for(client.probe(), VERIFY_TIMEOUT_S)
                    if p.get("models") is None and not _named(p, ("device", "model_info", "default_model",
                                                                  "backend")):
                        # probe() swallows a failing /models and tries the root, so a server that 404s
                        # everything would otherwise look reachable: require a JSON 200 (/v1/models) or a
                        # worker /health that actually named something.
                        return False, "not_a_worker", "no /v1/models list and no worker /health"
                return True, None, None
            except WorkerAuthError as e:
                reason, detail = "auth", _clean(str(e), 200)
            except WorkerOffline as e:
                text = _clean(str(e), 200)
                reason, detail = ("server" if "answered 5" in text else "unreachable"), text
            except WorkerError as e:
                reason, detail = "server", _clean(str(e), 200)
            except asyncio.TimeoutError:
                reason, detail = "unreachable", "it did not answer in time"
            finally:
                await client.aclose()
            if attempt < VERIFY_TRIES:
                await asyncio.sleep(1.0)
        return False, reason, detail

    # --- the payloads ------------------------------------------------------------------------------------------
    def worker_view(self, s: Setup) -> dict | None:
        if not s.worker_id:
            return None
        return {"id": s.worker_id, "name": s.name, "url": s.worker_url,
                "status": s.worker_status or "unknown"}

    def progress(self, s: Setup, now: float | None = None) -> dict:
        now = time.time() if now is None else now
        phase = s.phase
        if phase == "waiting" and now >= s.expires_at:
            phase = "expired"          # only the *waiting* expires; a setup already running keeps going
        steps = []
        for n, name in enumerate(STEP_NAMES, start=1):
            if phase == "done" or n < s.step:
                state = "done"
            elif n == s.step:
                state = {"failed": "failed", "cancelled": "pending",
                         "expired": "pending"}.get(phase, "current")
            else:
                state = "pending"
            steps.append({"n": n, "name": name, "state": state,
                          "detail": s.detail if (n == s.step and state == "current") else None})
        error = s.error
        if phase == "expired" and not error:
            error = "That pairing code expired before the other machine called back — print a new command in the app."
        return {
            "id": s.id, "target": s.target, "name": s.name,
            "phase": phase, "step": s.step, "steps": steps,
            "detail": s.detail if phase in RUNNING_PHASES and phase != "waiting" else None,
            "pct": s.pct,
            "log_tail": list(s.log),
            "elapsed_s": max(0, int(now - (s.started_at or s.created))),
            "machine": dict(s.machine) or None,
            "worker": self.worker_view(s),
            "error": error if phase in ("failed", "cancelled", "expired") else None,
            "expires_at": _iso(s.expires_at),
            "expires_in_s": max(0, int(s.expires_at - now)),
        }


def _default_name(target: str) -> str:
    return "GPU worker" if target == "nvidia" else "Mac worker"


def _err(status: int, message: str) -> JSONResponse:
    return JSONResponse({"error": message, "detail": message}, status_code=status,
                        headers={"Cache-Control": "no-store"})


# --- request bodies --------------------------------------------------------------------------------------------
class SetupBody(BaseModel):
    target: str = Field(..., max_length=20)
    name: str | None = Field(None, max_length=80)


class MachineInfo(BaseModel):
    hostname: str | None = Field(None, max_length=200)
    os: str | None = Field(None, max_length=200)
    arch: str | None = Field(None, max_length=200)
    gpu: str | None = Field(None, max_length=200)
    docker: str | None = Field(None, max_length=200)
    python: str | None = Field(None, max_length=200)


class PairBody(BaseModel):
    code: str | None = Field(None, max_length=40)
    machine: MachineInfo | None = None
    phase: str | None = Field(None, max_length=20)
    detail: str | None = Field(None, max_length=500)
    error: str | None = Field(None, max_length=500)
    log: list[str] | str | None = None
    url: str | None = Field(None, max_length=500)
    pct: int | None = None


# #50 S3: the exact members of the Mac worker bundle (name, mode). An allow-list, not a directory walk: nothing
# else in the folder can ever leave through this route, and a missing file is a broken build (503), not a short one.
BUNDLE_FILES = (
    ("worker/worker.py", 0o644),
    ("worker/cuda/idletimers.py", 0o644),
    ("worker/paired_tokens.py", 0o644),
    ("worker/supervisor.sh", 0o755),
    ("worker/setup.sh", 0o755),
    ("worker/run-worker.sh", 0o755),
    ("worker/parakeet-requirements.txt", 0o644),
)


_BUNDLE_CACHE: dict = {}


def build_bundle(root: str) -> tuple[bytes, str, str]:
    """-> (tar.gz bytes, BUNDLE_VERSION, sha256 of the bytes). Deterministic: sorted members, mtime 0, owner 0,
    ustar headers, a gzip header without a name or a time, so the same files give the same bytes every time.
    Cached until a member's size or mtime changes. Raises OSError when a file is missing."""
    stamp = tuple((name, st.st_size, st.st_mtime_ns)
                  for name, _mode in sorted(BUNDLE_FILES)
                  for st in (os.stat(os.path.join(root, name)),))
    hit = _BUNDLE_CACHE.get(root)
    if hit and hit[0] == stamp:
        return hit[1]
    result = _build_bundle(root)
    _BUNDLE_CACHE.clear()
    _BUNDLE_CACHE[root] = (stamp, result)
    return result


def _build_bundle(root: str) -> tuple[bytes, str, str]:
    files = []
    for name, mode in sorted(BUNDLE_FILES):
        with open(os.path.join(root, name), "rb") as fh:
            files.append((name, mode, fh.read()))
    digest = hashlib.sha256()
    for name, _mode, data in files:
        digest.update(name.encode() + b"\0" + data)
    version = digest.hexdigest()
    members = [("BUNDLE_VERSION", 0o644, (version + "\n").encode())] + files
    raw = io.BytesIO()
    with gzip.GzipFile(fileobj=raw, mode="wb", mtime=0, compresslevel=9) as gz:
        with tarfile.open(fileobj=gz, mode="w", format=tarfile.USTAR_FORMAT) as tar:
            for name, mode, data in members:
                info = tarfile.TarInfo(name)
                info.size, info.mode, info.mtime = len(data), mode, 0
                info.uid = info.gid = 0
                info.uname = info.gname = ""
                tar.addfile(info, io.BytesIO(data))
    blob = raw.getvalue()
    return blob, version, hashlib.sha256(blob).hexdigest()


def _presented_token(request: Request) -> str:
    header = (request.headers.get("x-worker-token") or "").strip()
    if header:
        return header
    auth = (request.headers.get("authorization") or "").strip()
    return auth[7:].strip() if auth.lower().startswith("bearer ") else ""


def build_router() -> APIRouter:
    r = APIRouter()

    def store(request: Request) -> WorkerSetupStore:
        return request.app.state.worker_setup

    @r.post("/api/workers/setup", status_code=201)
    async def create_setup(request: Request, body: SetupBody):
        """One code, one command, and the honest cost of the plain-HTTP LAN path (50b/50g)."""
        if body.target not in TARGET_KINDS:
            return _err(422, f"target must be one of {', '.join(TARGET_KINDS)}")
        origin, why = app_origin(request)
        if origin is None:
            return _err(409, why)
        s = store(request).create(body.target, body.name)
        command = (f"curl -fsSL {origin}/api/worker/install.sh | sh -s -- --code {s.code} --app {origin}")
        return JSONResponse(
            {"id": s.id, "target": s.target, "name": s.name, "code": s.code,
             "expires_at": _iso(s.expires_at), "expires_in_s": CODE_TTL_S,
             "app_url": origin, "command": command,
             "plain_http": origin.startswith("http://"), "note": PLAIN_HTTP_NOTE},
            status_code=201, headers={"Cache-Control": "no-store"})

    @r.get("/api/workers/setup/{sid}")
    async def setup_progress(request: Request, sid: str):
        """Live progress for the 1 s poll (50i): the card renders this, it never derives a step itself."""
        s = store(request).get(sid)
        if s is None:
            return _err(404, "no such setup")
        return JSONResponse(store(request).progress(s), headers={"Cache-Control": "no-store"})

    @r.post("/api/workers/setup/{sid}/cancel")
    async def cancel_setup(request: Request, sid: str):
        st = store(request)
        s = st.cancel(sid)
        if s is None:
            return _err(404, "no such setup")
        return JSONResponse(st.progress(s), headers={"Cache-Control": "no-store"})

    @r.post("/api/worker/pair")
    async def pair(request: Request, body: PairBody):
        """The agent's callback. The code pairs once; every later report carries the issued token."""
        st = store(request)
        ip = request_client_ip(request)        # Q12: the real client behind the HTTPS proxy
        token = _presented_token(request)
        # A bad `phase` is answered before anything is consumed: a typo must not burn a valid code.
        phase = (body.phase or "").strip().lower()
        if phase and phase not in AGENT_PHASES:
            return _err(422, f"phase must be one of {', '.join(AGENT_PHASES)}")
        first = False
        if token:
            s, status, message = st.by_token(token)
            # A *valid* token is never counted (W1: a real install ticks ~1/s for minutes, and 43 random
            # characters cannot be guessed); a wrong one is, so guessing still costs the same budget as a code.
            if s is None and not st.note_hit(ip):
                return _err(429, "too many pairing attempts from this address; try again in a minute")
        else:
            # The code path is the guessable one: 30 attempts per address per minute, as before.
            if not st.note_hit(ip):
                return _err(429, "too many pairing attempts from this address; try again in a minute")
            s, status, message = st.claim(body.code or "")
            first = s is not None
        if s is None:
            return _err(status, message)
        try:
            extra = await st.apply(s, body)
        except ValueError as e:
            return _err(422, str(e))
        out = {"setup_id": s.id, "phase": s.phase, "poll_after_s": 5, **extra}
        if first:
            out["token"] = s.token          # the one time it crosses the wire; the agent writes it to the worker
        if s.worker_url:
            out["worker_url_hint"] = s.worker_url
        return JSONResponse(out, headers={"Cache-Control": "no-store"})

    @r.get("/api/worker/bundle.tar.gz")
    async def worker_bundle(request: Request):
        """The worker files for a Mac that has none (#50 S3). Not public: only the token of a Mac setup that is
        still running opens it (not cancelled, done, failed or expired). Same constant-time check, and the same
        rate limit for wrong tokens, as the pairing callback."""
        st = store(request)
        ip = request_client_ip(request)        # Q12: the real client behind the HTTPS proxy
        s, status, message = st.by_token(_presented_token(request))
        if s is None:
            if not st.note_hit(ip):
                return _err(429, "too many pairing attempts from this address; try again in a minute")
            return _err(status, message)
        if s.target != "mac":
            return _err(403, "the worker bundle is only for a Mac setup")
        if s.phase in TERMINAL_PHASES or time.time() >= s.expires_at:
            return _err(409, "this setup is finished or expired — print a new command in the app")
        root = request.app.state.services.settings.worker_agent_bundle
        try:
            blob, version, sha = build_bundle(root or "/nonexistent")
        except OSError:
            return _err(503, "the worker bundle is not in this build (worker/worker.py and its helpers)")
        return Response(blob, media_type="application/gzip",
                        headers={"X-Bundle-Sha256": sha, "X-Bundle-Version": version, "Cache-Control": "no-store"})

    @r.get("/api/worker/install.sh")
    async def install_script(request: Request):
        """The agent script the printed command fetches (`worker/agent/install.sh`, baked into the image)."""
        path = request.app.state.services.settings.worker_agent_script
        if not path or not os.path.isfile(path):
            return _err(503, "the worker installer is not in this build (worker/agent/install.sh)")
        return FileResponse(path, media_type="text/x-shellscript",
                            headers={"Cache-Control": "no-store"})

    return r
