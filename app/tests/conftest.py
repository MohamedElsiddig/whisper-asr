import asyncio
import os
import subprocess

import httpx
import pytest

from whisper_app.config import Settings
from whisper_app.main import create_app
from whisper_app.worker_client import WorkerBusy, WorkerError, WorkerOffline

ENV_KEYS = ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "OPENCODE_API_KEY", "OPENAI_MODEL", "OPENCODE_MODEL",
            "WORKER_TOKEN", "WORKER_URL", "AUDIO_RETENTION_DAYS", "MODEL_IDLE_UNLOAD_MIN", "DEFAULT_LANGUAGE",
            "MAX_UPLOAD_MB", "HOST_HOME", "ALLOWED_DIRS", "HOST_OUTPUT_DIR", "DATA_DIR", "OUTPUT_DIR",
            "SETUP_MODE", "HELPER_DIR", "HELPER_REQUESTS_DIR", "WORKER_SETUP_FILE",
            # the optional access password must never leak in from the owner's .env / shell
            "API_KEY", "APP_PASSWORD", "AUTH_PBKDF2_ITERATIONS", "AUTH_TRUST_LOOPBACK", "AUTH_MAX_FAILURES",
            "APP_BIND")


class FakeWorker:
    """Stands in for WorkerClient (same async interface)."""

    def __init__(self):
        self.online = True
        self.busy_times = 0
        self.fail: str | None = None
        self.gate: asyncio.Event | None = None
        self.calls: list[dict] = []
        self.config_calls: list[float] = []
        self.idle = 5
        self.segments_fn = None
        self.pid = 1000                # process identity (watchdog restart detection)
        self.stall_once = False        # next transcribe raises WorkerTimeout once
        self.health_down = False       # /health fails while True
        self.shutdowns = 0
        self.detected = "ar"          # what "auto" detects
        self.detect_prob = 0.98
        self.detect_fail: str | None = None
        self.detect_calls: list[dict] = []
        self.model_present = True
        # P3.8 S5: the built-in text model on this (native) worker
        self.text_calls: list[dict] = []
        self.text_fail: str | None = None
        self.text_reply = "OK"
        self.text_installed = True
        self.text_model = "mlx-community/Qwen2.5-3B-Instruct-4bit"
        # P3.7: repo ids of the models downloaded on this fake worker
        self.installed = {"mlx-community/whisper-large-v3-turbo", "mlx-community/whisper-large-v3-mlx"}
        self.legacy = False      # a worker from before P3.7: /health has no `models` (ignores X-Options model)
        self.segments = [{"start": 0.0, "end": 1.5, "text": " مرحبا مرحبا مرحبا مرحبا "},
                         {"start": 1.5, "end": 2.9, "text": "access to GoDaddy"},
                         {"start": 2.9, "end": 3.0, "text": "   "}]

    async def aclose(self):
        pass

    async def shutdown(self):
        self.shutdowns += 1
        self.pid += 1                  # the supervisor starts a new process
        self.health_down = False
        return {"shutting_down": True}

    async def health(self):
        if not self.online or self.health_down:
            raise WorkerOffline("fake offline")
        h = await self._health()
        if self.legacy:
            for k in ("models", "models_root", "models_root_kind"):
                h.pop(k)
        return h

    async def _health(self):
        return {"online": True, "model_loaded": bool(self.calls), "device": "Apple M5 Max", "runtime": "metal · mlx",
                "model": "large-v3-turbo", "model_path": "/m", "model_present": self.model_present,
                "backend": "mlx", "model_id": "mlx-community/whisper-large-v3-turbo", "dtype": "fp16",
                "active_mem_bytes": 1600 << 20 if self.calls else 0, "peak_mem_bytes": 2000 << 20,
                "total_mem_bytes": 36 << 30, "idle_unload_min": self.idle, "last_used_at": None, "uptime_sec": 1,
                "pid": self.pid, "started_at": f"2026-10-22T08:00:{self.pid % 60:02d}Z",
                "models": [{"id": m, "name": m.rsplit("/", 1)[-1], "present": m in self.installed, "loaded": False,
                            "size_bytes": 1000} for m in ("mlx-community/whisper-large-v3-turbo",
                                                          "mlx-community/whisper-large-v3-mlx")],
                "models_root": "/Users/test/.lmstudio/models", "models_root_kind": "lmstudio",
                # P3.8 S5: the built-in clean-up model (Mac only)
                "text_models": {"available": True, "installed": self.text_installed, "model": self.text_model,
                                "loaded": False, "size_bytes": 2_100_000_000, "runtime": "metal · mlx-lm",
                                "idle_unload_min": 5, "error": None}}

    async def text_generate(self, system, user, max_tokens=1024, timeout=120.0):
        self.text_calls.append({"system": system, "user": user, "max_tokens": max_tokens, "timeout": timeout})
        if self.text_fail:
            raise WorkerError(self.text_fail)
        return self.text_reply

    async def set_config(self, idle):
        self.config_calls.append(idle)
        self.idle = idle
        return await self.health()

    async def detect(self, pcm_path, start_byte, length, model=None):
        if not self.online:
            raise WorkerOffline("fake offline")
        self.detect_calls.append({"start_byte": start_byte, "bytes": length, "pcm": pcm_path, "model": model})
        if self.detect_fail:
            raise WorkerError(self.detect_fail)
        return {"language": self.detected, "probability": self.detect_prob}

    async def transcribe(self, pcm_path, language, prompt, audio_sec, start_byte=0, length=None, model=None,
                         task="transcribe"):
        if not self.online:
            raise WorkerOffline("fake offline")
        if self.busy_times:
            self.busy_times -= 1
            raise WorkerBusy("busy")
        if self.stall_once:
            self.stall_once = False
            from whisper_app.worker_client import WorkerTimeout
            raise WorkerTimeout("worker call timed out at fake/transcribe")
        if model and model not in self.installed:
            from whisper_app.worker_client import WorkerModelNotInstalled
            raise WorkerModelNotInstalled(f"model_not_installed: {model}")
        size = os.path.getsize(pcm_path) - start_byte if length is None else length
        self.calls.append({"language": language, "prompt": prompt, "bytes": size, "audio_sec": audio_sec,
                           "start_byte": start_byte, "pcm": pcm_path, "model": model, "task": task})
        if self.gate is not None:
            await self.gate.wait()
        await asyncio.sleep(0.01)
        if self.fail:
            raise WorkerError(self.fail)
        segs = self.segments_fn(audio_sec, model) if self.segments_fn and self.segments_fn.__code__.co_argcount == 2 \
            else self.segments_fn(audio_sec) if self.segments_fn else self.segments
        return {"language": language or self.detected, "segments": segs, "processing_sec": 0.1}


@pytest.fixture
def clean_env(monkeypatch):
    for k in ENV_KEYS:
        monkeypatch.delenv(k, raising=False)


@pytest.fixture
def host(tmp_path):
    """A fake host home with the allowed folders (stands in for the read-only bind mounts)."""
    home = tmp_path / "home"
    for d in ("Downloads", "Desktop", "Documents", "Library"):
        (home / d).mkdir(parents=True)
    return home


@pytest.fixture
def settings(tmp_path, host, clean_env):
    (tmp_path / "static").mkdir()
    return Settings(data_dir=str(tmp_path / "data"), output_dir=str(tmp_path / "out"), host_home=str(host),
                    host_output_dir="/Users/test/Downloads/whisper-asr", static_dir=str(tmp_path / "static"),
                    worker_retry_sec=0.05, worker_probe_ttl=0.05, worker_token="x" * 20,
                    # never the real run/helper mounts (make test runs in the app image with them mounted)
                    helper_dir=str(tmp_path / "helper"), helper_requests_dir=str(tmp_path / "helper" / "requests"),
                    worker_setup_file=str(tmp_path / "worker-setup.json"))


@pytest.fixture(scope="session")
def wav(tmp_path_factory):
    """A real 3-second WAV made with ffmpeg (the image has it)."""
    p = tmp_path_factory.mktemp("audio") / "tone.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=3", "-ac", "1",
                    "-ar", "22050", str(p)], check=True)
    return p


@pytest.fixture
def fake_worker():
    return FakeWorker()


class Harness:
    def __init__(self, app, client, worker):
        self.app, self.client, self.worker = app, client, worker
        self.svc = app.state.services

    async def upload(self, wav, **form):
        with open(wav, "rb") as f:
            r = await self.client.post("/api/jobs", files={"file": ("recording.wav", f, "audio/wav")},
                                       data=form)
        assert r.status_code == 201, r.text
        return r.json()

    async def wait_status(self, job_id, statuses=("done", "failed", "cancelled"), timeout=10.0):
        deadline = asyncio.get_running_loop().time() + timeout
        while True:
            job = (await self.client.get(f"/api/jobs/{job_id}")).json()
            if job["status"] in statuses:
                return job
            assert asyncio.get_running_loop().time() < deadline, f"timeout, job is {job['status']}"
            await asyncio.sleep(0.02)


class Lifespan:
    """Runs an app's lifespan inside one dedicated task (anyio cancel scopes must exit where they entered)."""

    def __init__(self, app):
        self.app = app
        self.ready, self.stop = asyncio.Event(), asyncio.Event()
        self.task = None

    async def _run(self):
        async with self.app.router.lifespan_context(self.app):
            self.ready.set()
            await self.stop.wait()

    async def __aenter__(self):
        self.task = asyncio.create_task(self._run())
        await asyncio.wait({self.task, asyncio.ensure_future(self.ready.wait())},
                           return_when=asyncio.FIRST_COMPLETED)
        if self.task.done():
            self.task.result()
        return self

    async def __aexit__(self, *exc):
        self.stop.set()
        await self.task


@pytest.fixture
async def make_harness(settings, fake_worker):
    """Factory: build an app (optionally with provider client mocks) and run its lifespan."""
    opened = []

    async def make(provider_clients=None, worker=None, settings_override=None, worker_transport=None):
        w = worker or fake_worker
        app = create_app(settings_override or settings, worker=w, provider_clients=provider_clients,
                         worker_transport=worker_transport)
        life = await Lifespan(app).__aenter__()
        client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:9000")
        opened.append((life, client))
        return Harness(app, client, w)

    yield make
    for life, client in reversed(opened):
        await client.aclose()
        await life.__aexit__(None, None, None)


@pytest.fixture
async def h(make_harness):
    return await make_harness()
