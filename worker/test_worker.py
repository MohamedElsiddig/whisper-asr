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
                  WORKER_DOWNLOAD_ALLOWLIST="mlx-community/whisper-large-v3-turbo,tiny/test-repo")
os.environ.pop("MODEL_PATH", None)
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

    def test_health_has_suggestion_and_download(self):
        code, h = self.req("GET", "/health")
        self.assertEqual(code, 200)
        self.assertEqual(h["backend"], "mlx")
        self.assertFalse(h["model_present"])                     # temp MODELS_ROOT is empty
        self.assertEqual(h["model_path"], os.path.join(TMP, "mlx-community/whisper-large-v3-turbo"))
        self.assertEqual(h["suggested"]["model_id"], "mlx-community/whisper-large-v3-turbo")
        self.assertIn("unified memory", h["suggested"]["reason"])
        self.assertEqual(h["download"]["status"], "idle")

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
        self.large = _fake_model_dir(TMP, "mlx-community/whisper-large-v3-mlx", "weights.npz")   # .npz weights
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
        self.assertEqual(set(by) >= {"large-v3-turbo", "large-v3"}, True)
        self.assertTrue(by["large-v3"]["present"] and by["large-v3"]["downloadable"] is False)  # env allowlist
        self.assertEqual(by["large-v3"]["id"], "mlx-community/whisper-large-v3-mlx")
        self.assertTrue(by["large-v3-turbo"]["default"])
        self.assertEqual(h["models_root"], TMP)
        self.assertEqual(h["models_root_kind"], "custom")
        self.assertEqual(h["loaded_models"], [])

    def test_model_per_request_and_lru_of_two(self):
        pcm = __import__("numpy").zeros(1600, dtype="float32")
        out = self.st.transcribe(pcm, "en", "", self.w.resolve_model("large-v3"))
        self.assertEqual(out["model"], "mlx-community/whisper-large-v3-mlx")
        self.assertEqual(self.seen[-1], (self.large, self.large, self.large))     # ModelHolder holds our model
        self.st.transcribe(pcm, "en", "", self.w.resolve_model(None))             # default = turbo
        self.assertEqual(self.seen[-1][0], self.turbo)
        self.st.transcribe(pcm, "en", "", "mlx-community/whisper-large-v3-mlx")   # cached: no reload
        self.assertEqual(self.loads, [self.large, self.turbo])
        self.assertEqual(list(self.st.cache), ["mlx-community/whisper-large-v3-turbo",
                                               "mlx-community/whisper-large-v3-mlx"])
        other = _fake_model_dir(TMP, "other/model")
        self.w.KNOWN_MODELS["other/model"] = ("other", 1)
        self.addCleanup(self.w.KNOWN_MODELS.pop, "other/model")
        self.st.transcribe(pcm, "en", "", "other/model")                          # third: LRU (turbo) dropped
        self.assertEqual(list(self.st.cache), ["mlx-community/whisper-large-v3-mlx", "other/model"])
        self.assertEqual(self.seen[-1][0], other)

    def test_idle_unload_is_per_model(self):
        pcm = __import__("numpy").zeros(1600, dtype="float32")
        self.st.transcribe(pcm, None, "", "mlx-community/whisper-large-v3-turbo")
        self.st.transcribe(pcm, None, "", "mlx-community/whisper-large-v3-mlx")
        self.st.used["mlx-community/whisper-large-v3-turbo"] -= 6 * 60            # turbo idle 6 min, large fresh
        self.st.maybe_idle_unload()
        self.assertEqual(list(self.st.cache), ["mlx-community/whisper-large-v3-mlx"])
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
        self.assertEqual(self.w.resolve_model("mlx-community/whisper-large-v3-mlx"),
                         "mlx-community/whisper-large-v3-mlx")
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
        self.assertEqual(self.post_pcm("/transcribe", {"model": "evil/repo"})[0], 400)
        code, body = self.post_pcm("/transcribe", {"model": "large-v3"})
        self.assertEqual(code, 404)                         # another model missing: not "the worker is broken"
        self.assertIn("model_not_installed", body["error"])
        self.assertIn("whisper-large-v3-mlx", body["error"])
        self.assertEqual(self.post_pcm("/detect", {"model": "large-v3"})[0], 404)
        code, body = self.post_pcm("/transcribe", {})        # the default model missing: 503 as before
        self.assertEqual(code, 503)
        self.assertIn("model_not_found", body["error"])


class FakeTextState:
    """Stands in for TextModelState: no mlx_lm, no model (the Linux-hosted suite has neither)."""

    def __init__(self):
        self.calls = []
        self.loaded = False

    def maybe_idle_unload(self):
        return False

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

    def test_health_reports_the_builtin_text_model(self):
        code, h = self.req("GET", "/health")
        self.assertEqual(code, 200)
        self.assertEqual(h["text_models"]["model"], self.w.TEXT_MODEL_ID)
        self.assertFalse(h["text_models"]["installed"])      # the temp MODELS_ROOT has no text model
        self.assertFalse(h["text_models"]["loaded"])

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
