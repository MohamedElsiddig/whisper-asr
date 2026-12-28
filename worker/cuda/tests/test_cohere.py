#!/usr/bin/env python3
"""Tests for the Cohere Transcribe 2 engine (CrispASR child process): no GPU, no network, no real binary.

    cd worker/cuda
    docker run --rm --network none -v "$PWD:/work" -w /work/tests --entrypoint /usr/src/.venv/bin/python3 \
        whisper-asr-api:local -m unittest test_cohere -v

`crispasr` is a stub script reached through `CRISPASR_BIN`; the models are a few bytes with the production
file names. The JSON fixture's shape (`transcription[].offsets/text/words[].t0/t1`) is the real CLI's.
"""
import asyncio
import json
import os
import shutil
import stat
import sys
import tempfile
import threading
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

import cohere
import downloader
import modelcache
import models
import server
from test_server import FakeRequest, Upload

COHERE = models.COHERE_ID
REAL_ROW = models.KNOWN[COHERE]


def w(text, t0, t1):
    return {"text": text, "t0": t0, "t1": t1}      # t0/t1 in 10 ms units


class ToSegmentsTest(unittest.TestCase):
    def test_words_become_segments_in_seconds(self):
        doc = {"transcription": [{"offsets": {"from": 0, "to": 2000}, "text": " Hello world.",
                                  "words": [w("Hello", 10, 50), w("world.", 60, 200)]}]}
        (seg,) = cohere.to_segments(doc)
        self.assertEqual((seg.start, seg.end, seg.text), (0.1, 2.0, "Hello world."))
        self.assertEqual([(x.word, x.start, x.end) for x in seg.words], [("Hello", 0.1, 0.5), ("world.", 0.6, 2.0)])

    def test_sentence_ends_split_including_arabic_question_mark(self):
        words = [w("a.", 0, 10), w("b!", 10, 20), w("c?", 20, 30), w("d…", 30, 40), w("e؟", 40, 50), w("f", 50, 60)]
        got = [s.text for s in cohere.to_segments({"transcription": [{"text": "", "words": words}]})]
        self.assertEqual(got, ["a.", "b!", "c?", "d…", "e؟", "f"])

    def test_a_pause_splits(self):
        doc = {"transcription": [{"text": "", "words": [w("one", 0, 50), w("two", 60, 100), w("three", 200, 250)]}]}
        got = [s.text for s in cohere.to_segments(doc)]
        self.assertEqual(got, ["one two", "three"])       # the 1.0 s gap closes, the 0.1 s one does not

    def test_a_segment_never_exceeds_30_seconds(self):
        words = [w(f"w{i}", i * 500, i * 500 + 400) for i in range(100)]     # 50 s, no pause, no full stop
        segs = cohere.to_segments({"transcription": [{"text": "", "words": words}]})
        self.assertGreater(len(segs), 1)
        self.assertTrue(all(s.end - s.start <= 30.0 for s in segs))
        self.assertEqual(sum(len(s.words) for s in segs), 100)

    def test_words_flow_across_entries_and_a_wordless_entry_keeps_its_place(self):
        doc = {"transcription": [
            {"offsets": {"from": 0, "to": 1000}, "text": "x", "words": [w("Good", 0, 50)]},
            {"offsets": {"from": 1000, "to": 2000}, "text": "morning.", "words": [w("morning.", 60, 100)]},
            {"offsets": {"from": 3000, "to": 9000}, "text": " no words here "},
            {"offsets": {"from": 9000, "to": 9500}, "text": "", "words": []},
            {"offsets": {"from": 9500, "to": 10000}, "text": "", "words": [w("end", 950, 1000)]},
        ]}
        segs = cohere.to_segments(doc)
        self.assertEqual([s.text for s in segs], ["Good morning.", "no words here", "end"])
        self.assertEqual((segs[1].start, segs[1].end), (3.0, 9.0))
        self.assertTrue(all(a.start <= a.end for a in segs))
        self.assertTrue(all(a.start <= b.start for a, b in zip(segs, segs[1:])))

    def test_empty_text_is_dropped(self):
        doc = {"transcription": [{"offsets": {"from": 0, "to": 5}, "text": "  ", "words": [w(" ", 0, 1)]}]}
        self.assertEqual(cohere.to_segments(doc), [])
        self.assertEqual(cohere.to_segments({}), [])


STUB = """#!{python}
import json, os, sys, time
args = sys.argv[1:]
with open(os.environ["STUB_LOG"], "w") as fh:
    json.dump(args, fh)
mode = os.environ.get("STUB_MODE", "ok")
if mode == "fail":
    print("SECRET TRANSCRIPT")
    sys.stderr.write("noise " * 100 + "SECRET TRANSCRIPT said here\\nerror: gpu on fire\\nmore SECRET TRANSCRIPT\\n")
    sys.exit(3)
if mode == "sleep":
    time.sleep(30)
doc = {{"transcription": [{{"offsets": {{"from": 0, "to": 900}}, "text": " Hi there.",
        "words": [{{"text": " Hi", "t0": 0, "t1": 40}}, {{"text": " there.", "t0": 50, "t1": 90}}]}}]}}
json.dump(doc, open(args[args.index("-of") + 1] + ".json", "w"))
"""


def write_wav(path, seconds=1.0):
    with wave.open(str(path), "wb") as fh:
        fh.setnchannels(1)
        fh.setsampwidth(2)
        fh.setframerate(16000)
        fh.writeframes(b"\0\0" * int(16000 * seconds))


class EngineTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        d = Path(self.tmp.name)
        self.bin, self.log, self.wav = d / "crispasr", d / "argv.json", d / "in.wav"
        self.bin.write_text(STUB.format(python=sys.executable))
        self.bin.chmod(self.bin.stat().st_mode | stat.S_IXUSR)
        write_wav(self.wav)
        for p in (patch.object(cohere, "BIN", str(self.bin)),
                  patch.dict(os.environ, {"STUB_LOG": str(self.log), "STUB_MODE": "ok"})):
            p.start()
            self.addCleanup(p.stop)
        self.engine = cohere.CohereEngine("/m/model.gguf", "/m/vad.bin")

    def test_command_line_and_result(self):
        segs, info = self.engine.transcribe(self.wav, language="ar", task="translate", initial_prompt="x")
        args = json.loads(self.log.read_text())
        self.assertEqual(args[args.index("-m") + 1], "/m/model.gguf")
        self.assertEqual(args[args.index("-vm") + 1], "/m/vad.bin")      # the pinned file, never `auto`
        self.assertEqual(args[args.index("-l") + 1], "ar")
        self.assertIn("--vad", args)
        self.assertIn("--cache-dir", args)
        self.assertIn("-ojf", args)
        self.assertNotIn("auto", args)
        self.assertEqual([s.text for s in segs], ["Hi there."])
        self.assertEqual((info.language, info.duration), ("ar", 1.0))

    def test_the_language_is_normalised(self):
        self.engine.transcribe(self.wav, language=" AR ")
        args = json.loads(self.log.read_text())
        self.assertEqual(args[args.index("-l") + 1], "ar")

    def test_the_workdir_is_removed(self):
        self.engine.transcribe(self.wav, language="en")
        args = json.loads(self.log.read_text())
        self.assertFalse(os.path.exists(os.path.dirname(args[args.index("-f") + 1])))

    def test_a_failed_run_raises_with_the_stderr_tail_and_no_transcript(self):
        os.environ["STUB_MODE"] = "fail"
        with self.assertRaises(RuntimeError) as ctx:
            self.engine.transcribe(self.wav, language="en")
        msg = str(ctx.exception)
        self.assertIn("exited 3: error: gpu on fire", msg)
        self.assertNotIn("SECRET", msg)
        self.assertLess(len(msg), 400)

    def test_a_timeout_raises(self):
        os.environ["STUB_MODE"] = "sleep"
        real_run = cohere.subprocess.run
        with patch.object(cohere.subprocess, "run", lambda cmd, **kw: real_run(cmd, **{**kw, "timeout": 0.5})):
            with self.assertRaisesRegex(RuntimeError, "timed out"):
                self.engine.transcribe(self.wav, language="en")


class RegistryTest(unittest.TestCase):
    def test_the_real_row(self):
        self.assertEqual(REAL_ROW.repo, "cstr/cohere-transcribe-2.0-GGUF")
        self.assertEqual(REAL_ROW.engine, "cohere")
        self.assertEqual(REAL_ROW.licence, "apache-2.0")
        self.assertFalse(REAL_ROW.promptable)
        self.assertEqual(REAL_ROW.weights, 2_313_732_064)
        self.assertEqual(REAL_ROW.bytes, 2_313_732_064 + 885_098)
        self.assertEqual(len(REAL_ROW.languages), 14)
        self.assertIn("ar", REAL_ROW.languages)
        self.assertEqual(models.engine(COHERE), "cohere")

    def test_aliases(self):
        for alias in (COHERE, "cohere", "Cohere", models.COHERE_REPO, models.COHERE_REPO.lower()):
            self.assertEqual(models.resolve(alias), COHERE, alias)

    def test_downloads_pin_both_repos(self):
        by_repo = {s["repo_id"]: s for s in models.download_specs(COHERE)}
        self.assertEqual(by_repo[models.COHERE_REPO], {"repo_id": models.COHERE_REPO, "revision": models.COHERE_REVISION,
                                                       "allow_patterns": [models.COHERE_FILE]})
        self.assertEqual(by_repo[models.COHERE_VAD_REPO],
                         {"repo_id": models.COHERE_VAD_REPO, "revision": models.COHERE_VAD_REVISION,
                          "allow_patterns": [models.COHERE_VAD_FILE]})
        self.assertEqual(models.COHERE_REVISION, "22225efed010d41d55c7b6e188111088fab07be4")
        self.assertEqual(models.COHERE_VAD_REVISION, "baa429e63d02402131ff3ed4369e9b40d4981627")

    def test_default_allowlist_has_both(self):
        with patch.dict(os.environ):
            os.environ.pop("WHISPER_DOWNLOAD_ALLOWLIST", None)
            allowed = models.download_allowlist()
            self.assertIn(models.COHERE_REPO, allowed)
            self.assertIn(models.COHERE_VAD_REPO, allowed)
            self.assertTrue(models.downloadable(COHERE))
        with patch.dict(os.environ, {"WHISPER_DOWNLOAD_ALLOWLIST": models.COHERE_REPO}):
            self.assertFalse(models.downloadable(COHERE))       # the VAD repo is needed too


class ResidentWhisper:
    """A model already in the card's cache. `vram_mb` is what the fake `nvidia-smi` gives back when it goes."""

    vram_mb = 3754


class CohereHarness(unittest.TestCase):
    """A temp models root, a patched registry and a cache with the Cohere row and tiny files (no tests)."""

    GGUF, VAD = 40, 10

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="cohere-test-")
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.known = {WHISPER_ID: models.Model("acme/turbo", WHISPER_ID, 40, 40, licence="mit"), COHERE: REAL_ROW}
        self.free = {"mb": 20000}
        self.gpu_lock = threading.Lock()
        for p in (patch.object(models, "MODELS_ROOT", self.root), patch.object(models, "KNOWN", self.known),
                  patch.object(server, "JOBS_FILE", os.path.join(self.root, "jobs.jsonl")),
                  patch.object(server, "DATA_DIR", self.root), patch.object(server, "WORKER_TOKEN", ""),
                  patch.object(server, "_model_lock", self.gpu_lock),
                  patch.object(models, "COHERE_BYTES", self.GGUF), patch.object(models, "COHERE_VAD_BYTES", self.VAD),
                  patch.object(cohere, "BIN", sys.executable)):
            p.start()
            self.addCleanup(p.stop)
        with server._store_lock:
            server._jobs.clear()
            server._order.clear()
        server._waiting = 0

        def whisper_loader(path):
            raise AssertionError("Whisper must not be loaded by these tests")

        self.cache = modelcache.ModelCache(self.gpu_lock, "cuda", "float16", max_loaded=1, idle_unload_min=5.0,
                                           loader=whisper_loader, free_mb=self.free_vram)
        p = patch.object(server, "CACHE", self.cache)
        p.start()
        self.addCleanup(p.stop)

    def free_vram(self) -> int:
        """Free MB: the card's idle figure (`self.free`) minus whatever our resident models hold."""
        return self.free["mb"] - sum(getattr(m, "vram_mb", 0) for m in self.cache._cache.values())

    def make_cohere(self, gguf=True, vad=True):
        if gguf:
            snap = Path(self.root) / f"models--{models.COHERE_REPO.replace('/', '--')}" / "snapshots" / "rev1"
            snap.mkdir(parents=True, exist_ok=True)
            (snap / models.COHERE_FILE).write_bytes(b"\0" * self.GGUF)
        if vad:
            snap = Path(self.root) / f"models--{models.COHERE_VAD_REPO.replace('/', '--')}" / "snapshots" \
                / models.COHERE_VAD_REVISION
            snap.mkdir(parents=True, exist_ok=True)
            (snap / models.COHERE_VAD_FILE).write_bytes(b"\0" * self.VAD)


class ModelsTest(CohereHarness):
    def test_present_needs_both_files(self):
        self.assertFalse(models.present(COHERE))
        self.make_cohere(vad=False)
        self.assertFalse(models.present(COHERE))
        self.make_cohere()
        self.assertTrue(models.present(COHERE))
        self.assertEqual(models.cohere_vad_path().name, models.COHERE_VAD_FILE)

    def test_a_vad_of_the_wrong_size_is_not_present(self):
        self.make_cohere()
        vad = models.cohere_vad_path()
        vad.write_bytes(b"\0" * (self.VAD * 3))
        self.assertIsNone(models.cohere_vad_path())
        self.assertFalse(models.present(COHERE))

    def test_sha256_checks_the_gguf(self):
        self.make_cohere()
        self.assertEqual(models.verify_sha256(COHERE), [models.COHERE_FILE, models.COHERE_VAD_FILE])    # stand-ins
        import hashlib
        good = hashlib.sha256(b"\0" * self.GGUF).hexdigest()
        with patch.object(models, "COHERE_SHA256", good):
            self.assertEqual(models.verify_sha256(COHERE), [models.COHERE_VAD_FILE])    # the VAD hash is enforced
            with patch.object(models, "COHERE_VAD_SHA256", hashlib.sha256(b"\0" * self.VAD).hexdigest()):
                self.assertEqual(models.verify_sha256(COHERE), [])


    def test_verify_deletes_a_bad_vad_and_keeps_the_good_gguf(self):
        import hashlib
        self.make_cohere(vad=False)
        vad_repo = Path(self.root) / f"models--{models.COHERE_VAD_REPO.replace('/', '--')}"
        snap = vad_repo / "snapshots" / models.COHERE_VAD_REVISION
        snap.mkdir(parents=True)
        (vad_repo / "blobs").mkdir()
        blob = vad_repo / "blobs" / "abc"
        blob.write_bytes(b"\1" * self.VAD)                  # right size, wrong content
        (snap / models.COHERE_VAD_FILE).symlink_to(blob)
        gguf = models.snapshot(COHERE) / models.COHERE_FILE
        with patch.object(models, "COHERE_SHA256", hashlib.sha256(b"\0" * self.GGUF).hexdigest()):
            self.assertEqual(downloader.Downloader._verify(COHERE), [models.COHERE_VAD_FILE])
        self.assertFalse(snap.joinpath(models.COHERE_VAD_FILE).is_symlink())
        self.assertFalse(blob.exists())
        self.assertTrue(gguf.is_file())
        self.assertFalse(models.present(COHERE))


class CacheTest(CohereHarness):
    def acquire(self):
        return self.cache.acquire(COHERE)

    def test_not_installed(self):
        self.make_cohere(vad=False)
        with self.assertRaises(models.NotInstalled):
            self.acquire()

    def test_missing_binary_is_not_installed(self):
        self.make_cohere()
        with patch.object(cohere, "BIN", "/nonexistent/crispasr"), self.assertRaises(models.NotInstalled):
            self.acquire()

    def test_it_never_takes_a_slot(self):
        self.make_cohere()
        resident = ResidentWhisper()
        self.cache._cache[WHISPER_ID] = resident
        engine = self.acquire()
        self.assertIsInstance(engine, cohere.CohereEngine)
        self.assertTrue(engine.gguf.endswith(models.COHERE_FILE))
        self.assertTrue(engine.vad.endswith(models.COHERE_VAD_FILE))
        self.assertEqual(self.cache.stats()["loaded_models"], [WHISPER_ID])
        self.assertIsNot(self.acquire(), engine)                # fresh each time

    def test_turbo_is_evicted_only_when_vram_is_short(self):
        self.make_cohere()
        resident = ResidentWhisper()
        self.cache._cache[WHISPER_ID] = resident
        self.free["mb"] = 3600 + ResidentWhisper.vram_mb - 1       # one MB short while Turbo is resident
        self.acquire()
        self.assertEqual(self.cache.loaded_ids(), [])

    def test_vram_insufficient_when_nothing_is_left_to_drop(self):
        self.make_cohere()
        self.free["mb"] = 1000
        with self.assertRaises(modelcache.VRAMInsufficient) as ctx:
            self.acquire()
        self.assertEqual(ctx.exception.need_mb, modelcache.COHERE_MB)
        self.assertEqual(self.cache.need_mb(COHERE), 3600)


WHISPER_ID = "large-v3-turbo"


class ServerTest(CohereHarness):
    def call(self, language="en", path="/v1/audio/transcriptions", task="transcribe", data=b"RIFF" + b"\0" * 64,
             fmt="json", granularities=None):
        async def run():
            return await server.transcribe(
                FakeRequest(path), file=Upload(data), model=COHERE, language=language, prompt="",
                response_format=fmt, temperature="", task=task, timestamp_granularities=granularities)
        return asyncio.run(run())

    def test_translate_is_400_task_unsupported(self):
        self.make_cohere()
        for kwargs in ({"path": "/v1/audio/translations"}, {"task": "translate"}):
            res = self.call(**kwargs)
            self.assertEqual(res.status_code, 400)
            self.assertEqual(json.loads(res.body)["error"]["code"], "task_unsupported")

    def test_missing_language_is_400_language_required(self):
        self.make_cohere()
        for language in ("", "auto", " AUTO "):
            res = self.call(language=language)
            body = json.loads(res.body)
            self.assertEqual((res.status_code, body["error"]["code"], body["code"]), (400, "language_required",
                                                                                       "language_required"))
            self.assertIn("needs the language", body["error"]["message"])

    def test_unsupported_language_is_400_language_unsupported(self):
        self.make_cohere()
        res = self.call(language="ru")
        self.assertEqual(res.status_code, 400)
        self.assertEqual(json.loads(res.body)["error"]["code"], "language_unsupported")

    def test_health_and_models_list_it(self):
        self.make_cohere()
        row = next(r for r in server.health()["models"] if r["id"] == COHERE)
        self.assertEqual((row["engine"], row["present"], len(row["languages"])), ("cohere", True, 14))
        self.assertEqual(row["need_mb"], modelcache.COHERE_MB)
        self.assertIn(COHERE, [m["id"] for m in server.models_list()["data"]])

    def test_end_to_end_through_the_stub_binary(self):
        self.make_cohere()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        binary, wav = Path(tmp.name) / "crispasr", Path(tmp.name) / "in.wav"
        binary.write_text(STUB.format(python=sys.executable))
        binary.chmod(0o755)
        write_wav(wav)
        with patch.object(cohere, "BIN", str(binary)), \
                patch.dict(os.environ, {"STUB_LOG": os.path.join(tmp.name, "argv.json"), "STUB_MODE": "ok"}):
            res = self.call(language="en", data=wav.read_bytes(), fmt="verbose_json", granularities=["word"])
        self.assertEqual(res.status_code, 200)
        body = json.loads(res.body)
        self.assertEqual(body["text"], "Hi there.")
        self.assertEqual(body["language"], "en")
        self.assertEqual([x["word"] for x in body["words"]], ["Hi", "there."])
        self.assertEqual(body["segments"][0]["text"], "Hi there.")


if __name__ == "__main__":
    unittest.main()
