"""Client for a transcription worker (docs/API-CONTRACT.md, "Worker").

The app only talks to workers through `TranscriptionWorker`. The worker HTTP contract is backend-neutral:
today's native `mlx` worker and the planned Docker `cuda`/`cpu` workers (ARCHITECTURE.md section 13) all
implement GET /health, POST /transcribe, /unload and /config, so `WorkerClient` works for any of them.
"""
import json
import os
from typing import AsyncIterator, Protocol
from urllib.parse import urlparse

import httpx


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


class WorkerAuthError(WorkerError):
    """X-Worker-Token rejected (401): app and worker .env disagree."""


class WorkerModelMissing(WorkerError):
    """The worker is up but its model files are missing (503 model_not_found); jobs stay queued."""


class WorkerModelNotInstalled(WorkerError):
    """The worker is fine but the requested non-default model isn't downloaded (404 model_not_installed): that job
    fails with a clear message; the worker and other jobs are unaffected."""


class TranscriptionWorker(Protocol):
    async def health(self) -> dict: ...
    async def set_config(self, idle_unload_min: float) -> dict: ...
    async def unload(self) -> dict: ...
    async def transcribe(self, pcm_path: str, language: str | None, prompt: str, audio_sec: float,
                         start_byte: int = 0, length: int | None = None, model: str | None = None) -> dict: ...
    async def detect(self, pcm_path: str, start_byte: int, length: int, model: str | None = None) -> dict: ...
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

    async def health(self) -> dict:
        return await self._request("GET", "/health", timeout=3.0)

    async def set_config(self, idle_unload_min: float) -> dict:
        return await self._request("POST", "/config", json={"idle_unload_min": idle_unload_min})

    async def unload(self) -> dict:
        return await self._request("POST", "/unload", content=b"")

    async def transcribe(self, pcm_path: str, language: str | None, prompt: str, audio_sec: float,
                         start_byte: int = 0, length: int | None = None, model: str | None = None) -> dict:
        """Send one chunk (byte range of the PCM file), streamed from disk. `model` = repo id (None = default)."""
        size = os.path.getsize(pcm_path) - start_byte if length is None else length

        async def body() -> AsyncIterator[bytes]:
            left = size
            with open(pcm_path, "rb") as f:
                f.seek(start_byte)
                while left > 0 and (chunk := f.read(min(1 << 20, left))):
                    left -= len(chunk)
                    yield chunk

        headers = {"Content-Length": str(size), "Content-Type": "application/octet-stream",
                   "X-Options": json.dumps({"language": language, "prompt": prompt,
                                            **({"model": model} if model else {})}, ensure_ascii=True)}
        # Generous read timeout: even at 1x realtime the job finishes within audio_sec + model load.
        # Watchdog timeout: ~1.5x the chunk's audio + 2 min (model load included); past it the call is a stall.
        timeout = httpx.Timeout(connect=5.0, read=audio_sec * 1.5 + 120, write=120.0, pool=5.0)
        return await self._request("POST", "/transcribe", content=body(), headers=headers, timeout=timeout)

    async def download(self, model_id: str | None = None) -> dict:
        return await self._request("POST", "/download", json={"model_id": model_id} if model_id else {})

    async def cancel_download(self) -> dict:
        return await self._request("POST", "/download/cancel", content=b"")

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
        return await self._request("POST", "/detect", content=body, timeout=httpx.Timeout(120.0, connect=5.0),
                                   headers=headers)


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

    async def _send(self, method: str, url: str, **kw) -> httpx.Response:
        try:
            r = await self._client.request(method, url, **kw)
        except (httpx.ConnectError, httpx.ConnectTimeout) as e:
            raise WorkerOffline(f"unreachable at {self.base_url}: {type(e).__name__}") from e
        except httpx.TransportError as e:
            raise WorkerOffline(f"connection to {self.base_url} lost: {type(e).__name__}") from e
        if r.status_code in (401, 403):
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

    async def models(self) -> list[str]:
        r = await self._send("GET", f"{self.base_url}/models", timeout=5.0)
        if r.status_code >= 400:
            raise WorkerError(f"GET /models returned {r.status_code}: {self._error(r)}")
        data = r.json()
        items = data.get("data", data.get("models", [])) if isinstance(data, dict) else data
        return [m["id"] if isinstance(m, dict) else str(m) for m in items]

    async def probe(self) -> dict:
        """Reachability: GET {url}/models, else the server root; plus /health if it exists (device info)."""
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
            h = await self._send("GET", self._origin() + "/health", timeout=3.0)
            if h.status_code < 400:
                info = h.json() if h.headers.get("content-type", "").startswith("application/json") else {}
                if isinstance(info, dict):
                    out["device"] = (info.get("device") or info.get("gpu") or info.get("gpu_name")
                                     or info.get("cuda_device"))
                    if isinstance(out["device"], dict):
                        out["device"] = out["device"].get("name")
        except (WorkerOffline, ValueError):
            pass
        return out

    async def health(self) -> dict:
        """Native-shaped health, so the Health pill works when this worker is the default."""
        p = await self.probe()
        return {"online": True, "backend": "openai_compatible", "model_present": True, "model_loaded": None,
                "busy": False, "device": p.get("device") or urlparse(self.base_url).netloc,
                "runtime": "openai-compatible", "model": self.model, "model_id": self.model,
                "model_path": self.base_url, "dtype": "", "active_mem_bytes": 0, "peak_mem_bytes": 0,
                "total_mem_bytes": 0, "idle_unload_min": None, "last_used_at": None, "uptime_sec": 0}

    async def set_config(self, idle_unload_min: float) -> dict:
        return await self.health()        # nothing to configure remotely

    async def unload(self) -> dict:
        return {}

    async def download(self, model_id: str | None = None) -> dict:
        raise WorkerError("model download is only available for native workers")

    async def cancel_download(self) -> dict:
        raise WorkerError("model download is only available for native workers")

    async def detect(self, pcm_path: str, start_byte: int, length: int, model: str | None = None) -> dict:
        """Transcribe the window with verbose_json and no prompt, and read `language` (no probability).
        `model` is ignored: the server uses its configured model."""
        if not self.verbose_ok:
            return {"language": None, "probability": None}
        res = await self.transcribe(pcm_path, None, "", length / 4 / 16000, start_byte=start_byte, length=length)
        lang = res.get("language")
        return {"language": lang, "probability": 1.0 if lang else None}

    async def transcribe(self, pcm_path: str, language: str | None, prompt: str, audio_sec: float,
                         start_byte: int = 0, length: int | None = None, model: str | None = None) -> dict:
        import time as _time
        length = (os.path.getsize(pcm_path) - start_byte) if length is None else length
        wav = await pcm_to_wav(pcm_path, start_byte, length)
        timeout = httpx.Timeout(connect=5.0, read=max(600.0, audio_sec * 3 + 120), write=120.0, pool=5.0)
        t0 = _time.monotonic()
        for fmt in (("verbose_json", "json") if self.verbose_ok else ("json",)):
            data = {"model": self.model, "response_format": fmt}
            if language:
                data["language"] = language
            if prompt:
                data["prompt"] = prompt
            r = await self._send("POST", f"{self.base_url}/audio/transcriptions", data=data,
                                 files={"file": ("chunk.wav", wav, "audio/wav")}, timeout=timeout)
            if r.status_code in (409, 429, 503):
                raise WorkerBusy(f"{self.base_url} is busy ({r.status_code}): {self._error(r)}")
            if r.status_code == 400 and fmt == "verbose_json" and "format" in self._error(r).lower():
                self.verbose_ok = False   # server doesn't do verbose_json: retry this chunk as json
                continue
            if r.status_code >= 400:
                raise WorkerError(f"{self.base_url} returned {r.status_code}: {self._error(r)}")
            return self._parse(r, audio_sec, _time.monotonic() - t0)
        raise WorkerError(f"{self.base_url} rejected both verbose_json and json")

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
                         "text": str(s.get("text", "")).strip()} for s in segs if isinstance(s, dict)]
        else:
            text = str(body.get("text", "")).strip()   # json / text only: one segment for the whole chunk
            segments = [{"start": 0.0, "end": round(audio_sec, 3), "text": text}] if text else []
        return {"language": _lang_code(body.get("language")), "segments": segments,
                "processing_sec": round(wall, 3), "audio_sec": round(audio_sec, 3)}
