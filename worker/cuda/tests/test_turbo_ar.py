#!/usr/bin/env python3
"""Tests for the Arabic-dialect Turbo row (#68 S2): download -> sha256 -> CPU conversion -> load, and the
Arabic-only rules. No GPU, no network, no real conversion: the checkpoint is a few bytes and the converter is
a fake (a real one is only imported, to prove the image still has it).

    cd worker/cuda
    docker run --rm --network none -v "$PWD:/work" -w /work --entrypoint /usr/src/.venv/bin/python3 \
        whisper-asr-api:local -m unittest discover -s tests -v
"""
import hashlib
import inspect
import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import ct2convert
import downloader
import models
import server
import test_server
from test_server import FakeWhisper, FakePopen, Info, Seg, wait_for

AR = models.TURBO_AR_ID
WEIGHTS = b"fake-fp32-weights"
GOOD_SHA = hashlib.sha256(WEIGHTS).hexdigest()
REAL_ROW = models.KNOWN[AR]


def small_row() -> models.Model:
    """The production row with tiny sizes and the sha of `WEIGHTS`."""
    src = REAL_ROW.source._replace(sha256=GOOD_SHA)
    return REAL_ROW._replace(bytes=len(WEIGHTS), weights=30, source=src)


def write_checkpoint(root, data=WEIGHTS, revision=REAL_ROW.source.revision) -> Path:
    """What `snapshot_download` leaves: the pinned snapshot with symlinks into `blobs/`."""
    repo = Path(root) / f"models--{models.TURBO_AR_REPO.replace('/', '--')}"
    snap = repo / "snapshots" / revision
    (repo / "blobs").mkdir(parents=True, exist_ok=True)
    snap.mkdir(parents=True, exist_ok=True)
    files = {
        "config.json": b'{"model_type": "whisper"}',
        "model.safetensors": data,
        "processor_config.json": json.dumps({"feature_extractor": {"feature_size": 128, "n_fft": 400}}).encode(),
        "tokenizer.json": b"{}",
        "tokenizer_config.json": json.dumps({"extra_special_tokens": ["<a>"], "backend": "tokenizers",
                                             "model_max_length": 448}).encode(),
        "generation_config.json": b"{}",
    }
    for name, content in files.items():
        blob = repo / "blobs" / hashlib.sha256(name.encode()).hexdigest()
        blob.write_bytes(content)
        (snap / name).unlink(missing_ok=True)
        (snap / name).symlink_to(blob)
    return snap


def write_converted(model_id=AR, revision=REAL_ROW.source.revision, preprocessor=True) -> Path:
    """A finished `ct2/` folder (what `ct2convert.run` leaves), in the shrunk sizes."""
    folder = models.converted_dir(model_id)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "config.json").write_text("{}")
    (folder / "tokenizer.json").write_text("{}")
    (folder / "model.bin").write_bytes(b"x" * 30)
    if preprocessor:
        (folder / "preprocessor_config.json").write_text(json.dumps({"feature_size": 128}))
    (folder / "source.json").write_text(json.dumps({"revision": revision}))
    return folder


class TurboArBase(unittest.TestCase):
    """Borrows `WorkerTest`'s temp models root, patched registry and fake cache as a harness (composition, so
    this module does not re-run that class's own tests)."""

    def setUp(self):
        self.h = test_server.WorkerTest()
        self.h.setUp()
        self.addCleanup(self.h.doCleanups)
        self.root, self.known = self.h.root, self.h.known
        self.known[AR] = small_row()
        self.known[models.PARAKEET_ID] = models.Model(
            models.PARAKEET_REPO, models.PARAKEET_ID, 80, 80, engine="parakeet", languages=("en",),
            licence="cc-by-4.0")
        self.known["large-v3"] = models.Model("Systran/faster-whisper-large-v3", "large-v3", 60, 60)
        self.downloads = []
        self.converts = []
        self.convert_error = None

    def runner(self, specs, root, data=WEIGHTS):
        self.downloads.append(specs)
        write_checkpoint(root, data)
        return 0, ""

    def converter(self, model_id):
        """A fake `ct2convert`: writes the output exactly where the real one does."""
        self.converts.append(model_id)
        self.assertTrue(models.source_snapshot(model_id).is_dir(), "the checkpoint is converted, not the void")
        if self.convert_error:
            return 1, self.convert_error
        write_converted(model_id)
        return 0, ""

    def downloader(self, converter=None, runner=None):
        dl = downloader.Downloader(runner=runner or self.runner, converter=converter or self.converter)
        self.addCleanup(lambda: dl.cancel() if dl.snapshot()["status"] == "running" else None)
        return dl

    def finish(self, dl, timeout=5.0):
        self.assertTrue(wait_for(lambda: dl.snapshot()["status"] != "running", timeout),
                        f"still running: {dl.snapshot()}")
        self.assertTrue(wait_for(lambda: not dl._cancel_requested))
        return dl.snapshot()


class RowTest(TurboArBase):
    def test_the_real_row(self):
        row = REAL_ROW
        self.assertEqual(row.repo, "oddadmix/whisper-large-v3-turbo-arabic-dialectal-v2")
        self.assertEqual(row.engine, "whisper")
        self.assertEqual(row.languages, ("ar",))
        self.assertEqual(row.licence, "apache-2.0")
        self.assertEqual(row.bytes, 3_235_581_408)
        self.assertFalse(row.promptable)
        self.assertEqual(row.source.revision, "b12b09bc6601f2116410ccc9716596de0301c24a")
        self.assertEqual(row.source.sha256, "8275bbcf030713296e2c70e596b6495a3b1e96f8279fa3bd59a38b26cc1f0834")
        self.assertEqual(row.source.quantization, "float16")
        self.assertEqual(set(row.source.allow_patterns),
                         {"config.json", "generation_config.json", "model.safetensors", "processor_config.json",
                          "tokenizer.json", "tokenizer_config.json"})
        self.assertIn("Arabic", row.label)

    def test_aliases_and_default_allowlist(self):
        for alias in (AR, "turbo-ar", models.TURBO_AR_REPO, models.TURBO_AR_REPO.lower()):
            self.assertEqual(models.resolve(alias), AR, alias)
        with patch.object(models, "KNOWN", {**models.KNOWN}), patch.dict(os.environ, clear=False):
            os.environ.pop("WHISPER_DOWNLOAD_ALLOWLIST", None)
            self.assertIn(models.TURBO_AR_REPO, models.download_allowlist())
            self.assertTrue(models.downloadable(AR))
        compose = Path(__file__).resolve().parent.parent / "docker-compose.yaml"
        self.assertIn(models.TURBO_AR_REPO, compose.read_text())
        self.assertIn("./ct2convert.py:/work/ct2convert.py:ro", compose.read_text())    # a recreate on the old image

    def test_download_spec_is_pinned_and_filtered(self):
        spec, = models.download_specs(AR)
        self.assertEqual(spec["repo_id"], models.TURBO_AR_REPO)
        self.assertEqual(spec["revision"], REAL_ROW.source.revision)
        self.assertNotIn("*", "".join(spec["allow_patterns"]))
        self.assertIn("model.safetensors", spec["allow_patterns"])

    def test_the_row_inherits_whisper_kind(self):
        self.assertEqual(models.engine(AR), "whisper")
        self.assertFalse(models.runs_on_cpu(AR))
        self.assertEqual(models.default_id(), "large-v3-turbo")

    def test_health_row_flags(self):
        row = next(r for r in server._models_info() if r["id"] == AR)
        self.assertEqual(row["languages"], ["ar"])
        self.assertIs(row["promptable"], False)
        self.assertIs(row["converted"], True)
        self.assertIs(row["convertible"], False)
        self.assertEqual(row["engine"], "whisper")
        self.assertEqual(row["licence"], "apache-2.0")
        turbo = next(r for r in server._models_info() if r["id"] == "large-v3-turbo")
        self.assertIs(turbo["promptable"], True)
        self.assertIs(turbo["converted"], False)
        self.assertIsNone(turbo["languages"])


class PresentRemoveTest(TurboArBase):
    def test_present_needs_the_converted_folder(self):
        self.assertFalse(models.present(AR))
        write_checkpoint(self.root)                        # the fp32 download alone is not a usable model
        self.assertFalse(models.present(AR))
        folder = write_converted()
        self.assertTrue(models.present(AR))
        self.assertEqual(models.snapshot(AR), folder)

    def test_a_half_converted_or_foreign_folder_is_not_present(self):
        write_converted(preprocessor=False)                # 80-mel fallback would give garbage
        self.assertFalse(models.present(AR))
        write_converted(revision="0" * 40)                 # converted from another revision
        self.assertFalse(models.present(AR))
        tmp = models.repo_dir(AR) / models.CONVERTING_DIR  # mid-conversion
        os_tmp = models.converted_dir(AR)
        os_tmp.rename(tmp)
        self.assertFalse(models.present(AR))

    def test_remove_takes_the_whole_folder_and_nothing_else(self):
        write_converted()
        other = Path(self.root, "text", "m.gguf")
        other.parent.mkdir(parents=True)
        other.write_text("keep")
        freed = models.remove(AR)
        self.assertGreater(freed, 0)
        self.assertFalse(models.repo_dir(AR).exists())
        self.assertTrue(other.exists())
        self.assertFalse(models.present(AR))

    def test_remove_clears_a_partial_folder_too(self):
        write_checkpoint(self.root)
        self.assertGreater(models.remove(AR), 0)
        self.assertFalse(models.repo_dir(AR).exists())

    def test_drop_source_keeps_only_the_output(self):
        write_checkpoint(self.root)
        folder = write_converted()
        (models.repo_dir(AR) / models.STAGE_DIR).mkdir()
        freed = models.drop_source(AR)
        self.assertGreater(freed, 0)
        self.assertEqual(sorted(p.name for p in models.repo_dir(AR).iterdir()), [models.CONVERTED_DIR])
        self.assertTrue(models.present(AR))
        self.assertEqual(models.snapshot(AR), folder)

    def test_verify_sha256(self):
        write_checkpoint(self.root)
        self.assertEqual(models.verify_sha256(AR), [])
        write_checkpoint(self.root, data=b"tampered")
        self.assertEqual(models.verify_sha256(AR), ["model.safetensors"])
        self.assertEqual(models.verify_sha256("large-v3"), [])


class DownloadConvertTest(TurboArBase):
    def test_download_verify_convert_delete_source(self):
        dl = self.downloader()
        with patch.object(downloader, "hub_total", return_value=100):
            dl.start(AR)
            state = self.finish(dl)
        self.assertEqual(state["status"], "done", state)
        self.assertIsNone(state["phase"])
        self.assertEqual(self.converts, [AR])
        self.assertTrue(models.present(AR))
        self.assertEqual([p.name for p in models.repo_dir(AR).iterdir()], [models.CONVERTED_DIR],
                         "the fp32 source and its blobs are gone")
        # a second start never re-downloads a present model
        self.assertEqual(dl.start(AR)["status"], "done")
        self.assertEqual(len(self.downloads), 1)

    def test_phase_is_reported_while_converting(self):
        release = threading.Event()
        seen = {}

        def converter(model_id):
            seen["state"] = dl.snapshot()
            release.wait(5)
            return self.converter(model_id)

        dl = self.downloader(converter=converter)
        with patch.object(downloader, "hub_total", return_value=100):
            dl.start(AR)
            self.assertTrue(wait_for(lambda: "state" in seen))
            release.set()
            self.finish(dl)
        self.assertEqual(seen["state"]["status"], "running")
        self.assertEqual(seen["state"]["phase"], "converting")
        self.assertIsInstance(seen["state"]["elapsed_s"], int)
        self.assertEqual(seen["state"]["bytes"], seen["state"]["total"], "the bar stays at 100% while converting")
        self.assertEqual(dl.snapshot()["status"], "done")

    def test_sha_mismatch_removes_everything_and_says_so(self):
        dl = self.downloader(runner=lambda specs, root: self.runner(specs, root, data=b"corrupt"))
        with patch.object(downloader, "hub_total", return_value=100):
            dl.start(AR)
            state = self.finish(dl)
        self.assertEqual(state["status"], "failed")
        self.assertEqual(state["phase"], "verifying")
        self.assertEqual(state["code"], "checksum_mismatch")
        self.assertIn("sha256 mismatch", state["error"])
        self.assertIn("model.safetensors", state["error"])
        self.assertEqual(self.converts, [], "an unverified checkpoint is never converted")
        self.assertFalse(models.repo_dir(AR).exists(), "no partial files stay")
        self.assertFalse(models.present(AR))

    def test_failed_conversion_keeps_the_download_and_retry_only_converts(self):
        self.convert_error = "conversion failed: ValueError: bad checkpoint"

        def bad_converter(model_id):
            (models.repo_dir(model_id) / models.CONVERTING_DIR).mkdir()
            return self.converter(model_id)

        dl = self.downloader(converter=bad_converter)
        with patch.object(downloader, "hub_total", return_value=100):
            dl.start(AR)
            state = self.finish(dl)
        self.assertEqual(state["status"], "failed")
        self.assertEqual((state["phase"], state["code"]), ("converting", "conversion_failed"))
        self.assertIsInstance(state["elapsed_s"], int)
        self.assertIn("bad checkpoint", state["error"])
        repo = models.repo_dir(AR)
        self.assertTrue(models.source_snapshot(AR).is_dir(), "the verified download is kept")
        self.assertFalse((repo / models.CONVERTING_DIR).exists())
        self.assertTrue(models.source_convertible(AR))
        self.assertFalse(models.present(AR))
        # Retry conversion: no download this time
        self.convert_error = None
        before = len(self.downloads)
        with patch.object(downloader, "hub_total", return_value=100):
            started = dl.start(AR, convert_only=True)
            self.assertEqual(started["phase"], "verifying")
            self.assertEqual(self.finish(dl)["status"], "done")
        self.assertEqual(len(self.downloads), before, "retry never downloads")
        self.assertEqual(dl.snapshot()["code"], None)
        self.assertTrue(models.present(AR))
        self.assertEqual([p.name for p in repo.iterdir()], [models.CONVERTED_DIR], "source deleted after success")

    def test_convert_only_without_a_kept_download_is_refused(self):
        dl = self.downloader()
        with self.assertRaises(downloader.NothingToConvert):
            dl.start(AR, convert_only=True)
        self.assertEqual(dl.snapshot()["status"], "idle")

    def test_convert_only_rechecks_the_checksum(self):
        write_checkpoint(self.root, data=b"x" * len(WEIGHTS))      # the right size, the wrong bytes
        self.assertTrue(models.source_convertible(AR))
        dl = self.downloader()
        dl.start(AR, convert_only=True)
        state = self.finish(dl)
        self.assertEqual((state["status"], state["code"]), ("failed", "checksum_mismatch"))
        self.assertEqual(self.converts, [])
        self.assertFalse(models.repo_dir(AR).exists())

    def test_download_failure_code(self):
        dl = self.downloader(runner=lambda specs, root: (1, "network down"))
        with patch.object(downloader, "hub_total", return_value=100):
            dl.start(AR)
            state = self.finish(dl)
        self.assertEqual((state["status"], state["phase"], state["code"]), ("failed", "downloading", "download_failed"))

    def test_a_converter_that_leaves_no_model_is_a_failure(self):
        dl = self.downloader(converter=lambda model_id: (0, ""))
        with patch.object(downloader, "hub_total", return_value=100):
            dl.start(AR)
            state = self.finish(dl)
        self.assertEqual((state["status"], state["code"]), ("failed", "conversion_failed"))
        self.assertIn("incomplete", state["error"])
        self.assertTrue(models.source_convertible(AR))

    def test_cancel_during_convert_terminates_the_child_and_cleans_up(self):
        spawned: list[FakePopen] = []
        argvs = []

        def fake_popen(argv, **kwargs):
            argvs.append((argv, kwargs.get("env")))
            proc = FakePopen()
            spawned.append(proc)
            return proc

        dl = downloader.Downloader(runner=self.runner)         # the real `_convert_child`, a fake Popen
        with patch.object(downloader, "hub_total", return_value=100), \
                patch.object(downloader.subprocess, "Popen", fake_popen):
            dl.start(AR)
            self.assertTrue(wait_for(lambda: spawned and dl.snapshot()["phase"] == "converting"))
            argv, env = argvs[0]
            self.assertTrue(argv[1].endswith("ct2convert.py"))
            self.assertEqual(argv[2], str(models.source_snapshot(AR)))
            self.assertEqual(env["CUDA_VISIBLE_DEVICES"], "", "the conversion runs on the CPU")
            self.assertEqual(json.loads(argv[4])["revision"], REAL_ROW.source.revision)
            (models.repo_dir(AR) / models.CONVERTING_DIR).mkdir()          # the child had started writing
            self.assertEqual(dl.cancel()["status"], "cancelled")
            self.assertTrue(wait_for(lambda: spawned[0].terminated))
            self.assertTrue(wait_for(lambda: not dl._cancel_requested))
        self.assertEqual(dl.snapshot()["status"], "cancelled")
        self.assertTrue(models.source_snapshot(AR).is_dir(), "cancel while converting keeps the verified download")
        self.assertFalse((models.repo_dir(AR) / models.CONVERTING_DIR).exists())
        self.assertTrue(models.source_convertible(AR))
        self.assertFalse(models.present(AR))
        self.assertIsNone(dl.snapshot()["code"])

    def test_cancel_while_downloading_still_removes_everything(self):
        spawned = []

        def fake_popen(argv, **kwargs):
            spawned.append(FakePopen())
            return spawned[-1]

        dl = downloader.Downloader()
        with patch.object(downloader, "hub_total", return_value=100), \
                patch.object(downloader.subprocess, "Popen", fake_popen):
            dl.start(AR)
            self.assertTrue(wait_for(lambda: spawned))
            write_checkpoint(self.root)
            dl.cancel()
            self.assertTrue(wait_for(lambda: not dl._cancel_requested))
        self.assertFalse(models.repo_dir(AR).exists())

    def test_remove_is_refused_while_the_download_runs(self):
        release = threading.Event()
        dl = self.downloader(converter=lambda m: (release.wait(5), self.converter(m))[1])
        with patch.object(downloader, "hub_total", return_value=100):
            dl.start(AR)
            self.assertTrue(wait_for(lambda: dl.snapshot()["phase"] == "converting"))
            self.assertTrue(dl.busy_with(AR))
            release.set()
            self.finish(dl)


class CancelKeepsTheDownloadTest(TurboArBase):
    def test_cancel_during_verifying_of_a_convert_retry_keeps_the_source(self):
        write_checkpoint(self.root)
        entered, release = threading.Event(), threading.Event()
        dl = self.downloader()
        real = downloader.Downloader._verify

        def slow(model_id):
            entered.set()
            release.wait(5)
            return real(model_id)

        with patch.object(downloader.Downloader, "_verify", staticmethod(slow)):
            started = dl.start(AR, convert_only=True)
            self.assertEqual(started["phase"], "verifying")
            self.assertTrue(entered.wait(2))
            state = dl.snapshot()
            self.assertEqual(state["total"], models.bytes_on_disk(models.repo_dir(AR)), "convert-only has a total")
            cancelled = dl.cancel()
            release.set()
            self.assertTrue(wait_for(lambda: not dl._cancel_requested))
        self.assertEqual(cancelled["status"], "cancelled")
        self.assertGreater(cancelled["bytes"], 0, "the kept download is reported, not 0")
        self.assertTrue(models.source_convertible(AR))
        self.assertEqual(self.converts, [])

    def test_cancel_during_verifying_after_a_fresh_download_keeps_it_too(self):
        entered, release = threading.Event(), threading.Event()
        dl = self.downloader()
        real = downloader.Downloader._verify

        def slow(model_id):
            entered.set()
            release.wait(5)
            return real(model_id)

        with patch.object(downloader.Downloader, "_verify", staticmethod(slow)), \
                patch.object(downloader, "hub_total", return_value=100):
            dl.start(AR)
            self.assertTrue(entered.wait(2))
            dl.cancel()
            release.set()
            self.assertTrue(wait_for(lambda: not dl._cancel_requested))
        self.assertTrue(models.source_convertible(AR))

    def test_a_cancel_after_the_converter_finished_still_drops_the_source(self):
        dl = self.downloader(converter=lambda model_id: (dl.cancel(), self.converter(model_id))[1])
        with patch.object(downloader, "hub_total", return_value=100):
            dl.start(AR)
            self.assertTrue(wait_for(lambda: not dl._cancel_requested and dl.snapshot()["status"] == "cancelled"))
        self.assertTrue(wait_for(lambda: [p.name for p in models.repo_dir(AR).iterdir()] == [models.CONVERTED_DIR]))
        self.assertTrue(models.present(AR))


class ConvertRouteTest(TurboArBase):
    def setUp(self):
        super().setUp()
        self.dl = self.downloader()
        for patcher in (patch.object(server, "DOWNLOAD", self.dl), patch.object(downloader, "hub_total",
                                                                                return_value=100)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_route_409_no_source_then_202_and_the_row_flag(self):
        res = server.download_convert({"model_id": AR})
        self.assertEqual(res.status_code, 409)
        self.assertEqual(json.loads(res.body)["code"], "no_source")
        self.assertEqual(server.download_convert({}).status_code, 400)
        write_checkpoint(self.root)
        row = next(r for r in server._models_info() if r["id"] == AR)
        self.assertIs(row["convertible"], True)
        self.assertIs(row["present"], False)
        res = server.download_convert({"model_id": AR})
        self.assertEqual(res.status_code, 202)
        self.assertEqual(json.loads(res.body)["download"]["phase"], "verifying")
        self.assertEqual(self.finish(self.dl)["status"], "done")
        self.assertEqual(server.download_convert({"model_id": AR}).status_code, 202, "already present: done, no work")
        self.assertEqual(self.converts, [AR])


class ConvertStepsTest(unittest.TestCase):
    """The pure steps of `ct2convert`, on a fake snapshot."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.snap = write_checkpoint(self.root / "cache")

    def test_preprocessor_config_is_written_with_128_mels(self):
        folder = self.root / "plain"
        folder.mkdir()
        (folder / "processor_config.json").write_text(json.dumps(
            {"processor_class": "WhisperProcessor", "feature_extractor": {"feature_size": 128, "n_fft": 400}}))
        self.assertEqual(ct2convert.write_preprocessor(folder), 128)
        self.assertEqual(json.loads((folder / "preprocessor_config.json").read_text()),
                         {"feature_size": 128, "n_fft": 400})

    def test_missing_feature_extractor_is_an_error_not_an_80_mel_fallback(self):
        folder = self.root / "plain"
        folder.mkdir()
        (folder / "processor_config.json").write_text("{}")
        with self.assertRaises(ct2convert.ConversionError):
            ct2convert.write_preprocessor(folder)

    def test_tokenizer_config_patch(self):
        patched = ct2convert.patch_tokenizer_config(
            {"extra_special_tokens": ["<a>", "<b>"], "backend": "tokenizers", "model_max_length": 448})
        self.assertEqual(patched, {"additional_special_tokens": ["<a>", "<b>"], "model_max_length": 448})
        self.assertEqual(ct2convert.patch_tokenizer_config({"backend": "x"}), {"additional_special_tokens": []})

    def test_stage_source_patches_a_copy_and_leaves_the_download_alone(self):
        stage = self.root / "stage"
        self.assertEqual(ct2convert.stage_source(self.snap, stage), 128)
        patched = json.loads((stage / "tokenizer_config.json").read_text())
        self.assertEqual(patched["additional_special_tokens"], ["<a>"])
        self.assertNotIn("backend", patched)
        self.assertNotIn("extra_special_tokens", patched)
        original = json.loads((self.snap / "tokenizer_config.json").read_text())
        self.assertIn("extra_special_tokens", original, "the download is never edited")
        self.assertFalse((self.snap / "preprocessor_config.json").exists())
        self.assertEqual(json.loads((stage / "preprocessor_config.json").read_text())["feature_size"], 128)
        self.assertFalse((stage / "config.json").is_symlink())
        self.assertTrue((stage / "model.safetensors").is_symlink())
        self.assertTrue((stage / "tokenizer.json").exists())

    def test_run_writes_source_json_last_and_renames(self):
        repo = self.snap.parent.parent
        meta = {"repo": "r", "revision": "rev", "source_sha256": GOOD_SHA, "quantization": "float16"}
        calls = []

        def fake_convert(stage, output, quantization):
            calls.append((stage.name, quantization, sorted(p.name for p in stage.iterdir())))
            output.mkdir()
            (output / "model.bin").write_bytes(b"abc")
            self.assertFalse((output / ct2convert.SOURCE_JSON).exists())

        with patch.object(ct2convert, "convert", fake_convert), patch.object(ct2convert, "verify_loads"):
            final = ct2convert.run(self.snap, repo, meta)
        self.assertEqual(final, repo / "ct2")
        self.assertFalse((repo / "ct2.tmp").exists())
        self.assertEqual(calls[0][:2], ("stage", "float16"))
        self.assertIn("preprocessor_config.json", calls[0][2])
        info = json.loads((final / "source.json").read_text())
        self.assertEqual(info["revision"], "rev")
        self.assertEqual(info["source_sha256"], GOOD_SHA)
        self.assertEqual(info["output_sha256"], hashlib.sha256(b"abc").hexdigest())
        self.assertIn("ctranslate2", info["converter"])

    def test_a_failed_convert_leaves_no_final_folder(self):
        repo = self.snap.parent.parent

        def boom(stage, output, quantization):
            output.mkdir()
            raise RuntimeError("out of memory")

        with patch.object(ct2convert, "convert", boom):
            rc = ct2convert.main(["x", str(self.snap), str(repo), json.dumps(
                {"repo": "r", "revision": "rev", "source_sha256": "s"})])
        self.assertEqual(rc, 1)
        self.assertFalse((repo / "ct2").exists())

    def test_verify_loads_rejects_the_80_mel_fallback(self):
        import types
        import numpy as np

        def fake_model(mels):
            return lambda path, **kw: types.SimpleNamespace(
                feature_extractor=types.SimpleNamespace(mel_filters=np.zeros((mels, 201))))

        import faster_whisper
        with patch.object(faster_whisper, "WhisperModel", fake_model(128)):
            ct2convert.verify_loads(self.root)
        with patch.object(faster_whisper, "WhisperModel", fake_model(80)), \
                self.assertRaises(ct2convert.ConversionError):
            ct2convert.verify_loads(self.root)

    def test_stage_refuses_anything_off_the_allowlist(self):
        (self.snap / "pytorch_model.bin").write_bytes(b"pickle")
        with self.assertRaises(ct2convert.ConversionError) as ctx:
            ct2convert.stage_source(self.snap, self.root / "stage")
        self.assertIn("pytorch_model.bin", str(ctx.exception))
        self.assertFalse((self.root / "stage" / "pytorch_model.bin").exists())

    def test_the_load_shim_asks_for_safetensors_and_renames_dtype(self):
        from ctranslate2.converters import transformers as T
        seen = {}

        class Fake:
            def __init__(self, *a, **kw):
                pass

            def load_model(self, model_class, path, **kwargs):
                seen["original"] = kwargs
                return "model"

            def convert(self, output, quantization=None, force=False):
                seen["shim"] = self.load_model(object, "p", dtype="float16")

        with patch.object(T, "TransformersConverter", Fake):
            ct2convert.convert(self.root, self.root / "out", "float16")
        self.assertEqual(seen["shim"], "model")
        self.assertEqual(seen["original"], {"torch_dtype": "float16", "use_safetensors": True})

    def test_tokenizer_patch_keeps_an_existing_value_and_coerces_a_mapping(self):
        keep = ct2convert.patch_tokenizer_config({"additional_special_tokens": ["<x>"], "extra_special_tokens": ["<y>"]})
        self.assertEqual(keep["additional_special_tokens"], ["<x>"])
        self.assertNotIn("extra_special_tokens", keep)
        mapped = ct2convert.patch_tokenizer_config({"extra_special_tokens": {"a": "<a>", "b": "<b>"}})
        self.assertEqual(mapped["additional_special_tokens"], ["<a>", "<b>"])

    def test_the_converter_imports_in_the_image(self):
        """Guard: the image must keep ctranslate2's transformers converter and the knobs the conversion uses."""
        from ctranslate2.converters import transformers as T

        init = inspect.signature(T.TransformersConverter.__init__).parameters
        for param in ("copy_files", "low_cpu_mem_usage"):
            self.assertIn(param, init)
        self.assertIn("quantization", inspect.signature(T.TransformersConverter.convert).parameters)
        self.assertTrue(callable(T.TransformersConverter.load_model))
        import faster_whisper  # noqa: F401  (verify_loads)


class LanguageRulesTest(TurboArBase):
    def refusal(self, language, model=AR, task="transcribe", translating=False):
        return server._engine_refusal(model, language, task, translating)

    def test_wrong_language_is_400_language_unsupported(self):
        for code in ("en", "fr", "EN"):
            res = self.refusal(code)
            self.assertEqual(res.status_code, 400, code)
            body = json.loads(res.body)
            self.assertEqual(body["error"]["code"], "language_unsupported")
            self.assertEqual(body["code"], "language_unsupported")
            self.assertIn("Arabic only", body["error"]["message"])

    def test_arabic_empty_and_auto_are_accepted(self):
        for code in ("ar", "AR", "", None, "auto", " Auto "):
            self.assertIsNone(self.refusal(code), repr(code))

    def test_empty_or_auto_becomes_arabic_and_unrestricted_rows_are_untouched(self):
        for code in ("", "auto", None):
            self.assertEqual(server._row_language(AR, code), "ar")
        self.assertEqual(server._row_language(AR, "ar"), "ar")
        self.assertEqual(server._row_language("large-v3", ""), "")
        self.assertEqual(server._row_language("large-v3", "auto"), "auto")
        self.assertEqual(server._row_language(models.PARAKEET_ID, ""), "en")
        self.assertIsNone(self.refusal("fr", model="large-v3"))

    def test_parakeet_keeps_its_english_only_rules(self):
        res = self.refusal("ar", model=models.PARAKEET_ID)
        self.assertEqual(json.loads(res.body)["error"]["code"], "language_unsupported")
        self.assertIn("English only", json.loads(res.body)["error"]["message"])
        res = self.refusal("en", model=models.PARAKEET_ID, translating=True)
        self.assertEqual(json.loads(res.body)["error"]["code"], "task_unsupported")

    def test_translate_is_400_task_unsupported_on_the_arabic_row(self):
        for kwargs in ({"task": "translate"}, {"translating": True}, {"task": "translate", "language": "ar"}):
            kwargs.setdefault("language", "")
            res = self.refusal(**kwargs)
            self.assertEqual(res.status_code, 400, kwargs)
            body = json.loads(res.body)
            self.assertEqual(body["error"]["code"], "task_unsupported")
            self.assertEqual(body["code"], "task_unsupported")
        self.assertIsNone(self.refusal("", model="large-v3", task="translate"))

    def test_request_without_language_runs_in_arabic_with_no_prompt(self):
        """Through the real `/v1/audio/transcriptions` handler: the model is called with language=ar, no prompt."""
        write_converted()
        calls = []

        class Capturing(FakeWhisper):
            def transcribe(self, path, **kwargs):
                calls.append(kwargs)
                return iter([Seg(0.0, 1.0, " marhaba")]), Info()

        self.h.loader = lambda path: Capturing(path)
        self.h.set_cache()
        res = self.transcribe_with(model=AR, language="", prompt="Dictionary: Hamza, Khartoum")
        self.assertEqual(res.status_code, 200, res.body)
        self.assertEqual(calls[0]["language"], "ar")
        self.assertIsNone(calls[0]["initial_prompt"], "the vocabulary prompt is off for this model")

        res = self.transcribe_with(model=AR, language="fr", prompt="x")
        self.assertEqual(res.status_code, 400)
        self.assertEqual(len(calls), 1, "a refused request never reaches the model")

    def test_other_models_still_get_their_prompt_and_language(self):
        from test_server import make_model
        make_model(self.root, "large-v3-turbo")
        calls = []

        class Capturing(FakeWhisper):
            def transcribe(self, path, **kwargs):
                calls.append(kwargs)
                return iter([Seg(0.0, 1.0, " hi")]), Info()

        self.h.loader = lambda path: Capturing(path)
        self.h.set_cache()
        res = self.transcribe_with(model="large-v3-turbo", language="", prompt="Dictionary: Hamza")
        self.assertEqual(res.status_code, 200)
        self.assertIsNone(calls[0]["language"])
        self.assertEqual(calls[0]["initial_prompt"], "Dictionary: Hamza")

    def transcribe_with(self, model, language, prompt):
        import asyncio
        from test_server import FakeRequest, Upload
        return asyncio.run(server.transcribe(
            FakeRequest(), file=Upload(), model=model, language=language, prompt=prompt,
            response_format="json", temperature="", task="transcribe"))


if __name__ == "__main__":
    unittest.main()
