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
MODEL = textmodels.DEFAULT_ID        # the suggested 2B (#47): a plain, non-reasoning model
NINE_ID = "text-qwen3.5-9b-q4"       # the largest row: needs the 12 GB band
REASONING_ID = "text-qwen3.8-4b-q4"  # a community distill: writes a thinking block (`requires_strip`)
NEED_MB = textmodels.need_mb(MODEL)  # 3834 at the 16K default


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

    def loaded_ids(self):                           # P11: a row's `loaded` is any resident model
        return list(self.loaded_models)

    idle_unload_min = 5.0                           # MI: /health → idle reads the whisper kind from here
    floor_min = 0

    def effective_idle_min(self):
        return self.idle_unload_min

    def idle_state(self):
        return {"models": list(self.loaded_models), "loaded": bool(self.loaded_models),
                "vram_mb": 1000 * len(self.loaded_models), "idle_for_s": None, "last_used_at": None}

    def need_mb(self, model_id):                    # GS-2: /health rows publish these two (additive)
        return 1000

    def last_load_ms(self, model_id):
        return None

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
        self.assertIs(body["stripped"], False)               # a plain model: nothing to strip
        self.assertEqual(self.cache.unloads, [(None, "text model (#44 unload_whisper)")])
        self.assertEqual(self.events[0], ("load", MODEL))
        self.assertEqual(self.events[1][2], [{"role": "system", "content": "fix this"},
                                             {"role": "user", "content": "hello wrold"}])
        self.assertEqual(self.events[1][3], 1024)
        self.assertIs(server.TEXT_RUNTIME.stats()["evicted_whisper"], True)   # /health tells the same story

    def test_room_card_keeps_whisper_resident(self):
        self.install()
        self.card, self.free_mb = ROOM_CARD_MB, 7000
        self.cache.loaded_models = ["large-v3-turbo-ar"]
        status, body = self.call({"system": "s", "user": "u"})
        self.assertEqual(status, 200)
        self.assertIs(body["evicted_whisper"], False)
        self.assertIs(body["risk"], False)
        self.assertEqual(self.cache.unloads, [])
        self.assertEqual(self.cache.loaded_models, ["large-v3-turbo-ar"])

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
        self.cache.loaded_models = ["large-v3-turbo-ar"]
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
        self.install(MODEL)
        self.install(NINE_ID)
        self.card, self.free_mb = 24576, 20000
        with patch.object(server, "TEXT_RUNTIME", self.runtime):
            self.runtime.load(MODEL)                        # pretend the 2B is resident
            status, body = self.call({"system": "s", "user": "u", "model": "3.5-9b"})
        self.assertEqual(status, 200)
        self.assertEqual(body["model"], NINE_ID)
        self.assertEqual(self.runtime.stats()["model"], NINE_ID)   # only one GGUF resident, ever

    # ---------------------------------------------------------------- errors
    def test_vram_short_is_507_with_the_44d_copy(self):
        self.install()
        self.cache.loaded_models = ["large-v3-turbo-ar"]
        self.cache._holders = [{"name": "large-v3-turbo-ar", "mb": 3844}]
        self.free_mb = 1000                                  # even after evicting: still no room
        status, body = self.call({"system": "s", "user": "u", "unload_whisper": False})
        self.assertEqual(status, 507)
        self.assertEqual(body["error"], "vram_insufficient")
        self.assertEqual(body["need_mb"], NEED_MB)
        self.assertEqual(body["free_mb"], 1000)
        self.assertEqual([h["name"] for h in body["holders"]], ["large-v3-turbo-ar"])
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

    def test_a_child_out_of_memory_at_start_is_507_not_500(self):
        """L13 QA: a real cudaMalloc failure of the text child is a VRAM refusal, the same 507 as a Whisper one."""
        self.install()

        def oom(model_id):
            raise textruntime.ChildOutOfMemory("text llama-server failed: ...cudaMalloc failed: out of memory")

        self.runtime._loader = oom
        status, body = self.call({"system": "s", "user": "u"})
        self.assertEqual(status, 507)
        self.assertEqual(body["error"], "vram_insufficient")
        self.assertIn("cudaMalloc failed", body["detail"])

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


class ReasoningModelTest(TextModelTestBase):
    """The 3.8 distills (#47): a thinking block is generated before the answer, so it is dropped here.

    Approved copy from `p47-registry-decisions.md`: a reply that is only thinking is a 502 naming the model,
    never a transcript line full of reasoning text. The route, not the runtime, answers 502.
    """

    def setUp(self):
        super().setUp()
        self.install(REASONING_ID)
        self.install(MODEL)                     # the plain model, for the "same request" comparison
        self.label = textmodels.get(REASONING_ID).label

    def reply(self, text):
        def generator(model, messages, max_tokens):
            self.events.append(("generate", model["fake"], messages, max_tokens))
            return text
        self.runtime._generator = generator

    def test_the_thinking_block_is_dropped_from_a_usable_reply(self):
        self.reply("<think\nweigh the names\n</think>\n[1] cleaned text\n[2] more")
        status, body = self.call({"system": "s", "user": "u", "model": REASONING_ID})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["text"], "[1] cleaned text\n[2] more")
        self.assertIs(body["stripped"], True)

    def test_answering_with_only_its_thinking_is_502(self):
        self.reply("<think>I cannot decide</think>")
        status, body = self.call({"system": "s", "user": "u", "model": REASONING_ID})
        self.assertEqual(status, 502)
        self.assertEqual(set(body), {"error"})                    # the approved sentence, nothing else
        self.assertIn(self.label, body["error"])
        self.assertIn("Pick a non-reasoning clean-up model", body["error"])

    def test_only_a_leading_block_is_a_block(self):
        """A `<think` inside the answer is content (an HTML transcript), never a marker: nothing is cut."""
        self.reply("[1] we discussed the <think tag in HTML\n[2] and it is not closed")
        status, body = self.call({"system": "s", "user": "u", "model": REASONING_ID})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["text"], "[1] we discussed the <think tag in HTML\n[2] and it is not closed")
        self.assertIs(body["stripped"], False)                    # nothing was removed, and we say so

    def test_plain_text_on_a_reasoning_row_is_not_reported_as_stripped(self):
        """`requires_strip` is a capability, not a claim: a reply with no block gets `stripped: false`."""
        self.reply("[1] polished line\n[2] another")
        status, body = self.call({"system": "s", "user": "u", "model": REASONING_ID})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["text"], "[1] polished line\n[2] another")
        self.assertIs(body["stripped"], False)

    def test_an_unterminated_leading_block_with_nothing_left_is_502(self):
        self.reply("<think\nstill weighing the names, never closing")
        status, body = self.call({"system": "s", "user": "u", "model": REASONING_ID})
        self.assertEqual(status, 502)
        self.assertEqual(set(body), {"error"})
        self.assertIn(self.label, body["error"])

    def test_a_numbered_line_before_a_stray_tag_keeps_that_line(self):
        """An unterminated `<think` after real output is content: the whole answer, `[1]` included, survives."""
        text = "[1] kept line\n[2] more\n<think\nnever closed"
        self.reply(text)
        status, body = self.call({"system": "s", "user": "u", "model": REASONING_ID})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["text"], text)
        self.assertIn("[1] kept line", body["text"])
        self.assertIs(body["stripped"], False)

    def test_strip_thinking_reports_whether_it_removed_anything(self):
        """The runtime's own contract: `(text, stripped)` for the route, `strip_thinking` kept for callers."""
        self.assertEqual(textruntime.strip_thinking_ex("[1] ok"), ("[1] ok", False))
        self.assertEqual(textruntime.strip_thinking_ex("  <THINK>weighing</THINK>\n[1] ok"),
                         ("[1] ok", True))                     # the tag name is case-insensitive
        self.assertEqual(textruntime.strip_thinking_ex("<think>a</thinking>\n\n[1] ok"), ("[1] ok", True))
        # a bare `Thinking:` has no reliable delimiter: it is not a block, so nothing is claimed
        prose = "Thinking: I should keep the [1] line\n[1] kept"
        self.assertEqual(textruntime.strip_thinking_ex(prose), (prose, False))
        # the compatibility wrapper keeps returning just the text
        self.assertEqual(textruntime.strip_thinking("<think>a</think>\n[1] ok"), "[1] ok")
        with self.assertRaises(textruntime.StripFailed):
            textruntime.strip_thinking_ex("<think>only thinking")

    def test_an_empty_reply_is_502_with_the_models_name(self):
        self.reply("   \n  ")
        status, body = self.call({"system": "s", "user": "u"})
        self.assertEqual(status, 502)
        self.assertEqual(set(body), {"error"})
        self.assertEqual(body["error"],
                         f"{textmodels.get(MODEL).label} answered with no text — "
                         f"try another clean-up model.")

    def test_a_reasoning_model_gets_half_the_reply_room(self):
        """The thinking is generated into the same window, so only half the free room is a reply budget."""
        user = "x" * 6000
        n_ctx = self.runtime.n_ctx
        plain = textruntime.max_reply_tokens("", user, n_ctx)
        strip = textruntime.max_reply_tokens("", user, n_ctx, requires_strip=True)
        self.assertEqual(strip, int(plain * textruntime.STRIP_REPLY_SHARE))
        status, body = self.call({"system": "", "user": user, "max_tokens": strip + 1,
                                  "model": REASONING_ID})
        self.assertEqual(status, 413)
        self.assertIn(f"leaves {strip} tokens", body["error"])
        # the same request on a plain model is accepted: the budget is per row, not global
        self.reply("[1] ok")
        status, _body = self.call({"system": "", "user": user, "max_tokens": strip + 1})
        self.assertEqual(status, 200)


class ContextTest(TextModelTestBase):
    """`POST /text/context` (#44f, #47g): the console's Context select and its `Custom…` field.

    Any whole 256-token block from 8K to 64K is accepted, a typed value is snapped **down** (never clamped),
    a value the card cannot hold is a 507 that keeps the old context, and an unchanged re-push is never
    refused — the app sends its saved choice again after every restart.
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
        self.assertEqual(body["requested"], 8192)
        self.assertIs(body["snapped"], False)
        self.assertEqual(body["previous_n_ctx"], textruntime.DEFAULT_N_CTX)
        self.assertIs(body["ok"], True)
        self.assertIs(body["unloaded"], False)              # nothing was loaded: nothing to drop
        self.assertEqual(self.runtime.n_ctx, 8192)
        self.assertNotIn("message", body)                   # only a snapped value explains itself
        block = body["text_model"]
        self.assertEqual(block["n_ctx"], 8192)
        self.assertEqual(block["runtime"]["n_ctx"], 8192)
        self.assertEqual(block["max_input_chars"], textruntime.max_user_chars("", 8192))
        self.assertEqual(block["safe_batch_chars"], textruntime.safe_input_chars("", 8192))
        active = [o for o in block["context_options"] if o["active"]]
        self.assertEqual([o["n_ctx"] for o in active], [8192])
        self.assertEqual(block["need_mb"], textmodels.need_mb(MODEL, 8192))

    def test_the_whole_range_is_accepted(self):
        """8K to 64K, not just the three presets: the presets stay the quick picks (#47g)."""
        for n_ctx in (8192, 8192 + 256, 24576, 32768, 65536):
            status, body = self.post_ctx({"n_ctx": n_ctx})
            self.assertEqual(status, 200, (n_ctx, body))
            self.assertEqual(body["n_ctx"], n_ctx)
        self.assertEqual(textruntime.CTX_OPTIONS, (8192, 16384, 32768))

    def test_a_typed_value_is_snapped_down_and_says_so(self):
        status, body = self.post_ctx({"n_ctx": 16400})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["requested"], 16400)
        self.assertEqual(body["n_ctx"], 16384)              # 64 x 256, never 16640 (clamped up)
        self.assertIs(body["snapped"], True)
        self.assertEqual(body["message"], "n_ctx 16400 was snapped down to 16384 (256-token blocks).")
        self.assertEqual(self.runtime.n_ctx, 16384)
        # the previous value was already 16 384: nothing was dropped, because nothing really changed
        self.assertIs(body["unloaded"], False)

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

    def test_an_unchanged_re_push_is_never_refused_by_the_card(self):
        """The app re-sends its saved choice after a restart; the card's state at that moment must not block it."""
        self.free_mb = 50                                   # far too little for a 16K load
        status, body = self.post_ctx({"n_ctx": textruntime.DEFAULT_N_CTX})
        self.assertEqual(status, 200, body)
        self.assertEqual(self.runtime.n_ctx, textruntime.DEFAULT_N_CTX)

    def test_an_out_of_range_or_non_integer_context_is_400_and_changes_nothing(self):
        for body in ({"n_ctx": 65537}, {"n_ctx": 8191}, {"n_ctx": 0}, {"n_ctx": -8192},
                     {"n_ctx": "16384"}, {"n_ctx": 16384.0}, {"n_ctx": True}, {}):
            status, out = self.post_ctx(body)
            self.assertEqual(status, 400, body)
            self.assertEqual(out["error"], textmodels.N_CTX_SENTENCE)
        self.assertEqual(self.post_ctx(None)[0], 400)        # no body at all
        self.assertEqual(self.runtime.n_ctx, textruntime.DEFAULT_N_CTX)

    def test_a_context_that_does_not_fit_is_507_and_keeps_the_old_one(self):
        self.free_mb = 500                                 # + 1542 MB of Whisper = 2042 MB available
        self.cache.loaded_models = ["large-v3-turbo-ar"]
        self.cache._holders = [{"name": "large-v3-turbo-ar", "mb": 3844}]
        status, body = self.post_ctx({"n_ctx": 65536})
        self.assertEqual(status, 507, body)
        peak = textmodels.peak_mb(MODEL, 65536)             # 2346: the hard check is on the peak (D1)
        self.assertEqual(set(body), {"error", "detail", "message", "n_ctx", "band", "peak_mb", "need_mb",
                                     "free_mb", "whisper_mb", "released_mb", "max_fitting_n_ctx",
                                     "holders"})
        self.assertEqual(body["n_ctx"], 65536)
        self.assertEqual(body["band"], "swap")
        self.assertEqual(body["peak_mb"], peak)
        self.assertEqual(peak, 2346)
        self.assertEqual(body["need_mb"], textmodels.need_mb(MODEL, 65536))
        self.assertEqual(body["free_mb"], 500)
        self.assertEqual(body["whisper_mb"], 1542)
        self.assertEqual(body["released_mb"], 1542)
        self.assertEqual(body["max_fitting_n_ctx"],
                         textmodels.max_fitting_n_ctx(MODEL, 500 + 1542))
        self.assertEqual([h["name"] for h in body["holders"]], ["large-v3-turbo-ar"])
        self.assertEqual(body["message"],
                         f"Not enough VRAM for a 64K context: it needs {peak} MB and this card has "
                         f"{500 + 1542} MB free after unloading Whisper.")
        self.assertEqual(body["error"], body["message"])
        self.assertEqual(body["detail"], body["message"])
        # nothing changed: no context, no unload
        self.assertEqual(self.runtime.n_ctx, textruntime.DEFAULT_N_CTX)
        self.assertEqual(self.cache.unloads, [])
        # the GPU lock was released, so the next (fitting) change still works
        status, _body = self.post_ctx({"n_ctx": 8192})
        self.assertEqual(status, 200)

    def test_a_named_9b_is_costed_with_its_own_peak_on_an_8_gb_card(self):
        """#47 QA: the runtime's `n_ctx` is global, so the fit must be costed for the row that will load it —
        the 2B's 2346 MB would accept a 64K context that the 9B's 11744 MB can never hold."""
        self.free_mb = 2100                                 # + 1542 MB of Whisper = 3642 MB available
        self.cache.loaded_models = ["large-v3-turbo-ar"]
        self.cache._holders = [{"name": "large-v3-turbo-ar", "mb": 3844}]
        status, body = self.post_ctx({"n_ctx": 65536, "model": "3.5-9b"})
        self.assertEqual(status, 507, body)
        peak = textmodels.peak_mb(NINE_ID, 65536)           # 5600 + 6144 KV = 11744
        self.assertEqual(peak, 11744)
        self.assertNotEqual(peak, textmodels.peak_mb(MODEL, 65536))     # the 2B would have said 2346
        self.assertEqual(set(body), {"error", "detail", "message", "n_ctx", "band", "peak_mb", "need_mb",
                                     "free_mb", "whisper_mb", "released_mb", "max_fitting_n_ctx",
                                     "holders"})
        self.assertEqual(body["n_ctx"], 65536)
        self.assertEqual(body["peak_mb"], peak)
        self.assertEqual(body["need_mb"], textmodels.need_mb(NINE_ID, 65536))
        self.assertEqual(body["free_mb"], 2100)
        self.assertEqual(body["released_mb"], 1542)
        self.assertEqual(body["max_fitting_n_ctx"],
                         textmodels.max_fitting_n_ctx(NINE_ID, 2100 + 1542))
        self.assertEqual([h["name"] for h in body["holders"]], ["large-v3-turbo-ar"])
        self.assertEqual(body["message"],
                         f"Not enough VRAM for a 64K context: it needs {peak} MB and this card has "
                         f"{2100 + 1542} MB free after unloading Whisper.")
        # nothing changed: no context, no unload, no dropped model
        self.assertEqual(self.runtime.n_ctx, textruntime.DEFAULT_N_CTX)
        self.assertEqual(self.cache.unloads, [])

    def test_the_fitting_context_is_costed_for_the_named_row_not_the_default(self):
        self.card, self.free_mb = ROOM_CARD_MB, 7000        # `room`: Whisper's VRAM stays Whisper's
        status, body = self.post_ctx({"n_ctx": 65536, "model": "3.5-9b"})
        self.assertEqual(status, 507, body)
        self.assertEqual(body["max_fitting_n_ctx"], textmodels.max_fitting_n_ctx(NINE_ID, 7000))
        self.assertNotEqual(body["max_fitting_n_ctx"], textmodels.max_fitting_n_ctx(MODEL, 7000))
        self.assertEqual(textmodels.max_fitting_n_ctx(MODEL, 7000), textmodels.N_CTX_MAX)

    def test_the_model_may_be_a_row_key_an_id_or_a_bare_size(self):
        for raw, expected in (("9b", NINE_ID), ("3.5-9b", NINE_ID), ("text-qwen3.8-4b-q4", REASONING_ID),
                              ("3.8-4b", REASONING_ID), ("qwen3.5-9b-instruct", NINE_ID)):
            status, body = self.post_ctx({"n_ctx": 8192, "model": raw})
            self.assertEqual(status, 200, (raw, body))
            self.assertEqual(body["n_ctx"], 8192)
            # `max_fitting_n_ctx` answers for the row the caller named, which is what it will load next
            available = 8000 + 1542                        # free + the Whisper a swap releases
            self.assertEqual(body["text_model"]["max_fitting_n_ctx"],
                             textmodels.max_fitting_n_ctx(expected, available), raw)

    def test_an_unknown_model_is_400_with_the_generate_wording(self):
        status, body = self.post_ctx({"n_ctx": 8192, "model": "nope"})
        self.assertEqual(status, 400, body)
        self.assertEqual(body["error"],
                         f"unknown text model: 'nope'; known: {', '.join(textmodels.MODELS)}")
        self.assertEqual(self.runtime.n_ctx, textruntime.DEFAULT_N_CTX)

    def test_a_named_model_is_checked_even_when_the_context_does_not_change(self):
        """The unchanged-value shortcut belongs to the app's re-push (no model named), not to a named row."""
        self.free_mb = 50                                   # far too little for a 16K 9B load
        status, _body = self.post_ctx({"n_ctx": textruntime.DEFAULT_N_CTX})
        self.assertEqual(status, 200)                       # the shortcut still holds without a model
        status, body = self.post_ctx({"n_ctx": textruntime.DEFAULT_N_CTX, "model": "3.5-9b"})
        self.assertEqual(status, 507, body)
        self.assertEqual(body["peak_mb"], textmodels.peak_mb(NINE_ID, textruntime.DEFAULT_N_CTX))
        self.assertEqual(self.runtime.n_ctx, textruntime.DEFAULT_N_CTX)

    def test_the_resident_text_model_counts_as_available_for_a_context_change(self):
        """L13 QA: the change drops the loaded child first, so its own VRAM is free for the new context."""
        self.install()
        self.free_mb = 100                                  # + 1542 of Whisper; the 32K peak is 1898
        self.runtime.load(MODEL)                            # resident at 16K: its 1674 MB come back
        status, body = self.post_ctx({"n_ctx": 32768})      # 100 + 1542 + 1674 = 3316 >= 1898
        self.assertEqual(status, 200, body)
        self.runtime.unload("test")
        status, body = self.post_ctx({"n_ctx": 8192})       # nothing resident now: 1642 available, 1562 fits
        self.assertEqual(status, 200, body)
        status, body = self.post_ctx({"n_ctx": 32768})      # 1642 < 1898 and nothing to credit
        self.assertEqual(status, 507, body)

    def test_a_room_card_does_not_count_whisper_whose_vram_it_keeps(self):
        self.card, self.free_mb = ROOM_CARD_MB, 2000        # `room`: Whisper stays resident
        self.cache.loaded_models = ["large-v3-turbo-ar"]
        status, body = self.post_ctx({"n_ctx": 65536})
        self.assertEqual(status, 507, body)
        self.assertEqual(body["band"], "room")
        self.assertEqual(body["released_mb"], 0)
        self.assertEqual(body["message"],
                         f"Not enough VRAM for a 64K context: it needs "
                         f"{textmodels.peak_mb(MODEL, 65536)} MB and this card has 2000 MB free.")

    def test_an_unreadable_free_figure_is_507_with_the_note(self):
        with patch.object(modelcache, "free_vram_mb", lambda: None):
            status, body = self.post_ctx({"n_ctx": 65536})
        self.assertEqual(status, 507, body)
        self.assertIsNone(body["free_mb"])
        self.assertIsNone(body["max_fitting_n_ctx"])
        self.assertIn("could not be read", body["message"])
        self.assertEqual(self.runtime.n_ctx, textruntime.DEFAULT_N_CTX)

    def test_the_custom_range_is_published_on_the_block_and_the_runtime(self):
        _status, body = self.post_ctx({"n_ctx": 8192})
        block = body["text_model"]
        self.assertEqual((block["n_ctx_min"], block["n_ctx_max"], block["n_ctx_step"]),
                         (8192, 65536, 256))
        runtime = block["runtime"]
        self.assertEqual((runtime["n_ctx_min"], runtime["n_ctx_max"], runtime["n_ctx_step"]),
                         (8192, 65536, 256))
        # how far this card could go: this block's own free figure plus the Whisper a swap would release
        self.assertEqual(block["max_fitting_n_ctx"],
                         textmodels.max_fitting_n_ctx(MODEL, 8000 + 1542))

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
