"""Cloud speech-to-text (P6, docs/plans/CLOUD-PLAN.md): Groq and OpenAI as a worker.

`CloudSTTWorker` is an `OpenAICompatWorker` that keeps the `TranscriptionWorker` contract but never probes the
network on a status poll, re-encodes each chunk (FLAC / MP3, never WAV), keeps every request under the provider's
upload limit, and handles 429/5xx/auth/quota itself (plan 3.7). Audio only reaches this client when the owner
picked a cloud worker; no log line, error or status carries transcript text, prompt text or a key.
Every provider number is from the 22 Oct 2026 docs fetch (HANDOFF "P3.6 adapter spec") and marked `verify`."""
import asyncio
import hashlib
import json
import logging
import math
import os
import re
from collections import OrderedDict
from contextlib import suppress
import time
from typing import Awaitable, Callable
from urllib.parse import urlparse

import httpx

from .audio import SAMPLE_RATE
from .chunking import quiet_cuts
from .worker_client import (OpenAICompatWorker, WorkerBusy, WorkerError, WorkerOffline, _lang_code)

log = logging.getLogger(__name__)

MAX_REQUEST_BYTES = 24_000_000           # providers say 25 MB; a decimal 24 MB keeps a margin for the framing
PIECE_SEC = 30                           # models without segment timestamps: one request per ~30 s piece
MAX_SPLIT_DEPTH = 4                      # size halvings per request before giving up
SEARCH_MARGIN_SEC = 8                    # quiet-cut search (+-3 s) and tail merge can lengthen a piece
RETRY_AFTER_CAP = 3600.0                 # never wait or park a job longer than this on a provider's word
RETRY_AFTER_MAX = 60.0                   # a 429 wait up to this is slept inside the call, longer is requeued
RATE_RETRIES = 5
BACKOFF = (2.0, 4.0, 8.0)                # 5xx / connect / read timeout: 3 retries
OUTAGE_FAIL_SEC = 600.0                  # failing this long in a row -> CloudUnavailable (job fails)
OFFLINE_SHOW_SEC = 60.0                  # status `offline` while the last failure is this recent
PROMPT_MAX_CHARS = 550                   # vocabulary.build_prompt's budget, about 224 tokens
# Worst-case encoded bytes per second, used only to plan how many requests a chunk needs (the real size is
# checked after encoding and the piece is halved if it is still too big).
EST_BYTES_PER_SEC = {"flac": 20_000, "mp3": 6_000}

PROVIDERS: dict[str, dict] = {
    "groq": {"label": "Groq", "base_url": "https://api.groq.com/openai/v1", "host": "api.groq.com",
             "max_upload_mb": 25, "format": "flac", "region": "US"},     # 25 MB free tier, 100 MB dev (verify)
    "openai": {"label": "OpenAI", "base_url": "https://api.openai.com/v1", "host": "api.openai.com",
               "max_upload_mb": 25, "format": "mp3", "region": "US"},   # (verify)
}
HOSTS = {p["host"] for p in PROVIDERS.values()}

# segments: verbose_json with segment timestamps. translate/prompt: parameter support. max_sec: longest audio per
# request (None = only the size limit). min_billed_sec: provider's per-request minimum. All verify.
CATALOGUE: dict[tuple[str, str], dict] = {
    ("groq", "whisper-large-v3-turbo"): {"segments": True, "translate": False, "prompt": True, "max_sec": None,
                                         "usd_per_hour": 0.04, "min_billed_sec": 10},
    ("groq", "whisper-large-v3"): {"segments": True, "translate": True, "prompt": True, "max_sec": None,
                                   "usd_per_hour": 0.111, "min_billed_sec": 10},
    ("openai", "whisper-1"): {"segments": True, "translate": True, "prompt": True, "max_sec": None,
                              "usd_per_hour": 0.36, "min_billed_sec": 0, "deprecated": True},   # sunset 2027-02-26
    ("openai", "gpt-4o-transcribe"): {"segments": False, "translate": False, "prompt": True, "max_sec": 1400,
                                      "usd_per_hour": 0.36, "min_billed_sec": 0},               # 1400 s (verify)
    ("openai", "gpt-4o-mini-transcribe"): {"segments": False, "translate": False, "prompt": True, "max_sec": 1400,
                                           "usd_per_hour": 0.18, "min_billed_sec": 0},
}
# A model not in the catalogue (free text) is treated like the gpt-4o family: json only, approximate timestamps.
UNKNOWN_MODEL = {"segments": False, "translate": False, "prompt": True, "max_sec": 1400, "usd_per_hour": None,
                 "min_billed_sec": 0}


class CloudAuthError(WorkerError):
    """The provider rejected the API key (401/403): the job fails, it is never requeued."""


class CloudNoKey(CloudAuthError):
    """The worker has no API key at all (cleared): the job fails with code `cloud_no_key`."""


class CloudQuotaError(WorkerError):
    """The account has no credit or quota (OpenAI `insufficient_quota`): the job fails."""


class CloudUnavailable(WorkerError):
    """The provider has been failing for more than OUTAGE_FAIL_SEC in a row: the job fails."""


class CloudNotApplicable(WorkerError):
    """A local-worker operation (models, idle, downloads, text, TTS) that a cloud worker does not have."""


class CloudRateLimited(WorkerBusy):
    """A 429 whose wait is too long to sleep: the job is requeued; `until` is the epoch time it may resume."""

    def __init__(self, message: str, until: float | None = None):
        super().__init__(message)
        self.until = until


def is_cloud(row) -> bool:
    """A worker row that sends audio to a provider: kind `cloud`, or an `openai_compatible` row somebody added by
    hand whose host is a known cloud host (so it gets the same privacy guards)."""
    if not row:
        return False
    row = row if isinstance(row, dict) else dict(row)      # a sqlite3.Row too
    if row.get("kind") == "cloud":
        return True
    if row.get("kind") == "openai_compatible":
        return (urlparse(str(row.get("url") or "")).hostname or "").lower().rstrip(".") in HOSTS
    return False


def capability(provider: str, model: str) -> dict:
    return CATALOGUE.get((provider, model), UNKNOWN_MODEL)


def estimate_usd(provider: str, model: str, audio_sec: float) -> float | None:
    """Estimated cost of one request of `audio_sec` seconds (the provider's per-request minimum applies); None for
    a model without a known price."""
    cap = capability(provider, model)
    if cap["usd_per_hour"] is None:
        return None
    return round(cap["usd_per_hour"] * max(audio_sec, cap["min_billed_sec"]) / 3600, 6)


def plan_requests(provider: str, model: str, pcm_path: str, start_byte: int, length: int) -> list[tuple[int, int]]:
    """`(start_sample, end_sample)` pieces (absolute in the PCM file) for the chunk at `start_byte`..+`length`.
    One piece when it fits; otherwise cut at quiet points: ~30 s pieces for a model without segment timestamps,
    else pieces under the model's max duration and the estimated upload limit."""
    sa, sb = start_byte // 4, (start_byte + length) // 4
    cap = capability(provider, model)
    if not cap["segments"]:
        piece = PIECE_SEC
    else:
        fmt = PROVIDERS[provider]["format"] if provider in PROVIDERS else "flac"
        piece = MAX_REQUEST_BYTES / EST_BYTES_PER_SEC[fmt]
        if cap["max_sec"]:
            piece = min(piece, cap["max_sec"])
        piece -= SEARCH_MARGIN_SEC          # a quiet cut can move a boundary, so leave room under the limits
    if sb - sa <= piece * SAMPLE_RATE:
        return [(sa, sb)]
    cuts = quiet_cuts(pcm_path, sa, sb, piece)
    return list(zip(cuts, cuts[1:]))


def _read_pcm(pcm_path: str, sa: int, sb: int) -> bytes:
    with open(pcm_path, "rb") as f:
        f.seek(sa * 4)
        return f.read((sb - sa) * 4)


async def encode(pcm_path: str, sa: int, sb: int, fmt: str) -> bytes:
    """float32 16 kHz mono PCM samples [sa, sb) -> FLAC (16-bit) or MP3 (mono 48 kbps) bytes, via ffmpeg."""
    if fmt not in ("flac", "mp3"):
        raise ValueError(f"unsupported cloud format: {fmt}")
    raw = await asyncio.to_thread(_read_pcm, pcm_path, sa, sb)
    out_args = (["-c:a", "flac", "-sample_fmt", "s16", "-f", "flac"] if fmt == "flac" else
                ["-c:a", "libmp3lame", "-b:a", "48k", "-f", "mp3"])
    proc = await asyncio.create_subprocess_exec(
        "ffmpeg", "-nostdin", "-hide_banner", "-v", "error", "-f", "f32le", "-ar", str(SAMPLE_RATE), "-ac", "1",
        "-i", "pipe:0", "-ac", "1", *out_args, "pipe:1",
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    try:
        out, err = await proc.communicate(raw)
    except BaseException:           # cancelled (or failed) mid-encode: never leave ffmpeg running
        with suppress(ProcessLookupError):
            proc.kill()
        await asyncio.shield(proc.wait())      # the reaping finishes even if we are cancelled again
        raise
    if proc.returncode != 0 or not out:
        raise WorkerError(f"could not encode the chunk as {fmt.upper()}: " + err.decode(errors="replace")[-200:])
    return out


def sanitise_prompt(provider: str, model: str, prompt: str) -> str:
    """Drop `<`, `>` and line breaks (some providers reject them) and trim to the token budget at a word."""
    if not prompt or not capability(provider, model)["prompt"]:
        return ""
    text = re.sub(r"\s+", " ", re.sub(r"[<>]", " ", prompt)).strip()
    if len(text) > PROMPT_MAX_CHARS:
        text = text[:PROMPT_MAX_CHARS].rsplit(" ", 1)[0] if " " in text[:PROMPT_MAX_CHARS] else text[:PROMPT_MAX_CHARS]
    return text


_KEY_RE = re.compile(r"(?:sk|gsk)[-_][A-Za-z0-9_\-*.]{4,}")
_BEARER_RE = re.compile(r"(?i)\bbearer\s+[A-Za-z0-9_\-.=]{8,}")


def _redact(text: str, *secrets: str | None, limit: int = 300) -> str:
    """Strip API keys (`sk-…`, `gsk_…`, bearer tokens and any exact secret given) and truncate."""
    out = _BEARER_RE.sub("[redacted-key]", _KEY_RE.sub("[redacted-key]", str(text)))
    for s in secrets:
        if s and len(s) >= 6:
            out = out.replace(s, "[redacted-key]")
    return out[:limit]


def _num(v) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None


_DUR_RE = re.compile(r"(\d+(?:\.\d+)?)(ms|h|m|s)")
_DUR_UNIT = {"ms": 0.001, "s": 1.0, "m": 60.0, "h": 3600.0}


def _parse_duration(value: str) -> float | None:
    """`7`, `7.5`, `2m59.56s`, `120ms` -> seconds."""
    v = (value or "").strip()
    try:
        return float(v)
    except ValueError:
        parts = _DUR_RE.findall(v)
        return sum(float(n) * _DUR_UNIT[u] for n, u in parts) if parts else None


def _retry_after(r: httpx.Response) -> float | None:
    """Seconds to wait from `retry-after` (Groq, OpenAI) or the `x-ratelimit-reset-*` headers."""
    wait = _parse_duration(r.headers.get("retry-after", ""))
    if wait is not None and math.isfinite(wait):
        return min(RETRY_AFTER_CAP, max(1.0, wait))
    resets = [_parse_duration(r.headers.get(h, "")) for h in ("x-ratelimit-reset-requests",
                                                              "x-ratelimit-reset-tokens")]
    resets = [x for x in resets if x is not None and math.isfinite(x)]
    return min(RETRY_AFTER_CAP, max(1.0, max(resets))) if resets else None


class CloudStatus:
    """What the last Test or job said about a provider, so a status poll never makes a network call (plan 3.6).
    One per worker row (`status_for`); `clock` is injectable for tests."""

    def __init__(self, clock: Callable[[], float] = time.time):
        self.clock = clock
        self.last_test_at: float | None = None
        self.last_test_ok: bool | None = None
        self.last_error: str | None = None
        self.last_ok_at: float | None = None
        self.auth_failed = False
        self.rate_limited_until: float | None = None
        self.failing_since: float | None = None
        self.last_failure_at: float | None = None

    def reset(self) -> None:
        """The key or model changed: forget what was learned about the old one."""
        self.__init__(self.clock)

    def mark_test(self, ok: bool, error: str | None = None) -> None:
        self.last_test_at, self.last_test_ok, self.last_error = self.clock(), ok, None if ok else error
        if ok:
            self.auth_failed = False
            self.rate_limited_until = None

    def mark_ok(self) -> None:
        self.last_ok_at, self.auth_failed, self.last_error = self.clock(), False, None
        self.rate_limited_until = self.failing_since = None

    def mark_piece_ok(self) -> None:
        """One request of a job went through: the key works (the UI's "untested" needs neither this nor a Test)."""
        self.last_ok_at = self.clock()

    def mark_reachable(self) -> None:
        self.failing_since = None

    def mark_auth_failed(self, error: str) -> None:
        self.auth_failed, self.last_error = True, error

    def mark_rate_limited(self, until: float) -> None:
        self.rate_limited_until = until

    def mark_failure(self) -> None:
        now = self.clock()
        self.failing_since = self.failing_since if self.failing_since is not None else now
        self.last_failure_at = now

    def failing_for(self) -> float:
        return 0.0 if self.failing_since is None else self.clock() - self.failing_since

    def state(self, has_key: bool = True) -> str:
        """no_key | auth_failed | rate_limited | offline | untested | ready."""
        now = self.clock()
        if not has_key:
            return "no_key"
        if self.auth_failed:
            return "auth_failed"
        if self.rate_limited_until is not None and self.rate_limited_until > now:
            return "rate_limited"
        if self.failing_since is not None and self.last_failure_at is not None \
                and now - self.last_failure_at <= OFFLINE_SHOW_SEC:
            return "offline"
        return "ready" if (self.last_ok_at or self.last_test_ok) else "untested"

    def to_dict(self, has_key: bool = True) -> dict:
        return {"state": self.state(has_key), "last_test_at": self.last_test_at, "last_test_ok": self.last_test_ok,
                "last_error": self.last_error, "rate_limited_until": self.rate_limited_until}


# Finished requests of a chunk that was cut short (a long 429, an outage, a later piece failing): a resumed job reuses
# them instead of sending (and being billed for) the same audio twice. In memory only, per (provider, key, audio file,
# sample range, request fields), 24 h and a size cap; `forget_pieces(pcm_path)` drops a job's when it ends.
PIECE_TTL_SEC = 24 * 3600
PIECE_CACHE_MAX = 200
PIECE_CACHE_MAX_BYTES = 8 * 1024 * 1024          # of stored answer text (a transcript is held in memory meanwhile)
_PIECES: "OrderedDict[tuple, tuple[float, dict, int]]" = OrderedDict()
_PIECE_BYTES = 0


def _piece_get(key: tuple) -> dict | None:
    hit = _PIECES.get(key)
    if hit is None:
        return None
    if time.monotonic() - hit[0] > PIECE_TTL_SEC:
        _piece_drop(key)
        return None
    return hit[1]


def _piece_drop(key: tuple) -> None:
    global _PIECE_BYTES
    hit = _PIECES.pop(key, None)
    if hit is not None:
        _PIECE_BYTES -= hit[2]


def _piece_put(key: tuple, body: dict) -> None:
    """Store a finished request: expired entries go first, then the oldest while over the count or text bound."""
    global _PIECE_BYTES
    now = time.monotonic()
    for k in [k for k, v in _PIECES.items() if now - v[0] > PIECE_TTL_SEC]:
        _piece_drop(k)
    _piece_drop(key)
    size = len(json.dumps(body, ensure_ascii=False))
    _PIECES[key] = (now, body, size)
    _PIECE_BYTES += size
    while len(_PIECES) > 1 and (len(_PIECES) > PIECE_CACHE_MAX or _PIECE_BYTES > PIECE_CACHE_MAX_BYTES):
        _piece_drop(next(iter(_PIECES)))


def forget_pieces(pcm_path: str | None = None) -> None:
    """Drop the cached request results of one audio file (its job ended), or all of them."""
    for k in [k for k in _PIECES if pcm_path is None or k[2] == pcm_path]:
        _piece_drop(k)


_STATUS: dict[str, CloudStatus] = {}


def status_for(key: str) -> CloudStatus:
    """The shared status of one worker row (the pool builds a new client per call; the status outlives it)."""
    return _STATUS.setdefault(key, CloudStatus())


def forget_status(key: str) -> None:
    _STATUS.pop(key, None)


class CloudSTTWorker(OpenAICompatWorker):
    """Groq / OpenAI speech-to-text as a worker (one row = provider + model)."""

    def __init__(self, provider: str, token: str | None, model: str | None, *, status: CloudStatus | None = None,
                 tmp_dir: str | None = None, transport: httpx.AsyncBaseTransport | None = None,
                 sleep: Callable[[float], Awaitable[None]] = asyncio.sleep):
        if provider not in PROVIDERS:
            raise ValueError(f"unknown cloud provider: {provider}")
        self.provider = provider
        self.info = PROVIDERS[provider]
        self.label = self.info["label"]
        self._token = token or ""
        self._sleep = sleep
        self.status = status or CloudStatus()
        super().__init__(self.info["base_url"], token, model, tmp_dir=tmp_dir, transport=transport)

    # --- HTTP plumbing -------------------------------------------------------------------------------------
    async def _send(self, method: str, url: str, *, auth: bool = True, **kw) -> httpx.Response:
        # Only api.<provider> is ever called: the key is on the client, so a stray call elsewhere would leak it.
        if (urlparse(url).hostname or "") != self.info["host"]:
            raise CloudNotApplicable(f"{self.label}: refusing a call outside {self.info['host']}")
        try:
            r = await super()._send(method, url, auth=False, **kw)     # the base raises only on 401 this way
        except WorkerOffline as e:
            raise WorkerOffline(_redact(str(e), self._token)) from None
        except WorkerError as e:
            raise self._auth_error() from e
        if r.status_code == 403 and self._key_related(r):
            raise self._auth_error()
        return r                      # any other 403 is an error answer the caller words generically

    def _auth_error(self) -> CloudAuthError:
        msg = f"{self.label} rejected the API key: update it in System > Workers"
        self.status.mark_auth_failed(msg)
        return CloudAuthError(msg)

    def _key_related(self, r: httpx.Response) -> bool:
        raw = self._raw_error(r)
        if _KEY_RE.search(raw) or (self._token and self._token in raw):     # the body echoes a key
            return True
        text = (self._error_code(r) + " " + raw).lower()
        # key/auth wording only: a model or project permission 403 is a generic refusal, not a bad key
        return any(w in text for w in ("invalid_api_key", "api key", "api_key", "invalid authentication",
                                       "unauthorized"))

    @staticmethod
    def _raw_error(r: httpx.Response) -> str:
        """The provider's error message, whole (the base `_error` truncates, which could cut a key in half)."""
        try:
            body = r.json()
            err = body.get("error", body) if isinstance(body, dict) else body
            msg = err.get("message") if isinstance(err, dict) else err
            return str(msg or body)
        except ValueError:
            return r.text

    def _error(self, r: httpx.Response) -> str:       # type: ignore[override]
        return _redact(self._raw_error(r), self._token)         # redact first, then truncate

    def _error_code(self, r: httpx.Response) -> str:
        try:
            err = r.json().get("error", {})
            return str(err.get("code") or err.get("type") or "").lower() if isinstance(err, dict) else ""
        except (ValueError, AttributeError):
            return ""

    # --- status without network -----------------------------------------------------------------------------
    def cloud_status(self) -> dict:
        return self.status.to_dict(bool(self._token))

    async def probe(self, fresh: bool = False) -> dict:
        """No network: the answer comes from the key and the last Test or job (plan 3.6)."""
        return {"models": [self.model], "device": None, "backend": "cloud", "models_capable": False,
                "cloud": self.cloud_status()}

    async def health(self, fresh: bool = False) -> dict:
        c = self.cloud_status()
        return {"online": c["state"] in ("ready", "untested", "rate_limited"), "backend": "cloud",
                "model_present": True, "model_loaded": None, "busy": c["state"] == "rate_limited",
                "device": self.label, "runtime": f"{self.label} cloud", "model": self.model,
                "model_id": self.model, "loaded_model": None, "model_path": self.base_url, "dtype": "",
                "active_mem_bytes": 0, "peak_mem_bytes": 0, "total_mem_bytes": 0, "idle_unload_min": None,
                "last_used_at": None, "uptime_sec": 0, "models": None, "loaded_models": [], "models_root": None,
                "download": None, "cloud": c}

    async def models(self) -> list[str]:
        return [m for (p, m) in CATALOGUE if p == self.provider]

    async def test(self) -> dict:
        """`GET {base}/models` with the key: free on both providers (verify). {ok, latency_ms, models, device,
        error?}; never raises a WorkerError, and updates the status."""
        t0 = time.monotonic()
        out: dict = {"ok": False, "device": self.label, "models": None}
        if not self._token:
            out["error"] = "no API key"
            self.status.mark_test(False, out["error"])
        else:
            try:
                r = await self._send("GET", f"{self.base_url}/models", timeout=10.0)
                if r.status_code >= 400:
                    raise WorkerError(f"{self.label} answered {r.status_code}: {self._error(r)}")
                ids = [m.get("id") for m in (r.json().get("data") or []) if isinstance(m, dict)]
                out["models"] = sorted(i for i in ids if isinstance(i, str) and ("whisper" in i or "transcribe" in i))
                out["ok"] = self.model in ids
                if not out["ok"]:
                    out["error"] = f"model_not_found: {self.model} is not available to this key"
            except (WorkerError, ValueError, AttributeError) as e:
                out["error"] = _redact(str(e), self._token)
            self.status.mark_test(out["ok"], out.get("error"))
        out["latency_ms"] = round((time.monotonic() - t0) * 1000)
        return out

    async def detect(self, pcm_path: str, start_byte: int, length: int, model: str | None = None) -> dict:
        """No app-side detection on a cloud worker (extra paid calls, plan F9): the provider detects per request."""
        return {"language": None, "probability": None, "probs": {}}

    # --- transcription ---------------------------------------------------------------------------------------
    async def _post(self, data: dict, files: dict, piece_sec: float) -> httpx.Response:
        """POST one request with the 429 / 5xx / timeout rules (plan 3.7). Returns a non-retryable response."""
        timeout = httpx.Timeout(connect=10.0, write=120.0, read=60.0 + 0.5 * piece_sec, pool=10.0)
        failures = waits = 0
        while True:
            try:
                r = await self._send("POST", f"{self.base_url}/audio/transcriptions", data=data, files=files,
                                     timeout=timeout)
                problem = f"HTTP {r.status_code}" if r.status_code >= 500 else None
            except WorkerOffline as e:
                r, problem = None, str(e)
            if r is not None and r.status_code == 429:
                self.status.mark_reachable()
                if self._error_code(r) == "insufficient_quota":
                    raise CloudQuotaError(f"{self.label} account has no credit or quota left: check billing")
                wait = _retry_after(r)
                wait = 5.0 if wait is None else wait
                if wait > RETRY_AFTER_MAX or waits >= RATE_RETRIES:
                    until = self.status.clock() + wait
                    self.status.mark_rate_limited(until)
                    raise CloudRateLimited(f"{self.label} rate limit, resumes in ~{int(wait)} s", until)
                waits += 1
                log.info("cloud stt %s: rate limited, waiting %.1fs (%d/%d)", self.provider, wait, waits,
                         RATE_RETRIES)
                await self._sleep(wait)
                continue
            if problem is None:
                self.status.mark_reachable()
                return r
            self.status.mark_failure()
            if self.status.failing_for() > OUTAGE_FAIL_SEC:
                raise CloudUnavailable(f"{self.label} has been unreachable for over {int(OUTAGE_FAIL_SEC // 60)} min")
            if failures >= len(BACKOFF):
                raise WorkerOffline(f"{self.label} is unavailable ({problem})")
            log.info("cloud stt %s: %s, retry %d in %.0fs", self.provider, problem, failures + 1, BACKOFF[failures])
            await self._sleep(BACKOFF[failures])
            failures += 1

    def _form(self, model: str, cap: dict, language: str | None, prompt: str) -> dict:
        data: dict = {"model": model, "response_format": "verbose_json" if cap["segments"] else "json"}
        if cap["segments"]:
            data["timestamp_granularities[]"] = ["segment"]
        if language:
            data["language"] = language
        clean = sanitise_prompt(self.provider, model, prompt)
        if clean:
            data["prompt"] = clean
        return data

    def _piece_key(self, pcm_path: str, a: int, b: int, data: dict) -> tuple:
        who = hashlib.sha256(self._token.encode()).hexdigest()[:16]
        return (self.provider + ":" + who, json.dumps(data, sort_keys=True), pcm_path, a, b,
                os.path.getsize(pcm_path))         # a re-decoded (different) file never reuses an old answer

    async def _piece(self, pcm_path: str, a: int, b: int, data: dict, cap: dict, acc: dict, depth: int = 0,
                     split_413: bool = True) -> list[tuple[int, int, dict]]:
        """Send [a, b): `[(a, b, body)]`, counting what was really sent into `acc`. A request that already finished
        in an earlier, interrupted run is reused (not sent or counted again). A piece that is still over the size
        limit after encoding, or that the provider answers 413 to, is halved at a quiet point (once per 413)."""
        key = self._piece_key(pcm_path, a, b, data)
        if (cached := _piece_get(key)) is not None:
            return [(a, b, cached)]
        fmt = self.info["format"]
        audio = await encode(pcm_path, a, b, fmt)
        sec = (b - a) / SAMPLE_RATE
        if len(audio) > MAX_REQUEST_BYTES:
            return await self._halve(pcm_path, a, b, data, cap, acc, depth, split_413, f"{len(audio)} bytes")
        files = {"file": (f"chunk.{fmt}", audio, "audio/flac" if fmt == "flac" else "audio/mpeg")}
        r = await self._post(data, files, sec)
        log.info("cloud stt %s %s: %.1fs, %d bytes, HTTP %d", self.provider, data["model"], sec, len(audio),
                 r.status_code)
        if r.status_code == 413 and split_413:
            return await self._halve(pcm_path, a, b, data, cap, acc, depth, False, "413")
        if r.status_code == 403:
            raise WorkerError(f"{self.label} refused the request (403): {self._error(r)}")
        if r.status_code >= 300:
            raise WorkerError(f"{self.label} returned {r.status_code}: {self._error(r)}")
        try:
            body = r.json()
        except ValueError:
            body = None
        if not isinstance(body, dict):
            raise WorkerError(f"{self.label} sent an unreadable answer (HTTP {r.status_code})")
        self.status.mark_piece_ok()
        acc["requests"] += 1
        acc["sent_sec"] += sec
        acc["usd"] += (cap["usd_per_hour"] or 0.0) * self._billed(body, sec, cap) / 3600
        _piece_put(key, body)
        return [(a, b, body)]

    async def _halve(self, pcm_path, a, b, data, cap, acc, depth, split_413, why) -> list:
        if depth >= MAX_SPLIT_DEPTH or (b - a) < 4 * SAMPLE_RATE:
            raise WorkerError(f"{self.label} request is too large even after splitting ({why})")
        half = (b - a) / 2 / SAMPLE_RATE
        cuts = await asyncio.to_thread(quiet_cuts, pcm_path, a, b, half, min(3.0, half / 4))
        if len(cuts) < 3:                       # nothing to search: cut in the middle
            cuts = [a, (a + b) // 2, b]
        out: list = []
        for x, y in zip(cuts, cuts[1:]):
            out += await self._piece(pcm_path, x, y, data, cap, acc, depth + 1, split_413)
        return out

    @staticmethod
    def _billed(body: dict, sec: float, cap: dict) -> float:
        usage = body.get("usage")
        if isinstance(usage, dict) and usage.get("type") == "duration" \
                and isinstance(usage.get("seconds"), (int, float)):     # (verify)
            sec = float(usage["seconds"])
        return max(sec, float(cap["min_billed_sec"]))

    @staticmethod
    def _segments(body: dict, a: int, b: int, offset: float, cap: dict) -> list[dict]:
        """The piece's segments relative to the chunk. A model without segment timestamps gives its whole text as
        one segment spanning the piece (approximate timestamps)."""
        segs = body.get("segments") if cap["segments"] else None
        if isinstance(segs, list) and segs:
            out = []
            for s in segs:
                if not isinstance(s, dict) or not isinstance(s.get("text"), str) or not s["text"].strip():
                    continue
                start, end = _num(s.get("start")), _num(s.get("end"))
                if start is None or end is None:        # a segment without usable times is skipped
                    continue
                seg = {"start": round(offset + start, 3), "end": round(offset + end, 3), "text": s["text"].strip()}
                nsp = _num(s.get("no_speech_prob"))
                if nsp is not None:
                    seg["no_speech_prob"] = nsp
                out.append(seg)
            return out
        text = body.get("text")
        text = text.strip() if isinstance(text, str) else ""
        return [{"start": round(offset, 3), "end": round(offset + (b - a) / SAMPLE_RATE, 3), "text": text}] \
            if text else []

    async def transcribe(self, pcm_path: str, language: str | None, prompt: str, audio_sec: float,
                         start_byte: int = 0, length: int | None = None, model: str | None = None,
                         task: str = "transcribe", words: bool = False) -> dict:
        # `words` is accepted and ignored: Groq / OpenAI stay on the S1 proportional cut (no paid word-time calls)
        if task == "translate":
            raise WorkerError("translate runs locally: it is not available on a cloud worker")
        if not self._token:
            raise CloudNoKey(f"{self.label} has no API key: add one in System > Workers")
        model = model or self.model
        cap = capability(self.provider, model)
        length = (os.path.getsize(pcm_path) - start_byte) if length is None else length
        chunk_a = start_byte // 4
        data = self._form(model, cap, language, prompt)
        t0 = time.monotonic()
        segments: list[dict] = []
        langs: dict[str, float] = {}
        acc = {"requests": 0, "sent_sec": 0.0, "usd": 0.0}

        def usage() -> dict:
            return {"provider": self.provider, "model": model, "sent_sec": round(acc["sent_sec"], 3),
                    "requests": acc["requests"],
                    "usd_est": round(acc["usd"], 6) if cap["usd_per_hour"] is not None else None,
                    "timestamps": "segment" if cap["segments"] else "approx"}
        try:
            pieces = await asyncio.to_thread(plan_requests, self.provider, model, pcm_path, start_byte, length)
            for a, b in pieces:
                for x, y, body in await self._piece(pcm_path, a, b, data, cap, acc):
                    segments += self._segments(body, x, y, (x - chunk_a) / SAMPLE_RATE, cap)
                    code = _lang_code(body.get("language"))
                    if code:
                        langs[code] = langs.get(code, 0.0) + (y - x) / SAMPLE_RATE
        except Exception as e:
            if acc["requests"]:
                e.cloud = usage()          # what was sent before it failed: the runner records it (no double billing)
            raise
        self.status.mark_ok()
        detected = max(langs, key=langs.get) if langs else _lang_code(language)
        return {"language": detected, "segments": segments, "processing_sec": round(time.monotonic() - t0, 3),
                "audio_sec": round(audio_sec, 3), "cloud": usage()}


# A cloud worker has no models to manage, no idle timers and no text/TTS engine; these must never reach the
# network (the client carries the key and the audio's provider is not a text/TTS server).
def _not_applicable(name: str):
    async def refuse(self, *args, **kwargs):
        raise CloudNotApplicable(f"{name} is not available on a cloud worker")
    refuse.__name__ = name
    return refuse


for _name in ("set_config", "set_idle", "set_floor", "download", "cancel_download", "unload_model", "delete_model",
              "text_generate", "text_download", "text_cancel_download", "text_unload", "text_context",
              "text_delete", "text_custom_inspect", "text_custom_add", "text_custom_delete", "tts_models",
              "tts_download", "tts_cancel_download", "tts_delete", "tts_load", "tts_unload"):
    setattr(CloudSTTWorker, _name, _not_applicable(_name))


async def _unload(self) -> dict:
    return {}                                   # nothing resident: the same answer a plain server gives


async def _tts_status(self) -> None:
    return None


async def _tts_speak(self, *args, **kwargs):
    raise CloudNotApplicable("tts_speak is not available on a cloud worker")
    yield b""                                   # makes this an async generator, like the real one


CloudSTTWorker.unload = _unload
CloudSTTWorker.tts_status = _tts_status
CloudSTTWorker.tts_speak = _tts_speak
