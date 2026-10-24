"""P3.8 S5: the selectable text model — the model that cleans up (and translates) a transcript.

Four sources, one at a time (design change 37, owner decision D1 = A):

  lmstudio  LM Studio's OpenAI-compatible server, http://host.docker.internal:1234/v1 (key "lm-studio")
  ollama    Ollama's OpenAI-compatible server, http://host.docker.internal:11434/v1 (no key)
  builtin   the native **Mac** worker's POST /text/generate (mlx-lm), loaded on demand and unloaded when idle.
            Never on the CUDA worker: Whisper already uses its VRAM (D1).
  cloud     a saved provider row (System → Providers), opt-in twice (D3): the switch here, then a confirm on
            every clean-up.

A local base URL is normalised to end in `/v1` (see `_normalise_base_url`): `http://host:1234` and
`http://host:1234/v1/` both mean `http://host:1234/v1`, so the console can paste the address LM Studio shows
without the `/v1` suffix and still list its models.

Detection (an HTTP GET to LM Studio/Ollama, or the default worker's last /health) runs **only** when the
console asks for a model list or a test — never on page load — and is cached for DETECT_TTL_SEC.
`state()`, `sources()` and `config()` make no request, so opening the Wording tab cannot call a model.

`generate()` is the one call the clean-up uses; `test()` is the only call that costs anything and it is always
user-initiated. Tests replace `http_transport` / `builtin_fn` and the provider clients, so no test reaches the
network or a paid API.
"""
import logging
import time
from urllib.parse import urlparse, urlunparse

import httpx

from .ids import now_iso
from .providers import ProviderError, ProviderNeedsKey, ProviderStore
from .worker_client import WorkerBusy, WorkerError

log = logging.getLogger(__name__)

SOURCES = ("lmstudio", "ollama", "builtin", "cloud")
LABELS = {"lmstudio": "LM Studio", "ollama": "Ollama", "builtin": "Built-in", "cloud": "Cloud"}
LOCAL = ("lmstudio", "ollama")
DEFAULT_BASE_URL = {"lmstudio": "http://host.docker.internal:1234/v1",
                    "ollama": "http://host.docker.internal:11434/v1"}
# LM Studio accepts any key (and shows the request as a local one); Ollama's OpenAI endpoint needs no key.
LOCAL_KEY = {"lmstudio": "lm-studio"}
DETECT_TTL_SEC = 60.0          # detection is cached this long; `Refresh` passes refresh=True
DETECT_TIMEOUT_SEC = 4.0
TEST_TIMEOUT_SEC = 30.0
MAX_BASE_URL_CHARS = 500
MAX_MODEL_CHARS = 200
BUILTIN_UNAVAILABLE = ("Built-in runs on the Mac. This machine transcribes on the GPU worker, and Whisper "
                       "already uses its VRAM — a text model there would push Whisper out.")
BUILTIN_OFFLINE = "The Mac's worker is not answering, so Built-in has nothing to run on."
NO_MODEL = "No model selected."
NO_PROVIDER = "No cloud provider with an API key is saved (System → Providers)."
CLOUD_TEST_CONFIRM = "Confirm sending a test request to the cloud provider first."


class TextModelError(Exception):
    """A user-facing failure with an HTTP status: 409 not configured/not allowed, 502 the model failed."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def _netloc(url: str) -> str:
    return urlparse(url).netloc or url


def _origin(url: str) -> str:
    """`http://host:port` of a URL (its root), without any path."""
    u = urlparse(url)
    return f"{u.scheme}://{u.netloc}" if u.scheme and u.netloc else url


def _normalise_base_url(url: str) -> str:
    """A local source's base URL always ends in `/v1`, the OpenAI-compatible root of LM Studio and Ollama:
    `http://host:1234`, `http://host:1234/` and `http://host:1234/v1/` all become `http://host:1234/v1`.
    A custom prefix that already ends in `/v1` (`http://host:1234/api/v1`) is kept as it is — never doubled."""
    url = (url or "").strip().rstrip("/")
    if not url:
        return ""
    u = urlparse(url)
    if not u.netloc:
        return url
    path = u.path.rstrip("/")
    if not path.endswith("/v1"):
        path += "/v1"
    return urlunparse((u.scheme, u.netloc, path, u.params, u.query, u.fragment))


def _check_base_url(url) -> str:
    if not isinstance(url, str):
        raise TextModelError(422, "base_url must be a string")
    url = url.strip()
    if not url:
        return ""
    if len(url) > MAX_BASE_URL_CHARS:
        raise TextModelError(422, f"base_url must be at most {MAX_BASE_URL_CHARS} characters")
    u = urlparse(url)
    if u.scheme not in ("http", "https") or not u.netloc:
        raise TextModelError(422, "base_url must be an http(s) URL")
    return _normalise_base_url(url)


def _check_model(model) -> str:
    if model is None:
        return ""
    if not isinstance(model, str):
        raise TextModelError(422, "model must be a string")
    model = model.strip()
    if len(model) > MAX_MODEL_CHARS:
        raise TextModelError(422, f"model must be at most {MAX_MODEL_CHARS} characters")
    return model


def _models_from_payload(data) -> list[dict]:
    """OpenAI-format `{data: [{id, ...}]}` (LM Studio, Ollama) -> [{id, name, context_tokens, loaded}]."""
    items = data.get("data", data.get("models", [])) if isinstance(data, dict) else data
    out = []
    for m in items or []:
        mid = m["id"] if isinstance(m, dict) else str(m)
        if not isinstance(mid, str) or not mid.strip():
            continue
        info = m if isinstance(m, dict) else {}
        ctx = info.get("context_length") or info.get("context_window") or info.get("max_input_tokens")
        out.append({"id": mid, "name": info.get("display_name") or info.get("name") or mid,
                    "context_tokens": ctx if isinstance(ctx, int) and not isinstance(ctx, bool) else None,
                    "loaded": bool(info.get("loaded")) if "loaded" in info else None})
    out.sort(key=lambda m: m["id"].lower())
    return out


class TextModelService:
    def __init__(self, settings_fn, providers: ProviderStore, clients, *, write_setting, read_setting=None,
                 builtin_fn=None, builtin_state=None, builtin_info=None, http_transport=None,
                 clock=time.monotonic):
        """`settings_fn` -> the runtime settings dict; `write_setting(key, value)` / `read_setting(key, default)`
        persist/read one setting (the per-source base URLs live under `text_model_base_urls`);
        `clients` = ProviderClients (cloud only). `builtin_fn(system, user, max_tokens, timeout)` -> text from
        the native Mac worker; `builtin_state()` -> (available, reason); `builtin_info()` -> the worker's
        /health `text_models` (or None). `http_transport` is the httpx transport for the local sources (tests
        inject a mock)."""
        self.settings_fn = settings_fn
        self.write_setting = write_setting
        self.read_setting = read_setting
        self.providers = providers
        self.clients = clients
        self.builtin_fn = builtin_fn
        self.builtin_state_fn = builtin_state or (lambda: (False, BUILTIN_UNAVAILABLE))
        self.builtin_info_fn = builtin_info or (lambda: None)
        self.http_transport = http_transport
        self.clock = clock
        self._cache: dict[tuple, tuple[float, dict]] = {}

    # ---------------------------------------------------------------- configuration
    def _urls(self) -> dict:
        """The last custom base URL kept per local source (so switching LM Studio ↔ Ollama never loses one).
        Values are normalised, so a URL saved before this rule (without `/v1`) still fits."""
        raw = self.read_setting("text_model_base_urls", {}) if self.read_setting is not None else {}
        if not isinstance(raw, dict):
            return {}
        return {k: _normalise_base_url(v) for k, v in raw.items()
                if k in LOCAL and isinstance(v, str) and v.strip()}

    def config(self) -> dict:
        """The stored choice (no request). `base_url` is only reported for the two local sources."""
        s = self.settings_fn() or {}
        source = s.get("text_model_source")
        source = source if source in SOURCES else "lmstudio"
        urls = self._urls()
        stored = _normalise_base_url(s.get("text_model_base_url") or "")  # written by earlier builds
        base_url = (urls.get(source) or stored or DEFAULT_BASE_URL.get(source, "")) if source in LOCAL else ""
        return {
            "source": source,
            "base_url": base_url if source in LOCAL else None,
            "model": (s.get("text_model_name") or "").strip(),
            "provider_id": s.get("text_model_provider_id") or None,
            "cloud_allowed": bool(s.get("text_model_cloud_allowed", False)),
            "cleanup_auto": bool(s.get("cleanup_auto", False)),
        }

    def builtin_state(self) -> tuple[bool, str | None]:
        try:
            available, reason = self.builtin_state_fn()
        except Exception:                      # a broken health snapshot must not break the settings card
            log.warning("built-in text model availability check failed", exc_info=True)
            return False, BUILTIN_UNAVAILABLE
        return bool(available), (None if available else (reason or BUILTIN_UNAVAILABLE))

    def builtin_available(self) -> bool:
        return self.builtin_state()[0]

    def sources(self) -> list[dict]:
        """The four source buttons with their at-a-glance state. No request: Built-in comes from the default
        worker's last /health (a positive MLX signal), never from a probe."""
        builtin, builtin_reason = self.builtin_state()
        cloud = self.cloud_provider() is not None
        return [
            {"id": "lmstudio", "label": LABELS["lmstudio"], "available": True, "reason": None},
            {"id": "ollama", "label": LABELS["ollama"], "available": True, "reason": None},
            {"id": "builtin", "label": LABELS["builtin"], "available": builtin, "reason": builtin_reason},
            {"id": "cloud", "label": LABELS["cloud"], "available": cloud,
             "reason": None if cloud else NO_PROVIDER},
        ]

    def cloud_provider(self):
        """The saved provider row a cloud clean-up would use: the chosen id, else the first usable one."""
        cfg = self.config()
        rows = self.providers.rows()
        if cfg["provider_id"]:
            return next((r for r in rows if r["id"] == cfg["provider_id"]), None)
        usable = [r for r in rows if r["enabled"] and r["api_key"] and r["model"]]
        return next((r for r in usable if r["is_default"]), usable[0] if usable else None)

    def ready(self) -> tuple[bool, str | None]:
        """(is a clean-up possible right now, why not) — no request."""
        cfg = self.config()
        if cfg["source"] == "builtin":
            return self.builtin_state()
        if cfg["source"] == "cloud":
            if not cfg["cloud_allowed"]:
                return False, "Cloud clean-up is off (turn it on in System → Wording)."
            row = self.cloud_provider()
            return (True, None) if row is not None else (False, NO_PROVIDER)
        if not cfg["model"]:
            return False, NO_MODEL
        return True, None

    def state(self) -> dict:
        """GET /api/textmodel: the saved choice, whether it can work, and the four sources."""
        ready, reason = self.ready()
        return {**self.config(), "ready": ready, "reason": reason, "sources": self.sources()}

    def features(self) -> dict:
        """The /api/health `features` block: what this machine can do, without any request."""
        cfg = self.config()
        return {"builtin_text_model": self.builtin_available(),
                "cloud_text_model": self.cloud_provider() is not None,
                "text_model_source": cfg["source"]}

    def update(self, fields: dict) -> dict:
        """PUT /api/textmodel (partial): validate, store, return `state()`. Saves on change, no Save button.
        Each local source keeps its own last base URL (`text_model_base_urls`), so switching LM Studio ↔ Ollama
        and back does not lose a custom URL; an explicit `""` restores that source's default."""
        current = self.config()
        new = dict(current)
        urls = self._urls()
        if "source" in fields and fields["source"] is not None:
            if fields["source"] not in SOURCES:
                raise TextModelError(422, f"source must be one of {', '.join(SOURCES)}")
            if fields["source"] != current["source"] and "base_url" not in fields:
                # the new source's own last URL (or default), never the previous source's URL
                new["base_url"] = urls.get(fields["source"]) or DEFAULT_BASE_URL.get(fields["source"], "")
            new["source"] = fields["source"]
        if "base_url" in fields and fields["base_url"] is not None:
            new["base_url"] = _check_base_url(fields["base_url"])
        if "model" in fields and fields["model"] is not None:
            new["model"] = _check_model(fields["model"])
        if "provider_id" in fields and fields["provider_id"] is not None:
            pid = fields["provider_id"]
            if not isinstance(pid, str):
                raise TextModelError(422, "provider_id must be a string or null")
            pid = pid.strip() or None
            if pid is not None and self.providers.row(pid) is None:
                raise TextModelError(422, "unknown provider_id")
            new["provider_id"] = pid
        for key in ("cloud_allowed", "cleanup_auto"):
            if key in fields and fields[key] is not None:
                if not isinstance(fields[key], bool):
                    raise TextModelError(422, f"{key} must be true or false")
                new[key] = fields[key]
        if new["source"] in LOCAL:
            if new["base_url"]:
                urls[new["source"]] = new["base_url"]
            else:
                urls.pop(new["source"], None)
            new["base_url"] = new["base_url"] or DEFAULT_BASE_URL[new["source"]]
            self.write_setting("text_model_base_urls", urls)
        stored = {
            "text_model_source": new["source"],
            # the effective URL of the current local source; while builtin/cloud are selected the last one stays
            "text_model_base_url": new["base_url"] if new["source"] in LOCAL
            else ((self.settings_fn() or {}).get("text_model_base_url") or ""),
            "text_model_name": new["model"],
            "text_model_provider_id": new["provider_id"],
            "text_model_cloud_allowed": bool(new["cloud_allowed"]),
            "cleanup_auto": bool(new["cleanup_auto"]),
        }
        for k, v in stored.items():
            self.write_setting(k, v)
        return self.state()

    # ---------------------------------------------------------------- detection (on demand)
    async def probe(self, source: str, refresh: bool = False) -> dict:
        """Detect one source and list its models. `source` must be one of SOURCES (422)."""
        if source not in SOURCES:
            raise TextModelError(422, f"source must be one of {', '.join(SOURCES)}")
        if source == "builtin":
            return self._probe_builtin()
        if source == "cloud":
            return await self._probe_cloud()
        return await self._probe_local(source, refresh=refresh)

    async def models(self, source: str, refresh: bool = False) -> list[dict]:
        """The model rows of one source (convenience wrapper around probe())."""
        return (await self.probe(source, refresh=refresh))["models"]

    def _probe_builtin(self) -> dict:
        info = self.builtin_info_fn() or {}
        available, reason = self.builtin_state()
        installed = bool(info.get("installed"))
        model = info.get("model")
        models = [{"id": model, "name": model, "context_tokens": None, "loaded": bool(info.get("loaded"))}] \
            if installed and model else []
        return {"source": "builtin", "available": available, "running": available and installed, "cached": False,
                "models": models, "info": info if available else {},
                "detail": None if available else reason,
                "fetched_at": now_iso(), "source_kind": "worker"}

    async def _probe_cloud(self) -> dict:
        row = self.cloud_provider()
        if row is None:
            return {"source": "cloud", "available": False, "running": False, "models": [], "cached": False,
                    "detail": NO_PROVIDER, "fetched_at": now_iso(), "source_kind": "provider"}
        try:
            listed = await self.clients.list_models(dict(row))
        except ProviderNeedsKey as e:
            raise TextModelError(409, str(e)) from e
        except ProviderError as e:
            raise TextModelError(502, str(e)) from e
        models = [{"id": m["id"], "name": m.get("display_name") or m["id"],
                   "context_tokens": m.get("context_tokens"), "loaded": None} for m in listed.get("models", [])]
        return {"source": "cloud", "available": True, "running": True, "models": models, "cached": False,
                "detail": None, "fetched_at": listed.get("fetched_at") or now_iso(),
                "source_kind": "provider", "provider_id": row["id"], "provider_label": row["label"]}

    async def _probe_local(self, source: str, refresh: bool = False) -> dict:
        cfg = self.config()
        # the source's own saved URL first (it may not be the selected one), then the effective (legacy) value
        base_url = _normalise_base_url(self._urls().get(source) or
                                       (cfg["base_url"] if cfg["source"] == source else None) or
                                       DEFAULT_BASE_URL[source])
        key = (source, base_url)
        hit = self._cache.get(key)
        if hit and not refresh and self.clock() - hit[0] < DETECT_TTL_SEC:
            return {**hit[1], "cached": True}
        headers = {"Authorization": f"Bearer {LOCAL_KEY[source]}"} if source in LOCAL_KEY else {}
        try:
            async with httpx.AsyncClient(transport=self.http_transport,
                                         timeout=httpx.Timeout(DETECT_TIMEOUT_SEC)) as c:
                r = await c.get(base_url + "/models", headers=headers)
        except httpx.HTTPError as e:
            out = {"source": source, "available": True, "running": False, "models": [], "cached": False,
                   "detail": f"No answer from {_netloc(base_url)} — is the local server on?",
                   "error": type(e).__name__, "base_url": base_url, "fetched_at": now_iso(),
                   "source_kind": "local"}
            self._cache[key] = (self.clock(), out)
            return out
        if r.status_code >= 400:
            # A server that answers at its root but not at /v1/models is up, just not where we call it (a wrong
            # path, or something that is not an OpenAI-compatible API): say so instead of a bare "empty".
            if await self._answers_at_root(base_url, headers):
                out = {"source": source, "available": True, "running": True, "models": [], "cached": False,
                       "detail": f"{_netloc(base_url)} is running, but {base_url}/models answered "
                                 f"{r.status_code} — check the Base URL (LM Studio and Ollama serve their "
                                 f"OpenAI API under /v1).",
                       "base_url": base_url, "fetched_at": now_iso(), "source_kind": "local"}
            else:
                out = {"source": source, "available": True, "running": False, "models": [], "cached": False,
                       "detail": f"{_netloc(base_url)} answered {r.status_code}", "base_url": base_url,
                       "fetched_at": now_iso(), "source_kind": "local"}
            self._cache[key] = (self.clock(), out)
            return out
        try:
            models = _models_from_payload(r.json())
        except ValueError:
            models = []
        out = {"source": source, "available": True, "running": True, "models": models, "cached": False, "detail": None,
               "base_url": base_url, "fetched_at": now_iso(), "source_kind": "local"}
        self._cache[key] = (self.clock(), out)
        return out

    async def _answers_at_root(self, base_url: str, headers: dict) -> bool:
        """True when the server answers at its root (`http://host:port/`): LM Studio's page, Ollama's
        "Ollama is running". Never a second request when the URL we called already is the root."""
        root = _origin(base_url)
        if root.rstrip("/") == base_url.rstrip("/"):
            return False
        try:
            async with httpx.AsyncClient(transport=self.http_transport,
                                         timeout=httpx.Timeout(DETECT_TIMEOUT_SEC)) as c:
                return (await c.get(root + "/", headers=headers)).status_code < 400
        except httpx.HTTPError:
            return False

    # ---------------------------------------------------------------- generation
    async def test(self, confirm_cloud: bool = False) -> dict:
        """POST /api/textmodel/test: one tiny call to the configured source. The only call that costs anything,
        and it only happens when the owner presses Test. The cloud needs the same per-action confirm as a
        clean-up (D3) — nothing is sent to a provider without it."""
        cfg = self.config()
        if cfg["source"] == "cloud" and not confirm_cloud:
            raise TextModelError(409, CLOUD_TEST_CONFIRM)
        ready, reason = self.ready()
        if not ready:
            return {"ok": False, "source": cfg["source"], "model": cfg["model"], "sec": 0.0, "error": reason}
        t0 = self.clock()
        try:
            text = await self.generate("You are a connection test. Reply with the single word OK.",
                                       "ping", max_tokens=8, timeout=TEST_TIMEOUT_SEC)
        except TextModelError as e:
            return {"ok": False, "source": cfg["source"], "model": cfg["model"],
                    "sec": round(self.clock() - t0, 2), "error": str(e)}
        return {"ok": bool(text.strip()), "source": cfg["source"], "model": cfg["model"],
                "sec": round(self.clock() - t0, 2),
                "error": None if text.strip() else "the model returned no text"}

    async def generate(self, system: str, user: str, max_tokens: int = 1024, timeout: float = 120.0) -> str:
        """One completion from the configured source. `max_tokens` applies to the local/built-in sources; the
        cloud path reuses the provider's own generation settings (streaming, its own cap)."""
        if not isinstance(system, str) or not isinstance(user, str):
            raise TextModelError(422, "system and user must be strings")
        cfg = self.config()
        if cfg["source"] == "builtin":
            return await self._generate_builtin(system, user, max_tokens, timeout)
        if cfg["source"] == "cloud":
            return await self._generate_cloud(system, user, cfg)
        return await self._generate_local(system, user, cfg, max_tokens, timeout)

    async def _generate_builtin(self, system, user, max_tokens, timeout) -> str:
        if not self.builtin_available():
            raise TextModelError(409, self.builtin_state()[1] or BUILTIN_UNAVAILABLE)
        if self.builtin_fn is None:
            raise TextModelError(409, "the built-in text model is not reachable")
        try:
            text = await self.builtin_fn(system, user, max_tokens, timeout)
        except WorkerBusy as e:                  # the Mac is transcribing: two models would not fit
            raise TextModelError(409, "The Mac is transcribing right now — try the clean-up again in a minute."
                                 ) from e
        except WorkerError as e:
            raise TextModelError(502, str(e)) from e
        except AttributeError as e:              # the default worker is not a native MLX worker
            raise TextModelError(409, BUILTIN_UNAVAILABLE) from e
        if not isinstance(text, str) or not text.strip():
            raise TextModelError(502, "the built-in text model returned no text")
        return text

    async def _generate_cloud(self, system, user, cfg) -> str:
        if not cfg["cloud_allowed"]:
            raise TextModelError(409, "Cloud clean-up is off (turn it on in System → Wording).")
        row = self.cloud_provider()
        if row is None:
            raise TextModelError(409, NO_PROVIDER)
        try:
            text = await self.clients.generate(dict(row), system, user, session="wa-textmodel")
        except ProviderNeedsKey as e:
            raise TextModelError(409, str(e)) from e
        except ProviderError as e:
            raise TextModelError(502, str(e)) from e
        if not isinstance(text, str) or not text.strip():
            raise TextModelError(502, "the model returned no text")
        return text

    async def _generate_local(self, system, user, cfg, max_tokens, timeout) -> str:
        model = cfg["model"]
        if not model:
            raise TextModelError(409, NO_MODEL)
        base_url = _normalise_base_url(cfg["base_url"] or DEFAULT_BASE_URL[cfg["source"]])
        headers = {"Authorization": f"Bearer {LOCAL_KEY[cfg['source']]}"} if cfg["source"] in LOCAL_KEY else {}
        body = {"model": model, "messages": [{"role": "system", "content": system},
                                             {"role": "user", "content": user}],
                "max_tokens": max(1, int(max_tokens)), "temperature": 0, "stream": False}
        try:
            async with httpx.AsyncClient(transport=self.http_transport,
                                         timeout=httpx.Timeout(timeout, connect=5.0)) as c:
                r = await c.post(base_url.rstrip("/") + "/chat/completions", json=body, headers=headers)
        except httpx.TimeoutException as e:
            raise TextModelError(504, f"{_netloc(base_url)} did not answer within {int(timeout)} s") from e
        except httpx.HTTPError as e:
            raise TextModelError(502, f"No answer from {_netloc(base_url)} — is the local server on? "
                                      f"({type(e).__name__})") from e
        if r.status_code >= 400:
            detail = ""
            try:
                data = r.json()
                err = data.get("error") if isinstance(data, dict) else None
                detail = (err.get("message") if isinstance(err, dict) else err) or ""
            except ValueError:
                detail = r.text[:200]
            raise TextModelError(502, f"{_netloc(base_url)} returned {r.status_code}"
                                      + (f": {str(detail)[:200]}" if detail else ""))
        try:
            text = r.json()["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as e:
            raise TextModelError(502, f"{_netloc(base_url)} returned an unexpected answer") from e
        if not isinstance(text, str) or not text.strip():
            raise TextModelError(502, "the model returned no text")
        return text
