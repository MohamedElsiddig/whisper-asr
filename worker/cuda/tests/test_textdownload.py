#!/usr/bin/env python3
"""Tests for the text-model download routes (#44 stage 2): progress, cancel, sha256, the card gate, removal.

    cd worker/cuda
    docker run --rm -v "$PWD:/work" -w /work --entrypoint /usr/src/.venv/bin/python3 \
        whisper-asr-api:textstage2 -m unittest discover -s tests -v

No network: `FakeTransport` serves the bytes. Models are a tiny fake GGUF pinned to the real registry
shape, so a "download" is a few hundred bytes with a genuine sha256.
"""
import hashlib
import json
import os
import shutil
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

import server
import textdownloader
import textmodels

# The real registry, captured before any test patches it (the card-gate tests use the shipped pins).
REAL_MODELS = dict(textmodels.MODELS)
REAL_ALIASES = dict(textmodels.ALIASES)
NINE_ID = "text-qwen3.5-9b-q4"          # the biggest row: gated at the 12 GB band (12 000 MB)

DATA = b"GGUF" + bytes(range(256)) * 4          # 1028 bytes, hashed for real
SHA = hashlib.sha256(DATA).hexdigest()
FAKE_ID = "text-fake-1"
FAKE = textmodels.TextModel(
    id=FAKE_ID, label="fake-1", quant="Q4", repo="acme/fake-gguf",
    files=(("fake.gguf", len(DATA), SHA),), base_mb=10, kv_mb_per_1k=1,
    licence="MIT",
)
SECOND_ID = "text-fake-2"
SECOND = textmodels.TextModel(
    id=SECOND_ID, label="fake-2", quant="Q4", repo="acme/fake-gguf-2",
    files=(("fake2.gguf", len(DATA), SHA),), base_mb=10, kv_mb_per_1k=1,
    licence="MIT",
)


class FakeTransport:
    """`open(url) -> (total, chunks)`; `close()` aborts a running stream like the real HTTP transport.

    `fail_after=n` makes the stream raise `OSError` after n chunks, which is what a reset connection or a
    full disk does to the writer (W2).
    """

    def __init__(self, files, chunk=64, delay=0.0, fail_after=None):
        self.files = files
        self.chunk = chunk
        self.delay = delay
        self.fail_after = fail_after
        self.closed = False
        self.opened = []

    def open(self, url):
        name = url.rsplit("/", 1)[-1]
        self.opened.append(url)
        data = self.files[name]

        def chunks():
            for sent, i in enumerate(range(0, len(data), self.chunk)):
                if self.fail_after is not None and sent >= self.fail_after:
                    raise OSError("connection reset by peer")
                if self.closed:
                    raise OSError("the stream was closed")
                if self.delay:
                    time.sleep(self.delay)
                yield data[i:i + self.chunk]

        return len(data), chunks()

    def close(self):
        self.closed = True


def wait_for(predicate, timeout=10.0, interval=0.01):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return False


class DownloadTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="text-models-")
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.transport = FakeTransport({"fake.gguf": DATA, "fake2.gguf": DATA})
        self.downloader = textdownloader.TextDownloader(self.transport, card_total=lambda: 8188)
        self.patches = [
            patch.dict(os.environ, {"TEXT_MODELS_DIR": self.root,
                                    "TEXT_MODEL": FAKE_ID}),
            patch.object(textmodels, "MODELS", {FAKE_ID: FAKE, SECOND_ID: SECOND}),
            patch.object(textmodels, "ALIASES", {"fake": FAKE_ID, FAKE_ID: FAKE_ID,
                                                 "fake2": SECOND_ID, SECOND_ID: SECOND_ID}),
            patch.object(server, "TEXT_DOWNLOAD", self.downloader),
        ]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)

    def final(self, model_id=FAKE_ID):
        return textmodels.folder(model_id) / textmodels.get(model_id).files[0][0]

    def part(self, model_id=FAKE_ID):
        return self.final(model_id).with_suffix(self.final(model_id).suffix + ".part")

    # ---------------------------------------------------------------- happy path
    def test_happy_path_verifies_hashes_then_renames(self):
        state = self.downloader.start(FAKE_ID)
        self.assertEqual(state["status"], "running")
        self.assertEqual(state["total"], len(DATA))
        self.assertTrue(wait_for(lambda: self.downloader.snapshot()["status"] == "done"),
                        self.downloader.snapshot())
        state = self.downloader.snapshot()
        self.assertEqual((state["status"], state["bytes"], state["total"]), ("done", len(DATA), len(DATA)))
        self.assertIsNone(state["error"])
        self.assertEqual(self.final().read_bytes(), DATA)
        self.assertFalse(self.part().exists())
        self.assertTrue(textmodels.installed(FAKE_ID))
        self.assertTrue(textmodels.checksum_checked(FAKE_ID))          # a real sha256, recorded
        payload = json.loads(textmodels.marker_path(FAKE_ID).read_text())
        self.assertEqual(payload["sha256"]["fake.gguf"], SHA)
        # a second start is a no-op, not a second download
        again = self.downloader.start(FAKE_ID)
        self.assertEqual(again["status"], "done")
        self.assertEqual(len(self.transport.opened), 1)

    def test_progress_is_read_from_disk_while_running(self):
        self.transport = FakeTransport({"fake.gguf": DATA}, chunk=16, delay=0.02)
        self.downloader = textdownloader.TextDownloader(self.transport, card_total=lambda: 8188)
        with patch.object(server, "TEXT_DOWNLOAD", self.downloader):
            self.downloader.start(FAKE_ID)
            self.assertTrue(wait_for(lambda: self.downloader.snapshot()["bytes"] > 0))
            state = self.downloader.snapshot()
            self.assertEqual(state["status"], "running")
            self.assertLess(state["bytes"], len(DATA))
            self.assertTrue(wait_for(lambda: self.downloader.snapshot()["status"] == "done"))

    def test_checksum_mismatch_fails_without_a_marker(self):
        corrupt = bytearray(DATA)
        corrupt[-1] ^= 0xFF
        self.transport = FakeTransport({"fake.gguf": bytes(corrupt)})
        self.downloader = textdownloader.TextDownloader(self.transport, card_total=lambda: 8188)
        with patch.object(server, "TEXT_DOWNLOAD", self.downloader):
            self.downloader.start(FAKE_ID)
            self.assertTrue(wait_for(lambda: self.downloader.snapshot()["status"] == "failed"))
            state = self.downloader.snapshot()
        self.assertIn("didn't match its checksum", state["error"])
        self.assertFalse(self.final().exists())                # never renamed into place
        self.assertFalse(textmodels.marker_path(FAKE_ID).exists())
        self.assertFalse(textmodels.checksum_checked(FAKE_ID))
        self.assertFalse(textmodels.installed(FAKE_ID))
        self.assertFalse(self.part().exists())

    def test_an_endless_stream_is_aborted_at_the_pinned_size(self):
        """W1: the pinned size is a ceiling, so a broken or endless stream cannot fill the volume."""
        small = textmodels.TextModel(
            id=FAKE_ID, label="fake-1", quant="Q4", repo="acme/fake-gguf",
            files=(("fake.gguf", 100, SHA),), base_mb=10, kv_mb_per_1k=1,
            licence="MIT",
        )
        with patch.object(textmodels, "MODELS", {FAKE_ID: small}):
            self.downloader.start(FAKE_ID)
            self.assertTrue(wait_for(lambda: self.downloader.snapshot()["status"] == "failed"))
        state = self.downloader.snapshot()
        self.assertIn("not the size", state["error"])
        self.assertFalse(self.part().exists())                  # the partial is gone
        self.assertFalse(self.final().exists())                 # never renamed
        self.assertEqual(self._disk_bytes(), 0)                 # nothing left behind at all

    def test_a_mid_stream_error_removes_the_part_file(self):
        """W2: a network error / full disk used to leave a ~2 GB `.part` behind for ever."""
        self.transport = FakeTransport({"fake.gguf": DATA}, chunk=64, fail_after=3)
        self.downloader = textdownloader.TextDownloader(self.transport, card_total=lambda: 8188)
        self.downloader.start(FAKE_ID)
        self.assertTrue(wait_for(lambda: self.downloader.snapshot()["status"] == "failed"))
        self.assertIn("connection reset", self.downloader.snapshot()["error"])
        self.assertFalse(self.part().exists())
        self.assertFalse(self.final().exists())
        self.assertFalse(textmodels.marker_path(FAKE_ID).exists())
        self.assertEqual(self._disk_bytes(), 0)
        # ... and the downloader is not stuck: the retry starts and succeeds
        self.transport = FakeTransport({"fake.gguf": DATA})
        self.downloader = textdownloader.TextDownloader(self.transport, card_total=lambda: 8188)
        self.downloader.start(FAKE_ID)
        self.assertTrue(wait_for(lambda: self.downloader.snapshot()["status"] == "done"))

    def _disk_bytes(self, model_id=FAKE_ID):
        folder = textmodels.folder(model_id)
        return sum(os.path.getsize(os.path.join(root, name))
                   for root, _dirs, files in os.walk(folder) for name in files)

    def test_a_truncated_file_fails_on_size(self):
        self.transport = FakeTransport({"fake.gguf": DATA[:100]})
        self.downloader = textdownloader.TextDownloader(self.transport, card_total=lambda: 8188)
        self.downloader.start(FAKE_ID)
        self.assertTrue(wait_for(lambda: self.downloader.snapshot()["status"] == "failed"))
        self.assertIn("not the size", self.downloader.snapshot()["error"])
        self.assertFalse(self.final().exists())

    # ---------------------------------------------------------------- cancel
    def test_cancel_removes_the_part_file(self):
        self.transport = FakeTransport({"fake.gguf": DATA}, chunk=16, delay=0.05)
        self.downloader = textdownloader.TextDownloader(self.transport, card_total=lambda: 8188)
        self.downloader.start(FAKE_ID)
        self.assertTrue(wait_for(self.part().exists), "the .part file was never written")
        state = self.downloader.cancel()
        self.assertEqual(state["status"], "cancelled")
        self.assertFalse(self.part().exists())
        self.assertFalse(self.final().exists())
        self.assertFalse(textmodels.installed(FAKE_ID))
        with self.assertRaises(textdownloader.TextDownloadBusy):
            self.downloader.cancel()                            # nothing is running any more

    def test_a_second_download_is_409_while_one_runs(self):
        self.transport = FakeTransport({"fake.gguf": DATA}, chunk=16, delay=0.05)
        self.downloader = textdownloader.TextDownloader(self.transport, card_total=lambda: 8188)
        self.downloader.start(FAKE_ID)
        with self.assertRaises(textdownloader.TextDownloadBusy):
            self.downloader.start(SECOND_ID)
        self.downloader.cancel()

    # ---------------------------------------------------------------- run bookkeeping (W5)
    def test_only_the_run_that_owns_the_handle_clears_it(self):
        """W5: a stale run ending late must not clear a newer run's thread handle or cancel flag."""
        sentinel = threading.Thread(target=lambda: None)
        self.downloader._thread = sentinel
        self.downloader._run_id = 99                  # a newer run owns the object now
        self.downloader._cancel_requested = True      # ... and its cancel is in flight
        self.downloader._run(FAKE_ID, 1)              # the stale run finishing
        self.assertIs(self.downloader._thread, sentinel)
        self.assertIs(self.downloader._cancel_requested, True)

    def test_a_cancel_that_loses_its_run_does_not_touch_the_newer_state(self):
        """W5: `cancel()` used to write its bytes/finished_at into whatever state was current."""
        self.transport = FakeTransport({"fake.gguf": DATA, "fake2.gguf": DATA}, chunk=16, delay=0.05)
        self.downloader = textdownloader.TextDownloader(self.transport, card_total=lambda: 8188)
        self.downloader.start(FAKE_ID)
        self.assertTrue(wait_for(self.part().exists))
        old_thread = self.downloader._thread
        closer = self.transport.close

        def close_and_let_a_newer_run_take_over():
            closer()
            with self.downloader._lock:
                self.downloader._run_id += 1
                self.downloader._state.update(status="running", model_id=SECOND_ID, bytes=0,
                                              started_at="now", finished_at=None)

        self.transport.close = close_and_let_a_newer_run_take_over
        state = self.downloader.cancel()
        self.assertEqual(state["model_id"], SECOND_ID)       # untouched
        self.assertEqual(state["status"], "running")
        self.assertIsNone(state["finished_at"])
        old_thread.join(10)                                   # let the stale writer finish

    def test_a_stale_run_failing_late_does_not_fail_the_newer_download(self):
        """F3: the failure branch guarded only on `cancelled`, so a stale run wrote `failed`/`error`/
        `finished_at` into a newer download that was still running (the suite depended on the race)."""
        reached, release = threading.Event(), threading.Event()

        def slow_fetch(*_a, **_kw):
            reached.set()
            release.wait(10)                 # the newer run starts while this one is still fetching
            raise OSError("connection reset by peer")

        with self.downloader._lock:
            self.downloader._run_id = 1
            self.downloader._state.update(status="running", model_id=FAKE_ID, error=None, finished_at=None)

        with patch.object(self.downloader, "_fetch", side_effect=slow_fetch):
            old = threading.Thread(target=self.downloader._run, args=(FAKE_ID, 1), daemon=True)
            old.start()
            self.assertTrue(reached.wait(10), "the old run never reached its fetch")
            with self.downloader._lock:      # `start()` for another model bumped the run id
                self.downloader._run_id = 2
                self.downloader._state.update(status="running", model_id=SECOND_ID, bytes=0,
                                              error=None, finished_at=None)
            release.set()
            old.join(10)
        self.assertFalse(old.is_alive())
        state = self.downloader.snapshot()
        self.assertEqual((state["status"], state["model_id"]), ("running", SECOND_ID))
        self.assertIsNone(state["error"])
        self.assertIsNone(state["finished_at"])

    def test_a_stale_run_that_succeeds_does_not_report_done_over_the_newer_one(self):
        """The same guard on the success branch: an old run's `done` is not the current download's news."""
        with self.downloader._lock:
            self.downloader._run_id = 2
            self.downloader._state.update(status="running", model_id=SECOND_ID, error=None, finished_at=None)
        self.downloader._run(FAKE_ID, 1)                 # the old run finishes after the new one started
        state = self.downloader.snapshot()
        self.assertEqual((state["status"], state["model_id"]), ("running", SECOND_ID))
        self.assertIsNone(state["finished_at"])

    # ---------------------------------------------------------------- the card gate
    def test_the_9b_is_refused_on_an_8_gb_card_in_the_cards_words(self):
        downloader = textdownloader.TextDownloader(self.transport, card_total=lambda: 8188)
        with patch.object(textmodels, "MODELS", {**REAL_MODELS, FAKE_ID: FAKE}):
            with patch.object(textmodels, "ALIASES", {**REAL_ALIASES, "3.5-9b": NINE_ID}):
                with self.assertRaises(textdownloader.TextDownloadRefused) as ctx:
                    downloader.start(NINE_ID)
        self.assertEqual(str(ctx.exception),
                         "qwen3.5-9b-instruct needs at least 12 GB VRAM — this card has 8.0 GB.")
        self.assertEqual(self.transport.opened, [])             # nothing was fetched

    def test_the_9b_is_allowed_at_12_gb(self):
        downloader = textdownloader.TextDownloader(self.transport, card_total=lambda: 12282)
        with patch.object(textmodels, "MODELS", {**REAL_MODELS, FAKE_ID: FAKE}):
            with patch.object(downloader, "_run"):              # do not fetch 5.3 GB here
                state = downloader.start(NINE_ID)
        self.assertEqual(state["status"], "running")
        downloader.cancel()

    def test_a_row_below_its_own_floor_is_refused_with_its_own_label(self):
        """#47: every row is gated by its own `min_total_mb`, not just the biggest one — and says its own name."""
        downloader = textdownloader.TextDownloader(self.transport, card_total=lambda: 4096)
        with self.assertRaises(textdownloader.TextDownloadRefused) as ctx:
            downloader.start(FAKE_ID)
        self.assertEqual(str(ctx.exception), "fake-1 needs at least 6 GB VRAM — this card has 4.0 GB.")
        self.assertEqual(self.transport.opened, [])

    def test_the_2b_is_allowed_on_the_owners_8_gb_card(self):
        downloader = textdownloader.TextDownloader(self.transport, card_total=lambda: 8188)
        with patch.object(textmodels, "MODELS", REAL_MODELS):
            with patch.object(downloader, "_run"):           # do not fetch 1.2 GiB here
                state = downloader.start("text-qwen3.5-2b-q4")
        self.assertEqual((state["status"], state["model_id"]), ("running", "text-qwen3.5-2b-q4"))
        downloader.cancel()

    def test_an_unreadable_card_does_not_block_a_download(self):
        downloader = textdownloader.TextDownloader(self.transport, card_total=lambda: None)
        with patch.object(downloader, "_run"):
            downloader.start(FAKE_ID)
        downloader.cancel()

    # ---------------------------------------------------------------- removal
    def test_remove_deletes_the_model_and_its_marker(self):
        self.downloader.start(FAKE_ID)
        self.assertTrue(wait_for(lambda: self.downloader.snapshot()["status"] == "done"))
        out = self.downloader.remove(FAKE_ID)
        self.assertEqual(out, {"ok": True, "removed": FAKE_ID})
        self.assertFalse(textmodels.folder(FAKE_ID).exists())
        self.assertFalse(textmodels.installed(FAKE_ID))
        self.assertFalse(textmodels.checksum_checked(FAKE_ID))
        # the download row of a model that is gone is idle, not the last run's `done`
        state = self.downloader.snapshot()
        self.assertEqual((state["status"], state["model_id"]), ("idle", None))
        with self.assertRaises(FileNotFoundError):
            self.downloader.remove(FAKE_ID)

    def test_remove_never_claims_success_when_the_files_survive(self):
        """A read-only volume answers honestly: 500, not `ok` for a folder that is still there."""
        self.downloader.start(FAKE_ID)
        self.assertTrue(wait_for(lambda: self.downloader.snapshot()["status"] == "done"))
        with patch.object(textdownloader.shutil, "rmtree", lambda *a, **k: None):
            with self.assertRaises(OSError) as ctx:
                self.downloader.remove(FAKE_ID)
        self.assertIn("could not remove", str(ctx.exception))
        self.assertTrue(textmodels.installed(FAKE_ID))          # untouched, and still reported as such

    def test_remove_refuses_while_loaded_or_running(self):
        self.downloader.start(FAKE_ID)
        self.assertTrue(wait_for(lambda: self.downloader.snapshot()["status"] == "done"))
        with self.assertRaises(textdownloader.TextDownloadBusy):
            self.downloader.remove(FAKE_ID, loaded=True)
        shutil.rmtree(textmodels.folder(FAKE_ID))               # pretend it is still on disk untouched
        self.transport = FakeTransport({"fake.gguf": DATA}, chunk=16, delay=0.05)
        self.downloader = textdownloader.TextDownloader(self.transport, card_total=lambda: 8188)
        self.downloader.start(FAKE_ID)
        with self.assertRaises(textdownloader.TextDownloadBusy):
            self.downloader.remove(FAKE_ID)
        self.downloader.cancel()

    # ---------------------------------------------------------------- markers and /health
    def test_a_stale_marker_is_not_trusted(self):
        self.downloader.start(FAKE_ID)
        self.assertTrue(wait_for(lambda: self.downloader.snapshot()["status"] == "done"))
        payload = json.loads(textmodels.marker_path(FAKE_ID).read_text())
        payload["sha256"]["fake.gguf"] = "0" * 64
        textmodels.marker_path(FAKE_ID).write_text(json.dumps(payload))
        self.assertFalse(textmodels.checksum_checked(FAKE_ID))
        # ... and a marker cannot vouch for a file that has since changed size
        textmodels.record_checksums(FAKE_ID)
        self.assertTrue(textmodels.checksum_checked(FAKE_ID))
        os.truncate(self.final(), 10)
        self.assertFalse(textmodels.checksum_checked(FAKE_ID))

    def test_health_reports_the_download_honestly(self):
        self.downloader.start(FAKE_ID)
        self.assertTrue(wait_for(lambda: self.downloader.snapshot()["status"] == "done"))
        with patch.object(server, "_sys", lambda: {"gpu": "fake", "vram_total_mb": 8188,
                                                   "vram_free_mb": 7000, "vram_used_mb": 1188,
                                                   "util_pct": 1, "temp_c": 40}):
            with patch.object(server.TEXT_RUNTIME, "_probe",
                              return_value={"installed": True, "version": "0.3.16", "gpu_offload": True}):
                server.TEXT_RUNTIME.capabilities(refresh=True)
                block = server.health()["text_model"]
        self.assertEqual(block["download"]["status"], "done")
        self.assertEqual(block["download"]["bytes"], len(DATA))
        self.assertEqual(block["download"]["total"], len(DATA))
        self.assertIsNone(block["download"]["error"])
        row = next(m for m in block["models"] if m["id"] == FAKE_ID)
        other = next(m for m in block["models"] if m["id"] == SECOND_ID)
        self.assertTrue(row["installed"])
        self.assertTrue(row["checksum_checked"])                # a real hash was made
        self.assertFalse(other["installed"])
        self.assertEqual(other["download"]["status"], "idle")   # not this row's download


class DownloadRouteTest(unittest.TestCase):
    """The routes: status codes, error shapes and argument handling (no bytes move unless stated)."""

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="text-models-")
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.transport = FakeTransport({"fake.gguf": DATA})
        self.downloader = textdownloader.TextDownloader(self.transport, card_total=lambda: 8188)
        self.patches = [
            patch.dict(os.environ, {"TEXT_MODELS_DIR": self.root, "TEXT_MODEL": FAKE_ID}),
            patch.object(textmodels, "MODELS", {FAKE_ID: FAKE}),
            patch.object(textmodels, "ALIASES", {"fake": FAKE_ID, FAKE_ID: FAKE_ID}),
            patch.object(server, "TEXT_DOWNLOAD", self.downloader),
        ]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)

    def call(self, fn, *args):
        res = fn(*args)
        if hasattr(res, "body"):
            return res.status_code, json.loads(res.body)
        return 200, res

    def test_download_starts_and_reports_progress(self):
        status, body = self.call(server.text_download, None)
        self.assertEqual(status, 202)
        self.assertEqual(body["download"]["model_id"], FAKE_ID)
        self.assertTrue(wait_for(lambda: self.downloader.snapshot()["status"] == "done"))
        status, body = self.call(server.text_download, {"model": "fake"})
        self.assertEqual(status, 200)                    # already installed: nothing to fetch
        self.assertEqual(body["download"]["status"], "done")
        self.assertEqual(len(self.transport.opened), 1)  # still one fetch

    def test_unknown_model_is_400(self):
        status, body = self.call(server.text_download, {"model_id": "nope"})
        self.assertEqual(status, 400)
        self.assertIn("unknown text model", body["error"])

    def test_the_9b_refusal_is_409_on_the_route(self):
        downloader = textdownloader.TextDownloader(self.transport, card_total=lambda: 8188)
        with patch.object(server, "TEXT_DOWNLOAD", downloader):
            with patch.object(textmodels, "MODELS", {**REAL_MODELS, FAKE_ID: FAKE}):
                with patch.object(textmodels, "ALIASES", {**REAL_ALIASES, "3.5-9b": NINE_ID}):
                    status, body = self.call(server.text_download, {"model_id": "3.5-9b"})
        self.assertEqual(status, 409)
        self.assertIs(body["refused"], True)
        self.assertEqual(body["error"],
                         "qwen3.5-9b-instruct needs at least 12 GB VRAM — this card has 8.0 GB.")

    def test_a_retired_2_5_name_downloads_the_2b_and_is_not_gated(self):
        """The old `7b` name resolves to the 2B (#47), so an existing setting still works and is not refused."""
        downloader = textdownloader.TextDownloader(self.transport, card_total=lambda: 8188)
        with patch.object(server, "TEXT_DOWNLOAD", downloader):
            with patch.object(textmodels, "MODELS", REAL_MODELS):
                with patch.object(textmodels, "ALIASES", REAL_ALIASES):
                    with patch.object(downloader, "_run"):
                        status, body = self.call(server.text_download, {"model_id": "7b"})
        self.assertEqual(status, 202, body)
        self.assertEqual(body["download"]["model_id"], "text-qwen3.5-2b-q4")
        downloader.cancel()

    def test_cancel_with_nothing_running_is_409(self):
        status, body = self.call(server.text_download_cancel)
        self.assertEqual(status, 409)
        self.assertIn("no text download is running", body["error"])

    def test_cancel_route_stops_and_cleans_up(self):
        self.transport = FakeTransport({"fake.gguf": DATA}, chunk=16, delay=0.05)
        self.downloader = textdownloader.TextDownloader(self.transport, card_total=lambda: 8188)
        with patch.object(server, "TEXT_DOWNLOAD", self.downloader):
            self.call(server.text_download, None)
            part = textmodels.folder(FAKE_ID) / "fake.gguf.part"
            self.assertTrue(wait_for(part.exists))
            status, body = self.call(server.text_download_cancel)
        self.assertEqual(status, 200)
        self.assertEqual(body["download"]["status"], "cancelled")
        self.assertFalse(part.exists())

    def test_delete_route(self):
        self.downloader.start(FAKE_ID)
        self.assertTrue(wait_for(lambda: self.downloader.snapshot()["status"] == "done"))
        status, body = self.call(server.text_model_delete, None)
        self.assertEqual(status, 200)
        self.assertEqual(body, {"ok": True, "removed": FAKE_ID})
        status, body = self.call(server.text_model_delete, None)
        self.assertEqual(status, 404)
        status, body = self.call(server.text_model_delete, {"model_id": "nope"})
        self.assertEqual(status, 400)

    def test_delete_takes_the_gpu_lock_but_does_not_wait_long(self):
        """W3: the "is it loaded?" re-check and the rmtree are atomic against a load; 2 s then 409."""
        self.downloader.start(FAKE_ID)
        self.assertTrue(wait_for(lambda: self.downloader.snapshot()["status"] == "done"))
        with patch.object(server, "TEXT_DELETE_WAIT_S", 0.05):
            server._model_lock.acquire()
            try:
                status, body = self.call(server.text_model_delete, None)
            finally:
                server._model_lock.release()
        self.assertEqual(status, 409)
        self.assertIs(body["busy"], True)
        self.assertTrue(textmodels.installed(FAKE_ID))          # nothing was unlinked
        status, _body = self.call(server.text_model_delete, None)
        self.assertEqual(status, 200)
        self.assertFalse(textmodels.installed(FAKE_ID))

    def test_delete_while_loaded_is_409_on_the_route(self):
        self.downloader.start(FAKE_ID)
        self.assertTrue(wait_for(lambda: self.downloader.snapshot()["status"] == "done"))
        runtime = server.TEXT_RUNTIME
        with patch.object(type(runtime), "stats", lambda self: {"model": FAKE_ID, "loaded": True,
                                                                "idle_unload_min": 5,
                                                                "evicted_whisper": False,
                                                                "last_used_at": None, "error": None}):
            status, body = self.call(server.text_model_delete, None)
        self.assertEqual(status, 409)
        self.assertIn("loaded", body["error"])


if __name__ == "__main__":
    unittest.main()
