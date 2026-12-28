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
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import downloader
import modelcache
import models
import server

# Same repos as production, tiny sizes so a "model" is three small files. `models.Model` (not a bare
# 4-tuple) so the registry's engine fields (`engine`, `languages`, `licence`) behave as in production.
SMALL = {
    "large-v3-turbo": models.Model("mobiuslabsgmbh/faster-whisper-large-v3-turbo", "large-v3-turbo", 40, 40,
                                   licence="mit"),
    "large-v3-turbo-ar": models.Model("oddadmix/whisper-large-v3-turbo-arabic-dialectal-v2",
                                      "large-v3-turbo-ar", 60, 60, licence="apache-2.0"),
    "tiny-test": models.Model("acme/whisper-tiny-test", "tiny-test", 20, 20),
}


def make_model(root, model_id, known=None, rev="rev1"):
    """Write a complete HF cache snapshot for `model_id` under `root`."""
    known = known or models.KNOWN
    repo, _name, _total, weights = known[model_id][:4]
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


class FakeRequest:
    """Only `url.path` is read (it tells `/v1/audio/translations` from `/transcriptions`)."""

    def __init__(self, path="/v1/audio/transcriptions"):
        self.url = SimpleNamespace(path=path)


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
            # #50 S0: deterministic auth mode — the image/CI environment must not decide it for a test
            patch.object(server, "WORKER_TOKEN", ""),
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

    def transcribe(self, model="", response_format="json", data=b"RIFF" + b"\0" * 64, granularities=None):
        return asyncio.run(
            self.transcribe_async(model=model, response_format=response_format, data=data,
                                  granularities=granularities)
        )

    async def transcribe_async(self, model="", response_format="json", data=b"RIFF" + b"\0" * 64,
                               granularities=None):
        return await server.transcribe(
            FakeRequest(), file=Upload(data), model=model, language="", prompt="",
            response_format=response_format, temperature="", task="transcribe",
            timestamp_granularities=granularities,
        )

    async def asgi_request(self, method, path, headers=None):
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
            "http_version": "1.1", "method": method, "scheme": "http",
            "path": path, "raw_path": path.encode(), "query_string": b"", "root_path": "",
            "headers": [(b"host", b"worker")] + [(k.lower().encode("latin-1"), v.encode("latin-1"))
                                                  for k, v in (headers or {}).items()],
            "client": ("127.0.0.1", 4242),
            "server": ("worker", 9000), "app": server.app,
        }
        await server.app(scope, receive, send)
        return status.get("code"), bytes(body)

    async def asgi_get(self, path, headers=None):
        return await self.asgi_request("GET", path, headers)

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
        large = make_model(self.root, "large-v3-turbo-ar")

        res = self.transcribe(model="large-v3-turbo-ar")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(self.body(res)["model"], "large-v3-turbo-ar")
        self.assertEqual(self.body(res)["text"], "hello world")
        self.assertEqual(self.loader_calls, [str(large)])
        self.assertNotIn("served_by_note", self.body(res))

        job = next(iter(server._jobs.values()))
        self.assertEqual(job["model"], "large-v3-turbo-ar")

        res = self.transcribe(model="large-v3-turbo")
        self.assertEqual(self.body(res)["model"], "large-v3-turbo")

    def test_aliases(self):
        make_model(self.root, "large-v3-turbo")
        make_model(self.root, "large-v3-turbo-ar")
        for alias, expected in (("turbo", "large-v3-turbo"),
                                ("whisper-large-v3-turbo", "large-v3-turbo"),
                                ("mobiuslabsgmbh/faster-whisper-large-v3-turbo", "large-v3-turbo"),
                                ("large-v3-turbo-ar", "large-v3-turbo-ar"),
                                ("turbo-ar", "large-v3-turbo-ar"),
                                ("oddadmix/whisper-large-v3-turbo-arabic-dialectal-v2", "large-v3-turbo-ar")):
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

    def test_retired_models_are_unknown_names_and_get_the_default_with_a_note(self):
        make_model(self.root, "large-v3-turbo")
        for value in ("large-v3", "whisper-large-v3", "Systran/faster-whisper-large-v3",
                      "parakeet", "parakeet-v2", "parakeet-tdt-0.6b-v2"):
            body = self.body(self.transcribe(model=value))
            self.assertEqual(body["model"], "large-v3-turbo", value)
            self.assertEqual(body["served_by_note"], f"served by large-v3-turbo (requested {value})")

    def test_translate_is_400_task_unsupported_on_every_route(self):
        make_model(self.root, "large-v3-turbo")
        for path, task in (("/v1/audio/translations", "transcribe"), ("/v1/audio/transcriptions", "translate")):
            res = asyncio.run(server.transcribe(FakeRequest(path), file=Upload(), model="", language="",
                                                prompt="", response_format="json", temperature="", task=task))
            self.assertEqual((res.status_code, self.body(res)["code"]), (400, "task_unsupported"), path)
        res = asyncio.run(server.api_create_job(file=Upload(), language="", task="translate",
                                                prompt="", temperature=""))
        self.assertEqual((res.status_code, self.body(res)["code"]), (400, "task_unsupported"))
        self.assertEqual(server._jobs, {})

    def test_known_model_missing_is_404_model_not_installed(self):
        make_model(self.root, "large-v3-turbo")          # the Arabic Turbo is not downloaded
        before = len(server._jobs)
        res = self.transcribe(model="large-v3-turbo-ar")
        self.assertEqual(res.status_code, 404)
        self.assertIn("model_not_installed: large-v3-turbo-ar", self.body(res)["error"]["message"])
        self.assertEqual(len(server._jobs), before)      # no job row for a rejected request
        self.assertEqual(self.loader_calls, [])
        self.assertEqual(server._waiting, 0)

    def test_partial_model_bin_counts_as_missing(self):
        folder = make_model(self.root, "large-v3-turbo-ar")
        (folder / "model.bin").write_bytes(b"x" * 10)    # truncated download
        self.assertFalse(models.present("large-v3-turbo-ar"))
        self.assertEqual(self.transcribe(model="large-v3-turbo-ar").status_code, 404)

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
        # bug batch (BUG-10): the confidence of the detection travels with verbose_json only
        self.assertEqual(body["language_probability"], 0.98)
        self.assertEqual(body["language_probs"], {})        # the fake `Info` has no `all_language_probs`
        self.assertNotIn("language_probability", self.body(self.transcribe(model="whisper-1")))

    def test_word_granularity_asks_faster_whisper_for_word_times(self):
        make_model(self.root, "large-v3-turbo")
        seen = []
        orig = FakeWhisper.transcribe

        def spy(fake, path, **kw):
            seen.append(kw)
            it, info = orig(fake, path, **kw)
            seg = next(it)
            seg.words = [types.SimpleNamespace(word=" hello", start=0.1, end=0.5),
                         types.SimpleNamespace(word=" world", start=0.5, end=0.9)]
            return iter([seg]), info
        with patch.object(FakeWhisper, "transcribe", spy):
            plain = self.body(self.transcribe(response_format="verbose_json"))
            res = self.body(self.transcribe(response_format="verbose_json", granularities=["segment", "word"]))
        self.assertFalse(seen[0]["word_timestamps"])
        self.assertNotIn("words", plain)
        self.assertTrue(seen[1]["word_timestamps"])
        self.assertEqual(res["words"], [{"word": "hello", "start": 0.1, "end": 0.5},
                                        {"word": "world", "start": 0.5, "end": 0.9}])

    def test_word_granularity_is_ignored_unless_the_format_is_verbose_json(self):
        make_model(self.root, "large-v3-turbo")
        seen = []
        orig = FakeWhisper.transcribe

        def spy(fake, path, **kw):
            seen.append(kw["word_timestamps"])
            return orig(fake, path, **kw)
        with patch.object(FakeWhisper, "transcribe", spy):
            self.transcribe(response_format="json", granularities=["word"])
            self.transcribe(response_format="verbose_json", granularities=["word"])
        self.assertEqual(seen, [False, True])

    # ---------------------------------------------------------------- endpoints
    def test_v1_models_lists_installed_plus_default(self):
        make_model(self.root, "large-v3-turbo")
        data = server.models_list()["data"]
        self.assertEqual([m["id"] for m in data], ["large-v3-turbo"])
        self.assertEqual(data[0]["owned_by"], "local")
        self.assertTrue(data[0]["installed"])

        make_model(self.root, "large-v3-turbo-ar")
        data = server.models_list()["data"]
        self.assertEqual([m["id"] for m in data], ["large-v3-turbo", "large-v3-turbo-ar"])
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
                                    "downloadable", "disk_mb", "can_remove",
                                    "remove_blocked_reason", "remove_reason",
                                    # GS-2 (additive): the app's GPU sharing numbers
                                    "need_mb", "last_load_ms",
                                    # P11 (additive): the engine, its languages and licence
                                    "engine", "languages", "licence",
                                    # #68 (additive): not promptable / converted on the worker
                                    "promptable", "converted", "convertible"})
        self.assertTrue(row["present"] and row["loaded"] and row["default"])
        self.assertEqual(row["need_mb"], server.CACHE.need_mb("large-v3-turbo"))
        self.assertGreater(row["need_mb"], modelcache.VRAM_OVERHEAD_MB - 1)
        self.assertIsInstance(row["last_load_ms"], int)            # measured by the load the transcription did
        other = next(m for m in health["models"] if m["id"] == "large-v3-turbo-ar")
        self.assertIsNone(other["last_load_ms"])                   # never loaded in this process
        # #48: a resident model can never be removed from under itself (no silent unload)
        self.assertFalse(row["can_remove"])
        self.assertEqual(row["remove_blocked_reason"], "in_use")
        self.assertEqual(row["remove_reason"], "In use — it unloads after 5 minutes idle.")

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
            for model_id in ("large-v3-turbo", "large-v3-turbo-ar", "tiny-test"):
                make_model(self.root, model_id, known=known)
            cache = self.set_cache(max_loaded=2)

            with cache.gpu:
                cache.acquire("large-v3-turbo")
                cache.acquire("tiny-test")
                self.assertEqual(cache.stats()["loaded_models"], ["large-v3-turbo", "tiny-test"])
                cache.acquire("large-v3-turbo-ar")                    # evicts the LRU (turbo)
                self.assertEqual(cache.stats()["loaded_models"], ["tiny-test", "large-v3-turbo-ar"])
                self.assertEqual(len(self.loader_calls), 3)
                cache.acquire("large-v3-turbo")              # evicted, so it loads again
                self.assertEqual(len(self.loader_calls), 4)
                self.assertEqual(cache.stats()["loaded_models"], ["large-v3-turbo-ar", "large-v3-turbo"])

            with cache.gpu:
                cache.acquire("large-v3-turbo-ar")                    # already loaded: no new load
            self.assertEqual(len(self.loader_calls), 4)

    def test_max_loaded_one(self):
        make_model(self.root, "large-v3-turbo")
        make_model(self.root, "large-v3-turbo-ar")
        cache = self.set_cache(max_loaded=1)
        with cache.gpu:
            cache.acquire("large-v3-turbo")
            cache.acquire("large-v3-turbo-ar")
        self.assertEqual(cache.stats()["loaded_models"], ["large-v3-turbo-ar"])
        self.assertEqual(len(self.loader_calls), 2)
        with cache.gpu:
            cache.acquire("large-v3-turbo")
        self.assertEqual(cache.stats()["loaded_models"], ["large-v3-turbo"])
        self.assertEqual(len(self.loader_calls), 3)

    def test_max_loaded_one_evicts_before_it_loads(self):
        """The owner's rule: the resident model is gone *before* the next one allocates (never 5.1 GB)."""
        make_model(self.root, "large-v3-turbo")
        make_model(self.root, "large-v3-turbo-ar")
        resident_at_load = []
        cache = None

        def loader(path):
            resident_at_load.append(cache.stats()["loaded_models"])
            return self.loader(path)

        cache = modelcache.ModelCache(threading.Lock(), "cuda", "float16", max_loaded=1,
                                      loader=loader, free_mb=lambda: 20000)
        with cache.gpu:
            cache.acquire("large-v3-turbo")
            cache.acquire("large-v3-turbo-ar")
        self.assertEqual(resident_at_load, [[], []])          # nothing was resident while each model loaded
        self.assertEqual(cache.stats()["loaded_models"], ["large-v3-turbo-ar"])

    def test_max_loaded_two_evicts_before_it_loads(self):
        make_model(self.root, "large-v3-turbo")
        make_model(self.root, "large-v3-turbo-ar")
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
            cache.acquire("large-v3-turbo-ar")
            cache.acquire("tiny-test")
        self.assertEqual(resident_at_load[0], [])
        self.assertEqual(len(resident_at_load[1]), 1)          # room for the second one
        self.assertEqual(resident_at_load[2], ["large-v3-turbo-ar"])     # the LRU (turbo) was dropped first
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
        make_model(self.root, "large-v3-turbo-ar")
        free = {"mb": 2000}
        cache = self.set_cache(free_mb=lambda: free["mb"])
        with cache.gpu:
            cache.acquire("large-v3-turbo-ar")
            self.assertEqual(cache.stats()["loaded_models"], ["large-v3-turbo-ar"])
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
        make_model(self.root, "large-v3-turbo-ar")
        self.load_delay = 1.5
        self.load_mark = Mark()

        health, system, res = asyncio.run(self.probe_during(self.load_mark, model="large-v3-turbo-ar"))

        self.assertEqual(health["status"], "ok")
        self.assertEqual(system["status"], "ok")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(self.body(res)["model"], "large-v3-turbo-ar")
        self.assertEqual(server.CACHE.stats()["loaded_models"], ["large-v3-turbo-ar"])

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

        def runner(specs, root):
            calls.extend(spec["repo_id"] for spec in specs)
            folder = Path(root, "models--" + specs[0]["repo_id"].replace("/", "--"), "blobs")
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "part.incomplete").write_bytes(b"x" * 10)
            started.set()
            finish.wait(5)
            make_model(root, "large-v3-turbo-ar")
            return 0, ""

        self.set_downloader(runner)
        with patch.object(downloader, "hub_total", return_value=1234):
            res = server.download_model({"model_id": "large-v3-turbo-ar"})
            self.assertEqual(res.status_code, 202)
            state = self.body(res)["download"]
            self.assertEqual(state["status"], "running")
            self.assertEqual(state["model_id"], "large-v3-turbo-ar")
            self.assertEqual(set(state), {"status", "model_id", "bytes", "total", "error",
                                         "started_at", "finished_at", "phase", "code", "elapsed_s"})
            self.assertEqual(state["phase"], "downloading")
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
            self.assertTrue(models.present("large-v3-turbo-ar"))
        self.assertEqual(calls, ["oddadmix/whisper-large-v3-turbo-arabic-dialectal-v2"])

    def test_download_present_is_done_without_network(self):
        make_model(self.root, "large-v3-turbo-ar")
        called = []
        self.set_downloader(lambda specs, root: called.extend(s["repo_id"] for s in specs) or (0, ""))
        with patch.object(downloader, "hub_total") as total:
            res = server.download_model({"model_id": "large-v3-turbo-ar"})
        self.assertEqual(res.status_code, 202)
        state = self.body(res)["download"]
        self.assertEqual(state["status"], "done")
        self.assertEqual(state["total"], state["bytes"])
        total.assert_not_called()
        self.assertEqual(called, [])

    def test_download_403_outside_the_allowlist(self):
        def runner(specs, root):
            return 0, ""

        self.set_downloader(runner)
        with patch.dict(os.environ, {"WHISPER_DOWNLOAD_ALLOWLIST": "oddadmix/whisper-large-v3-turbo-arabic-dialectal-v2"}):
            self.assertEqual(server.download_model({"model_id": "large-v3-turbo"}).status_code, 403)
            self.assertEqual(server.download_model({"model_id": "nope"}).status_code, 400)

    def test_download_cancel_removes_the_partial_folder(self):
        started = threading.Event()
        release = threading.Event()

        def runner(specs, root):
            partial = Path(root, "models--" + specs[0]["repo_id"].replace("/", "--"), "blobs",
                           "part.incomplete")
            partial.parent.mkdir(parents=True, exist_ok=True)
            partial.write_bytes(b"x" * 10)
            started.set()
            release.wait(5)
            return 0, ""

        self.set_downloader(runner)
        with patch.object(downloader, "hub_total", return_value=1000):
            self.assertEqual(server.download_model({"model_id": "large-v3-turbo-ar"}).status_code, 202)
            self.assertTrue(started.wait(2))
            res = server.download_cancel()
        self.assertEqual(res["download"]["status"], "cancelled")
        self.assertEqual(res["download"]["bytes"], 0)
        self.assertFalse(models.repo_dir("large-v3-turbo-ar").exists())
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
            self.assertEqual(dl.start("large-v3-turbo-ar")["status"], "running")
            self.assertTrue(popen_entered.wait(2))          # the thread is inside Popen, nothing registered yet
            self.assertEqual(dl.cancel()["status"], "cancelled")
            with self.assertRaises(downloader.DownloadBusy):
                dl.start("large-v3-turbo-ar")                        # still cancelling: same repo dir, refused

            allow_popen.set()                               # the child appears after the cancel
            self.assertTrue(wait_for(lambda: spawned and spawned[0].terminated))
            self.assertTrue(wait_for(lambda: not dl._cancel_requested))
            self.assertEqual(dl.snapshot()["status"], "cancelled")
            self.assertFalse(models.repo_dir("large-v3-turbo-ar").exists())

            self.assertEqual(dl.start("large-v3-turbo-ar")["status"], "running")   # clean again: accepted
            self.assertTrue(wait_for(lambda: len(spawned) == 2))
            self.assertEqual(dl.cancel()["status"], "cancelled")
            self.assertTrue(wait_for(lambda: all(p.terminated for p in spawned)))
        self.assertTrue(all(p.terminated for p in spawned) and not spawned[0].killed)

    # ---------------------------------------------------------------- model removal (#48)
    def test_remove_idle_model_deletes_only_its_folder(self):
        """The happy path, and everything that must survive it: the other model, `models/text`, a recording."""
        turbo = make_model(self.root, "large-v3-turbo")
        large = make_model(self.root, "large-v3-turbo-ar")
        gguf = Path(self.root, "text", "text-qwen2.5-3b-q4", "model.gguf")
        gguf.parent.mkdir(parents=True)
        gguf.write_bytes(b"g" * 32)
        recordings = tempfile.mkdtemp(prefix="recordings-")
        self.addCleanup(shutil.rmtree, recordings, ignore_errors=True)
        recording = Path(recordings, "call.wav")
        recording.write_bytes(b"RIFF" + b"\0" * 16)
        jobs_file = Path(recordings, "jobs.jsonl")
        jobs_file.write_text('{"id": "keep-me"}\n')

        with patch.object(server, "DATA_DIR", recordings), \
                patch.object(server, "JOBS_FILE", str(jobs_file)):
            freed = models.bytes_on_disk(models.repo_dir("large-v3-turbo"))
            res = server.model_delete("large-v3-turbo")

        self.assertTrue(res["ok"])
        self.assertEqual(res["removed"], "large-v3-turbo")
        self.assertEqual(res["freed_bytes"], freed)         # the folder's real bytes, not the Hub's figure
        self.assertEqual(res["freed_mb"], 0)                # a 44-byte "model": nothing to round up
        self.assertEqual(res["models"][0]["id"], "large-v3-turbo")

        self.assertFalse(turbo.parent.parent.exists())      # models--<org>--<name> is gone
        self.assertTrue(large.exists())                     # the other model is untouched
        self.assertTrue((gguf).exists())                    # models/text is never a delete target
        self.assertTrue(recording.exists() and jobs_file.exists())

        rows = {r["id"]: r for r in server.health()["models"]}
        self.assertFalse(rows["large-v3-turbo"]["present"])
        self.assertIsNone(rows["large-v3-turbo"]["disk_mb"])
        self.assertFalse(rows["large-v3-turbo"]["can_remove"])   # nothing on disk: `Download` instead
        self.assertIsNone(rows["large-v3-turbo"]["remove_reason"])
        self.assertTrue(rows["large-v3-turbo-ar"]["present"] and rows["large-v3-turbo-ar"]["can_remove"])
        self.assertEqual([m["id"] for m in server.models_list()["data"]], ["large-v3-turbo", "large-v3-turbo-ar"])
        self.assertFalse(server.models_list()["data"][0]["installed"])   # the default is still offered

    def test_remove_a_resident_model_is_409_and_deletes_nothing(self):
        make_model(self.root, "large-v3-turbo")
        self.transcribe()                                   # loads turbo and leaves it resident (5 min idle)
        self.assertEqual(server.CACHE.stats()["loaded_models"], ["large-v3-turbo"])

        res = server.model_delete("large-v3-turbo")

        self.assertEqual(res.status_code, 409)
        body = self.body(res)
        self.assertTrue(body["model_loaded"])
        self.assertEqual(body["reason"], "in_use")
        self.assertIn("large-v3-turbo", body["error"])
        self.assertIn("5 minutes idle", body["error"])
        self.assertEqual(body["message"], "In use — it unloads after 5 minutes idle.")
        self.assertTrue(models.present("large-v3-turbo"))   # never a silent unload
        self.assertEqual(server.CACHE.stats()["loaded_models"], ["large-v3-turbo"])

    def test_remove_a_downloading_model_is_409_and_spares_the_others(self):
        started, release = threading.Event(), threading.Event()

        def runner(specs, root):
            started.set()
            release.wait(5)
            return 0, ""

        self.set_downloader(runner)
        make_model(self.root, "large-v3-turbo")
        with patch.object(downloader, "hub_total", return_value=1000):
            self.assertEqual(server.download_model({"model_id": "large-v3-turbo-ar"}).status_code, 202)
            self.assertTrue(started.wait(2))

            res = server.model_delete("large-v3-turbo-ar")
            self.assertEqual(res.status_code, 409)
            body = self.body(res)
            self.assertTrue(body["downloading"])
            self.assertEqual(body["reason"], "downloading")
            self.assertEqual(body["message"], "Wait for the download to finish.")
            self.assertEqual(body["download"]["status"], "running")
            self.assertEqual(server.DOWNLOAD.snapshot()["status"], "running")   # nothing was cancelled
            row = next(r for r in server.health()["models"] if r["id"] == "large-v3-turbo-ar")
            self.assertFalse(row["can_remove"])                  # not on disk yet, and arriving
            self.assertEqual(row["remove_blocked_reason"], "downloading")
            self.assertEqual(row["remove_reason"], "Wait for the download to finish.")
            # the guard is per model: another model can still go
            self.assertEqual(server.model_delete("large-v3-turbo")["removed"], "large-v3-turbo")
        release.set()
        self.assertTrue(wait_for(lambda: server.DOWNLOAD.snapshot()["status"] != "running"))

    def test_remove_while_the_gpu_is_busy_is_409(self):
        make_model(self.root, "large-v3-turbo")
        with patch.object(server, "MODEL_DELETE_WAIT_S", 0.05):
            self.assertTrue(server._model_lock.acquire())
            try:
                res = server.model_delete("large-v3-turbo")
            finally:
                server._model_lock.release()

        self.assertEqual(res.status_code, 409)
        body = self.body(res)
        self.assertTrue(body["busy"])
        self.assertEqual(body["reason"], "transcribing")
        self.assertEqual(body["message"],
                         "The GPU is transcribing — models can't be removed until the job finishes.")
        self.assertTrue(models.present("large-v3-turbo"))

    def test_health_rows_say_transcribing_while_a_job_holds_the_lock(self):
        """`_waiting` is back to 0 the moment the lock is taken, so only the lock itself still knows."""
        make_model(self.root, "large-v3-turbo")
        self.assertTrue(server._model_lock.acquire())
        try:
            self.assertEqual(server._waiting, 0)             # the counter alone would say "idle"
            row = next(r for r in server.health()["models"] if r["id"] == "large-v3-turbo")
        finally:
            server._model_lock.release()

        self.assertFalse(row["can_remove"])                  # #48b must not offer Remove mid-job
        self.assertEqual(row["remove_blocked_reason"], "transcribing")
        self.assertEqual(row["remove_reason"], server.REMOVE_JOB_RUNNING)

    def test_remove_refuses_while_a_job_is_queued_for_the_gpu(self):
        """A request blocked on the lock is about to run: a DELETE that slipped in first would break it."""
        make_model(self.root, "large-v3-turbo")
        server._waiting = 1                                  # a request is queued for the GPU
        try:
            res = server.model_delete("large-v3-turbo")
        finally:
            server._waiting = 0

        self.assertEqual(res.status_code, 409)
        body = self.body(res)
        self.assertTrue(body["busy"])
        self.assertEqual(body["reason"], "transcribing")
        self.assertEqual(body["message"], server.REMOVE_JOB_RUNNING)
        self.assertTrue(models.present("large-v3-turbo"))    # the queued job still has its model

    def test_remove_a_stale_partial_folder_instead_of_a_404(self):
        """A half-written folder holds the same GBs as a good one, and it is not loadable at all."""
        repo = SMALL["large-v3-turbo-ar"][0]
        stale = Path(self.root) / f"models--{repo.replace('/', '--')}"
        snap = stale / "snapshots" / "rev1"
        snap.mkdir(parents=True)
        (snap / "model.bin").write_bytes(b"x" * 7)           # truncated, and no config/tokenizer either
        self.assertFalse(models.present("large-v3-turbo-ar"))

        row = next(r for r in server.health()["models"] if r["id"] == "large-v3-turbo-ar")
        self.assertFalse(row["present"])                     # it still cannot be loaded
        self.assertIs(row["can_remove"], True)               # ... but it occupies the disk
        self.assertEqual(row["disk_mb"], 0)                  # the folder's real size (7 bytes, rounded)
        self.assertEqual(row["size_bytes"], SMALL["large-v3-turbo-ar"][2])   # the Hub figure, not the folder's

        res = server.model_delete("large-v3-turbo-ar")

        self.assertTrue(res["ok"])
        self.assertEqual(res["removed"], "large-v3-turbo-ar")
        self.assertEqual(res["freed_bytes"], 7)
        self.assertFalse(stale.exists())

    def test_remove_on_a_read_only_volume_is_500_not_a_fake_ok(self):
        make_model(self.root, "large-v3-turbo")
        with patch.object(models, "remove",
                          side_effect=OSError("[Errno 30] Read-only file system")):
            res = server.model_delete("large-v3-turbo")
        self.assertEqual(res.status_code, 500)
        self.assertIn("could not remove large-v3-turbo", self.body(res)["error"])
        self.assertTrue(models.present("large-v3-turbo"))

    def test_remove_unknown_or_traversing_ids_delete_nothing(self):
        make_model(self.root, "large-v3-turbo")
        outside = tempfile.mkdtemp(prefix="outside-")
        self.addCleanup(shutil.rmtree, outside, ignore_errors=True)
        victim = Path(outside, "keep.txt")
        victim.write_bytes(b"keep")

        for bad in ("whisper-1", "../../escape", "../keep.txt", "..", "/etc/passwd", "", "text/qwen"):
            res = server.model_delete(bad)
            self.assertEqual(res.status_code, 404, bad)
            self.assertTrue(self.body(res)["model_not_found"], bad)

        self.assertTrue(victim.exists())
        self.assertTrue(models.present("large-v3-turbo"))

    def test_remove_a_model_that_is_not_installed_is_404(self):
        make_model(self.root, "large-v3-turbo")
        res = server.model_delete("large-v3-turbo-ar")                # known, nothing on disk
        self.assertEqual(res.status_code, 404)
        self.assertEqual(self.body(res)["error"], "model_not_found: large-v3-turbo-ar")
        self.assertTrue(models.present("large-v3-turbo"))

    def test_remove_refuses_a_folder_that_is_not_a_model_cache(self):
        """The guard is the path, not `resolve()`: the built-in GGUFs live inside the same root."""
        text = Path(self.root, "text", "text-qwen2.5-3b-q4")
        text.mkdir(parents=True)
        (text / "model.gguf").write_bytes(b"g" * 8)
        for target in (text, Path(self.root)):
            with patch.object(models, "repo_dir", return_value=target):
                with self.assertRaises(models.NotRemovable):
                    models.remove("large-v3-turbo")
            self.assertTrue((text / "model.gguf").exists())

    def test_health_model_rows_say_whether_and_why(self):
        make_model(self.root, "large-v3-turbo")
        rows = {r["id"]: r for r in server.health()["models"]}
        self.assertTrue(rows["large-v3-turbo"]["can_remove"])
        self.assertIsNone(rows["large-v3-turbo"]["remove_blocked_reason"])
        self.assertIsNone(rows["large-v3-turbo"]["remove_reason"])
        self.assertEqual(rows["large-v3-turbo"]["disk_mb"], 0)      # the fake model is 44 bytes
        self.assertIsNone(rows["large-v3-turbo-ar"]["disk_mb"])              # not installed
        self.assertFalse(rows["large-v3-turbo-ar"]["can_remove"])

        with patch.object(server, "_waiting", 1):                    # a job is queued or transcribing
            rows = {r["id"]: r for r in server.health()["models"]}
        self.assertFalse(rows["large-v3-turbo"]["can_remove"])
        self.assertEqual(rows["large-v3-turbo"]["remove_blocked_reason"], "transcribing")
        self.assertEqual(rows["large-v3-turbo"]["remove_reason"], server.REMOVE_JOB_RUNNING)

        self.transcribe()                                            # now it really is resident
        row = next(r for r in server.health()["models"] if r["id"] == "large-v3-turbo")
        self.assertEqual(row["remove_blocked_reason"], "in_use")
        self.assertEqual(row["remove_reason"], "In use — it unloads after 5 minutes idle.")

    def test_removing_a_model_resets_the_download_row(self):
        make_model(self.root, "large-v3-turbo-ar")
        self.set_downloader(lambda repo, root: (0, ""))
        with patch.object(downloader, "hub_total"):
            server.download_model({"model_id": "large-v3-turbo-ar"})           # present: `done`, no network
        self.assertEqual(server.health()["download"]["status"], "done")
        self.assertEqual(server.health()["download"]["model_id"], "large-v3-turbo-ar")

        self.assertEqual(server.model_delete("large-v3-turbo-ar")["removed"], "large-v3-turbo-ar")

        download = server.health()["download"]                        # never describes bytes that are gone
        self.assertEqual(download["status"], "idle")
        self.assertIsNone(download["model_id"])
        self.assertEqual(download["bytes"], 0)

    def test_removing_the_largest_model_updates_the_text_model_block(self):
        """`whisper_worst_mb` (and so the band) is computed from disk on every call — no stale list."""
        mib = 1024 * 1024
        big = {**SMALL,
               "large-v3-turbo": models.Model(SMALL["large-v3-turbo"].repo, "large-v3-turbo", 2 * mib, 2 * mib),
               "large-v3-turbo-ar": models.Model(SMALL["large-v3-turbo-ar"].repo, "large-v3-turbo-ar", 3 * mib, 3 * mib)}
        with patch.object(models, "KNOWN", big):
            make_model(self.root, "large-v3-turbo", known=big)
            make_model(self.root, "large-v3-turbo-ar", known=big)
            self.assertEqual(server.health()["text_model"]["whisper_worst_mb"], 3)

            self.assertEqual(server.model_delete("large-v3-turbo-ar")["removed"], "large-v3-turbo-ar")

            block = server.health()["text_model"]
        self.assertEqual(block["whisper_worst_mb"], 2)
        self.assertEqual(block["whisper_need_mb"], 2 + modelcache.VRAM_OVERHEAD_MB)

    def test_delete_route_takes_the_repo_id_like_download(self):
        make_model(self.root, "large-v3-turbo-ar")
        for path in ("/models/oddadmix/whisper-large-v3-turbo-arabic-dialectal-v2",
                     "/models/oddadmix%2Fwhisper-large-v3-turbo-arabic-dialectal-v2"):    # a URL-encoding client is not a 404
            make_model(self.root, "large-v3-turbo-ar")
            status, payload = asyncio.run(self.asgi_request("DELETE", path))
            self.assertEqual(status, 200, path)
            self.assertEqual(json.loads(payload)["removed"], "large-v3-turbo-ar", path)
            self.assertFalse(models.present("large-v3-turbo-ar"))

        status, payload = asyncio.run(self.asgi_request("DELETE", "/models/nope"))
        self.assertEqual(status, 404)
        self.assertEqual(json.loads(payload)["error"], "model_not_found: nope")

        status, payload = asyncio.run(self.asgi_request("DELETE", "/models/..%2F..%2Fetc%2Fpasswd"))
        self.assertEqual(status, 404)
        self.assertTrue(json.loads(payload)["model_not_found"])

    # ---------------------------------------------------------------- auth + bind (#50 S0)
    def test_every_api_route_is_401_without_the_token(self):
        """Every route the app can see, not a list of favourites: one middleware, so a new route is covered."""
        paths = server.app.openapi()["paths"]
        self.assertIn("/", paths)                      # the public dashboard shell is in here too
        routes = sorted({(method.upper(), path)
                         for path, operations in paths.items() for method in operations})
        tested = 0
        with patch.object(server, "WORKER_TOKEN", "s3cret-token-0123456789"):
            for method, path in routes:
                concrete = path.replace("{job_id}", "not-a-job").replace("{model_id}", "not-a-model")
                if server._is_public_path(concrete):
                    continue                           # `/` must stay public; it is tested on its own
                status, payload = asyncio.run(self.asgi_request(method, concrete))
                self.assertEqual(status, 401, f"{method} {concrete}")
                self.assertEqual(json.loads(payload), {"error": "unauthorized"}, f"{method} {concrete}")
                tested += 1
        self.assertGreaterEqual(tested, 20)             # the openapi walk really covered the API surface
        self.assertGreaterEqual(tested, len(routes) - 1)

    def test_the_right_token_is_accepted_in_either_form(self):
        with patch.object(server, "WORKER_TOKEN", "s3cret-token-0123456789"):
            for headers in ({"X-Worker-Token": "s3cret-token-0123456789"},
                            {"X-Worker-Token": "  s3cret-token-0123456789  "},      # a stray space must not matter
                            {"Authorization": "Bearer s3cret-token-0123456789"},   # the app's openai_compatible row
                            {"Authorization": "bearer s3cret-token-0123456789"}):
                for path in ("/health", "/v1/models", "/api/jobs", "/api/system", "/api/stats"):
                    status, _ = asyncio.run(self.asgi_get(path, headers))
                    self.assertEqual(status, 200, f"{headers} {path}")
                # a write route really runs (its own validation answers, so the token was accepted)
                status, _ = asyncio.run(self.asgi_request("POST", "/config", headers))
                self.assertEqual(status, 400, headers)

    def test_a_wrong_or_empty_token_is_401(self):
        with patch.object(server, "WORKER_TOKEN", "s3cret-token-0123456789"):
            for headers in ({"X-Worker-Token": "wrong"},
                            {"X-Worker-Token": ""},
                            {"X-Worker-Token": "s3cret-token-012345678"},
                            {"Authorization": "Bearer wrong"},
                            {"Authorization": "Basic s3cret-token-0123456789"},
                            {"Authorization": "Bearer "}):
                status, payload = asyncio.run(self.asgi_get("/health", headers))
                self.assertEqual(status, 401, headers)
                self.assertEqual(json.loads(payload), {"error": "unauthorized"}, headers)

    def test_no_token_keeps_the_old_unauthenticated_worker(self):
        status, payload = asyncio.run(self.asgi_get("/health"))
        self.assertEqual(status, 200)
        self.assertNotIn("error", json.loads(payload))
        self.assertEqual(asyncio.run(self.asgi_get("/v1/models"))[0], 200)

    def test_dashboard_shell_loads_without_a_token_but_its_api_does_not(self):
        """The page must load (that is how the owner sees the 401); everything it calls needs the header."""
        with patch.object(server, "WORKER_TOKEN", "s3cret-token-0123456789"):
            status, body = asyncio.run(self.asgi_get("/"))
            self.assertEqual(status, 200)
            self.assertIn(b"<html", body)
            self.assertEqual(asyncio.run(self.asgi_get("/static/app.js"))[0], 200)
            self.assertEqual(asyncio.run(self.asgi_get("/static/../config"))[0], 401)   # no path-based bypass
            self.assertEqual(asyncio.run(self.asgi_get("/api/stats"))[0], 401)

    def test_a_traversal_that_normalises_into_the_public_prefix_is_not_public(self):
        """W1: `normpath` made `/models/../../../static/unload` look like `/static/unload` (public) while
        Starlette still routed it to `/models/{model_id:path}/unload`. The raw path is what is judged now."""
        with patch.object(server, "WORKER_TOKEN", "s3cret-token-0123456789"):
            for method, path in (("POST", "/models/../../../static/unload"),
                                 ("POST", "/models/../static/unload"),
                                 ("DELETE", "/models/../../../static/x"),
                                 ("POST", "/config/../../static/unload"),
                                 ("GET", "/models/..%2F..%2Fstatic%2Funload"),
                                 ("GET", "/static/..%2F..%2Fconfig")):
                status, payload = asyncio.run(self.asgi_request(method, path))
                self.assertEqual(status, 401, f"{method} {path}")
                self.assertEqual(json.loads(payload), {"error": "unauthorized"}, f"{method} {path}")

    def test_public_path_is_the_shell_only(self):
        self.assertTrue(server._is_public_path("/"))
        self.assertTrue(server._is_public_path("/static/app.css"))
        self.assertTrue(server._is_public_path("/favicon.ico"))
        # 2026-10-27: the session exchange — the ticket in the query is its own credential (see
        # tests/test_dashboard_session.py); exactly this path, nothing below it.
        self.assertTrue(server._is_public_path("/dashboard"))
        for path in ("/health", "/v1/models", "/api/system", "/config", "/docs", "/openapi.json",
                     "/static", "//static/app.css", "/x/static/app.css",
                     "/dashboard/", "/dashboard/x", "/dashboard/../config",
                     # the raw path is judged, so these stay protected even though normpath() would say /static/…
                     "/static/../config", "/static/../../health", "/static/./app.css",
                     "/models/../../../static/unload",
                     "/static/..%2Fconfig", "/static/%2e%2e/config"):
            self.assertFalse(server._is_public_path(path), path)
        # percent-encoded, but a genuine asset below /static/: still public
        self.assertTrue(server._is_public_path("/static/app%2Ejs"))

    def test_bind_defaults_to_all_interfaces_and_takes_an_explicit_value(self):
        self.assertEqual(server._env_value({}, "WHISPER_BIND", "0.0.0.0"), "0.0.0.0")
        self.assertEqual(server._env_value({"WHISPER_BIND": "  "}, "WHISPER_BIND", "0.0.0.0"), "0.0.0.0")
        self.assertEqual(server._env_value({"WHISPER_BIND": " 127.0.0.1 "}, "WHISPER_BIND", "0.0.0.0"),
                         "127.0.0.1")
        # the value uvicorn.run gets is the module constant, read from the environment at import
        self.assertEqual(server.WHISPER_BIND, server._env_value(os.environ, "WHISPER_BIND", "0.0.0.0"))
        for host in ("127.0.0.1", "127.0.1.2", "localhost", "::1", "[::1]"):
            self.assertTrue(server._is_loopback(host), host)
        for host in ("0.0.0.0", "::", "192.168.1.50", "gpu-laptop"):
            self.assertFalse(server._is_loopback(host), host)

    def test_security_warnings_name_the_risk_and_the_log_is_loud(self):
        self.assertEqual(server._security_warnings("t0ken-t0ken-t0ken", "0.0.0.0"), [])
        self.assertEqual(server._security_warnings("t0ken-t0ken-t0ken", "127.0.0.1"), [])

        lines = server._security_warnings("", "0.0.0.0")          # unset token on all interfaces: both
        self.assertEqual(len(lines), 2)
        self.assertIn("WORKER_TOKEN is empty", lines[0])
        self.assertIn("open to the whole LAN", lines[1])

        lines = server._security_warnings("", "127.0.0.1")        # loopback-only: one note, no LAN risk
        self.assertEqual(len(lines), 1)
        self.assertIn("WORKER_TOKEN is empty", lines[0])

        with patch.object(server, "WORKER_TOKEN", "t0ken-t0ken-t0ken"), \
             patch.object(server, "WHISPER_BIND", "127.0.0.1"), \
             self.assertLogs("asr-api", level="INFO") as captured:
            server._log_security()
        self.assertTrue(any("bind=127.0.0.1" in line for line in captured.output))
        self.assertTrue(any("X-Worker-Token required" in line for line in captured.output))
        self.assertFalse(any("SECURITY:" in line for line in captured.output))

        with patch.object(server, "WORKER_TOKEN", ""), \
             patch.object(server, "WHISPER_BIND", "0.0.0.0"), \
             self.assertLogs("asr-api", level="WARNING") as captured:
            server._log_security()
        self.assertTrue(any("SECURITY:" in line and "open to the whole LAN" in line
                            for line in captured.output))

    def test_a_short_token_is_accepted_but_warned_about(self):
        """Parity with the native worker's ≥16 rule: it says the token is weak, it does not refuse to start."""
        lines = server._security_warnings("short", "0.0.0.0")
        self.assertEqual(len(lines), 1)
        self.assertIn("only 5 characters", lines[0])
        self.assertIn("native worker refuses", lines[0])
        self.assertEqual(server._security_warnings("x" * server.MIN_TOKEN_CHARS, "0.0.0.0"), [])
        self.assertIn("only 15 characters", server._security_warnings("x" * 15, "0.0.0.0")[0])

        with patch.object(server, "WORKER_TOKEN", "short"), \
             self.assertLogs("asr-api", level="INFO") as captured:
            server._log_security()
        self.assertTrue(any("SECURITY:" in line and "only 5 characters" in line for line in captured.output))
        self.assertTrue(any("X-Worker-Token required" in line for line in captured.output))

        with patch.object(server, "WORKER_TOKEN", "short"):     # still enforced, not silently dropped
            self.assertEqual(asyncio.run(self.asgi_get("/health"))[0], 401)
            self.assertEqual(asyncio.run(self.asgi_get("/health", {"X-Worker-Token": "short"}))[0], 200)

    def test_a_token_that_cannot_travel_in_a_header_is_warned_about(self):
        """A non-ASCII / control-character token can never match a header, so every call would 401 with no
        explanation. The startup warning names that instead of leaving an unexplainable lockout."""
        self.assertTrue(server._header_safe("printable-token-0123456789"))
        self.assertFalse(server._header_safe("café-token-0123456789"))
        self.assertFalse(server._header_safe("bad\ntoken-0123456789"))
        self.assertFalse(server._header_safe("tab\tin-token-0123456789"))
        self.assertEqual(server._security_warnings("printable-token-0123456789", "0.0.0.0"), [])
        for token in ("café-token-0123456789", "bad\ntoken-0123456789"):
            lines = server._security_warnings(token, "0.0.0.0")
            self.assertEqual(len(lines), 1, token)
            self.assertIn("HTTP header cannot carry", lines[0])
        with patch.object(server, "WORKER_TOKEN", "café-token-0123456789"), \
             self.assertLogs("asr-api", level="WARNING") as captured:
            server._log_security()
        self.assertTrue(any("SECURITY:" in line and "cannot carry" in line for line in captured.output))

    def test_a_rejected_request_is_logged_once_per_burst_without_the_token(self):
        """Diagnosis without a flood: method/path/peer once, then one line per window with a count. The header
        value and the expected token never appear in the log."""
        with patch.object(server, "WORKER_TOKEN", "s3cret-token-0123456789"):
            server._auth_log.update(last=0.0, muted=0)
            with self.assertLogs("asr-api", level="WARNING") as captured:
                self.assertEqual(asyncio.run(self.asgi_get("/health", {"X-Worker-Token": "wrong"}))[0], 401)
            line = next(text for text in captured.output if "401 " in text)
            self.assertIn("GET /health from 127.0.0.1", line)
            self.assertNotIn("wrong", line)
            self.assertNotIn("s3cret", line)

            with patch.object(server.log, "warning") as warned:      # the rest of the burst is muted
                for _ in range(3):
                    self.assertEqual(asyncio.run(self.asgi_get("/health", {"X-Worker-Token": "wrong"}))[0], 401)
            self.assertEqual(warned.call_count, 0)
            self.assertEqual(server._auth_log["muted"], 3)

            server._auth_log["last"] -= server.AUTH_LOG_EVERY_S       # the window opens: one line, with the count
            with patch.object(server.log, "warning") as warned:
                asyncio.run(self.asgi_get("/health", {"X-Worker-Token": "wrong"}))
            self.assertEqual(warned.call_count, 1)
            self.assertIn("+3 more", warned.call_args[0][0] % warned.call_args[0][1:])

            with patch.object(server.log, "warning") as warned:      # an accepted request logs nothing
                asyncio.run(self.asgi_get("/health", {"X-Worker-Token": "s3cret-token-0123456789"}))
            self.assertEqual(warned.call_count, 0)


class Bug11TextChildTest(unittest.TestCase):
    """BUG-11 step 2: the server wiring around `TextRuntime` orphans, the raising unload and the VRAM split."""

    def setUp(self):
        import textruntime
        self.gpu = threading.Lock()
        self.runtime = textruntime.TextRuntime(self.gpu, loader=lambda mid: SimpleNamespace(fake=mid),
                                               generator=lambda m, msgs, n: "ok")
        self.orphans = []
        self.kills = []
        self.survivor = False

        def kill(reason):
            self.kills.append(reason)
            gone, self.orphans = list(self.orphans), []
            return gone

        self.runtime.orphan_pids = lambda max_age=3.0: list(self.orphans)
        self.runtime.kill_orphans = kill
        for p in (patch.object(server, "TEXT_RUNTIME", self.runtime), patch.object(server, "_model_lock", self.gpu)):
            p.start()
            self.addCleanup(p.stop)

    def resident(self, survives=False):
        model = SimpleNamespace(fake="m", stop=lambda reason: None, pid=(lambda: 4242) if survives else (lambda: None))
        self.runtime._model, self.runtime._model_id = model, server.textmodels.default_id()
        return model

    def test_health_text_model_reports_orphans_and_pid(self):
        self.orphans = [777]
        with patch.object(server, "_sys", lambda fresh=False: {"vram_total_mb": 8188, "vram_free_mb": 5000,
                                                               "vram_used_mb": 3000, "gpu": "x"}), \
                patch.object(server, "_whisper_sizes", lambda: (1500, 2900, 3800)):
            block = server._text_model()
        self.assertEqual(block["orphans"], [777])
        self.assertIsNone(block["loaded"])                # honest: orphans are listed, not disguised as a model
        self.assertIsNone(block["pid"])
        self.orphans = []
        with patch.object(server, "_sys", lambda fresh=False: {"vram_total_mb": 8188, "vram_free_mb": 5000,
                                                               "vram_used_mb": 3000, "gpu": "x"}), \
                patch.object(server, "_whisper_sizes", lambda: (1500, 2900, 3800)):
            block = server._text_model()
        self.assertEqual(block["orphans"], [])
        self.assertIsNone(block["loaded"])

    def test_orphans_are_killed_before_a_load(self):
        self.orphans = [777]
        with patch.object(server, "_sys", lambda fresh=False: {"vram_total_mb": 24576, "vram_free_mb": 20000,
                                                               "vram_used_mb": 100, "gpu": "x"}), \
                patch.object(server, "_whisper_sizes", lambda: (1542, 2944, 3844)), \
                patch.object(server.modelcache, "free_vram_mb", lambda: 20000), \
                patch.object(server, "CACHE", SimpleNamespace(stats=lambda: {"loaded_models": []})), \
                patch.object(server.textmodels, "installed", lambda mid: True):
            server._text_generate("s", "u", 16, server.textmodels.default_id(), None)
        self.assertEqual(self.kills, ["before load"])

    def test_eviction_sweeps_orphans_after_the_unload(self):
        self.resident()
        self.orphans = [888]
        self.assertTrue(server._evict_text_for_transcription())
        self.assertEqual(self.kills, ["transcription needs the GPU (Whisper)"])
        self.assertFalse(self.runtime.loaded)

    def test_eviction_frees_an_orphan_with_no_tracked_model(self):
        self.orphans = [888]
        self.assertTrue(server._evict_text_for_transcription())
        self.assertEqual(len(self.kills), 1)

    def test_a_failed_stop_is_logged_and_the_card_counts_as_held(self):
        self.resident(survives=True)
        with self.assertLogs(server.log, "ERROR"):
            self.assertFalse(server._evict_text_for_transcription())
        self.assertTrue(self.runtime.loaded)              # still tracked: the next stop/sweep retries it
        with self.assertLogs(server.log, "ERROR"):
            self.assertFalse(server._evict_text_for_tts())

    def test_text_unload_maps_a_failed_stop_to_500(self):
        self.resident(survives=True)
        with patch.object(server.modelcache, "free_vram_mb", lambda: 1000):
            res = server.text_unload()
        self.assertEqual(res.status_code, 500)
        body = json.loads(res.body)
        self.assertTrue(body["still_held"])
        self.assertEqual(self.kills, ["requested (POST /text/unload)"])   # the sweep still ran

    def test_text_unload_sweeps_orphans(self):
        self.resident()
        self.orphans = [5]
        with patch.object(server.modelcache, "free_vram_mb", lambda: 1000):
            res = server.text_unload()
        self.assertEqual(res["loaded"], False)
        self.assertEqual(self.kills, ["requested (POST /text/unload)"])

    def test_idle_timer_survives_a_failed_stop(self):
        self.resident(survives=True)
        self.runtime.idle_unload_min = 1
        self.runtime._used = self.runtime._clock() - 600
        with self.assertLogs("asr-api.textruntime", "ERROR"):
            self.assertFalse(self.runtime.maybe_idle_unload())
        self.assertTrue(self.runtime.loaded)

    def test_a_model_switch_with_a_surviving_child_is_a_507_not_a_500(self):
        self.resident(survives=True)
        with patch.object(server, "_sys", lambda fresh=False: {"vram_total_mb": 24576, "vram_free_mb": 20000,
                                                               "vram_used_mb": 100, "gpu": "x"}), \
                patch.object(server, "_whisper_sizes", lambda: (1542, 2944, 3844)), \
                patch.object(server.modelcache, "free_vram_mb", lambda: 500), \
                patch.object(server, "CACHE", SimpleNamespace(stats=lambda: {"loaded_models": []}, holders=lambda: [])):
            with self.assertRaises(server.VRAMInsufficient):
                server._text_generate("s", "u", 16, "text-qwen3.5-9b-q4", None)

    def test_shutdown_stops_the_text_child_and_sweeps(self):
        stopped = []
        model = self.resident()
        model.stop = lambda reason: stopped.append(reason)
        with patch.object(server.TTS_RUNTIME, "shutdown", lambda: None):
            server._shutdown()
        self.assertEqual(stopped, ["shutdown"])
        self.assertEqual(self.kills, ["shutdown"])

    def test_shutdown_survives_a_failing_text_stop(self):
        self.resident(survives=True)
        with patch.object(server.TTS_RUNTIME, "shutdown", lambda: None), self.assertLogs(server.log, "WARNING"):
            server._shutdown()
        self.assertEqual(self.kills, ["shutdown"])

    def test_health_publishes_foreign_and_reserved_vram(self):
        gpu = {"gpu": "x", "vram_used_mb": 1000, "vram_total_mb": 8188, "vram_free_mb": 6888,
               "util_pct": 0, "temp_c": 1}
        with patch.object(server, "_ours_vram_mb", lambda fresh=False: 700):
            split = server._vram_split(gpu)
        self.assertEqual(split, {"vram_foreign_mb": 300, "vram_reserved_mb": 300})

    def test_vram_split_is_null_when_unknown(self):
        none = {"vram_foreign_mb": None, "vram_reserved_mb": None}
        self.assertEqual(server._vram_split({"vram_used_mb": None, "vram_total_mb": None,
                                             "vram_free_mb": None}), none)
        gpu = {"vram_used_mb": 1000, "vram_total_mb": 8188, "vram_free_mb": 7000}
        with patch.object(server, "_ours_vram_mb", lambda fresh=False: None):
            self.assertEqual(server._vram_split(gpu)["vram_foreign_mb"], None)

    def test_ours_vram_sums_compute_apps(self):
        server._ours_cache["at"] = 0.0
        done = SimpleNamespace(stdout="1200\n300\n")
        with patch.object(server.subprocess, "run", lambda *a, **k: done):
            self.assertEqual(server._ours_vram_mb(fresh=True), 1500)


class Bug11ReviewTest(unittest.TestCase):
    """Review fixes W1-W4 and the freed_mb / port-prefix points."""

    def setUp(self):
        import textruntime
        self.gpu = threading.Lock()
        self.runtime = textruntime.TextRuntime(self.gpu, loader=lambda mid: SimpleNamespace(fake=mid),
                                               generator=lambda m, msgs, n: "ok")
        self.orphans, self.kills = [], []

        def kill(reason):
            self.kills.append(reason)
            gone, self.orphans = list(self.orphans), []
            return gone

        self.runtime.orphan_pids = lambda max_age=3.0: list(self.orphans)
        self.runtime.kill_orphans = kill
        for p in (patch.object(server, "TEXT_RUNTIME", self.runtime), patch.object(server, "_model_lock", self.gpu)):
            p.start()
            self.addCleanup(p.stop)

    def resident(self, survives=False):
        model = SimpleNamespace(fake="m", stop=lambda reason: None, pid=(lambda: 4242) if survives else (lambda: None))
        self.runtime._model, self.runtime._model_id = model, server.textmodels.default_id()

    def _sys(self):
        return patch.object(server, "_sys", lambda fresh=False: {"vram_total_mb": 8188, "vram_free_mb": 5000,
                                                                 "vram_used_mb": 3000, "gpu": "x"})

    def test_w1_health_during_a_load_reports_no_orphan_and_no_fabricated_loaded(self):
        import contextlib
        import signal
        import subprocess
        import textruntime
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        binary = Path(tmp) / "llama-server-w1"
        binary.write_text("#!/bin/sh\nsleep 60\n")
        binary.chmod(0o755)
        proc = subprocess.Popen([str(binary), "--port", "10497"], start_new_session=True)
        self.addCleanup(lambda: (contextlib.suppress(OSError) and None) or os.killpg(proc.pid, signal.SIGKILL))
        rt = textruntime.TextRuntime(self.gpu, binary=str(binary), port=10497,
                                     generator=lambda m, msgs, n: "ok")
        entered, release = threading.Event(), threading.Event()
        llama = SimpleNamespace(pid=lambda: proc.pid, startup_lines=lambda: [], state=lambda: {},
                                ensure_running=lambda: (entered.set(), release.wait(30)))
        rt._make_server = lambda mid: llama
        rt.info = lambda: {}                       # the real one runs the (sleeping) fake binary
        deadline = time.time() + 5
        while proc.pid not in rt.orphan_pids(max_age=0) and time.time() < deadline:
            time.sleep(0.02)
        self.assertEqual(rt.orphan_pids(max_age=0), [proc.pid])           # untracked: a real orphan
        t = threading.Thread(target=lambda: rt._load(server.textmodels.default_id()), daemon=True)
        t.start()
        self.assertTrue(entered.wait(5))
        try:
            with patch.object(server, "TEXT_RUNTIME", rt), self._sys(), \
                    patch.dict(os.environ, {"TEXT_MODELS_DIR": tmp}), \
                    patch.object(server, "_whisper_sizes", lambda: (1500, 2900, 3800)):
                block = server._text_model()                              # /health while _load is blocked
        finally:
            release.set()
            t.join(5)
        self.assertEqual(block["orphans"], [])                            # still starting: not an orphan
        self.assertIsNone(block["loaded"])
        self.assertEqual(block["pid"], proc.pid)
        self.assertIsNotNone(rt._starting)                                # `load()` clears it with `_model`

    def test_the_new_child_is_never_an_orphan_between_start_and_tracking(self):
        import textruntime
        rt = textruntime.TextRuntime(self.gpu, generator=lambda m, msgs, n: "ok")
        child = SimpleNamespace(pid=lambda: 555, startup_lines=lambda: [], state=lambda: {},
                                ensure_running=lambda: None)
        rt._make_server = lambda mid: child
        mid = server.textmodels.default_id()
        seen = []
        real_installed = server.textmodels.installed
        # _load returns, load() has not set _model yet: the window the review found
        original_load = rt._load

        def spying_load(model_id):
            out = original_load(model_id)
            seen.append((rt._starting is not None, rt._model, rt.child_pid()))
            return out

        rt._loader = spying_load
        with patch.object(server.textmodels, "installed", lambda m: True):
            rt.load(mid)
        self.assertEqual(seen, [(True, None, 555)])      # still tracked as starting, with its pid, in the window
        self.assertIsNone(rt._starting)                  # then swapped for `_model` in one step
        self.assertEqual(rt.child_pid(), 555)
        del real_installed

    def test_a_failed_start_clears_starting(self):
        import textruntime
        from llamaserver import ChildFailed

        def boom():
            raise ChildFailed("no")

        rt = textruntime.TextRuntime(self.gpu, generator=lambda m, msgs, n: "ok")
        rt._make_server = lambda mid: SimpleNamespace(pid=lambda: 1, startup_lines=lambda: [],
                                                      state=lambda: {}, ensure_running=boom)
        with patch.object(server.textmodels, "installed", lambda m: True), self.assertRaises(RuntimeError):
            rt.load(server.textmodels.default_id())
        self.assertIsNone(rt._starting)

    def test_w1_health_loaded_stays_the_tracked_id(self):
        self.orphans = [777]
        with self._sys(), patch.object(server, "_whisper_sizes", lambda: (1500, 2900, 3800)):
            block = server._text_model()
        self.assertIsNone(block["loaded"])            # no fabricated default id; orphans are listed instead
        self.assertEqual(block["orphans"], [777])

    def test_w2_context_change_with_a_surviving_child_is_still_held(self):
        self.resident(survives=True)
        before = self.runtime.n_ctx
        with patch.object(server, "_text_context_refusal", lambda n, m: None), \
                patch.object(server, "_whisper_sizes", lambda: (1500, 2900, 3800)):
            res = server.text_context({"n_ctx": before + 4096})
        self.assertEqual(res.status_code, 500)
        self.assertTrue(json.loads(res.body)["still_held"])
        self.assertEqual(self.runtime.n_ctx, before)

    def test_w3_no_compute_apps_means_unknown_not_zero(self):
        server._ours_cache["at"] = 0.0
        with patch.object(server.subprocess, "run", lambda *a, **k: SimpleNamespace(stdout="")):
            self.assertIsNone(server._ours_vram_mb(fresh=True))
        gpu = {"vram_used_mb": 1000, "vram_total_mb": 8188, "vram_free_mb": 7000}
        server._ours_cache["at"] = 0.0
        with patch.object(server.subprocess, "run", lambda *a, **k: SimpleNamespace(stdout="")):
            self.assertIsNone(server._vram_split(gpu, fresh=True)["vram_foreign_mb"])

    def test_w4_a_surviving_child_is_not_a_success_even_when_an_orphan_was_swept(self):
        self.resident(survives=True)
        self.orphans = [9]
        with self.assertLogs(server.log, "ERROR"):
            self.assertFalse(server._unload_text("test"))
        self.assertEqual(self.kills, ["test"])

    def test_unload_freed_mb_counts_an_orphan_sweep(self):
        self.orphans = [9]
        frees = iter([1000, 4800])
        with patch.object(server.modelcache, "free_vram_mb", lambda: next(frees)):
            res = server.text_unload()
        self.assertEqual(res["freed_mb"], 3800)
        self.assertTrue(res["was_loaded"])

    def test_s4_a_longer_port_is_not_the_text_port(self):
        import textruntime
        rt = textruntime.TextRuntime(threading.Lock(), port=10498)
        argv = lambda *a: [x.encode() for x in ("/opt/llama/llama-server", *a)]  # noqa: E731
        self.assertTrue(rt._is_text_child(argv("--port", "10498"), "llama-server"))
        self.assertTrue(rt._is_text_child(argv("--port=10498"), "llama-server"))
        self.assertFalse(rt._is_text_child(argv("--port", "104980"), "llama-server"))
        self.assertFalse(rt._is_text_child(argv("--port=104980"), "llama-server"))

if __name__ == "__main__":
    unittest.main()
