"""QA (GS-2 native fields, independent verification): `POST /unload {"model": id}` over HTTP releases only that
model and answers `freed_mb`; the second call is idempotent; a busy worker answers 409. Fake loader and fake
transcribe (no weights, no GPU work), the same seams as test_worker.ModelChoiceTests.

    ~/whisper-env/bin/python -I -B -m unittest discover -s worker
"""
import json
import os
import shutil
import threading
import types
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import test_worker as tw          # sets MODELS_ROOT / WORKER_TOKEN before `worker` is imported


class UnloadByIdTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import importlib
        import sys
        sys.modules.setdefault("huggingface_hub", tw.FakeHub())
        cls.w = importlib.import_module("worker")
        import mlx_whisper
        cls.mlx_whisper = mlx_whisper
        cls.real_transcribe = mlx_whisper.transcribe

    def setUp(self):
        self.addCleanup(shutil.rmtree, os.path.join(tw.TMP, "mlx-community"), True)
        tw._fake_model_dir(tw.TMP, "mlx-community/whisper-large-v3-turbo")
        tw._fake_model_dir(tw.TMP, tw.SECOND, "weights.npz")
        self.w.KNOWN_MODELS[tw.SECOND] = ("second", 1)
        self.addCleanup(self.w.KNOWN_MODELS.pop, tw.SECOND)
        self.addCleanup(shutil.rmtree, os.path.join(tw.TMP, "other"), True)
        st = self.w.ModelState(5)
        st._load_model = lambda path: types.SimpleNamespace(path=path)
        self.prev_state = self.w.STATE if hasattr(self.w, "STATE") else None
        self.w.STATE = self.st = st
        self.addCleanup(setattr, self.w, "STATE", self.prev_state)
        self.mlx_whisper.transcribe = lambda pcm, **kw: {"language": "en", "segments": []}
        self.addCleanup(setattr, self.mlx_whisper, "transcribe", self.real_transcribe)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), self.w.Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    def post(self, body):
        r = urllib.request.Request(self.base + "/unload", data=json.dumps(body).encode(), method="POST",
                                   headers={"X-Worker-Token": "t" * 20, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(r, timeout=10) as resp:
                return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_unload_one_model_by_id_keeps_the_other_and_reports_freed_mb(self):
        pcm = __import__("numpy").zeros(1600, dtype="float32")
        self.st.transcribe(pcm, "en", "", "mlx-community/whisper-large-v3-turbo")
        self.st.transcribe(pcm, "en", "", tw.SECOND)
        self.assertEqual(sorted(self.st.health()["loaded_models"]),
                         ["mlx-community/whisper-large-v3-turbo", tw.SECOND])
        code, body = self.post({"model": tw.SECOND})
        self.assertEqual(code, 200, body)
        self.assertIs(body["unloaded"], True)
        self.assertIsInstance(body["freed_mb"], int)
        self.assertGreaterEqual(body["freed_mb"], 0)
        self.assertEqual(body["loaded_models"], ["mlx-community/whisper-large-v3-turbo"])
        code, body = self.post({"model": tw.SECOND})   # idempotent
        self.assertEqual((code, body["unloaded"], body["freed_mb"]), (200, False, 0))
        self.assertEqual(body["loaded_models"], ["mlx-community/whisper-large-v3-turbo"])

    def test_a_busy_worker_refuses_the_unload_with_409(self):
        self.assertTrue(self.st.busy.acquire(blocking=False))
        try:
            code, body = self.post({"model": "mlx-community/whisper-large-v3-turbo"})
        finally:
            self.st.busy.release()
        self.assertEqual(code, 409)


if __name__ == "__main__":
    unittest.main()
