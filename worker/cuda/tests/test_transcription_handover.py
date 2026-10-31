#!/usr/bin/env python3
"""Tests for the transcription ↔ TTS hand-over (2026-10-30, owner's pipeline).

The owner described the pipeline he wants: voice → STT → LLM answer → TTS → next voice → the previous model is
unloaded → STT loads. The worker owns Whisper and the LFM3 child, so a transcription must take the card back
from its own speech child: when it does not fit, the **idle** TTS child is stopped first, then the clean-up
model (as today), and only then the honest 507. A sentence that is being spoken is never cut off.

    cd worker/cuda
    docker run --rm -v "$PWD:/work" -w /work --entrypoint /usr/src/.venv/bin/python3 \
        whisper-asr-api:local -m unittest discover -s tests -v

No GPU, no llama-server: the TTS runtime is a stub with the same two calls the hand-over makes (`tts_holder`
and the in-flight-guarded `evict_if_idle`), and Whisper's loader is the `test_server` fake.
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
import ttsmodels
from test_server import FakeRequest, FakeWhisper, SMALL, Upload, make_model

MODEL = "large-v3-turbo"
TTS_ID = ttsmodels.DEFAULT_ID
TTS_MB = 3300                       # the child's declared VRAM (`ttsmodels` row), the figure every 507 names
SHORT_MB = 500                      # free VRAM when the child is the thing blocking the transcription


class StubTts:
    """Only what the hand-over touches: who is running, and `evict_if_idle`'s in-flight guard."""

    def __init__(self):
        self.model_id = None
        self.speaking = False
        self.on_stop = None
        self.evict_calls = []

    def loaded_model(self):
        return self.model_id

    def tts_holder(self):
        if self.model_id is None:
            return None
        return {"name": f"tts:{self.model_id}", "mb": TTS_MB}

    def evict_if_idle(self, reason):
        self.evict_calls.append(reason)
        if self.speaking or self.model_id is None:      # the real runtime's `_speak` guard
            return False
        self.model_id = None
        if self.on_stop is not None:
            self.on_stop()
        return True


class StubText:
    """The clean-up model runtime, reduced to what `_evict_text_for_transcription` uses."""

    def __init__(self, model_id="text-qwen2.5-3b-q4", on_unload=None):
        self.model_id = model_id
        self.on_unload = on_unload
        self.evicted_for_transcription = False
        self.evicted_for_transcription_at = None
        self.evictions_for_transcription = 0

    def stats(self):
        return {"model": self.model_id}

    def unload(self, reason):
        if self.model_id is None:
            return False
        self.model_id = None
        if self.on_unload is not None:
            self.on_unload()
        return True


class TtsHandoverTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="whisper-handover-")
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

        self.free = {"mb": 20000}
        self.probes = 0                  # how many times the free-VRAM seam was read
        self.loader_calls = []
        self.tts = StubTts()
        p = patch.object(server, "TTS_RUNTIME", self.tts)
        p.start()
        self.addCleanup(p.stop)
        self.cache = modelcache.ModelCache(
            threading.Lock(), "cuda", "float16", max_loaded=1, idle_unload_min=5.0,
            loader=self.loader, free_mb=self.free_mb,
            sibling_unload=server._evict_siblings_for_transcription,
        )
        p = patch.object(server, "CACHE", self.cache)
        p.start()
        self.addCleanup(p.stop)

    # ---------------------------------------------------------------- helpers
    def free_mb(self):
        self.probes += 1
        return self.free["mb"]

    def loader(self, path):
        self.loader_calls.append(path)
        return FakeWhisper(path)

    def with_child(self, speaking=False, on_stop=None):
        """A running TTS child, as it is left behind by a reply."""
        self.tts.model_id = TTS_ID
        self.tts.speaking = speaking
        self.tts.on_stop = on_stop
        return self.tts

    def transcribe(self):
        async def run():
            return await server.transcribe(
                FakeRequest(), file=Upload(), model=MODEL, language="", prompt="",
                response_format="json", temperature="", task="transcribe",
            )
        return asyncio.run(run())

    @staticmethod
    def body(response):
        return json.loads(response.body)

    # ---------------------------------------------------------------- the hand-over
    def test_a_transcription_that_does_not_fit_stops_the_idle_tts_child(self):
        """The ~3 GB an Arabic reply leaves behind is exactly what blocked the next voice command."""
        make_model(self.root, MODEL)
        self.free["mb"] = SHORT_MB
        self.with_child(on_stop=lambda: self.free.update(mb=SHORT_MB + TTS_MB))

        with self.assertLogs("asr-api", level="INFO") as logs:
            res = self.transcribe()

        self.assertEqual(res.status_code, 200)
        self.assertEqual(self.body(res)["text"], "hello world")
        self.assertIsNone(self.tts.loaded_model())
        self.assertEqual(self.tts.evict_calls, ["a transcription needs the GPU"])
        # one line, naming what was stopped and what it gave back — and no transcript text
        stopped = [r.getMessage() for r in logs.records if "stopped tts:" in r.getMessage()]
        self.assertEqual(len(stopped), 1, stopped)
        self.assertIn(f"freed {TTS_MB} MB", stopped[0])
        self.assertNotIn("hello world", stopped[0])

    def test_a_speaking_tts_child_is_not_stopped_and_the_request_is_507(self):
        make_model(self.root, MODEL)
        self.free["mb"] = SHORT_MB
        self.with_child(speaking=True)

        res = self.transcribe()

        self.assertEqual(res.status_code, 507)
        self.assertEqual(self.body(res)["error"], "vram_insufficient")
        self.assertEqual(self.tts.loaded_model(), TTS_ID)        # a sentence is never cut off
        self.assertTrue(self.tts.evict_calls)
        self.assertEqual(self.loader_calls, [])                  # refused before any load

    def test_a_card_with_room_never_asks_the_tts_runtime_to_stop(self):
        make_model(self.root, MODEL)
        self.free["mb"] = 20000
        self.with_child()

        res = self.transcribe()

        self.assertEqual(res.status_code, 200)
        self.assertEqual(self.tts.evict_calls, [])
        self.assertEqual(self.tts.loaded_model(), TTS_ID)        # still up for the next reply

    def test_the_order_is_tts_child_then_the_idle_text_model(self):
        make_model(self.root, MODEL)
        self.free["mb"] = SHORT_MB
        events = []

        def tts_stopped():
            events.append("tts")
            self.free["mb"] = SHORT_MB + TTS_MB

        self.with_child(on_stop=tts_stopped)
        text = StubText(on_unload=lambda: events.append("text"))
        with patch.object(server, "TEXT_RUNTIME", text):
            res = self.transcribe()

        self.assertEqual(res.status_code, 200)
        self.assertEqual(events, ["tts", "text"])
        self.assertIsNone(text.model_id)

    def test_no_tts_child_means_no_hand_over_and_no_extra_gpu_probe(self):
        make_model(self.root, MODEL)

        res = self.transcribe()

        self.assertEqual(res.status_code, 200)
        self.assertEqual(self.tts.evict_calls, [])
        # the VRAM pre-flight's own read, plus the one "after" read of the first load (learns the CUDA context)
        self.assertEqual(self.probes, 2)


if __name__ == "__main__":
    unittest.main()
