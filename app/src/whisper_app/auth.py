"""Optional access password for the whole app (owner decision, 2026-10-23).

Unset = exactly the old behaviour (the app is as open as its bind address). Set = every request needs the
password, sent as HTTP Basic (browsers) or `Authorization: Bearer <password>` (OpenAI-compatible clients).
The password is stored as PBKDF2-HMAC-SHA256 (16-byte salt, iterations from AUTH_PBKDF2_ITERATIONS) under
the `access_password` settings key: either the record dict, or `""` for an explicit "off" (which wins over
an APP_PASSWORD env seed on later boots). The hash is never returned by the API.

Exempt: OPTIONS, `GET`/`HEAD /v1/models` (the container healthcheck target), the two #50 S1 machine-facing
paths (`GET /api/worker/install.sh`, `POST /api/worker/pair` — the pairing code is that call's own credential),
item 6's `POST /v1/dictate/pair` (+ `/openai/v1/…`: same idea, exact paths) and requests from loopback (the healthcheck and the stdio MCP proxy run inside the container). The middleware
is a raw ASGI app, not `BaseHTTPMiddleware`: SSE (`/api/events`) and audio streaming must not be buffered.

API keys (api_keys.py): a `wak_…` key (or the legacy `API_KEY`) with the path's scope is accepted next to the
password on `/v1`, `/openai/v1` (scope `v1`) and `/mcp` (scope `mcp`), never on `/api` except `POST /api/jobs` (scope `upload`, #95). With no password set the gate
only applies to a scope whose "Require a key" switch is on (`ApiKeys.required`). Loopback stays trusted. A bad
credential counts toward the per-address lockout like a bad password. Every request the middleware lets through
carries `state["auth_ok"] = True`; the route helper `request_authorized` reads it.

Q12: failures are counted per *client address* (`state["client_ip"]`): the TCP peer, or `X-Real-IP` when the peer is
the HTTPS proxy (client_ip.py). The loopback exemption always looks at the TCP peer.
"""
import asyncio
import base64
import binascii
import hashlib
import hmac
import ipaddress
import json
import logging
import os
import threading
import time

from .api_keys import KEY_RE

log = logging.getLogger(__name__)

SETTINGS_KEY = "access_password"
SCHEME = "pbkdf2_sha256"
SALT_BYTES = 16
DEFAULT_ITERATIONS = 210_000
MIN_PASSWORD_LEN = 8
MAX_PASSWORD_LEN = 200

CACHE_MAX = 16
CACHE_TTL_SEC = 15 * 60
RECORD_TTL_SEC = 2.0     # re-read the DB this often so `make reset-password` applies without a restart
LOCK_WINDOW_SEC = 5 * 60
LOCK_RETRY_AFTER_SEC = 30
FAILS_MAX = 1000

REVOKED_MESSAGE = "Sign-in refused — pair again"
REALM = 'Basic realm="Whisper ASR", charset="UTF-8"'
LOOPBACK_HOSTS = ("127.0.0.1", "::1", "localhost")
OAI_PREFIXES = ("/v1", "/openai/v1")
_UNLOADED = object()


def _now() -> float:
    return time.monotonic()


def _hash(secret: str, salt: bytes, iterations: int) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", secret.encode("utf-8"), salt, iterations)


class AccessGuard:
    """Loads, sets, clears and verifies the one access password (thread-safe, no plaintext at rest)."""

    def __init__(self, db, iterations: int = DEFAULT_ITERATIONS, max_failures: int = 10):
        self.db = db
        self.iterations = max(1, int(iterations))
        self.max_failures = max(1, int(max_failures))
        self._record = _UNLOADED
        self._loaded_at = 0.0
        self.record_ttl = RECORD_TTL_SEC
        self._cache: dict[str, tuple[float, bool]] = {}
        self._fails: dict[str, list[float]] = {}
        self.on_change = None        # #69: called after the password is set or cleared (Services: auth event, then close streams)
        self.pbkdf2_calls = 0        # how many PBKDF2 runs happened (tests assert the cache is used)
        self._lock = threading.Lock()

    # --- storage ---
    def _load(self):
        now = _now()
        if self._record is not _UNLOADED and now - self._loaded_at < self.record_ttl:
            return self._record
        fresh = self.db.get_setting(SETTINGS_KEY)
        changed = fresh != self._record
        was_loaded = self._record is not _UNLOADED
        self._record = fresh
        self._loaded_at = now
        if changed:
            self._forget_attempts()
            if was_loaded:
                self._changed()      # written out of process (reset_password CLI): open consoles hear of it now
        return fresh

    @property
    def password_set(self) -> bool:
        record = self._load()
        if isinstance(record, dict):
            return bool(record)
        return isinstance(record, str) and record != ""

    def _forget_attempts(self) -> None:
        with self._lock:
            self._cache.clear()
            self._fails.clear()

    def set_password(self, secret: str) -> None:
        if not isinstance(secret, str) or not MIN_PASSWORD_LEN <= len(secret) <= MAX_PASSWORD_LEN:
            raise ValueError(f"the access password must be {MIN_PASSWORD_LEN}..{MAX_PASSWORD_LEN} characters")
        salt = os.urandom(SALT_BYTES)
        record = {"scheme": SCHEME, "salt": salt.hex(), "iterations": self.iterations,
                  "hash": _hash(secret, salt, self.iterations).hex()}
        self.db.set_setting(SETTINGS_KEY, record)
        self._record = record
        self._loaded_at = _now()
        self._forget_attempts()
        self._changed()

    def _changed(self) -> None:
        if self.on_change is not None:
            try:
                self.on_change()
            except Exception:                              # noqa: BLE001 - a feed problem never fails the change
                log.exception("access password change hook failed")

    def clear_password(self) -> None:
        was_set = self.password_set
        self.db.set_setting(SETTINGS_KEY, "")
        self._record = ""
        self._loaded_at = _now()
        self._forget_attempts()
        if was_set:
            self._changed()

    def reload(self) -> None:
        """Pick up a record written outside this instance (e.g. `python -m whisper_app.reset_password`)."""
        self._record = self.db.get_setting(SETTINGS_KEY)
        self._loaded_at = _now()
        self._forget_attempts()

    # --- verification ---
    def verify(self, secret: str) -> bool:
        if not isinstance(secret, str) or secret == "":
            return False
        record = self._load()
        if not isinstance(record, dict):
            return False
        key = hashlib.sha256(secret.encode("utf-8")).hexdigest()
        now = _now()
        with self._lock:
            hit = self._cache.get(key)
        if hit is not None and hit[0] > now:
            return hit[1]
        ok = self._check(secret, record)
        if ok:
            with self._lock:
                if len(self._cache) >= CACHE_MAX:
                    for stale in [k for k, v in self._cache.items() if v[0] <= now]:
                        self._cache.pop(stale, None)
                    if len(self._cache) >= CACHE_MAX:
                        self._cache.pop(next(iter(self._cache)))
                self._cache[key] = (now + CACHE_TTL_SEC, True)
        return ok

    def _check(self, secret: str, record: dict) -> bool:
        if record.get("scheme") != SCHEME:
            return False
        try:
            salt = bytes.fromhex(str(record["salt"]))
            iterations = int(record["iterations"])
            expected = bytes.fromhex(str(record["hash"]))
        except (KeyError, TypeError, ValueError):
            log.warning("access password record is malformed; refusing to authenticate")
            return False
        if not salt or iterations < 1 or not expected:
            return False
        with self._lock:
            self.pbkdf2_calls += 1
        return hmac.compare_digest(_hash(secret, salt, iterations), expected)

    # --- per-address lockout (never for loopback: an operator in the container must not lock themselves out) ---
    def locked(self, address: str) -> bool:
        now = _now()
        with self._lock:
            times = [t for t in self._fails.get(address, ()) if now - t < LOCK_WINDOW_SEC]
            if times:
                self._fails[address] = times
            else:
                self._fails.pop(address, None)
            return len(times) >= self.max_failures

    def record_failure(self, address: str) -> None:
        now = _now()
        with self._lock:
            times = [t for t in self._fails.get(address, ()) if now - t < LOCK_WINDOW_SEC]
            times.append(now)
            self._fails[address] = times
            while len(self._fails) > FAILS_MAX:
                self._fails.pop(next(iter(self._fails)))

    def note_success(self, address: str) -> None:
        with self._lock:
            self._fails.pop(address, None)


# --- HTTP credentials (module-level so they can be tested without an app) ---
def basic_secret(header_value: str) -> str | None:
    """Decode a Basic credential: `user:password` -> password; `password:` -> the username (tolerance)."""
    payload = header_value + "=" * (-len(header_value) % 4)
    try:
        raw = base64.b64decode(payload.encode("latin-1"), validate=True)
    except (binascii.Error, ValueError):
        return None
    try:
        decoded = raw.decode("utf-8")
    except UnicodeDecodeError:
        decoded = raw.decode("latin-1")
    user, sep, password = decoded.partition(":")
    if not sep:
        return decoded or None
    return password or user or None


def bearer_secret(header_value: str) -> str | None:
    return header_value.strip() or None


def secret_from_headers(headers) -> str | None:
    """The password from `Authorization`: Basic (password, or username when the password part is empty) or Bearer."""
    auth = ""
    for name, value in headers:
        if name == b"authorization":
            auth = value.decode("latin-1")
            break
    lowered = auth.lower()
    if lowered.startswith("basic "):
        return basic_secret(auth[6:].strip())
    if lowered.startswith("bearer "):
        return bearer_secret(auth[7:])
    return None


def is_loopback(host: str) -> bool:
    if not host:
        return False
    if host in LOOPBACK_HOSTS:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def is_openai_path(path: str) -> bool:
    return any(path == p or path.startswith(p + "/") for p in OAI_PREFIXES)


def scope_for_path(path: str, method: str = "") -> str | None:
    """The API-key scope a path belongs to (`/api` and everything else: None, no key opens it), except #95's
    `upload` scope: exactly `POST /api/jobs`."""
    if method == "POST" and path == "/api/jobs":
        return "upload"
    if is_openai_path(path):
        return "v1"
    if path == "/mcp" or path.startswith("/mcp/"):
        return "mcp"
    return None


def request_authorized(request, scope_name: str = "v1") -> bool:
    """The one route-level check for /v1 handlers (audio, translate, TTS, clean-up): did the gate let this request
    in? The middleware decides and says so in `state["auth_ok"]`; when it did not run (a bare router in a test),
    the key rules are evaluated here (switch, loopback trust, key)."""
    state = request.scope.get("state") or {}
    flag = state.get("auth_ok")
    if flag is not None:
        return bool(flag)
    svc = request.app.state.services
    if not svc.api_keys.required(scope_name):
        return True
    host = (request.scope.get("client") or ("", 0))[0]
    strict = not svc.auth.password_set and svc.api_keys.env_gated(scope_name)
    if is_loopback(host) and svc.settings.auth_trust_loopback and not strict:
        return True
    secret = secret_from_headers(request.scope.get("headers", ()))
    return bool(secret and svc.api_keys.verify(secret, scope_name))


def request_key_id(request) -> str | None:
    """The API-key row that opened this request (set by the gate), None for the password, loopback or open mode."""
    state = request.scope.get("state") or {}
    return state.get("api_key_id")


def request_key_scope(request) -> str | None:
    """The scope the opening API key was verified under (None: password, loopback, open mode)."""
    return (request.scope.get("state") or {}).get("api_key_scope")


class AccessAuthMiddleware:
    """Raw ASGI gate (no buffering): 401 with a Basic challenge, or 429 once an address is locked out."""

    def __init__(self, app, guard: AccessGuard, trust_loopback: bool = True, keys=None, proxy=None):
        self.app = app
        self.guard = guard
        self.trust_loopback = trust_loopback
        self.keys = keys           # ApiKeys (None: the password is the only credential)
        self.proxy = proxy         # Q12: client_ip.ProxyTrust (None: the TCP peer is always the client)

    @staticmethod
    def _exempt(method: str, path: str) -> bool:
        """Paths that authenticate themselves, or that a machine (not a browser) must be able to fetch.

        `/v1/models` is the container healthcheck. #50 S1 adds two: the install script the owner's one-liner
        fetches (`GET /api/worker/install.sh` — public content, no secret) and the pairing callback
        (`POST /api/worker/pair`), which an agent on another machine cannot answer a password prompt for. The
        callback's own credential is the single-use 30-minute code, compared in constant time and rate limited
        per address; it hands out the worker token only for a valid code. Exact matches only — never prefixes.
        """
        if method in ("GET", "HEAD") and path in ("/v1/models", "/api/worker/install.sh"):
            return True
        if method == "GET" and path == "/api/worker/bundle.tar.gz":
            return True          # #50 S3: gated by the setup's issued token inside the route, not by the password
        # item 6: the pairing code is that call's own credential (single use, 10 min, 30 tries per address per minute)
        return method == "POST" and path in ("/api/worker/pair", "/v1/dictate/pair", "/openai/v1/dictate/pair")

    @staticmethod
    def _state(scope) -> dict:
        state = scope.get("state")
        if not isinstance(state, dict):
            scope["state"] = state = {}
        return state

    async def _client(self, scope, peer: str) -> str:
        if self.proxy is None:
            return peer
        header = None
        for name, value in scope.get("headers", ()):
            if name == b"x-real-ip":
                header = value.decode("latin-1")
                break
        return await self.proxy.client(peer, header)

    @staticmethod
    def _mark(scope, authed: bool) -> None:
        state = scope.get("state")
        if not isinstance(state, dict):
            scope["state"] = state = {}
        state["auth_ok"] = True
        if authed:
            state["access_authed"] = True

    @staticmethod
    def _mark_key(scope, key: dict | None, key_scope: str | None = None) -> None:
        """P8.1: which API-key row opened this request (None: password, loopback, open mode). Dictation history
        shows a key only the entries that key created. #95: also the scope it was opened under (create_job limits
        an `upload` key's form fields)."""
        if key:
            state = scope.get("state")
            if not isinstance(state, dict):
                scope["state"] = state = {}
            state["api_key_id"] = key["id"]
            state["api_key_scope"] = key_scope

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            return await self.app(scope, receive, send)
        method = scope.get("method", "GET")
        path = scope.get("path", "")
        peer = (scope.get("client") or ("", 0))[0]
        client = await self._client(scope, peer)       # Q12: what failures and pairing attempts are counted by
        self._state(scope)["client_ip"] = client
        if method == "OPTIONS" or self._exempt(method, path):
            return await self.app(scope, receive, send)
        key_scope = scope_for_path(path, method) if self.keys is not None else None
        password = self.guard.password_set
        if not password and not (key_scope and self.keys.required(key_scope)):
            if key_scope and self._note_key(scope, key_scope, method, path):    # a dead key is never anonymous
                return await self._deny(scope, send, 401, password, revoked=True)
            self._mark(scope, False)
            return await self.app(scope, receive, send)
        host = client                       # the lockout counts this; the loopback trust below looks at the TCP peer
        loopback = is_loopback(peer)
        env_strict = not password and bool(key_scope) and self.keys.env_gated(key_scope)
        if loopback and self.trust_loopback and not env_strict:
            if key_scope and self._note_key(scope, key_scope, method, path):
                return await self._deny(scope, send, 401, password, revoked=True)
            self._mark(scope, False)
            return await self.app(scope, receive, send)
        if not loopback and self.guard.locked(host):
            return await self._deny(scope, send, 429, password)
        secret = secret_from_headers(scope.get("headers", ()))
        if secret:
            key = self.keys.verify(secret, key_scope) if key_scope else None
            verified = bool(key)
            self._mark_key(scope, key, key_scope)
            if not verified and password:
                # PBKDF2 (210k rounds) is CPU-bound: run it off the event loop so one login cannot stall SSE,
                # audio streaming and the queue for every other client.
                verified = await asyncio.to_thread(self.guard.verify, secret)
            if verified:
                if not loopback:
                    self.guard.note_success(host)
                self._mark(scope, True)
                return await self.app(scope, receive, send)
        if not loopback:
            self.guard.record_failure(host)
        return await self._deny(scope, send, 401, password)

    def _note_key(self, scope, key_scope: str, method: str = "", path: str = "") -> bool:
        """Counts a presented key's use and marks the request with it. True when the bearer is a dead `wak_` key
        (revoked or unknown; live under another scope is not dead): the caller refuses it with 401 key_revoked.
        DELETE .../dictate/pair is never refused here, so a client can still clean up (its route answers 410)."""
        secret = secret_from_headers(scope.get("headers", ()))
        if not secret:
            return False
        key = self.keys.verify(secret, key_scope)
        self._mark_key(scope, key, key_scope)
        if key or not KEY_RE.match(secret) or (method == "DELETE" and path.endswith("/dictate/pair")):
            return False
        return not any(self.keys.verify(secret, sc) for sc in ("v1", "mcp", "upload") if sc != key_scope)

    async def _deny(self, scope, send, status: int, password: bool = True, revoked: bool = False) -> None:
        path = scope.get("path", "")
        if is_openai_path(path):
            what = "access password" if password else "API key"
            message = (f"invalid or missing {what}" if status == 401
                       else f"too many failed attempts, retry in {LOCK_RETRY_AFTER_SEC} s")
            code = "key_revoked" if revoked else "invalid_api_key" if status == 401 else "rate_limited"
            body = {"error": {"message": REVOKED_MESSAGE if revoked else message, "type": "authentication_error",
                              "param": None, "code": code}}
        else:
            error = "authentication required" if status == 401 else "too many failed attempts"
            detail = (("send HTTP Basic credentials: any username and the access password" if password
                       else "send Authorization: Bearer <API key>")
                      if status == 401 else f"retry in {LOCK_RETRY_AFTER_SEC} s")
            body = {"error": error, "detail": detail}
            if revoked:
                body = {"error": REVOKED_MESSAGE, "detail": REVOKED_MESSAGE, "code": "key_revoked"}
        payload = json.dumps(body).encode()
        head = scope.get("method") == "HEAD"     # a HEAD response must never carry a body
        headers = [(b"content-type", b"application/json; charset=utf-8"),
                   (b"cache-control", b"no-store")]
        if not head:
            headers.insert(1, (b"content-length", str(len(payload)).encode()))
        if status == 401:
            headers.append((b"www-authenticate", REALM.encode()))
        else:
            headers.append((b"retry-after", str(LOCK_RETRY_AFTER_SEC).encode()))
        await send({"type": "http.response.start", "status": status, "headers": headers})
        await send({"type": "http.response.body", "body": b"" if head else payload})
