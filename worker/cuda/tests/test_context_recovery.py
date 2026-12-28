#!/usr/bin/env python3
"""Tests for the CUDA-context recovery (2026-10-30): a transcription whose model's context has died is
retried **once** after the model is dropped and loaded again — never a permanent 500, never a retry loop.

    cd worker/cuda
    docker run --rm -v "$PWD:/work" -w /work --entrypoint /usr/src/.venv/bin/python3 \
        whisper-asr-api:local -m unittest discover -s tests -v

The live failure (owner's box, twice on 2026-10-30, with an LM Studio chat model resident) is
`RuntimeError: parallel_for failed: cudaErrorInvalidDevice: invalid device ordinal`, raised from faster-whisper's
`encode` — i.e. while the segment generator is consumed, not from `transcribe()` itself. No GPU and no real
Whisper here: `ModelCache` gets a fake loader, the models are tiny temp files.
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
from test_server import FakeRequest, Info, SMALL, Seg, Upload, make_model
from test_swap import NoReentryLock

MODEL = "large-v3-turbo"
# The exact wording of the live failure, as faster-whisper/ctranslate2 report it.
DEAD_CONTEXT = "parallel_for failed: cudaErrorInvalidDevice: invalid device ordinal"


class FakeWhisper:
    """Stands in for `WhisperModel`; `die_at` says where the dead context surfaces.

    `"consume"` is the real shape (the error comes out of the generator while `_track` pulls segments);
    `"call"` covers an engine that raises from `transcribe()` itself.
    """

    def __init__(self, path, die_at=None):
        self.path = path
        self.die_at = die_at
        self.calls = 0

    def transcribe(self, path, **kwargs):
        self.calls += 1
        if self.die_at == "call":
            raise RuntimeError(DEAD_CONTEXT)
        if self.die_at == "consume":
            return self._dying(), Info()
        if self.die_at == "value":
            raise ValueError("model.bin is corrupt")
        return iter([Seg(0.0, 1.0, " hello world")]), Info()

    def _dying(self):
        raise RuntimeError(DEAD_CONTEXT)
        yield  # pragma: no cover - unreachable: the generator dies before its first segment


class ContextRecoveryTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="whisper-recover-")
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        patches = [
            patch.object(models, "MODELS_ROOT", self.root),
            patch.object(models, "KNOWN", dict(SMALL)),
            patch.object(server, "JOBS_FILE", os.path.join(self.root, "jobs.jsonl")),
            patch.object(server, "DATA_DIR", self.root),
            patch.object(server, "WORKER_TOKEN", ""),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        with server._store_lock:
            server._jobs.clear()
            server._order.clear()
        server._waiting = 0
        # The counter is process state: keep this suite from inheriting another test's count (or leaking one).
        original = server._context_recoveries
        self.addCleanup(setattr, server, "_context_recoveries", original)
        server._context_recoveries = {"count": 0, "model": None, "reason": None, "at": None}

        self.loader_calls = []
        self.models = []
        self.die_at = []                    # one entry per load: what that instance does when transcribed
        self.free = {"mb": 20000}
        self.set_cache()

    # ---------------------------------------------------------------- helpers
    def loader(self, path):
        self.loader_calls.append(path)
        fake = FakeWhisper(path, die_at=self.die_at.pop(0) if self.die_at else None)
        self.models.append(fake)
        return fake

    def set_cache(self, lock=None):
        cache = modelcache.ModelCache(
            lock or threading.Lock(), "cuda", "float16", max_loaded=1, idle_unload_min=5.0,
            loader=self.loader, free_mb=lambda: self.free["mb"],
        )
        p = patch.object(server, "CACHE", cache)
        p.start()
        self.addCleanup(p.stop)
        return cache

    def transcribe(self, model=MODEL):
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
    def test_a_dead_context_is_dropped_reloaded_and_retried_once(self):
        make_model(self.root, MODEL)
        self.die_at = ["consume"]

        res = self.transcribe()

        self.assertEqual(res.status_code, 200)
        self.assertEqual(self.body(res)["text"], "hello world")
        # the dead instance + exactly one fresh one, and each was transcribed once
        self.assertEqual(len(self.loader_calls), 2)
        self.assertEqual([m.calls for m in self.models], [1, 1])
        # the reload went through the normal path, so the card's bookkeeping is the real thing
        self.assertEqual(server.CACHE.stats()["loaded_models"], [MODEL])
        self.assertIsInstance(server.CACHE.last_load_ms(MODEL), int)
        self.assertIs(server.CACHE._cache[MODEL], self.models[1])

    def test_the_recovery_is_published_in_health(self):
        make_model(self.root, MODEL)
        self.die_at = ["consume"]

        self.transcribe()

        block = server.health()["context_recovery"]
        self.assertEqual(block["count"], 1)
        self.assertEqual(block["model"], MODEL)
        self.assertIn("cudaErrorInvalidDevice", block["reason"])
        self.assertIsNotNone(block["at"])

    def test_the_reloaded_model_serves_the_next_request_without_another_load(self):
        make_model(self.root, MODEL)
        self.die_at = ["consume"]
        self.assertEqual(self.transcribe().status_code, 200)

        res = self.transcribe()

        self.assertEqual(res.status_code, 200)
        self.assertEqual(len(self.loader_calls), 2)          # no reload on a healthy context
        self.assertEqual(server._context_recoveries["count"], 1)

    def test_a_persistent_dead_context_is_the_same_500_with_one_retry(self):
        make_model(self.root, MODEL)
        self.die_at = ["consume", "consume"]

        res = self.transcribe()

        self.assertEqual(res.status_code, 500)
        self.assertEqual(len(self.loader_calls), 2)          # one reload, never a loop
        self.assertEqual([m.calls for m in self.models], [1, 1])
        self.assertEqual(server._waiting, 0)                 # the GPU queue counter is released
        self.assertEqual(server.CACHE.stats()["loaded_models"], [MODEL])
        self.assertEqual(server._context_recoveries["count"], 1)
        job = next(iter(server._jobs.values()))
        self.assertEqual(job["status"], "failed")

    def test_a_genuine_vram_refusal_is_still_507_and_never_retried(self):
        make_model(self.root, "large-v3-turbo-ar")
        self.free["mb"] = 500                                # 900 MB needed, nothing to evict

        res = self.transcribe(model="large-v3-turbo-ar")

        self.assertEqual(res.status_code, 507)
        self.assertEqual(self.body(res)["error"], "vram_insufficient")
        self.assertEqual(self.loader_calls, [])              # refused before any load
        self.assertEqual(server._context_recoveries["count"], 0)

    def test_an_ordinary_error_is_not_swallowed_and_not_retried(self):
        make_model(self.root, MODEL)
        self.die_at = ["value"]

        res = self.transcribe()

        self.assertEqual(res.status_code, 500)
        self.assertEqual(len(self.loader_calls), 1)
        self.assertEqual([m.calls for m in self.models], [1])
        self.assertEqual(server._context_recoveries["count"], 0)

    def test_a_model_this_process_did_not_load_is_never_touched(self):
        make_model(self.root, MODEL)
        cache = server.CACHE
        self.assertFalse(cache.is_loaded(MODEL))

        with patch.object(server, "log") as log:
            recovered = server._recover_dead_context(MODEL, DEAD_CONTEXT, False)

        self.assertIsNone(recovered)
        log.warning.assert_not_called()
        self.assertEqual(self.loader_calls, [])
        self.assertEqual(server._context_recoveries["count"], 0)

    def test_the_reload_takes_the_gpu_lock_once_and_gives_it_back(self):
        """A non-re-entrant lock: re-acquiring it inside the recovery would raise instead of deadlocking."""
        make_model(self.root, MODEL)
        lock = NoReentryLock()
        self.set_cache(lock=lock)
        self.die_at = ["consume"]

        with patch.object(server, "_model_lock", lock):
            res = self.transcribe()

        self.assertEqual(res.status_code, 200)
        self.assertEqual(len(self.loader_calls), 2)
        self.assertFalse(lock._lock.locked())


if __name__ == "__main__":
    unittest.main()
