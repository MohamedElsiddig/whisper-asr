"""Stage MT: /api/tts/* and /v1/audio/speech through the real app (fake companion, fake Hugging Face, the fake
built-in worker without text-to-speech). No network, no paid calls."""
import base64
import io
import json
import logging
import wave

import httpx
import pytest

from test_voice_models import A, Hub, fake_model
from tts_fakes import SENTINEL, Companion, tts_app
from whisper_app import voice_models as vm

PASSWORD = "let-me-in-42"
LAN = ("192.168.1.50", 40000)
FROM = 47300


@pytest.fixture
def tts_settings(settings):
    settings.wyoming_listen_host = "127.0.0.1"
    settings.wyoming_ports = f"{FROM}-{FROM + 99}"
    return settings


def wav_info(data: bytes):
    with wave.open(io.BytesIO(data)) as w:
        return w.getframerate(), w.getsampwidth(), w.getnchannels(), w.getnframes()


async def wait_row(client, mid, state, timeout=5.0):
    import asyncio
    deadline = asyncio.get_running_loop().time() + timeout
    while True:
        rows = (await client.get("/api/tts/models")).json()["models"]
        row = next(r for r in rows if r["id"] == mid)
        if row["state"] == state:
            return row
        assert asyncio.get_running_loop().time() < deadline, row
        await asyncio.sleep(0.02)


# ---------------------------------------------------------------- models
async def test_models_list(tts_settings):
    async with tts_app(tts_settings, companion=Companion(loaded=False)) as h:
        r = await h.client.get("/api/tts/models")
    assert r.status_code == 200
    body = r.json()
    assert body["sample"]["en"].startswith("Hello, I'm your Home Assistant voice.") and body["sample"]["ar"]
    by = {m["id"]: m for m in body["models"]}
    p = by["paradee-8m-v1.2"]
    for key in ("id", "engine", "label", "languages", "runs_on", "host", "size_bytes", "vram_mb", "licence",
                "licence_url", "repo", "revision", "voices", "state", "reason", "download", "used_by", "engine_state"):
        assert key in p, key
    assert (p["state"], p["runs_on"], p["size_bytes"], p["licence"]) == ("absent", "cpu", 8462119 + 1827,
                                                                         "Apache-2.0")
    assert p["engine_state"] == {"ready": False, "reason": "model_missing"}
    assert [v["name"] for v in p["voices"]] == ["af_heart", "am_puck", "bm_fable", "bf_isabella"]
    assert set(by) == {"paradee-8m-v1.2", "supertonic-3"}                 # S5: no LFM3 row


async def test_download_then_delete_in_use_then_force(tts_settings, monkeypatch):
    monkeypatch.setitem(vm.REGISTRY, "paradee-8m-v1.2", fake_model())
    comp = Companion(loaded=False)
    async with tts_app(tts_settings, companion=comp, hub=Hub().handler) as h:
        r = await h.client.post("/api/tts/models/paradee-8m-v1.2/download")
        assert r.status_code == 202 and r.json()["state"] == "downloading"
        row = await wait_row(h.client, "paradee-8m-v1.2", "present")
        assert row["download"]["status"] == "done" and comp.loads and comp.loads[0]["dir"].endswith(
            "paradee-8m-v1.2")
        lst = await h.client.post("/api/wyoming/listeners", json={"type": "tts", "name": "Speak EN",
                                                                   "port": FROM + 4, "engine": "paradee"})
        assert lst.status_code == 201, lst.text
        lid = lst.json()["id"]
        assert lst.json()["model"] == "paradee-8m-v1.2" and lst.json()["state"] == "listening"
        r = await h.client.delete("/api/tts/models/paradee-8m-v1.2")
        assert r.status_code == 409
        assert r.json()["code"] == "model_in_use" and r.json()["error"] == "This will stop Speak EN."
        assert r.json()["listeners"] == [{"id": lid, "name": "Speak EN"}]
        r = await h.client.delete("/api/tts/models/paradee-8m-v1.2?force=1")
        assert r.status_code == 200 and r.json() == {"removed": True, "stopped": [{"id": lid, "name": "Speak EN"}]}
        one = (await h.client.get(f"/api/wyoming/listeners/{lid}")).json()
        assert one["enabled"] is False and one["state"] == "off"
        assert (await wait_row(h.client, "paradee-8m-v1.2", "absent"))["used_by"][0]["enabled"] is False


async def test_download_refusals(tts_settings):
    async with tts_app(tts_settings) as h:
        assert (await h.client.post("/api/tts/models/nope/download")).status_code == 404
        assert (await h.client.post("/api/tts/models/lfm3-audio-2b-q8/download")).status_code == 404   # retired (S5)
        r = await h.client.post("/api/tts/models/paradee-8m-v1.2/download/cancel")
        assert r.status_code == 409 and r.json()["code"] == "not_downloading"
        r = await h.client.post("/api/tts/models/paradee-8m-v1.2/download", headers={"Origin": "http://evil.example"})
        assert r.status_code == 403


# ---------------------------------------------------------------- sample
async def test_sample_is_a_wav_and_cached(tts_settings, monkeypatch):
    monkeypatch.setitem(vm.REGISTRY, "paradee-8m-v1.2", fake_model())
    comp = Companion()
    async with tts_app(tts_settings, companion=comp) as h:
        r = await h.client.post("/api/tts/sample", json={"model": "paradee-8m-v1.2", "voice": "bm_fable"})
        assert r.status_code == 200 and r.headers["content-type"] == "audio/wav"
        assert wav_info(r.content) == (24000, 2, 1, 12_000)
        assert float(r.headers["X-Audio-Sec"]) == 0.5 and int(r.headers["X-Gen-Ms"]) >= 0
        n = comp.synth_calls()
        again = await h.client.post("/api/tts/sample", json={"model": "paradee", "voice": "bm_fable"})
        assert again.content == r.content and comp.synth_calls() == n            # cache hit, no engine call
        other = await h.client.post("/api/tts/sample", json={"model": "paradee-8m-v1.2", "voice": "af_heart"})
        assert other.status_code == 200 and comp.synth_calls() > n


@pytest.mark.parametrize("body,status,code", [({"model": "paradee", "voice": "alloy"}, 422, "unknown_voice"),
                                              ({"model": "nope"}, 404, "not_found"),
                                              ({"model": "lfm3"}, 404, "not_found")])
async def test_sample_refusals(tts_settings, body, status, code):
    async with tts_app(tts_settings) as h:
        r = await h.client.post("/api/tts/sample", json=body)
    assert r.status_code == status and r.json()["code"] == code


async def test_sample_client_cannot_send_text(tts_settings):
    async with tts_app(tts_settings) as h:
        r = await h.client.post("/api/tts/sample", json={"model": "paradee", "text": SENTINEL})
    assert r.status_code == 422 and SENTINEL not in r.text


@pytest.mark.parametrize("comp,status,code", [(Companion(loaded=False), 409, "model_missing"),
                                              (Companion(synth_status=500), 502, "error")])
async def test_sample_engine_errors(tts_settings, comp, status, code):
    async with tts_app(tts_settings, companion=comp) as h:
        r = await h.client.post("/api/tts/sample", json={"model": "paradee"})
    assert r.status_code == status and r.json()["code"] == code


async def test_sample_offline_is_503(tts_settings):
    def down(request):
        raise httpx.ConnectError("refused", request=request)
    async with tts_app(tts_settings, companion=down) as h:
        r = await h.client.post("/api/tts/sample", json={"model": "paradee"})
    assert r.status_code == 503 and r.json()["code"] == "offline"


# ---------------------------------------------------------------- /v1/audio/speech
async def test_speech_wav_and_pcm(tts_settings):
    comp = Companion()
    async with tts_app(tts_settings, companion=comp) as h:
        r = await h.client.post("/v1/audio/speech", json={"model": "paradee", "input": "One. Two.", "voice": "am_puck"})
        assert r.status_code == 200 and r.headers["content-type"] == "audio/wav"
        assert wav_info(r.content)[:3] == (24000, 2, 1)
        r = await h.client.post("/v1/audio/speech", json={"model": "paradee-8m-v1.2", "input": "Hello.",
                                                          "response_format": "pcm"})
        assert r.status_code == 200 and r.headers["content-type"] == "audio/pcm" and r.content == comp.pcm
        r = await h.client.post("/openai/v1/audio/speech", json={"model": "paradee", "input": "Hello."})
        assert r.status_code == 200


@pytest.mark.parametrize("body,status,code", [
    ({"model": "paradee", "input": "x" * 5001}, 413, "text_too_long"),
    ({"model": "paradee", "input": "hi", "voice": "alloy"}, 422, "unknown_voice"),
    ({"model": "tts-1", "input": "hi"}, 404, "model_not_found"),
    ({"model": "paradee", "input": "hi", "response_format": "wma"}, 400, "unsupported_format"),
    ({"model": "paradee", "input": "   "}, 400, "empty_input"),
    ({"model": "lfm3", "input": "مرحبا"}, 404, "model_not_found"),
    ({"model": "lfm3-audio-2b-q8", "input": "hi"}, 404, "model_not_found")])
async def test_speech_refusals(tts_settings, body, status, code):
    async with tts_app(tts_settings) as h:
        r = await h.client.post("/v1/audio/speech", json=body)
    assert r.status_code == status and r.json()["error"]["code"] == code


async def test_speech_takes_a_short_voice_name(tts_settings):
    async with tts_app(tts_settings) as h:                     # Chapper sends "heart" for "af_heart"
        r = await h.client.post("/v1/audio/speech", json={"model": "paradee", "input": "Hello.", "voice": "heart"})
    assert r.status_code == 200 and r.headers["content-type"] == "audio/wav"


@pytest.mark.parametrize("fmt,ctype,magic", [
    ("mp3", "audio/mpeg", (b"ID3", b"\xff\xfb", b"\xff\xf3", b"\xff\xf2")),
    ("opus", "audio/ogg", (b"OggS",)),
    ("aac", "audio/aac", (b"\xff\xf1", b"\xff\xf9")),
    ("flac", "audio/flac", (b"fLaC",))])
async def test_speech_encodes_openai_formats(tts_settings, fmt, ctype, magic):
    async with tts_app(tts_settings) as h:                     # Chapper asks for mp3 (OpenAI's default)
        r = await h.client.post("/v1/audio/speech", json={"model": "paradee", "input": "Hello.", "voice": "heart",
                                                          "response_format": fmt})
    assert r.status_code == 200 and r.headers["content-type"] == ctype
    assert r.content.startswith(magic) and float(r.headers["X-Audio-Sec"]) > 0


async def test_speech_pcm_error_before_audio_is_a_status(tts_settings):
    async with tts_app(tts_settings, companion=Companion(loaded=False)) as h:
        r = await h.client.post("/v1/audio/speech", json={"model": "paradee", "input": "Hi.", "response_format": "pcm"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "model_missing"


# ---------------------------------------------------------------- auth + privacy
async def test_everything_is_behind_the_access_password(tts_settings):
    tts_settings.auth_trust_loopback = False
    tts_settings.auth_pbkdf2_iterations = 1000
    async with tts_app(tts_settings) as h:
        h.svc.auth.set_password(PASSWORD)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=h.app, client=LAN),
                                     base_url="http://192.168.1.50:9000") as lan:
            assert (await lan.get("/api/tts/models")).status_code == 401
            assert (await lan.post("/api/tts/sample", json={"model": "paradee"})).status_code == 401
            assert (await lan.post("/api/tts/models/paradee-8m-v1.2/download")).status_code == 401
            assert (await lan.delete("/api/tts/models/paradee-8m-v1.2")).status_code == 401
            assert (await lan.post("/v1/audio/speech", json={"model": "paradee", "input": "hi"})).status_code == 401
            auth = {"Authorization": "Basic " + base64.b64encode(f"u:{PASSWORD}".encode()).decode()}
            assert (await lan.get("/api/tts/models", headers=auth)).status_code == 200
            r = await lan.post("/v1/audio/speech", json={"model": "paradee", "input": "hi"},
                               headers={"Authorization": f"Bearer {PASSWORD}"})
            assert r.status_code == 200


async def test_input_text_is_never_logged_or_echoed(tts_settings, caplog):
    caplog.set_level(logging.DEBUG)
    async with tts_app(tts_settings, companion=Companion(synth_status=500)) as h:
        bad = await h.client.post("/v1/audio/speech", json={"model": "paradee", "input": f"Say {SENTINEL}."})
        wrong = await h.client.post("/v1/audio/speech", json={"model": "paradee", "input": SENTINEL, "voice": 3})
        long = await h.client.post("/v1/audio/speech", json={"model": "paradee", "input": SENTINEL * 400})
    for r in (bad, wrong, long):
        assert r.status_code >= 400 and SENTINEL not in r.text and "zebra" not in r.text
    assert SENTINEL not in caplog.text and "zebra" not in caplog.text
