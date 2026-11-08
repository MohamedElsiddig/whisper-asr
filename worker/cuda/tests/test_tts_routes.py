#!/usr/bin/env python3
"""Tests for the TTS routes (stage MT, B3): speak, load/unload, VRAM, downloads, delete, /health, privacy.

    cd worker/cuda
    docker run --rm -v "$PWD:/work" -w /work --entrypoint /usr/src/.venv/bin/python3 \
        whisper-asr-api:local -m unittest discover -s tests -v

The child is the real supervisor (`llamaserver.LlamaServer`) running `tests/fake_llama_server.py` behind a shell
launcher on a free loopback port; the GPU, Whisper and the text model are the `/text/*` suite's fakes. The TTS
weights are sparse files at their pinned sizes; downloads use a fake transport. No network, no GPU.
"""
import asyncio
import hashlib
import json
import os
import shutil
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from fastapi.responses import StreamingResponse

import llamaserver
import modelcache
import server
import textdownloader
import ttsmodels
import ttsruntime
from fake_llama_server import pcm_for
from test_textdownload import FakeTransport, wait_for
from test_textgenerate import MODEL as TEXT_MODEL
from test_textgenerate import TextModelTestBase
from ttsfixtures import Capture, free_port, install, make_launcher

TTS_ID = ttsmodels.DEFAULT_ID
SENTINEL = "SENTINEL-tts-input-must-never-be-logged-41c9"
OLD_HEALTH_KEYS = {"status", "backend", "model", "device", "compute_type", "loaded", "models", "loaded_models",
                   "max_loaded", "idle_unload_min", "models_root", "download", "vram_free_mb", "text_model",
                   "context_recovery"}


class TtsRouteTestBase(TextModelTestBase):
    """The `/text/*` fixture (fake GPU lock, cache, text runtime, card) plus a TTS runtime on the fake child."""

    def setUp(self):
        super().setUp()
        self.tts_root = tempfile.mkdtemp(prefix="tts-models-")
        self.addCleanup(shutil.rmtree, self.tts_root, ignore_errors=True)
        self.bin_dir = tempfile.mkdtemp(prefix="tts-bin-")
        self.addCleanup(shutil.rmtree, self.bin_dir, ignore_errors=True)
        self.binary = make_launcher(self.bin_dir)
        self.port = free_port()
        self.req_log = os.path.join(self.bin_dir, "requests.jsonl")
        self.env = {"TTS_MODELS_DIR": self.tts_root, "FAKE_LLAMA_LOADING_S": "0.1",
                    "FAKE_LLAMA_LOG": self.req_log, "FAKE_LLAMA_MODE": ""}
        p = patch.dict(os.environ, self.env)
        p.start()
        self.addCleanup(p.stop)
        # The fake child is configured through FAKE_LLAMA_* in the worker's environment; production children
        # inherit only the allowlist, so the tests widen it for these knobs alone.
        p = patch.object(llamaserver, "_ENV_ALLOW_PREFIXES", llamaserver._ENV_ALLOW_PREFIXES + ("FAKE_LLAMA_",))
        p.start()
        self.addCleanup(p.stop)
        self.tts = self.make_runtime()
        self.tts_download = textdownloader.TextDownloader(FakeTransport({}), card_total=lambda: self.card,
                                                          registry=ttsmodels, kind="tts")
        for p in (patch.object(server, "TTS_RUNTIME", self.tts),
                  patch.object(server, "TTS_DOWNLOAD", self.tts_download)):
            p.start()
            self.addCleanup(p.stop)

    def make_runtime(self, binary=None, ready_timeout_s=10.0, wait_s=2.0):
        tts = ttsruntime.TtsRuntime(
            self.gpu, idle_unload_min=30, binary=binary or self.binary, port=self.port,
            free_mb=lambda: modelcache.free_vram_mb(), evict_text=lambda: server._evict_text_for_tts(),
            # 2026-10-30: the runtime is wired to the worker's Whisper eviction exactly as production is
            evict_speech=lambda: server._evict_whisper_for_tts(),
            holders=lambda: server._text_holders(), ready_timeout_s=ready_timeout_s, wait_s=wait_s,
            server_factory=None,
        )
        # no real backoff sleeps in tests
        tts._factory = lambda model_id: llamaserver.LlamaServer(
            tts.binary, tts._args(model_id), tts.port, name="tts llama-server",
            ready_timeout_s=tts.ready_timeout_s, backoff_s=(0, 0, 0), history=tts._history)
        self.addCleanup(tts.shutdown)
        return tts

    # ---------------------------------------------------------------- helpers
    def speak(self, body, read=True):
        async def go():
            res = await server.tts_speak(body)
            if isinstance(res, StreamingResponse):
                data = bytearray()
                if read:
                    async for chunk in res.body_iterator:
                        data.extend(chunk)
                return res.status_code, dict(res.headers), bytes(data)
            return res.status_code, json.loads(res.body), None
        return asyncio.run(go())

    @staticmethod
    def unpack(res):
        if hasattr(res, "body"):
            return res.status_code, json.loads(res.body)
        return 200, res

    def requests_seen(self):
        try:
            with open(self.req_log, encoding="utf-8") as fh:
                return [json.loads(line) for line in fh]
        except FileNotFoundError:
            return []

    def body(self, text="Hello there.", voice="female", lang="en", seed=7, **extra):
        return dict(text=text, voice=voice, lang=lang, seed=seed, **extra)


class SpeakTest(TtsRouteTestBase):
    def test_speak_auto_loads_and_streams_pcm_without_the_wav_header(self):
        install()
        self.assertIsNone(self.tts.loaded_model())
        status, headers, pcm = self.speak(self.body(text="مرحبا بك", voice="male", lang="ar", seed=424242))
        self.assertEqual(status, 200)
        self.assertEqual(headers["x-sample-rate"], "24000")
        self.assertEqual(headers["content-type"], "application/octet-stream")
        self.assertEqual(pcm, pcm_for("مرحبا بك", "male", "ar", 424242))   # header stripped, bytes intact
        self.assertNotIn(b"RIFF", pcm[:64])
        self.assertEqual(len(pcm) % 2, 0)
        self.assertEqual(self.tts.loaded_model(), TTS_ID)                  # auto-loaded
        seen = self.requests_seen()
        self.assertEqual(seen[-1], {"voice": "male", "lang": "ar", "seed": 424242, "chars": 8, "stream": True,
                                    "format": "wav"})
        # a second sentence reuses the running child
        pid = self.tts._server.pid()
        self.assertEqual(self.speak(self.body())[0], 200)
        self.assertEqual(self.tts._server.pid(), pid)

    def test_the_seed_defaults_to_the_measured_one(self):
        install()
        self.assertEqual(self.speak(self.body(seed=None))[0], 200)
        self.assertEqual(self.requests_seen()[-1]["seed"], ttsruntime.DEFAULT_SEED)

    def test_unknown_voice_and_lang_are_422_before_any_child_starts(self):
        install()
        for body, code in ((self.body(voice="robot"), "unknown_voice"), (self.body(lang="fr"), "unknown_lang"),
                           (self.body(text="   "), "empty_text"), (self.body(seed=-1), "invalid_seed"),
                           (self.body(seed=True), "invalid_seed")):
            status, payload, _ = self.speak(body)
            self.assertEqual((status, payload["error"]), (422, code), body)
        self.assertEqual(self.tts.stats()["state"], "stopped")
        self.assertEqual(self.requests_seen(), [])

    def test_over_600_characters_is_413(self):
        install()
        status, payload, _ = self.speak(self.body(text="a" * 601))
        self.assertEqual((status, payload["error"]), (413, "text_too_long"))
        self.assertEqual(self.speak(self.body(text="a" * 600))[0], 200)

    def test_unknown_model_and_bad_body(self):
        self.assertEqual(self.speak(self.body(model_id="lfm3-audio-2b-q4"))[0], 400)
        async def bad():
            return await server.tts_speak(["not", "a", "dict"])
        self.assertEqual(asyncio.run(bad()).status_code, 400)

    def test_missing_weights_is_409_model_missing(self):
        status, payload, _ = self.speak(self.body())
        self.assertEqual((status, payload["error"]), (409, "model_missing"))

    def test_no_binary_is_503_not_supported_everywhere(self):
        install()
        tts = self.make_runtime(binary=os.path.join(self.bin_dir, "absent"))
        with patch.object(server, "TTS_RUNTIME", tts):
            status, payload, _ = self.speak(self.body())
            self.assertEqual((status, payload["error"]), (503, "not_supported"))
            self.assertEqual(self.unpack(server.tts_load({}))[0], 503)
            models = server.tts_models()
            self.assertFalse(models["supported"])
            self.assertIn("llama-server", models["reason"])
            self.assertEqual(models["runtime"]["state"], "not_supported")
            self.assertFalse(server.health()["tts"]["supported"])

    def test_a_child_that_cannot_start_is_502_and_a_slow_one_504(self):
        install()
        with patch.dict(os.environ, {"FAKE_LLAMA_MODE": "exit_on_start"}):
            status, payload, _ = self.speak(self.body())
        self.assertEqual((status, payload["error"]), (502, "child_failed"))
        tts = self.make_runtime(ready_timeout_s=0.8)
        with patch.object(server, "TTS_RUNTIME", tts), patch.dict(os.environ, {"FAKE_LLAMA_MODE": "never_ready"}):
            status, payload = self.unpack(server.tts_load({}))
        self.assertEqual((status, payload["error"]), (504, "timeout"))

    def test_a_wrong_sample_rate_is_502(self):
        install()
        with patch.dict(os.environ, {"FAKE_LLAMA_RATE": "16000"}):
            status, payload, _ = self.speak(self.body())
        self.assertEqual((status, payload["error"]), (502, "child_failed"))
        self.assertIn("16000", payload["message"])
        self.assertEqual(self.speak(self.body())[0], 502)    # the slot was released: a stuck one would be 409

    def test_a_crashed_child_is_restarted_on_the_next_call(self):
        install()
        with patch.dict(os.environ, {"FAKE_LLAMA_MODE": "crash_after_tts"}):
            self.assertEqual(self.speak(self.body())[0], 200)
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline and self.tts._server.running():
                time.sleep(0.02)
            self.assertEqual(self.speak(self.body())[0], 200)
        self.assertEqual(self.tts.stats()["restarts"], 1)
        self.assertEqual(server.tts_models()["runtime"]["restarts"], 1)

    def test_closing_the_stream_early_releases_the_slot(self):
        install()

        async def go():
            res = await server.tts_speak(self.body(text="x" * 300))
            async for _chunk in res.body_iterator:
                break                                         # the client went away after one chunk
            await res.body_iterator.aclose()
        asyncio.run(go())
        self.assertTrue(self.tts._speak.acquire(timeout=1))
        self.tts._speak.release()
        self.assertEqual(self.speak(self.body())[0], 200)

    def test_the_input_text_is_never_logged(self):
        install()
        with Capture() as cap, patch.dict(os.environ, {"FAKE_LLAMA_ECHO": "1"}):
            self.assertEqual(self.speak(self.body(text=SENTINEL))[0], 200)
            self.assertEqual(self.speak(self.body(text=SENTINEL, voice="robot"))[0], 422)
            self.assertEqual(self.speak(self.body(text=SENTINEL * 40))[0], 413)
            with patch.dict(os.environ, {"FAKE_LLAMA_RATE": "8000"}):
                self.tts.unload()
                self.assertEqual(self.speak(self.body(text=SENTINEL))[0], 502)
            time.sleep(0.2)                                   # let the drain read the echo line
        self.assertGreater(len(cap.lines), 0)
        self.assertNotIn(SENTINEL, cap.text())
        self.assertNotIn(SENTINEL[:20], cap.text())
        self.assertEqual(self.tts._server.startup_lines() if self.tts._server else [], [])


class VramTest(TtsRouteTestBase):
    def load_text_model(self):
        self.install(TEXT_MODEL)
        self.runtime.load(TEXT_MODEL)
        self.assertTrue(self.runtime.loaded)

    def test_short_vram_evicts_the_idle_text_model_first(self):
        self.load_text_model()
        install()
        self.cache.loaded_models = ["large-v3-turbo"]
        with patch.object(modelcache, "free_vram_mb", lambda: 2000 if self.runtime.loaded else 6000):
            status, payload = self.unpack(server.tts_load({}))
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload["evicted_text_model"])
        self.assertFalse(self.runtime.loaded)                      # the text model stepped aside
        self.assertEqual(self.cache.loaded_models, ["large-v3-turbo"])   # Whisper untouched
        self.assertEqual(self.cache.unloads, [])
        self.assertFalse(self.runtime.evicted_for_transcription)   # not reported as a transcription's eviction

    def test_still_short_after_evicting_whisper_is_507(self):
        """2026-10-30: Whisper **is** evicted for a spoken reply now (the owner's pipeline); the 507 only stays
        for a card that has nothing left to give, and it names the honest numbers."""
        install()
        self.cache.loaded_models = ["large-v3"]
        self.free_mb = 2500
        status, payload, _ = self.speak(self.body())
        self.assertEqual(status, 507)
        self.assertEqual((payload["error"], payload["need_mb"], payload["free_mb"]),
                         ("vram_insufficient", 3600, 2500))
        self.assertEqual(self.cache.loaded_models, [])             # Whisper gave its room back
        self.assertEqual([call[0] for call in self.cache.unloads], ["large-v3"])
        self.assertIsNone(self.tts._server)                        # nothing was started

    def test_the_gpu_lock_is_free_while_speaking(self):
        install()
        self.assertEqual(self.unpack(server.tts_load({}))[0], 200)

        async def go():
            res = await server.tts_speak(self.body(text="y" * 300))
            got_gpu = None
            async for _chunk in res.body_iterator:
                if got_gpu is None:
                    got_gpu = self.gpu.acquire(timeout=0.5)        # a transcription could start now
                    if got_gpu:
                        self.gpu.release()
            return got_gpu
        self.assertTrue(asyncio.run(go()))

    def test_the_sibling_chain_drops_text_then_an_idle_tts_child(self):
        self.load_text_model()
        install()
        self.free_mb = 8000
        self.assertEqual(self.unpack(server.tts_load({}))[0], 200)
        self.runtime.load(TEXT_MODEL)
        self.assertTrue(server._evict_siblings_for_transcription())
        self.assertFalse(self.runtime.loaded)
        self.assertEqual(self.tts.loaded_model(), TTS_ID)          # text first, TTS still up
        self.assertTrue(server._evict_siblings_for_transcription())
        self.assertIsNone(self.tts.loaded_model())
        self.assertFalse(server._evict_siblings_for_transcription())

    def test_a_speaking_tts_child_is_not_evicted(self):
        install()
        self.assertEqual(self.unpack(server.tts_load({}))[0], 200)
        with self.tts.hold(1):
            self.assertFalse(server._evict_siblings_for_transcription())
        self.assertEqual(self.tts.loaded_model(), TTS_ID)

    def test_the_preflight_walks_the_chain(self):
        """ModelCache asks the chain again while it frees something: text model, then the idle TTS child."""
        self.load_text_model()
        install()
        self.free_mb = 8000
        self.assertEqual(self.unpack(server.tts_load({}))[0], 200)
        self.runtime.load(TEXT_MODEL)
        free = {"mb": 500}

        def sibling():
            freed = server._evict_siblings_for_transcription()
            if freed:
                free["mb"] += 2000
            return freed

        cache = modelcache.ModelCache(self.gpu, "cuda", "float16", loader=lambda path: object(),
                                      free_mb=lambda: free["mb"], sibling_unload=sibling)
        with self.gpu:
            cache._ensure_free(4000, keep="large-v3")
        self.assertFalse(self.runtime.loaded)
        self.assertIsNone(self.tts.loaded_model())

    def test_idle_unload(self):
        install()
        self.assertEqual(self.unpack(server.tts_load({}))[0], 200)
        self.assertFalse(self.tts.maybe_idle_unload())             # 30 min not reached
        self.tts.idle_unload_min = 0.001                           # 60 ms
        time.sleep(0.1)
        self.assertTrue(self.tts.maybe_idle_unload())
        self.assertIsNone(self.tts.loaded_model())
        self.assertEqual(server.tts_models()["runtime"]["state"], "stopped")


class TextVersusTtsTest(TtsRouteTestBase):
    """W1: the clean-up model may push an *idle* TTS child out; a speaking one is named in the 507 instead."""

    def setUp(self):
        super().setUp()
        self.install(TEXT_MODEL)
        install()
        self.assertEqual(self.unpack(server.tts_load({}))[0], 200)
        # The card only has room for the clean-up model once the TTS child is gone.
        p = patch.object(modelcache, "free_vram_mb", lambda: 1000 if self.tts.loaded_model() else 8000)
        p.start()
        self.addCleanup(p.stop)

    def test_an_idle_tts_child_yields_to_the_text_model(self):
        status, body = self.call({"system": "fix this", "user": "hello wrold"})
        self.assertEqual(status, 200, body)
        self.assertIsNone(self.tts.loaded_model())
        self.assertTrue(self.runtime.loaded)

    def test_a_speaking_tts_child_is_not_cut_off_and_is_named(self):
        with self.tts.hold(1):                                    # a sentence is being spoken
            status, body = self.call({"system": "fix this", "user": "hello wrold"})
        self.assertEqual(status, 507, body)
        self.assertEqual(self.tts.loaded_model(), TTS_ID)
        self.assertIn({"name": f"tts:{TTS_ID}", "mb": ttsmodels.get(TTS_ID).vram_mb}, body["holders"])
        self.assertIn("the TTS model holds 3.2 GB", body["message"])
        self.assertIn("Whisper holds 1.5 GB", body["message"])    # both named, not Whisper alone

    def test_the_tts_child_is_in_whisper_s_own_507(self):
        cache = modelcache.ModelCache(self.gpu, "cuda", "float16", loader=lambda path: object(),
                                      free_mb=lambda: 500, extra_holders=server._tts_holders)
        with self.gpu, self.assertRaises(modelcache.VRAMInsufficient) as ctx:
            cache._ensure_free(4000, keep="large-v3")
        self.assertIn(f"tts:{TTS_ID}", [h["name"] for h in ctx.exception.holders])

    def test_holders_drop_the_tts_child_once_it_stops(self):
        self.assertIn(f"tts:{TTS_ID}", [h["name"] for h in server._text_holders()])
        self.tts.unload()
        self.assertNotIn(f"tts:{TTS_ID}", [h["name"] for h in server._text_holders()])


class RestartAndFailureTest(TtsRouteTestBase):
    def factory_with(self, tts, **kw):
        tts._factory = lambda model_id: llamaserver.LlamaServer(
            tts.binary, tts._args(model_id), tts.port, name="tts llama-server",
            ready_timeout_s=tts.ready_timeout_s, history=tts._history, **kw)

    def test_the_restart_backoff_is_slept_without_the_gpu_lock(self):
        install()
        slept = []
        self.factory_with(self.tts, backoff_s=(0.01, 0.01, 0.01),
                          sleep=lambda d: slept.append((d, self.gpu.locked())))
        self.assertEqual(self.unpack(server.tts_load({}))[0], 200)
        os.kill(self.tts._server.pid(), 9)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and self.tts._server.running():
            time.sleep(0.02)
        self.assertEqual(self.speak(self.body())[0], 200)
        self.assertEqual(slept, [(0.01, False)])                  # slept once, and not holding the GPU

    def test_shutdown_aborts_a_load_in_its_ready_wait_and_frees_the_gpu(self):
        install()
        tts = self.make_runtime(ready_timeout_s=60.0)
        out = {}
        with patch.object(server, "TTS_RUNTIME", tts), patch.dict(os.environ, {"FAKE_LLAMA_MODE": "never_ready"}):
            t = threading.Thread(target=lambda: out.update(r=self.unpack(server.tts_load({}))))
            t.start()
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline and (tts._server is None or tts._server.pid() is None):
                time.sleep(0.02)
            self.assertTrue(self.gpu.locked())                    # the ready wait holds the GPU lock ...
            t0 = time.monotonic()
            tts.shutdown()
            t.join(5)
        self.assertLess(time.monotonic() - t0, 3)                 # ... until shutdown aborts it
        self.assertEqual(out["r"][0], 502)
        self.assertFalse(self.gpu.locked())
        self.assertEqual(self.unpack(server.tts_load({}))[0], 200)   # a different runtime: unaffected
        with patch.object(server, "TTS_RUNTIME", tts):
            self.assertEqual(self.unpack(server.tts_load({}))[0], 502)   # no new child after shutdown

    def test_a_failed_load_stays_failed_across_idle_unload_until_the_owner_unloads(self):
        install()
        with patch.dict(os.environ, {"FAKE_LLAMA_MODE": "exit_on_start"}):
            status, payload = self.unpack(server.tts_load({}))
            self.assertEqual(status, 502, payload)
            self.assertFalse(self.tts.maybe_idle_unload())        # stamped at creation: not "idle since 1970"
            self.assertIn("fake failure", server.tts_models()["runtime"]["reason"])
            for _ in range(3):
                self.assertEqual(self.unpack(server.tts_load({}))[0], 502)
        runtime = server.tts_models()["runtime"]
        self.assertEqual(runtime["state"], "failed")
        # The idle reaper replaces the supervisor; the failure and the spent budget survive it.
        self.tts.idle_unload_min = 0.0001
        time.sleep(0.05)
        self.tts.maybe_idle_unload()
        self.assertIsNone(self.tts._server)
        runtime = server.tts_models()["runtime"]
        self.assertEqual(runtime["state"], "failed")
        self.assertIn("exited with code 3", runtime["reason"])
        status, payload = self.unpack(server.tts_load({}))         # the fake would start now, but the budget
        self.assertEqual((status, payload["error"]), (502, "child_failed"))   # is spent: nothing is spawned
        self.assertIsNone(self.tts._server)
        self.assertEqual(server.health()["tts"]["state"], "failed")
        # Only the owner's explicit unload clears it.
        self.assertEqual(self.unpack(server.tts_unload())[0], 200)
        self.assertEqual(server.tts_models()["runtime"]["state"], "stopped")
        self.tts.idle_unload_min = 30
        self.assertEqual(self.unpack(server.tts_load({}))[0], 200)

    def test_a_child_that_dies_inside_the_wav_header_is_502(self):
        install()
        self.assertEqual(self.unpack(server.tts_load({}))[0], 200)

        class Conn:
            sock = None

            def close(self):
                pass

        class Resp:
            def read(self, n=-1):
                raise ConnectionResetError("reset by peer")

        with patch.object(self.tts, "_post", lambda payload: (Conn(), Resp())):
            status, payload, _ = self.speak(self.body())
        self.assertEqual((status, payload["error"]), (502, "child_failed"))
        self.assertEqual(self.speak(self.body())[0], 200)         # the slot was released

    def test_a_lone_surrogate_is_422_before_anything_starts(self):
        install()
        status, payload, _ = self.speak(self.body(text="bad \ud800 text"))
        self.assertEqual((status, payload["error"]), (422, "invalid_text"))
        self.assertIsNone(self.tts._server)

    def test_the_evicted_header_is_per_request(self):
        self.install(TEXT_MODEL)
        self.runtime.load(TEXT_MODEL)
        install()
        with patch.object(modelcache, "free_vram_mb", lambda: 2000 if self.runtime.loaded else 6000):
            status, headers, _ = self.speak(self.body())
            self.assertEqual((status, headers["x-evicted-text-model"]), (200, "1"))
            status, headers, _ = self.speak(self.body())
            self.assertEqual((status, headers["x-evicted-text-model"]), (200, "0"))


class TtsAuthTest(TtsRouteTestBase):
    TOKEN = "s3cret-token-0123456789"

    async def request(self, method, path, headers=None, body=b""):
        status = {}

        async def receive():
            return {"type": "http.request", "body": body, "more_body": False}

        async def send(message):
            if message["type"] == "http.response.start":
                status["code"] = message["status"]

        scope = {"type": "http", "asgi": {"version": "3.0", "spec_version": "2.3"}, "http_version": "1.1",
                 "method": method, "scheme": "http", "path": path, "raw_path": path.encode(), "query_string": b"",
                 "root_path": "", "client": ("127.0.0.1", 4242), "server": ("worker", 9000), "app": server.app,
                 "headers": [(b"host", b"worker"), (b"content-type", b"application/json")]
                 + [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()]}
        await server.app(scope, receive, send)
        return status.get("code")

    def test_every_tts_route_is_401_without_the_token(self):
        install()
        routes = [("GET", "/tts/models"), ("POST", "/tts/download"), ("POST", "/tts/download/cancel"),
                  ("DELETE", "/tts/model"), ("POST", "/tts/load"), ("POST", "/tts/unload"), ("POST", "/tts/speak")]
        paths = server.app.openapi()["paths"]
        self.assertEqual({(m.upper(), p) for p, ops in paths.items() if p.startswith("/tts") for m in ops},
                         set(routes))                               # a new /tts route must be added here
        body = json.dumps(self.body()).encode()
        with patch.object(server, "WORKER_TOKEN", self.TOKEN):
            for method, path in routes:
                for headers in (None, {"X-Worker-Token": "wrong"}, {"Authorization": "Bearer wrong"}):
                    self.assertEqual(asyncio.run(self.request(method, path, headers, body)), 401,
                                     f"{method} {path} {headers}")
            self.assertIsNone(self.tts._server)                     # nothing was started by a refused call
            self.assertEqual(asyncio.run(self.request("GET", "/tts/models", {"X-Worker-Token": self.TOKEN})), 200)


class LifecycleTest(TtsRouteTestBase):
    def test_load_unload(self):
        status, payload = self.unpack(server.tts_load({}))
        self.assertEqual((status, payload["error"]), (404, "model_missing"))
        self.assertEqual(self.unpack(server.tts_load({"model_id": "nope"}))[0], 400)
        install()
        status, payload = self.unpack(server.tts_load({"model_id": TTS_ID}))
        self.assertEqual(status, 200)
        self.assertEqual(payload["runtime"]["state"], "ready")
        self.assertTrue(server.tts_models()["models"][0]["loaded"])
        self.assertEqual(self.unpack(server.tts_unload()), (200, {"ok": True, "loaded": False, "was_loaded": True}))
        self.assertEqual(self.unpack(server.tts_unload())[1]["was_loaded"], False)

    def test_the_child_gets_the_pinned_arguments(self):
        install()
        args = self.tts._args(TTS_ID)
        self.assertEqual(args[:4], ["-m", str(ttsmodels.model_path(TTS_ID)), "-mm", str(ttsmodels.mmproj_path(TTS_ID))])
        self.assertEqual(args[4:], ["-c", "8192", "-ngl", "999", "-np", "1", "--host", "127.0.0.1",
                                    "--port", str(self.port), "--no-webui"])

    def test_delete_loaded_is_409_unless_unload(self):
        install()
        self.assertEqual(self.unpack(server.tts_load({}))[0], 200)
        status, payload = self.unpack(server.tts_model_delete(unload="", body={"model_id": TTS_ID}))
        self.assertEqual((status, payload["error"]), (409, "loaded"))
        self.assertTrue(ttsmodels.installed(TTS_ID))
        status, payload = self.unpack(server.tts_model_delete(unload="1", body={"model_id": TTS_ID}))
        self.assertEqual(status, 200, payload)
        self.assertFalse(ttsmodels.installed(TTS_ID))
        self.assertIsNone(self.tts.loaded_model())
        status, payload = self.unpack(server.tts_model_delete(unload="", body={"model_id": TTS_ID}))
        self.assertEqual((status, payload["error"]), (404, "not_found"))
        # `unload` in the body works too
        install()
        self.assertEqual(self.unpack(server.tts_load({}))[0], 200)
        self.assertEqual(self.unpack(server.tts_model_delete(unload="", body={"unload": True}))[0], 200)

    def test_delete_while_speaking_is_409_busy(self):
        install()
        with patch.object(server, "TTS_HOLD_WAIT_S", 0.1):
            with self.tts.hold(1):
                result = {}
                t = threading.Thread(target=lambda: result.update(
                    r=self.unpack(server.tts_model_delete(unload="1", body={}))))
                t.start()
                t.join(5)
        self.assertEqual(result["r"][0], 409)
        self.assertEqual(result["r"][1]["error"], "busy")
        self.assertTrue(ttsmodels.installed(TTS_ID))


class DownloadRouteTest(TtsRouteTestBase):
    DATA_A = b"GGUF" + bytes(range(256)) * 3
    DATA_B = b"GGUF" + bytes(range(128)) * 5

    def setUp(self):
        super().setUp()
        self.fake = ttsmodels.TtsModel(
            id="tts-fake", label="fake tts", repo="acme/fake-tts", revision="a" * 40,
            files=(("m.gguf", len(self.DATA_A), hashlib.sha256(self.DATA_A).hexdigest()),
                   ("mmproj-m.gguf", len(self.DATA_B), hashlib.sha256(self.DATA_B).hexdigest())),
            vram_mb=100, min_total_mb=6000, licence="other")
        p = patch.object(ttsmodels, "MODELS", {"tts-fake": self.fake})
        p.start()
        self.addCleanup(p.stop)

    def use(self, files, card=8188, delay=0.0):
        self.tts_download = textdownloader.TextDownloader(FakeTransport(files, delay=delay), card_total=lambda: card,
                                                          registry=ttsmodels, kind="tts")
        p = patch.object(server, "TTS_DOWNLOAD", self.tts_download)
        p.start()
        self.addCleanup(p.stop)

    def test_download_verifies_then_reports_installed(self):
        self.use({"m.gguf": self.DATA_A, "mmproj-m.gguf": self.DATA_B})
        status, payload = self.unpack(server.tts_download({"model_id": "tts-fake"}))
        self.assertEqual(status, 202)
        self.assertEqual(payload["download"]["total"], len(self.DATA_A) + len(self.DATA_B))
        self.assertTrue(wait_for(lambda: server.tts_models()["download"]["status"] == "done"))
        row = server.tts_models()["models"][0]
        self.assertTrue(row["installed"] and row["checksum_checked"])
        self.assertEqual(row["revision"], "a" * 40)
        self.assertEqual(self.unpack(server.tts_download({"model_id": "tts-fake"}))[0], 200)   # already there

    def test_sha_mismatch_fails_and_installs_nothing(self):
        bad = bytearray(self.DATA_A)
        bad[5] ^= 1
        self.use({"m.gguf": bytes(bad), "mmproj-m.gguf": self.DATA_B})
        self.assertEqual(self.unpack(server.tts_download({"model_id": "tts-fake"}))[0], 202)
        self.assertTrue(wait_for(lambda: server.tts_models()["download"]["status"] == "failed"))
        self.assertIn("checksum", server.tts_models()["download"]["error"])
        self.assertFalse(server.tts_models()["models"][0]["installed"])

    def test_unknown_refused_busy_and_cancel(self):
        self.use({"m.gguf": self.DATA_A, "mmproj-m.gguf": self.DATA_B}, delay=0.05)
        self.assertEqual(self.unpack(server.tts_download({"model_id": "nope"}))[0], 400)
        self.assertEqual(self.unpack(server.tts_download(["x"]))[0], 400)
        self.assertEqual(self.unpack(server.tts_download_cancel())[0], 409)          # nothing running
        self.assertEqual(self.unpack(server.tts_download({"model_id": "tts-fake"}))[0], 202)
        status, payload = self.unpack(server.tts_download({"model_id": "tts-fake"}))
        self.assertEqual((status, payload["error"]), (409, "busy"))
        status, payload = self.unpack(server.tts_model_delete(unload="", body={"model_id": "tts-fake"}))
        self.assertEqual((status, payload["error"]), (409, "downloading"))
        status, payload = self.unpack(server.tts_download_cancel())
        self.assertEqual((status, payload["download"]["status"]), (200, "cancelled"))
        self.use({}, card=4096)
        status, payload = self.unpack(server.tts_download({"model_id": "tts-fake"}))
        self.assertEqual((status, payload["error"]), (409, "refused"))


class NoAutoDownloadTest(TtsRouteTestBase):
    """Owner rule (30 Oct): a TTS model is downloaded only on `POST /tts/download`. Startup, `/health`,
    `/api/system`, `GET /tts/models`, `/tts/load`, `/tts/unload` and `/tts/speak` (English and Arabic, DR-1) on a
    worker without the weights answer `model_missing` and never fetch anything."""

    def setUp(self):
        super().setUp()
        self.transport = FakeTransport({})
        self.tts_download = textdownloader.TextDownloader(self.transport, card_total=lambda: self.card,
                                                          registry=ttsmodels, kind="tts")
        p = patch.object(server, "TTS_DOWNLOAD", self.tts_download)
        p.start()
        self.addCleanup(p.stop)
        self.starts = []
        real = self.tts_download.start

        def watch(model_id):
            self.starts.append(model_id)
            return real(model_id)
        p = patch.object(self.tts_download, "start", watch)
        p.start()
        self.addCleanup(p.stop)

    def assert_nothing_fetched(self):
        self.assertEqual(self.starts, [])
        self.assertEqual(self.transport.opened, [])
        self.assertEqual(self.tts_download.snapshot()["status"], "idle")
        self.assertFalse(ttsmodels.installed(TTS_ID))

    def test_no_route_but_download_fetches(self):
        with patch.object(server, "_idle_loop", lambda: None), patch.object(server, "PRELOAD", False), \
                patch.object(server, "_text_probe", lambda: None), \
                patch.object(server, "_parakeet_probe", lambda: None):
            server._startup()
        self.assert_nothing_fetched()
        self.assertFalse(server.health()["tts"]["installed"])
        server.api_system()
        self.assertFalse(server.tts_models()["models"][0]["installed"])
        status, payload = self.unpack(server.tts_load({}))
        self.assertEqual((status, payload["error"]), (404, "model_missing"))
        self.assertEqual(self.unpack(server.tts_unload())[0], 200)
        for voice, lang in (("female", "en"), ("male", "en"), ("female", "ar"), ("male", "ar")):
            status, payload, _ = self.speak(self.body(voice=voice, lang=lang))
            self.assertEqual((status, payload["error"]), (409, "model_missing"), (voice, lang))
        self.assert_nothing_fetched()
        self.assertEqual(self.requests_seen(), [])                     # no child was started either
        # the watch is live: the explicit request does start one
        status, _payload = self.unpack(server.tts_download({"model_id": TTS_ID}))
        self.assertEqual(status, 202)
        self.assertEqual(self.starts, [TTS_ID])
        wait_for(lambda: server.tts_models()["download"]["status"] != "running")


class VramHandoverTest(TtsRouteTestBase):
    """2026-10-30 (owner's pipeline): on 8 GB a spoken reply must take the card back from Whisper.

    Live failure: after a voice command Whisper large-v3 held ~3.9 GB, LFM3 needs ~3.3 GB, and `/tts/speak`
    answered 507 `No room on the GPU` — the owner heard nothing for the Arabic reply. The MT stage's rule ("a
    sentence must not cost the next dictation a reload") only holds when the card has room.
    """

    def run_speak(self, free_mb, evict_text=None, evict_speech=None):
        """Speak with a scripted card: `free_mb` is a mutable holder the evictors raise."""
        install()
        order: list[str] = []

        def text():
            order.append("text")
            if evict_text is not None:
                free_mb["mb"] = evict_text
            return evict_text is not None

        def speech():
            order.append("whisper")
            if evict_speech is not None:
                free_mb["mb"] = evict_speech
            return evict_speech is not None

        with patch.object(modelcache, "free_vram_mb", lambda: free_mb["mb"]), \
             patch.object(server, "_evict_text_for_tts", text), \
             patch.object(server, "_evict_whisper_for_tts", speech):
            status, _headers, pcm = self.speak(self.body(text="مرحبا", voice="female", lang="ar"))
        return status, pcm, order

    def test_a_short_card_evicts_whisper_and_speaks(self):
        status, pcm, order = self.run_speak({"mb": 1000}, evict_speech=6000)
        self.assertEqual(status, 200)
        self.assertTrue(pcm)
        self.assertEqual(order, ["text", "whisper"])     # the text model first (nothing loaded), then Whisper

    def test_the_text_model_still_goes_first(self):
        """The clean-up model is the cheaper thing to drop: Whisper is only touched when that was not enough."""
        status, _pcm, order = self.run_speak({"mb": 1000}, evict_text=6000)
        self.assertEqual(status, 200)
        self.assertEqual(order, ["text"])                # the text model alone was enough

    def test_enough_room_evicts_nothing(self):
        status, _pcm, order = self.run_speak({"mb": 6000})
        self.assertEqual(status, 200)
        self.assertEqual(order, [])                      # no eviction at all

    def test_nothing_left_to_give_is_an_honest_507(self):
        status, _pcm, order = self.run_speak({"mb": 500})
        self.assertEqual(status, 507)
        self.assertEqual(order, ["text", "whisper"])     # tried both, refused honestly


class EnglishVoicesTest(TtsRouteTestBase):
    """DR-1: the app sends `en_female`/`en_male` as `voice: female|male` with `lang: en`; both reach the child."""

    def test_both_english_voices_speak(self):
        install()
        for voice in ("female", "male"):
            status, _headers, pcm = self.speak(self.body(text="The kitchen light is on.", voice=voice, lang="en",
                                                         seed=424242))
            self.assertEqual(status, 200)
            self.assertEqual(pcm, pcm_for("The kitchen light is on.", voice, "en", 424242))
        self.assertEqual([(r["voice"], r["lang"]) for r in self.requests_seen()], [("female", "en"), ("male", "en")])


class HealthTest(TtsRouteTestBase):
    def test_health_gains_a_tts_block_and_keeps_every_old_key(self):
        health = server.health()
        self.assertTrue(OLD_HEALTH_KEYS <= set(health), OLD_HEALTH_KEYS - set(health))
        # `vram_sampled_at` is additive (2026-10-30): the age of `vram_free_mb`, so a caller can tell a cached
        # figure from a fresh one (see tests/test_health_fresh.py).
        # `idle` is additive too (MI, 2026-10-31): the per-kind idle timers (tests/test_idle_timers.py).
        self.assertEqual(set(health), OLD_HEALTH_KEYS | {"tts", "vram_sampled_at", "idle", "vram_foreign_mb", "vram_reserved_mb"})
        self.assertEqual(health["tts"], {"supported": True, "installed": False, "loaded": False,
                                         "state": "stopped", "vram_mb": 3300,
                                         # additive 2026-10-30: no supervised child, no untracked one
                                         "pid": None, "orphans": [],
                                         # additive 2026-10-31 (MI): no sentence is streaming
                                         "speaking": False})
        install()
        self.assertEqual(self.unpack(server.tts_load({}))[0], 200)
        block = server.health()["tts"]
        self.assertEqual((block["installed"], block["loaded"], block["state"]), (True, True, "ready"))

    def test_models_listing_shape(self):
        out = server.tts_models()
        self.assertEqual(set(out), {"supported", "reason", "models", "download", "runtime"})
        self.assertIsNone(out["reason"])
        row = out["models"][0]
        for key in ("id", "label", "size_bytes", "revision", "installed", "vram_mb", "loaded"):
            self.assertIn(key, row)
        self.assertEqual(row["id"], TTS_ID)
        self.assertEqual(row["size_bytes"], 1846236704 + 570846400)
        self.assertEqual(out["download"]["status"], "idle")
        for key in ("state", "model", "since", "restarts"):
            self.assertIn(key, out["runtime"])

    def test_startup_sweeps_tts_partials_and_shutdown_stops_the_child(self):
        folder = ttsmodels.folder(TTS_ID)
        folder.mkdir(parents=True)
        (folder / "LFM3-Audio-2B-Q8_0.gguf.part").write_bytes(b"x")
        with patch.object(server, "_idle_loop", lambda: None), patch.object(server, "PRELOAD", False), \
                patch.object(server, "_text_probe", lambda: None), patch.object(server, "_parakeet_probe", lambda: None):
            server._startup()
        self.assertFalse((folder / "LFM3-Audio-2B-Q8_0.gguf.part").exists())
        install()
        self.assertEqual(self.unpack(server.tts_load({}))[0], 200)
        pid = self.tts._server.pid()
        server._shutdown()
        self.assertFalse(self.tts._server.running())
        with self.assertRaises(ChildProcessError):
            os.waitpid(pid, os.WNOHANG)                            # reaped, not a zombie


if __name__ == "__main__":
    unittest.main()
