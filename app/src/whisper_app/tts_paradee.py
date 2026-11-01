"""Paradee (English text-to-speech) through the companion container (P10 stage MT, decisions #60/60b).

The companion (`tts/paradee/server.py`, compose service `tts-paradee`, no published port) holds the model; the app
downloads and checks the files (voice_models.py) and asks the companion to `/load` them. This engine speaks one
part per `/synthesize` call and streams the PCM (s16le, 24 kHz, mono) back.

Errors (utterance.EngineError): connection refused / DNS -> offline; 409 not_loaded -> one `/load` (when the model
is on disk) then one retry, else model_missing; 503 busy (the companion's queue wait ran out) -> busy; 422
unknown_voice -> error (voices are resolved before); text that cannot be encoded as UTF-8 -> error before any call;
timeout -> timeout. Never logs the text, and never puts it in an error.
"""
import logging
import os
import time
from typing import Callable

import httpx

from .tts import CHANNELS, RATE, WIDTH, TtsVoice, encodable
from .utterance import EngineError

log = logging.getLogger(__name__)

DEFAULT_URL = "http://tts-paradee:8080"
MODEL_ID = "paradee-8m-v1.2"
VERSION = "1.2"
HF_URL = "https://huggingface.co/sahilmahendrakar/Paradee-8M-v1.2"
ATTRIBUTION = {"name": "Paradee", "url": HF_URL}
DESCRIPTION = "Paradee v1.2 (distilled Kokoro-82M) — English TTS"
VOICES = (TtsVoice("af_heart", "American English — female", ("en",), VERSION, default=True),
          TtsVoice("am_puck", "American English — male", ("en",), VERSION),
          TtsVoice("bm_fable", "British English — male", ("en",), VERSION),
          TtsVoice("bf_isabella", "British English — female", ("en",), VERSION))
VOICE_NAMES = tuple(v.name for v in VOICES)
HEALTH_TTL_SEC = 2.0
LOAD_TIMEOUT_SEC = 120.0


def companion_url() -> str:
    return (os.environ.get("TTS_PARADEE_URL") or DEFAULT_URL).rstrip("/")


class ParadeeEngine:
    engine = "paradee"
    model_id = MODEL_ID
    rate = RATE
    width = WIDTH
    channels = CHANNELS
    max_part_chars = 350
    companion_model: str | None = None      # None: Paradee (no `model` field, old requests unchanged)
    log_name = "tts paradee"

    def __init__(self, base_url: str | None = None, *, transport: httpx.AsyncBaseTransport | None = None,
                 load_spec: Callable[[], dict | None] | None = None, timeout: float = 20.0):
        self.base_url = (base_url or companion_url()).rstrip("/")
        self.load_spec = load_spec or (lambda: None)     # {dir, files:[{name, sha256}]} when the model is on disk
        self.timeout = timeout
        self._transport = transport
        self._client = httpx.AsyncClient(base_url=self.base_url, transport=transport,
                                         timeout=httpx.Timeout(timeout, connect=3.0))
        self._health: tuple[float, dict | None] | None = None

    async def aclose(self) -> None:
        await self._client.aclose()

    # --- descriptive ---
    def voices(self) -> list[TtsVoice]:
        return list(VOICES)

    def program(self, listener_name: str) -> dict:
        return {"attribution": dict(ATTRIBUTION), "description": DESCRIPTION, "version": VERSION}

    # --- hooks the Supertonic subclass overrides ---
    def _model_field(self) -> dict:
        return {"model": self.companion_model} if self.companion_model else {}

    def _voice_names(self) -> tuple[str, ...]:
        return VOICE_NAMES

    def _synth_body(self, part: str, voice: str) -> dict:
        return {"text": part, "voice": voice, "speed": 1.0}

    # --- companion state ---
    async def health(self, *, fresh: bool = False) -> dict | None:
        """The companion's /health, or None when it cannot be reached (cached HEALTH_TTL_SEC)."""
        now = time.monotonic()
        if not fresh and self._health is not None and now - self._health[0] < HEALTH_TTL_SEC:
            return self._health[1]
        try:
            r = await self._client.get("/health", timeout=3.0)
            body = r.json() if r.status_code == 200 else None
            out = body if isinstance(body, dict) else None
        except (httpx.HTTPError, ValueError) as e:
            log.info("%s: companion unreachable (%s)", self.log_name, type(e).__name__)
            out = None
        self._health = (now, out)
        return out

    async def state(self) -> tuple[bool, str | None]:
        h = await self.health()
        if h is None:
            return False, "offline"
        if h.get("loaded"):
            return True, None
        if self.load_spec() is None:
            return False, "model_missing"
        if h.get("loading"):
            return False, "loading"
        return True, None                   # on disk, not loaded yet: the first request loads it

    async def load(self) -> dict:
        """Ask the companion to load the verified files (EngineError model_missing / offline / error)."""
        spec = self.load_spec()
        if spec is None:
            raise EngineError("model_missing")
        try:
            r = await self._client.post("/load", json={**spec, **self._model_field()}, timeout=LOAD_TIMEOUT_SEC)
        except httpx.TimeoutException as e:
            raise EngineError("timeout") from e
        except httpx.HTTPError as e:
            raise EngineError("offline") from e
        self._health = None
        if r.status_code == 200:
            try:
                out = r.json()
            except ValueError:
                out = None
            if not isinstance(out, dict):              # a 200 that isn't the companion's JSON answer
                log.warning("%s: load answered 200 without JSON", self.log_name)
                raise EngineError("error")
            return out
        code = _code(r)
        log.warning("%s: load refused (%s %s)", self.log_name, r.status_code, code)
        raise EngineError("model_missing" if code in ("hash_mismatch", "bad_files", "bad_dir") else "error")

    async def unload(self) -> None:
        try:
            await self._client.post("/unload", json=self._model_field() or None, timeout=10.0)
        except httpx.HTTPError as e:
            log.info("%s: unload not delivered (%s)", self.log_name, type(e).__name__)
        self._health = None

    # --- speech ---
    async def synthesize(self, part: str, voice: str):
        if voice not in self._voice_names() or not encodable(part) or not part.strip():
            raise EngineError("error")                  # incl. text that cannot be sent as UTF-8 (lone surrogate)
        for attempt in (0, 1):
            try:
                async with self._client.stream("POST", "/synthesize",
                                               json=self._synth_body(part, voice)) as r:
                    if r.status_code == 200:
                        async for chunk in r.aiter_bytes():
                            if chunk:
                                yield chunk
                        return
                    await r.aread()
                    code = _code(r)
            except httpx.TimeoutException as e:
                raise EngineError("timeout") from e
            except httpx.HTTPError as e:
                self._health = None
                log.info("%s: companion unreachable (%s)", self.log_name, type(e).__name__)
                raise EngineError("offline") from e
            if r.status_code == 409 and code == "not_loaded" and attempt == 0:
                await self.load()
                continue
            log.warning("%s: synthesize refused (%s %s)", self.log_name, r.status_code, code)
            if r.status_code == 503 and code == "busy":     # the companion's queue wait ran out
                raise EngineError("busy")
            if r.status_code == 409:
                raise EngineError("model_missing")
            raise EngineError("error")


def _code(r: httpx.Response) -> str:
    try:
        body = r.json()
    except ValueError:
        return ""
    return body.get("error", "") if isinstance(body, dict) and isinstance(body.get("error"), str) else ""


__all__ = ["ParadeeEngine", "VOICES", "VOICE_NAMES", "MODEL_ID", "ATTRIBUTION", "HF_URL", "companion_url"]
