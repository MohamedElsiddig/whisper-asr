#!/usr/bin/env python3
"""Tests for the TTS registry (stage MT, B1) and the downloader's `registry=` parameter (B2).

    cd worker/cuda
    docker run --rm -v "$PWD:/work" -w /work --entrypoint /usr/src/.venv/bin/python3 \
        whisper-asr-api:local -m unittest discover -s tests -v

No network, no GPU: the files are sparse at their pinned sizes, the downloader gets a fake transport.
"""
import hashlib
import os
import re
import shutil
import tempfile
import unittest
from unittest.mock import patch

import textdownloader
import textmodels
import ttsmodels
from test_textdownload import FakeTransport, wait_for
from ttsfixtures import install

DATA_A = b"GGUF" + bytes(range(256)) * 3
DATA_B = b"GGUF" + bytes(reversed(range(256))) * 2
FAKE_ID = "tts-fake"
FAKE_REV = "0123456789abcdef0123456789abcdef01234567"
FAKE = ttsmodels.TtsModel(
    id=FAKE_ID, label="fake tts", repo="acme/fake-tts-gguf", revision=FAKE_REV,
    files=(("model.gguf", len(DATA_A), hashlib.sha256(DATA_A).hexdigest()),
           ("mmproj-model.gguf", len(DATA_B), hashlib.sha256(DATA_B).hexdigest())),
    vram_mb=100, min_total_mb=6000, licence="other",
)


class RegistryTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="tts-models-")
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        p = patch.dict(os.environ, {"TTS_MODELS_DIR": self.root})
        p.start()
        self.addCleanup(p.stop)

    def test_the_shipped_row_is_pinned_exactly(self):
        row = ttsmodels.get("lfm3-audio-2b-q8")
        self.assertEqual(ttsmodels.DEFAULT_ID, "lfm3-audio-2b-q8")
        self.assertEqual(row.repo, "LiquidAI/LFM3-Audio-2B-GGUF")
        self.assertRegex(row.revision, r"^[0-9a-f]{40}$")
        self.assertEqual(row.revision, "02355c1a141e464a064f2ab2c276638dbcb7f38a")
        self.assertEqual(row.files, (
            ("LFM3-Audio-2B-Q8_0.gguf", 1846236704,
             "d4e36902ba8f0ee7b333596030a59d650f88ac76660b4d9ba5ff77c3c2258fc0"),
            ("mmproj-LFM3-Audio-2B-F16.gguf", 570846400,
             "bd0fce0670c96e405a753f996701dee6568bc6a1318a80091d74fb58f7510d79"),
        ))
        self.assertEqual((row.vram_mb, row.min_total_mb), (3300, 6000))
        self.assertEqual(row.need_mb, 3600)
        self.assertEqual((row.licence, row.licence_name), ("other", "lfm1.0"))
        self.assertEqual(row.size_bytes, 1846236704 + 570846400)
        self.assertEqual((row.model_file, row.mmproj_file),
                         ("LFM3-Audio-2B-Q8_0.gguf", "mmproj-LFM3-Audio-2B-F16.gguf"))
        self.assertNotIn("Q4", row.model_file)          # owner rule: never Q4
        for _name, _size, sha in row.files:
            self.assertRegex(sha, r"^[0-9a-f]{64}$")

    def test_resolve_and_get(self):
        self.assertEqual(ttsmodels.resolve(None), ttsmodels.DEFAULT_ID)
        self.assertEqual(ttsmodels.resolve(""), ttsmodels.DEFAULT_ID)
        self.assertEqual(ttsmodels.resolve("LFM3-AUDIO-2B-Q8"), "lfm3-audio-2b-q8")
        self.assertIsNone(ttsmodels.resolve("lfm3-audio-2b-q4"))
        self.assertIsNone(ttsmodels.resolve(42))
        with self.assertRaises(ttsmodels.UnknownTtsModel):
            ttsmodels.get("nope")

    def test_files_live_under_tts_models_dir(self):
        self.assertEqual(str(ttsmodels.folder(ttsmodels.DEFAULT_ID)),
                         os.path.join(self.root, ttsmodels.DEFAULT_ID))
        self.assertTrue(str(ttsmodels.mmproj_path(ttsmodels.DEFAULT_ID)).endswith("mmproj-LFM3-Audio-2B-F16.gguf"))

    def test_installed_needs_every_file_at_its_pinned_size(self):
        self.assertFalse(ttsmodels.installed(ttsmodels.DEFAULT_ID))
        install()
        self.assertTrue(ttsmodels.installed(ttsmodels.DEFAULT_ID))
        os.truncate(ttsmodels.mmproj_path(ttsmodels.DEFAULT_ID), 10)
        self.assertFalse(ttsmodels.installed(ttsmodels.DEFAULT_ID))
        self.assertFalse(ttsmodels.installed("unknown"))

    def test_checksum_marker_matches_the_pins(self):
        install()
        self.assertFalse(ttsmodels.checksum_checked(ttsmodels.DEFAULT_ID))
        ttsmodels.record_checksums(ttsmodels.DEFAULT_ID)
        self.assertTrue(ttsmodels.checksum_checked(ttsmodels.DEFAULT_ID))
        os.truncate(ttsmodels.model_path(ttsmodels.DEFAULT_ID), 10)
        self.assertFalse(ttsmodels.checksum_checked(ttsmodels.DEFAULT_ID))

    def test_sweep_removes_only_partials(self):
        folder = ttsmodels.folder(ttsmodels.DEFAULT_ID)
        folder.mkdir(parents=True)
        (folder / "a.gguf.part").write_bytes(b"x")
        (folder / "keep.gguf").write_bytes(b"x")
        self.assertEqual(ttsmodels.sweep_partials(), 1)
        self.assertEqual(sorted(os.listdir(folder)), ["keep.gguf"])


class RegistryDownloaderTest(unittest.TestCase):
    """B2: the text downloader on the TTS registry; the default stays the text registry."""

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="tts-models-")
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        for p in (patch.dict(os.environ, {"TTS_MODELS_DIR": self.root}),
                  patch.object(ttsmodels, "MODELS", {FAKE_ID: FAKE})):
            p.start()
            self.addCleanup(p.stop)

    def test_default_registry_is_unchanged(self):
        self.assertIs(textdownloader.TextDownloader()._reg, textmodels)

    def test_both_files_download_from_the_pinned_revision(self):
        transport = FakeTransport({"model.gguf": DATA_A, "mmproj-model.gguf": DATA_B})
        dl = textdownloader.TextDownloader(transport, card_total=lambda: 8188, registry=ttsmodels, kind="tts")
        state = dl.start(FAKE_ID)
        self.assertEqual((state["status"], state["total"]), ("running", len(DATA_A) + len(DATA_B)))
        self.assertTrue(wait_for(lambda: dl.snapshot()["status"] == "done"), dl.snapshot())
        self.assertTrue(ttsmodels.installed(FAKE_ID))
        self.assertTrue(ttsmodels.checksum_checked(FAKE_ID))
        self.assertEqual(len(transport.opened), 2)
        for url in transport.opened:
            self.assertIn(f"/acme/fake-tts-gguf/resolve/{FAKE_REV}/", url)
        self.assertTrue(all(re.search(r"/resolve/[0-9a-f]{40}/", url) for url in transport.opened))

    def test_a_checksum_mismatch_installs_nothing(self):
        bad = bytearray(DATA_B)
        bad[-1] ^= 0xFF
        transport = FakeTransport({"model.gguf": DATA_A, "mmproj-model.gguf": bytes(bad)})
        dl = textdownloader.TextDownloader(transport, card_total=lambda: 8188, registry=ttsmodels, kind="tts")
        dl.start(FAKE_ID)
        self.assertTrue(wait_for(lambda: dl.snapshot()["status"] == "failed"))
        self.assertIn("didn't match its checksum", dl.snapshot()["error"])
        self.assertFalse(ttsmodels.installed(FAKE_ID))
        self.assertFalse(ttsmodels.marker_path(FAKE_ID).exists())
        self.assertFalse((ttsmodels.folder(FAKE_ID) / "mmproj-model.gguf.part").exists())

    def test_a_small_card_is_refused_in_its_own_words(self):
        dl = textdownloader.TextDownloader(FakeTransport({}), card_total=lambda: 4096, registry=ttsmodels,
                                           kind="tts")
        with self.assertRaises(textdownloader.TextDownloadRefused) as ctx:
            dl.start(FAKE_ID)
        self.assertIn("fake tts needs at least 6 GB VRAM", str(ctx.exception))

    def test_unknown_and_remove(self):
        dl = textdownloader.TextDownloader(FakeTransport({}), card_total=lambda: 8188, registry=ttsmodels,
                                           kind="tts")
        with self.assertRaises(ttsmodels.UnknownTtsModel):
            dl.start("nope")
        with self.assertRaises(FileNotFoundError) as ctx:
            dl.remove(FAKE_ID)
        self.assertIn("tts_model_not_found", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
