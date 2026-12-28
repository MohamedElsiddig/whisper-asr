"""Worker tests (stdlib unittest; run natively, nothing installed):

    ~/whisper-env/bin/python -m unittest discover -s worker -p 'test_*.py'

huggingface_hub is replaced by a fake and MODELS_ROOT points at a temp dir, so nothing is downloaded and the
real LM Studio folder is never touched.
"""
import importlib
import json
import os
import sys
import tempfile
import threading
import time
import types
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

TMP = tempfile.mkdtemp(prefix="worker-test-")
os.environ.update(MODELS_ROOT=TMP, WORKER_TOKEN="t" * 20, MODEL_ID="mlx-community/whisper-large-v3-turbo",
                  WORKER_DOWNLOAD_ALLOWLIST="mlx-community/whisper-large-v3-turbo,tiny/test-repo,large-v3-turbo-ar",
                  WORKER_DATA_DIR=os.path.join(TMP, "worker-data"))     # MI idle.json: never the real folder
os.environ.pop("MODEL_PATH", None)
for _name in ("MODEL_IDLE_UNLOAD_MIN", "WHISPER_IDLE_UNLOAD_MIN", "TEXT_IDLE_UNLOAD_MIN"):
    os.environ.pop(_name, None)   # the defaults under test are the code's (5 / 5), not this shell's .env
sys.path.insert(0, os.path.dirname(__file__))


GATE = os.path.join(TMP, "gate")      # the fake download child waits for this file
FAILFLAG = os.path.join(TMP, "fail")
FAKE_CHILD = f"""
import os, sys, time
repo, dest = sys.argv[1], sys.argv[2]
open(os.path.join(dest, "config.json"), "w").write("x" * 300)
while not os.path.exists({GATE!r}):
    time.sleep(0.02)
if os.path.exists({FAILFLAG!r}):
    sys.exit("network down")
open(os.path.join(dest, "weights.safetensors"), "wb").write(b"\\0" * 700)
"""


class FakeHub(types.ModuleType):
    """Stands in for huggingface_hub in the worker process (only model_info is called there)."""

    def __init__(self):
        super().__init__("huggingface_hub")

        class HfApi:
            def model_info(self, repo_id, files_metadata=False):
                return types.SimpleNamespace(siblings=[types.SimpleNamespace(size=300), types.SimpleNamespace(size=700)])
        self.HfApi = HfApi

        def snapshot_download(**kw):          # imported by mlx_whisper.load_models; never called in tests
            raise RuntimeError("no network in tests")
        self.snapshot_download = snapshot_download


class WorkerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hub = FakeHub()
        sys.modules["huggingface_hub"] = cls.hub
        cls.w = importlib.import_module("worker")
        cls.w.STATE = cls.w.ModelState(5)
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), cls.w.Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        import shutil
        shutil.rmtree(os.path.join(TMP, "tiny"), ignore_errors=True)
        for f in (GATE, FAILFLAG):
            if os.path.exists(f):
                os.remove(f)
        self.w.DOWNLOADER = self.w.Downloader()
        self.w.DOWNLOADER.command = lambda repo, dest: [sys.executable, "-c", FAKE_CHILD, repo, dest]

    def open_gate(self):
        open(GATE, "w").close()

    def req(self, method, path, body=None, token="t" * 20):
        data = json.dumps(body).encode() if body is not None else (b"" if method == "POST" else None)
        r = urllib.request.Request(self.base + path, data=data, method=method,
                                   headers={"X-Worker-Token": token, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(r, timeout=10) as resp:
                return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def wait_status(self, want, timeout=5):
        deadline = time.time() + timeout
        while time.time() < deadline:
            d = self.req("GET", "/health")[1]["download"]
            if d["status"] == want:
                return d
            time.sleep(0.05)
        self.fail(f"download never reached {want}: {d}")

    def test_unload_answers_freed_mb(self):
        """GS-2 (additive): `POST /unload` says what it gave back, like the CUDA worker's own route."""
        code, body = self.req("POST", "/unload", {})
        self.assertEqual(code, 200)
        self.assertIs(body["unloaded"], False)
        self.assertEqual(body["freed_mb"], 0)
        self.assertIn("loaded_models", body)                  # the health keys still follow

    def test_health_has_suggestion_and_download(self):
        code, h = self.req("GET", "/health")
        self.assertEqual(code, 200)
        self.assertEqual(h["backend"], "mlx")
        self.assertFalse(h["model_present"])                     # temp MODELS_ROOT is empty
        self.assertEqual(h["model_path"], os.path.join(TMP, "mlx-community/whisper-large-v3-turbo"))
        self.assertEqual(h["suggested"]["model_id"], "mlx-community/whisper-large-v3-turbo")
        self.assertIn("unified memory", h["suggested"]["reason"])
        self.assertEqual(h["download"]["status"], "idle")

    def test_free_memory_is_unknown_when_the_platform_refuses_the_question(self):
        """W5: macOS has no `SC_AVPHYS_PAGES` and `sysconf` answers -1 there — never a negative "free" figure."""
        import unittest.mock as mock

        def sysconf(name):
            return -1 if name == "SC_AVPHYS_PAGES" else 4096

        with mock.patch("os.sysconf", side_effect=sysconf):
            self.assertIsNone(self.w.free_mem_mb())

    def test_allowlist(self):
        code, body = self.req("POST", "/download", {"model_id": "evil/repo"})
        self.assertEqual(code, 403)
        code, _ = self.req("POST", "/download", {"model_id": "../../etc"})
        self.assertEqual(code, 403)
        self.assertFalse(os.path.exists(os.path.join(TMP, "evil")))
        self.assertEqual(self.req("POST", "/download", {"model_id": "tiny/test-repo"}, token="bad")[0], 401)

    def test_download_progress_then_done(self):
        code, body = self.req("POST", "/download", {"model_id": "tiny/test-repo"})
        self.assertEqual(code, 202)
        self.assertEqual(body["download"]["status"], "running")
        self.assertEqual(self.req("POST", "/download", {"model_id": "tiny/test-repo"})[0], 409)   # one at a time
        deadline = time.time() + 5
        while time.time() < deadline:                            # partial progress is visible while running
            d = self.req("GET", "/health")[1]["download"]
            if d["bytes"] >= 300:
                break
            time.sleep(0.05)
        self.assertEqual((d["status"], d["bytes"], d["total"]), ("running", 300, 1000))
        self.open_gate()
        d = self.wait_status("done")
        self.assertEqual(d["bytes"], 1000)
        self.assertEqual(d["path"], os.path.realpath(os.path.join(TMP, "tiny/test-repo")))

    def test_cancel_stops_child_and_removes_partial_files(self):
        self.req("POST", "/download", {"model_id": "tiny/test-repo"})
        dest = os.path.join(TMP, "tiny/test-repo")
        deadline = time.time() + 5
        while time.time() < deadline and not os.path.exists(os.path.join(dest, "config.json")):
            time.sleep(0.02)
        code, body = self.req("POST", "/download/cancel")
        self.assertEqual(code, 200)
        self.assertEqual(body["download"]["status"], "cancelled")
        self.assertFalse(os.path.exists(dest))                    # partial files removed
        self.open_gate()
        time.sleep(0.3)
        self.assertEqual(self.req("GET", "/health")[1]["download"]["status"], "cancelled")
        self.assertEqual(self.req("POST", "/download/cancel")[0], 409)   # nothing running

    def test_present_model_is_not_downloaded_again(self):
        dest = os.path.join(TMP, "mlx-community/whisper-large-v3-turbo")
        os.makedirs(dest, exist_ok=True)
        for name, size in (("config.json", 10), ("weights.safetensors", 20)):
            with open(os.path.join(dest, name), "wb") as f:
                f.write(b"\0" * size)
        try:
            code, body = self.req("POST", "/download", {})
            self.assertEqual(code, 202)
            self.assertEqual(body["download"]["status"], "done")
            self.assertEqual(self.req("POST", "/download/cancel")[0], 409)
            self.assertTrue(self.req("GET", "/health")[1]["model_present"])
        finally:
            for name in ("config.json", "weights.safetensors"):
                os.remove(os.path.join(dest, name))

    def test_failure_is_reported_and_worker_survives(self):
        open(FAILFLAG, "w").close()
        self.req("POST", "/download", {"model_id": "tiny/test-repo"})
        self.open_gate()
        d = self.wait_status("failed")
        self.assertIn("network down", d["error"])
        self.assertEqual(self.req("GET", "/health")[0], 200)


SECOND = "other/second"   # a second known model, for the LRU / per-model cases


def _fake_model_dir(root, repo, weights="weights.safetensors"):
    d = os.path.join(root, repo)
    os.makedirs(d, exist_ok=True)
    for name in ("config.json", weights):
        with open(os.path.join(d, name), "wb") as f:
            f.write(b"\0" * 10)
    return d


class ModelChoiceTests(unittest.TestCase):
    """Per-request model, LRU of 2, per-model idle unload, /health model list (decisions 24/26). The loader and
    mlx_whisper.transcribe are fakes: no weights are read and nothing runs on the GPU."""

    @classmethod
    def setUpClass(cls):
        sys.modules.setdefault("huggingface_hub", FakeHub())
        cls.w = importlib.import_module("worker")
        import mlx_whisper
        from mlx_whisper.transcribe import ModelHolder
        cls.holder, cls.mlx_whisper = ModelHolder, mlx_whisper
        cls.real_transcribe = mlx_whisper.transcribe

    def setUp(self):
        import shutil
        self.addCleanup(shutil.rmtree, os.path.join(TMP, "mlx-community"), True)
        self.addCleanup(shutil.rmtree, os.path.join(TMP, "other"), True)
        self.turbo = _fake_model_dir(TMP, "mlx-community/whisper-large-v3-turbo")
        self.large = _fake_model_dir(TMP, SECOND, "weights.npz")   # .npz weights
        self.w.KNOWN_MODELS[SECOND] = ("second", 1)
        self.addCleanup(self.w.KNOWN_MODELS.pop, SECOND)
        self.loads = []
        st = self.w.ModelState(5)
        st._load_model = lambda path: self.loads.append(path) or types.SimpleNamespace(path=path)
        self.w.STATE = self.st = st
        seen = self.seen = []
        kw_seen = self.kw = []

        def fake_transcribe(pcm, *, path_or_hf_repo, **kw):
            seen.append((path_or_hf_repo, self.holder.model.path, self.holder.model_path))
            kw_seen.append(kw)
            return {"language": "en", "segments": [{"start": 0, "end": 1, "text": "hi"}]}
        self.mlx_whisper.transcribe = fake_transcribe
        self.addCleanup(setattr, self.mlx_whisper, "transcribe", self.real_transcribe)

    def test_npz_weights_count_as_present_and_health_lists_models(self):
        self.assertTrue(self.w.model_present(self.large))
        h = self.st.health()
        by = {m["name"]: m for m in h["models"]}
        self.assertEqual(set(by) >= {"large-v3-turbo", "second"}, True)
        self.assertTrue(by["second"]["present"] and by["second"]["downloadable"] is False)  # env allowlist
        self.assertEqual(by["second"]["id"], SECOND)
        self.assertTrue(by["large-v3-turbo"]["default"])
        self.assertEqual(h["models_root"], TMP)
        self.assertEqual(h["models_root_kind"], "custom")
        self.assertEqual(h["loaded_models"], [])

    def test_word_times_flag(self):
        pcm = __import__("numpy").zeros(1600, dtype="float32")
        model = self.w.resolve_model("second")
        out = self.st.transcribe(pcm, "en", "", model)
        self.assertNotIn("words", out)
        self.assertNotIn("word_timestamps", self.kw[-1])
        self.mlx_whisper.transcribe = lambda pcm, **kw: self.kw.append(kw) or {"language": "en", "segments": [
            {"start": 0, "end": 1, "text": "a b", "words": [{"word": " a", "start": 0.1, "end": 0.4, "probability": 1},
                                                            {"word": " b", "start": 0.4, "end": 0.9, "probability": 1}]}]}
        out = self.st.transcribe(pcm, "en", "", model, words=True)
        self.assertTrue(self.kw[-1]["word_timestamps"])
        self.assertEqual(out["words"], [{"word": "a", "start": 0.1, "end": 0.4}, {"word": "b", "start": 0.4, "end": 0.9}])
        out = self.st.transcribe(pcm, "en", "", model, task="translate", words=True)
        self.assertNotIn("words", out)

    def test_model_per_request_and_lru_of_two(self):
        pcm = __import__("numpy").zeros(1600, dtype="float32")
        out = self.st.transcribe(pcm, "en", "", self.w.resolve_model("second"))
        self.assertEqual(out["model"], SECOND)
        self.assertEqual(self.seen[-1], (self.large, self.large, self.large))     # ModelHolder holds our model
        self.st.transcribe(pcm, "en", "", self.w.resolve_model(None))             # default = turbo
        self.assertEqual(self.seen[-1][0], self.turbo)
        self.st.transcribe(pcm, "en", "", SECOND)   # cached: no reload
        self.assertEqual(self.loads, [self.large, self.turbo])
        self.assertEqual(list(self.st.cache), ["mlx-community/whisper-large-v3-turbo",
                                               SECOND])
        other = _fake_model_dir(TMP, "other/model")
        self.w.KNOWN_MODELS["other/model"] = ("other", 1)
        self.addCleanup(self.w.KNOWN_MODELS.pop, "other/model")
        self.st.transcribe(pcm, "en", "", "other/model")                          # third: LRU (turbo) dropped
        self.assertEqual(list(self.st.cache), [SECOND, "other/model"])
        self.assertEqual(self.seen[-1][0], other)

    def test_health_rows_publish_need_mb_and_the_last_load_time(self):
        """GS-2 (additive): the app's GPU sharing reads what each model needs resident (an MLX estimate: weights +
        300 MB, marked) and how long its last load took in this process (None before the first)."""
        pcm = __import__("numpy").zeros(1600, dtype="float32")
        self.st.transcribe(pcm, "en", "", self.w.resolve_model(None))
        by = {m["id"]: m for m in self.st.health()["models"]}
        turbo = by["mlx-community/whisper-large-v3-turbo"]
        self.assertEqual(turbo["need_mb"], (turbo["size_bytes"] >> 20) + self.w.NEED_OVERHEAD_MB)
        self.assertIs(turbo["need_mb_estimated"], True)
        self.assertIsInstance(turbo["last_load_ms"], int)
        self.assertIsNone(by[SECOND]["last_load_ms"])

    def test_idle_unload_is_per_model(self):
        pcm = __import__("numpy").zeros(1600, dtype="float32")
        self.st.transcribe(pcm, None, "", "mlx-community/whisper-large-v3-turbo")
        self.st.transcribe(pcm, None, "", SECOND)
        self.st.used["mlx-community/whisper-large-v3-turbo"] -= 6 * 60            # turbo idle 6 min, large fresh
        self.st.maybe_idle_unload()
        self.assertEqual(list(self.st.cache), [SECOND])
        self.assertTrue(self.st.unload("test"))
        self.assertFalse(self.st.loaded)
        self.assertIsNone(self.holder.model)

    def test_task_reaches_mlx_and_the_response(self):
        """P8: 'translate' is mlx_whisper's translate task (any language -> English); the default is unchanged."""
        pcm = __import__("numpy").zeros(1600, dtype="float32")
        out = self.st.transcribe(pcm, "ar", "", self.w.resolve_model(None))
        self.assertEqual(self.kw[-1]["task"], "transcribe")
        self.assertEqual(out["task"], "transcribe")
        out = self.st.transcribe(pcm, "ar", "", self.w.resolve_model(None), "translate")
        self.assertEqual(self.kw[-1]["task"], "translate")
        self.assertEqual(out["task"], "translate")
        with self.assertRaises(self.w.HttpError) as e:
            self.st.transcribe(pcm, "ar", "", None, "summarise")
        self.assertEqual(e.exception.status, 400)

    def test_resolve_model(self):
        self.assertEqual(self.w.resolve_model("large-v3-turbo"), "mlx-community/whisper-large-v3-turbo")
        self.assertEqual(self.w.resolve_model(SECOND),
                         SECOND)
        for bad in ("evil/repo", "../x", 5):
            with self.assertRaises(self.w.HttpError) as e:
                self.w.resolve_model(bad)
            self.assertEqual(e.exception.status, 400)


class ModelRouteTests(unittest.TestCase):
    """HTTP: X-Options model -> 400 unknown, 503 model_not_found when its files are missing."""
    setUpClass = classmethod(WorkerTests.setUpClass.__func__)
    tearDownClass = classmethod(WorkerTests.tearDownClass.__func__)

    def post_pcm(self, path, opts):
        r = urllib.request.Request(self.base + path, data=b"\0" * 64, method="POST", headers={
            "X-Worker-Token": "t" * 20, "X-Options": json.dumps(opts), "Content-Type": "application/octet-stream"})
        try:
            with urllib.request.urlopen(r, timeout=10) as resp:
                return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_unknown_and_missing_model(self):
        self.w.KNOWN_MODELS[SECOND] = ("second", 1)
        self.addCleanup(self.w.KNOWN_MODELS.pop, SECOND)
        for retired in ("large-v3", "parakeet"):             # retired names are just unknown to the worker
            self.assertEqual(self.post_pcm("/transcribe", {"model": retired})[0], 400)
        self.assertEqual(self.post_pcm("/transcribe", {"model": "evil/repo"})[0], 400)
        code, body = self.post_pcm("/transcribe", {"model": "second"})
        self.assertEqual(code, 404)                         # another model missing: not "the worker is broken"
        self.assertIn("model_not_installed", body["error"])
        self.assertIn(SECOND, body["error"])
        self.assertEqual(self.post_pcm("/detect", {"model": "second"})[0], 404)
        code, body = self.post_pcm("/transcribe", {})        # the default model missing: 503 as before
        self.assertEqual(code, 503)
        self.assertIn("model_not_found", body["error"])


AR_ID = "large-v3-turbo-ar"
AR_BYTES = b"ar-fake-checkpoint"
CONVERT_GATE = os.path.join(TMP, "convert-gate")
CONVERT_FAIL = os.path.join(TMP, "convert-fail")
FAKE_AR_DOWNLOAD = f"""
import os, sys, time
dest = sys.argv[2]
for name in ("config.json", "generation_config.json"):
    open(os.path.join(dest, name), "w").write("{{}}")
while not os.path.exists({GATE!r}):
    time.sleep(0.02)
open(os.path.join(dest, "model.safetensors"), "wb").write({AR_BYTES!r})
"""
FAKE_AR_CONVERT = f"""
import os, sys, time
out = sys.argv[2]
os.makedirs(out)
open(os.path.join(out, "config.json"), "w").write("{{}}")
open(os.path.join(out, "weights.safetensors"), "wb").write(b"\\0" * 50)
while not os.path.exists({CONVERT_GATE!r}):
    time.sleep(0.02)
if os.path.exists({CONVERT_FAIL!r}):
    sys.exit("ValueError: tensor 3 is wrong")
"""


def _tiny_hf_checkpoint(path, positions=None):
    """A Hugging Face Whisper checkpoint (names under `model.`) small enough to convert in a blink."""
    import numpy as np
    import mlx.core as mx
    from mlx_whisper import whisper
    nm, ctx, d, vocab, tctx = 4, 6, 8, 10, 5
    rng = np.random.default_rng(0)
    t = {}

    def mat(*shape):
        return rng.standard_normal(shape).astype("float32")

    def ln(p):
        t[p + ".weight"], t[p + ".bias"] = mat(d), mat(d)

    def attn(p):
        for name in ("q_proj", "v_proj", "out_proj"):
            t[f"{p}.{name}.weight"], t[f"{p}.{name}.bias"] = mat(d, d), mat(d)
        t[f"{p}.k_proj.weight"] = mat(d, d)          # Whisper's key projection has no bias

    def block(p, cross):
        attn(p + ".self_attn"), ln(p + ".self_attn_layer_norm")
        if cross:
            attn(p + ".encoder_attn"), ln(p + ".encoder_attn_layer_norm")
        t[p + ".fc1.weight"], t[p + ".fc1.bias"] = mat(4 * d, d), mat(4 * d)
        t[p + ".fc2.weight"], t[p + ".fc2.bias"] = mat(d, 4 * d), mat(d)
        ln(p + ".final_layer_norm")

    t["encoder.conv1.weight"], t["encoder.conv1.bias"] = mat(d, nm, 3), mat(d)
    t["encoder.conv2.weight"], t["encoder.conv2.bias"] = mat(d, d, 3), mat(d)
    t["encoder.embed_positions.weight"] = np.array(whisper.sinusoids(ctx, d)) if positions is None else positions
    block("encoder.layers.0", False), ln("encoder.layer_norm")
    t["decoder.embed_tokens.weight"], t["decoder.embed_positions.weight"] = mat(vocab, d), mat(tctx, d)
    block("decoder.layers.0", True), ln("decoder.layer_norm")
    os.makedirs(path, exist_ok=True)
    mx.save_safetensors(os.path.join(path, "model.safetensors"),
                        {"model." + k: mx.array(v) for k, v in t.items()} | {"proj_out.weight": mx.array(mat(vocab, d))})
    with open(os.path.join(path, "config.json"), "w") as f:
        json.dump({"num_mel_bins": nm, "max_source_positions": ctx, "d_model": d, "encoder_attention_heads": 2,
                   "encoder_layers": 1, "vocab_size": vocab, "max_target_positions": tctx,
                   "decoder_attention_heads": 2, "decoder_layers": 1}, f)


class TurboArTests(unittest.TestCase):
    """#68: the Arabic-dialect Turbo, downloaded from the Hub and converted to MLX on this Mac. The Hub child and the
    conversion child are fakes (gates in TMP); the conversion itself is tested on a tiny checkpoint."""
    setUpClass = classmethod(WorkerTests.setUpClass.__func__)
    tearDownClass = classmethod(WorkerTests.tearDownClass.__func__)
    req, wait_status, open_gate = WorkerTests.req, WorkerTests.wait_status, WorkerTests.open_gate
    post_pcm = ModelRouteTests.post_pcm

    def setUp(self):
        import shutil
        self.dest = self.w.TURBO_AR_PATH
        for f in (GATE, FAILFLAG, CONVERT_GATE, CONVERT_FAIL):
            if os.path.exists(f):
                os.remove(f)
        for suffix in ("", ".src", ".tmp"):
            shutil.rmtree(self.dest + suffix, ignore_errors=True)
        self.addCleanup(shutil.rmtree, os.path.join(TMP, "oddadmix"), True)
        real_du = self.w.shutil.disk_usage
        self.w.shutil.disk_usage = lambda path: types.SimpleNamespace(free=10**12)    # the test disk is not the subject
        self.addCleanup(setattr, self.w.shutil, "disk_usage", real_du)
        self.w.DOWNLOADER = self.w.Downloader()
        self.w.DOWNLOADER.command = lambda repo, dest: [sys.executable, "-c", FAKE_AR_DOWNLOAD, repo, dest]
        self.w.DOWNLOADER.convert_command = lambda src, out: [sys.executable, "-c", FAKE_AR_CONVERT, src, out]
        import hashlib
        real = self.real_sha = self.w.TURBO_AR_SHA256
        self.w.TURBO_AR_SHA256 = hashlib.sha256(AR_BYTES).hexdigest()       # the fake download's hash
        self.addCleanup(setattr, self.w, "TURBO_AR_SHA256", real)

    def row(self):
        return {m["id"]: m for m in self.req("GET", "/health")[1]["models"]}[AR_ID]

    def wait_phase(self, phase, timeout=5):
        deadline = time.time() + timeout
        while time.time() < deadline:
            d = self.req("GET", "/health")[1]["download"]
            if d["phase"] == phase and d["status"] == "running":
                return d
            time.sleep(0.03)
        self.fail(f"never reached phase {phase}: {d}")

    def test_constants_match_the_cuda_worker(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "cuda_models", os.path.join(os.path.dirname(__file__), "cuda", "models.py"))
        cuda = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cuda)
        row = cuda.KNOWN[cuda.TURBO_AR_ID]
        self.assertEqual((self.w.TURBO_AR_ID, self.w.TURBO_AR_REPO, self.w.TURBO_AR_REVISION),
                         (cuda.TURBO_AR_ID, row.repo, cuda.TURBO_AR_REVISION))
        self.assertEqual((self.real_sha, self.w.TURBO_AR_DOWNLOAD_BYTES, self.w.TURBO_AR_LABEL),
                         (row.source.sha256, row.bytes, row.label))
        self.assertEqual(self.w.TURBO_AR_FILES, tuple(f for f in row.source.allow_patterns if f in self.w.TURBO_AR_FILES))
        self.assertEqual(row.languages, ("ar",))

    def test_row_and_names(self):
        row = self.row()
        self.assertEqual((row["engine"], row["languages"], row["licence"], row["promptable"]),
                         ("whisper", ["ar"], "apache-2.0", False))
        self.assertEqual((row["present"], row["converted"], row["convertible"], row["downloadable"]),
                         (False, True, False, True))
        self.assertEqual((row["size_bytes"], row["repo_id"]), (self.w.TURBO_AR_DOWNLOAD_BYTES, self.w.TURBO_AR_REPO))
        self.assertEqual(row["path"], os.path.join(TMP, "oddadmix/whisper-large-v3-turbo-arabic-dialectal-v2-mlx"))
        for name in ("turbo-ar", AR_ID, self.w.TURBO_AR_REPO):
            self.assertEqual(self.w.resolve_model(name), AR_ID)
        self.assertFalse(self.row_of("large-v3-turbo")["converted"])

    def row_of(self, name):
        return {m["name"]: m for m in self.req("GET", "/health")[1]["models"]}[name]

    def test_phases_then_done(self):
        self.assertEqual(self.req("POST", "/download", {"model_id": "turbo-ar"})[1]["download"]["phase"], "downloading")
        self.wait_phase("downloading")
        self.assertTrue(os.path.isdir(self.dest + ".src"))          # fetched beside the final folder, never in it
        self.open_gate()
        d = self.wait_phase("converting")
        self.assertEqual(d["bytes"], d["total"])
        self.assertIsInstance(d["elapsed_s"], int)
        self.assertFalse(self.row()["present"])                     # nothing is listed until the rename
        time.sleep(0.5)                                             # the child makes its folder as it starts
        self.assertTrue(os.path.isdir(self.dest + ".tmp"))
        open(CONVERT_GATE, "w").close()
        d = self.wait_status("done")
        self.assertEqual((d["phase"], d["code"], d["error"]), (None, None, None))
        self.assertIsInstance(d["elapsed_s"], int)
        self.assertFalse(os.path.exists(self.dest + ".src") or os.path.exists(self.dest + ".tmp"))
        row = self.row()
        self.assertTrue(row["present"] and not row["convertible"])

    def test_wrong_checksum_removes_everything(self):
        self.w.TURBO_AR_SHA256 = "0" * 64
        self.req("POST", "/download", {"model_id": AR_ID})
        self.open_gate()
        d = self.wait_status("failed")
        self.assertEqual((d["code"], d["phase"]), ("checksum_mismatch", "verifying"))
        self.assertIn("sha256 mismatch", d["error"])
        self.assertFalse(os.path.exists(self.dest + ".src"))

    def test_cancel_while_downloading_removes_the_partial_files(self):
        self.req("POST", "/download", {"model_id": AR_ID})
        self.wait_phase("downloading")
        time.sleep(0.2)
        d = self.req("POST", "/download/cancel")[1]["download"]
        self.assertEqual((d["status"], d["phase"]), ("cancelled", None))
        self.assertFalse(os.path.exists(self.dest + ".src"))
        self.assertFalse(self.row()["convertible"])

    def test_cancel_while_converting_keeps_the_source_and_the_convert_route_finishes_it(self):
        self.req("POST", "/download", {"model_id": AR_ID})
        self.open_gate()
        self.wait_phase("converting")
        self.assertEqual(self.req("POST", "/download/cancel")[1]["download"]["status"], "cancelled")
        self.assertTrue(os.path.isfile(os.path.join(self.dest + ".src", "model.safetensors")))
        self.assertFalse(os.path.exists(self.dest + ".tmp"))
        self.assertTrue(self.row()["convertible"])
        open(CONVERT_GATE, "w").close()
        code, body = self.req("POST", "/download/convert", {"model_id": AR_ID})
        self.assertEqual((code, body["download"]["phase"]), (202, "verifying"))   # re-checked, never re-downloaded
        d = self.wait_status("done")
        self.assertEqual(d["phase"], None)
        self.assertTrue(self.row()["present"])
        self.assertFalse(os.path.exists(self.dest + ".src"))

    def test_failed_conversion_keeps_the_source(self):
        open(CONVERT_FAIL, "w").close()
        self.req("POST", "/download", {"model_id": AR_ID})
        self.open_gate()
        open(CONVERT_GATE, "w").close()
        d = self.wait_status("failed")
        self.assertEqual((d["code"], d["phase"]), ("conversion_failed", "converting"))
        self.assertIn("ValueError: tensor 3 is wrong", d["error"])
        self.assertTrue(self.row()["convertible"])
        self.assertFalse(os.path.exists(self.dest + ".tmp"))

    def test_convert_route_checks(self):
        self.assertEqual(self.req("POST", "/download/convert", {})[0], 400)                    # no model_id
        self.assertEqual(self.req("POST", "/download/convert", {"model_id": "evil/repo"})[0], 403)
        code, body = self.req("POST", "/download/convert", {"model_id": AR_ID})
        self.assertEqual((code, body["code"]), (409, "no_source"))                              # nothing kept
        self.assertEqual(self.req("POST", "/download/convert", {"model_id": "tiny/test-repo"})[0], 409)

    def keep_source(self):
        os.makedirs(self.dest + ".src")
        open(os.path.join(self.dest + ".src", "model.safetensors"), "wb").write(AR_BYTES)

    def test_cancelling_a_retry_while_verifying_keeps_the_source(self):
        self.keep_source()
        release = threading.Event()
        real = self.w._sha256_of
        self.w._sha256_of = lambda path: release.wait(5) and real(path)
        self.addCleanup(setattr, self.w, "_sha256_of", real)
        self.assertEqual(self.req("POST", "/download/convert", {"model_id": AR_ID})[0], 202)
        self.assertEqual(self.req("POST", "/download/cancel")[1]["download"]["status"], "cancelled")
        release.set()
        time.sleep(0.3)
        self.assertTrue(os.path.isfile(os.path.join(self.dest + ".src", "model.safetensors")))
        self.assertTrue(self.row()["convertible"])

    def test_a_stale_run_cannot_fail_a_newer_one(self):
        d = self.w.Downloader()
        d.run, d.state["status"], d.state["path"] = 2, "running", self.dest
        d._fail("conversion_failed", "late", True, 1)          # token 1 is an old thread
        self.assertEqual(d.state["status"], "running")
        d._fail("conversion_failed", "now", True, 2)
        self.assertEqual(d.state["status"], "failed")

    def test_start_up_removes_leftovers(self):
        os.makedirs(self.dest + ".tmp")
        self.keep_source()
        self.w.clean_turbo_ar_leftovers()
        self.assertFalse(os.path.exists(self.dest + ".tmp"))
        self.assertTrue(os.path.isdir(self.dest + ".src"))          # nothing converted yet: the source stays
        os.makedirs(self.dest, exist_ok=True)
        for name in ("config.json", "weights.safetensors"):
            open(os.path.join(self.dest, name), "wb").write(b"\0")
        self.w.clean_turbo_ar_leftovers()
        self.assertFalse(os.path.exists(self.dest + ".src"))        # a finished model: the source is dead weight

    def test_not_enough_disk_is_refused_before_anything_starts(self):
        self.w.shutil.disk_usage = lambda path: types.SimpleNamespace(free=1_000_000_000)
        code, body = self.req("POST", "/download", {"model_id": AR_ID})
        self.assertEqual((code, body["code"]), (409, "disk_full"))
        self.assertEqual(self.req("GET", "/health")[1]["download"]["status"], "idle")
        self.assertFalse(os.path.exists(self.dest + ".src"))

    def test_a_tiny_checkpoint_converts_and_strict_loads(self):
        import mlx.core as mx
        src, out = os.path.join(TMP, "ar-tiny-src"), os.path.join(TMP, "ar-tiny-out")
        _tiny_hf_checkpoint(src)
        self.w.convert_checkpoint(src, out)               # raises if the result does not strict-load
        weights = mx.load(os.path.join(out, "weights.safetensors"))
        self.assertTrue(all(v.dtype == mx.float16 for k, v in weights.items() if k != "alignment_heads"))
        self.assertEqual(weights["encoder.conv1.weight"].shape, (8, 3, 4))                      # (out, k, in)
        self.assertEqual(weights["alignment_heads"].shape, (6, 2))
        self.assertNotIn("encoder.positional_embedding", weights)
        self.assertEqual(json.load(open(os.path.join(out, "config.json")))["model_type"], "whisper")
        from mlx_whisper.load_models import load_model
        load_model(out)                                    # and mlx_whisper's own loader takes it

    def test_non_sinusoidal_encoder_positions_are_refused(self):
        import numpy as np
        src, out = os.path.join(TMP, "ar-bad-src"), os.path.join(TMP, "ar-bad-out")
        _tiny_hf_checkpoint(src, positions=np.ones((6, 8), dtype="float32"))
        with self.assertRaisesRegex(ValueError, "sinusoids"):
            self.w.convert_checkpoint(src, out)

    def test_language_translate_and_prompt_rules(self):
        os.makedirs(self.dest)
        for name in ("config.json", "weights.safetensors"):
            open(os.path.join(self.dest, name), "wb").write(b"\0" * 10)
        for opts, code in (({"model": "turbo-ar", "language": "en"}, "language_unsupported"),
                           ({"model": "turbo-ar", "language": "ar", "task": "translate"}, "task_unsupported"),
                           ({"model": "turbo-ar", "task": "translate"}, "task_unsupported")):
            status, body = self.post_pcm("/transcribe", opts)
            self.assertEqual((status, body.get("code")), (400, code), opts)
        import numpy as np
        seen = []
        import mlx_whisper
        real = mlx_whisper.transcribe
        mlx_whisper.transcribe = lambda pcm, **kw: seen.append(kw) or {"language": "ar", "segments": []}
        self.addCleanup(setattr, mlx_whisper, "transcribe", real)
        st = self.w.ModelState(5)
        st._load_model = lambda path: types.SimpleNamespace(path=path)
        self.w.STATE = st
        pcm = np.zeros(1600, dtype="float32")
        for language in ("ar", "AR", None, "auto"):       # empty / auto / any case of ar: Arabic, no detection
            status, body = self.post_pcm("/transcribe", {"model": AR_ID, "language": language, "prompt": "hello"})
            self.assertEqual(status, 200, (language, body))
            self.assertEqual((seen[-1]["language"], seen[-1]["initial_prompt"]), ("ar", None))
        with self.assertRaises(self.w.HttpError) as e:     # the backstop for direct callers
            st.transcribe(pcm, "ar", "", AR_ID, "translate")
        self.assertEqual(e.exception.code, "task_unsupported")


class FakeTextState:
    """Stands in for TextModelState: no mlx_lm, no model (the Linux-hosted suite has neither)."""

    def __init__(self, n_ctx=None):
        self.calls = []
        self.loaded = False
        self.error = None
        self.n_ctx = int(n_ctx or 16384)
        self.unloaded_for = []
        self.idle_unload_min = 5.0

    def idle_state(self):
        return {"loaded": self.loaded, "busy": False, "models": ["fake/text"] if self.loaded else [],
                "vram_mb": None, "idle_for_s": None, "last_used_at": None}

    def set_idle_minutes(self, minutes):
        self.idle_unload_min = minutes

    def maybe_idle_unload(self):
        return False

    def set_context(self, n_ctx):
        was_loaded = self.loaded
        if was_loaded:
            self.unload(f"context change to {n_ctx}")
        previous, self.n_ctx = self.n_ctx, int(n_ctx)
        return was_loaded, previous

    def unload(self, reason):
        self.unloaded_for.append(reason)
        was_loaded, self.loaded = self.loaded, False
        return was_loaded

    def generate(self, system, user, max_tokens=1024):
        self.calls.append({"system": system, "user": user, "max_tokens": max_tokens})
        return {"text": "cleaned", "model": "fake/text", "sec": 0.1}


class TextModelRouteTests(unittest.TestCase):
    """P3.8 S5: /health text_models and POST /text/generate (the model itself is mocked: mlx_lm is not needed)."""
    setUpClass = classmethod(WorkerTests.setUpClass.__func__)
    tearDownClass = classmethod(WorkerTests.tearDownClass.__func__)
    req = WorkerTests.req

    def setUp(self):
        self.fake = FakeTextState()
        self.w.TEXT_STATE = self.fake

    def tearDown(self):
        self.w.TEXT_STATE = None

    def runtime(self, installed=True, error=None):
        """Pretend this box has (or lacks) mlx-lm: the probe is cached, so set and restore it."""
        caps = {"installed": installed, "version": "0.28.0" if installed else None,
                "error": error if installed is False else None}
        before = self.w._RUNTIME_PROBE["caps"]
        self.w._RUNTIME_PROBE["caps"] = dict(caps)
        self.addCleanup(self.w._RUNTIME_PROBE.__setitem__, "caps", before)

    def text_model_files(self):
        """A text model folder the worker accepts as installed (config.json + weights); removed afterwards."""
        import shutil
        self.addCleanup(shutil.rmtree, os.path.join(TMP, self.w.TEXT_MODEL_ID), True)
        return _fake_model_dir(TMP, self.w.TEXT_MODEL_ID, "model.safetensors")

    def test_health_reports_the_builtin_text_model(self):
        code, h = self.req("GET", "/health")
        self.assertEqual(code, 200)
        self.assertEqual(h["text_models"]["model"], self.w.TEXT_MODEL_ID)
        self.assertFalse(h["text_models"]["installed"])      # the temp MODELS_ROOT has no text model
        self.assertFalse(h["text_models"]["loaded"])

    def test_health_publishes_the_text_model_block_the_app_reads(self):
        """C1: the app's Built-in card reads `text_model` (the CUDA worker's shape). Without it, Built-in on
        the owner's Mac was `available:false` and every clean-up 409'd."""
        self.runtime(installed=True)
        code, h = self.req("GET", "/health")
        self.assertEqual(code, 200)
        b = h["text_model"]
        self.assertIs(b["supported"], True)
        self.assertEqual(b["band"], "room")                  # unified memory: nothing has to step aside
        self.assertEqual(b["mem_kind"], "unified")
        total_mb = self.w.STATE.total_mem >> 20              # this Mac's own unified memory, never a guess
        self.assertTrue(total_mb, "the device reports no memory_size — the test host has no usable mlx")
        self.assertEqual(b["total_mb"], total_mb)
        self.assertEqual(b["reason"], f"{total_mb / 1024:.1f} GB unified memory · both models fit")
        self.assertTrue(b["free_mb"] is None or b["free_mb"] > 0)   # never a negative "free" figure (W5)
        self.assertEqual(b["n_ctx"], 16384)                  # 16K default (owner decision 44f)
        self.assertEqual(b["runtime"]["name"], "mlx-lm")
        self.assertEqual(b["runtime"]["n_ctx_options"], [8192, 16384, 32768])
        self.assertEqual(b["max_input_chars"], 31744)        # the same figure the CUDA worker publishes
        self.assertEqual(b["safe_batch_chars"], 15104)
        self.assertEqual(b["models"][0]["id"], self.w.TEXT_MODEL_ID)
        self.assertEqual(b["models"][0]["label"], "Qwen2.5-3B-Instruct-4bit")
        self.assertNotIn("key", b["models"][0])              # the app derives the card's `3b` from the id
        self.assertFalse(b["models"][0]["installed"])        # no folder in the temp models root
        self.assertIs(b["models"][0]["allowed"], True)
        self.assertIs(b["download_supported"], False)        # no download route on the native worker
        self.assertIsNone(b["loaded"])
        self.assertIs(b["unload_default"], False)            # `room`: the switch is not needed
        # the older apps' object stays, with the context added
        self.assertEqual(h["text_models"]["n_ctx"], 16384)

    def test_an_installed_and_loaded_model_is_reported(self):
        self.runtime(installed=True)
        self.text_model_files()
        self.fake.loaded = True
        b = self.req("GET", "/health")[1]["text_model"]
        self.assertIs(b["models"][0]["installed"], True)
        self.assertEqual(b["models"][0]["size_bytes"], 20)   # two 10-byte files on disk
        self.assertEqual(b["loaded"], self.w.TEXT_MODEL_ID)

    def test_a_mac_without_mlx_lm_reports_a_runtime_that_cannot_load(self):
        """Never offer a Built-in button that can only fail: the probe is what `supported` means."""
        self.runtime(installed=False, error="ModuleNotFoundError: No module named 'mlx_lm'")
        b = self.req("GET", "/health")[1]["text_model"]
        self.assertIs(b["supported"], False)
        self.assertIs(b["runtime"]["installed"], False)
        self.assertIn("mlx_lm", b["runtime"]["error"])
        self.assertEqual(b["band"], "room")                  # the card is still the right one

    def test_the_context_push_changes_what_generate_is_measured_against(self):
        """44f: the card's Context selector must really apply, not just be saved."""
        code, body = self.req("POST", "/text/context", {"n_ctx": 8192})
        self.assertEqual(code, 200, body)
        self.assertEqual((body["n_ctx"], body["previous_n_ctx"], body["unloaded"]), (8192, 16384, False))
        self.assertIs(body["evicted_whisper"], False)        # unified memory: Whisper never steps aside
        self.assertEqual(body["text_model"]["n_ctx"], 8192)
        self.assertEqual(body["text_model"]["max_input_chars"], 15360)
        self.assertEqual(self.fake.n_ctx, 8192)
        self.assertEqual(self.req("GET", "/health")[1]["text_model"]["n_ctx"], 8192)
        # a batch that fit at 16K no longer does: 413 naming the active context, never a silent truncation
        user = "x" * 20000
        code, out = self.req("POST", "/text/generate", {"user": user, "max_tokens": 1024})
        self.assertEqual(code, 413)
        self.assertIn("8192-token context", out["error"])
        self.assertEqual(self.fake.calls, [])               # nothing reached the model
        code, out = self.req("POST", "/text/context", {"n_ctx": 32768})
        self.assertEqual(code, 200, out)
        self.assertEqual(self.req("POST", "/text/generate", {"user": user, "max_tokens": 1024})[0], 200)

    def test_the_context_push_drops_a_resident_model(self):
        self.fake.loaded = True
        code, body = self.req("POST", "/text/context", {"n_ctx": 32768})
        self.assertEqual(code, 200, body)
        self.assertIs(body["unloaded"], True)
        self.assertEqual(self.fake.unloaded_for, ["context change to 32768"])

    def test_an_unknown_context_or_a_busy_worker_is_refused(self):
        for bad in ({"n_ctx": 4096}, {"n_ctx": "16384"}, {"n_ctx": True}, {"n_ctx": None}, {}):
            self.assertEqual(self.req("POST", "/text/context", bad)[0], 400, bad)
        self.assertEqual(self.fake.n_ctx, 16384)             # nothing changed
        self.assertTrue(self.w.STATE.busy.acquire(blocking=False))
        try:
            code, body = self.req("POST", "/text/context", {"n_ctx": 8192})
        finally:
            self.w.STATE.busy.release()
        self.assertEqual(code, 409)
        self.assertIn("busy", body["error"])
        self.assertEqual(self.fake.n_ctx, 16384)

    def test_the_context_bounds_come_from_the_16k_default(self):
        """The app's largest batch (6000 chars, `1024 + len // 2` back) fits; the old hard-coded 64 000 does
        not survive as the user limit — the context decides."""
        code, out = self.req("POST", "/text/generate", {"user": "x" * 64000})
        self.assertEqual(code, 413)
        self.assertIn("31744 user", out["error"])
        self.assertEqual(self.req("POST", "/text/generate", {"system": "x" * 8001, "user": "u"})[0], 413)
        self.assertEqual(self.req("POST", "/text/generate", {"user": "x" * 6000, "max_tokens": 4024})[0], 200)
        # a reply that cannot fit the context is 413, not a silent clamp
        code, out = self.req("POST", "/text/generate", {"user": "u", "max_tokens": 8192})
        self.assertEqual(code, 200)
        user = "x" * 20000
        code, out = self.req("POST", "/text/generate", {"user": user, "max_tokens": 7000})
        self.assertEqual(code, 413)
        self.assertIn("leaves 6128 tokens", out["error"])

    def test_generate_validates_and_answers(self):
        code, body = self.req("POST", "/text/generate", {"system": "s", "user": "u", "max_tokens": 64})
        self.assertEqual(code, 200)
        self.assertEqual(body["text"], "cleaned")
        self.assertEqual(self.fake.calls[-1], {"system": "s", "user": "u", "max_tokens": 64})
        self.assertEqual(self.req("POST", "/text/generate", {"user": ""})[0], 400)
        self.assertEqual(self.req("POST", "/text/generate", {"user": 5})[0], 400)
        self.assertEqual(self.req("POST", "/text/generate", {"user": "u", "max_tokens": 0})[0], 400)
        self.assertEqual(self.req("POST", "/text/generate", {"user": "u", "max_tokens": 9000})[0], 400)

    def test_generate_is_refused_while_a_transcription_runs(self):
        """The text model is loaded outside `max_loaded`: two models on the GPU at once is the OOM we avoid."""
        self.assertTrue(self.w.STATE.busy.acquire(blocking=False))
        try:
            code, body = self.req("POST", "/text/generate", {"user": "u"})
        finally:
            self.w.STATE.busy.release()
        self.assertEqual(code, 409)
        self.assertIn("busy", body["error"])
        self.assertEqual(self.fake.calls, [])          # the model was never called
        self.assertEqual(self.req("POST", "/text/generate", {"user": "u"})[0], 200)


if __name__ == "__main__":
    unittest.main()
