#!/usr/bin/env python3
"""BUG-11 (L3): an untracked text `llama-server` must be found and killed, like the TTS one.

No GPU, no real llama.cpp: the "child" is a shell script named `llama-server` that sleeps. The text port is
10498 here; a child on any other port (the TTS one, 10480) is never ours.
"""
import contextlib
import os
import signal
import subprocess
import tempfile
import time
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace

import textruntime

PORT = "10498"
_SEQ = 0


def wait_for(pred, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        if pred():
            return True
        time.sleep(0.02)
    return pred()


class TextOrphanTest(unittest.TestCase):
    def setUp(self):
        global _SEQ
        _SEQ += 1
        self.dir = tempfile.TemporaryDirectory()
        self.binary = Path(self.dir.name) / f"llama-server-text-{_SEQ}"
        self.binary.write_text("#!/bin/sh\nsleep 60\n")
        self.binary.chmod(0o755)
        self.runtime = textruntime.TextRuntime(threading.Lock(), binary=str(self.binary), port=int(PORT))
        self.procs: list[subprocess.Popen] = []

    def tearDown(self):
        for proc in self.procs:
            with contextlib.suppress(ProcessLookupError, OSError):
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            with contextlib.suppress(Exception):
                proc.wait(timeout=5)
        self.dir.cleanup()

    def spawn(self, *args: str) -> subprocess.Popen:
        proc = subprocess.Popen([str(self.binary), *args], start_new_session=True)
        self.procs.append(proc)
        return proc

    def test_a_llama_server_on_another_port_is_not_ours(self):
        tts = self.spawn("--port", "10480")
        bare = self.spawn()
        mine = self.spawn("--host", "127.0.0.1", "--port", PORT)
        self.assertTrue(wait_for(lambda: mine.pid in self.runtime.orphan_pids(max_age=0)))
        self.assertEqual(self.runtime.orphan_pids(max_age=0), [mine.pid])
        self.assertEqual(self.runtime.kill_orphans("test"), [mine.pid])
        self.assertTrue(wait_for(lambda: mine.poll() is not None))
        self.assertIsNone(tts.poll())
        self.assertIsNone(bare.poll())

    def test_an_untracked_child_is_found(self):
        proc = self.spawn("--port", PORT)
        self.assertTrue(wait_for(lambda: proc.pid in self.runtime.orphan_pids(max_age=0)))

    def test_a_supervised_child_is_not_an_orphan(self):
        proc = self.spawn("--port", PORT)
        self.assertTrue(wait_for(lambda: proc.pid in self.runtime.orphan_pids(max_age=0)))
        self.runtime._model = SimpleNamespace(pid=lambda: proc.pid)
        self.assertEqual(self.runtime.orphan_pids(max_age=0), [])
        self.assertEqual(self.runtime.kill_orphans("test"), [])
        self.assertIsNone(proc.poll())

    def test_kill_orphans_kills_it(self):
        proc = self.spawn("--port", PORT)
        self.assertTrue(wait_for(lambda: proc.pid in self.runtime.orphan_pids(max_age=0)))
        self.assertEqual(self.runtime.kill_orphans("test"), [proc.pid])
        self.assertTrue(wait_for(lambda: proc.poll() is not None), "the untracked child survived")
        self.assertEqual(self.runtime.orphan_pids(max_age=0), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
