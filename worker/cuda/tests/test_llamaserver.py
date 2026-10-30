#!/usr/bin/env python3
"""Tests for `llamaserver.LlamaServer` (stage MT, B3): ready, failure, crash/restart backoff, stop, output.

    cd worker/cuda
    docker run --rm -v "$PWD:/work" -w /work --entrypoint /usr/src/.venv/bin/python3 \
        whisper-asr-api:local -m unittest discover -s tests -v

The child is `tests/fake_llama_server.py` (stdlib HTTP) behind a shell launcher, on a free loopback port.
"""
import http.client
import json
import os
import shutil
import signal
import socket
import tempfile
import threading
import time
import unittest
import urllib.request
from unittest.mock import patch

import llamaserver
from ttsfixtures import Capture, free_port, make_launcher, pid_alive

SENTINEL = "SENTINEL-do-not-log-7f3a"


class LlamaServerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="llama-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.binary = make_launcher(self.tmp)
        self.port = free_port()
        self.sleeps = []
        self.offset = [0.0]
        self.servers = []

    def make(self, mode="", **kw):
        # The FAKE_* knobs are not on the child's allowlist, so they ride in `extra_env` (explicit additions).
        extra = dict(FAKE_LLAMA_MODE=mode, FAKE_LLAMA_LOADING_S=kw.pop("loading_s", "0.2"),
                     FAKE_LLAMA_PIDFILE=os.path.join(self.tmp, "grandchild.pid"), **kw.pop("env", {}))
        kw.setdefault("sleep", self.sleeps.append)
        server = llamaserver.LlamaServer(
            self.binary, ["-m", "/models/x.gguf", "--host", "127.0.0.1", "--port", str(self.port)],
            self.port, env=kw.pop("base_env", None), extra_env=extra,
            clock=lambda: time.monotonic() + self.offset[0], **kw)
        self.servers.append(server)
        self.addCleanup(server.stop, "test cleanup")
        return server

    def health(self):
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/health", timeout=2) as res:
            return res.status

    # ---------------------------------------------------------------- start
    def test_ready_after_the_loading_503s(self):
        server = self.make(loading_s="0.6")
        t0 = time.monotonic()
        server.start()
        self.assertGreaterEqual(time.monotonic() - t0, 0.5)     # it really waited through the 503s
        self.assertTrue(server.running())
        self.assertEqual(server.state()["state"], "ready")
        self.assertEqual(self.health(), 200)
        self.assertEqual(server.startup_lines(), [])             # nothing kept once ready
        server.start()                                           # idempotent: same process
        self.assertEqual(server.restarts, 0)

    def test_the_child_runs_in_its_own_process_group(self):
        server = self.make()
        server.start()
        self.assertEqual(os.getpgid(server.pid()), server.pid())
        self.assertNotEqual(os.getpgid(server.pid()), os.getpgid(0))

    def test_a_start_failure_keeps_only_the_last_50_lines_as_the_reason(self):
        server = self.make("exit_on_start")
        with self.assertRaises(llamaserver.ChildFailed) as ctx:
            server.start()
        self.assertIn("exited with code 3", str(ctx.exception))
        lines = server.startup_lines()
        self.assertLessEqual(len(lines), 50)
        self.assertEqual(lines[-1], "error: fake failure to load the model")
        self.assertNotIn("fake line 0 ", "\n".join(lines))       # 81 lines printed, the first ones dropped
        state = server.state()
        self.assertEqual(state["state"], "stopped")
        self.assertIn("fake failure", state["reason"])
        self.assertIsNone(server.pid())

    def test_not_ready_in_time_is_a_timeout_and_the_child_is_gone(self):
        server = self.make("never_ready", ready_timeout_s=1.0)
        with self.assertRaises(llamaserver.ChildTimeout):
            server.start()
        self.assertIsNone(server.pid())
        self.assertIn("not ready after 1 s", server.state()["reason"])
        with self.assertRaises(OSError):
            self.health()

    def test_a_busy_port_is_refused_before_spawning(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", self.port))
            sock.listen(1)
            server = self.make()
            with self.assertRaises(llamaserver.ChildFailed) as ctx:
                server.start()
        self.assertIn("already in use", str(ctx.exception))
        self.assertIsNone(server.pid())

    def test_the_worker_token_is_not_handed_to_the_child(self):
        server = self.make(env={"WORKER_TOKEN": "s3cret-token-0123456789"})
        self.assertNotIn("WORKER_TOKEN", server._child_env())
        self.assertIn("PATH", server._child_env())

    # ---------------------------------------------------------------- crash / restart
    def kill_child(self, server):
        pid = server.pid()
        os.kill(pid, signal.SIGKILL)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and server.running():
            time.sleep(0.02)
        self.assertFalse(server.running())

    def test_crash_restarts_with_backoff_then_fails_after_three(self):
        server = self.make(loading_s="0")
        server.start()
        for expected in (1.0, 2.0, 4.0):
            self.kill_child(server)
            server.ensure_running()                           # the crash check on the next call
            self.assertTrue(server.running())
            self.assertEqual(self.sleeps[-1], expected)
        self.assertEqual(server.restarts, 3)
        self.kill_child(server)
        with self.assertRaises(llamaserver.ChildFailed) as ctx:
            server.ensure_running()
        self.assertIn("failed 4 times", str(ctx.exception))
        state = server.state()
        self.assertEqual(state["state"], "failed")
        self.assertIn("exited with code", state["reason"])
        self.assertIsNotNone(server.blocked())
        with self.assertRaises(llamaserver.ChildFailed):     # sticky: no new child within the window
            server.ensure_running()
        self.assertIsNone(server.pid())
        # ... until the 5-minute window has passed
        self.offset[0] += 301
        self.assertIsNone(server.blocked())
        server.ensure_running()
        self.assertTrue(server.running())

    def test_reset_clears_a_failed_state(self):
        server = self.make("exit_on_start", max_restarts=0)
        with self.assertRaises(llamaserver.ChildFailed):
            server.start()
        self.assertEqual(server.state()["state"], "failed")
        server.reset()
        self.assertEqual(server.state()["state"], "stopped")
        self.assertIsNone(server.blocked())

    def test_note_crash_sees_a_dead_child(self):
        server = self.make(loading_s="0")
        server.start()
        self.assertFalse(server.note_crash())                 # alive: nothing to note
        os.kill(server.pid(), signal.SIGKILL)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and not server.note_crash():
            time.sleep(0.02)
        self.assertEqual(server.state()["state"], "stopped")
        self.assertIsNone(server.pid())

    # ---------------------------------------------------------------- stop
    def test_stop_kills_the_whole_group(self):
        server = self.make("grandchild", loading_s="0")
        server.start()
        with open(os.path.join(self.tmp, "grandchild.pid")) as fh:
            grandchild = int(fh.read())
        leader = server.pid()
        self.assertTrue(pid_alive(grandchild))
        self.assertTrue(server.stop("test"))
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline and pid_alive(grandchild):
            time.sleep(0.02)
        self.assertFalse(pid_alive(grandchild), "the grandchild survived the stop")
        self.assertFalse(pid_alive(leader))
        self.assertEqual(server.state()["state"], "stopped")
        self.assertFalse(server.stop("again"))                # idempotent

    def test_stop_escalates_to_sigkill(self):
        server = self.make("ignore_term", loading_s="0", stop_grace_s=0.5)
        server.start()
        pid = server.pid()
        t0 = time.monotonic()
        self.assertTrue(server.stop("test"))
        self.assertLess(time.monotonic() - t0, 3)
        self.assertFalse(pid_alive(pid))

    def test_the_child_env_is_an_allowlist(self):
        base = {"PATH": "/usr/bin", "LD_LIBRARY_PATH": "/opt/lib", "HOME": "/root", "TZ": "UTC", "LANG": "C.UTF-8",
                "LC_ALL": "C.UTF-8", "CUDA_VISIBLE_DEVICES": "0", "NVIDIA_VISIBLE_DEVICES": "all",
                "WORKER_TOKEN": "s3cret-token-0123456789", "HTTP_PROXY": "http://proxy.invalid:3128",
                "OPENAI_API_KEY": "sk-not-for-the-child", "TEXT_MODELS_DIR": "/models/text"}
        server = self.make(base_env=base)
        env = server._child_env()
        for key in ("PATH", "LD_LIBRARY_PATH", "HOME", "TZ", "LANG", "LC_ALL", "CUDA_VISIBLE_DEVICES",
                    "NVIDIA_VISIBLE_DEVICES"):
            self.assertEqual(env[key], base[key], key)
        for key in ("WORKER_TOKEN", "HTTP_PROXY", "OPENAI_API_KEY", "TEXT_MODELS_DIR"):
            self.assertNotIn(key, env)
        self.assertEqual(env["FAKE_LLAMA_MODE"], "")                # explicit extras still reach it

    def test_health_ok_treats_a_protocol_error_as_not_ready(self):
        server = self.make()
        for exc in (http.client.RemoteDisconnected("gone"), http.client.BadStatusLine("x"), ConnectionResetError()):
            with patch.object(server._opener, "open", side_effect=exc):
                self.assertFalse(server._health_ok(), type(exc).__name__)

    # ---------------------------------------------------------------- backoff / abort (W3)
    def test_backoff_is_paid_up_front_and_start_does_not_sleep_again(self):
        server = self.make(loading_s="0")
        server.start()
        self.kill_child(server)
        server.backoff()                                      # the caller's "before the GPU lock" step
        self.assertEqual(self.sleeps, [1.0])
        self.assertIsNone(server.pid())                       # the crash was reaped and counted
        server.ensure_running()
        self.assertEqual(self.sleeps, [1.0])                  # not slept twice
        self.assertTrue(server.running())
        self.assertEqual(server.restarts, 1)
        server.backoff()                                      # running: a no-op
        self.assertEqual(self.sleeps, [1.0])

    def test_stop_aborts_a_ready_wait_without_waiting_for_the_lock(self):
        server = self.make("never_ready", ready_timeout_s=60.0)
        out = {}

        def run():
            try:
                server.start()
            except llamaserver.ChildFailed as exc:
                out["exc"] = exc
        t = threading.Thread(target=run)
        t.start()
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and server.pid() is None:
            time.sleep(0.02)
        pid = server.pid()
        self.assertIsNotNone(pid)
        t0 = time.monotonic()
        server.stop("worker shutdown")
        t.join(5)
        self.assertFalse(t.is_alive())
        self.assertLess(time.monotonic() - t0, 3)
        self.assertIsInstance(out.get("exc"), llamaserver.ChildAborted)
        self.assertFalse(pid_alive(pid))
        self.assertEqual(server.state()["state"], "stopped")
        self.assertEqual(server._failures(), 0)               # an abort is not the child's failure
        self.assertFalse(server._abort.is_set())              # and the supervisor is usable again

    def test_stop_aborts_a_backoff_sleep(self):
        server = self.make(loading_s="0", sleep=None, backoff_s=(30.0, 30.0, 30.0))
        server.start()
        self.kill_child(server)
        out = {}

        def run():
            try:
                server.backoff()
            except llamaserver.ChildFailed as exc:
                out["exc"] = exc
        t = threading.Thread(target=run)
        t.start()
        time.sleep(0.2)
        self.assertTrue(t.is_alive())                         # really sleeping the 30 s
        t0 = time.monotonic()
        server.stop("worker shutdown")
        t.join(5)
        self.assertLess(time.monotonic() - t0, 3)
        self.assertIsInstance(out.get("exc"), llamaserver.ChildAborted)

    # ---------------------------------------------------------------- shared history (W5)
    def test_a_new_supervisor_on_a_shared_history_stays_failed(self):
        history = llamaserver.FailureLog()
        first = self.make("exit_on_start", max_restarts=0, history=history)
        with self.assertRaises(llamaserver.ChildFailed):
            first.start()
        self.assertEqual(first.state()["state"], "failed")
        first.stop("idle")                                    # the runtime drops this supervisor
        second = self.make("", max_restarts=0, history=history)
        self.assertIsNotNone(second.blocked())
        self.assertEqual(second.state()["state"], "failed")
        self.assertIn("fake failure", second.state()["reason"])
        with self.assertRaises(llamaserver.ChildFailed):
            second.ensure_running()
        self.assertIsNone(second.pid())
        second.reset()                                        # the owner's explicit retry
        second.ensure_running()
        self.assertTrue(second.running())

    # ---------------------------------------------------------------- output
    def test_output_after_ready_is_drained_and_dropped(self):
        server = self.make(loading_s="0", env={"FAKE_LLAMA_ECHO": "1"})
        with Capture() as cap:
            server.start()
            for _ in range(200):                              # far more than a pipe buffer of echo lines
                body = json.dumps({"input": SENTINEL * 20, "voice": "female", "lang": "en", "seed": 1,
                                   "response_format": "wav"}).encode()
                req = urllib.request.Request(f"http://127.0.0.1:{self.port}/tts", data=body,
                                             headers={"Content-Type": "application/json"})
                with urllib.request.urlopen(req, timeout=5) as res:
                    self.assertEqual(res.status, 200)
                    res.read()
            time.sleep(0.2)
            server.stop("test")
        self.assertEqual(server.startup_lines(), [])
        self.assertNotIn(SENTINEL, cap.text())


if __name__ == "__main__":
    unittest.main()
