"""P10 MP: the LM Studio conversation proxy (docs/API-CONTRACT.md "LM Studio conversation proxy (P10 MP)",
docs/plans/WYOMING-PLAN.md §12, decisions 56n/56n3/56n4).

Home Assistant's Local LLMs plugin talks to LM Studio through this small HTTP listener (default :10320) inside the
app container instead of reaching LM Studio's own :1234. It reuses the System → Text & documents LM Studio address and its one
optional token (56n4, host-bound), gates every caller with its own API key (plus the allowlist, like the Wyoming
listeners), passes only an allow table of routes through, strips outside MCP tools by default, can pin one model,
and counts its generation requests as "in flight" for Smart GPU sharing so the model it is answering with is never
unloaded mid-answer.

    ROUTES / classify   the allow table: always passed, behind "load and unload", everything else 404
    Handover            DR-3: the two halves that hand the card between speech and chat (best effort)
    LmProxy             the raw ASGI app (one request = one upstream request, streamed byte for byte)
    ProxyServer         uvicorn.Server that never touches the process' signal handlers
    LmProxyManager      settings (DB), the key, start/stop/apply, state() and the self-test

GPU handover (DR-3, docs/HANDOFF.md): on one 8 GB card the owner's pipeline is voice → STT → LLM answer → TTS →
next voice, and the previous model must leave the card. The app frees LM Studio's model on the speech side
(BUG-7); the proxy does the two chat-side halves, **both invisible to the caller** (the response bytes, headers
and streaming are untouched, and on the happy path — the chat model is already resident, or it fits next to
what is resident — nothing is unloaded):

  before a generation request   LM Studio's own model does not fit next to the worker's resident speech model(s)
                                → unload those (`POST /models/{id}/unload`), never while the worker is
                                transcribing, never the TTS child (the worker handles its own)
  after the answer completes    the request made LM Studio load the model (it was not resident before) → unload
                                that instance by id; a model that was already loaded is left alone, and nothing
                                is unloaded while another generation is in flight

Request order: peer allowlist (before the body) -> caller key -> route -> body (JSON, size, time) -> busy -> LM
Studio. The key comes before the route, so a caller without it learns nothing about the route table (no 404 vs 405,
no `load_disabled`) and never reaches the ring. Never forwarded: the caller's Authorization / x-api-key, cookies
(the upstream client also never stores LM Studio's own), any other header, the query string. No proxy-side
retries; the caller (HA retries 3x) decides. A stream that breaks after it started is aborted (no final chunk), so
the caller sees an incomplete answer instead of a short "complete" one.

Logging: exactly one INFO line per request that passed the key (`lmproxy req=… route=… status=… outcome=…`);
denied/unauthorized (keyless) callers are only counted and logged at most once per peer per minute, whatever the
path. Never a body, a path, a query, a header value, a key, a token or LM Studio's error text — failures by exception
type only. The in-memory ring (`recent`, 20) holds counts and model ids only.
"""
import asyncio
import base64
import contextlib
import contextvars
from collections import deque
import errno
import os
import hashlib
import hmac
import http.cookiejar
import json
import logging
import re
import secrets
import socket
import struct
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable
from urllib.parse import unquote, urlparse, urlunparse

import httpx
import uvicorn

from . import __version__
from .gpu_share import MARGIN_DEFAULT_MB, TEXT_FACTOR, estimate_text_mb
from .api_keys import PROXY_NAME, PROXY_PREFIX
from .ids import now_iso
from .lmstudio import TOKEN_NEEDED, TOKEN_REFUSED, api_root, current_token, loaded_instances, netloc
from .wyoming_listeners import RESERVED_PORTS, ListenerInvalid, NetConfig, check_allow, default_gateway
from .wyoming_server import RecentRing, _PeerLogLimiter, peer_allowed

log = logging.getLogger("whisper_app.lmproxy")

# httpx logs every request URL at INFO and httpcore the response headers at DEBUG. Inside a proxy request (and the
# self-test's probe) those lines would carry upstream paths, so they are dropped there — only there: the flag is a
# context variable, so the app's other httpx clients keep logging as before.
_IN_PROXY: contextvars.ContextVar[bool] = contextvars.ContextVar("lmproxy_upstream", default=False)
_HTTP_LOGGERS = ("httpx", "httpcore", "httpcore.connection", "httpcore.http11", "httpcore.http2", "httpcore.proxy")


class _QuietUpstream(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        return not _IN_PROXY.get()


_QUIET = _QuietUpstream()
for _name in _HTTP_LOGGERS:
    _logger = logging.getLogger(_name)
    if not any(isinstance(f, _QuietUpstream) for f in _logger.filters):
        _logger.addFilter(_QUIET)

LOCAL_KEY = "lm-studio"            # what LM Studio without authentication accepts (text_models.LOCAL_KEY)
LMSTUDIO_PORT = 1234
RECENT_MAX = 20
KEY_PREFIX = "lmp_"
CONNECT_SEC = 5.0
READ_SEC = 10.0                    # the read-only GETs, whole answer
LOAD_SEC = 180.0                   # models/load|unload (a large GGUF)
BODY_SEC = 30.0                    # the caller's whole upload
TEST_CONNECT_SEC = 2.0
MAX_HEADER_VALUE = 200
GRACEFUL_SEC = 3.0                 # a stop waits this long for streams before cancelling them
MODEL_RE = re.compile(r"^[A-Za-z0-9._:@/-]{1,200}$")
JOB_RE = r"[A-Za-z0-9_-]{1,100}"
ID_RE = r"[A-Za-z0-9._:@/-]{1,200}"
RESPONSE_ID_RE = rf"resp_{JOB_RE}"   # a stored response id; ID_RE would let a `/` through into the path
USER_AGENT = f"whisper-asr-lmproxy/{__version__}"
MODEL_MODES = ("passthrough", "fixed")
HANDOVER_SEC = 2.0                 # one read of ours (the model list, the worker's /health): past it, forward as before
HANDOVER_UNLOAD_SEC = 5.0          # one unload (the worker's or LM Studio's): a stuck one never holds the answer
# BUG-8 (2026-10-30): Home Assistant's tool loop issues its next call in the **same millisecond** the answer ends.
# Releasing the model then makes LM Studio answer that call with `200 + event: error "Model is unloaded."`, which
# HA shows as HomeAssistantError. So a release waits this long, and a new generation for the model cancels it.
def _grace_from_env(default: float = 5.0) -> float:
    """S1 (bug batch): a bad `LM_PROXY_RELEASE_GRACE_SEC` (text, negative, nan) must not stop the app at import."""
    raw = os.environ.get("LM_PROXY_RELEASE_GRACE_SEC")
    try:
        v = float(raw) if raw not in (None, "") else default
    except ValueError:
        log.warning("LM_PROXY_RELEASE_GRACE_SEC is not a number; using %gs", default)
        return default
    return v if 0 <= v <= 300 else default      # also rejects nan (every comparison with it is False)


HANDOVER_RELEASE_GRACE_SEC = _grace_from_env()
RETRY_UNLOADED_WAIT_SEC = 1.0      # S6: a pause before the one automatic retry of "Model is unloaded."
QUEUE_MAX = 16     # generations waiting for a slot; one more is refused at once (429 busy)
COUNTERS = ("requests", "denied", "unauthorized", "blocked", "busy", "mcp_removed", "upstream_errors")
RECENT_KEYS = ("at", "peer", "route", "method", "model", "model_from", "stream", "status", "outcome",
               "first_byte_ms", "duration_ms", "bytes_in", "bytes_out", "mcp_removed")


# ---------------------------------------------------------------- the allow table
@dataclass(frozen=True)
class Route:
    key: str                       # ring/log name, never the path
    method: str
    pattern: str                   # "/v1/models" or a regex with {id}/{job}
    family: str                    # openai | anthropic | native (the error shape)
    kind: str                      # generation | read | load
    mcp: str | None = None         # chat | responses | messages | native: which MCP strip applies
    model_type: str = "llm"        # llm | embedding: which of LM Studio's models an unnamed request would use
    body: bool = True              # a POST that carries a JSON body; False = none is read or forwarded (a cancel)

    @property
    def regex(self) -> re.Pattern:
        return re.compile("^" + re.escape(self.pattern).replace(r"\{id\}", f"(?P<id>{ID_RE})")
                          .replace(r"\{job\}", f"(?P<job>{JOB_RE})")
                          .replace(r"\{rid\}", f"(?P<rid>{RESPONSE_ID_RE})") + r"\Z")

    @property
    def label(self) -> str:
        return f"{self.method} {self.pattern.replace('{rid}', '{id}')}"


ROUTES = (
    Route("models", "GET", "/v1/models", "openai", "read"),
    Route("model", "GET", "/v1/models/{id}", "openai", "read"),
    Route("chat", "POST", "/v1/chat/completions", "openai", "generation", mcp="chat"),
    Route("completions", "POST", "/v1/completions", "openai", "generation"),
    Route("responses", "POST", "/v1/responses", "openai", "generation", mcp="responses"),
    Route("messages", "POST", "/v1/messages", "anthropic", "generation", mcp="messages"),
    # #66 S1: LM Studio's own chat (`integrations[]` is its MCP surface) and the v0 generation routes
    Route("native_chat", "POST", "/api/v1/chat", "native", "generation", mcp="native"),
    Route("v0_chat", "POST", "/api/v0/chat/completions", "native", "generation", mcp="chat"),
    Route("v0_completions", "POST", "/api/v0/completions", "native", "generation"),
    # #66 S3: stored responses. A read is a plain read; the cancel takes no body (none is read or forwarded) and is no
    # generation (it stops one, it never loads a model); the DELETE is refused in `classify` (owner 66d = A)
    Route("response_get", "GET", "/v1/responses/{rid}", "openai", "read"),
    Route("response_cancel", "POST", "/v1/responses/{rid}/cancel", "openai", "read", body=False),
    # #66 S2: embeddings take the GPU like a chat does, so they take a full turn (handover, in flight); a caller's
    # embedding model is never replaced by "Always use this model" (owner Q2: that setting is for chat only)
    Route("embeddings", "POST", "/v1/embeddings", "openai", "generation", model_type="embedding"),
    Route("v0_embeddings", "POST", "/api/v0/embeddings", "native", "generation", model_type="embedding"),
    Route("v0_models", "GET", "/api/v0/models", "native", "read"),
    Route("v0_model", "GET", "/api/v0/models/{id}", "native", "read"),
    Route("v1_models", "GET", "/api/v1/models", "native", "read"),
    Route("download_status", "GET", "/api/v1/models/download/status/{job}", "native", "read"),
    Route("load", "POST", "/api/v1/models/load", "native", "load"),
    Route("unload", "POST", "/api/v1/models/unload", "native", "load"),
    # #66 S4: a download uses the disk of LM Studio's machine, so it sits behind the same switch (66c); it never
    # loads a model, so it has no GPU handover
    Route("download", "POST", "/api/v1/models/download", "native", "load"),
)
_RESPONSE_RE = re.compile(rf"^/v1/responses/{RESPONSE_ID_RE}\Z")
_COMPILED = tuple((r, r.regex) for r in ROUTES)
# The proxy's own two calls for the GPU handover (never the caller's): the model list and one unload by instance id.
_ROUTE_V1_MODELS = next(r for r in ROUTES if r.key == "v1_models")
_ROUTE_UNLOAD = next(r for r in ROUTES if r.key == "unload")
# Shown on the card (never matched: anything not in ROUTES is blocked anyway).
BLOCKED = ("DELETE /v1/responses/{id}", "DELETE (any route)", "LM Studio settings and anything else")
# #66 66e = A: every other GET under /api/v0/ and /api/v1/ is a passthrough read (reads LM Studio adds later too).
# It is not in ROUTES (never matched there): `classify` returns it only after every explicit route missed, GET only,
# so a write to an unlisted path stays blocked and a management action cannot open up by accident.
NATIVE_READ = Route("native_read", "GET", "/api/v0/… · /api/v1/…", "native", "read")
_NATIVE_READ_RE = re.compile(rf"^/api/v[01]/{ID_RE}\Z")


@dataclass(frozen=True)
class Blocked:
    status: int                    # 404 | 405
    code: str                      # blocked | load_disabled | method_not_allowed
    allow: str | None = None       # the Allow header for a 405
    key: str | None = None         # the ring/log name for a refusal that has one (`response_delete`), else "blocked"


def family_for(path: str) -> str:
    if path == "/v1/messages" or path.startswith("/v1/messages/"):
        return "anthropic"
    return "native" if path.startswith("/api/") else "openai"


def path_ok(raw_path: bytes, path: str) -> bool:
    """Refuse anything a path trick could use: encoded `/`, `\\` or `.`, `..`, `//`, a backslash, non-ASCII."""
    try:
        raw = raw_path.decode("ascii").lower()
        path.encode("ascii")
    except (UnicodeDecodeError, UnicodeEncodeError):
        return False
    if any(t in raw for t in ("%2f", "%5c", "%2e")):
        return False
    return not any(t in path for t in ("..", "//", "\\")) and path.startswith("/")


def classify(method: str, path: str, *, allow_load: bool = False) -> Route | Blocked:
    """The route for (method, path), or why it is refused. Any DELETE is blocked; a load/unload with the switch off
    is `load_disabled`; a known path with another method is 405 + Allow."""
    if method == "DELETE":
        return Blocked(404, "blocked", key="response_delete" if _RESPONSE_RE.match(path) else None)
    hits = [r for r, rx in _COMPILED if rx.match(path)]
    if not hits:
        if method == "GET" and _NATIVE_READ_RE.match(path) and ".." not in path and "//" not in path:
            return NATIVE_READ
        return Blocked(404, "blocked")
    loads = [r for r in hits if r.kind == "load"]
    if loads and not allow_load:
        return Blocked(404, "load_disabled", key=loads[0].key)     # the ring names the route (load|unload|download)
    for r in hits:
        if r.method == method:
            return r
    return Blocked(405, "method_not_allowed", ", ".join(sorted({r.method for r in hits})))


def route_table() -> list[dict]:
    """The card's grouped route list (#66b, owner choices 66d = A and 66e = A), served as `routes.table` of
    GET /api/lm-proxy so the UI never hardcodes the surface: `{group, key, what, method, path, status}` with status
    forwarded | switch | never. `key` is the route key the Recent requests use (None for a row that is no route)."""
    def lbl(key: str) -> str:
        return next(r.pattern for r in ROUTES if r.key == key).replace("{rid}", "{id}")

    def row(group, key, what, method, path, status):
        return {"group": group, "key": key, "what": what, "method": method, "path": path, "status": status}

    chat = "Chat and text"
    return [
        row(chat, "chat", "Conversations", "POST", lbl("chat"), "forwarded"),
        row(chat, "completions", "Completions", "POST", lbl("completions"), "forwarded"),
        row(chat, "responses", "Responses", "POST", lbl("responses"), "forwarded"),
        row(chat, "messages", "Messages (Anthropic)", "POST", lbl("messages"), "forwarded"),
        row(chat, "native_chat", "LM Studio chat", "POST", lbl("native_chat"), "forwarded"),
        row(chat, "v0_chat", "Chat, older API (v0)", "POST", lbl("v0_chat"), "forwarded"),
        row(chat, "v0_completions", "Completions, older API (v0)", "POST", lbl("v0_completions"), "forwarded"),
        row(chat, "embeddings", "Embeddings", "POST", lbl("embeddings"), "forwarded"),
        row(chat, "v0_embeddings", "Embeddings, older API (v0)", "POST", lbl("v0_embeddings"), "forwarded"),
        row("Stored responses", "response_get", "Read a stored response", "GET", lbl("response_get"), "forwarded"),
        row("Stored responses", "response_cancel", "Stop a running response", "POST", lbl("response_cancel"),
            "forwarded"),
        row("Stored responses", "response_delete", "Delete a stored response", "DELETE", "/v1/responses/{id}",
            "never"),
        row("Looking things up", "models", "Model list", "GET", "/v1/models · /v1/models/{id}", "forwarded"),
        row("Looking things up", "native_read", "Anything LM Studio lets you look at", "GET",
            "/api/v0/… · /api/v1/… (models, download progress, and reads LM Studio adds later)", "forwarded"),
        row("Managing models", "load", "Load a model", "POST", lbl("load"), "switch"),
        row("Managing models", "unload", "Unload a model", "POST", lbl("unload"), "switch"),
        row("Managing models", "download", "Download a model", "POST", lbl("download"), "switch"),
        row("Never", None, "Any delete", "DELETE", "every route", "never"),
        row("Never", None, "LM Studio settings and any other change", "OTHER", "any write not listed above",
            "never"),
    ]


# ---------------------------------------------------------------- headers + bodies
def _header_value(v: str | None) -> str | None:
    if not isinstance(v, str):
        return None
    v = v.strip()
    return v if v and len(v) <= MAX_HEADER_VALUE and all(0x20 <= ord(c) < 0x7f for c in v) else None


def filter_request_headers(route: Route, caller: dict[str, str], *, allow_mcp: bool) -> dict[str, str]:
    """The caller headers that may reach LM Studio: `accept`, and on /v1/messages `anthropic-version` (+
    `anthropic-beta` only with MCP allowed — it is how a client turns MCP connectors on). Everything else (its
    Authorization / x-api-key = the proxy key, cookies, forwarding headers) is dropped. Content-Type is set by the
    proxy, which re-serialises every body."""
    names = ["accept"]
    if route.key == "messages":
        names.append("anthropic-version")
        if allow_mcp:
            names.append("anthropic-beta")
    out = {}
    for n in names:
        v = _header_value(caller.get(n))
        if v is not None:
            out[n] = v
    return out


def upstream_headers(route: Route, caller: dict[str, str], token: str | None, *, allow_mcp: bool,
                     has_body: bool) -> dict[str, str]:
    """Built from scratch: the filtered caller headers + the LM Studio token for this host (56n4) or, on the
    OpenAI-compatible routes, the fixed local key LM Studio accepts without authentication."""
    h = {"user-agent": USER_AGENT, "accept-encoding": "identity",
         **filter_request_headers(route, caller, allow_mcp=allow_mcp)}
    if has_body or route.method == "POST":      # a body-less POST (a cancel) still needs it: LM Studio 415s without
        h["content-type"] = "application/json"
    if token:
        h["authorization"] = f"Bearer {token}"
        if route.key == "messages":
            h["x-api-key"] = token
    elif route.pattern.startswith("/v1/"):
        h["authorization"] = f"Bearer {LOCAL_KEY}"
    return h


RESPONSE_HEADERS = ("content-type", "cache-control", "x-request-id")


def filter_response_headers(headers: httpx.Headers, mcp_removed: int = 0) -> list[tuple[bytes, bytes]]:
    """Only content-type, cache-control and x-request-id come back (never set-cookie, server, CORS, auth challenges
    or framing headers: the proxy re-frames the body), plus `x-accel-buffering: no` and the MCP count."""
    out = []
    for n in RESPONSE_HEADERS:
        v = _header_value(headers.get(n))
        if v is not None:
            out.append((n.encode(), v.encode()))
    out.append((b"x-accel-buffering", b"no"))
    if mcp_removed:
        out.append((b"x-proxy-mcp-removed", str(mcp_removed).encode()))
    return out


def _is_mcp(item) -> bool:
    return isinstance(item, dict) and isinstance(item.get("type"), str) and item["type"].lower().startswith("mcp")


def _mcp_string(v) -> bool:
    return isinstance(v, str) and v.strip().lower().startswith("mcp/")


def _is_native_mcp(item) -> bool:
    """#66 Q1: an `integrations[]` entry that reaches an MCP server: a caller-supplied `ephemeral_mcp` server or an
    `mcp/…` plugin of LM Studio's, as a plain id string or as an object, whatever its `type`. An object is MCP when
    its type starts with `mcp`/`ephemeral_mcp`, when it carries a server address (`server_url`, `server_label`,
    `url`), or when any of its string values — or those one level down — is an `mcp/…` id (`id`, `name`,
    `plugin_id`, ...). Other plugins (`lms/web-search`) pass."""
    if _mcp_string(item):
        return True
    if not isinstance(item, dict):
        return False
    kind = item.get("type")
    if isinstance(kind, str) and kind.strip().lower().startswith(("mcp", "ephemeral_mcp")):
        return True
    if any(k in item for k in ("server_url", "server_label", "url")):
        return True
    for v in item.values():
        if _mcp_string(v):
            return True
        if isinstance(v, dict) and (any(_mcp_string(x) for x in v.values()) or
                                    any(k in v for k in ("server_url", "server_label", "url"))):
            return True
        if isinstance(v, list) and any(_mcp_string(x) for x in v):
            return True
    return False


def strip_mcp(kind: str | None, body: dict) -> tuple[dict, int]:
    """Remove outside MCP tools (a client-chosen server LM Studio would connect to) -> (body, removed). Function
    tools always pass. chat / responses / messages: `tools[]` entries whose type starts with "mcp" (an emptied list is
    dropped, and a `tool_choice` object naming an MCP tool with it); messages also `mcp_servers`."""
    if kind is None:
        return body, 0
    out, removed = dict(body), 0
    if kind == "native":                    # LM Studio's /api/v1/chat: its MCP is `integrations[]`, and the chat strip too
        integrations = out.get("integrations")
        if isinstance(integrations, list):
            kept = [i for i in integrations if not _is_native_mcp(i)]
            removed += len(integrations) - len(kept)
            if kept:
                out["integrations"] = kept
            else:
                out.pop("integrations")
    if kind in ("messages", "native") and "mcp_servers" in out:
        servers = out.pop("mcp_servers")
        removed += len(servers) if isinstance(servers, list) else 1
    tools = out.get("tools")
    if isinstance(tools, list):
        kept = [t for t in tools if not _is_mcp(t)]
        if len(kept) != len(tools):
            removed += len(tools) - len(kept)
            if kept:
                out["tools"] = kept
            else:
                out.pop("tools")
                if isinstance(out.get("tool_choice"), (dict, str)) and out.get("tool_choice") not in ("auto", "none"):
                    out.pop("tool_choice", None)
    if _is_mcp(out.get("tool_choice")):
        out.pop("tool_choice")
    return out, removed


def rewrite_model(body: dict, model: str) -> dict:
    return {**body, "model": model}


def server_root(base_url: str) -> str:
    """The Wording Base URL (`http://host:1234/v1`, or a custom prefix) -> LM Studio's server root
    (`http://host:1234`, prefix kept), from which both `/v1/*` and `/api/*` hang. Any `user:pass@` is dropped
    (owner default, QA-MP-4): httpx would send it as Basic auth in place of the token / local-key header."""
    root = api_root(base_url)
    if not root:
        return ""
    u = urlparse(root)
    path = u.path[:-len("/api/v1")] if u.path.endswith("/api/v1") else u.path
    return urlunparse((u.scheme, u.netloc.rsplit("@", 1)[-1], path.rstrip("/"), "", "", ""))


def has_credentials(base_url: str) -> bool:
    """Does the Base URL carry `user[:pass]@` (dropped by server_root; the card warns about it)?"""
    try:
        return "@" in (urlparse((base_url or "").strip()).netloc or "")
    except ValueError:
        return False


def _no_constant(name: str):
    raise ValueError(f"{name} is not JSON")


def parse_body(raw: bytes) -> dict:
    """The caller's body as a dict, strict JSON only: Python's json would accept NaN / Infinity, which LM Studio
    would then receive as non-JSON tokens. Strict UTF-8 too: json.loads(bytes) would sniff UTF-16/32 and skip a
    BOM, so the bytes are decoded first (a BOM is left in and refused). Deep nesting (RecursionError) is refused
    the same way. Anything else → 400 invalid_json."""
    try:
        data = json.loads(raw.decode("utf-8"), parse_constant=_no_constant)
    except (ValueError, RecursionError):                    # incl. UnicodeDecodeError, BOM, deeply nested
        data = None
    if not isinstance(data, dict):
        raise _Refused(400, "invalid_json")
    return data


def serialise_body(data: dict) -> bytes:
    """Re-serialised as UTF-8; a lone surrogate (`"\\ud800"`, valid JSON text) cannot be encoded → 400, not a 500."""
    try:
        return json.dumps(data, ensure_ascii=False, allow_nan=False).encode()
    except (UnicodeEncodeError, ValueError):
        raise _Refused(400, "invalid_json") from None


def key_hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def new_key() -> str:
    return KEY_PREFIX + secrets.token_urlsafe(32)


# ---------------------------------------------------------------- settings
SETTING_KEYS = {"enabled": "lm_proxy_enabled", "allow_mcp": "lm_proxy_allow_mcp", "allow_load": "lm_proxy_allow_load",
                "model_mode": "lm_proxy_model_mode", "model": "lm_proxy_model", "allow": "lm_proxy_allow",
                "allow_any": "lm_proxy_allow_any", "handover": "lm_proxy_handover",
                "key_hash": "lm_proxy_key_hash", "key_hint": "lm_proxy_key_hint",
                "key_created_at": "lm_proxy_key_created_at"}


@dataclass
class ProxySettings:
    enabled: bool = False
    allow_mcp: bool = False
    allow_load: bool = False
    handover: bool = True          # DR-3: hand the card between speech and chat (default on)
    model_mode: str = "passthrough"
    model: str | None = None
    allow: list[str] = field(default_factory=list)
    allow_any: bool = False
    key_hash: str | None = None
    key_hint: str | None = None
    key_created_at: str | None = None

    @classmethod
    def load(cls, read: Callable) -> "ProxySettings":
        """From the settings table; a value of the wrong type is its default (fail closed)."""
        def get(name, default=None):
            try:
                return read(SETTING_KEYS[name], default)
            except Exception:                               # noqa: BLE001 - unreadable = default
                return default

        def flag(name):
            v = get(name, False)
            return v if isinstance(v, bool) else False

        def on_flag(name):
            """A switch that is on unless it was explicitly saved off (DR-3's handover)."""
            v = get(name, True)
            return v if isinstance(v, bool) else True

        def text(name):
            v = get(name)
            return v if isinstance(v, str) and v else None

        mode = get("model_mode", "passthrough")
        model = text("model")
        allow = get("allow", [])
        try:
            allow = check_allow(allow)
        except ListenerInvalid:
            allow = []
        return cls(enabled=flag("enabled"), allow_mcp=flag("allow_mcp"), allow_load=flag("allow_load"),
                   handover=on_flag("handover"),
                   model_mode=mode if mode in MODEL_MODES else "passthrough",
                   model=model if model and MODEL_RE.match(model) else None, allow=allow,
                   allow_any=flag("allow_any"), key_hash=text("key_hash"), key_hint=text("key_hint"),
                   key_created_at=text("key_created_at"))

    @property
    def fixed_model(self) -> str | None:
        return self.model if self.model_mode == "fixed" and self.model else None


@dataclass
class ProxyLimits:
    port: int = 10320
    max_body_mb: int = 8
    max_concurrent: int = 4
    queue_sec: float = 120.0          # a generation over max_concurrent waits this long for a slot, then 429 busy
    first_byte_sec: float = 120.0
    idle_sec: float = 60.0
    max_sec: float = 600.0
    write_stall_sec: float = 30.0

    @classmethod
    def from_settings(cls, s) -> "ProxyLimits":
        return cls(port=int(s.lm_proxy_port), max_body_mb=int(s.lm_proxy_max_body_mb),
                   max_concurrent=int(s.lm_proxy_max_concurrent), queue_sec=float(s.lm_proxy_queue_sec),
                   first_byte_sec=float(s.lm_proxy_first_byte_sec),
                   idle_sec=float(s.lm_proxy_idle_sec), max_sec=float(s.lm_proxy_max_sec),
                   write_stall_sec=float(s.lm_proxy_write_stall_sec))

    def public(self) -> dict:
        return {"max_concurrent": self.max_concurrent, "queue_sec": self.queue_sec, "max_body_mb": self.max_body_mb,
                "first_byte_sec": self.first_byte_sec, "idle_sec": self.idle_sec, "max_sec": self.max_sec,
                "write_stall_sec": self.write_stall_sec, "body_sec": BODY_SEC}


# ---------------------------------------------------------------- errors
_OAI_TYPE = {401: "authentication_error", 403: "permission_error", 404: "not_found_error",
             429: "rate_limit_error"}
_ANT_TYPE = {400: "invalid_request_error", 401: "authentication_error", 403: "permission_error",
             404: "not_found_error", 413: "request_too_large", 429: "rate_limit_error"}


def error_body(family: str, status: int, code: str, message: str) -> bytes:
    """OpenAI `{"error": {message, type, param, code}}`, Anthropic `{"type": "error", "error": {type, message}}` on
    /v1/messages, LM Studio's own routes `{"error", "code"}`."""
    if family == "anthropic":
        kind = _ANT_TYPE.get(status, "invalid_request_error" if status < 500 else "api_error")
        body = {"type": "error", "error": {"type": kind, "message": message}}
    elif family == "native":
        body = {"error": message, "code": code}
    else:
        kind = _OAI_TYPE.get(status, "invalid_request_error" if status < 500 else "server_error")
        body = {"error": {"message": message, "type": kind, "param": None, "code": code}}
    return json.dumps(body).encode()


MESSAGES = {
    "forbidden": "This address may not use the LM Studio proxy.",
    "invalid_api_key": "Invalid or missing API key for the LM Studio proxy.",
    "blocked": "This route is not passed through by the LM Studio proxy.",
    "load_disabled": "Loading, unloading and downloading models is turned off (Manage models).",
    "method_not_allowed": "Method not allowed on this route.",
    "body_timeout": "The request body did not arrive in time.",
    "body_too_large": "The request body is too large.",
    "unsupported_media_type": "Content-Type must be application/json.",
    "invalid_json": "The request body must be a JSON object.",
    "busy": "The LM Studio proxy is busy — try again in a moment.",
    "lmstudio_redirect": "LM Studio answered with a redirect; the proxy does not follow it.",
    "proxy_error": "The LM Studio proxy failed on this request.",
}


class _Turn:
    """One request's bookkeeping (counts and model ids only)."""

    def __init__(self, rid: str, peer: str | None, method: str, t0: float):
        self.rid, self.peer, self.method, self.t0 = rid, peer, method, t0
        self.path = ""             # the validated path sent upstream (never logged, never in the ring)
        self.at = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
        self.route = "blocked"
        self.model: str | None = None
        self.b64 = False           # /v1/embeddings asked for encoding_format "base64": LM Studio ignores it, we re-encode
        self.tooled = False        # the body has tools / integrations: a failed answer is never re-sent
        self.gate = ""             # the model gate's key (`model`, or `_UNNAMED`); set for a generation
        self.model_type = "llm"    # the route's: which of LM Studio's models `_resolve_model` looks among
        self.counted = False       # `_model_active[eff_model]` was incremented for this turn
        self.rows: list | None = None   # LM Studio's model list as `_resolve_model` read it (None = not read)
        self.eff_model = ""        # the model the refcount and the handover key on: `model`, or the one LM Studio would pick
        self.model_from: str | None = None
        self.stream = False
        self.status: int | None = None
        self.outcome = "ok"
        self.first_byte_ms: int | None = None
        self.bytes_in = 0
        self.bytes_out = 0
        self.mcp_removed = 0
        self.started = False       # http.response.start sent
        self.release: "_Handover | None" = None   # the release this request owes (scheduled once it has ended)


class _Refused(Exception):
    def __init__(self, status: int, code: str, message: str | None = None, headers=()):
        super().__init__(code)
        self.status, self.code, self.message, self.headers = status, code, message or MESSAGES[code], headers


_SECRET_RE = re.compile(r"sk-lm-[\w:.-]+|lmp_[\w:.-]+|Bearer\s+[\w:.~+/=-]+", re.I)
_PLUGIN_RE = re.compile(r"Permission denied to use plugin ('[^']{1,200}')")
FORBIDDEN_CAP = 500


def _redact(text: str, token: str | None) -> str:
    """Remove the configured token and token-shaped strings, also when %-encoded."""
    text = unquote(text)
    if token:
        text = text.replace(token, "[redacted]")
    return _SECRET_RE.sub("[redacted]", text)


async def _forbidden_message(resp, token: str | None) -> str:
    """The proxy's text for an upstream 403: LM Studio's own `error.message` (+ `param`), secrets redacted, capped.
    Never reads more than 8 KiB, never raises."""
    raw = b""
    try:
        async with asyncio.timeout(READ_SEC):
            async for chunk in resp.aiter_bytes():
                raw += chunk
                if len(raw) >= 8192:
                    break
    except (TimeoutError, httpx.HTTPError):
        pass
    text, param = raw[:8192].decode("utf-8", "replace").strip(), None
    try:
        err = json.loads(text).get("error")
        if isinstance(err, dict):
            text, param = str(err.get("message") or ""), err.get("param")
        elif isinstance(err, str):
            text = err
    except (ValueError, AttributeError):
        pass
    text = _redact(text, token)[:FORBIDDEN_CAP]
    plugin = _PLUGIN_RE.search(text)
    out = f"LM Studio refused plugin {plugin.group(1)}. " if plugin else "LM Studio refused this request (403). "
    out += text or "It sent no reason."
    if isinstance(param, str) and param:
        out += f" (param: {_redact(param, token)[:100]})"
    return out


class _NoCookies(http.cookiejar.CookiePolicy):
    """The upstream client's cookie policy: store nothing, send nothing."""
    netscape, rfc2965, hide_cookie2 = True, False, False

    def set_ok(self, cookie, request) -> bool:
        return False

    def return_ok(self, cookie, request) -> bool:
        return False

    def domain_return_ok(self, domain, request) -> bool:
        return False

    def path_return_ok(self, path, request) -> bool:
        return False


# ---------------------------------------------------------------- the GPU handover (DR-3)
def _mb(v) -> int | None:
    """A memory figure the worker or LM Studio published, or None when it published nothing usable."""
    return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0 else None


def _lm_row(rows, model: str) -> dict | None:
    """LM Studio's own row for `model` (`/api/v1/models` names it `key`; the OpenAI list names it `id`)."""
    return next((r for r in rows or () if isinstance(r, dict) and (r.get("key") == model or r.get("id") == model)),
                None)


def resident_speech(health: dict | None) -> list[tuple[str, int | None]]:
    """The worker's resident speech models as `(id, need_mb)` — what unloading them gives the card back.

    Only models in `loaded_models` (the card's list) whose row is a Whisper engine: a row that names another
    engine (Parakeet) is never touched here, and the TTS child is not in that list at all (the worker stops its
    own). A worker that publishes no engine keeps the row: `loaded_models` only ever holds speech models, and
    the worker's own 409 is the guard against unloading one mid-request."""
    loaded = (health or {}).get("loaded_models") or []
    if not isinstance(loaded, list):          # a malformed block must never be iterated as characters
        loaded = []
    loaded = [m for m in loaded if isinstance(m, str) and m]
    rows = {m["id"]: m for m in (health or {}).get("models") or []
            if isinstance(m, dict) and isinstance(m.get("id"), str)}
    out = []
    for model_id in loaded:
        row = rows.get(model_id) or {}
        engine = row.get("engine")
        if isinstance(engine, str) and engine and engine != "whisper":
            continue
        out.append((model_id, _mb(row.get("need_mb"))))
    return out


@dataclass
class _Handover:
    """What one generation request learned before it was forwarded."""

    model: str
    loaded_before: set[str]          # the model's LM Studio instances that were already resident
    t0: float
    carried: bool = False            # inherited from a cancelled release (W2): owed even if this request fails


def _b64_embeddings(raw: bytes) -> bytes | None:
    """`raw` with every float-list `data[i].embedding` replaced by base64 float32 LE; None = not that shape."""
    try:
        data = json.loads(raw)
        rows = data.get("data") if isinstance(data, dict) else None
        if not isinstance(rows, list):
            return None
        for row in rows:
            v = row.get("embedding") if isinstance(row, dict) else None
            if isinstance(v, list):               # a string is already encoded: left alone
                row["embedding"] = base64.b64encode(struct.pack(f"<{len(v)}f", *v)).decode()
        return json.dumps(data).encode()
    except (ValueError, TypeError, struct.error, OverflowError):
        return None


class _Peek:
    """S6: the first chunk of an upstream answer, read before the response headers are sent to the caller.

    `take()` returns it to `_stream` exactly once (or re-raises what the read ended with), so `_stream`'s own
    timeout and abort handling stay the only ones."""

    UNLOADED = b"model is unloaded"
    LOOK = 2048

    def __init__(self, it, chunk: bytes | None, exc: BaseException | None):
        self.it, self.chunk, self.exc = it, chunk, exc

    @classmethod
    async def read(cls, resp, clock, deadline: float) -> "_Peek":
        it = resp.aiter_bytes()
        try:
            async with asyncio.timeout(max(0.0, deadline - clock())):
                return cls(it, await anext(it), None)
        except StopAsyncIteration:
            return cls(it, None, StopAsyncIteration())
        except (TimeoutError, httpx.HTTPError) as e:
            return cls(it, None, e)

    def unloaded(self) -> bool:
        """"Model is unloaded." **as an error only** (W3): an SSE `event: error` frame, or a JSON body whose
        top level has an `error` key. The same words inside a normal answer's text never count."""
        if self.exc is not None or self.chunk is None:
            return False
        head = self.chunk[:self.LOOK]
        if self.UNLOADED not in head.lower():
            return False
        text = head.decode("utf-8", "replace").lstrip()
        if text.startswith("event:"):
            return text[6:].lstrip().lower().startswith("error")      # `event: error` is the first frame
        if text.startswith("data:"):
            text = text[5:].lstrip().split("\n", 1)[0]               # the first frame's payload
        if text.startswith("{"):
            try:
                data = json.loads(text)
            except ValueError:
                return False                     # not a whole JSON object: never an error body
            return isinstance(data, dict) and "error" in data
        return False

    RACE = (b"model is unloaded", b"unloaded while the request was still in queue", b"operation canceled",
            b"server is shutting down", b"failed to load model", b"unable to allocate", b"error loading model")
    ALLOC = (b"unable to allocate", b"error loading model", b"failed to load model")

    def retryable(self, status: int, tooled: bool) -> bool:
        """A load race LM Studio lost: the S6 "unloaded" 200, or a 400/500 naming one of `RACE`'s messages (a 500 is
        also LM Studio's bare HTML "Internal Server Error" page). Never for a request with tools: it may have run."""
        if status == 200:
            return self.unloaded()
        if self.exc is not None or self.chunk is None or tooled:
            return False
        head = self.chunk[:self.LOOK].lower()
        if any(m in head for m in self.RACE):
            return True
        return status == 500 and b"<html" in head and b"internal server error" in head

    def alloc_failed(self) -> bool:
        return self.chunk is not None and any(m in self.chunk[:self.LOOK].lower() for m in self.ALLOC)

    def take(self) -> bytes:
        if self.exc is not None:
            raise self.exc
        return self.chunk or b""


class Handover:
    """DR-3's two halves as callables: the app wires the worker, tests fake it (no I/O here).

    `health()` -> the worker's own `/health` (or None); `unload(model_id)` -> drop one resident speech model;
    `in_use()` -> True while this app has a transcription or a live session on that worker; `shared()` -> False
    when LM Studio and the worker are not on one machine (then nothing the proxy frees helps the worker's card).
    """

    def __init__(self, *, health: Callable, unload: Callable, in_use: Callable | None = None,
                 shared: Callable | None = None, clock: Callable[[], float] = time.monotonic,
                 stop_tts: Callable | None = None, footprint: Callable | None = None,
                 note_load: Callable | None = None, note_release: Callable | None = None,
                 protected: Callable | None = None):
        self.health, self.unload = health, unload
        # W2: the owner's protected list (GpuShare settings): always wins, models the proxy loaded included.
        self.protected = protected or (lambda: ())
        # BUG-11: GPU sharing may free an instance this proxy made LM Studio load (ours, whoever asked), so it is
        # told which model the proxy is loading (`note_load(model, loaded_before)`) and when that is over.
        self.note_load = note_load
        self.note_release = note_release
        self.in_use = in_use or (lambda: False)
        self.shared = shared or (lambda: True)
        self.clock = clock
        # DR-3: the worker's LFM3 speech child (not in `loaded_models`) and the learned footprint of a chat
        # model, so the card is freed by what the model really takes, not by a size estimate alone.
        self.stop_tts = stop_tts
        self.footprint = footprint

    @classmethod
    def from_gpu_share(cls, gpu, base_url_fn: Callable[[], str]) -> "Handover":
        """The worker GPU sharing already knows (its memory domain), through its own store and pool — so the
        proxy needs no wiring of its own. A domain that is not shared means LM Studio is on another machine:
        there is no handover to make."""

        def target():
            domain = gpu.domain_for(None, base_url_fn() or None)
            if domain is None or not domain.shared or not domain.worker_id:
                return None, None
            row = gpu.workers.row(domain.worker_id)
            return (gpu.pool.client(row), domain) if row is not None else (None, None)

        async def health():
            # fresh (2026-10-30): the handover decides with this figure; the worker's cache is up to 3 s old and
            # a stale `vram_free_mb` is exactly what let a chat load fail with the speech child still resident.
            client, _domain = target()
            if client is None:
                return None
            try:
                return await client.health(fresh=True)
            except TypeError:                        # a client without the keyword (older worker client)
                return await client.health()

        async def unload(model_id: str):
            client, _domain = target()
            fn = getattr(client, "unload_model", None)
            if fn is None:
                raise RuntimeError("this worker has no per-model unload")
            await fn(model_id)

        def in_use() -> bool:
            _client, domain = target()
            return bool(domain is not None and gpu.whisper_in_use(domain.worker_id))

        async def stop_tts():
            client, _domain = target()
            if client is None:
                raise RuntimeError("no worker")
            await client.tts_unload()

        def footprint(model: str):
            _client, domain = target()
            return gpu.footprint(domain.key, model) if domain is not None else None

        return cls(health=health, unload=unload, in_use=in_use,
                   shared=lambda: target()[1] is not None, stop_tts=stop_tts, footprint=footprint,
                   note_load=gpu.note_proxy_load, note_release=gpu.note_proxy_release, protected=gpu.protected)


# ---------------------------------------------------------------- the ASGI app
class _Counters(dict):
    """The proxy's counters; every `counters[k] += n` tells `on_change` (the change feed, coalesced there)."""

    def __init__(self, data, on_change):
        super().__init__(data)
        self._on_change = on_change

    def __setitem__(self, key, value):
        super().__setitem__(key, value)
        self._on_change()


B64_MAX_BYTES = 32 * 1024 * 1024   # an embeddings answer buffered to re-encode it as base64 (a batch is a few MB)
_UNNAMED = "\0unnamed"        # the model gate's key for a request without `model`


class LmProxy:
    """The proxy as a raw ASGI app (no buffering, no framework). Ring and counters live here, so they survive a
    restart of the listener; the upstream httpx client is shared and created on first use (`transport` is the test
    seam)."""

    def __init__(self, *, settings_fn: Callable[[], ProxySettings], limits: ProxyLimits,
                 base_url_fn: Callable[[], str], in_flight: Callable | None = None,
                 extra_allowed_fn: Callable[[], list[str]] = lambda: [], transport=None,
                 handover: "Handover | None" = None,
                 clock: Callable[[], float] = time.monotonic, keys=None):
        self.keys = keys                  # ApiKeys: any active `lm_proxy` key opens the proxy (None = the one key in settings)
        self.settings_fn, self.limits, self.base_url_fn = settings_fn, limits, base_url_fn
        self.in_flight, self.extra_allowed_fn, self.transport, self.clock = in_flight, extra_allowed_fn, transport, clock
        self.handover = handover          # DR-3: None = no worker to hand the card to (the proxy alone)
        self._handover_tasks: set[asyncio.Task] = set()   # the release runs detached from a cancelled request
        # BUG-8: the pending release per model, so the next request of the same turn can take the model back
        self._pending_release: dict[str, tuple[asyncio.Task, _Handover]] = {}
        self._releasing: set[asyncio.Task] = set()        # past the grace window: never cancelled, only awaited
        # a turn that continues inherits "we loaded this model", so the last turn of the turn still releases it
        self._carry: dict[str, _Handover] = {}
        self.ring = RecentRing(RECENT_MAX)
        self.counters = _Counters(dict.fromkeys(COUNTERS, 0), self.ring.touch)   # #69: either one moving is a change
        self.active = 0
        self._waiters: deque[asyncio.Future] = deque()   # FIFO: callers waiting for a generation slot
        # model gate: LM Studio evicts a running model (and fails its requests) when another model is requested, so
        # a named model other than the one in flight waits for it to drain. `_want`: waiter -> its named model.
        self._want: dict[asyncio.Future, str] = {}
        self._gate_model, self._gate_n = "", 0           # the gate key in flight and how many hold the gate
        # models that answered 2xx since LM Studio last loaded something else: a cold model goes through the gate one
        # request at a time (concurrent first loads make LM Studio answer 500), a warm one up to the cap
        self._warm: set[str] = set()
        self._stale = ""                      # the previous gate model, to unload before the switching request runs
        # QA W3: generations in flight per model, and the release a finished turn still owes while another turn
        # of that model is running: the **last** turn to end on a model the proxy loaded schedules the release.
        self._model_active: dict[str, int] = {}
        self._owed: dict[str, _Handover] = {}
        self._drain = asyncio.Event()       # set from `aclose` until `reopen`: a release skips its grace wait
        self._epoch = 0                     # bumped by `reopen`, so a drain that began earlier cannot close again
        self._closed = False                # after `aclose`: no release is scheduled, the client is not recreated
        self._client: httpx.AsyncClient | None = None
        self._log_limit = _PeerLogLimiter()

    # --- the upstream client ---
    def client(self) -> httpx.AsyncClient:
        if self._closed:
            raise httpx.ConnectError("the proxy is stopped")   # never recreate the client after `aclose`
        if self._client is None:
            # trust_env off: the token must never travel through an HTTP(S)_PROXY from the environment
            # cookies: a jar that never stores, so a Set-Cookie from LM Studio (or a gateway in front of it) is
            # never replayed on a later request, whoever the caller is
            self._client = httpx.AsyncClient(
                transport=self.transport, follow_redirects=False, trust_env=False,
                cookies=http.cookiejar.CookieJar(policy=_NoCookies()),
                timeout=httpx.Timeout(None, connect=CONNECT_SEC, write=BODY_SEC, pool=CONNECT_SEC))
        return self._client

    async def aclose(self) -> None:
        """S2: drain on shutdown. Every release still owed goes out now (no grace wait), the ones already pending
        skip their grace, and all of them are awaited for at most `HANDOVER_UNLOAD_SEC` before the client closes
        (the unloads need it) — a model the proxy loaded is not left resident on the card by a restart."""
        epoch = self._epoch
        self._drain.set()                         # a turn ending during the drain releases at once too
        while self._waiters:                      # queued callers get 429 busy now (a cancelled future = the wait is over)
            w = self._waiters.popleft()
            self._want.pop(w, None)
            w.cancel()
        try:
            cfg = self.settings_fn()
            for model in list(self._owed):
                self._schedule_release(self._owed.pop(model), cfg)
            deadline = self.clock() + HANDOVER_UNLOAD_SEC
            while tasks := {t for t in self._handover_tasks if not t.done()}:
                left = deadline - self.clock()
                if left <= 0:
                    break
                await asyncio.wait(tasks, timeout=left)
            late = [t for t in self._handover_tasks if not t.done()]
            for task in late:
                task.cancel()
            await asyncio.gather(*late, return_exceptions=True)
        except Exception as e:                    # noqa: BLE001 - shutting down: never raise from the drain
            log.info("lmproxy handover: could not drain the releases (%s)", type(e).__name__)
        finally:
            if epoch == self._epoch:              # a `reopen` during the drain wins
                self._closed = True               # nothing after this schedules a release or recreates the client
        client, self._client = self._client, None
        if client is not None:
            await client.aclose()

    def reopen(self) -> None:
        """The listener starts again after a stop: releases get their grace and the client is created on use."""
        self._epoch += 1
        self._closed = False
        self._drain.clear()

    def recent(self) -> list[dict]:
        return [{k: e.get(k) for k in RECENT_KEYS} for e in self.ring.list()]

    # --- ASGI ---
    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            return
        quiet = _IN_PROXY.set(True)
        try:
            await self._handle(scope, receive, send)
        finally:
            _IN_PROXY.reset(quiet)

    async def _handle(self, scope, receive, send):
        t0 = self.clock()
        method = scope.get("method", "GET")
        path = scope.get("path") or ""
        peer = (scope.get("client") or (None,))[0]
        turn = _Turn(secrets.token_hex(3), peer, method, t0)
        family = family_for(path)
        self.counters["requests"] += 1
        cfg = self.settings_fn()
        if not peer_allowed(peer, [*cfg.allow, *self._extra()], cfg.allow_any):
            self.counters["denied"] += 1
            self._rate_log("deny", peer)
            return await self._send_error(send, family, _Refused(403, "forbidden"))
        headers = _headers(scope)
        if not self._key_ok(cfg, headers):                  # before the route: keyless callers learn nothing of it
            self.counters["unauthorized"] += 1
            self._rate_log("unauthorized", peer)
            return await self._send_error(send, family, _Refused(
                401, "invalid_api_key", headers=[(b"www-authenticate", b'Bearer realm="lm-proxy"')]))
        route = classify(method, path, allow_load=cfg.allow_load) if path_ok(scope.get("raw_path") or b"", path) \
            else Blocked(404, "blocked")
        if isinstance(route, Blocked) and route.status == 404:
            self.counters["blocked"] += 1
            turn.status, turn.outcome = 404, route.code
            turn.route = route.key or turn.route
            await self._send_error(send, family, _Refused(404, route.code))
            return self._finish(turn)
        if isinstance(route, Blocked):                      # 405 + Allow
            turn.status, turn.outcome = 405, route.code
            await self._send_error(send, family, _Refused(405, route.code, headers=[(b"allow", route.allow.encode())]))
            return self._finish(turn)
        turn.route, turn.path, turn.model_type = route.key, path, route.model_type
        try:
            await self._serve(scope, receive, send, route, cfg, headers, turn)
        except _Refused as e:
            turn.status, turn.outcome = e.status, e.code
            await self._send_error(send, route.family, e)
        except (asyncio.CancelledError, KeyboardInterrupt, SystemExit):
            turn.outcome = "cancelled"
            raise
        except Exception as e:                              # noqa: BLE001 - by type only, never the message
            log.warning("lmproxy req=%s failed (%s)", turn.rid, type(e).__name__)
            turn.outcome = "proxy_error"
            if not turn.started:
                turn.status = 500
                await self._send_error(send, route.family, _Refused(500, "proxy_error"))
        finally:
            self._finish(turn)

    def _extra(self) -> list[str]:
        try:
            return list(self.extra_allowed_fn() or [])
        except Exception:                                   # noqa: BLE001 - unknown = trust nothing extra
            return []

    def _rate_log(self, kind: str, peer) -> None:
        suppressed = self._log_limit.allow((kind, peer))
        if suppressed is not None:
            log.info("lmproxy %s peer=%s suppressed=%d", kind, peer, suppressed)

    def _key_ok(self, cfg: ProxySettings, headers: dict[str, str]) -> bool:
        auth = headers.get("authorization", "")
        key = auth[7:].strip() if auth[:7].lower() == "bearer " else ""
        key = key or headers.get("x-api-key", "").strip()
        if not key:
            return False
        if self.keys is not None:                           # shared key store: the caller is counted, never logged
            return self.keys.verify(key, "lm_proxy") is not None
        if not cfg.key_hash:
            return False
        return hmac.compare_digest(key_hash(key), cfg.key_hash)

    async def _serve(self, scope, receive, send, route: Route, cfg: ProxySettings, headers: dict, turn: _Turn):
        body = None
        if route.method == "POST" and route.body:
            ctype = headers.get("content-type", "").split(";", 1)[0].strip().lower()
            if ctype != "application/json":
                raise _Refused(415, "unsupported_media_type")
            raw = await self._read_body(receive, headers)
            if raw is None:                                 # the caller left during its upload
                turn.outcome = "cancelled"
                return
            turn.bytes_in = len(raw)
            data = parse_body(raw)
            if route.kind == "generation":
                if data.get("tools") is not None and not isinstance(data["tools"], list):
                    raise _Refused(400, "invalid_json", "`tools` must be a list.")
                if route.mcp == "native" and data.get("integrations") is not None \
                        and not isinstance(data["integrations"], list):
                    raise _Refused(400, "invalid_json", "`integrations` must be a list.")
                if not cfg.allow_mcp:
                    data, turn.mcp_removed = strip_mcp(route.mcp, data)
                    self.counters["mcp_removed"] += turn.mcp_removed
                if cfg.fixed_model and route.model_type == "llm":
                    data, turn.model_from = rewrite_model(data, cfg.fixed_model), "fixed"
                elif "model" in data:
                    turn.model_from = "request"
                    m = data["model"]
                    if not (isinstance(m, str) and MODEL_RE.match(m)):
                        raise _Refused(400, "invalid_json", "`model` must be an LM Studio model id.")
                turn.model = data.get("model")      # validated above (or the fixed one); None = LM Studio's choice
                turn.stream = data.get("stream") is True
                turn.tooled = bool(data.get("tools") or data.get("integrations"))
                turn.b64 = route.key == "embeddings" and data.get("encoding_format") == "base64"
            if route.key == "load" and isinstance(data.get("model"), str) and MODEL_RE.match(data["model"]):
                turn.model = data["model"]            # S4b: the model the caller asks LM Studio to load
            body = serialise_body(data)
        gate = turn.gate = turn.model if isinstance(turn.model, str) else _UNNAMED
        if route.kind == "generation":
            if not await self._take_slot(receive, gate):
                turn.outcome = "cancelled"          # the caller left while queued: no slot was taken
                return
        stale, self._stale = self._stale, ""     # set by `_admit` for the request that switched models
        try:
            if route.kind == "generation":
                if stale and stale != _UNNAMED:
                    await self._unload_models(lambda k: k == stale)   # a clean card: LM Studio fails to allocate otherwise
                # A: name the model LM Studio would pick (bookkeeping only). The count goes up only once the key is
                # known, so a cancel during the read cannot unbalance it (`counted`).
                turn.eff_model = turn.model or await self._resolve_model(cfg, turn)
                self._model_active[turn.eff_model] = self._model_active.get(turn.eff_model, 0) + 1
                turn.counted = True
            await self._forward_until_disconnect(receive, send, route, cfg, headers, body, turn)
        finally:
            if route.kind == "generation":
                self._free_slot()
                self._turn_ended(turn, cfg)

    def _admissible(self, model: str) -> bool:
        """A slot is free and `model` may run now: none is in flight, or it is the one in flight and warm. Requests
        without a `model` (LM Studio's pick) are one more gate key, `_UNNAMED`: shortcut: they never share with a
        named model even when LM Studio would pick the same one."""
        return self.active < self.limits.max_concurrent and (
            not self._gate_n or (model == self._gate_model and model in self._warm))

    def _admit(self, model: str) -> None:
        self.active += 1
        if model != self._gate_model:
            self._warm.discard(self._gate_model)    # LM Studio may evict the previous model for this one
            self._stale = self._gate_model          # the request that triggered the switch unloads it first
        self._gate_model, self._gate_n = model, self._gate_n + 1

    async def _take_slot(self, receive, model: str) -> bool:
        """Take a generation slot, waiting FIFO up to `queue_sec` (a slow turn, e.g. a model reload, holds its slot).
        A model other than the one in flight also waits for that one to drain (the model gate); a waiter holds no
        slot, so the running model always finishes and frees it.
        True = `self.active` was incremented; False = the caller disconnected while queued; _Refused 429 busy when
        the queue is full or the wait ran out."""
        if self._admissible(model) and not self._waiters:
            self._admit(model)
            return True
        if len(self._waiters) >= QUEUE_MAX or self._drain.is_set():   # full, or shutting down: nobody new waits
            raise self._busy_refusal()
        fut = asyncio.get_running_loop().create_future()
        self._waiters.append(fut)
        self._want[fut] = model
        watch = asyncio.create_task(_until_disconnect(receive))
        try:
            await asyncio.wait({fut, watch}, timeout=self.limits.queue_sec, return_when=asyncio.FIRST_COMPLETED)
            if fut.done() and not fut.cancelled():
                fut = None                          # granted: `_free_slot` already counted the slot for us
                return True
            left = watch.done()
        finally:
            if fut is not None:                     # synchronous first: a second cancel in the await below must not skip it
                if fut.done() and not fut.cancelled():
                    self._free_slot()               # granted at the same moment we were cancelled: pass it on
                else:
                    fut.cancel()
                    with contextlib.suppress(ValueError):
                        self._waiters.remove(fut)
                    self._pump()                    # a head that blocked the line may be gone: let the rest in
                self._want.pop(fut, None)
            watch.cancel()
            await asyncio.gather(watch, return_exceptions=True)   # retrieves its exception: no "never retrieved"
        if left:
            return False
        raise self._busy_refusal()

    def _busy_refusal(self) -> _Refused:
        self.counters["busy"] += 1
        return _Refused(429, "busy", headers=[(b"retry-after", b"1")])

    def _free_slot(self) -> None:
        """Give a slot back and hand it straight to the oldest waiter(s), so FIFO holds and no one steals it."""
        self.active -= 1
        self._gate_n -= 1
        self._pump()

    def _pump(self) -> None:
        """Grant waiters strictly in order; a head that must wait for a model switch blocks the ones behind it."""
        while self._waiters:
            w = self._waiters[0]
            if w.done():
                self._waiters.popleft()
                self._want.pop(w, None)
                continue
            model = self._want.get(w, _UNNAMED)
            if not self._admissible(model):
                return
            self._waiters.popleft()
            self._want.pop(w, None)
            self._admit(model)
            w.set_result(None)

    async def _unload_models(self, pick: Callable[[str], bool]) -> None:
        """Unload every loaded instance of the LM Studio models whose key `pick` accepts (the owner's protected list
        is kept), waiting for the unloads, bounded. Never raises; a model that goes is cold again. Does nothing with
        the handover off (the Handover switch is what lets the proxy unload anything)."""
        if self.handover is None or not self.settings_fn().handover:
            return
        try:
            async with asyncio.timeout(HANDOVER_UNLOAD_SEC):
                status, data = await self._lm_call(_ROUTE_V1_MODELS)
                for row in (data.get("models") if status == 200 else None) or ():
                    key = row.get("key") or row.get("id") if isinstance(row, dict) else None
                    if not isinstance(key, str) or not pick(key):
                        continue
                    if self._is_protected(key):
                        continue
                    for inst in loaded_instances(row):
                        await self._lm_call(_ROUTE_UNLOAD, {"instance_id": inst["id"]})
                    self._warm.difference_update((key, _UNNAMED))
        except TimeoutError:
            log.info("lmproxy: unloading the previous model took too long — going on")

    def _busy(self, model: str) -> bool:
        """Another generation is in flight for `model` (an unnamed model, LM Studio's pick, counts every one)."""
        if not model:
            return self.active > 0
        # an unresolved turn (key "") may be using `model` too
        return self._model_active.get(model, 0) > 0 or self._model_active.get("", 0) > 0

    def _owe(self, handed: _Handover) -> None:
        """Park a release until the last turn on that model ends; two parked ones merge like `_schedule_release`'s."""
        old = self._owed.get(handed.model)
        if old is not None:
            handed = _Handover(handed.model, old.loaded_before & handed.loaded_before, min(old.t0, handed.t0),
                               carried=old.carried or handed.carried)
        self._owed[handed.model] = handed

    def _turn_ended(self, turn: _Turn, cfg: ProxySettings) -> None:
        """QA W3: a turn ended. Only now does it stop counting as "another generation in flight"; the release owed for
        this model (this turn's own, or one an earlier overlapping turn left) goes out when no turn of it is left."""
        key = turn.eff_model
        if turn.counted:
            left = self._model_active.get(key, 1) - 1
            if left > 0:
                self._model_active[key] = left
            else:
                self._model_active.pop(key, None)
        if turn.release is not None:
            self._owe(turn.release)
        if not key:
            # an unresolved turn's `_take_back("")` carried every cancelled release, but it only inherits `_carry[""]`:
            # the rest go back to `_owed`, or nothing would ever release them
            for model in list(self._carry):
                self._owe(self._carry.pop(model))
        # W1: a queued turn, or one just granted a slot that has not counted its model yet, may use this model next:
        # keep the release owed (it goes out when the last of them ends) instead of unload + reload thrash
        if not self._drain.is_set() and (self._waiters or self.active > sum(self._model_active.values())):
            return
        # every owed release whose own model is idle goes out: an unresolved turn ending may free several models
        for model in list(self._owed):
            if not self._busy(model):
                self._schedule_release(self._owed.pop(model), cfg)

    async def _read_body(self, receive, headers: dict) -> bytes | None:
        cap = self.limits.max_body_mb * 1024 * 1024
        declared = headers.get("content-length", "")
        if declared.isdigit() and int(declared) > cap:
            raise _Refused(413, "body_too_large")
        chunks, size = [], 0
        try:
            async with asyncio.timeout(BODY_SEC):
                while True:
                    msg = await receive()
                    if msg["type"] == "http.disconnect":
                        return None
                    part = msg.get("body", b"")
                    size += len(part)
                    if size > cap:
                        raise _Refused(413, "body_too_large")
                    chunks.append(part)
                    if not msg.get("more_body", False):
                        return b"".join(chunks)
        except TimeoutError:
            raise _Refused(408, "body_timeout") from None

    async def _forward_until_disconnect(self, receive, send, route, cfg, headers, body, turn: _Turn) -> None:
        """Run the upstream exchange as its own task and cancel it the moment the caller disconnects, so LM Studio
        stops generating for nobody."""
        fwd = asyncio.create_task(self._forward(send, route, cfg, headers, body, turn))
        watch = asyncio.create_task(_until_disconnect(receive))
        try:
            done, _ = await asyncio.wait({fwd, watch}, return_when=asyncio.FIRST_COMPLETED)
            if fwd not in done:
                fwd.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await fwd
                turn.outcome = "cancelled"
                return
            fwd.result()
        finally:
            for t in (fwd, watch):
                if not t.done():
                    t.cancel()
            await asyncio.gather(fwd, watch, return_exceptions=True)

    def _timeouts(self, route: Route) -> tuple[float, float, float]:
        """(first byte, idle between chunks, whole answer)."""
        if route.kind == "generation":
            lim = self.limits
            return lim.first_byte_sec, lim.idle_sec, lim.max_sec
        t = LOAD_SEC if route.kind == "load" else READ_SEC
        return t, t, t

    def upstream_target(self, path: str) -> tuple[str, str, str | None]:
        """(base URL, upstream URL, token) — the token is read per request for exactly this URL (56n4: only the
        host it was saved for gets it), never cached."""
        base = self.base_url_fn() or ""
        root = server_root(base)
        url = root + path if root else ""
        return base, url, current_token(url) if url else None

    async def _forward(self, send, route: Route, cfg: ProxySettings, headers: dict, body, turn: _Turn) -> None:
        base, url, token = self.upstream_target(turn.path)
        if not url:
            raise _Refused(502, "lmstudio_unreachable", "The LM Studio Base URL in System → Text model is not an "
                                                        "http(s) address.")
        hdrs = upstream_headers(route, headers, token, allow_mcp=cfg.allow_mcp, has_body=body is not None)
        first_byte, idle, max_sec = self._timeouts(route)
        # a request without `model` (LM Studio picks) is still counted, under "" (InFlight's own "no model" key)
        track = (self.in_flight(base, turn.model or "") if route.kind == "generation" and self.in_flight is not None
                 else contextlib.nullcontext())
        # BUG-8: a generation for this model cancels the release the previous turn scheduled. It runs **before**
        # `_handover_before`, so the model is still resident there and no speech is freed for a turn that is
        # already continuing. If the cancel lost the race, this waits for the unload to finish — a completed
        # unload always reloads cleanly, an overlapping one is what LM Studio answers with "Model is unloaded."
        if route.kind == "generation":
            if await self._take_back(turn.eff_model):
                turn.rows = None                  # waited on an unload: the list read before it is stale
        # DR-3 half 1, before anything is sent upstream: never raises, and nothing at all is read when the
        # handover is off, the route is not a generation, or LM Studio already holds the model.
        handed = await self._handover_before(cfg, turn) if route.kind == "generation" else None
        if handed is None and route.kind == "generation":
            # W1: `_handover_before` came back early (no model, not on one machine, LM Studio's list failed) while a
            # cancelled release is still owed for this model: this request inherits it, or nothing would release it
            handed = self._carry.pop(turn.eff_model, None)
        if route.key == "load":
            await self._handover_before_load(cfg, turn.model)
        answered = False
        try:
            with track:
                resp = await self._open(route, url, hdrs, body, first_byte)
                answered = True
                try:
                    if resp.status_code == 401:
                        self.counters["upstream_errors"] += 1
                        raise _Refused(502, "lmstudio_auth", TOKEN_REFUSED if token else TOKEN_NEEDED)
                    if resp.status_code == 403:
                        # never an auth verdict: LM Studio also answers 403 for an unknown/disallowed plugin id
                        self.counters["upstream_errors"] += 1
                        raise _Refused(502, "lmstudio_forbidden", await _forbidden_message(resp, token))
                    if 300 <= resp.status_code < 400:
                        self.counters["upstream_errors"] += 1
                        raise _Refused(502, "lmstudio_redirect")
                    peeked = None
                    if route.kind == "generation" and resp.status_code in (200, 400, 500):
                        # S6: LM Studio answers `200` + "Model is unloaded." when the model was released a moment
                        # before this request (or 400/500 on a load race): nothing has reached the caller yet, so
                        # ask once more
                        resp, peeked = await self._peek_unloaded(resp, route, url, hdrs, body, turn, first_byte)
                    if (route.kind == "generation" and 200 <= resp.status_code < 300
                            and (peeked is None or not peeked.unloaded()) and turn.gate not in self._warm):
                        self._warm.add(turn.gate)
                        self._pump()                  # cold-model waiters may now run beside this one
                    if turn.b64 and 200 <= resp.status_code < 300:
                        resp, peeked = await self._embeddings_b64(resp, peeked, max_sec), None
                    await self._stream(send, resp, turn, first_byte, idle, max_sec, peeked)
                finally:
                    await resp.aclose()
        finally:
            # DR-3 half 2: after the answer (or the caller leaving mid-stream) release what this request loaded,
            # after a grace window (BUG-8) and as a **detached** task — `_forward` is cancelled the moment the
            # caller disconnects, and awaiting the unload here lost it (seen live: `outcome=cancelled`). W2: a
            # request that inherited a cancelled release owes it even when it failed before LM Studio answered.
            # It is queued by `_serve` once the request has ended (W3).
            if handed is not None and (answered or handed.carried):
                turn.release = handed

    # --- DR-3: the GPU handover between a chat answer and the worker's speech model ---
    async def _lm_call(self, route: Route, payload: dict | None = None) -> tuple[int, dict]:
        """One small call of the proxy's own to LM Studio (its model list, an unload): the same upstream client,
        token and headers as the forwarding path, never counted as an upstream error, never raising. `(0, {})`
        means no answer at all."""
        if self._closed:
            return 0, {}                          # stopped: never recreate the closed client
        _base, url, token = self.upstream_target(route.pattern)
        if not url:
            return 0, {}
        body = serialise_body(payload) if payload is not None else None
        hdrs = upstream_headers(route, {}, token, allow_mcp=False, has_body=body is not None)
        try:
            resp = await self._open(route, url, hdrs, body, HANDOVER_SEC, count=False)
        except _Refused:
            return 0, {}
        try:
            if resp.status_code >= 300:
                return resp.status_code, {}
            async with asyncio.timeout(HANDOVER_SEC):
                raw = await resp.aread()
        except (TimeoutError, httpx.HTTPError):
            return 0, {}
        finally:
            await resp.aclose()
        try:
            data = json.loads(raw)
        except ValueError:
            return resp.status_code, {}
        return resp.status_code, data if isinstance(data, dict) else {}

    async def _embeddings_b64(self, resp, peeked, max_sec: float) -> httpx.Response:
        """The client asked for `encoding_format: "base64"`, which LM Studio ignores (it returns float lists): buffer
        the answer (capped) and re-encode each `data[i].embedding` as base64 little-endian float32. An answer that is
        not that shape goes back unchanged."""
        buf = bytearray()
        try:
            async with asyncio.timeout(max_sec):
                if peeked is not None:
                    with contextlib.suppress(StopAsyncIteration):   # an empty body
                        buf += peeked.take()
                it = peeked.it if peeked is not None else resp.aiter_bytes()
                async for chunk in it:
                    buf += chunk
                    if len(buf) > B64_MAX_BYTES:
                        raise _Refused(502, "proxy_error", "The embeddings answer is too large to re-encode.")
        except (TimeoutError, httpx.HTTPError):
            raise _Refused(502, "proxy_error") from None
        finally:
            await resp.aclose()
        body = _b64_embeddings(bytes(buf))
        if body is None:
            log.warning("lmproxy: could not re-encode the embeddings answer as base64 — passing it through unchanged")
            body = bytes(buf)
        skip = {"content-length", "content-encoding", "transfer-encoding"}
        return httpx.Response(resp.status_code, content=body,
                              headers=[(k, v) for k, v in resp.headers.items() if k.lower() not in skip])

    async def _peek_unloaded(self, resp, route, url, hdrs, body, turn, first_byte):
        """S6: read the first chunk of a 200 generation answer; when it says "Model is unloaded." (LM Studio's
        reply to a request that raced the release of its model) and nothing was sent yet, re-send the request
        **once**. Returns `(response, peeked)`; `peeked` hands the chunk (or the failure) read here to `_stream`
        so the bytes the caller sees are exactly the upstream's."""
        peeked = await _Peek.read(resp, self.clock, turn.t0 + first_byte)
        if not peeked.retryable(resp.status_code, turn.tooled):
            return resp, peeked
        if peeked.alloc_failed():                # a card too full to load the model: free every other model, then retry
            model = turn.eff_model or turn.model or ""
            await self._unload_models(lambda k: k != model)
        log.info("lmproxy req=%s: LM Studio said the model was unloaded — retrying once", turn.rid)
        await resp.aclose()
        await asyncio.sleep(RETRY_UNLOADED_WAIT_SEC)
        again = await self._open(route, url, hdrs, body, first_byte)
        try:
            if again.status_code != 200:
                return again, None
            return again, await _Peek.read(again, self.clock, turn.t0 + first_byte + RETRY_UNLOADED_WAIT_SEC)
        except BaseException:                    # W4: a cancel (the caller left) must not leak the retry's connection
            await again.aclose()
            raise

    async def _resolve_model(self, cfg: ProxySettings, turn: "_Turn | None" = None) -> str:
        """A: a body without `model` (LM Studio picks). Name the model it would use, for the refcount and the
        handover only — the request body is never rewritten. One loaded LLM: that one. None loaded: the only LLM
        LM Studio lists (its sole possible default). Anything unclear (several, none, no answer, not shared, the
        handover off) returns "", which keeps the old "an unnamed model counts every one" behaviour."""
        if self.handover is None or not cfg.handover:
            return ""
        try:
            if not self.handover.shared():
                return ""
            status, data = await self._lm_call(_ROUTE_V1_MODELS)
            rows = data.get("models") if status == 200 else None
            if turn is not None and isinstance(rows, list):
                turn.rows = rows                  # `_handover_before` reuses it: one read, not two
            want = turn.model_type if turn is not None else "llm"
            llms = [r for r in rows or () if isinstance(r, dict) and r.get("type", "llm") == want]
            keys = [r.get("key") or r.get("id") for r in llms]
            loaded = [k for r, k in zip(llms, keys) if loaded_instances(r)]
            pick = loaded if loaded else keys
            if len(pick) == 1 and isinstance(pick[0], str) and MODEL_RE.match(pick[0]):
                return pick[0]
        except Exception as e:                    # noqa: BLE001 - unresolved is the safe answer
            log.info("lmproxy handover: could not resolve the unnamed model (%s)", type(e).__name__)
        return ""

    async def _handover_before(self, cfg: ProxySettings, turn: _Turn) -> _Handover | None:
        """DR-3 half 1: make room on the worker's card for the chat model that is about to answer.

        Reads LM Studio's own list (the model's size and whether it is already resident). A resident model needs
        no room — and must never be released afterwards — so that is the end of it; otherwise the worker's
        `/health` says whether the chat model fits next to its resident speech model(s), and those are unloaded
        when it does not. Every failure returns None and the request is forwarded exactly as before."""
        if self.handover is None or not cfg.handover or not turn.eff_model:
            return None
        try:
            if not self.handover.shared():
                return None                       # LM Studio on another machine: nothing here frees that card
            rows = turn.rows
            if rows is None:
                status, data = await self._lm_call(_ROUTE_V1_MODELS)
                if status != 200:
                    return None
                rows = data.get("models")
            row = _lm_row(rows, turn.eff_model)
            if row is None:
                return None                       # LM Studio does not list it: no size to plan with
            before = {i["id"] for i in loaded_instances(row)}
            # BUG-8: a turn that continues (its release was cancelled) keeps the **original** pre-load set and
            # start time, so the last request of the turn still releases what the first one loaded.
            carry = self._carry.pop(turn.eff_model, None)
            handed = _Handover(turn.eff_model, carry.loaded_before if carry is not None else before,
                               carry.t0 if carry is not None else self.clock(), carried=carry is not None)
            if not handed.loaded_before:
                self._note_load(turn.eff_model, handed.loaded_before)
            if not before:
                await self._free_speech(row, turn.eff_model)
            return handed
        except Exception as e:                    # noqa: BLE001 - the answer is never lost to the handover
            log.info("lmproxy handover: could not prepare the card (%s)", type(e).__name__)
            return None

    async def _handover_before_load(self, cfg: ProxySettings, model: str | None) -> None:
        """#66 S4b (owner Q3, free speech first): a caller-issued `POST /api/v1/models/load` makes the same room on the
        card as a chat does, through the same `_free_speech`. Only the first half: the caller owns the model it
        loaded (nothing is released afterwards, nothing is noted for GPU sharing). A model LM Studio already holds, one
        it does not list, or any failure along the way: forwarded exactly as before. Never raises.

        MUST STAY STATELESS: it never records a `_Handover`, an owed or a carried release, a `_model_active` count or
        a GPU-sharing note — any of those would make the proxy unload the caller's model later. The one thing it does
        with the release bookkeeping is to take it away (W2): a release a chat turn left pending for this model is
        cancelled and its carried entry dropped, so it cannot unload the model the caller is loading right now."""
        if self.handover is None or not cfg.handover or not model:
            return
        try:
            await self._take_back(model)
            self._carry.pop(model, None)
        except Exception as e:                    # noqa: BLE001 - never lose the load
            log.info("lmproxy handover: could not take back a pending release (%s)", type(e).__name__)
        try:
            if not self.handover.shared():
                return
            status, data = await self._lm_call(_ROUTE_V1_MODELS)
            row = _lm_row(data.get("models"), model) if status == 200 else None
            if row is None or loaded_instances(row):
                return
            await self._free_speech(row, model)
        except Exception as e:                    # noqa: BLE001 - the load is never lost to the handover
            log.info("lmproxy handover: could not prepare the card for a load (%s)", type(e).__name__)

    async def _free_speech(self, row: dict, model: str) -> None:
        """DR-3 half 1: unload the worker's resident speech model(s) when the chat model does not fit next to
        them. Never raises; never while the worker is transcribing (its own 409 is the last guard); the TTS child
        is the worker's business, never ours."""
        handover = self.handover
        try:
            async with asyncio.timeout(HANDOVER_SEC):
                health = await handover.health()
        except Exception as e:                    # noqa: BLE001 - best effort
            log.info("lmproxy handover: the worker's /health did not answer (%s)", type(e).__name__)
            return
        if not isinstance(health, dict):
            return
        free = _mb(health.get("vram_free_mb"))
        if row.get("type") == "embedding":
            # W3: an embedding model has no chat KV cache: weights x factor only (a small one must not stop speech)
            size = row.get("size_bytes")
            ok = isinstance(size, (int, float)) and not isinstance(size, bool) and size > 0
            estimate = int(size / 2**20 * TEXT_FACTOR) if ok else None
        else:
            estimate = estimate_text_mb(row.get("size_bytes"), _mb(row.get("max_context_length")))
        # The learned footprint (what this model really took last time) beats a size estimate: measured on the
        # laptop 2026-10-30, qwen3.8-4b needed 5,442 MB while the estimate said 3,943 MB — the chat then failed
        # to load with the speech model already freed. When there is no footprint, stay conservative (×1.4).
        learned = None
        try:
            learned = self.handover.footprint(model) if self.handover.footprint else None
        except Exception:                         # noqa: BLE001 - a missing footprint is not an error
            learned = None
        need = _mb(learned) if learned else (int(estimate * 1.4) if estimate else None)
        if free is None or need is None:
            return                                # no numbers to decide with: LM Studio decides, as before
        if free >= need + MARGIN_DEFAULT_MB:
            return                                # it fits: no call, no unload (the happy path)
        resident = resident_speech(health)
        if not resident and handover.stop_tts is None:
            return                                # nothing to free and no child to stop
        try:
            busy = bool(handover.in_use()) or health.get("busy") is True or (_mb(health.get("queue")) or 0) > 0
        except Exception:                         # noqa: BLE001 - unknown = assume it could be transcribing
            busy = True
        if busy:
            log.info("lmproxy handover: kept speech for %s — the worker is transcribing", model)
            return
        freed = 0
        for model_id, mb in resident:
            try:
                async with asyncio.timeout(HANDOVER_UNLOAD_SEC):
                    await handover.unload(model_id)
            except Exception as e:                # noqa: BLE001 - one refusal does not stop the others
                log.info("lmproxy handover: could not free speech %s (%s)", model_id, type(e).__name__)
                continue
            freed += mb or 0
        if resident:
            log.info("lmproxy handover: freed %d speech model(s) for %s (%d MB free, %d MB needed, %d MB freed)",
                     len(resident), model, free, need, freed)
        # The worker's own LFM3 speech child holds ~3 GB and is **not** in `loaded_models`, and the worker's
        # `vram_free_mb` is cached for a few seconds — so a "free + freed is enough" check is exactly what failed
        # live (19:49: stale free said 8.4 GB, the card really had 4.8 GB). Stop the child **whenever the chat
        # model is not already resident**: it reloads in ~1 s on the next /tts/speak, and a failed chat load costs
        # far more. Only skip it when it is already stopped.
        if handover.stop_tts is not None:
            try:
                async with asyncio.timeout(HANDOVER_UNLOAD_SEC):
                    await handover.stop_tts()
                log.info("lmproxy handover: stopped the worker's speech child for %s (%d MB free, %d MB needed)",
                         model, free + freed, need)
            except Exception as e:                # noqa: BLE001 - the child is the worker's business
                log.info("lmproxy handover: could not stop the speech child for %s (%s)", model, type(e).__name__)

    def _note_load(self, model: str, loaded_before: set[str]) -> None:
        """BUG-11: tell GPU sharing this proxy is (about to be) the one that loads `model` — never raises."""
        note = getattr(self.handover, "note_load", None)
        if note is not None:
            with contextlib.suppress(Exception):
                note(model, set(loaded_before))

    def _note_release(self, model: str) -> None:
        note = getattr(self.handover, "note_release", None)
        if note is not None:
            with contextlib.suppress(Exception):
                note(model)

    def _schedule_release(self, handed: _Handover, cfg: ProxySettings) -> None:
        """Queue this turn's release `HANDOVER_RELEASE_GRACE_SEC` from now (BUG-8); the next request cancels it."""
        if self._closed:
            log.info("lmproxy handover: not releasing %s — the proxy is stopped", handed.model)
            return
        previous = self._pending_release.pop(handed.model, None)
        if previous is not None and not previous[0].done():
            previous[0].cancel()
            # W4: two requests for one model overlapped. Whichever loaded it still owes the release, so the merged
            # release keeps the **smaller** "was resident before" set (empty = we loaded it) and the earliest start.
            handed = _Handover(handed.model, previous[1].loaded_before & handed.loaded_before,
                               min(previous[1].t0, handed.t0), carried=previous[1].carried or handed.carried)
        task = asyncio.create_task(self._release_later(handed, cfg))
        self._pending_release[handed.model] = (task, handed)
        self._handover_tasks.add(task)
        task.add_done_callback(self._handover_tasks.discard)
        task.add_done_callback(lambda t, m=handed.model: self._pending_release.pop(m, None)
                               if (entry := self._pending_release.get(m)) is not None and entry[0] is t else None)

    async def _release_later(self, handed: _Handover, cfg: ProxySettings) -> None:
        """The grace window, then the release. A new generation for this model cancels this task."""
        try:
            with contextlib.suppress(TimeoutError):     # `aclose` sets the event: no grace on shutdown
                await asyncio.wait_for(self._drain.wait(), HANDOVER_RELEASE_GRACE_SEC)
        except asyncio.CancelledError:
            log.info("lmproxy handover: kept %s — the next request arrived within %gs",
                     handed.model, HANDOVER_RELEASE_GRACE_SEC)
            return
        task = asyncio.current_task()
        if task is not None:
            self._releasing.add(task)          # past the point of no return: `_take_back` must not cancel it
        try:
            await self._handover_after(handed, cfg)
        finally:
            if task is not None:
                self._releasing.discard(task)

    async def _take_back(self, model: str) -> bool:
        """A generation is starting: cancel the release the previous turn scheduled for this model.

        `model` empty (LM Studio picks) cancels every pending release, because we cannot tell which one it is.
        A release that already passed its grace window is **awaited**, never cancelled and never left racing the
        request: an unload that has finished always lets the next request reload the model cleanly, while one
        still in flight is what produced `Model is unloaded.` (BUG-8). True when it waited on a running unload."""
        waited = False
        for key in ([model] if model else list(self._pending_release)):
            entry = self._pending_release.pop(key, None)
            if entry is None:
                continue
            task, handed = entry
            if task.done():
                continue
            if task in self._releasing:
                waited = True
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(asyncio.shield(task), HANDOVER_UNLOAD_SEC)
                continue
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)     # our own cancellation still propagates
            # the turn continues: carry "we loaded this" into the next request, or nothing would ever release it
            # (that request sees the model resident and would skip it)
            self._carry[handed.model] = handed
        return waited

    def _is_protected(self, model: str) -> bool:
        """W2: protected always wins, even for a model this proxy made LM Studio load. A broken read protects."""
        try:
            return model in set(self.handover.protected())
        except Exception:                                    # noqa: BLE001 - when unsure, do not unload
            log.warning("lmproxy handover: could not read the protected list", exc_info=True)
            return True

    async def _handover_after(self, handed: _Handover, cfg: ProxySettings) -> None:
        """DR-3 half 2: release the LM Studio instance this request made LM Studio load, by instance id.

        Only when the model was **not** resident before (the owner's own model, or one an earlier turn loaded, is
        left alone), and never while another generation is in flight — that one may be using the very instance.
        Every failure is logged once and swallowed: the answer is already delivered."""
        if not cfg.handover or handed.loaded_before:
            return
        try:
            if self.handover is None or not self.handover.shared():
                return                            # LM Studio is not on this machine: nothing here releases its card
        except Exception:                         # noqa: BLE001 - unknown = do not touch it
            return
        if self._is_protected(handed.model):
            log.info("lmproxy handover: kept %s — it is on the protected list", handed.model)
            return
        if self._busy(handed.model):   # this request has ended by now, so any count left is **another** generation
            log.info("lmproxy handover: kept %s — another generation is in flight", handed.model)
            self._owe(handed)           # the last turn to end schedules it again (QA W3)
            return
        try:
            status, data = await self._lm_call(_ROUTE_V1_MODELS)
            if status != 200:
                return
            row = _lm_row(data.get("models"), handed.model)
            if row is None:
                return
            released = []
            for inst in loaded_instances(row):
                if inst["id"] in handed.loaded_before:
                    continue
                unloaded, _body = await self._lm_call(_ROUTE_UNLOAD, {"instance_id": inst["id"]})
                self._warm.difference_update((handed.model, _UNNAMED))   # unloaded: cold again
                if 200 <= unloaded < 300:
                    released.append(inst["id"])
                else:
                    log.info("lmproxy handover: LM Studio refused the unload of %s (%s)", handed.model, unloaded)
            if released:
                log.info("lmproxy handover: unloaded %s (%d instance(s)) after being loaded for %.1f s",
                         handed.model, len(released), self.clock() - handed.t0)
            self._note_release(handed.model)
        except Exception as e:                    # noqa: BLE001 - never after the answer was sent
            log.info("lmproxy handover: could not release %s (%s)", handed.model, type(e).__name__)

    async def _open(self, route: Route, url: str, hdrs: dict, body, first_byte: float, *,
                    count: bool = True) -> httpx.Response:
        """Send the request; `count=False` (the self-test's probe) leaves the `upstream_errors` counter alone."""
        client = self.client()
        req = client.build_request(route.method, url, content=body, headers=hdrs)
        req.headers.pop("cookie", None)                     # belt and braces: the jar never stores (_NoCookies)
        where = netloc(url)
        try:
            async with asyncio.timeout(first_byte):
                return await client.send(req, stream=True, follow_redirects=False)
        except (TimeoutError, httpx.TimeoutException) as e:
            self.counters["upstream_errors"] += count
            log.info("lmproxy upstream timeout before the answer (%s)", type(e).__name__)
            raise _Refused(504, "lmstudio_timeout",
                           f"LM Studio at {where} did not answer in time.") from None
        except httpx.HTTPError as e:
            self.counters["upstream_errors"] += count
            log.info("lmproxy upstream unreachable (%s)", type(e).__name__)
            raise _Refused(502, "lmstudio_unreachable", f"LM Studio at {where} is not answering — is it running "
                                                        f"and serving on the network?") from None

    async def _stream(self, send, resp: httpx.Response, turn: _Turn, first_byte: float, idle: float,
                      max_sec: float, peeked: "_Peek | None" = None) -> None:
        """One response code path for every route: the upstream status and filtered headers, then each chunk as it
        arrives. The next chunk is only read once the caller took the last one (backpressure); a caller that stops
        reading for `write_stall_sec` is dropped. Once the response started, an upstream break, an idle or a max
        timeout returns WITHOUT the final empty chunk: uvicorn then closes the connection mid-body (no terminating
        chunk), so the caller sees an incomplete answer, never a cut-short one that looks complete."""
        status = resp.status_code
        turn.status = status
        if status >= 400:
            turn.outcome = "upstream_error"
            self.counters["upstream_errors"] += 1
        stall = self.limits.write_stall_sec
        try:
            async with asyncio.timeout(stall):
                await send({"type": "http.response.start", "status": status,
                            "headers": filter_response_headers(resp.headers, turn.mcp_removed)})
        except TimeoutError:
            turn.outcome = "write_stall"
            return
        turn.started = True
        start = turn.t0
        # aiter_bytes, not aiter_raw: the upstream is asked for `identity`, but a body it encodes anyway is decoded
        # here, since content-encoding is never passed back
        it = peeked.it if peeked is not None else resp.aiter_bytes()
        first = True
        while True:
            now = self.clock()
            limit = (start + first_byte) if first else now + idle
            limit = min(limit, start + max_sec)
            try:
                if first and peeked is not None:
                    chunk = peeked.take()          # S6: the first chunk was read before the headers went out
                else:
                    async with asyncio.timeout(max(0.0, limit - now)):
                        chunk = await anext(it)
            except StopAsyncIteration:
                break
            except TimeoutError:
                turn.outcome = "timeout"
                log.info("lmproxy req=%s upstream timed out mid-answer", turn.rid)
                return                                      # abort: no final chunk
            except httpx.HTTPError as e:
                turn.outcome = "upstream_broke"
                log.info("lmproxy req=%s upstream broke mid-answer (%s)", turn.rid, type(e).__name__)
                return                                      # abort: no final chunk
            if first:
                first = False
                turn.first_byte_ms = int((self.clock() - turn.t0) * 1000)
            if not chunk:
                continue
            try:
                async with asyncio.timeout(stall):
                    await send({"type": "http.response.body", "body": chunk, "more_body": True})
            except TimeoutError:
                turn.outcome = "write_stall"
                return
            turn.bytes_out += len(chunk)
        try:
            async with asyncio.timeout(stall):
                await send({"type": "http.response.body", "body": b"", "more_body": False})
        except TimeoutError:
            turn.outcome = "write_stall"

    async def _send_error(self, send, family: str, e: _Refused) -> None:
        body = error_body(family, e.status, e.code, e.message)
        hdrs = [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode()), *e.headers]
        try:
            async with asyncio.timeout(self.limits.write_stall_sec):
                await send({"type": "http.response.start", "status": e.status, "headers": hdrs})
                await send({"type": "http.response.body", "body": body, "more_body": False})
        except (TimeoutError, OSError):
            pass

    def _finish(self, turn: _Turn) -> None:
        ms = int((self.clock() - turn.t0) * 1000)
        entry = {"at": turn.at, "peer": turn.peer, "route": turn.route, "method": turn.method, "model": turn.model,
                 "model_from": turn.model_from, "stream": turn.stream, "status": turn.status,
                 "outcome": turn.outcome, "first_byte_ms": turn.first_byte_ms, "duration_ms": ms,
                 "bytes_in": turn.bytes_in, "bytes_out": turn.bytes_out, "mcp_removed": turn.mcp_removed}
        self.ring.add(entry)
        log.info("lmproxy req=%s peer=%s route=%s model=%s stream=%s status=%s outcome=%s in=%d out=%d "
                 "mcp_removed=%d first_byte_ms=%s ms=%d", turn.rid, turn.peer, turn.route, turn.model or "-",
                 "yes" if turn.stream else "no", turn.status if turn.status is not None else "-", turn.outcome,
                 turn.bytes_in, turn.bytes_out, turn.mcp_removed,
                 turn.first_byte_ms if turn.first_byte_ms is not None else "-", ms)

    # --- the self-test's upstream half (same code path as GET /v1/models) ---
    async def probe_models(self) -> dict:
        quiet = _IN_PROXY.set(True)
        try:
            return await self._probe_models()
        finally:
            _IN_PROXY.reset(quiet)

    async def _probe_models(self) -> dict:
        route = ROUTES[0]
        _base, url, token = self.upstream_target(route.pattern)
        out = {"upstream_ok": False, "models": [], "auth": None, "error": None}
        if not url:
            out["error"] = "The LM Studio Base URL in System → Text model is not an http(s) address."
            return out
        hdrs = upstream_headers(route, {}, token, allow_mcp=False, has_body=False)
        try:
            resp = await self._open(route, url, hdrs, None, READ_SEC, count=False)
        except _Refused as e:
            out["error"] = e.message
            return out
        try:
            if resp.status_code in (401, 403):
                out["auth"] = "refused" if token else "required"
                out["error"] = TOKEN_REFUSED if token else TOKEN_NEEDED
                return out
            if resp.status_code != 200:
                out["error"] = f"LM Studio at {netloc(url)} answered {resp.status_code} for its model list."
                return out
            async with asyncio.timeout(READ_SEC):
                raw = await resp.aread()
        except TimeoutError:
            out["error"] = f"LM Studio at {netloc(url)} did not answer in time."
            return out
        except httpx.HTTPError as e:
            out["error"] = f"LM Studio at {netloc(url)} broke off its answer ({type(e).__name__})."
            return out
        finally:
            await resp.aclose()
        try:
            data = json.loads(raw).get("data")
        except (ValueError, AttributeError):
            data = None
        ids = [d.get("id") for d in data if isinstance(d, dict)] if isinstance(data, list) else []
        out["models"] = [i for i in ids if isinstance(i, str) and MODEL_RE.match(i)][:200]
        out["upstream_ok"] = isinstance(data, list)
        if not out["upstream_ok"]:
            out["error"] = f"LM Studio at {netloc(url)} answered something that is not a model list."
        return out


async def _until_disconnect(receive) -> None:
    while True:
        msg = await receive()
        if msg.get("type") == "http.disconnect":
            return


def _headers(scope) -> dict[str, str]:
    """The request headers, lower-case names; latin-1 like the HTTP spec (only ever compared or re-validated)."""
    out: dict[str, str] = {}
    for k, v in scope.get("headers") or []:
        out.setdefault(k.decode("latin-1").lower(), v.decode("latin-1"))
    return out


# ---------------------------------------------------------------- the listener
def _http_protocol():
    """uvicorn's HTTP protocol with its access log off for this listener only. (`Config(access_log=False)` would
    clear the process-wide `uvicorn.access` logger and silence the main app's access log too.)"""
    try:
        from uvicorn.protocols.http.httptools_impl import HttpToolsProtocol as Base
    except ImportError:                                     # pragma: no cover - uvicorn[standard] has httptools
        from uvicorn.protocols.http.h11_impl import H11Protocol as Base

    class QuietProtocol(Base):
        def __init__(self, *a, **kw):
            super().__init__(*a, **kw)
            self.access_log = False

    return QuietProtocol


class ProxyServer(uvicorn.Server):
    """A uvicorn server that lives inside the app's event loop: never installs signal handlers (the main server
    owns them), no lifespan, no access log, no proxy headers, no Server header; serves a pre-bound socket."""

    def __init__(self, app, *, timeout_keep_alive: int = 5, limit_concurrency: int = 32):
        super().__init__(uvicorn.Config(
            app, interface="asgi3", lifespan="off", ws="none", http=_http_protocol(), log_config=None,
            access_log=True, proxy_headers=False, server_header=False, limit_concurrency=limit_concurrency,
            timeout_keep_alive=timeout_keep_alive, timeout_graceful_shutdown=GRACEFUL_SEC))

    @contextlib.contextmanager
    def capture_signals(self):
        yield


def bind_socket(host: str, port: int) -> socket.socket:
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    sock = socket.socket(family, socket.SOCK_STREAM)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((host, port))
        sock.listen(128)
        sock.setblocking(False)
    except BaseException:
        sock.close()
        raise
    return sock


# ---------------------------------------------------------------- the manager
class ProxyInvalid(ValueError):
    """Bad PATCH input (422) with a stable `code` and the `field`; the message never repeats the value."""

    def __init__(self, code: str, field: str | None, message: str):
        super().__init__(message)
        self.code, self.field, self.message = code, field, message


PATCH_FIELDS = ("enabled", "allow_mcp", "allow_load", "handover", "model_mode", "model", "allow", "allow_any")
BOOL_FIELDS = ("enabled", "allow_mcp", "allow_load", "handover", "allow_any")


class LmProxyManager:
    """Owns the proxy's settings and its listener. Every change goes through `apply()` under one lock; a change
    that keeps the listener valid (allowlist entries, MCP, model, key) never restarts it — the ASGI app reads the
    settings per request."""

    def __init__(self, *, read_setting: Callable, write_setting: Callable, net: NetConfig, limits: ProxyLimits,
                 text_models, in_flight: Callable | None = None, platform: Callable[[], str | None] | None = None,
                 gateway_fn: Callable[[], str | None] = default_gateway, transport=None, gpu_share=None,
                 keys=None):
        self.read_setting, self.write_setting = read_setting, write_setting
        self.keys = keys             # ApiKeys: the proxy's keys live there (scope lm_proxy); None = settings only
        self.net, self.limits, self.text_models = net, limits, text_models
        self._platform, self.gateway_fn = platform, gateway_fn
        # DR-3: the worker the handover talks to is the one GPU sharing already knows (its memory domain), so
        # the proxy needs no plumbing of its own; without GPU sharing there is no worker and no handover.
        gpu = gpu_share if gpu_share is not None else getattr(text_models, "gpu_share", None)
        self.proxy = LmProxy(settings_fn=self.settings, limits=limits, base_url_fn=self.base_url,
                             in_flight=in_flight, extra_allowed_fn=self._extra_allowed, transport=transport,
                             handover=Handover.from_gpu_share(gpu, self.base_url) if gpu is not None else None,
                             keys=keys)
        self._sync_legacy_key()
        self._server: ProxyServer | None = None
        self._task: asyncio.Task | None = None
        self._sock: socket.socket | None = None
        self._lock = asyncio.Lock()
        self._stopped = False
        self.state_name, self.reason = "off", None

    # --- inputs ---
    def settings(self) -> ProxySettings:
        return ProxySettings.load(self.read_setting)

    def base_url(self) -> str:
        return self.text_models.lmstudio_base_url()

    def _extra_allowed(self) -> list[str]:
        """Docker's gateway, trusted only while the port is published on loopback (the host's own clients)."""
        if not self.net.loopback_bind:
            return []
        try:
            gw = self.gateway_fn()
        except Exception:                                   # noqa: BLE001
            gw = None
        return [gw] if gw else []

    @property
    def platform(self) -> str:
        try:
            p = self._platform() if callable(self._platform) else self._platform
        except Exception:                                   # noqa: BLE001
            p = None
        return p if p in ("darwin", "linux") else "unknown"

    def wording_port(self) -> int | None:
        u = urlparse(self.base_url() or "")
        try:
            return u.port or ({"https": 443, "http": 80}.get(u.scheme))
        except ValueError:
            return None

    def port_reason(self) -> str | None:
        port = self.limits.port
        # the listeners' fixed reserved ports (1234 is LM Studio's: port_is_lmstudio below) + the app's host port
        reserved = {*(p for p in RESERVED_PORTS if p != LMSTUDIO_PORT), int(self.net.app_host_port)}
        if port in reserved or self.net.port_from <= port <= self.net.port_to:
            return "port_reserved"
        if port in (LMSTUDIO_PORT, self.wording_port()):
            return "port_is_lmstudio"
        return None

    def has_key(self, cfg: ProxySettings | None = None) -> bool:
        """Is there at least one active key for the proxy? (It always needs one.)"""
        if self.keys is not None:
            return self.keys.has_active("lm_proxy")
        return bool((cfg or self.settings()).key_hash)

    def _sync_legacy_key(self) -> None:
        """The proxy's original single key (`lm_proxy_key_hash`) is a legacy row of the shared key store (scope
        lm_proxy), so a client holding it keeps working. Settings stay the source of that one row's hash: a rotate
        (`POST /api/lm-proxy/key`) writes both. Matching is by full hash (it is `lmp_…`, not `wak_…`)."""
        if self.keys is None:
            return
        cfg = self.settings()
        if cfg.key_hash:
            self.keys.upsert_legacy(PROXY_PREFIX, PROXY_NAME, ["lm_proxy"], cfg.key_hash,
                                    cfg.key_created_at or now_iso())

    def _refusal(self, cfg: ProxySettings) -> str | None:
        if not self.has_key(cfg):
            return "no_key"
        reason = self.port_reason()
        if reason:
            return reason
        if not self.net.loopback_bind and not cfg.allow and not cfg.allow_any:
            return "needs_allowlist"
        return None

    # --- lifecycle ---
    async def start(self) -> None:
        """Start the listener if it is on. Never raises: a listener that cannot start shows its state."""
        self._stopped = False
        self.proxy.reopen()
        try:
            await self.apply()
        except Exception as e:                              # noqa: BLE001 - the console must still start
            log.error("lmproxy: could not start (%s)", type(e).__name__)

    async def stop(self) -> None:
        async with self._lock:
            self._stopped = True
            await self._stop_server()
            self.state_name, self.reason = "off", None
        await self.proxy.aclose()

    async def apply(self) -> None:
        async with self._lock:
            if self._stopped:
                return
            cfg = self.settings()
            if not cfg.enabled:
                await self._stop_server()
                self.state_name, self.reason = "off", None
                return
            reason = self._refusal(cfg)
            if reason:
                await self._stop_server()
                self.state_name, self.reason = "error", reason
                return
            if self._server is not None and self._task is not None and not self._task.done():
                self.state_name, self.reason = "listening", None
                return
            await self._stop_server()
            await self._start_server()

    async def _start_server(self) -> None:
        port = self.limits.port
        try:
            sock = bind_socket(self.net.listen_host, port)
        except OSError as e:
            self.state_name = "error"
            self.reason = "port_in_use" if e.errno == errno.EADDRINUSE else "bind_failed"
            log.warning("lmproxy port=%s could not listen (%s)", port, self.reason)
            return
        server = ProxyServer(self.proxy)
        task = asyncio.create_task(server.serve(sockets=[sock]), name="lm-proxy")
        deadline = asyncio.get_running_loop().time() + 5
        while not server.started and not task.done() and asyncio.get_running_loop().time() < deadline:
            await asyncio.sleep(0.01)
        if not server.started:
            server.should_exit = server.force_exit = True
            with contextlib.suppress(BaseException):
                await asyncio.wait_for(task, 2)
            sock.close()
            self.state_name, self.reason = "error", "bind_failed"
            log.warning("lmproxy port=%s did not start", port)
            return
        self._server, self._task, self._sock = server, task, sock
        self.state_name, self.reason = "listening", None
        log.info("lmproxy: listening on port %s (bind %s)", port, self.net.bind)

    async def _stop_server(self) -> None:
        server, task, sock = self._server, self._task, self._sock
        self._server = self._task = self._sock = None
        if server is None:
            return
        server.should_exit = True
        try:
            await asyncio.wait_for(asyncio.shield(task), GRACEFUL_SEC + 5)
        except (TimeoutError, asyncio.TimeoutError):
            server.force_exit = True
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        except Exception as e:                              # noqa: BLE001
            log.warning("lmproxy: listener stopped with %s", type(e).__name__)
        finally:
            if sock is not None:
                sock.close()

    @property
    def port(self) -> int | None:
        return self.limits.port if self._server is not None else None

    # --- settings writes ---
    async def update(self, fields: dict) -> str | None:
        """Validate and save a PATCH (under the manager lock, so it never interleaves with apply() or a key
        rotation). Answers the new key when turning the proxy on created the first one (shown once), else None.
        Raises ProxyInvalid."""
        async with self._lock:
            return self._update(fields)

    def _update(self, fields: dict) -> str | None:
        unknown = [k for k in fields if k not in PATCH_FIELDS]
        if unknown:
            raise ProxyInvalid("unknown_field", unknown[0], "unknown field")
        cur = self.settings()
        new = {}
        for k in BOOL_FIELDS:
            if k in fields:
                if not isinstance(fields[k], bool):
                    raise ProxyInvalid("bad_value", k, f"{k} must be true or false")
                new[k] = fields[k]
        if "model_mode" in fields:
            if fields["model_mode"] not in MODEL_MODES:
                raise ProxyInvalid("bad_model_mode", "model_mode", "model_mode must be passthrough or fixed")
            new["model_mode"] = fields["model_mode"]
        if "model" in fields:
            m = fields["model"]
            if m is not None and not isinstance(m, str):
                raise ProxyInvalid("bad_model", "model", "model must be an LM Studio model id")
            m = (m or "").strip() or None
            if m is not None and not MODEL_RE.match(m):
                raise ProxyInvalid("bad_model", "model", "model must be 1-200 of letters, digits and . _ : @ / -")
            new["model"] = m
        if "allow" in fields:
            try:
                new["allow"] = check_allow(fields["allow"])
            except ListenerInvalid:
                raise ProxyInvalid("bad_allow", "allow", "allow must be a list of at most 32 IPs or networks "
                                                         "(CIDR)") from None
        mode = new.get("model_mode", cur.model_mode)
        model = new.get("model", cur.model)
        if mode == "fixed" and not model:
            raise ProxyInvalid("model_required", "model", "pick the model to always use")
        created = None
        if new.get("enabled") and not self.has_key(cur):
            created = self._write_key()
        for k, v in new.items():
            self.write_setting(SETTING_KEYS[k], v)
        return created

    def _write_key(self) -> str:
        key = new_key()
        self.write_setting(SETTING_KEYS["key_hash"], key_hash(key))
        self.write_setting(SETTING_KEYS["key_hint"], key[-4:])
        self.write_setting(SETTING_KEYS["key_created_at"], now_iso())
        self._sync_legacy_key()
        return key

    async def rotate_key(self) -> dict:
        """A new key (the old one stops working at once: the listener reads the hash per request). Shown once."""
        async with self._lock:
            key = self._write_key()
            cfg = self.settings()
        log.info("lmproxy: API key rotated")
        return {"key": key, "key_hint": cfg.key_hint, "created_at": cfg.key_created_at}

    # --- views ---
    def _upstream(self) -> dict:
        base = self.base_url() or ""
        root = server_root(base)
        try:
            token_set = self.text_models.lmstudio_token() is not None
            applies = token_set and self.text_models.token_for(root + "/v1/models" if root else base) is not None
        except Exception:                                   # noqa: BLE001
            token_set, applies = False, False
        return {"base_url": netloc(root) if root else None, "token_set": token_set, "token_applies": applies}

    def _wording_source(self) -> str | None:
        try:
            return self.text_models.config().get("source")
        except Exception:                                   # noqa: BLE001
            return None

    def warnings(self, cfg: ProxySettings, upstream: dict) -> list[str]:
        out = []
        if cfg.enabled and not self.net.published:
            out.append("not_published")
        if self.platform == "darwin":
            out.append("mac_peer_hidden")
        if not self.net.loopback_bind and cfg.enabled:
            if cfg.allow_any:
                out.append("lan_open")
            elif not cfg.allow:
                out.append("needs_allowlist")
        if upstream["token_set"] and not upstream["token_applies"]:
            out.append("token_not_for_this_host")
        if self._wording_source() not in (None, "lmstudio"):
            out.append("upstream_not_lmstudio")
        if has_credentials(self.base_url() or ""):
            out.append("upstream_has_credentials")
        return out

    def state(self) -> dict:
        cfg = self.settings()
        upstream = self._upstream()
        bind = self.net.bind
        return {
            "enabled": cfg.enabled, "state": self.state_name, "reason": self.reason, "port": self.limits.port,
            "bind": bind, "published": self.net.published, "url_hint": f"http://{bind}:{self.limits.port}/v1",
            "upstream": upstream, "allow_mcp": cfg.allow_mcp, "allow_load": cfg.allow_load,
            "handover": cfg.handover,
            "model_mode": cfg.model_mode, "model": cfg.model, "allow": cfg.allow, "allow_any": cfg.allow_any,
            "key": {"set": self.has_key(cfg), "hint": cfg.key_hint, "created_at": cfg.key_created_at},
            "routes": {"always": [*(r.label for r in ROUTES if r.kind != "load"),
                                  "GET /api/v0/… and /api/v1/… (any read)"],
                       "switch_load": [r.label for r in ROUTES if r.kind == "load"], "blocked": list(BLOCKED),
                       "table": route_table()},
            "limits": self.limits.public(), "counters": dict(self.proxy.counters),
            "warnings": self.warnings(cfg, upstream), "recent": self.proxy.recent(),
        }

    async def self_test(self) -> dict:
        """Is the listener up (TCP connect over loopback), and does LM Studio answer its model list through the
        proxy's own upstream code (token, headers, timeouts)?"""
        t0 = time.monotonic()
        listening = False
        if self._server is not None:
            host = self.net.listen_host
            host = "127.0.0.1" if host in ("", "0.0.0.0") else ("::1" if host == "::" else host)
            try:
                async with asyncio.timeout(TEST_CONNECT_SEC):
                    _r, w = await asyncio.open_connection(host, self.limits.port)
                w.close()
                with contextlib.suppress(Exception):
                    await w.wait_closed()
                listening = True
            except (OSError, TimeoutError):
                listening = False
        probe = await self.proxy.probe_models()
        return {"listening": listening, **probe, "latency_ms": int((time.monotonic() - t0) * 1000)}


__all__ = ["ROUTES", "BLOCKED", "Route", "Blocked", "classify", "path_ok", "filter_request_headers",
           "filter_response_headers", "upstream_headers", "strip_mcp", "rewrite_model", "server_root",
           "has_credentials", "route_table", "NATIVE_READ", "parse_body", "serialise_body", "ProxySettings", "ProxyLimits",
           "LmProxy", "ProxyServer",
           "LmProxyManager", "ProxyInvalid", "error_body", "key_hash", "Handover", "resident_speech"]
