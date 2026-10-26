#!/usr/bin/env python3
"""Tests for `POST /text/generate`, `POST /text/context` and `POST /text/unload` (#44 stage 2, context 44f).

    cd worker/cuda
    docker run --rm -v "$PWD:/work" -w /work --entrypoint /usr/src/.venv/bin/python3 \
        whisper-asr-api:textstage2 -m unittest discover -s tests -v

No GPU, no llama.cpp, no real Whisper: the loader/generator are fakes, `nvidia-smi` is patched through
`modelcache.free_vram_mb`, and the Whisper sizes and the card come from `_sys`/`_whisper_sizes` stubs. The
GGUF on disk is a sparse file at its pinned size, so `textmodels.installed()` is genuinely satisfied.
"""
import json
import os
import shutil
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import modelcache
import models
import server
import textmodels
import textruntime

OWNER_CARD_MB = 8188                 # the owner's RTX 4070 Laptop: `swap`
ROOM_CARD_MB = 12282                 # a 12 GB card: `room`
MODEL = "text-qwen2.5-3b-q4"
NEED_MB = textmodels.need_mb(MODEL)  # 4567


def sparse(path: Path, size: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch()
    os.truncate(path, size)


class FakeCache:
    """What the text path asks of the Whisper cache: `stats`, `holders`, `unload`."""

    def __init__(self, loaded=(), holders=None):
        self.loaded_models = list(loaded)
        self.unloads = []
        self._holders = list(holders or [])

    def stats(self):
        return {"loaded_models": list(self.loaded_models), "max_loaded": 1, "idle_unload_min": 5.0,
                "loaded_bytes": 0, "last_used_at": None}

    def holders(self):
        return list(self._holders)

    def unload(self, model_id=None, reason="requested"):
        self.unloads.append((model_id, reason))
        if model_id is None:
            dropped = bool(self.loaded_models)
            self.loaded_models = []
            return dropped
        if model_id in self.loaded_models:
            self.loaded_models.remove(model_id)
            return True
        return False


class TextModelTestBase(unittest.TestCase):
    """Shared fixture for the `/text/*` routes: a fake runtime, GPU lock, cache and card. No test methods."""

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="text-models-")
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.gpu = threading.Lock()
        self.events = []
        self.gen_started = threading.Event()

        def loader(model_id):
            self.events.append(("load", model_id))
            return {"fake": model_id}

        def generator(model, messages, max_tokens):
            self.events.append(("generate", model["fake"], messages, max_tokens))
            self.gen_started.set()
            return "  cleaned text  "

        self.runtime = textruntime.TextRuntime(self.gpu, loader=loader, generator=generator)
        self.cache = FakeCache()
        self.free_mb = 8000
        self.card = OWNER_CARD_MB

        self.patches = [
            patch.dict(os.environ, {"TEXT_MODELS_DIR": self.root}),
            patch.object(server, "_model_lock", self.gpu),
            patch.object(server, "TEXT_RUNTIME", self.runtime),
            patch.object(server, "CACHE", self.cache),
            patch.object(server, "_sys", lambda: dict(self.gpu_info())),
            patch.object(server, "_whisper_sizes", lambda: (1542, 2944, 3844)),
            patch.object(modelcache, "free_vram_mb", lambda: self.free_mb),
        ]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)
        last_card = dict(server._last_card)
        server._last_card.update(total_mb=None, gpu_name=None)
        self.addCleanup(server._last_card.update, last_card)
        last_free = dict(server._last_free)
        server._last_free.update(free_mb=None)
        self.addCleanup(server._last_free.update, last_free)

    def gpu_info(self):
        return {"gpu": "NVIDIA GeForce RTX 4070 Laptop GPU", "vram_total_mb": self.card,
                "vram_used_mb": max(0, self.card - self.free_mb), "vram_free_mb": self.free_mb,
                "util_pct": 3, "temp_c": 48}

    def install(self, model_id=MODEL):
        known = textmodels.get(model_id)
        for name, size, _sha in known.files:
            sparse(textmodels.folder(model_id) / name, size)

    def call(self, body):
        """Call the route and normalise the dict / JSONResponse return into (status, body)."""
        res = server.text_generate(body)
        if hasattr(res, "body"):
            return res.status_code, json.loads(res.body)
        return 200, res


class GenerateTest(TextModelTestBase):
    """`POST /text/generate` and `POST /text/unload`."""

    # ---------------------------------------------------------------- happy paths
    def test_generate_defaults_to_the_band_and_reports_the_eviction(self):
        self.install()
        self.cache.loaded_models = ["large-v3-turbo"]
        status, body = self.call({"system": "fix this", "user": "hello wrold"})
        self.assertEqual(status, 200)
        self.assertEqual(body["text"], "  cleaned text  ")
        self.assertEqual(body["model"], MODEL)
        self.assertGreaterEqual(body["sec"], 0)
        self.assertIs(body["evicted_whisper"], True)         # swap band: Whisper stepped aside
        self.assertIs(body["risk"], False)
        self.assertEqual(self.cache.unloads, [(None, "text model (#44 unload_whisper)")])
        self.assertEqual(self.events[0], ("load", MODEL))
        self.assertEqual(self.events[1][2], [{"role": "system", "content": "fix this"},
                                             {"role": "user", "content": "hello wrold"}])
        self.assertEqual(self.events[1][3], 1024)
        self.assertIs(server.TEXT_RUNTIME.stats()["evicted_whisper"], True)   # /health tells the same story

    def test_room_card_keeps_whisper_resident(self):
        self.install()
        self.card, self.free_mb = ROOM_CARD_MB, 7000
        self.cache.loaded_models = ["large-v3"]
        status, body = self.call({"system": "s", "user": "u"})
        self.assertEqual(status, 200)
        self.assertIs(body["evicted_whisper"], False)
        self.assertIs(body["risk"], False)
        self.assertEqual(self.cache.unloads, [])
        self.assertEqual(self.cache.loaded_models, ["large-v3"])

    def test_swap_card_with_the_tick_off_is_accepted_but_flagged(self):
        """The owner's approved rule: honour `unload_whisper:false`, but say it is a risk (#44c)."""
        self.install()
        self.cache.loaded_models = ["large-v3-turbo"]
        status, body = self.call({"system": "s", "user": "u", "unload_whisper": False})
        self.assertEqual(status, 200)
        self.assertIs(body["risk"], True)
        self.assertIs(body["evicted_whisper"], False)
        self.assertEqual(self.cache.unloads, [])
        self.assertEqual(self.cache.loaded_models, ["large-v3-turbo"])

    def test_explicit_unload_on_a_room_card_is_honoured(self):
        self.install()
        self.card = ROOM_CARD_MB
        self.cache.loaded_models = ["large-v3"]
        status, body = self.call({"system": "s", "user": "u", "unload_whisper": True})
        self.assertEqual(status, 200)
        self.assertIs(body["evicted_whisper"], True)
        self.assertIs(body["risk"], False)                  # not needed, but not risky

    def test_model_alias_and_max_tokens_reach_the_runtime(self):
        self.install()
        self.card, self.free_mb = ROOM_CARD_MB, 7000
        status, body = self.call({"system": "s", "user": "u", "model": "3b", "max_tokens": 64})
        self.assertEqual(status, 200)
        self.assertEqual(body["model"], MODEL)
        self.assertEqual(self.events[1][3], 64)

    def test_switching_the_text_model_unloads_the_previous_one(self):
        seven = "text-qwen2.5-7b-q4"
        self.install(MODEL)
        self.install(seven)
        self.card, self.free_mb = 24576, 20000
        with patch.object(server, "TEXT_RUNTIME", self.runtime):
            self.runtime.load(MODEL)                        # pretend the 3B is resident
            status, body = self.call({"system": "s", "user": "u", "model": seven})
        self.assertEqual(status, 200)
        self.assertEqual(body["model"], seven)
        self.assertEqual(self.runtime.stats()["model"], seven)   # only one GGUF resident, ever

    # ---------------------------------------------------------------- errors
    def test_vram_short_is_507_with_the_44d_copy(self):
        self.install()
        self.cache.loaded_models = ["large-v3"]
        self.cache._holders = [{"name": "large-v3", "mb": 3844}]
        self.free_mb = 1000                                  # even after evicting: still no room
        status, body = self.call({"system": "s", "user": "u", "unload_whisper": False})
        self.assertEqual(status, 507)
        self.assertEqual(body["error"], "vram_insufficient")
        self.assertEqual(body["need_mb"], NEED_MB)
        self.assertEqual(body["free_mb"], 1000)
        self.assertEqual([h["name"] for h in body["holders"]], ["large-v3"])
        self.assertEqual(body["message"],
                         "Not enough VRAM to load the clean-up model. "
                         "Whisper holds 1.5 GB of this card's 8.0 GB.")

    def test_a_card_without_memory_numbers_gets_an_honest_message(self):
        self.install()
        self.card, self.free_mb = 4096, 900                  # `off` band, and no Whisper resident
        self.cache._holders = []
        with patch.object(server, "_whisper_sizes", lambda: (None, None, None)):
            status, body = self.call({"system": "s", "user": "u"})
        self.assertEqual(status, 507)
        self.assertEqual(body["message"],
                         "Not enough VRAM to load the clean-up model. "
                         f"This card has 4.0 GB VRAM; the model needs {NEED_MB / 1024:.1f} GB free.")

    def test_a_card_that_reports_no_memory_still_gets_a_readable_507(self):
        self.install()
        self.free_mb = 100
        with patch.object(server, "_sys", lambda: {"gpu": None, "vram_total_mb": None,
                                                   "vram_free_mb": None, "vram_used_mb": None,
                                                   "util_pct": None, "temp_c": None}):
            status, body = self.call({"system": "s", "user": "u"})
        self.assertEqual(status, 507)
        self.assertEqual(body["message"],
                         "Not enough VRAM to load the clean-up model. "
                         f"The model needs {NEED_MB} MB free and 100 MB is free.")

    def test_a_swap_card_with_no_readable_free_memory_is_507_not_a_blind_load(self):
        """W4: a ggml allocation failure is `abort()`, not an exception — a tight card must not load blind."""
        self.install()
        self.cache.loaded_models = ["large-v3-turbo"]
        with patch.object(modelcache, "free_vram_mb", lambda: None):
            status, body = self.call({"system": "s", "user": "u"})
        self.assertEqual(status, 507)
        self.assertIsNone(body["free_mb"])
        self.assertIn("could not be read", body["message"])
        self.assertEqual(self.events, [])                # nothing was loaded
        self.assertIsNone(self.runtime.stats()["model"])
        self.assertEqual(server._waiting, 0)

    def test_a_room_card_falls_back_to_the_last_readable_free_figure(self):
        """A single timed-out nvidia-smi must not refuse a clean-up that fits on a card with room."""
        self.install()
        self.card, self.free_mb = ROOM_CARD_MB, 7000
        with patch.object(modelcache, "free_vram_mb", lambda: None):
            status, body = self.call({"system": "s", "user": "u"})
        self.assertEqual(status, 200, body)
        self.assertEqual(self.events[0], ("load", MODEL))

    def test_a_room_card_is_refused_when_the_last_figure_says_no_room(self):
        self.install()
        self.card, self.free_mb = ROOM_CARD_MB, 100      # what the last readable nvidia-smi said
        with patch.object(modelcache, "free_vram_mb", lambda: None):
            status, body = self.call({"system": "s", "user": "u"})
        self.assertEqual(status, 507)
        self.assertEqual(body["free_mb"], 100)
        self.assertEqual(self.events, [])

    def test_missing_model_file_is_503(self):
        status, body = self.call({"system": "s", "user": "u"})
        self.assertEqual(status, 503)
        self.assertTrue(body["error"].startswith("text_model_not_found: /"), body["error"])
        self.assertEqual(body["error"].count("text_model_not_found"), 1)     # never doubled
        self.assertEqual(self.events, [])

    def test_generation_failure_is_500(self):
        self.install()

        def boom(model, messages, max_tokens):
            raise RuntimeError("llama.cpp said no")

        self.runtime._generator = boom
        status, body = self.call({"system": "s", "user": "u"})
        self.assertEqual(status, 500)
        self.assertIn("llama.cpp said no", body["error"])
        self.assertIn("llama.cpp said no", self.runtime.stats()["error"])

    def test_a_cuda_failure_while_loading_is_507_not_500(self):
        self.install()

        def oom(model_id):
            raise RuntimeError("CUDA error: out of memory")

        self.runtime._loader = oom
        status, body = self.call({"system": "s", "user": "u"})
        self.assertEqual(status, 507)
        self.assertEqual(body["error"], "vram_insufficient")
        self.assertIn("out of memory", body["detail"])

    def test_the_gpu_staying_busy_is_409(self):
        self.install()
        with patch.object(server, "TEXT_WAIT_S", 0.15):
            self.gpu.acquire()
            try:
                started = time.monotonic()
                status, body = self.call({"system": "s", "user": "u"})
                self.assertGreaterEqual(time.monotonic() - started, 0.1)
            finally:
                self.gpu.release()
        self.assertEqual(status, 409)
        self.assertIs(body["busy"], True)
        self.assertIn("busy", body["error"])
        self.assertEqual(self.events, [])
        self.assertEqual(server._waiting, 0)                    # a refused wait releases its count

    def test_malformed_bodies_are_400(self):
        for body in ({}, {"user": "   "}, {"system": 1, "user": "u"}, {"user": "u", "max_tokens": 0},
                     {"user": "u", "max_tokens": True}, {"user": "u", "max_tokens": "64"},
                     {"user": "u", "unload_whisper": "yes"}, {"user": "u", "model": "llama3"}):
            status, out = self.call(body)
            self.assertEqual(status, 400, body)
            self.assertIn("error", out)
        self.assertEqual(self.events, [])
        self.assertEqual(server._waiting, 0)

    def test_an_over_long_body_is_413_derived_from_the_context(self):
        """No silent truncation: too long for the **active** context is 413, with the real limit named."""
        self.install()
        n_ctx = self.runtime.n_ctx
        limit = textruntime.max_user_chars("s", n_ctx)
        status, body = self.call({"system": "s", "user": "x" * (limit + 1)})
        self.assertEqual(status, 413)
        self.assertIn(f"{n_ctx}-token context", body["error"])
        self.assertIn(f"{limit} user", body["error"])
        status, _body = self.call({"system": "x" * 8001, "user": "u"})
        self.assertEqual(status, 413)
        # the limit itself is accepted (and is not the old hard-coded 64 000)
        self.assertNotEqual(limit, 64000)
        status, body = self.call({"system": "s", "user": "x" * limit,
                                  "max_tokens": textruntime.MIN_REPLY_TOKENS})
        self.assertEqual(status, 200)
        self.assertEqual(server._waiting, 0)

    def test_a_6000_char_arabic_batch_round_trips_unclamped(self):
        """C1: the app's largest batch (6000 chars, `1024 + len // 2` back) must fit with room to spare."""
        self.install()
        arabic = ("[1] الاجتماع غدا في الساعة العاشرة صباحا وسنتحدث عن الميزانية الجديدة والمشروع "
                  "الذي بدأناه الشهر الماضي. ")                    # ~2 characters per token
        user = (arabic * (6000 // len(arabic) + 1))[:6000]
        max_tokens = 1024 + len(user) // 2                       # what cleanup.max_tokens_for() asks for
        self.assertEqual(len(user), 6000)
        status, body = self.call({"system": "fix names only", "user": user, "max_tokens": max_tokens})
        self.assertEqual(status, 200, body)
        _kind, _model, messages, sent_max_tokens = self.events[1]
        self.assertEqual(messages[1]["content"], user)           # the whole batch, not a prefix
        self.assertEqual(sent_max_tokens, max_tokens)            # nothing was clamped
        self.assertGreater(textruntime.max_reply_tokens("fix names only", user, self.runtime.n_ctx),
                           0)
        self.assertEqual(server._waiting, 0)

    def test_the_published_safe_batch_size_really_fits_the_apps_reply(self):
        """The figure the console batches to must not 413: it leaves room for `1024 + len // 2` back."""
        self.install()
        app_system = "You clean up transcripts. Fix names, terms, capitalisation and punctuation only.\n" \
                      "Return the same lines with the same [n] numbers, one per line, and nothing else.\n" \
                      "Keep the language and the meaning exactly."
        safe = textruntime.safe_input_chars(app_system, self.runtime.n_ctx)
        self.assertLess(safe, textruntime.max_user_chars(app_system, self.runtime.n_ctx))
        status, body = self.call({"system": app_system, "user": "x" * safe,
                                  "max_tokens": 1024 + safe // 2})
        self.assertEqual(status, 200, body)
        status, _body = self.call({"system": app_system, "user": "x" * (safe + 100),
                                  "max_tokens": 1024 + (safe + 100) // 2})
        self.assertEqual(status, 413)

    def test_a_max_tokens_that_cannot_fit_is_413_not_400_or_500(self):
        self.install()
        user = "x" * 6000
        ceiling = textruntime.max_reply_tokens("", user, self.runtime.n_ctx)
        status, body = self.call({"system": "", "user": user, "max_tokens": ceiling + 1})
        self.assertEqual(status, 413)
        self.assertIn(f"leaves {ceiling} tokens", body["error"])
        status, _body = self.call({"system": "", "user": user, "max_tokens": ceiling})
        self.assertEqual(status, 200)
        self.assertEqual(self.events[1][3], ceiling)

    # ---------------------------------------------------------------- lifecycle of the model
    def test_idle_unload_drops_the_text_model(self):
        self.install()
        status, _body = self.call({"system": "s", "user": "u"})
        self.assertEqual(status, 200)
        self.runtime.idle_unload_min = 5
        self.assertFalse(self.runtime.maybe_idle_unload())     # just used
        self.runtime._used -= 6 * 60
        self.assertTrue(self.runtime.maybe_idle_unload())
        self.assertFalse(self.runtime.loaded)

    def test_unload_is_idempotent_and_reports_the_vram_that_came_back(self):
        self.install()
        self.call({"system": "s", "user": "u"})
        self.assertTrue(self.runtime.loaded)
        frees = iter([4000, 6570])
        with patch.object(modelcache, "free_vram_mb", lambda: next(frees)):
            first = server.text_unload()
        self.assertEqual(first, {"ok": True, "loaded": False, "freed_mb": 2570, "was_loaded": True})
        self.assertFalse(self.runtime.loaded)
        frees = iter([6570, 6570])
        with patch.object(modelcache, "free_vram_mb", lambda: next(frees)):
            second = server.text_unload()
        self.assertEqual(second, {"ok": True, "loaded": False, "freed_mb": 0, "was_loaded": False})

    def test_unload_answers_409_while_the_gpu_is_busy(self):
        with patch.object(server, "TEXT_WAIT_S", 0.1):
            self.gpu.acquire()
            try:
                res = server.text_unload()
            finally:
                self.gpu.release()
        self.assertEqual(res.status_code, 409)
        self.assertIs(json.loads(res.body)["busy"], True)

    # ---------------------------------------------------------------- /health while the GPU works
    def test_health_answers_while_a_generation_runs(self):
        self.install()

        def slow(model, messages, max_tokens):
            self.gen_started.set()
            time.sleep(1.0)
            return "late"

        self.runtime._generator = slow
        result = {}
        worker = threading.Thread(target=lambda: result.update(body=self.call({"system": "s", "user": "u"})),
                                  daemon=True)
        worker.start()
        try:
            self.assertTrue(self.gen_started.wait(5), "the generation never started")
            t0 = time.monotonic()
            health = server.health()
            system = server.api_system()
            elapsed = time.monotonic() - t0
            self.assertLess(elapsed, 0.5, f"/health + /api/system took {elapsed:.2f}s")
            self.assertTrue(worker.is_alive(), "the polled path waited for the GPU")
        finally:
            worker.join(10)
        self.assertEqual(result["body"][0], 200)
        self.assertEqual(health["text_model"]["band"], "swap")
        self.assertEqual(system["text_model"]["band"], "swap")

    def test_health_reports_the_last_eviction(self):
        self.install()
        self.cache.loaded_models = ["large-v3-turbo"]
        self.call({"system": "s", "user": "u"})
        with patch.object(server.TEXT_RUNTIME, "_probe",
                          return_value={"installed": True, "version": "0.3.16", "gpu_offload": True}):
            server.TEXT_RUNTIME.capabilities(refresh=True)
            block = server.health()["text_model"]
        self.assertIs(block["evicted_whisper"], True)
        self.assertEqual(block["loaded"], MODEL)
        self.assertIs(block["supported"], True)


class ContextTest(TextModelTestBase):
    """`POST /text/context` (#44f): the console's Context selector, end to end on the worker.

    Changing it must really change what the next clean-up runs with — the card promises "Changing the context
    reloads the model" — and it must never be ignored silently or accepted mid-transcription.
    """

    def post_ctx(self, body):
        res = server.text_context(body)
        if hasattr(res, "body"):
            return res.status_code, json.loads(res.body)
        return 200, res

    def test_the_new_context_is_set_and_published(self):
        status, body = self.post_ctx({"n_ctx": 8192})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["n_ctx"], 8192)
        self.assertEqual(body["previous_n_ctx"], textruntime.DEFAULT_N_CTX)
        self.assertIs(body["ok"], True)
        self.assertIs(body["unloaded"], False)              # nothing was loaded: nothing to drop
        self.assertEqual(self.runtime.n_ctx, 8192)
        block = body["text_model"]
        self.assertEqual(block["n_ctx"], 8192)
        self.assertEqual(block["runtime"]["n_ctx"], 8192)
        self.assertEqual(block["max_input_chars"], textruntime.max_user_chars("", 8192))
        self.assertEqual(block["safe_batch_chars"], textruntime.safe_input_chars("", 8192))
        active = [o for o in block["context_options"] if o["active"]]
        self.assertEqual([o["n_ctx"] for o in active], [8192])
        self.assertEqual(block["need_mb"], textmodels.need_mb(MODEL, 8192))

    def test_a_resident_model_is_dropped_so_the_next_run_really_reloads(self):
        self.install()
        status, _body = self.call({"system": "s", "user": "u"})
        self.assertEqual(status, 200)
        self.assertTrue(self.runtime.loaded)
        self.events.clear()
        status, body = self.post_ctx({"n_ctx": 32768})
        self.assertEqual(status, 200, body)
        self.assertIs(body["unloaded"], True)
        self.assertFalse(self.runtime.loaded)
        # the next clean-up loads again — at 32K, which is what the block now says
        status, _body = self.call({"system": "s", "user": "u"})
        self.assertEqual(status, 200)
        self.assertEqual(self.events[0], ("load", MODEL))
        self.assertEqual(self.runtime.n_ctx, 32768)

    def test_the_same_context_does_not_drop_a_loaded_model(self):
        self.install()
        self.call({"system": "s", "user": "u"})
        self.assertTrue(self.runtime.loaded)
        status, body = self.post_ctx({"n_ctx": textruntime.DEFAULT_N_CTX})
        self.assertEqual(status, 200)
        self.assertIs(body["unloaded"], False)
        self.assertTrue(self.runtime.loaded)

    def test_an_unknown_context_is_400_and_changes_nothing(self):
        for body in ({"n_ctx": 4096}, {"n_ctx": 16385}, {"n_ctx": "16384"}, {"n_ctx": True}, {}):
            status, out = self.post_ctx(body)
            self.assertEqual(status, 400, body)
            self.assertIn("n_ctx must be one of", out["error"])
        self.assertEqual(self.post_ctx(None)[0], 400)        # no body at all
        self.assertEqual(self.runtime.n_ctx, textruntime.DEFAULT_N_CTX)

    def test_a_running_transcription_is_409_and_changes_nothing(self):
        with patch.object(server, "TEXT_WAIT_S", 0.1):
            self.gpu.acquire()
            try:
                status, body = self.post_ctx({"n_ctx": 8192})
            finally:
                self.gpu.release()
        self.assertEqual(status, 409)
        self.assertIs(body["busy"], True)
        self.assertIn("busy", body["error"])
        self.assertEqual(self.runtime.n_ctx, textruntime.DEFAULT_N_CTX)


if __name__ == "__main__":
    unittest.main()
