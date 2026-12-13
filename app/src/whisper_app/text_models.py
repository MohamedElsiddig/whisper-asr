"""P3.8 S5: the selectable text model — the model that cleans up (and translates) a transcript.

Four sources, one at a time (design change 37, owner decision D1 = A):

  lmstudio  LM Studio's OpenAI-compatible server, http://host.docker.internal:1234/v1 (key "lm-studio")
  ollama    Ollama's OpenAI-compatible server, http://host.docker.internal:11434/v1 (no key)
  builtin   the native **Mac** worker's POST /text/generate (mlx-lm), loaded on demand and unloaded when idle.
            Never on the CUDA worker: Whisper already uses its VRAM (D1).
  cloud     a saved provider row (System → Cloud AI), opt-in twice (D3): the switch here, then a confirm on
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

A local server that *thinks* before answering (LM Studio's `qwen3.5-2b`: HTTP 200, `content` empty,
`finish_reason: "length"`, every token in `message.reasoning_content`) is retried **once** with
`reasoning_effort: "none"`; only if that also has no answer does the call fail, naming the model and the fix.
The field is never sent on the first attempt, so a server that does not know it cannot reject the request.

#54: an LM Studio model on this network is given the same lifecycle the built-in has, through its own
`/api/v1` REST API (`lmstudio.py`). Before a clean-up/translation run, `begin_run` releases Whisper on the
worker (when `unload_whisper` is on) and loads the model **only if it is not loaded already**; the run's
`finally` calls `end_run`, which unloads only the instance **we** created, when the last run using it ends. A
call made outside a run (the card's Test, `/v1/text/translate`) does the same load → call → unload for itself.
`ttl` (the idle-unload setting, in seconds) rides on our own chat requests as a safety net if our unload fails,
so the owner never waits on a timer. A server older than 0.4.0 (404/405 on `/api/v1`) is left exactly as it was
— and says so on the card through the probe's `residency` field. Two runs on the same model share one load and
unload once; two different models never wait for each other.
"""
import asyncio
import contextlib
import logging
import re
import time
from contextvars import ContextVar
from urllib.parse import urlparse, urlunparse

import httpx

from .gpu_share import policy_from_legacy
from .ids import now_iso
from .lmstudio import (TOKEN_NEEDED, TOKEN_REFUSED, LmStudioClient, LmStudioError, LmStudioUnsupported, is_loaded,
                       loaded_instances, netloc, set_token_source)
from .providers import ProviderError, ProviderNeedsKey, ProviderStore
from .worker_client import WorkerBusy, WorkerError, WorkerOffline, WorkerStatusError, WorkerTimeout

log = logging.getLogger(__name__)

SOURCES = ("lmstudio", "ollama", "builtin", "cloud")
LABELS = {"lmstudio": "LM Studio", "ollama": "Ollama", "builtin": "Built-in", "cloud": "Cloud"}
LOCAL = ("lmstudio", "ollama")
TRANSLATE_ENGINES = ("text", "whisper")
TRANSLATE_SOURCES = ("same", "lmstudio", "ollama", "cloud")   # no built-in: it has no per-run model pick here
DEFAULT_BASE_URL = {"lmstudio": "http://host.docker.internal:1234/v1",
                    "ollama": "http://host.docker.internal:11434/v1"}
# LM Studio accepts any key (and shows the request as a local one); Ollama's OpenAI endpoint needs no key.
LOCAL_KEY = {"lmstudio": "lm-studio"}
# #56n4: the optional LM Studio token ("Require authentication" in LM Studio → Developer → Server Settings). One
# setting, shared by Wording, Clean up, GPU sharing and the proxy; write-only (the API answers only
# `lmstudio_token_set`), never logged, sent as `Authorization: Bearer` instead of LOCAL_KEY when saved.
TOKEN_SETTING = "lmstudio_token"
# review W3: the `host:port` the token was saved for. It is only ever sent to that host — a Base URL moved to another
# machine gets no header until the owner saves a token for it (the state says `lmstudio_token_applies: false`).
TOKEN_HOST_SETTING = "lmstudio_token_host"
TOKEN_MAX_CHARS = 512
_TOKEN_RE = re.compile(r"^[\x21-\x7e]+$")           # one header-safe word: printable ASCII, no spaces
TOKEN_BAD = (f"The LM Studio token must be one word of letters, digits and symbols (no spaces), at most "
             f"{TOKEN_MAX_CHARS} characters.")
DETECT_TTL_SEC = 60.0          # detection is cached this long; `Refresh` passes refresh=True
DETECT_TIMEOUT_SEC = 4.0
TEST_TIMEOUT_SEC = 30.0
# #54: the LM Studio chat requests carry `ttl` = this setting × 60, the same idle window the built-in's card
# quotes. 5 is `config.Settings.model_idle_unload_min`'s own default (a caller that omits the key means 5), and
# 0 means "no timer": the ttl is left out entirely.
IDLE_UNLOAD_DEFAULT_MIN = 5
MAX_BASE_URL_CHARS = 500
MAX_MODEL_CHARS = 200
BUILTIN_OFFLINE = "The worker is not answering, so Built-in has nothing to run on."
BUILTIN_NO_BLOCK = ("This worker does not report a built-in text model — update the worker to enable Built-in.")
BUILTIN_DOWNLOAD_FIRST = "Download the built-in clean-up model first (System → Text model)."
BUILTIN_NO_DOWNLOAD = ("This worker can't download the built-in model — copy it into the worker's models folder "
                       "and restart the worker.")
BUILTIN_RUNTIME = "The worker cannot run a built-in clean-up model right now (its runtime is not installed)."
# #49: custom GGUF models from Hugging Face. Two app sentences the card renders as they are; a worker that
# has no `/text/custom/*` route answers a bare 404/503 (no `code`), which is the first one.
CUSTOM_NO_ROUTE = "Custom models need a worker update — update the worker to add models."
CUSTOM_TIMEOUT = "The worker took too long to read the repository — try again."
# #49/W2: the licence tick is consent, so it is checked as `is True` — never coerced (a `"false"` string is
# truthy, and a `bool(...)` there would record consent the owner never gave). The HTTP boundary already takes
# a `StrictBool`; this is the service's own guard, and the card cannot reach it (its primary is disabled).
CUSTOM_LICENCE_REQUIRED = "licence_ack must be true"
# #49: the app's bounds on what it forwards. What the values *mean* — an id or a huggingface.co URL, a
# `/tree/<rev>` suffix — and every size/licence/checksum rule stays in the worker. `file` and `revision` are
# deliberately looser than the worker's own limits (a 200-byte file name, a 200-character revision), so the
# app never refuses a value the worker would accept (W3: a sub-folder file, a long branch name).
CUSTOM_REPO_CHARS = 512
CUSTOM_FILE_CHARS = 256
CUSTOM_REVISION_CHARS = 256
MODEL_KEY_CHARS = 64         # a model key or a custom id (`custom-<slug>-<sha8>` is ~34 characters)
# A custom model's id: `custom-<slug>-<sha256[:8]>` (~34 characters), the worker's own `key` for the row.
CUSTOM_KEY_RE = re.compile(r"^custom-[a-z0-9._-]{1,48}-[0-9a-f]{8}$")
# #47: the rows (and their keys) come from the worker's registry — the app no longer names a model pair.
# These are only the **saved** values an older app could have written; each migrates to the registry's
# DEFAULT_ID (`3.5-2b`, owner answer Q3), persisted once so the choice never points at a row that is gone.
BUILTIN_MIGRATION_TARGET = "3.5-2b"
BUILTIN_LEGACY_KEYS = frozenset({
    "3b", "7b", "2.5-3b", "2.5-7b", "qwen2.5-3b", "qwen2.5-7b",
    "qwen2.5-3b-instruct", "qwen2.5-7b-instruct", "text-qwen2.5-3b-q4", "text-qwen2.5-7b-q4"})
# A registry-shaped key (`3.5-2b`, `3.8-9b`): accepted when the worker publishes no block to check against.
BUILTIN_KEY_RE = re.compile(r"^[0-9]+\.[0-9]+-[0-9]+b$")
# #47g: the context is any 256-token step in this range — the fixed 44f list (8K/16K/32K) is superseded.
# A value is snapped down to a step, never clamped: out of range is a 422 with the worker's own sentence.
BUILTIN_CTX_MIN = 8192
BUILTIN_CTX_MAX = 65536
BUILTIN_CTX_STEP = 256
BUILTIN_CTX_SENTENCE = ("n_ctx must be between 8192 and 65536 tokens, in steps of 256")
BUILTIN_BANDS = ("off", "swap", "room", "unknown")
_SIZE_RE = re.compile(r"(\d+(?:\.\d+)?)\s*b(?![a-z0-9])", re.IGNORECASE)
NO_MODEL = "No model selected."
NO_PROVIDER = "No cloud provider with an API key is saved (System → Cloud AI)."
CLOUD_TEST_CONFIRM = "Confirm sending a test request to the cloud provider first."
# A local server that thinks before it answers can return 200 with everything in `reasoning_content` and
# nothing in `content` (LM Studio, `finish_reason: "length"`): the retry asks for no reasoning at all.
REASONING_EFFORT_OFF = "none"
# A64 (clean-up batch): the thinking level per task. `auto` = the request exactly as before this setting existed.
THINKING_SETTING = "text_model_thinking"
THINKING_TASKS = ("cleanup", "translate", "edit", "assistant", "summaries", "documents")
THINKING_LEVELS = ("auto", "off", "low", "medium", "high")
THINKING_REFUSED_STATUS = (400, 404, 415, 422)
_TASK: ContextVar[str | None] = ContextVar("text_model_task", default=None)
HIGH_TOKEN_FACTOR = 2            # `high` doubles the LOCAL token budget (reasoning tokens count against max_tokens)
THINKING_BAD = (f"thinking must be an object of {', '.join(THINKING_TASKS)} set to one of "
                f"{', '.join(THINKING_LEVELS)}.")
# The retry keeps the caller's timeout (a clean-up batch allows 300 s), capped: a thinking model must not be
# able to double one call's wait.
RETRY_TIMEOUT_MAX_SEC = 60.0


@contextlib.contextmanager
def thinking_task(task: str):
    """Name the caller for the `generate()` calls inside the block, so its thinking level applies (A64)."""
    token = _TASK.set(task)
    try:
        yield
    finally:
        _TASK.reset(token)


class TextModelError(Exception):
    """A user-facing failure with an HTTP status: 409 not configured/not allowed, 502 the model failed, and
    for the built-in (#44) the worker's own status — 507 with the VRAM numbers in `payload`.

    `remote_status` is the status an upstream server answered with (an LM Studio/Ollama 4xx), when there was
    one: the local retry needs it to tell "this server refuses the field" from "this server did not answer".
    """

    def __init__(self, status: int, message: str, payload: dict | None = None, *,
                 remote_status: int | None = None):
        super().__init__(message)
        self.status = status
        self.payload = payload or {}
        self.remote_status = remote_status


def _netloc(url: str) -> str:
    """`host:port` of a URL, **without** any credential in it: `http://user:pass@host:1234/v1` -> `host:1234`.

    Every sentence and log line that names a Base URL goes through here, so a password typed into one is never
    echoed back to the console or into a log."""
    host = urlparse(url).netloc or url
    return host.rsplit("@", 1)[-1]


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


def _num(v):
    """A real number (never a bool, never a numeric string): the worker's figures are forwarded or dropped."""
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _int_or_none(v):
    n = _num(v)
    return int(n) if n is not None else None


def _int_or(v, default: int) -> int:
    """`v` as an int, or `default` when the worker omits it (or sends something that is not a number)."""
    n = _int_or_none(v)
    return n if n is not None else default


def _text_or_none(v):
    return (v.strip() or None) if isinstance(v, str) else None


def _builtin_key(row: dict) -> str:
    """The card's name for a worker model row — the value `PUT /api/textmodel` accepts (#47).

    The worker's own `key` (`3.5-2b`) is authoritative. Only a worker **from before #47** (no `key` on the
    row) falls back to reading its id/label (`text-qwen2.5-3b-q4`, `qwen2.5-7b-instruct` -> `3b`/`7b`).
    """
    key = row.get("key")
    if isinstance(key, str) and key.strip():
        return key.strip()
    m = _SIZE_RE.search(f"{row.get('id') or ''} {row.get('label') or ''}")
    return f"{m.group(1).lower()}b" if m else str(row.get("id") or "")


def _is_legacy_builtin_key(value: str | None) -> bool:
    """True for a saved key from before #47 (`3b`, `7b`, `qwen2.5-3b-instruct`, `text-qwen2.5-7b-q4`, ...).

    Such a key is **never** rewritten on its own: the migration to `BUILTIN_MIGRATION_TARGET` happens only
    once the worker's own rows are known and they list the target (`_builtin_from_block`). A Mac worker — its
    one row has no `key`, so it reads as `3b` — and a CUDA worker that has not been rebuilt both publish the
    legacy keys instead; rewriting there would point the saved choice at a row that does not exist and turn
    every built-in clean-up into a 409 (C1)."""
    return value in BUILTIN_LEGACY_KEYS


def _needs_sentence(label: str, min_total_mb, total_mb, mem_kind) -> str:
    """The #44b copy with #47c's wording, naming the row (never an upper-cased key like `3.5-9B`):
    `qwen3.5-9b-instruct needs at least 12 GB VRAM — this card has 8.0 GB.` (a Mac says unified memory)."""
    kind = "unified memory" if mem_kind == "unified" else "VRAM"
    needed = f"{round(min_total_mb / 1024)} GB" if _num(min_total_mb) else "more memory"
    at_least = "at least " if _num(min_total_mb) else ""
    has = f"{total_mb / 1024:.1f} GB" if _num(total_mb) else "an unknown amount"
    return f"{label} needs {at_least}{needed} {kind} — this card has {has}."


def _model_missing_sentence(key: str | None) -> str:
    """W3: the saved key this worker no longer offers. Never "download it" (there is nothing to download) and
    never another model in its place: the owner (or the automatic clean-up) has to pick one the worker lists."""
    return f"The saved clean-up model ({key}) is not offered by this worker — pick another one."


def _error_payload(body: dict) -> dict:
    """The worker's numbers for a failed built-in call, so the card can show its red block (#44d) — and, for a
    refused context (#47g), offers `Turn on Unload Whisper` / `Use a smaller context` from them."""
    out = {}
    for k in ("need_mb", "free_mb", "peak_mb", "whisper_mb", "released_mb", "band", "n_ctx",
              "max_fitting_n_ctx", "holders", "message", "detail"):
        if body.get(k) is not None:
            out[k] = body[k]
    return out


def _custom_block(raw) -> dict:
    """#49: the worker's custom-model budget, forwarded — never recomputed here (the caps are the worker's).

    A worker from before #49 (or the native Mac worker, which has no download route at all) publishes no
    block: `supported: false` with zeroes, so the card hides `Add model…` instead of guessing at the caps.
    `supported` is a real boolean on the wire, so it is read as `is True` (a `"false"` string must not read
    as support), and the architecture list only from a list. `warning` is the app's own transient field: the
    sentence the last add answered with (null everywhere else — it is never stored)."""
    raw = raw if isinstance(raw, dict) else {}
    arches = raw.get("supported_architectures")
    return {
        "supported": raw.get("supported") is True,
        "used_mb": _int_or(raw.get("used_mb"), 0),
        "total_mb": _int_or(raw.get("total_mb"), 0),
        "models": _int_or(raw.get("models"), 0),
        "max_models": _int_or(raw.get("max_models"), 0),
        "max_file_mb": _int_or(raw.get("max_file_mb"), 0),
        "free_disk_mb": _int_or_none(raw.get("free_disk_mb")),
        "supported_architectures": [a for a in arches if isinstance(a, str) and a.strip()]
        if isinstance(arches, list) else [],
        "warning": None,
    }


def _check_custom_text(value, name: str, limit: int) -> str:
    """One forwarded value (the repository, the file, the revision): trimmed, never empty, never over the
    worker's own limit. What the value *means* — an id, a URL, a `/tree/<rev>` suffix — is the worker's job."""
    if not isinstance(value, str):
        raise TextModelError(422, f"{name} must be a string")
    value = value.strip()
    if not value:
        raise TextModelError(422, f"{name} is required")
    if len(value) > limit:
        raise TextModelError(422, f"{name} must be at most {limit} characters")
    return value


def _check_custom_source(source) -> str:
    """#49a: Hugging Face is the only source in v1 (`ModelScope` is a `Coming soon` card). The app refuses
    anything else here rather than forwarding a source the worker cannot have an adapter for."""
    if source is None:
        return "hf"
    if not isinstance(source, str) or source.strip().lower() != "hf":
        raise TextModelError(422, "source must be hf")
    return "hf"


def _custom_error(e: WorkerStatusError) -> TextModelError:
    """A custom-model call the worker refused (#49): the worker's own status, `code` and sentence.

    One mapping is the app's: a **404/503 without a `code`** is not a refusal at all — it is a worker from
    before #49, which has no `/text/custom/*` route (FastAPI answers a bare `{"detail": "Not Found"}`), so
    the card says to update the worker instead of claiming a repository is missing."""
    status, body = e.status, e.body
    code = _text_or_none(body.get("code"))
    if status in (404, 503) and code is None:
        return TextModelError(409, CUSTOM_NO_ROUTE)
    message = (_text_or_none(body.get("error")) or _text_or_none(body.get("message"))
               or _text_or_none(body.get("detail")) or str(e))
    return TextModelError(status, message, {"code": code} if code else None)


def _models_from_payload(data) -> list[dict]:
    """OpenAI-format `{data: [{id, ...}]}` (LM Studio, Ollama) -> [{id, name, context_tokens, loaded, size_bytes}].
    #61c: `size_bytes` is forwarded when the payload has it (null otherwise); LM Studio's sizes are merged in
    from its own `/api/v1/models` rows by `_merge_lmstudio_rows`."""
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
                    "loaded": bool(info.get("loaded")) if "loaded" in info else None,
                    "size_bytes": _positive_int(info.get("size_bytes"))})
    out.sort(key=lambda m: m["id"].lower())
    return out


def _positive_int(value) -> int | None:
    """#61c: a positive integer (a byte count, a context length), else None (never a bool, a string or a float)."""
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None


def _merge_lmstudio_rows(models: list[dict], rows: list[dict]) -> None:
    """#61c: complete each listed model from LM Studio's own `/api/v1/models` rows (the rows the residency check
    already read — no extra request): `size_bytes`, `loaded` (any loaded instance) and `context_tokens` — the loaded
    instance's own context when it has one (`context_source: "loaded"`), else the model's maximum
    (`context_source: "max"`). A value the OpenAI list already had is kept; a model the rows do not name keeps its
    nulls."""
    by_key = {r.get("key"): r for r in rows if isinstance(r, dict) and isinstance(r.get("key"), str)}
    for m in models:
        row = by_key.get(m["id"])
        if row is None:
            continue
        if m.get("size_bytes") is None:
            m["size_bytes"] = _positive_int(row.get("size_bytes"))
        instances = loaded_instances(row)
        if m.get("loaded") is None and isinstance(row.get("loaded_instances"), list):
            m["loaded"] = bool(instances)       # a row without the field says nothing: stays null
        if m.get("context_tokens") is None:
            live = next((_positive_int(i["config"].get("context_length")) for i in instances
                         if _positive_int(i["config"].get("context_length"))), None)
            ctx = live or _positive_int(row.get("max_context_length"))
            if ctx is not None:
                m["context_tokens"] = ctx
                m["context_source"] = "loaded" if live else "max"


class TextModelService:
    def __init__(self, settings_fn, providers: ProviderStore, clients, *, write_setting, read_setting=None,
                 builtin_fn=None, builtin_state=None, builtin_info=None, builtin_block=None,
                 builtin_action=None, builtin_context=None, builtin_refresh=None, http_transport=None,
                 custom_inspect=None, custom_add=None, custom_remove=None, whisper_unload=None,
                 gpu_share=None, clock=time.monotonic):
        """`settings_fn` -> the runtime settings dict; `write_setting(key, value)` / `read_setting(key, default)`
        persist/read one setting (the per-source base URLs live under `text_model_base_urls`);
        `clients` = ProviderClients (cloud only).

        The built-in (#44) is **worker-owned**: `builtin_block()` -> the worker's /health `text_model` block
        (or None); the app forwards `band`/`reason`/the numbers and never recomputes a threshold.
        `builtin_fn(system, user, max_tokens, timeout, model=, unload_whisper=)` -> text;
        `builtin_action(action, model_id)` runs one worker route (`download`/`cancel`/`unload`/`delete`);
        `builtin_context(n_ctx, model=None)` pushes the context (#44f, custom sizes since #47g: the worker
        drops a resident model, so the next clean-up really runs at the new size) and `builtin_refresh()`
        re-reads /health so a route answers with the post-action state. `model` is the card key to cost the
        fit against — a hook that predates it is still called with `n_ctx` alone when nothing is saved.
        `builtin_state()` -> (available, reason) for when there is **no block at all** (worker offline, or a
        worker that predates the block); `builtin_info()` -> the selected model, for the clean-up's display
        row. `http_transport` is the httpx transport for the local sources (tests inject a mock).

        #49: `custom_inspect(repo, revision=)` / `custom_add(body)` / `custom_remove(model_id)` are the three
        worker routes for a custom GGUF from Hugging Face; the worker downloads, verifies and stores it, and
        the app only forwards. `custom_add` answers `(status, body)` so the app can keep the worker's 202
        ("a download started") versus 200 ("already in the list" / "another download is running").

        #54: `whisper_unload()` frees the GPU worker's Whisper model (`POST /unload` on a native worker, or the
        resident model's own unload route on our CUDA worker) before an LM Studio model is loaded, so the two
        never fight for the same VRAM. It is best-effort: a failure is logged and the run goes on.

        GS-1: `gpu_share` (a `GpuShare`) replaces that switch with the Off / Smart / Always policy: a run asks it
        what else to unload, under the memory domain's lock, before the #54 load; our chat requests are counted
        as in flight so it never evicts a model we are talking to. Without it (unit tests) the old switch stays."""
        self.settings_fn = settings_fn
        self.write_setting = write_setting
        self.read_setting = read_setting
        self.providers = providers
        self.clients = clients
        self._thinking_refused: set[tuple[str, str]] = set()     # A64: (source, model) that refused a level
        self._thinking_ok: set[tuple[str, str]] = set()          # ... and ones that took one
        self.builtin_fn = builtin_fn
        self.builtin_state_fn = builtin_state or (lambda: (False, BUILTIN_OFFLINE))
        self.builtin_info_fn = builtin_info or (lambda: None)
        self.builtin_block_fn = builtin_block or (lambda: None)
        self.builtin_action_fn = builtin_action
        self.builtin_context_fn = builtin_context
        self.builtin_refresh = builtin_refresh
        self.custom_inspect_fn = custom_inspect
        self.custom_add_fn = custom_add
        self.custom_remove_fn = custom_remove
        self.whisper_unload = whisper_unload
        self.gpu_share = gpu_share
        self.http_transport = http_transport
        self.clock = clock
        self._cache: dict[tuple, tuple[float, dict]] = {}
        # #47: the legacy key this app migrated the saved choice away from. Kept for the process (a `state()`
        # builds the block twice, and a reload would otherwise never see the one-time line); the card decides
        # whether to show it — it only applies while the migrated target is not installed.
        self._migrated_from: str | None = None
        # #54: LM Studio residency, keyed by `(base URL, model)` — the same model key on two servers is two
        # different models. `_resident` holds only the instance **we** loaded (never the owner's);
        # `_scoped` counts the live holds (a run, or one self-managed call) so the last one unloads and the
        # batch calls inside a run never load or unload again. One lock per model, so two different models
        # never wait for each other's load.
        self._resident: dict[tuple, dict] = {}
        self._scoped: dict[tuple, int] = {}
        self._res_locks: dict[tuple, asyncio.Lock] = {}
        # #54/W4: whether a **run** already released Whisper for this scope (a Test or a translation may have
        # opened it first), so a run that joins still releases once and a second run does not ask again.
        self._whisper_released: dict[tuple, bool] = {}
        # GS-1: the claim each live scope holds on its LM Studio model (dropped with the last hold)
        self._claims: dict[tuple, tuple] = {}
        # #61c delta W-b: bumped whenever update() drops the LM Studio probe cache; a probe that started before
        # never writes its (stale) answer back
        self._probe_gen = 0
        # #56n4: every LM Studio client (ours, GPU sharing's) reads the saved token through this one source
        set_token_source(self.token_for)

    # ---------------------------------------------------------------- #56n4: the LM Studio token (write-only)
    def lmstudio_token(self) -> str | None:
        """The saved LM Studio token, or None. Only ever used for a request header — never returned or logged."""
        if self.read_setting is None:
            return None
        try:
            raw = self.read_setting(TOKEN_SETTING, None)
        except Exception:
            log.warning("text model: could not read the LM Studio token setting")
            return None
        return raw.strip() if isinstance(raw, str) and raw.strip() else None

    @staticmethod
    def _host(url: str | None) -> str | None:
        """`host:port`, lower-case, without credentials — what a token is bound to."""
        h = netloc(url or "").strip().lower() if url else ""
        return h or None

    def lmstudio_token_host(self) -> str | None:
        if self.read_setting is None:
            return None
        try:
            raw = self.read_setting(TOKEN_HOST_SETTING, None)
        except Exception:
            return None
        return raw.strip().lower() if isinstance(raw, str) and raw.strip() else None

    def token_for(self, url: str | None) -> str | None:
        """The saved token, only for a URL on the host it was saved for (review W3); never for any other host."""
        token = self.lmstudio_token()
        if token is None:
            return None
        bound = self.lmstudio_token_host()
        return token if bound is not None and bound == self._host(url) else None

    def _local_headers(self, source: str, base_url: str | None = None) -> dict:
        """The OpenAI-compatible calls' auth: LM Studio's saved token when there is one for this host, else the fixed
        local key (LM Studio without authentication accepts any key); Ollama needs none."""
        if source == "lmstudio":
            return {"Authorization": f"Bearer {self.token_for(base_url) or LOCAL_KEY['lmstudio']}"}
        return {"Authorization": f"Bearer {LOCAL_KEY[source]}"} if source in LOCAL_KEY else {}

    @staticmethod
    def _check_token(value) -> str | None:
        """`""`/None clears; anything else must be one header-safe word (422 otherwise, never echoing it)."""
        if value is None:
            return None
        if not isinstance(value, str):
            raise TextModelError(422, TOKEN_BAD)
        value = value.strip()
        if not value:
            return None
        if len(value) > TOKEN_MAX_CHARS or not _TOKEN_RE.match(value):
            raise TextModelError(422, TOKEN_BAD)
        return value

    # ---------------------------------------------------------------- one run's model (#46c)
    def _builtin_row_for(self, value: str | None) -> tuple[dict, dict | None]:
        """(the built-in card, the row for `value`). `value` may be the card key (`3b`), the worker's own id
        or its label; absent = the saved choice (or the worker's default)."""
        b = self.builtin()
        if not value:
            return b, self.builtin_row(b)
        return b, next((m for m in b["models"] if value in (m["key"], m["id"], m["label"])), None)

    async def run_config(self, source: str | None = None, model: str | None = None,
                         provider_id: str | None = None) -> dict:
        """The model **one run** uses: the saved choice, or a per-run override resolved and validated now (#46c).

        Never writes a setting — `PUT /api/textmodel` is the only way to change the saved one. `source`
        absent = the saved source (cloud when only `provider_id` is sent); `model` absent = that source's
        saved/default model. A local model override is checked against that server's own list (**a probe
        happens only for an override**), a built-in key against the worker's block, and a cloud provider id
        against the saved providers. `base_url` is not overridable per run (the clean-up route refuses it).

        `override` is True when the caller asked for something **for this run** (a source, a model or a
        provider id): that resolved config is what the run uses. `picked` is True only when it named a
        **model** (a card key or a provider row): that is the "explicit pick" of #47/Q2 = A. A bare
        `{"source": "builtin"}` names no model, so the saved row still decides and a blocked one stays a 409.
        The automatic/background clean-up (`cleanup.auto` -> `start(job_id)` with no arguments) never sets
        either, so it resolves exactly the saved choice: an explicit per-run pick of a row the worker refuses on
        this card is returned with `risk`/`warning` (the worker's own 507 is the real failure), while the same
        row as the saved choice stays a 409 with its `disabled_reason`.
        W3: a saved key the worker no longer lists is never replaced by another row — it is a 409 naming it.
        """
        if source is not None and source not in SOURCES:
            raise TextModelError(422, f"source must be one of {', '.join(SOURCES)}")
        model = _check_model(model)          # "" when absent: an empty pick is no override at all
        if provider_id is not None and not isinstance(provider_id, str):
            raise TextModelError(422, "provider_id must be a string or null")
        provider_id = (provider_id or "").strip() or None
        saved = self.config()
        src = source if source is not None else ("cloud" if provider_id is not None else saved["source"])
        if src not in SOURCES:
            raise TextModelError(422, f"source must be one of {', '.join(SOURCES)}")
        if provider_id is not None and src != "cloud":
            raise TextModelError(422, "provider_id only applies to the cloud source")
        override = source is not None or bool(model) or provider_id is not None
        picked = bool(model) or provider_id is not None
        same = src == saved["source"]
        cfg = {"source": src, "model": None, "model_label": None, "provider_id": None, "base_url": None,
               "builtin_model": None, "builtin_model_id": None, "n_ctx": None, "unload_whisper": None,
               "provider_row": None, "cloud_allowed": bool(saved["cloud_allowed"]), "override": override,
               "picked": picked,
               # #47/Q2 = A: only a per-run pick of a row this card has no pass for sets these (see below)
               "risk": False, "warning": None}
        if src in LOCAL:
            base_url = (saved["base_url"] if same and saved["base_url"]
                        else (self._urls().get(src) or DEFAULT_BASE_URL[src]))
            chosen = model or (saved["model"] if same else "")
            if not chosen:
                raise TextModelError(409, NO_MODEL)
            if model:                              # an override is checked against the server, right now
                probe = await self.probe(src)
                if not probe.get("running"):
                    raise TextModelError(409, probe.get("detail") or f"{LABELS[src]} is not running.")
                offered = {m["id"] for m in probe.get("models") or []}
                if chosen not in offered:
                    raise TextModelError(409, f"{LABELS[src]} is running, but it doesn't list {chosen!r} "
                                              "— pick another model.")
            cfg.update(model=chosen, model_label=chosen, base_url=base_url)
            return cfg
        if src == "builtin":
            b, row = self._builtin_row_for(model or None)
            if not b["available"]:
                raise TextModelError(409, b["reason"] or BUILTIN_OFFLINE)
            if not b["supported"]:
                raise TextModelError(409, BUILTIN_RUNTIME)
            if model and row is None:
                keys = ", ".join(sorted(m["key"] for m in b["models"])) or "none"
                raise TextModelError(422, f"unknown built-in model: {model!r}; this worker offers {keys}")
            if row is None and b.get("model_missing"):
                # W3: the saved key this worker stopped listing. Never substitute the default row: a run would
                # then use a model the owner never picked, and say nothing.
                raise TextModelError(409, _model_missing_sentence(b["model"]))
            if row is None:
                raise TextModelError(409, BUILTIN_DOWNLOAD_FIRST)
            if row.get("disabled_reason"):
                if not picked:
                    # the saved choice, an automatic/background clean-up and a bare `{"source": "builtin"}`
                    # (no model named) never force a model on a card the worker says cannot hold it:
                    # readiness means "can run now" (#47c/Q2 = A, W1)
                    raise TextModelError(409, row["disabled_reason"])
                # #47/Q2 = A: an **explicit per-run pick** of a row this card has no pass for is honoured with
                # its warning. The worker's own pre-flight is the honest failure path (a real 507), never a
                # made-up one here — the app adds no VRAM arithmetic.
                cfg["risk"] = True
                cfg["warning"] = row["disabled_reason"]
            if not row["installed"]:
                raise TextModelError(409, BUILTIN_DOWNLOAD_FIRST)
            cfg.update(model=row["label"], model_label=row["label"], builtin_model=row["key"],
                       builtin_model_id=row["id"], n_ctx=b.get("n_ctx"), unload_whisper=b.get("unload_whisper"))
            return cfg
        row = self.providers.row(provider_id) if provider_id is not None else self.cloud_provider()
        if row is None:
            if provider_id is not None:
                raise TextModelError(422, "unknown provider_id")
            raise TextModelError(409, NO_PROVIDER)
        chosen = model or row["model"] or (saved["model"] if same else "")
        if not chosen:
            raise TextModelError(409, NO_MODEL)
        cfg.update(model=chosen, model_label=chosen, provider_id=row["id"], provider_row=dict(row))
        return cfg

    async def translate_config(self) -> dict:
        """The config a translation uses: the saved Text model ("same"), or the Translate-with source/model for
        this run (`run_config`, which validates it and sets `override`). Raises TextModelError(409) when it can't run.
        The cloud is used only when it was chosen here **and** allowed; a saved cloud model is refused by callers."""
        saved = self.config()
        src = saved["translate_source"]
        if src == "same":
            ok, why = self.ready()
            if not ok:
                raise TextModelError(409, why or NO_MODEL)
            return saved
        if src == "cloud" and not saved["cloud_allowed"]:
            raise TextModelError(409, "Cloud translation is off (turn on the cloud in System → Text & documents).")
        return await self.run_config(src, saved["translate_model"] or None)

    # ---------------------------------------------------------------- configuration
    def _urls(self) -> dict:
        """The last custom base URL kept per local source (so switching LM Studio ↔ Ollama never loses one).
        Values are normalised, so a URL saved before this rule (without `/v1`) still fits."""
        raw = self.read_setting("text_model_base_urls", {}) if self.read_setting is not None else {}
        if not isinstance(raw, dict):
            return {}
        return {k: _normalise_base_url(v) for k, v in raw.items()
                if k in LOCAL and isinstance(v, str) and v.strip()}

    def config(self, source: str | None = None) -> dict:
        """The stored choice (no request). `base_url` is only reported for the two local sources.
        `source` tests/answers for another source without changing the saved one (`POST /test {source}`)."""
        s = self.settings_fn() or {}
        chosen = s.get("text_model_source")
        source = source if source in SOURCES else (chosen if chosen in SOURCES else "lmstudio")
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
            # "Translate with" (13 Dec): how speech becomes English. The source/model only apply to "text".
            "translate_engine": s.get("translate_engine") if s.get("translate_engine") in TRANSLATE_ENGINES else "text",
            "translate_source": s.get("translate_source") if s.get("translate_source") in TRANSLATE_SOURCES else "same",
            "translate_model": (s.get("translate_model") or "").strip(),
            # #54: the one saved "Unload Whisper while cleaning up" switch, so the LM Studio panel can render the
            # same tick the Built-in panel shows. `null` = never set (the Built-in then uses its band default,
            # exposed as `builtin.unload_whisper`; an LM Studio run releases nothing).
            "unload_whisper": self._builtin_settings()["unload"],
        }

    # ---------------------------------------------------------------- the built-in (#44: worker-owned bands)
    def _coarse_state(self) -> tuple[bool, str | None]:
        """Why there is no block at all (the worker is offline, or it does not publish `text_model`). The band
        and every number come from the worker's own block; this is only the honest fallback."""
        try:
            available, reason = self.builtin_state_fn()
        except Exception:                      # a broken health snapshot must not break the settings card
            log.warning("built-in text model availability check failed", exc_info=True)
            return False, BUILTIN_OFFLINE
        return bool(available), (None if available else (reason or BUILTIN_OFFLINE))

    def _block(self) -> dict | None:
        if self.builtin_block_fn is None:
            return None
        try:
            block = self.builtin_block_fn()
        except Exception:
            log.warning("the worker's built-in text model block is unavailable", exc_info=True)
            return None
        return block if isinstance(block, dict) else None

    def _builtin_settings(self) -> dict:
        """The app's own half of the built-in (#44): the saved model key, the switch (None = band default) and
        the context preference. Never the band — that is the worker's.

        `model` is the **raw** saved key. A pre-registry key (`3b`, `text-qwen2.5-7b-q4`, ...) is migrated to
        the registry's `3.5-2b` only where the worker's rows are known (`_builtin_from_block`): a worker that
        still publishes the legacy keys keeps them as a normal, working choice. `migrated_from` is the old name
        of a migration that was **actually applied** (kept for this process), which is what lets the card say
        `Downloading qwen3.5-2b… clean-ups still use qwen2.5-3b.` while the target is not installed."""

        s = self.settings_fn() or {}
        raw = s.get("builtin_model")
        model = raw.strip() if isinstance(raw, str) else None
        unload = s.get("unload_whisper")
        if isinstance(unload, int) and not isinstance(unload, bool) and unload in (0, 1):
            unload = bool(unload)
        unload = unload if isinstance(unload, bool) else None
        if self.gpu_share is not None:
            # GS-1: the policy is the source of truth (off → false, always → true, smart → null = the band)
            unload = self.gpu_share.builtin_unload()
        n_ctx = s.get("builtin_n_ctx")
        # #47g: the saved context is any 256-token step in the range (an old 8192/16384/32768 is unchanged)
        if (isinstance(n_ctx, bool) or not isinstance(n_ctx, int)
                or not BUILTIN_CTX_MIN <= n_ctx <= BUILTIN_CTX_MAX):
            n_ctx = None
        else:
            n_ctx = n_ctx // BUILTIN_CTX_STEP * BUILTIN_CTX_STEP
        return {"model": model or None, "migrated_from": self._migrated_from, "unload": unload, "n_ctx": n_ctx}

    def _migrate_builtin_key(self, old: str) -> None:
        """#47/Q3: rewrite one saved pre-registry key to the registry's `3.5-2b`, once.

        Only called when this worker's own rows list the target (see `_builtin_from_block`), so the value that
        is written is always a row that exists here. A failed write never breaks the card — `GET /api/textmodel`
        must not become a 500 over a convenience migration: it is logged and simply retried on the next read."""
        self._migrated_from = old
        if self.write_setting is None:
            return
        try:
            self.write_setting("builtin_model", BUILTIN_MIGRATION_TARGET)
        except Exception:
            log.warning("could not save the migrated built-in model key (%s -> %s); retrying on the next read",
                        old, BUILTIN_MIGRATION_TARGET, exc_info=True)

    def _builtin_error(self) -> dict | None:
        raw = self.read_setting("builtin_last_error", None) if self.read_setting is not None else None
        if not isinstance(raw, dict) or not raw.get("message"):
            return None
        return {"code": _text_or_none(raw.get("code")), "message": str(raw["message"])[:500],
                "need_mb": _int_or_none(raw.get("need_mb")), "free_mb": _int_or_none(raw.get("free_mb")),
                "holders": raw.get("holders") if isinstance(raw.get("holders"), list) else []}

    def _set_builtin_error(self, error: dict | None) -> None:
        """Remember (or clear) the last built-in failure, so the card can show #44d's red block after a
        background clean-up that never reached the console."""
        if self.write_setting is None:
            return
        self.write_setting("builtin_last_error", error)

    @staticmethod
    def builtin_row(builtin: dict, key: str | None = None) -> dict | None:
        want = key or builtin.get("model")
        return next((m for m in builtin["models"] if m["key"] == want), None)

    def _builtin_from_block(self, block: dict, saved: dict) -> dict:
        """The contract's `builtin` object: the worker's block, normalised, plus the four things the app owns
        (`available`, the saved `model` key, the effective `unload_whisper`, and the `download_reason` sentence
        for a worker with no download route) and `model_missing` (W3: a saved key the worker stopped listing).
        No threshold is recomputed.

        #47: the rows (and their order, their `key` and their `suggested` flag) are the worker registry's; the
        app forwards them field for field and never sorts, hides, disables or re-scores one."""
        band = block.get("band") if block.get("band") in BUILTIN_BANDS else "unknown"
        total = _int_or_none(block.get("total_mb"))
        mem_kind = _text_or_none(block.get("mem_kind"))
        models = []
        for raw in block.get("models") or []:
            if not isinstance(raw, dict) or not raw.get("id"):
                continue
            key = _builtin_key(raw)
            label = _text_or_none(raw.get("label")) or raw["id"]
            min_total = _int_or_none(raw.get("min_total_mb"))
            # `allowed` is the worker's own verdict on this card; absent = a worker from before it existed.
            allowed = raw.get("allowed") if isinstance(raw.get("allowed"), bool) else None
            dl = raw.get("download") if isinstance(raw.get("download"), dict) else {}
            # #49: a custom row is a normal row plus its provenance (repo, the commit it was pinned to, its
            # licence and architecture). `group` is the worker's word; the app never derives it differently.
            is_custom = bool(raw.get("custom")) or raw.get("group") == "custom"
            models.append({
                "id": raw["id"], "label": label, "key": key, "default": bool(raw.get("default")),
                "quant": _text_or_none(raw.get("quant")),
                "size_bytes": _int_or_none(raw.get("size_bytes")),
                "peak_mb": _int_or_none(raw.get("peak_mb")),
                "need_mb": _int_or_none(raw.get("need_mb")),
                "kv_mb": _int_or_none(raw.get("kv_mb")),
                "min_total_mb": min_total,
                # #47: the registry's own facts, forwarded untouched (the card formats them, never derives them)
                "suggested": bool(raw.get("suggested")),
                "suggest_min_total_mb": _int_or_none(raw.get("suggest_min_total_mb")),
                "community": bool(raw.get("community")),
                "experimental": bool(raw.get("experimental")),
                "languages": _text_or_none(raw.get("languages")),
                "thinking_default": bool(raw.get("thinking_default")),
                "requires_strip": bool(raw.get("requires_strip")),
                "disk_mb": _int_or_none(raw.get("disk_mb")),
                "kv_mb_per_1k": _int_or_none(raw.get("kv_mb_per_1k")),
                "allowed": allowed,
                "installed": bool(raw.get("installed")),
                "download": {"status": _text_or_none(dl.get("status")) or "idle",
                             "bytes": _int_or_none(dl.get("bytes")) or 0,
                             "total": _int_or_none(dl.get("total")),
                             "error": _text_or_none(dl.get("error"))},
                # #47c: one sentence, only when the worker itself says this card cannot hold the row.
                **({"disabled_reason": _needs_sentence(label, min_total, total, mem_kind)}
                   if allowed is False else {}),
                # #47/Q2 = A: a row this card has no pass for is still **selectable** (an explicit pick is the
                # owner's call) — the card shows the warning, the backend never refuses the choice.
                # #49: a custom row is `unverified_on_card` even on a card that can hold it — nothing has
                # measured it here (its peak is an estimate, its KV slope unknown), so the card says so. The
                # worker's own flag wins when it sends one.
                "unverified_on_card": (raw["unverified_on_card"]
                                       if isinstance(raw.get("unverified_on_card"), bool)
                                       else (allowed is False or is_custom)),
                # #49: which list the row belongs to (`Custom` is a group in the same `<select>`), and the
                # provenance a custom row adds. `blocked_reason` is the worker's own sentence for a file it
                # would refuse (too big, split, unsupported architecture) — the app never writes one.
                "custom": is_custom,
                "group": "custom" if is_custom else "builtin",
                "repo": _text_or_none(raw.get("repo")),
                "revision": _text_or_none(raw.get("revision")),
                # #49: the Hub's SPDX id (`apache-2.0`) rides along with the display name and the licence page.
                # The id is the row's fallback when the Hub names no display name (`licence_name` null), so a
                # row without it would read as having no licence at all.
                "licence": _text_or_none(raw.get("licence")),
                "licence_name": _text_or_none(raw.get("licence_name")),
                "licence_url": _text_or_none(raw.get("licence_url")),
                "arch": _text_or_none(raw.get("arch")),
                "context_length": _int_or_none(raw.get("context_length")),
                "blocked_reason": _text_or_none(raw.get("blocked_reason")),
                # 49c: the figure above is an estimate until the first real load measures it, and for a
                # hybrid architecture llama.cpp's KV cost is not derivable at all (`vram_unknown`).
                "vram_estimated": bool(raw.get("vram_estimated")),
                "vram_unknown": bool(raw.get("vram_unknown")),
            })
        keys = {m["key"] for m in models}
        default = next((m for m in models if m["default"]), models[0] if models else None)
        # #47/Q3 + C1: a saved pre-registry key becomes `3.5-2b` **only** when this worker's own rows list
        # that target — i.e. the worker is registry-aware. A Mac worker (its single row carries no `key`, so it
        # reads as `3b`) or a CUDA worker that has not been rebuilt publishes the legacy keys instead: there the
        # saved key is kept untouched and written nowhere, and `3b` against `{"3b"}` is a normal, working choice.
        saved_key = saved["model"]
        if _is_legacy_builtin_key(saved_key) and BUILTIN_MIGRATION_TARGET in keys:
            self._migrate_builtin_key(saved_key)
            saved_key = BUILTIN_MIGRATION_TARGET
        # W3: a **saved** key is never replaced by another model — not even when the worker stopped listing it
        # (a registry that dropped the row, an older worker): `model_missing` says so, and `builtin_ready()` /
        # `run_config()` refuse it. Only with nothing saved does the worker's `default` row (else the first row)
        # decide.
        model_missing = bool(saved_key) and saved_key not in keys
        chosen = saved_key or (default["key"] if default is not None else None)
        unload_default = block.get("unload_default")
        unload_default = unload_default if isinstance(unload_default, bool) else None
        unload = unload_default if saved["unload"] is None else saved["unload"]
        runtime = block.get("runtime") if isinstance(block.get("runtime"), dict) else {}
        available = band in ("swap", "room")
        error = self._builtin_error()
        # a native worker has no download route for the built-in model (absent = a worker that can fetch it)
        download_supported = block.get("download_supported") is not False
        n_ctx = _int_or_none(block.get("n_ctx"))
        return {
            "available": available,
            "supported": bool(block.get("supported")),
            "band": band,
            "reason": _text_or_none(block.get("reason")),
            "mem_kind": mem_kind,
            "gpu_name": _text_or_none(block.get("gpu_name")),
            "total_mb": total,
            "free_mb": _int_or_none(block.get("free_mb")),
            "need_mb": _int_or_none(block.get("need_mb")),
            "whisper_mb": _int_or_none(block.get("whisper_mb")),
            "whisper_worst_mb": _int_or_none(block.get("whisper_worst_mb")),
            "headroom_mb": _int_or_none(block.get("headroom_mb")),
            "runtime": {
                "name": _text_or_none(runtime.get("name")),
                "installed": bool(runtime.get("installed")),
                "error": _text_or_none(runtime.get("error")),
                "n_ctx": _int_or_none(runtime.get("n_ctx")),
                "n_ctx_options": [int(x) for x in runtime.get("n_ctx_options") or []
                                  if isinstance(x, int) and not isinstance(x, bool)],
                "max_input_chars": _int_or_none(runtime.get("max_input_chars")),
                "safe_batch_chars": _int_or_none(runtime.get("safe_batch_chars")),
            },
            "n_ctx": n_ctx,
            # #47g: the range a custom context may use (the worker's, with the app's own bounds as the
            # fallback for a worker that predates them) and the largest context this card could hold.
            "n_ctx_min": _int_or(block.get("n_ctx_min"), BUILTIN_CTX_MIN),
            "n_ctx_max": _int_or(block.get("n_ctx_max"), BUILTIN_CTX_MAX),
            "n_ctx_step": _int_or(block.get("n_ctx_step"), BUILTIN_CTX_STEP),
            "max_fitting_n_ctx": _int_or_none(block.get("max_fitting_n_ctx")),
            "n_ctx_saved": saved["n_ctx"],      # the app's preference; `n_ctx` above is what the worker runs
            # True when the saved preference is not what the worker runs (it was pushed and refused, the worker
            # was away, or it restarted without the push): the card says the choice is saved but not applied.
            # An unknown context (`n_ctx` null: a worker that does not publish one) proves nothing, so it is
            # also "not applied" — never "applied" on a guess.
            "context_pending": bool(saved["n_ctx"]) and (n_ctx is None or n_ctx != saved["n_ctx"]),
            "context_options": [
                {"n_ctx": _int_or_none(o.get("n_ctx")), "kv_mb": _int_or_none(o.get("kv_mb")),
                 "total_mb": _int_or_none(o.get("total_mb")), "default": bool(o.get("default")),
                 "active": bool(o.get("active"))}
                for o in block.get("context_options") or [] if isinstance(o, dict)],
            "models": models,
            # #49: the custom-model budget and whether this worker can add one at all (`supported: false`
            # for a Mac or a worker from before #49 — the card then hides `Add model…`).
            "custom": _custom_block(block.get("custom")),
            "model": chosen,
            # W3: a saved key this worker no longer offers. The card can render it without parsing a sentence,
            # and both the readiness check and an automatic clean-up refuse instead of running another model.
            "model_missing": model_missing,
            # #47/Q3: the legacy saved key this card was migrated from — only while `3.5-2b` is still the
            # **choice**. The latch lives for the whole process, so without this an owner who later picked
            # `3.5-9b` kept reading a note about a migration that no longer describes anything (W2).
            "migrated_from": self._migrated_from if chosen == BUILTIN_MIGRATION_TARGET else None,
            "loaded": _text_or_none(block.get("loaded")),
            "evicted_whisper": bool(block.get("evicted_whisper")),
            "unload_whisper": unload,
            "unload_default": unload_default,
            # a native worker has no download route for the built-in model (absent = a worker that can fetch it);
            # `download_reason` is the app's own sentence for the card, so the web never writes that copy itself.
            "download_supported": download_supported,
            "download_reason": None if download_supported else BUILTIN_NO_DOWNLOAD,
            # an explicit "off" on a swap card is allowed (the owner may insist) but it can fail: say so.
            "risk": band == "swap" and unload is False,
            "error": error["message"] if error else None,
            "error_detail": error,
        }

    def _builtin_unavailable(self, reason: str | None, saved: dict) -> dict:
        """No block: the worker is offline or does not publish one. Same shape, empty figures."""
        reason = reason or BUILTIN_OFFLINE
        return {
            "available": False, "supported": False, "band": "unknown", "reason": reason,
            "mem_kind": None, "gpu_name": None, "total_mb": None, "free_mb": None, "need_mb": None,
            "whisper_mb": None, "whisper_worst_mb": None, "headroom_mb": None,
            "runtime": {"name": None, "installed": False, "error": None, "n_ctx": None, "n_ctx_options": [],
                        "max_input_chars": None, "safe_batch_chars": None},
            "n_ctx": None, "n_ctx_min": BUILTIN_CTX_MIN, "n_ctx_max": BUILTIN_CTX_MAX,
            "n_ctx_step": BUILTIN_CTX_STEP, "max_fitting_n_ctx": None,
            "n_ctx_saved": saved["n_ctx"], "context_options": [],
            "models": [], "custom": _custom_block(None),
            "model": saved["model"], "migrated_from": saved.get("migrated_from"),
            # no block = no rows to compare the saved key against: "missing" would be a guess, so it is False
            # and `reason` (offline / no block) is the honest answer.
            "model_missing": False,
            "loaded": None, "evicted_whisper": False,
            "unload_whisper": saved["unload"], "unload_default": None, "risk": False,
            "download_supported": True, "download_reason": None, "context_pending": bool(saved["n_ctx"]),
            "error": None, "error_detail": None,
        }

    def builtin(self) -> dict:
        """GET /api/textmodel's `builtin` object — the worker's block plus the app's saved choice. No request:
        it reads the default worker's last /health, so opening the card never calls or downloads a model."""
        saved = self._builtin_settings()
        block = self._block()
        if block is None:
            _ok, reason = self._coarse_state()
            return self._builtin_unavailable(reason, saved)
        return self._builtin_from_block(block, saved)

    def builtin_state(self) -> tuple[bool, str | None]:
        """(can Built-in be chosen, why not): the worker's band decides, never a platform guess (#44a)."""
        b = self.builtin()
        return b["available"], (None if b["available"] else (b["reason"] or BUILTIN_OFFLINE))

    def builtin_ready(self) -> tuple[bool, str | None]:
        """(can a clean-up run on it right now, why not): eligible card, a runtime that can load it and the
        selected model downloaded. A missing model is a Download (not an error), a missing runtime a rebuild."""
        b = self.builtin()
        if not b["available"]:
            return False, b["reason"] or BUILTIN_OFFLINE
        if not b["supported"]:
            return False, BUILTIN_RUNTIME
        if b.get("model_missing"):
            # W3: the saved key this worker no longer offers. Not a Download (there is no such row to fetch)
            # and never the default row's readiness — that would claim a model the owner did not pick.
            return False, _model_missing_sentence(b["model"])
        row = self.builtin_row(b)
        if row is None:
            return False, BUILTIN_DOWNLOAD_FIRST
        if row.get("disabled_reason"):
            # a saved choice that this card cannot run (e.g. the worker moved to a smaller GPU): say that
            return False, row["disabled_reason"]
        if not row["installed"]:
            return False, BUILTIN_DOWNLOAD_FIRST
        return True, None

    def builtin_available(self) -> bool:
        return self.builtin_state()[0]

    def builtin_model_id(self, key: str | None = None) -> str | None:
        """The worker's model id for a card key (`3b`/`7b`; None = the saved choice). 422 for an unknown key."""
        b = self.builtin()
        keys = {m["key"] for m in b["models"]}
        if key is not None and key not in keys:
            raise TextModelError(422, f"unknown built-in model: {key!r}; this worker offers "
                                      f"{', '.join(sorted(keys)) or 'none'}")
        row = self.builtin_row(b, key)
        return (row or {}).get("id")

    async def builtin_action(self, action: str, model_key: str | None = None) -> dict:
        """One worker route (`download`/`cancel`/`unload`/`delete`), then a fresh /health and the new state.
        The worker's own status and numbers are passed through (409 busy/downloading, 507 VRAM, 404 absent)."""
        if self.builtin_action_fn is None:
            raise TextModelError(409, BUILTIN_OFFLINE)
        model_id = self.builtin_model_id(model_key) if action in ("download", "delete") else None
        if action == "download" and not self.builtin().get("download_supported", True):
            # a native worker has no route to fetch the model: do not send the card at a 404
            raise TextModelError(409, BUILTIN_NO_DOWNLOAD)
        try:
            await self.builtin_action_fn(action, model_id)
        except WorkerBusy as e:
            raise TextModelError(409, str(e)) from e
        except WorkerStatusError as e:
            status = e.status if e.status in (400, 404, 409, 413, 500, 503, 507) else 502
            # the worker's own copy names the fix; only fall back to its raw text when it has none
            message = e.body.get("message") or e.body.get("error") or str(e)
            raise TextModelError(status, message, _error_payload(e.body)) from e
        except WorkerError as e:
            raise TextModelError(502, str(e)) from e
        if action in ("unload", "delete"):
            self._set_builtin_error(None)      # the fix was applied: the red block goes away
        if self.builtin_refresh is not None:
            try:
                await self.builtin_refresh()
            except Exception:                  # a stale snapshot is better than a failed action
                log.warning("could not refresh the worker health after %s", action, exc_info=True)
        return self.state()

    # ---------------------------------------------------------------- #49: custom models (worker-owned)
    def custom_supported(self) -> bool:
        """Can this worker add a custom GGUF at all? Its own `custom` block says so: a Mac (no download route)
        and a worker from before #49 publish none, so the card hides `Add model…` instead of offering a route
        that answers 404."""
        return bool(self.builtin().get("custom", {}).get("supported"))

    async def custom_inspect(self, repo, revision=None, source=None) -> dict:
        """POST /api/textmodel/custom/inspect (49b): resolve `repo` and list its single-file GGUFs.

        Nothing is downloaded, nothing is saved. The worker's payload is forwarded field for field — the
        licence, the sizes, each file's sha256 and its `blocked_reason` are its own facts, never re-derived
        here. `repo` may be an id (`owner/name`) or a `huggingface.co` URL (with an optional `/tree/<rev>`):
        the worker normalises and pins it."""
        repo = _check_custom_text(repo, "repo", CUSTOM_REPO_CHARS)
        revision = _check_custom_text(revision, "revision", CUSTOM_REVISION_CHARS) if revision else None
        _check_custom_source(source)
        self._require_custom()                 # the request is valid; this worker just has no such route
        return await self._custom_call(self.custom_inspect_fn, repo, revision=revision)

    async def custom_add(self, repo, file, revision=None, licence_ack=False, source=None) -> tuple[int, dict]:
        """POST /api/textmodel/custom/model (49c/49d/49f): add the chosen file, start its download and answer
        with the refreshed state.

        Answers **`(status, state)`**: 202 only when the worker really started a download, else 200 — the
        worker's own distinction (already in the list, another download running, or a refusal it remembers).
        Its `warning` sentence rides along in `builtin.custom.warning`, so the card can say why no progress
        line appeared (`Wait for the download to finish.`). It is not stored: a later `GET` answers null.

        The licence tick, the caps (12 GiB per file / 24 GiB total / 5 models), the architecture and the
        checksum are the **worker's** decisions. 49/Q3: adding a model never selects it — nothing here writes
        `builtin_model`, the new row is simply selectable. `licence_ack` is consent, so it must be exactly
        `True` (W2) and is forwarded as given."""
        repo = _check_custom_text(repo, "repo", CUSTOM_REPO_CHARS)
        file = _check_custom_text(file, "file", CUSTOM_FILE_CHARS)
        revision = _check_custom_text(revision, "revision", CUSTOM_REVISION_CHARS) if revision else None
        if licence_ack is not True:
            raise TextModelError(422, CUSTOM_LICENCE_REQUIRED)
        self._require_custom()
        body = {"source": _check_custom_source(source), "repo": repo, "file": file, "licence_ack": True}
        if revision:
            body["revision"] = revision
        status, out = await self._custom_call(self.custom_add_fn, body)
        await self._refresh_after_custom("add")
        state = self.state()
        state["builtin"]["custom"] = {**state["builtin"]["custom"],
                                      "warning": _text_or_none(out.get("warning"))}
        return (202 if status == 202 else 200), state

    async def custom_remove(self, model) -> dict:
        """DELETE /api/textmodel/custom/model (49e): `Remove from list` — drops the entry, never the file
        (`DELETE /api/textmodel/builtin/model` is `Remove from disk`). The worker refuses 409 while the model
        is in memory, downloading, or still on disk, and 400 an id it does not know."""
        model = _check_custom_text(model, "model", MODEL_KEY_CHARS)
        self._require_custom()
        await self._custom_call(self.custom_remove_fn, model)
        await self._refresh_after_custom("remove")
        return self.state()

    def _require_custom(self) -> None:
        """#49: a worker that **answered /health** and publishes no `custom` support (the Mac, or a worker from
        before #49) is refused with the update sentence before the request, exactly as its own missing route
        would be. No block at all means no worker (or one that is not answering) — that is the client's
        `WorkerOffline` and the 503 "The worker is not answering…", not this. The input has already been
        validated, so a malformed request is still a 422 rather than a 409 about the worker."""
        if self._block() is not None and not self.custom_supported():
            raise TextModelError(409, CUSTOM_NO_ROUTE)

    async def _custom_call(self, fn, *args, **kwargs):
        """One worker route for a custom model, with the four answers the card renders (#49): a worker with no
        such route (409, `Custom models need a worker update…`), a read timeout (504, `The worker took too
        long to read the repository — try again.`), an unreachable worker (503, the Built-in offline sentence),
        and every other status/sentence/code exactly as the worker sent it. Returns whatever the hook returns
        (`custom_add`'s hook answers `(status, body)`)."""
        if fn is None:
            raise TextModelError(409, CUSTOM_NO_ROUTE)
        try:
            return await fn(*args, **kwargs)
        except WorkerTimeout as e:
            raise TextModelError(504, CUSTOM_TIMEOUT) from e
        except WorkerOffline as e:
            raise TextModelError(503, BUILTIN_OFFLINE) from e
        except WorkerStatusError as e:
            raise _custom_error(e) from e
        except WorkerBusy as e:
            raise TextModelError(409, str(e)) from e
        except WorkerError as e:
            raise TextModelError(502, str(e)) from e

    async def _refresh_after_custom(self, action: str) -> None:
        """Answer with the post-action state: re-read the worker's /health first (the new row and its download
        live there). A stale snapshot is better than a failed action, so a refresh error is only logged."""
        if self.builtin_refresh is None:
            return
        try:
            await self.builtin_refresh()
        except Exception:
            log.warning("could not refresh the worker health after a custom model %s", action, exc_info=True)

    def sources(self) -> list[dict]:
        """The four source buttons with their at-a-glance state. No request: Built-in comes from the default
        worker's last /health `text_model` block (the card's own band, #44a), never from a probe."""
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
            chosen = next((r for r in rows if r["id"] == cfg["provider_id"]), None)
            if chosen is not None:
                return chosen                        # a removed provider falls back to the saved one below
        usable = [r for r in rows if r["enabled"] and r["api_key"] and r["model"]]
        return next((r for r in usable if r["is_default"]), usable[0] if usable else None)

    def ready(self, source: str | None = None) -> tuple[bool, str | None]:
        """(is a clean-up possible right now, why not) — no request. `source` = ask about another source
        without changing the saved choice (the card's Test button tests the panel it is on)."""
        cfg = self.config(source)
        if cfg["source"] == "builtin":
            return self.builtin_ready()
        if cfg["source"] == "cloud":
            if not cfg["cloud_allowed"]:
                return False, "Cloud clean-up is off (turn it on in System → Text model)."
            row = self.cloud_provider()
            return (True, None) if row is not None else (False, NO_PROVIDER)
        if not cfg["model"]:
            return False, NO_MODEL
        return True, None

    def state(self) -> dict:
        """GET /api/textmodel: the saved choice, whether it can work, the four sources and the built-in block."""
        ready, reason = self.ready()
        return {**self.config(), "ready": ready, "reason": reason, "sources": self.sources(),
                "builtin": self.builtin(), **self._token_state(),
                "thinking": self.thinking_levels(), "thinking_support": self.thinking_support()}

    # ---------------------------------------------------------------- A64: the thinking level per task
    def thinking_levels(self) -> dict:
        """`{task: level}` for all six tasks; a missing or unknown stored value reads as `auto`."""
        raw = self.read_setting(THINKING_SETTING, {}) if self.read_setting is not None else {}
        raw = raw if isinstance(raw, dict) else {}
        return {t: (raw[t] if raw.get(t) in THINKING_LEVELS else "auto") for t in THINKING_TASKS}

    def thinking_level(self, task: str | None) -> str:
        return self.thinking_levels().get(task, "auto") if task else "auto"

    def thinking_support(self, source: str | None = None) -> str:
        """`yes | no | unknown` for the saved source: Built-in never thinks (`no`); Claude and OpenAI take the field
        (`yes`); LM Studio / Ollama / OpenCode / a custom endpoint are `unknown` until a request carrying a level
        was answered (`yes`) or refused (`no`)."""
        cfg = self.config(source)
        if cfg["source"] == "builtin":
            return "no"
        if cfg["source"] == "cloud":
            row = self.cloud_provider()
            if row is None:
                return "unknown"
            if row["kind"] in ("anthropic", "openai"):
                return "no" if getattr(self.clients, "effort_refused", lambda r: False)(row) else "yes"
            return self._thinking_known(str(row["id"]), row["model"])
        return self._thinking_known(cfg["source"], cfg["model"])

    def _thinking_known(self, who: str, model: str | None) -> str:
        pair = (who, model or "")
        return "no" if pair in self._thinking_refused else "yes" if pair in self._thinking_ok else "unknown"

    @staticmethod
    def _check_thinking(value) -> dict:
        """A partial `{task: level}`; anything else is a 422 with a fixed sentence (the value is never repeated)."""
        if not isinstance(value, dict):
            raise TextModelError(422, THINKING_BAD)
        for task, level in value.items():
            if task not in THINKING_TASKS or level not in THINKING_LEVELS:
                raise TextModelError(422, THINKING_BAD)
        return dict(value)

    def _token_state(self) -> dict:
        """#56n4 + W3: whether a token is saved, the host it is for (not a secret), and whether the current LM Studio
        Base URL is that host. Never the token."""
        saved = self.lmstudio_token() is not None
        host = self.lmstudio_token_host() if saved else None
        return {"lmstudio_token_set": saved, "lmstudio_token_host": host,
                "lmstudio_token_applies": saved and host is not None and host == self._host(self.lmstudio_base_url())}

    def features(self) -> dict:
        """The /api/health `features` block: what this machine can do, without any request."""
        cfg = self.config()
        return {"builtin_text_model": self.builtin_ready()[0],
                "cloud_text_model": self.cloud_provider() is not None,
                "text_model_source": cfg["source"]}

    def update(self, fields: dict) -> dict:
        """PUT /api/textmodel (partial): validate, store, return `state()`. Saves on change, no Save button.
        Each local source keeps its own last base URL (`text_model_base_urls`), so switching LM Studio ↔ Ollama
        and back does not lose a custom URL; an explicit `""` restores that source's default.

        The built-in's context is the one field with a **remote** half: `builtin_n_ctx` is pushed to the worker
        by `save()` before it is stored, because the worker's `n_ctx` is what a clean-up actually runs at.

        #47: `builtin_model` is any key the worker's registry publishes (no hard-coded pair any more), and the
        context is any 256-token step in `BUILTIN_CTX_MIN..MAX`. A row this card cannot hold is still saved —
        the card warns about it, and the auto-run refuses it (`builtin_ready`).
        """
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
        for key, allowed in (("translate_engine", TRANSLATE_ENGINES), ("translate_source", TRANSLATE_SOURCES)):
            if key in fields and fields[key] is not None:
                if fields[key] not in allowed:
                    raise TextModelError(422, f"{key} must be one of {', '.join(allowed)}")
                new[key] = fields[key]
        if "translate_model" in fields and fields["translate_model"] is not None:
            new["translate_model"] = _check_model(fields["translate_model"])
        # #44/#47: the built-in's own three settings. `None` clears each back to the worker's default.
        builtin = self._builtin_settings()
        builtin_model, builtin_unload, builtin_ctx = builtin["model"], builtin["unload"], builtin["n_ctx"]
        touched: dict = {}
        if "builtin_model" in fields:
            value = fields["builtin_model"]
            if value is not None:
                if not isinstance(value, str):
                    raise TextModelError(422, "builtin_model must be a string or null")
                value = value.strip()
                # #47: any key the worker publishes. With no block to check against (worker offline, or a
                # worker from before #47) a registry-shaped key — or an old name, which migrates on read — is
                # accepted; that is the only honest answer without a registry to compare with.
                # #49: a custom row's key is its own id (`custom-<slug>-<sha8>`, ~34 characters), accepted the
                # same way — against the published rows when there is a block, by shape when there is not.
                block = self._block()
                if block is not None:
                    card = self._builtin_from_block(block, builtin)
                    if self.builtin_row(card, value) is None:
                        offered = ", ".join(m["key"] for m in card["models"]) or "none"
                        raise TextModelError(
                            422, f"this worker does not offer a {value} model; it offers {offered}")
                elif not (BUILTIN_KEY_RE.match(value) or CUSTOM_KEY_RE.match(value)
                          or value in BUILTIN_LEGACY_KEYS):
                    raise TextModelError(422, "builtin_model must be a model key like 3.5-2b, or null")
                # a row this card cannot hold is still kept as the choice (#47/Q2 = A): the state's
                # `disabled_reason`/`unverified_on_card` say so, and the card shows the warning. It is never
                # a 409 here — refusing the pick would leave the owner unable to record it at all.
            builtin_model = value
            touched["builtin_model"] = value
        if "unload_whisper" in fields:
            value = fields["unload_whisper"]
            if value is not None and not isinstance(value, bool):
                raise TextModelError(422, "unload_whisper must be true, false or null")
            builtin_unload = value
            if self.gpu_share is not None:
                # the one-release alias: true → always, false → off, null → smart (both keys are written)
                self.gpu_share.set_policy(policy_from_legacy(value))
            else:
                touched["unload_whisper"] = value
            if value is True:
                self._set_builtin_error(None)   # the fix the red block asks for was just applied
        thinking_write = None
        if fields.get("thinking") is not None:
            thinking_write = {**self.thinking_levels(), **self._check_thinking(fields["thinking"])}
        token_write = None
        if "lmstudio_token" in fields:
            token_write = (self._check_token(fields["lmstudio_token"]),)
        if "builtin_n_ctx" in fields:
            value = fields["builtin_n_ctx"]
            if value is not None:
                value = self._check_context(value)     # snapped to a 256-token step, never clamped
            builtin_ctx = value
            touched["builtin_n_ctx"] = value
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
            "translate_engine": new["translate_engine"],
            "translate_source": new["translate_source"],
            "translate_model": new["translate_model"],
        }
        before = self.settings_fn() or {}
        if ((before.get("text_model_name") or "").strip(), before.get("text_model_source")) != (new["model"], new["source"]):
            # #61c: the cached LM Studio probe's residency is about the old choice — the next probe asks again
            self._cache = {k: v for k, v in self._cache.items() if k[0] != "lmstudio"}
            self._probe_gen += 1              # W-b: and a probe still in flight never writes its answer back
        for k, v in stored.items():
            self.write_setting(k, v)
        for k, v in touched.items():
            self.write_setting(k, v)
        if thinking_write is not None:
            self.write_setting(THINKING_SETTING, thinking_write)
        if token_write is not None:
            # bound to the LM Studio host saved by this same request (a Base URL edit in the patch wins)
            lm_url = new["base_url"] if new["source"] == "lmstudio" else self.lmstudio_base_url()
            self.write_setting(TOKEN_HOST_SETTING, self._host(lm_url) if token_write[0] else None)
            self.write_setting(TOKEN_SETTING, token_write[0])
            # the cached probe answered with the old token: the next one must ask again
            self._cache = {k: v for k, v in self._cache.items() if k[0] != "lmstudio"}
            self._probe_gen += 1      # a probe still waiting with the old token must not cache its answer
            log.info("text model: LM Studio token %s", "saved" if token_write[0] else "cleared")
        return self.state()

    async def save(self, fields: dict) -> dict:
        """PUT /api/textmodel as the route uses it: the context is **pushed** first, then stored.

        Pushing first is deliberate: a worker that refuses (409 busy, 507 not enough VRAM, 400 unknown) leaves
        nothing saved, so `builtin_n_ctx` can never claim a context the worker is not running. An unreachable
        worker is not an error — the preference is saved and the state's `builtin.context_pending` says it is
        not applied yet.

        #47g: the value is snapped to a 256-token step **before** the push, so what the worker is asked for and
        what is stored are the same number (and it can never hold a shape the worker would reject)."""
        value = fields.get("builtin_n_ctx")
        if value is not None:
            snapped = self._check_context(value)
            # W1: cost it against the row this same request picks, not the saved one — otherwise
            # `{"builtin_model":"3.5-9b","builtin_n_ctx":65536}` is accepted as if it were the 2B and the next
            # clean-up is the real 507. A legacy key (`3b`) is resolved by the worker's own aliases.
            await self.push_context(snapped, model=fields.get("builtin_model") or None)
            fields = {**fields, "builtin_n_ctx": snapped}
        return self.update(fields)

    @staticmethod
    def _check_context(value) -> int:
        """The snapped-down context (#47g): any 256-token step in 8192..65536. Anything else — a bool, a
        numeric string, a float, a value out of range — is a 422 with the worker's own sentence. A value is
        **never clamped**: a typed 70000 stays refused instead of silently becoming 65536."""
        if (isinstance(value, bool) or not isinstance(value, int)
                or not BUILTIN_CTX_MIN <= value <= BUILTIN_CTX_MAX):
            raise TextModelError(422, BUILTIN_CTX_SENTENCE)
        return value // BUILTIN_CTX_STEP * BUILTIN_CTX_STEP

    async def push_context(self, n_ctx: int, model: str | None = None) -> dict | None:
        """Ask the worker to run the built-in at `n_ctx` (#44f, any 256-token step since #47g), then refresh
        /health so the state is the worker's answer. Raises TextModelError with the worker's status when it
        refuses — a 507 keeps `max_fitting_n_ctx`/`peak_mb`/`whisper_mb`/`band`/`n_ctx` in the payload so the
        card can offer `Turn on Unload Whisper` / `Use a smaller context`; a worker that cannot be reached is
        logged and ignored (the saved preference is still the owner's choice).

        `model` is the card key the next clean-up will load (absent = the saved one), so the worker costs the
        fit against **that** row and context: a 9B that cannot hold 64K is refused instead of being costed as
        the 2B. A worker from before the field ignores it (it only reads `n_ctx`), so no version check is
        needed; a 400 unknown-model is our own key being wrong and must surface."""
        if self.builtin_context_fn is None:
            return None
        if model is None:
            model = self._builtin_settings()["model"]
        try:
            out = (await self.builtin_context_fn(n_ctx, model=model) if model
                   else await self.builtin_context_fn(n_ctx))
        except WorkerBusy as e:
            raise TextModelError(409, str(e)) from e
        except WorkerStatusError as e:
            if e.status in (404, 405):
                # a worker from before /text/context: keep the preference, apply it once the worker is updated
                log.warning("this worker has no /text/context route; the context preference is saved only")
                return None
            if e.status == 409 and e.body.get("code") == "context_unknown":
                # #49/W4: a custom row whose VRAM this worker cannot cost (a hybrid SSM GGUF). The context is
                # still the owner's preference and is stored; `context_pending` says it is not applied. A
                # **real** 409 (busy, in memory) has no `code` and stays a failure below.
                log.warning("this worker cannot cost the context of a custom model (%s); the preference is "
                            "saved only", e.body.get("model") or "model")
                return None
            status = e.status if e.status in (400, 409, 413, 500, 503, 507) else 502
            message = e.body.get("message") or e.body.get("error") or str(e)
            raise TextModelError(status, message, _error_payload(e.body)) from e
        except WorkerError as e:
            log.warning("could not push the built-in context %s to the worker: %s", n_ctx, e)
            return None
        if self.builtin_refresh is not None:
            try:
                await self.builtin_refresh()
            except Exception:                  # a stale snapshot is better than a lost preference
                log.warning("could not refresh the worker health after the context change", exc_info=True)
        return out if isinstance(out, dict) else None

    # ---------------------------------------------------------------- #54: LM Studio residency (one run's model)
    def _residency_key(self, cfg) -> tuple[str, str] | None:
        """(the server's base URL, the model) for an LM Studio config, or None for any other source.

        Only LM Studio has the `/api/v1` load/unload API and the `ttl` field; Ollama, Built-in and the cloud
        keep their own behaviour (the built-in releases Whisper **inside** the worker, with its own switch)."""
        if (cfg or {}).get("source") != "lmstudio":
            return None
        model = (cfg.get("model") or "").strip()
        base_url = _normalise_base_url(cfg.get("base_url") or DEFAULT_BASE_URL["lmstudio"])
        if not model or not base_url:
            return None
        return (base_url, model)

    def _ttl_sec(self) -> int | None:
        """`ttl` for our own LM Studio chat requests: the existing idle-unload setting, in seconds, else None.

        This is the safety net behind our own unload — never a timer the owner is told to wait on, and never a
        second setting. `0` (and anything that is not a positive number) means "send no ttl at all"."""
        value = (self.settings_fn() or {}).get("model_idle_unload_min", IDLE_UNLOAD_DEFAULT_MIN)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
            return None
        return int(value * 60)

    def _residency_lock(self, key: tuple) -> asyncio.Lock:
        lock = self._res_locks.get(key)
        if lock is None:
            lock = self._res_locks[key] = asyncio.Lock()
        return lock

    def _lmstudio(self, base_url: str) -> LmStudioClient:
        return LmStudioClient(base_url, transport=self.http_transport, token=self.token_for(base_url))

    async def _release_whisper(self) -> bool:
        """Free the worker's Whisper before an LM Studio model is loaded (#54, the `unload_whisper` switch).

        Answers True when the release really happened (the worker accepted it), so a scope remembers it and a
        later run joining the same scope does not ask again. Best effort by design: a worker that is away, busy
        or has nothing loaded must never fail the run — the next transcription reloads Whisper anyway. Only a
        saved `True` counts as on: the setting's `None` is the built-in's "band default", which says nothing
        about another server's VRAM."""
        if self.whisper_unload is None or self._builtin_settings()["unload"] is not True:
            return False
        try:
            await self.whisper_unload()
        except Exception as e:
            log.warning("text model: could not release Whisper on the worker before the LM Studio call (%s: %s)",
                        type(e).__name__, e)
            return False
        log.info("text model: released Whisper on the worker before the LM Studio call")
        return True

    async def _residency_start(self, key: tuple, listing: tuple | None = None) -> dict | None:
        """Read the server's own model list and load the model **only if it is not loaded already**.

        Answers the entry to keep (`{instance_id, loaded_by_us}`), or None when there is nothing to manage: an
        LM Studio older than 0.4.0, a server that does not answer, or a model it does not list — in all three
        the call runs exactly as it did before #54 and the chat request's own error is the honest one. A load
        the server refuses (or that times out, or that is cancelled) is the one failure raised here, as a
        `TextModelError` naming the server and the model — after the instance it created is unloaded again
        (`_recover_load`), so a cancel can never leave a model behind that the next run would mistake for the
        owner's.

        `listing` = `(rows, error)` GPU sharing already read under its lock (GS-1), so a decision reads LM
        Studio's list once; None reads it here, as before."""
        base_url, model = key
        client = self._lmstudio(base_url)
        try:
            if listing is not None and (listing[0] is not None or listing[1] is not None):
                if listing[1] is not None:
                    raise listing[1]
                rows = listing[0]
            else:
                rows = await client.list_models()
        except LmStudioUnsupported:
            log.info("text model: %s has no /api/v1 model API (LM Studio < 0.4.0); %s is left as it is",
                     _netloc(base_url), model)
            return None
        except LmStudioError as e:
            log.warning("text model: could not read %s's model list (%s); %s is left as it is",
                        _netloc(base_url), e, model)
            return None
        row = next((r for r in rows if r.get("key") == model), None)
        if row is None:
            log.info("text model: %s does not list %s; its state is left as it is", _netloc(base_url), model)
            return None
        if is_loaded(row):
            log.info("text model: %s is already loaded on %s — it is the owner's, so it is never unloaded here",
                     model, _netloc(base_url))
            return None
        # What the server had **before** we asked: only an instance that is not in this set can be one we
        # created, so a model the owner loads while we are waiting is never touched either.
        before = {inst["id"] for inst in loaded_instances(row)}
        known: dict = {}                            # the load's own answer, filled even when we are cancelled
        try:
            instance_id = await self._load_model(client, model, known)
        except asyncio.CancelledError:
            # The cancel must not leak: the load still ran to its answer, so its `instance_id` is in `known` and
            # exactly that instance is unloaded — never the owner's, who may have loaded the model meanwhile.
            await self._run_to_end(self._recover_load(client, model, before, known.get("instance_id")))
            raise
        except LmStudioError as e:
            # A refused load created nothing; a timeout has no body at all; an answer that names no instance
            # cannot be unloaded by id — the last two fall back to the list.
            await self._run_to_end(self._recover_load(client, model, before, known.get("instance_id")))
            raise TextModelError(502, str(e)) from e
        log.info("text model: loaded %s on %s for this run (%s)", model, _netloc(base_url), instance_id)
        return {"instance_id": instance_id, "loaded_by_us": True}

    async def _hold(self, cfg, *, release_whisper: bool, task: str = "clean-up", policy: str | None = None,
                    allow: list[str] | None = None) -> dict | None:
        """Take a hold on the model's residency and answer the scope token (None for any other source).

        The token is answered even when there is nothing to manage, because a run must **hold** the scope: that
        is what stops each of its batches from probing the server again. `release_whisper` is only used by a
        real run (a Test press must not wipe the owner's warm Whisper model) — and a run that **joins** a scope
        somebody else opened still does it, once: the Test (or a translation) may hold a model that was loaded
        while Whisper was still resident (W4).

        GS-1: with GPU sharing, "release Whisper" becomes the policy's decision (`gpu_share.prepare_text`), taken
        under the memory domain's lock with the load inside it; the token carries the decision as `gpu`."""
        key = self._residency_key(cfg)
        if key is None:
            return None
        async with self._residency_lock(key):       # one load per model; another model never waits for it
            if self._scoped.get(key):
                # a run (or a call) already holds this model: join it. Its own load decided whether we own the
                # instance, and only the last hold unloads.
                self._scoped[key] += 1
                gpu = None
                try:
                    if release_whisper and not self._whisper_released.get(key):
                        if self.gpu_share is not None:
                            async with self.gpu_share.prepare_text(cfg, task=task, policy=policy,
                                                                   allow=allow) as swap:
                                pass
                            gpu = swap.event
                            self._whisper_released[key] = True
                        elif await self._release_whisper():
                            self._whisper_released[key] = True
                except BaseException:                # a cancel inside the release must not leave the count up
                    self._drop_hold(key)
                    raise
                return {"key": key, "gpu": gpu}
            self._scoped[key] = 1
            gpu = None
            try:
                if self.gpu_share is not None:
                    self._claims[key] = self.gpu_share.claim_text(cfg)
                if self.gpu_share is not None and release_whisper:
                    async with self.gpu_share.prepare_text(cfg, task=task, policy=policy, allow=allow) as swap:
                        entry = await self._residency_start(key, (swap.lm_rows, swap.lm_error))
                        swap.loaded_by_us = bool(entry and entry.get("loaded_by_us"))
                    gpu = swap.event
                    self._whisper_released[key] = True
                else:
                    if release_whisper and await self._release_whisper():
                        self._whisper_released[key] = True
                    entry = await self._residency_start(key)
            except BaseException:
                self._drop_hold(key)
                raise
            if entry is not None:
                self._resident[key] = entry
            return {"key": key, "gpu": gpu}

    async def _load_model(self, client: LmStudioClient, model: str, known: dict) -> str:
        """`POST {root}/models/load` in a task of its own, so a cancel or a timeout cannot lose the answer.

        The load keeps running in that task whatever happens to the caller: a cancel still waits for it here
        (the instance exists on the server by then, and only the answer names it), so `_recover_load` can unload
        it. A caller that cancels therefore gets its `CancelledError` back **after** the load finished — never
        before the instance exists. `known` is filled with the server's `instance_id` as soon as it arrives, so
        even the cancel path unloads **exactly** that instance and never guesses from the list (F3)."""
        task = asyncio.create_task(client.load_model(model), name=f"lmstudio-load-{model}")
        try:
            instance_id = await asyncio.shield(task)
        except asyncio.CancelledError:
            try:
                known["instance_id"] = await asyncio.shield(task)   # the answer is the only handle on it
            except Exception:
                pass                                # no id: the caller's recovery reads the list instead
            raise
        known["instance_id"] = instance_id
        return instance_id

    async def _recover_load(self, client: LmStudioClient, model: str, before: set[str],
                            instance_id: str | None = None) -> None:
        """Unload the instance a cancelled, refused or timed-out load left behind.

        **With an id** (the load answered, even if the caller was cancelled) exactly that one instance is
        unloaded and nothing else: the owner may have loaded the same model while our load was in flight, and
        that instance must survive (F3). An id that was already there before our call is never unloaded, and an
        id the server no longer lists is simply gone — no second guess.

        **Without an id** (a timeout has no body; an answer that names nothing) the server's own list is the only
        truth: any instance of **this** model that was not there before the call is taken to be ours, and a
        pre-existing instance is never touched. Never raises — this runs on the way out of a failure, and a
        second error must not replace the first one."""
        try:
            if instance_id:
                if instance_id in before:
                    log.warning("text model: %s reported an instance that was already loaded before our call "
                                "(%s); it is left alone", _netloc(client.root), instance_id)
                    return
                try:
                    await client.unload_model(instance_id)
                except LmStudioError as e:
                    log.info("text model: the instance %s a lost load of %s left on %s is gone or refused (%s)",
                             instance_id, model, _netloc(client.root), e)
                else:
                    log.info("text model: unloaded %s on %s — it was created by a load that did not finish",
                             model, _netloc(client.root))
                return
            rows = await client.list_models()
            row = next((r for r in rows if r.get("key") == model), None)
            for inst in loaded_instances(row):
                if inst["id"] in before:
                    continue
                await client.unload_model(inst["id"])
                log.info("text model: unloaded %s on %s — it was created by a load that did not finish",
                         model, _netloc(client.root))
        except Exception as e:                  # the original failure is the honest one to report
            log.warning("text model: could not clean up after the %s load on %s (%s: %s)",
                        model, _netloc(client.root), type(e).__name__, e)

    @staticmethod
    async def _run_to_end(coro) -> None:
        """Await `coro` to the end even while this task is being cancelled: a cancel must never leave an
        instance of ours loaded, and the work is bounded by the client's own timeouts."""
        task = asyncio.ensure_future(coro)
        while not task.done():
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                continue                        # a second cancel changes nothing: keep waiting for the cleanup

    def _ttl_for(self, key: tuple | None) -> int | None:
        """The `ttl` for a chat request: only while the call is covered by an instance **we** loaded."""
        entry = self._resident.get(key) if key is not None else None
        return self._ttl_sec() if entry is not None and entry.get("loaded_by_us") else None

    async def begin_run(self, cfg: dict, *, task: str = "clean-up", policy: str | None = None,
                        allow: list[str] | None = None) -> dict | None:
        """#54: start one clean-up/translation run on this config — Whisper released (when the switch is on),
        the LM Studio model loaded only if it was not loaded, and the instance remembered when it is ours.

        Returns the token `end_run` needs, or None for any source other than LM Studio. A raise here means the
        run never started (the model could not be loaded), which `CleanupService._run` records as its error.
        GS-1: `task` names the run in the GPU event; `policy`/`allow` override the global setting for one caller
        (Wyoming listeners later); the token's `gpu` is the decision (None when none was taken)."""
        return await self._hold(cfg, release_whisper=True, task=task, policy=policy, allow=allow)

    async def end_run(self, token: dict | None) -> None:
        """End the scope `begin_run`/`_hold` started; the last hold unloads the instance **we** loaded.

        The unload happens **before** the hold is released and while the model's lock is still held, so a run
        starting at that moment cannot read the list, adopt our dying instance and put `ttl` on something it does
        not own (W1) — it waits, then loads a fresh one. The count always comes down, even when the caller is
        cancelled while waiting for the lock or during the unload (W2: a leaked count would mean that model is
        never unloaded again), and the unload itself is run to the end under a second cancel. It never raises:
        it is called from a `finally`, and never unloads an instance we did not create."""
        if not isinstance(token, dict) or token.get("key") is None:
            return
        key = token["key"]
        try:
            async with self._residency_lock(key):
                entry = self._resident.get(key)
                if self._scoped.get(key, 0) <= 1 and entry is not None and entry.get("loaded_by_us"):
                    # our last hold: unload first, then let go (the count is still 1 here)
                    await self._run_to_end(self._unload_quietly(key, entry.get("instance_id")))
        except asyncio.CancelledError:
            log.info("text model: the LM Studio scope for %s ended while its unload was still running", key[1])
        except Exception:
            log.warning("text model: could not release the LM Studio run scope for %s", key[1], exc_info=True)
        finally:
            self._drop_hold(key)

    def _drop_hold(self, key: tuple) -> None:
        """One hold fewer; the last one forgets the instance and whether Whisper was released for this scope."""
        left = self._scoped.get(key, 0) - 1
        if left > 0:
            self._scoped[key] = left
        else:
            self._scoped.pop(key, None)
            self._resident.pop(key, None)
            self._whisper_released.pop(key, None)
            if self.gpu_share is not None:
                self.gpu_share.release(self._claims.pop(key, None))

    # ---------------------------------------------------------------- GS-1: what GPU sharing asks of #54
    def our_instances(self) -> set[str]:
        """The LM Studio instance ids **we** loaded and still hold (never the owner's)."""
        return {e["instance_id"] for e in self._resident.values()
                if e.get("loaded_by_us") and isinstance(e.get("instance_id"), str)}

    def forget_instance(self, instance_id: str) -> None:
        """GPU sharing (or the card's Unload) took one of our instances away: the scope must not unload it again
        nor put a `ttl` on a model it no longer owns."""
        for entry in self._resident.values():
            if entry.get("instance_id") == instance_id:
                entry["loaded_by_us"] = False

    def lmstudio_base_url(self) -> str:
        """The saved LM Studio address even while another source is selected (the card's domain line)."""
        return self._urls().get("lmstudio") or DEFAULT_BASE_URL["lmstudio"]

    def gpu_policy(self) -> str | None:
        return self.gpu_share.policy() if self.gpu_share is not None else None

    def _in_flight(self, base_url: str, model):
        if self.gpu_share is None or not isinstance(model, str):
            return contextlib.nullcontext()
        return self.gpu_share.in_flight(base_url, model)

    async def _unload_quietly(self, key: tuple, instance_id: str) -> None:
        """Unload one instance of ours. A failure is logged and dropped: the run has already finished, and the
        chat requests' `ttl` is the safety net that still frees it."""
        try:
            await self._lmstudio(key[0]).unload_model(instance_id)
        except LmStudioError as e:
            log.warning("text model: could not unload %s on %s (%s); its ttl will free it",
                        key[1], _netloc(key[0]), e)
        else:
            log.info("text model: unloaded %s on %s — the run is over", key[1], _netloc(key[0]))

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
        """No request and no download: the worker's own `text_model` block, as the card sees it."""
        b = self.builtin()
        models = [{"id": m["id"], "name": m["label"], "context_tokens": None,
                   "loaded": bool(b["loaded"]) and m["id"] == b["loaded"],
                   "key": m["key"], "installed": m["installed"]} for m in b["models"]]
        return {"source": "builtin", "available": b["available"],
                "running": b["available"] and b["supported"], "cached": False,
                "models": models, "info": b if b["available"] else {},
                "band": b["band"], "detail": None if b["available"] else b["reason"],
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

    async def check_lmstudio_token(self, value) -> dict:
        """A65: does LM Studio accept this typed token? One free `GET /models` on the saved LM Studio URL with the
        draft as the Bearer token. Saves nothing, caches nothing, and the token is never logged or echoed (a
        malformed one is the 422 `TOKEN_BAD`, which never repeats it). LM Studio without authentication accepts any
        token, so `ok` means "answered with this token", not "authentication is on"."""
        token = self._check_token(value)
        if token is None:
            raise TextModelError(422, TOKEN_BAD)
        cfg = self.config()
        base_url = _normalise_base_url(self._urls().get("lmstudio") or
                                       (cfg["base_url"] if cfg["source"] == "lmstudio" else None) or
                                       DEFAULT_BASE_URL["lmstudio"])
        try:
            async with httpx.AsyncClient(transport=self.http_transport,
                                         timeout=httpx.Timeout(DETECT_TIMEOUT_SEC)) as c:
                r = await c.get(base_url + "/models", headers={"Authorization": f"Bearer {token}"})
        except httpx.HTTPError:
            return {"ok": False, "code": "unreachable",
                    "message": f"No answer from {_netloc(base_url)} — is LM Studio running?"}
        if r.status_code in (401, 403):
            return {"ok": False, "code": "refused", "message": "LM Studio refused this token."}
        if r.status_code >= 400:
            return {"ok": False, "code": "unexpected", "message": f"LM Studio answered {r.status_code}."}
        return {"ok": True, "code": "accepted", "message": "LM Studio accepted this token."}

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
        gen = self._probe_gen          # #61c W-b: the answer is cached only if no new choice came meanwhile
        headers = self._local_headers(source, base_url)
        try:
            async with httpx.AsyncClient(transport=self.http_transport,
                                         timeout=httpx.Timeout(DETECT_TIMEOUT_SEC)) as c:
                r = await c.get(base_url + "/models", headers=headers)
        except httpx.HTTPError as e:
            out = {"source": source, "available": True, "running": False, "models": [], "cached": False,
                   "detail": f"No answer from {_netloc(base_url)} — is the local server on?",
                   "error": type(e).__name__, "base_url": base_url, "fetched_at": now_iso(),
                   "source_kind": "local", **self._residency_unknown(source, cfg["model"])}
            self._store_probe(key, out, gen)
            return out
        if source == "lmstudio" and r.status_code in (401, 403):
            # #56n4: LM Studio is up but wants a token, or refused ours. The card turns the token field red.
            saved = self.token_for(base_url) is not None
            out = {"source": source, "available": True, "running": True, "models": [], "cached": False,
                   "detail": TOKEN_REFUSED if saved else TOKEN_NEEDED, "auth": "refused" if saved else "required",
                   "base_url": base_url, "fetched_at": now_iso(), "source_kind": "local",
                   **self._residency_unknown(source, cfg["model"])}
            self._store_probe(key, out, gen)
            return out
        if r.status_code >= 400:
            # A server that answers at its root but not at /v1/models is up, just not where we call it (a wrong
            # path, or something that is not an OpenAI-compatible API): say so instead of a bare "empty".
            if await self._answers_at_root(base_url, headers):
                out = {"source": source, "available": True, "running": True, "models": [], "cached": False,
                       "detail": f"{_netloc(base_url)} is running, but {base_url}/models answered "
                                 f"{r.status_code} — check the Base URL (LM Studio and Ollama serve their "
                                 f"OpenAI API under /v1).",
                       "base_url": base_url, "fetched_at": now_iso(), "source_kind": "local",
                       **self._residency_unknown(source, cfg["model"])}
            else:
                out = {"source": source, "available": True, "running": False, "models": [], "cached": False,
                       "detail": f"{_netloc(base_url)} answered {r.status_code}", "base_url": base_url,
                       "fetched_at": now_iso(), "source_kind": "local",
                       **self._residency_unknown(source, cfg["model"])}
            self._store_probe(key, out, gen)
            return out
        try:
            models = _models_from_payload(r.json())
        except ValueError:
            models = []
        out = {"source": source, "available": True, "running": True, "models": models, "cached": False, "detail": None,
               "base_url": base_url, "fetched_at": now_iso(), "source_kind": "local"}
        if source == "lmstudio":
            # #54: the two things the card cannot infer — whether this server has the `/api/v1` model API at all
            # (LM Studio < 0.4.0 answers 404 there), and whether the saved model is loaded right now. One extra
            # request, only on this probe: `GET /api/textmodel` stays request-free.
            # #61c: the same one read also completes every row (size, loaded, context) — no second request
            out["residency"], rows = await self._lmstudio(base_url).residency_with_rows(cfg["model"] or None)
            _merge_lmstudio_rows(models, rows)
        self._store_probe(key, out, gen)
        return out

    def _store_probe(self, key: tuple, out: dict, gen: int) -> None:
        """#61c W-b: cache a local probe's answer — unless update() saved a new choice while it was in flight (its
        residency would be about the old model; the next probe asks again)."""
        if gen == self._probe_gen:
            self._cache[key] = (self.clock(), out)

    def _residency_unknown(self, source: str, model: str | None) -> dict:
        """#54: the probe's `residency` when the server could not be asked at all (`null`s, never a guess) — and
        no such field for any other source. No request: the probe already has its own `detail` for a dead
        server, and a Base URL that answers somewhere else is not evidence about `/api/v1`.

        `model` is the caller's already-read saved choice for the probed source (never a second `config()` read),
        so the card is told which model the unknown state is about."""
        if source != "lmstudio":
            return {}
        return {"residency": {"supported": None, "loaded": None, "model": (model or "").strip() or None}}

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
    async def test(self, confirm_cloud: bool = False, source: str | None = None, model: str | None = None,
                   provider_id: str | None = None) -> dict:
        """POST /api/textmodel/test: one small prompt to the configured source (`source` = test that panel instead,
        without saving it); a local model that only thinks is retried once, so that can be two requests.
        The only call that costs anything, and it only happens when the owner presses Test.
        The cloud needs the same per-action confirm as a clean-up (D3) — nothing is sent to a provider without it.
        Built-in (#44) goes through the worker's `POST /text/generate` with a tiny prompt; its own model row names
        the result. `model`/`provider_id` test one pick from the shared picker without saving it (#46c)."""
        try:
            cfg = await self.run_config(source, model, provider_id)
        except TextModelError as e:
            # a model that cannot run here is a result (the card shows it), a bad request is still a 422
            if e.status == 422:
                raise
            return {"ok": False, "source": source or self.config()["source"], "model": model, "sec": 0.0,
                    "error": str(e)}
        if cfg["source"] == "cloud" and not confirm_cloud:
            raise TextModelError(409, CLOUD_TEST_CONFIRM)
        label = cfg["model_label"] or cfg["model"] or ""
        t0 = self.clock()
        try:
            # only an override is passed as a resolved config, so the saved source's call keeps its old shape
            extra = {"config": cfg} if cfg["override"] else {}
            text = await self.generate("You are a connection test. Reply with the single word OK.",
                                       "ping", max_tokens=8, timeout=TEST_TIMEOUT_SEC, **extra)
        except TextModelError as e:
            return {"ok": False, "source": cfg["source"], "model": label,
                    "sec": round(self.clock() - t0, 2), "error": str(e),
                    **({"error_detail": e.payload} if e.payload else {})}
        return {"ok": bool(text.strip()), "source": cfg["source"], "model": label,
                "sec": round(self.clock() - t0, 2),
                "error": None if text.strip() else "the model returned no text"}

    async def generate(self, system: str, user: str, max_tokens: int = 1024, timeout: float = 120.0,
                       source: str | None = None, config: dict | None = None,
                       response_format: dict | None = None, task: str | None = None) -> str:
        """One completion from the configured source (`source` = another source, used by the card's test;
        `config` = a `run_config()` resolved for one run, #46c — it is used as it is and nothing is saved).
        `max_tokens` applies to the local/built-in sources; the cloud path reuses the provider's own
        generation settings (streaming, its own cap). `response_format` (P8.1 item 4: an OpenAI
        `{"type": "json_schema", ...}`) goes to LM Studio / Ollama only; a server that answers 4xx to it gets one
        retry without it. Built-in and Cloud ignore it (the caller's prompt carries the schema).
        `task` (A64) names the caller (`cleanup`, `translate`, `edit`, `assistant`, `summaries`) so its thinking level
        applies; callers set it with `thinking_task(...)` (so the stand-ins that replace `generate()` need no new
        keyword). No task, or `auto`, sends the request exactly as before. The Built-in never thinks."""
        if not isinstance(system, str) or not isinstance(user, str):
            raise TextModelError(422, "system and user must be strings")
        cfg = config if config is not None else self.config(source)
        if cfg["source"] == "builtin":
            return await self._generate_builtin(system, user, max_tokens, timeout, cfg=config)
        level = self.thinking_level(task or _TASK.get())
        if cfg["source"] == "cloud":
            return await self._generate_cloud(system, user, cfg, level)
        return await self._generate_local(system, user, cfg, max_tokens, timeout, response_format, level)

    async def _generate_builtin(self, system, user, max_tokens, timeout, cfg=None) -> str:
        """The worker's `POST /text/generate` (#44). The saved model and switch are sent with it; a 507 keeps
        the worker's numbers (and is remembered for the card's red block), a 409 is "the GPU is busy".
        `cfg` = a per-run pick (#46c): its own model id and unload switch, already validated by `run_config`."""
        if cfg is None:
            ready, reason = self.builtin_ready()
            if not ready:
                raise TextModelError(409, reason or BUILTIN_OFFLINE)
            b = self.builtin()
            row = self.builtin_row(b)
            unload = self._builtin_settings()["unload"]
        else:
            b = self.builtin()
            row = next((m for m in b["models"] if m["id"] == cfg.get("builtin_model_id")), None)
            if not b["available"]:
                raise TextModelError(409, b["reason"] or BUILTIN_OFFLINE)
            if row is None:
                raise TextModelError(409, BUILTIN_DOWNLOAD_FIRST)
            unload = cfg.get("unload_whisper")
        if self.builtin_fn is None:
            raise TextModelError(409, "the built-in text model is not reachable")
        try:
            text = await self.builtin_fn(system, user, max_tokens, timeout,
                                         model=(row or {}).get("id"), unload_whisper=unload)
        except WorkerBusy as e:                  # the worker is transcribing: it never runs two models
            raise TextModelError(409, "The worker is transcribing right now — try the clean-up again in a minute."
                                 ) from e
        except WorkerStatusError as e:
            if e.status == 507:
                payload = _error_payload(e.body)
                message = payload.get("message") or str(e)
                self._set_builtin_error({"code": "vram_insufficient", "message": message,
                                         "need_mb": payload.get("need_mb"),
                                         "free_mb": payload.get("free_mb"),
                                         "holders": payload.get("holders")})
                raise TextModelError(507, message, payload) from e
            if e.status == 503:
                raise TextModelError(409, BUILTIN_DOWNLOAD_FIRST) from e
            raise TextModelError(502, str(e)) from e
        except WorkerError as e:
            raise TextModelError(502, str(e)) from e
        except AttributeError as e:              # a worker that has no text route at all
            raise TextModelError(409, BUILTIN_NO_BLOCK) from e
        if not isinstance(text, str) or not text.strip():
            raise TextModelError(502, "the built-in text model returned no text")
        self._set_builtin_error(None)            # it worked: the red block (if any) is over
        return text

    async def _generate_cloud(self, system, user, cfg, level: str = "auto") -> str:
        if not cfg.get("cloud_allowed", False):
            raise TextModelError(409, "Cloud clean-up is off (turn it on in System → Text model).")
        row = cfg.get("provider_row") or self.cloud_provider()
        if row is None:
            raise TextModelError(409, NO_PROVIDER)
        if cfg.get("provider_row") is not None and cfg.get("model"):
            # a per-run pick (#46c): the provider's own model, overridden for this run only
            row = {**dict(row), "model": cfg["model"]}
        try:
            text = await self.clients.generate(dict(row), system, user, session="wa-textmodel",
                                               **({"effort": level} if level != "auto" else {}))
        except ProviderNeedsKey as e:
            raise TextModelError(409, str(e)) from e
        except ProviderError as e:
            raise TextModelError(502, str(e)) from e
        if not isinstance(text, str) or not text.strip():
            raise TextModelError(502, "the model returned no text")
        return text

    async def _chat_once(self, base_url: str, headers: dict, body: dict, timeout: float) -> dict:
        """One POST to the OpenAI-compatible `/chat/completions`; the first choice's answer.

        Returns `{"content", "reasoning", "finish_reason"}`. A timeout, a dead server and an HTTP error are
        TextModelErrors with the sentences the console already shows (504 / 502). The prompt is never logged."""
        try:
            # GS-1: counted as in flight for its whole wait, so GPU sharing never unloads a model we talk to
            with self._in_flight(base_url, body.get("model")):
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
            if r.status_code in (401, 403):
                # #56n4: say where the token lives; the server's own text is not repeated (it may quote headers).
                # Review S1: only LM Studio has a token field — another server gets a plain sentence.
                lm = self._host(base_url) == self._host(self.lmstudio_base_url())
                raise TextModelError(502, f"{_netloc(base_url)} returned {r.status_code}: the server refused the "
                                          + ("request — check the LM Studio token in System → Text model." if lm
                                             else "request — it wants authentication this app doesn't send."),
                                     remote_status=r.status_code)
            raise TextModelError(502, f"{_netloc(base_url)} returned {r.status_code}"
                                      + (f": {str(detail)[:200]}" if detail else ""),
                                 remote_status=r.status_code)
        try:
            choice = r.json()["choices"][0]
            message = choice["message"]
        except (ValueError, KeyError, IndexError, TypeError) as e:
            raise TextModelError(502, f"{_netloc(base_url)} returned an unexpected answer") from e
        if not isinstance(message, dict):
            raise TextModelError(502, f"{_netloc(base_url)} returned an unexpected answer")
        # `reasoning` is what some Ollama builds call the same thing (LM Studio: `reasoning_content`)
        return {"content": message.get("content"),
                "reasoning": message.get("reasoning_content") or message.get("reasoning"),
                "finish_reason": choice.get("finish_reason")}

    async def _retry_without_reasoning(self, base_url: str, headers: dict, body: dict, timeout: float,
                                       model: str) -> str | None:
        """Ask the same server again with reasoning switched off (LM Studio's `reasoning_effort`), which makes
        a thinking model answer instead of thinking until it runs out of tokens.

        The field is sent **only** here: a server that does not know it must never see the first request fail
        on it. Only a **4xx** is swallowed (that server refuses the field, so the first attempt's problem is
        still the honest one); a timeout or a connection failure is re-raised with its own sentence, because
        "turn thinking off" would hide what really went wrong. The retry reuses the caller's timeout, capped
        (#44 batches allow 300 s; one call must not wait twice that)."""
        retry_timeout = min(timeout, RETRY_TIMEOUT_MAX_SEC)
        try:
            again = await self._chat_once(base_url, headers,
                                          {**body, "reasoning_effort": REASONING_EFFORT_OFF}, retry_timeout)
        except TextModelError as e:
            if e.remote_status is None or not 400 <= e.remote_status < 500:
                raise
            # the host and the status only: a server's error body may quote the request
            log.warning("text model %s: %s answered %d to the retry without reasoning",
                        model, _netloc(base_url), e.remote_status)
            return None
        content = again["content"]
        return content if isinstance(content, str) and content.strip() else None

    @staticmethod
    def _no_answer_sentence(source: str, model: str, reasoning) -> str:
        """The failure a reasoning-only (or token-starved) answer gets: what happened, on which server, and
        the two fixes — never the request or the transcript."""
        where = LABELS.get(source, "the local server")
        if isinstance(reasoning, str) and reasoning.strip():
            return (f"{model} returned only reasoning text and no answer. Turn thinking off in {where} "
                    f"(or pick a model that answers without reasoning) and try again.")
        return (f"{model} ran out of room before it wrote an answer (the reply hit the token limit). "
                f"Try again, or pick a model that answers more briefly.")

    async def _chat_first(self, base_url, headers, body, timeout, model, who, sent_level: bool,
                          plain_tokens: int | None = None) -> dict:
        """The first request. A refusal of an optional field (400 / 404 / 415 / 422 — never a 401 / 403 / 429 / 5xx,
        which another request would not fix) is answered by asking again without one of them, **one removal at a
        time**, so the thing that made it succeed is the thing remembered (A64): the thinking level is remembered as
        unsupported (for this source + model, until a restart, one log line) only when a retry that dropped it — and
        kept `response_format` — succeeded. A genuine 400 (a bad model, a bad body) fails every attempt and marks
        nothing. Dropping the level also puts back the normal token budget (`plain_tokens`: `high` had doubled it)."""
        level = sent_level and "reasoning_effort" in body
        rf = "response_format" in body
        try:
            return await self._chat_noted(base_url, headers, body, timeout, model, who, level)
        except TextModelError as e:
            if e.remote_status not in THINKING_REFUSED_STATUS or not (level or rf):
                raise
            first = e
        attempts = []
        if level:
            attempts.append(("level", {k: v for k, v in body.items() if k != "reasoning_effort"}))
        if rf:
            attempts.append(("rf", {k: v for k, v in body.items() if k != "response_format"}))
        if level and rf:
            attempts.append(("both", {k: v for k, v in body.items() if k not in ("reasoning_effort", "response_format")}))
        err = first
        for what, trial in attempts:
            if what != "rf" and plain_tokens is not None:
                trial["max_tokens"] = max(1, int(plain_tokens))
            try:
                out = await self._chat_once(base_url, headers, trial, timeout)
            except TextModelError as e2:
                if e2.remote_status not in THINKING_REFUSED_STATUS:
                    raise
                err = e2
                continue
            if what in ("level", "both"):
                log.info("text model %s: %s refused the thinking level (%d); answered without it", model,
                         _netloc(base_url), first.remote_status)
                self._thinking_refused.add((who, model))
            elif what == "rf":
                log.info("text model %s: %s refused response_format (%d); answered without it", model,
                         _netloc(base_url), first.remote_status)
                if level:
                    self._thinking_ok.add((who, model))
            body.clear()
            body.update(trial)
            return out
        raise err

    async def _chat_noted(self, base_url, headers, body, timeout, model, who, level: bool) -> dict:
        out = await self._chat_once(base_url, headers, body, timeout)
        if level:
            self._thinking_ok.add((who, model))
        return out

    async def _generate_local(self, system, user, cfg, max_tokens, timeout, response_format=None,
                              level: str = "auto") -> str:
        """One completion from LM Studio/Ollama. A 200 with empty `content` is not trusted straight away: a
        thinking model puts its whole answer in `reasoning_content` and stops on the token limit (measured
        with LM Studio's `qwen3.5-2b`), so the request is retried once with reasoning off before it fails.

        #54: for LM Studio, a call made **outside** a clean-up run (the card's Test, `/v1/text/translate`, a
        document) holds the model for itself — load if needed, call, unload — so nothing we loaded is left
        behind. Inside a run the scope is already held by `begin_run`, which is why the batches never load or
        unload again; `ttl` rides on our own requests either way."""
        model = cfg["model"]
        if not model:
            raise TextModelError(409, NO_MODEL)
        base_url = _normalise_base_url(cfg["base_url"] or DEFAULT_BASE_URL[cfg["source"]])
        headers = self._local_headers(cfg["source"], base_url)
        key = self._residency_key(cfg)
        token = None
        if key is not None and not self._scoped.get(key):
            token = await self._hold(cfg, release_whisper=False)
        try:
            who = cfg["source"]
            send_level = level != "auto" and (who, model) not in self._thinking_refused
            plain_tokens = int(max_tokens)
            if send_level and level == "high":    # reasoning tokens count against the budget: room for both
                max_tokens = int(max_tokens) * HIGH_TOKEN_FACTOR
            body = {"model": model, "messages": [{"role": "system", "content": system},
                                                 {"role": "user", "content": user}],
                    "max_tokens": max(1, int(max_tokens)), "temperature": 0, "stream": False}
            ttl = self._ttl_for(key)
            if ttl:                               # only while the instance in memory is the one we loaded
                body["ttl"] = ttl
            if response_format:
                body["response_format"] = response_format
            if send_level:
                body["reasoning_effort"] = REASONING_EFFORT_OFF if level == "off" else level
            first = await self._chat_first(base_url, headers, body, timeout, model, who, send_level, plain_tokens)
            text = first["content"]
            if isinstance(text, str) and text.strip():
                return text
            reasoning = first["reasoning"]
            thought_only = isinstance(reasoning, str) and bool(reasoning.strip())
            starved = first["finish_reason"] == "length"
            if not (thought_only or starved):     # empty for some other reason: no retry will help
                raise TextModelError(502, "the model returned no text")
            text = await self._retry_without_reasoning(base_url, headers, body, timeout, model)
            if text is not None:
                log.info("text model %s: answered only on the retry without reasoning", model)
                return text
            raise TextModelError(502, self._no_answer_sentence(cfg["source"], model, reasoning))
        finally:
            if token is not None:
                await self.end_run(token)
