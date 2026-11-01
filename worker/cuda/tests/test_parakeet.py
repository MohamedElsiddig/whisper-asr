#!/usr/bin/env python3
"""Tests for the CUDA worker's Parakeet engine (P11 S1a): no GPU, no network, no onnx-asr.

    cd worker/cuda
    docker run --rm -v "$PWD:/work" -w /work --entrypoint /usr/src/.venv/bin/python3 \
        whisper-asr-api:local -m unittest discover -s tests -v

`onnx_asr` is replaced by a fake module in `sys.modules`, the model cache by one with a fake Parakeet
loader, and the models by tiny temp files (the sizes are shrunk exactly as `test_server` shrinks Whisper's)
— so a run needs neither the 2.5 GB weights nor a card. What is *not* faked is the shape of the rows, the
status codes and the two locks: those are the contract the app (P11 S2) is written against.
"""
import asyncio
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import types
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

import downloader
import modelcache
import models
import parakeet
import server
from test_server import Upload, make_model, wait_for

PARAKEET = models.PARAKEET_ID
WHISPER = "large-v3-turbo"

# The real file sets, captured before `setUp` shrinks them: one test asserts the measured byte totals.
REAL_PARAKEET_FILES = dict(models.PARAKEET_FILES)
REAL_KNOWN = dict(models.KNOWN)
REAL_VAD_FILES = models.VAD_FILES

# Tiny stand-ins with the same names, so a "complete download" is a few bytes.
SMALL_PARAKEET_FILES = {
    "int8": (("config.json", 10), ("encoder-model.int8.onnx", 20),
             ("decoder_joint-model.int8.onnx", 20), ("vocab.txt", 10)),
    "fp32": (("config.json", 10), ("encoder-model.onnx", 20), ("encoder-model.onnx.data", 30),
             ("decoder_joint-model.onnx", 20), ("vocab.txt", 10)),
}
SMALL_VAD_FILES = (("config.json", 10), ("silero_vad.onnx", 20))


# ---------------------------------------------------------------- fakes


class FakeSegment:
    """What onnx-asr's `TimestampedSegmentResult` gives us: start, end, text and token timestamps."""

    def __init__(self, start, end, text):
        self.start, self.end, self.text = start, end, text
        self.timestamps = [0.0] * max(1, len(text.split()))
        self.tokens = text.split()
        self.logprobs = [-0.1] * max(1, len(text.split()))


class FakeVadAdapter:
    """`with_vad(...).with_timestamps()`: the two calls `ParakeetEngine.transcribe` makes, in order."""

    def __init__(self, engine):
        self.engine = engine

    def with_timestamps(self):
        self.engine.calls.append("with_timestamps")
        return self

    def recognize(self, pcm, sample_rate=None, **_kwargs):
        self.engine.calls.append(("recognize", sample_rate, len(pcm)))
        return iter(self.engine.segments)


class FakeAsr:
    """What `onnx_asr.load_model(...)` returns."""

    def __init__(self, engine):
        self.engine = engine

    def with_vad(self, vad, **options):
        self.engine.calls.append(("with_vad", vad, options))
        return FakeVadAdapter(self.engine)

    def with_timestamps(self):
        """The no-VAD adapter `ParakeetEngine._plain_text` uses to recover an empty segment."""
        return FakePlainAdapter(self.engine)


class FakePlainAdapter:
    def __init__(self, engine):
        self.engine = engine

    def recognize(self, pcm, sample_rate=None, **_kwargs):
        text = self.engine.plain_text(len(pcm))
        self.engine.plain_calls.append((len(pcm), text))
        return types.SimpleNamespace(text=text)


class FakeEngine:
    """Stands in for `parakeet.ParakeetEngine` in the cache: records load/unload, yields segments."""

    def __init__(self, path=None, segments=None):
        self.path = path
        self.segments = segments if segments is not None else [FakeSegment(0.0, 1.0, " hello world")]
        self.loaded = False
        self.unloads = 0
        self.transcribe_calls = []
        self.calls = []
        self.plain_calls = []
        self.plain_text = lambda samples: ""

    def load(self):
        self.loaded = True
        return self

    def unload(self):
        self.loaded = False
        self.unloads += 1

    def transcribe(self, path, **kwargs):
        self.transcribe_calls.append((path, kwargs))
        return list(self.segments), parakeet.Info(duration=2.5)


class ResidentWhisper:
    """A model already in the card's cache. `vram_mb` is what the fake `nvidia-smi` gives back when it goes."""

    vram_mb = 3754        # large-v3's measured footprint (L1)

    def __init__(self):
        self.dropped = False

    def unload(self):
        self.dropped = True


def fake_onnx_asr(engine):
    """A `sys.modules["onnx_asr"]` whose `load_vad`/`load_model` record their arguments."""
    module = types.ModuleType("onnx_asr")
    module.__version__ = "0.12.0"
    module.state = {"vad": [], "model": []}

    def load_vad(name, path=None, providers=None, **_kwargs):
        module.state["vad"].append({"name": name, "path": path, "providers": list(providers or [])})
        return "fake-vad"

    def load_model(name, path=None, quantization=None, providers=None, **_kwargs):
        module.state["model"].append({"name": name, "path": path, "quantization": quantization,
                                      "providers": list(providers or [])})
        return FakeAsr(engine)

    module.load_vad = load_vad
    module.load_model = load_model
    return module


class FakeRequest:
    """Only `url.path` is read, to tell `/transcriptions` from `/translations`."""

    def __init__(self, path="/v1/audio/transcriptions"):
        self.url = types.SimpleNamespace(path=path)


# ---------------------------------------------------------------- the worker surface


class ParakeetHarness(unittest.TestCase):
    """The fixture and helpers only (no tests), shared with `test_parakeet_auto`."""

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="parakeet-")
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.known = {
            WHISPER: models.Model("acme/turbo", WHISPER, 40, 40, licence="mit"),
            PARAKEET: models.Model(models.PARAKEET_REPO, PARAKEET, 80, 80,
                                   engine="parakeet", languages=("en",), licence="cc-by-4.0"),
        }
        self.free = {"mb": 20000}
        self.cpu_lock = threading.Lock()
        self.gpu_lock = threading.Lock()
        self.engine = FakeEngine()
        self.free_calls = []

        patches = [
            patch.object(models, "MODELS_ROOT", self.root),
            patch.object(models, "KNOWN", self.known),
            patch.object(models, "PARAKEET_FILES", SMALL_PARAKEET_FILES),
            patch.object(models, "VAD_FILES", SMALL_VAD_FILES),
            patch.object(models, "PARAKEET_SHA256", {}),         # the stand-in files are not the pinned ones
            patch.object(server, "JOBS_FILE", os.path.join(self.root, "jobs.jsonl")),
            patch.object(server, "DATA_DIR", self.root),
            patch.object(server, "WORKER_TOKEN", ""),
            patch.object(server, "_model_lock", self.gpu_lock),
            patch.object(server, "_parakeet_lock", self.cpu_lock),
            # the clip is a command unless a test says otherwise
            patch.object(parakeet, "audio_seconds", lambda path: 5.0),
            patch.dict(os.environ, {"PARAKEET_PROVIDER": "cuda"}),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

        with server._store_lock:
            server._jobs.clear()
            server._order.clear()
        server._waiting = 0
        self.cache = self.set_cache()

    # ---------------------------------------------------------------- helpers
    def free_vram(self) -> int:
        """Free MB: the card's idle figure (`self.free`) minus whatever our resident models hold."""
        self.free_calls.append(1)
        total = self.free["mb"]
        for model in list(self.cache._cache.values()):
            total -= getattr(model, "vram_mb", 0)
        return total

    def set_cache(self, parakeet_loader=None, cpu_lock=None):
        cache = modelcache.ModelCache(
            self.gpu_lock, "cuda", "float16", max_loaded=1, idle_unload_min=5.0,
            loader=self.whisper_loader, parakeet_loader=parakeet_loader or self.parakeet_loader,
            free_mb=self.free_vram, cpu_lock=cpu_lock or self.cpu_lock,
        )
        p = patch.object(server, "CACHE", cache)
        p.start()
        self.addCleanup(p.stop)
        return cache

    def parakeet_loader(self, path):
        self.engine.path = path
        return self.engine.load()

    @staticmethod
    def whisper_loader(path):
        raise AssertionError("Whisper must not be loaded by these tests")

    def make_parakeet(self) -> Path:
        """A complete Parakeet download: **both** file sets (the provider picks one) plus the Silero VAD."""
        folder = Path(self.root) / f"models--{models.PARAKEET_REPO.replace('/', '--')}" / \
            "snapshots" / "rev1"
        folder.mkdir(parents=True, exist_ok=True)
        for files in models.PARAKEET_FILES.values():
            for name, size in files:
                (folder / name).write_bytes(b"\0" * size)
        vad = Path(self.root) / f"models--{models.VAD_REPO.replace('/', '--')}" / "snapshots" / "rev1"
        vad.mkdir(parents=True, exist_ok=True)
        for name, size in models.VAD_FILES:
            (vad / name).write_bytes(b"\0" * size)
        return folder

    def transcribe(self, model=PARAKEET, language="", task="transcribe",
                   path="/v1/audio/transcriptions"):
        """One real request through the endpoint (the path decides translate vs transcribe)."""

        async def run():
            return await server.transcribe(
                FakeRequest(path), file=Upload(), model=model, language=language, prompt="",
                response_format="json", temperature="", task=task,
            )

        return asyncio.run(run())

    @staticmethod
    def body(response):
        return json.loads(response.body)


class ParakeetTest(ParakeetHarness):
    # ---------------------------------------------------------------- the registry row
    def test_row_values(self):
        """The frozen contract (PARAKEET-PLAN §5): engine, languages, licence and the provider."""
        make_model(self.root, WHISPER, known=self.known)
        self.make_parakeet()
        rows = {row["id"]: row for row in server.health()["models"]}

        row = rows[PARAKEET]
        self.assertEqual(row["engine"], "parakeet")
        self.assertEqual(row["languages"], ["en"])
        self.assertEqual(row["licence"], "cc-by-4.0")
        self.assertEqual(row["provider"], "cuda")
        self.assertTrue(row["present"])
        self.assertFalse(row["default"])
        self.assertEqual(row["need_mb"], modelcache.PARAKEET_CUDA_MB)

        whisper = rows[WHISPER]
        self.assertEqual(whisper["engine"], "whisper")
        self.assertIsNone(whisper["languages"])        # unrestricted, not "no languages"
        self.assertEqual(whisper["licence"], "mit")
        self.assertNotIn("provider", whisper)          # the provider is a Parakeet fact only

    def test_aliases_resolve_to_the_parakeet_id(self):
        for alias in ("parakeet-tdt-0.6b-v2", "parakeet-v2", "parakeet", models.PARAKEET_REPO):
            self.assertEqual(models.resolve(alias), PARAKEET, alias)

    def test_engine_languages_and_licence(self):
        self.assertEqual(models.engine(PARAKEET), "parakeet")
        self.assertEqual(models.languages(PARAKEET), ("en",))
        self.assertEqual(models.licence(PARAKEET), "cc-by-4.0")
        with patch.object(models, "KNOWN", REAL_KNOWN):
            # the Whisper cards are MIT (checked 2026-10-29), Parakeet's is CC-BY-4.0
            self.assertEqual(models.licence("large-v3"), "mit")
            self.assertEqual(models.licence("large-v3-turbo"), "mit")
        self.assertIsNone(models.licence("nope"))
        self.assertEqual(models.engine("nope"), "whisper")     # an unknown id is never Parakeet

    def test_the_file_set_follows_the_provider(self):
        """The measured totals, and the quantization onnx-asr is told to load (they must agree)."""
        with patch.dict(os.environ, {"PARAKEET_PROVIDER": "cpu"}), \
                patch.object(models, "PARAKEET_FILES", REAL_PARAKEET_FILES), \
                patch.object(models, "VAD_FILES", REAL_VAD_FILES):
            self.assertEqual(models.parakeet_quantization(), "int8")
            self.assertEqual(models.parakeet_bytes(), 661_191_781)
            self.assertEqual(parakeet.QUANTIZATION["cpu"], "int8")
            self.assertTrue(models.runs_on_cpu(PARAKEET))
            self.assertFalse(models.runs_on_cpu(WHISPER))
            self.assertEqual(sum(size for _n, size in REAL_VAD_FILES), 2_327_554)
        with patch.object(models, "PARAKEET_FILES", REAL_PARAKEET_FILES):
            self.assertEqual(models.parakeet_quantization(), "fp32")
            self.assertEqual(models.parakeet_bytes(), 2_512_992_566)
        self.assertIsNone(parakeet.QUANTIZATION["cuda"], "None = the fp32 files")
        self.assertFalse(models.runs_on_cpu(PARAKEET))

    def test_an_unreadable_provider_falls_back_to_cuda(self):
        with patch.dict(os.environ, {"PARAKEET_PROVIDER": "tensorrt"}):
            self.assertEqual(models.parakeet_provider(), "cuda")

    def test_a_parakeet_model_without_its_vad_is_not_present(self):
        folder = Path(self.root) / f"models--{models.PARAKEET_REPO.replace('/', '--')}" / \
            "snapshots" / "rev1"
        folder.mkdir(parents=True)
        for name, size in models.parakeet_files():
            (folder / name).write_bytes(b"\0" * size)
        self.assertIsNotNone(models.snapshot(PARAKEET))
        self.assertFalse(models.present(PARAKEET), "silero VAD missing: the engine cannot run")
        self.make_parakeet()
        self.assertTrue(models.present(PARAKEET))
        self.assertIsNotNone(models.vad_snapshot())

    def test_a_truncated_parakeet_file_counts_as_missing(self):
        folder = self.make_parakeet()
        (folder / "encoder-model.onnx.data").write_bytes(b"\0" * 2)
        self.assertFalse(models.present(PARAKEET))
        self.assertFalse(models.present(PARAKEET))     # still false: no half-model is ever loaded

    # ---------------------------------------------------------------- download + allowlist
    def test_download_fetches_the_model_and_the_vad_with_allow_patterns(self):
        specs = models.download_specs(PARAKEET)
        self.assertEqual([spec["repo_id"] for spec in specs], [models.PARAKEET_REPO, models.VAD_REPO])
        self.assertIn("encoder-model.onnx", specs[0]["allow_patterns"])
        self.assertNotIn("encoder-model.int8.onnx", specs[0]["allow_patterns"],
                         "the fp32 provider must not fetch the int8 files")
        self.assertEqual(models.download_specs(WHISPER), [{"repo_id": "acme/turbo"}])

    def test_download_answers_202_and_403_when_silero_is_off_the_allowlist(self):
        def runner(specs, root):
            self.assertEqual([s["repo_id"] for s in specs], [models.PARAKEET_REPO, models.VAD_REPO])
            self.make_parakeet()
            return 0, ""

        dl = downloader.Downloader(runner=runner)
        patcher = patch.object(server, "DOWNLOAD", dl)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(lambda: dl.cancel() if dl.snapshot()["status"] == "running" else None)

        with patch.dict(os.environ, {"WHISPER_DOWNLOAD_ALLOWLIST": f"acme/turbo,{models.PARAKEET_REPO}"}):
            res = server.download_model({"model_id": PARAKEET})
            self.assertEqual(res.status_code, 403)
            self.assertIn(models.VAD_REPO, self.body(res)["error"])
            self.assertEqual(dl.snapshot()["status"], "idle", "a refused download never starts")

        with patch.dict(os.environ, {"WHISPER_DOWNLOAD_ALLOWLIST":
                                     f"acme/turbo,{models.PARAKEET_REPO},{models.VAD_REPO}"}):
            res = server.download_model({"model_id": PARAKEET})
            self.assertEqual(res.status_code, 202)
            self.assertTrue(wait_for(lambda: server.health()["download"]["status"] == "done"))

        self.assertTrue(models.present(PARAKEET))

    def test_the_default_allowlist_covers_both_parakeet_repos(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("WHISPER_DOWNLOAD_ALLOWLIST", None)
            allowed = models.download_allowlist()
        self.assertIn(models.PARAKEET_REPO, allowed)
        self.assertIn(models.VAD_REPO, allowed)
        self.assertTrue(models.downloadable(PARAKEET))

    # ---------------------------------------------------------------- the 400s
    def test_non_english_is_400_language_unsupported(self):
        self.make_parakeet()
        res = self.transcribe(language="ar")
        self.assertEqual(res.status_code, 400)
        body = self.body(res)
        self.assertEqual(body["error"]["code"], "language_unsupported")
        self.assertEqual(body["code"], "language_unsupported")     # the flat spelling too
        self.assertIn("English only", body["error"]["message"])
        self.assertEqual(self.engine.transcribe_calls, [])         # never reached the engine
        self.assertEqual(server._jobs, {})                         # nor created a job

    def test_english_is_accepted(self):
        self.make_parakeet()
        for language in ("", "en", "EN"):
            res = self.transcribe(language=language)
            self.assertEqual(res.status_code, 200, language)

    def test_translate_route_and_task_are_400_task_unsupported(self):
        self.make_parakeet()
        for kwargs in ({"path": "/v1/audio/translations"}, {"task": "translate"}):
            res = self.transcribe(**kwargs)
            self.assertEqual(res.status_code, 400, kwargs)
            self.assertEqual(self.body(res)["error"]["code"], "task_unsupported", kwargs)
            self.assertEqual(self.engine.transcribe_calls, [], kwargs)

    def test_translate_still_works_on_a_whisper_model(self):
        """The guard is Parakeet's, never the route's: a Whisper translation is untouched."""
        make_model(self.root, WHISPER, known=self.known)
        cache = self.set_cache(parakeet_loader=self.parakeet_loader)
        cache._loader = lambda path: FakeWhisper()
        with patch.object(server, "CACHE", cache):
            res = self.transcribe(model=WHISPER, task="translate", path="/v1/audio/translations")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(self.body(res)["task"], "translate")

    # ---------------------------------------------------------------- inference
    def test_english_request_transcribes_and_shapes_the_response(self):
        self.make_parakeet()
        self.engine.segments = [FakeSegment(0.0, 1.25, " hello world"), FakeSegment(1.25, 2.5, "again")]
        res = self.transcribe()

        self.assertEqual(res.status_code, 200)
        body = self.body(res)
        self.assertEqual(body["text"], "hello world again")
        self.assertEqual(body["language"], "en")
        self.assertEqual(body["model"], PARAKEET)
        self.assertEqual(body["duration"], 2.5)                    # from the engine's info
        self.assertEqual(body["task"], "transcribe")
        self.assertIs(body["evicted_text_model"], False)

        job = next(iter(server._jobs.values()))
        self.assertEqual(job["model"], PARAKEET)
        self.assertEqual(job["status"], "done")
        self.assertEqual([(s["start"], s["end"], s["text"]) for s in job["segments"]],
                         [(0.0, 1.25, "hello world"), (1.25, 2.5, "again")])

    def test_no_prompt_and_no_whisper_options_reach_parakeet(self):
        """PARAKEET-PLAN §4.5: no initial prompt (the app sets `vocab_skipped`), no beam, no language."""
        self.make_parakeet()
        self.transcribe()
        self.assertEqual(len(self.engine.transcribe_calls), 1)
        _path, kwargs = self.engine.transcribe_calls[0]
        self.assertEqual(kwargs, {})

    # ---------------------------------------------------------------- VRAM policy
    def test_cpu_provider_never_asks_the_gpu_for_memory(self):
        """A CPU model holds RAM: no nvidia-smi, no pre-flight, no text-model eviction, no GPU queue."""
        self.make_parakeet()
        calls = []
        cache = modelcache.ModelCache(
            self.gpu_lock, "cuda", "float16", max_loaded=1,
            loader=self.whisper_loader, parakeet_loader=self.parakeet_loader,
            free_mb=lambda: calls.append(1) or 12, cpu_lock=self.cpu_lock,
        )
        with patch.dict(os.environ, {"PARAKEET_PROVIDER": "cpu"}), \
                patch.object(server, "CACHE", cache), patch.object(server, "TEXT_RUNTIME") as text:
            self.assertEqual(cache.need_mb(PARAKEET), 0)
            res = self.transcribe()
        text.unload.assert_not_called()

        self.assertEqual(res.status_code, 200)
        self.assertEqual(calls, [], "the CPU provider must not ask the GPU for free memory")
        self.assertEqual(cache.stats()["loaded_models"], [])
        self.assertEqual(cache.loaded_ids(), [PARAKEET])
        self.assertTrue(cache.is_loaded(PARAKEET))
        self.assertEqual(server._waiting, 0, "a CPU request is not part of the GPU queue")

    def test_cuda_long_audio_evicts_whisper_first(self):
        """L1: fp32 on a 900 s clip needs 5,450 MB — a resident large-v3 steps aside instead of a 507."""
        self.make_parakeet()
        resident = ResidentWhisper()
        self.cache._cache[WHISPER] = resident          # what the previous job left on the card
        with patch.object(parakeet, "audio_seconds", lambda path: 900.0):
            res = self.transcribe()

        self.assertEqual(res.status_code, 200)
        self.assertTrue(resident.dropped, "Whisper must be evicted, not OOMed around")
        self.assertEqual(self.cache.stats()["loaded_models"], [PARAKEET])
        self.assertIsNotNone(self.cache.last_load_ms(PARAKEET))
        self.assertGreater(self.cache.need_mb(PARAKEET, 900.0), modelcache.PARAKEET_CUDA_MB)

    def test_cuda_long_audio_is_507_vram_insufficient_with_its_detail(self):
        """Nothing left to evict: an honest 507 that names the long-audio case, never a CUDA abort."""
        self.make_parakeet()
        self.free["mb"] = 2000                          # far less than the long-clip figure
        with patch.object(parakeet, "audio_seconds", lambda path: 900.0):
            res = self.transcribe()

        self.assertEqual(res.status_code, 507)
        body = self.body(res)
        self.assertEqual(body["error"], "vram_insufficient")
        self.assertEqual(body["detail"], "parakeet_long_audio")
        self.assertEqual(body["need_mb"], modelcache.PARAKEET_LONG_MB)
        self.assertIn("free_mb", body)
        job = next(iter(server._jobs.values()))
        self.assertEqual(job["status"], "failed")

    def test_an_unreadable_duration_is_planned_as_long_audio(self):
        """An unknown length must not be planned as a command: the 507 is honest, an OOM is not."""
        self.make_parakeet()
        self.free["mb"] = 2000
        with patch.object(parakeet, "audio_seconds", lambda path: None):
            res = self.transcribe()
        self.assertEqual(res.status_code, 507)
        self.assertEqual(self.body(res)["detail"], "parakeet_long_audio")

    def test_a_short_clip_fits_beside_whisper(self):
        """L1 measured 7,525 of 8,188 MiB for fp32 + a resident large-v3 on short audio: no eviction."""
        self.make_parakeet()
        resident = ResidentWhisper()
        self.cache._cache[WHISPER] = resident
        self.cache.max_loaded = 2                     # opt-in: two models may share the card
        res = self.transcribe()
        self.assertEqual(res.status_code, 200)
        self.assertFalse(resident.dropped)
        self.assertEqual(self.cache.stats()["loaded_models"], [WHISPER, PARAKEET])

    # ---------------------------------------------------------------- locks
    def test_cpu_lock_is_separate(self):
        """An English command on the CPU provider must not wait for a Whisper chunk (P11 L2)."""
        self.make_parakeet()
        with patch.dict(os.environ, {"PARAKEET_PROVIDER": "cpu"}):
            self.assertIsNot(server._lock_for(PARAKEET), server._lock_for(WHISPER))
            self.assertIs(server._lock_for(PARAKEET), self.cpu_lock)
            self.assertIs(server._lock_for(WHISPER), self.gpu_lock)
            self.assertIs(server.CACHE.cpu, self.cpu_lock)

            result = {}

            def call():
                result["res"] = self.transcribe()

            self.gpu_lock.acquire()                    # a Whisper chunk owns the GPU
            try:
                worker = threading.Thread(target=call, daemon=True)
                worker.start()
                worker.join(3)
                self.assertFalse(worker.is_alive(), "the CPU request waited for the GPU lock")
            finally:
                self.gpu_lock.release()
        self.assertEqual(result["res"].status_code, 200)

    def test_a_cuda_parakeet_shares_the_gpu_lock(self):
        self.assertIs(server._lock_for(PARAKEET), self.gpu_lock)
        self.make_parakeet()
        started, release = threading.Event(), threading.Event()

        def hold():
            with self.gpu_lock:
                started.set()
                release.wait(5)

        threading.Thread(target=hold, daemon=True).start()
        self.assertTrue(started.wait(2))
        try:
            worker = threading.Thread(target=self.transcribe, daemon=True)
            t0 = time.monotonic()
            worker.start()
            time.sleep(0.15)
            self.assertTrue(worker.is_alive(), "a GPU model must queue behind the GPU lock")
        finally:
            release.set()
            worker.join(5)
        self.assertGreater(time.monotonic() - t0, 0.15)

    # ---------------------------------------------------------------- unload + remove
    def test_unload_drops_the_engine_sessions(self):
        self.make_parakeet()
        self.transcribe()
        self.assertTrue(self.cache.is_loaded(PARAKEET))

        res = server.model_unload(PARAKEET)
        self.assertEqual(res["unloaded"], PARAKEET)
        self.assertIs(res["was_loaded"], True)
        self.assertEqual(self.engine.unloads, 1, "the engine's own teardown must run")
        self.assertFalse(self.cache.is_loaded(PARAKEET))
        self.assertEqual([row["loaded"] for row in res["models"] if row["id"] == PARAKEET], [False])

        again = server.model_unload("parakeet-v2")               # idempotent, aliased
        self.assertIs(again["was_loaded"], False)

    def test_a_loaded_parakeet_cannot_be_removed_from_disk(self):
        folder = self.make_parakeet()
        self.transcribe()
        res = server.model_delete(PARAKEET)
        self.assertEqual(res.status_code, 409)
        body = self.body(res)
        self.assertIs(body["model_loaded"], True)
        self.assertEqual(body["reason"], "in_use")
        self.assertTrue(folder.is_dir(), "a loaded model's files are never deleted")

        server.model_unload(PARAKEET)
        freed = server.model_delete(PARAKEET)          # 200 answers the dict, not a JSONResponse
        self.assertEqual(freed["removed"], PARAKEET)
        self.assertGreater(freed["freed_bytes"], 0)
        self.assertFalse(models.repo_dir(PARAKEET).exists())
        self.assertFalse(models.present(PARAKEET))
        # the 2 MB VAD stays: shared by every Parakeet download and not a model row
        self.assertIsNotNone(models.vad_snapshot())

    def test_v1_models_lists_parakeet_only_when_present(self):
        make_model(self.root, WHISPER, known=self.known)
        self.assertEqual([m["id"] for m in server.models_list()["data"]], [WHISPER])
        self.make_parakeet()
        self.assertIn(PARAKEET, [m["id"] for m in server.models_list()["data"]])

    def test_whisper_sizes_ignore_parakeet(self):
        """The clean-up band is Whisper's: a Parakeet row must not become `whisper_worst_mb`."""
        make_model(self.root, WHISPER, known=self.known)
        self.make_parakeet()
        resident, worst, need = server._whisper_sizes()
        self.assertEqual(worst, 0)                     # the stub Whisper row weighs 40 B
        self.assertEqual(need, modelcache.VRAM_OVERHEAD_MB)
        self.assertIsNone(resident)


class FakeWhisper:
    """The minimum faster-whisper surface `_infer` uses for a Whisper request."""

    def transcribe(self, path, **kwargs):
        return iter([FakeWhisperSegment()]), FakeWhisperInfo()


class FakeWhisperSegment:
    start, end, text = 0.0, 1.0, " hello"
    avg_logprob, no_speech_prob = -0.1, 0.01


class FakeWhisperInfo:
    duration, language, language_probability = 1.0, "ar", 0.99


# ---------------------------------------------------------------- the engine module itself


class ParakeetEngineTest(unittest.TestCase):
    """`parakeet.py` against a fake `onnx_asr`: the calls, the segment shape and the teardown."""

    def setUp(self):
        self.fake = FakeEngine()
        module = fake_onnx_asr(self.fake)
        self.module = module
        patcher = patch.dict(sys.modules, {"onnx_asr": module})
        patcher.start()
        self.addCleanup(patcher.stop)
        # the engine decodes through faster-whisper; stub it so this stays a unit test
        self.pcm = bytes(16_000)
        p = patch.object(parakeet, "_decode", lambda path: (self.pcm, 1.0))
        p.start()
        self.addCleanup(p.stop)

    def engine(self, provider="cuda", vad_path="/models/vad") -> parakeet.ParakeetEngine:
        return parakeet.ParakeetEngine("/models/parakeet", provider, vad_path=vad_path)

    def test_load_uses_the_provider_file_set_and_a_cpu_vad(self):
        engine = self.engine("cuda").load()
        self.assertTrue(engine.loaded)
        self.assertEqual(engine.quantization, "fp32")
        self.assertEqual(self.module.state["vad"][0]["providers"], ["CPUExecutionProvider"])
        self.assertEqual(self.module.state["vad"][0]["path"], "/models/vad")
        model = self.module.state["model"][0]
        self.assertEqual(model["name"], parakeet.NAME)
        self.assertEqual(model["path"], "/models/parakeet")
        self.assertIsNone(model["quantization"], "cuda = the fp32 files")
        self.assertEqual(model["providers"], ["CUDAExecutionProvider", "CPUExecutionProvider"])

        self.module.state["model"].clear()
        self.engine("cpu").load()
        self.assertEqual(self.module.state["model"][0]["quantization"], "int8")
        self.assertEqual(self.module.state["model"][0]["providers"], ["CPUExecutionProvider"])

    def test_transcribe_runs_the_vad_and_returns_faster_whisper_shapes(self):
        engine = self.engine().load()
        self.fake.segments = [FakeSegment(0.5, 2.0, " one two"), FakeSegment(2.0, 3.5, " ")]
        segments, info = engine.transcribe("/tmp/a.m4a", language="en", task="transcribe",
                                           initial_prompt="hello", beam_size=5)

        self.assertEqual([(s.start, s.end, s.text) for s in segments], [(0.5, 2.0, "one two")],
                         "a VAD segment with no words is not a line")
        self.assertEqual((info.language, info.duration, info.language_probability), ("en", 1.0, 1.0))
        self.assertIn("with_timestamps", self.fake.calls)
        with_vad = [c for c in self.fake.calls if isinstance(c, tuple) and c[0] == "with_vad"][0]
        self.assertEqual(with_vad[1], "fake-vad")
        # both options are decisions, not tuning (see VAD_OPTIONS in parakeet.py)
        self.assertEqual(with_vad[2]["batch_size"], 1, "batched VAD decodes lose whole segments")
        self.assertEqual(with_vad[2]["max_speech_duration_s"], 15)
        recognize = [c for c in self.fake.calls if isinstance(c, tuple) and c[0] == "recognize"][0]
        self.assertEqual(recognize[1], parakeet.SAMPLE_RATE)
        self.assertEqual(recognize[2], len(self.pcm))
        # faster-whisper's fields exist even though a transducer has no logprobs
        self.assertEqual((segments[0].avg_logprob, segments[0].no_speech_prob), (0.0, 0.0))

    def test_an_empty_segment_is_retried_in_halves(self):
        """The TDT empty-decode failure: a window that decodes to nothing is retried in halves (L1)."""
        self.pcm = bytes(8 * parakeet.SAMPLE_RATE)          # 8 s
        engine = self.engine().load()
        self.fake.segments = [FakeSegment(0.0, 8.0, "")]
        self.fake.plain_text = lambda samples: "half" if samples <= 4 * parakeet.SAMPLE_RATE else ""

        segments, _info = engine.transcribe("/tmp/a.m4a")

        self.assertEqual([(s.start, s.end, s.text) for s in segments],
                         [(0.0, 4.0, "half"), (4.0, 8.0, "half")])
        self.assertEqual([c[0] for c in self.fake.plain_calls],
                         [4 * parakeet.SAMPLE_RATE] * 2, "one decode per half, never the whole window")

    def test_a_silent_segment_is_dropped_after_bounded_retries(self):
        """A VAD segment that really is noise stays empty — and the recursion always terminates."""
        self.pcm = bytes(8 * parakeet.SAMPLE_RATE)
        engine = self.engine().load()
        self.fake.segments = [FakeSegment(0.0, 8.0, " ")]
        self.fake.plain_text = lambda samples: ""

        segments, _info = engine.transcribe("/tmp/a.m4a")

        self.assertEqual(segments, [])
        self.assertLessEqual(len(self.fake.plain_calls), 20)
        self.assertTrue(all(samples >= parakeet.MIN_RETRY_S * parakeet.SAMPLE_RATE
                            for samples, _text in self.fake.plain_calls),
                        "the retry must stop at MIN_RETRY_S")

    def test_a_failing_retry_never_fails_the_transcript(self):
        self.pcm = bytes(8 * parakeet.SAMPLE_RATE)
        engine = self.engine().load()
        self.fake.segments = [FakeSegment(0.0, 8.0, ""), FakeSegment(8.0, 9.0, " after")]

        def boom(samples):
            raise RuntimeError("the retry's own decode failed")

        with patch.object(self.fake, "plain_text", boom):
            segments, _info = engine.transcribe("/tmp/a.m4a")
        self.assertEqual([s.text for s in segments], ["after"])

    def test_unload_drops_both_sessions(self):
        engine = self.engine().load()
        engine.unload()
        self.assertFalse(engine.loaded)
        with self.assertRaises(RuntimeError):
            engine.transcribe("/tmp/a.wav")

    def test_probe_reports_the_wheel_and_its_providers(self):
        info = parakeet.ParakeetEngine.probe("cuda")
        self.assertIs(info["installed"], True)
        self.assertEqual(info["onnx_asr"], "0.12.0")
        self.assertEqual(info["quantization"], "fp32")
        self.assertIsInstance(info["providers"], list)

        fake_rt = types.ModuleType("onnxruntime")
        fake_rt.__version__ = "1.22.0"
        fake_rt.get_available_providers = lambda: ["CUDAExecutionProvider", "CPUExecutionProvider"]
        with patch.dict(sys.modules, {"onnxruntime": fake_rt}):
            info = parakeet.ParakeetEngine.probe("cuda")
        self.assertIs(info["cuda_built"], True)
        self.assertEqual(info["onnxruntime"], "1.22.0")

        with patch.dict(sys.modules, {"onnxruntime": None}):
            broken = parakeet.ParakeetEngine.probe()
        self.assertIs(broken["installed"], False)
        self.assertIn("error", broken)

    def test_audio_seconds_reads_a_real_header(self):
        root = tempfile.mkdtemp(prefix="parakeet-wav-")
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        path = os.path.join(root, "clip.wav")
        with wave.open(path, "wb") as fh:
            fh.setnchannels(1)
            fh.setsampwidth(2)
            fh.setframerate(16_000)
            fh.writeframes(bytes(32_000))           # 1 s of silence
        self.assertAlmostEqual(parakeet.audio_seconds(path), 1.0, places=2)
        self.assertIsNone(parakeet.audio_seconds(os.path.join(root, "nope.wav")))


if __name__ == "__main__":
    unittest.main()
