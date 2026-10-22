"""Document-generation providers: storage (keys never leave the DB in full) and SDK adapters.

anthropic        -> official `anthropic` SDK (beta streaming, adaptive thinking, server-side fallback, cached system)
openai, opencode_zen, opencode_go, openai_compatible -> official `openai` SDK, streaming Chat Completions
"""
import hashlib
import logging
import re
import time
from urllib.parse import urlparse

import anthropic
import httpx
import openai

from .db import Database
from .ids import now_iso, ulid

log = logging.getLogger(__name__)

KINDS = ("anthropic", "openai", "opencode_zen", "opencode_go", "openai_compatible")
DEFAULT_LABEL = {"anthropic": "Claude", "openai": "OpenAI", "opencode_zen": "OpenCode Zen",
                 "opencode_go": "OpenCode Go", "openai_compatible": "Custom"}
DEFAULT_BASE_URL = {"opencode_zen": "https://opencode.ai/zen/v1", "opencode_go": "https://opencode.ai/zen/go/v1"}
ANTHROPIC_MODEL = "claude-opus-5-5"
ANTHROPIC_BETAS = ["server-side-fallback-2026-07-01"]
MAX_TOKENS = 64000
MODEL_CACHE_SEC = 600
# Shown for Claude before a key is saved (and if the live list fails for a non-auth reason).
ANTHROPIC_BUILTIN = [
    {"id": "claude-opus-5-5", "display_name": "Claude Opus 5.5", "context_tokens": 1_000_000, "recommended": True},
    {"id": "claude-fable-5-1", "display_name": "Claude Fable 5.1", "context_tokens": 1_000_000, "recommended": False},
    {"id": "claude-sonnet-5-5", "display_name": "Claude Sonnet 5.5", "context_tokens": 1_000_000, "recommended": False},
    {"id": "claude-haiku-4-5", "display_name": "Claude Haiku 4.5", "context_tokens": 200_000, "recommended": False},
    {"id": "claude-opus-5", "display_name": "Claude Opus 5", "context_tokens": 1_000_000, "recommended": False},
    {"id": "claude-fable-5", "display_name": "Claude Fable 5", "context_tokens": 1_000_000, "recommended": False},
    {"id": "claude-opus-4-8", "display_name": "Claude Opus 4.8", "context_tokens": 1_000_000, "recommended": False},
    {"id": "claude-sonnet-5", "display_name": "Claude Sonnet 5", "context_tokens": 1_000_000, "recommended": False},
]
KEY_REJECTED = "key rejected — check the key"
OPENCODE_KINDS = ("opencode_zen", "opencode_go")


def opencode_headers(p, session: str | None) -> dict:
    """OpenCode Zen/Go require third-party clients to identify themselves and send a stable per-conversation
    session id (https://opencode.ai/docs/go/#where-can-i-use-it). Other kinds get no extra headers."""
    if p["kind"] not in OPENCODE_KINDS:
        return {}
    from . import __version__
    headers = {"User-Agent": f"whisper-asr/{__version__}"}
    if session:
        headers["x-opencode-session"] = session
    return headers
PUBLIC_MODEL_LISTS = ("opencode_zen", "opencode_go")
_NON_CHAT = re.compile(r"embedding|tts|whisper|dall-e|image|moderation|transcribe|realtime|audio|davinci|babbage",
                       re.I)


class ProviderError(Exception):
    """A generation/test call failed; message is user-facing (stored in documents.error / last_test.error)."""


class ProviderNeedsKey(ProviderError):
    """The operation needs an API key that isn't set (409)."""


class ProviderKeyRejected(ProviderNeedsKey):
    """The provider rejected the saved key (401/403) when listing models (409)."""


class ProviderInvalid(ValueError):
    """Bad provider input (422)."""


# ---------------------------------------------------------------- storage
def key_hint(key: str | None) -> str | None:
    return ("••••" + key[-4:]) if key else None


def to_public(r) -> dict:
    return {
        "id": r["id"], "kind": r["kind"], "label": r["label"], "base_url": r["base_url"], "model": r["model"],
        "has_key": bool(r["api_key"]), "key_hint": key_hint(r["api_key"]),
        "is_default": bool(r["is_default"]), "enabled": bool(r["enabled"]),
        "last_test": None if r["last_test_at"] is None else
        {"ok": bool(r["last_test_ok"]), "at": r["last_test_at"], "error": r["last_test_error"]},
    }


def _check_url(url: str) -> str:
    u = urlparse(url)
    if u.scheme not in ("http", "https") or not u.netloc:
        raise ProviderInvalid("base_url must be an http(s) URL")
    return url.rstrip("/")


class ProviderStore:
    def __init__(self, db: Database):
        self.db = db

    def rows(self):
        return self.db.all("SELECT * FROM providers ORDER BY created_at, rowid")

    def row(self, pid: str):
        return self.db.one("SELECT * FROM providers WHERE id=?", (pid,))

    def list(self) -> list[dict]:
        return [to_public(r) for r in self.rows()]

    def _normalise(self, kind: str, base_url, model) -> tuple[str | None, str]:
        if kind not in KINDS:
            raise ProviderInvalid(f"kind must be one of {', '.join(KINDS)}")
        if kind in ("anthropic", "openai"):
            if base_url:
                raise ProviderInvalid(f"base_url is not used for {kind}")
            base_url = None
        elif kind == "openai_compatible":
            if not base_url:
                raise ProviderInvalid("base_url is required for openai_compatible")
            base_url = _check_url(base_url)
        else:
            base_url = _check_url(base_url) if base_url else DEFAULT_BASE_URL[kind]
        model = (model or "").strip()
        if kind == "anthropic" and not model:
            model = ANTHROPIC_MODEL
        if len(model) > 200:
            raise ProviderInvalid("model is too long")
        return base_url, model

    def create(self, *, kind: str, label: str | None = None, base_url: str | None = None, model: str | None = None,
               api_key: str | None = None, is_default: bool = False, enabled: bool = True) -> dict:
        base_url, model = self._normalise(kind, base_url, model)
        pid = ulid()
        first = self.db.one("SELECT COUNT(*) AS n FROM providers")["n"] == 0
        self.db.execute("INSERT INTO providers(id, kind, label, base_url, model, api_key, is_default, enabled,"
                        " created_at) VALUES(?,?,?,?,?,?,?,?,?)",
                        (pid, kind, (label or DEFAULT_LABEL[kind]).strip()[:80], base_url, model,
                         (api_key or "").strip() or None, 0, int(enabled), now_iso()))
        if is_default or first:
            self.set_default(pid)
        return to_public(self.row(pid))

    def update(self, pid: str, fields: dict) -> dict | None:
        r = self.row(pid)
        if r is None:
            return None
        kind = fields.get("kind", r["kind"])
        base_url = fields["base_url"] if "base_url" in fields else r["base_url"]
        if kind != r["kind"] and "base_url" not in fields:
            base_url = None
        base_url, model = self._normalise(kind, base_url, fields.get("model", r["model"]))
        upd = {"kind": kind, "base_url": base_url, "model": model}
        if fields.get("label") is not None:
            upd["label"] = fields["label"].strip()[:80] or DEFAULT_LABEL[kind]
        if "api_key" in fields and fields["api_key"] is not None:
            upd["api_key"] = fields["api_key"].strip() or None   # "" clears the key
        if fields.get("enabled") is not None:
            upd["enabled"] = int(bool(fields["enabled"]))
        if any(k in upd and upd[k] != r[k] for k in ("api_key", "base_url", "kind", "model")):
            upd.update(last_test_ok=None, last_test_at=None, last_test_error=None)
        cols = ", ".join(f"{k}=?" for k in upd)
        self.db.execute(f"UPDATE providers SET {cols} WHERE id=?", (*upd.values(), pid))
        if fields.get("is_default"):
            self.set_default(pid)
        return to_public(self.row(pid))

    def set_default(self, pid: str) -> None:
        self.db.transaction([("UPDATE providers SET is_default=0", ()),
                             ("UPDATE providers SET is_default=1 WHERE id=?", (pid,))])

    def delete(self, pid: str) -> bool:
        r = self.row(pid)
        if r is None:
            return False
        self.db.execute("DELETE FROM providers WHERE id=?", (pid,))
        if r["is_default"]:
            nxt = self.db.one("SELECT id FROM providers ORDER BY enabled DESC, created_at, rowid LIMIT 1")
            if nxt:
                self.set_default(nxt["id"])
        return True

    def record_test(self, pid: str, ok: bool, error: str | None) -> dict:
        self.db.execute("UPDATE providers SET last_test_ok=?, last_test_at=?, last_test_error=? WHERE id=?",
                        (int(ok), now_iso(), error, pid))
        return to_public(self.row(pid))

    def resolve(self, ref: str | None):
        """Provider row to use for generation. `ref` = id or label (case-insensitive); None = default.
        Returns (row, None) or (None, reason)."""
        rows = self.rows()
        if ref:
            r = next((x for x in rows if x["id"] == ref), None) or \
                next((x for x in rows if x["label"].lower() == ref.strip().lower()), None)
            if r is None:
                return None, f"unknown provider: {ref}"
            if not r["enabled"]:
                return None, f"provider {r['label']} is disabled"
            if not r["api_key"]:
                return None, f"provider {r['label']} has no API key"
            if not r["model"]:
                return None, f"provider {r['label']} has no model selected"
            return r, None
        usable = [x for x in rows if x["enabled"] and x["api_key"] and x["model"]]
        if not usable:
            if any(x["enabled"] and x["api_key"] for x in rows):
                return None, "the provider with an API key has no model selected (set one in System → Providers)"
            return None, ("No document provider with an API key is configured. Add one in System → Providers "
                          "(Claude, OpenAI, OpenCode or a custom endpoint), or put ANTHROPIC_API_KEY in .env "
                          "before the first start.")
        return next((x for x in usable if x["is_default"]), usable[0]), None

    def seed_from_env(self, settings) -> None:
        """First boot only: .env keys create providers. Later edits happen in the UI/API."""
        if self.db.get_setting("providers_seeded"):
            return
        if settings.anthropic_api_key:
            self.create(kind="anthropic", api_key=settings.anthropic_api_key, is_default=True)
        if settings.openai_api_key:
            self.create(kind="openai", api_key=settings.openai_api_key, model=settings.openai_model)
        if settings.opencode_api_key:
            for kind in ("opencode_zen", "opencode_go"):
                self.create(kind=kind, api_key=settings.opencode_api_key, model=settings.opencode_model)
        self.db.set_setting("providers_seeded", True)


# ---------------------------------------------------------------- SDK adapters
def _map_error(e: Exception, sdk) -> ProviderError:
    """Typed error chain (same class names in both SDKs). Order matters: subclasses first."""
    if isinstance(e, sdk.AuthenticationError):
        return ProviderError("API key rejected (401). Check the key in System → Providers.")
    if isinstance(e, sdk.PermissionDeniedError):
        return ProviderError(f"permission denied (403): {_msg(e)}")
    if isinstance(e, sdk.NotFoundError):
        return ProviderError(f"not found (404), check the model id: {_msg(e)}")
    if isinstance(e, sdk.RateLimitError):
        return ProviderError("rate limited (429). Try again in a minute.")
    if isinstance(e, sdk.APIStatusError):
        return ProviderError(f"API error {e.status_code}: {_msg(e)}")
    if isinstance(e, sdk.APITimeoutError):
        return ProviderError("the provider timed out")
    if isinstance(e, sdk.APIConnectionError):
        return ProviderError("could not reach the provider (network/DNS)")
    return ProviderError(f"{type(e).__name__}: {e}")


def _msg(e) -> str:
    body = getattr(e, "body", None)
    if isinstance(body, dict):
        err = body.get("error", body)
        if isinstance(err, dict) and err.get("message"):
            return str(err["message"])[:300]
    return str(getattr(e, "message", e))[:300]


class ProviderClients:
    """Creates SDK clients; tests replace the factories with mocks."""

    def __init__(self, anthropic_factory=None, openai_factory=None, http_transport=None):
        self.http_transport = http_transport  # httpx transport for plain-HTTP model lists (tests mock it)
        self._model_cache: dict[tuple, tuple[float, dict]] = {}
        self.anthropic_factory = anthropic_factory or (lambda key: anthropic.AsyncAnthropic(api_key=key))
        self.openai_factory = openai_factory or (
            lambda key, base_url: openai.AsyncOpenAI(api_key=key, base_url=base_url))

    # --- generation: returns the text output ---
    async def generate(self, p, system: str, user: str, session: str | None = None) -> str:
        """`session`: a stable id per generation run (all parts of a long translation share it)."""
        if p["kind"] == "anthropic":
            return await self._anthropic_generate(p, system, user)
        return await self._openai_generate(p, system, user, session)

    async def _anthropic_generate(self, p, system: str, user: str) -> str:
        client = self.anthropic_factory(p["api_key"])
        try:
            async with client.beta.messages.stream(
                model=p["model"], max_tokens=MAX_TOKENS, betas=ANTHROPIC_BETAS, fallbacks="default",
                thinking={"type": "adaptive"}, output_config={"effort": "high"},
                system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
                messages=[{"role": "user", "content": user}],
            ) as s:
                msg = await s.get_final_message()
        except anthropic.APIError as e:
            raise _map_error(e, anthropic) from e
        if msg.stop_reason == "refusal":
            d = msg.stop_details
            detail = ", ".join(x for x in (getattr(d, "category", None), getattr(d, "explanation", None)) if x)
            raise ProviderError("Claude declined to write this document" + (f" ({detail})" if detail else ""))
        if msg.stop_reason in ("max_tokens", "model_context_window_exceeded"):
            raise ProviderError(f"output was cut off ({msg.stop_reason}); the transcript may be too long")
        text = "".join(b.text for b in msg.content if b.type == "text")
        usage = getattr(msg, "usage", None)
        if usage is not None:
            log.info("anthropic usage: in=%s out=%s cache_read=%s cache_write=%s", usage.input_tokens,
                     usage.output_tokens, getattr(usage, "cache_read_input_tokens", None),
                     getattr(usage, "cache_creation_input_tokens", None))
        if not text.strip():
            raise ProviderError("the model returned no text")
        return text

    async def _openai_generate(self, p, system: str, user: str, session: str | None = None) -> str:
        client = self.openai_factory(p["api_key"], p["base_url"])
        parts, refusal, finish = [], [], None
        extra = opencode_headers(p, session)
        try:
            stream = await client.chat.completions.create(
                model=p["model"], stream=True,
                messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
                **({"extra_headers": extra} if extra else {}))
            async for chunk in stream:
                for ch in chunk.choices or []:
                    delta = ch.delta
                    if delta is not None:
                        if getattr(delta, "content", None):
                            parts.append(delta.content)
                        if getattr(delta, "refusal", None):
                            refusal.append(delta.refusal)
                    if ch.finish_reason:
                        finish = ch.finish_reason
        except openai.APIError as e:
            raise _map_error(e, openai) from e
        if refusal or finish == "content_filter":
            raise ProviderError("the model declined to write this document" +
                                (f": {''.join(refusal)[:300]}" if refusal else " (content filter)"))
        if finish == "length":
            raise ProviderError("output was cut off (max tokens); the transcript may be too long")
        text = "".join(parts)
        if not text.strip():
            raise ProviderError("the model returned no text")
        return text

    # --- test (tiny 1-token request) and model listing ---
    async def test(self, p) -> None:
        if not p["api_key"]:
            raise ProviderNeedsKey("no API key set")
        if not p["model"]:
            raise ProviderError("no model selected")
        try:
            if p["kind"] == "anthropic":
                await self.anthropic_factory(p["api_key"]).messages.create(
                    model=p["model"], max_tokens=1, messages=[{"role": "user", "content": "ping"}])
            else:
                limit = {"max_completion_tokens": 1} if p["kind"] == "openai" else {"max_tokens": 1}
                extra = opencode_headers(p, f"wa-provider-test-{p['id']}")
                if extra:
                    limit["extra_headers"] = extra
                await self.openai_factory(p["api_key"], p["base_url"]).chat.completions.create(
                    model=p["model"], messages=[{"role": "user", "content": "ping"}], **limit)
        except anthropic.APIError as e:
            raise _map_error(e, anthropic) from e
        except openai.APIError as e:
            raise _map_error(e, openai) from e

    # --- model catalog (GET /api/providers/{id}/models) ---
    def invalidate_models(self, pid: str) -> None:
        """Called when a provider's key/base URL changes: the next list is fetched live with the new key."""
        for k in [k for k in self._model_cache if k[0] == pid]:
            self._model_cache.pop(k, None)

    async def list_models(self, p, refresh: bool = False) -> dict:
        """{models: [{id, display_name, context_tokens, recommended}], fetched_at, source: live|cache|builtin}.
        With a key: exactly the models that key can use (live, called with the key; cached 10 min per provider
        and key). Without a key: Claude -> built-in list; OpenCode -> public list; others -> 409."""
        if not p["api_key"]:
            if p["kind"] == "anthropic":
                return self._builtin()
            if p["kind"] not in PUBLIC_MODEL_LISTS:
                raise ProviderNeedsKey("add a key to load models")
        key = (p["id"], p["kind"], p["base_url"],
               hashlib.sha256((p["api_key"] or "").encode()).hexdigest())
        hit = self._model_cache.get(key)
        if hit and not refresh and time.monotonic() - hit[0] < MODEL_CACHE_SEC:
            return {**hit[1], "source": "cache"}
        try:
            if p["kind"] == "anthropic":
                models = await self._anthropic_models(p)
            elif p["kind"] == "openai":
                models = await self._openai_models(p)
            else:
                models = await self._http_models(p)
        except (anthropic.AuthenticationError, anthropic.PermissionDeniedError,
                openai.AuthenticationError, openai.PermissionDeniedError) as e:
            raise ProviderKeyRejected(KEY_REJECTED) from e
        except anthropic.APIError as e:
            log.warning("live Claude model list failed (%s); showing the built-in list", e)
            return self._builtin()
        except openai.APIError as e:
            raise _map_error(e, openai) from e
        models.sort(key=lambda m: (not m["recommended"], m["id"]))
        result = {"models": models, "fetched_at": now_iso()}
        self._model_cache[key] = (time.monotonic(), result)
        return {**result, "source": "live"}

    @staticmethod
    def _builtin() -> dict:
        return {"models": [dict(m) for m in ANTHROPIC_BUILTIN], "fetched_at": now_iso(), "source": "builtin"}

    async def _anthropic_models(self, p) -> list[dict]:
        out = []
        async for m in self.anthropic_factory(p["api_key"]).models.list():   # SDK auto-paginates
            out.append({"id": m.id, "display_name": getattr(m, "display_name", None) or m.id,
                        "context_tokens": getattr(m, "max_input_tokens", None),
                        "recommended": m.id == ANTHROPIC_MODEL})
        return out

    async def _openai_models(self, p) -> list[dict]:
        out = []
        async for m in self.openai_factory(p["api_key"], p["base_url"]).models.list():
            if not _NON_CHAT.search(m.id):
                out.append({"id": m.id, "display_name": m.id, "context_tokens": None, "recommended": False})
        return out

    async def _http_models(self, p) -> list[dict]:
        """OpenAI-format GET {base_url}/models (public for OpenCode Zen/Go, so no key is required)."""
        headers = {"Authorization": f"Bearer {p['api_key']}"} if p["api_key"] else {}
        try:
            async with httpx.AsyncClient(transport=self.http_transport, timeout=15.0) as c:
                r = await c.get(p["base_url"].rstrip("/") + "/models", headers=headers)
        except httpx.HTTPError as e:
            raise ProviderError(f"could not reach {p['base_url']}: {type(e).__name__}") from e
        if r.status_code in (401, 403):
            if p["api_key"]:
                raise ProviderKeyRejected(KEY_REJECTED)
            raise ProviderNeedsKey("this provider needs a key to list models")
        if r.status_code >= 400:
            raise ProviderError(f"models endpoint returned {r.status_code}")
        try:
            data = r.json()
            items = data.get("data", data.get("models", [])) if isinstance(data, dict) else data
            out = []
            for m in items:
                mid = m["id"] if isinstance(m, dict) else str(m)
                info = m if isinstance(m, dict) else {}
                ctx = info.get("context_length") or info.get("context_window") or info.get("max_input_tokens")
                out.append({"id": mid, "display_name": info.get("display_name") or info.get("name") or mid,
                            "context_tokens": ctx if isinstance(ctx, int) else None, "recommended": False})
        except (ValueError, KeyError, TypeError, AttributeError) as e:
            raise ProviderError("the models endpoint returned an unexpected format") from e
        return out
