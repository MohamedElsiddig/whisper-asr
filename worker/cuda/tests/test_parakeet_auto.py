#!/usr/bin/env python3
"""Tests for `PARAKEET_PROVIDER=auto` (P11 S1c): short clips on a CPU int8 copy, longer ones on the GPU.

    cd worker/cuda
    docker run --rm -v "$PWD:/work" -w /work --entrypoint /usr/src/.venv/bin/python3 \
        whisper-asr-api:local -m unittest discover -s tests -p 'test_parakeet_auto.py' -v

Reuses `test_parakeet`'s harness (fake engines, tiny stand-in files, a fake card). Every request goes through
the real endpoint, so routing, locks, the cache and the `/health` row are the code under test.
"""
import hashlib
import os
import shutil
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import downloader
import modelcache
import models
import parakeet
import server
from test_parakeet import PARAKEET, REAL_PARAKEET_FILES, WHISPER, FakeEngine, ParakeetHarness, ResidentWhisper
from test_server import wait_for

REAL_SHA256 = dict(models.PARAKEET_SHA256)       # captured before the harness empties the pins


class AutoTest(ParakeetHarness):
    def setUp(self):
        super().setUp()
        env = patch.dict(os.environ, {"PARAKEET_PROVIDER": "auto"})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("PARAKEET_CPU_MAX_S", None)
        self.cpu_engine = FakeEngine()
        self.gpu_engine = FakeEngine()
        self.loads = []                      # ("cpu"|"gpu", path), in order
        self.clock = {"t": 1000.0}
        self.cache = self.auto_cache()
        self.clip(5.0)
        self.make_parakeet()

    def auto_cache(self):
        def cpu_loader(path):
            self.loads.append(("cpu", path))
            return self.cpu_engine.load()

        def gpu_loader(path):
            self.loads.append(("gpu", path))
            return self.gpu_engine.load()

        cache = modelcache.ModelCache(
            self.gpu_lock, "cuda", "float16", max_loaded=1, idle_unload_min=5.0,
            loader=self.whisper_loader, parakeet_loader=gpu_loader, parakeet_cpu_loader=cpu_loader,
            free_mb=self.free_vram, cpu_lock=self.cpu_lock,
        )
        cache._clock = lambda: self.clock["t"]
        p = patch.object(server, "CACHE", cache)
        p.start()
        self.addCleanup(p.stop)
        return cache

    def clip(self, seconds):
        p = patch.object(parakeet, "audio_seconds", lambda path: seconds)
        p.start()
        self.addCleanup(p.stop)

    def set_clip(self, seconds):
        """Change the clip length mid-test (the patch above reads this)."""
        self.clip(seconds)

    # ---------------------------------------------------------------- routing by duration
    def test_route_by_duration(self):
        twin = models.cpu_twin(PARAKEET)
        self.assertNotEqual(twin, PARAKEET)
        self.assertEqual(models.route(PARAKEET, 0.5), twin)
        self.assertEqual(models.route(PARAKEET, 30.0), twin, "the limit itself is a command")
        self.assertEqual(models.route(PARAKEET, 30.01), PARAKEET)
        self.assertEqual(models.route(PARAKEET, 900.0), PARAKEET)
        self.assertEqual(models.route(PARAKEET, None), PARAKEET, "an unknown length never goes to the CPU")
        self.assertEqual(models.route(WHISPER, 5.0), WHISPER, "only Parakeet routes")

    def test_the_cpu_limit_is_configurable_and_validated(self):
        with patch.dict(os.environ, {"PARAKEET_CPU_MAX_S": "10"}):
            self.assertEqual(models.parakeet_cpu_max_s(), 10.0)
            self.assertIsInstance(models.parakeet_cpu_max_s(), int, "whole values stay whole (the contract shows 30)")
        with patch.dict(os.environ, {"PARAKEET_CPU_MAX_S": "7.5"}):
            self.assertEqual(models.parakeet_cpu_max_s(), 7.5)
        self.assertIsInstance(models.parakeet_cpu_max_s(), int)
        with patch.dict(os.environ, {"PARAKEET_CPU_MAX_S": "10"}):
            self.assertEqual(models.route(PARAKEET, 12.0), PARAKEET)
        for bad in ("abc", "-3", "nan", "inf"):
            with patch.dict(os.environ, {"PARAKEET_CPU_MAX_S": bad}):
                self.assertEqual(models.parakeet_cpu_max_s(), 30.0, bad)
        with patch.dict(os.environ, {"PARAKEET_CPU_MAX_S": "0"}):
            self.assertEqual(models.route(PARAKEET, 1.0), PARAKEET, "0 turns the CPU copy off")

    def test_a_command_leaves_the_resident_whisper_alone(self):
        """The point of Q1 = A: with max_loaded=1 and Turbo on the card, a command does not evict it."""
        turbo = ResidentWhisper()
        self.cache._cache[WHISPER] = turbo
        before = self.free_vram()
        res = self.transcribe()
        self.assertEqual(res.status_code, 200)
        self.assertFalse(turbo.dropped)
        self.assertEqual(self.cache.stats()["loaded_models"], [WHISPER])
        self.assertEqual(self.free_vram(), before, "VRAM unchanged")
        self.set_clip(900.0)                      # long audio still swaps, as before (max_loaded=1)
        self.transcribe()
        self.assertTrue(turbo.dropped)
        self.assertEqual(self.cache.stats()["loaded_models"], [PARAKEET])

    def test_a_command_runs_on_the_cpu_and_never_touches_the_card(self):
        calls = []
        self.cache._free_mb = lambda: calls.append(1) or 0        # a card with no room at all
        with patch.object(server, "TEXT_RUNTIME") as text:
            res = self.transcribe()
        self.assertEqual(res.status_code, 200)
        self.assertEqual([kind for kind, _p in self.loads], ["cpu"])
        self.assertEqual(calls, [], "no pre-flight, no nvidia-smi for the CPU copy")
        text.unload.assert_not_called()
        self.assertEqual(self.cache.stats()["loaded_models"], [], "nothing on the card")
        self.assertEqual(self.cache.loaded_ids(), [models.cpu_twin(PARAKEET)])
        self.assertEqual(server._waiting, 0)

    def test_longer_audio_runs_on_the_gpu(self):
        self.set_clip(31.0)
        res = self.transcribe()
        self.assertEqual(res.status_code, 200)
        self.assertEqual([kind for kind, _p in self.loads], ["gpu"])
        self.assertEqual(self.cache.stats()["loaded_models"], [PARAKEET])
        self.assertEqual(self.cache.loaded_ids(), [PARAKEET])

    def test_a_long_clip_plans_the_long_vram_figure(self):
        self.set_clip(900.0)
        self.free["mb"] = 5000                       # not enough for 5,450, enough for 3,800
        res = self.transcribe()
        self.assertEqual(res.status_code, 507)
        self.assertEqual(self.body(res)["detail"], "parakeet_long_audio")
        self.assertEqual(self.loads, [])

    def test_an_unreadable_duration_goes_to_the_gpu(self):
        self.set_clip(None)
        self.transcribe()
        self.assertEqual([kind for kind, _p in self.loads], ["gpu"])

    # ---------------------------------------------------------------- independent caches and locks
    def test_the_two_copies_are_independent(self):
        self.transcribe()                            # 5 s -> CPU
        self.set_clip(60.0)
        self.transcribe()                            # 60 s -> GPU
        self.assertEqual(sorted(kind for kind, _p in self.loads), ["cpu", "gpu"])
        self.assertEqual(self.cache.loaded_ids(), [PARAKEET, models.cpu_twin(PARAKEET)])
        self.assertEqual(self.cache.stats()["loaded_models"], [PARAKEET])

        self.cache.unload(PARAKEET, "test")          # dropping the GPU copy keeps the CPU one
        self.assertEqual(self.cache.loaded_ids(), [models.cpu_twin(PARAKEET)])
        self.assertEqual((self.gpu_engine.unloads, self.cpu_engine.unloads), (1, 0))

        self.set_clip(5.0)
        self.transcribe()                            # the CPU copy is reused, not reloaded
        self.assertEqual([kind for kind, _p in self.loads].count("cpu"), 1)

    def test_a_command_does_not_wait_for_the_gpu_lock(self):
        result = {}
        self.gpu_lock.acquire()                      # a Turbo/large-v3 chunk owns the card
        try:
            worker = threading.Thread(target=lambda: result.update(res=self.transcribe()), daemon=True)
            worker.start()
            worker.join(3)
            self.assertFalse(worker.is_alive(), "the CPU copy waited for the GPU lock")
        finally:
            self.gpu_lock.release()
        self.assertEqual(result["res"].status_code, 200)

    def test_long_audio_does_not_wait_for_the_cpu_lock(self):
        self.set_clip(60.0)
        result = {}
        self.cpu_lock.acquire()                      # a command is running on the CPU copy
        try:
            worker = threading.Thread(target=lambda: result.update(res=self.transcribe()), daemon=True)
            worker.start()
            worker.join(3)
            self.assertFalse(worker.is_alive(), "the GPU copy waited for the CPU lock")
        finally:
            self.cpu_lock.release()
        self.assertEqual(result["res"].status_code, 200)

    def test_locks_per_key(self):
        self.assertIs(server._lock_for(models.cpu_twin(PARAKEET)), self.cpu_lock)
        self.assertIs(server._lock_for(PARAKEET), self.gpu_lock)

    # ---------------------------------------------------------------- idle unload follows the whisper timer
    def test_the_cpu_copy_unloads_on_the_whisper_idle_timer(self):
        self.transcribe()
        twin = models.cpu_twin(PARAKEET)
        self.assertEqual(self.cache.maybe_idle_unload(), [])
        self.clock["t"] += 4 * 60
        self.assertEqual(self.cache.maybe_idle_unload(), [], "not idle for 5 minutes yet")
        self.clock["t"] += 2 * 60
        self.assertEqual(self.cache.maybe_idle_unload(), [twin])
        self.assertEqual(self.cpu_engine.unloads, 1)
        self.assertEqual(self.cache.loaded_ids(), [])
        self.assertIsNone(self.cache.idle_state()["idle_for_s"])

    def test_the_idle_clock_counts_from_the_end_of_the_request(self):
        self.transcribe()
        twin = models.cpu_twin(PARAKEET)
        self.clock["t"] += 4 * 60
        self.cache.touch(twin)
        self.clock["t"] += 4 * 60
        self.assertEqual(self.cache.maybe_idle_unload(), [])
        self.assertEqual(self.cache.idle_state()["models"], [PARAKEET])
        self.assertEqual(self.cache.idle_state()["vram_mb"], 0)

    def test_idle_zero_unloads_the_copy_that_served(self):
        self.cache.idle_unload_min = 0
        self.transcribe()
        self.assertEqual(self.cache.loaded_ids(), [])
        self.assertEqual(self.cpu_engine.unloads, 1)

    # ---------------------------------------------------------------- unload / remove see both copies
    def test_unload_drops_both_copies(self):
        self.transcribe()
        self.set_clip(60.0)
        self.transcribe()
        res = server.model_unload(PARAKEET)
        self.assertIs(res["was_loaded"], True)
        self.assertEqual(self.cache.loaded_ids(), [])
        self.assertEqual((self.gpu_engine.unloads, self.cpu_engine.unloads), (1, 1))
        self.assertEqual([row["loaded"] for row in res["models"] if row["id"] == PARAKEET], [False])

    def test_a_resident_cpu_copy_blocks_the_remove_and_shows_as_loaded(self):
        self.transcribe()
        row = [r for r in server.health()["models"] if r["id"] == PARAKEET][0]
        self.assertIs(row["loaded"], True)
        self.assertFalse(row["can_remove"])
        self.assertEqual(row["remove_blocked_reason"], "in_use")
        res = server.model_delete(PARAKEET)
        self.assertEqual(res.status_code, 409)
        self.assertTrue(models.repo_dir(PARAKEET).is_dir())

    # ---------------------------------------------------------------- /health
    def test_the_health_row_carries_the_routing_facts(self):
        row = [r for r in server.health()["models"] if r["id"] == PARAKEET][0]
        self.assertEqual(row["provider"], "auto")
        self.assertEqual(row["need_mb_long"], 5450)
        self.assertEqual(row["long_audio_s"], 120)
        self.assertEqual(row["cpu_max_audio_s"], 30.0)
        self.assertEqual(row["need_mb"], modelcache.PARAKEET_CUDA_MB)

    def test_the_health_row_follows_the_cpu_limit(self):
        with patch.dict(os.environ, {"PARAKEET_CPU_MAX_S": "12"}):
            row = [r for r in server.health()["models"] if r["id"] == PARAKEET][0]
        self.assertEqual(row["cpu_max_audio_s"], 12.0)

    def test_cuda_and_cpu_rows_are_unchanged(self):
        for provider, cpu in (("cuda", False), ("cpu", True)):
            with patch.dict(os.environ, {"PARAKEET_PROVIDER": provider}):
                row = [r for r in server.health()["models"] if r["id"] == PARAKEET][0]
                self.assertEqual(row["provider"], provider)
                self.assertIsNone(row["cpu_max_audio_s"])
                self.assertEqual(row["need_mb_long"], 5450)
                self.assertEqual(models.runs_on_cpu(PARAKEET), cpu)
                self.assertEqual(models.cache_ids(PARAKEET), (PARAKEET,))
                self.assertEqual(models.route(PARAKEET, 1.0), PARAKEET)
                self.assertEqual(models.parakeet_quantizations(),
                                 ("int8",) if cpu else ("fp32",))

    def test_the_plain_id_is_not_a_cpu_model_under_auto(self):
        self.assertFalse(models.runs_on_cpu(PARAKEET))
        self.assertTrue(models.runs_on_cpu(models.cpu_twin(PARAKEET)))
        self.assertEqual(models.engine(models.cpu_twin(PARAKEET)), "parakeet")
        self.assertIsNone(models.resolve(models.cpu_twin(PARAKEET)), "a client can never ask for the twin")

    # ---------------------------------------------------------------- the engine each loader builds
    def test_the_default_loaders_pick_their_provider(self):
        built = []

        class Spy:
            def __init__(self, path, provider="cuda", vad_path=None):
                built.append(provider)

            def load(self):
                return self

        cache = modelcache.ModelCache(self.gpu_lock, "cuda", "float16", free_mb=self.free_vram)
        with patch.object(parakeet, "ParakeetEngine", Spy):
            cache._load_parakeet("p")
            cache._load_parakeet_cpu("p")
        self.assertEqual(built, ["cuda", "cpu"])
        built.clear()
        with patch.object(parakeet, "ParakeetEngine", Spy), patch.dict(os.environ, {"PARAKEET_PROVIDER": "cpu"}):
            cache._load_parakeet("p")
        self.assertEqual(built, ["cpu"], "provider=cpu still loads the plain id on the CPU")


class AutoDownloadTest(ParakeetHarness):
    def setUp(self):
        super().setUp()
        env = patch.dict(os.environ, {"PARAKEET_PROVIDER": "auto"})
        env.start()
        self.addCleanup(env.stop)

    def test_auto_fetches_both_file_sets_once_each(self):
        with patch.object(models, "PARAKEET_FILES", REAL_PARAKEET_FILES):
            names = [n for n, _s in models.parakeet_files()]
            self.assertEqual(len(names), len(set(names)), "the shared files are listed once")
            self.assertIn("encoder-model.onnx.data", names)
            self.assertIn("encoder-model.int8.onnx", names)
            # int8 661,191,781 + fp32 2,512,992,566 - config.json (97) and vocab.txt (9,384) counted twice
            self.assertEqual(models.parakeet_bytes(), 661_191_781 + 2_512_992_566 - 97 - 9_384)
            self.assertEqual(models.parakeet_weights_bytes(), 2_512_992_566, "a session holds one set")
        specs = models.download_specs(PARAKEET)
        self.assertEqual([s["repo_id"] for s in specs], [models.PARAKEET_REPO, models.VAD_REPO])
        patterns = specs[0]["allow_patterns"]
        for pattern in ("encoder-model.onnx.data", "encoder-model?int8.onnx", "decoder_joint-model.onnx",
                        "decoder_joint-model?int8.onnx", "config.json", "vocab.txt"):
            self.assertIn(pattern, patterns)
        self.assertEqual(len(patterns), len(set(patterns)))
        self.assertEqual(specs[0]["revision"], models.PARAKEET_REVISION)
        self.assertEqual(len(models.PARAKEET_REVISION), 40)

    def test_cuda_and_cpu_downloads_are_unchanged(self):
        for provider, want in (("cuda", "encoder-model.onnx"), ("cpu", "encoder-model?int8.onnx")):
            with patch.dict(os.environ, {"PARAKEET_PROVIDER": provider}):
                patterns = models.download_specs(PARAKEET)[0]["allow_patterns"]
                other = "encoder-model?int8.onnx" if provider == "cuda" else "encoder-model.onnx"
                self.assertIn(want, patterns)
                self.assertNotIn(other, patterns)

    def test_one_file_set_is_not_enough_under_auto(self):
        folder = self.make_parakeet()
        self.assertTrue(models.present(PARAKEET))
        (folder / "encoder-model.int8.onnx").unlink()
        self.assertFalse(models.present(PARAKEET), "the CPU copy's files are required")
        with patch.dict(os.environ, {"PARAKEET_PROVIDER": "cuda"}):
            self.assertTrue(models.present(PARAKEET), "cuda only needs its own set")

    def test_the_pins_cover_every_lfs_file(self):
        self.assertEqual(set(REAL_SHA256),
                         {"encoder-model.int8.onnx", "decoder_joint-model.int8.onnx", "encoder-model.onnx",
                          "encoder-model.onnx.data", "decoder_joint-model.onnx"})
        for digest in REAL_SHA256.values():
            self.assertRegex(digest, r"^[0-9a-f]{64}$")

    def _pin_to_content(self, folder: Path):
        pins = {}
        for name, _size in models.parakeet_files():
            if name.endswith(".onnx") or name.endswith(".data"):
                pins[name] = hashlib.sha256((folder / name).read_bytes()).hexdigest()
        return patch.object(models, "PARAKEET_SHA256", pins)

    def test_a_download_with_matching_hashes_is_done(self):
        def runner(specs, root):
            self.make_parakeet()
            return 0, ""

        dl = downloader.Downloader(runner=runner)
        folder = self.make_parakeet()
        with self._pin_to_content(folder):
            self.assertEqual(models.verify_sha256(PARAKEET), [])
            shutil.rmtree(models.repo_dir(PARAKEET))
            dl.start(PARAKEET)
            self.assertTrue(wait_for(lambda: dl.snapshot()["status"] == "done"), dl.snapshot())
        self.assertTrue(models.present(PARAKEET))

    def test_a_hash_mismatch_fails_the_download_and_removes_it(self):
        def runner(specs, root):
            folder = self.make_parakeet()
            (folder / "encoder-model.int8.onnx").write_bytes(b"\1" * 20)       # same size, other bytes
            return 0, ""

        reference = self.make_parakeet()
        with self._pin_to_content(reference):
            shutil.rmtree(models.repo_dir(PARAKEET))
            dl = downloader.Downloader(runner=runner)
            dl.start(PARAKEET)
            self.assertTrue(wait_for(lambda: dl.snapshot()["status"] == "failed"), dl.snapshot())
        state = dl.snapshot()
        self.assertIn("sha256 mismatch", state["error"])
        self.assertIn("encoder-model.int8.onnx", state["error"])
        self.assertFalse(models.present(PARAKEET), "a corrupt model never stays loadable")
        folder = next((models.repo_dir(PARAKEET) / "snapshots").iterdir())
        self.assertFalse((folder / "encoder-model.int8.onnx").exists(), "only the bad file goes")
        self.assertTrue((folder / "encoder-model.onnx.data").is_file(), "the good fp32 set is kept")
        self.assertTrue((folder / "encoder-model.onnx").is_file())

    def test_a_bad_cache_blob_is_removed_with_its_link_and_nothing_else(self):
        folder = self.make_parakeet()
        blobs = models.repo_dir(PARAKEET) / "blobs"
        blobs.mkdir()
        bad = folder / "encoder-model.int8.onnx"
        (blobs / "abc").write_bytes(b"\1" * 20)
        bad.unlink()
        bad.symlink_to(blobs / "abc")
        outside = Path(self.root) / "outside.bin"
        outside.write_bytes(b"keep")
        downloader.Downloader._remove_files(PARAKEET, ["encoder-model.int8.onnx", "../outside.bin"])
        self.assertFalse(bad.is_symlink() or bad.exists())
        self.assertFalse((blobs / "abc").exists())
        self.assertTrue(outside.exists())
        self.assertTrue((folder / "encoder-model.onnx.data").is_file())

    def test_the_cpu_copy_only_remove_message_does_not_say_vram(self):
        self.cache._cpu_cache[models.cpu_twin(PARAKEET)] = FakeEngine().load()
        res = server.model_delete(PARAKEET)
        self.assertEqual(res.status_code, 409)
        error = self.body(res)["error"]
        self.assertIn("loaded on the processor", error)
        self.assertNotIn("VRAM", error)

    def test_verify_ignores_whisper(self):
        self.assertEqual(models.verify_sha256(WHISPER), [])


if __name__ == "__main__":
    unittest.main()
