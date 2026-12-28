#!/usr/bin/env python3
"""Bug batch (31 Oct): the CUDA context credit (BUG-11) and the language probabilities on verbose_json (BUG-10).

No GPU: the cache gets a fake loader and a fake free-VRAM reading that drops by what a "load" costs.
"""
import os
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import modelcache
import models
import server

MODEL = "large-v3-turbo"
WEIGHTS_MB = 1600


class Card:
    """A fake card: free memory falls by weights + context on the first load, by weights afterwards."""

    def __init__(self, free, context):
        self.free, self.context, self.has_ctx = free, context, False

    def __call__(self):
        return self.free

    def load(self, path):
        self.free -= WEIGHTS_MB + (0 if self.has_ctx else self.context)
        self.has_ctx = True
        return SimpleNamespace(path=path)


def make_cache(card, **kw):
    return modelcache.ModelCache(threading.Lock(), "cuda", "float16", max_loaded=1, idle_unload_min=None,
                                 loader=card.load, free_mb=card, **kw)


class ContextCreditTest(unittest.TestCase):
    def setUp(self):
        for target, value in (("weights_bytes", lambda mid: WEIGHTS_MB * modelcache.MB),
                              ("snapshot", lambda mid: "/fake")):
            p = patch.object(models, target, value)
            p.start()
            self.addCleanup(p.stop)
        env = patch.dict(os.environ)
        env.start()
        os.environ.pop("WHISPER_CUDA_CONTEXT_MB", None)
        self.addCleanup(env.stop)

    def test_no_credit_before_the_first_load(self):
        cache = make_cache(Card(8000, 550))
        self.assertEqual(cache.need_mb(MODEL), WEIGHTS_MB + modelcache.VRAM_OVERHEAD_MB)

    def test_the_first_load_teaches_the_context_and_a_resident_whisper_credits_it(self):
        card = Card(8000, 550)
        cache = make_cache(card)
        cache.acquire(MODEL)
        self.assertEqual(cache.context_credit_mb(), 550)
        self.assertEqual(cache.need_mb(MODEL), WEIGHTS_MB + modelcache.VRAM_OVERHEAD_MB - 550)

    def test_credit_is_zero_after_an_idle_unload(self):
        """QA W2: after the unload the process holds ~136 MiB, not the learned context: no credit, or the load OOMs."""
        card = Card(8000, 550)
        cache = make_cache(card)
        cache.acquire(MODEL)
        cache.unload(MODEL, "idle")
        self.assertEqual(cache.context_credit_mb(), 0)
        self.assertEqual(cache.need_mb(MODEL), WEIGHTS_MB + modelcache.VRAM_OVERHEAD_MB)

    def test_the_qa_w2_repro_is_refused_not_attempted(self):
        """3,459 MB free after an idle unload: the old credited need (3,301 here) would have tried and OOMed."""
        card = Card(8000, 550)
        cache = make_cache(card)
        cache.acquire(MODEL)
        cache.unload(MODEL, "idle")
        card.free = WEIGHTS_MB + modelcache.VRAM_OVERHEAD_MB - 100
        with self.assertRaises(modelcache.VRAMInsufficient) as ctx:
            cache.acquire(MODEL)
        self.assertEqual(ctx.exception.need_mb, WEIGHTS_MB + modelcache.VRAM_OVERHEAD_MB)

    def test_a_second_whisper_beside_a_resident_one_gets_the_credit(self):
        card = Card(8000, 550)
        cache = modelcache.ModelCache(threading.Lock(), "cuda", "float16", max_loaded=2, idle_unload_min=None,
                                      loader=card.load, free_mb=card)
        cache.acquire(MODEL)
        card.free = WEIGHTS_MB + modelcache.VRAM_OVERHEAD_MB - 550 + 10
        cache.acquire("large-v3-turbo-ar")                                   # fits only thanks to the credit
        self.assertTrue(cache.is_loaded("large-v3-turbo-ar"))

    def test_a_second_load_beside_a_resident_whisper_keeps_the_learned_credit(self):
        """W4: the second load's card reading is weights only (context 0): it must not decay the credit to 0."""
        card = Card(20000, 550)
        cache = modelcache.ModelCache(threading.Lock(), "cuda", "float16", max_loaded=2, idle_unload_min=None,
                                      loader=card.load, free_mb=card)
        cache.acquire(MODEL)
        cache.acquire("large-v3-turbo-ar")
        self.assertEqual(cache.context_credit_mb(), 550)

    def test_a_reading_under_the_floor_after_an_unload_keeps_the_learned_credit(self):
        card = Card(20000, 550)
        cache = make_cache(card)
        cache.acquire(MODEL)
        cache.unload(MODEL, "idle")
        cache.acquire(MODEL)                                        # the context was still there: reads ~0
        self.assertEqual(cache.context_credit_mb(), 550)

    def test_the_credit_is_capped(self):
        card = Card(20000, 5000)
        cache = make_cache(card)
        cache.acquire(MODEL)
        self.assertEqual(cache.context_credit_mb(), modelcache.CONTEXT_CREDIT_CAP_MB)
        self.assertLessEqual(modelcache.CONTEXT_CREDIT_CAP_MB, modelcache.VRAM_OVERHEAD_MB - 300)

    def test_an_inflated_measurement_never_raises_the_smallest_value_seen(self):
        card = Card(20000, 550)
        cache = make_cache(card)
        cache.acquire(MODEL)
        cache.unload(MODEL, "idle")
        card.has_ctx, card.context = False, 5000                    # a concurrent allocation inflates the next reading
        cache.acquire(MODEL)
        self.assertEqual(cache.context_credit_mb(), 550)

    def test_a_failed_gpu_load_releases_what_it_built(self):
        import gc
        import weakref
        built = []

        class Half:
            pass

        def loader(path):
            half = Half()                                            # the half-built model, alive in this frame
            built.append(weakref.ref(half))
            raise RuntimeError("CUDA failed with error out of memory")

        card = Card(8000, 550)
        cache = modelcache.ModelCache(threading.Lock(), "cuda", "float16", idle_unload_min=None,
                                      loader=loader, free_mb=card)
        with self.assertRaises(modelcache.VRAMInsufficient):
            cache.acquire(MODEL)
        gc.collect()
        self.assertIsNone(built[0]())
        self.assertFalse(cache.is_loaded(MODEL))

    def test_a_card_that_cannot_be_read_learns_nothing(self):
        cache = modelcache.ModelCache(threading.Lock(), "cuda", "float16", loader=Card(8000, 550).load,
                                      free_mb=lambda: None)
        cache.acquire(MODEL)
        self.assertEqual(cache.context_credit_mb(), 0)

    def test_env_override_wins_and_is_capped_and_only_applies_once_a_context_exists(self):
        os.environ["WHISPER_CUDA_CONTEXT_MB"] = "300"
        card = Card(8000, 550)
        cache = make_cache(card)
        self.assertEqual(cache.context_credit_mb(), 0)           # nothing loaded yet: the context does not exist
        cache.acquire(MODEL)
        self.assertEqual(cache.context_credit_mb(), 300)
        os.environ["WHISPER_CUDA_CONTEXT_MB"] = "5000"
        self.assertEqual(make_cache(Card(8000, 0))._context_mb, modelcache.CONTEXT_CREDIT_CAP_MB)
        os.environ["WHISPER_CUDA_CONTEXT_MB"] = "junk"
        self.assertIsNone(make_cache(Card(8000, 0))._context_mb)


class LanguageProbsTest(unittest.TestCase):
    def test_top_five_best_first(self):
        info = SimpleNamespace(all_language_probs=[("de", 0.01), ("ar", 0.7), ("en", 0.2), ("id", 0.05),
                                                   ("fr", 0.02), ("es", 0.015), ("tr", 0.005)])
        out = server._top_language_probs(info)
        self.assertEqual(list(out), ["ar", "en", "id", "fr", "es"])
        self.assertEqual(out["ar"], 0.7)

    def test_no_detection_gives_an_empty_map(self):
        self.assertEqual(server._top_language_probs(SimpleNamespace(all_language_probs=None)), {})
        self.assertEqual(server._top_language_probs(SimpleNamespace()), {})
        self.assertEqual(server._top_language_probs(SimpleNamespace(all_language_probs="oops")), {})


if __name__ == "__main__":
    unittest.main()
