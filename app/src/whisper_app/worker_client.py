"""Client for a transcription worker (docs/API-CONTRACT.md, "Worker").

The app only talks to workers through `TranscriptionWorker`. The worker HTTP contract is backend-neutral:
today's native `mlx` worker and the planned Docker `cuda`/`cpu` workers (ARCHITECTURE.md section 13) all
implement GET /health, POST /transcribe, /unload and /config, so `WorkerClient` works for any of them.
"""
import asyncio
import json
import logging
import os
from contextlib import aclosing
from typing import AsyncIterator, Protocol
from urllib.parse import urlparse

import httpx

from .rules import attach_words

log = logging.getLogger(__name__)


def native_detect_probs(det: dict) -> dict:
    """The native Mac worker answers `/detect` with `top: [{language, probability}]`; the runner and Live read
    `probs: {code: p}` (the CUDA worker's shape). Map one onto the other so Arabic is never lost on the Mac."""
    if isinstance(det, dict) and not det.get("probs") and isinstance(det.get("top"), list):
        probs = {t["language"]: float(t.get("probability") or 0.0) for t in det["top"]
                 if isinstance(t, dict) and t.get("language")}
        if probs:
            return {**det, "probs": probs}
    return det


def _scores(seg: dict) -> dict:
    """#70: Whisper's own per-segment confidence (`no_speech_prob`, `avg_logprob`), passed through when the worker
    sends numbers; nothing is added for a worker that does not (the filter that reads them then does nothing)."""
    return {k: float(seg[k]) for k in ("no_speech_prob", "avg_logprob")
            if isinstance(seg.get(k), (int, float)) and not isinstance(seg.get(k), bool)}


class WorkerError(Exception):
    """The worker answered, but the request failed (job should fail)."""


class WorkerOffline(WorkerError):
    """The worker could not be reached (job stays queued and is retried)."""


class WorkerTimeout(WorkerOffline):
    """A call ran past its timeout (~1.5x chunk audio + 2 min): the watchdog restarts a native worker."""


class WorkerStalled(WorkerOffline):
    """/health failed 3 times in a row while a job was running on the worker."""


class WorkerBusy(WorkerError):
    """The worker is already transcribing (409); retry later."""


class WorkerRejected(WorkerError):
    """The worker refused the request itself with a 4xx and a message (e.g. 400 "Cohere Transcribe 2 needs the
    language"): the caller's input is at fault, so the job fails with that message and /v1 answers a 4xx, not a 500.
    `status` is the worker's own 400, 413 or 422; other 4xx stay a plain WorkerError."""

    def __init__(self, message: str, status: int):
        super().__init__(message)
        self.status = status


class WorkerAuthError(WorkerError):
    """X-Worker-Token rejected (401): app and worker .env disagree."""


class WorkerVramInsufficient(WorkerError):
    """The worker could not fit the model on its card (507 `vram_insufficient`). Carries the numbers the job note
    and GPU sharing need: `need_mb`, `free_mb` and `holders` (`[{"name", "mb"}]`, largest first). A message of the
    old shape ("not enough GPU memory on <url> for <model>: need N MB, F MB free") is kept for the job error."""

    def __init__(self, message: str, need_mb: int | None = None, free_mb: int | None = None,
                 holders: list | None = None):
        super().__init__(message)
        self.need_mb = need_mb
        self.free_mb = free_mb
        self.holders = holders or []

    def holders_text(self) -> str:
        """`name (N MB), ...` for the job note; never more than five."""
        rows = [h for h in self.holders if isinstance(h, dict) and h.get("name")][:5]
        return ", ".join(f"{h['name']} ({h['mb']} MB)" if h.get("mb") is not None else str(h["name"])
                         for h in rows)


class WorkerModelMissing(WorkerError):
    """The worker is up but its model files are missing (503 model_not_found); jobs stay queued."""


class WorkerModelNotInstalled(WorkerError):
    """The worker is fine but the requested non-default model isn't downloaded (404 model_not_installed): that job
    fails with a clear message; the worker and other jobs are unaffected."""


class WorkerStatusError(WorkerError):
    """A built-in text model call (#44) failed with a status the card must see, and usually numbers too:
    507 `vram_insufficient` carries `need_mb`/`free_mb`/`holders`/`message`, 503 `text_model_not_found`,
    413 a prompt too long for the context, 500 a generation error. `WorkerBusy`, `WorkerOffline` and
    `WorkerAuthError` keep their own meaning."""

    def __init__(self, message: str, status: int, body: dict | None = None):
        super().__init__(message)
        self.status = status
        self.body = body or {}


class WorkerTtsError(WorkerStatusError):
    """Stage MT: a `/tts/*` refusal with a stable `code` — the worker's own (`model_missing`, `not_found`,
    `refused`, `loaded`, `downloading`, `unknown_voice`, `unknown_lang`, `empty_text`, `invalid_seed`,
    `invalid_text`, `child_failed`, `timeout`, `unknown_model`, …) or one of ours: `not_supported` (a worker
    without TTS: the Mac's native worker, or an older CUDA worker whose `/tts/*` is a 404 — "update the worker"),
    `vram_insufficient` (507; `need_mb`/`free_mb` stay in `.body`) and `text_too_long` (413).

    The message is built from the status and code only: it never carries the text that was to be spoken."""

    def __init__(self, code: str, status: int = 0, body: dict | None = None):
        super().__init__(f"tts {code}" + (f" ({status})" if status else ""), status, body)
        self.code = code


TTS_SEED = 424242               # the L1c seed: output is deterministic per seed
TTS_ENGINE_TIMEOUT_SEC = 20.0   # default wait for every next PCM byte of /tts/speak
TTS_FIRST_BYTE_SEC = 75.0       # default wait for a request's FIRST byte while the worker may still be loading LFM3
TTS_NOT_SUPPORTED = "this worker has no text-to-speech (update the worker)"


def tts_timeout() -> float:
    """TTS_ENGINE_TIMEOUT_SEC (default 20 s); a bad or non-positive value falls back to the default."""
    try:
        v = float(os.environ.get("TTS_ENGINE_TIMEOUT_SEC", TTS_ENGINE_TIMEOUT_SEC))
    except ValueError:
        return TTS_ENGINE_TIMEOUT_SEC
    return v if v > 0 else TTS_ENGINE_TIMEOUT_SEC


def tts_first_byte_timeout() -> float:
    """TTS_FIRST_BYTE_SEC (default 75 s): the longest wait for the first audio of a request's first part — a cold
    LFM3 load on the worker takes up to its 60 s ready timeout before any byte. Never below tts_timeout(); a bad or
    non-positive value falls back to the default."""
    try:
        v = float(os.environ.get("TTS_FIRST_BYTE_SEC", TTS_FIRST_BYTE_SEC))
    except ValueError:
        v = TTS_FIRST_BYTE_SEC
    return max(v if v > 0 else TTS_FIRST_BYTE_SEC, tts_timeout())


def _tts_raise(status: int, body: dict) -> None:
    """Raise for one `/tts/*` answer >= 400. A 404 without the worker's own code (`model_missing` from
    `/tts/load`, `not_found` from `DELETE /tts/model`) is FastAPI's "Not Found": a worker from before stage MT."""
    code = body.get("error") if isinstance(body.get("error"), str) and body.get("error") else ""
    if status == 404 and code not in ("model_missing", "not_found"):
        raise WorkerTtsError("not_supported", status, {"error": "not_supported", "message": TTS_NOT_SUPPORTED})
    if status == 409 and code == "busy":
        raise WorkerBusy("the worker is speaking another sentence")
    if status == 507:
        code = "vram_insufficient"
    elif status == 413:
        code = "text_too_long"
    raise WorkerTtsError(code or f"http_{status}", status, body)


def align_s16(chunks: AsyncIterator[bytes]) -> AsyncIterator[bytes]:
    """Re-chunk a PCM s16le stream into whole 2-byte samples (an odd byte waits for the next chunk; a trailing
    odd byte at the end is dropped)."""
    async def gen():
        carry = b""
        try:
            async for chunk in chunks:
                if not chunk:
                    continue
                data = carry + chunk
                cut = len(data) - len(data) % 2
                carry = data[cut:]
                if cut:
                    yield data[:cut]
        finally:
            aclose = getattr(chunks, "aclose", None)    # close the upstream now (cancel / early stop), not at GC
            if aclose is not None:
                await aclose()
    return gen()


# #48: the four additive keys a model row may carry (`/health`, `/api/system`). Forwarded verbatim — never
# recomputed here — and only when the worker sent them, so a worker from before #48 keeps its plain row.
MODEL_REMOVE_FIELDS = ("disk_mb", "can_remove", "remove_blocked_reason", "remove_reason")
# GS-2: what a model needs resident and how long its last load took (GPU sharing's numbers), verbatim
MODEL_GPU_FIELDS = ("need_mb", "need_mb_estimated", "last_load_ms",
                    # P11: the Parakeet row's engine/provider and its audio-dependent figures (additive, verbatim)
                    "engine", "provider", "need_mb_long", "long_audio_s", "cpu_max_audio_s",
                    # #68: the dialect Turbo's row — its languages, licence, `promptable` (false: no word list),
                    # `converted` (made on the worker) and `convertible` (a verified download waits to be converted)
                    "languages", "licence", "promptable", "converted", "convertible")


# MI (#64n–p): the per-kind idle timers. `IDLE_KEYS` maps the app's kind to the worker's `POST /config` key.
IDLE_KINDS = ("whisper", "text", "tts")
IDLE_KEYS = {"whisper": "whisper_idle_unload_min", "text": "text_idle_unload_min", "tts": "tts_idle_unload_min"}


def idle_block(health: dict | None) -> dict | None:
    """The worker's `/health` `idle` block when it has a usable one (`kinds` an object), else None — a legacy
    worker (only the top-level `idle_unload_min`), a plain server, or a worker that answered `idle: null`."""
    block = (health or {}).get("idle")
    return block if isinstance(block, dict) and isinstance(block.get("kinds"), dict) else None


def idle_mode(health: dict | None) -> str | None:
    """How a worker takes its idle settings, from one `/health`: `"worker"` (MI: the `idle` key is there, even as
    `null` — a v1 worker that could not build the block this time still owns its timers and must never get the
    persisted legacy key), `"legacy"` (only the top-level `idle_unload_min`, or the native MLX worker), else None
    (a plain server, or nothing read yet)."""
    h = health or {}
    if idle_block(h) is not None or "idle" in h:
        return "worker"
    legacy = h.get("idle_unload_min")
    if (isinstance(legacy, (int, float)) and not isinstance(legacy, bool)) or h.get("backend") == "mlx":
        return "legacy"
    return None


def _idle_body(kinds: dict) -> dict:
    """`set_idle(whisper=5, tts="never")` → the worker's keys; an unknown kind is a programming error."""
    unknown = set(kinds) - set(IDLE_KEYS)
    if unknown or not kinds:
        raise ValueError(f"set_idle takes one or more of {', '.join(IDLE_KINDS)}")
    return {IDLE_KEYS[k]: v for k, v in kinds.items()}


def _text_strict_or_raise(status: int, body: dict) -> dict:
    """#49: the answer to one `/text/custom/*` call, with **every** >= 400 kept as a `WorkerStatusError`.

    The built-in's `_text_or_raise` turns a 409 into `WorkerBusy` (busy = retry later, nothing else to say).
    A custom-model 409 is a *named* refusal — a cap, a model still in memory, a download in flight — so the
    card needs the worker's own `code` and sentence, and the app maps the status itself. A 404/503 **without**
    a `code` is not a refusal at all: it is a worker from before #49, which has no such route."""
    if status >= 400:
        raise WorkerStatusError(f"worker {status}: {body.get('error', '')}", status, body)
    return body


class TranscriptionWorker(Protocol):
    async def health(self, fresh: bool = False) -> dict: ...
    async def set_config(self, idle_unload_min: float) -> dict: ...
    async def set_idle(self, **kinds) -> dict: ...
    async def set_floor(self, minutes: int) -> dict: ...
    async def unload(self) -> dict: ...
    async def transcribe(self, pcm_path: str, language: str | None, prompt: str, audio_sec: float,
                         start_byte: int = 0, length: int | None = None, model: str | None = None,
                         task: str = "transcribe", words: bool = False) -> dict: ...
    async def detect(self, pcm_path: str, start_byte: int, length: int, model: str | None = None) -> dict: ...
    async def text_generate(self, system: str, user: str, max_tokens: int = 1024,
                            timeout: float = 120.0, model: str | None = None,
                            unload_whisper: bool | None = None) -> str: ...
    async def text_download(self, model_id: str | None = None) -> dict: ...
    async def text_cancel_download(self) -> dict: ...
    async def text_unload(self) -> dict: ...
    async def text_context(self, n_ctx: int, model: str | None = None) -> dict: ...
    async def text_delete(self, model_id: str | None = None) -> dict: ...
    async def text_custom_inspect(self, repo: str, revision: str | None = None) -> dict: ...
    async def text_custom_add(self, body: dict) -> tuple[int, dict]: ...
    async def text_custom_delete(self, model_id: str) -> dict: ...
    # stage MT: text-to-speech (our CUDA worker; the native Mac worker raises WorkerTtsError("not_supported"))
    async def tts_status(self) -> dict | None: ...
    async def tts_models(self) -> dict: ...
    async def tts_download(self, model_id: str) -> dict: ...
    async def tts_cancel_download(self) -> dict: ...
    async def tts_delete(self, model_id: str, unload: bool = False) -> dict: ...
    async def tts_load(self, model_id: str | None = None) -> dict: ...
    async def tts_unload(self, if_idle: bool = False) -> dict: ...
    def tts_speak(self, text: str, voice: str, lang: str, seed: int = TTS_SEED, model_id: str | None = None,
                  timeout: float | None = None,
                  first_byte_timeout: float | None = None) -> AsyncIterator[bytes]: ...
    async def aclose(self) -> None: ...


class WorkerClient:
    def __init__(self, base_url: str, token: str, transport: httpx.AsyncBaseTransport | None = None):
        self.base_url = base_url.rstrip("/")
        self._client = httpx.AsyncClient(base_url=self.base_url, headers={"X-Worker-Token": token},
                                         transport=transport, timeout=httpx.Timeout(5.0))

    async def aclose(self):
        await self._client.aclose()

    async def _request(self, method: str, path: str, **kw) -> dict:
        try:
            r = await self._client.request(method, path, **kw)
        except (httpx.ConnectError, httpx.ConnectTimeout) as e:
            raise WorkerOffline(f"worker unreachable at {self.base_url}: {type(e).__name__}") from e
        except httpx.ReadTimeout as e:
            raise WorkerTimeout(f"worker call timed out at {self.base_url}{path}") from e
        except httpx.TransportError as e:
            # Connection dropped mid-request (worker restarted/crashed): treat as offline, retry later.
            raise WorkerOffline(f"worker connection lost: {type(e).__name__}: {e}") from e
        try:
            body = r.json()
        except ValueError:
            body = {"error": r.text[:300]}
        if r.status_code == 401:
            raise WorkerAuthError("worker rejected X-Worker-Token (check WORKER_TOKEN in .env, then make restart)")
        if r.status_code == 503 and "model_not_found" in str(body.get("error", "")):
            raise WorkerModelMissing(body["error"])
        if r.status_code == 409:
            raise WorkerBusy(body.get("error", "worker busy"))
        if r.status_code == 404 and "model_not_installed" in str(body.get("error", "")):
            raise WorkerModelNotInstalled(body["error"])
        if r.status_code >= 400:
            raise WorkerError(f"worker {r.status_code}: {body.get('error', r.text[:300])}")
        return body

    async def health(self, fresh: bool = False) -> dict:
        """`fresh=True` asks the worker to sample the GPU now instead of serving its ≤3 s cache (2026-10-30).

        A **decision** about VRAM must use it: a stale `vram_free_mb` made the console believe the card had room,
        it skipped freeing the worker's speech child, and the LM Studio load then failed. Display polls stay
        cached (cheap)."""
        h = await self._request("GET", "/health?fresh=1" if fresh else "/health", timeout=3.0)
        if isinstance(h, dict) and not isinstance(h.get("loaded_model"), str):
            # Native (MLX) worker: it loads its one configured model, so `model` is the resident one while
            # `model_loaded` says so. Display only — `model`/`model_id` and routing stay untouched.
            h["loaded_model"] = h.get("model") if h.get("model_loaded") else None
        return h

    async def set_config(self, idle_unload_min: float) -> dict:
        return await self._request("POST", "/config", json={"idle_unload_min": idle_unload_min})

    async def set_idle(self, **kinds) -> dict:
        """MI: `POST /config` with the per-kind keys (`whisper`/`text`/`tts` → IdleValue). The worker's refusal
        (400 `invalid_idle`, 500 `idle_not_saved`) is a `WorkerStatusError` carrying its body."""
        status, body = await self._text_request("POST", "/config", json=_idle_body(kinds))
        return self._text_or_raise(status, body)

    async def set_floor(self, minutes: int) -> dict:
        """MI: Live's transient keep-warm floor (`whisper_floor_min`, 0 clears it); never persisted by the worker."""
        status, body = await self._text_request("POST", "/config", json={"whisper_floor_min": int(minutes)})
        return self._text_or_raise(status, body)

    async def unload(self) -> dict:
        return await self._request("POST", "/unload", content=b"")

    async def unload_model(self, model_id: str) -> dict:
        """GS-1: release **one** resident model (`POST /unload {"model": id}`); the worker answers `freed_mb`
        (an older worker omits it) and 409 while it is transcribing."""
        return await self._request("POST", "/unload", json={"model": model_id})

    async def transcribe(self, pcm_path: str, language: str | None, prompt: str, audio_sec: float,
                         start_byte: int = 0, length: int | None = None, model: str | None = None,
                         task: str = "transcribe", words: bool = False) -> dict:
        """Send one chunk (byte range of the PCM file), streamed from disk. `model` = repo id (None = default).
        `task='translate'` (P8) adds X-Options `task`; `words` (P4 S2) adds `"words": true` and the answer's top-level
        `words` are handed to their segments; a transcription's header is otherwise unchanged."""
        size = os.path.getsize(pcm_path) - start_byte if length is None else length

        async def body() -> AsyncIterator[bytes]:
            left = size
            with open(pcm_path, "rb") as f:
                f.seek(start_byte)
                while left > 0 and (chunk := f.read(min(1 << 20, left))):
                    left -= len(chunk)
                    yield chunk

        options = {"language": language, "prompt": prompt, **({"model": model} if model else {})}
        if task == "translate":
            options["task"] = "translate"
        if words:
            options["words"] = True
        headers = {"Content-Length": str(size), "Content-Type": "application/octet-stream",
                   "X-Options": json.dumps(options, ensure_ascii=True)}
        # Generous read timeout: even at 1x realtime the job finishes within audio_sec + model load.
        # Watchdog timeout: ~1.5x the chunk's audio + 2 min (model load included); past it the call is a stall.
        timeout = httpx.Timeout(connect=5.0, read=audio_sec * 1.5 + 120, write=120.0, pool=5.0)
        res = await self._request("POST", "/transcribe", content=body(), headers=headers, timeout=timeout)
        if words and isinstance(res, dict):
            attach_words(res.get("segments") or [], res.pop("words", None))
        return res

    async def download(self, model_id: str | None = None) -> dict:
        return await self._request("POST", "/download", json={"model_id": model_id} if model_id else {})

    async def cancel_download(self) -> dict:
        return await self._request("POST", "/download/cancel", content=b"")

    async def convert(self, model_id: str) -> dict:
        """#68 "Retry conversion" on the Mac: `POST /download/convert` (409 `no_source` when nothing is kept)."""
        return await self._request("POST", "/download/convert", json={"model_id": model_id})

    async def shutdown(self) -> dict:
        """Watchdog: the worker exits at once; worker/supervisor.sh starts a fresh one."""
        return await self._request("POST", "/shutdown", content=b"", timeout=5.0)

    async def detect(self, pcm_path: str, start_byte: int, length: int, model: str | None = None) -> dict:
        """{language, probability} on a ~30 s window (no prompt)."""
        with open(pcm_path, "rb") as f:
            f.seek(start_byte)
            body = f.read(length)
        headers = {"Content-Type": "application/octet-stream"}
        if model:
            headers["X-Options"] = json.dumps({"model": model})
        det = await self._request("POST", "/detect", content=body, timeout=httpx.Timeout(120.0, connect=5.0),
                                  headers=headers)
        return native_detect_probs(det)

    async def text_generate(self, system: str, user: str, max_tokens: int = 1024,
                            timeout: float = 120.0, model: str | None = None,
                            unload_whisper: bool | None = None) -> str:
        """The worker's built-in text model (P3.8 S5, #44 stage 3): mlx-lm on the Mac, llama.cpp on the CUDA
        worker. `model` picks the GGUF (None = the worker's default); `unload_whisper=None` keeps the worker's
        band default. A VRAM refusal (507) keeps its numbers in `WorkerStatusError.body` for the card."""
        payload = {"system": system, "user": user, "max_tokens": max_tokens}
        if model:
            payload["model"] = model
        if unload_whisper is not None:
            payload["unload_whisper"] = bool(unload_whisper)
        status, body = await self._text_request("POST", "/text/generate", json=payload,
                                                timeout=httpx.Timeout(timeout, connect=5.0))
        body = self._text_or_raise(status, body)
        text = body.get("text")
        if not isinstance(text, str) or not text.strip():
            raise WorkerError("the built-in text model returned no text")
        return text

    async def text_download(self, model_id: str | None = None) -> dict:
        status, body = await self._text_request("POST", "/text/download",
                                                json={"model_id": model_id} if model_id else {},
                                                timeout=httpx.Timeout(15.0))
        return self._text_or_raise(status, body)

    async def text_cancel_download(self) -> dict:
        status, body = await self._text_request("POST", "/text/download/cancel", content=b"",
                                                timeout=httpx.Timeout(15.0))
        return self._text_or_raise(status, body)

    async def text_unload(self) -> dict:
        status, body = await self._text_request("POST", "/text/unload", content=b"",
                                                timeout=httpx.Timeout(30.0))
        return self._text_or_raise(status, body)

    async def text_context(self, n_ctx: int, model: str | None = None) -> dict:
        """#44f: the built-in's context (any 256-token step since #47g). The worker drops a resident model so
        the next clean-up loads at the new size, and answers `{ok, n_ctx, previous_n_ctx, unloaded,
        evicted_whisper, text_model}`. 400 an unknown value, 409 while a transcription holds the GPU.

        `model` (#47) is the card key to cost the fit against — without it the worker costs the worker's default
        row instead. It is only sent when named: a worker from before the field ignores it, so no version
        detection is needed, and an unknown key is a 400 that must surface (our own key is wrong)."""
        payload = {"n_ctx": int(n_ctx)}
        if model:
            payload["model"] = model
        status, body = await self._text_request("POST", "/text/context", json=payload,
                                                timeout=httpx.Timeout(30.0))
        return self._text_or_raise(status, body)

    async def text_delete(self, model_id: str | None = None) -> dict:
        status, body = await self._text_request("DELETE", "/text/model",
                                                json={"model_id": model_id} if model_id else {},
                                                timeout=httpx.Timeout(15.0))
        return self._text_or_raise(status, body)

    # --- #49: custom GGUF models from Hugging Face (the worker fetches and verifies them) ---
    async def text_custom_inspect(self, repo: str, revision: str | None = None) -> dict:
        """`POST /text/custom/inspect`: resolve a repository (id or huggingface.co URL) and list its
        single-file GGUFs — nothing is downloaded. Reading a big repo's tree and GGUF headers takes a while,
        so this is the one text route with a 60 s budget. The worker's own 422/404/409/502 passes through."""
        payload = {"repo": repo}
        if revision:
            payload["revision"] = revision
        status, body = await self._text_request("POST", "/text/custom/inspect", json=payload,
                                                timeout=httpx.Timeout(60.0, connect=5.0))
        return _text_strict_or_raise(status, body)

    async def text_custom_add(self, body: dict) -> tuple[int, dict]:
        """`POST /text/custom/model`: register one file and start its download. Answers `(status, body)`:
        **202** when a download really started, **200** when the entry already existed, another download is
        running (`warning: "Wait for the download to finish."`) or this worker already refused one for it
        (`warning`: that sentence) — the app keeps the distinction, so the card knows whether to show a
        progress line. A licence, architecture or cap refusal is 422/409 with the worker's own sentence."""
        status, out = await self._text_request("POST", "/text/custom/model", json=body,
                                               timeout=httpx.Timeout(180.0, connect=5.0))
        return status, _text_strict_or_raise(status, out)

    async def text_custom_delete(self, model_id: str) -> dict:
        """`DELETE /text/custom/model`: drop the entry (`Remove from list`). The worker answers 409 while the
        model is in memory, downloading, or still on disk (`Remove it from disk first.`)."""
        status, body = await self._text_request("DELETE", "/text/custom/model", params={"model": model_id},
                                                timeout=httpx.Timeout(30.0))
        return _text_strict_or_raise(status, body)

    async def _text_request(self, method: str, path: str, **kw) -> tuple[int, dict]:
        """Return (status, body) instead of raising on >=400, so the caller can pass the worker's own code and
        numbers through (507 `vram_insufficient`, 413 a prompt over the context, 409 busy/downloading)."""
        try:
            r = await self._client.request(method, path, **kw)
        except (httpx.ConnectError, httpx.ConnectTimeout) as e:
            raise WorkerOffline(f"worker unreachable at {self.base_url}: {type(e).__name__}") from e
        except httpx.ReadTimeout as e:
            raise WorkerTimeout(f"worker call timed out at {self.base_url}{path}") from e
        except httpx.TransportError as e:
            raise WorkerOffline(f"worker connection lost: {type(e).__name__}: {e}") from e
        if r.status_code == 401:
            raise WorkerAuthError("worker rejected X-Worker-Token (check WORKER_TOKEN in .env, then make restart)")
        try:
            body = r.json()
        except ValueError:
            body = {"error": r.text[:300]}
        return r.status_code, body if isinstance(body, dict) else {"error": str(body)[:300]}

    @staticmethod
    def _text_or_raise(status: int, body: dict) -> dict:
        if status == 409:                      # busy / already downloading: retry later, not a failure
            raise WorkerBusy(body.get("error") or "worker busy")
        if status >= 400:
            raise WorkerStatusError(f"worker {status}: {body.get('error', '')}", status, body)
        return body

    # --- stage MT: the native (MLX) worker has no text-to-speech; nothing is sent to it ---
    @staticmethod
    def _tts_unsupported() -> WorkerTtsError:
        return WorkerTtsError("not_supported", 0, {"error": "not_supported",
                                                   "message": "the native Mac worker has no text-to-speech"})

    async def tts_status(self) -> dict | None:
        raise self._tts_unsupported()

    async def tts_models(self) -> dict:
        raise self._tts_unsupported()

    async def tts_download(self, model_id: str) -> dict:
        raise self._tts_unsupported()

    async def tts_cancel_download(self) -> dict:
        raise self._tts_unsupported()

    async def tts_delete(self, model_id: str, unload: bool = False) -> dict:
        raise self._tts_unsupported()

    async def tts_load(self, model_id: str | None = None) -> dict:
        raise self._tts_unsupported()

    async def tts_unload(self, if_idle: bool = False) -> dict:
        raise self._tts_unsupported()

    async def tts_speak(self, text: str, voice: str, lang: str, seed: int = TTS_SEED,
                        model_id: str | None = None, timeout: float | None = None,
                        first_byte_timeout: float | None = None) -> AsyncIterator[bytes]:
        raise self._tts_unsupported()
        yield b""  # pragma: no cover - makes this an async generator, like OpenAICompatWorker.tts_speak


# ---------------------------------------------------------------- OpenAI-compatible STT servers
_LANG_CODES = {"arabic": "ar", "english": "en", "french": "fr", "german": "de", "spanish": "es", "italian": "it",
               "portuguese": "pt", "turkish": "tr", "urdu": "ur", "hindi": "hi", "persian": "fa", "russian": "ru",
               "chinese": "zh", "japanese": "ja", "korean": "ko", "dutch": "nl", "swahili": "sw", "somali": "so"}


def _lang_code(value) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    v = value.strip().lower()
    return v if len(v) <= 3 else _LANG_CODES.get(v)


async def pcm_to_wav(pcm_path: str, start_byte: int, length: int) -> bytes:
    """float32 16 kHz mono PCM byte range -> 16-bit PCM WAV (what every STT server accepts), via ffmpeg."""
    import asyncio
    with open(pcm_path, "rb") as f:
        f.seek(start_byte)
        raw = f.read(length)
    proc = await asyncio.create_subprocess_exec(
        "ffmpeg", "-nostdin", "-hide_banner", "-v", "error", "-f", "f32le", "-ar", "16000", "-ac", "1", "-i", "pipe:0",
        "-c:a", "pcm_s16le", "-f", "wav", "pipe:1",
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    out, err = await proc.communicate(raw)
    if proc.returncode != 0 or not out:
        raise WorkerError("could not encode the chunk as WAV: " + err.decode(errors="replace")[-200:])
    return out


class OpenAICompatWorker:
    """A worker that is any OpenAI-style speech-to-text server: POST {url}/audio/transcriptions per chunk."""

    def __init__(self, base_url: str, token: str | None, model: str | None, *, tmp_dir: str | None = None,
                 transport: httpx.AsyncBaseTransport | None = None):
        self.base_url = base_url.rstrip("/")
        self.model = model or "whisper-1"
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        self._client = httpx.AsyncClient(headers=headers, transport=transport, timeout=httpx.Timeout(5.0))
        self.verbose_ok = True   # flips to False if the server rejects verbose_json

    async def aclose(self):
        await self._client.aclose()

    def _origin(self) -> str:
        u = urlparse(self.base_url)
        return f"{u.scheme}://{u.netloc}"

    async def _send(self, method: str, url: str, *, auth: bool = True, **kw) -> httpx.Response:
        try:
            r = await self._client.request(method, url, **kw)
        except (httpx.ConnectError, httpx.ConnectTimeout) as e:
            raise WorkerOffline(f"unreachable at {self.base_url}: {type(e).__name__}") from e
        except httpx.TransportError as e:
            raise WorkerOffline(f"connection to {self.base_url} lost: {type(e).__name__}") from e
        if r.status_code == 401 or (r.status_code == 403 and auth):
            raise WorkerAuthError(f"{self.base_url} rejected the token ({r.status_code})")
        return r

    @staticmethod
    def _error(r: httpx.Response) -> str:
        try:
            body = r.json()
            err = body.get("error", body) if isinstance(body, dict) else body
            msg = err.get("message") if isinstance(err, dict) else err
            return str(msg or body)[:300]
        except ValueError:
            return r.text[:300]

    @staticmethod
    def _json_message(r: httpx.Response) -> bool:
        try:
            body = r.json()
        except ValueError:
            return False
        err = body.get("error", body) if isinstance(body, dict) else None
        return bool(err.get("message") if isinstance(err, dict) else err)

    async def models(self) -> list[str]:
        r = await self._send("GET", f"{self.base_url}/models", timeout=5.0)
        if r.status_code >= 400:
            raise WorkerError(f"GET /models returned {r.status_code}: {self._error(r)}")
        data = r.json()
        items = data.get("data", data.get("models", [])) if isinstance(data, dict) else data
        return [m["id"] if isinstance(m, dict) else str(m) for m in items]

    @staticmethod
    def _model_fields(info: dict) -> dict:
        """Model-management fields of our CUDA worker's /health and /api/system. A plain OpenAI-compatible
        server may have a `models` list of its own; `probe()` only trusts these fields when `models_root` or
        `max_loaded` shows the server is ours."""
        out: dict = {}
        models = info.get("models")
        if isinstance(models, list):
            rows = []
            for m in models:
                if not isinstance(m, dict) or not isinstance(m.get("id"), str) or not m["id"]:
                    continue
                row = {"id": m["id"], "name": m.get("name") or m["id"],
                       "present": bool(m.get("present")), "loaded": bool(m.get("loaded")),
                       "size_bytes": m.get("size_bytes"), "default": bool(m.get("default")),
                       "downloadable": bool(m.get("downloadable"))}
                # #48: the worker's own remove state, verbatim. A key it did not send stays absent (an older
                # worker), so the console keeps its plain Download row instead of a made-up affordance.
                for key in MODEL_REMOVE_FIELDS + MODEL_GPU_FIELDS:
                    if key in m:
                        row[key] = m[key]
                rows.append(row)
            if rows:
                out["model_info"] = rows
        for key in ("download", "loaded_models", "models_root", "idle_unload_min", "max_loaded", "vram_free_mb",
                    # additive 2026-10-30: when the worker sampled `vram_free_mb`, so a reader can tell a cached
                    # figure from a fresh one
                    "vram_sampled_at"):
            if key in info and info[key] is not None:
                out[key] = info[key]
        # #44: the built-in text model block (`/health` and `/api/system` both carry it). Forwarded whole: the
        # worker owns the band and its numbers, the app never recomputes them.
        if isinstance(info.get("text_model"), dict):
            out["text_model"] = info["text_model"]
        # stage MT: `/health`'s `tts` block ({supported, installed, loaded, state, vram_mb}), forwarded whole
        if isinstance(info.get("tts"), dict):
            out["tts"] = info["tts"]
        # MI (#64n–p): the per-kind idle block, forwarded whole (`speaking` rides inside `tts` above)
        if "idle" in info:                  # `idle: null` is kept: it still marks a v1 worker (`idle_mode`)
            out["idle"] = info["idle"] if isinstance(info["idle"], dict) else None
        for key, dst in (("model", "default_model"), ("compute_type", "compute_type")):
            v = info.get(key)
            if isinstance(v, str) and v.strip():
                out[dst] = v.strip()
        return out

    async def _system_info(self, fresh: bool = False) -> dict:
        """`GET {origin}/api/system` for servers that expose it (our CUDA worker: VRAM, GPU, uptime, queue,
        models). Plain OpenAI-compatible servers 404 here, some time out: that is normal, never raise — {}.
        `fresh=True` adds `?fresh=1`, so the GPU block is sampled now rather than taken from the worker's cache."""
        try:
            r = await self._send("GET", self._origin() + ("/api/system?fresh=1" if fresh else "/api/system"),
                                 timeout=2.0)
            if r.status_code >= 400:
                return {}
            info = r.json()
        except (WorkerError, ValueError):
            return {}
        if not isinstance(info, dict):
            return {}

        def num(*names):
            """The first present, non-negative number among `names` (the worker's own field names)."""
            for n in names:
                v = info.get(n)
                if isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0:
                    return v
            return None

        out: dict = self._model_fields(info)
        for dst, names in (("mem_used_mb", ("vram_used_mb", "mem_used_mb")),
                           ("mem_total_mb", ("vram_total_mb", "mem_total_mb")),
                           ("uptime_s", ("uptime_s",)), ("queue", ("queue",)),
                           ("util_pct", ("util_pct",)), ("temp_c", ("temp_c",))):
            v = num(*names)
            if v is not None:
                out[dst] = v
        if isinstance(info.get("loaded"), bool):
            out["loaded"] = info["loaded"]
        gpu = info.get("gpu") or info.get("gpu_name")
        if isinstance(gpu, str) and gpu.strip():
            out["gpu_name"] = gpu.strip()
        return out

    async def probe(self, fresh: bool = False) -> dict:
        """Reachability: GET {url}/models, else the server root; plus /health if it exists (device and, on our
        CUDA worker, the model list) and /api/system if the server is one of ours (VRAM/GPU/uptime, optional).
        `fresh=True` makes the two GPU-bearing reads sample now (`?fresh=1`) instead of serving the worker's
        ≤3 s cache — for a decision, never for a display poll."""
        out: dict = {"models": None, "device": None}
        r = await self._send("GET", f"{self.base_url}/models", timeout=5.0)
        if r.status_code < 400:
            try:
                data = r.json()
                items = data.get("data", data.get("models", [])) if isinstance(data, dict) else data
                out["models"] = [m["id"] if isinstance(m, dict) else str(m) for m in items]
            except (ValueError, KeyError, TypeError, AttributeError):
                pass
        else:
            root = await self._send("GET", self._origin() + "/", timeout=5.0)
            if root.status_code >= 500:
                raise WorkerOffline(f"{self.base_url} answered {root.status_code}")
        try:
            h = await self._send("GET", self._origin() + ("/health?fresh=1" if fresh else "/health"),
                                 timeout=3.0)
            if h.status_code < 400:
                info = h.json() if h.headers.get("content-type", "").startswith("application/json") else {}
                if isinstance(info, dict):
                    out["device"] = (info.get("device") or info.get("gpu") or info.get("gpu_name")
                                     or info.get("cuda_device"))
                    if isinstance(out["device"], dict):
                        out["device"] = out["device"].get("name")
                    # a worker that names its backend (our CUDA worker now does) is believed over the device
                    # string, which may be the GPU's marketing name rather than "cuda" (P3.8 S5)
                    if isinstance(info.get("backend"), str) and info["backend"].strip():
                        out["backend"] = info["backend"].strip().lower()
                    out.update(self._model_fields(info))
        except (WorkerOffline, ValueError):
            pass
        out.update(await self._system_info(fresh=fresh))
        # Model management is our own dialect, not "any server with a `models` array": only our CUDA worker also
        # reports `models_root` (or `max_loaded`). Without that marker a plain server keeps its configured model,
        # is never sent `large-v3-turbo`/`large-v3` per job, and is never posted to /download.
        if not out.get("models_root") and out.get("max_loaded") is None:
            for key in ("model_info", "loaded_models", "download", "idle_unload_min", "max_loaded", "text_model",
                        "tts", "idle"):
                out.pop(key, None)
        out["models_capable"] = bool(out.get("model_info"))
        return out

    async def health(self, fresh: bool = False) -> dict:
        """Native-shaped health, so the Health pill works when this worker is the default. Memory stays 0 when the
        server has no /api/system: KPIs/System/MCP then show "unknown" as for any OpenAI-compatible server.
        `fresh=True` samples the GPU now — see `probe`."""
        p = await self.probe(fresh=fresh)
        used_mb, total_mb = p.get("mem_used_mb"), p.get("mem_total_mb")
        model_info = p.get("model_info") or []
        default_id = p.get("default_model") or next((m["id"] for m in model_info if m.get("default")), None)
        default_row = next((m for m in model_info if m["id"] == default_id), None)
        device = p.get("device") or urlparse(self.base_url).netloc
        backend = "cuda" if p.get("backend") == "cuda" or str(device).strip().lower() == "cuda" \
            else "openai_compatible"
        # The resident model: the worker's `loaded_models` first, else any listed model flagged loaded. A plain
        # server has neither, so there `model_loaded` stays its own `loaded` flag (None when it has no /health).
        loaded = [m for m in (p.get("loaded_models") or []) if isinstance(m, str) and m]
        loaded_model = loaded[0] if loaded else next((m["id"] for m in model_info if m.get("loaded")), None)
        # A model-managing worker (our CUDA worker) unloads models: keep `model_loaded` in step with that list.
        manages_models = bool(model_info) or "loaded_models" in p
        h = {"online": True, "backend": backend,
             # a plain server has no model list: keep the old "present" answer for it
             "model_present": bool(default_row["present"]) if default_row else True,
             "model_loaded": (loaded_model is not None) if manages_models else p.get("loaded"),
             "busy": False, "device": device,
             "runtime": "cuda · faster-whisper" if backend == "cuda" else "openai-compatible",
             "model": (default_row or {}).get("name") or default_id or self.model,
             "model_id": default_id or self.model, "loaded_model": loaded_model, "model_path": self.base_url,
             "dtype": p.get("compute_type") or "",
             "active_mem_bytes": int(used_mb * 1024**2) if used_mb else 0, "peak_mem_bytes": 0,
             "total_mem_bytes": int(total_mb * 1024**2) if total_mb else 0,
             "idle_unload_min": p.get("idle_unload_min"), "last_used_at": None,
             "uptime_sec": p.get("uptime_s") or 0,
             "models": model_info or None, "loaded_models": p.get("loaded_models") or [],
             "models_root": p.get("models_root"), "download": p.get("download")}
        if used_mb or total_mb:
            h["mem_kind"] = "vram"          # GPU memory, not the Mac's unified RAM
        if p.get("gpu_name"):
            h["gpu_name"] = p["gpu_name"]   # `device` stays the backend ("cuda")
        if "queue" in p:
            h["queue"] = p["queue"]
        for key in ("max_loaded", "vram_free_mb", "vram_sampled_at"):
            if p.get(key) is not None:
                h[key] = p[key]
        if isinstance(p.get("text_model"), dict):
            h["text_model"] = p["text_model"]   # #44: the built-in text model block, forwarded whole
        if isinstance(p.get("tts"), dict):
            h["tts"] = p["tts"]                 # stage MT: the TTS block, forwarded whole
        if "idle" in p:
            h["idle"] = p["idle"]               # MI: the per-kind idle block, forwarded whole (null kept)
        return h

    async def set_config(self, idle_unload_min: float) -> dict:
        """POST {origin}/config (our CUDA worker); plain servers have no such route but are never asked."""
        r = await self._send("POST", self._origin() + "/config", json={"idle_unload_min": idle_unload_min},
                             timeout=httpx.Timeout(10.0))
        if r.status_code >= 400:
            raise WorkerError(f"worker {r.status_code}: {self._error(r)}")
        return await self.health()

    async def _config(self, body: dict) -> dict:
        r = await self._send("POST", self._origin() + "/config", json=body, timeout=httpx.Timeout(10.0))
        return self._text_result(r)

    async def set_idle(self, **kinds) -> dict:
        """MI: `POST {origin}/config` with the per-kind keys. A refusal is a `WorkerStatusError` with the worker's
        body (400 `invalid_idle` + `field`, 500 `idle_not_saved`). Answers the worker's own body (its `idle`
        block included), not a re-read `/health`."""
        return await self._config(_idle_body(kinds))

    async def set_floor(self, minutes: int) -> dict:
        """MI: Live's transient keep-warm floor (`whisper_floor_min`; 0 clears it)."""
        return await self._config({"whisper_floor_min": int(minutes)})

    async def unload(self) -> dict:
        """Free the resident Whisper models so another model can have the VRAM (#54: an LM Studio clean-up).

        Our CUDA worker has no `/unload`: it drops one resident model at a time, so /health names the models that
        are in memory and **each** is unloaded by id (GS-1: `WHISPER_MAX_LOADED=2` keeps a second one resident,
        which the old first-entry-only release left behind). A plain OpenAI-compatible server publishes no model
        list at all: nothing is sent there and `{}` is the answer. The worker's own refusals (409 while it is
        transcribing) are the caller's to log — this is best effort; the answer sums `freed_mb`."""
        h = await self.health()
        if not h.get("models"):
            return {}
        loaded = [m for m in h.get("loaded_models") or [] if isinstance(m, str) and m]
        if not loaded and h.get("loaded_model"):
            loaded = [h["loaded_model"]]
        if not loaded:
            return {}
        freed, last = 0, {}
        for model_id in loaded:
            last = await self.unload_model(model_id)
            v = last.get("freed_mb") if isinstance(last, dict) else None
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                freed += int(v)
        return {**(last if isinstance(last, dict) else {}), "freed_mb": freed, "unloaded": loaded}

    def _download_result(self, r: httpx.Response) -> dict:
        if r.status_code == 401:
            raise WorkerAuthError(f"{self.base_url} rejected the token (401)")
        if r.status_code == 403:
            raise WorkerError(f"worker 403: {self._error(r)}")
        if r.status_code == 409:
            raise WorkerBusy(self._error(r) or "worker busy")
        if r.status_code >= 400:
            raise WorkerError(f"worker {r.status_code}: {self._error(r)}")
        try:
            body = r.json()
        except ValueError as e:
            raise WorkerError(f"{self.base_url} answered {r.status_code} with non-JSON") from e
        return body if isinstance(body, dict) else {"download": body}

    async def download(self, model_id: str | None = None) -> dict:
        r = await self._send("POST", self._origin() + "/download",
                             json={"model_id": model_id} if model_id else {},
                             auth=False, timeout=httpx.Timeout(15.0))
        return self._download_result(r)

    async def cancel_download(self) -> dict:
        r = await self._send("POST", self._origin() + "/download/cancel", content=b"", auth=False,
                             timeout=httpx.Timeout(15.0))
        return self._download_result(r)

    async def convert(self, model_id: str) -> dict:
        """#68 "Retry conversion": convert a kept, verified download again (`POST /download/convert`). 409 `no_source`
        when nothing is kept (the worker's own words pass through)."""
        r = await self._send("POST", self._origin() + "/download/convert", json={"model_id": model_id},
                             auth=False, timeout=httpx.Timeout(15.0))
        return self._download_result(r)

    @staticmethod
    def _model_result(r: httpx.Response) -> dict:
        """A model route's body, or the worker's own status (409 busy, 404 unknown id, 500 a read-only volume) in
        an exception.

        Kept separate from `_download_result` because a model route's 404 is a real answer (`model_not_found`)
        the console may show, not a transport failure.
        """
        try:
            body = r.json()
        except ValueError:
            body = {"error": r.text[:300]}
        if not isinstance(body, dict):
            body = {"error": str(body)[:300]}
        if r.status_code == 409:
            raise WorkerBusy(body.get("error") or "worker busy")
        if r.status_code >= 400:
            raise WorkerStatusError(f"worker {r.status_code}: {body.get('error', '')}", r.status_code, body)
        return body

    async def unload_model(self, model_id: str) -> dict:
        """`POST {origin}/models/{id}/unload` (our CUDA worker): drop one resident model from VRAM, keep the
        files. The worker is idempotent (`200, was_loaded: false` when it was not resident), answers 409 while a
        transcription holds the GPU and 404 for an unknown id."""
        r = await self._send("POST", f"{self._origin()}/models/{model_id}/unload", content=b"", auth=False,
                             timeout=httpx.Timeout(30.0))
        return self._model_result(r)

    async def delete_model(self, model_id: str) -> dict:
        """`DELETE {origin}/models/{id}` (our CUDA worker, #48): remove that model's own cache folder.

        The worker's own answer passes through: `200 {ok, removed, freed_mb, freed_bytes, models}`, `409` while
        the GPU is transcribing (`busy`), while that model is resident (`model_loaded`) or while it is
        downloading, `404 model_not_found` for an unknown id or a known model with no folder, `500` when the
        volume refuses the unlink — a real answer the console must show, never a fake success.
        """
        r = await self._send("DELETE", f"{self._origin()}/models/{model_id}", auth=False,
                             timeout=httpx.Timeout(30.0))
        return self._model_result(r)

    # --- built-in text model (#44 stage 3) — our CUDA worker's routes, never a plain server's ---
    @staticmethod
    def _text_result(r: httpx.Response) -> dict:
        """The text routes' body, or the worker's own status/numbers (507 vram_insufficient, 409 busy,
        413 prompt too long, 503 not downloaded) in a `WorkerStatusError` for the card."""
        try:
            body = r.json()
        except ValueError:
            body = {"error": r.text[:300]}
        if not isinstance(body, dict):
            body = {"error": str(body)[:300]}
        if r.status_code == 409:
            raise WorkerBusy(body.get("error") or "worker busy")
        if r.status_code >= 400:
            raise WorkerStatusError(f"worker {r.status_code}: {body.get('error', '')}", r.status_code, body)
        return body

    async def text_generate(self, system: str, user: str, max_tokens: int = 1024,
                            timeout: float = 120.0, model: str | None = None,
                            unload_whisper: bool | None = None) -> str:
        payload = {"system": system, "user": user, "max_tokens": max_tokens}
        if model:
            payload["model"] = model
        if unload_whisper is not None:
            payload["unload_whisper"] = bool(unload_whisper)
        r = await self._send("POST", self._origin() + "/text/generate", json=payload, auth=False,
                             timeout=httpx.Timeout(timeout, connect=5.0))
        body = self._text_result(r)
        text = body.get("text")
        if not isinstance(text, str) or not text.strip():
            raise WorkerError("the built-in text model returned no text")
        return text

    async def text_download(self, model_id: str | None = None) -> dict:
        r = await self._send("POST", self._origin() + "/text/download",
                             json={"model_id": model_id} if model_id else {}, auth=False,
                             timeout=httpx.Timeout(15.0))
        return self._text_result(r)

    async def text_cancel_download(self) -> dict:
        r = await self._send("POST", self._origin() + "/text/download/cancel", content=b"", auth=False,
                             timeout=httpx.Timeout(15.0))
        return self._text_result(r)

    async def text_unload(self) -> dict:
        r = await self._send("POST", self._origin() + "/text/unload", content=b"", auth=False,
                             timeout=httpx.Timeout(30.0))
        return self._text_result(r)

    async def text_context(self, n_ctx: int, model: str | None = None) -> dict:
        """#44f: push the built-in's context (any 256-token step since #47g) — the worker drops a resident
        GGUF, so the next clean-up really loads at the new size, and answers with its fresh `text_model` block.
        400 an unknown value, 409 while a transcription holds the GPU, 503 a runtime that was never initialised.

        `model` (#47) = the card key whose VRAM fit the worker must cost; sent only when named (a worker from
        before the field ignores it)."""
        payload = {"n_ctx": int(n_ctx)}
        if model:
            payload["model"] = model
        r = await self._send("POST", self._origin() + "/text/context", json=payload, auth=False,
                             timeout=httpx.Timeout(30.0))
        return self._text_result(r)

    async def text_delete(self, model_id: str | None = None) -> dict:
        r = await self._send("DELETE", self._origin() + "/text/model",
                             json={"model_id": model_id} if model_id else {}, auth=False,
                             timeout=httpx.Timeout(15.0))
        return self._text_result(r)

    # --- #49: custom GGUF models — the same `/text/custom/*` routes, kept for parity with the block above ---
    async def text_custom_inspect(self, repo: str, revision: str | None = None) -> dict:
        payload = {"repo": repo}
        if revision:
            payload["revision"] = revision
        status, body = await self._text_custom_request(
            "POST", "/text/custom/inspect", json=payload, timeout=httpx.Timeout(60.0, connect=5.0))
        return _text_strict_or_raise(status, body)

    async def text_custom_add(self, body: dict) -> tuple[int, dict]:
        """202 = the download really started, 200 = already in the list / another download running
        (`warning`). The app keeps that distinction (see `WorkerClient.text_custom_add`)."""
        status, out = await self._text_custom_request(
            "POST", "/text/custom/model", json=body, timeout=httpx.Timeout(180.0, connect=5.0))
        return status, _text_strict_or_raise(status, out)

    async def text_custom_delete(self, model_id: str) -> dict:
        status, body = await self._text_custom_request(
            "DELETE", "/text/custom/model", params={"model": model_id}, timeout=httpx.Timeout(30.0))
        return _text_strict_or_raise(status, body)

    async def _text_custom_request(self, method: str, path: str, **kw) -> tuple[int, dict]:
        """One `/text/custom/*` call, like `_send` plus one difference: a **read timeout** is `WorkerTimeout`,
        not a lost connection — reading a big repository's tree and GGUF headers legitimately takes a while,
        and the app answers 504 ("try again") instead of 503 ("the worker is not answering")."""
        try:
            r = await self._client.request(method, self._origin() + path, **kw)
        except httpx.ReadTimeout as e:
            raise WorkerTimeout(f"{self.base_url}{path} timed out") from e
        except (httpx.ConnectError, httpx.ConnectTimeout) as e:
            raise WorkerOffline(f"unreachable at {self.base_url}: {type(e).__name__}") from e
        except httpx.TransportError as e:
            raise WorkerOffline(f"connection to {self.base_url} lost: {type(e).__name__}") from e
        if r.status_code == 401:
            raise WorkerAuthError(f"{self.base_url} rejected the token (401)")
        return r.status_code, self._text_body(r)

    @staticmethod
    def _text_body(r: httpx.Response) -> dict:
        """The JSON body of one text route, as a dict — the strict helper needs the worker's own `code`."""
        try:
            body = r.json()
        except ValueError:
            body = {"error": r.text[:300]}
        return body if isinstance(body, dict) else {"error": str(body)[:300]}

    # --- stage MT: text-to-speech (worker/cuda/README.md "Text-to-speech") — our CUDA worker's routes ---
    async def _tts_call(self, method: str, path: str, timeout: float = 15.0, **kw) -> dict:
        """One JSON `/tts/*` call: the body, or `_tts_raise`'s typed error (404 on an old worker = not_supported).
        A read timeout is `WorkerTimeout`, not a lost connection."""
        try:
            r = await self._client.request(method, self._origin() + path, timeout=httpx.Timeout(timeout, connect=5.0),
                                           **kw)
        except httpx.ReadTimeout as e:
            raise WorkerTimeout(f"{self.base_url}{path} timed out") from e
        except (httpx.ConnectError, httpx.ConnectTimeout) as e:
            raise WorkerOffline(f"unreachable at {self.base_url}: {type(e).__name__}") from e
        except httpx.TransportError as e:
            raise WorkerOffline(f"connection to {self.base_url} lost: {type(e).__name__}") from e
        if r.status_code == 401:
            raise WorkerAuthError(f"{self.base_url} rejected the token (401)")
        body = self._text_body(r)
        if r.status_code >= 400:
            _tts_raise(r.status_code, body)
        return body

    async def tts_status(self) -> dict | None:
        """`/health`'s `tts` block ({supported, installed, loaded, state, vram_mb}); None when the worker has none
        (a worker from before stage MT, or a plain OpenAI-compatible server)."""
        h = await self._tts_call("GET", "/health", timeout=3.0)
        return h["tts"] if isinstance(h.get("tts"), dict) else None

    async def tts_models(self) -> dict:
        """`GET /tts/models`: {supported, reason, models[], download, runtime}."""
        return await self._tts_call("GET", "/tts/models", timeout=10.0)

    async def tts_download(self, model_id: str) -> dict:
        """202 started / 200 installed; 409 `busy` -> WorkerBusy, `refused` (card below 6 GB) -> WorkerTtsError."""
        return await self._tts_call("POST", "/tts/download", json={"model_id": model_id})

    async def tts_cancel_download(self) -> dict:
        """409 `not_running` when nothing downloads."""
        return await self._tts_call("POST", "/tts/download/cancel", content=b"")

    async def tts_delete(self, model_id: str, unload: bool = False) -> dict:
        """409 `loaded` (without unload) / `downloading` / busy; 404 `not_found` when not on disk."""
        return await self._tts_call("DELETE", "/tts/model", json={"model_id": model_id, "unload": bool(unload)},
                                    timeout=30.0)

    async def tts_load(self, model_id: str | None = None) -> dict:
        """Start the child: 404 `model_missing`, 503 `not_supported`, 507 (need_mb/free_mb in `.body`), 502
        `child_failed`, 504 `timeout`. The worker's ready wait is 60 s, so this call waits a little longer."""
        return await self._tts_call("POST", "/tts/load", json={"model_id": model_id} if model_id else {},
                                    timeout=90.0)

    async def tts_unload(self, if_idle: bool = False) -> dict:
        """Stop the TTS child. `if_idle=True` (MI) never waits: the worker answers 409 `speaking` while a sentence
        is spoken (raised as `WorkerTtsError` code `speaking`); without it the worker waits up to 5 s (the LM
        Studio proxy's form)."""
        if if_idle:
            return await self._tts_call("POST", "/tts/unload?if_idle=1", content=b"", timeout=10.0)
        return await self._tts_call("POST", "/tts/unload", content=b"", timeout=30.0)

    async def tts_speak(self, text: str, voice: str, lang: str, seed: int = TTS_SEED,
                        model_id: str | None = None, timeout: float | None = None,
                        first_byte_timeout: float | None = None) -> AsyncIterator[bytes]:
        """`POST /tts/speak`: raw PCM s16le 24 kHz mono, streamed in whole 2-byte samples as the worker makes it.

        `voice` is the worker's `male`/`female`, `lang` `en`/`ar`. `timeout` (default TTS_ENGINE_TIMEOUT_SEC,
        20 s) is the longest wait between bytes; `first_byte_timeout` (default: `timeout`) the longest wait for the
        first one — the worker auto-loads its model before it answers, so a cold load needs TTS_FIRST_BYTE_SEC. A
        stated `X-Sample-Rate` other than 24000 is WorkerTtsError("error"). Errors: WorkerOffline / WorkerTimeout /
        WorkerAuthError / WorkerBusy (409 busy) / WorkerTtsError (413 text_too_long, 422 unknown_voice…, 409
        model_missing, 507 vram_insufficient, 502 child_failed, 504 timeout, 503/404 not_supported). The text is
        never logged or put in a message."""
        payload = {"text": text, "voice": voice, "lang": lang, "seed": int(seed)}
        if model_id:
            payload["model_id"] = model_id
        wait = tts_timeout() if timeout is None else float(timeout)
        first = wait if first_byte_timeout is None else max(wait, float(first_byte_timeout))
        try:
            async with self._client.stream("POST", self._origin() + "/tts/speak", json=payload,
                                           timeout=httpx.Timeout(connect=5.0, read=first, write=10.0,
                                                                 pool=5.0)) as r:
                if r.status_code == 401:
                    raise WorkerAuthError(f"{self.base_url} rejected the token (401)")
                if r.status_code >= 400:
                    raw = await r.aread()
                    try:
                        body = json.loads(raw) if raw else {}
                    except ValueError:
                        body = {}
                    _tts_raise(r.status_code, body if isinstance(body, dict) else {})
                rate = r.headers.get("x-sample-rate")
                if rate is not None and rate.strip() != "24000":
                    log.warning("tts: %s/tts/speak answered an unexpected sample rate", self.base_url)
                    raise WorkerTtsError("error", r.status_code)
                if r.headers.get("x-evicted-text-model") == "1":
                    log.info("tts: the worker unloaded its idle built-in text model to speak")
                async with aclosing(align_s16(r.aiter_bytes())) as pcm:
                    it = pcm.__aiter__()
                    got = False
                    while True:
                        try:
                            if got and first > wait:       # the read timeout is the long first-byte one
                                chunk = await asyncio.wait_for(it.__anext__(), wait)
                            else:
                                chunk = await it.__anext__()
                        except StopAsyncIteration:
                            break
                        except TimeoutError as e:
                            raise WorkerTimeout(f"{self.base_url}/tts/speak timed out") from e
                        got = True
                        yield chunk
        except httpx.ReadTimeout as e:
            raise WorkerTimeout(f"{self.base_url}/tts/speak timed out") from e
        except (httpx.ConnectError, httpx.ConnectTimeout) as e:
            raise WorkerOffline(f"unreachable at {self.base_url}: {type(e).__name__}") from e
        except httpx.TransportError as e:
            raise WorkerOffline(f"connection to {self.base_url} lost: {type(e).__name__}") from e

    async def detect(self, pcm_path: str, start_byte: int, length: int, model: str | None = None) -> dict:
        """Transcribe the window with verbose_json and no prompt: `language`, its real `probability` and the
        worker's top-5 `probs` (`{code: p}`; `{}` for a worker that does not send them — then `probability` is
        None, never a made-up 1.0, so the caller treats the guess as unverified)."""
        if not self.verbose_ok:
            return {"language": None, "probability": None, "probs": {}}
        res = await self.transcribe(pcm_path, None, "", length / 4 / 16000, start_byte=start_byte, length=length,
                                    model=model)
        lang = res.get("language")
        return {"language": lang, "probability": res.get("language_probability") if lang else None,
                "probs": res.get("language_probs") or {}}

    async def transcribe(self, pcm_path: str, language: str | None, prompt: str, audio_sec: float,
                         start_byte: int = 0, length: int | None = None, model: str | None = None,
                         task: str = "transcribe", words: bool = False) -> dict:
        """`task='translate'` (P8) posts to `/audio/translations` (the OpenAI route our CUDA worker also serves)
        with the same `task` form field; a transcription's request is unchanged."""
        import time as _time
        length = (os.path.getsize(pcm_path) - start_byte) if length is None else length
        wav = await pcm_to_wav(pcm_path, start_byte, length)
        route = "/audio/translations" if task == "translate" else "/audio/transcriptions"
        timeout = httpx.Timeout(connect=5.0, read=max(600.0, audio_sec * 3 + 120), write=120.0, pool=5.0)
        t0 = _time.monotonic()
        for fmt in (("verbose_json", "json") if self.verbose_ok else ("json",)):
            data = {"model": model or self.model, "response_format": fmt}
            if language:
                data["language"] = language
            if prompt:
                data["prompt"] = prompt
            if task == "translate":
                data["task"] = "translate"
            if words and fmt == "verbose_json":      # P4 S2: only a verbose answer can carry word times
                data["timestamp_granularities[]"] = ["segment", "word"]
            r = await self._send("POST", f"{self.base_url}{route}", data=data,
                                 files={"file": ("chunk.wav", wav, "audio/wav")}, timeout=timeout)
            if r.status_code == 400 and "timestamp_granularities[]" in data:
                del data["timestamp_granularities[]"]    # a generic server that rejects the field: retry once without it
                r = await self._send("POST", f"{self.base_url}{route}", data=data,
                                     files={"file": ("chunk.wav", wav, "audio/wav")}, timeout=timeout)
            if r.status_code in (409, 429, 503):
                raise WorkerBusy(f"{self.base_url} is busy ({r.status_code}): {self._error(r)}")
            err = self._error(r)
            if r.status_code == 404 and "model_not_installed" in err.lower():
                raise WorkerModelNotInstalled(err)
            if r.status_code == 507:
                raise self._vram_error(r, err, data["model"])
            if r.status_code == 400 and fmt == "verbose_json" and "format" in err.lower():
                self.verbose_ok = False   # server doesn't do verbose_json: retry this chunk as json
                continue
            if r.status_code in (400, 413, 422) and self._json_message(r):   # not a proxy's HTML page
                raise WorkerRejected(err, r.status_code)
            if r.status_code >= 400:
                raise WorkerError(f"{self.base_url} returned {r.status_code}: {err}")
            return self._parse(r, audio_sec, _time.monotonic() - t0)
        raise WorkerError(f"{self.base_url} rejected both verbose_json and json")

    def _vram_error(self, r: httpx.Response, err: str, model: str) -> WorkerVramInsufficient:
        try:
            body = r.json()
        except ValueError:
            body = {}
        body = body if isinstance(body, dict) else {}
        need, free = body.get("need_mb"), body.get("free_mb")
        holders = body.get("holders") if isinstance(body.get("holders"), list) else []
        return WorkerVramInsufficient(
            f"not enough GPU memory on {self.base_url} for {model}: {self._vram_detail(r, err)}",
            need if isinstance(need, (int, float)) else None, free if isinstance(free, (int, float)) else None,
            holders)

    @staticmethod
    def _vram_detail(r: httpx.Response, fallback: str) -> str:
        try:
            body = r.json()
        except ValueError:
            return fallback
        if not isinstance(body, dict):
            return fallback
        need, free = body.get("need_mb"), body.get("free_mb")
        return f"need {need} MB, {free} MB free" if need is not None or free is not None else fallback

    def _parse(self, r: httpx.Response, audio_sec: float, wall: float) -> dict:
        try:
            body = r.json()
        except ValueError:
            body = {"text": r.text}
        if not isinstance(body, dict):
            body = {"text": str(body)}
        segs = body.get("segments")
        if isinstance(segs, list) and segs:
            segments = [{"start": float(s.get("start", 0)), "end": float(s.get("end", s.get("start", 0))),
                         "text": str(s.get("text", "")).strip(), **_scores(s)} for s in segs if isinstance(s, dict)]
        else:
            text = str(body.get("text", "")).strip()   # json / text only: one segment for the whole chunk
            segments = [{"start": 0.0, "end": round(audio_sec, 3), "text": text}] if text else []
        if isinstance(segs, list) and segs:
            attach_words(segments, body.get("words"))
        out = {"language": _lang_code(body.get("language")), "segments": segments,
               "processing_sec": round(wall, 3), "audio_sec": round(audio_sec, 3)}
        prob = body.get("language_probability")
        if isinstance(prob, (int, float)) and not isinstance(prob, bool):
            out["language_probability"] = float(prob)
        probs = body.get("language_probs")
        if isinstance(probs, dict):
            out["language_probs"] = {_lang_code(k) or str(k): float(v) for k, v in probs.items()
                                     if isinstance(v, (int, float)) and not isinstance(v, bool)}
        return out
