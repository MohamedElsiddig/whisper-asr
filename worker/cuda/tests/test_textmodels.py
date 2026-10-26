#!/usr/bin/env python3
"""Tests for the built-in text model's VRAM policy and its `/health` block (#44 stage 1).

    cd worker/cuda
    docker run --rm -v "$PWD:/work" -w /work --entrypoint /usr/src/.venv/bin/python3 \
        whisper-asr-api:local -m unittest discover -s tests -v

No GPU, no llama.cpp, no download: the policy is a pure function, a GGUF is a sparse file at its pinned
size, and the runtime probe is patched (the wheel is only *installed* after `Dockerfile.api` ships it).
"""
import os
import shutil
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import models
import server
import textmodels
import textruntime

# The owner's own card: an RTX 4070 Laptop reports 8188 MiB total.
OWNER_CARD_MB = 8188


def sparse(path: Path, size: int) -> None:
    """A file whose `st_size` is `size` but which occupies no disk: `installed()` checks the size."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch()
    os.truncate(path, size)


class PolicyTest(unittest.TestCase):
    """The band table from `p44-textmodel.md` §2 — the owner's approved numbers."""

    def test_no_whisper_installed_band_table(self):
        for total, band in ((4096, "off"), (6144, "swap"), (8188, "swap"), (10240, "swap"),
                            (11500, "room"), (12282, "room"), (16384, "room"), (24576, "room")):
            p = textmodels.policy(total)
            self.assertEqual(p["band"], band, total)
            self.assertEqual(p["total_mb"], total)

    def test_reason_is_the_approved_copy(self):
        # exact strings from the mockup's copy table (§4)
        self.assertEqual(textmodels.policy(8188)["reason"],
                         "8.0 GB VRAM · fits if Whisper is unloaded")
        self.assertEqual(textmodels.policy(12282)["reason"], "12.0 GB VRAM · both models fit")
        self.assertEqual(textmodels.policy(4096)["reason"],
                         "4.0 GB VRAM · too small for the clean-up model")

    def test_unified_memory_wording(self):
        p = textmodels.policy(24576, mem_kind="unified")
        self.assertEqual(p["band"], "room")
        self.assertEqual(p["reason"], "24.0 GB unified memory · both models fit")

    def test_unknown_memory_is_not_guessed(self):
        for value in (None, 0, -1, "lots"):
            p = textmodels.policy(value)
            self.assertEqual(p["band"], "unknown", value)
            self.assertEqual(p["reason"], textmodels.UNKNOWN_REASON)
            self.assertIsNone(p["unload_default"])

    def test_owner_card_stays_usable_with_large_v3_installed(self):
        """The point of #44: an 8 GB card must be `swap`, never `off`, on the owner's own machine.

        `large-v3` is 3.09 GB of weights (2944 MB); its CUDA context is *not* what a swap releases, so the
        guard counts the weights only. Counting `need_mb()` here would report the owner's card as
        "Not available" — the exact bug #44 was approved to fix.
        """
        large_v3_weights_mb = int(3_087_284_237 / textmodels.MB)      # 2944
        turbo_weights_mb = int(1_617_884_929 / textmodels.MB)         # 1542
        self.assertEqual(textmodels.policy(OWNER_CARD_MB, large_v3_weights_mb)["band"], "swap")
        self.assertEqual(textmodels.policy(OWNER_CARD_MB, turbo_weights_mb)["band"], "swap")

    def test_whisper_subtraction_turns_the_card_off(self):
        # total - Whisper < 4.5 GB: a 6 GB card with a 4 GB Whisper cannot hold the clean-up model
        self.assertEqual(textmodels.policy(6144, 4096)["band"], "off")
        self.assertEqual(textmodels.policy(OWNER_CARD_MB, 3844)["band"], "off")
        # ... and exactly at the headroom it still counts as usable
        self.assertEqual(textmodels.policy(OWNER_CARD_MB, OWNER_CARD_MB - 4500)["band"], "swap")
        self.assertEqual(textmodels.policy(OWNER_CARD_MB, OWNER_CARD_MB - 4500 + 1)["band"], "off")

    def test_unload_whisper_default_per_band(self):
        self.assertIs(textmodels.policy(8188)["unload_default"], True)       # swap: on
        self.assertIs(textmodels.policy(12282)["unload_default"], False)     # room: not needed
        self.assertIsNone(textmodels.policy(4096)["unload_default"])         # off: no switch
        self.assertIsNone(textmodels.policy(None)["unload_default"])

    def test_thresholds_are_reported(self):
        p = textmodels.policy(8188)
        self.assertEqual((p["min_total_mb"], p["tight_total_mb"], p["large_total_mb"],
                          p["headroom_mb"]), (6000, 11500, 16000, 4500))
        self.assertEqual(p["need_mb"], textmodels.need_mb("text-qwen2.5-3b-q4"))
        self.assertGreaterEqual(p["need_mb"], p["headroom_mb"] - 100)   # both read as "4.5 GB"

    def test_7b_needs_16_gb(self):
        self.assertTrue(textmodels.allowed("text-qwen2.5-7b-q4", 16384))
        self.assertFalse(textmodels.allowed("text-qwen2.5-7b-q4", 12282))
        self.assertTrue(textmodels.allowed("text-qwen2.5-3b-q4", 8188))
        self.assertFalse(textmodels.allowed("text-qwen2.5-3b-q4", 4096))     # off band
        self.assertFalse(textmodels.allowed("text-qwen2.5-3b-q4", None))
        # the guard also blocks a model on a card that cannot free enough of it
        self.assertFalse(textmodels.allowed("text-qwen2.5-3b-q4", 8188, whisper_worst_mb=3844))

    def test_env_overrides(self):
        with patch.dict(os.environ, {"TEXT_MIN_TOTAL_MB": "10000"}):
            self.assertEqual(textmodels.policy(8188)["band"], "off")
            self.assertEqual(textmodels.policy(10240)["band"], "swap")     # tight default is 11500
            self.assertEqual(textmodels.policy(11500)["band"], "room")
            self.assertEqual(textmodels.thresholds()["min_total_mb"], 10000)
        with patch.dict(os.environ, {"TEXT_TIGHT_TOTAL_MB": "12000", "TEXT_HEADROOM_MB": "9000"}):
            self.assertEqual(textmodels.policy(11500)["band"], "swap")
            self.assertEqual(textmodels.policy(12000)["band"], "room")
            self.assertEqual(textmodels.policy(8188, 1000)["band"], "off")  # 7188 < headroom 9000
        with patch.dict(os.environ, {"TEXT_LARGE_TOTAL_MB": "12000"}):
            self.assertTrue(textmodels.allowed("text-qwen2.5-7b-q4", 12282))

    def test_bad_env_values_fall_back_instead_of_breaking_health(self):
        with patch.dict(os.environ, {"TEXT_MIN_TOTAL_MB": "soon", "TEXT_HEADROOM_MB": "-1"}):
            with self.assertLogs("asr-api.textmodels", level="WARNING"):
                th = textmodels.thresholds()
            self.assertEqual((th["min_total_mb"], th["headroom_mb"]), (6000, 4500))
            self.assertEqual(textmodels.policy(4096)["band"], "off")


class RegistryTest(unittest.TestCase):
    def test_resolve(self):
        self.assertEqual(textmodels.resolve("3b"), "text-qwen2.5-3b-q4")
        self.assertEqual(textmodels.resolve("7b"), "text-qwen2.5-7b-q4")
        self.assertEqual(textmodels.resolve("qwen2.5-7b-instruct"), "text-qwen2.5-7b-q4")
        self.assertEqual(textmodels.resolve("Qwen/Qwen2.5-3B-Instruct-GGUF"), "text-qwen2.5-3b-q4")
        for bad in ("", None, "llama3", 7):
            self.assertIsNone(textmodels.resolve(bad))

    def test_registry_shape(self):
        three = textmodels.get("text-qwen2.5-3b-q4")
        seven = textmodels.get("text-qwen2.5-7b-q4")
        self.assertEqual(three.label, "qwen2.5-3b-instruct")
        self.assertEqual(three.size_bytes, 2_104_932_768)
        self.assertEqual(len(seven.files), 2)                    # the 7B GGUF is split in two shards
        self.assertEqual(textmodels.min_total_mb("text-qwen2.5-7b-q4"), 16000)
        self.assertEqual(textmodels.min_total_mb("text-qwen2.5-3b-q4"), 6000)
        self.assertEqual(three.runtime, "llama.cpp")
        self.assertEqual(textmodels.path("text-qwen2.5-3b-q4").name,
                         "qwen2.5-3b-instruct-q4_k_m.gguf")
        self.assertEqual(textmodels.default_id(), "text-qwen2.5-3b-q4")
        self.assertEqual(textmodels.ids()[0], "text-qwen2.5-3b-q4")
        with self.assertRaises(textmodels.UnknownTextModel):
            textmodels.get("nope")

    def test_installed_checks_every_pinned_file_at_its_size(self):
        root = tempfile.mkdtemp(prefix="text-models-")
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        with patch.dict(os.environ, {"TEXT_MODELS_DIR": root}):
            model_id = "text-qwen2.5-7b-q4"
            known = textmodels.get(model_id)
            self.assertFalse(textmodels.installed(model_id))
            self.assertIsNone(textmodels.size_on_disk(model_id))
            sparse(textmodels.folder(model_id) / known.files[0][0], known.files[0][1])
            self.assertFalse(textmodels.installed(model_id))          # second shard missing
            sparse(textmodels.folder(model_id) / known.files[1][0], known.files[1][1])
            self.assertTrue(textmodels.installed(model_id))
            self.assertEqual(textmodels.size_on_disk(model_id), known.size_bytes)
            # a truncated shard is not installed
            os.truncate(textmodels.folder(model_id) / known.files[1][0], 12)
            self.assertFalse(textmodels.installed(model_id))

    def test_root_follows_the_models_volume(self):
        with patch.object(models, "MODELS_ROOT", "/models"):
            with patch.dict(os.environ, {}, clear=False):
                os.environ.pop("TEXT_MODELS_DIR", None)
                self.assertEqual(str(textmodels.root()), "/models/text")
        with patch.dict(os.environ, {"TEXT_MODELS_DIR": "/elsewhere"}):
            self.assertEqual(str(textmodels.root()), "/elsewhere")

    def test_models_info_rows(self):
        root = tempfile.mkdtemp(prefix="text-models-")
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        with patch.dict(os.environ, {"TEXT_MODELS_DIR": root}):
            rows = textmodels.models_info(12282)
            self.assertEqual([r["id"] for r in rows],
                             ["text-qwen2.5-3b-q4", "text-qwen2.5-7b-q4"])
            three, seven = rows
            self.assertTrue(three["default"])
            self.assertFalse(three["installed"])
            self.assertFalse(three["loaded"])
            self.assertTrue(three["allowed"])
            self.assertFalse(seven["allowed"])           # 12 GB < 16 GB
            self.assertEqual(three["size_bytes"], 2_104_932_768)
            self.assertEqual(three["download"]["status"], "idle")
            self.assertEqual(set(three), {
                "id", "label", "quant", "repo", "size_bytes", "peak_mb", "need_mb", "kv_mb",
                "min_total_mb", "licence", "runtime", "installed", "verified", "checksum_checked",
                "loaded", "default", "allowed", "path", "download"})
            known = textmodels.get("text-qwen2.5-3b-q4")
            sparse(textmodels.path("text-qwen2.5-3b-q4"), known.size_bytes)
            three = textmodels.models_info(12282, loaded=["text-qwen2.5-3b-q4"])[0]
            self.assertTrue(three["installed"] and three["verified"] and three["loaded"])
            # the sha256 is only read after a download, so "checksum verified" is never claimed yet
            self.assertFalse(three["checksum_checked"])


class RuntimeSkeletonTest(unittest.TestCase):
    """The stage-1 hooks only: no route, no real llama.cpp load."""

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="text-models-")
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        patcher = patch.dict(os.environ, {"TEXT_MODELS_DIR": self.root})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.loaded = []

    def runtime(self, idle_unload_min=5.0, loader=None):
        def fake_loader(model_id):
            self.loaded.append(model_id)
            return object()

        return textruntime.TextRuntime(threading.Lock(), idle_unload_min=idle_unload_min,
                                       loader=loader or fake_loader)

    def test_load_and_unload(self):
        known = textmodels.get("text-qwen2.5-3b-q4")
        sparse(textmodels.path(known.id), known.size_bytes)
        rt = self.runtime()
        self.assertFalse(rt.loaded)
        self.assertIsNone(rt.stats()["model"])
        rt.load(known.id)
        rt.load(known.id)                       # cached: one load
        self.assertEqual(self.loaded, [known.id])
        self.assertTrue(rt.loaded)
        self.assertEqual(rt.stats()["model"], known.id)
        self.assertTrue(rt.unload("test"))
        self.assertFalse(rt.unload("again"))    # nothing to do
        self.assertFalse(rt.loaded)

    def test_load_refuses_a_model_that_is_not_on_disk(self):
        rt = self.runtime()
        with self.assertRaises(FileNotFoundError):
            rt.load("text-qwen2.5-3b-q4")
        self.assertEqual(self.loaded, [])

    def test_switching_models_unloads_the_old_one_first(self):
        """Two GGUFs must never be resident: a 3B→7B switch has to release before it allocates."""
        events = []

        def loader(model_id):
            events.append(("load", model_id, rt.loaded))
            return object()

        three = textmodels.get("text-qwen2.5-3b-q4")
        seven = textmodels.get("text-qwen2.5-7b-q4")
        for known in (three, seven):
            for name, size, _sha in known.files:
                sparse(textmodels.folder(known.id) / name, size)
        rt = self.runtime(loader=loader)
        rt.load(three.id)
        rt.load(seven.id)
        self.assertEqual(events, [("load", three.id, False), ("load", seven.id, False)])
        self.assertEqual(rt.stats()["model"], seven.id)

    def test_idle_unload(self):
        known = textmodels.get("text-qwen2.5-3b-q4")
        sparse(textmodels.path(known.id), known.size_bytes)
        rt = self.runtime(idle_unload_min=10)
        rt.load(known.id)
        self.assertFalse(rt.maybe_idle_unload())            # not idle yet
        rt._used -= 10 * 60                                 # pretend ten minutes passed
        self.assertTrue(rt.maybe_idle_unload())
        self.assertFalse(rt.loaded)
        rt.load(known.id)
        rt._used -= 11 * 60
        rt.idle_unload_min = 0                              # 0 disables the idle unload
        self.assertFalse(rt.maybe_idle_unload())
        self.assertTrue(rt.loaded)

    def test_probe_reports_a_missing_wheel_without_raising(self):
        rt = self.runtime()
        with patch.dict("sys.modules", {"llama_cpp": None}):     # `import llama_cpp` -> ImportError
            caps = rt.capabilities(refresh=True)
        self.assertFalse(caps["installed"])
        self.assertIsNone(caps["gpu_offload"])
        self.assertIn("error", caps)
        self.assertFalse(rt.ready())
        info = rt.info()
        self.assertEqual((info["name"], info["package"]), ("llama.cpp", "llama-cpp-python"))
        self.assertFalse(info["installed"])

    def test_supported_needs_the_route_not_only_the_wheel(self):
        """Installed + offload is not enough: `WIRED` is the flag that says the routes exist (stage 2)."""
        rt = self.runtime()
        with patch.object(rt, "_probe", return_value={"installed": True, "version": "0.3.36",
                                                      "gpu_offload": True}):
            caps = rt.capabilities(refresh=True)
            self.assertTrue(caps["gpu_offload"])
            self.assertTrue(textruntime.WIRED, "stage 2 registers /text/generate, so it must be wired")
            self.assertTrue(rt.ready())
            with patch.object(textruntime, "WIRED", False):
                self.assertFalse(rt.ready())


class HealthBlockTest(unittest.TestCase):
    """`/health` and `/api/system` carry the block, and every existing key stays as it was."""

    GPU = {"gpu": "NVIDIA GeForce RTX 4070 Laptop GPU", "vram_used_mb": 400,
           "vram_total_mb": OWNER_CARD_MB, "vram_free_mb": 7788, "util_pct": 3, "temp_c": 48}

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="whisper-models-")
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.text_root = os.path.join(self.root, "text")
        # whisper models: 3 MB weights = 3 MB of "VRAM", enough to see the subtraction
        self.known = {
            "large-v3-turbo": ("acme/turbo", "large-v3-turbo", 3 * textmodels.MB,
                               3 * textmodels.MB),
            "large-v3": ("acme/large", "large-v3", 5 * textmodels.MB, 5 * textmodels.MB),
        }
        self.patches = [
            patch.object(models, "MODELS_ROOT", self.root),
            patch.object(models, "KNOWN", self.known),
            patch.object(server, "JOBS_FILE", os.path.join(self.root, "jobs.jsonl")),
            patch.object(server, "DATA_DIR", self.root),
            patch.object(server, "_sys", lambda: dict(self.GPU)),
            patch.dict(os.environ, {"TEXT_MODELS_DIR": self.text_root}),
        ]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(setattr, server.TEXT_RUNTIME, "evicted_whisper", False)
        self.addCleanup(setattr, server.TEXT_RUNTIME, "_caps", None)
        last_card = dict(server._last_card)
        server._last_card.update(total_mb=None, gpu_name=None)
        self.addCleanup(server._last_card.update, last_card)

    def add_whisper(self, model_id):
        repo, _name, total, weights = self.known[model_id]
        folder = Path(models.repo_dir(model_id)) / "snapshots" / "rev1"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "config.json").write_text("{}")
        (folder / "tokenizer.json").write_text("{}")
        sparse(folder / "model.bin", weights)
        return folder

    def probe(self, installed=True, offload=True):
        return {"installed": installed, "version": "0.3.36" if installed else None,
                "gpu_offload": offload}

    def block(self, **probe):
        with patch.object(server.TEXT_RUNTIME, "_probe", return_value=self.probe(**probe)):
            server.TEXT_RUNTIME.capabilities(refresh=True)
            health = server.health()
            system = server.api_system()
        return health, system

    def test_block_shape(self):
        health, system = self.block()
        block = health["text_model"]
        self.assertEqual(set(block), {
            "supported", "band", "reason", "mem_kind", "gpu_name", "total_mb", "free_mb", "used_mb",
            "min_total_mb", "tight_total_mb", "large_total_mb", "headroom_mb", "need_mb", "n_ctx",
            "max_input_chars", "safe_batch_chars", "context_options",
            "whisper_mb", "whisper_worst_mb", "whisper_need_mb", "runtime", "model", "models",
            "models_root", "download", "loaded", "evicted_whisper", "unload_whisper",
            "unload_default",
            # 2026-10-26: the swap's other direction (a transcription dropped the text model)
            "evicted_for_transcription", "evicted_for_transcription_at"})
        self.assertEqual(system["text_model"], block)
        self.assertEqual(block["band"], "swap")
        self.assertEqual(block["reason"], "8.0 GB VRAM · fits if Whisper is unloaded")
        self.assertEqual((block["total_mb"], block["free_mb"], block["used_mb"]), (8188, 7788, 400))
        self.assertEqual(block["gpu_name"], "NVIDIA GeForce RTX 4070 Laptop GPU")
        self.assertEqual(block["mem_kind"], "vram")
        self.assertEqual(block["model"], "text-qwen2.5-3b-q4")
        self.assertEqual([m["id"] for m in block["models"]],
                         ["text-qwen2.5-3b-q4", "text-qwen2.5-7b-q4"])
        self.assertFalse(block["models"][1]["allowed"])          # 8 GB card: no 7B
        self.assertEqual(block["download"]["status"], "idle")
        self.assertIsNone(block["loaded"])
        self.assertIs(block["unload_whisper"], True)             # swap band: on by default
        self.assertIs(block["evicted_whisper"], False)
        self.assertIs(block["evicted_for_transcription"], False)
        self.assertIsNone(block["evicted_for_transcription_at"])
        self.assertIsNone(block["whisper_mb"])                   # nothing resident
        self.assertEqual(block["models_root"], self.text_root)

    def test_supported_follows_the_wired_flag(self):
        health, _system = self.block()
        self.assertTrue(health["text_model"]["runtime"]["installed"])
        self.assertTrue(health["text_model"]["runtime"]["gpu_offload"])
        self.assertTrue(health["text_model"]["runtime"]["wired"])       # stage 2: the route exists
        self.assertIs(health["text_model"]["supported"], True)
        with patch.object(textruntime, "WIRED", False):
            health, _system = self.block()
        self.assertFalse(health["text_model"]["runtime"]["wired"])
        self.assertIs(health["text_model"]["supported"], False)

    def test_runtime_reports_a_missing_wheel(self):
        health, _system = self.block(installed=False, offload=None)
        runtime = health["text_model"]["runtime"]
        self.assertFalse(runtime["installed"])
        self.assertIsNone(runtime["gpu_offload"])
        self.assertIs(health["text_model"]["supported"], False)

    def test_whisper_worst_is_the_largest_installed_model(self):
        health, _system = self.block()
        self.assertIsNone(health["text_model"]["whisper_worst_mb"])    # nothing installed
        self.assertIsNone(health["text_model"]["whisper_need_mb"])
        self.add_whisper("large-v3-turbo")
        health, _system = self.block()
        self.assertEqual(health["text_model"]["whisper_worst_mb"], 3)
        self.assertEqual(health["text_model"]["whisper_need_mb"], 3 + 900)   # + CUDA context
        self.add_whisper("large-v3")
        health, _system = self.block()
        self.assertEqual(health["text_model"]["whisper_worst_mb"], 5)        # the larger one wins
        self.assertEqual(health["text_model"]["whisper_need_mb"], 5 + 900)
        # 8188 - 5 MB is way above the headroom, so the band is untouched
        self.assertEqual(health["text_model"]["band"], "swap")

    def test_whisper_mb_is_the_resident_model_not_the_largest(self):
        """`whisper_mb` is what a swap gives back *now*; the band is decided from the worst installed."""
        self.add_whisper("large-v3-turbo")
        self.add_whisper("large-v3")
        base = server.CACHE.stats()
        for resident, expected in ((["large-v3-turbo"], 3), (["large-v3"], 5), ([], None)):
            with patch.object(server.CACHE, "stats",
                              lambda ids=resident: dict(base, loaded_models=list(ids))):
                block = self.block()[0]["text_model"]
            self.assertEqual(block["whisper_mb"], expected, resident)
            self.assertEqual(block["whisper_worst_mb"], 5)          # largest installed, always
            self.assertEqual(block["band"], "swap")

    def test_a_timed_out_nvidia_smi_does_not_flip_the_band(self):
        """The last readable card is kept: a 4 s nvidia-smi hiccup must not disable Built-in mid-session."""
        with patch.object(server, "_sys", lambda: dict(self.GPU)):
            with patch.object(server.TEXT_RUNTIME, "_probe", return_value=self.probe()):
                server.TEXT_RUNTIME.capabilities(refresh=True)
                self.assertEqual(server.health()["text_model"]["band"], "swap")   # caches the card
                with patch.object(server, "_sys", lambda: {"gpu": None, "vram_total_mb": None,
                                                           "vram_free_mb": None, "vram_used_mb": None}):
                    block = server.health()["text_model"]
        self.assertEqual(block["band"], "swap")
        self.assertEqual(block["total_mb"], 8188)
        self.assertEqual(block["gpu_name"], "NVIDIA GeForce RTX 4070 Laptop GPU")
        self.assertIsNone(block["free_mb"])                            # the live number is honest: None

    def test_unknown_memory_is_reported_honestly(self):
        missing = dict(self.GPU, gpu=None, vram_total_mb=None, vram_free_mb=None, vram_used_mb=None)
        with patch.object(server, "_sys", lambda: missing):
            with patch.object(server.TEXT_RUNTIME, "_probe", return_value=self.probe()):
                server.TEXT_RUNTIME.capabilities(refresh=True)
                block = server.health()["text_model"]
        self.assertEqual(block["band"], "unknown")
        self.assertEqual(block["reason"], textmodels.UNKNOWN_REASON)
        self.assertIsNone(block["unload_whisper"])
        self.assertFalse(any(m["allowed"] for m in block["models"]))

    def test_health_answers_while_a_text_model_loads(self):
        """The polled path must never wait on the GPU: the Whisper side already regressed on this once."""
        known = textmodels.get("text-qwen2.5-3b-q4")
        sparse(textmodels.path(known.id), known.size_bytes)
        started = threading.Event()

        def loader(model_id):
            started.set()
            time.sleep(1.0)
            return object()

        rt = textruntime.TextRuntime(threading.Lock(), loader=loader)
        with patch.object(server, "TEXT_RUNTIME", rt):
            with patch.object(rt, "_probe", return_value=self.probe()):
                rt.capabilities(refresh=True)
                worker = threading.Thread(target=rt.load, args=(known.id,), daemon=True)
                worker.start()
                try:
                    self.assertTrue(started.wait(5), "the load never started")
                    t0 = time.monotonic()
                    health = server.health()
                    system = server.api_system()
                    elapsed = time.monotonic() - t0
                    self.assertLess(elapsed, 0.5, f"/health + /api/system took {elapsed:.2f}s")
                    self.assertTrue(worker.is_alive(), "the probe waited for the model load")
                finally:
                    worker.join(5)
        self.assertEqual(health["text_model"]["band"], "swap")
        self.assertEqual(system["text_model"]["band"], "swap")

    def test_existing_health_keys_are_unchanged(self):
        health, system = self.block()
        for key in ("status", "backend", "model", "device", "compute_type", "loaded", "models",
                    "loaded_models", "max_loaded", "idle_unload_min", "models_root", "download",
                    "vram_free_mb"):
            self.assertIn(key, health)
        self.assertEqual(health["backend"], "cuda")
        row = next(m for m in health["models"] if m["id"] == "large-v3-turbo")
        self.assertEqual(set(row), {"id", "name", "present", "loaded", "size_bytes", "default",
                                    "downloadable", "disk_mb", "can_remove",
                                    "remove_blocked_reason", "remove_reason"})   # #48 added these four
        self.assertIn("text_model", system)
        self.assertEqual(system["model"], "large-v3-turbo")


class ContextTest(unittest.TestCase):
    """`TEXT_N_CTX` (8K / 16K / 32K, 16K default) and the KV-cache cost the console shows (#44 C1).

    Owner decision 2026-10-24: the context is a choice, not a constant, and it is **not** hard-coded: the
    runtime reads it, the routes derive their limits from it, and `/health` publishes it with the cost of
    every option (LM-Studio-style `16K · +0.6 GB`).
    """

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="text-models-")
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        patcher = patch.dict(os.environ, {"TEXT_MODELS_DIR": self.root})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_offered_contexts_and_the_default(self):
        self.assertEqual(textmodels.CTX_OPTIONS, (8192, 16384, 32768))
        self.assertEqual(textmodels.DEFAULT_N_CTX, 16384)          # not 8192: the app's Arabic batches
        self.assertEqual(textruntime.configured_n_ctx(), 16384)    # need room for the whole reply

    def test_env_picks_one_of_the_options_and_ignores_anything_else(self):
        for value in ("8192", "16384", "32768"):
            with patch.dict(os.environ, {"TEXT_N_CTX": value}):
                self.assertEqual(textruntime.configured_n_ctx(), int(value))
        textruntime._warned_ctx.clear()
        for bad in ("4096", "64000", "lots"):
            with patch.dict(os.environ, {"TEXT_N_CTX": bad}):
                with self.assertLogs("asr-api.textruntime", level="WARNING"):
                    self.assertEqual(textruntime.configured_n_ctx(), 16384)
        with patch.dict(os.environ, {"TEXT_N_CTX": "  "}):     # unset/blank: the default, no warning
            self.assertEqual(textruntime.configured_n_ctx(), 16384)
        textruntime._warned_ctx.clear()

    def test_the_runtime_reads_the_configured_context(self):
        with patch.dict(os.environ, {"TEXT_N_CTX": "32768"}):
            rt = textruntime.TextRuntime(threading.Lock())
        self.assertEqual(rt.n_ctx, 32768)
        info = rt.info()
        self.assertEqual((info["n_ctx"], info["n_ctx_default"], info["n_ctx_options"]),
                         (32768, 16384, [8192, 16384, 32768]))
        self.assertEqual(info["max_input_chars"], textruntime.max_user_chars("", 32768))
        self.assertEqual(info["safe_batch_chars"], textruntime.safe_input_chars("", 32768))
        # an explicit value wins (the per-model setting will pass one)
        self.assertEqual(textruntime.TextRuntime(threading.Lock(), n_ctx=8192).n_ctx, 8192)

    def test_kv_cache_and_footprint_per_context(self):
        """Measured on the real 3B GGUF: 2623 / 3171 / 4291 MB above the idle card (8K / 16K / 32K).

        The published peaks are those numbers rounded up, so a pre-flight never under-estimates.
        """
        three = textmodels.get("text-qwen2.5-3b-q4")
        seven = textmodels.get("text-qwen2.5-7b-q4")
        self.assertEqual([three.kv_mb(n) for n in textmodels.CTX_OPTIONS], [576, 1152, 2304])
        self.assertEqual([seven.kv_mb(n) for n in textmodels.CTX_OPTIONS], [896, 1792, 3584])
        self.assertEqual([three.peak_mb(n) for n in textmodels.CTX_OPTIONS], [2636, 3212, 4364])
        self.assertEqual([seven.peak_mb(n) for n in textmodels.CTX_OPTIONS], [5978, 6874, 8666])
        for n_ctx, measured in zip(textmodels.CTX_OPTIONS, (2623, 3171, 4291)):
            self.assertGreaterEqual(three.peak_mb(n_ctx), measured, n_ctx)   # never optimistic
        # the VRAM a load needs = peak + the runtime reserve, and it follows the context
        self.assertEqual(textmodels.need_mb("text-qwen2.5-3b-q4", 8192), 2636 + 1700)
        self.assertEqual(textmodels.need_mb("text-qwen2.5-3b-q4"), 3212 + 1700)     # the 16K default
        self.assertEqual(textmodels.policy(8188, n_ctx=8192)["need_mb"], 4336)
        self.assertEqual(textmodels.policy(8188, n_ctx=8192)["n_ctx"], 8192)

    def test_context_options_are_published_with_their_cost(self):
        options = textmodels.context_options("text-qwen2.5-3b-q4", 16384)
        self.assertEqual([o["n_ctx"] for o in options], [8192, 16384, 32768])
        self.assertEqual([o["kv_mb"] for o in options], [576, 1152, 2304])
        self.assertEqual([o["total_mb"] for o in options], [2636, 3212, 4364])
        self.assertEqual([o["default"] for o in options], [False, True, False])
        self.assertEqual([o["active"] for o in options], [False, True, False])
        self.assertEqual(set(options[0]), {"n_ctx", "kv_mb", "total_mb", "default", "active"})

    def test_health_publishes_the_active_context_and_the_input_ceiling(self):
        gpu = {"gpu": "NVIDIA GeForce RTX 4070 Laptop GPU", "vram_total_mb": 8188,
               "vram_free_mb": 7788, "vram_used_mb": 400, "util_pct": 3, "temp_c": 48}
        rt = textruntime.TextRuntime(threading.Lock(), n_ctx=32768)
        with patch.object(server, "TEXT_RUNTIME", rt):
            with patch.object(server, "_sys", lambda: dict(gpu)):
                with patch.object(rt, "_probe", return_value={"installed": True, "version": "0.3.16",
                                                              "gpu_offload": True}):
                    rt.capabilities(refresh=True)
                    block = server.health()["text_model"]
        self.assertEqual(block["n_ctx"], 32768)
        self.assertEqual(block["runtime"]["n_ctx"], 32768)
        self.assertEqual(block["max_input_chars"], textruntime.max_user_chars("", 32768))
        self.assertEqual(block["safe_batch_chars"], textruntime.safe_input_chars("", 32768))
        self.assertEqual([o["kv_mb"] for o in block["context_options"]], [576, 1152, 2304])
        self.assertEqual([o["active"] for o in block["context_options"]], [False, False, True])
        # the row and the block agree: one context, one set of numbers
        row = next(m for m in block["models"] if m["id"] == "text-qwen2.5-3b-q4")
        self.assertEqual(row["peak_mb"], 4364)
        self.assertEqual(block["need_mb"], 4364 + 1700)


if __name__ == "__main__":
    unittest.main()
