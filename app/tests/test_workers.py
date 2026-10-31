"""Workers (change 11): CRUD + token masking, routing/fallback, the openai_compatible client against a fake
STT server, model download/removal proxy (mocked native worker), job worker label, and detect-first (decision 2a)."""
import asyncio
import json
from urllib.parse import unquote

import httpx
import pytest

from whisper_app.rules import ARABIC_LEAD_IN
from whisper_app.worker_client import OpenAICompatWorker, WorkerAuthError, WorkerClient, WorkerOffline


class FakeSTT:
    """An OpenAI-compatible STT server. mode: verbose | json | 401 | offline | not_installed | vram.
    system: what /api/system answers — a dict (a CUDA worker), "text" (not JSON), "timeout", or None (404).
    `models`: when set, the server speaks our CUDA worker's dual-model dialect (/health and /api/system carry a
    `models` list, and /download, /download/cancel, /config, `DELETE /models/{id}` and `POST /models/{id}/unload`
    exist). `markers=False` drops `models_root` and `max_loaded`, i.e. a foreign server that happens to list models
    but is not our worker."""

    def __init__(self, mode="verbose", language="arabic", device="NVIDIA GeForce RTX 4070 Laptop GPU", system=None,
                 models=None, loaded_models=None, markers=True):
        self.mode, self.language, self.device, self.system = mode, language, device, system
        self.models = models          # [{"id", "present", ...}] -> a model-managing (CUDA) worker
        self.markers = markers
        self.loaded_models = list(loaded_models or [])   # ids resident right now (WHISPER_MAX_LOADED=1)
        self.idle = 5
        self.download_state = {"status": "idle", "model_id": None, "bytes": 0, "total": 0, "error": None}
        self.downloads: list[str | None] = []
        self.cancels = 0
        self.configs: list[float] = []
        self.requests: list[dict] = []
        self.unloads: list[str] = []      # POST /models/{id}/unload (2026-10-26)
        self.deletes: list[str] = []      # DELETE /models/{id} (#48)
        self.delete_block: str | None = None   # "busy" | "model_loaded" | "downloading" -> that 409
        self.delete_fails = False              # a read-only volume: 500, never a fake ok
        self.busy = False

    def _cuda_health(self) -> dict:
        health = {"status": "ok", "model": "large-v3-turbo", "device": self.device, "compute_type": "float16",
                  "loaded": bool(self.loaded_models), "models": self.models,
                  "loaded_models": list(self.loaded_models), "max_loaded": 1, "idle_unload_min": self.idle,
                  "models_root": "/models",
                  "download": self.download_state, "vram_free_mb": 6000}
        if not self.markers:                      # not our worker: no models_root / max_loaded marker
            health.pop("models_root")
            health.pop("max_loaded")
        return health

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if self.mode == "offline":
            raise httpx.ConnectError("down", request=request)
        if self.mode == "401":
            return httpx.Response(401, json={"error": {"message": "bad key"}})
        path = request.url.path
        if path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "Systran/faster-whisper-large-v3"}]})
        if request.method == "DELETE" and "/models/" in path:
            model_id = unquote(path.split("/models/", 1)[1])
            row = next((m for m in self.models or [] if m["id"] == model_id), None)
            if row is None or not row.get("present"):     # unknown id, or a known model with no folder
                return httpx.Response(404, json={"error": f"model_not_found: {model_id}",
                                                 "model_not_found": True, "model_id": model_id})
            if self.busy or self.delete_block == "busy":
                return httpx.Response(409, json={"error": "busy: the GPU is transcribing right now; remove models "
                                                          "when the job finishes", "busy": True})
            if self.delete_block == "model_loaded":
                return httpx.Response(409, json={"error": f"model_loaded: {model_id} is in VRAM; it unloads after "
                                                          f"{self.idle:g} minutes idle, then remove it",
                                                 "model_loaded": True, "model_id": model_id})
            if self.delete_block == "downloading":
                return httpx.Response(409, json={"error": f"downloading: {model_id} is downloading; wait for the "
                                                          "download to finish", "downloading": True})
            if self.delete_fails:
                return httpx.Response(500, json={"error": f"could not remove {model_id}: "
                                                          "[Errno 30] Read-only file system"})
            row["present"] = False
            self.deletes.append(model_id)
            return httpx.Response(200, json={"ok": True, "removed": model_id, "freed_mb": 1546,
                                             "freed_bytes": 1_621_668_947, "models": self.models})
        if "/models/" in path and path.endswith("/unload"):
            model_id = path.split("/models/", 1)[1].rsplit("/unload", 1)[0]
            if model_id not in {m["id"] for m in self.models or []}:
                return httpx.Response(404, json={"error": f"model_not_found: {model_id}",
                                                 "model_not_found": True})
            if self.busy:
                return httpx.Response(409, json={"error": "busy: the GPU is transcribing right now; "
                                                          "unload it when the job finishes", "busy": True})
            self.unloads.append(model_id)
            loaded = model_id in self.loaded_models
            self.loaded_models = [m for m in self.loaded_models if m != model_id]
            return httpx.Response(200, json={"ok": True, "unloaded": model_id, "was_loaded": loaded,
                                             "freed_mb": 1234 if loaded else 0, "models": self.models})
        if path == "/health":
            if self.models is not None:
                return httpx.Response(200, json=self._cuda_health())
            return httpx.Response(200, json={"status": "ok", "device": self.device})
        if path == "/api/system":
            if self.system == "timeout":
                raise httpx.ReadTimeout("slow", request=request)
            if self.system == "text":
                return httpx.Response(200, text="<html>not json</html>")
            if isinstance(self.system, dict):
                return httpx.Response(200, json=self.system)
            if self.models is not None:
                return httpx.Response(200, json={**self._cuda_health(), "vram_used_mb": 2275,
                                                 "vram_total_mb": 8188, "uptime_s": 897.9, "queue": 0})
            return httpx.Response(404, json={"detail": "not found"})
        if path == "/download":
            body = json.loads(request.content or b"{}")
            model_id = body.get("model_id") or "large-v3-turbo"
            if model_id not in {m["id"] for m in self.models or []}:
                return httpx.Response(403, json={"error": f"{model_id} is not downloadable"})
            self.downloads.append(model_id)
            self.download_state = {"status": "running", "model_id": model_id, "bytes": 0, "total": 1000,
                                   "error": None}
            return httpx.Response(202, json={"download": self.download_state})
        if path == "/download/cancel":
            if self.download_state.get("status") != "running":
                return httpx.Response(409, json={"error": "no download is running"})
            self.cancels += 1
            self.download_state = {"status": "cancelled", "model_id": self.download_state.get("model_id"),
                                   "bytes": 0, "total": 1000, "error": None}
            return httpx.Response(200, json={"download": self.download_state})
        if path == "/config":
            value = json.loads(request.content or b"{}").get("idle_unload_min")
            self.configs.append(value)
            self.idle = value
            return httpx.Response(200, json={"ok": True, "idle_unload_min": value})
        if path.endswith("/audio/transcriptions") or path.endswith("/audio/translations"):
            body = request.content
            fields = {}
            for part in body.split(b"--")[1:]:
                if b'name="' in part and b"filename=" not in part:
                    name = part.split(b'name="')[1].split(b'"')[0].decode()
                    fields[name] = part.split(b"\r\n\r\n", 1)[1].rsplit(b"\r\n", 1)[0].decode()
            fields["auth"] = request.headers.get("authorization")
            fields["wav"] = b"RIFF" in body and b"WAVE" in body
            fields["path"] = path                      # P8: which route the client used
            self.requests.append(fields)
            if self.mode == "not_installed":
                return httpx.Response(404, json={"error": {"message": "model_not_installed: large-v3",
                                                           "type": "invalid_request_error",
                                                           "code": "model_not_installed"}})
            if self.mode == "vram":
                return httpx.Response(507, json={"error": "vram_insufficient", "need_mb": 5000, "free_mb": 1000})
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


# ------------------------------------------------------------------ VRAM from the CUDA worker's /api/system
SYSTEM = {"status": "ok", "model": "large-v3-turbo", "device": "cuda", "compute_type": "float16", "loaded": True,
          "uptime_s": 897.9, "queue": 0, "gpu": "NVIDIA GeForce RTX 4070 Laptop GPU",
          "vram_used_mb": 2275, "vram_total_mb": 8188, "util_pct": 0, "temp_c": 45}
MB = 1024 ** 2


async def test_client_probe_reads_vram_from_api_system():
    stt = FakeSTT(device="cuda")
    stt.system = SYSTEM
    c = OpenAICompatWorker("http://srv/v1", None, None, transport=httpx.MockTransport(stt))
    p = await c.probe()                                  # the origin, not /v1, holds /api/system
    assert (p["mem_used_mb"], p["mem_total_mb"]) == (2275, 8188)
    assert p["gpu_name"] == "NVIDIA GeForce RTX 4070 Laptop GPU" and p["uptime_s"] == 897.9 and p["loaded"] is True
    h = await c.health()
    assert h["mem_kind"] == "vram" and h["device"] == "cuda"          # the GPU name stays separate
    assert h["active_mem_bytes"] == 2275 * MB and h["total_mem_bytes"] == 8188 * MB
    assert h["gpu_name"] == "NVIDIA GeForce RTX 4070 Laptop GPU" and h["uptime_sec"] == 897.9
    assert h["model_loaded"] is True and h["queue"] == 0
    await c.aclose()


async def test_client_without_api_system_still_probes():
    """A plain OpenAI-compatible server 404s on /api/system: no memory fields, no error, probe still works."""
    stt = FakeSTT()
    c = OpenAICompatWorker("http://srv/v1", "tok", None, transport=httpx.MockTransport(stt))
    h = await c.health()
    assert h["online"] is True and h["active_mem_bytes"] == 0 and h["total_mem_bytes"] == 0
    assert "mem_kind" not in h and "gpu_name" not in h and h["model_loaded"] is None and h["uptime_sec"] == 0
    await c.aclose()


async def test_client_system_route_errors_are_ignored():
    """Non-JSON and a timed-out /api/system must never raise nor invent memory."""
    for system in ("text", "timeout"):
        stt = FakeSTT()
        stt.system = system
        c = OpenAICompatWorker("http://srv/v1", None, None, transport=httpx.MockTransport(stt))
        h = await c.health()
        assert h["online"] is True and h["active_mem_bytes"] == 0 and h["total_mem_bytes"] == 0
        assert "mem_kind" not in h and "gpu_name" not in h
        await c.aclose()


async def test_api_health_reports_vram_of_openai_compatible_worker(hw, stt):
    stt.device, stt.system = "cuda", SYSTEM
    w = await add_remote(hw)
    await hw.client.patch(f"/api/workers/{w['id']}", json={"is_default": True})
    h = (await hw.client.get("/api/health")).json()
    assert h["status"] == "healthy" and h["worker"]["backend"] == "cuda"      # the GPU box, not a generic server
    wk = h["worker"]
    assert wk["mem_kind"] == "vram" and wk["device"] == "cuda"
    assert wk["gpu_name"] == "NVIDIA GeForce RTX 4070 Laptop GPU"
    assert wk["active_mem_bytes"] == 2275 * MB and wk["total_mem_bytes"] == 8188 * MB
    assert wk["uptime_sec"] == 897.9 and wk["model_loaded"] is True


async def test_api_health_without_api_system_reports_no_memory(hw):
    w = await add_remote(hw)
    await hw.client.patch(f"/api/workers/{w['id']}", json={"is_default": True})
    h = (await hw.client.get("/api/health")).json()
    wk = h["worker"]
    assert h["status"] == "healthy" and h["error"] is None
    assert (wk["active_mem_bytes"], wk["total_mem_bytes"], wk["uptime_sec"]) == (0, 0, 0)
    assert wk["mem_kind"] is None and wk["gpu_name"] is None       # unknown, not "unified"
    assert wk["model_loaded"] is False


async def test_api_health_native_worker_stays_unified(hw):
    """The native MLX worker is unchanged: unified RAM, no GPU name."""
    wk = (await hw.client.get("/api/health")).json()["worker"]
    assert wk["backend"] == "mlx" and wk["mem_kind"] == "unified" and wk["gpu_name"] is None
    assert wk["total_mem_bytes"] == 36 << 30


# ------------------------------------------------------------------ loaded_model (what is actually resident)
@pytest.mark.parametrize("model_loaded,expected", [(True, "large-v3-turbo"), (False, None)])
async def test_native_client_loaded_model_follows_model_loaded(model_loaded, expected):
    def handler(request):
        return httpx.Response(200, json={"online": True, "model": "large-v3-turbo", "model_loaded": model_loaded,
                                         "model_id": "mlx-community/whisper-large-v3-turbo",
                                         "device": "Apple M5 Max"})
    c = WorkerClient("http://mac:9001", "t" * 20, transport=httpx.MockTransport(handler))
    h = await c.health()
    assert h["loaded_model"] == expected and h["model"] == "large-v3-turbo"    # `model` is never rewritten
    await c.aclose()


async def test_api_health_native_loaded_model(hw, wav):
    """The native worker reports loaded_model = its model while the model is loaded, else null."""
    wk = (await hw.client.get("/api/health")).json()["worker"]
    assert wk["loaded_model"] is None and wk["model_loaded"] is False
    await hw.wait_status((await hw.upload(wav))["id"])
    await hw.svc.health.refresh()
    wk = (await hw.client.get("/api/health")).json()["worker"]
    assert wk["model_loaded"] is True and wk["loaded_model"] == "large-v3-turbo"
    assert wk["model"] == "large-v3-turbo"


# ------------------------------------------------------------------ a fresh GPU read (2026-10-30)
async def test_a_fresh_health_read_asks_the_worker_to_sample_the_gpu():
    """`health(fresh=True)` puts `?fresh=1` on both GPU-bearing reads; a plain poll stays cached."""
    seen: list[str] = []

    def handler(request):
        query = request.url.query.decode() if request.url.query else ""
        seen.append(request.url.path + (f"?{query}" if query else ""))
        if request.url.path.endswith("/api/system"):
            return httpx.Response(200, json={"vram_free_mb": 7000, "vram_sampled_at": 1.5, "models_root": "/m"})
        return httpx.Response(200, json={"status": "ok", "backend": "cuda", "models": [], "loaded_models": [],
                                         "models_root": "/m", "max_loaded": 2, "vram_free_mb": 7000,
                                         "vram_sampled_at": 1.5})
    c = OpenAICompatWorker("http://srv/v1", None, None, transport=httpx.MockTransport(handler))
    h = await c.health(fresh=True)
    assert "/health?fresh=1" in seen and "/api/system?fresh=1" in seen
    assert h["vram_free_mb"] == 7000 and h["vram_sampled_at"] == 1.5       # the age rides along
    await c.health()
    assert "/health" in seen and "/api/system" in seen                     # a display poll stays cached
    await c.aclose()


async def test_the_native_client_can_ask_for_a_fresh_read():
    paths: list[str] = []

    def handler(request):
        paths.append(request.url.path + ("?" + request.url.query.decode() if request.url.query else ""))
        return httpx.Response(200, json={"online": True, "model": "large-v3-turbo", "model_loaded": True})
    c = WorkerClient("http://mac:9001", "t" * 20, transport=httpx.MockTransport(handler))
    await c.health(fresh=True)
    assert paths == ["/health?fresh=1"]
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
    assert call["language"] == "ar" and call["prompt"].endswith("Omar")             # unsure: still ar/en (the guess)
    assert done["status"] == "done" and done["language"] == "ar" and done["language_source"] == "detected"


async def test_detection_error_falls_back(hw, wav):
    hw.worker.detect_fail = "worker 500: boom"
    done = await hw.wait_status((await hw.upload(wav, language="auto"))["id"])
    assert done["status"] == "done" and hw.worker.calls[0]["language"] in ("ar", "en")     # never None / id / de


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


# ------------------------------------------------------------------ S1: CUDA dual-model (model-managing worker)
CUDA_MODELS = [{"id": "large-v3-turbo", "name": "large-v3-turbo", "present": True, "loaded": False,
                "size_bytes": 1_621_668_947, "default": True, "downloadable": True},
               {"id": "large-v3", "name": "large-v3", "present": False, "loaded": False,
                "size_bytes": 3_090_839_273, "default": False, "downloadable": True}]


@pytest.fixture
def cuda_stt():
    return FakeSTT(device="cuda", models=[dict(m) for m in CUDA_MODELS])


@pytest.fixture
async def cw(make_harness, cuda_stt):
    """A harness whose openai_compatible transport is a CUDA worker that manages models per request."""
    return await make_harness(worker_transport=httpx.MockTransport(cuda_stt))


def _worker_row(listing: dict, wid: str) -> dict:
    return next(w for w in listing["workers"] if w["id"] == wid)


def test_worker_id_and_used_name_by_kind():
    from whisper_app.models import used_name, worker_id_for

    native = {"kind": "native", "model": None}
    plain = {"kind": "openai_compatible", "model": "Systran/faster-whisper-large-v3"}
    cuda = {"kind": "openai_compatible", "model": None, "models_capable": True}
    assert worker_id_for(native, "large-v3") == "mlx-community/whisper-large-v3-mlx"
    assert worker_id_for(plain, "large-v3") is None and worker_id_for(None, "turbo") is None
    assert worker_id_for(cuda, "large-v3") == "large-v3" and worker_id_for(cuda, "turbo") == "large-v3-turbo"
    assert used_name(native, "large-v3") == "large-v3" and used_name(cuda, "large-v3") == "large-v3"
    assert used_name(plain, "large-v3") == "Systran/faster-whisper-large-v3"


async def test_models_capability_detected_from_probe(cw):
    cuda = await add_remote(cw)
    row = _worker_row((await cw.client.get("/api/workers")).json(), cuda["id"])
    assert row["models_capable"] is True
    assert [(m["id"], m["present"]) for m in row["models"]] == [("large-v3-turbo", True), ("large-v3", False)]


async def test_cuda_backend_is_explicit_in_health():
    """P3.8 S5: a GPU worker must never be read as MLX (that would offer the Mac-only built-in text model).
    `device` may be the card's name, so an explicit `backend: "cuda"` from /health wins."""
    def handler(request):
        if request.url.path == "/health":
            return httpx.Response(200, json={"status": "ok", "device": "NVIDIA GeForce RTX 4070",
                                             "backend": "cuda", "compute_type": "float16", "models_root": "/models",
                                             "max_loaded": 2, "loaded_models": [], "models": []})
        if request.url.path == "/api/system":
            return httpx.Response(200, json={})
        return httpx.Response(200, json={"object": "list", "data": [{"id": "large-v3-turbo"}]})

    c = OpenAICompatWorker("http://srv/v1", None, None, transport=httpx.MockTransport(handler))
    try:
        h = await c.health()
    finally:
        await c.aclose()
    assert h["backend"] == "cuda" and h["device"] == "NVIDIA GeForce RTX 4070"


async def test_plain_server_is_not_models_capable(hw):
    plain = await add_remote(hw)
    row = _worker_row((await hw.client.get("/api/workers")).json(), plain["id"])
    assert row["models_capable"] is False and row["models"] is None


async def test_models_list_without_the_cuda_marker_is_not_capable(make_harness, wav):
    """A foreign server that lists models in /health is a plain server: its configured model is used, no per-job
    `large-v3-turbo`/`large-v3`, no /download and no /config."""
    stt = FakeSTT(device="cuda", models=[dict(m) for m in CUDA_MODELS], markers=False)
    h = await make_harness(worker_transport=httpx.MockTransport(stt))
    w = await add_remote(h)
    row = _worker_row((await h.client.get("/api/workers")).json(), w["id"])
    assert row["models_capable"] is False and row["models"] is None

    job = await h.wait_status((await h.upload(wav, worker_id=w["id"], model="large-v3", language="en"))["id"])
    assert job["status"] == "done" and job["model"] == "Systran/faster-whisper-large-v3"
    assert stt.requests[-1]["model"] == "Systran/faster-whisper-large-v3"

    await h.client.patch(f"/api/workers/{w['id']}", json={"is_default": True})
    await h.svc.health.refresh()
    await h.svc.health.sync_idle_setting()
    assert stt.downloads == [] and stt.configs == []


async def test_cuda_final_job_sends_large_v3_and_records_the_key(cw, cuda_stt, wav):
    cuda_stt.models[1]["present"] = True
    w = await add_remote(cw)
    job = await cw.wait_status((await cw.upload(wav, worker_id=w["id"], model="large-v3", language="en"))["id"])
    assert job["status"] == "done" and job["model"] == "large-v3"
    assert cuda_stt.requests[-1]["model"] == "large-v3"
    assert job["transcribed_by"].startswith("Whisper large-v3 · ")
    turbo = await cw.wait_status((await cw.upload(wav, worker_id=w["id"], language="en"))["id"])
    assert turbo["model"] == "turbo" and cuda_stt.requests[-1]["model"] == "large-v3-turbo"


async def live_window(h, sid, sec=4.0):
    import numpy as np
    r = await h.client.post(f"/api/live/sessions/{sid}/audio?t0=0",
                            content=np.full(int(sec * 16000), 0.1, dtype="<f4").tobytes())
    assert r.status_code == 200, r.text
    return r.json()


async def test_cuda_live_uses_the_requested_model(cw, cuda_stt):
    """Owner decision 2026-10-23: Live on a model-managing worker is switchable like on the Mac."""
    cuda_stt.models[1]["present"] = True
    w = await add_remote(cw)
    r = await cw.client.post("/api/live/sessions", json={"channels": 1, "language": "en", "worker_id": w["id"],
                                                          "model": "large-v3"})
    assert r.status_code == 201, r.text
    assert r.json()["model"] == "large-v3"                            # the key, not Turbo
    await live_window(cw, r.json()["session_id"])
    assert cuda_stt.requests[-1]["model"] == "large-v3"               # the worker's own id for it
    # the default stays Turbo: a new session goes back to large-v3-turbo (the load evicts large-v3 at the worker)
    r = await cw.client.post("/api/live/sessions", json={"channels": 1, "language": "en", "worker_id": w["id"]})
    assert r.json()["model"] == "turbo"
    await live_window(cw, r.json()["session_id"], 8.0)
    assert cuda_stt.requests[-1]["model"] == "large-v3-turbo"


async def test_cuda_live_follows_the_live_model_setting_and_the_session_override(cw, cuda_stt):
    cuda_stt.models[1]["present"] = True
    w = await add_remote(cw)
    await cw.client.put("/api/settings", json={"live_model": "large-v3"})
    r = await cw.client.post("/api/live/sessions", json={"channels": 1, "language": "en", "worker_id": w["id"]})
    assert r.json()["model"] == "large-v3"                            # the setting is honoured on CUDA
    await live_window(cw, r.json()["session_id"])
    assert cuda_stt.requests[-1]["model"] == "large-v3"
    r = await cw.client.post("/api/live/sessions", json={"channels": 1, "language": "en", "worker_id": w["id"],
                                                          "model": "turbo"})
    assert r.json()["model"] == "turbo"                               # the per-session choice wins over the setting
    await live_window(cw, r.json()["session_id"], 8.0)
    assert cuda_stt.requests[-1]["model"] == "large-v3-turbo"


async def test_plain_live_session_gets_no_per_request_model(hw, stt):
    """A plain OpenAI-compatible worker (no `models_root`/`max_loaded` marker) keeps its own configured model:
    Live must not send the app-side keys (`large-v3-turbo`/`large-v3`) for the default or an explicitly requested
    model — the request carries only the worker's configured model."""
    w = await add_remote(hw)
    await hw.client.patch(f"/api/workers/{w['id']}", json={"is_default": True})
    row = _worker_row((await hw.client.get("/api/workers")).json(), w["id"])
    assert row["models_capable"] is False

    r = await hw.client.post("/api/live/sessions", json={"channels": 1, "language": "en"})
    assert r.status_code == 201, r.text
    assert r.json()["worker_id"] == w["id"]                       # the plain worker became the default
    assert r.json()["model"] == "Systran/faster-whisper-large-v3"  # its configured model, not a key
    body = await live_window(hw, r.json()["session_id"])
    assert body["segments"] and stt.requests[-1]["model"] == "Systran/faster-whisper-large-v3"

    r = await hw.client.post("/api/live/sessions", json={"channels": 1, "language": "en", "model": "large-v3"})
    assert r.status_code == 201, r.text
    assert r.json()["model"] == "Systran/faster-whisper-large-v3"  # a per-session key is not pushed either
    await live_window(hw, r.json()["session_id"], 8.0)
    assert {x["model"] for x in stt.requests} == {"Systran/faster-whisper-large-v3"}


async def test_cuda_live_delay_is_recorded_per_model_key(cw, cuda_stt):
    """`live_delay_sec` is per key and only from measured round trips (UI 31b: "Large-v3 ~7 s behind (measured)")."""
    cuda_stt.models[1]["present"] = True
    w = await add_remote(cw)
    await cw.client.patch(f"/api/workers/{w['id']}", json={"is_default": True})
    await cw.svc.health.refresh()
    sid = (await cw.client.post("/api/live/sessions", json={"channels": 1, "language": "en",
                                                             "model": "large-v3"})).json()["session_id"]
    await live_window(cw, sid)
    models = {m["key"]: m for m in (await cw.client.get("/api/health")).json()["worker"]["models"]}
    assert models["large-v3"]["installed"] is True
    assert 4.0 <= models["large-v3"]["live_delay_sec"] < 5.0          # balanced step 4 s + the measured window RTT
    assert models["turbo"]["live_delay_sec"] is None                  # never measured for Turbo


async def test_cuda_model_not_installed_is_409_before_queueing(cw, cuda_stt, wav):
    w = await add_remote(cw)
    with open(wav, "rb") as f:
        r = await cw.client.post("/api/jobs", files={"file": ("a.wav", f, "audio/wav")},
                                 data={"worker_id": w["id"], "model": "large-v3"})
    assert r.status_code == 409 and "isn't downloaded" in r.json()["error"]
    r = await cw.client.post("/api/live/sessions", json={"worker_id": w["id"], "model": "large-v3"})
    assert r.status_code == 409 and r.json()["reason"] == "model_missing"
    assert "large-v3 isn't downloaded" in r.json()["error"]          # the Live error names the model
    assert (await cw.client.post("/api/live/sessions", json={"worker_id": w["id"]})).json()["model"] == "turbo"


async def test_cuda_download_and_cancel_are_proxied(cw, cuda_stt):
    w = await add_remote(cw)
    r = await cw.client.post(f"/api/workers/{w['id']}/download", json={"model_id": "large-v3"})
    assert r.status_code == 202 and r.json()["download"]["model_id"] == "large-v3"
    assert cuda_stt.downloads == ["large-v3"]
    r = await cw.client.post(f"/api/workers/{w['id']}/download/cancel")
    assert r.status_code == 200 and r.json()["download"]["status"] == "cancelled"
    assert cuda_stt.cancels == 1


async def test_cuda_404_model_not_installed_fails_the_job_only(cw, cuda_stt, wav):
    cuda_stt.models[1]["present"] = True
    w = await add_remote(cw)
    cuda_stt.mode = "not_installed"          # the worker lost the files after the probe said present
    failed = await cw.wait_status((await cw.upload(wav, worker_id=w["id"], model="large-v3",
                                                   language="en"))["id"])
    assert failed["status"] == "failed"
    assert "large-v3" in failed["error"] and "isn't downloaded" in failed["error"]
    cuda_stt.mode = "verbose"
    assert _worker_row((await cw.client.get("/api/workers")).json(), w["id"])["status"] == "ready"
    assert (await cw.wait_status((await cw.upload(wav, worker_id=w["id"], language="en"))["id"]))["status"] == "done"


async def test_cuda_507_vram_insufficient_is_a_clear_job_error(cw, cuda_stt, wav, monkeypatch):
    monkeypatch.setattr("whisper_app.runner.VRAM_REQUEUE_MAX_SEC", 0.0)     # no waiting: fail at once
    cuda_stt.models[1]["present"] = True
    w = await add_remote(cw)
    cuda_stt.mode = "vram"
    failed = await cw.wait_status((await cw.upload(wav, worker_id=w["id"], model="large-v3", language="en"))["id"])
    assert failed["status"] == "failed" and "not enough gpu memory" in failed["error"].lower()
    assert "5000 MB" in failed["error"] and "1000 MB" in failed["error"]
    cuda_stt.mode = "verbose"
    assert _worker_row((await cw.client.get("/api/workers")).json(), w["id"])["status"] == "ready"


async def test_cuda_compare_actually_sends_large_v3(cw, cuda_stt, wav):
    cuda_stt.models[1]["present"] = True
    w = await add_remote(cw)
    main = await cw.wait_status((await cw.upload(wav, worker_id=w["id"], language="en"))["id"])
    assert main["model"] == "turbo"
    cuda_stt.requests.clear()
    r = await cw.client.post(f"/api/jobs/{main['id']}/variants", json={"model": "large-v3"})
    assert r.status_code == 202, r.text
    deadline = asyncio.get_running_loop().time() + 10
    while True:
        v = (await cw.client.get(f"/api/jobs/{main['id']}/variants")).json()
        done = [x for x in v["variants"] if x["model"] == "large-v3" and x["status"] == "done"]
        if done and not v["runs"]:
            break
        assert asyncio.get_running_loop().time() < deadline, v
        await asyncio.sleep(0.02)
    assert cuda_stt.requests and {x["model"] for x in cuda_stt.requests} == {"large-v3"}


async def test_cuda_idle_unload_setting_is_pushed(cw, cuda_stt):
    w = await add_remote(cw)
    await cw.client.patch(f"/api/workers/{w['id']}", json={"is_default": True})
    cuda_stt.idle = 9                        # the worker reports a different value: the app pushes its own
    await cw.svc.health.refresh()
    await cw.svc.health.sync_idle_setting()
    assert cuda_stt.configs[-1] == 5 and cuda_stt.idle == 5
    r = await cw.client.put("/api/settings", json={"model_idle_unload_min": 7})
    assert r.status_code == 200 and cuda_stt.configs[-1] == 7


async def test_cuda_unload_model_passthrough(cw, cuda_stt):
    """The owner's Unload button (2026-10-26): drop one resident model, keep the files."""
    cuda_stt.loaded_models = ["large-v3-turbo"]
    w = await add_remote(cw)
    r = await cw.client.post(f"/api/workers/{w['id']}/models/large-v3-turbo/unload")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["unloaded"] == "large-v3-turbo" and body["was_loaded"] is True
    assert body["freed_mb"] == 1234
    assert cuda_stt.unloads == ["large-v3-turbo"] and cuda_stt.loaded_models == []


async def test_cuda_unload_when_not_resident_is_200(cw, cuda_stt):
    """A second click must not fail: the worker's end state already holds."""
    w = await add_remote(cw)
    r = await cw.client.post(f"/api/workers/{w['id']}/models/large-v3-turbo/unload")
    assert r.status_code == 200 and r.json()["was_loaded"] is False


async def test_cuda_unload_unknown_model_is_404(cw, cuda_stt):
    w = await add_remote(cw)
    r = await cw.client.post(f"/api/workers/{w['id']}/models/nope/unload")
    assert r.status_code == 404 and "model_not_found" in r.json()["error"]


async def test_cuda_unload_while_busy_is_409(cw, cuda_stt):
    w = await add_remote(cw)
    cuda_stt.busy = True
    r = await cw.client.post(f"/api/workers/{w['id']}/models/large-v3-turbo/unload")
    assert r.status_code == 409 and r.json()["detail"].startswith("busy:")


async def test_unload_on_a_native_worker_is_409(hw):
    """The native Mac worker has no per-model route: say so instead of pretending it unloaded."""
    mac = (await hw.client.get("/api/workers")).json()["workers"][0]
    r = await hw.client.post(f"/api/workers/{mac['id']}/models/large-v3-turbo/unload")
    assert r.status_code == 409 and "one model at a time" in r.json()["error"]


# ------------------------------------------------------------------ #48: remove a model from disk
async def test_cuda_delete_model_passthrough(cw, cuda_stt):
    """The worker's own answer (`removed`, `freed_bytes`, the re-listed models) comes back untouched."""
    w = await add_remote(cw)
    r = await cw.client.delete(f"/api/workers/{w['id']}/models/large-v3-turbo")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] is True and body["removed"] == "large-v3-turbo"
    assert body["freed_mb"] == 1546 and body["freed_bytes"] == 1_621_668_947
    assert cuda_stt.deletes == ["large-v3-turbo"] and cuda_stt.models[0]["present"] is False
    assert [m["id"] for m in body["models"] if m["present"]] == []      # large-v3 was never downloaded


async def test_cuda_delete_accepts_a_repo_id_path(cw, cuda_stt):
    """The route is `{model_id:path}`, so a repo id (a `/`-separated id) reaches the worker whole."""
    cuda_stt.models.append({"id": "Systran/faster-whisper-large-v3", "name": "large-v3", "present": True,
                            "loaded": False, "size_bytes": 1, "default": False, "downloadable": True})
    w = await add_remote(cw)
    r = await cw.client.delete(f"/api/workers/{w['id']}/models/Systran/faster-whisper-large-v3")
    assert r.status_code == 200, r.text
    assert r.json()["removed"] == "Systran/faster-whisper-large-v3"
    assert cuda_stt.deletes == ["Systran/faster-whisper-large-v3"]


@pytest.mark.parametrize("reason", ["busy", "model_loaded", "downloading"])
async def test_cuda_delete_409_reasons_pass_through(cw, cuda_stt, reason):
    """All three refusals are 409 with the worker's own sentence: the console names the real reason."""
    w = await add_remote(cw)
    cuda_stt.delete_block = reason
    r = await cw.client.delete(f"/api/workers/{w['id']}/models/large-v3-turbo")
    assert r.status_code == 409
    assert r.json()["error"].startswith(f"{reason}:")
    assert cuda_stt.deletes == []                                       # nothing was removed


@pytest.mark.parametrize("model_id", ["nope", "large-v3"])              # unknown id / known, no folder
async def test_cuda_delete_404_passes_through(cw, cuda_stt, model_id):
    w = await add_remote(cw)
    r = await cw.client.delete(f"/api/workers/{w['id']}/models/{model_id}")
    assert r.status_code == 404 and "model_not_found" in r.json()["error"]
    assert cuda_stt.deletes == []


async def test_cuda_delete_500_read_only_volume_is_not_hidden_as_502(cw, cuda_stt):
    """A volume that refuses the unlink is the worker's own 500 with its text, never a generic gateway error."""
    w = await add_remote(cw)
    cuda_stt.delete_fails = True
    r = await cw.client.delete(f"/api/workers/{w['id']}/models/large-v3-turbo")
    assert r.status_code == 500 and "Read-only file system" in r.json()["error"]
    assert cuda_stt.deletes == []


async def test_delete_on_a_native_worker_is_409(hw):
    """The native Mac worker has no DELETE route (LM Studio owns those folders): say so, remove nothing."""
    mac = (await hw.client.get("/api/workers")).json()["workers"][0]
    r = await hw.client.delete(f"/api/workers/{mac['id']}/models/large-v3-turbo")
    assert r.status_code == 409 and "no route for removing a model" in r.json()["error"]
    assert (await hw.client.delete("/api/workers/nope/models/large-v3-turbo")).status_code == 404


async def test_delete_on_a_plain_openai_worker_is_409(hw):
    """A plain OpenAI-compatible server does not manage models: refuse instead of sending it a strange DELETE."""
    w = await add_remote(hw)
    r = await hw.client.delete(f"/api/workers/{w['id']}/models/large-v3-turbo")
    assert r.status_code == 409 and "manage models" in r.json()["error"]


async def test_cuda_health_models_card_uses_worker_ids(cw, cuda_stt):
    w = await add_remote(cw)
    await cw.client.patch(f"/api/workers/{w['id']}", json={"is_default": True})
    await cw.svc.health.refresh()
    h = (await cw.client.get("/api/health")).json()["worker"]
    assert h["backend"] == "cuda" and h["mem_kind"] == "vram"
    assert h["models_dir"] == "/models" and h["idle_unload_min"] == 5
    models = {x["key"]: x for x in h["models"]}
    assert models["turbo"]["model_id"] == "large-v3-turbo" and models["turbo"]["installed"] is True
    assert models["large-v3"]["model_id"] == "large-v3" and models["large-v3"]["installed"] is False


async def test_cuda_health_reports_the_loaded_model_not_the_configured_one(cw, cuda_stt):
    """The live bug: Turbo evicted, Large-v3 resident, while the worker's default model is still Turbo."""
    cuda_stt.loaded_models = ["large-v3"]
    w = await add_remote(cw)
    await cw.client.patch(f"/api/workers/{w['id']}", json={"is_default": True})
    await cw.svc.health.refresh()
    h = (await cw.client.get("/api/health")).json()["worker"]
    assert h["loaded_model"] == "large-v3"
    assert h["model"] == "large-v3-turbo" and h["model_id"] == "large-v3-turbo"   # configured: unchanged
    assert h["model_loaded"] is True


async def test_cuda_health_with_nothing_loaded_reports_null(cw):
    w = await add_remote(cw)
    await cw.client.patch(f"/api/workers/{w['id']}", json={"is_default": True})
    await cw.svc.health.refresh()
    h = (await cw.client.get("/api/health")).json()["worker"]
    assert h["loaded_model"] is None and h["model_loaded"] is False
    assert h["model"] == "large-v3-turbo"


# ------------------------------------------------------------------ #48: the remove state in both payloads
# The worker sends these four keys per model; the app forwards them verbatim (it never recomputes them).
REMOVABLE_ROWS = [
    {"id": "large-v3-turbo", "name": "large-v3-turbo", "present": True, "loaded": True,
     "size_bytes": 1_621_668_947, "default": True, "downloadable": True,
     "disk_mb": 1546, "can_remove": False, "remove_blocked_reason": "in_use",
     "remove_reason": "In use — it unloads after 5 minutes idle."},
    {"id": "large-v3", "name": "large-v3", "present": True, "loaded": False,
     "size_bytes": 3_090_839_273, "default": False, "downloadable": True,
     "disk_mb": 2948, "can_remove": True, "remove_blocked_reason": None, "remove_reason": None},
]
REMOVE_KEYS = ("disk_mb", "can_remove", "remove_blocked_reason", "remove_reason")


@pytest.fixture
def removable_stt():
    return FakeSTT(device="cuda", models=[dict(m) for m in REMOVABLE_ROWS])


async def test_remove_state_is_forwarded_to_the_workers_payload(make_harness, removable_stt):
    """`GET /api/workers` → `models[]`: the console's Remove button reads `can_remove` here."""
    h = await make_harness(worker_transport=httpx.MockTransport(removable_stt))
    w = await add_remote(h)
    row = _worker_row((await h.client.get("/api/workers")).json(), w["id"])
    assert row["models_capable"] is True                       # the extra keys never hide the capability
    rows = {m["id"]: m for m in row["models"]}
    assert {k: rows["large-v3"][k] for k in REMOVE_KEYS} == {k: REMOVABLE_ROWS[1][k] for k in REMOVE_KEYS}
    assert {k: rows["large-v3-turbo"][k] for k in REMOVE_KEYS} == {
        "disk_mb": 1546, "can_remove": False, "remove_blocked_reason": "in_use",
        "remove_reason": "In use — it unloads after 5 minutes idle."}


async def test_remove_state_is_forwarded_to_health_models(make_harness, removable_stt):
    """`GET /api/health` → `worker.models[]` (keyed by app key) carries the same numbers and sentences."""
    h = await make_harness(worker_transport=httpx.MockTransport(removable_stt))
    w = await add_remote(h)
    await h.client.patch(f"/api/workers/{w['id']}", json={"is_default": True})
    await h.svc.health.refresh()
    models = {m["key"]: m for m in (await h.client.get("/api/health")).json()["worker"]["models"]}
    assert models["large-v3"]["can_remove"] is True and models["large-v3"]["disk_mb"] == 2948
    assert models["large-v3"]["remove_blocked_reason"] is None and models["large-v3"]["remove_reason"] is None
    assert models["turbo"]["can_remove"] is False and models["turbo"]["disk_mb"] == 1546
    assert models["turbo"]["remove_blocked_reason"] == "in_use"
    assert models["turbo"]["remove_reason"] == "In use — it unloads after 5 minutes idle."


async def test_a_worker_from_before_48_has_no_remove_keys(cw):
    """CUDA_MODELS sends none of the four: both payloads stay exactly as before — no invented affordance."""
    w = await add_remote(cw)
    await cw.client.patch(f"/api/workers/{w['id']}", json={"is_default": True})
    await cw.svc.health.refresh()
    row = _worker_row((await cw.client.get("/api/workers")).json(), w["id"])
    assert row["models_capable"] is True and row["models"]
    assert all(k not in m for m in row["models"] for k in REMOVE_KEYS)
    models = (await cw.client.get("/api/health")).json()["worker"]["models"]
    assert all(k not in m for m in models for k in REMOVE_KEYS)


# ------------------------------------------------------------------ P7: no native MLX worker on Linux
# seed_builtin: the builtin "This Mac" is a native MLX worker, so on Linux it must be disabled and never
# left as the default. On macOS (or an unknown platform) nothing changes.
def _seed_store(tmp_path):
    from whisper_app.db import Database
    from whisper_app.workers import WorkerStore

    db = Database(str(tmp_path / "seed.db"))
    return db, WorkerStore(db)


def test_seed_builtin_linux_disables_the_builtin_and_moves_the_default(tmp_path):
    db, st = _seed_store(tmp_path)
    st.seed_builtin("http://127.0.0.1:9001", "x" * 20)                  # a Mac DB: builtin enabled + default
    mac = st.default()
    assert mac["builtin"] and mac["enabled"] and mac["is_default"]
    other = st.create(name="4070 CUDA", kind="openai_compatible", url="http://host.docker.internal:9000/v1")
    st.seed_builtin("http://127.0.0.1:9001", "x" * 20, platform="linux")
    mac2 = st.row(mac["id"])
    assert not mac2["enabled"] and not mac2["is_default"]
    assert st.row(other["id"])["is_default"] and st.default()["id"] == other["id"]
    assert db.one("SELECT COUNT(*) AS n FROM workers WHERE is_default=1")["n"] == 1
    db.close()


def test_seed_builtin_linux_without_another_worker_leaves_no_default(tmp_path):
    db, st = _seed_store(tmp_path)
    st.seed_builtin("http://127.0.0.1:9001", "x" * 20)
    st.seed_builtin("http://127.0.0.1:9001", "x" * 20, platform="linux")
    (mac,) = st.rows()
    assert mac["builtin"] and not mac["enabled"] and not mac["is_default"]
    assert db.one("SELECT COUNT(*) AS n FROM workers WHERE is_default=1")["n"] == 0
    db.close()


def test_seed_builtin_linux_never_creates_the_builtin_and_keeps_url_and_token(tmp_path):
    db, st = _seed_store(tmp_path)
    st.seed_builtin("http://127.0.0.1:9001", "x" * 20, platform="linux")   # empty DB: nothing to disable
    assert st.rows() == []
    st.seed_builtin("http://127.0.0.1:9001", "x" * 20)                     # now a Mac had created it
    st.seed_builtin("http://127.0.0.1:9100", "y" * 20, platform="linux")   # the Linux boot must not overwrite
    (mac,) = st.rows()
    assert mac["url"] == "http://127.0.0.1:9001" and mac["token"] == "x" * 20
    assert not mac["enabled"] and st.row(mac["id"])["kind"] == "native"
    db.close()


def test_seed_builtin_linux_is_idempotent_and_keeps_a_disabled_builtin_disabled(tmp_path):
    db, st = _seed_store(tmp_path)
    st.seed_builtin("http://127.0.0.1:9001", "x" * 20)
    st.seed_builtin("http://127.0.0.1:9001", "x" * 20, platform="linux")
    first = st.row(st.rows()[0]["id"])
    st.seed_builtin("http://127.0.0.1:9001", "x" * 20, platform="linux")
    second = st.row(first["id"])
    assert (first["enabled"], first["is_default"]) == (0, 0) == (second["enabled"], second["is_default"])
    db.close()


def test_seed_builtin_darwin_creates_the_builtin_enabled_and_default(tmp_path):
    db, st = _seed_store(tmp_path)
    st.seed_builtin("http://127.0.0.1:9001/", "x" * 20, platform="darwin")
    (mac,) = st.rows()
    assert mac["builtin"] and mac["enabled"] and mac["is_default"] and mac["kind"] == "native"
    assert mac["url"] == "http://127.0.0.1:9001" and mac["token"] == "x" * 20
    st.seed_builtin("http://127.0.0.1:9100", "y" * 20, platform="darwin")   # still mirrors .env on every boot
    mac2 = st.rows()[0]
    assert (mac2["id"], mac2["url"], mac2["token"]) == (mac["id"], "http://127.0.0.1:9100", "y" * 20)
    assert mac2["enabled"] and mac2["is_default"]
    db.close()


def test_seed_builtin_unknown_platform_behaves_like_darwin(tmp_path):
    """The app opens the DB before the helper has written host.json: keep the old (Mac) behaviour."""
    db, st = _seed_store(tmp_path)
    st.seed_builtin("http://127.0.0.1:9001", "x" * 20, platform=None)
    (mac,) = st.rows()
    assert mac["builtin"] and mac["enabled"] and mac["is_default"]
    db.close()


def test_seed_builtin_darwin_does_not_steal_a_default_from_another_worker(tmp_path):
    db, st = _seed_store(tmp_path)
    other = st.create(name="RTX laptop", kind="openai_compatible", url="http://192.168.1.50:9000/v1",
                      token="t" * 20, is_default=True)
    st.seed_builtin("http://127.0.0.1:9001", "x" * 20, platform="darwin")
    mac = st.db.one("SELECT * FROM workers WHERE builtin=1")
    assert mac["enabled"] and not mac["is_default"] and mac["kind"] == "native"
    assert st.default()["id"] == other["id"]
    db.close()


# ------------------------------------------------------------------ #50 S0: the local CUDA row gets the token
# The live Deploy precondition: `GPU worker (this machine)` is an openai_compatible row with no token, so
# recreating the worker with a WORKER_TOKEN would make the console answer `auth failed`. The row is filled from
# .env on boot when it has no token — and only that row, never one the owner added for another machine, and
# never over a token the owner typed (W5: `.env` and the row disagreeing is warned about, not silently reverted).
def test_local_cuda_row_gets_the_env_token_on_boot(tmp_path):
    from whisper_app.workers import LOCAL_CUDA_URL

    db, st = _seed_store(tmp_path)
    st.seed_builtin("http://127.0.0.1:9001", "", platform="linux")            # a Linux DB: no builtin row
    gpu = st.create(name="GPU worker (this machine)", kind="openai_compatible", url=LOCAL_CUDA_URL,
                    model="large-v3-turbo")
    assert gpu["token"] is None
    assert st.seed_local_cuda_token("e" * 32) is True
    assert st.row(gpu["id"])["token"] == "e" * 32
    assert st.seed_local_cuda_token("e" * 32) is False                        # idempotent: nothing to write
    db.close()


def test_a_token_the_owner_typed_into_the_local_row_is_left_alone_and_warned_about(tmp_path):
    """W5: the boot seed must not revert a value the owner typed. It says the two disagree, once per boot."""
    import logging

    from whisper_app.workers import LOCAL_CUDA_URL

    db, st = _seed_store(tmp_path)
    typed = st.create(name="GPU worker (this machine)", kind="openai_compatible", url=LOCAL_CUDA_URL,
                      token="t" * 20)
    logger = logging.getLogger("whisper_app.workers")
    records = []
    handler = logging.Handler()
    handler.emit = records.append
    logger.addHandler(handler)
    try:
        assert st.seed_local_cuda_token("e" * 32) is False                   # the row wins
        assert st.seed_local_cuda_token("e" * 32) is False                   # still nothing to write
    finally:
        logger.removeHandler(handler)
    assert st.row(typed["id"])["token"] == "t" * 20
    warnings = [r for r in records if r.levelno == logging.WARNING]
    assert warnings and all("differs from WORKER_TOKEN in .env" in r.getMessage() for r in warnings)
    assert all("e" * 32 not in r.getMessage() for r in records)              # the token itself is never logged
    db.close()


def test_a_user_added_remote_row_keeps_its_own_token(tmp_path):
    from whisper_app.workers import LOCAL_CUDA_URL

    db, st = _seed_store(tmp_path)
    remote = st.create(name="RTX laptop", kind="openai_compatible", url="http://192.168.1.50:9000/v1",
                       token="r" * 20)
    local = st.create(name="GPU worker (this machine)", kind="openai_compatible", url=LOCAL_CUDA_URL)
    native = st.create(name="Other MLX", kind="native", url="http://127.0.0.1:9100", token="n" * 20)
    assert st.seed_local_cuda_token("e" * 32) is True
    assert st.row(remote["id"])["token"] == "r" * 20                          # another machine: untouched
    assert st.row(native["id"])["token"] == "n" * 20
    assert st.row(local["id"])["token"] == "e" * 32
    db.close()


def test_an_empty_env_token_leaves_the_row_alone(tmp_path):
    from whisper_app.workers import LOCAL_CUDA_URL

    db, st = _seed_store(tmp_path)
    typed = st.create(name="GPU worker (this machine)", kind="openai_compatible", url=LOCAL_CUDA_URL,
                      token="t" * 20)
    blank = st.create(name="No token yet", kind="openai_compatible", url=LOCAL_CUDA_URL)
    for empty in ("", "   ", None):
        assert st.seed_local_cuda_token(empty) is False
    assert st.row(typed["id"])["token"] == "t" * 20                           # never cleared, never overwritten
    assert st.row(blank["id"])["token"] is None
    db.close()


async def test_pool_with_no_worker_row_returns_an_offline_client(tmp_path):
    """A fresh Linux DB has no worker row (the builtin is Mac-only): the pool must not dereference None and
    everything must read as offline (P7: the app has to boot and report worker_offline)."""
    from whisper_app.workers import NoWorker, WorkerPool

    db, st = _seed_store(tmp_path)
    pool = WorkerPool(st, tmp_dir=str(tmp_path))
    assert st.rows() == [] and st.default() is None
    assert isinstance(pool.default_client(), NoWorker)
    with pytest.raises(WorkerOffline):
        await pool.default_client().health()
    assert await pool.ready_count() == 0
    assert await pool.pick(None, set()) is None
    assert await pool.list_public() == []
    await pool.aclose()
    db.close()
