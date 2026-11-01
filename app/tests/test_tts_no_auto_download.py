"""Owner rule (30 Oct): no text-to-speech model — Paradee, Supertonic 3 or any later one — is ever downloaded unless the owner
asks for it (POST /api/tts/models/{id}/download). Startup, GET /api/tts/models, the Wyoming overview and its presets,
creating / enabling / editing / starting a listener, a listener's Test, a Wyoming `describe` or `synthesize`, the
console sample and /v1/audio/speech must never start one.

Every way a download can start is watched: the app's own downloader (`VoiceDownloader.start`), the fake Hugging Face
it would fetch from, and the worker's `/tts/download` (`tts_download` on the worker client; since S5 the app never calls it). Each test then checks
that the one explicit request *does* start a download, so the watch itself is proven live. No network, no GPU."""
import asyncio
from pathlib import Path

import pytest
from wyoming.client import AsyncTcpClient
from wyoming.info import Describe
from wyoming.tts import Synthesize, SynthesizeVoice

from test_voice_models import Hub
from test_wyoming_server import quiet_disconnect
from tts_fakes import Companion, tts_app
from whisper_app import voice_models as vm
from whisper_app.wyoming_listeners import PRESETS

FROM = 47700
PARADEE = "paradee-8m-v1.2"
SUPERTONIC = "supertonic-3"
LFM3 = "lfm3-audio-2b-q8"                       # retired from the app (Supertonic S5): every path says unknown


class TtsWorkerFake:
    """The worker's `/tts/*` as the app would call it: any call is recorded; since S5 the app makes none."""

    def __init__(self, installed=False):
        self.installed = installed
        self.download_calls: list[str] = []
        self.other_calls: list[str] = []

    async def tts_download(self, model_id):
        self.download_calls.append(model_id)
        return {"download": {"status": "running", "model_id": model_id}}

    async def tts_status(self):
        self.other_calls.append("status")
        return {"supported": True, "installed": self.installed, "loaded": False, "state": "stopped"}

    async def tts_models(self):
        self.other_calls.append("models")
        return {"supported": True, "models": [], "download": {"status": "idle", "model_id": None}}


def worker_with(tts: TtsWorkerFake):
    from conftest import FakeWorker
    w = FakeWorker()
    w.tts_download, w.tts_status, w.tts_models = tts.tts_download, tts.tts_status, tts.tts_models
    return w


@pytest.fixture
def tts_settings(settings):
    settings.wyoming_listen_host = "127.0.0.1"
    settings.wyoming_ports = f"{FROM}-{FROM + 99}"
    return settings


@pytest.fixture
def starts(monkeypatch):
    """Every VoiceDownloader.start call (any model), recorded before the real one runs."""
    seen: list[str] = []
    real = vm.VoiceDownloader.start

    def watch(self, model):
        seen.append(model.id)
        return real(self, model)
    monkeypatch.setattr(vm.VoiceDownloader, "start", watch)
    return seen


def assert_nothing_downloaded(h, hub: Hub, tts: TtsWorkerFake, starts: list[str], root) -> None:
    assert starts == [], f"the app's downloader started: {starts}"
    assert hub.urls == [], f"Hugging Face was asked for: {hub.urls}"
    assert tts.download_calls == [], f"the worker was asked to download: {tts.download_calls}"
    dl = h.app.state.services.voice_models.downloader
    assert dl.state["status"] == "idle" and dl.state["model_id"] is None and not dl.running
    assert not (root / PARADEE).exists() and not (root / SUPERTONIC).exists()


async def wy_describe(port: int):
    c = AsyncTcpClient("127.0.0.1", port)
    await c.connect()
    try:
        await c.write_event(Describe().event())
        return await asyncio.wait_for(c.read_event(), 5)
    finally:
        await quiet_disconnect(c)


async def wy_synthesize(port: int, voice: str):
    c = AsyncTcpClient("127.0.0.1", port)
    await c.connect()
    try:
        await c.write_event(Synthesize(text="Hello.", voice=SynthesizeVoice(name=voice)).event())
        return await asyncio.wait_for(c.read_event(), 5)
    finally:
        await quiet_disconnect(c)


async def exercise_everything_but_download(h) -> None:
    """Every console / Wyoming / OpenAI path that touches a voice model, short of its Download button."""
    c = h.client
    for _ in range(2):
        r = await c.get("/api/tts/models")
        assert r.status_code == 200
        states = {m["id"]: m["state"] for m in r.json()["models"]}
        assert states[PARADEE] == "absent" and states[SUPERTONIC] == "absent"
    ov = (await c.get("/api/wyoming")).json()
    tts_presets = [p for p in ov["presets"] if p["type"] == "tts"]
    assert {p["key"] for p in tts_presets} == {"speak_en", "speak_ar"}
    assert ov["listeners"] == []                                     # presets create nothing on their own
    ids = []
    for i, p in enumerate(tts_presets):                              # a listener from every TTS preset, enabled
        body = {k: p[k] for k in ("type", "name", "language", "engine", "model", "voice")}
        r = await c.post("/api/wyoming/listeners", json={**body, "port": FROM + i, "enabled": True})
        assert r.status_code == 201, r.text
        assert r.json()["state"] == "listening" and r.json()["engine_state"]["ready"] is False
        ids.append((r.json()["id"], FROM + i, p["voice"]))
    for lid, port, voice in ids:
        assert (await c.post(f"/api/wyoming/listeners/{lid}/stop")).status_code == 200
        assert (await c.post(f"/api/wyoming/listeners/{lid}/start")).status_code == 200
        assert (await c.patch(f"/api/wyoming/listeners/{lid}", json={"enabled": False})).status_code == 200
        assert (await c.patch(f"/api/wyoming/listeners/{lid}", json={"enabled": True})).status_code == 200
        t = (await c.post(f"/api/wyoming/listeners/{lid}/test")).json()
        assert t["ok"] is False and t["error"] == "model_missing", t
        assert (await wy_describe(port)).type == "info"
        ev = await wy_synthesize(port, voice)
        assert ev.type == "error" and ev.data.get("code") == "model_missing"
        assert (await c.get(f"/api/wyoming/listeners/{lid}")).status_code == 200
    for model, voice in ((PARADEE, "af_heart"), (SUPERTONIC, "ar_female"), (SUPERTONIC, None)):
        r = await c.post("/api/tts/sample", json={"model": model, **({"voice": voice} if voice else {})})
        assert r.status_code == 409 and r.json()["code"] == "model_missing", r.text
    for model, voice in (("paradee", "af_heart"), ("supertonic", "ar_female"), ("supertonic-3", None)):
        r = await c.post("/v1/audio/speech", json={"model": model, "input": "Hello.",
                                                   **({"voice": voice} if voice else {})})
        assert r.status_code == 409, r.text
    ov = (await c.get("/api/wyoming")).json()
    assert ov["engines"]["tts"]["paradee"]["model_present"] is False
    assert ov["engines"]["tts"]["supertonic"]["model_present"] is False
    assert "lfm3" not in ov["engines"]["tts"]
    # S5: LFM3 is gone from every path — unknown, never a worker call, never a download
    assert (await c.post("/api/tts/sample", json={"model": LFM3})).status_code == 404
    assert (await c.post(f"/api/tts/models/{LFM3}/download")).status_code == 404
    assert (await c.get(f"/api/tts/models/{LFM3}")).status_code in (404, 405)
    for name in ("lfm3", LFM3):
        r = await c.post("/v1/audio/speech", json={"model": name, "input": "Hello."})
        assert r.status_code == 404 and r.json()["error"]["code"] == "model_not_found", r.text
        assert "paradee" in r.json()["error"]["message"] and "supertonic" in r.json()["error"]["message"]


async def test_no_path_but_download_fetches_a_voice_model(tts_settings, starts):
    hub = Hub()
    tts = TtsWorkerFake(installed=False)
    root = Path(tts_settings.tts_models_dir)
    async with tts_app(tts_settings, companion=Companion(loaded=False), hub=hub.handler,
                       worker=worker_with(tts)) as h:
        assert_nothing_downloaded(h, hub, tts, starts, root)        # startup
        await exercise_everything_but_download(h)
        assert_nothing_downloaded(h, hub, tts, starts, root)
        assert tts.download_calls == [] and tts.other_calls == []   # the worker is never asked about TTS
        # the watch is live: the explicit request does start both downloads
        r = await h.client.post(f"/api/tts/models/{SUPERTONIC}/download")
        assert r.status_code == 202 and starts == [SUPERTONIC]
        await h.client.post(f"/api/tts/models/{SUPERTONIC}/download/cancel")       # (or it already failed on the fake hub)
        await asyncio.sleep(0.1)
        r = await h.client.post(f"/api/tts/models/{PARADEE}/download")
        assert r.status_code == 202 and starts == [SUPERTONIC, PARADEE]
        await h.client.post(f"/api/tts/models/{PARADEE}/download/cancel")


async def test_a_restart_with_listeners_still_downloads_nothing(tts_settings, starts):
    """Listeners saved (enabled) for every preset; the app starts again: bringing them up must not fetch."""
    hub = Hub()
    tts = TtsWorkerFake(installed=False)
    root = Path(tts_settings.tts_models_dir)
    async with tts_app(tts_settings, companion=Companion(loaded=False), worker=worker_with(tts)) as h:
        for i, p in enumerate(q for q in PRESETS if q["type"] == "tts"):
            body = {k: p[k] for k in ("type", "name", "language", "engine", "model", "voice")}
            assert (await h.client.post("/api/wyoming/listeners", json={**body, "port": FROM + i})).status_code == 201
    tts2 = TtsWorkerFake(installed=False)
    async with tts_app(tts_settings, companion=Companion(loaded=False), hub=hub.handler,
                       worker=worker_with(tts2)) as h:
        rows = (await h.client.get("/api/wyoming")).json()["listeners"]
        assert len(rows) == 2 and all(r["state"] == "listening" for r in rows)
        await asyncio.sleep(0.1)                                      # let any start-up task run
        assert_nothing_downloaded(h, hub, tts2, starts, root)
    assert tts.download_calls == []
