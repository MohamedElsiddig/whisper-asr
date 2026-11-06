"""P11 S1b: the Parakeet engine in the native worker, with a fake `parakeet_mlx` (no add-on, no weights, no GPU work).

Covers: the row is listed only when the add-on and the weights are both on disk; its keys match the CUDA worker's
(`engine`, `languages`, `licence`, `provider`, `need_mb`, `last_load_ms`); English-only 400s (`language_unsupported`,
`task_unsupported`, `detect_unsupported`); sentence segments with offsets, short and windowed; one cache with Whisper
(LRU, the whisper idle timer); a missing add-on answers 503, never a crash.

    ~/whisper-env/bin/python -I -B -m unittest discover -s worker
"""
import importlib
import json
import os
import shutil
import sys
import tempfile
import threading
import types
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import numpy as np

import test_worker as tw          # sets MODELS_ROOT / WORKER_TOKEN / WORKER_DATA_DIR before `worker` is imported

TURBO = "mlx-community/whisper-large-v3-turbo"
PARAKEET = "mlx-community/parakeet-tdt-0.6b-v2"
ROW = "parakeet-tdt-0.6b-v2"        # the row `id` (the CUDA worker's id); the repo id is `repo_id`


class Token:
    def __init__(self, text, start, end):
        self.text, self.start, self.end, self.duration = text, start, end, end - start


class Sentence:
    def __init__(self, tokens):
        self.tokens = tokens
        self.text = "".join(t.text for t in tokens)
        self.start, self.end = tokens[0].start, tokens[-1].end


class Result:
    def __init__(self, tokens):
        self.tokens = tokens
        self.sentences = [Sentence(tokens)] if tokens else []


class Rec:
    """What the fake add-on saw: each window's (start_s, end_s) and which merge ran; test switches."""
    windows, merges = [], []
    contiguous_raises = False
    empty_window = None            # index of a window whose generate() returns no tokens


RAMP = 4_000_000.0                 # ramp PCM: sample i = i / RAMP, so a window's start is readable from its first sample


class FakeModel:
    """One token per second of the window: ` w<second>`, so offsets and merging are checkable."""
    preprocessor_config = types.SimpleNamespace(hop_length=160)
    dtype = None
    mel_dtype = None

    def load_weights(self, path):
        self.weights = path

    def set_dtype(self, dtype):
        FakeModel.dtype = dtype

    def parameters(self):
        return {}

    def generate(self, mel, **_):
        seconds = int(mel.shape[0]) // 16000
        index = len(Rec.windows) - 1
        return [Result([] if index == Rec.empty_window else
                        [Token(f" w{i}", float(i), float(i + 1)) for i in range(seconds)])]


def fake_addon():
    """`parakeet_mlx` and the submodules the worker imports, as plain modules."""
    pkg = types.ModuleType("parakeet_mlx")
    al, au, ut = (types.ModuleType(f"parakeet_mlx.{n}") for n in ("alignment", "audio", "utils"))
    al.SentenceConfig = lambda **kw: types.SimpleNamespace(**kw)
    pkg.DecodingConfig = lambda sentence=None, **kw: types.SimpleNamespace(sentence=sentence)

    def to_sentences(tokens, cfg):
        out, cur = [], []
        for t in tokens:
            cur.append(t)
            if t.end - cur[0].start >= cfg.max_duration:
                out.append(Sentence(cur))
                cur = []
        return out + ([Sentence(cur)] if cur else [])

    def merge(a, b, overlap_duration):
        cut = a[-1].end
        return a + [t for t in b if t.start >= cut]

    def contiguous(a, b, overlap_duration):
        Rec.merges.append("contiguous")
        if Rec.contiguous_raises:
            raise RuntimeError("No pairs exceeding 1")
        return merge(a, b, overlap_duration)

    def lcs(a, b, overlap_duration):
        Rec.merges.append("lcs")
        return merge(a, b, overlap_duration)

    al.tokens_to_sentences, al.merge_longest_contiguous = to_sentences, contiguous
    al.merge_longest_common_subsequence = lcs
    def logmel(x, args):
        FakeModel.mel_dtype = x.dtype                    # the real one breaks on anything but float32 audio
        start = round(x[0].item() * RAMP)
        Rec.windows.append((start / 16000, (start + int(x.shape[0])) / 16000))
        return x                                         # the "mel" is the audio slice: its length is the duration

    au.get_logmel = logmel
    ut.from_config = lambda config: FakeModel()
    pkg.alignment, pkg.audio, pkg.utils = al, au, ut
    return {"parakeet_mlx": pkg, "parakeet_mlx.alignment": al, "parakeet_mlx.audio": au, "parakeet_mlx.utils": ut}


class ParakeetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.modules.setdefault("huggingface_hub", tw.FakeHub())
        cls.w = importlib.import_module("worker")
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), cls.w.Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        w = self.w
        self.env = tempfile.mkdtemp(prefix="parakeet-env-", dir=tw.TMP)
        self.addCleanup(shutil.rmtree, self.env, True)
        self.addCleanup(shutil.rmtree, os.path.join(tw.TMP, "mlx-community"), True)
        for name in ("STATE", "PARAKEET_ENV"):
            self.addCleanup(setattr, w, name, getattr(w, name))
        self.addCleanup(lambda: self.env in sys.path and sys.path.remove(self.env))
        w.PARAKEET_ENV = self.env
        Rec.windows, Rec.merges, Rec.contiguous_raises, Rec.empty_window = [], [], False, None
        w._PARAKEET_FAIL.update(key=None, message=None)
        for mod, fake in fake_addon().items():
            self.addCleanup(sys.modules.pop, mod, None)
            sys.modules[mod] = fake
        st = w.ModelState(5)
        st._load_model = lambda path: types.SimpleNamespace(path=path)       # Whisper stays fake
        w.STATE = self.st = st

    # --- helpers
    def install(self, addon=True, weights=True):
        if addon:
            os.makedirs(os.path.join(self.env, "parakeet_mlx"), exist_ok=True)
        if weights:
            folder = os.path.join(tw.TMP, PARAKEET)
            os.makedirs(folder, exist_ok=True)
            with open(os.path.join(folder, "config.json"), "w") as f:
                f.write("{}")
            with open(os.path.join(folder, "model.safetensors"), "wb") as f:
                f.write(b"\0" * 4096)

    def call(self, method, path, body=None, options=None):
        headers = {"X-Worker-Token": "t" * 20}
        if options is not None:
            headers["X-Options"] = json.dumps(options)
        r = urllib.request.Request(self.base + path, data=body if body is not None else (b"" if method == "POST" else None),
                                   method=method, headers=headers)
        try:
            with urllib.request.urlopen(r, timeout=20) as resp:
                return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def transcribe(self, seconds=3, **options):
        pcm = (np.arange(int(seconds * 16000), dtype="<f4") / np.float32(RAMP)).astype("<f4").tobytes()
        return self.call("POST", "/transcribe", pcm, {"model": PARAKEET, **options})

    def rows(self):
        code, health = self.call("GET", "/health")
        self.assertEqual(code, 200)
        return {m["id"]: m for m in health["models"]}

    # --- listing
    def test_not_listed_without_the_addon_or_the_weights(self):
        self.assertNotIn(ROW, self.rows())
        self.install(addon=True, weights=False)
        self.assertNotIn(ROW, self.rows())
        shutil.rmtree(self.env)
        os.makedirs(self.env)
        self.install(addon=False, weights=True)
        self.assertNotIn(ROW, self.rows())

    def test_listed_with_the_cuda_workers_keys(self):
        self.install()
        row = self.rows()[ROW]
        self.assertEqual((row["engine"], row["languages"], row["licence"], row["provider"]),
                         ("parakeet", ["en"], "cc-by-4.0", "mlx"))
        self.assertEqual((row["id"], row["repo_id"], row["name"]), (ROW, PARAKEET, ROW))
        self.assertEqual((row["need_mb_long"], row["long_audio_s"]), (3300, 120))
        self.assertGreater(row["need_mb_long"], row["need_mb"])
        self.assertTrue(row["present"])
        self.assertFalse(row["downloadable"])
        self.assertIsNone(row["last_load_ms"])
        self.assertGreaterEqual(row["need_mb"], 300)     # weights (a 4 KB stand-in) + the overhead
        turbo = self.rows()[TURBO]
        self.assertEqual((turbo["engine"], turbo["languages"], turbo["licence"]), ("whisper", None, "mit"))
        self.assertNotIn("provider", turbo)

    def test_unknown_model_when_not_installed(self):
        code, body = self.transcribe(0.1, model="parakeet-v2")   # small body: the 400 comes before it is read
        self.assertEqual(code, 400)
        self.assertIn("unknown model", body["error"])

    # --- transcription
    def test_transcribes_english_with_sentence_segments(self):
        self.install()
        code, body = self.transcribe(20, language="en")
        self.assertEqual(code, 200, body)
        self.assertEqual((body["language"], body["task"], body["model"]), ("en", "transcribe", PARAKEET))
        segs = body["segments"]
        self.assertEqual(segs[0], {"start": 0.0, "end": 15.0, "text": "w0 w1 w2 w3 w4 w5 w6 w7 w8 w9 w10 w11 w12 w13 w14"})
        self.assertEqual(segs[-1]["end"], 20.0)
        self.assertAlmostEqual(body["audio_sec"], 20.0)
        self.assertEqual(FakeModel.dtype, __import__("mlx.core", fromlist=["x"]).bfloat16)
        self.assertEqual(FakeModel.mel_dtype, __import__("mlx.core", fromlist=["x"]).float32)
        self.assertIsNotNone(self.rows()[ROW]["last_load_ms"])
        self.assertTrue(self.rows()[ROW]["loaded"])

    def test_short_names_and_auto_language(self):
        self.install()
        for opts in ({"model": "parakeet-v2"}, {"model": "parakeet-tdt-0.6b-v2", "language": "auto"}, {"language": None}):
            code, body = self.transcribe(2, **opts)
            self.assertEqual(code, 200, (opts, body))
            self.assertEqual(body["model"], PARAKEET)

    def test_long_audio_is_windowed_and_merged_with_offsets(self):
        self.install()
        code, body = self.transcribe(250, language="en")
        self.assertEqual(code, 200, body)
        # 120 s windows with a 15 s overlap: starts at 0, 105 and 210 s, the last one cut at the end of the audio
        self.assertEqual(Rec.windows, [(0.0, 120.0), (105.0, 225.0), (210.0, 250.0)])
        self.assertEqual(Rec.merges, ["contiguous", "contiguous"])
        words = [t for s in body["segments"] for t in s["text"].split()]
        segs = body["segments"]
        for before, after in zip(segs, segs[1:]):
            self.assertEqual(after["start"], before["end"])        # one gap-free run on the recording's clock
        self.assertEqual((segs[0]["start"], segs[-1]["end"]), (0.0, 250.0))
        self.assertEqual(len(words), 250)

    def test_a_clip_up_to_one_window_is_one_pass(self):
        self.install()
        self.assertEqual(self.transcribe(120, language="en")[0], 200)
        self.assertEqual((Rec.windows, Rec.merges), ([(0.0, 120.0)], []))

    def test_lcs_fallback_when_the_contiguous_merge_raises(self):
        self.install()
        Rec.contiguous_raises = True
        code, body = self.transcribe(250, language="en")
        self.assertEqual(code, 200, body)
        self.assertEqual(Rec.merges, ["contiguous", "lcs", "contiguous", "lcs"])
        self.assertEqual(body["segments"][-1]["end"], 250.0)

    def test_a_window_with_no_tokens_is_survived(self):
        self.install()
        Rec.empty_window = 1                       # the middle window decodes to nothing
        code, body = self.transcribe(250, language="en")
        self.assertEqual(code, 200, body)
        self.assertEqual(len(Rec.windows), 3)
        self.assertTrue(body["segments"])
        Rec.windows, Rec.empty_window = [], 0      # an empty FIRST window: the next one starts the transcript
        code, body = self.transcribe(250, language="en")
        self.assertEqual(code, 200, body)
        self.assertTrue(body["segments"])

    def test_non_english_and_translate_are_400(self):
        self.install()
        code, body = self.transcribe(0.1, language="ar")
        self.assertEqual((code, body.get("code")), (400, "language_unsupported"))
        code, body = self.transcribe(0.1, language="en", task="translate")
        self.assertEqual((code, body.get("code")), (400, "task_unsupported"))
        self.assertEqual(self.rows()[ROW]["loaded"], False)        # refused before anything loaded

    def test_detect_is_refused(self):
        self.install()
        pcm = np.zeros(1600, dtype="<f4").tobytes()
        code, body = self.call("POST", "/detect", pcm, {"model": PARAKEET})
        self.assertEqual((code, body.get("code")), (400, "detect_unsupported"))

    def test_missing_addon_import_is_503(self):
        self.install()
        sys.modules["parakeet_mlx"] = None            # `import parakeet_mlx` -> ImportError
        code, body = self.transcribe(2, language="en")
        self.assertEqual(code, 503)
        self.assertIn("parakeet_unavailable", body["error"])

    def test_a_non_import_error_while_importing_is_503_and_cached_until_restart(self):
        self.install()
        for mod in list(sys.modules):
            if mod.startswith("parakeet_mlx"):
                del sys.modules[mod]
        counter = os.path.join(self.env, "imports")
        with open(os.path.join(self.env, "parakeet_mlx", "__init__.py"), "w") as f:
            f.write(f"open({counter!r}, 'a').write('x')\nraise OSError('dlopen failed: bad wheel')\n")
        for _ in range(2):
            code, body = self.transcribe(0.1, language="en")
            self.assertEqual(code, 503)
            self.assertIn("parakeet_unavailable: OSError: dlopen failed", body["error"])
        with open(counter) as f:
            self.assertEqual(f.read(), "x")                    # the second request did not re-run the import
        self.assertNotIn("parakeet_mlx", sys.modules)         # and nothing half-initialised is left behind

    def test_a_corrupt_config_is_503_cached_and_retried_when_the_file_changes(self):
        self.install()
        config = os.path.join(tw.TMP, PARAKEET, "config.json")
        with open(config, "w") as f:
            f.write("{not json")
        for _ in range(2):
            code, body = self.transcribe(0.1, language="en")
            self.assertEqual(code, 503)
            self.assertIn("parakeet_unavailable: JSONDecodeError", body["error"])
        self.assertFalse(self.rows()[ROW]["loaded"])
        with open(config, "w") as f:
            f.write('{"fixed": true}')                         # a repaired file is a new fingerprint: one fresh try
        self.assertEqual(self.transcribe(0.1, language="en")[0], 200)

    def test_the_addon_folder_is_resolved_like_setup_sh(self):
        r = self.w._parakeet_env
        repo = os.path.dirname(os.path.dirname(os.path.abspath(self.w.__file__)))
        self.assertEqual(r({"PARAKEET_ENV_DIR": "/a/p", "WORKER_ENV_DIR": "/b"}), "/a/p")
        self.assertEqual(r({"WORKER_ENV_DIR": "/b"}), "/b/parakeet")
        self.assertEqual(r({}), os.path.join(repo, ".worker-env", "parakeet"))

    def test_language_is_normalised_like_the_cuda_worker(self):
        self.install()
        for lang in ("EN", " en "):
            self.assertEqual(self.transcribe(2, language=lang)[0], 200, lang)
        code, body = self.transcribe(0.1, language="en-US")      # the CUDA worker refuses it too
        self.assertEqual(code, 400)

    def test_silent_clip_gives_no_segments_and_tiny_clip_too(self):
        self.install()
        code, body = self.transcribe(0.005, language="en")
        self.assertEqual((code, body["segments"]), (200, []))

    # --- lifecycle
    def test_idle_unload_is_a_no_op_while_busy_and_unloads_when_free(self):
        self.install()
        st = self.st
        st._model(PARAKEET)
        st.used[PARAKEET] -= 3600
        self.assertTrue(st.busy.acquire(blocking=False))
        st.maybe_idle_unload()
        self.assertIn(PARAKEET, st.cache)
        st.busy.release()
        st.maybe_idle_unload()
        self.assertNotIn(PARAKEET, st.cache)

    def test_a_second_request_while_one_runs_is_409(self):
        self.install()
        self.assertTrue(self.st.busy.acquire(blocking=False))
        try:
            code, body = self.transcribe(0.1, language="en")
        finally:
            self.st.busy.release()
        self.assertEqual(code, 409, body)

    def test_unload_drops_parakeet_and_clears_the_mlx_cache(self):
        self.install()
        self.assertEqual(self.transcribe(2, language="en")[0], 200)
        calls = []
        real = self.w.mx.clear_cache
        self.w.mx.clear_cache = lambda: calls.append(1) or real()
        self.addCleanup(setattr, self.w.mx, "clear_cache", real)
        code, body = self.call("POST", "/unload", json.dumps({"model": PARAKEET}).encode())
        self.assertEqual((code, body["unloaded"]), (200, True), body)
        self.assertNotIn(PARAKEET, self.st.cache)
        self.assertTrue(calls)
        self.assertFalse(self.rows()[ROW]["loaded"])

    def test_unload_of_the_parakeet_id_when_it_is_not_installed_is_400(self):
        code, body = self.call("POST", "/unload", json.dumps({"model": PARAKEET}).encode())
        self.assertEqual(code, 400, body)

    def test_download_refuses_the_parakeet_id(self):
        self.install()
        code, body = self.call("POST", "/download", json.dumps({"model_id": PARAKEET}).encode())
        self.assertEqual(code, 403, body)

    def test_loading_never_calls_the_hub_and_the_path_stays_in_the_models_root(self):
        self.install()
        calls = []
        hub = sys.modules["huggingface_hub"]
        hub.hf_hub_download = lambda *a, **k: calls.append(a) or ""
        self.addCleanup(lambda: hasattr(hub, "hf_hub_download") and delattr(hub, "hf_hub_download"))
        self.assertEqual(self.transcribe(2, language="en")[0], 200)
        self.assertEqual(calls, [])
        root = os.path.realpath(self.w.MODELS_ROOT) + os.sep
        self.assertTrue(os.path.realpath(self.w.path_for(PARAKEET)).startswith(root))

    # --- shared cache
    def test_shares_the_cache_and_the_whisper_idle_timer(self):
        self.install()
        st = self.st
        self.assertEqual(self.transcribe(2, language="en")[0], 200)
        st._model(TURBO)
        self.assertEqual(set(st.cache), {PARAKEET, TURBO})                 # both fit (WORKER_MAX_LOADED=2)
        self.assertEqual(st.idle_state()["models"].count(PARAKEET), 1)
        self.assertGreater(st.idle_state()["vram_mb"], 0)
        st.used[PARAKEET] -= 3600
        st.maybe_idle_unload()
        self.assertEqual(set(st.cache), {TURBO})                           # only the idle one went

    def test_lru_evicts_parakeet_beyond_max_loaded(self):
        self.install()
        st = self.st
        st._model(PARAKEET)
        st._model(TURBO)
        st._model("mlx-community/whisper-large-v3-mlx")
        self.assertNotIn(PARAKEET, st.cache)
        self.assertEqual(len(st.cache), self.w.MAX_LOADED)


ADDON = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".worker-env", "parakeet")


@unittest.skipUnless(os.path.isdir(os.path.join(ADDON, "parakeet_mlx")), "the Parakeet add-on is not installed")
class RealAlignmentTests(unittest.TestCase):
    """The worker's windowing against the add-on's REAL merge and sentence code (synthetic tokens, no weights)."""

    def test_real_merge_and_sentences_on_overlapping_windows(self):
        w = importlib.import_module("worker")
        saved = {m: sys.modules.pop(m) for m in list(sys.modules) if m.startswith("parakeet_mlx")}
        old_env, w.PARAKEET_ENV = w.PARAKEET_ENV, ADDON
        w._PARAKEET_FAIL.update(key=None, message=None)
        self.addCleanup(w._PARAKEET_FAIL.update, key=None, message=None)
        hub = sys.modules.get("huggingface_hub")          # test_worker's FakeHub lacks what the real add-on imports
        if hub is not None and not hasattr(hub, "hf_hub_download"):
            hub.hf_hub_download = lambda *a, **k: self.fail("the hub must not be called")
            self.addCleanup(delattr, hub, "hf_hub_download")
        self.addCleanup(lambda: [sys.modules.pop(m) for m in list(sys.modules) if m.startswith("parakeet_mlx")]
                        and sys.modules.update(saved))
        self.addCleanup(setattr, w, "PARAKEET_ENV", old_env)
        self.addCleanup(lambda: ADDON in sys.path and sys.path.remove(ADDON))
        try:
            mods = w.parakeet_modules()
        except Exception as e:                 # noqa: BLE001 - an add-on that cannot import here is not this test's bug
            self.skipTest(f"add-on does not import in this environment: {e}")
        al = mods["alignment"]

        class Real:
            preprocessor_config = types.SimpleNamespace(hop_length=160)

            def generate(self, mel, **_):
                start = round(mel[1].item() * RAMP) / 16000       # (marker, first sample): see the patched get_logmel
                seconds = int(mel[0].item()) // 16000
                toks = [al.AlignedToken(id=int(start) + i, text=f" w{int(start) + i}", start=float(i), duration=1.0)
                        for i in range(seconds)]
                return [al.AlignedResult("", [al.AlignedSentence("".join(t.text for t in toks), toks)])]

        import mlx.core as mx
        audio = mods["audio"]
        real_logmel = audio.get_logmel
        audio.get_logmel = lambda x, args: mx.array([float(x.shape[0]), x[0].item()])
        self.addCleanup(setattr, audio, "get_logmel", real_logmel)
        pcm = (np.arange(250 * 16000, dtype="<f4") / np.float32(RAMP)).astype("<f4")
        segments = w.parakeet_segments(Real(), pcm)
        text = " ".join(s["text"] for s in segments).split()
        self.assertEqual(text, [f"w{i}" for i in range(250)])     # overlaps merged exactly once, in order
        self.assertEqual((segments[0]["start"], segments[-1]["end"]), (0.0, 250.0))
        self.assertTrue(all(s["end"] - s["start"] <= 16 for s in segments))


if __name__ == "__main__":
    unittest.main()
