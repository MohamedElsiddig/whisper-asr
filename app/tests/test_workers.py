"""Workers (change 11): CRUD + token masking, routing/fallback, the openai_compatible client against a fake
STT server, model download proxy (mocked native worker), job worker label, and detect-first (decision 2a)."""
import asyncio
import json

import httpx
import pytest

from whisper_app.rules import ARABIC_LEAD_IN
from whisper_app.worker_client import OpenAICompatWorker, WorkerAuthError, WorkerOffline


class FakeSTT:
    """An OpenAI-compatible STT server. mode: verbose | json | 401 | offline."""

    def __init__(self, mode="verbose", language="arabic", device="NVIDIA GeForce RTX 4070 Laptop GPU"):
        self.mode, self.language, self.device = mode, language, device
        self.requests: list[dict] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if self.mode == "offline":
            raise httpx.ConnectError("down", request=request)
        if self.mode == "401":
            return httpx.Response(401, json={"error": {"message": "bad key"}})
        path = request.url.path
        if path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "Systran/faster-whisper-large-v3"}]})
        if path == "/health":
            return httpx.Response(200, json={"status": "ok", "device": self.device})
        if path.endswith("/audio/transcriptions"):
            body = request.content
            fields = {}
            for part in body.split(b"--")[1:]:
                if b'name="' in part and b"filename=" not in part:
                    name = part.split(b'name="')[1].split(b'"')[0].decode()
                    fields[name] = part.split(b"\r\n\r\n", 1)[1].rsplit(b"\r\n", 1)[0].decode()
            fields["auth"] = request.headers.get("authorization")
            fields["wav"] = b"RIFF" in body and b"WAVE" in body
            self.requests.append(fields)
            if self.mode == "json" and fields.get("response_format") == "verbose_json":
                return httpx.Response(400, json={"error": {"message": "response_format verbose_json not supported"}})
            if fields.get("response_format") == "verbose_json":
                return httpx.Response(200, json={"task": "transcribe", "language": self.language, "duration": 3.0,
                                                 "text": "مرحبا GoDaddy", "segments": [
                                                     {"id": 0, "start": 0.0, "end": 1.4, "text": " مرحبا"},
                                                     {"id": 1, "start": 1.4, "end": 2.9, "text": " GoDaddy"}]})
            return httpx.Response(200, json={"text": "whole chunk text"})
        return httpx.Response(404, json={"detail": "not found"})


@pytest.fixture
def stt():
    return FakeSTT()


@pytest.fixture
async def hw(make_harness, stt):
    return await make_harness(worker_transport=httpx.MockTransport(stt))


async def add_remote(h, **kw):
    body = {"name": "RTX laptop", "kind": "openai_compatible", "url": "http://192.168.1.50:9000/v1",
            "token": "sk-remote-9f3c", "model": "Systran/faster-whisper-large-v3", **kw}
    r = await h.client.post("/api/workers", json=body)
    assert r.status_code == 201, r.text
    return r.json()


# ------------------------------------------------------------------ CRUD + masking
async def test_builtin_seeded_and_crud(hw):
    lst = (await hw.client.get("/api/workers")).json()
    assert lst["routing"] == {"fallback": "next_ready"}
    [mac] = lst["workers"]
    assert mac["name"] == "This Mac" and mac["builtin"] and mac["is_default"] and mac["kind"] == "native"
    assert mac["status"] == "ready" and mac["device"] == "Apple M5 Max"
    assert mac["model_line"] == "Apple M5 Max · large-v3-turbo · MLX fp16"
    assert mac["has_token"] and mac["token_hint"] == "••••xxxx"
    w = await add_remote(hw)
    assert w["token_hint"] == "••••9f3c" and w["status"] == "ready"
    assert w["device"] == "NVIDIA GeForce RTX 4070 Laptop GPU"
    listing = await hw.client.get("/api/workers")
    assert "sk-remote-9f3c" not in listing.text and "x" * 20 not in listing.text     # tokens never returned
    r = await hw.client.patch(f"/api/workers/{w['id']}", json={"token": ""})
    assert r.json()["has_token"] is False
    assert (await hw.client.patch(f"/api/workers/{mac['id']}", json={"url": "http://x:1"})).status_code == 422
    assert (await hw.client.delete(f"/api/workers/{mac['id']}")).status_code == 409                # builtin
    await hw.client.patch(f"/api/workers/{w['id']}", json={"is_default": True})
    assert (await hw.client.delete(f"/api/workers/{w['id']}")).status_code == 409                  # default
    assert (await hw.client.patch(f"/api/workers/{w['id']}", json={"enabled": False})).status_code == 409
    await hw.client.patch(f"/api/workers/{mac['id']}", json={"is_default": True})
    assert (await hw.client.delete(f"/api/workers/{w['id']}")).status_code == 204
    assert (await hw.client.post("/api/workers", json={"name": "x", "kind": "grpc", "url": "http://a"})).status_code == 422
    assert (await hw.client.post("/api/workers", json={"name": "x", "kind": "native", "url": "ftp://a"})).status_code == 422
    assert (await hw.client.put("/api/workers/routing", json={"fallback": "wait"})).json() == {"fallback": "wait"}


async def test_test_and_models_endpoints(hw, stt):
    r = await hw.client.post("/api/workers/test", json={"kind": "openai_compatible", "url": "http://192.168.1.50:9000/v1"})
    assert r.json()["ok"] is True and r.json()["models"] == ["Systran/faster-whisper-large-v3"]
    w = await add_remote(hw)
    assert (await hw.client.get(f"/api/workers/{w['id']}/models")).json() == {
        "models": ["Systran/faster-whisper-large-v3"]}
    stt.mode = "401"
    r = (await hw.client.post(f"/api/workers/{w['id']}/test")).json()
    assert r["ok"] is False and "rejected the token" in r["error"]
    assert (await hw.client.get("/api/workers")).json()["workers"][1]["status"] == "auth_failed"


# ------------------------------------------------------------------ openai_compatible client
async def test_client_verbose_json_segments(stt, tmp_path):
    pcm = tmp_path / "a.f32"
    pcm.write_bytes(b"\0" * 4 * 16000 * 3)
    c = OpenAICompatWorker("http://srv/v1", "tok", "whisper-x", transport=httpx.MockTransport(stt))
    res = await c.transcribe(str(pcm), "ar", "Omar", 3.0, start_byte=0, length=4 * 16000 * 3)
    assert res["language"] == "ar" and [s["text"] for s in res["segments"]] == ["مرحبا", "GoDaddy"]
    req = stt.requests[-1]
    assert req["response_format"] == "verbose_json" and req["model"] == "whisper-x" and req["language"] == "ar"
    assert req["prompt"] == "Omar" and req["auth"] == "Bearer tok" and req["wav"]
    await c.aclose()


async def test_client_json_only_fallback(tmp_path):
    stt = FakeSTT(mode="json")
    pcm = tmp_path / "a.f32"
    pcm.write_bytes(b"\0" * 4 * 16000 * 2)
    c = OpenAICompatWorker("http://srv/v1", None, None, transport=httpx.MockTransport(stt))
    res = await c.transcribe(str(pcm), None, "", 2.0)
    assert res["segments"] == [{"start": 0.0, "end": 2.0, "text": "whole chunk text"}]   # one segment per chunk
    assert [r["response_format"] for r in stt.requests] == ["verbose_json", "json"] and stt.requests[0]["auth"] is None
    await c.transcribe(str(pcm), None, "", 2.0)
    assert stt.requests[-1]["response_format"] == "json"                                # remembered
    await c.aclose()


async def test_client_auth_and_offline(tmp_path):
    pcm = tmp_path / "a.f32"
    pcm.write_bytes(b"\0" * 400)
    for mode, exc in (("401", WorkerAuthError), ("offline", WorkerOffline)):
        c = OpenAICompatWorker("http://srv/v1", "t", None, transport=httpx.MockTransport(FakeSTT(mode=mode)))
        with pytest.raises(exc):
            await c.transcribe(str(pcm), None, "", 0.01)
        with pytest.raises(exc):
            await c.probe()
        await c.aclose()


# ------------------------------------------------------------------ routing
async def test_job_on_chosen_worker_records_label(hw, stt, wav):
    w = await add_remote(hw)
    job = await hw.upload(wav, worker_id=w["id"], language="ar", prompt="Omar")
    done = await hw.wait_status(job["id"])
    assert done["status"] == "done" and done["worker_id"] == w["id"] and done["worker_label"] == "RTX laptop"
    assert [s["text"] for s in done["segments"]] == ["مرحبا", "GoDaddy"]
    assert hw.worker.calls == []                                                   # the Mac wasn't used
    assert stt.requests[-1]["prompt"] == ARABIC_LEAD_IN + "Omar"
    row = hw.svc.store.row(job["id"])
    assert row["transcribed_by"] == "Whisper faster-whisper-large-v3 · NVIDIA GeForce RTX 4070 Laptop GPU (OpenAI-compatible)" \
        or "RTX 4070" in row["transcribed_by"]
    bad = await hw.client.post("/api/jobs", files={"file": ("a.wav", open(wav, "rb"), "audio/wav")},
                               data={"worker_id": "NOPE"})
    assert bad.status_code == 422


async def test_default_job_uses_mac_and_label(hw, wav):
    done = await hw.wait_status((await hw.upload(wav))["id"])
    assert done["worker_label"] == "This Mac"
    assert hw.svc.store.row(done["id"])["transcribed_by"] == "Whisper large-v3-turbo · Apple M5 Max (MLX)"


async def test_fallback_to_next_ready_when_chosen_is_offline(hw, stt, wav):
    w = await add_remote(hw)
    stt.mode = "offline"
    done = await hw.wait_status((await hw.upload(wav, worker_id=w["id"]))["id"])
    assert done["status"] == "done" and done["worker_label"] == "This Mac"           # fell back
    assert done["worker_requested"] == w["id"]


async def test_wait_routing_keeps_job_queued(hw, stt, wav):
    w = await add_remote(hw)
    await hw.client.put("/api/workers/routing", json={"fallback": "wait"})
    stt.mode = "offline"
    job = await hw.upload(wav, worker_id=w["id"])
    await asyncio.sleep(0.4)
    assert (await hw.client.get(f"/api/jobs/{job['id']}")).json()["status"] == "queued"
    stt.mode = "verbose"
    done = await hw.wait_status(job["id"])
    assert done["worker_label"] == "RTX laptop"


async def test_workers_run_in_parallel(hw, stt, wav):
    """One job per worker at a time; two workers process two jobs concurrently."""
    w = await add_remote(hw)
    hw.worker.gate = asyncio.Event()
    mac_job = await hw.upload(wav)
    await hw.wait_status(mac_job["id"], ("running",))
    remote_job = await hw.upload(wav, worker_id=w["id"])
    done = await hw.wait_status(remote_job["id"])                       # finishes while the Mac is still busy
    assert done["worker_label"] == "RTX laptop"
    assert (await hw.client.get(f"/api/jobs/{mac_job['id']}")).json()["status"] == "running"
    hw.worker.gate.set()
    assert (await hw.wait_status(mac_job["id"]))["status"] == "done"


async def test_health_counts_ready_workers(hw):
    await add_remote(hw)
    await hw.svc.health.tick()
    assert (await hw.client.get("/api/health")).json()["workers_ready"] == 2


# ------------------------------------------------------------------ model download proxy
async def test_download_proxy_and_cancel(hw):
    calls = []

    async def download(model_id=None):
        calls.append(("download", model_id))
        return {"download": {"status": "running", "bytes": 0, "total": 1614000000}}

    async def cancel_download():
        calls.append(("cancel",))
        return {"download": {"status": "cancelled", "bytes": 0}}
    hw.worker.download, hw.worker.cancel_download = download, cancel_download
    mac = (await hw.client.get("/api/workers")).json()["workers"][0]
    r = await hw.client.post(f"/api/workers/{mac['id']}/download", json={"model_id": "mlx-community/whisper-large-v3-turbo"})
    assert r.status_code == 202 and r.json()["download"]["status"] == "running"
    r = await hw.client.post(f"/api/workers/{mac['id']}/download/cancel")
    assert r.json()["download"]["status"] == "cancelled"
    assert calls == [("download", "mlx-community/whisper-large-v3-turbo"), ("cancel",)]
    w = await add_remote(hw)
    assert (await hw.client.post(f"/api/workers/{w['id']}/download")).status_code == 409   # native only


async def test_download_allowlist_error_maps_to_403(hw):
    from whisper_app.worker_client import WorkerError

    async def download(model_id=None):
        raise WorkerError("worker 403: model_id not allowed; allowed: mlx-community/whisper-large-v3-turbo")
    hw.worker.download = download
    mac = (await hw.client.get("/api/workers")).json()["workers"][0]
    r = await hw.client.post(f"/api/workers/{mac['id']}/download", json={"model_id": "evil/repo"})
    assert r.status_code == 403 and "not allowed" in r.json()["error"]


async def test_model_missing_is_degraded_and_keeps_jobs_queued(hw, wav):
    hw.worker.model_present = False
    await hw.svc.health.refresh()
    await asyncio.sleep(0.1)                                           # past the (test) 0.05 s probe cache
    h = (await hw.client.get("/api/health")).json()
    assert h["status"] == "degraded" and h["error"] == "model_not_found"
    assert (await hw.client.get("/api/workers")).json()["workers"][0]["status"] == "model_missing"
    job = await hw.upload(wav)
    await asyncio.sleep(0.3)
    assert (await hw.client.get(f"/api/jobs/{job['id']}")).json()["status"] == "queued"
    hw.worker.model_present = True
    assert (await hw.wait_status(job["id"]))["status"] == "done"


# ------------------------------------------------------------------ detect first (decision 2a)
async def test_detect_then_fixed_language_and_lead_in(hw, wav):
    job = await hw.upload(wav, language="auto", prompt="Omar, Hassan, approver, data owner")
    done = await hw.wait_status(job["id"])
    assert len(hw.worker.detect_calls) == 1
    call = hw.worker.calls[0]
    assert call["language"] == "ar"                                                # fixed, not auto per chunk
    assert call["prompt"] == ARABIC_LEAD_IN + "Omar, Hassan, approver, data owner"   # lead-in after detecting ar
    assert done["language"] == "ar" and done["language_source"] == "detected"


async def test_detect_skips_leading_silence(hw, tmp_path):
    import subprocess
    p = tmp_path / "late.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "anullsrc=r=16000:cl=mono:d=8", "-f", "lavfi",
                    "-i", "sine=frequency=300:duration=40:sample_rate=16000", "-filter_complex", "[0][1]concat=n=2:v=0:a=1",
                    str(p)], check=True)
    await hw.wait_status((await hw.upload(p, language="auto"))["id"], timeout=30)
    d = hw.worker.detect_calls[-1]
    assert 7.0 <= d["start_byte"] / 4 / 16000 <= 8.0 and d["bytes"] == 30 * 16000 * 4     # ~30 s from the onset


async def test_low_confidence_falls_back_to_auto_per_chunk(hw, wav):
    hw.worker.detect_prob = 0.3
    done = await hw.wait_status((await hw.upload(wav, language="auto", prompt="Omar"))["id"])
    call = hw.worker.calls[0]
    assert call["language"] is None and call["prompt"] == "Omar"                    # previous behaviour
    assert done["status"] == "done" and done["language"] == "ar" and done["language_source"] == "detected"


async def test_detection_error_falls_back(hw, wav):
    hw.worker.detect_fail = "worker 500: boom"
    done = await hw.wait_status((await hw.upload(wav, language="auto"))["id"])
    assert done["status"] == "done" and hw.worker.calls[0]["language"] is None


async def test_chosen_language_skips_detection(hw, wav):
    done = await hw.wait_status((await hw.upload(wav, language="en"))["id"])
    assert hw.worker.detect_calls == [] and done["language"] == "en" and done["language_source"] == "chosen"


async def test_openai_compatible_detection_path(hw, stt, wav):
    w = await add_remote(hw)
    stt.language = "english"
    done = await hw.wait_status((await hw.upload(wav, worker_id=w["id"], language="auto", prompt="Omar"))["id"])
    detect_req, chunk_req = stt.requests[0], stt.requests[1]
    assert detect_req["response_format"] == "verbose_json" and "prompt" not in detect_req   # no prompt
    assert chunk_req["language"] == "en" and chunk_req["prompt"] == "Omar"                # fixed, no lead-in
    assert done["language"] == "en" and done["language_source"] == "detected"


async def test_v1_and_mcp_use_detect_first(hw, wav, host):
    import shutil
    from mcp import Client
    with open(wav, "rb") as f:
        r = await hw.client.post("/v1/audio/transcriptions", files={"file": ("a.wav", f, "audio/wav")},
                                 data={"model": "whisper-1", "response_format": "verbose_json"})
    assert r.json()["language"] == "ar" and len(hw.worker.detect_calls) == 1
    shutil.copyfile(wav, host / "Downloads" / "m.wav")
    async with Client(hw.app.state.mcp) as c:
        out = (await c.call_tool("transcribe", {"path": "~/Downloads/m.wav"})).structured_content
    assert out["status"] == "done" and out["worker"] == "This Mac" and len(hw.worker.detect_calls) == 2


async def test_cancel_with_nothing_running_is_409(hw):
    from whisper_app.worker_client import WorkerBusy

    async def cancel_download():
        raise WorkerBusy("no download is running")
    hw.worker.cancel_download = cancel_download
    mac = (await hw.client.get("/api/workers")).json()["workers"][0]
    r = await hw.client.post(f"/api/workers/{mac['id']}/download/cancel")
    assert r.status_code == 409 and r.json()["error"] == "no download is running"
