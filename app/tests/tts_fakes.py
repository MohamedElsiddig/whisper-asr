"""Stage MT test helpers: fake text-to-speech engines (no companion, no worker) with the real voice catalogues."""
import asyncio
import contextlib
import json

import httpx

from whisper_app.tts import CHANNELS, RATE, WIDTH, TtsVoice
from whisper_app.tts_lfm3 import VOICES as LFM3_VOICES
from whisper_app.tts_paradee import ATTRIBUTION, DESCRIPTION, VOICES as PARADEE_VOICES
from whisper_app.tts_supertonic import (ATTRIBUTION as ST_ATTRIBUTION, DESCRIPTION as ST_DESCRIPTION,
                                        MODEL_ID as ST_MODEL, VOICES as SUPERTONIC_VOICES)
from whisper_app.utterance import EngineError

SENTINEL = "zebra-sentinel-4471 the secret phrase"


class FakeTts:
    """Speaks `per_part` bytes of a ramp per part, in `chunk`-byte blocks. `fail` = EngineError code raised before
    any audio of part number `fail_at` (0-based); `delay` = seconds before each block."""

    rate, width, channels = RATE, WIDTH, CHANNELS

    def __init__(self, engine="paradee", *, voices=None, max_part_chars=350, per_part=10_000, chunk=3_000,
                 fail=None, fail_at=0, delay=0.0, ready=(True, None), model_id=None):
        self.engine = engine
        self.model_id = model_id or {"paradee": "paradee-8m-v1.2", "supertonic": ST_MODEL}.get(
            engine, "lfm3-audio-2b-q8")
        self._voices = list(voices if voices is not None else {"paradee": PARADEE_VOICES,
                                                               "supertonic": SUPERTONIC_VOICES}.get(engine,
                                                                                                    LFM3_VOICES))
        self.max_part_chars, self.per_part, self.chunk = max_part_chars, per_part, chunk
        self.fail, self.fail_at, self.delay, self.ready = fail, fail_at, delay, ready
        self.calls: list[tuple[str, str]] = []
        self.closed = 0

    def voices(self):
        return list(self._voices)

    def program(self, listener_name):
        if self.engine == "paradee":
            return {"attribution": dict(ATTRIBUTION), "description": DESCRIPTION, "version": "1.2"}
        if self.engine == "supertonic":
            return {"attribution": dict(ST_ATTRIBUTION), "description": ST_DESCRIPTION, "version": "3"}
        return {"attribution": {"name": "Liquid AI", "url": "https://huggingface.co/LiquidAI/LFM3-Audio-2B-GGUF"},
                "description": "LFM3-Audio 2B (English voices)", "version": "Q8_0"}

    async def state(self):
        return self.ready

    async def synthesize(self, part, voice):
        n = len(self.calls)
        self.calls.append((part, voice))
        try:
            if self.fail is not None and n == self.fail_at:
                raise EngineError(self.fail)
            data = bytes((i % 251) for i in range(self.per_part))
            for i in range(0, len(data), self.chunk):
                if self.delay:
                    await asyncio.sleep(self.delay)
                yield data[i:i + self.chunk]
        finally:
            self.closed += 1


def fake_lfm3(**kw) -> FakeTts:
    return FakeTts("lfm3", max_part_chars=300, **kw)


def fake_supertonic(**kw) -> FakeTts:
    return FakeTts("supertonic", max_part_chars=150, **kw)


class Companion:
    """A fake tts-paradee companion for the app's ParadeeEngine (httpx MockTransport handler)."""

    def __init__(self, loaded=True, pcm=b"\x01\x00" * 12_000, synth_status=200):
        self.loaded, self.pcm, self.synth_status = loaded, pcm, synth_status
        self.paths: list[str] = []
        self.loads: list[dict] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.paths.append(path)
        if path == "/health":
            return httpx.Response(200, json={"loaded": self.loaded, "loading": False})
        if path == "/load":
            self.loads.append(json.loads(request.content))
            self.loaded = True
            return httpx.Response(200, json={"loaded": True, "warm_ms": 3})
        if path == "/unload":
            self.loaded = False
            return httpx.Response(200, json={"loaded": False, "was_loaded": True})
        if path == "/synthesize":
            if not self.loaded:
                return httpx.Response(409, json={"error": "not_loaded"})
            if self.synth_status != 200:
                return httpx.Response(self.synth_status, json={"error": "synthesis_failed"})
            return httpx.Response(200, content=self.pcm, headers={"content-type": "audio/L16;rate=24000"})
        return httpx.Response(404)

    def synth_calls(self) -> int:
        return self.paths.count("/synthesize")


class StCompanion(Companion):
    """A fake companion that also speaks Supertonic (`model: "supertonic"`): `st=False` is an old image without the
    `supertonic` /health block. `st_bodies` = the /synthesize bodies it was sent; `st_loads` / `st_unloads` likewise."""

    def __init__(self, *, st=True, st_loaded=True, **kw):
        super().__init__(**kw)
        self.st, self.st_loaded = st, st_loaded
        self.st_bodies: list[dict] = []
        self.st_loads: list[dict] = []
        self.st_unloads: list[dict] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        body = json.loads(request.content) if request.content else {}
        if path == "/health":
            self.paths.append(path)
            out = {"loaded": self.loaded, "loading": False, "models": ["paradee", "supertonic"] if self.st
                   else ["paradee"]}
            if self.st:
                out["supertonic"] = {"loaded": self.st_loaded, "loading": False, "model_id": "supertonic-3",
                                     "voices": ["F1"], "lang": "ar"}
            return httpx.Response(200, json=out)
        if body.get("model") == "supertonic" and path in ("/load", "/unload", "/synthesize"):
            self.paths.append(path)
            if path == "/load":
                self.st_loads.append(body)
                self.st_loaded = True
                return httpx.Response(200, json={"loaded": True, "warm_ms": 3})
            if path == "/unload":
                self.st_unloads.append(body)
                was, self.st_loaded = self.st_loaded, False
                return httpx.Response(200, json={"loaded": False, "was_loaded": was})
            if not self.st_loaded:
                return httpx.Response(409, json={"error": "not_loaded"})
            self.st_bodies.append(body)
            return httpx.Response(200, content=self.pcm, headers={"content-type": "audio/L16;rate=24000"})
        return super().__call__(request)


@contextlib.asynccontextmanager
async def tts_app(settings, *, companion=None, hub=None, worker=None):
    """The real app (lifespan running) with a fake companion and a fake Hugging Face; yields (harness, client)."""
    from conftest import FakeWorker, Harness, Lifespan, no_local_text_server
    from whisper_app.main import create_app
    companion = companion or Companion()
    app = create_app(settings, worker=worker or FakeWorker(), text_transport=httpx.MockTransport(no_local_text_server),
                     tts_transport=httpx.MockTransport(companion),
                     tts_download_transport=httpx.MockTransport(hub) if hub else None)
    life = await Lifespan(app).__aenter__()
    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:9000")
    h = Harness(app, client, None)
    h.companion = companion
    try:
        yield h
    finally:
        await client.aclose()
        await life.__aexit__(None, None, None)


__all__ = ["FakeTts", "fake_lfm3", "fake_supertonic", "StCompanion", "SENTINEL", "TtsVoice", "Companion", "tts_app"]
