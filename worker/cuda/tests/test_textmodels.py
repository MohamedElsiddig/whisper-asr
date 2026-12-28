#!/usr/bin/env python3
"""Tests for the built-in text model's VRAM policy and its `/health` block (#44 stage 1).

    cd worker/cuda
    docker run --rm -v "$PWD:/work" -w /work --entrypoint /usr/src/.venv/bin/python3 \
        whisper-asr-api:local -m unittest discover -s tests -v

No GPU, no llama.cpp, no download: the policy is a pure function, a GGUF is a sparse file at its pinned
size, and the runtime probe is patched (the `llama-server` binary is only present in the built image).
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

        A large model is 3.09 GB of weights (2944 MB); its CUDA context is *not* what a swap releases, so the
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
                          p["headroom_mb"]), (6000, 11500, 12000, 4500))
        self.assertEqual(p["need_mb"], textmodels.need_mb("text-qwen3.5-2b-q4"))
        # the 2B's own need at the 16K default: its 2 134 MB peak + the 1 700 MB runtime reserve
        self.assertEqual(p["need_mb"], 1674 + 300)          # the 2B's measured peak + its 300 MB margin

    def test_the_runtime_reserve_env_applies_to_need_mb(self):
        two, four = "text-qwen3.5-2b-q4", "text-qwen3.5-4b-q4"
        before = (textmodels.need_mb(two), textmodels.need_mb(four))
        with patch.dict(os.environ, {"TEXT_RUNTIME_RESERVE_MB": "50"}):
            self.assertEqual(textmodels.need_mb(two), textmodels.peak_mb(two) + 50)
            self.assertEqual(textmodels.need_mb(four), textmodels.peak_mb(four) + 50)
            self.assertEqual(textmodels.policy(8188)["need_mb"], textmodels.need_mb(two))
        self.assertEqual((textmodels.need_mb(two), textmodels.need_mb(four)), before)
        self.assertEqual(before[0] - textmodels.peak_mb(two), 300)     # the 2B's measured margin
        self.assertEqual(before[1] - textmodels.peak_mb(four), textmodels.RUNTIME_RESERVE_MB)

    def test_9b_rows_need_the_12_gb_band(self):
        nine = "text-qwen3.5-9b-q4"
        distill = "text-qwen3.8-9b-q4"
        self.assertEqual(textmodels.min_total_mb(nine), 12000)
        self.assertEqual(textmodels.min_total_mb(distill), 12000)
        self.assertFalse(textmodels.allowed(nine, 8188))          # the owner's 8 GB card
        self.assertFalse(textmodels.allowed(nine, 11999))         # one MB under the band
        self.assertTrue(textmodels.allowed(nine, 12000))          # room band, allowed
        self.assertFalse(textmodels.allowed(distill, 8188))
        self.assertTrue(textmodels.allowed("text-qwen3.5-2b-q4", 8188))
        self.assertFalse(textmodels.allowed("text-qwen3.5-2b-q4", 4096))     # off band
        self.assertFalse(textmodels.allowed("text-qwen3.5-2b-q4", None))
        # the guard also blocks a model on a card that cannot free enough of it
        self.assertFalse(textmodels.allowed("text-qwen3.5-2b-q4", 8188, whisper_worst_mb=3844))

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
        with patch.dict(os.environ, {"TEXT_LARGE_TOTAL_MB": "13000"}):
            self.assertFalse(textmodels.allowed("text-qwen3.5-9b-q4", 12282))
            self.assertTrue(textmodels.allowed("text-qwen3.5-9b-q4", 13000))

    def test_bad_env_values_fall_back_instead_of_breaking_health(self):
        with patch.dict(os.environ, {"TEXT_MIN_TOTAL_MB": "soon", "TEXT_HEADROOM_MB": "-1"}):
            with self.assertLogs("asr-api.textmodels", level="WARNING"):
                th = textmodels.thresholds()
            self.assertEqual((th["min_total_mb"], th["headroom_mb"]), (6000, 4500))
            self.assertEqual(textmodels.policy(4096)["band"], "off")


class RegistryTest(unittest.TestCase):
    IDS = ["text-qwen3.5-2b-q4", "text-qwen3.5-4b-q4", "text-qwen3.5-9b-q4",
           "text-qwen3.8-4b-q4", "text-qwen3.8-9b-q4"]

    def test_resolve(self):
        # the card's keys
        self.assertEqual(textmodels.resolve("3.5-2b"), "text-qwen3.5-2b-q4")
        self.assertEqual(textmodels.resolve("3.5-4b"), "text-qwen3.5-4b-q4")
        self.assertEqual(textmodels.resolve("3.5-9b"), "text-qwen3.5-9b-q4")
        self.assertEqual(textmodels.resolve("3.8-4b"), "text-qwen3.8-4b-q4")
        self.assertEqual(textmodels.resolve("3.8-9b"), "text-qwen3.8-9b-q4")
        # labels and repos
        self.assertEqual(textmodels.resolve("qwen3.5-4b-instruct"), "text-qwen3.5-4b-q4")
        self.assertEqual(textmodels.resolve("Qwen3.5-2B-Instruct"), "text-qwen3.5-2b-q4")
        self.assertEqual(textmodels.resolve("unsloth/Qwen3.5-9B-GGUF"), "text-qwen3.5-9b-q4")
        self.assertEqual(textmodels.resolve("qwen3.8-4b-distill"), "text-qwen3.8-4b-q4")

    def test_every_retired_2_5_name_resolves_to_the_2b(self):
        """The 2.5 rows are gone; an old saved setting must still point at a real, loadable model."""
        two_b = "text-qwen3.5-2b-q4"
        for legacy in ("2.5-3b", "2.5-7b", "3b", "7b", "qwen2.5-3b", "qwen2.5-3b-instruct",
                       "qwen2.5-7b", "qwen2.5-7b-instruct", "text-qwen2.5-3b-q4",
                       "text-qwen2.5-7b-q4", "qwen/qwen2.5-3b-instruct-gguf",
                       "qwen/qwen2.5-7b-instruct-gguf", "Qwen2.5-7B-Instruct", "  3b  "):
            self.assertEqual(textmodels.resolve(legacy), two_b, legacy)
        self.assertNotIn("text-qwen2.5-3b-q4", textmodels.MODELS)
        self.assertNotIn("text-qwen2.5-7b-q4", textmodels.MODELS)
        for bad in ("", None, "llama3", 7, "3.5"):
            self.assertIsNone(textmodels.resolve(bad))

    def test_registry_shape(self):
        self.assertEqual(list(textmodels.MODELS), self.IDS)          # exactly five rows, no 2.5
        self.assertEqual(textmodels.DEFAULT_ID, "text-qwen3.5-2b-q4")
        self.assertEqual(textmodels.default_id(), "text-qwen3.5-2b-q4")
        self.assertEqual(textmodels.ids(), self.IDS)                 # default first (8 GB card)
        two = textmodels.get("text-qwen3.5-2b-q4")
        self.assertEqual((two.key, two.label, two.quant), ("3.5-2b", "qwen3.5-2b-instruct", "Q4_K_M"))
        self.assertEqual((two.repo, two.size_bytes), ("unsloth/Qwen3.5-2B-GGUF", 1_280_835_840))
        self.assertEqual(len(two.files), 1)                          # single-file Q4_K_M
        self.assertEqual(textmodels.path(two.id).name, "Qwen3.5-2B-Q4_K_M.gguf")
        self.assertEqual(two.licence, "Apache-2.0")
        self.assertTrue(two.community)
        self.assertFalse(two.experimental and two.thinking_default and two.requires_strip)
        self.assertIsNone(two.languages)
        self.assertEqual(two.suggest_min_total_mb, 6000)
        self.assertEqual(two.runtime, "llama.cpp")
        four = textmodels.get("text-qwen3.5-4b-q4")
        self.assertEqual((four.key, four.size_bytes), ("3.5-4b", 2_740_937_888))
        self.assertEqual(four.suggest_min_total_mb, 11500)
        nine = textmodels.get("text-qwen3.5-9b-q4")
        self.assertEqual((nine.key, nine.size_bytes), ("3.5-9b", 5_680_522_464))
        self.assertEqual(nine.min_band, "large_total_mb")
        self.assertEqual(textmodels.min_total_mb(nine.id), 12000)
        self.assertEqual(textmodels.min_total_mb("text-qwen3.5-2b-q4"), 6000)
        self.assertEqual(textmodels.min_total_mb("text-qwen3.5-4b-q4"), 6000)
        with self.assertRaises(textmodels.UnknownTextModel):
            textmodels.get("nope")

    def test_the_3_8_rows_are_labelled_distills(self):
        for model_id, key, size in (("text-qwen3.8-4b-q4", "3.8-4b", 2_783_446_304),
                                    ("text-qwen3.8-9b-q4", "3.8-9b", 5_780_090_176)):
            known = textmodels.get(model_id)
            self.assertEqual((known.key, known.size_bytes), (key, size))
            self.assertTrue(known.community)
            self.assertTrue(known.experimental)
            self.assertEqual(known.languages, "English only")
            self.assertTrue(known.thinking_default)
            self.assertTrue(known.requires_strip)
            self.assertEqual(known.suggest_min_total_mb, 0)          # a reasoning distill is never Suggested
        self.assertEqual(textmodels.min_total_mb("text-qwen3.8-9b-q4"), 12000)
        self.assertEqual(textmodels.min_total_mb("text-qwen3.8-4b-q4"), 6000)

    def test_installed_checks_every_pinned_file_at_its_size(self):
        root = tempfile.mkdtemp(prefix="text-models-")
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        with patch.dict(os.environ, {"TEXT_MODELS_DIR": root}):
            model_id = "text-qwen3.5-2b-q4"
            known = textmodels.get(model_id)
            self.assertFalse(textmodels.installed(model_id))
            self.assertIsNone(textmodels.size_on_disk(model_id))
            sparse(textmodels.folder(model_id) / known.files[0][0], known.files[0][1])
            self.assertTrue(textmodels.installed(model_id))
            self.assertEqual(textmodels.size_on_disk(model_id), known.size_bytes)
            # a truncated file is not installed
            os.truncate(textmodels.folder(model_id) / known.files[0][0], 12)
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
            # 47b: the Suggested row is published first, so a 12 GB card leads with the 4B it recommends;
            # everything else keeps the registry order.
            self.assertEqual([r["id"] for r in rows],
                             ["text-qwen3.5-4b-q4", "text-qwen3.5-2b-q4", "text-qwen3.5-9b-q4",
                              "text-qwen3.8-4b-q4", "text-qwen3.8-9b-q4"])
            four, two, nine, distill, distill_nine = rows
            self.assertEqual([r["key"] for r in rows],
                             ["3.5-4b", "3.5-2b", "3.5-9b", "3.8-4b", "3.8-9b"])
            self.assertTrue(two["default"])
            self.assertFalse(two["installed"])
            self.assertFalse(two["loaded"])
            self.assertTrue(two["allowed"])
            self.assertTrue(four["allowed"])
            self.assertTrue(nine["allowed"])                # a 12 GB card reaches the 12 GB band
            self.assertEqual(two["size_bytes"], 1_280_835_840)
            self.assertEqual(two["disk_mb"], 1222)              # the pinned size, in whole MB (#47a)
            self.assertEqual(two["kv_mb_per_1k"], 14)           # the KV slope the Custom panel uses (#47g)
            self.assertEqual(two["download"]["status"], "idle")
            self.assertEqual(set(two), {
                "id", "key", "label", "quant", "repo", "size_bytes", "disk_mb", "peak_mb", "need_mb",
                "kv_mb", "kv_mb_per_1k", "min_total_mb", "suggest_min_total_mb", "licence", "runtime",
                "community", "experimental", "languages", "thinking_default", "requires_strip", "installed",
                "verified", "checksum_checked", "loaded", "default", "allowed", "path", "download",
                "suggested",
                # #49: additive, and every default here is "not a custom model"
                "custom", "group", "revision", "arch", "context_length", "licence_name", "licence_url",
                "vram_estimated", "vram_unknown", "blocked_reason"})
            known = textmodels.get("text-qwen3.5-2b-q4")
            sparse(textmodels.path("text-qwen3.5-2b-q4"), known.size_bytes)
            # 47b: on a 12 GB card the 4B leads the list, so the 2B row is picked by key, not by index
            two = next(r for r in textmodels.models_info(12282, loaded=["text-qwen3.5-2b-q4"])
                       if r["key"] == "3.5-2b")
            self.assertTrue(two["installed"] and two["verified"] and two["loaded"])
            self.assertEqual(two["disk_mb"], 1222)              # installed: the bytes really on disk
            # the sha256 is only read after a download, so "checksum verified" is never claimed yet
            self.assertFalse(two["checksum_checked"])

    def test_the_2b_row_on_an_8gb_card(self):
        """The row the owner's laptop renders, field by field (the 8 GB / 16K default case)."""
        root = tempfile.mkdtemp(prefix="text-models-")
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        with patch.dict(os.environ, {"TEXT_MODELS_DIR": root}):
            row = textmodels.models_info(OWNER_CARD_MB)[0]
            expected = {
                "id": "text-qwen3.5-2b-q4", "key": "3.5-2b", "label": "qwen3.5-2b-instruct",
                "quant": "Q4_K_M", "repo": "unsloth/Qwen3.5-2B-GGUF",
                "size_bytes": 1_280_835_840, "disk_mb": 1222, "peak_mb": 1674, "need_mb": 1974,
                "kv_mb": 224, "kv_mb_per_1k": 14,
                "min_total_mb": 6000, "suggest_min_total_mb": 6000, "licence": "Apache-2.0",
                "runtime": "llama.cpp", "community": True, "experimental": False, "languages": None,
                "thinking_default": False, "requires_strip": False, "installed": False,
                "verified": False, "checksum_checked": False, "loaded": False, "default": True,
                "allowed": True, "suggested": True,
                "path": str(Path(root) / "text-qwen3.5-2b-q4" / "Qwen3.5-2B-Q4_K_M.gguf"),
                "download": {"status": "idle", "model_id": None, "bytes": 0, "total": None,
                             "error": None},
                # #49: the additive custom-model fields, all empty on a built-in row
                "custom": False, "group": None, "revision": None, "arch": None, "context_length": None,
                "licence_name": None, "licence_url": None, "vram_estimated": False,
                "vram_unknown": False, "blocked_reason": None,
            }
            self.assertEqual(row, expected)

    def test_suggested_is_computed_for_the_card(self):
        """One row, never two: the 2B on 8 GB, the 4B on a 12 GB card, nothing when the card is off."""
        root = tempfile.mkdtemp(prefix="text-models-")
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        with patch.dict(os.environ, {"TEXT_MODELS_DIR": root}):
            rows = textmodels.models_info(OWNER_CARD_MB)
            self.assertEqual([r["key"] for r in rows if r["suggested"]], ["3.5-2b"])
            four = next(r for r in rows if r["key"] == "3.5-4b")
            self.assertTrue(four["allowed"])                 # listed and usable ...
            self.assertFalse(four["suggested"])              # ... but not what the card recommends
            self.assertEqual([r["key"] for r in textmodels.models_info(12282) if r["suggested"]],
                             ["3.5-4b"])
            self.assertEqual([r["suggested"] for r in textmodels.models_info(4096)], [False] * 5)
            self.assertEqual([r["suggested"] for r in textmodels.models_info(None)], [False] * 5)
            # the reasoning distills are never Suggested, even when their VRAM would allow it
            for total in (8188, 12282, 16384, 24576):
                suggested = [r["key"] for r in textmodels.models_info(total) if r["suggested"]]
                self.assertEqual(len(suggested), 1, total)
                self.assertNotIn("3.8-4b", suggested, total)
                self.assertNotIn("3.8-9b", suggested, total)

    def test_the_suggested_row_is_published_first(self):
        """47b: the chip belongs on the top row, so a 12 GB card leads with its 4B and 8 GB is unchanged."""
        root = tempfile.mkdtemp(prefix="text-models-")
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        with patch.dict(os.environ, {"TEXT_MODELS_DIR": root}):
            # the owner's 8 GB card: the 2B is already first, and nothing moves
            self.assertEqual([r["key"] for r in textmodels.models_info(OWNER_CARD_MB)],
                             ["3.5-2b", "3.5-4b", "3.5-9b", "3.8-4b", "3.8-9b"])
            # a 12 GB card suggests the 4B: it moves to index 0, the rest keep the registry order
            big = textmodels.models_info(12282)
            self.assertEqual([r["key"] for r in big],
                             ["3.5-4b", "3.5-2b", "3.5-9b", "3.8-4b", "3.8-9b"])
            self.assertTrue(big[0]["suggested"])
            self.assertEqual([r["key"] for r in big if r["suggested"]], ["3.5-4b"])
            # a card that suggests nothing keeps the plain registry order
            self.assertEqual([r["key"] for r in textmodels.models_info(4096)],
                             ["3.5-2b", "3.5-4b", "3.5-9b", "3.8-4b", "3.8-9b"])
            self.assertEqual([r["key"] for r in textmodels.models_info(None)],
                             ["3.5-2b", "3.5-4b", "3.5-9b", "3.8-4b", "3.8-9b"])

    def test_no_fit_reason_uses_the_cards_own_gb(self):
        """The sentence divides by 1 024 like every other figure, so it agrees with the card's own GB."""
        root = tempfile.mkdtemp(prefix="text-models-")
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        with patch.dict(os.environ, {"TEXT_MODELS_DIR": root}):
            rows = textmodels.models_info(4096)
            # 6 000 MB is what the card renders as 5.9 GB (`_gb`), not 6.0
            self.assertEqual(textmodels.no_fit_reason(rows),
                             "No built-in clean-up model fits this card — the smallest needs "
                             "5.9 GB of GPU memory.")
            self.assertIn("5.9 GB", textmodels.suggestion(rows, 4096)[1])
            # no rows at all: one honest sentence, never an exception
            self.assertEqual(textmodels.no_fit_reason([]),
                             "No built-in clean-up model fits this card.")
            # a reasoning row never sets the floor (it is never Suggested)
            self.assertEqual(textmodels.no_fit_reason([{"min_total_mb": 6000, "requires_strip": True},
                                                      {"min_total_mb": 12000}]),
                             "No built-in clean-up model fits this card — the smallest needs "
                             "11.7 GB of GPU memory.")


class ContextRangeTest(unittest.TestCase):
    """#47g: a typed context is snapped down to a 256-token block inside 8K-64K, never clamped."""

    def test_snap_n_ctx(self):
        self.assertEqual(textmodels.snap_n_ctx(8192), 8192)
        self.assertEqual(textmodels.snap_n_ctx(16385), 16384)
        self.assertEqual(textmodels.snap_n_ctx(65536), 65536)
        self.assertEqual(textmodels.snap_n_ctx(40000), 39936)          # 156 x 256, never 40192
        for bad in (4096, 65537, 0, -8192, True, False, 16384.0, "16384", None):
            with self.assertRaises(ValueError, msg=bad) as caught:
                textmodels.snap_n_ctx(bad)
            self.assertEqual(str(caught.exception), textmodels.N_CTX_SENTENCE)

    def test_the_range_constants(self):
        self.assertEqual((textmodels.N_CTX_MIN, textmodels.N_CTX_MAX, textmodels.N_CTX_STEP),
                         (8192, 65536, 256))
        self.assertEqual(textmodels.N_CTX_SENTENCE,
                         "n_ctx must be between 8192 and 65536 tokens, in steps of 256")
        # the presets are untouched: the quick choices are still 8K / 16K / 32K
        self.assertEqual(textmodels.CTX_OPTIONS, (8192, 16384, 32768))

    def test_max_fitting_n_ctx(self):
        # the 2B: base 1450 MB + ceil(14 x n / 1024), the L13 child's measured slope. 2 000 MB free -> 40 192
        # tokens (peak 2 000); one block more (40 448) is 2 003 MB and would not fit.
        two = "text-qwen3.5-2b-q4"
        self.assertEqual(textmodels.max_fitting_n_ctx(two, 2000), 40192)
        self.assertEqual(textmodels.max_fitting_n_ctx(two, textmodels.peak_mb(two, 26624)), 26624)
        self.assertEqual(textmodels.max_fitting_n_ctx(two, 1562), 8192)       # exactly the 8K peak
        self.assertIsNone(textmodels.max_fitting_n_ctx(two, 1561))            # not even 8K fits
        self.assertIsNone(textmodels.max_fitting_n_ctx(two, 0))
        self.assertIsNone(textmodels.max_fitting_n_ctx(two, None))
        self.assertIsNone(textmodels.max_fitting_n_ctx(two, "lots"))
        self.assertIsNone(textmodels.max_fitting_n_ctx(two, True))
        self.assertEqual(textmodels.max_fitting_n_ctx(two, 99999), 65536)      # the model's own ceiling
        self.assertEqual(textmodels.max_fitting_n_ctx(two, 2346), 65536)      # the 64K peak exactly
        self.assertEqual(textmodels.max_fitting_n_ctx(two, 2345), 65280)      # one block short of 64K
        # every answer is an offered context: inside the range and on a 256-token block
        for available in (1600, 1800, 2000, 2200, 4000, 5000):
            n_ctx = textmodels.max_fitting_n_ctx(two, available)
            self.assertIsNotNone(n_ctx, available)
            self.assertEqual(n_ctx % textmodels.N_CTX_STEP, 0)
            self.assertTrue(textmodels.N_CTX_MIN <= n_ctx <= textmodels.N_CTX_MAX)
            self.assertLessEqual(textmodels.peak_mb(two, n_ctx), available)

    def test_suggestion_reasons(self):
        root = tempfile.mkdtemp(prefix="text-models-")
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        with patch.dict(os.environ, {"TEXT_MODELS_DIR": root}):
            rows = textmodels.models_info(OWNER_CARD_MB)
            self.assertEqual(textmodels.suggestion(rows, OWNER_CARD_MB), ("3.5-2b", None))
            self.assertEqual(textmodels.suggestion(rows, None), (None, textmodels.UNKNOWN_REASON))
            self.assertEqual(textmodels.suggestion(rows, "lots"), (None, textmodels.UNKNOWN_REASON))
            self.assertEqual(textmodels.suggestion(rows, 0), (None, textmodels.UNKNOWN_REASON))
            self.assertEqual(textmodels.suggestion(textmodels.models_info(4096), 4096),
                             (None, "No built-in clean-up model fits this card — the smallest needs "
                                     "5.9 GB of GPU memory."))
            # nothing fits on an empty registry either: still a sentence, never an exception
            self.assertEqual(textmodels.suggestion([], 8192),
                             (None, "No built-in clean-up model fits this card."))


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
        known = textmodels.get("text-qwen3.5-2b-q4")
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
            rt.load("text-qwen3.5-2b-q4")
        self.assertEqual(self.loaded, [])

    def test_switching_models_unloads_the_old_one_first(self):
        """Two GGUFs must never be resident: a 2B→9B switch has to release before it allocates."""
        events = []

        def loader(model_id):
            events.append(("load", model_id, rt.loaded))
            return object()

        two = textmodels.get("text-qwen3.5-2b-q4")
        nine = textmodels.get("text-qwen3.5-9b-q4")
        for known in (two, nine):
            for name, size, _sha in known.files:
                sparse(textmodels.folder(known.id) / name, size)
        rt = self.runtime(loader=loader)
        rt.load(two.id)
        rt.load(nine.id)
        self.assertEqual(events, [("load", two.id, False), ("load", nine.id, False)])
        self.assertEqual(rt.stats()["model"], nine.id)

    def test_idle_unload(self):
        known = textmodels.get("text-qwen3.5-2b-q4")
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

    def test_probe_reports_a_missing_binary_without_raising(self):
        rt = textruntime.TextRuntime(threading.Lock(), binary=os.path.join(self.root, "no-such-llama-server"))
        caps = rt.capabilities(refresh=True)
        self.assertFalse(caps["installed"])
        self.assertIsNone(caps["gpu_offload"])
        self.assertIn("error", caps)
        self.assertFalse(rt.ready())
        info = rt.info()
        self.assertEqual((info["name"], info["package"]), ("llama.cpp", "llama-server"))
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
            "large-v3-turbo": models.Model("acme/turbo", "large-v3-turbo", 3 * textmodels.MB,
                                           3 * textmodels.MB),
            "large-v3-turbo-ar": models.Model("acme/large", "large-v3-turbo-ar", 5 * textmodels.MB, 5 * textmodels.MB),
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
        repo, _name, total, weights = self.known[model_id][:4]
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
            # #47g: the accepted custom-context range and how far this card's free VRAM reaches
            "n_ctx_min", "n_ctx_max", "n_ctx_step", "max_fitting_n_ctx",
            "max_input_chars", "safe_batch_chars", "context_options",
            "whisper_mb", "whisper_worst_mb", "whisper_need_mb", "runtime", "model", "models",
            "suggested_reason", "models_root", "download", "loaded", "evicted_whisper",
            "unload_whisper", "unload_default",
            # #49: the custom-model caps and budget (additive)
            "custom",
            # 2026-10-26: the swap's other direction (a transcription dropped the text model)
            "evicted_for_transcription", "evicted_for_transcription_at",
            # BUG-11: untracked text children and the supervised child's pid
            "orphans", "pid"})
        self.assertEqual(system["text_model"], block)
        # the custom block is a cap/budget block, not a list of models (those are in `models` below)
        self.assertEqual(set(block["custom"]), {"supported", "used_mb", "total_mb", "models", "max_models",
                                                "max_file_mb", "free_disk_mb",
                                                "supported_architectures"})
        self.assertEqual((block["custom"]["models"], block["custom"]["max_models"]), (0, 5))
        self.assertEqual(block["custom"]["total_mb"], 24 * 1024)
        self.assertEqual(block["custom"]["max_file_mb"], 12 * 1024)
        self.assertEqual(block["band"], "swap")
        self.assertEqual(block["reason"], "8.0 GB VRAM · fits if Whisper is unloaded")
        self.assertEqual((block["total_mb"], block["free_mb"], block["used_mb"]), (8188, 7788, 400))
        self.assertEqual(block["gpu_name"], "NVIDIA GeForce RTX 4070 Laptop GPU")
        self.assertEqual(block["mem_kind"], "vram")
        self.assertEqual(block["model"], "text-qwen3.5-2b-q4")
        self.assertEqual([m["id"] for m in block["models"]],
                         ["text-qwen3.5-2b-q4", "text-qwen3.5-4b-q4", "text-qwen3.5-9b-q4",
                          "text-qwen3.8-4b-q4", "text-qwen3.8-9b-q4"])
        allowed = {m["key"]: m["allowed"] for m in block["models"]}
        self.assertTrue(allowed["3.5-2b"])
        self.assertTrue(allowed["3.5-4b"])                       # 8 GB card: usable, just not Suggested
        self.assertFalse(allowed["3.5-9b"])                      # 8 GB < the 12 GB band
        self.assertFalse(allowed["3.8-9b"])
        self.assertEqual([m["key"] for m in block["models"] if m["suggested"]], ["3.5-2b"])
        self.assertIsNone(block["suggested_reason"])             # a row carries the chip: no sentence
        self.assertEqual(block["download"]["status"], "idle")
        self.assertIsNone(block["loaded"])
        self.assertIs(block["unload_whisper"], True)             # swap band: on by default
        self.assertIs(block["evicted_whisper"], False)
        self.assertIs(block["evicted_for_transcription"], False)
        self.assertIsNone(block["evicted_for_transcription_at"])
        self.assertIsNone(block["whisper_mb"])                   # nothing resident
        self.assertEqual(block["models_root"], self.text_root)
        # #47g: the custom-context range, and how far this card's free figure reaches (capped at the model's
        # own 64K window whatever the card has)
        self.assertEqual((block["n_ctx_min"], block["n_ctx_max"], block["n_ctx_step"]), (8192, 65536, 256))
        two = textmodels.default_id()
        self.assertEqual(block["max_fitting_n_ctx"], textmodels.max_fitting_n_ctx(two, 7788))
        self.assertEqual(block["max_fitting_n_ctx"], 65536)
        rows = {m["key"]: m for m in block["models"]}
        for row in rows.values():
            self.assertIn("disk_mb", row)
            self.assertEqual(row["kv_mb_per_1k"], textmodels.get(row["id"]).kv_mb_per_1k)
            self.assertEqual(row["disk_mb"], int(round(row["size_bytes"] / textmodels.MB)))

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
        self.add_whisper("large-v3-turbo-ar")
        health, _system = self.block()
        self.assertEqual(health["text_model"]["whisper_worst_mb"], 5)        # the larger one wins
        self.assertEqual(health["text_model"]["whisper_need_mb"], 5 + 900)
        # 8188 - 5 MB is way above the headroom, so the band is untouched
        self.assertEqual(health["text_model"]["band"], "swap")

    def test_whisper_mb_is_the_resident_model_not_the_largest(self):
        """`whisper_mb` is what a swap gives back *now*; the band is decided from the worst installed."""
        self.add_whisper("large-v3-turbo")
        self.add_whisper("large-v3-turbo-ar")
        base = server.CACHE.stats()
        for resident, expected in ((["large-v3-turbo"], 3), (["large-v3-turbo-ar"], 5), ([], None)):
            with patch.object(server.CACHE, "stats",
                              lambda ids=resident: dict(base, loaded_models=list(ids))):
                block = self.block()[0]["text_model"]
            self.assertEqual(block["whisper_mb"], expected, resident)
            self.assertEqual(block["whisper_worst_mb"], 5)          # largest installed, always
            self.assertEqual(block["band"], "swap")

    def test_max_fitting_n_ctx_counts_a_swap_cards_whisper(self):
        """#47g: on a `swap` card the Custom panel may count the Whisper a context change would release;
        a `room` card keeps Whisper resident, so only the free figure counts."""
        self.add_whisper("large-v3-turbo")                  # 3 MB of weights, resident below
        two = textmodels.default_id()
        base = server.CACHE.stats()
        # 1 559 MB free is 3 MB short of the 2B's 8K peak (1 562 MB): the swap card reaches 8K because
        # Whisper's 3 MB come back, the room card does not because they do not.
        tight = dict(self.GPU, vram_free_mb=1559, vram_used_mb=6629)
        room = dict(self.GPU, vram_total_mb=12282, vram_free_mb=1559, vram_used_mb=10723)
        resident = dict(base, loaded_models=["large-v3-turbo"])
        with patch.object(server.TEXT_RUNTIME, "_probe", return_value=self.probe()):
            server.TEXT_RUNTIME.capabilities(refresh=True)
            with patch.object(server, "_sys", lambda: dict(tight)):
                with patch.object(server.CACHE, "stats", lambda: dict(resident)):
                    block = server.health()["text_model"]
            self.assertEqual((block["band"], block["whisper_mb"]), ("swap", 3))
            self.assertEqual(block["max_fitting_n_ctx"], 8192)
            with patch.object(server, "_sys", lambda: dict(room)):
                with patch.object(server.CACHE, "stats", lambda: dict(resident)):
                    block = server.health()["text_model"]
            self.assertEqual((block["band"], block["whisper_mb"]), ("room", 3))
            self.assertIsNone(block["max_fitting_n_ctx"])
        self.assertEqual(textmodels.max_fitting_n_ctx(two, 1562), 8192)     # peak of 8K, exactly
        self.assertIsNone(textmodels.max_fitting_n_ctx(two, 1559))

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
        # nothing can be Suggested when the card cannot be read: the block says why, in the approved words
        self.assertFalse(any(m["suggested"] for m in block["models"]))
        self.assertEqual(block["suggested_reason"], textmodels.UNKNOWN_REASON)

    def test_a_card_that_fits_nothing_says_why_nothing_is_suggested(self):
        """The card renders `suggested_reason` verbatim when no row carries the chip (#47, 47b)."""
        tiny = dict(self.GPU, vram_total_mb=4096, vram_free_mb=3600, vram_used_mb=496)
        with patch.object(server, "_sys", lambda: dict(tiny)):
            with patch.object(server.TEXT_RUNTIME, "_probe", return_value=self.probe()):
                server.TEXT_RUNTIME.capabilities(refresh=True)
                block = server.health()["text_model"]
        self.assertEqual(block["band"], "off")
        self.assertFalse(any(m["suggested"] for m in block["models"]))
        self.assertEqual(block["suggested_reason"],
                         "No built-in clean-up model fits this card — the smallest needs "
                         "5.9 GB of GPU memory.")
        # the plain registry order is untouched when there is no Suggested row to move up
        self.assertEqual([m["key"] for m in block["models"]],
                         ["3.5-2b", "3.5-4b", "3.5-9b", "3.8-4b", "3.8-9b"])

    def test_health_answers_while_a_text_model_loads(self):
        """The polled path must never wait on the GPU: the Whisper side already regressed on this once."""
        known = textmodels.get("text-qwen3.5-2b-q4")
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
                                    "remove_blocked_reason", "remove_reason",     # #48 added these four
                                    "need_mb", "last_load_ms",                    # GS-2 added these two
                                    "engine", "languages", "licence",             # P11 added these three
                                    "promptable", "converted", "convertible"})    # #68 added these three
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
        """The 2B's published cost: 1 450 MB of base + 112 / 224 / 448 MB of KV (8K / 16K / 32K).

        `kv_mb` is the only part that grows with the context, so the peak is one straight line and a
        pre-flight can never under-estimate a bigger window. The 2B's slope is the measured one (2026-10-28);
        the 9B's is still an estimate (nothing that large has run on this GPU).
        """
        two = textmodels.get("text-qwen3.5-2b-q4")
        nine = textmodels.get("text-qwen3.5-9b-q4")
        self.assertEqual([two.kv_mb(n) for n in textmodels.CTX_OPTIONS], [112, 224, 448])
        self.assertEqual([nine.kv_mb(n) for n in textmodels.CTX_OPTIONS], [768, 1536, 3072])
        self.assertEqual([two.peak_mb(n) for n in textmodels.CTX_OPTIONS], [1562, 1674, 1898])
        self.assertEqual([nine.peak_mb(n) for n in textmodels.CTX_OPTIONS], [6368, 7136, 8672])
        for n_ctx in textmodels.CTX_OPTIONS:
            self.assertEqual(two.peak_mb(n_ctx), two.base_mb + two.kv_mb(n_ctx))
            self.assertLess(two.peak_mb(n_ctx), nine.peak_mb(n_ctx), n_ctx)
        # the VRAM a load needs = peak + the runtime reserve, and it follows the context
        self.assertEqual(textmodels.need_mb("text-qwen3.5-2b-q4", 8192), 1562 + 300)
        self.assertEqual(textmodels.need_mb("text-qwen3.5-2b-q4"), 1674 + 300)     # the 16K default
        self.assertEqual(textmodels.policy(8188, n_ctx=8192)["need_mb"], 1862)
        self.assertEqual(textmodels.policy(8188, n_ctx=8192)["n_ctx"], 8192)

    def test_context_options_are_published_with_their_cost(self):
        options = textmodels.context_options("text-qwen3.5-2b-q4", 16384)
        self.assertEqual([o["n_ctx"] for o in options], [8192, 16384, 32768])
        self.assertEqual([o["kv_mb"] for o in options], [112, 224, 448])
        self.assertEqual([o["total_mb"] for o in options], [1562, 1674, 1898])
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
        self.assertEqual([o["kv_mb"] for o in block["context_options"]], [112, 224, 448])
        self.assertEqual([o["active"] for o in block["context_options"]], [False, False, True])
        # the row and the block agree: one context, one set of numbers
        row = next(m for m in block["models"] if m["id"] == "text-qwen3.5-2b-q4")
        self.assertEqual(row["peak_mb"], 1898)
        self.assertEqual(block["need_mb"], 1898 + 300)

    def test_the_2b_slope_comes_from_the_measured_loads(self):
        """The slope is not a guess: `kv_mb_per_1k = 24` is the measured 8K -> 64K delta on this 8 GB card.

        `nvidia-smi` above the 205 MB idle baseline, 2026-10-28 (RTX 4070 Laptop, 8 188 MB): 1 840 / 1 936 /
        2 234 / 3 194 MB at 8K / 16K / 32K / 64K. `base_mb` keeps the conservative 1 750 MB intercept (~1 647
        measured), so the predicted peak must stay **above** the measurement and within 15 % of it — an edit
        that starts under-stating a load, or that drifts the slope, fails here.
        """
        two = textmodels.get("text-qwen3.5-2b-q4")
        self.assertEqual((two.base_mb, two.kv_mb_per_1k), (1450, 14))
        self.assertEqual([two.peak_mb(n) for n in (8192, 16384, 32768, 65536)],
                         [1562, 1674, 1898, 2346])
        # L13: the llama-server child, measured at the first three (64K was not re-measured, so it is not checked)
        for n_ctx, measured in ((8192, 1538), (16384, 1642), (32768, 1850)):
            predicted = two.peak_mb(n_ctx)
            self.assertGreaterEqual(predicted, measured, n_ctx)          # the pre-flight never under-states
            self.assertLessEqual(predicted, measured * 1.15, n_ctx)      # ... and is not wildly pessimistic

    def test_the_runtime_publishes_the_custom_context_range(self):
        """#47g: the card may type a value, so the runtime publishes what it may type."""
        info = textruntime.TextRuntime(threading.Lock()).info()
        self.assertEqual((info["n_ctx_min"], info["n_ctx_max"], info["n_ctx_step"]),
                         (textmodels.N_CTX_MIN, textmodels.N_CTX_MAX, textmodels.N_CTX_STEP))
        self.assertEqual((info["n_ctx_min"], info["n_ctx_max"], info["n_ctx_step"]), (8192, 65536, 256))

    def test_a_reasoning_model_gets_less_input_and_a_smaller_reply_budget(self):
        """#47: the thinking block is generated into the same window, so a strip row plans for it."""
        system, n_ctx = "fix these lines", 16384
        plain_chars = textruntime.safe_input_chars(system, n_ctx)
        strip_chars = textruntime.safe_input_chars(system, n_ctx, requires_strip=True)
        self.assertEqual(strip_chars, int(plain_chars * textruntime.STRIP_INPUT_FACTOR))
        self.assertLess(strip_chars, plain_chars)
        user = "x" * 3000
        plain = textruntime.max_reply_tokens(system, user, n_ctx)
        strip = textruntime.max_reply_tokens(system, user, n_ctx, requires_strip=True)
        self.assertEqual(strip, int(plain * textruntime.STRIP_REPLY_SHARE))
        self.assertLess(strip, plain)
        # the defaults stay the plain model: every existing caller is unchanged
        self.assertEqual(textruntime.max_reply_tokens(system, user, n_ctx), plain)
        self.assertEqual(textruntime.safe_input_chars(system, n_ctx),
                         textruntime.safe_input_chars(system, n_ctx, requires_strip=False))


if __name__ == "__main__":
    unittest.main()
