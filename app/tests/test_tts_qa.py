"""Stage MT — QA (independent verification, 2026-10-30). Repros of the defects QA found in the live isolated stack,
first written as `xfail(strict=True)`; both are fixed (MT fix round) and are plain regression tests now.

QA-MT-1  /v1/audio/speech with a lone UTF-16 surrogate in `input` (valid JSON: "\\ud800") -> unhandled
         UnicodeEncodeError in ParadeeEngine.synthesize (httpx encodes the companion body as UTF-8) -> a bare
         "Internal Server Error" 500 + an ASGI traceback in the log, not an OpenAI-shaped error. The Wyoming path
         catches it (error{error}); the HTTP path does not.
QA-MT-2  POST /api/tts/models/{id}/download right after the files are verified, while the app is still asking the
         companion to /load them: the row already says state=present, download.status=done, yet the POST answers
         409 "This model is already downloading." (the contract says 200 row when present).

Plus passing guards for what QA verified live (no text in errors, boundaries).
No network, no paid calls (fake companion, fake Hugging Face)."""
import asyncio

import httpx
import pytest

from test_voice_models import Hub, fake_model
from tts_fakes import Companion, tts_app
from whisper_app import voice_models as vm

FROM = 47500
SENT = "QAMTSENTINELWORD"


@pytest.fixture
def tts_settings(settings):
    settings.wyoming_listen_host = "127.0.0.1"
    settings.wyoming_ports = f"{FROM}-{FROM + 99}"
    return settings


def _raw_client(app):
    # raise_app_exceptions=False: see what a real HTTP client gets (uvicorn's 500), not the exception
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app, raise_app_exceptions=False),
                             base_url="http://127.0.0.1:9000")


@pytest.mark.parametrize("fmt", ["wav", "pcm"])
async def test_qa_mt1_speech_lone_surrogate_is_a_shaped_error(tts_settings, fmt):
    body = ('{"model":"paradee","input":"Hello \\ud800 there ' + SENT + '","response_format":"' + fmt + '"}').encode()
    async with tts_app(tts_settings, companion=Companion()) as h:
        async with _raw_client(h.app) as c:
            r = await c.post("/v1/audio/speech", content=body, headers={"content-type": "application/json"})
    assert r.status_code != 500, r.text
    err = r.json()["error"]
    assert err["code"] and SENT not in r.text


async def test_qa_mt2_download_while_companion_loads_is_200_present(tts_settings, monkeypatch):
    monkeypatch.setitem(vm.REGISTRY, "paradee-8m-v1.2", fake_model())
    gate = asyncio.Event()

    class SlowLoad(Companion):
        async def __call__(self, request):                  # MockTransport accepts an async handler
            if request.url.path == "/load":
                await gate.wait()
            return Companion.__call__(self, request)

    comp = SlowLoad(loaded=False)
    async with tts_app(tts_settings, companion=comp, hub=Hub().handler) as h:
        try:
            assert (await h.client.post("/api/tts/models/paradee-8m-v1.2/download")).status_code == 202
            for _ in range(250):
                row = next(m for m in (await h.client.get("/api/tts/models")).json()["models"]
                           if m["id"] == "paradee-8m-v1.2")
                if row["state"] == "present":
                    break
                await asyncio.sleep(0.02)
            assert row["state"] == "present" and row["download"]["status"] == "done"
            r = await h.client.post("/api/tts/models/paradee-8m-v1.2/download")
            assert r.status_code == 200, r.text
        finally:
            gate.set()


# ---------------------------------------------------------------- guards that pass (verified live too)
@pytest.mark.parametrize("n,status", [(5000, 200), (5001, 413)])
async def test_speech_cap_boundary(tts_settings, n, status):
    text = ("Hello there. " * 400)[:n - len(SENT) - 1] + " " + SENT
    text = text[:n] if len(text) > n else text + "x" * (n - len(text))
    assert len(text) == n
    async with tts_app(tts_settings, companion=Companion()) as h:
        r = await h.client.post("/v1/audio/speech", json={"model": "paradee", "input": text})
    assert r.status_code == status
    if status != 200:
        assert SENT not in r.text and r.json()["error"]["code"] == "text_too_long"


async def test_speech_validation_error_never_echoes_input(tts_settings):
    async with tts_app(tts_settings, companion=Companion()) as h:
        r = await h.client.post("/v1/audio/speech", json={"input": f"secret {SENT}"})       # no model
        r2 = await h.client.post("/api/tts/sample", json={"model": "paradee", "text": f"secret {SENT}"})
    assert r.status_code == 422 and SENT not in r.text
    assert r2.status_code == 422 and SENT not in r2.text


async def test_sample_unknown_voice_and_engine_name_alias(tts_settings, monkeypatch):
    monkeypatch.setitem(vm.REGISTRY, "paradee-8m-v1.2", fake_model())
    async with tts_app(tts_settings, companion=Companion()) as h:
        bad = await h.client.post("/api/tts/sample", json={"model": "paradee", "voice": "alloy"})
        missing = await h.client.post("/api/tts/sample", json={"model": "nope"})
    assert bad.status_code == 422 and bad.json()["code"] == "unknown_voice"
    assert missing.status_code == 404 and missing.json()["code"] == "not_found"
