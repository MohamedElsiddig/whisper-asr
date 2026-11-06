"""App-issued worker dashboard session (owner decision 2026-10-27, approved option 1).

The worker's statistics page on `:9000` needs `WORKER_TOKEN` on every API call, and the owner should never copy
that secret by hand. The app already holds the token for each worker row, so it signs a **short-lived, single-use
ticket** for one row; the worker exchanges the ticket for an **HttpOnly session cookie** and redirects to `/`
(`worker/cuda/server.py` → "dashboard session"). The response of this route never contains the token itself.

Wire format (identical on both sides — keep the two copies in step):

    <b64url(json{v, wid, jti, exp})> "." <b64url(HMAC-SHA256(key, body))>
    key = HMAC-SHA256(WORKER_TOKEN, b"whisper-asr:worker-dashboard-ticket:v1")

`wid` is this app's worker row id (the worker only bounds it, it has no id of its own), `jti` is what makes the
ticket single-use on the worker, and `exp` is unix seconds. Because the key is *that worker's* token, a ticket
for worker A cannot be redeemed on worker B. The worker re-derives the same key from its own `WORKER_TOKEN`.

The ticket is bearer material for ~60 s: it must never be logged, never cached, and never be put in a page the
browser might prefetch. That is why the route is a `POST` (a `GET` may be cached or prefetched and would burn
the one use) and why the answer carries `Cache-Control: no-store`. The worker strips the `?ticket=` query from
its own access log (`_RedactTickets` in `worker/cuda/server.py`).
"""
import base64
import hashlib
import hmac
import json
import re
import secrets
import time
from urllib.parse import urlparse

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from .workers import LOCAL_CUDA_URL, is_cloud

# A ticket lives one minute: long enough for the browser to follow a redirect, short enough that a leaked URL
# is dead before it is worth anything.
TICKET_TTL_S = 60
TICKET_LABEL = b"whisper-asr:worker-dashboard-ticket:v1"
# Refuse to parse anything absurd before doing any work (a signed value is ~150 chars).
MAX_TICKET_LEN = 2048
# Row URLs that address a container/loopback alias, which the owner's browser cannot resolve: the browser-facing
# host is taken from the request instead (the app and the worker are reached at the same host name).
ALIAS_HOSTS = {"host.docker.internal", "gateway.docker.internal", "127.0.0.1", "localhost", "::1", "0.0.0.0"}
# A host may only be a plain name, an IPv4 or a (bracketed) IPv6 literal: no quotes, slashes, spaces, `@` or `#`.
# Anything else came from a hostile `Host` / `X-Forwarded-Host` and must never reach the dashboard URL (S1).
HOST_RE = re.compile(r"^[A-Za-z0-9._:\-\[\]]+$")


def _b64e(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _b64d(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def derive_key(secret: str, label: bytes = TICKET_LABEL) -> bytes:
    """The per-label HMAC key from one worker's token (the worker derives the same one from its `WORKER_TOKEN`)."""
    return hmac.new(secret.encode("utf-8", "surrogateescape"), label, hashlib.sha256).digest()


def sign(secret: str, payload: dict) -> str:
    body = _b64e(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    return f"{body}.{_b64e(hmac.new(derive_key(secret), body.encode('ascii'), hashlib.sha256).digest())}"


def verify(secret: str, value: str, now: float | None = None) -> dict | None:
    """The ticket's payload, or None for anything unsigned, tampered with, malformed or expired.

    The worker has the authoritative copy of this check (it must reject without the app). This one exists so the
    app's tests can prove what it signed, and so a future "check my ticket" endpoint cannot get it wrong.
    """
    if not secret or not isinstance(value, str) or not value or len(value) > MAX_TICKET_LEN:
        return None
    body, dot, sig = value.partition(".")
    if not dot or not body or not sig or "." in sig:
        return None
    expected = hmac.new(derive_key(secret), body.encode("ascii", "ignore"), hashlib.sha256).digest()
    try:
        given = _b64d(sig)
    except (ValueError, TypeError):
        return None
    if not hmac.compare_digest(given, expected):
        return None
    try:
        payload = json.loads(_b64d(body))
    except (ValueError, TypeError):
        return None
    if not isinstance(payload, dict):
        return None
    exp, wid, jti = payload.get("exp"), payload.get("wid"), payload.get("jti")
    if not isinstance(exp, (int, float)) or exp < (time.time() if now is None else now):
        return None
    if not isinstance(wid, str) or not wid or len(wid) > 128:
        return None
    if not isinstance(jti, str) or not jti or len(jti) > 128:
        return None
    return payload


def issue_ticket(secret: str, wid: str, ttl: int = TICKET_TTL_S, now: float | None = None) -> tuple[str, int]:
    """A signed ticket for one worker row, and its lifetime in whole seconds."""
    start = int(time.time() if now is None else now)
    exp = start + int(ttl)
    return sign(secret, {"v": 1, "wid": wid, "jti": secrets.token_urlsafe(18), "exp": exp}), exp - start


def public_host(request: Request) -> str:
    """The host name the owner's browser used, without the app's own port (proxy header first).

    `Host` / `X-Forwarded-Host` are whatever the client sent, and this value ends up inside the dashboard URL the
    console opens, so it is validated first (S1). A header that is not a plain host name or address falls back to
    the address the request actually arrived on (`scope["server"]`) — never to the header itself — so a hostile
    value cannot be echoed into a link.
    """
    raw = (request.headers.get("x-forwarded-host") or request.headers.get("host") or "").split(",")[0].strip()
    host = raw.split("]")[0].lstrip("[") if raw.startswith("[") else (raw.rsplit(":", 1)[0] if ":" in raw else raw)
    fallback = str((request.scope.get("server") or ("",))[0])
    return safe_host(host) or safe_host(fallback)


def safe_host(value: str) -> str:
    """`value` when it is a plain host name / IPv4 / IPv6 literal, else "" (no quotes, spaces, paths or slashes)."""
    value = (value or "").strip()
    return value if value and HOST_RE.match(value) else ""


def dashboard_origin(worker_url: str, browser_host: str = "") -> str:
    """The worker's own origin (scheme + host + port) as the owner's browser must reach it.

    The row URL is the app's address for the worker (`http://host.docker.internal:9000/v1` for the local CUDA
    worker) — a container alias the browser cannot resolve, so the request's host name is substituted, and it is
    validated here too (`safe_host`) so a caller cannot smuggle a hostile value into the link. A row pointing at a
    real name (another machine on the LAN) keeps that name. The path is dropped: the dashboard is at the worker's
    root. Raises ValueError for a URL without a usable host.
    """
    u = urlparse((worker_url or "").strip())
    host = safe_host(u.hostname or "")
    if not host:
        raise ValueError("worker url has no usable host")
    if host.lower() in ALIAS_HOSTS:
        host = safe_host(browser_host) or host
    port = u.port
    default = 443 if u.scheme == "https" else 80
    shown = f"[{host}]" if ":" in host else host
    if port and port != default:
        shown = f"{shown}:{port}"
    return f"{u.scheme}://{shown}"


def _err(status: int, message: str) -> JSONResponse:
    return JSONResponse({"error": message, "detail": message}, status_code=status,
                        headers={"Cache-Control": "no-store"})


def build_router() -> APIRouter:
    r = APIRouter(prefix="/api/workers")

    @r.post("/{wid}/dashboard-ticket")
    async def dashboard_ticket(request: Request, wid: str):
        """`{dashboard_url, expires_in, worker}` — a one-time link to one worker's dashboard.

        Only for a worker the app can sign for: an `openai_compatible` row (the CUDA worker's kind) with a stored
        token. The local row falls back to `WORKER_TOKEN` from config exactly like `seed_local_cuda_token`, so a
        freshly registered GPU worker works before the row has been filled. A row whose URL cannot be opened at all
        (no host, non-numeric port) answers `422`, the same as a non-http(s) scheme. The answer holds the
        **ticket**, never the token, and is explicitly uncacheable.
        """
        svc = request.app.state.services
        row = svc.workers.row(wid)
        if row is None:
            return _err(404, "worker not found")
        if row["kind"] != "openai_compatible" or is_cloud(row):
            return _err(409, "this worker has no dashboard")
        url = (row["url"] or "").strip()
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            return _err(422, "worker url must be an http(s) URL")
        try:
            origin = dashboard_origin(url, public_host(request))
        except ValueError:
            # `POST /api/workers` accepts any http(s) netloc, including one without a host (`http://:9000/v1`) or
            # with a non-numeric port (`http://host:abc/v1`). Such a row can never be opened, so it is the same
            # 422 as an unusable scheme — never a 500 on the way to signing a ticket.
            return _err(422, "worker url must be an http(s) URL")
        secret = (row["token"] or "").strip()
        if not secret and url.rstrip("/") == LOCAL_CUDA_URL:
            secret = (svc.settings.worker_token or "").strip()
        if not secret:
            return _err(409, "this worker has no token, so the app cannot sign a dashboard session")
        ticket, ttl = issue_ticket(secret, row["id"])
        return JSONResponse(
            {"dashboard_url": f"{origin}/dashboard?ticket={ticket}",
             "expires_in": ttl,
             "worker": {"id": row["id"], "name": row["name"]}},
            headers={"Cache-Control": "no-store"})

    return r
