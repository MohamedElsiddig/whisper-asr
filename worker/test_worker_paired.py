"""#50 S2: the native worker's second listener for paired remote apps (docs/plans/WORKER-MAC-PAIRING-PLAN.md).

Real servers on ephemeral loopback ports, a temp tokens file, a fake model state: no weights, no GPU work, never the
owner's real `paired-apps.json`, and never port 9001/9002.

    ~/whisper-env/bin/python -I -B -m unittest discover -s worker -p test_worker_paired.py
"""
import importlib
import json
import os
import socket
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import test_worker as tw          # sets MODELS_ROOT / WORKER_TOKEN / WORKER_DATA_DIR before `worker` is imported

PRIMARY = "t" * 20            # the worker's own WORKER_TOKEN (set by test_worker)
PAIRED = "P" * 43


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class PairedTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.modules.setdefault("huggingface_hub", tw.FakeHub())
        cls.w = importlib.import_module("worker")
        cls.pt = cls.w.paired_tokens

    def setUp(self):
        w = self.w
        self.dir = tempfile.mkdtemp(prefix="paired-", dir=tw.TMP)
        self.path = os.path.join(self.dir, self.pt.FILE_NAME)
        for name in ("STATE", "PAIRED"):
            self.addCleanup(setattr, w, name, getattr(w, name))
        w.STATE = w.ModelState(5)
        w.PAIRED = self.store = self.pt.PairedStore(self.path)
        self.primary = ThreadingHTTPServer(("127.0.0.1", 0), w.Handler)
        threading.Thread(target=self.primary.serve_forever, daemon=True).start()
        self.addCleanup(self.stop, self.primary)
        self.pport = self.primary.server_address[1]
        self.lan_port = free_port()
        self.lan = w.LanListener(self.store, w.Handler, self.pport)
        self.addCleanup(self.lan.close)

    @staticmethod
    def stop(server):
        server.shutdown()
        server.server_close()

    def pair(self, token=PAIRED, label="laptop", allow=(), port=None):
        self.pt.add(self.path, label, token, allow, port=port or self.lan_port, bind="127.0.0.1")

    def call(self, port, method, path, token, body=None):
        data = json.dumps(body).encode() if body is not None else (b"" if method == "POST" else None)
        r = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, method=method,
                                   headers={"X-Worker-Token": token, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(r, timeout=10) as resp:
                return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def listening(self):
        with socket.socket() as s:
            s.settimeout(1)
            return s.connect_ex(("127.0.0.1", self.lan_port)) == 0

    # --- lifecycle ---
    def test_no_tokens_file_means_no_listener_and_the_primary_is_unchanged(self):
        self.lan.sync()
        self.assertFalse(self.listening())
        self.assertEqual(self.call(self.pport, "GET", "/health", PRIMARY)[0], 200)
        self.assertEqual(self.call(self.pport, "GET", "/health", "x" * 20)[0], 401)

    def test_the_listener_opens_on_the_first_pairing_and_closes_on_the_last_revoke(self):
        self.lan.sync()
        self.assertFalse(self.listening())
        self.pair()
        self.lan.sync()
        self.assertTrue(self.listening())
        self.pair(OTHER := "Q" * 43, label="second")
        self.pt.revoke(self.path, "laptop")
        self.lan.sync()
        self.assertTrue(self.listening())                    # one app is still paired
        self.pt.revoke(self.path, "second")
        self.lan.sync()
        self.assertFalse(self.listening())
        self.assertEqual(OTHER, "Q" * 43)

    def test_a_busy_lan_port_is_retried_not_fatal(self):
        blocker = socket.socket()
        blocker.bind(("127.0.0.1", self.lan_port))
        blocker.listen(1)
        self.addCleanup(blocker.close)
        self.pair()
        self.lan.sync()                                      # cannot open: logged, no exception
        self.assertIsNone(self.lan.server)
        blocker.close()
        self.lan.sync()                                      # the next tick opens it
        self.assertTrue(self.listening())

    def test_the_lan_port_can_never_be_the_workers_own_port(self):
        self.pair(port=self.pport)
        self.lan.sync()
        self.assertIsNone(self.lan.server)

    def test_a_corrupt_file_closes_the_listener_without_crashing(self):
        self.pair()
        self.lan.sync()
        self.assertTrue(self.listening())
        time.sleep(0.01)
        with open(self.path, "w") as fh:
            fh.write("{broken")
        self.lan.sync()
        self.assertFalse(self.listening())

    # --- who may use which listener ---
    def test_tokens_never_cross_over(self):
        self.pair()
        self.lan.sync()
        self.assertEqual(self.call(self.lan_port, "GET", "/health", PAIRED)[0], 200)
        self.assertEqual(self.call(self.lan_port, "GET", "/health", PRIMARY)[0], 401)     # WORKER_TOKEN: not on LAN
        self.assertEqual(self.call(self.pport, "GET", "/health", PAIRED)[0], 401)          # paired: not on primary
        self.assertEqual(self.call(self.pport, "GET", "/health", PRIMARY)[0], 200)

    def test_a_revoked_token_is_refused_at_once_and_the_401_body_is_the_primary_one(self):
        self.pair()
        self.lan.sync()
        self.assertEqual(self.call(self.lan_port, "GET", "/health", PAIRED)[0], 200)
        self.pt.revoke(self.path, "laptop")
        code, body = self.call(self.lan_port, "GET", "/health", PAIRED)    # before the next sync tick
        self.assertEqual((code, body), (401, {"error": "missing or invalid X-Worker-Token"}))

    def test_allow_from_mismatch_is_a_401(self):
        self.pair(allow=["192.168.1.99"])                  # we call from 127.0.0.1, which always passes
        self.lan.sync()
        self.assertEqual(self.call(self.lan_port, "GET", "/health", PAIRED)[0], 200)
        data, _ = self.pt.load(self.path)
        self.assertIsNone(self.pt.match(data, PAIRED, "192.168.1.5"))
        self.assertIsNotNone(self.pt.match(data, PAIRED, "192.168.1.99"))

    # --- the paired scope ---
    def test_restricted_routes_are_403_for_a_paired_app_and_fine_for_the_primary(self):
        self.pair()
        self.lan.sync()
        for path in ("/config", "/text/context", "/shutdown"):
            code, body = self.call(self.lan_port, "POST", path, PAIRED, {})
            self.assertEqual((code, body.get("code")), (403, "not_for_paired_app"), path)
        self.assertEqual(self.call(self.lan_port, "POST", "/config", "nope", {})[0], 401)   # auth before scope
        self.assertNotIn(self.call(self.pport, "POST", "/config", PRIMARY, {})[0], (401, 403))   # 400: empty body
        self.assertEqual(self.call(self.lan_port, "POST", "/unload", PAIRED, {})[0], 200)  # allowed route

    def test_paired_health_has_no_local_paths(self):
        self.pair()
        self.lan.sync()
        _, mine = self.call(self.pport, "GET", "/health", PRIMARY)
        code, theirs = self.call(self.lan_port, "GET", "/health", PAIRED)
        self.assertEqual(code, 200)
        self.assertEqual(theirs["scope"], "paired")
        self.assertIn("models_root", mine)
        raw = json.dumps(theirs)
        for key in ("model_path", "models_root"):
            self.assertNotIn(key, theirs)
        self.assertNotIn(tw.TMP, raw)                          # nothing from the models folder
        self.assertNotIn(os.path.expanduser("~") + "/", raw)
        self.assertTrue(theirs["models"])                      # the rows themselves are still there
        self.assertNotIn("path", theirs["models"][0])
        self.assertNotIn("scope", mine)

    def test_a_server_error_on_the_paired_listener_leaks_no_path_text(self):
        self.pair()
        self.lan.sync()

        def boom():
            raise RuntimeError(f"cannot read {tw.TMP}/secret/model.bin")
        self.w.STATE.health = boom
        code, body = self.call(self.lan_port, "GET", "/health", PAIRED)
        self.assertEqual(code, 500)
        self.assertNotIn(tw.TMP, json.dumps(body))
        code, body = self.call(self.pport, "GET", "/health", PRIMARY)       # the primary keeps its detail
        self.assertIn(tw.TMP, body["error"])

    def test_the_marker_the_agent_greps_for_is_in_worker_py(self):
        with open(os.path.join(os.path.dirname(os.path.abspath(self.w.__file__)), "worker.py")) as fh:
            self.assertIn("PAIRED_TOKENS_VERSION", fh.read())
        self.assertEqual(self.w.PAIRED_TOKENS_VERSION, self.pt.PAIRED_TOKENS_VERSION)


if __name__ == "__main__":
    unittest.main()
