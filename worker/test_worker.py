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


if __name__ == "__main__":
    unittest.main()
