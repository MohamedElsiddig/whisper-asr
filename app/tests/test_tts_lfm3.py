"""Stage MT: Lfm3Engine — voices, worker choice, state, streamed PCM and error mapping (fakes, no network)."""
import json
import logging

import httpx
import pytest

from whisper_app.tts import TtsVoice
from whisper_app.tts_lfm3 import Lfm3Engine
from whisper_app.utterance import EngineError
from whisper_app.worker_client import (OpenAICompatWorker, WorkerAuthError, WorkerBusy, WorkerClient, WorkerError,
                                       WorkerOffline, WorkerTimeout, WorkerTtsError)

SENTINEL = "SENTINEL-PHRASE-lfm3-4417 أهلا وسهلا"
READY = {"supported": True, "installed": True, "loaded": False, "state": "stopped", "vram_mb": 3300}


class FakeClient:
    """Duck-typed worker client: `tts_status` answers a block (or raises), `tts_speak` streams `chunks`."""

    def __init__(self, status=READY, chunks=(b"\x01\x00\x02\x00",), speak_error=None):
        self.status, self.chunks, self.speak_error = status, list(chunks), speak_error
        self.speak_calls: list[tuple] = []
        self.status_calls = 0

    async def tts_status(self):
        self.status_calls += 1
        if isinstance(self.status, Exception):
            raise self.status
        return self.status

    async def tts_speak(self, text, voice, lang, seed=424242, model_id=None, timeout=None, first_byte_timeout=None):
        self.speak_calls.append((text, voice, lang, seed, model_id))
        for c in self.chunks:
            yield c
        if self.speak_error is not None:
            raise self.speak_error


class FakeStore:
    def __init__(self, rows):
        self._rows = rows

    def rows(self):
        return list(self._rows)

    def row(self, wid):
        return next((r for r in self._rows if r["id"] == wid), None)


class FakePool:
    def __init__(self, rows, clients):
        self.store = FakeStore(rows)
        self.clients = clients

    def client(self, row):
        return self.clients[row["id"]]


def row(wid, enabled=True, kind="openai_compatible"):
    return {"id": wid, "name": f"worker {wid}", "kind": kind, "enabled": enabled}


def engine(clients: dict, rows=None, worker_id=None, **kw):
    rows = rows if rows is not None else [row(w) for w in clients]
    return Lfm3Engine(FakePool(rows, clients), worker_id, **kw)


async def speak(eng, part="مرحبا", voice="ar_female") -> bytes:
    return b"".join([c async for c in eng.synthesize(part, voice)])


# ---------------------------------------------------------------- GPU sharing before a spoken reply (2026-10-30)
class FakeGpuShare:
    """Records `prepare_need` calls (the TTS child is not in the worker's model list, so it passes its own size)."""

    def __init__(self, error=None):
        self.calls: list[dict] = []
        self.error = error

    async def prepare_need(self, **kw):
        self.calls.append(kw)
        if self.error is not None:
            raise self.error
        return {"outcome": "freed"}


async def test_a_stopped_engine_makes_room_on_the_card_first():
    """The chat model that just answered is still resident (the proxy's grace) — LFM3 needs its room back."""
    client, gpu = FakeClient(), FakeGpuShare()
    assert await speak(engine({"a": client}, gpu_share=gpu)) == b"\x01\x00\x02\x00"
    assert gpu.calls == [{"worker_id": "a", "need_mb": 3300, "model": "tts:lfm3-audio-2b-q8", "task": "tts"}]


async def test_a_loaded_engine_asks_for_nothing():
    client = FakeClient(status={**READY, "loaded": True, "state": "ready"})
    gpu = FakeGpuShare()
    await speak(engine({"a": client}, gpu_share=gpu))
    assert gpu.calls == []


async def test_a_failed_decision_still_speaks():
    """Best effort: GPU sharing raising must never lose the sentence."""
    client, gpu = FakeClient(), FakeGpuShare(error=RuntimeError("gpu share exploded"))
    assert await speak(engine({"a": client}, gpu_share=gpu)) == b"\x01\x00\x02\x00"
    assert client.speak_calls


async def test_no_gpu_sharing_configured_is_fine():
    client = FakeClient()
    assert await speak(engine({"a": client})) == b"\x01\x00\x02\x00"


# ---------------------------------------------------------------- descriptive
def test_constants_voices_and_program():
    e = engine({"a": FakeClient()})
    assert (e.engine, e.model_id, e.rate, e.width, e.channels, e.max_part_chars) == \
        ("lfm3", "lfm3-audio-2b-q8", 24000, 2, 1, 300)
    assert e.voices() == [TtsVoice("ar_female", "Arabic — female", ("ar",), "Q8_0", default=True),
                          TtsVoice("ar_male", "Arabic — male", ("ar",), "Q8_0", default=False),
                          TtsVoice("en_female", "English — female", ("en",), "Q8_0", default=False),
                          TtsVoice("en_male", "English — male", ("en",), "Q8_0", default=False)]
    assert e.program("Arabic voice") == {
        "attribution": {"name": "Liquid AI", "url": "https://huggingface.co/LiquidAI/LFM3-Audio-2B-GGUF"},
        "description": "LFM3-Audio 2B (English and Arabic voices)", "version": "Q8_0"}


# ---------------------------------------------------------------- synthesize
@pytest.mark.parametrize("voice,expected", [("ar_female", ("female", "ar")), ("ar_male", ("male", "ar")),
                                            ("en_female", ("female", "en")), ("en_male", ("male", "en"))])
async def test_voice_mapping_and_fixed_seed(voice, expected):
    c = FakeClient()
    await speak(engine({"a": c}), "نص", voice)
    assert c.speak_calls == [("نص", expected[0], expected[1], 424242, "lfm3-audio-2b-q8")]


@pytest.mark.parametrize("voice", ["female", "en_heart", "", "AR_FEMALE", "EN_MALE", "af_heart"])
async def test_unknown_voice_is_never_sent(voice):
    c = FakeClient()
    with pytest.raises(EngineError) as ei:
        await speak(engine({"a": c}), "x", voice)
    assert ei.value.code == "error" and c.speak_calls == [] and c.status_calls == 0


async def test_blank_part_is_never_sent():
    c = FakeClient()
    with pytest.raises(EngineError):
        await speak(engine({"a": c}), "   ")
    assert c.speak_calls == []


async def test_pcm_forwarded_and_aligned():
    c = FakeClient(chunks=[b"\x01", b"\x02\x03", b"\x04\x05\x06\x07", b"\x08\x09"])
    chunks = [ch async for ch in engine({"a": c}).synthesize("x", "ar_female")]
    assert all(len(ch) % 2 == 0 for ch in chunks)
    assert b"".join(chunks) == b"\x01\x02\x03\x04\x05\x06\x07\x08"   # trailing odd byte dropped


@pytest.mark.parametrize("err,code", [
    (WorkerTtsError("vram_insufficient", 507, {"need_mb": 3600, "free_mb": 100}), "no_vram"),
    (WorkerTtsError("model_missing", 409), "model_missing"),
    (WorkerTtsError("child_failed", 502), "offline"),
    (WorkerTtsError("timeout", 504), "timeout"),
    (WorkerTtsError("text_too_long", 413), "text_too_long"),
    (WorkerTtsError("unknown_voice", 422), "error"),
    (WorkerTtsError("invalid_text", 422), "error"),
    (WorkerTtsError("not_supported", 404), "engine_unavailable"),
    (WorkerTtsError("not_supported", 503), "engine_unavailable"),
    (WorkerBusy("busy"), "busy"),
    (WorkerOffline("refused"), "offline"),
    (WorkerAuthError("401"), "offline"),
    (WorkerTimeout("slow"), "timeout"),
    (WorkerError("odd"), "error"),
])
async def test_error_mapping(err, code):
    c = FakeClient(chunks=[], speak_error=err)
    with pytest.raises(EngineError) as ei:
        await speak(engine({"a": c}))
    assert ei.value.code == code


async def test_507_is_not_retried():
    """Owner default: TTS never evicts LM Studio — one call, then no_vram."""
    c = FakeClient(chunks=[], speak_error=WorkerTtsError("vram_insufficient", 507))
    with pytest.raises(EngineError):
        await speak(engine({"a": c}))
    assert len(c.speak_calls) == 1


# ---------------------------------------------------------------- worker choice
async def test_explicit_worker_is_used():
    a, b = FakeClient(), FakeClient()
    await speak(engine({"a": a, "b": b}, worker_id="b"))
    assert a.speak_calls == [] and len(b.speak_calls) == 1


async def test_explicit_worker_disabled_or_gone_is_offline_never_another():
    a, b = FakeClient(), FakeClient()
    e = engine({"a": a, "b": b}, rows=[row("a"), row("b", enabled=False)], worker_id="b")
    with pytest.raises(EngineError) as ei:
        await speak(e)
    assert ei.value.code == "offline" and a.speak_calls == []
    assert await e.state() == (False, "offline")
    gone = engine({"a": a}, worker_id="zzz")
    assert await gone.state() == (False, "offline")


async def test_explicit_worker_without_tts_is_unavailable():
    a = FakeClient(status=WorkerTtsError("not_supported"))
    e = engine({"a": a}, worker_id="a")
    with pytest.raises(EngineError) as ei:
        await speak(e)
    assert ei.value.code == "engine_unavailable"
    assert await e.state() == (False, "not_supported")


async def test_auto_picks_first_enabled_supported():
    native = FakeClient(status=WorkerTtsError("not_supported"))
    old = FakeClient(status=None)                        # an older CUDA worker: no tts block
    unsupported = FakeClient(status={**READY, "supported": False})
    off = FakeClient(status=WorkerOffline("down"))
    disabled = FakeClient()
    good, later = FakeClient(), FakeClient()
    rows = [row("n", kind="native"), row("o"), row("u"), row("f"), row("d", enabled=False), row("g"), row("l")]
    e = engine({"n": native, "o": old, "u": unsupported, "f": off, "d": disabled, "g": good, "l": later}, rows=rows)
    await speak(e)
    assert len(good.speak_calls) == 1
    assert later.speak_calls == [] and disabled.speak_calls == [] and disabled.status_calls == 0


async def test_auto_none_is_offline():
    assert await engine({}).state() == (False, "offline")
    with pytest.raises(EngineError) as ei:
        await speak(engine({}))
    assert ei.value.code == "offline"
    down = engine({"a": FakeClient(status=WorkerOffline("down"))})
    assert await down.state() == (False, "offline")


async def test_auto_only_unsupported_workers():
    e = engine({"a": FakeClient(status=None), "b": FakeClient(status={**READY, "supported": False})})
    assert await e.state() == (False, "not_supported")
    with pytest.raises(EngineError) as ei:
        await speak(e)
    assert ei.value.code == "engine_unavailable"


async def test_real_native_client_is_not_supported():
    """The Mac's WorkerClient through the engine: nothing is sent, the reason is not_supported."""
    sent = []
    native = WorkerClient("http://host.docker.internal:9001", "t",
                          transport=httpx.MockTransport(lambda r: sent.append(r) or httpx.Response(200, json={})))
    e = engine({"m": native}, rows=[row("m", kind="native")])
    assert await e.state() == (False, "not_supported")
    assert sent == []
    await native.aclose()


async def test_status_is_cached_and_dropped_after_offline():
    c = FakeClient(chunks=[], speak_error=WorkerOffline("down"))
    e = engine({"a": c}, status_ttl=60)
    await e.state()
    await e.state()
    assert c.status_calls == 1
    with pytest.raises(EngineError):
        await speak(e)
    await e.state()
    assert c.status_calls == 2          # the failed call forgot the cached status


# ---------------------------------------------------------------- state
@pytest.mark.parametrize("block,expected", [
    (READY, (True, None)),
    ({**READY, "state": "ready", "loaded": True}, (True, None)),
    ({**READY, "installed": False}, (False, "model_missing")),
    ({**READY, "state": "starting"}, (False, "loading")),
    ({**READY, "state": "failed"}, (False, "offline")),
    ({**READY, "supported": False, "state": "not_supported"}, (False, "not_supported")),
])
async def test_state_from_health_block(block, expected):
    assert await engine({"a": FakeClient(status=block)}).state() == expected


# ---------------------------------------------------------------- end to end through the real client
async def test_end_to_end_with_openai_compat_client_and_no_text_in_logs(caplog):
    caplog.set_level(logging.DEBUG)
    bodies = []

    def handler(request):
        if request.url.path == "/health":
            return httpx.Response(200, json={"status": "ok", "tts": READY})
        bodies.append(json.loads(request.content))
        if len(bodies) == 1:
            return httpx.Response(200, content=b"\x10\x00\x20\x00\x30", headers={"X-Evicted-Text-Model": "1"})
        return httpx.Response(507, json={"error": "vram_insufficient", "need_mb": 3600, "free_mb": 10})
    client = OpenAICompatWorker("http://gpu-laptop:9000/v1", "tok", None, transport=httpx.MockTransport(handler))
    e = engine({"a": client})
    assert await speak(e, SENTINEL, "ar_male") == b"\x10\x00\x20\x00"
    assert bodies[0] == {"text": SENTINEL, "voice": "male", "lang": "ar", "seed": 424242,
                         "model_id": "lfm3-audio-2b-q8"}
    with pytest.raises(EngineError) as ei:
        await speak(e, SENTINEL, "ar_female")
    assert ei.value.code == "no_vram" and SENTINEL not in str(ei.value) and SENTINEL not in ei.value.message
    assert len(bodies) == 2
    assert any(r.name.startswith("whisper_app") for r in caplog.records)
    assert SENTINEL not in caplog.text
    await client.aclose()
