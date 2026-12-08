#!/usr/bin/env python3
"""QA probes for P5 S10 (calls): machine timing boundaries, hostile pactl JSON, upload refusals keep the folder.
Run by `make dictate-linux-test`."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dictate_core as core  # noqa: E402
from test_whisper_dictate import CallsEngineBase  # noqa: E402

ZOOM = {"binary": "zoom", "name": "", "pid": 1, "input": True, "output": True}


class Timing(unittest.TestCase):
    def machine(self):
        m = core.CallMachine()
        m.step("consentOK", -1)
        return m

    def test_debounce_is_8s_and_the_prompt_times_out_at_30s(self):
        m = self.machine()
        m.step("mic", 0, users=[ZOOM])
        self.assertEqual(m.step("tick", 7.9), [])
        self.assertEqual(m.step("tick", 8.0), ["showPrompt:zoom"])
        m.step("tick", 37.9)
        self.assertEqual(m.state, "prompt")
        self.assertEqual(m.step("tick", 38.0), ["hidePrompt"])
        m.step("mic", 40, users=[ZOOM])
        self.assertEqual(m.step("tick", 100), [])               # one prompt per mic session

    def test_ended_after_30s_and_autostop_after_2min(self):
        m = self.machine()
        m.step("mic", 0, users=[ZOOM])
        m.step("tick", 8)
        m.step("answer", 9, answer="record")
        self.assertEqual(m.state, "recording")
        m.step("mic", 10, users=[])
        m.step("tick", 38.9)
        self.assertEqual(m.state, "recording")
        m.step("tick", 39)
        self.assertEqual(m.state, "callEnded")
        m.step("tick", 158.9)
        self.assertEqual(m.state, "callEnded")
        self.assertEqual(m.step("tick", 159), ["stopRecording", f"upload:{m.call_id}"])

    def test_nothing_records_before_consent(self):
        m = core.CallMachine()
        m.step("mic", 0, users=[ZOOM])
        m.step("tick", 8)
        self.assertEqual(m.step("answer", 9, answer="record"), [])
        self.assertEqual(m.state, "notice")
        self.assertEqual(m.step("answer", 10, answer="record"), [])
        self.assertEqual(m.state, "notice")
        self.assertEqual(m.step("consentOK", 11)[-1], "startRecording:zoom")


class Hostile(CallsEngineBase):
    def test_malformed_pactl_entries_never_raise(self):
        bad = [None, 5, "x", [], {"properties": None}, {"properties": {"application.process.binary": 7}},
               {"corked": "yes", "properties": {"application.process.binary": "zoom"}},
               {"properties": {"application.process.binary": "zoom", "application.process.id": "abc",
                               "object.serial": 12}}]
        users = core.parse_audio_users(bad, bad)
        self.assertEqual([(u["input"], u["output"], u["pid"], u["serials"]) for u in users], [(True, True, 0, ["12"])])
        pw = {"properties": {"application.process.binary": "pw-record", "application.name": "pw-record"}}
        self.assertEqual(core.parse_audio_users([pw], [pw]), [])

    def test_every_refusal_keeps_the_folder(self):
        for code in (401, 413, 500, 503):
            folder = self.make_call(f"c{code}")
            with core.FakeApp(jobs_code=code) as fake:
                result = core.upload_call(self.make_config(fake.url), self.root, f"c{code}")
            self.assertFalse(result.ok, code)
            self.assertTrue(os.path.isdir(folder), code)
            self.assertEqual(sorted(os.listdir(folder)), ["call.json", "you.wav"], code)   # no temp left behind

    def test_store_is_private(self):
        core.private_dir(self.root)
        folder = self.make_call("c1")
        self.assertEqual(oct(os.stat(self.root).st_mode & 0o777), "0o700")
        self.assertEqual(oct(os.stat(folder).st_mode & 0o777), "0o700")


if __name__ == "__main__":
    unittest.main()
