"""Stage MT: the app's client for the CUDA worker's /tts/* routes (httpx MockTransport, no network)."""
import json
import logging

import httpx
import pytest

from whisper_app.worker_client import (TTS_SEED, OpenAICompatWorker, WorkerAuthError, WorkerBusy, WorkerClient,
                                       WorkerOffline, WorkerTimeout, WorkerTtsError, align_s16, tts_timeout)

SENTINEL = "SENTINEL-PHRASE-do-not-log-7731 مرحبا"


def make(handler, token="tok"):
    return OpenAICompatWorker("http://gpu-laptop:9000/v1", token, None, transport=httpx.MockTransport(handler))


class Recorder:
    def __init__(self, respond):
        self.respond = respond
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.respond(request)

    def body(self, i=-1) -> dict:
        raw = self.requests[i].content
        return json.loads(raw) if raw else {}


async def collect(it) -> bytes:
    return b"".join([c async for c in it])


# ---------------------------------------------------------------- speak
async def test_speak_body_headers_and_stream():
    pcm = bytes(range(256)) * 10
    rec = Recorder(lambda r: httpx.Response(200, content=pcm, headers={"X-Sample-Rate": "24000"}))
    c = make(rec)
    out = await collect(c.tts_speak("hello", "female", "ar", model_id="lfm3-audio-2b-q8"))
    assert out == pcm
    req = rec.requests[0]
    assert req.method == "POST" and req.url.path == "/tts/speak" and req.url.host == "gpu-laptop"
    assert req.headers["authorization"] == "Bearer tok"
    assert rec.body() == {"text": "hello", "voice": "female", "lang": "ar", "seed": TTS_SEED,
                          "model_id": "lfm3-audio-2b-q8"}
    await c.aclose()


async def test_speak_without_model_id_and_custom_seed():
    rec = Recorder(lambda r: httpx.Response(200, content=b"\x00\x01"))
    c = make(rec, token=None)
    await collect(c.tts_speak("x", "male", "en", seed=7))
    assert rec.body() == {"text": "x", "voice": "male", "lang": "en", "seed": 7}
    assert "authorization" not in rec.requests[0].headers


class OddStream(httpx.AsyncByteStream):
    def __init__(self, parts):
        self.parts = parts

    async def __aiter__(self):
        for p in self.parts:
            yield p


async def test_speak_aligns_odd_chunks():
    parts = [b"\x01", b"\x02\x03", b"\x04\x05\x06", b"", b"\x07"]   # 7 bytes: the last odd byte is dropped
    rec = Recorder(lambda r: httpx.Response(200, stream=OddStream(parts)))
    chunks = [ch async for ch in make(rec).tts_speak("x", "female", "ar")]
    assert all(len(ch) % 2 == 0 and ch for ch in chunks)
    assert b"".join(chunks) == b"\x01\x02\x03\x04\x05\x06"


async def test_align_s16_helper():
    async def src():
        for p in (b"a", b"b", b"cde", b"f"):
            yield p
    assert [c async for c in align_s16(src())] == [b"ab", b"cd", b"ef"]


@pytest.mark.parametrize("status,body,exc,code", [
    (413, {"error": "text_too_long"}, WorkerTtsError, "text_too_long"),
    (422, {"error": "unknown_voice", "message": "voice must be male or female"}, WorkerTtsError, "unknown_voice"),
    (422, {"error": "unknown_lang"}, WorkerTtsError, "unknown_lang"),
    (422, {"error": "invalid_text"}, WorkerTtsError, "invalid_text"),
    (409, {"error": "model_missing"}, WorkerTtsError, "model_missing"),
    (409, {"error": "busy", "busy": True}, WorkerBusy, None),
    (507, {"error": "vram_insufficient", "need_mb": 3600, "free_mb": 900}, WorkerTtsError, "vram_insufficient"),
    (502, {"error": "child_failed"}, WorkerTtsError, "child_failed"),
    (504, {"error": "timeout"}, WorkerTtsError, "timeout"),
    (503, {"error": "not_supported"}, WorkerTtsError, "not_supported"),
    (404, {"detail": "Not Found"}, WorkerTtsError, "not_supported"),   # a worker from before stage MT
])
async def test_speak_status_mapping(status, body, exc, code):
    c = make(lambda r: httpx.Response(status, json=body))
    with pytest.raises(exc) as ei:
        await collect(c.tts_speak(SENTINEL, "female", "ar"))
    if code is not None:
        assert ei.value.code == code and ei.value.status == status
    assert SENTINEL not in str(ei.value)


async def test_speak_507_keeps_numbers():
    c = make(lambda r: httpx.Response(507, json={"error": "vram_insufficient", "need_mb": 3600, "free_mb": 900}))
    with pytest.raises(WorkerTtsError) as ei:
        await collect(c.tts_speak("x", "female", "ar"))
    assert ei.value.body["need_mb"] == 3600 and ei.value.body["free_mb"] == 900


async def test_speak_401_is_auth_error():
    with pytest.raises(WorkerAuthError):
        await collect(make(lambda r: httpx.Response(401, json={"error": "unauthorized"})).tts_speak("x", "f", "ar"))


@pytest.mark.parametrize("err,exc", [
    (httpx.ConnectError("refused"), WorkerOffline),
    (httpx.ConnectTimeout("slow"), WorkerOffline),
    (httpx.ReadTimeout("no first byte"), WorkerTimeout),
    (httpx.RemoteProtocolError("dropped"), WorkerOffline),
])
async def test_speak_transport_errors(err, exc):
    def boom(request):
        raise err
    with pytest.raises(exc) as ei:
        await collect(make(boom).tts_speak(SENTINEL, "female", "ar"))
    assert SENTINEL not in str(ei.value)


async def test_speak_timeout_from_env(monkeypatch):
    seen = {}

    def handler(request):
        seen.update(request.extensions["timeout"])
        return httpx.Response(200, content=b"\x00\x00")
    monkeypatch.setenv("TTS_ENGINE_TIMEOUT_SEC", "7.5")
    await collect(make(handler).tts_speak("x", "female", "ar"))
    assert seen["read"] == 7.5 and seen["connect"] == 5.0
    await collect(make(handler).tts_speak("x", "female", "ar", timeout=3))
    assert seen["read"] == 3.0


def test_tts_timeout_default(monkeypatch):
    monkeypatch.delenv("TTS_ENGINE_TIMEOUT_SEC", raising=False)
    assert tts_timeout() == 20.0
    for bad in ("abc", "0", "-3"):
        monkeypatch.setenv("TTS_ENGINE_TIMEOUT_SEC", bad)
        assert tts_timeout() == 20.0


async def test_speak_never_logs_text(caplog):
    caplog.set_level(logging.DEBUG)
    ok = make(lambda r: httpx.Response(200, content=b"\x00\x00", headers={"X-Evicted-Text-Model": "1"}))
    await collect(ok.tts_speak(SENTINEL, "female", "ar"))
    for status in (413, 422, 507, 502, 404):
        c = make(lambda r, s=status: httpx.Response(s, json={"error": "x"}))
        with pytest.raises(Exception):
            await collect(c.tts_speak(SENTINEL, "female", "ar"))
    assert caplog.records, "the eviction note should have been logged"
    assert all(SENTINEL not in r.getMessage() for r in caplog.records)
    assert SENTINEL not in caplog.text


# ---------------------------------------------------------------- JSON routes
async def test_models_download_cancel_delete_load_unload_requests():
    def respond(r):
        if r.url.path == "/tts/models":
            return httpx.Response(200, json={"supported": True, "models": [], "download": {}, "runtime": {}})
        if r.url.path == "/tts/download":
            return httpx.Response(202, json={"download": {"status": "running"}})
        return httpx.Response(200, json={"ok": True})
    rec = Recorder(respond)
    c = make(rec)
    assert (await c.tts_models())["supported"] is True
    assert (await c.tts_download("lfm3-audio-2b-q8"))["download"]["status"] == "running"
    await c.tts_cancel_download()
    await c.tts_delete("lfm3-audio-2b-q8", unload=True)
    await c.tts_load("lfm3-audio-2b-q8")
    await c.tts_load()
    await c.tts_unload()
    calls = [(r.method, r.url.path) for r in rec.requests]
    assert calls == [("GET", "/tts/models"), ("POST", "/tts/download"), ("POST", "/tts/download/cancel"),
                     ("DELETE", "/tts/model"), ("POST", "/tts/load"), ("POST", "/tts/load"), ("POST", "/tts/unload")]
    assert rec.body(1) == {"model_id": "lfm3-audio-2b-q8"}
    assert rec.body(3) == {"model_id": "lfm3-audio-2b-q8", "unload": True}
    assert rec.body(4) == {"model_id": "lfm3-audio-2b-q8"}
    assert rec.body(5) == {}
    assert all(r.headers["authorization"] == "Bearer tok" for r in rec.requests)


@pytest.mark.parametrize("call", ["tts_models", "tts_cancel_download", "tts_unload", "tts_download", "tts_load",
                                  "tts_delete"])
async def test_old_worker_404_is_not_supported(call):
    c = make(lambda r: httpx.Response(404, json={"detail": "Not Found"}))
    args = ("lfm3-audio-2b-q8",) if call in ("tts_download", "tts_delete") else ()
    with pytest.raises(WorkerTtsError) as ei:
        await getattr(c, call)(*args)
    assert ei.value.code == "not_supported"
    assert "update the worker" in ei.value.body["message"]


@pytest.mark.parametrize("path,status,body,exc,code", [
    ("load", 404, {"error": "model_missing"}, WorkerTtsError, "model_missing"),
    ("load", 507, {"error": "vram_insufficient", "need_mb": 3600, "free_mb": 100}, WorkerTtsError,
     "vram_insufficient"),
    ("load", 502, {"error": "child_failed"}, WorkerTtsError, "child_failed"),
    ("load", 504, {"error": "timeout"}, WorkerTtsError, "timeout"),
    ("load", 503, {"error": "not_supported"}, WorkerTtsError, "not_supported"),
    ("delete", 404, {"error": "not_found"}, WorkerTtsError, "not_found"),
    ("delete", 409, {"error": "loaded"}, WorkerTtsError, "loaded"),
    ("delete", 409, {"error": "busy", "busy": True}, WorkerBusy, None),
    ("download", 409, {"error": "refused", "refused": True}, WorkerTtsError, "refused"),
    ("download", 409, {"error": "busy"}, WorkerBusy, None),
    ("download", 400, {"error": "unknown_model"}, WorkerTtsError, "unknown_model"),
])
async def test_json_route_status_mapping(path, status, body, exc, code):
    c = make(lambda r: httpx.Response(status, json=body))
    call = {"load": lambda: c.tts_load("lfm3-audio-2b-q8"),
            "delete": lambda: c.tts_delete("lfm3-audio-2b-q8"),
            "download": lambda: c.tts_download("lfm3-audio-2b-q8")}[path]
    with pytest.raises(exc) as ei:
        await call()
    if code is not None:
        assert ei.value.code == code


async def test_json_routes_offline_and_timeout():
    def refuse(r):
        raise httpx.ConnectError("refused")

    def slow(r):
        raise httpx.ReadTimeout("slow")
    with pytest.raises(WorkerOffline):
        await make(refuse).tts_models()
    with pytest.raises(WorkerTimeout):
        await make(slow).tts_load()


async def test_tts_status_reads_health_block():
    block = {"supported": True, "installed": True, "loaded": False, "state": "stopped", "vram_mb": 3300}
    rec = Recorder(lambda r: httpx.Response(200, json={"status": "ok", "tts": block}))
    assert await make(rec).tts_status() == block
    assert rec.requests[0].url.path == "/health"
    old = make(lambda r: httpx.Response(200, json={"status": "ok"}))
    assert await old.tts_status() is None


async def test_health_forwards_tts_block_from_our_worker():
    block = {"supported": True, "installed": False, "loaded": False, "state": "stopped", "vram_mb": 3300}

    def respond(r):
        if r.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": "large-v3-turbo"}]})
        if r.url.path == "/health":
            return httpx.Response(200, json={"backend": "cuda", "models_root": "/models", "tts": block})
        return httpx.Response(404, json={})
    h = await make(respond).health()
    assert h["tts"] == block


async def test_health_drops_tts_from_a_plain_server():
    def respond(r):
        if r.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": "whisper-1"}]})
        if r.url.path == "/health":
            return httpx.Response(200, json={"tts": {"supported": True}})
        return httpx.Response(404, json={})
    assert "tts" not in await make(respond).health()


# ---------------------------------------------------------------- native Mac worker
async def test_native_worker_has_no_tts():
    sent = []
    c = WorkerClient("http://host.docker.internal:9001", "t",
                     transport=httpx.MockTransport(lambda r: sent.append(r) or httpx.Response(200, json={})))
    for call, args in (("tts_status", ()), ("tts_models", ()), ("tts_download", ("m",)),
                       ("tts_cancel_download", ()), ("tts_delete", ("m",)), ("tts_load", ()), ("tts_unload", ())):
        with pytest.raises(WorkerTtsError) as ei:
            await getattr(c, call)(*args)
        assert ei.value.code == "not_supported"
    with pytest.raises(WorkerTtsError) as ei:
        await collect(c.tts_speak(SENTINEL, "female", "ar"))
    assert ei.value.code == "not_supported"
    assert sent == []
    await c.aclose()
