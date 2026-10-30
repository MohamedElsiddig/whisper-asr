#!/usr/bin/env python3
"""`/health` fresh VRAM (2026-10-30): `?fresh=1` must bypass the 3 s `_sys()` cache.

The console's GPU-sharing decisions acted on a cached `vram_free_mb`, believed the card had room, skipped
freeing the worker's speech child, and LM Studio then failed the load ("Failed to load model"). These tests
pin the cache, the bypass, the cache refresh that follows a fresh sample, and the age `/health` publishes.
"""
import time
import unittest
from unittest.mock import patch

import server


def gpu(free):
    return {"gpu": "test card", "vram_used_mb": 8188 - free, "vram_total_mb": 8188,
            "vram_free_mb": free, "util_pct": 0, "temp_c": 40}


NO_GPU = {"gpu": None, "vram_used_mb": None, "vram_total_mb": None, "vram_free_mb": None,
          "util_pct": None, "temp_c": None}


class FreshVramTest(unittest.TestCase):
    def setUp(self):
        server._sys_cache["data"] = {}
        server._sys_cache["at"] = 0.0

    def tearDown(self):
        server._sys_cache["data"] = {}
        server._sys_cache["at"] = 0.0

    def test_a_cached_read_does_not_sample_again(self):
        with patch.object(server, "_gpu", side_effect=lambda: gpu(1000)) as sampled:
            self.assertEqual(server._sys()["vram_free_mb"], 1000)
            self.assertEqual(server._sys()["vram_free_mb"], 1000)
        self.assertEqual(sampled.call_count, 1)

    def test_fresh_bypasses_the_cache_and_refreshes_it(self):
        with patch.object(server, "_gpu", side_effect=[gpu(1000), gpu(4000)]) as sampled:
            self.assertEqual(server._sys()["vram_free_mb"], 1000)
            self.assertEqual(server._sys(fresh=True)["vram_free_mb"], 4000)
        self.assertEqual(sampled.call_count, 2)
        # the fresh sample also refreshes the cache, so the next cheap read agrees with it
        with patch.object(server, "_gpu", side_effect=AssertionError("must not sample: cached")):
            self.assertEqual(server._sys()["vram_free_mb"], 4000)

    def test_health_fresh_samples_and_publishes_the_age(self):
        with patch.object(server, "_gpu", side_effect=[gpu(1000), gpu(5000)]):
            self.assertEqual(server.health()["vram_free_mb"], 1000)
            fresh = server.health(fresh=1)
        self.assertEqual(fresh["vram_free_mb"], 5000)
        self.assertIsInstance(fresh["vram_sampled_at"], float)
        self.assertLess(abs(fresh["vram_sampled_at"] - time.time()), 5)

    def test_health_publishes_no_age_when_the_figure_is_unknown(self):
        with patch.object(server, "_gpu", return_value=dict(NO_GPU)):
            health = server.health(fresh=1)
        self.assertIsNone(health["vram_free_mb"])
        self.assertIsNone(health["vram_sampled_at"])

    def test_a_poll_after_the_window_samples_again(self):
        with patch.object(server, "_gpu", side_effect=[gpu(1000), gpu(2000)]) as sampled:
            self.assertEqual(server.health()["vram_free_mb"], 1000)
            server._sys_cache["at"] -= 4          # older than the 3 s window
            self.assertEqual(server.health()["vram_free_mb"], 2000)
        self.assertEqual(sampled.call_count, 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
