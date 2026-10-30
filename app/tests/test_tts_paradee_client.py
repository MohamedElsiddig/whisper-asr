"""Stage MT: ParadeeEngine (the app's client of the tts-paradee companion) against an httpx MockTransport."""
import json
import logging

import httpx
import pytest

from tts_fakes import SENTINEL
from whisper_app.tts_paradee import VOICES, ParadeeEngine
from whisper_app.utterance import EngineError

SPEC = {"dir": "/tts-models/paradee-8m-v1.2", "files": [{"name": "config.json", "sha256": "0" * 64}]}


class Companion:
    """A fake companion: `loaded` flips on /load; `load_status` / `synth_status` override answers."""

    def __init__(self, loaded=True, load_status=200, synth_status=200, pcm=b"\x01\x00" * 500):
        self.loaded, self.load_status, self.synth_status, self.pcm = loaded, load_status, synth_status, pcm
        self.requests: list[tuple[str, dict | None]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        self.requests.append((request.url.path, body))
        if request.url.path == "/health":
            return httpx.Response(200, json={"loaded": self.loaded, "loading": False, "model_id": "paradee-8m-v1.2"})
        if request.url.path == "/load":
            if self.load_status != 200:
                return httpx.Response(self.load_status, json={"error": "hash_mismatch"})
            self.loaded = True
            return httpx.Response(200, json={"loaded": True, "warm_ms": 5})
        if request.url.path == "/unload":
            self.loaded = False
            return httpx.Response(200, json={"loaded": False, "was_loaded": True})
        if request.url.path == "/synthesize":
            if not self.loaded:
                return httpx.Response(409, json={"error": "not_loaded"})
            if self.synth_status != 200:
                return httpx.Response(self.synth_status, json={"error": "unknown_voice"})
            return httpx.Response(200, content=self.pcm, headers={"content-type": "audio/L16;rate=24000"})
        return httpx.Response(404)


def engine(comp, spec=SPEC):
    return ParadeeEngine("http://tts-paradee:8080", transport=httpx.MockTransport(comp), load_spec=lambda: spec)


async def collect(eng, text="Hello.", voice="af_heart") -> bytes:
    return b"".join([c async for c in eng.synthesize(text, voice)])


def test_voices_are_exact():
    assert [(v.name, v.description, v.languages, v.version, v.default) for v in VOICES] == [
        ("af_heart", "American English — female", ("en",), "1.2", True),
        ("am_puck", "American English — male", ("en",), "1.2", False),
        ("bm_fable", "British English — male", ("en",), "1.2", False),
        ("bf_isabella", "British English — female", ("en",), "1.2", False)]
    p = ParadeeEngine("http://x").program("Speak EN")
    assert p["attribution"] == {"name": "Paradee", "url": "https://huggingface.co/sahilmahendrakar/Paradee-8M-v1.2"}
    assert p["version"] == "1.2" and p["description"]
    e = ParadeeEngine("http://x")
    assert (e.engine, e.model_id, e.rate, e.width, e.channels, e.max_part_chars) == (
        "paradee", "paradee-8m-v1.2", 24000, 2, 1, 350)


async def test_synthesize_streams_the_pcm():
    comp = Companion()
    eng = engine(comp)
    assert await collect(eng, "Hello.", "bm_fable") == comp.pcm
    assert comp.requests[-1] == ("/synthesize", {"text": "Hello.", "voice": "bm_fable", "speed": 1.0})
    await eng.aclose()


async def test_not_loaded_loads_once_then_retries():
    comp = Companion(loaded=False)
    eng = engine(comp)
    assert await collect(eng) == comp.pcm
    assert [p for p, _ in comp.requests] == ["/synthesize", "/load", "/synthesize"]
    assert comp.requests[1][1] == SPEC


async def test_not_loaded_without_the_model_is_model_missing():
    comp = Companion(loaded=False)
    eng = engine(comp, spec=None)
    with pytest.raises(EngineError) as e:
        await collect(eng)
    assert e.value.code == "model_missing" and "/load" not in [p for p, _ in comp.requests]


async def test_load_hash_mismatch_is_model_missing():
    comp = Companion(loaded=False, load_status=409)
    with pytest.raises(EngineError) as e:
        await collect(engine(comp))
    assert e.value.code == "model_missing"


async def test_connect_error_is_offline():
    def down(request):
        raise httpx.ConnectError("refused", request=request)
    eng = ParadeeEngine("http://tts-paradee:8080", transport=httpx.MockTransport(down), load_spec=lambda: SPEC)
    with pytest.raises(EngineError) as e:
        await collect(eng)
    assert e.value.code == "offline"
    assert await eng.state() == (False, "offline")


async def test_timeout_is_timeout():
    def slow(request):
        raise httpx.ReadTimeout("slow", request=request)
    eng = ParadeeEngine("http://x", transport=httpx.MockTransport(slow))
    with pytest.raises(EngineError) as e:
        await collect(eng)
    assert e.value.code == "timeout"


async def test_unknown_voice_and_bad_input_are_errors():
    eng = engine(Companion(synth_status=422))
    with pytest.raises(EngineError) as e:
        await collect(eng)
    assert e.value.code == "error"
    with pytest.raises(EngineError):
        await collect(engine(Companion()), voice="alloy")


@pytest.mark.parametrize("loaded,spec,expected", [(True, SPEC, (True, None)), (False, None, (False, "model_missing")),
                                                  (False, SPEC, (True, None))])
async def test_state(loaded, spec, expected):
    assert await engine(Companion(loaded=loaded), spec=spec).state() == expected


async def test_load_and_unload():
    comp = Companion(loaded=False)
    eng = engine(comp)
    assert (await eng.load())["loaded"] is True
    await eng.unload()
    assert comp.loaded is False
    with pytest.raises(EngineError) as e:
        await engine(comp, spec=None).load()
    assert e.value.code == "model_missing"


async def test_text_never_logged(caplog):
    caplog.set_level(logging.DEBUG)
    with pytest.raises(EngineError):
        await collect(engine(Companion(synth_status=500)), f"Say {SENTINEL}")
    assert SENTINEL not in caplog.text
