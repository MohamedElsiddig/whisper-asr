"""#54: LM Studio's own REST API (`/api/v1`) — who has a model in memory, and who may unload it.

The Wording card's LM Studio source talks to `…/v1`, the OpenAI-compatible API. Loading and unloading a model is
**not** part of that API, so this module speaks LM Studio's own one instead (LM Studio 0.4.0+):

    GET  {root}/api/v1/models          -> {models: [{key, format, size_bytes, max_context_length, capabilities,
                                                     loaded_instances: [{id, config, …}]}]}
    POST {root}/api/v1/models/load     {model, context_length?} -> {instance_id, status: "loaded", …}
    POST {root}/api/v1/models/unload   {instance_id}            -> {instance_id}

`loaded_instances` is the whole ownership question: empty (or absent) means nothing is loaded, so the instance a
load we send creates is **ours**; non-empty means the owner already had it, and we never unload that one.

`root` comes from the saved Base URL, which ends in `/v1` (see `text_models._normalise_base_url`): that suffix is
dropped and `/api/v1` appended, so a custom path prefix (`http://proxy/lmstudio/v1`) keeps its prefix. A URL that
already ends in `/api/v1` is used as it is (never `/api/api/v1`).

A server older than 0.4.0 answers 404/405 on `/api/v1/*` (v0 only ever had `/api/v0/models`): `LmStudioUnsupported`
and every caller then behaves exactly as it did before — nothing is loaded, nothing is unloaded, and the card says
so. A request body or a prompt is never logged: the sentences here name the host, the model and the status only.

#56n4: an LM Studio with "Require authentication" on wants `Authorization: Bearer <token>` on every call. The owner
saves **one** token in System → Text & documents (write-only; `text_models.TOKEN_SETTING`), bound to the LM Studio host it was
saved for (review W3: a Base URL moved to another machine never receives it). `TextModelService` registers a token
source here (`set_token_source(fn(url))`), so every client — the Wording card's, GPU sharing's and later the
proxy's — sends it to that host without each caller passing it along. No token saved = no header (exactly the old behaviour). The token is
never logged, never part of a sentence, never echoed by any API; a 401/403 is `LmStudioAuthError` with a fixed
sentence that says where to check it.
"""
import logging
from typing import Callable
from urllib.parse import urlparse, urlunparse

import httpx

log = logging.getLogger(__name__)

CONNECT_TIMEOUT = 5.0
LIST_TIMEOUT = 10.0
LOAD_TIMEOUT = 180.0          # a large GGUF on a busy machine (never a clean-up's own 300 s)
UNLOAD_TIMEOUT = 10.0
DETAIL_CHARS = 200
_NOT_HERE = (404, 405)        # the route itself is missing: a server from before 0.4.0


class LmStudioError(Exception):
    """One `/api/v1` call that failed, with a sentence the console can print as it is (never a request body)."""

    def __init__(self, message: str, *, status: int | None = None):
        super().__init__(message)
        self.status = status


class LmStudioUnsupported(LmStudioError):
    """This server has no `/api/v1` REST API (LM Studio older than 0.4.0): nothing can be loaded or unloaded."""


class LmStudioAuthError(LmStudioError):
    """401/403: LM Studio wants a token, or refused the saved one (#56n4)."""


TOKEN_REFUSED = "LM Studio refused the token — check it in LM Studio → Developer → Server Settings."
TOKEN_NEEDED = ("LM Studio requires authentication — add its token in System → Text model (LM Studio token). "
                "It is in LM Studio → Developer → Server Settings.")
_AUTH_STATUSES = (401, 403)
_TOKEN_SOURCE: Callable[[str], str | None] | None = None


def set_token_source(fn: Callable[[str], str | None] | None) -> None:
    """Register where the saved LM Studio token is read from (`TextModelService` does, at start). `fn(url)` answers
    the token only when `url` is on the host it was saved for."""
    global _TOKEN_SOURCE
    _TOKEN_SOURCE = fn


def current_token(url: str) -> str | None:
    """The saved token for this URL's host, or None. A failing read is None (the call then goes out without a
    header) and is logged without any value."""
    if _TOKEN_SOURCE is None:
        return None
    try:
        token = _TOKEN_SOURCE(url)
    except Exception:
        log.warning("lmstudio: could not read the saved token setting; calling without one")
        return None
    return token.strip() if isinstance(token, str) and token.strip() else None


def auth_error(status: int, token: str | None) -> "LmStudioAuthError":
    """The 401/403 error: a saved token was refused, or none is saved and LM Studio wants one."""
    return LmStudioAuthError(TOKEN_REFUSED if token else TOKEN_NEEDED, status=status)


def netloc(url: str) -> str:
    """`host:port` of a URL, **without** any credential: `http://user:pass@host:1234/v1` -> `host:1234`.

    Every sentence and log line below names a Base URL, so a password typed into it must never be echoed."""
    host = urlparse(url).netloc or url
    return host.rsplit("@", 1)[-1]


def api_root(base_url: str) -> str:
    """`http://host:1234/v1` -> `http://host:1234/api/v1`.

    The saved Base URL is the OpenAI-compatible root, so its trailing `/v1` is what we replace; any path before
    it (`http://proxy/lmstudio/v1`) is kept. A URL that already *is* the REST root (`http://host:1234/api/v1`,
    what `PUT /api/textmodel` accepts) is returned unchanged rather than doubled into `/api/api/v1`."""
    url = (base_url or "").strip().rstrip("/")
    if not url:
        return ""
    u = urlparse(url)
    if not u.netloc:
        return ""
    path = u.path.rstrip("/")
    if path.endswith("/api/v1"):
        return urlunparse((u.scheme, u.netloc, path, "", "", ""))
    if path.endswith("/v1"):
        path = path[:-len("/v1")].rstrip("/")
    return urlunparse((u.scheme, u.netloc, path + "/api/v1", "", "", ""))


def loaded_instances(row) -> list[dict]:
    """One model row's `loaded_instances` as `[{id, config}]` — LM Studio's shape, so it is never trusted."""
    raw = (row or {}).get("loaded_instances")
    out = []
    for inst in raw if isinstance(raw, list) else []:
        if not isinstance(inst, dict):
            continue
        iid = inst.get("id")
        if isinstance(iid, str) and iid.strip():
            cfg = inst.get("config")
            out.append({"id": iid.strip(), "config": cfg if isinstance(cfg, dict) else {}})
    return out


def is_loaded(row) -> bool:
    """True when that model has at least one instance in memory (empty/absent `loaded_instances` = not loaded)."""
    return bool(loaded_instances(row))


def _detail(body, status: int) -> str:
    """LM Studio's own error text, bounded — never the request we sent, never a prompt."""
    if isinstance(body, dict):
        for key in ("error", "detail", "message"):
            v = body.get(key)
            if isinstance(v, str) and v.strip():
                return v.strip()[:DETAIL_CHARS]
    return f"HTTP {status}"


class LmStudioClient:
    """The three `/api/v1` calls the app makes, over the injected `http_transport` (tests inject a mock)."""

    _FROM_SETTING = object()

    def __init__(self, base_url: str, *, transport: httpx.AsyncBaseTransport | None = None,
                 token: str | None | object = _FROM_SETTING):
        """`token` = the LM Studio token; by default the saved one for this host (`current_token`, read per call so
        a token saved while the app runs is used at once). `None` = never send one."""
        self.base_url = base_url or ""
        self.root = api_root(self.base_url)
        self.transport = transport
        self._token = token

    def token(self) -> str | None:
        t = current_token(self.root) if self._token is LmStudioClient._FROM_SETTING else self._token
        return t.strip() if isinstance(t, str) and t.strip() else None

    async def _call(self, method: str, path: str, *, json=None, timeout: float) -> tuple[int, dict]:
        """(status, body). Only a transport failure or a timeout raises here: an HTTP status is the caller's."""
        if not self.root:
            raise LmStudioError(f"the Base URL ({self.base_url or 'empty'}) is not an http(s) address")
        try:
            async with httpx.AsyncClient(
                    transport=self.transport,
                    timeout=httpx.Timeout(timeout, connect=CONNECT_TIMEOUT)) as c:
                token = self.token()
                headers = {"Authorization": f"Bearer {token}"} if token else None
                r = await c.request(method, self.root + path, json=json, headers=headers)
        except httpx.TimeoutException as e:
            raise LmStudioError(f"LM Studio at {netloc(self.root)} did not answer within {int(timeout)} s.") from e
        except httpx.HTTPError as e:
            raise LmStudioError(f"No answer from {netloc(self.root)} — is LM Studio running? "
                                f"({type(e).__name__})") from e
        try:
            body = r.json()
        except ValueError:
            body = {}
        if r.status_code in _AUTH_STATUSES:
            raise auth_error(r.status_code, self.token())
        return r.status_code, body if isinstance(body, dict) else {}

    def _unsupported(self) -> LmStudioUnsupported:
        return LmStudioUnsupported(
            f"LM Studio at {netloc(self.root)} has no model API ({self.root}/models) — 0.4.0 or newer is "
            f"needed to load and unload a model.")

    async def list_models(self) -> list[dict]:
        """Every model the server knows, each with its own `loaded_instances` (empty = not loaded).

        A 404/405 is `LmStudioUnsupported` — the honest "this LM Studio is too old" answer. Anything else that
        is not 2xx is a `LmStudioError` naming the status."""
        status, body = await self._call("GET", "/models", timeout=LIST_TIMEOUT)
        if status in _NOT_HERE:
            raise self._unsupported()
        if status >= 400:
            raise LmStudioError(f"LM Studio at {netloc(self.root)} answered {status} for {self.root}/models: "
                                f"{_detail(body, status)}", status=status)
        rows = body.get("models")
        return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []

    async def load_model(self, model: str, context_length: int | None = None) -> str:
        """Load one model and answer the `instance_id` — the handle we unload at the end of the run.

        A model the server does not have refuses here (its own status and sentence); an answer without an
        `instance_id` is an error too, because then the instance could never be unloaded by us."""
        payload: dict = {"model": model}
        if isinstance(context_length, int) and not isinstance(context_length, bool) and context_length > 0:
            payload["context_length"] = context_length
        status, body = await self._call("POST", "/models/load", json=payload, timeout=LOAD_TIMEOUT)
        if status >= 400:
            raise LmStudioError(f"LM Studio at {netloc(self.root)} could not load {model}: "
                                f"{_detail(body, status)}", status=status)
        instance_id = body.get("instance_id")
        if not isinstance(instance_id, str) or not instance_id.strip():
            raise LmStudioError(f"LM Studio at {netloc(self.root)} loaded {model} but did not name the instance, "
                                f"so it may stay loaded until LM Studio frees it.")
        return instance_id.strip()

    async def unload_model(self, instance_id: str) -> dict:
        """Unload exactly one instance (by id, never by model name: another instance of the same model may be
        the owner's). LM Studio answers the same 200 when it is already gone."""
        status, body = await self._call("POST", "/models/unload", json={"instance_id": instance_id},
                                        timeout=UNLOAD_TIMEOUT)
        if status >= 400:
            raise LmStudioError(f"LM Studio at {netloc(self.root)} could not unload the model: "
                                f"{_detail(body, status)}", status=status)
        return body

    async def residency(self, model: str | None) -> dict:
        """`{supported, loaded, model}` for the card's probe (see `residency_with_rows`)."""
        return (await self.residency_with_rows(model))[0]

    async def residency_with_rows(self, model: str | None) -> tuple[dict, list[dict]]:
        """`{supported, loaded, model}` for the card's probe — the two things it cannot infer itself.

        `supported: false` when `/api/v1` is missing (LM Studio < 0.4.0, 54b), `null` when the server could not
        be asked at all (unreachable / not answering), and `loaded` is that model's own state (null when the
        server does not list it, or when nothing is saved). Never raises: a probe has a `detail` for a dead
        server already.

        #61c: also answers the rows it read (empty when it could not read them), so the probe can show each model's
        size and loaded state without a second request."""
        model = (model or "").strip() or None
        try:
            rows = await self.list_models()
        except LmStudioAuthError as e:
            # #56n4: the card turns the token field red; never the token itself, only whether one was refused
            return {"supported": None, "loaded": None, "model": model,
                    "auth": "refused" if self.token() else "required", "detail": str(e)}, []
        except LmStudioUnsupported:
            return {"supported": False, "loaded": None, "model": model}, []
        except LmStudioError as e:
            log.info("lmstudio: %s (%s) — the card says nothing about the model's state", e, type(e).__name__)
            return {"supported": None, "loaded": None, "model": model}, []
        row = next((r for r in rows if r.get("key") == model), None) if model else None
        return {"supported": True, "loaded": is_loaded(row) if row is not None else None, "model": model}, rows
