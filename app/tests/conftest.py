import asyncio
import os
import subprocess

import httpx
import pytest

from whisper_app.config import Settings
from whisper_app.main import create_app
from whisper_app.worker_client import WorkerBusy, WorkerError, WorkerOffline, WorkerStatusError

ENV_KEYS = ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "OPENCODE_API_KEY", "OPENAI_MODEL", "OPENCODE_MODEL",
            "WORKER_TOKEN", "WORKER_URL", "AUDIO_RETENTION_DAYS", "MODEL_IDLE_UNLOAD_MIN", "DEFAULT_LANGUAGE",
            "MAX_UPLOAD_MB", "HOST_HOME", "ALLOWED_DIRS", "HOST_OUTPUT_DIR", "DATA_DIR", "OUTPUT_DIR",
            "SETUP_MODE", "HELPER_DIR", "HELPER_REQUESTS_DIR", "WORKER_SETUP_FILE",
            # the optional access password must never leak in from the owner's .env / shell
            "API_KEY", "APP_PASSWORD", "AUTH_PBKDF2_ITERATIONS", "AUTH_TRUST_LOOPBACK", "AUTH_MAX_FAILURES",
            "APP_BIND", "TRUSTED_PROXY_IPS", "APP_TLS_PORT", "TLS_PUBLIC_DIR",
            # P10 MW2: deploy/compose.wyoming.yml hands these to the container; tests set their own
            "WYOMING_ENHANCE", "WYOMING_DENOISE", "WYOMING_BIND", "WYOMING_PORTS", "WYOMING_PUBLISHED", "WYOMING_LISTEN_HOST", "WYOMING_MAX_LISTENERS",
            "WYOMING_MAX_CONN", "WYOMING_MAX_CONN_TOTAL", "WYOMING_IDLE_SEC", "WYOMING_MAX_CONN_SEC", "APP_HOST_PORT",
            # stage MT: text-to-speech (never the live companion or the real tts-models volume)
            "TTS_PARADEE_URL", "TTS_MODELS_DIR", "TTS_MAX_CHARS", "TTS_ENGINE_TIMEOUT_SEC",
            # P10 MP: the LM Studio proxy's port and limits
            "LM_PROXY_PORT", "LM_PROXY_MAX_BODY_MB", "LM_PROXY_MAX_CONCURRENT", "LM_PROXY_FIRST_BYTE_SEC",
            "LM_PROXY_IDLE_SEC", "LM_PROXY_MAX_SEC", "LM_PROXY_WRITE_STALL_SEC")

# #49: a custom model's card key — `custom-<slug>-<sha256[:8]>`, 34 characters, so the old 32-character
# `builtin_model` bound would have refused every custom row. Shared with the tests that assert forwarding.
CUSTOM_ID = "custom-unsloth-qwen3.5-4b-0a1b2c3d"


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
        self.floor_calls: list = []    # MI: `whisper_floor_min` attempts (a pre-MI worker refuses each one)
        self.shutdowns = 0
        self.detected = "ar"          # what "auto" detects
        self.detect_prob = 0.98
        self.detect_fail: str | None = None
        self.detect_calls: list[dict] = []
        self.detect_probs: dict | None = None      # BUG-10: the worker's top-5 `language_probs`
        self.detect_507 = 0                        # that many detect calls answer 507
        self.transcribe_507 = 0                    # that many transcribe calls answer 507
        self.model_present = True
        # P3.8 S5: the built-in text model on this (native) worker
        self.text_calls: list[dict] = []
        self.text_fail: str | None = None
        self.text_reply = "OK"
        self.text_installed = True
        self.text_model = "mlx-community/Qwen2.5-3B-Instruct-4bit"
        # #44 stage 3: the worker's `text_model` block (None = the default one below; {} = a worker that does
        # not publish it) and its lifecycle routes
        self.text_block: dict | None = None
        self.text_download_calls: list[str | None] = []
        self.text_delete_calls: list[str | None] = []
        self.text_unloads = 0
        self.text_route_error: Exception | None = None   # raise it from any /text/* lifecycle route
        self.text_context_calls: list[int] = []          # #44f: the Context selector's push
        self.text_context_models: list[str | None] = []  # #47: the card key each push named (None = not sent)
        self.text_context_error: Exception | None = None
        self.text_download_state = {"status": "idle", "model_id": None, "bytes": 0, "total": None, "error": None}
        # #54: the Whisper model released before an LM Studio clean-up (`POST /unload`)
        self.unloads = 0
        self.unload_fail: Exception | None = None
        # #49: custom GGUF models from Hugging Face (the worker fetches, verifies and stores them)
        self.custom_inspect_calls: list[dict] = []
        self.custom_add_calls: list[dict] = []
        self.custom_delete_calls: list[str] = []
        self.custom_error: Exception | None = None        # raise it from any /text/custom/* route
        self.custom_add_busy = False                      # the worker answers 200 + `warning` instead of 202
        self.custom_inspect_body: dict = {
            "source": "hf", "repo": "unsloth/Qwen3.5-4B-GGUF",
            "repo_url": "https://huggingface.co/unsloth/Qwen3.5-4B-GGUF",
            "revision": "7f3c1a2d4e5f60718293a4b5c6d7e8f901234567", "revision_short": "7f3c1a2",
            "requested_revision": "main",
            "licence": {"id": "apache-2.0", "name": "Apache-2.0", "url": "https://www.apache.org/licenses/LICENSE-2.0"},
            "arch_supported": True,
            "files": [{"name": "Qwen3.5-4B-Q4_K_M.gguf", "size": 2_600_000_000, "size_mb": 2480,
                       "quant": "Q4_K_M", "arch": "qwen35", "context": 262144, "single": True,
                       "sha256": "0a1b2c3d" * 8, "header_read": True, "id": CUSTOM_ID,
                       "installed": False, "blocked_code": None, "blocked_reason": None}],
            "disk": {"used_mb": 0, "total_mb": 24576, "models": 0, "max_models": 5, "max_file_mb": 12288,
                     "free_disk_mb": 90000},
            "warnings": [],
        }
        # P3.7: repo ids of the models downloaded on this fake worker
        self.installed = {"mlx-community/whisper-large-v3-turbo", "mlx-community/whisper-large-v3-mlx"}
        self.ar_listed = False   # #68: this Mac lists the dialect Turbo row (present once "large-v3-turbo-ar" is installed)
        self.converts: list[str] = []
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
                                                          "mlx-community/whisper-large-v3-mlx")]
                + ([{"id": "large-v3-turbo-ar", "name": "Whisper Turbo · Arabic dialects", "engine": "whisper",
                     "present": "large-v3-turbo-ar" in self.installed, "loaded": False, "size_bytes": 1000,
                     "languages": ["ar"], "promptable": False, "converted": True, "convertible": False,
                     "downloadable": True}] if self.ar_listed else []),
                "models_root": "/Users/test/.lmstudio/models", "models_root_kind": "lmstudio",
                # P3.8 S5: the built-in clean-up model (Mac only)
                "text_models": {"available": True, "installed": self.text_installed, "model": self.text_model,
                                "loaded": False, "size_bytes": 2_100_000_000, "runtime": "metal · mlx-lm",
                                "idle_unload_min": 5, "error": None},
                # #44: the block the app forwards (band, figures, models, context) — worker-owned thresholds
                "text_model": self._text_block()}

    def _text_block(self) -> dict:
        """The default `text_model` block: a 24 GB Mac on unified memory (`room`), one installed 3B model.
        Tests that need another card replace `text_block` with a full block (helper in test_text_models)."""
        if self.text_block is not None:
            return self.text_block
        return {
            "supported": True, "band": "room", "reason": "24.0 GB unified memory · both models fit",
            "mem_kind": "unified", "gpu_name": None, "total_mb": 24576, "free_mb": 20_000, "need_mb": 3212,
            "min_total_mb": 6000, "tight_total_mb": 11500, "large_total_mb": 16000, "headroom_mb": 4500,
            "whisper_mb": 1500, "whisper_worst_mb": 2944, "n_ctx": None, "max_input_chars": None,
            "safe_batch_chars": None, "context_options": [],
            "runtime": {"name": "mlx-lm", "installed": True, "error": None, "n_ctx": None, "n_ctx_options": []},
            "model": self.text_model, "loaded": None, "evicted_whisper": False,
            "unload_whisper": False, "unload_default": False,
            "models": [{"id": self.text_model, "label": "qwen2.5-3b-instruct", "quant": "4bit",
                        "size_bytes": 2_100_000_000, "peak_mb": 2100, "need_mb": 3212, "kv_mb": None,
                        "min_total_mb": 6000, "installed": self.text_installed, "default": True,
                        "allowed": True, "download": dict(self.text_download_state)}]}

    async def text_generate(self, system, user, max_tokens=1024, timeout=120.0, model=None,
                            unload_whisper=None):
        self.text_calls.append({"system": system, "user": user, "max_tokens": max_tokens, "timeout": timeout,
                                "model": model, "unload_whisper": unload_whisper})
        if self.text_fail:
            raise WorkerError(self.text_fail)
        return self.text_reply

    def _text_route(self):
        if self.text_route_error is not None:
            raise self.text_route_error

    async def text_download(self, model_id=None):
        self.text_download_calls.append(model_id)
        self._text_route()
        self.text_download_state = {"status": "running", "model_id": model_id, "bytes": 0,
                                    "total": 2_104_932_768, "error": None}
        return {"download": dict(self.text_download_state)}

    async def text_cancel_download(self):
        self._text_route()
        self.text_download_state = {"status": "cancelled",
                                    "model_id": self.text_download_state.get("model_id"),
                                    "bytes": 0, "total": 2_104_932_768, "error": None}
        return {"download": dict(self.text_download_state)}

    async def text_unload(self):
        self.text_unloads += 1
        self._text_route()
        return {"ok": True, "loaded": False, "freed_mb": 3212, "was_loaded": True}

    async def unload(self):
        """#54: `POST /unload` (the native worker's route) — the reservation freed before an LM Studio model is
        loaded. `unload_fail` makes it raise, so a test can prove the clean-up carries on without it."""
        self.unloads += 1
        if self.unload_fail is not None:
            raise self.unload_fail
        return {"ok": True, "loaded": False}

    async def text_context(self, n_ctx, model=None):
        """#44f: the worker really switches (its block's `n_ctx` is what a clean-up runs with). `model` = the
        card key the app asked to cost the fit against (#47), recorded so a test can assert it was sent."""
        self.text_context_calls.append(n_ctx)
        self.text_context_models.append(model)
        if self.text_context_error is not None:
            raise self.text_context_error
        block = self._text_block()
        previous = block.get("n_ctx")
        block["n_ctx"] = n_ctx
        self.text_block = block
        return {"ok": True, "n_ctx": n_ctx, "previous_n_ctx": previous, "unloaded": False,
                "evicted_whisper": False, "text_model": dict(block)}

    async def text_delete(self, model_id=None):
        self.text_delete_calls.append(model_id)
        self._text_route()
        return {"ok": True, "removed": model_id}

    # #49: the custom-model routes. `text_custom_add`/`_delete` really change `text_block`, so the app's
    # post-action /health refresh (and therefore the state it answers with) is the worker's own answer.
    @staticmethod
    def _custom_row(installed: bool, download: dict | None = None) -> dict:
        return {"id": CUSTOM_ID, "key": CUSTOM_ID, "label": "Qwen3.5-4B-Q4_K_M", "custom": True,
                "group": "custom", "repo": "unsloth/Qwen3.5-4B-GGUF", "revision": "7f3c1a2",
                "licence_name": "Apache-2.0", "licence_url": "https://www.apache.org/licenses/LICENSE-2.0",
                "arch": "qwen35", "context_length": 262144, "blocked_reason": None,
                "vram_estimated": True, "vram_unknown": False, "quant": "Q4_K_M",
                "size_bytes": 2_600_000_000, "peak_mb": 3700, "need_mb": 4912, "kv_mb": 1024,
                "min_total_mb": None, "installed": installed, "default": False, "allowed": True,
                "unverified_on_card": True, "suggested": False,
                "download": download or {"status": "idle", "bytes": 0, "total": None, "error": None}}

    def _with_custom_rows(self, rows: list[dict]) -> dict:
        """The current block with exactly `rows` under `Custom`, and a budget that matches them."""
        block = self._text_block()
        block["models"] = [m for m in block.get("models") or [] if not m.get("custom")] + rows
        used = sum(int((m.get("size_bytes") or 0) / 1_000_000) for m in rows if m.get("installed"))
        block["custom"] = {"supported": True, "used_mb": used, "total_mb": 24576, "models": len(rows),
                           "max_models": 5, "max_file_mb": 12288, "free_disk_mb": 90000,
                           "supported_architectures": ["qwen35", "qwen2", "llama"]}
        self.text_block = block
        return block

    async def text_custom_inspect(self, repo, revision=None):
        self.custom_inspect_calls.append({"repo": repo, "revision": revision})
        self._custom_route()
        return dict(self.custom_inspect_body)

    async def text_custom_add(self, body):
        """`(status, body)` like the real clients: 202 when the download started, or (with
        `custom_add_busy`) the worker's 200 + `warning` for another download already running."""
        self.custom_add_calls.append(dict(body))
        self._custom_route()
        running = {"status": "running", "bytes": 1_100_000_000, "total": 2_600_000_000, "error": None}
        block = self._with_custom_rows([self._custom_row(False, running)])
        if self.custom_add_busy:
            return 200, {"ok": True, "added": True, "download": running,
                         "warning": "Wait for the download to finish.", "text_model": dict(block)}
        return 202, {"ok": True, "added": True, "download": running, "text_model": dict(block)}

    async def text_custom_delete(self, model_id):
        self.custom_delete_calls.append(model_id)
        self._custom_route()
        block = self._with_custom_rows([])
        return {"ok": True, "removed": model_id, "text_model": dict(block)}

    def _custom_route(self):
        if self.custom_error is not None:
            raise self.custom_error

    async def set_config(self, idle):
        self.config_calls.append(idle)
        self.idle = idle
        return await self.health()

    async def set_floor(self, minutes):
        """The native worker from before MI: `/config` without `idle_unload_min` is a 400 (MI S2 review W1)."""
        self.floor_calls.append(minutes)
        if not self.online:
            raise WorkerOffline("fake offline")
        raise WorkerStatusError('worker 400: expected {"idle_unload_min": number}', 400,
                                {"error": 'expected {"idle_unload_min": number}'})

    async def detect(self, pcm_path, start_byte, length, model=None):
        if not self.online:
            raise WorkerOffline("fake offline")
        self.detect_calls.append({"start_byte": start_byte, "bytes": length, "pcm": pcm_path, "model": model})
        if self.detect_fail:
            raise WorkerError(self.detect_fail)
        if self.detect_507:
            self.detect_507 -= 1
            from whisper_app.worker_client import WorkerVramInsufficient
            raise WorkerVramInsufficient("507", 3844, 3689, [])
        if self.detect_probs:
            top = max(self.detect_probs, key=self.detect_probs.get)
            return {"language": top, "probability": self.detect_probs[top], "probs": dict(self.detect_probs)}
        return {"language": self.detected, "probability": self.detect_prob}

    async def convert(self, model_id):
        self.converts.append(model_id)
        return {"download": {"status": "running", "model_id": model_id, "phase": "verifying", "code": None}}

    async def transcribe(self, pcm_path, language, prompt, audio_sec, start_byte=0, length=None, model=None,
                         task="transcribe", words=False):
        if not self.online:
            raise WorkerOffline("fake offline")
        if self.busy_times:
            self.busy_times -= 1
            raise WorkerBusy("busy")
        if self.transcribe_507:
            self.transcribe_507 -= 1
            from whisper_app.worker_client import WorkerVramInsufficient
            raise WorkerVramInsufficient("507", 3844, 3689, [{"name": "qwen", "mb": 3000}])
        if self.stall_once:
            self.stall_once = False
            from whisper_app.worker_client import WorkerTimeout
            raise WorkerTimeout("worker call timed out at fake/transcribe")
        if model and model not in self.installed:
            from whisper_app.worker_client import WorkerModelNotInstalled
            raise WorkerModelNotInstalled(f"model_not_installed: {model}")
        size = os.path.getsize(pcm_path) - start_byte if length is None else length
        self.calls.append({"language": language, "prompt": prompt, "bytes": size, "audio_sec": audio_sec,
                           "start_byte": start_byte, "pcm": pcm_path, "model": model, "task": task, "words": words})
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
                    worker_setup_file=str(tmp_path / "worker-setup.json"),
                    # stage MT: a scratch voice-model folder, and a companion address that refuses at once
                    tts_models_dir=str(tmp_path / "tts-models"), tts_paradee_url="http://127.0.0.1:9",
                    # item 6: never the real /tls-public mount
                    tls_public_dir=str(tmp_path / "tls-public"))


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


def no_local_text_server(request):
    """#54: no LM Studio/Ollama in a test. The text-model sources get this by default, so a clean-up's residency
    check (or a probe a test did not stub) fails like an unreachable server instead of leaving the box."""
    raise httpx.ConnectError("no local text server in tests", request=request)


class Harness:
    def __init__(self, app, client, worker):
        self.app, self.client, self.worker = app, client, worker
        self.svc = app.state.services

    def whisper_engine(self):
        """'Translate with' = Whisper Large-v3 (the default is the text model, 13 Dec)."""
        self.svc.db.set_setting("translate_engine", "whisper")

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

    async def make(provider_clients=None, worker=None, settings_override=None, worker_transport=None,
                   text_transport=httpx.MockTransport(no_local_text_server)):
        w = worker or fake_worker
        app = create_app(settings_override or settings, worker=w, provider_clients=provider_clients,
                         worker_transport=worker_transport, text_transport=text_transport)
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


@pytest.fixture(autouse=True)
def _reset_lmstudio_token_source():
    """#56n4 (review S6): `TextModelService` registers the saved LM Studio token as a module-level source in
    `lmstudio`; reset it after every test so one test's token can never reach another test's fake server."""
    yield
    from whisper_app import lmstudio
    lmstudio.set_token_source(None)
