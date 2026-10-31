#!/usr/bin/env python3
"""An untracked `llama-server` must never be invisible (2026-10-30).

Live failure: `/health` said `tts: None, loaded: []` while `/opt/llama/llama-server` held 3,070 MiB, so every
"unload the voice model" answered success and freed nothing — and the next chat load failed on the full card.
These tests pin the `/proc` scan, the kill that both unload and eviction now do, and the truthful `loaded` flag.

No GPU and no real llama.cpp: the "child" is a shell script named `llama-server` that sleeps.
"""
import contextlib
import os
import signal
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import server
import ttsruntime


def wait_for(pred, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        if pred():
            return True
        time.sleep(0.02)
    return pred()


_SEQ = 0          # a unique child name per test: one test's leftover can never match another's scan


class OrphanChildTest(unittest.TestCase):
    def setUp(self):
        global _SEQ
        _SEQ += 1
        self.name = f"llama-server-{_SEQ}"
        self.dir = tempfile.TemporaryDirectory()
        self.binary = Path(self.dir.name) / self.name
        self.binary.write_text("#!/bin/sh\nsleep 60\n")
        self.binary.chmod(0o755)
        self.runtime = ttsruntime.TtsRuntime(gpu_lock=threading.Lock(), binary=str(self.binary), port=10499)
        self.proc: subprocess.Popen | None = None

    def tearDown(self):
        if self.proc is not None:
            with contextlib.suppress(ProcessLookupError, OSError):
                os.killpg(os.getpgid(self.proc.pid), signal.SIGKILL)
            with contextlib.suppress(Exception):
                self.proc.wait(timeout=5)
        self.dir.cleanup()

    def spawn(self) -> subprocess.Popen:
        self.proc = subprocess.Popen([str(self.binary), "--host", "127.0.0.1", "--port", "10499"],
                                     start_new_session=True)
        self.assertTrue(wait_for(lambda: self.proc.pid in self.runtime.orphan_pids(max_age=0)),
                        "the scan did not see the child")
        return self.proc

    # ---------------------------------------------------------------- the scan
    def test_a_llama_server_on_another_port_is_not_ours(self):
        """W6: the text model's llama-server shares the binary name; it must never be found, let alone killed."""
        other = subprocess.Popen([str(self.binary), "--port", "10555"], start_new_session=True)
        self.addCleanup(lambda: (other.kill(), other.wait(timeout=5)))
        no_port = subprocess.Popen([str(self.binary)], start_new_session=True)
        self.addCleanup(lambda: (no_port.kill(), no_port.wait(timeout=5)))
        time.sleep(0.2)
        mine = self.spawn()
        found = self.runtime.orphan_pids(max_age=0)
        self.assertEqual(found, [mine.pid])
        self.assertEqual(self.runtime.kill_orphans("test"), [mine.pid])
        self.assertIsNone(other.poll())
        self.assertIsNone(no_port.poll())

    def test_an_untracked_child_is_found(self):
        proc = self.spawn()
        self.assertEqual(self.runtime.orphan_pids(max_age=0), [proc.pid])

    def test_a_supervised_child_is_not_an_orphan(self):
        proc = self.spawn()
        self.runtime._server = SimpleNamespace(pid=lambda: proc.pid)   # what a real supervisor looks like
        self.assertEqual(self.runtime.orphan_pids(max_age=0), [])

    def test_health_says_loaded_for_an_untracked_child(self):
        self.spawn()
        with patch.object(server, "TTS_RUNTIME", self.runtime):
            block = server._tts_health()
        self.assertTrue(block["loaded"])            # the card is held, whatever the bookkeeping says
        self.assertEqual(block["orphans"], [self.proc.pid])
        self.assertIsNone(block["pid"])             # nothing is supervised

    def test_health_says_not_loaded_when_the_card_is_free(self):
        with patch.object(server, "TTS_RUNTIME", self.runtime):
            block = server._tts_health()
        self.assertFalse(block["loaded"])
        self.assertEqual(block["orphans"], [])

    # ---------------------------------------------------------------- the kill
    def test_unload_kills_an_untracked_child(self):
        proc = self.spawn()
        self.assertTrue(self.runtime.unload_held("test"))     # it answers success because it really freed it
        self.assertTrue(wait_for(lambda: proc.poll() is not None), "the untracked child survived unload")
        self.assertEqual(self.runtime.orphan_pids(max_age=0), [])

    def test_eviction_kills_an_untracked_child(self):
        proc = self.spawn()
        self.assertTrue(self.runtime.evict_if_idle("test"))
        self.assertTrue(wait_for(lambda: proc.poll() is not None), "the untracked child survived eviction")

    def test_eviction_still_never_interrupts_a_sentence(self):
        self.spawn()
        with self.runtime._speak:                             # somebody is speaking right now
            self.assertFalse(self.runtime.evict_if_idle("test"))
        self.assertIsNone(self.proc.poll())                   # left alone


if __name__ == "__main__":
    unittest.main(verbosity=2)
