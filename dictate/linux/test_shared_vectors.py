#!/usr/bin/env python3
"""Shared dictate.conf + shortcut vectors (dictate/testdata/), the Linux half.

    python3 -I dictate/linux/test_shared_vectors.py          (run it in Docker on the Mac: host stays clean)

The Mac suite (dictate/mac/Tests/DictateCoreTests/SharedVectorTests.swift) reads the same JSON files, so the
two config parsers and the two chord grammars cannot drift apart. The round trip is checked across both:
Linux writes conf-linux-saved.conf (checked here byte for byte), the Mac writes conf-mac-saved.conf from it
(checked byte for byte by the Mac suite), and this file reads the Mac's output back. `REGEN=1` rewrites
conf-linux-saved.conf from the current Linux code (review the diff before committing it).
No network, no display, no real config: every file lives in a temp dir.
"""
import json
import os
import shutil
import stat
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(os.path.dirname(HERE), "testdata")
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import dictate_core as core                                             # noqa: E402

with open(os.path.join(DATA, "conf.json"), encoding="utf-8") as _f:
    CONF = json.load(_f)
with open(os.path.join(DATA, "chords.json"), encoding="utf-8") as _f:
    CHORDS = json.load(_f)

FIELDS = {
    "APP_URL": ("app_url", str), "PASSWORD": ("password", str), "MODEL": ("model", str),
    "LANGUAGE": ("language", str), "MAX_SECONDS": ("max_seconds", int),
    "TRANSLATE_TARGET": ("translate_target", str),
    "AUTO_STOP_SILENCE": ("auto_stop_silence", lambda v: core.parse_bool(v, True)),
    "SILENCE_SEC": ("silence_sec", float), "SILENCE_RMS": ("silence_rms", float),
    "SHOW_MIC_BUBBLE": ("show_mic_bubble", lambda v: core.parse_bool(v, True)),
}


def stored(cfg: core.Config) -> dict:
    """The spelling `Config.save` writes for each shared key."""
    return {
        "APP_URL": cfg.app_url, "PASSWORD": cfg.password, "MODEL": cfg.model, "LANGUAGE": cfg.language,
        "MAX_SECONDS": str(int(cfg.max_seconds)), "TRANSLATE_TARGET": cfg.translate_target,
        "AUTO_STOP_SILENCE": core.bool_value(cfg.auto_stop_silence),
        "SILENCE_SEC": f"{float(cfg.silence_sec):g}", "SILENCE_RMS": f"{float(cfg.silence_rms):g}",
        "SHOW_MIC_BUBBLE": core.bool_value(cfg.show_mic_bubble),
    }


def apply(cfg: core.Config, changes: dict) -> None:
    for key, value in changes.items():
        if key in FIELDS:
            attr, conv = FIELDS[key]
            setattr(cfg, attr, conv(value))


class Sandbox(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="dictate-vectors-")
        self._env = {k: os.environ.get(k) for k in ("HOME", "XDG_CONFIG_HOME", "XDG_STATE_HOME")}
        os.environ["HOME"] = self.tmp
        os.environ["XDG_CONFIG_HOME"] = os.path.join(self.tmp, "config")
        os.environ["XDG_STATE_HOME"] = os.path.join(self.tmp, "state")

    def tearDown(self):
        for k, v in self._env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write(self, text: str, mode: int = 0o600, name: str = "dictate.conf") -> str:
        path = os.path.join(self.tmp, name)
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        os.chmod(path, mode)
        return path


class ShellFormat(unittest.TestCase):
    def test_values(self):
        for v in CONF["shell_values"]:
            with self.subTest(raw=v["raw"]):
                self.assertEqual(core.shell_value(v["raw"]), v["value"])

    def test_quote_and_back(self):
        for v in CONF["quote"]:
            with self.subTest(value=v["value"]):
                self.assertEqual(core.shell_quote(v["value"]), v["quoted"])
                self.assertEqual(core.shell_value(v["quoted"]), v["value"])

    def test_bools(self):
        for v in CONF["bools"]:
            with self.subTest(raw=v["raw"], default=v["default"]):
                self.assertEqual(core.parse_bool(v["raw"], v["default"]), v["value"])

    def test_floats(self):
        for v in CONF["floats"]:
            with self.subTest(value=v["value"]):
                self.assertEqual(f"{float(v['value']):g}", v["stored"])


class ConfigFiles(Sandbox):
    def test_defaults(self):
        expect = dict(CONF["defaults"]["shared"], APP_URL=CONF["defaults"]["app_url"]["linux"])
        self.assertEqual(stored(core.Config()), expect)

    def test_files(self):
        for vec in CONF["files"]:
            with self.subTest(name=vec["name"]):
                path = self.write(vec["text"])
                if "error" in vec:
                    with self.assertRaises(core.ConfigError) as ctx:
                        core.Config.load(path)
                    self.assertIn(vec["error"], str(ctx.exception))
                    continue
                got = stored(core.Config.load(path))
                for key, value in vec["expect"].items():
                    self.assertEqual(got[key], value, key)

    def test_platform_files(self):
        """The intended Linux/Mac differences, pinned: this is the Linux column."""
        for vec in CONF["platform_files"]["files"]:
            with self.subTest(name=vec["name"]):
                side = vec["linux"]
                path = self.write(vec["text"])
                if "error" in side:
                    with self.assertRaises(core.ConfigError) as ctx:
                        core.Config.load(path)
                    self.assertIn(side["error"], str(ctx.exception))
                    continue
                got = stored(core.Config.load(path))
                for key, value in side["expect"].items():
                    self.assertEqual(got[key], value, key)

    def test_group_readable_refused(self):
        path = self.write("MODEL=large-v3\n", mode=0o640)
        with self.assertRaises(core.ConfigError):
            core.Config.load(path)


class RoundTrip(Sandbox):
    rt = CONF["roundtrip"]

    def test_linux_save_matches_fixture(self):
        with open(os.path.join(DATA, self.rt["linux_in"]), encoding="utf-8") as f:
            path = self.write(f.read())
        cfg = core.Config.load(path)
        apply(cfg, self.rt["linux_changes"])
        cfg.save(path)
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        with open(path, encoding="utf-8") as f:
            text = f.read()
        fixture = os.path.join(DATA, self.rt["linux_saved"])
        if os.environ.get("REGEN") == "1":
            with open(fixture, "w", encoding="utf-8") as f:
                f.write(text)
        with open(fixture, encoding="utf-8") as f:
            self.assertEqual(text, f.read())

    def test_reads_the_mac_output(self):
        fixture = os.path.join(DATA, self.rt["mac_saved"])
        if not os.path.exists(fixture):
            self.skipTest("conf-mac-saved.conf is written by the Mac suite")
        with open(fixture, encoding="utf-8") as f:
            mac_text = f.read()
        path = self.write(mac_text)
        cfg = core.Config.load(path)
        self.assertEqual(stored(cfg), self.rt["mac_saved_expect"])
        # A Linux save of the Mac's file keeps every Mac-only line and every Linux-only/unknown line.
        cfg.save(path)
        with open(path, encoding="utf-8") as f:
            lines = f.read().splitlines()
        for key, value in self.rt["mac_saved_mac"].items():
            self.assertIn(f"{key}={core.shell_quote(value)}", lines)
        for line in self.rt["kept_lines"]:
            self.assertIn(line, lines)
        self.assertEqual(stored(core.Config.load(path)), self.rt["mac_saved_expect"])


class Chords(unittest.TestCase):
    def test_vectors(self):
        for vec in CHORDS["chords"]:
            with self.subTest(text=vec["text"]):
                if vec["linux"] is None:
                    with self.assertRaises(ValueError):
                        core.parse_chord(vec["text"])
                else:
                    self.assertEqual(list(core.parse_chord(vec["text"])), vec["linux"])
                    self.assertEqual(core.format_chord(core.parse_chord(vec["text"])), "+".join(vec["linux"]))

    def test_linux_defaults(self):
        self.assertEqual(core.DEFAULT_SHORTCUTS, CHORDS["defaults"]["linux"])
        for text in CHORDS["defaults"]["mac"].values():
            self.assertTrue(core.validate_chord(text), text)

    def test_translate_targets(self):
        # The Mac table is checked against the same list in its own suite.
        self.assertEqual(len(core.TRANSLATE_TARGETS), 26)
        self.assertEqual(core.TRANSLATE_TARGETS[0], "en")


if __name__ == "__main__":
    unittest.main(verbosity=1)
