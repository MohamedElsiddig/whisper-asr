"""Stage MT fix round (review W1-W6, N1-N8; QA-MT-1/2 are in test_tts_qa.py): one test per fix. Fake engines, a
fake companion, fake workers and a fake Hugging Face — no network, no paid calls."""
import asyncio
import json
import logging
import os

import httpx
import pytest
from starlette.requests import Request
from wyoming.client import AsyncTcpClient
from wyoming.tts import Synthesize

from test_voice_models import SPEAK_AR, Hub, TtsWorker, fake_model, models
from test_wyoming_server import quiet_disconnect
from test_wyoming_tts_server import speak  # noqa: F401 - the fixture
from tts_fakes import SENTINEL, Companion, FakeTts, tts_app
from whisper_app import tts, voice_models as vm, wyoming_listeners
from whisper_app.tts import split_parts, stream_part
from whisper_app.tts_lfm3 import Lfm3Engine
from whisper_app.tts_paradee import ParadeeEngine
from whisper_app.utterance import EngineError
from whisper_app.voice_models import VoiceDownloader, VoiceError
from whisper_app.worker_client import (OpenAICompatWorker, WorkerTimeout, WorkerTtsError, align_s16,
                                       tts_first_byte_timeout)

FROM = 47600


@pytest.fixture
def tts_settings(settings):
    settings.wyoming_listen_host = "127.0.0.1"
    settings.wyoming_ports = f"{FROM}-{FROM + 99}"
    return settings


async def _events_until_eof(port: int, text: str) -> list:
    """Send one synthesize and read every event until the server closes the connection (None)."""
    c = AsyncTcpClient("127.0.0.1", port)
    await c.connect()
    try:
        await c.write_event(Synthesize(text=text).event())
        out = []
        while True:
            ev = await asyncio.wait_for(c.read_event(), 5)
            if ev is None:
                return out
            out.append(ev)
    finally:
        await quiet_disconnect(c)


# ---------------------------------------------------------------- W1: error before audio -> close
@pytest.mark.parametrize("make", [lambda: FakeTts(fail="offline"),
                                  lambda: FakeTts(max_part_chars=5)])     # 41+ parts -> text_too_long (N3)
async def test_w1_error_before_audio_closes_the_connection(speak, make):  # noqa: F811
    srv = await speak(make())
    text = "Hello." if srv.engine.fail else " ".join(["Hi."] * 50)
    evs = await _events_until_eof(srv.port, text)                         # times out if the socket stays open
    assert [e.type for e in evs] == ["error"]
    assert evs[0].data["code"] == ("offline" if srv.engine.fail else "text_too_long")


async def test_w1_audio_already_sent_keeps_audio_stop_and_the_connection(speak):  # noqa: F811
    srv = await speak(FakeTts(max_part_chars=20, per_part=1000, fail="offline", fail_at=1))
    c = AsyncTcpClient("127.0.0.1", srv.port)
    await c.connect()
    try:
        for _ in range(2):                                                # the connection still serves
            await c.write_event(Synthesize(text="First part here. Second part here.").event())
            while True:
                ev = await asyncio.wait_for(c.read_event(), 5)
                assert ev is not None
                if ev.type == "audio-stop":
                    break
            srv.engine.calls.clear()
    finally:
        await quiet_disconnect(c)


# ---------------------------------------------------------------- W2: the first byte may take a cold load
def test_w2_first_byte_timeout_env(monkeypatch):
    monkeypatch.delenv("TTS_FIRST_BYTE_SEC", raising=False)
    monkeypatch.delenv("TTS_ENGINE_TIMEOUT_SEC", raising=False)
    assert tts_first_byte_timeout() == 75.0 and wyoming_listeners.tts_test_timeout() == 90.0
    for bad in ("abc", "0", "-1"):
        monkeypatch.setenv("TTS_FIRST_BYTE_SEC", bad)
        assert tts_first_byte_timeout() == 75.0
    monkeypatch.setenv("TTS_FIRST_BYTE_SEC", "120")
    assert tts_first_byte_timeout() == 120.0 and wyoming_listeners.tts_test_timeout() == 135.0
    monkeypatch.setenv("TTS_FIRST_BYTE_SEC", "5")                         # never below the chunk wait
    assert tts_first_byte_timeout() == 20.0


async def test_w2_stream_part_waits_longer_only_for_the_first_block():
    slow_first = FakeTts(per_part=4, chunk=2)
    orig = slow_first.synthesize

    async def first_late(part, voice):
        await asyncio.sleep(0.3)
        async for c in orig(part, voice):
            yield c
    slow_first.synthesize = first_late
    assert b"".join([c async for c in stream_part(slow_first, "Hi.", "af_heart", 0.1, 1.0)]) != b""
    with pytest.raises(EngineError) as e:
        [c async for c in stream_part(slow_first, "Hi.", "af_heart", 0.1)]
    assert e.value.code == "timeout"
    stalls_later = FakeTts(per_part=4, chunk=2, delay=0.3)                # every block late, not only the first
    with pytest.raises(EngineError):
        [c async for c in stream_part(stalls_later, "Hi.", "af_heart", 0.1, 1.0)]


async def test_w2_wyoming_first_part_gets_the_first_byte_wait(speak):  # noqa: F811
    eng = FakeTts(per_part=4, chunk=4, max_part_chars=10)
    orig = eng.synthesize

    async def cold_first(part, voice):
        if not eng.calls:
            await asyncio.sleep(0.4)                                      # the cold load: first part only
        async for c in orig(part, voice):
            yield c
    eng.synthesize = cold_first
    srv = await speak(eng, engine_timeout_sec=0.2, first_byte_sec=2.0)
    evs = await _events_until_eof_or_stop(srv.port, "One here. Two here.")
    assert evs[-1].type == "audio-stop" and len(eng.calls) == 2


async def _events_until_eof_or_stop(port, text):
    c = AsyncTcpClient("127.0.0.1", port)
    await c.connect()
    try:
        await c.write_event(Synthesize(text=text).event())
        out = []
        while True:
            ev = await asyncio.wait_for(c.read_event(), 5)
            if ev is None:
                return out
            out.append(ev)
            if ev.type in ("audio-stop", "error"):
                return out
    finally:
        await quiet_disconnect(c)


def _worker(handler):
    return OpenAICompatWorker("http://gpu-laptop:9000/v1", "tok", None, transport=httpx.MockTransport(handler))


async def test_w2_tts_speak_read_timeout_is_the_first_byte_wait():
    seen = {}

    def handler(request):
        seen.update(request.extensions["timeout"])
        return httpx.Response(200, content=b"\x00\x00", headers={"X-Sample-Rate": "24000"})
    w = _worker(handler)
    assert b"".join([c async for c in w.tts_speak("x", "female", "ar", timeout=20, first_byte_timeout=75)])
    assert seen["read"] == 75.0
    await w.tts_speak("x", "female", "ar", timeout=20).__anext__()
    assert seen["read"] == 20.0


class _Trickle(httpx.AsyncByteStream):
    def __init__(self, gaps):
        self.gaps = gaps
        self.closed = False

    async def __aiter__(self):
        for gap in self.gaps:
            await asyncio.sleep(gap)
            yield b"\x01\x00"

    async def aclose(self):
        self.closed = True


async def test_w2_tts_speak_between_chunks_keeps_the_short_wait():
    stream = _Trickle([0.0, 0.5])
    w = _worker(lambda r: httpx.Response(200, stream=stream))
    with pytest.raises(WorkerTimeout):
        [c async for c in w.tts_speak("x", "female", "ar", timeout=0.1, first_byte_timeout=5)]
    assert stream.closed


class _Lfm3Client:
    def __init__(self, loaded):
        self.loaded, self.first = loaded, "unset"

    async def tts_status(self):
        return {"supported": True, "installed": True, "loaded": self.loaded, "state": "ready" if self.loaded
                else "stopped"}

    async def tts_speak(self, text, voice, lang, seed=0, model_id=None, timeout=None, first_byte_timeout=None):
        self.first = first_byte_timeout
        yield b"\x01\x00"


class _Pool:
    def __init__(self, client):
        self._c = client
        self.store = type("S", (), {"rows": lambda s: [{"id": "w1", "name": "gpu-laptop", "enabled": True}],
                                    "row": lambda s, wid: None})()

    def client(self, row):
        return self._c


@pytest.mark.parametrize("loaded,expected", [(False, 75.0), (True, None)])
async def test_w2_lfm3_asks_for_the_long_wait_only_when_not_loaded(monkeypatch, loaded, expected):
    monkeypatch.delenv("TTS_FIRST_BYTE_SEC", raising=False)
    monkeypatch.delenv("TTS_ENGINE_TIMEOUT_SEC", raising=False)
    client = _Lfm3Client(loaded)
    assert [c async for c in Lfm3Engine(_Pool(client)).synthesize("مرحبا", "ar_female")] == [b"\x01\x00"]
    assert client.first == expected


# ---------------------------------------------------------------- W3: LFM3 cancel with nothing running
async def test_w3_lfm3_cancel_not_running_is_not_downloading(tmp_path):
    class Idle(TtsWorker):
        async def tts_cancel_download(self):
            raise WorkerTtsError("not_running", 409, {"error": "not_running"})
    vms, _p = models(tmp_path, workers={"w1": Idle()})
    with pytest.raises(VoiceError) as e:
        await vms.cancel("lfm3-audio-2b-q8")
    assert (e.value.status, e.value.code) == (409, "not_downloading")


# ---------------------------------------------------------------- W4: stop when the client has gone
@pytest.mark.parametrize("path,body", [
    ("/v1/audio/speech", {"model": "paradee", "input": " ".join(["A long English sentence here."] * 30)}),
    ("/api/tts/sample", None)])
async def test_w4_wav_stops_between_parts_when_the_client_left(tts_settings, monkeypatch, path, body):
    async def gone(self):
        return True
    monkeypatch.setattr(Request, "is_disconnected", gone)
    if body is None:                                                      # the sample: a two-part fixed sentence
        monkeypatch.setitem(tts.SAMPLE, "en", "One sentence. " * 30)
        body = {"model": "paradee"}
    comp = Companion()
    async with tts_app(tts_settings, companion=comp) as h:
        r = await h.client.post(path, json=body)
    assert r.status_code == 499 and r.content == b"" and comp.synth_calls() == 1


# ---------------------------------------------------------------- W5: an unexpected error never sticks
async def test_w5_unexpected_error_fails_the_download_and_removes_parts(tmp_path, monkeypatch, caplog):
    model = fake_model()
    dl = VoiceDownloader(str(tmp_path), transport=Hub().transport())

    async def boom(client, m, vf, part):
        os.makedirs(os.path.dirname(part), exist_ok=True)
        with open(part, "wb") as f:
            f.write(b"half")
        raise RuntimeError(f"secret {SENTINEL}")
    monkeypatch.setattr(dl, "_fetch", boom)
    dl.start(model)
    await asyncio.wait_for(dl._task, 5)
    assert dl.state["status"] == "failed" and dl.state["error"] and not dl.running
    leftovers = [f for _d, _s, files in os.walk(tmp_path) for f in files if f.endswith(".part")]
    assert leftovers == [] and "RuntimeError" in caplog.text and SENTINEL not in caplog.text


# ---------------------------------------------------------------- QA-MT-1 (engine side)
async def test_qa_mt1_paradee_engine_refuses_unencodable_text_without_a_call():
    comp = Companion()
    eng = ParadeeEngine("http://tts-paradee:8080", transport=httpx.MockTransport(comp))
    with pytest.raises(EngineError) as e:
        [c async for c in eng.synthesize("Hello \ud800 there", "af_heart")]
    assert e.value.code == "error" and comp.synth_calls() == 0
    await eng.aclose()


# ---------------------------------------------------------------- QA-MT-2 (DELETE side)
async def test_qa_mt2_delete_during_the_post_verify_load_is_not_downloading(tmp_path, monkeypatch):
    monkeypatch.setitem(vm.REGISTRY, "paradee-8m-v1.2", fake_model())
    vms, p = models(tmp_path)
    gate = asyncio.Event()

    async def slow_load():
        await gate.wait()
    p.load = slow_load
    await vms.download("paradee-8m-v1.2")
    for _ in range(250):
        if vms.downloader.state["status"] == "done":
            break
        await asyncio.sleep(0.02)
    assert vms.downloader.state["status"] == "done" and not vms.downloader.running
    try:
        assert (await vms.download("paradee-8m-v1.2"))[0] == 200
        out = await vms.delete("paradee-8m-v1.2")
        assert out["removed"] is True
    finally:
        gate.set()
        await vms.aclose()


# ---------------------------------------------------------------- N1: refused force-remove restores listeners
async def test_n1_refused_force_remove_reenables_the_listeners(tmp_path):
    class Speaking(TtsWorker):
        async def tts_delete(self, model_id, unload=False):
            raise WorkerTtsError("downloading", 409, {"error": "downloading"})
    vms, _p = models(tmp_path, listeners=[SPEAK_AR], workers={"w1": Speaking()})
    with pytest.raises(VoiceError) as e:
        await vms.delete("lfm3-audio-2b-q8", force=True)
    assert (e.value.status, e.value.code) == (409, "downloading")
    assert vms.listeners.rows()[0]["enabled"] is True
    assert vms.manager.applied == ["l2", "l2"]                            # stopped, then started again


# ---------------------------------------------------------------- N2: LFM3 already installed
async def test_n2_lfm3_download_already_installed_is_200(tmp_path):
    class Installed(TtsWorker):
        async def tts_download(self, model_id):
            return {"download": {"status": "done", "model_id": model_id}}
    vms, _p = models(tmp_path, workers={"w1": Installed()})
    status, row = await vms.download("lfm3-audio-2b-q8")
    assert status == 200 and row["state"] == "present"


# ---------------------------------------------------------------- N3: never drop text past the part cap
def test_n3_split_parts_refuses_more_parts_than_the_cap():
    text = "Short sentence here. " * 100
    assert len(split_parts(text, 25, max_parts=100)) == 100
    with pytest.raises(EngineError) as e:
        split_parts(text, 25)
    assert e.value.code == "text_too_long"


# ---------------------------------------------------------------- N4: the sample rate the worker states
@pytest.mark.parametrize("rate,ok", [("24000", True), (None, True), ("16000", False), ("x", False)])
async def test_n4_tts_speak_checks_the_sample_rate(rate, ok):
    headers = {"X-Sample-Rate": rate} if rate else {}
    w = _worker(lambda r: httpx.Response(200, content=b"\x01\x00", headers=headers))
    if ok:
        assert b"".join([c async for c in w.tts_speak("x", "female", "ar")]) == b"\x01\x00"
    else:
        with pytest.raises(WorkerTtsError) as e:
            [c async for c in w.tts_speak("x", "female", "ar")]
        assert e.value.code == "error"


# ---------------------------------------------------------------- N5: early stop closes the upstream at once
async def test_n5_align_s16_closes_its_upstream_on_early_stop():
    closed = []

    async def upstream():
        try:
            for _ in range(10):
                yield b"\x01\x00"
        finally:
            closed.append(True)
    gen = align_s16(upstream())
    assert await gen.__anext__() == b"\x01\x00"
    await gen.aclose()
    assert closed == [True]


async def test_n5_lfm3_cancel_closes_the_worker_stream():
    closed = []

    class Client(_Lfm3Client):
        async def tts_speak(self, *a, **kw):
            try:
                while True:
                    yield b"\x01\x00"
                    await asyncio.sleep(0.01)
            finally:
                closed.append(True)

    gen = Lfm3Engine(_Pool(Client(True))).synthesize("مرحبا", "ar_female")
    assert await gen.__anext__() == b"\x01\x00"
    await gen.aclose()
    assert closed == [True]


# ---------------------------------------------------------------- QA-MT-1 / no text leaks on the new paths
async def test_new_paths_never_log_the_text(tts_settings, caplog):
    caplog.set_level(logging.DEBUG)
    async with tts_app(tts_settings, companion=Companion()) as h:
        body = json.dumps({"model": "paradee", "input": f"Hi {SENTINEL}", "voice": "af_heart"})
        r = await h.client.post("/v1/audio/speech", content=body.replace("Hi", "Hi \\ud800"),
                                headers={"content-type": "application/json"})
    assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_input"
    assert SENTINEL not in r.text and SENTINEL not in caplog.text


# ---------------------------------------------------------------- the companion is optional (compose profile `tts`)
async def test_absent_companion_is_offline_with_a_real_client():
    """`docker compose up app` without the `tts` profile: no `tts-paradee` on the network at all. A real httpx client
    (no MockTransport) to a name that never resolves (`.invalid`, RFC 2606) must answer `offline`, not raise."""
    eng = ParadeeEngine("http://tts-paradee.invalid:8080", load_spec=lambda: {"dir": "/x", "files": []})
    assert await eng.state() == (False, "offline")
    with pytest.raises(EngineError) as e:
        async for _ in eng.synthesize("Hello there.", "af_heart"):
            pass
    assert e.value.code == "offline"
