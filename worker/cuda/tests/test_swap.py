#!/usr/bin/env python3
"""Tests for the bidirectional model swap (owner bug 2026-10-26): a transcription must be able to
take the card from the built-in clean-up model, and `POST /models/{id}/unload` must give it back.

    cd worker/cuda
    docker run --rm -v "$PWD:/work" -w /work --entrypoint /usr/src/.venv/bin/python3 \
        whisper-asr-api:local -m unittest discover -s tests -v

No GPU, no llama.cpp, no real Whisper: the text runtime gets a fake loader, `ModelCache` a fake loader
and a fake free-VRAM counter, and the models are tiny temp files (the same fixture `test_server` uses).
"""
import asyncio
import json
import os
import shutil
import tempfile
import threading
import unittest
from unittest.mock import patch

import modelcache
import models
import server
import textmodels
import textruntime
from test_server import FakeRequest, FakeWhisper, SMALL, Upload, make_model

MODEL = "text-qwen2.5-3b-q4"


class StubGGUF:
    """What the fake loader returns: `TextRuntime` never touches it except through `unload`."""


def load_text(runtime, model_id=MODEL):
    """Load a GGUF through the runtime's fake loader (the installed() check is patched by the test)."""
    with runtime.gpu:
        runtime.load(model_id)


class NoReentryLock:
    """A lock that fails loudly if the same thread acquires it twice: the exact shape of a lock-order bug.

    A plain `threading.Lock` would deadlock instead, and a hung test tells you nothing about where it hung.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._owner = None

    def acquire(self, blocking=True, timeout=-1):
        if self._owner == threading.get_ident():
            raise RuntimeError("deadlock: the GPU lock is not re-entrant")
        if timeout is not None and timeout >= 0 and blocking:
            got = self._lock.acquire(True, timeout)
        else:
            got = self._lock.acquire(blocking)
        if got:
            self._owner = threading.get_ident()
        return got

    def release(self):
        self._owner = None
        self._lock.release()

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, *_exc):
        self.release()


class SwapTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="whisper-swap-")
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.known = dict(SMALL)
        self.gpu = threading.Lock()
        self.free = {"mb": 20000}

        patches = [
            patch.object(models, "MODELS_ROOT", self.root),
            patch.object(models, "KNOWN", self.known),
            patch.object(server, "JOBS_FILE", os.path.join(self.root, "jobs.jsonl")),
            patch.object(server, "DATA_DIR", self.root),
            patch.object(server, "_model_lock", self.gpu),
            patch.object(modelcache, "free_vram_mb", lambda: self.free["mb"]),
            patch.object(textmodels, "installed", lambda model_id: True),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        with server._store_lock:
            server._jobs.clear()
            server._order.clear()
        server._waiting = 0

        self.loader_calls = []
        self.runtime = textruntime.TextRuntime(self.gpu, loader=self.text_loader)
        p = patch.object(server, "TEXT_RUNTIME", self.runtime)
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(self.reset_runtime)
        self.cache = self.set_cache()

    def reset_runtime(self):
        self.runtime.unload("test cleanup")
        self.runtime.evicted_for_transcription = False
        self.runtime.evicted_for_transcription_at = None
        self.runtime.evictions_for_transcription = 0

    def text_loader(self, model_id):
        return StubGGUF()

    def whisper_loader(self, path):
        self.loader_calls.append(path)
        return FakeWhisper(path)

    def set_cache(self, sibling_unload=None, free_mb=None):
        cache = modelcache.ModelCache(
            self.gpu, "cuda", "float16", max_loaded=1, loader=self.whisper_loader,
            free_mb=free_mb or (lambda: self.free["mb"]), sibling_unload=sibling_unload,
        )
        p = patch.object(server, "CACHE", cache)
        p.start()
        self.addCleanup(p.stop)
        return cache

    # ---------------------------------------------------------------- helpers
    def transcribe(self, model=""):
        async def run():
            return await server.transcribe(
                FakeRequest(), file=Upload(), model=model, language="", prompt="",
                response_format="json", temperature="", task="transcribe",
            )
        return asyncio.run(run())

    @staticmethod
    def body(response):
        return json.loads(response.body)

    # ---------------------------------------------------------------- the fix
    def test_transcription_unloads_a_resident_text_model_before_whisper_loads(self):
        """The owner's bug: the clean-up model held 4.2 GB, so Whisper answered `vram_insufficient`."""
        make_model(self.root, "large-v3-turbo")
        load_text(self.runtime)
        self.assertTrue(self.runtime.loaded)

        res = self.transcribe()

        self.assertEqual(res.status_code, 200)
        self.assertFalse(self.runtime.loaded, "the text model must be gone before Whisper loads")
        self.assertIs(self.body(res)["evicted_text_model"], True)
        self.assertEqual(len(self.loader_calls), 1)
        self.assertIn("large-v3-turbo", self.loader_calls[0])
        self.assertEqual(self.cache.stats()["loaded_models"], ["large-v3-turbo"])
        stats = self.runtime.stats()
        self.assertIs(stats["evicted_for_transcription"], True)
        self.assertIsNotNone(stats["evicted_for_transcription_at"])
        self.assertEqual(self.runtime.evictions_for_transcription, 1)

    def test_nothing_loaded_is_a_noop(self):
        make_model(self.root, "large-v3-turbo")
        res = self.transcribe()
        self.assertEqual(res.status_code, 200)
        self.assertIs(self.body(res)["evicted_text_model"], False)
        self.assertEqual(self.runtime.evictions_for_transcription, 0)
        self.assertIsNone(self.runtime.stats()["evicted_for_transcription_at"])

    def test_health_publishes_the_eviction_and_who_holds_the_card(self):
        make_model(self.root, "large-v3-turbo")
        load_text(self.runtime)
        self.transcribe()
        with patch.object(self.runtime, "_probe", return_value={"installed": False, "gpu_offload": False}):
            self.runtime.capabilities(refresh=True)
            block = server.health()["text_model"]
        self.assertIs(block["loaded"], None)                          # not resident any more
        self.assertIs(block["evicted_for_transcription"], True)
        self.assertIsNotNone(block["evicted_for_transcription_at"])

    def test_a_cleanup_after_the_transcription_reloads_the_text_model(self):
        make_model(self.root, "large-v3-turbo")
        load_text(self.runtime)
        self.transcribe()
        self.assertFalse(self.runtime.loaded)
        self.assertIs(self.runtime.stats()["evicted_for_transcription"], True)

        load_text(self.runtime)

        self.assertTrue(self.runtime.loaded)
        self.assertEqual(self.runtime.stats()["model"], MODEL)
        # the note is current state, not history: a resident model is not "evicted for a transcription"
        self.assertIs(self.runtime.stats()["evicted_for_transcription"], False)
        self.assertIsNone(self.runtime.stats()["evicted_for_transcription_at"])
        self.assertEqual(self.runtime.evictions_for_transcription, 1)   # the counter keeps the history

    def test_health_never_says_evicted_while_a_model_is_loaded(self):
        """Self-contradictory `/health` (loaded + evicted) after a reload was the bug; assert both halves."""
        make_model(self.root, "large-v3-turbo")
        load_text(self.runtime)
        self.transcribe()
        load_text(self.runtime)
        with patch.object(self.runtime, "_probe", return_value={"installed": False, "gpu_offload": False}):
            self.runtime.capabilities(refresh=True)
            block = server.health()["text_model"]
        self.assertEqual(block["loaded"], MODEL)
        self.assertIs(block["evicted_for_transcription"], False)
        self.assertIsNone(block["evicted_for_transcription_at"])
        self.assertEqual(self.runtime.evictions_for_transcription, 1)

    # ---------------------------------------------------------------- the fallback
    def test_preflight_fallback_unloads_the_sibling_when_the_path_forgot_to(self):
        """A route that calls `CACHE.acquire` directly still cannot OOM because of the clean-up model."""
        make_model(self.root, "large-v3-turbo")
        load_text(self.runtime)
        self.free["mb"] = 500                                         # short until the text model goes
        cache = self.set_cache(sibling_unload=server._evict_text_for_transcription,
                               free_mb=lambda: 500 if self.runtime.loaded else 20000)
        with cache.gpu:
            cache.acquire("large-v3-turbo")                           # no proactive call on this path
        self.assertFalse(self.runtime.loaded)
        self.assertEqual(cache.stats()["loaded_models"], ["large-v3-turbo"])

    def test_preflight_still_reports_507_when_the_sibling_frees_nothing(self):
        """A card that is genuinely too small keeps the honest error: no silent retry loop."""
        make_model(self.root, "large-v3-turbo-ar")
        cache = self.set_cache(sibling_unload=lambda: False, free_mb=lambda: 500)
        with self.assertRaises(modelcache.VRAMInsufficient) as ctx:
            with cache.gpu:
                cache.acquire("large-v3-turbo-ar")
        self.assertEqual(ctx.exception.need_mb, 900)
        self.assertEqual(ctx.exception.free_mb, 500)

    def test_no_deadlock_the_gpu_lock_is_never_taken_twice(self):
        """Clean-up takes the lock then drops Whisper; transcription takes it once then drops text."""
        make_model(self.root, "large-v3-turbo")
        lock = NoReentryLock()
        with patch.object(server, "_model_lock", lock):
            cache = modelcache.ModelCache(lock, "cuda", "float16", max_loaded=1,
                                          loader=self.whisper_loader, free_mb=lambda: 20000,
                                          sibling_unload=server._evict_text_for_transcription)
            with patch.object(server, "CACHE", cache):
                load_text(self.runtime)
                res = self.transcribe()
        self.assertEqual(res.status_code, 200)
        self.assertFalse(self.runtime.loaded)
        self.assertIs(self.body(res)["evicted_text_model"], True)

    # ---------------------------------------------------------------- POST /models/{id}/unload
    def test_unload_route_releases_vram_and_leaves_the_files(self):
        make_model(self.root, "large-v3-turbo")
        self.make_resident("large-v3-turbo")
        calls = {"n": 0}

        def free_now():
            calls["n"] += 1
            return 7672 if calls["n"] == 1 else 9000                  # 1328 MB handed back

        with patch.object(modelcache, "free_vram_mb", free_now):
            res = server.model_unload("whisper-large-v3-turbo")

        self.assertEqual(res["ok"], True)
        self.assertEqual(res["unloaded"], "large-v3-turbo")
        self.assertIs(res["was_loaded"], True)
        self.assertEqual(res["freed_mb"], 1328)
        self.assertTrue(models.present("large-v3-turbo"))            # files are never touched
        self.assertEqual(self.cache.unloads, [("large-v3-turbo", "requested (POST /models/{id}/unload)")])
        self.assertFalse(next(r for r in res["models"] if r["id"] == "large-v3-turbo")["loaded"])

    def make_resident(self, model_id):
        """Make the patched cache claim `model_id` is resident, with a recording `unload`."""
        self.cache.unloads = []
        self.cache.__dict__["_resident"] = [model_id]
        real_stats = self.cache.stats

        def stats():
            out = real_stats()
            out["loaded_models"] = list(self.cache.__dict__.get("_resident") or [])
            return out

        def resident():
            return list(self.cache.__dict__.get("_resident") or [])

        def unload(mid=None, reason="requested"):
            self.cache.unloads.append((mid, reason))
            self.cache.__dict__["_resident"] = []
            return True

        self.cache.stats = stats
        self.cache.loaded_ids = resident          # P11: `loaded` is any resident model, not VRAM only
        self.cache.is_loaded = lambda mid: mid in resident()
        self.cache.unload = unload
        return self.cache

    def test_unload_when_not_resident_is_200_and_idempotent(self):
        make_model(self.root, "large-v3-turbo")
        res = server.model_unload("large-v3-turbo")
        self.assertEqual(res["unloaded"], "large-v3-turbo")
        self.assertIs(res["was_loaded"], False)
        self.assertEqual(res["freed_mb"], 0)
        server.model_unload("large-v3-turbo")                         # a second click must not fail

    def test_unload_unknown_id_is_404_and_traversal_deletes_nothing(self):
        make_model(self.root, "large-v3-turbo")
        for bad in ("whisper-1", "../../escape", "..", "/etc/passwd", "", "text/qwen"):
            res = server.model_unload(bad)
            self.assertEqual(res.status_code, 404, bad)
            self.assertTrue(json.loads(res.body)["model_not_found"], bad)
        self.assertTrue(models.present("large-v3-turbo"))

    def test_unload_while_the_gpu_transcribes_is_409(self):
        make_model(self.root, "large-v3-turbo")
        with patch.object(server, "MODEL_UNLOAD_WAIT_S", 0.01):
            self.gpu.acquire()                                       # a transcription is running
            try:
                res = server.model_unload("large-v3-turbo")
            finally:
                self.gpu.release()
        self.assertEqual(res.status_code, 409)
        body = json.loads(res.body)
        self.assertIs(body["busy"], True)
        self.assertEqual(body["reason"], "transcribing")

    def test_unload_takes_the_repo_id_like_delete(self):
        make_model(self.root, "large-v3-turbo-ar")
        for value in ("oddadmix/whisper-large-v3-turbo-arabic-dialectal-v2",
                      "oddadmix%2Fwhisper-large-v3-turbo-arabic-dialectal-v2"):
            res = server.model_unload(value)
            self.assertEqual(res["unloaded"], "large-v3-turbo-ar", value)


if __name__ == "__main__":
    unittest.main()
