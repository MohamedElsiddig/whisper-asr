#!/usr/bin/env python3
"""Tests for the CUDA worker's dual-model side (no GPU, no network).

    cd worker/cuda
    docker run --rm -v "$PWD:/work" -w /work --entrypoint /usr/src/.venv/bin/python3 \
        whisper-asr-api:local -m unittest discover -s tests -v

Faster-whisper is never imported for a real model (`ModelCache` gets a fake loader), downloads never
leave the process (`Downloader` gets a fake runner and `hub_total` is patched), and the models live in a
temp folder with the expected sizes shrunk to a few bytes.
"""
import asyncio
import json
import os
import shutil
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import downloader
import modelcache
import models
import server

# Same repos as production, tiny sizes so a "model" is three small files.
SMALL = {
    "large-v3-turbo": ("mobiuslabsgmbh/faster-whisper-large-v3-turbo", "large-v3-turbo", 40, 40),
    "large-v3": ("Systran/faster-whisper-large-v3", "large-v3", 60, 60),
    "tiny-test": ("acme/whisper-tiny-test", "tiny-test", 20, 20),
}


def make_model(root, model_id, known=None, rev="rev1"):
    """Write a complete HF cache snapshot for `model_id` under `root`."""
    known = known or models.KNOWN
    repo, _name, _total, weights = known[model_id]
    folder = Path(root) / f"models--{repo.replace('/', '--')}" / "snapshots" / rev
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "config.json").write_text("{}")
    (folder / "tokenizer.json").write_text("{}")
    (folder / "model.bin").write_bytes(b"x" * weights)
    return folder


class Seg:
    def __init__(self, start, end, text):
        self.start, self.end, self.text = start, end, text
        self.avg_logprob, self.no_speech_prob = -0.2, 0.01


class Info:
    duration = 1.5
    language = "en"
    language_probability = 0.98


class Mark:
    """When the blocking GPU work (model load or inference) began, and an event to wait on for it."""

    def __init__(self):
        self.at = None
        self.event = threading.Event()

    def __call__(self):
        self.at = time.monotonic()
        self.event.set()


class FakeWhisper:
    """Stands in for faster_whisper.WhisperModel: records the folder it was loaded from.

    `delay` makes `transcribe` take as long as a real inference; `on_start` fires the moment the GPU
    work begins, so a test can tell whether the HTTP surface kept answering meanwhile.
    """

    def __init__(self, path, delay=0.0, on_start=None):
        self.path = path
        self.calls = 0
        self.delay = delay
        self.on_start = on_start

    def transcribe(self, path, **kwargs):
        self.calls += 1
        if self.on_start is not None:
            self.on_start()
        if self.delay:
            time.sleep(self.delay)
        return iter([Seg(0.0, 1.0, " hello world")]), Info()


class Upload:
    """Minimal UploadFile: the endpoint only reads it and its filename."""

    def __init__(self, data=b"RIFF" + b"\0" * 64, filename="chunk.wav"):
        self.data, self.filename = data, filename

    async def read(self):
        return self.data


def wait_for(predicate, timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return False


class FakePopen:
    """A download child that only stops when it is terminated (deterministic cancel races)."""

    def __init__(self):
        self.terminated = False
        self.killed = False
        self.returncode = None
        self._done = threading.Event()

    def poll(self):
        return self.returncode

    def terminate(self):
        self.terminated = True
        self.returncode = -15
        self._done.set()

    def kill(self):
        self.killed = True
        self.returncode = -9
        self._done.set()

    def wait(self, timeout=None):
        self._done.wait(timeout if timeout is not None else 5)
        return self.returncode

    def communicate(self, timeout=None):
        self._done.wait(5)
        return None, ""


class WorkerTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="whisper-models-")
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.known = dict(SMALL)

        self._patches = [
            patch.object(models, "MODELS_ROOT", self.root),
            patch.object(models, "KNOWN", self.known),
            patch.object(server, "JOBS_FILE", os.path.join(self.root, "jobs.jsonl")),
            patch.object(server, "DATA_DIR", self.root),
        ]
        for p in self._patches:
            p.start()
            self.addCleanup(p.stop)

        with server._store_lock:
            server._jobs.clear()
            server._order.clear()
        server._waiting = 0

        self.loader_calls = []
        self.load_error = None
        self.load_delay = 0.0
        self.transcribe_delay = 0.0
        self.load_mark = None
        self.infer_mark = None
        self.set_cache()

    # ---------------------------------------------------------------- helpers
    def loader(self, path):
        self.loader_calls.append(path)
        if self.load_mark is not None:
            self.load_mark()
        if self.load_delay:
            time.sleep(self.load_delay)
        if self.load_error is not None:
            raise self.load_error
        return FakeWhisper(path, delay=self.transcribe_delay, on_start=self.infer_mark)

    def set_cache(self, max_loaded=2, idle_unload_min=5.0, free_mb=20000, use_loader=True):
        cache = modelcache.ModelCache(
            threading.Lock(), "cuda", "float16", max_loaded=max_loaded,
            idle_unload_min=idle_unload_min,
            loader=self.loader if use_loader else None,
            free_mb=(lambda: free_mb) if not callable(free_mb) else free_mb,
        )
        patcher = patch.object(server, "CACHE", cache)
        patcher.start()
        self.addCleanup(patcher.stop)
        return cache

    def transcribe(self, model="", response_format="json", data=b"RIFF" + b"\0" * 64):
        return asyncio.run(
            self.transcribe_async(model=model, response_format=response_format, data=data)
        )

    async def transcribe_async(self, model="", response_format="json", data=b"RIFF" + b"\0" * 64):
        return await server.transcribe(
            file=Upload(data), model=model, language="", prompt="",
            response_format=response_format, temperature="", task="transcribe",
        )

    async def asgi_get(self, path):
        """One real request through the ASGI app: what the app's worker probe does."""
        status = {}
        body = bytearray()

        async def receive():
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(message):
            if message["type"] == "http.response.start":
                status["code"] = message["status"]
            elif message["type"] == "http.response.body":
                body.extend(message.get("body", b""))

        scope = {
            "type": "http", "asgi": {"version": "3.0", "spec_version": "2.3"},
            "http_version": "1.1", "method": "GET", "scheme": "http",
            "path": path, "raw_path": path.encode(), "query_string": b"", "root_path": "",
            "headers": [(b"host", b"worker")], "client": ("127.0.0.1", 4242),
            "server": ("worker", 9000), "app": server.app,
        }
        await server.app(scope, receive, send)
        return status.get("code"), bytes(body)

    async def probe_during(self, mark, model=""):
        """Transcribe while probing /health and /api/system through the app.

        Both probes must answer in well under a second while the GPU work is still running: before the
        fix that work ran on the event loop, so the whole server stopped answering during a model load
        and the app marked the worker offline.
        """
        server._sys()                     # warm the 3 s nvidia-smi cache: not what this measures
        task = asyncio.ensure_future(self.transcribe_async(model=model))
        try:
            self.assertTrue(await asyncio.to_thread(mark.event.wait, 5), "the request never reached the GPU")
            # This coroutine only resumes once the loop is free again: if the GPU work had blocked it,
            # we are already seconds late here even though the request itself is still running.
            lag = time.monotonic() - mark.at
            self.assertLess(lag, 0.5, f"the event loop was blocked by the GPU work ({lag:.2f}s)")
            self.assertFalse(task.done(), "the GPU work finished before the probe")
            t0 = time.monotonic()
            health_status, health_body = await asyncio.wait_for(self.asgi_get("/health"), 0.5)
            system_status, system_body = await asyncio.wait_for(self.asgi_get("/api/system"), 0.5)
            elapsed = time.monotonic() - t0
            self.assertEqual(health_status, 200)
            self.assertEqual(system_status, 200)
            self.assertLess(elapsed, 0.5, f"/health + /api/system took {elapsed:.2f}s with the GPU busy")
            self.assertFalse(task.done(), "the transcription must still be running when the probes return")
            health = json.loads(health_body)
            system = json.loads(system_body)
        finally:
            res = await task
        return health, system, res

    @staticmethod
    def body(response):
        return json.loads(response.body)

    # ---------------------------------------------------------------- model choice
    def test_per_request_model(self):
        make_model(self.root, "large-v3-turbo")
        large = make_model(self.root, "large-v3")

        res = self.transcribe(model="large-v3")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(self.body(res)["model"], "large-v3")
        self.assertEqual(self.body(res)["text"], "hello world")
        self.assertEqual(self.loader_calls, [str(large)])
        self.assertNotIn("served_by_note", self.body(res))

        job = next(iter(server._jobs.values()))
        self.assertEqual(job["model"], "large-v3")

        res = self.transcribe(model="large-v3-turbo")
        self.assertEqual(self.body(res)["model"], "large-v3-turbo")

    def test_aliases(self):
        make_model(self.root, "large-v3-turbo")
        make_model(self.root, "large-v3")
        for alias, expected in (("turbo", "large-v3-turbo"),
                                ("whisper-large-v3-turbo", "large-v3-turbo"),
                                ("mobiuslabsgmbh/faster-whisper-large-v3-turbo", "large-v3-turbo"),
                                ("large-v3", "large-v3"),
                                ("whisper-large-v3", "large-v3"),
                                ("systran/faster-whisper-large-v3", "large-v3")):
            res = self.transcribe(model=alias)
            self.assertEqual(res.status_code, 200, alias)
            self.assertEqual(self.body(res)["model"], expected, alias)

    def test_unknown_model_falls_back_to_the_default_with_a_note(self):
        make_model(self.root, "large-v3-turbo")
        res = self.transcribe(model="whisper-1")
        self.assertEqual(res.status_code, 200)
        body = self.body(res)
        self.assertEqual(body["model"], "large-v3-turbo")
        self.assertIn("served by large-v3-turbo", body["served_by_note"])
        self.assertEqual(next(iter(server._jobs.values()))["model"], "large-v3-turbo")

    def test_known_model_missing_is_404_model_not_installed(self):
        make_model(self.root, "large-v3-turbo")          # large-v3 is not downloaded
        before = len(server._jobs)
        res = self.transcribe(model="large-v3")
        self.assertEqual(res.status_code, 404)
        self.assertIn("model_not_installed: large-v3", self.body(res)["error"]["message"])
        self.assertEqual(len(server._jobs), before)      # no job row for a rejected request
        self.assertEqual(self.loader_calls, [])
        self.assertEqual(server._waiting, 0)

    def test_partial_model_bin_counts_as_missing(self):
        folder = make_model(self.root, "large-v3")
        (folder / "model.bin").write_bytes(b"x" * 10)    # truncated download
        self.assertFalse(models.present("large-v3"))
        self.assertEqual(self.transcribe(model="large-v3").status_code, 404)

    def test_hermes_regression_whisper_1_and_no_model_use_the_default(self):
        make_model(self.root, "large-v3-turbo")
        for value in ("whisper-1", ""):
            res = self.transcribe(model=value)
            self.assertEqual(res.status_code, 200, value)
            self.assertEqual(self.body(res)["model"], "large-v3-turbo")
        # verbose_json keeps its OpenAI shape and gains the model name
        res = self.transcribe(model="whisper-1", response_format="verbose_json")
        body = self.body(res)
        self.assertEqual(body["task"], "transcribe")
        self.assertIn("segments", body)
        self.assertEqual(body["segments"][0]["id"], 0)

    # ---------------------------------------------------------------- endpoints
    def test_v1_models_lists_installed_plus_default(self):
        make_model(self.root, "large-v3-turbo")
        data = server.models_list()["data"]
        self.assertEqual([m["id"] for m in data], ["large-v3-turbo"])
        self.assertEqual(data[0]["owned_by"], "local")
        self.assertTrue(data[0]["installed"])

        make_model(self.root, "large-v3")
        data = server.models_list()["data"]
        self.assertEqual([m["id"] for m in data], ["large-v3-turbo", "large-v3"])
        self.assertTrue(all(m["installed"] for m in data))

    def test_v1_models_reports_the_default_when_nothing_is_installed(self):
        data = server.models_list()["data"]
        self.assertEqual([m["id"] for m in data], ["large-v3-turbo"])
        self.assertFalse(data[0]["installed"])

    def test_health_and_system_shape(self):
        make_model(self.root, "large-v3-turbo")
        self.transcribe()
        health = server.health()
        for key in ("loaded_models", "max_loaded", "idle_unload_min", "models_root", "download",
                    "vram_free_mb", "models"):
            self.assertIn(key, health)
        # P3.8 S5: an explicit backend, so the app never reads "no backend key" as "MLX" (Built-in is Mac-only)
        self.assertEqual(health["backend"], "cuda")
        self.assertEqual(health["model"], "large-v3-turbo")     # old field kept
        self.assertIs(health["loaded"], True)
        row = next(m for m in health["models"] if m["id"] == "large-v3-turbo")
        self.assertEqual(set(row), {"id", "name", "present", "loaded", "size_bytes", "default",
                                    "downloadable"})
        self.assertTrue(row["present"] and row["loaded"] and row["default"])

        system = server.api_system()
        for key in ("loaded_models", "max_loaded", "idle_unload_min", "models_root", "download",
                    "vram_free_mb", "models", "queue", "vram_used_mb"):
            self.assertIn(key, system)

    def test_config_sets_idle_unload(self):
        res = server.set_config({"idle_unload_min": 12})
        self.assertEqual(res["idle_unload_min"], 12)
        self.assertEqual(server.CACHE.idle_unload_min, 12)
        self.assertEqual(server.set_config({"idle_unload_min": -1}).status_code, 400)
        self.assertEqual(server.set_config({"idle_unload_min": "soon"}).status_code, 400)
        self.assertEqual(server.set_config({}).status_code, 400)

    # ---------------------------------------------------------------- LRU / idle
    def test_lru_keeps_two_and_reloads_the_evicted_one(self):
        known = {**self.known, "tiny-test": SMALL["tiny-test"]}
        with patch.object(models, "KNOWN", known), \
             patch.dict(models.ALIASES, {"tiny-test": "tiny-test"}):
            for model_id in ("large-v3-turbo", "large-v3", "tiny-test"):
                make_model(self.root, model_id, known=known)
            cache = self.set_cache(max_loaded=2)

            with cache.gpu:
                cache.acquire("large-v3-turbo")
                cache.acquire("tiny-test")
                self.assertEqual(cache.stats()["loaded_models"], ["large-v3-turbo", "tiny-test"])
                cache.acquire("large-v3")                    # evicts the LRU (turbo)
                self.assertEqual(cache.stats()["loaded_models"], ["tiny-test", "large-v3"])
                self.assertEqual(len(self.loader_calls), 3)
                cache.acquire("large-v3-turbo")              # evicted, so it loads again
                self.assertEqual(len(self.loader_calls), 4)
                self.assertEqual(cache.stats()["loaded_models"], ["large-v3", "large-v3-turbo"])

            with cache.gpu:
                cache.acquire("large-v3")                    # already loaded: no new load
            self.assertEqual(len(self.loader_calls), 4)

    def test_max_loaded_one(self):
        make_model(self.root, "large-v3-turbo")
        make_model(self.root, "large-v3")
        cache = self.set_cache(max_loaded=1)
        with cache.gpu:
            cache.acquire("large-v3-turbo")
            cache.acquire("large-v3")
        self.assertEqual(cache.stats()["loaded_models"], ["large-v3"])
        self.assertEqual(len(self.loader_calls), 2)
        with cache.gpu:
            cache.acquire("large-v3-turbo")
        self.assertEqual(cache.stats()["loaded_models"], ["large-v3-turbo"])
        self.assertEqual(len(self.loader_calls), 3)

    def test_max_loaded_one_evicts_before_it_loads(self):
        """The owner's rule: the resident model is gone *before* the next one allocates (never 5.1 GB)."""
        make_model(self.root, "large-v3-turbo")
        make_model(self.root, "large-v3")
        resident_at_load = []
        cache = None

        def loader(path):
            resident_at_load.append(cache.stats()["loaded_models"])
            return self.loader(path)

        cache = modelcache.ModelCache(threading.Lock(), "cuda", "float16", max_loaded=1,
                                      loader=loader, free_mb=lambda: 20000)
        with cache.gpu:
            cache.acquire("large-v3-turbo")
            cache.acquire("large-v3")
        self.assertEqual(resident_at_load, [[], []])          # nothing was resident while each model loaded
        self.assertEqual(cache.stats()["loaded_models"], ["large-v3"])

    def test_max_loaded_two_evicts_before_it_loads(self):
        make_model(self.root, "large-v3-turbo")
        make_model(self.root, "large-v3")
        make_model(self.root, "tiny-test")
        resident_at_load = []
        cache = None

        def loader(path):
            resident_at_load.append(cache.stats()["loaded_models"])
            return self.loader(path)

        cache = modelcache.ModelCache(threading.Lock(), "cuda", "float16", max_loaded=2,
                                      loader=loader, free_mb=lambda: 20000)
        with cache.gpu:
            cache.acquire("large-v3-turbo")
            cache.acquire("large-v3")
            cache.acquire("tiny-test")
        self.assertEqual(resident_at_load[0], [])
        self.assertEqual(len(resident_at_load[1]), 1)          # room for the second one
        self.assertEqual(resident_at_load[2], ["large-v3"])     # the LRU (turbo) was dropped first
        self.assertEqual(len(cache.stats()["loaded_models"]), 2)

    def test_idle_unload(self):
        make_model(self.root, "large-v3-turbo")
        cache = self.set_cache(idle_unload_min=0.001)        # 0.06 s
        with cache.gpu:
            cache.acquire("large-v3-turbo")
        time.sleep(0.15)
        self.assertEqual(cache.maybe_idle_unload(), ["large-v3-turbo"])
        self.assertEqual(cache.stats()["loaded_models"], [])

    def test_idle_unload_waits_for_a_running_request(self):
        make_model(self.root, "large-v3-turbo")
        cache = self.set_cache(idle_unload_min=0.001)
        with cache.gpu:
            cache.acquire("large-v3-turbo")
        time.sleep(0.15)
        self.assertTrue(cache.gpu.acquire(blocking=False))    # a request is in flight
        try:
            self.assertEqual(cache.maybe_idle_unload(), [])
            self.assertEqual(cache.stats()["loaded_models"], ["large-v3-turbo"])
        finally:
            cache.gpu.release()
        self.assertEqual(cache.maybe_idle_unload(), ["large-v3-turbo"])

    def test_idle_unload_min_zero_unloads_after_the_request(self):
        make_model(self.root, "large-v3-turbo")
        cache = self.set_cache(idle_unload_min=0)
        res = self.transcribe()
        self.assertEqual(res.status_code, 200)
        self.assertEqual(cache.stats()["loaded_models"], [])

    # ---------------------------------------------------------------- VRAM
    def test_vram_preflight_507(self):
        make_model(self.root, "large-v3-turbo")
        self.set_cache(free_mb=500)                          # weights (0 MB in the test) + 900 overhead
        res = self.transcribe(model="large-v3-turbo")
        self.assertEqual(res.status_code, 507)
        body = self.body(res)
        self.assertEqual(body["error"], "vram_insufficient")
        self.assertEqual(body["need_mb"], 900)
        self.assertEqual(body["free_mb"], 500)
        self.assertEqual(body["holders"], [])
        self.assertEqual(self.loader_calls, [])
        self.assertEqual(server._waiting, 0)

    def test_vram_preflight_evicts_the_lru_then_reports_holders(self):
        make_model(self.root, "large-v3-turbo")
        make_model(self.root, "large-v3")
        free = {"mb": 2000}
        cache = self.set_cache(free_mb=lambda: free["mb"])
        with cache.gpu:
            cache.acquire("large-v3")
            self.assertEqual(cache.stats()["loaded_models"], ["large-v3"])
            free["mb"] = 500                                  # no room, even empty
            with self.assertRaises(modelcache.VRAMInsufficient) as ctx:
                cache.acquire("large-v3-turbo")
        self.assertEqual(cache.stats()["loaded_models"], [])   # the LRU model was evicted first
        self.assertEqual(ctx.exception.free_mb, 500)
        self.assertGreaterEqual(ctx.exception.need_mb, 900)

    def test_cuda_load_error_becomes_507_and_the_process_survives(self):
        make_model(self.root, "large-v3-turbo")
        self.set_cache()
        self.load_error = RuntimeError("CUDA failed with error out of memory")

        res = self.transcribe(model="large-v3-turbo")
        self.assertEqual(res.status_code, 507)
        self.assertEqual(self.body(res)["error"], "vram_insufficient")
        self.assertEqual(server.CACHE.stats()["loaded_models"], [])   # nothing half-loaded

        # still alive: /health answers and the next request loads normally
        self.assertEqual(server.health()["status"], "ok")
        self.load_error = None
        self.assertEqual(self.transcribe(model="large-v3-turbo").status_code, 200)

    def test_non_cuda_load_error_is_500(self):
        make_model(self.root, "large-v3-turbo")
        self.set_cache()
        self.load_error = ValueError("model.bin is corrupt")
        res = self.transcribe(model="large-v3-turbo")
        self.assertEqual(res.status_code, 500)
        self.assertEqual(server._waiting, 0)

    # ---------------------------------------------------------------- the loop stays free
    def test_health_and_system_answer_while_the_gpu_is_transcribing(self):
        make_model(self.root, "large-v3-turbo")
        self.transcribe_delay = 1.5
        self.infer_mark = Mark()

        health, system, res = asyncio.run(self.probe_during(self.infer_mark))

        self.assertEqual(health["status"], "ok")
        self.assertEqual(system["status"], "ok")
        self.assertEqual(system["queue"], 0)                 # the GPU is held, nobody waits
        self.assertEqual(server._waiting, 0)
        self.assertEqual(res.status_code, 200)               # and the transcription still completes
        self.assertEqual(self.body(res)["text"], "hello world")
        self.assertEqual(next(iter(server._jobs.values()))["status"], "done")

    def test_health_and_system_answer_while_a_model_loads(self):
        """The live repro: switching Turbo <-> Large-v3 took /health down for the length of the load."""
        make_model(self.root, "large-v3")
        self.load_delay = 1.5
        self.load_mark = Mark()

        health, system, res = asyncio.run(self.probe_during(self.load_mark, model="large-v3"))

        self.assertEqual(health["status"], "ok")
        self.assertEqual(system["status"], "ok")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(self.body(res)["model"], "large-v3")
        self.assertEqual(server.CACHE.stats()["loaded_models"], ["large-v3"])

    # ---------------------------------------------------------------- downloads
    def set_downloader(self, runner):
        dl = downloader.Downloader(runner=runner)
        patcher = patch.object(server, "DOWNLOAD", dl)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(lambda: dl.cancel() if dl.snapshot()["status"] == "running" else None)
        return dl

    def test_download_lifecycle_running_then_done(self):
        started, finish = threading.Event(), threading.Event()
        calls = []

        def runner(repo, root):
            calls.append(repo)
            Path(root, "models--" + repo.replace("/", "--"), "blobs").mkdir(parents=True, exist_ok=True)
            Path(root, "models--" + repo.replace("/", "--"), "blobs", "part.incomplete").write_bytes(b"x" * 10)
            started.set()
            finish.wait(5)
            make_model(root, "large-v3")
            return 0, ""

        self.set_downloader(runner)
        with patch.object(downloader, "hub_total", return_value=1234):
            res = server.download_model({"model_id": "large-v3"})
            self.assertEqual(res.status_code, 202)
            state = self.body(res)["download"]
            self.assertEqual(state["status"], "running")
            self.assertEqual(state["model_id"], "large-v3")
            self.assertEqual(set(state), {"status", "model_id", "bytes", "total", "error",
                                         "started_at", "finished_at"})
            self.assertTrue(started.wait(2))
            self.assertTrue(wait_for(lambda: server.health()["download"]["total"] == 1234))
            self.assertEqual(server.health()["download"]["status"], "running")
            self.assertGreater(server.health()["download"]["bytes"], 0)

            # one at a time
            self.assertEqual(server.download_model({"model_id": "large-v3-turbo"}).status_code, 409)

            finish.set()
            self.assertTrue(wait_for(lambda: server.health()["download"]["status"] == "done"))
            state = server.health()["download"]
            self.assertIsNone(state["error"])
            self.assertGreater(state["bytes"], 0)
            self.assertTrue(models.present("large-v3"))
        self.assertEqual(calls, ["Systran/faster-whisper-large-v3"])

    def test_download_present_is_done_without_network(self):
        make_model(self.root, "large-v3")
        called = []
        self.set_downloader(lambda repo, root: called.append(repo) or (0, ""))
        with patch.object(downloader, "hub_total") as total:
            res = server.download_model({"model_id": "large-v3"})
        self.assertEqual(res.status_code, 202)
        state = self.body(res)["download"]
        self.assertEqual(state["status"], "done")
        self.assertEqual(state["total"], state["bytes"])
        total.assert_not_called()
        self.assertEqual(called, [])

    def test_download_403_outside_the_allowlist(self):
        def runner(repo, root):
            return 0, ""

        self.set_downloader(runner)
        with patch.dict(os.environ, {"WHISPER_DOWNLOAD_ALLOWLIST": "Systran/faster-whisper-large-v3"}):
            self.assertEqual(server.download_model({"model_id": "large-v3-turbo"}).status_code, 403)
            self.assertEqual(server.download_model({"model_id": "nope"}).status_code, 400)

    def test_download_cancel_removes_the_partial_folder(self):
        started = threading.Event()
        release = threading.Event()

        def runner(repo, root):
            partial = Path(root, "models--" + repo.replace("/", "--"), "blobs", "part.incomplete")
            partial.parent.mkdir(parents=True, exist_ok=True)
            partial.write_bytes(b"x" * 10)
            started.set()
            release.wait(5)
            return 0, ""

        self.set_downloader(runner)
        with patch.object(downloader, "hub_total", return_value=1000):
            self.assertEqual(server.download_model({"model_id": "large-v3"}).status_code, 202)
            self.assertTrue(started.wait(2))
            res = server.download_cancel()
        self.assertEqual(res["download"]["status"], "cancelled")
        self.assertEqual(res["download"]["bytes"], 0)
        self.assertFalse(models.repo_dir("large-v3").exists())
        release.set()
        self.assertEqual(server.download_cancel().status_code, 409)

    def test_download_unknown_model_is_400(self):
        self.set_downloader(lambda repo, root: (0, ""))
        self.assertEqual(server.download_model({"model_id": "whisper-1"}).status_code, 400)
        self.assertEqual(server.download_model({"model_id": 7}).status_code, 400)

    def test_cancel_between_start_and_popen_stops_the_child_and_blocks_a_new_start(self):
        """The race: `cancel` lands after `start()` but before the child process is registered.

        The old code then reported `cancelled` while the child kept writing, and a second `start()` could write the
        same repo folder. Now the child is terminated on registration and a new start is refused until the
        download thread has cleaned up.
        """
        popen_entered, allow_popen = threading.Event(), threading.Event()
        spawned: list[FakePopen] = []

        def fake_popen(*args, **kwargs):
            popen_entered.set()
            allow_popen.wait(5)
            proc = FakePopen()
            spawned.append(proc)
            return proc

        dl = downloader.Downloader()                       # the real child runner, with a fake Popen
        with patch.object(downloader, "hub_total", return_value=1000), \
                patch.object(downloader.subprocess, "Popen", fake_popen):
            self.assertEqual(dl.start("large-v3")["status"], "running")
            self.assertTrue(popen_entered.wait(2))          # the thread is inside Popen, nothing registered yet
            self.assertEqual(dl.cancel()["status"], "cancelled")
            with self.assertRaises(downloader.DownloadBusy):
                dl.start("large-v3")                        # still cancelling: same repo dir, refused

            allow_popen.set()                               # the child appears after the cancel
            self.assertTrue(wait_for(lambda: spawned and spawned[0].terminated))
            self.assertTrue(wait_for(lambda: not dl._cancel_requested))
            self.assertEqual(dl.snapshot()["status"], "cancelled")
            self.assertFalse(models.repo_dir("large-v3").exists())

            self.assertEqual(dl.start("large-v3")["status"], "running")   # clean again: accepted
            self.assertTrue(wait_for(lambda: len(spawned) == 2))
            self.assertEqual(dl.cancel()["status"], "cancelled")
            self.assertTrue(wait_for(lambda: all(p.terminated for p in spawned)))
        self.assertTrue(all(p.terminated for p in spawned) and not spawned[0].killed)


if __name__ == "__main__":
    unittest.main()
