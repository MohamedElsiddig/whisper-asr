#!/usr/bin/env python3
"""Tests for the Whisper Dictate Linux app (design #42, plus #45's pill/bubble/settings pass).

    python3 -I dictate/linux/test_whisper_dictate.py

No display, no microphone, no real app and no Docker: every test runs in a temp HOME/XDG sandbox with
fake `pw-record` / `wtype` / `notify-send` on PATH and a fake HTTP app on 127.0.0.1. The GUI classes are
never constructed here (that is the manual X11 check); the app module is only imported for its pure
helpers, and that part skips with a printed reason when PyGObject is unavailable.
"""
import array
import importlib.machinery
import importlib.util
import inspect
import io
import json
import os
import re
import select
import shutil
import socket
import stat
import string
import struct
import subprocess
import sys
import threading
import time
import unittest
import xml.etree.ElementTree as ET
from types import SimpleNamespace
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
APP_FILE = os.path.join(HERE, "whisper-dictate")
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import dictate_core as core                                             # noqa: E402
import dictate_evdev as evdev                                           # noqa: E402

# 55a (approved 2026-10-29): the "Voice bars" tray icons. The path data is the design's, copied from
# `design/whisper-ui/mockups/p55-icons/bars/` — 18 × 18, five bars on the 0.5 pt grid — so the test
# below can prove the installed icons are that geometry and not a redraw.
SVG_NS = "{http://www.w3.org/2000/svg}"
VOICE_BARS = "M2 7.5v3M5.5 5v8M9 2.5v13M12.5 5v8M16 7.5v3"
RECORDING_BARS = "M4 8v2M6.5 6v6M9 4v10M11.5 6v6M14 8v2"
# tray state -> (bar path or None, how many marks it draws, the stroke widths the file uses)
SVG_SHAPES = {
    "idle": (VOICE_BARS, 5, ["1.75"]),
    "listening": (RECORDING_BARS, 5, ["1.5"]),      # recording: bars knocked out of a filled square
    "transcribing": (None, 3, []),                  # busy: the filled square with three dots
    "translating": (RECORDING_BARS, 5, ["1.5"]),
    "cleaning": (None, 3, []),                      # 58d: busy's tile plus the sparkle badge
    "error": (VOICE_BARS, 5, ["1.75"]),
    "offline": (VOICE_BARS, 5, ["1.25", "1.75"]),
}
# the filled rounded square the recording/transcribing/translating states knock their marks out of
FILLED_SQUARE = ("0.5", "0.5", "17", "17", "4.5")
FILLED_STATES = ("listening", "transcribing", "translating")

def _write_wav(path: str, samples, rate: int = 16000) -> None:
    """A real 16-bit mono WAV, so the level meter reads it the way pw-record writes."""
    data = array.array("h", samples)
    if sys.byteorder == "big":
        data.byteswap()
    payload = data.tobytes()
    header = (b"RIFF" + (36 + len(payload)).to_bytes(4, "little") + b"WAVEfmt "
              + (16).to_bytes(4, "little") + (1).to_bytes(2, "little")
              + (1).to_bytes(2, "little") + rate.to_bytes(4, "little")
              + (rate * 2).to_bytes(4, "little") + (2).to_bytes(2, "little")
              + (16).to_bytes(2, "little") + b"data" + len(payload).to_bytes(4, "little"))
    with open(path, "wb") as f:
        f.write(header + payload)


class SandboxCase(unittest.TestCase):
    """Every test gets its own HOME, XDG dirs, fake binaries and log."""

    def setUp(self):
        self._sandbox = core.sandbox()
        self.box = self._sandbox.__enter__()

    def tearDown(self):
        self._sandbox.__exit__(None, None, None)

    def make_config(self, app_url: str, **overrides) -> core.Config:
        values = {"app_url": app_url, "password": "", "model": "large-v3-turbo",
                  "language": "auto", "max_seconds": 300,
                  "translate_target": core.DEFAULT_TRANSLATE_TARGET}
        values.update(overrides)
        config = core.Config(**values)
        config.validate()
        config.save()
        return core.Config.load()

    def prepend_path(self, directory: str) -> None:
        os.makedirs(directory, exist_ok=True)
        os.environ["PATH"] = directory + os.pathsep + os.environ["PATH"]

    def read(self, path: str) -> str:
        with open(path, encoding="utf-8") as f:
            return f.read()


# --------------------------------------------------------------------------- config
class ConfigTests(SandboxCase):
    def test_round_trip_and_mode(self):
        config = core.Config(app_url="http://127.0.0.1:8010", password="s3cret",
                             model="cohere", language="ar", max_seconds=60)
        config.save()
        mode = stat.S_IMODE(os.stat(core.config_path()).st_mode)
        self.assertEqual(mode, 0o600)
        loaded = core.Config.load()
        self.assertTrue(loaded.exists)
        self.assertEqual((loaded.app_url, loaded.password, loaded.model, loaded.language,
                          loaded.max_seconds),
                         ("http://127.0.0.1:8010", "s3cret", "cohere", "ar", 60))

    def test_missing_file_uses_defaults(self):
        loaded = core.Config.load()
        self.assertFalse(loaded.exists)
        self.assertEqual(loaded.app_url, core.DEFAULTS["APP_URL"])
        self.assertEqual(loaded.max_seconds, 300)

    def test_unknown_keys_and_comments_are_kept(self):
        os.makedirs(os.path.dirname(core.config_path()), exist_ok=True)
        with open(core.config_path(), "w", encoding="utf-8") as f:
            f.write("# my own note\nAPP_URL=http://127.0.0.1:9999\nSOMETHING_ELSE=1\n")
        os.chmod(core.config_path(), 0o600)
        config = core.Config.load()
        config.max_seconds = 42
        config.save()
        raw = self.read(core.config_path())
        self.assertIn("# my own note", raw)
        self.assertIn("SOMETHING_ELSE=1", raw)
        self.assertIn("MAX_SECONDS=42", raw)
        self.assertEqual(core.Config.load().max_seconds, 42)

    def test_atomic_replace_leaves_no_temp_file(self):
        self.make_config("http://127.0.0.1:8010")
        leftovers = [name for name in os.listdir(os.path.dirname(core.config_path()))
                     if name.startswith(".dictate.conf.")]
        self.assertEqual(leftovers, [])
        self.assertEqual(stat.S_IMODE(os.stat(core.config_path()).st_mode), 0o600)

    def test_refuses_group_or_world_readable_file(self):
        config = core.Config(app_url="http://127.0.0.1:8010", password="s3cret")
        config.save()
        os.chmod(core.config_path(), 0o644)
        with self.assertRaises(core.ConfigError) as caught:
            core.Config.load()
        self.assertIn("group/world accessible", str(caught.exception))
        self.assertEqual(caught.exception.exit_code, core.EXIT_USAGE)

    def test_validation_messages(self):
        cases = [
            ({"app_url": "ftp://x"}, "must start with http"),
            ({"language": "AR2"}, "LANGUAGE"),
            ({"max_seconds": "soon"}, "MAX_SECONDS"),
            ({"model": "  "}, "MODEL"),
        ]
        for overrides, needle in cases:
            values = {"app_url": "http://127.0.0.1:8010", "password": "", "model": "large-v3-turbo",
                      "language": "auto", "max_seconds": 300}
            values.update(overrides)
            with self.assertRaises(core.ConfigError, msg=str(overrides)) as caught:
                core.Config(**values).validate()
            self.assertIn(needle, str(caught.exception), str(overrides))

    def test_values_are_shell_sourceable(self):
        password = "a'b \"c\" $HOME `x`"
        core.Config(app_url="http://127.0.0.1:8010", password=password).save()
        done = subprocess.run(["sh", "-c", '. "$1"; printf "%s" "$PASSWORD"', "_",
                               core.config_path()], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout, password)
        self.assertEqual(core.Config.load().password, password)

    def test_hand_written_values_match_the_shell(self):
        os.makedirs(os.path.dirname(core.config_path()), exist_ok=True)
        with open(core.config_path(), "w", encoding="utf-8") as f:
            f.write("APP_URL=http://127.0.0.1:8010\n"
                    "PASSWORD=a#b           # the hash is part of the password\n"
                    "MODEL='large v3 turbo'  # a quoted value\n")
        os.chmod(core.config_path(), 0o600)
        loaded = core.Config.load()
        self.assertEqual(loaded.password, "a#b")
        self.assertEqual(loaded.model, "large v3 turbo")
        done = subprocess.run(["sh", "-c", '. "$1"; printf "%s|%s" "$PASSWORD" "$MODEL"', "_",
                               core.config_path()], capture_output=True, text=True)
        self.assertEqual(done.stdout, "a#b|large v3 turbo")

    def test_saved_file_survives_a_0644_then_save(self):
        self.make_config("http://127.0.0.1:8010")
        os.chmod(core.config_path(), 0o644)
        config = core.Config(app_url="http://127.0.0.1:8010")
        config.save()
        self.assertEqual(stat.S_IMODE(os.stat(core.config_path()).st_mode), 0o600)

    def test_translate_target_missing_key_means_english(self):
        os.makedirs(os.path.dirname(core.config_path()), exist_ok=True)
        with open(core.config_path(), "w", encoding="utf-8") as f:
            f.write("APP_URL=http://127.0.0.1:8010\nPASSWORD=\nMODEL=large-v3-turbo\n"
                    "LANGUAGE=auto\nMAX_SECONDS=300\n")
        os.chmod(core.config_path(), 0o600)
        loaded = core.Config.load()
        self.assertEqual(loaded.translate_target, "en")
        loaded.save()
        raw = self.read(core.config_path())
        self.assertIn("TRANSLATE_TARGET=en", raw)
        self.assertEqual(stat.S_IMODE(os.stat(core.config_path()).st_mode), 0o600)

    def test_translate_target_invalid_falls_back_to_english_and_logs(self):
        os.makedirs(os.path.dirname(core.config_path()), exist_ok=True)
        with open(core.config_path(), "w", encoding="utf-8") as f:
            f.write("APP_URL=http://127.0.0.1:8010\nTRANSLATE_TARGET=xx\n")
        os.chmod(core.config_path(), 0o600)
        loaded = core.Config.load()
        self.assertEqual(loaded.translate_target, "en")
        self.assertIn("TRANSLATE_TARGET 'xx' is not supported", self.read(core.log_path()))

    def test_translate_target_round_trips(self):
        self.make_config("http://127.0.0.1:8010", translate_target="ar")
        self.assertEqual(core.Config.load().translate_target, "ar")
        self.assertEqual(stat.S_IMODE(os.stat(core.config_path()).st_mode), 0o600)
        raw = self.read(core.config_path())
        self.assertIn("TRANSLATE_TARGET=ar", raw)

    def test_target_catalogue_matches_the_server_allowlist(self):
        self.assertEqual(len(core.TRANSLATE_TARGETS), 26)
        self.assertEqual(set(core.TRANSLATE_TARGETS), set(core.TRANSLATE_TARGET_NAMES))
        ordered = core.translate_targets_ordered()
        self.assertEqual(ordered[0], ("en", "English"))
        names = [name for _code, name in ordered[1:]]
        self.assertEqual(names, sorted(names))
        self.assertEqual(core.translate_target_name("ar"), "Arabic")
        self.assertEqual(core.translate_target_name("not-a-code"), "English")

    def test_auto_stop_and_mic_bubble_round_trip(self):
        """The four new keys survive save/load with their types, mode 0600 and on/off spelling."""
        self.make_config("http://127.0.0.1:8010", auto_stop_silence=False, silence_sec=1.5,
                         silence_rms=0.02, show_mic_bubble=False)
        loaded = core.Config.load()
        self.assertFalse(loaded.auto_stop_silence)
        self.assertEqual(loaded.silence_sec, 1.5)
        self.assertEqual(loaded.silence_rms, 0.02)
        self.assertFalse(loaded.show_mic_bubble)
        self.assertEqual(stat.S_IMODE(os.stat(core.config_path()).st_mode), 0o600)
        raw = self.read(core.config_path())
        for line in ("AUTO_STOP_SILENCE=off", "SILENCE_SEC=1.5", "SILENCE_RMS=0.02",
                     "SHOW_MIC_BUBBLE=off"):
            self.assertIn(line, raw)
        loaded.auto_stop_silence = True
        loaded.show_mic_bubble = True
        loaded.save()
        self.assertTrue(core.Config.load().auto_stop_silence)
        self.assertIn("AUTO_STOP_SILENCE=on", self.read(core.config_path()))

    def test_new_settings_default_on_without_the_keys(self):
        """A config from before this build keeps dictation working, with the defaults on."""
        os.makedirs(os.path.dirname(core.config_path()), exist_ok=True)
        with open(core.config_path(), "w", encoding="utf-8") as f:
            f.write("APP_URL=http://127.0.0.1:8010\nPASSWORD=\nMODEL=large-v3-turbo\n"
                    "LANGUAGE=auto\nMAX_SECONDS=300\nTRANSLATE_TARGET=en\n")
        os.chmod(core.config_path(), 0o600)
        loaded = core.Config.load()
        self.assertTrue(loaded.auto_stop_silence)
        self.assertEqual(loaded.silence_sec, core.DEFAULT_SILENCE_SEC)
        self.assertEqual(loaded.silence_rms, core.DEFAULT_SILENCE_RMS)
        self.assertTrue(loaded.show_mic_bubble)
        loaded.save()                                   # the missing keys are appended, not lost
        raw = self.read(core.config_path())
        self.assertIn("AUTO_STOP_SILENCE=on", raw)
        self.assertIn("SHOW_MIC_BUBBLE=on", raw)
        self.assertIn("SILENCE_SEC=2.5", raw)

    def test_zero_silence_means_never_stop_and_survives_a_save(self):
        """W5: SILENCE_SEC=0 is "never stop"; a save must not rewrite it to 0.5."""
        self.make_config("http://127.0.0.1:8010", silence_sec=0)
        loaded = core.Config.load()
        self.assertEqual(loaded.silence_sec, 0.0)
        self.assertIn("SILENCE_SEC=0\n", self.read(core.config_path()))
        loaded.save()
        self.assertEqual(core.Config.load().silence_sec, 0.0)
        self.assertIn("SILENCE_SEC=0\n", self.read(core.config_path()))

    def test_silence_values_are_validated(self):
        cases = [
            ({"silence_sec": "soon"}, "SILENCE_SEC"),
            ({"silence_sec": -1}, "SILENCE_SEC"),
            ({"silence_rms": "loud"}, "SILENCE_RMS"),
            ({"silence_rms": 0}, "SILENCE_RMS"),
            ({"silence_rms": 2.0}, "SILENCE_RMS"),
        ]
        for overrides, needle in cases:
            values = {"app_url": "http://127.0.0.1:8010", "max_seconds": 300}
            values.update(overrides)
            with self.assertRaises(core.ConfigError, msg=str(overrides)) as caught:
                core.Config(**values).validate()
            self.assertIn(needle, str(caught.exception), str(overrides))

    def test_parse_bool_and_its_spelling(self):
        for raw in ("on", "ON", "1", "true", "yes", "enabled", " y "):
            self.assertTrue(core.parse_bool(raw), raw)
        for raw in ("off", "0", "false", "no", "disabled", "n"):
            self.assertFalse(core.parse_bool(raw), raw)
        self.assertTrue(core.parse_bool("", True))
        self.assertFalse(core.parse_bool("", False))
        self.assertTrue(core.parse_bool("nonsense", True))
        self.assertFalse(core.parse_bool("nonsense", False))
        self.assertEqual(core.bool_value(True), "on")
        self.assertEqual(core.bool_value(False), "off")


# --------------------------------------------------------------------------- shortcuts
class ChordTests(unittest.TestCase):
    def test_accepts(self):
        for chord in ("Meta+Alt+D", "Ctrl+Shift+Space", "Alt+F12", "Meta+Alt+Shift+T",
                      "ctrl+alt+d", "Ctrl+F8", "Meta+Ctrl+D", "Ctrl+Shift+F5"):
            self.assertTrue(core.validate_chord(chord), chord)
        self.assertEqual(core.parse_chord("ctrl+alt+d"), ("Ctrl", "Alt", "D"))

    def test_accepts_a_safe_key_alone(self):
        # Owner, 2026-10-27: a single F-key (or Print/Pause/ScrollLock) is a whole shortcut. These keys never
        # type a character, so a solo press cannot leak text into the app the owner is in.
        for chord in ("F1", "F8", "F24", "Print", "Pause", "ScrollLock", "f8", "print"):
            self.assertTrue(core.validate_chord(chord), chord)
        self.assertEqual(core.parse_chord("F8"), ("F8",))
        self.assertEqual(core.parse_chord("f8"), ("F8",))
        self.assertEqual(core.parse_chord("scrolllock"), ("ScrollLock",))

    def test_rejects_a_key_that_would_type_alone(self):
        for chord in ("A", "a", "1", "0", "Space", "Enter", "Tab", "Escape", "Ctrl", "Meta",
                      "Shift", "F25", "F35", "MediaPlay"):
            self.assertFalse(core.validate_chord(chord), chord)

    def test_rejects(self):
        for chord in ("", "D", "Meta", "Meta+Alt", "Hyper+D", "Meta+D+E", "Meta++D", "Ctrl+F36",
                      "Meta+NotAKey"):
            self.assertFalse(core.validate_chord(chord), chord)


class SingleKeyTests(unittest.TestCase):
    """#59 / L12: a lone key is a whole shortcut. The Linux keys, the ones refused, and the display words."""

    def test_the_linux_keys_are_whole_shortcuts(self):
        for text, canonical in (("RightCtrl", "RightCtrl"), ("rightctrl", "RightCtrl"),
                                (" RIGHTCTRL ", "RightCtrl"), ("RightAlt", "RightAlt"),
                                ("rightalt", "RightAlt"), ("RightMeta", "RightMeta"),
                                ("rightmeta", "RightMeta")):
            with self.subTest(text=text):
                self.assertEqual(core.parse_chord(text), (canonical,))
                self.assertTrue(core.validate_chord(text))
                self.assertTrue(core.is_single_key(text))
                self.assertEqual(core.format_chord(core.parse_chord(text)), canonical)

    def test_a_single_key_is_never_a_chord_key(self):
        """The lone key is the right-hand variant of a modifier *group*: a chord spells it `Ctrl`/`Alt`/`Meta`,
        so `RightCtrl+C` is not a chord this app hears as dictation (and Right Ctrl + C still copies)."""
        for text in ("RightCtrl+C", "Meta+RightAlt", "Ctrl+RightCtrl"):
            self.assertFalse(core.validate_chord(text), text)
        for text in ("Ctrl+C", "Ctrl+Alt+D", "Meta+Alt+T"):
            self.assertTrue(core.validate_chord(text), text)

    def test_a_lone_modifier_group_is_still_refused(self):
        # Left Ctrl, Meta, Alt and Shift alone are too common in combos, and `Ctrl` is a *group*: the single
        # key is the right-hand one, spelled `RightCtrl`.
        for text in ("Ctrl", "Meta", "Alt", "Shift", "LeftCtrl", "LeftAlt", "Super", "LeftMeta"):
            self.assertFalse(core.validate_chord(text), text)

    def test_fn_is_refused_with_its_own_sentence(self):
        """This keyboard's firmware handles Fn, so the kernel never sends it: refused, never a crash."""
        self.assertFalse(core.validate_chord("Fn"))
        self.assertFalse(core.is_single_key("Fn"))
        self.assertIn("firmware", core.refusal_for_text("Fn") or "")
        self.assertIn("Right Ctrl", core.refusal_for_text("fn") or "")
        with self.assertRaises(ValueError) as caught:
            core.parse_chord("Fn")
        self.assertIn("firmware", str(caught.exception))

    def test_display_and_the_same_key_sentence(self):
        self.assertEqual(core.shortcut_display("RightCtrl"), "Right Ctrl")
        self.assertEqual(core.shortcut_display(" rightalt "), "Right Alt")
        self.assertEqual(core.shortcut_display("Meta+Alt+D"), "Meta+Alt+D")
        self.assertEqual(core.single_key_conflict("RightCtrl"),
                         "Right Ctrl is already the Dictate key — pick another.")
        self.assertEqual(core.single_key_conflict("RightAlt", "translate"),
                         "Right Alt is already the Translate key — pick another.")

    def test_the_menu_offers_right_ctrl_first_and_right_alt(self):
        self.assertEqual(core.DEFAULT_SINGLE_KEY, "RightCtrl")
        self.assertEqual(tuple(core.SINGLE_KEY_CHOICES), ("RightCtrl", "RightAlt"))
        # Right Super is a single key this app can hear, but #62c's caveat keeps it out of the menu.
        self.assertNotIn("RightMeta", core.SINGLE_KEY_CHOICES)
        self.assertIn("RightMeta", core.SINGLE_KEY_CAVEATS)
        self.assertIn("Application Launcher", core.SINGLE_KEY_CAVEATS["RightMeta"])
        self.assertIn("Fn", core.SINGLE_KEY_CAVEATS)



# --------------------------------------------------------------------------- socket
class SocketTests(SandboxCase):
    def test_verbs_status_and_mode(self):
        seen = []
        server = core.CommandServer(lambda verb: seen.append(verb) or f"ok:{verb}")
        try:
            server.start()
            self.assertEqual(stat.S_IMODE(os.stat(core.socket_path()).st_mode), 0o600)
            self.assertEqual(core.send_verb("status"), "ok:status")
            self.assertEqual(core.send_verb("toggle"), "ok:toggle")
            self.assertEqual(seen, ["status", "toggle"])
            self.assertIn("unknown verb", core.send_verb("dance") or "")
        finally:
            server.close()
        self.assertFalse(os.path.lexists(core.socket_path()))

    def test_second_instance_forwarding_reaches_the_running_app(self):
        seen = []
        server = core.CommandServer(lambda verb: seen.append(verb) or "ok")
        try:
            server.start()
            done = subprocess.run([sys.executable, "-I", APP_FILE, "--toggle"],
                                  capture_output=True, text=True, timeout=30)
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertEqual(seen, ["status", "toggle"], done.stdout + done.stderr)
        finally:
            server.close()

    def test_stale_socket_is_taken_over(self):
        stale = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        os.makedirs(os.path.dirname(core.socket_path()), exist_ok=True)
        stale.bind(core.socket_path())
        stale.listen(1)
        stale.close()                                      # the file stays, nothing listens
        self.assertTrue(os.path.lexists(core.socket_path()))
        server = core.CommandServer(lambda verb: "ok")
        try:
            self.assertEqual(server.start(), "taken-over")
            self.assertEqual(core.send_verb("status"), "ok")
        finally:
            server.close()
        self.assertFalse(os.path.lexists(core.socket_path()))

    def test_live_socket_is_never_replaced(self):
        server = core.CommandServer(lambda verb: "ok")
        try:
            server.start()
            with self.assertRaises(core.SocketBusy):
                core.CommandServer(lambda verb: "ok").start()
        finally:
            server.close()

    def test_pid_file_lifecycle(self):
        core.write_pid()
        self.assertEqual(stat.S_IMODE(os.stat(core.pid_path()).st_mode), 0o600)
        self.assertEqual(core.read_pid(), os.getpid())
        core.remove_pid()
        self.assertFalse(os.path.exists(core.pid_path()))


# --------------------------------------------------------------------------- installed layout
class LayoutTests(SandboxCase):
    def test_core_next_to_the_app(self):
        app_dir = os.path.join(self.box.root, "app")
        os.makedirs(app_dir, exist_ok=True)
        app = os.path.join(app_dir, "whisper-dictate")
        open(os.path.join(app_dir, "dictate_core.py"), "w").close()
        self.assertEqual(core.resolve_core_dir(app), app_dir)

    def test_share_dir_is_the_fallback(self):
        app = os.path.join(self.box.root, "bin", "whisper-dictate")
        os.makedirs(os.path.dirname(app), exist_ok=True)
        share = core.data_dir()
        os.makedirs(share, exist_ok=True)
        open(os.path.join(share, "dictate_core.py"), "w").close()
        self.assertEqual(core.resolve_core_dir(app), share)

    def test_env_home_is_the_last_resort(self):
        app = os.path.join(self.box.root, "bin", "whisper-dictate")
        os.makedirs(os.path.dirname(app), exist_ok=True)
        env_home = os.path.join(self.box.root, "env-home")
        os.makedirs(env_home, exist_ok=True)
        open(os.path.join(env_home, "dictate_core.py"), "w").close()
        os.environ["WHISPER_DICTATE_HOME"] = env_home
        try:
            self.assertEqual(core.resolve_core_dir(app), env_home)
        finally:
            os.environ.pop("WHISPER_DICTATE_HOME", None)

    def test_nothing_resolves(self):
        app = os.path.join(self.box.root, "bin", "whisper-dictate")
        os.makedirs(os.path.dirname(app), exist_ok=True)
        self.assertIsNone(core.resolve_core_dir(app))
        self.assertIsNone(core.resolve_icons_dir(app))

    def test_icons_resolve_and_fall_back(self):
        icons = core.resolve_icons_dir(APP_FILE)
        self.assertIsNotNone(icons)
        for state in core.TRAY_ICONS:
            icon = core.tray_icon(state, icons)
            self.assertEqual(icon["kind"], "file", state)
            self.assertTrue(icon["path"].endswith(f"{core.TRAY_ICONS[state]}.svg"))
        fallback = core.tray_icon("listening", os.path.join(self.box.root, "missing"))
        self.assertEqual(fallback["kind"], "stock")
        self.assertEqual(fallback["name"], core.STOCK_TRAY_ICON)

    def test_every_tray_icon_is_the_approved_voice_bars_shape(self):
        """55a: seven symbolic SVGs, 18 × 18, currentColor only, the approved bar/dot geometry.

        The path data is the design's, copied from `design/whisper-ui/mockups/p55-icons/bars/`, so a
        redraw by eye or a hardcoded colour (which would stop Plasma recolouring the icon) fails here.
        """
        icons = os.path.join(HERE, "icons")
        self.assertEqual(set(core.TRAY_ICONS), set(SVG_SHAPES))
        for state, name in core.TRAY_ICONS.items():
            path = os.path.join(icons, f"{name}.svg")
            self.assertTrue(os.path.isfile(path), path)
            root = ET.parse(path).getroot()
            self.assertEqual(root.get("viewBox"), "0 0 18 18", state)
            self.assertEqual((root.get("width"), root.get("height")), ("18", "18"), state)
            self.assertIsNone(root.get("color"), f"{state}: a hardcoded colour is not symbolic")
            parents = {child: parent for parent in root.iter() for child in parent}
            paints = []
            for element in root.iter():
                in_mask = False
                node = element
                while node in parents:
                    node = parents[node]
                    if node.tag == f"{SVG_NS}mask":
                        in_mask = True
                        break
                if in_mask:
                    continue                       # mask content is luminance, never painted
                for attr in ("fill", "stroke"):
                    value = element.get(attr)
                    if value is not None:
                        paints.append((attr, value))
            self.assertTrue(paints, f"{state}: nothing is drawn")
            for attr, value in paints:
                self.assertIn(value, ("currentColor", "none"),
                              f"{state}: {attr}={value!r} is not recolourable")
            bars, marks, strokes = SVG_SHAPES[state]
            self.assertEqual(sorted({e.get("stroke-width") for e in root.iter()
                                     if e.get("stroke-width")}), strokes,
                             f"{state}: the stroke widths are not the design's")
            if state in FILLED_STATES:
                squares = [e for e in root.iter(f"{SVG_NS}rect")
                           if (e.get("x"), e.get("y"), e.get("width"), e.get("height"),
                               e.get("rx")) == FILLED_SQUARE]
                self.assertEqual(len(squares), 1, f"{state}: no 17 × 17 r 4.5 filled square")
            if bars is None:                       # busy is the three-dot variant
                dots = [e for e in root.iter(f"{SVG_NS}circle") if e.get("r") == "1.4"]
                self.assertEqual(len(dots), marks, f"{state}: expected {marks} dots")
                continue
            drawn = [e.get("d") for e in root.iter(f"{SVG_NS}path")
                     if e.get("d") and e.get("d").count("M") == marks]
            self.assertEqual(drawn, [bars], f"{state}: the bars are not the approved geometry")
        # no orphan files: every SVG in the folder is one the tray can ask for (a state, or its tinted panel pair)
        expected = {f"{name}.svg" for name in core.TRAY_ICONS.values()}
        expected |= {f"{core.tray_icon_name(state, scheme)}.svg"
                     for state in core.TRAY_ICONS for scheme in core.TRAY_PANEL_COLOURS}
        self.assertEqual(expected, {f for f in os.listdir(icons) if f.endswith(".svg")})

    def test_the_panel_icon_pair_is_the_same_drawing_pre_tinted(self):
        """L10 fix: Plasma does not recolour an SNI icon loaded from `IconThemePath` (it came out black on the
        owner's dark panel), so each state also ships a light and a dark copy whose ink is explicit."""
        icons = os.path.join(HERE, "icons")
        for state, name in core.TRAY_ICONS.items():
            source = ET.parse(os.path.join(icons, f"{name}.svg")).getroot()
            for scheme, colour in core.TRAY_PANEL_COLOURS.items():
                variant_name = core.tray_icon_name(state, scheme)
                self.assertEqual(variant_name, f"{name[:-len('-symbolic')]}-panel-{scheme}")
                variant = ET.parse(os.path.join(icons, f"{variant_name}.svg")).getroot()
                self.assertEqual(variant.get("viewBox"), "0 0 18 18", variant_name)
                variant_parents = {child: parent for parent in variant.iter() for child in parent}
                # the same drawing: every path, rect and circle, attribute for attribute, but the colour
                self.assertEqual(
                    [(e.tag, {k: v for k, v in e.attrib.items() if k in ("d", "x", "y", "width",
                                                                        "height", "rx", "cx", "cy", "r",
                                                                        "mask", "opacity")})
                     for e in source.iter()],
                    [(e.tag, {k: v for k, v in e.attrib.items() if k in ("d", "x", "y", "width",
                                                                        "height", "rx", "cx", "cy", "r",
                                                                        "mask", "opacity")})
                     for e in variant.iter()], variant_name)
                inks = set()
                for element in variant.iter():
                    node, in_mask = element, False
                    while node in variant_parents:
                        node = variant_parents[node]
                        if node.tag == f"{SVG_NS}mask":
                            in_mask = True
                            break
                    if in_mask:
                        continue                   # mask content is luminance (white/black), never painted ink
                    for attr in ("fill", "stroke"):
                        value = element.get(attr)
                        if value not in (None, "none"):
                            inks.add(value)
                self.assertEqual(inks, {colour}, f"{variant_name}: the ink is not {colour}")
                self.assertNotIn("currentColor", ET.tostring(variant, encoding="unicode"),
                                 f"{variant_name}: a symbolic placeholder survived")
        # the tray asks for the named pair, and falls back to the symbolic file when it was never installed
        icons_dir = core.resolve_icons_dir(APP_FILE)
        for scheme in core.TRAY_PANEL_COLOURS:
            icon = core.tray_icon("idle", icons_dir, scheme)
            self.assertTrue(icon["path"].endswith(f"-panel-{scheme}.svg"), icon)
        empty = os.path.join(self.box.root, "icons-without-panels")
        os.makedirs(empty, exist_ok=True)
        shutil.copyfile(os.path.join(icons, "whisper-dictate-idle-symbolic.svg"),
                        os.path.join(empty, "whisper-dictate-idle-symbolic.svg"))
        old = core.tray_icon("idle", empty, "dark")
        self.assertEqual(old["name"], "whisper-dictate-idle-symbolic",
                         "an install from before the panel variants lost its icon")

    def test_installed_layout_app(self):
        """The real app file placed in a fake ~/.local/bin, core in ~/.local/share/whisper-dictate."""
        bindir = os.path.join(self.box.root, "local", "bin")
        os.makedirs(bindir, exist_ok=True)
        app = os.path.join(bindir, "whisper-dictate")
        shutil.copyfile(APP_FILE, app)
        os.chmod(app, 0o755)
        share = core.data_dir()
        os.makedirs(share, exist_ok=True)
        shutil.copyfile(os.path.join(HERE, "dictate_core.py"),
                        os.path.join(share, "dictate_core.py"))
        shutil.copytree(os.path.join(HERE, "icons"), os.path.join(share, "icons"))
        done = subprocess.run([sys.executable, "-I", app, "--version"],
                              capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("whisper-dictate", done.stdout)


# --------------------------------------------------------------------------- level meter
class SettingsFolderTests(SandboxCase):
    """`Open folder` (#55c-gtk): the settings folder, handed to the desktop's own opener."""

    def test_xdg_open_gets_the_config_folder(self):
        app = app_module()
        log = os.path.join(self.box.root, "xdg-open.txt")
        stub = os.path.join(self.box.bin, "xdg-open")
        with open(stub, "w", encoding="utf-8") as handle:
            handle.write(f'#!/bin/sh\nprintf "%s\\n" "$@" >> "{log}"\n')
        os.chmod(stub, 0o755)
        self.assertEqual(app.open_settings_folder(), "")
        deadline = time.time() + 5
        while time.time() < deadline and not (os.path.exists(log) and self.read(log).strip()):
            time.sleep(0.02)
        self.assertEqual(self.read(log).strip(),
                         os.path.dirname(core.config_path()))
        config_home = os.environ.get("XDG_CONFIG_HOME") or os.path.join(
            os.environ["HOME"], ".config")
        self.assertEqual(os.path.dirname(core.config_path()),
                         os.path.join(config_home, "whisper-asr"))
        self.assertTrue(os.path.isdir(os.path.dirname(core.config_path())),
                        "the folder was not created before the opener ran")
        mode = stat.S_IMODE(os.stat(os.path.dirname(core.config_path())).st_mode)
        self.assertEqual(mode, 0o700, oct(mode))

    def test_without_an_opener_it_says_so_and_opens_nothing(self):
        app = app_module()
        with mock.patch.object(app.shutil, "which", return_value=None):
            message = app.open_settings_folder()
        self.assertIn("xdg-open", message)
        self.assertIn("isn't installed", message)


class LevelTests(SandboxCase):
    def test_silence_is_the_floor(self):
        path = os.path.join(self.box.root, "silence.wav")
        _write_wav(path, [0] * 4800)
        self.assertEqual(core.wav_levels(path), [core.MIN_BAR] * 5)

    def test_full_scale_is_the_ceiling(self):
        path = os.path.join(self.box.root, "loud.wav")
        _write_wav(path, [30000, -30000] * 2400)
        self.assertEqual(core.wav_levels(path), [core.MAX_BAR] * 5)

    def test_half_written_and_missing_files_never_raise(self):
        missing = os.path.join(self.box.root, "nope.wav")
        self.assertEqual(core.wav_levels(missing), [core.MIN_BAR] * 5)
        header_only = os.path.join(self.box.root, "header.wav")
        with open(header_only, "wb") as f:
            f.write(b"RIFF" + b"\x00" * 40)
        self.assertEqual(core.wav_levels(header_only), [core.MIN_BAR] * 5)

    def test_bar_height_range(self):
        self.assertEqual(core.bar_height(0), core.MIN_BAR)
        self.assertEqual(core.bar_height(1.0), core.MAX_BAR)
        self.assertLess(core.bar_height(0.01), core.bar_height(0.2))

    def test_wav_meter_returns_the_bars_and_the_rms(self):
        quiet = os.path.join(self.box.root, "quiet.wav")
        _write_wav(quiet, [0] * 4800)
        levels, rms = core.wav_meter(quiet)
        self.assertEqual(levels, [core.MIN_BAR] * 5)
        self.assertEqual(rms, 0.0)
        loud = os.path.join(self.box.root, "tone.wav")
        _write_wav(loud, [30000, -30000] * 2400)
        levels, rms = core.wav_meter(loud)
        self.assertEqual(levels, [core.MAX_BAR] * 5)
        self.assertGreater(rms, 0.5)
        missing = os.path.join(self.box.root, "gone.wav")
        self.assertEqual(core.wav_meter(missing), ([core.MIN_BAR] * 5, 0.0))

    def test_rms_from_samples(self):
        self.assertEqual(core.rms_from_samples([]), 0.0)
        self.assertEqual(core.rms_from_samples([0, 0, 0]), 0.0)
        self.assertAlmostEqual(core.rms_from_samples([16384, -16384]), 0.5, places=4)
        self.assertAlmostEqual(core.rms_from_samples([32767]), 32767 / 32768.0, places=4)

    def test_pill_geometry(self):
        self.assertEqual(core.pill_position((0, 0, 2560, 1440)), (1130, 1312))
        self.assertEqual(core.pill_position((100, 50, 1280, 800)), (590, 722))


# --------------------------------------------------------------------------- bubble colours
class BubblePaletteTests(unittest.TestCase):
    """W1: the disc and the glyph must never end up the same colour (no GTK needed)."""

    def test_a_themed_surface_is_used_as_it_is(self):
        for background, foreground in (((0.98, 0.98, 0.98, 1.0), (0.16, 0.18, 0.19, 1.0)),
                                       ((0.14, 0.14, 0.15, 1.0), (0.93, 0.94, 0.96, 1.0))):
            disc, glyph = core.bubble_palette(background, foreground)
            self.assertEqual(disc, (background[0], background[1], background[2], 1.0))
            self.assertEqual(glyph[:3], foreground[:3])
            self.assertGreaterEqual(core.contrast_ratio(disc, glyph), 4.5, (background, foreground))

    def test_a_transparent_theme_falls_back_to_a_dark_disc_and_a_light_glyph(self):
        for foreground in ((0.16, 0.18, 0.19, 1.0),      # a light theme's near-black text
                           (0.93, 0.94, 0.96, 1.0)):     # a dark theme's near-white text
            disc, glyph = core.bubble_palette((0.0, 0.0, 0.0, 0.0), foreground)
            self.assertEqual(disc, (*core.BUBBLE_FALLBACK_DISC, 1.0))
            self.assertEqual(glyph, (*core.BUBBLE_FALLBACK_GLYPH, 0.95))
            self.assertGreaterEqual(core.contrast_ratio(disc, glyph), 4.5, foreground)

    def test_a_theme_pair_that_is_not_readable_falls_back_too(self):
        """Grey on grey: the theme has a surface, but the mic would be invisible on it."""
        disc, glyph = core.bubble_palette((0.45, 0.45, 0.45, 1.0), (0.5, 0.5, 0.5, 1.0))
        self.assertEqual(disc, (*core.BUBBLE_FALLBACK_DISC, 1.0))
        self.assertEqual(glyph, (*core.BUBBLE_FALLBACK_GLYPH, 0.95))

    def test_the_alpha_threshold_is_the_surface_test(self):
        low = core.bubble_palette((0.98, 0.98, 0.98, 0.49), (0.16, 0.18, 0.19, 1.0))
        high = core.bubble_palette((0.98, 0.98, 0.98, core.BUBBLE_SURFACE_MIN_ALPHA),
                                   (0.16, 0.18, 0.19, 1.0))
        self.assertEqual(low[0], (*core.BUBBLE_FALLBACK_DISC, 1.0))
        self.assertEqual(high[0], (0.98, 0.98, 0.98, 1.0))

    def test_contrast_ratio_matches_the_wcag_extremes(self):
        self.assertAlmostEqual(core.contrast_ratio((0.0, 0.0, 0.0), (1.0, 1.0, 1.0)), 21.0,
                               places=2)
        self.assertAlmostEqual(core.contrast_ratio((0.5, 0.5, 0.5), (0.5, 0.5, 0.5)), 1.0, places=4)

    def test_durations(self):
        self.assertEqual(core.mmss(12), "00:12")
        self.assertEqual(core.mmss(372), "06:12")
        self.assertEqual(core.human_duration(0.4), "0.4 s")
        self.assertEqual(core.human_duration(7.8), "7.8 s")
        self.assertEqual(core.human_duration(12.0), "12 s")
        self.assertEqual(core.human_duration(300), "5:00")


# --------------------------------------------------------------------------- L10: #62 / #61b / 58c helpers
class WriteConfigKeyTests(SandboxCase):
    """`write_config_key`: the two platform keys the shared writer deliberately leaves alone."""

    def test_writes_a_new_key_and_keeps_every_other_line(self):
        config = core.Config(app_url="http://127.0.0.1:8010").validate()
        config.save()
        app = app_module()
        app.write_config_key("MIC_DEVICE", "alsa_input.pci-0000_00_1f.3.analog-stereo")
        with open(core.config_path(), encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("MIC_DEVICE=alsa_input.pci-0000_00_1f.3.analog-stereo\n", text)
        self.assertIn("APP_URL=http://127.0.0.1:8010\n", text)
        self.assertIn("#", text)                      # the header comments survive
        self.assertEqual(stat.S_IMODE(os.stat(core.config_path()).st_mode), 0o600)
        self.assertEqual(core.Config.load().mic_device,
                         "alsa_input.pci-0000_00_1f.3.analog-stereo")

    def test_replaces_in_place_and_drops_a_duplicate(self):
        path = core.config_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("# c\nAPP_URL=http://127.0.0.1:8010\nRESTORE_CLIPBOARD=on\n"
                         "RESTORE_CLIPBOARD=off\nMODEL=cohere\n")
        os.chmod(path, 0o600)
        app = app_module()
        app.write_config_key("RESTORE_CLIPBOARD", "off")
        with open(path, encoding="utf-8") as handle:
            lines = handle.read().splitlines()
        self.assertEqual([line for line in lines if line.startswith("RESTORE_CLIPBOARD")],
                         ["RESTORE_CLIPBOARD=off"], lines)
        self.assertEqual(lines[1], "APP_URL=http://127.0.0.1:8010", "the order changed")
        self.assertIn("MODEL=cohere", lines)
        self.assertEqual(core.Config.load().restore_clipboard, False)

    def test_only_the_platform_keys_are_accepted(self):
        app = app_module()
        for key in ("APP_URL", "MODEL", "CLEANUP", "PATH"):
            with self.assertRaises(ValueError, msg=key):
                app.write_config_key(key, "x")
        self.assertIn("MIC_DEVICE", core.PLATFORM_KEYS)
        self.assertIn("RESTORE_CLIPBOARD", core.PLATFORM_KEYS)

    def test_a_new_config_directory_is_private(self):
        """`~/.config/whisper-asr` is created 0700, like `Config.save` does — the file next door is 0600."""
        nested = os.path.join(self.box.root, "fresh", "whisper-asr", "dictate.conf")
        app = app_module()
        app.write_config_key("MIC_DEVICE", "alsa_input.x", nested)
        self.assertEqual(stat.S_IMODE(os.stat(os.path.dirname(nested)).st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(os.stat(nested).st_mode), 0o600)
        self.assertIn("MIC_DEVICE=alsa_input.x", open(nested, encoding="utf-8").read())

    def test_the_shared_saved_file_keeps_its_exact_key_set(self):
        """The Linux writer must not grow a platform key: the Mac suite checks this file byte for byte."""
        config = core.Config(app_url="http://127.0.0.1:8100").validate()
        config.save()
        with open(core.config_path(), encoding="utf-8") as handle:
            text = handle.read()
        self.assertNotIn("MIC_DEVICE", text)
        self.assertNotIn("RESTORE_CLIPBOARD", text)


class MicrophoneTests(SandboxCase):
    """62d: the PipeWire source list and the words the Microphone row shows."""

    DUMP = [
        {"id": 0, "type": "PipeWire:Interface:Core", "info": {}},
        {"id": 40, "type": "PipeWire:Interface:Metadata", "props": {"metadata.name": "default"},
         "metadata": [{"key": "default.configured.audio.source",
                       "value": {"name": "bluez_input.E8_EE_CC_F0_67_FC"}},
                      {"key": "default.audio.source",
                       "value": {"name": "alsa_input.pci-0000_00_1f.3.analog-stereo"}}]},
        {"id": 52, "type": "PipeWire:Interface:Node",
         "info": {"props": {"media.class": "Audio/Source",
                            "node.name": "alsa_input.pci-0000_00_1f.3.analog-stereo",
                            "node.description": "Built-in Audio Analog Stereo"}}},
        {"id": 53, "type": "PipeWire:Interface:Node",
         "info": {"props": {"media.class": "Audio/Source", "node.name": "bluez_input.E8:EE:CC:F0:67:FC",
                            "node.description": "Jabra Evolve2 65 Mono"}}},
        {"id": 54, "type": "PipeWire:Interface:Node",
         "info": {"props": {"media.class": "Audio/Source",
                            "node.name": "alsa_output.pci-0000_00_1f.3.analog-stereo.monitor",
                            "node.description": "Monitor of Built-in Audio Analog Stereo"}}},
        {"id": 55, "type": "PipeWire:Interface:Node",
         "info": {"props": {"media.class": "Audio/Source/Virtual", "node.name": "virtual.mic"}}},
    ]

    def test_sources_are_capture_ports_default_first(self):
        app = app_module()
        rows = app.sources_from_pw_dump(self.DUMP)
        self.assertEqual([row["name"] for row in rows],
                         ["alsa_input.pci-0000_00_1f.3.analog-stereo", "bluez_input.E8:EE:CC:F0:67:FC"])
        self.assertTrue(rows[0]["default"])
        self.assertFalse(rows[1]["default"])
        # the profile suffix is dropped, as the design's row draws it
        self.assertEqual(rows[0]["label"], "Built-in Audio")
        self.assertEqual(rows[1]["label"], "Jabra Evolve2 65")

    def test_a_random_shape_is_an_empty_list_not_an_exception(self):
        app = app_module()
        for payload in (None, {}, [], [None, 1, "x"], [{"type": "PipeWire:Interface:Node"}]):
            self.assertEqual(app.sources_from_pw_dump(payload), [], payload)

    def test_the_configured_default_is_used_when_the_runtime_one_is_missing(self):
        app = app_module()
        payload = [dict(self.DUMP[1], metadata=[{"key": "default.configured.audio.source",
                                                 "value": {"name": "bluez_input.E8:EE:CC:F0:67:FC"}}]),
                   self.DUMP[2], self.DUMP[3]]
        rows = app.sources_from_pw_dump(payload)
        self.assertEqual(rows[0]["name"], "bluez_input.E8:EE:CC:F0:67:FC", rows)
        self.assertTrue(rows[0]["default"])

    def test_pipewire_sources_never_raises(self):
        app = app_module()

        class Done:
            def __init__(self, code=0, out=b"[]"):
                self.returncode, self.stdout = code, out

        self.assertEqual(app.pipewire_sources(runner=lambda *a, **k: Done(out=b"[]")), [])

        def boom(*_a, **_k):
            raise FileNotFoundError("pw-dump")

        self.assertEqual(app.pipewire_sources(runner=boom), [])
        self.assertEqual(app.pipewire_sources(runner=lambda *a, **k: Done(code=1)), [])
        self.assertEqual(app.pipewire_sources(runner=lambda *a, **k: Done(out=b"not json")), [])

    def test_the_take_engine_gets_the_resolved_device_only(self):
        """`_new_engine` swaps `MIC_DEVICE` for this take without touching the app's own config."""
        app = app_module()
        config = core.Config(app_url="http://127.0.0.1:8010", mic_device="bluez_input.gone").validate()
        host = SimpleNamespace(config=config, keeper=core.ClipboardKeeper(), _log=lambda m: None,
                               _notify=lambda *a, **k: None, _clipboard_set=lambda text: True)
        engine = app.DictateApp._new_engine(host, "dictate", mic_device="")
        self.assertEqual(engine.config.mic_device, "", "the take still pointed at the dead node")
        self.assertEqual(config.mic_device, "bluez_input.gone", "the saved mic was overwritten")
        self.assertEqual(engine.config.app_url, config.app_url, "the rest of the config was lost")
        self.assertIsNot(engine.config, config)
        same = app.DictateApp._new_engine(host, "dictate")
        self.assertIs(same.config, config, "a take with no override must keep the app's own config")

    def test_rows_labels_hints_and_the_pill_notice(self):
        app = app_module()
        sources = app.sources_from_pw_dump(self.DUMP)
        built_in = "alsa_input.pci-0000_00_1f.3.analog-stereo"
        gone = "bluez_input.E8:EE:CC:F0:67:FC"
        self.assertEqual(app.mic_menu_items("", sources)[0], ("", "System default (Built-in Audio)"))
        self.assertEqual(app.mic_label("", sources), "System default (Built-in Audio)")
        self.assertEqual(app.mic_label(built_in, sources), "Built-in Audio")
        self.assertEqual(app.mic_label("alsa_input.unplugged", sources), "Saved mic · not connected")
        self.assertIn("Unplugged?", app.mic_hint("", sources))
        self.assertEqual(app.mic_hint(built_in, sources), "The take records from this device.")
        self.assertIn("isn't connected", app.mic_hint("alsa_input.unplugged", sources))
        self.assertIn("system default", app.mic_hint("alsa_input.unplugged", sources))
        # W1: an empty list is no evidence (no pw-dump, a headless start) — `resolve_mic_target` keeps the device,
        # so the hint must not claim it is gone either
        self.assertNotIn("isn't connected", app.mic_hint(gone, []))
        self.assertEqual(app.mic_hint(gone, []), "The take records from this device unless it's unplugged.")
        # the pill says which mic a fallback really used, and says nothing when the saved one is there
        self.assertEqual(app.mic_notice(gone, [sources[0]]), "Using Built-in Audio")
        self.assertEqual(app.mic_notice(built_in, sources), "")
        self.assertEqual(app.mic_notice("", sources), "")
        # …and the take itself really records from the default: a dead node is never handed to pw-record
        self.assertEqual(app.resolve_mic_target(gone, [sources[0]]),
                         ("", "Using Built-in Audio"))
        self.assertEqual(app.resolve_mic_target(built_in, sources), (built_in, ""))
        self.assertEqual(app.resolve_mic_target("", sources), ("", ""))
        # an unknown list (no pw-dump yet, a headless start) is not evidence against the saved device
        self.assertEqual(app.resolve_mic_target(gone, []), (gone, ""))
        # W3: the take after a mid-take failure drops `--target` and says which default it really uses
        self.assertEqual(app.take_mic_target(gone, [sources[0]]), ("", "Using Built-in Audio"))
        self.assertEqual(app.take_mic_target(gone, [], fallback=True),
                         ("", "Using the system default"))
        self.assertEqual(app.take_mic_target(gone, [], fallback=False), (gone, ""))
        model = app.pill_model("listening", mic_notice="Using Built-in Audio")
        self.assertEqual((model.line1, model.line2), ("00:00", "Using Built-in Audio"))
        # the quiet count wins once the auto-stop is counting: it is the live information there
        model = app.pill_model("listening", mic_notice="Using Built-in Audio", quiet=1.5)
        self.assertIn("quiet 1.5 s", model.line2)

    def test_a_mid_take_mic_failure_is_retried_once_from_the_default(self):
        """W3: the 60 s source watch can miss an unplugged headset, so the take degrades to the default.

        Only once per press, only for a take that really used the saved node, and never for a tap or an answer
        the app itself dropped — those are the take's own outcome.
        """
        app = app_module()

        def host(target="bluez_input.gone", retried=False):
            fake = SimpleNamespace(_mic_retried=retried, _take_target=target, last_mode="dictate",
                                   start_calls=[], mic_reads=0, _log=lambda message: None)
            fake._watch_mics = lambda: setattr(fake, "mic_reads", fake.mic_reads + 1) or True
            fake.start_take = lambda mode, fallback_mic=False: fake.start_calls.append((mode, fallback_mic))
            return fake

        recorder_failed = core.Result("recorder-failed", core.EXIT_RECORDING,
                                      "pw-record didn't start: no node")
        quiet = host()
        self.assertTrue(app.DictateApp._retry_take_without_mic(quiet, recorder_failed,
                                                               take_mode="translate"))
        self.assertEqual(quiet.start_calls, [("translate", True)],
                         "the take was not restarted with its own mode and no target")
        self.assertEqual(quiet.mic_reads, 1, "the source list was not refreshed after the failure")
        self.assertTrue(quiet._mic_retried)
        self.assertFalse(app.DictateApp._retry_take_without_mic(quiet, recorder_failed),
                         "a second failure retried the take again")

        heard_nothing = core.Result("nothing-heard", core.EXIT_NOTHING, "Nothing was transcribed.",
                                    duration=4.2)
        self.assertTrue(app.DictateApp._retry_take_without_mic(host(), heard_nothing))
        # a take that did start (a mid-take failure) retries in the mode it recorded as well
        started = host()
        started.last_mode = "translate"
        self.assertTrue(app.DictateApp._retry_take_without_mic(started, heard_nothing))
        self.assertEqual(started.start_calls, [("translate", True)])
        # a tap too short to speak into, and an empty answer from the app, are never a microphone problem
        self.assertFalse(app.DictateApp._retry_take_without_mic(
            host(), core.Result("nothing-heard", core.EXIT_NOTHING, "too short", duration=0.4)))
        self.assertFalse(app.DictateApp._retry_take_without_mic(
            host(), core.Result("nothing-heard", core.EXIT_NOTHING, "empty", duration=6.0,
                                post=core.PostResult(status="empty", text="", code=200))))
        # nothing to fall back from: the take already recorded from the system default
        self.assertFalse(app.DictateApp._retry_take_without_mic(host(target=""), recorder_failed))
        # …and no other outcome is re-recorded
        self.assertFalse(app.DictateApp._retry_take_without_mic(
            host(), core.Result("app-unreachable", core.EXIT_APP, "Can't reach the app")))

    def test_apply_result_hands_the_failed_starts_mode_to_the_retry(self):
        """A failed start never reached `last_mode`, so `start_take` passes its own mode along."""
        app = app_module()
        called = []

        def retry(result, mode=None):
            called.append((result, mode))
            return True

        host = SimpleNamespace(_retry_take_without_mic=retry)
        failed = core.Result("recorder-failed", core.EXIT_RECORDING, "pw-record didn't start")
        app.DictateApp._apply_result(host, failed, take_mode="translate")
        self.assertEqual(called, [(failed, "translate")])


class CleanupPageTests(unittest.TestCase):
    """58c: the page's words, and what Off dims."""

    @classmethod
    def setUpClass(cls):
        try:
            import gi                                    # noqa: F401
        except ImportError:
            raise unittest.SkipTest("PyGObject is not installed — these helpers live in the GTK module")
        cls.app = app_module()

    def test_the_chip_follows_mode_and_style(self):
        app = self.app
        config = SimpleNamespace(cleanup="off", cleanup_style="light")
        self.assertEqual(app.cleanup_chip(config), "Clean up · Off")
        config.cleanup = "on"
        self.assertEqual(app.cleanup_chip(config), "Clean up · Light")
        config.cleanup, config.cleanup_style = "translate-only", "formal"
        self.assertEqual(app.cleanup_chip(config), "Clean up · Translate · Formal")
        config.cleanup, config.cleanup_style = "nonsense", "nonsense"
        self.assertEqual(app.cleanup_chip(config), "Clean up · Off")

    def test_style_hint_and_example_are_the_design_copy(self):
        app = self.app
        self.assertEqual(app.cleanup_style_text("light")[0],
                         "Punctuation and capitals; removes um, uh and stutters. No rewording.")
        self.assertIn("We meet Wednesday", app.cleanup_style_text("standard")[1])
        self.assertIn("polished formal tone", app.cleanup_style_text("formal")[0])
        self.assertEqual(app.cleanup_style_text("nonsense"), app.cleanup_style_text("light"))
        self.assertEqual(app.cleanup_slow_label(15), "Paste the text as spoken after 15 s.")

    def test_the_sheet_carries_the_switch_and_error_pairs(self):
        """Defect 3: Breeze's pale-blue ON switch is 2.06:1; the design's red pair is scheme-aware too.

        Owner, 30 Oct: the knob is white in **both** states and both schemes (the design's own `.sw::after`), so
        the dark track has to carry it: it sits at the top of the feasible band (a white knob needs a track
        luminance ≤ 0.183 to reach 4.5:1, while the track needs ≥ 0.205 to stay 3:1 on the dark card, so 4.5 is
        not available). The OFF track is the sheet's own too: leaving it to the theme kept the owner's
        `colors.css` slider (#4c566a dark, #fcfcfc light), so OFF and ON looked like two different controls.
        """
        app = self.app
        for dark in (False, True):
            sheet = app.style_css(dark)
            self.assertNotIn("__WD_", sheet)
            pair = app.SWITCH_COLOURS["dark" if dark else "light"]
            other = app.SWITCH_COLOURS["light" if dark else "dark"]
            self.assertIn(f"switch.wd-switch {{ background-image: none; "
                          f"background-color: {pair['off']}; }}", sheet)
            self.assertIn(f"switch.wd-switch:checked {{ background-color: {pair['on']}; }}", sheet)
            # the theme's slider gradient covers a background-color, so the knob rule has to clear it
            knob_rule = sheet.split("switch.wd-switch slider {")[1].split("}")[0]
            self.assertIn(f"background-color: {pair['knob']};", knob_rule)
            self.assertIn("background-image: none;", knob_rule)
            # the overrides replace the theme's insensitive colours, so the design's `.sw.dis` has to be here
            self.assertIn("switch.wd-switch:disabled { opacity: 0.45; }", sheet)
            for state in ("on", "off"):
                self.assertNotIn(other[state], sheet, f"the other scheme's {state} leaked in")
        self.assertEqual(app.SWITCH_COLOURS["light"]["knob"], "#ffffff")
        self.assertEqual(app.SWITCH_COLOURS["dark"]["knob"], "#ffffff",
                         "a dark knob in dark mode reads as an inverted switch beside the light one")
        def rgb(value):
            value = value.lstrip("#")
            return tuple(int(value[i:i + 2], 16) / 255 for i in (0, 2, 4))
        for scheme, pair in app.SWITCH_COLOURS.items():
            # the knob must be visible on both tracks (3:1 is the UI-component floor), and each track must
            # stand out from the card it sits on (the same floor, against the theme the owner runs)
            for state in ("on", "off"):
                self.assertGreaterEqual(core.contrast_ratio(rgb(pair["knob"]), rgb(pair[state])), 3.0,
                                        (scheme, state))
            base = "#eff0f1" if scheme == "light" else "#2e3440"
            for state in ("on", "off"):
                self.assertGreaterEqual(core.contrast_ratio(rgb(pair[state]), rgb(base)), 3.0, (scheme, base))
        for scheme, colour in app.ERROR_COLOURS.items():
            base = "#eff0f1" if scheme == "light" else "#2e3440"
            self.assertGreaterEqual(core.contrast_ratio(rgb(colour), rgb(base)), 4.5, scheme)

    def test_the_stop_glyph_cannot_be_recoloured_by_the_theme(self):
        """W6 guard, not a bug fix: the ■ measured white in both themes at HEAD (the application provider's
        priority already beat Breeze's `button.flat { color: … }`). The sheet keeps the element + class selector
        and the named child label so specificity cannot regress; the colour itself is measured on a real window
        in the Broadway `pill_hover_and_offer` check."""
        app = self.app
        sheet = app.style_css(False)
        self.assertIn("button.pill-stop {", sheet)
        self.assertIn("color: #ffffff;", sheet.split("button.pill-stop {")[1].split("}")[0])
        self.assertIn("button.pill-stop label { color: #ffffff; }", sheet)
        self.assertNotIn("\n.pill-stop {", sheet)


class TextModelPickerTests(unittest.TestCase):
    """#61b: the grouped menu, the put bodies and the one status line."""

    @classmethod
    def setUpClass(cls):
        try:
            import gi                                    # noqa: F401
        except ImportError:
            raise unittest.SkipTest("PyGObject is not installed — these helpers live in the GTK module")
        cls.app = app_module()

    STATE = {
        "source": "lmstudio", "model": "gemma-4-26b-a4b-qat", "base_url": "http://127.0.0.1:1234/v1",
        "ready": True, "sources": ["lmstudio", "ollama", "builtin", "cloud"],
        "builtin": {"available": True, "supported": True, "models": [
            {"key": "3.5-2b", "label": "Qwen3.5 2B", "installed": True},
            {"key": "3.8-9b", "label": "Qwen3.8 9B", "installed": False}]},
    }
    LISTS = {
        "lmstudio": {"source": "lmstudio", "running": True, "available": True,
                     "base_url": "http://127.0.0.1:1234/v1",
                     "models": [{"id": "gemma-4-26b-a4b-qat", "loaded": True,
                                 "context_tokens": 131072, "size_bytes": 16750372454},
                                {"id": "lfm3-1.7b", "loaded": False,
                                 "context_tokens": 32768, "size_bytes": 1288490189}]},
    }

    def test_the_rows_are_grouped_by_source_with_the_saved_one_ticked(self):
        rows = self.app.text_model_rows(self.STATE, self.LISTS, saved=self.STATE)
        titles = [row.get("title") for row in rows]
        self.assertIn("LM Studio · 127.0.0.1:1234", titles)
        self.assertIn("Built-in · on the worker", titles)
        self.assertIn("Cloud", titles)
        self.assertIn("Refresh List", titles)
        self.assertIn("More Options in Text model…", titles)
        ticked = [row for row in rows if row.get("checked")]
        self.assertEqual(len(ticked), 1)
        self.assertEqual(ticked[0]["title"], "gemma-4-26b-a4b-qat")
        self.assertEqual(ticked[0]["hint"], "loaded · 15.6 GB · 128K")
        # a Built-in row that was never downloaded stays visible, disabled, with its reason
        not_downloaded = [row for row in rows if row.get("title") == "Qwen3.8 9B"][0]
        self.assertFalse(not_downloaded["enabled"])
        self.assertEqual(not_downloaded["hint"], "not downloaded")
        # cloud is never selectable (D3)
        for row in rows:
            self.assertNotEqual((row.get("pick") or {}).get("source"), "cloud")

    def test_sources_that_did_not_answer_say_so(self):
        rows = self.app.text_model_rows(
            self.STATE, {"lmstudio": {"source": "lmstudio", "running": False,
                                      "detail": "No answer from 127.0.0.1:1234 — is the local server on?",
                                      "models": []}})
        titles = [row.get("title") for row in rows]
        self.assertIn("LM Studio · not running", titles)
        # the Built-in list is the worker's own block in the state — it never needs a probe
        self.assertIn("Built-in · on the worker", titles)
        self.assertIn("Qwen3.5 2B", titles)
        # Ollama that never answered is not offered at all unless it is the saved source
        self.assertFalse([title for title in titles if str(title or "").startswith("Ollama")], titles)
        saved_ollama = dict(self.STATE, source="ollama", model="llama3.2:3b")
        titles = [row.get("title") for row in
                  self.app.text_model_rows(saved_ollama, {"ollama": {"running": False,
                                                                   "detail": "No answer"}},
                                           saved=saved_ollama)]
        self.assertIn("Ollama · not running", titles)
        # …and it is listed when it answered
        titles = [row.get("title") for row in
                  self.app.text_model_rows(self.STATE, {"ollama": {
                      "running": True, "base_url": "http://127.0.0.1:11434/v1",
                      "models": [{"id": "llama3.2:3b", "context_tokens": 131072}]}})]
        self.assertIn("Ollama · 127.0.0.1:11434", titles)
        self.assertIn("llama3.2:3b", titles)

    def test_the_action_rows_stay_usable(self):
        """C1: an action row is always usable — the popover used to default it disabled, so Refresh was dead."""
        rows = self.app.text_model_rows(self.STATE, self.LISTS, saved=self.STATE)
        actions = {row["action"]: row for row in rows if row.get("kind") == "action"}
        self.assertEqual(sorted(actions), ["refresh", "wording"])
        for action, row in actions.items():
            self.assertTrue(row.get("enabled"), f"{action} is dimmed; `refresh=1` would be unreachable")
        # a model row is dimmed only by its own `enabled: False` (a Built-in model that is not downloaded),
        # and the Cloud note, which is text rather than a pick
        disabled = sorted(row.get("title") for row in rows
                          if row.get("kind") == "item" and row.get("enabled") is False)
        self.assertEqual(disabled, ["Cloud isn't used for dictation — pick a local model.", "Qwen3.8 9B"])

    def test_the_put_body_per_source_and_never_cloud(self):
        app = self.app
        self.assertEqual(app.text_model_put_body({"source": "lmstudio", "model": "m"}),
                         {"source": "lmstudio", "model": "m"})
        self.assertEqual(app.text_model_put_body({"source": "ollama", "model": "llama3.2:3b"}),
                         {"source": "ollama", "model": "llama3.2:3b"})
        self.assertEqual(app.text_model_put_body({"source": "builtin", "model": "3.5-2b"}),
                         {"source": "builtin", "builtin_model": "3.5-2b"})
        self.assertIsNone(app.text_model_put_body({"source": "cloud", "model": "gpt-4o-mini"}))
        self.assertIsNone(app.text_model_put_body(None))
        self.assertIsNone(app.text_model_put_body({"source": "lmstudio", "model": ""}))

    def test_the_closed_button_and_the_status_line(self):
        app = self.app
        self.assertEqual(app.text_model_label(self.STATE), "gemma-4-26b-a4b-qat")
        self.assertEqual(app.text_model_label({"source": "builtin", "model": "Qwen3.5 2B"}),
                         "Qwen3.5 2B · Built-in")
        self.assertEqual(app.text_model_label(None), "Choose a model…")
        self.assertEqual(app.text_model_line(self.STATE), "● gemma-4-26b-a4b-qat · LM Studio")
        self.assertIn("128K context",
                      app.text_model_line(dict(self.STATE, context_tokens=131072)))
        self.assertEqual(app.text_model_line({"state": "no-model"}),
                         "⚠ No text model yet — takes are pasted as spoken.")
        self.assertEqual(app.text_model_line({"source": "cloud"}),
                         "⚠ Cloud isn't used for dictation — pick a local model.")
        self.assertIn("Can't reach", app.text_model_line({"state": "unknown"}))
        self.assertIn("Changes when you press Apply",
                      app.text_model_line(self.STATE, pending={"source": "lmstudio", "model": "lfm3-1.7b"}))
        self.assertEqual(app.text_model_line(self.STATE, notice="✓ Saved — x."), "✓ Saved — x.")

    def test_the_menu_cache_and_refresh(self):
        app = self.app
        self.assertFalse(app.text_model_cache_hit(0.0, False, 100.0), "an unfetched menu is a cache hit")
        self.assertFalse(app.text_model_cache_hit(90.0, False, 100.0), "no lists, no hit")
        self.assertTrue(app.text_model_cache_hit(90.0, True, 100.0))
        self.assertFalse(app.text_model_cache_hit(90.0, True, 200.0), "a minute old is stale")
        # `Refresh List` must always reach the app, never the cache
        self.assertFalse(app.text_model_cache_hit(99.5, True, 100.0, refresh=True))

    def test_the_menu_is_never_wider_or_taller_than_the_window(self):
        """Owner, 30 Oct: GTK3 clips a popover at the settings window's edge, so its size is a request.

        The window is 692 px on the owner's laptop (500 content + 168 sidebar + 24 chrome); the menu asks for
        300 px inner, keeping 24 px clear of each edge, and gives up width only on a smaller window.
        """
        app = self.app
        self.assertEqual(app.text_model_menu_width(692), 300)
        self.assertEqual(app.text_model_menu_width(0), app.TEXT_MODEL_MENU_WIDTH)
        self.assertEqual(app.text_model_menu_width(320), 320 - 2 * app.TEXT_MODEL_MENU_EDGE)
        self.assertEqual(app.text_model_menu_width(120), app.TEXT_MODEL_MENU_MIN_WIDTH)
        for width in (120, 240, 320, 500, 692, 1600):
            self.assertLessEqual(app.text_model_menu_width(width), max(width, app.TEXT_MODEL_MENU_MIN_WIDTH))
        self.assertEqual(app.text_model_menu_height(768), 340)
        self.assertEqual(app.text_model_menu_height(0), app.TEXT_MODEL_MENU_HEIGHT)
        self.assertLessEqual(app.text_model_menu_height(300), 300 - 2 * app.TEXT_MODEL_MENU_EDGE)

    def test_page_scroll_target_is_one_viewport_less_a_row(self):
        """PageUp/PageDown in the menu and on the settings pages: never past the end, never a full screen."""
        app = self.app
        self.assertEqual(app.page_scroll_target(0, 340, 508, 1), 168)     # clamped to the last page
        self.assertEqual(app.page_scroll_target(0, 340, 900, 1), 316)     # 340 − 24
        self.assertEqual(app.page_scroll_target(316, 340, 900, 1), 560)   # 632 clamped to 900 − 340
        self.assertEqual(app.page_scroll_target(0, 340, 900, -1), 0)      # already at the top
        self.assertEqual(app.page_scroll_target(316, 340, 900, -1), 0)
        self.assertEqual(app.page_scroll_target(5, 0, 0, 1), 0)           # nothing to scroll
        self.assertEqual(app.page_scroll_target(0, 10, 500, 1), 1)        # a step is never zero

    def test_sizes_and_contexts(self):
        app = self.app
        self.assertEqual(app.format_size(16750372454), "15.6 GB")
        self.assertEqual(app.format_size(None), "")
        self.assertEqual(app.format_size(0), "")
        self.assertEqual(app.format_context(131072), "128K")
        self.assertEqual(app.format_context(None), "")
        self.assertEqual(app.model_row_hint({"loaded": False, "size_bytes": None,
                                            "context_tokens": None}), "")


class TrayMenuTests(unittest.TestCase):
    """62a: every item's words and visibility for a state, with no GTK tray involved."""

    @classmethod
    def setUpClass(cls):
        try:
            import gi                                    # noqa: F401
        except ImportError:
            raise unittest.SkipTest("PyGObject is not installed — these helpers live in the GTK module")
        cls.app = app_module()

    def model(self, state, **kwargs):
        kwargs.setdefault("app_url", "http://127.0.0.1:9000")
        return self.app.tray_menu_items(state, **kwargs)

    def test_the_mode_submenu_names_a_single_key_as_a_key(self):
        """#59f / #62c: `Dictation key: Right Ctrl`, not the storage spelling `RightCtrl`."""
        model = self.model("idle", mode="hold", chords={"dictate": "RightCtrl",
                                                        "translate": "Meta+Alt+T"})
        self.assertEqual(model["mode_key"], "Dictation key: Right Ctrl")
        self.assertEqual(self.model("idle")["mode_key"], "Dictation key: Meta+Alt+D")

    def test_idle_has_the_mac_order(self):
        model = self.model("idle", has_last_text=True)
        self.assertEqual(model["header"], "Whisper Dictate · Idle")
        self.assertEqual(model["start"], "Start Dictation")
        self.assertTrue(model["start_enabled"])
        self.assertFalse(model["cancel_visible"])
        self.assertFalse(model["paste_spoken_visible"])
        self.assertEqual(model["translate"], "Translate into English")
        self.assertTrue(model["last_visible"])
        self.assertFalse(model["retry_visible"])
        self.assertTrue(model["mode_visible"])
        self.assertTrue(model["mode_toggle"])
        self.assertFalse(model["mode_hold"])
        self.assertIn("Dictation key:", model["mode_key"])

    def test_the_menu_never_carries_the_transcript(self):
        """W5: the dbusmenu is readable by every process in the session — the row is a plain label."""
        model = self.model("idle", has_last_text=True)
        self.assertNotIn("quote", model, "the tray menu carries the transcript again")
        self.assertFalse([value for value in model.values()
                          if isinstance(value, str) and "Thursday" in value], "a transcript is in the menu")

    def test_listening_offers_stop_and_cancel(self):
        model = self.model("listening", can_retry=True, has_last_text=True)
        self.assertEqual(model["header"], "Whisper Dictate · Listening 00:00")
        self.assertEqual(model["start"], "Stop and Transcribe")
        self.assertTrue(model["cancel_visible"])
        self.assertEqual(model["cancel"], "Cancel")
        self.assertFalse(model["translate_enabled"])       # one take at a time
        self.assertFalse(model["retry_visible"])           # never during a live take

    def test_busy_states_grey_start_and_only_cleaning_offers_paste_as_spoken(self):
        for state, word in (("transcribing", "Transcribing…"), ("limit-reached", "Transcribing…"),
                            ("cleaning-up", "Cleaning up…")):
            model = self.model(state)
            self.assertEqual(model["start"], word, state)
            self.assertFalse(model["start_enabled"], state)
            self.assertFalse(model["cancel_visible"], state)
            self.assertEqual(model["paste_spoken_visible"], state == "cleaning-up", state)
        # a Retry clean-up only copies: `Paste as Spoken` would be a no-op, so it is not offered
        self.assertFalse(self.model("cleaning-up", cleanup_retry=True)["paste_spoken_visible"])

    def test_offline_swaps_the_header_and_hides_the_mode(self):
        model = self.model("idle", reachable=False, has_last_text=False)
        self.assertEqual(model["header"], "Can't reach the app")
        self.assertTrue(model["subheader_visible"])
        self.assertEqual(model["subheader"], "127.0.0.1:9000 — is Whisper ASR running?")
        self.assertTrue(model["try_again"])
        self.assertFalse(model["start_enabled"])
        self.assertFalse(model["translate_enabled"])
        self.assertFalse(model["mode_visible"])
        self.assertTrue(model["mode_enabled"] is False)

    def test_a_retryable_failure_offers_retry_last_take(self):
        model = self.model("wrong-password", can_retry=True)
        self.assertEqual(model["header"], "Whisper Dictate · Wrong password")
        self.assertTrue(model["retry_visible"])
        model = self.model("wrong-password", can_retry=False)
        self.assertFalse(model["retry_visible"])

    def test_the_mode_radios_follow_the_file_and_grey_while_applying(self):
        model = self.model("idle", mode="hold")
        self.assertTrue(model["mode_hold"])
        self.assertFalse(model["mode_toggle"])
        model = self.model("idle", mode="toggle", mode_busy=True)
        self.assertFalse(model["mode_enabled"])
        self.assertEqual(self.app.tray_mode_name("hold"), "Hold to Talk")
        self.assertEqual(self.app.tray_mode_name("toggle"), "Press to Start and Stop")


class AutostartTests(SandboxCase):
    """62e: the autostart file is the truth; the row says why it cannot be switched."""

    def test_the_file_under_the_config_home(self):
        app = app_module()
        path = app.autostart_path()
        self.assertEqual(path, os.path.join(os.environ["XDG_CONFIG_HOME"], "autostart",
                                           "whisper-dictate.desktop"))
        self.assertFalse(app.autostart_enabled())
        os.makedirs(os.path.dirname(path), exist_ok=True)
        open(path, "w").close()
        self.assertTrue(app.autostart_enabled())
        self.assertEqual(app.autostart_path({"XDG_CONFIG_HOME": "/tmp/x"}),
                         "/tmp/x/autostart/whisper-dictate.desktop")

    def test_the_row_needs_the_console_install(self):
        app = app_module()
        self.assertIn("Install Whisper Dictate from the console first",
                      app.launch_at_login_row(False, False)[0])
        self.assertFalse(app.launch_at_login_row(False, False)[2])
        hint, tooltip, sensitive = app.launch_at_login_row(True, True)
        self.assertTrue(sensitive)
        self.assertIn("system tray", hint)
        self.assertIn("autostart", tooltip)


class RetryOfferTests(unittest.TestCase):
    """62b B2: the pill's offer, its Retry and its ×."""

    @classmethod
    def setUpClass(cls):
        try:
            import gi                                    # noqa: F401
        except ImportError:
            raise unittest.SkipTest("PyGObject is not installed — these helpers live in the GTK module")
        cls.app = app_module()

    def host(self, *, can_retry=True, state="wrong-password"):
        calls = []

        class Host:
            def __init__(self):
                self.state = state
                self._retry_offer = False
                self.engine = SimpleNamespace(can_retry=can_retry)
                self._hide_at = 0.0
                self._hide_total = 0.0
                self._pinned = False
                self.shown = 0
                self.tray = 0

            def _show_pill(self):
                self.shown += 1

            def _pill_visible(self):
                return True

            def _arm_hide(self, seconds):
                calls.append(("hide", seconds))

            def _refresh_tray(self):
                self.tray += 1

            def _log(self, _message):
                pass

            def retry_take(self, mode=None):
                calls.append(("retry", mode))

            def _settle_result(self):
                calls.append(("settle", None))
                self.state = "idle"
                self._retry_offer = False

            def collapse_pill(self):
                self.collapsed = True
                self._settle_result()

            def _notify(self, body, timeout_ms=3000, **_kw):
                pass

        return Host(), calls

    def test_the_offer_state_and_its_pill(self):
        app = self.app
        host, calls = self.host()
        self.assertTrue(app.DictateApp.show_retry_offer(host))
        self.assertEqual(host.state, "retry-offer")
        self.assertTrue(host._retry_offer)
        self.assertIn(("hide", app.PASTE_HIDE), calls)
        model = app.retry_offer_pill()
        self.assertEqual((model.line1, model.line2, model.action), ("Settings changed",
                                                                   "Retry the last take?", "Retry"))
        self.assertTrue(model.offer)
        self.assertEqual(model.drain, app.PASTE_HIDE)
        self.assertIn("new settings", model.tooltip)

    def test_without_a_pill_the_tray_is_the_offer(self):
        """`--no-pill`: there is no window to put the offer on, so it goes back to rest and says where to click."""
        host, calls = self.host()
        host._pill_visible = lambda: False
        notes = []
        host._notify = lambda body, timeout_ms=3000, **_kw: notes.append(body)
        self.assertFalse(self.app.DictateApp.show_retry_offer(host))
        self.assertIn(("settle", None), calls)
        self.assertTrue(any("Retry Last Take" in note for note in notes), notes)

    def test_no_offer_without_a_retryable_take(self):
        app = self.app
        host, _calls = self.host(can_retry=False)
        self.assertFalse(app.DictateApp.show_retry_offer(host))
        self.assertEqual(host.state, "wrong-password")
        host, _calls = self.host(state="listening")
        self.assertFalse(app.DictateApp.show_retry_offer(host))

    def test_retry_and_dismiss(self):
        app = self.app
        host, calls = self.host()
        app.DictateApp.show_retry_offer(host)
        app.DictateApp.retry_offer_now(host)
        self.assertIn(("retry", None), calls)
        self.assertFalse(host._retry_offer)
        host, calls = self.host()
        app.DictateApp.show_retry_offer(host)
        app.DictateApp.dismiss_retry_offer(host)
        self.assertTrue(host.collapsed, "the × left the offer pill on screen")
        self.assertEqual(host.state, "idle")

    def test_apply_config_offers_it(self):
        """`apply_config` is the one place an Apply reaches the app: it must raise the offer when the take qualifies."""
        offered = []
        host = SimpleNamespace(
            config=SimpleNamespace(app_url="http://127.0.0.1:8010", paste_portal="auto", exists=True),
            state="wrong-password", pill=None, paste=None, _paste_worker=None, engine=None,
            _refresh_tray=lambda: None,
            show_retry_offer=lambda: offered.append(True) or True,
            show_idle_bubble=lambda: False, hide_pill=lambda: None, _paste_rearm=lambda: None,
            _log=lambda _message: None)
        host.engine = SimpleNamespace(retry_offer=lambda config: True)
        self.app.DictateApp.apply_config(host, host.config)
        self.assertEqual(offered, [True], "Apply did not offer the retry")
        offered.clear()
        host.engine = SimpleNamespace(retry_offer=lambda config: False)
        self.app.DictateApp.apply_config(host, host.config)
        self.assertEqual(offered, [], "an offer was raised for a take that cannot be retried")

    def test_a_settled_offer_drops_the_flag(self):
        """The pill's dwell ends (or × is pressed): the app is at rest and no offer is left behind."""
        host, _calls = self.host()
        self.app.DictateApp.show_retry_offer(host)
        self.assertTrue(host._retry_offer)
        self.app.DictateApp._settle_result(host)
        self.assertEqual(host.state, "idle")
        self.assertFalse(host._retry_offer)

    def test_the_pill_actions_reach_the_app(self):
        """The × cancels and the offer's Retry retries (the widgets themselves are checked on Broadway)."""
        calls = []
        host = SimpleNamespace(cancel_take=lambda: calls.append("cancel"))
        self.app.DictateApp.pill_cancel(host)
        self.assertEqual(calls, ["cancel"])
        self.assertTrue(self.app.pill_model("listening", elapsed=3).cancel,
                        "a listening pill offers no ×")
        self.assertFalse(self.app.pill_model("transcribing").cancel)
        self.assertFalse(self.app.pill_model("done-pasted", text="x").cancel)
        self.assertTrue(self.app.retry_offer_pill().offer)
        self.assertFalse(self.app.pill_model("done-pasted", text="x").offer)

    def test_cancelling_a_take_that_already_ended_is_silent(self):
        """The × is drawn from the last frame: a take can end between the click and the handler."""
        notified, logged = [], []
        host = SimpleNamespace(state="done-pasted", engine=None,
                               _log=logged.append, _notify=lambda *a, **k: notified.append(a))
        self.app.DictateApp.cancel_take(host)
        self.assertEqual(notified, [], "a stale × raised a 'Nothing to cancel' popup")
        self.assertEqual(logged, ["nothing to cancel"])

# --------------------------------------------------------------------------- silence auto-stop
class SilenceTests(unittest.TestCase):
    """The auto-stop watch, driven by a hand-stepped clock: no audio and no GUI."""

    def test_never_fires_before_speech(self):
        tracker = core.SilenceTracker(threshold=0.01, seconds=2.5)
        for tick in range(1000):                       # 100 s of a silent room
            self.assertFalse(tracker.update(tick / 10.0, 0.0), tick)
        self.assertFalse(tracker.speech_started)

    def test_fires_after_the_configured_silence(self):
        tracker = core.SilenceTracker(threshold=0.01, seconds=2.5)
        self.assertFalse(tracker.update(0.0, 0.2))     # speech
        self.assertFalse(tracker.update(1.0, 0.0))     # the quiet starts here
        self.assertFalse(tracker.update(3.4, 0.0))     # 2.4 s: not yet
        self.assertTrue(tracker.update(3.5, 0.0))      # 2.5 s: stop
        self.assertTrue(tracker.speech_started)

    def test_a_new_word_restarts_the_wait(self):
        tracker = core.SilenceTracker(threshold=0.01, seconds=2.5)
        tracker.update(0.0, 0.3)
        tracker.update(1.0, 0.0)                       # the quiet starts at 1.0
        self.assertFalse(tracker.update(2.0, 0.4))     # speech again
        self.assertFalse(tracker.update(3.0, 0.0))     # the quiet restarts at 3.0
        self.assertFalse(tracker.update(5.4, 0.0))     # 2.4 s after the word: not yet
        self.assertTrue(tracker.update(5.5, 0.0))      # 2.5 s after it

    def test_fires_only_once(self):
        tracker = core.SilenceTracker(threshold=0.01, seconds=1.0)
        tracker.update(0.0, 0.5)                       # speech
        tracker.update(1.0, 0.0)                       # the quiet starts
        self.assertTrue(tracker.update(2.5, 0.0))      # 1.5 s
        self.assertFalse(tracker.update(9.0, 0.0))
        tracker.reset()
        self.assertFalse(tracker.fired)
        self.assertFalse(tracker.speech_started)

    def test_zero_seconds_never_fires(self):
        tracker = core.SilenceTracker(threshold=0.01, seconds=0)
        tracker.update(0.0, 0.5)
        self.assertFalse(tracker.update(99.0, 0.0))

    def test_quiet_elapsed_counts_up_to_the_stop(self):
        """45d: the pill shows `quiet N s` from the tracker's own clock, capped at SILENCE_SEC."""
        tracker = core.SilenceTracker(threshold=0.01, seconds=2.5)
        self.assertIsNone(tracker.quiet_elapsed(0.0))       # nothing heard yet: not counting
        tracker.update(0.0, 0.2)                            # speech
        self.assertIsNone(tracker.quiet_elapsed(0.5))       # still speech: not counting
        tracker.update(1.0, 0.0)                            # the quiet starts at 1.0
        self.assertEqual(tracker.quiet_elapsed(1.0), 0.0)
        self.assertAlmostEqual(tracker.quiet_elapsed(2.2), 1.2, places=3)
        self.assertEqual(tracker.quiet_elapsed(9.0), 2.5)   # never past the stop it causes
        tracker.update(2.0, 0.4)                            # a word restarts the wait
        self.assertIsNone(tracker.quiet_elapsed(2.5))
        tracker.reset()
        self.assertIsNone(tracker.quiet_elapsed(3.0))

    def test_a_level_at_the_threshold_is_speech(self):
        tracker = core.SilenceTracker(threshold=0.05, seconds=1.0)
        self.assertFalse(tracker.update(0.0, 0.049))   # below: still nothing heard
        self.assertFalse(tracker.speech_started)
        tracker.update(1.0, 0.05)                      # exactly at the threshold: speech
        self.assertTrue(tracker.speech_started)
        self.assertFalse(tracker.update(2.0, 0.0))     # the quiet starts
        self.assertFalse(tracker.update(2.9, 0.0))     # 0.9 s
        self.assertTrue(tracker.update(3.0, 0.0))      # 1.0 s


# --------------------------------------------------------------------------- takes
class EngineTests(SandboxCase):
    def run_take(self, config, *, mode="dictate", clipboard=None, limit=False):
        engine = core.TakeEngine(config, mode=mode, clipboard=clipboard,
                                 logger=lambda msg, **_kw: core.log(msg))
        started = engine.start()
        self.assertIsNone(started, started)
        result = engine.finish(limit=limit)
        if result.outcome == "text":
            result = engine.deliver(result)
        return engine, result

    def test_listening_to_done(self):
        with core.FakeApp() as fake:
            config = self.make_config(fake.url, password="s3cret")
            engine, result = self.run_take(config)
            self.assertEqual(engine.history,
                             ["listening", "transcribing", "typing", "done-typed"])
            self.assertEqual(result.outcome, "done-typed")
            self.assertEqual(result.exit_code, core.EXIT_OK)
            self.assertEqual(self.read(self.box.typed), "hello from dictation")
            request = fake.last_request
            self.assertEqual(request["headers"].get("authorization"), "Bearer s3cret")
            body = request["body"]
            self.assertIn(b'name="model"', body)
            self.assertIn(b"large-v3-turbo", body)
            self.assertIn(b'name="response_format"', body)
            self.assertIn(b'name="prompt"', body)
            self.assertIn(b"Zubeida", body)
            self.assertFalse(os.path.exists(os.path.join(core.runtime_dir(), "rec.wav")))

    def test_translate_posts_to_translations(self):
        with core.FakeApp() as fake:
            config = self.make_config(fake.url, language="ar")
            engine, result = self.run_take(config, mode="translate")
            self.assertEqual(result.outcome, "done-typed")
            self.assertEqual([r["path"] for r in fake.requests if r["method"] == "POST"],
                             ["/v1/audio/translations"])
            self.assertIn(b'name="language"', fake.last_request["body"])
            self.assertIn(b"ar", fake.last_request["body"])

    def test_english_target_never_calls_the_text_model(self):
        with core.FakeApp() as fake:
            config = self.make_config(fake.url, translate_target="en")
            self.run_take(config, mode="translate")
            posts = [r["path"] for r in fake.requests if r["method"] == "POST"]
            self.assertEqual(posts, ["/v1/audio/translations"])

    def test_arabic_target_transcribes_then_translates(self):
        with core.FakeApp() as fake:
            fake.translated = "مرحبا من الاختبار"
            config = self.make_config(fake.url, translate_target="ar", language="auto")
            engine, result = self.run_take(config, mode="translate")
            self.assertEqual(result.outcome, "done-typed")
            posts = [r for r in fake.requests if r["method"] == "POST"]
            self.assertEqual([r["path"] for r in posts],
                             ["/v1/audio/transcriptions", "/v1/text/translate"])
            payload = json.loads(posts[-1]["body"].decode("utf-8", "replace"))
            self.assertEqual(payload, {"text": "hello from dictation", "target": "ar",
                                       "source": None})
            self.assertIn(b'name="prompt"', posts[0]["body"])
            self.assertIn(b"Zubeida", posts[0]["body"])
            self.assertEqual(self.read(self.box.typed), "مرحبا من الاختبار")

    def test_arabic_target_sends_a_fixed_language_as_source(self):
        with core.FakeApp() as fake:
            config = self.make_config(fake.url, translate_target="ar", language="en")
            self.run_take(config, mode="translate")
            translate = [r for r in fake.requests if r["path"] == "/v1/text/translate"][-1]
            payload = json.loads(translate["body"].decode("utf-8", "replace"))
            self.assertEqual(payload["source"], "en")

    def test_translate_409_keeps_the_transcript_and_retry_does_not_record(self):
        with core.FakeApp() as fake:
            fake.translate_code = 409
            fake.translate_payload = {
                "error": "No text model is configured — pick one in System → Text model",
                "detail": "no text model",
            }
            config = self.make_config(fake.url, translate_target="ar")
            engine, result = self.run_take(config, mode="translate")
            self.assertEqual(result.outcome, "translate-failed")
            self.assertEqual(result.exit_code, core.EXIT_APP)
            self.assertEqual(result.transcript, "hello from dictation")
            self.assertIn("Couldn't translate — No text model is configured", result.message)
            self.assertEqual(self.read(self.box.typed), "")
            self.assertFalse(os.path.exists(core.failed_wav_path()))
            posts = [r["path"] for r in fake.requests if r["method"] == "POST"]
            self.assertEqual(posts, ["/v1/audio/transcriptions", "/v1/text/translate"])

            fake.translate_code = 200
            fake.translated = "مرحبا"
            retried = engine.retry_translate()
            self.assertIsNotNone(retried)
            delivered = engine.deliver(retried)
            self.assertEqual(delivered.outcome, "done-typed")
            self.assertEqual(self.read(self.box.typed), "مرحبا")
            posts = [r["path"] for r in fake.requests if r["method"] == "POST"]
            self.assertEqual(posts.count("/v1/audio/transcriptions"), 1)   # never re-recorded
            self.assertEqual(posts.count("/v1/text/translate"), 2)

    def test_retry_after_a_transcription_failure_uses_the_translate_path(self):
        with core.FakeApp() as fake:
            fake.code = 401                      # the audio itself was rejected first
            fake.translated = "مرحبا"
            config = self.make_config(fake.url, translate_target="ar")
            engine, result = self.run_take(config, mode="translate")
            self.assertEqual(result.outcome, "wrong-password")
            self.assertTrue(os.path.exists(core.failed_wav_path()))
            fake.code = 200
            retried = engine.retry("translate")
            self.assertIsNotNone(retried)
            self.assertEqual(retried.outcome, "text")
            self.assertEqual(engine.deliver(retried).outcome, "done-typed")
            self.assertEqual(self.read(self.box.typed), "مرحبا")
            self.assertFalse(os.path.exists(core.failed_wav_path()))
            paths = [r["path"] for r in fake.requests if r["method"] == "POST"]
            self.assertEqual(paths.count("/v1/audio/translations"), 0)
            self.assertEqual(paths.count("/v1/audio/transcriptions"), 2)
            self.assertEqual(paths.count("/v1/text/translate"), 1)

    def test_translate_502_uses_the_server_reason_once(self):
        with core.FakeApp() as fake:
            fake.translate_code = 502
            fake.translate_payload = {"error": "Couldn't translate — the text model is busy",
                                      "detail": "timeout"}
            config = self.make_config(fake.url, translate_target="ar")
            engine, result = self.run_take(config, mode="translate")
            self.assertEqual(result.outcome, "translate-failed")
            self.assertEqual(result.exit_code, core.EXIT_APP)
            self.assertEqual(result.message, "Couldn't translate — the text model is busy")
            posts = [r["path"] for r in fake.requests if r["method"] == "POST"]
            self.assertEqual(posts.count("/v1/text/translate"), 1)         # no automatic retry
            self.assertEqual(self.read(self.box.typed), "")

    def test_translate_refused_says_the_app_did_not_answer(self):
        with core.FakeApp() as fake:
            fake.translate_drop = True
            config = self.make_config(fake.url, translate_target="ar")
            engine, result = self.run_take(config, mode="translate")
            self.assertEqual(result.outcome, "translate-failed")
            self.assertEqual(result.message, "Couldn't translate — the app didn't answer")
            self.assertEqual(self.read(self.box.typed), "")

    def test_translate_422_uses_the_server_error(self):
        with core.FakeApp() as fake:
            fake.translate_code = 422
            fake.translate_payload = {"error": "target: unsupported language"}
            config = self.make_config(fake.url, translate_target="ar")
            engine, result = self.run_take(config, mode="translate")
            self.assertEqual(result.outcome, "translate-failed")
            self.assertEqual(result.message, "Couldn't translate — target: unsupported language")

    def test_translate_error_copy_never_doubles_the_prefix(self):
        self.assertEqual(core.translate_error_message("the app didn't answer"),
                         "Couldn't translate — the app didn't answer")
        self.assertEqual(core.translate_error_message("Couldn't translate — busy"),
                         "Couldn't translate — busy")
        self.assertEqual(core.translate_error_message(""), "Couldn't translate — the app didn't answer")

    def test_auto_language_is_omitted(self):
        with core.FakeApp() as fake:
            config = self.make_config(fake.url)
            self.run_take(config)
            self.assertNotIn(b'name="language"', fake.last_request["body"])

    def test_wrong_password_maps_to_exit_3(self):
        with core.FakeApp() as fake:
            fake.code = 401
            config = self.make_config(fake.url, password="bad")
            engine, result = self.run_take(config)
            self.assertEqual(result.outcome, "wrong-password")
            self.assertEqual(result.exit_code, core.EXIT_APP)
            self.assertIn("PASSWORD", result.message)
            self.assertTrue(os.path.exists(core.failed_wav_path()))
            self.assertEqual(self.read(self.box.typed), "")

    def test_unreachable_maps_to_exit_3(self):
        config = self.make_config(core.closed_port_url())
        engine, result = self.run_take(config)
        self.assertEqual(result.outcome, "app-unreachable")
        self.assertEqual(result.exit_code, core.EXIT_APP)
        self.assertIn("cannot reach the app", result.message)
        self.assertEqual(self.read(self.box.typed), "")

    def test_empty_reply_maps_to_nothing_heard_exit_4(self):
        with core.FakeApp(text="   ") as fake:
            config = self.make_config(fake.url)
            engine, result = self.run_take(config)
            self.assertEqual(result.outcome, "nothing-heard")
            self.assertEqual(result.exit_code, core.EXIT_NOTHING)
            self.assertEqual(self.read(self.box.typed), "")

    def test_missing_text_field_is_an_http_error(self):
        with core.FakeApp(payload={"unexpected": True}) as fake:
            config = self.make_config(fake.url)
            engine, result = self.run_take(config)
            self.assertEqual(result.outcome, "http-error")
            self.assertEqual(result.exit_code, core.EXIT_APP)
            self.assertIn("no text", result.message)

    def test_worker_offline_is_named(self):
        with core.FakeApp(code=503, payload={"error": {"message": "worker offline"}}) as fake:
            config = self.make_config(fake.url)
            engine, result = self.run_take(config)
            self.assertEqual(result.outcome, "worker-offline")
            self.assertEqual(result.exit_code, core.EXIT_APP)
            self.assertIn("no transcription worker online", result.message)

    def test_translate_without_endpoint_is_explained(self):
        with core.FakeApp(code=405, payload={"error": {"message": "Method Not Allowed"}}) as fake:
            config = self.make_config(fake.url)
            engine, result = self.run_take(config, mode="translate")
            self.assertEqual(result.outcome, "no-translate")
            self.assertIn("/v1/audio/translations", result.message)

    def test_max_seconds_limit(self):
        with core.FakeApp() as fake:
            config = self.make_config(fake.url, max_seconds=1)
            engine = core.TakeEngine(config, logger=lambda msg, **_kw: core.log(msg))
            self.assertIsNone(engine.start())
            time.sleep(1.1)
            self.assertTrue(engine.limit_hit())
            result = engine.deliver(engine.finish(limit=True))
            self.assertIn("limit-reached", engine.history)
            self.assertEqual(result.outcome, "done-typed")

    def test_too_short_take_is_rejected_before_posting(self):
        bindir = os.path.join(self.box.root, "bin-short")
        os.makedirs(bindir, exist_ok=True)
        stub = os.path.join(bindir, "pw-record")
        with open(stub, "w", encoding="utf-8") as f:
            f.write(core._STUB_SHORT_RECORD)
        os.chmod(stub, 0o755)
        self.prepend_path(bindir)
        with core.FakeApp() as fake:
            config = self.make_config(fake.url)
            engine = core.TakeEngine(config, logger=lambda msg, **_kw: core.log(msg))
            self.assertIsNone(engine.start())
            result = engine.finish()
            self.assertEqual(result.outcome, "nothing-heard")
            self.assertEqual(result.exit_code, core.EXIT_NOTHING)
            self.assertEqual([r for r in fake.requests if r["method"] == "POST"], [])

    def test_missing_recorder_is_exit_1(self):
        os.environ["PATH"] = os.path.join(self.box.root, "empty-bin")
        os.makedirs(os.environ["PATH"], exist_ok=True)
        config = self.make_config("http://127.0.0.1:8010")
        engine = core.TakeEngine(config, logger=lambda msg, **_kw: core.log(msg))
        result = engine.start()
        self.assertEqual(result.outcome, "config-error")
        self.assertEqual(result.exit_code, core.EXIT_USAGE)
        self.assertIn("pw-record", result.message)

    def test_clipboard_fallback_when_wtype_fails(self):
        bindir = os.path.join(self.box.root, "bin-nowtype")
        os.makedirs(bindir, exist_ok=True)
        stub = os.path.join(bindir, "wtype")
        with open(stub, "w", encoding="utf-8") as f:
            f.write("#!/bin/sh\nexit 1\n")
        os.chmod(stub, 0o755)
        self.prepend_path(bindir)
        copied = []
        with core.FakeApp() as fake:
            config = self.make_config(fake.url)
            engine, result = self.run_take(config, clipboard=lambda text: copied.append(text) or True)
            self.assertEqual(result.outcome, "done-copied")
            self.assertEqual(result.typed_via, "copied")
            self.assertEqual(copied, ["hello from dictation"])
            self.assertIn("Copied", self.read(self.box.notify))
            self.assertEqual(self.read(self.box.typed), "")

    def test_failed_take_is_kept_and_retry_resends_it(self):
        with core.FakeApp() as fake:
            fake.code = 401
            config = self.make_config(fake.url)
            engine, result = self.run_take(config)
            self.assertEqual(result.outcome, "wrong-password")
            kept = core.failed_wav_path()
            self.assertTrue(os.path.exists(kept))
            fake.code = 200
            retried = engine.retry("dictate")
            self.assertIsNotNone(retried)
            delivered = engine.deliver(retried)
            self.assertEqual(delivered.outcome, "done-typed")
            self.assertEqual(self.read(self.box.typed), "hello from dictation")
            self.assertFalse(os.path.exists(kept))

    def test_retry_without_a_saved_take_returns_none(self):
        config = self.make_config("http://127.0.0.1:8010")
        engine = core.TakeEngine(config, logger=lambda msg, **_kw: core.log(msg))
        self.assertIsNone(engine.retry())

    def test_busy_lock_is_benign(self):
        config = self.make_config("http://127.0.0.1:8010")
        lock = core.TakeLock(logger=lambda msg, **_kw: None)
        self.assertTrue(lock.acquire())
        try:
            engine = core.TakeEngine(config, logger=lambda msg, **_kw: core.log(msg))
            result = engine.start()
            self.assertEqual(result.outcome, "busy")
            self.assertEqual(result.exit_code, core.EXIT_OK)
            self.assertEqual(engine.history, ["busy"])
            self.assertIn("Already running", self.read(self.box.notify))
        finally:
            lock.release()

    def test_stale_lock_is_broken(self):
        os.makedirs(os.path.dirname(core.runtime_dir()), exist_ok=True)
        os.makedirs(os.path.join(core.runtime_dir(), "lock"), exist_ok=True)
        with open(os.path.join(core.runtime_dir(), "lock", "pid"), "w") as f:
            f.write("999999\n")
        with core.FakeApp() as fake:
            config = self.make_config(fake.url)
            engine, result = self.run_take(config)
            self.assertEqual(result.outcome, "done-typed")

    def test_log_never_holds_the_transcript_or_password(self):
        with core.FakeApp() as fake:
            config = self.make_config(fake.url, password="topsecret")
            self.run_take(config)
        log_text = self.read(core.log_path())
        self.assertIn("POST /v1/audio/transcriptions", log_text)
        self.assertNotIn("hello from dictation", log_text)
        self.assertNotIn("topsecret", log_text)

    def test_exit_code_mapping_is_complete(self):
        with core.FakeApp() as fake:
            config = self.make_config(fake.url)
            self.assertEqual(self.run_take(config)[1].exit_code, core.EXIT_OK)
            fake.text = ""
            self.assertEqual(self.run_take(config)[1].exit_code, core.EXIT_NOTHING)
            fake.text = "hi"
            fake.code = 401
            self.assertEqual(self.run_take(config)[1].exit_code, core.EXIT_APP)
            fake.code, fake.text = 200, "hi"
            os.environ["PATH"] = os.path.join(self.box.root, "empty-bin")
            os.makedirs(os.environ["PATH"], exist_ok=True)
            missing = core.TakeEngine(config, logger=lambda msg, **_kw: None).start()
            self.assertEqual(missing.exit_code, core.EXIT_USAGE)

    def test_vocabulary_off_sends_no_prompt(self):
        with core.FakeApp(vocabulary={"on": False, "terms": [{"term": "Zubeida"}]}) as fake:
            config = self.make_config(fake.url)
            self.run_take(config)
            self.assertNotIn(b'name="prompt"', fake.last_request["body"])

    def test_vocabulary_failure_still_transcribes(self):
        with core.FakeApp() as fake:
            fake.vocab_code = 500
            config = self.make_config(fake.url)
            self.run_take(config)
            self.assertEqual(self.read(self.box.typed), "hello from dictation")
            self.assertNotIn(b'name="prompt"', fake.last_request["body"])


# --------------------------------------------------------------------------- typing fallback
_XDOTOOL_STUB = """#!/bin/sh
D="$(dirname "$0")/.."
printf '%s\\n' "$*" >> "$D/xdotool.txt"
if [ "$1" = "type" ] && [ -n "$XDOTOOL_TYPE_FAILS" ]; then
  echo "fake xdotool: cannot type" >&2
  exit 1
fi
if [ "$1" = "key" ] && [ -n "$XDOTOOL_KEY_FAILS" ]; then
  echo "fake xdotool: cannot press the key" >&2
  exit 1
fi
exit 0
"""

# KWin has no zwp_virtual_keyboard_v1, so wtype always answers exactly like this (owner's log).
_WTYPE_NO_PROTOCOL = """#!/bin/sh
echo "Compositor does not support the virtual keyboard protocol" >&2
exit 1
"""

_WL_COPY_FAILS = """#!/bin/sh
echo "fake wl-copy: no compositor" >&2
exit 1
"""


class TypingTests(SandboxCase):
    """Typing on KDE Wayland: wtype fails, xdotool reaches an XWayland window, else the clipboard."""

    def stub(self, name: str, body: str) -> None:
        directory = os.path.join(self.box.root, "bin-" + name)
        os.makedirs(directory, exist_ok=True)
        path = os.path.join(directory, name)
        with open(path, "w", encoding="utf-8") as f:
            f.write(body)
        os.chmod(path, 0o755)
        self.prepend_path(directory)

    def failing_wtype(self) -> None:
        self.stub("wtype", _WTYPE_NO_PROTOCOL)

    def fake_xdotool(self) -> None:
        self.stub("xdotool", _XDOTOOL_STUB)

    def xdotool_calls(self) -> list[str]:
        try:
            return self.read(os.path.join(self.box.root, "xdotool.txt")).splitlines()
        except FileNotFoundError:
            return []

    def test_wtype_failure_types_with_xdotool(self):
        """The owner's live case: wtype says "no virtual keyboard protocol"; xdotool types it."""
        self.failing_wtype()
        self.fake_xdotool()
        os.environ["DISPLAY"] = ":99"
        copied = []
        self.assertEqual(core.type_text("hello from dictation",
                                        clipboard=lambda text: copied.append(text) or True),
                         "typed")
        self.assertEqual(self.xdotool_calls(),
                         ["type --clearmodifiers --delay 1 -- hello from dictation"])
        self.assertEqual(copied, [])                 # typed, so the clipboard is untouched
        log_text = self.read(core.log_path())
        self.assertIn("Compositor does not support the virtual keyboard protocol", log_text)
        self.assertIn("typed via xdotool", log_text)
        self.assertNotIn("hello from dictation", log_text)   # never the text

    def test_non_ascii_skips_xdotool_type_but_tries_paste(self):
        """xdotool types keysyms: Arabic would be mangled, so it goes to the clipboard + Ctrl+V."""
        self.failing_wtype()
        self.fake_xdotool()
        os.environ["DISPLAY"] = ":99"
        copied = []
        self.assertEqual(core.type_text("مرحبا من الاختبار",
                                        clipboard=lambda text: copied.append(text) or True),
                         "pasted")
        self.assertEqual(copied, ["مرحبا من الاختبار"])
        self.assertEqual(self.xdotool_calls(), ["key --clearmodifiers ctrl+v"])
        self.assertIn("not Latin", self.read(core.log_path()))

    def test_failed_paste_keeps_the_copy_fallback(self):
        self.failing_wtype()
        self.fake_xdotool()
        os.environ["DISPLAY"] = ":99"
        os.environ["XDOTOOL_KEY_FAILS"] = "1"
        self.addCleanup(os.environ.pop, "XDOTOOL_KEY_FAILS", None)
        copied = []
        self.assertEqual(core.type_text("مرحبا",
                                        clipboard=lambda text: copied.append(text) or True),
                         "copied")
        self.assertEqual(copied, ["مرحبا"])
        self.assertEqual(self.xdotool_calls(), ["key --clearmodifiers ctrl+v"])
        log_text = self.read(core.log_path())
        self.assertIn("ctrl+v failed", log_text)
        self.assertIn("cannot press the key", log_text)

    def test_xdotool_type_failure_still_pastes(self):
        self.failing_wtype()
        self.fake_xdotool()
        os.environ["DISPLAY"] = ":99"
        os.environ["XDOTOOL_TYPE_FAILS"] = "1"
        self.addCleanup(os.environ.pop, "XDOTOOL_TYPE_FAILS", None)
        self.assertEqual(core.type_text("hello", clipboard=lambda text: True), "pasted")
        self.assertEqual(self.xdotool_calls(),
                         ["type --clearmodifiers --delay 1 -- hello",
                          "key --clearmodifiers ctrl+v"])
        self.assertIn("xdotool type failed", self.read(core.log_path()))

    def test_without_a_display_only_the_clipboard_is_used(self):
        """No DISPLAY: a native Wayland target, where xdotool must not even be tried."""
        self.failing_wtype()
        self.fake_xdotool()
        os.environ.pop("DISPLAY", None)
        copied = []
        self.assertEqual(core.type_text("hello",
                                        clipboard=lambda text: copied.append(text) or True),
                         "copied")
        self.assertEqual(copied, ["hello"])
        self.assertEqual(self.xdotool_calls(), [])
        self.assertIn("copied via the clipboard (Gtk)", self.read(core.log_path()))

    def test_wl_copy_when_the_gtk_clipboard_fails(self):
        self.failing_wtype()
        self.stub("wl-copy", """#!/bin/sh
D="$(dirname "$0")/.."
cat > "$D/wl-copy.txt"
""")
        os.environ.pop("DISPLAY", None)
        self.assertEqual(core.type_text("hello", clipboard=lambda text: False), "copied")
        self.assertEqual(self.read(os.path.join(self.box.root, "wl-copy.txt")), "hello")

    def test_nothing_available_returns_none(self):
        self.failing_wtype()
        self.stub("wl-copy", _WL_COPY_FAILS)
        self.fake_xdotool()
        os.environ.pop("DISPLAY", None)
        self.assertIsNone(core.type_text("hello"))
        self.assertIsNone(core.type_text(""))
        self.assertEqual(self.xdotool_calls(), [])

    def test_engine_reports_done_pasted(self):
        self.failing_wtype()
        self.fake_xdotool()
        os.environ["DISPLAY"] = ":99"
        with core.FakeApp() as fake:
            fake.text = "مرحبا من الاختبار"       # not ASCII: xdotool can't type it, so it pastes
            config = self.make_config(fake.url)
            engine = core.TakeEngine(config, clipboard=lambda text: True,
                                     logger=lambda msg, **_kw: core.log(msg))
            self.assertIsNone(engine.start())
            result = engine.deliver(engine.finish())
        self.assertEqual(result.outcome, "done-pasted")
        self.assertEqual(result.typed_via, "pasted")
        self.assertEqual(result.exit_code, core.EXIT_OK)
        self.assertEqual(engine.history[-1], "done-pasted")
        self.assertEqual(self.read(self.box.typed), "")   # xdotool, not wtype, put the text in
        self.assertEqual(self.xdotool_calls(), ["key --clearmodifiers ctrl+v"])

    def test_is_latin_text(self):
        self.assertTrue(core.is_latin_text("hello, world 123"))
        self.assertFalse(core.is_latin_text("مرحبا"))
        self.assertFalse(core.is_latin_text("日本語"))
        self.assertFalse(core.is_latin_text("café"))      # Latin, but still not ASCII


def hold_extras() -> dict:
    """P8.1 items 3–4: in Hold mode the listener also owns the new actions' default chords (Meta+Alt+E, …)."""
    return {name: core.parse_chord(text) for name, text in core.ACTION_DEFAULTS.items()}


# --------------------------------------------------------------------------- app module
def load_app_module():
    loader = importlib.machinery.SourceFileLoader("whisper_dictate_app", APP_FILE)
    spec = importlib.util.spec_from_loader("whisper_dictate_app", loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


_APP_MODULE = None


def app_module():
    """The loaded app module, shared: the fakes below call its real `pill_lost` predicate.

    `load_app_module()` is a fresh exec of the app file, so it is loaded once here and reused; the
    fakes only need its pure helpers, never a GTK display.
    """
    global _APP_MODULE
    if _APP_MODULE is None:
        _APP_MODULE = load_app_module()
    return _APP_MODULE


class HoldHost:
    """The DictateApp attributes bubble_pressed/bubble_released touch, with no GTK at all."""

    def __init__(self, state: str = "idle", start_state: str = "listening"):
        self.state = state
        self.start_state = start_state
        self.started = []
        self.stopped = 0
        self._hold = False

    def _take_mode(self) -> str:
        return "dictate"

    def _drop_retry_cleanup(self):           # GS-6: no Retry clean-up runs in these hosts
        pass

    def start_take(self, mode: str = "dictate"):
        self.started.append(mode)
        self.state = self.start_state

    def stop_take(self):
        self.stopped += 1
        self.state = "transcribing"


class FakePill:
    """Records what the app asked the window for: bubble, pill, or really hidden.

    It mirrors the real window's health API: `show_*_mode` maps a hidden window but, like GTK, does
    not remap a window that is still visible (a WM unmap), which is what `lost()` and `reassert()`
    are for. `lost()` calls the app's own predicate, so a regression in it fails these tests too.
    """

    def __init__(self):
        self.mode = None
        self.mapped = False
        self.ever_mapped = False
        self.screen_gone = False        # the WM unmapped it: still visible, nothing on screen
        self.off = False
        self.placements = 0
        self.reasserts = 0
        self.rendered = []

    def _show(self, mode):
        was_visible = self.get_visible()
        self.mode = mode
        if not was_visible:
            self.mapped = True
            self.ever_mapped = True

    def show_bubble_mode(self):
        self._show("bubble")

    def show_pill_mode(self):
        self._show("pill")

    def hide(self):
        self.mode = "hidden"
        self.mapped = False
        self.screen_gone = False

    def reset_hover(self):
        """W4: the real window drops its hover state when it goes away; this records that it was asked."""
        self.hover_resets = getattr(self, "hover_resets", 0) + 1

    def get_visible(self):
        return self.mode not in (None, "hidden")

    def get_mapped(self):
        return self.mapped

    def lost(self):
        return app_module().pill_lost(self.get_visible(), self.mapped, self.ever_mapped,
                                      self.screen_gone)

    def off_screen(self):
        return self.off

    def place(self):
        self.placements += 1
        self.off = False

    def reassert(self):
        self.reasserts += 1
        if self.mode in (None, "hidden"):
            self.mode = "bubble"
        self.mapped = True
        self.ever_mapped = True
        self.screen_gone = False

    def render(self, model):
        self.rendered.append(model)

    def set_levels(self, levels):
        self.levels = levels

    def set_timer(self, text):
        self.timer = text

    def set_drain_fraction(self, fraction):
        self.drain = fraction


class FakeEngine:
    """A take engine as the 100 ms ticker sees it: the limit poll, the elapsed time and the WAV tail."""

    def __init__(self, limit: bool = False, elapsed: float = 3.4):
        self.limit = limit
        self._elapsed = elapsed
        self.wav_path = "/nonexistent/take.wav"       # wav_meter treats a missing file as silence
        self.limit_polls = 0
        self.state = "transcribing"                    # the engine's own state (GS-6: never cleaning here)

    def limit_hit(self) -> bool:
        self.limit_polls += 1
        return self.limit

    def elapsed(self) -> float:
        return self._elapsed


class FakeSilence:
    """Stands in for core.SilenceTracker (which has its own tests): fires on the first feed."""

    def __init__(self, fires: bool = True, quiet: float | None = None):
        self.fires = fires
        self.feeds = 0
        self.quiet = quiet                    # what quiet_elapsed reports (None = not counting)

    def update(self, now: float, rms: float) -> bool:
        self.feeds += 1
        return self.fires

    def quiet_elapsed(self, now: float) -> float | None:
        return self.quiet


class FakeWindow:
    """The PillWindow calls a tick makes: visibility, levels, timer, drain, pointer state."""

    def __init__(self, visible: bool = True, held=None):
        self.visible = visible
        self.mapped = visible
        self.ever_mapped = visible
        self.screen_gone = False        # the WM unmapped it: still visible, nothing on screen
        self.held = held
        self.levels = None
        self.timer = None
        self.line2 = None
        self.drain = None
        self.off = False
        self.placements = 0
        self.reasserts = 0

    def get_visible(self):
        return self.visible

    def get_mapped(self):
        return self.mapped

    def lost(self):
        return app_module().pill_lost(self.visible, self.mapped, self.ever_mapped,
                                      self.screen_gone)

    def off_screen(self):
        return self.off

    def place(self):
        self.placements += 1
        self.off = False

    def reassert(self):
        self.reasserts += 1
        self.visible = self.mapped = self.ever_mapped = True
        self.screen_gone = False

    def render(self, model):
        pass

    def show_pill_mode(self):
        self.visible = self.mapped = self.ever_mapped = True
        self.screen_gone = False

    def show_bubble_mode(self):
        self.visible = self.mapped = self.ever_mapped = True
        self.screen_gone = False

    def hide(self):
        self.visible = self.mapped = False
        self.screen_gone = False

    def pointer_held(self):
        return self.held

    def set_levels(self, levels):
        self.levels = levels

    def set_timer(self, text):
        self.timer = text

    def set_line2(self, text):
        self.line2 = text

    def set_drain_fraction(self, fraction):
        self.drain = fraction


class StuckWindow(FakeWindow):
    """A window no repair can bring back (a compositor that keeps unmapping it).

    `show_*_mode` and `reassert` deliberately leave it lost: that is the case the repair backoff is
    for, and the case that used to log twice per 100 ms tick.
    """

    def reassert(self):
        self.reasserts += 1

    def show_pill_mode(self):
        pass

    def show_bubble_mode(self):
        pass


def tick_host(app, pill=None, engine=None, silence=None, state: str = "listening"):
    """A DictateApp stand-in for the ticker: the real _tick/_on_limit/_on_auto_stop, fakes elsewhere."""
    host = SimpleNamespace(
        pill=pill, no_pill=pill is None, state=state, engine=engine,
        config=core.Config(app_url="http://127.0.0.1:8010", max_seconds=300, silence_sec=2.5),
        _hold=False, _silence=silence, _ticker=0xBEEF, _idle_watch=None, _pill_born_at=0.0,
        _repair_at=0.0, _quitting=False, _hide_at=0.0, _hide_total=0.0,
        _paused=False, _pinned=False, _auto_stopped=False,
        _transcribe_started=time.monotonic(), _last_tray_second=-1, _last_transcribe_second=-1,
        stops=[], notes=[], tray=[])
    host._tick = lambda: app.DictateApp._tick(host)
    host._start_ticker = lambda: app.DictateApp._start_ticker(host)
    host._stop_ticker = lambda: setattr(host, "_ticker", None)
    host._ensure_pill = lambda: app.DictateApp._ensure_pill(host)
    host._keep_pill = lambda **kw: app.DictateApp._keep_pill(host, **kw)
    host._repair_pill = lambda **kw: app.DictateApp._repair_pill(host, **kw)
    host._show_pill = lambda: app.DictateApp._show_pill(host)
    host._stop_idle_watch = lambda: setattr(host, "_idle_watch", None)
    host._pill_visible = lambda: app.DictateApp._pill_visible(host)
    host._on_limit = lambda: app.DictateApp._on_limit(host)
    host._on_auto_stop = lambda: app.DictateApp._on_auto_stop(host)
    host._refresh_tray = lambda: host.tray.append(host.state)
    host._refresh_pill = lambda: None
    host._paste_rearm = lambda: None
    host.pill_model = lambda **kw: app.PillModel("00:03", "Dictate", "Stop", bars=True)
    host._log = lambda message, **_kw: host.notes.append(message)
    host._notify = lambda message, *_args, **_kw: host.notes.append(message)

    def stop_take(limit: bool = False):
        host.stops.append(limit)
        host.state = "limit-reached" if limit else "transcribing"

    host.stop_take = stop_take
    return host


def bubble_host(app, show_mic_bubble: bool = True, no_pill: bool = False, state: str = "idle"):
    """A DictateApp stand-in for the bubble decisions: the real helpers, a fake pill window."""
    pill = FakePill()
    host = SimpleNamespace(pill=pill, no_pill=no_pill, state=state, engine=None,
                           _ticker=None, _idle_watch=None, _pill_born_at=0.0, _repair_at=0.0,
                           _quitting=False,
                           _hide_at=0.0, _hide_total=0.0, _pinned=False, notes=[],
                           config=core.Config(app_url="http://127.0.0.1:8010",
                                              show_mic_bubble=show_mic_bubble))
    host._bubble_enabled = app.DictateApp._bubble_enabled
    host.log = host._log = lambda message, **_kw: host.notes.append(message)
    host.bubble_wanted = lambda: app.DictateApp.bubble_wanted(host)
    host._ensure_pill = lambda: app.DictateApp._ensure_pill(host)
    host._keep_pill = lambda **kw: app.DictateApp._keep_pill(host, **kw)
    host._repair_pill = lambda **kw: app.DictateApp._repair_pill(host, **kw)
    host._show_pill = lambda: app.DictateApp._show_pill(host)
    host._pill_visible = lambda: app.DictateApp._pill_visible(host)
    host._restore_pill = lambda: app.DictateApp._restore_pill(host)
    host._arm_hide = lambda seconds: setattr(host, "_hide_at", seconds)
    host._collapse_to_bubble = lambda: app.DictateApp._collapse_to_bubble(host)
    host._settle_result = lambda: app.DictateApp._settle_result(host)
    host._paste_rearm = lambda: None
    host._watch_pill = lambda: app.DictateApp._watch_pill(host)
    host._start_ticker = lambda: setattr(host, "_ticker", 1)
    host._stop_ticker = lambda: setattr(host, "_ticker", None)
    host._start_idle_watch = lambda: setattr(host, "_idle_watch", 1)
    host._stop_idle_watch = lambda: setattr(host, "_idle_watch", None)
    host.hide_pill = lambda: app.DictateApp.hide_pill(host)
    host._refresh_tray = lambda: None
    host.pill_model = lambda **kw: app.PillModel("00:00", "Dictate", "Stop", bars=True)
    host.show_idle_bubble = lambda: app.DictateApp.show_idle_bubble(host)
    host.collapse_pill = lambda: app.DictateApp.collapse_pill(host)
    return host, pill


class AppModuleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            import gi                                    # noqa: F401
        except ImportError:
            raise unittest.SkipTest("PyGObject is not installed — the GUI helpers need GTK3")
        try:
            cls.app = load_app_module()
        except SystemExit as exc:                        # a missing dictate_core / GTK
            raise unittest.SkipTest(f"the app module could not load (exit {exc.code})")

    def test_parse_args(self):
        app = self.app
        args = app.parse_args(["--toggle", "--no-pill"])
        self.assertEqual(args.verbs, ["toggle"])
        self.assertTrue(args.no_pill)
        self.assertEqual(app.parse_args(["--translate"]).verbs, ["translate"])
        self.assertEqual(app.parse_args(["--translate", "--toggle"]).verbs,
                         ["translate", "toggle"])
        self.assertEqual(app.parse_args(["--nonsense"]).unknown, ["--nonsense"])
        self.assertTrue(app.parse_args(["-h"]).help)
        spike = app.parse_args(["--portal-test", "--restore", "--no-paste"])
        self.assertTrue(spike.portal_test)
        self.assertTrue(spike.restore)
        self.assertTrue(spike.no_paste)
        self.assertFalse(spike.no_pill)
        self.assertEqual(spike.unknown, [])

    def test_restore_alone_is_a_usage_error(self):
        """`--restore` belongs to the spike; it must not silently start the app."""
        self.assertEqual(self.app.main(["whisper-dictate", "--restore"]), core.EXIT_USAGE)

    def test_no_paste_alone_is_a_usage_error(self):
        self.assertEqual(self.app.main(["whisper-dictate", "--no-paste"]), core.EXIT_USAGE)

    def test_pill_copy_states(self):
        app = self.app
        listening = app.pill_model("listening", elapsed=12, mode="dictate", language="ar")
        self.assertEqual((listening.line1, listening.line2), ("00:12", "Dictate · Arabic"))
        translate = app.pill_model("listening", elapsed=5, mode="translate")
        self.assertEqual(translate.line2, "Translate → English")
        self.assertEqual(translate.action, "Stop")
        transcribing = app.pill_model("transcribing", duration=7.8)
        self.assertEqual((transcribing.line1, transcribing.line2),
                         ("Transcribing…", "7.8 s of audio · large-v3-turbo"))
        waiting = app.pill_model("transcribing", waiting=True)
        self.assertEqual(waiting.line2, "still waiting — the app is busy")
        done = app.pill_model("done-typed", text="hello", duration=1)
        self.assertEqual((done.line1, done.action, done.drain), ("Done · typed", "Copy", 5.0))
        self.assertIsNone(done.tooltip)
        # 45g: line 1 names the one thing left to do, quiet tone, and the error dwell (8 s).
        copied = app.pill_model("done-copied", text="hello")
        self.assertEqual((copied.line1, copied.line2, copied.action, copied.tone),
                         ("Copied", "Press Ctrl+V to paste", "Copy", "muted"))
        self.assertEqual(copied.drain, app.PASTE_HIDE)
        self.assertGreater(app.PASTE_HIDE, app.DONE_HIDE)
        # 45e: `Done · pasted` keeps its words, gains the tooltip and the same 8 s.
        pasted = app.pill_model("done-pasted", text="hello")
        self.assertEqual((pasted.line1, pasted.line2, pasted.action), ("Done · pasted", "“hello”",
                                                                      "Copy"))
        self.assertEqual(pasted.drain, app.PASTE_HIDE)
        self.assertEqual(pasted.tooltip, "Pasted with Ctrl+V — if nothing appeared, press Copy.")
        heard = app.pill_model("nothing-heard", duration=0.4)
        self.assertEqual((heard.line1, heard.line2),
                         ("Nothing heard", "0.4 s of audio — try again"))
        unreachable = app.pill_model("app-unreachable", app_url="http://127.0.0.1:8010")
        self.assertEqual((unreachable.line1, unreachable.line2, unreachable.action),
                         ("Can't reach the app", "127.0.0.1:8010", "Retry"))
        record = app.pill_model("recorder-failed")
        self.assertEqual((record.line1, record.line2, record.action),
                         ("Couldn't record", "pw-record didn't start", "Retry"))
        limit = app.pill_model("limit-reached", duration=300)
        self.assertEqual((limit.line1, limit.line2),
                         ("Limit reached", "Transcribing 5:00 of audio"))
        first = app.pill_model("first-run")
        self.assertEqual((first.line1, first.line2, first.action),
                         ("Set up Whisper Dictate", "No config yet — two fields", "Open"))
        password = app.pill_model("wrong-password")
        self.assertEqual((password.line1, password.action), ("Wrong password", "Open"))
        failed = app.pill_model("translate-failed",
                                message="Couldn't translate — No text model is configured")
        self.assertEqual((failed.line1, failed.line2, failed.action),
                         ("Couldn't translate", "No text model is configured", "Retry"))
        # A failure's reason is no longer cut in the model: the label ellipsises it at the line's
        # width (234 px, ~36 characters) and the tooltip carries the whole message.
        long_reason = "the app answered with an error the worker did not explain at all"
        self.assertGreater(len(long_reason), app.QUOTE_CHARS)
        for state in ("http-error", "config-error"):
            detail = app.pill_model(state, message=f"  {long_reason}  ")
            self.assertEqual(detail.line2, long_reason, state)

    def test_quiet_countdown_copy(self):
        """45d: `Dictate · quiet 1.2 s` while the tracker counts, nothing before the first speech."""
        app = self.app
        self.assertEqual(app.pill_model("listening", quiet=None).line2, "Dictate")
        counting = app.pill_model("listening", elapsed=4, quiet=1.2)
        self.assertEqual((counting.line1, counting.line2), ("00:04", "Dictate · quiet 1.2 s"))
        self.assertEqual(app.pill_model("listening", quiet=0).line2, "Dictate · quiet 0.0 s")
        self.assertEqual(app.pill_model("listening", quiet=2.45).line2, "Dictate · quiet 2.5 s")
        self.assertEqual(app.pill_model("listening", mode="dictate", language="ar",
                                        quiet=1.0).line2, "Dictate · Arabic · quiet 1.0 s")
        # The target name is dropped while the count runs: `Translate → Vietnamese · quiet 2.5 s`
        # is 198 px against the 190 px line 2 the level slot and the Stop button leave (205 px at
        # the 30 s setting), so Pango ellipsised the countdown itself. Measured in the GUI probe.
        self.assertEqual(app.pill_model("listening", mode="translate", translate_target="ar",
                                        quiet=1.0).line2, "Translate · quiet 1.0 s")
        self.assertEqual(app.pill_model("listening", mode="translate", translate_target="vi",
                                        quiet=30.0).line2, "Translate · quiet 30.0 s")
        self.assertEqual(app.pill_model("listening", mode="translate",
                                        translate_target="vi").line2, "Translate → Vietnamese")

    def test_translate_target_copy(self):
        app = self.app
        self.assertEqual(app.pill_model("listening", mode="translate").line2,
                         "Translate → English")
        self.assertEqual(app.pill_model("listening", mode="translate",
                                        translate_target="ar").line2, "Translate → Arabic")
        self.assertEqual(app.translate_item_label("ar"), "Translate into Arabic")
        self.assertEqual(app.translate_item_label("en"), "Translate into English")
        self.assertEqual(app.pill_model("listening", mode="dictate").line2, "Dictate")

    def test_target_menu_rows_are_the_allowlist(self):
        """The picker offers exactly the 26 allowlisted targets, English first and A–Z after it."""
        app = self.app
        rows = app.target_menu_items()
        self.assertEqual(len(rows), len(core.TRANSLATE_TARGETS))
        self.assertEqual(rows, core.translate_targets_ordered())
        self.assertEqual(rows[0], ("en", "English"))
        self.assertEqual([code for code, _ in rows[1:]],
                         sorted((code for code in core.TRANSLATE_TARGETS if code != "en"),
                                key=lambda code: core.TRANSLATE_TARGET_NAMES[code]))
        self.assertTrue(all(name and code in core.TRANSLATE_TARGETS for code, name in rows))
        self.assertEqual(len({code for code, _ in rows}), len(rows))

    def test_target_codes_are_normalised_to_the_allowlist(self):
        """Whatever the config or a row carries, only an allowlisted code is ever stored or saved."""
        app = self.app
        self.assertEqual(app.normalise_target("ar"), "ar")
        self.assertEqual(app.normalise_target("  AR "), "ar")
        self.assertEqual(app.normalise_target(None), "en")
        self.assertEqual(app.normalise_target(""), "en")
        self.assertEqual(app.normalise_target("klingon"), "en")
        self.assertEqual(app.target_button_label("ar"), "Arabic")
        self.assertEqual(app.target_button_label("klingon"), "English")
        # The popover scrolls past 360 px rather than growing the 500×740 window's popup.
        self.assertGreater(len(app.target_menu_items()) * 20, app.TARGET_MENU_HEIGHT)
        self.assertLessEqual(app.TARGET_MENU_HEIGHT, 360)

    def test_target_rows_survive_a_code_without_a_name(self):
        """Review W4: rows come from the allowlist, so a code with no English name never KeyErrors."""
        app = self.app
        targets = tuple(core.TRANSLATE_TARGETS) + ("xx",)
        names = {code: name for code, name in core.TRANSLATE_TARGET_NAMES.items() if code != "th"}
        with mock.patch.object(core, "TRANSLATE_TARGETS", targets), \
                mock.patch.object(core, "TRANSLATE_TARGET_NAMES", names):
            rows = app.target_menu_items()
            labels = dict(rows)
            self.assertEqual(len(rows), len(targets))
            self.assertEqual(rows[0], ("en", "English"))
            self.assertEqual(labels["th"], "TH")        # no name row: the code is the label
            self.assertEqual(labels["xx"], "XX")
            self.assertEqual(len({code for code, _ in rows}), len(rows))
            ordered = core.translate_targets_ordered()
            self.assertEqual({code for code, _ in ordered}, set(targets))
            self.assertEqual(len(ordered), len(targets))
            self.assertEqual(ordered[0], ("en", "English"))
            self.assertTrue(all(name for _code, name in ordered))

    def test_target_row_lookup_falls_back_to_english(self):
        """Review W4: the two `target_rows[...]` lookups must degrade to English, not raise."""
        app = self.app
        sentinel = object()
        stub = type("Stub", (), {"target_rows": {"en": sentinel}})()
        self.assertIs(app.SettingsWindow._target_row(stub, "ar"), sentinel)
        self.assertIs(app.SettingsWindow._target_row(stub, "klingon"), sentinel)
        self.assertIs(app.SettingsWindow._target_row(stub, None), sentinel)
        self.assertIsNone(app.SettingsWindow._target_row(
            type("Empty", (), {"target_rows": {}})(), "ar"))

    def test_target_selection_updates_button_and_hint(self):
        """`_set_translate_target` is the one selection path: button text, hint and stored code."""
        app = self.app

        class Stub:
            def __init__(self):
                self.value = None

            def set_label(self, text):
                self.value = text

            def set_text(self, text):
                self.value = text

        window = type("Window", (), {})()
        window._target_hint = app.SettingsWindow._target_hint      # the real hint copy
        window.translate_target_code = "en"
        window.translate_target = Stub()
        window.target_hint = Stub()
        app.SettingsWindow._set_translate_target(window, "ar")
        self.assertEqual(window.translate_target_code, "ar")
        self.assertEqual(window.translate_target.value, "Arabic")
        # 45h: one line for every target — the approved copy, no per-code second line.
        self.assertEqual(window.target_hint.value,
                         "Where the second shortcut translates into.")
        app.SettingsWindow._set_translate_target(window, "klingon")
        self.assertEqual(window.translate_target_code, "en")
        self.assertEqual(window.translate_target.value, "English")
        self.assertEqual(window.target_hint.value,
                         "Where the second shortcut translates into.")
        self.assertEqual(app.SettingsWindow._target_hint(), window.target_hint.value)

    def test_translate_target_control_is_a_popover_not_a_combo(self):
        """Regression guard for the owner's 2026-10-24 bug: the combo's popup closed on the click.

        The picker must stay a MenuButton + scroll-capped Popover of ListBox rows, and the form must
        read the stored code (a ComboBoxText has no `translate_target_code`).
        """
        import inspect
        app = self.app
        picker = inspect.getsource(app.SettingsWindow._build_target_picker)
        for expected in ("Gtk.MenuButton", "Gtk.Popover", "Gtk.ListBox", "Gtk.ScrolledWindow",
                         "set_max_content_height", "TARGET_MENU_HEIGHT", "row-activated",
                         "key-press-event"):
            self.assertIn(expected, picker)
        self.assertNotIn("ComboBoxText", picker)
        self.assertIn("normalise_target(self.translate_target_code)",
                      inspect.getsource(app.SettingsWindow.read_form))
        self.assertFalse(hasattr(app.SettingsWindow, "_on_target_changed"))

    def test_model_language_and_paste_are_popovers_not_combos(self):
        """Regression guard for the owner's 2026-10-27 bug: `When to paste` (and `Language`, and
        `Model`) closed on the first click on KDE. One helper builds all three, and the settings
        window holds no ComboBoxText at all (the target picker dropped its own on 2026-10-24)."""
        import inspect
        app = self.app
        with open(APP_FILE, encoding="utf-8") as handle:
            self.assertNotIn("Gtk.ComboBoxText(", handle.read(),
                             "a dropdown is still a ComboBoxText (its popup closes on KDE)")
        picker = inspect.getsource(app.SettingsWindow._menu_picker)
        for expected in ("Gtk.MenuButton", "Gtk.Popover", "Gtk.ListBox", "Gtk.ScrolledWindow",
                         "set_max_content_height", "TARGET_MENU_HEIGHT", "row-activated",
                         "key-press-event", "Gtk.Entry"):
            self.assertIn(expected, picker)
        # The dropdowns are built by the one helper, and the form reads the stored value. (Shortcut mode joined
        # them in design #48 C2: same popover, so the same KDE ComboBoxText bug cannot come back through it.)
        # #55c-gtk moved each field onto its own page, so the four calls live in the page builders.
        builders = "".join(inspect.getsource(getattr(app.SettingsWindow, name)) for name in
                           ("_build_shortcuts_page", "_build_language_page", "_build_paste_page"))
        for name in ("model", "language", "paste_chord", "shortcut_mode"):
            self.assertIn(f"self.{name} = self._menu_picker(", builders)
        self.assertEqual(builders.count("_menu_picker("), 4)
        form = inspect.getsource(app.SettingsWindow.read_form)
        for name in ("model", "language", "paste_chord"):
            self.assertIn(f'self._picker_value("{name}")', form)

    def test_picker_items_are_config_values(self):
        """Every row carries the value the config stores, and the labels are the approved copy."""
        app = self.app
        self.assertEqual(app.MODEL_PRESETS, ("large-v3-turbo",))
        self.assertEqual(app.LANGUAGE_ITEMS,
                         (("auto", "Auto"), ("ar", "Arabic"), ("en", "English")))
        self.assertEqual(app.PASTE_CHORD_ITEMS,
                         ((core.DEFAULT_PASTE_CHORD, "Ctrl+V"), ("shift+insert", "Shift+Insert")))
        self.assertEqual({chord for chord, _label in app.PASTE_CHORD_ITEMS}, set(core.PASTE_CHORDS))
        self.assertEqual(app.PASTE_CHORD_ITEMS[0][0], getattr(core.Config(), "paste_chord"))
        self.assertIn(getattr(core.Config(), "language"),
                      [code for code, _label in app.LANGUAGE_ITEMS])
        self.assertIn(getattr(core.Config(), "model"), app.MODEL_PRESETS)

    def test_picker_value_syncs_the_button_and_the_entry(self):
        """A row pick fills the entry; typing changes the value but never rewrites the entry."""
        app = self.app

        class Label:
            def __init__(self):
                self.text = "large-v3-turbo"

            def set_text(self, text):
                self.text = text

        class Entry:
            def __init__(self, text):
                self.text = text

            def get_text(self):
                return self.text

            def set_text(self, text):
                self.text = text

        picked = []
        window = type("Window", (), {"_set_picker_value": app.SettingsWindow._set_picker_value})()
        window.pickers = {"model": {
            "label": Label(), "entry": Entry("large-v3-turbo"), "value": "large-v3-turbo",
            "labels": {"large-v3-turbo": "large-v3-turbo", "cohere": "cohere"},
            "on_pick": picked.append}}
        app.SettingsWindow._set_picker_value(window, "model", "cohere")
        state = window.pickers["model"]
        self.assertEqual((state["value"], state["label"].text, state["entry"].get_text()),
                         ("cohere", "cohere", "cohere"))
        self.assertEqual(picked, ["cohere"])
        state["entry"].set_text("  my-custom-model  ")
        app.SettingsWindow._on_picker_entry_changed(window, state["entry"], "model")
        self.assertEqual(state["value"], "my-custom-model")
        self.assertEqual(state["label"].text, "my-custom-model")
        self.assertEqual(state["entry"].get_text(), "  my-custom-model  ")   # typing is not rewritten
        self.assertEqual(picked, ["cohere", "my-custom-model"])
        self.assertEqual(app.SettingsWindow._picker_value(window, "model"), "my-custom-model")

    def test_picker_scrolling_uses_the_viewport_adjustment(self):
        """The cap is 360 px, so opening has to scroll: the *viewport's* adjustment handles it."""
        app = self.app

        class Adjustment:
            def __init__(self, value=0.0, page=200.0):
                self.value, self.page = value, page

            def get_value(self):
                return self.value

            def get_page_size(self):
                return self.page

            def set_value(self, value):
                self.value = value

        class Scroll:
            def __init__(self, adjustment):
                self.adjustment = adjustment

            def get_vadjustment(self):
                return self.adjustment

        class Row:
            def __init__(self, y, height=20):
                self.allocation = SimpleNamespace(y=y, height=height)

            def get_allocation(self):
                return self.allocation

        def run(adjustment, row):
            window = SimpleNamespace(pickers={"probe": {"scroll": Scroll(adjustment)}})
            app.SettingsWindow._scroll_picker_into_view(window, "probe", row)
            return None if adjustment is None else adjustment.get_value()

        self.assertEqual(run(Adjustment(value=0.0, page=200.0), Row(0)), 0.0)      # already visible
        self.assertEqual(run(Adjustment(value=100.0, page=200.0), Row(20)), 20.0)  # above the view
        self.assertEqual(run(Adjustment(value=0.0, page=200.0), Row(190)), 10.0)   # below the view
        self.assertEqual(run(Adjustment(value=0.0, page=200.0), Row(180, 20)), 0.0)
        self.assertIsNone(run(None, Row(190)))                     # no adjustment: no crash
        self.assertEqual(run(Adjustment(value=0.0, page=200.0), Row(190, 0)), 0.0,
                         "an unallocated row must be a no-op")

    def test_quote_preview(self):
        app = self.app
        self.assertEqual(app.quote_preview("  hello   world "), "“hello world”")
        long_text = "x" * 80
        preview = app.quote_preview(long_text)
        self.assertTrue(preview.endswith("…”"))
        self.assertEqual(len(preview), app.QUOTE_CHARS + 2 + 1)
        # Measured on the real pill (Broadway, Adwaita): the collapsed slot leaves line 2 234 px,
        # and 35 characters at 11.5 px plus its quotes and the ellipsis come to 229 px (36 = 235,
        # one px past the line; the old 39-char budget rendered 253 px and was cut a second time).
        self.assertEqual(app.QUOTE_CHARS, 35)

    def test_tray_labels_and_status(self):
        app = self.app
        idle = app.tray_labels("idle")
        self.assertEqual(idle["header"], "Whisper Dictate · Idle")
        self.assertEqual(idle["action"], "Start dictation")
        listening = app.tray_labels("listening", 12)
        self.assertEqual(listening["header"], "Whisper Dictate · Listening 00:12")
        self.assertEqual(listening["action"], "Stop and transcribe")
        transcribing = app.tray_labels("transcribing")
        self.assertFalse(transcribing["action_enabled"])
        unreachable = app.tray_labels("app-unreachable")
        self.assertEqual(unreachable["header"], "Whisper Dictate · Can't reach the app")
        self.assertEqual(app.tray_status("listening"), "listening")
        self.assertEqual(app.tray_status("transcribing"), "transcribing")
        self.assertEqual(app.tray_status("wrong-password"), "error")
        self.assertEqual(app.tray_status("done-typed"), "idle")

    def test_tray_status_maps_every_state_to_its_55a_icon(self):
        """55a's six icons: a translate take keeps `translating` while it records and waits, and an
        unreachable app shows `offline` instead of `error`. Every other state maps as before."""
        app = self.app
        cases = [
            ("idle", "dictate", "idle"),
            ("done-typed", "dictate", "idle"),
            ("listening", "dictate", "listening"),
            ("transcribing", "dictate", "transcribing"),
            ("limit-reached", "dictate", "transcribing"),
            ("paste-waiting", "dictate", "transcribing"),
            ("cleaning-up", "dictate", "cleaning"),
            ("wrong-password", "dictate", "error"),
            ("translate-failed", "dictate", "error"),
            ("app-unreachable", "dictate", "offline"),
            ("listening", "translate", "translating"),
            ("transcribing", "translate", "translating"),
            ("limit-reached", "translate", "translating"),
            ("paste-waiting", "translate", "translating"),
            ("translate-failed", "translate", "error"),
            ("app-unreachable", "translate", "offline"),
            ("done-typed", "translate", "idle"),
        ]
        for state, mode, expected in cases:
            self.assertEqual(app.tray_status(state, mode), expected, f"{state} in {mode} mode")
        self.assertEqual({expected for _s, _m, expected in cases}, set(core.TRAY_ICONS))
        # the icon name the tray asks for, and the file behind it, for all six
        icons = core.resolve_icons_dir(APP_FILE)
        for state, _mode, expected in cases:
            icon = core.tray_icon(expected, icons)
            self.assertEqual(icon["kind"], "file", expected)
            self.assertEqual(icon["path"],
                             os.path.join(icons, f"{core.TRAY_ICONS[expected]}.svg"))

    def test_headless_fallback_helpers(self):
        app = self.app
        self.assertEqual(app.headless_argv(["toggle"]), [])
        self.assertEqual(app.headless_argv(["translate"]), ["--translate"])
        self.assertEqual(app.headless_argv(["cancel"]), ["--cancel"])
        self.assertTrue(app.find_headless_script(APP_FILE).endswith("dictate.sh"))

    # -- the idle mic bubble (hold to dictate) -----------------------------------
    def test_bubble_presses_must_land_on_the_disc(self):
        """45a's window is 66 × 66 for the shadow band while the disc is 54 across: a press in the
        transparent band must not start a take (47 % of the clickable surface lies outside it)."""
        app = self.app
        width, height = app.BUBBLE_WINDOW
        self.assertEqual((width, height), (66, 66))
        self.assertEqual(app.BUBBLE_SIZE, 56)
        radius = app.disc_radius(width, height)
        self.assertEqual(radius, 27.0)
        centre = width / 2.0
        self.assertTrue(app.bubble_hit(centre, centre, width, height))              # dead centre
        self.assertTrue(app.bubble_hit(centre + radius, centre, width, height))     # on the rim
        self.assertTrue(app.bubble_hit(centre, centre - (radius - 1), width, height))
        self.assertFalse(app.bubble_hit(centre, centre - (radius + 1), width, height))
        self.assertFalse(app.bubble_hit(0, 0, width, height))                       # the corner
        self.assertFalse(app.bubble_hit(width - 1, height - 1, width, height))
        self.assertFalse(app.bubble_hit(2, centre, width, height))                  # the side band
        self.assertFalse(app.bubble_hit(centre, centre, 0, 0))          # not allocated yet
    def test_bubble_press_starts_and_release_stops(self):
        """Hold-to-dictate: the press starts a take, the release stops the take that hold started."""
        app = self.app
        host = HoldHost()
        app.DictateApp.bubble_pressed(host)
        self.assertEqual(host.started, ["dictate"])
        self.assertTrue(host._hold)
        self.assertEqual(host.state, "listening")
        app.DictateApp.bubble_released(host)
        self.assertEqual(host.stopped, 1)
        self.assertFalse(host._hold)
        app.DictateApp.bubble_released(host)          # a second release changes nothing
        self.assertEqual(host.stopped, 1)

    def test_bubble_press_uses_the_translate_mode(self):
        app = self.app
        host = HoldHost()
        host._take_mode = lambda: "translate"
        app.DictateApp.bubble_pressed(host)
        self.assertEqual(host.started, ["translate"])

    def test_release_after_auto_stop_is_a_no_op(self):
        """Silence can stop the take before the mouse is released: the release must do nothing."""
        app = self.app
        host = HoldHost()
        app.DictateApp.bubble_pressed(host)
        host.state = "transcribing"                   # auto-stop (or the max limit) finished it
        app.DictateApp.bubble_released(host)
        self.assertEqual(host.stopped, 0)
        self.assertFalse(host._hold)

    def test_bubble_press_is_ignored_during_a_take(self):
        app = self.app
        for state in ("listening", "transcribing", "limit-reached"):
            host = HoldHost(state=state)
            app.DictateApp.bubble_pressed(host)
            self.assertEqual(host.started, [], state)
            self.assertFalse(host._hold, state)

    def test_a_failed_start_makes_the_release_a_no_op(self):
        app = self.app
        host = HoldHost(start_state="config-error")
        app.DictateApp.bubble_pressed(host)
        self.assertEqual(host.started, ["dictate"])
        self.assertFalse(host._hold)
        app.DictateApp.bubble_released(host)
        self.assertEqual(host.stopped, 0)

    def test_manual_stop_still_works(self):
        """The pill's Stop button still stops a take and does not depend on the hold."""
        app = self.app
        host = HoldHost(state="listening")
        host.pill_model = lambda **kw: app.PillModel("00:03", "Dictate", "Stop", bars=True)
        app.DictateApp.pill_action(host)
        self.assertEqual(host.stopped, 1)
        self.assertEqual(host.state, "transcribing")

    def test_the_silence_watch_follows_the_config(self):
        app = self.app
        host = SimpleNamespace(config=core.Config(app_url="http://127.0.0.1:8010",
                                                  auto_stop_silence=False))
        self.assertIsNone(app.DictateApp._new_silence_tracker(host))
        host.config = core.Config(app_url="http://127.0.0.1:8010", silence_sec=0)
        self.assertIsNone(app.DictateApp._new_silence_tracker(host))
        host.config = core.Config(app_url="http://127.0.0.1:8010", silence_sec=3.0,
                                  silence_rms=0.02)
        tracker = app.DictateApp._new_silence_tracker(host)
        self.assertEqual((tracker.seconds, tracker.threshold), (3.0, 0.02))

    # -- the 100 ms ticker, with and without a window (--no-pill) -----------------
    def test_a_no_pill_take_still_enforces_the_max_seconds_limit(self):
        """`--no-pill` builds no window, but MAX_SECONDS is a safety stop and must still fire."""
        app = self.app
        engine = FakeEngine()
        host = tick_host(app, engine=engine)
        self.assertTrue(app.DictateApp._tick(host))          # nothing to stop yet: the ticker stays alive
        self.assertIsNotNone(host._ticker)
        self.assertEqual(engine.limit_polls, 1)
        engine.limit = True                                  # the take reached the limit
        self.assertTrue(app.DictateApp._tick(host))
        self.assertEqual(host.stops, [True])                 # stopped by the limit path, not by the user
        self.assertEqual(host.state, "limit-reached")
        self.assertTrue(any("max duration" in note for note in host.notes), host.notes)

    def test_the_tick_draws_the_quiet_countdown(self):
        """45d: the 100 ms tick writes line 2 from the tracker's clock, and only when it changes."""
        app = self.app
        silence = FakeSilence(fires=False, quiet=None)
        host = tick_host(app, pill=FakeWindow(), engine=FakeEngine(), silence=silence)
        host.pill_model = lambda **kw: app.pill_model(host.state, **kw)      # the real copy
        self.assertTrue(app.DictateApp._tick(host))
        self.assertEqual(host.pill.line2, "Dictate")
        silence.quiet = 1.2                      # speech happened, then the room went quiet
        self.assertTrue(app.DictateApp._tick(host))
        self.assertEqual(host.pill.line2, "Dictate · quiet 1.2 s")
        silence.quiet = 2.46
        self.assertTrue(app.DictateApp._tick(host))
        self.assertEqual(host.pill.line2, "Dictate · quiet 2.5 s")
        silence.quiet = None                     # speech again: the count goes away
        self.assertTrue(app.DictateApp._tick(host))
        self.assertEqual(host.pill.line2, "Dictate")

    def test_a_no_pill_take_still_auto_stops_on_silence_and_transcribes(self):
        app = self.app
        silence = FakeSilence()
        host = tick_host(app, engine=FakeEngine(), silence=silence)
        self.assertTrue(app.DictateApp._tick(host))
        self.assertEqual(silence.feeds, 1)                   # the tracker is fed without a window
        self.assertEqual(host.stops, [False])                # a normal stop: it transcribes
        self.assertTrue(host._auto_stopped)
        self.assertEqual(host.state, "transcribing")

    def test_the_ticker_stops_when_there_is_nothing_to_watch(self):
        """No engine, or a finished take: the source must go, or the app would tick 10x/s forever."""
        app = self.app
        host = tick_host(app, engine=None)                   # listening, but no take engine
        self.assertFalse(app.DictateApp._tick(host))
        self.assertIsNone(host._ticker)
        host = tick_host(app, engine=FakeEngine(), state="done-typed")
        self.assertFalse(app.DictateApp._tick(host))
        self.assertIsNone(host._ticker)

    def test_a_no_pill_tick_never_touches_the_window(self):
        """Every window call is guarded: a windowless tick must not raise, and still counts the tray."""
        app = self.app
        host = tick_host(app, engine=FakeEngine(elapsed=3.4), silence=FakeSilence(fires=False))
        self.assertIsNone(host.pill)
        self.assertTrue(app.DictateApp._tick(host))
        self.assertEqual(host.tray, ["listening"])
        host.state = "transcribing"                          # the "still waiting" refresh is windowless too
        self.assertTrue(app.DictateApp._tick(host))

    def test_a_no_pill_take_starts_the_ticker_without_a_window(self):
        """The ticker is what watches the take: a take start must start it even with no window."""
        app = self.app
        from gi.repository import GLib
        host = tick_host(app, engine=FakeEngine(), state="idle")
        host._ticker = None
        app.DictateApp._show_pill(host)                      # no window: only the ticker must start
        self.assertIsNotNone(host._ticker)
        GLib.source_remove(host._ticker)

    def test_a_visible_pill_is_still_drawn_by_the_ticker(self):
        """Default install: the same tick still draws the levels and the timer."""
        app = self.app
        pill = FakeWindow()
        host = tick_host(app, pill=pill, engine=FakeEngine(elapsed=12.0))
        self.assertTrue(app.DictateApp._tick(host))
        self.assertEqual(pill.timer, "00:12")
        self.assertEqual(len(pill.levels), 5)

    def test_take_mode_is_always_dictate_and_translate_is_its_own_action(self):
        """62a: `Translate into <target>` became an action (like the Mac's menu), so the idle key and the bubble
        dictate; the translate path starts with `"translate"` from the key, the menu item or `--translate`."""
        app = self.app
        host = SimpleNamespace(_menu_items={})
        self.assertEqual(app.DictateApp._take_mode(host), "dictate")
        source = inspect.getsource(app.DictateApp._tray_translate)
        self.assertIn('self._toggle("translate")', source)
        self.assertIn('self._toggle("translate")',
                      inspect.getsource(app.DictateApp._dispatch))
        # the old check item is gone: no CheckMenuItem anywhere in the tray build
        tray = inspect.getsource(app.DictateApp._build_tray)
        self.assertNotIn("CheckMenuItem", tray)
        self.assertNotIn("_on_translate_toggled", inspect.getsource(app.DictateApp._build_tray))

    def test_idle_bubble_maps_expands_and_collapses_back(self):
        app = self.app
        host, pill = bubble_host(app)
        self.assertTrue(app.DictateApp.show_idle_bubble(host))
        self.assertEqual(pill.mode, "bubble")
        self.assertIsNone(host._ticker)               # at rest nothing needs a 100 ms tick
        pill.show_pill_mode()                         # a take expands the same window
        self.assertEqual(pill.mode, "pill")
        host.state = "done-typed"                     # the Done drain has run out
        app.DictateApp.collapse_pill(host)
        self.assertEqual(pill.mode, "bubble")         # collapse back, do not vanish

    def test_bubble_stays_hidden_when_the_setting_is_off(self):
        app = self.app
        host, pill = bubble_host(app, show_mic_bubble=False)
        self.assertFalse(app.DictateApp.show_idle_bubble(host))
        self.assertIsNone(pill.mode)                  # today's behaviour: nothing at rest
        app.DictateApp.collapse_pill(host)
        self.assertEqual(pill.mode, "hidden")
        self.assertFalse(app.DictateApp._bubble_enabled(False, False))
        self.assertTrue(app.DictateApp._bubble_enabled(False, True))
        self.assertFalse(app.DictateApp._bubble_enabled(True, True))     # --no-pill wins

    def test_turning_the_bubble_off_and_on_applies_without_a_restart(self):
        app = self.app
        host, pill = bubble_host(app)
        app.DictateApp.show_idle_bubble(host)
        self.assertEqual(pill.mode, "bubble")
        off = core.Config(app_url="http://127.0.0.1:8010", show_mic_bubble=False)
        app.DictateApp.apply_config(host, off)
        self.assertEqual(pill.mode, "hidden")
        on = core.Config(app_url="http://127.0.0.1:8010", show_mic_bubble=True)
        app.DictateApp.apply_config(host, on)
        self.assertEqual(pill.mode, "bubble")

    def test_saving_the_first_run_config_swaps_the_setup_pill_for_the_bubble(self):
        app = self.app
        host, pill = bubble_host(app, state="first-run")
        pill.show_pill_mode()
        app.DictateApp.apply_config(
            host, core.Config(app_url="http://127.0.0.1:8010", exists=True))
        self.assertEqual(host.state, "idle")
        self.assertEqual(pill.mode, "bubble")

    def test_no_bubble_while_a_take_is_live(self):
        app = self.app
        host, pill = bubble_host(app, state="transcribing")
        self.assertFalse(app.DictateApp.show_idle_bubble(host))
        self.assertIsNone(pill.mode)
        app.DictateApp.collapse_pill(host)
        self.assertIsNone(pill.mode)                  # a live take is never collapsed away

    # -- never stay windowless (the owner's 2026-10-25 bug) ----------------------
    @staticmethod
    def rebuild_factory(app, created):
        """A PillWindow stand-in for a rebuild: it records the new window and never touches GTK."""
        class RebuiltPill(FakePill):
            def __init__(self, owner):
                super().__init__()
                self.owner = owner
                created.append(self)

            def set_line2(self, text):
                self.line2 = text
        return RebuiltPill

    def test_pill_destroyed_logs_it_and_queues_a_rebuild(self):
        """The window can die out of band; the app must not keep `pill = None` forever."""
        app = self.app
        host, pill = bubble_host(app)
        app.DictateApp.show_idle_bubble(host)
        queued = []
        with mock.patch.object(app.GLib, "idle_add",
                               side_effect=lambda fn, *args: queued.append(fn) or 1):
            app.DictateApp.pill_destroyed(host)
        self.assertIsNone(host.pill)
        self.assertIn("pill window destroyed", host.notes)
        self.assertEqual(len(queued), 1)              # rebuilt outside the GTK destroy signal
        created = []
        with mock.patch.object(app, "PillWindow", self.rebuild_factory(app, created)):
            self.assertFalse(queued[0]())             # the one-shot idle callback
        self.assertEqual(len(created), 1)
        self.assertIs(host.pill, created[0])
        self.assertEqual(host.pill.mode, "bubble")    # the idle state comes back as the bubble
        self.assertIn("pill window recreated", host.notes)
        self.assertIsNotNone(host._idle_watch)        # the slow watch is armed again

    def test_a_take_after_the_window_died_recreates_and_shows_it(self):
        app = self.app
        host, _pill = bubble_host(app)
        app.DictateApp.show_idle_bubble(host)
        host.pill = None                              # what pill_destroyed leaves behind
        created = []
        with mock.patch.object(app, "PillWindow", self.rebuild_factory(app, created)):
            app.DictateApp._show_pill(host)            # start_take's path
        self.assertEqual(len(created), 1)
        self.assertEqual(host.pill.mode, "pill")
        self.assertTrue(host.pill.rendered)            # the take's state, not a blank window
        self.assertIn("pill window recreated", host.notes)
        self.assertIsNotNone(host._ticker)             # the take is watched again
        self.assertIsNone(host._idle_watch)            # never two watchers at once

    def test_a_visible_but_unmapped_pill_is_re_shown(self):
        """`get_visible()` alone hid this: a window the WM unmapped looked fine and stayed gone."""
        app = self.app
        host, pill = bubble_host(app)
        app.DictateApp.show_idle_bubble(host)
        pill.mapped = False                            # visible per GTK, nothing on screen
        self.assertTrue(pill.get_visible())
        self.assertTrue(app.DictateApp._repair_pill(host))
        self.assertEqual(pill.reasserts, 1)
        self.assertIn("pill window re-shown", host.notes)
        self.assertFalse(app.DictateApp._repair_pill(host))   # healthy now: no work, no log
        self.assertEqual(pill.reasserts, 1)

    def test_the_next_take_re_shows_a_visible_but_unmapped_pill(self):
        app = self.app
        host, pill = bubble_host(app)
        app.DictateApp.show_idle_bubble(host)
        pill.mapped = False
        app.DictateApp._show_pill(host)
        self.assertEqual(pill.reasserts, 1)
        self.assertIn("pill window re-shown", host.notes)

    def test_the_take_tick_re_shows_a_window_the_wm_unmapped(self):
        app = self.app
        window = FakeWindow()
        host = tick_host(app, pill=window, engine=FakeEngine())
        window.mapped = False
        self.assertTrue(app.DictateApp._tick(host))
        self.assertEqual(window.reasserts, 1)

    def test_the_take_tick_rebuilds_a_window_destroyed_mid_take(self):
        """A window lost during a take must come back, and the take's limit/silence watch must go on."""
        app = self.app
        window = FakeWindow()
        host = tick_host(app, pill=window, engine=FakeEngine())
        host.pill = None                              # destroyed mid-take
        created = []
        with mock.patch.object(app, "PillWindow", self.rebuild_factory(app, created)):
            self.assertTrue(app.DictateApp._tick(host))   # the ticker is still alive
        self.assertIs(host.pill, created[0])
        self.assertEqual(host.pill.mode, "pill")
        self.assertTrue(host.pill.rendered)
        self.assertIn("pill window recreated", host.notes)
        self.assertEqual(host.engine.limit_polls, 1)  # MAX_SECONDS is still watched

    def test_the_idle_watch_rebuilds_a_destroyed_bubble(self):
        app = self.app
        host, _pill = bubble_host(app)
        app.DictateApp.show_idle_bubble(host)
        host.pill = None
        created = []
        with mock.patch.object(app, "PillWindow", self.rebuild_factory(app, created)):
            self.assertTrue(app.DictateApp._watch_pill(host))
        self.assertIs(host.pill, created[0])
        self.assertEqual(host.pill.mode, "bubble")     # no pill flash at rest
        self.assertIn("pill window recreated", host.notes)

    def test_the_idle_watch_re_shows_a_bubble_the_wm_unmapped(self):
        app = self.app
        host, pill = bubble_host(app)
        app.DictateApp.show_idle_bubble(host)
        pill.mapped = False
        self.assertTrue(app.DictateApp._watch_pill(host))
        self.assertEqual(pill.reasserts, 1)
        self.assertIn("pill window re-shown", host.notes)

    def test_the_idle_watch_does_nothing_while_the_bubble_is_healthy(self):
        app = self.app
        self.assertGreaterEqual(app.IDLE_WATCH_MS, 1000)      # never a 10 Hz loop at rest
        host, pill = bubble_host(app)
        app.DictateApp.show_idle_bubble(host)
        self.assertIsNone(host._ticker)                       # no 100 ms ticker at rest
        self.assertIsNotNone(host._idle_watch)                # only the slow watch
        self.assertTrue(app.DictateApp._watch_pill(host))     # healthy: the watch stays
        self.assertEqual((pill.reasserts, pill.placements), (0, 0))
        self.assertEqual(host.notes, [])                      # and logs nothing per tick

    def test_the_idle_watch_is_a_two_second_source_not_the_ticker(self):
        app = self.app
        scheduled = []
        host = SimpleNamespace(_idle_watch=None, no_pill=False, _quitting=False,
                               bubble_wanted=lambda: True,
                               _watch_pill=lambda: None)
        with mock.patch.object(app.GLib, "timeout_add",
                               side_effect=lambda ms, fn: scheduled.append((ms, fn)) or 11):
            app.DictateApp._start_idle_watch(host)
            app.DictateApp._start_idle_watch(host)            # already running: never doubled
        self.assertEqual(scheduled, [(app.IDLE_WATCH_MS, host._watch_pill)])
        self.assertEqual(host._idle_watch, 11)
        self.assertNotEqual(app.IDLE_WATCH_MS, 100)

    def test_the_idle_watch_stops_when_no_window_is_wanted(self):
        app = self.app
        host, _pill = bubble_host(app)
        app.DictateApp.show_idle_bubble(host)
        host.config = core.Config(app_url="http://127.0.0.1:8010", show_mic_bubble=False)
        self.assertFalse(app.DictateApp._watch_pill(host))    # bubble switched off
        self.assertIsNone(host._idle_watch)

        host, _pill = bubble_host(app, no_pill=True)
        host._idle_watch = 5
        self.assertFalse(app.DictateApp._watch_pill(host))    # --no-pill
        self.assertIsNone(host._idle_watch)

        host, _pill = bubble_host(app)
        app.DictateApp.show_idle_bubble(host)
        host._quitting = True
        self.assertFalse(app.DictateApp._watch_pill(host))    # quitting
        self.assertIsNone(host._idle_watch)

        host, _pill = bubble_host(app, state="listening")
        host._idle_watch = 5
        self.assertFalse(app.DictateApp._watch_pill(host))    # a take owns the 10 Hz ticker
        self.assertIsNone(host._idle_watch)

    def test_a_pill_destroyed_again_at_once_is_left_to_the_idle_watch(self):
        """A create/destroy loop must not busy-spin: the 2 s watch is the retry path."""
        app = self.app
        host, _pill = bubble_host(app)
        app.DictateApp.show_idle_bubble(host)
        host._pill_born_at = time.monotonic()
        queued = []
        with mock.patch.object(app.GLib, "idle_add", side_effect=lambda fn, *a: queued.append(fn)):
            app.DictateApp.pill_destroyed(host)
        self.assertEqual(queued, [])
        self.assertIsNotNone(host._idle_watch)
        self.assertTrue(any("destroyed at once" in note for note in host.notes), host.notes)

    def test_lost_covers_a_visible_but_unmapped_window(self):
        """The real check: visible is not enough — the WM can unmap a window GTK still calls visible."""
        app = self.app

        def stub(visible=True, mapped=True, ever_mapped=True, screen_gone=False, gdk_state=None):
            return SimpleNamespace(
                get_visible=lambda: visible, get_mapped=lambda: mapped,
                _ever_mapped=ever_mapped, _screen_gone=screen_gone,
                get_window=lambda: None if gdk_state is None else SimpleNamespace(
                    get_state=lambda: gdk_state))

        self.assertTrue(app.PillWindow.lost(stub(mapped=False)))
        self.assertTrue(app.PillWindow.lost(stub(screen_gone=True)))  # an unmap-event while visible
        self.assertTrue(app.PillWindow.lost(stub(gdk_state=129)))     # the GdkWindow is withdrawn
        self.assertTrue(app.PillWindow.lost(stub(visible=False)))     # a hidden window
        self.assertFalse(app.PillWindow.lost(stub(ever_mapped=False, mapped=False)))  # first map
        self.assertFalse(app.PillWindow.lost(stub(gdk_state=256)))    # mapped and not withdrawn

    def test_pill_lost_is_a_pure_predicate(self):
        """The one predicate both the real window and the fakes call (W1's regression net)."""
        app = self.app
        self.assertTrue(app.pill_lost(False, False, True))
        self.assertTrue(app.pill_lost(True, False, True))
        self.assertTrue(app.pill_lost(True, True, True, screen_gone=True))
        self.assertFalse(app.pill_lost(True, True, True))
        self.assertFalse(app.pill_lost(True, False, False))           # the first map is pending
        self.assertFalse(app.pill_lost(True, True, False, screen_gone=True))  # ... never fought

    def test_a_window_the_screen_unmapped_is_repaired_without_gtk_noticing(self):
        """W1: GTK still reports visible+mapped; only the screen state says the window is gone."""
        app = self.app
        host, pill = bubble_host(app)
        app.DictateApp.show_idle_bubble(host)
        pill.screen_gone = True           # the WM unmapped it: the widget flags are untouched
        self.assertTrue(pill.get_visible())
        self.assertTrue(pill.get_mapped())
        self.assertTrue(pill.lost())
        self.assertFalse(app.DictateApp._pill_visible(host))
        self.assertTrue(app.DictateApp._repair_pill(host))
        self.assertEqual(pill.reasserts, 1)
        self.assertFalse(pill.lost())
        self.assertTrue(app.DictateApp._pill_visible(host))
        self.assertEqual(host.notes.count("pill window re-shown"), 1)

    def test_a_repair_that_never_succeeds_backs_off(self):
        """A lost window must not be re-shown (and logged) twice per 100 ms tick (W2)."""
        app = self.app
        window = StuckWindow()
        host = tick_host(app, pill=window, engine=FakeEngine())
        window.mapped = False
        clock = [1000.0]
        with mock.patch.object(app, "time", SimpleNamespace(monotonic=lambda: clock[0])):
            for _step in range(20):       # 20 ticks = 2 s of the take ticker
                app.DictateApp._tick(host)
                clock[0] = round(clock[0] + 0.1, 3)
        self.assertEqual(window.reasserts, 1)
        self.assertEqual(host.notes.count("pill window re-shown"), 1)

    def test_a_repair_that_keeps_failing_retries_about_once_per_two_seconds(self):
        app = self.app
        window = StuckWindow()
        host = tick_host(app, pill=window, engine=FakeEngine())
        window.mapped = False
        clock = [1000.0]
        with mock.patch.object(app, "time", SimpleNamespace(monotonic=lambda: clock[0])):
            for _step in range(60):       # 6 s of ticks
                app.DictateApp._tick(host)
                clock[0] = round(clock[0] + 0.1, 3)
        self.assertEqual(window.reasserts, 3)                       # t = 0, 2 s, 4 s
        self.assertEqual(host.notes.count("pill window re-shown"), 3)

    def test_a_one_off_loss_is_repaired_on_the_next_tick(self):
        """The floor never delays the first fix: a window lost with no recent attempt goes at once."""
        app = self.app
        window = FakeWindow()
        host = tick_host(app, pill=window, engine=FakeEngine())
        window.mapped = False
        self.assertTrue(app.DictateApp._tick(host))
        self.assertEqual((window.reasserts, host.notes.count("pill window re-shown")), (1, 1))
        self.assertFalse(window.lost())

    def test_a_loss_right_after_a_repair_is_the_same_flap_and_waits(self):
        """Unmapped again within 2 s of the repair: rate-limited, or a flap would log 10 lines a second."""
        app = self.app
        window = FakeWindow()
        host = tick_host(app, pill=window, engine=FakeEngine())
        window.mapped = False
        app.DictateApp._tick(host)
        window.mapped = False                       # the compositor unmaps it again immediately
        app.DictateApp._tick(host)
        self.assertEqual(window.reasserts, 1)
        self.assertEqual(host.notes.count("pill window re-shown"), 1)

    def test_an_off_screen_pill_is_placed_again(self):
        app = self.app
        host, pill = bubble_host(app)
        app.DictateApp.show_idle_bubble(host)
        pill.off = True
        self.assertTrue(app.DictateApp._repair_pill(host))
        self.assertEqual(pill.placements, 1)
        self.assertFalse(pill.off)
        self.assertIn("pill window moved back on screen", host.notes)
        self.assertFalse(app.DictateApp._repair_pill(host))

    def test_off_screen_is_judged_against_every_monitors_work_area(self):
        """The real check: a monitor change must move a window that is outside all of them."""
        app = self.app

        def monitor(x, y, width, height):
            return SimpleNamespace(get_workarea=lambda: SimpleNamespace(
                x=x, y=y, width=width, height=height))

        def display(*monitors):
            return SimpleNamespace(get_n_monitors=lambda: len(monitors),
                                   get_monitor=lambda index: monitors[index])

        def window(x, y):
            return SimpleNamespace(get_window=lambda: SimpleNamespace(
                get_origin=lambda: (True, x, y)))

        two = display(monitor(0, 0, 2560, 1400), monitor(2560, 0, 1920, 1080))
        with mock.patch.object(app, "Gdk", SimpleNamespace(
                Display=SimpleNamespace(get_default=lambda: two))):
            self.assertFalse(app.PillWindow.off_screen(window(3000, 500)))   # the second monitor
            self.assertTrue(app.PillWindow.off_screen(window(2600, 1300)))   # below both
            self.assertTrue(app.PillWindow.off_screen(window(-200, 100)))    # left of every monitor
        # A display that reports no work area (e.g. Broadway) must never be called off screen.
        empty = display(monitor(0, 0, 0, 0))
        with mock.patch.object(app, "Gdk", SimpleNamespace(
                Display=SimpleNamespace(get_default=lambda: empty))):
            self.assertFalse(app.PillWindow.off_screen(window(-5000, -5000)))
        # No GdkWindow yet (a hidden window): nothing to judge.
        with mock.patch.object(app, "Gdk", SimpleNamespace(
                Display=SimpleNamespace(get_default=lambda: two))):
            self.assertFalse(app.PillWindow.off_screen(
                SimpleNamespace(get_window=lambda: None)))
            self.assertFalse(app.PillWindow.off_screen(
                SimpleNamespace(get_window=lambda: SimpleNamespace(
                    get_origin=lambda: (False, 0, 0)))))

    def test_bubble_and_pill_geometry(self):
        """#42's shapes stay their approved size; only the window grows, to hold 45a's shadow."""
        app = self.app
        self.assertEqual((app.PILL_WIDTH, app.PILL_HEIGHT, app.BUBBLE_SIZE), (300, 56, 56))
        self.assertEqual(app.SHADOW_ROOM, 5)                     # the +4 ring plus its 1 px offset
        self.assertEqual(app.PillWindow.window_size("bubble"),
                         (app.BUBBLE_SIZE + 10, app.BUBBLE_SIZE + 10))
        self.assertEqual(app.PillWindow.window_size("pill"),
                         (app.PILL_WIDTH + 10, app.PILL_HEIGHT + 10))
        self.assertEqual(app.PILL_WINDOW, (310, 66))
        self.assertEqual(app.BUBBLE_WINDOW, (66, 66))
        # the bubble sits where the pill does: bottom-centre of the work area, same gap
        width, height = app.PillWindow.window_size("bubble")
        self.assertEqual(core.pill_position((0, 0, 2560, 1440), width, height, app.PILL_GAP),
                         (1247, 1302))
        # 45a: three rings, painted largest first so the density falls away from the shape
        self.assertEqual([grow for grow, _alpha in app.SHADOW_RINGS], [4.0, 2.0, 1.0])
        self.assertEqual([alpha for _grow, alpha in app.SHADOW_RINGS], [0.10, 0.07, 0.05])
        self.assertEqual(app.SHADOW_OFFSET_Y, 1.0)
        self.assertEqual(app.RIM_ALPHA, 0.28)
        self.assertIn("alpha(@theme_fg_color, 0.28)", app.APP_CSS)
        # 45c: the drain bar is 260 × 2 at 20 / 2, inside the 28 px radius at that height
        self.assertEqual((app.DRAIN_WIDTH, app.DRAIN_HEIGHT), (260, 2))
        self.assertEqual((app.DRAIN_MARGIN_START, app.DRAIN_MARGIN_BOTTOM), (20, 2))
        self.assertEqual(app.PILL_RADIUS, 28)
        self.assertIn("border-radius: 28px", app.APP_CSS)

    def test_one_window_collapses_and_expands(self):
        """The bubble is the pill window resized (not a second window), and a press is grabbed."""
        import inspect
        app = self.app
        compact = inspect.getsource(app.PillWindow.show_bubble_mode)
        self.assertIn("self.outer.hide()", compact)
        self.assertIn('self._apply_mode("bubble")', compact)
        expanded = inspect.getsource(app.PillWindow.show_pill_mode)
        self.assertIn('self._apply_mode("pill")', expanded)
        self.assertIn("show_all", expanded)
        # W2: the child is shown before the size is applied, so its 300 x 56 request drives the map
        self.assertLess(expanded.index("self.outer.show_all()"),
                        expanded.index('self._apply_mode("pill")'))
        press = inspect.getsource(app.PillWindow._on_bubble_press)
        self.assertIn("grab_add", press)
        self.assertIn("bubble_pressed", press)
        self.assertIn("self.mode != \"bubble\"", press)
        release = inspect.getsource(app.PillWindow._on_bubble_release)
        self.assertIn("bubble_released", release)
        self.assertIn("Hold to dictate", inspect.getsource(app.PillWindow._apply_mode))
        apply_mode = inspect.getsource(app.PillWindow._apply_mode)
        for expected in ("resize(", "place()", "window_size(", "set_default_size("):
            self.assertIn(expected, apply_mode)
        # a non-resizable mapped window ignores resize(), which is what kept the pill at 56 x 56
        self.assertIn("set_resizable(True)", inspect.getsource(app.PillWindow.__init__))
        # W1: the disc colour is read from the pill box, never from the (transparent) EventBox
        self.assertIn("self.outer.get_style_context()",
                      inspect.getsource(app.PillWindow.bubble_background))
        self.assertIn("bubble_background()", inspect.getsource(app.PillWindow._draw_bubble))

    def test_a_late_size_mismatch_is_corrected_once(self):
        """W2 fallback: if the WM left the window at the bubble's size, one check fixes it."""
        app = self.app
        calls = []
        stub = SimpleNamespace(mode="pill", _size_check_source=7,
                               get_visible=lambda: True,
                               get_allocation=lambda: SimpleNamespace(width=56, height=56),
                               resize=lambda width, height: calls.append((width, height)),
                               window_size=app.PillWindow.window_size)
        self.assertFalse(app.PillWindow._ensure_mode_size(stub))
        self.assertEqual(calls, [app.PILL_WINDOW])
        self.assertIsNone(stub._size_check_source)
        calls.clear()
        stub.get_allocation = lambda: SimpleNamespace(width=app.PILL_WINDOW[0],
                                                      height=app.PILL_WINDOW[1])
        self.assertFalse(app.PillWindow._ensure_mode_size(stub))
        self.assertEqual(calls, [])
        stub.mode = "bubble"
        stub._size_check_source = 8
        stub.get_allocation = lambda: SimpleNamespace(width=300, height=56)
        self.assertFalse(app.PillWindow._ensure_mode_size(stub))
        self.assertEqual(calls, [app.BUBBLE_WINDOW])

    def test_a_hidden_window_is_never_resized(self):
        app = self.app
        calls = []
        stub = SimpleNamespace(mode="pill", _size_check_source=9,
                               get_visible=lambda: False,
                               get_allocation=lambda: SimpleNamespace(width=0, height=0),
                               resize=lambda width, height: calls.append((width, height)),
                               window_size=app.PillWindow.window_size)
        self.assertFalse(app.PillWindow._ensure_mode_size(stub))
        self.assertEqual(calls, [])
        self.assertIsNone(stub._size_check_source)

    def test_the_size_check_is_scheduled_once_per_mode(self):
        app = self.app
        scheduled = []
        stub = SimpleNamespace(_size_check_source=None,
                               _ensure_mode_size=app.PillWindow._ensure_mode_size)
        with mock.patch.object(app.GLib, "timeout_add",
                               side_effect=lambda ms, fn: scheduled.append((ms, fn)) or 42):
            app.PillWindow._schedule_size_check(stub)
            app.PillWindow._schedule_size_check(stub)          # already pending: not doubled
        self.assertEqual(scheduled, [(app.SIZE_CHECK_MS, app.PillWindow._ensure_mode_size)])
        self.assertEqual(stub._size_check_source, 42)

    def test_primary_button_state(self):
        app = self.app
        self.assertTrue(app.PillWindow.button_held(app.Gdk.ModifierType.BUTTON1_MASK))
        self.assertFalse(app.PillWindow.button_held(app.Gdk.ModifierType(0)))
        self.assertIsNone(app.PillWindow.button_held(None))

    # -- auto-stop copy / settings ----------------------------------------------
    def test_auto_stopped_copy_never_says_done(self):
        app = self.app
        stopped = app.pill_model("transcribing", duration=3.2, auto_stopped=True)
        self.assertEqual(stopped.line1, "Transcribing…")
        self.assertEqual(stopped.line2, "Auto-stopped · 3.2 s of audio")
        self.assertIsNone(stopped.action)
        normal = app.pill_model("transcribing", duration=3.2)
        self.assertEqual(normal.line2, "3.2 s of audio · large-v3-turbo")

    def test_settings_form_carries_the_new_settings(self):
        import inspect
        app = self.app
        source = inspect.getsource(app.SettingsWindow.read_form)
        for expected in ("auto_stop_silence=self.auto_stop.get_active()",
                         "silence_sec=float(self.silence_sec.get_value())",
                         "show_mic_bubble=self.mic_bubble.get_active()",
                         "silence_rms=self.app.config.silence_rms"):
            self.assertIn(expected, source)
        recording = inspect.getsource(app.SettingsWindow._build_recording_page)
        self.assertIn("_on_auto_stop_toggled", recording)
        self.assertIn("Gtk.Switch()", recording)          # #55c-gtk: on/off rows are switches
        self.assertIn("self.auto_stop.connect", recording)

    def test_the_settings_window_adds_the_sidebar_to_the_content_column(self):
        """#55c-gtk keeps 45h's height rule and puts the six-page sidebar beside the 500 px column."""
        import inspect
        app = self.app
        self.assertEqual(app.settings_size(768), (500, 648))
        self.assertEqual(app.settings_size(900), (500, 768))
        self.assertEqual(app.settings_size(0), (500, 768))
        whole = 500 + app.SETTINGS_SIDEBAR + app.SETTINGS_CHROME
        self.assertEqual(app.settings_window_size(768), (whole, 648))
        self.assertEqual(app.settings_window_size(0), (whole, 768))
        self.assertGreaterEqual(app.SETTINGS_SIDEBAR, 120, "the sidebar cannot show 'Language & Model'")
        wiring = inspect.getsource(app.SettingsWindow.__init__)
        for expected in ("Gtk.Stack()", "Gtk.StackSidebar()", "settings_window_size(",
                         'Gtk.Button(label="Close")', 'Gtk.Button(label="Apply")',
                         'self.connect("delete-event", self._on_close_request)'):
            self.assertIn(expected, wiring)
        # The six pages, each built by its own method and registered with `add_titled`.
        builders = {"connection": '"Connection"', "shortcuts": '"Shortcuts"',
                    "language": '"Language & Model"', "recording": '"Recording"',
                    "paste": '"Paste"', "access": "ACCESS_TITLE"}
        for name, title in builders.items():
            method = f"_build_{name}_page"
            self.assertIn(method, inspect.getsource(app.SettingsWindow._build_pages))
            source = inspect.getsource(getattr(app.SettingsWindow, method))
            self.assertIn(f'self._page("{name}", {title})', source)

    def test_the_embedded_settings_css_is_the_design_file(self):
        """The design deliverable cannot be installed, so the app carries it: keep the two identical.

        Only comments and whitespace are normalised away, plus the one approved deviation: the two
        status colours are the mockup's explicit light/dark pair instead of the theme's
        `@success_color` / `@warning_color` (owner, 2026-10-29: those are 1.99–2.87:1 on a light base).
        The #62 scheme-aware colours (switch tracks + knob, error red) are placeholders in the app and
        their light values in the design file; each maps to one token, so a different value still fails.
        Every other selector and value must match `p55-gtk-rounded.css`.
        """
        import inspect
        import re
        app = self.app
        design = os.path.join(os.path.dirname(APP_FILE), "..", "..", "design", "whisper-ui",
                              "mockups", "p55-gtk-rounded.css")
        if not os.path.isfile(design):
            self.skipTest("the design folder is not installed (this is the installed layout)")

        def normalise(css: str) -> str:
            css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
            # #62: placeholder in the app ↔ the light value in the design file (before the status pass:
            # the light ON track shares #1d7a3c with the light status green).
            scheme = [(app.SWITCH_OFF, app.SWITCH_COLOURS["light"]["off"], "<switch-off>"),
                      (app.SWITCH_ON, app.SWITCH_COLOURS["light"]["on"], "<switch-on>"),
                      (app.SWITCH_KNOB, app.SWITCH_COLOURS["light"]["knob"], "<switch-knob>"),
                      (app.ERROR, app.ERROR_COLOURS["light"], "<error>")]
            for placeholder, light, token in scheme:
                css = css.replace(placeholder, token).replace(light, token)
            for token in ("@success_color", app.STATUS_OK, app.STATUS_COLOURS["light"]["ok"],
                          app.STATUS_COLOURS["dark"]["ok"]):
                css = css.replace(token, "<status-ok>")
            for token in ("@warning_color", app.STATUS_WARN, app.STATUS_COLOURS["light"]["warn"],
                          app.STATUS_COLOURS["dark"]["warn"]):
                css = css.replace(token, "<status-warn>")
            return re.sub(r"\s+", " ", css).strip()

        with open(design, encoding="utf-8") as handle:
            self.assertEqual(normalise(handle.read()), normalise(app.SETTINGS_CSS))
        # The normaliser maps the light literal and the placeholder to one token on both sides, so it alone would
        # pass an app sheet that hardcodes a light value (dark mode would then silently stop applying). The app's
        # sheet must carry each placeholder exactly where expected and no bare light literal at all.
        rules = re.sub(r"/\*.*?\*/", "", app.SETTINGS_CSS, flags=re.S)
        expected = {app.SWITCH_OFF: "switch.wd-switch { background-image: none; background-color: %s; }",
                    app.SWITCH_ON: "switch.wd-switch:checked { background-color: %s; }",
                    app.SWITCH_KNOB: "switch.wd-switch slider { background-color: %s;",
                    app.ERROR: "label.wd-error { color: %s; }"}
        flat = re.sub(r"\s+", " ", rules)
        for placeholder, rule in expected.items():
            self.assertEqual(rules.count(placeholder), 1, placeholder)
            self.assertIn(rule % placeholder, flat)
        literals = {app.SWITCH_COLOURS["light"]["off"], app.SWITCH_COLOURS["light"]["on"],
                    app.SWITCH_COLOURS["light"]["knob"], app.ERROR_COLOURS["light"],
                    app.STATUS_COLOURS["light"]["ok"], app.STATUS_COLOURS["light"]["warn"]}   # #1d7a3c is both
        for literal in literals:
            self.assertNotIn(literal.lower(), rules.lower(), f"{literal} hardcoded in SETTINGS_CSS")
        # style_css swaps in each scheme's own pair, in the right rule.
        for scheme in ("light", "dark"):
            sheet = re.sub(r"\s+", " ", app.style_css(scheme == "dark"))
            sw, err = app.SWITCH_COLOURS[scheme], app.ERROR_COLOURS[scheme]
            for placeholder, value in ((app.SWITCH_OFF, sw["off"]), (app.SWITCH_ON, sw["on"]),
                                       (app.SWITCH_KNOB, sw["knob"]), (app.ERROR, err)):
                self.assertIn(expected[placeholder] % value, sheet, (scheme, placeholder))
            for placeholder in (app.SWITCH_OFF, app.SWITCH_ON, app.SWITCH_KNOB, app.ERROR,
                                app.STATUS_OK, app.STATUS_WARN):
                self.assertNotIn(placeholder, sheet, (scheme, placeholder))
        self.assertEqual(app.STYLE_CSS, app.style_css(False))
        # One provider, at APPLICATION priority, carrying both sheets; the window adds none.
        loader = inspect.getsource(app.DictateApp._load_css)
        self.assertEqual(loader.count("add_provider_for_screen"), 1)
        self.assertEqual(loader.count("CssProvider()"), 1)
        self.assertIn("_reload_css()", loader)
        self.assertIn("STYLE_PROVIDER_PRIORITY_APPLICATION", loader)
        self.assertNotIn("CssProvider", inspect.getsource(app.SettingsWindow.__init__))

    def test_the_status_pair_keeps_its_contrast_in_light_and_dark(self):
        """Owner rule (2026-10-29): status text ≥ 4.5:1 on `@theme_base_color`, light and dark.

        The pairs are the mockup's own (`--k-green` / `--k-orange`), measured against the base each
        theme really uses: Breeze light `#ffffff`, Breeze dark `#141618`, Adwaita dark `#2e2e2e`.
        """
        app = self.app

        def rgb(value: str):
            value = value.lstrip("#")
            return tuple(int(value[index:index + 2], 16) / 255.0 for index in (0, 2, 4))

        light, dark = app.STATUS_COLOURS["light"], app.STATUS_COLOURS["dark"]
        self.assertEqual((light["ok"], light["warn"]), ("#1d7a3c", "#a25a00"))
        self.assertEqual((dark["ok"], dark["warn"]), ("#5fd38d", "#f5b356"))
        for base in ("#ffffff", "#eff0f1"):     # white, and Breeze's own light base (the tightest)
            for name, colour in light.items():
                self.assertGreaterEqual(core.contrast_ratio(rgb(colour), rgb(base)), 4.5,
                                        (name, colour, base))
        for base in ("#141618", "#2e2e2e"):                        # Breeze dark, Adwaita dark
            for name, colour in dark.items():
                self.assertGreaterEqual(core.contrast_ratio(rgb(colour), rgb(base)), 4.5,
                                        (name, colour, base))
        # The tightest measured pair is the warning on Breeze light: 4.60:1 (owner rule: ≥ 4.5).
        self.assertAlmostEqual(core.contrast_ratio(rgb("#a25a00"), rgb("#eff0f1")), 4.603, places=3)
        # Why the pair exists: the design's theme tokens are unreadable on a light base.
        self.assertLess(core.contrast_ratio(rgb("#27ae60"), rgb("#ffffff")), 4.5)   # Breeze
        self.assertLess(core.contrast_ratio(rgb("#2ec27e"), rgb("#ffffff")), 4.5)   # Adwaita
        self.assertLess(core.contrast_ratio(rgb("#f67400"), rgb("#ffffff")), 4.5)   # Breeze warn

    def test_the_status_pair_follows_the_dark_theme(self):
        """GTK3 has no prefer-dark selector, so the sheet is rebuilt for the theme's own switch."""
        import inspect
        app = self.app
        light_sheet, dark_sheet = app.style_css(False), app.style_css(True)
        self.assertIn("color: #1d7a3c;", light_sheet)
        self.assertIn("color: #a25a00;", light_sheet)
        self.assertNotIn("#5fd38d", light_sheet)
        self.assertIn("color: #5fd38d;", dark_sheet)
        self.assertIn("color: #f5b356;", dark_sheet)
        self.assertNotIn("#1d7a3c", dark_sheet)
        for sheet in (light_sheet, dark_sheet):
            self.assertNotIn(app.STATUS_OK, sheet, "a placeholder survived into the sheet")
            self.assertNotIn(app.STATUS_WARN, sheet)
            self.assertNotIn("@success_color", sheet)
            self.assertNotIn("@warning_color", sheet)
        loader = inspect.getsource(app.DictateApp._load_css)
        self.assertIn("notify::gtk-application-prefer-dark-theme", loader)
        self.assertIn("notify::gtk-theme-name", loader)       # a "…-Dark" name flips it too
        self.assertIn("style_css(self._dark)", inspect.getsource(app.DictateApp._reload_css))
        dark_theme = inspect.getsource(app.DictateApp._dark_theme)
        self.assertIn("gtk-application-prefer-dark-theme", dark_theme)
        self.assertIn("status_scheme(", dark_theme)           # the resolved background decides too
        self.assertIn("get_background_color", dark_theme)

    def test_the_status_scheme_follows_the_theme(self):
        """The setting first, then the theme's own surface (a dark theme without the setting)."""
        app = self.app
        self.assertEqual(app.status_scheme(True), "dark")
        self.assertEqual(app.status_scheme(False), "light")
        self.assertEqual(app.status_scheme(False, (1.0, 1.0, 1.0, 1.0)), "light")   # Breeze light
        self.assertEqual(app.status_scheme(False, (0.08, 0.086, 0.094, 1.0)), "dark")  # Breeze dark
        self.assertEqual(app.status_scheme(False, (0.176, 0.176, 0.176, 1.0)), "dark")  # Adwaita dark
        self.assertEqual(app.status_scheme(False, (0.0, 0.0, 0.0, 0.0)), "light",
                         "a theme with no surface keeps the light pair")


# --------------------------------------------------------------------------- portal (S0 spike)
try:
    import gi                                                          # noqa: F401
    gi.require_version("Gio", "2.0")
    from gi.repository import GLib                                     # noqa: E402
    import paste_portal as PORTAL                                      # noqa: E402
except (ImportError, ValueError):                                      # PyGObject/Gio missing
    GLib = None
    PORTAL = None


class FakeTTY:
    """A stdin that is a TTY: the operator typed `yes`, then pressed Enter at the paste step."""

    def __init__(self, *lines):
        self.lines = list(lines)

    def isatty(self):
        return True

    def readline(self):
        return self.lines.pop(0) if self.lines else ""


class FakePortalConnection:
    """A session connection that answers from a script: no bus, no dialog, no keys pressed.

    The default answers are the portal's own: CreateSession returns the deterministic session path,
    Start returns the granted devices. A `respond` entry of `"silent"` never answers (the timeout
    path), and `paths`/`fail` let a test make the request path differ or a call raise. `errors` raises
    a *named* D-Bus error the way the bus delivers one — `{method: (name, message)}`, or
    `(name, message, call_number)` for one specific call — and every recorded call keeps the message
    type it was sent with, so a wrong wire signature is assertable.
    """

    def __init__(self, *, unique_name=":1.42", owned=True, version=2, devices=7,
                 restore_token="", responses=None, paths=None, fail=None, errors=None):
        self.unique_name = unique_name
        self.owned = owned
        self.version = version
        self.devices = devices
        self.restore_token = restore_token
        self.responses = dict(responses or {})
        self.paths = dict(paths or {})
        self.fail = dict(fail or {})
        self.errors = dict(errors or {})
        self.calls = []
        self.subscriptions = {}
        self.subscribed_paths = []
        self.pending = []
        self.counts = {}
        self.unsubscribed = []
        self._next = 1

    # -- Gio.DBusConnection surface ---------------------------------------
    def get_unique_name(self):
        return self.unique_name

    def signal_subscribe(self, sender, interface, member, path, arg0, flags, callback,
                         user_data=None):
        subscription = self._next
        self._next += 1
        self.subscriptions[subscription] = (path, callback)
        self.subscribed_paths.append(path)
        self.deliver(path)                       # a queued Response can only reach a subscriber
        return subscription

    def signal_unsubscribe(self, subscription):
        self.unsubscribed.append(subscription)
        self.subscriptions.pop(subscription, None)

    def emit(self, path, code, results):
        """Deliver one Response to every subscriber of `path`; returns how many were reached."""
        variants = {}
        for key, value in (results or {}).items():
            if isinstance(value, bool):
                variants[key] = GLib.Variant("b", value)
            elif isinstance(value, int):
                variants[key] = GLib.Variant("u", value)
            elif isinstance(value, str):
                variants[key] = GLib.Variant("s", value)
            else:
                variants[key] = GLib.Variant("a(ua{sv})", value)
        reached = 0
        for _subscription, (sub_path, callback) in list(self.subscriptions.items()):
            if sub_path == path:
                reached += 1
                callback(self, PORTAL.PORTAL_BUS, path, PORTAL.REQUEST_IFACE, "Response",
                         GLib.Variant("(ua{sv})", (code, variants)))
        return reached

    def deliver(self, path):
        """A signal that nobody subscribed to yet is lost — as on the real bus."""
        for item in list(self.pending):
            if item[0] == path and self.emit(*item):
                self.pending.remove(item)

    def call_sync(self, bus_name, object_path, interface_name, method_name, parameters,
                  reply_type, flags, timeout_msec, cancellable=None):
        params = parameters.unpack() if parameters is not None else ()
        signature = parameters.get_type_string() if parameters is not None else ""
        child_types = ()
        if parameters is not None:                    # `i` keysym vs `u` is only visible in the type
            child_types = tuple(parameters.get_child_value(index).get_type_string()
                                for index in range(parameters.n_children()))
        self.calls.append(SimpleNamespace(path=object_path, interface=interface_name,
                                          method=method_name, params=params,
                                          signature=signature, child_types=child_types,
                                          flags=flags, timeout_ms=timeout_msec))
        count = self.counts.get(method_name, 0) + 1
        self.counts[method_name] = count
        if self.fail.get(method_name) == count:
            raise GLib.Error(f"{method_name} failed on purpose")
        named = self.errors.get(method_name)          # (name, message[, call number])
        if named is not None and (named[2] if len(named) > 2 else 1) == count:
            raise GLib.Error(f"GDBus.Error:{named[0]}: {named[1]}")
        if interface_name == "org.freedesktop.DBus" and method_name == "NameHasOwner":
            return GLib.Variant("(b)", (self.owned,))
        if interface_name == PORTAL.PROPERTIES_IFACE:
            values = {"version": self.version, "AvailableDeviceTypes": self.devices}
            return GLib.Variant("(v)", (GLib.Variant("u", values[params[1]]),))
        if method_name == "Close":                    # Request.Close / Session.Close
            return GLib.Variant("()", ())
        if method_name == "NotifyKeyboardKeysym":
            return GLib.Variant("()", ())
        if interface_name != PORTAL.RD_IFACE:
            raise AssertionError(f"unexpected call {interface_name}.{method_name}")
        options = params[-1] if params and isinstance(params[-1], dict) else {}
        path = self.paths.get(method_name) or PORTAL.request_path(
            self.unique_name, options.get("handle_token", ""))
        scripted = self.responses.get(method_name, "default")
        if scripted != "silent":
            code, results = (self.default_results(method_name, params)
                             if scripted == "default" else scripted)
            self.pending.append((path, code, results))
            self.deliver(path)                        # only a pre-registered subscriber sees it
        return GLib.Variant("(o)", (path,))

    def default_results(self, method_name, params):
        if method_name == "CreateSession":
            token = params[0].get("session_handle_token", "")
            return 0, {"session_handle": PORTAL.session_path(self.unique_name, token)}
        if method_name == "Start":
            return 0, {"devices": self.devices, "restore_token": self.restore_token,
                       "clipboard_enabled": False, "streams": []}
        return 0, {}

    # -- assertions' helpers ---------------------------------------------
    def keysyms(self):
        return [(call.params[2], call.params[3]) for call in self.calls
                if call.method == "NotifyKeyboardKeysym"]


@unittest.skipIf(PORTAL is None, "PyGObject/Gio is not installed — the portal spike needs it")
class PortalProbeTests(SandboxCase):
    def test_request_and_session_path_arithmetic(self):
        self.assertEqual(PORTAL.request_path(":1.42", "tok"),
                         "/org/freedesktop/portal/desktop/request/1_42/tok")
        self.assertEqual(PORTAL.session_path(":1.7", "s"),
                         "/org/freedesktop/portal/desktop/session/1_7/s")

    def test_probe_is_available_with_version_2_and_the_keyboard_bit(self):
        found = PORTAL.probe(FakePortalConnection())
        self.assertTrue(found.available)
        self.assertEqual((found.version, found.devices), (2, 7))
        self.assertTrue(found.keyboard)
        self.assertEqual(found.reason, "")

    def test_probe_without_the_portal_is_not_available(self):
        connection = FakePortalConnection(owned=False)
        found = PORTAL.probe(connection)
        self.assertFalse(found.available)
        self.assertIn("not running", found.reason)
        self.assertEqual(connection.calls[0].method, "NameHasOwner")
        self.assertEqual(connection.calls[0].flags, PORTAL.NO_AUTO_START)

    def test_probe_with_version_1_is_the_gate(self):
        found = PORTAL.probe(FakePortalConnection(version=1))
        self.assertFalse(found.available)
        self.assertEqual(found.version, 1)
        self.assertIn("< 2", found.reason)

    def test_probe_without_the_keyboard_device_bit_is_the_gate(self):
        found = PORTAL.probe(FakePortalConnection(devices=6))
        self.assertFalse(found.available)
        self.assertFalse(found.keyboard)
        self.assertIn("no keyboard bit", found.reason)

    def test_the_kde_backend_check_is_a_read_only_name_query(self):
        class FakeNames:
            def __init__(self, owned):
                self.owned = owned
                self.calls = []

            def call_sync(self, bus_name, path, interface, method, parameters, reply_type,
                          flags, timeout, cancellable):
                self.calls.append((interface, method, parameters.unpack(), flags))
                return GLib.Variant("(b)", (self.owned,))

        os.environ["DBUS_SESSION_BUS_ADDRESS"] = "unix:path=/tmp/fake-bus"
        self.addCleanup(os.environ.pop, "DBUS_SESSION_BUS_ADDRESS", None)
        owned = FakeNames(True)
        self.assertTrue(PORTAL.kde_backend_running(connect=lambda: owned))
        self.assertEqual(owned.calls, [("org.freedesktop.DBus", "NameHasOwner",
                                        (PORTAL.KDE_BACKEND_BUS,), PORTAL.NO_AUTO_START)])
        self.assertFalse(PORTAL.kde_backend_running(connect=lambda: FakeNames(False)))

    def test_the_kde_backend_check_never_starts_a_bus(self):
        # No bus address: a connected call would autolaunch one, so none is made.
        os.environ.pop("DBUS_SESSION_BUS_ADDRESS", None)
        called = []
        self.assertFalse(PORTAL.kde_backend_running(connect=lambda: called.append(True)))
        self.assertEqual(called, [])


@unittest.skipIf(PORTAL is None, "PyGObject/Gio is not installed — the portal spike needs it")
class PortalTokenTests(SandboxCase):
    def test_round_trip_is_0600_json(self):
        self.assertTrue(PORTAL.write_token("tok-1"))
        payload = PORTAL.read_token()
        self.assertEqual(payload["restore_token"], "tok-1")
        self.assertEqual(payload["persist_mode"], 2)
        self.assertEqual(stat.S_IMODE(os.stat(PORTAL.token_path()).st_mode), 0o600)
        self.assertEqual(os.path.dirname(PORTAL.token_path()), core.state_dir())

    def test_a_0644_token_is_repaired_not_trusted(self):
        PORTAL.write_token("tok-2")
        os.chmod(PORTAL.token_path(), 0o644)
        self.assertEqual(PORTAL.read_token()["restore_token"], "tok-2")
        self.assertEqual(stat.S_IMODE(os.stat(PORTAL.token_path()).st_mode), 0o600)

    def test_bad_json_is_ignored_and_never_raises(self):
        os.makedirs(core.state_dir(), exist_ok=True)
        with open(PORTAL.token_path(), "w", encoding="utf-8") as handle:
            handle.write("{not json")
        os.chmod(PORTAL.token_path(), 0o600)
        self.assertIsNone(PORTAL.read_token())

    def test_missing_and_deleted_tokens(self):
        self.assertIsNone(PORTAL.read_token())
        PORTAL.write_token("tok-3")
        self.assertTrue(PORTAL.delete_token())
        self.assertFalse(PORTAL.delete_token())
        self.assertIsNone(PORTAL.read_token())


@unittest.skipIf(PORTAL is None, "PyGObject/Gio is not installed — the portal spike needs it")
class PortalSessionTests(SandboxCase):
    def open_session(self, connection, restore_token="", **kwargs):
        kwargs.setdefault("start_timeout", 2.0)      # a regression fails fast, not after 120 s
        portal = PORTAL.Portal(connection, out=io.StringIO(), **kwargs)
        return portal, portal.open(restore_token)

    def test_create_select_start_option_shapes(self):
        connection = FakePortalConnection()
        _portal, opened = self.open_session(connection)
        self.assertEqual(opened.error, "")
        self.assertEqual(opened.response, 0)
        self.assertEqual(opened.devices, 7)
        calls = {call.method: call for call in connection.calls}
        create = calls["CreateSession"].params[0]
        self.assertIn("handle_token", create)
        self.assertIn("session_handle_token", create)
        session, options = calls["SelectDevices"].params
        self.assertEqual(session, opened.session)
        self.assertEqual(options["types"], PORTAL.DEVICE_KEYBOARD)
        self.assertEqual(options["persist_mode"], 2)
        self.assertNotIn("restore_token", options)          # nothing stored yet
        start_session, parent, start_options = calls["Start"].params
        self.assertEqual(start_session, opened.session)
        self.assertEqual(parent, "")                        # no parent window: a dialog of its own
        self.assertEqual(list(start_options), ["handle_token"])

    def test_the_stored_token_is_sent_to_select_devices(self):
        connection = FakePortalConnection()
        _portal, opened = self.open_session(connection, restore_token="saved-token")
        select = [call for call in connection.calls if call.method == "SelectDevices"][0]
        self.assertEqual(select.params[1]["restore_token"], "saved-token")
        self.assertEqual(opened.restore_token, "")

    def test_a_rotated_token_comes_back_in_the_results(self):
        connection = FakePortalConnection(restore_token="rotated-token")
        _portal, opened = self.open_session(connection, restore_token="saved-token")
        self.assertEqual(opened.restore_token, "rotated-token")

    def test_response_0_is_ok_1_is_cancelled_2_is_other(self):
        for code in (PORTAL.RESPONSE_OK, PORTAL.RESPONSE_CANCELLED, PORTAL.RESPONSE_OTHER):
            connection = FakePortalConnection(responses={"Start": (code, {"devices": 0})})
            _portal, opened = self.open_session(connection)
            self.assertEqual(opened.response, code)
            if code == PORTAL.RESPONSE_OK:
                self.assertEqual(opened.error, "")
            else:
                self.assertTrue(opened.error, f"response {code} must be an error")
                self.assertIn(PORTAL.response_name(code), opened.error)

    def test_a_timeout_closes_the_request(self):
        connection = FakePortalConnection(responses={"Start": "silent"})
        _portal, opened = self.open_session(connection, start_timeout=0.05)
        self.assertEqual(opened.response, None)
        self.assertEqual(opened.error, "timeout")
        closed = [(call.method, call.path) for call in connection.calls if call.method == "Close"]
        self.assertEqual(len(closed), 1, "exactly one Request.Close")
        self.assertEqual(closed[0][0], "Close")
        self.assertIn("/org/freedesktop/portal/desktop/request/1_42/", closed[0][1])

    def test_the_returned_request_path_replaces_the_guess(self):
        other = "/org/freedesktop/portal/desktop/request/1_42/someone_else"
        connection = FakePortalConnection(paths={"Start": other})
        _portal, opened = self.open_session(connection)
        self.assertEqual(opened.response, 0)
        self.assertTrue(connection.unsubscribed, "the guessed path is dropped")
        self.assertIn(other, connection.subscribed_paths)

    def test_a_later_response_reaches_the_replacement_subscription(self):
        """KDE may answer on the path it returned, not on the guessed one: still delivered."""
        other = "/org/freedesktop/portal/desktop/request/1_42/late"
        connection = FakePortalConnection(paths={"Start": other},
                                          responses={"Start": "silent"})
        portal = PORTAL.Portal(connection, out=io.StringIO(), start_timeout=0.05)
        reply = portal.request("Start", GLib.Variant("(osa{sv})", ("/s", "", {})),
                               "whisper_dictate_s0_start", reply_type=GLib.VariantType("(o)"),
                               timeout_sec=0.05)
        self.assertEqual(reply.error, "timeout")
        self.assertEqual(reply.request, other)


@unittest.skipIf(PORTAL is None, "PyGObject/Gio is not installed — the portal spike needs it")
class PortalErrorTextTests(SandboxCase):
    """A refusal must read like one: the D-Bus error name says who refused."""

    def test_a_remote_error_keeps_its_name(self):
        exc = GLib.Error('GDBus.Error:org.freedesktop.DBus.Error.InvalidArgs: Type of message, '
                         '"(oa{sv}uu)", does not match expected type "(oa{sv}iu)"')
        self.assertEqual(PORTAL.error_name(exc), "org.freedesktop.DBus.Error.InvalidArgs")
        self.assertEqual(PORTAL.describe_error(exc),
                         'org.freedesktop.DBus.Error.InvalidArgs: Type of message, "(oa{sv}uu)", '
                         'does not match expected type "(oa{sv}iu)"')

    def test_a_local_error_has_no_name_and_is_printed_as_is(self):
        exc = GLib.Error("something broke here")
        self.assertEqual(PORTAL.error_name(exc), "")
        self.assertEqual(PORTAL.describe_error(exc), "something broke here")


@unittest.skipIf(PORTAL is None, "PyGObject/Gio is not installed — the portal spike needs it")
class PortalChordTests(SandboxCase):
    def test_the_keysym_message_uses_the_portal_signature(self):
        """`NotifyKeyboardKeysym(o, a{sv}, i keysym, u state)` — the keysym is a **signed** int.

        `(oa{sv}uu)` made xdg-desktop-portal answer `org.freedesktop.DBus.Error.InvalidArgs`, so the
        owner's first S0 run said only "a chord did not go out". This is the assertion that catches
        it without a portal: the message type is what the bus checks, not the unpacked values.
        """
        connection = FakePortalConnection()
        self.assertEqual(PORTAL.send_chord(connection, "/session/1", "ctrl+v",
                                           sleep=lambda _seconds: None), "")
        self.assertEqual(len(connection.calls), 4)
        for call in connection.calls:
            self.assertEqual(call.method, "NotifyKeyboardKeysym")
            self.assertEqual(call.signature, PORTAL.KEY_SYMBOL_SIGNATURE)
            self.assertEqual(call.signature, "(oa{sv}iu)")
            self.assertEqual(call.child_types, ("o", "a{sv}", "i", "u"))

    def test_both_chords_send_exactly_eight_keysyms_with_gaps(self):
        connection = FakePortalConnection()
        sleeps = []
        for pattern in ("ctrl+v", "shift+insert"):
            self.assertEqual(PORTAL.send_chord(connection, "/session/1", pattern,
                                               sleep=sleeps.append), "")
        self.assertEqual(connection.keysyms(), [
            (PORTAL.KEY_CTRL_L, 1), (PORTAL.KEY_V, 1),
            (PORTAL.KEY_V, 0), (PORTAL.KEY_CTRL_L, 0),
            (PORTAL.KEY_SHIFT_L, 1), (PORTAL.KEY_INSERT, 1),
            (PORTAL.KEY_INSERT, 0), (PORTAL.KEY_SHIFT_L, 0),
        ])
        self.assertEqual(sleeps, [PORTAL.CHORD_GAP_SEC] * 6)
        self.assertEqual({call.params[0] for call in connection.calls
                          if call.method == "NotifyKeyboardKeysym"}, {"/session/1"})

    def test_a_failed_chord_still_releases_the_modifier(self):
        connection = FakePortalConnection(fail={"NotifyKeyboardKeysym": 2})
        error = PORTAL.send_chord(connection, "/session/1", "ctrl+v",
                                  sleep=lambda _seconds: None)
        self.assertTrue(error)
        self.assertEqual(connection.keysyms(), [
            (PORTAL.KEY_CTRL_L, 1), (PORTAL.KEY_V, 1),      # the second call raised
            (PORTAL.KEY_V, 0), (PORTAL.KEY_CTRL_L, 0),      # released anyway
        ])

    def test_the_chord_budget_is_five_seconds(self):
        connection = FakePortalConnection()
        PORTAL.send_chord(connection, "/session/1", "ctrl+v", sleep=lambda _seconds: None)
        timeouts = {call.timeout_ms for call in connection.calls}
        self.assertEqual(timeouts, {PORTAL.CHORD_TIMEOUT_MS})


@unittest.skipIf(PORTAL is None, "PyGObject/Gio is not installed — the portal spike needs it")
class PortalSelftestTests(SandboxCase):
    def run_spike(self, connection, *, restore=False, paste=True, stdin=None, clipboard=None,
                  start_timeout=PORTAL.START_TIMEOUT_SEC):
        stream = io.StringIO()
        code = PORTAL.selftest(stream=stream, restore=restore, paste=paste,
                               connection=connection, stdin=stdin, clipboard=clipboard,
                               start_timeout=start_timeout, sleep=lambda _seconds: None,
                               flatpak_text="")
        return code, stream.getvalue()

    def assert_verdict(self, output, verdict, **fields):
        """The spike must end with exactly one `S0 RESULT` block carrying the given fields."""
        lines = [line for line in output.splitlines() if line.strip()]
        starts = [i for i, line in enumerate(lines) if line.startswith("S0 RESULT ")]
        self.assertEqual(len(starts), 1, f"exactly one verdict block:\n{output}")
        self.assertEqual(lines[starts[0]], f"S0 RESULT {verdict}", output)
        for key, value in fields.items():
            self.assertIn(f"  {key}={value}", lines, output)
        if verdict == "FAIL":
            self.assertTrue(any(line.startswith("  reason: ") for line in lines), output)

    def test_without_a_session_bus_it_aborts_before_any_consent(self):
        """The sandbox pops the bus address, so this is also the 'no portal here' proof."""
        code, output = self.run_spike(None, stdin=FakeTTY("yes\n"))
        self.assertEqual(code, core.EXIT_USAGE)
        self.assertIn("no session bus", output)
        self.assertNotIn("Type yes", output)
        self.assert_verdict(output, "FAIL", **{"grant-keyboard": "no", "restore": "not-tested"})

    def test_it_refuses_when_stdin_is_not_a_tty(self):
        connection = FakePortalConnection()
        code, output = self.run_spike(connection, stdin=io.StringIO("yes\n"))
        self.assertEqual(code, core.EXIT_USAGE)
        self.assertIn("not a TTY", output)
        self.assertNotIn("Start", [call.method for call in connection.calls])
        self.assert_verdict(output, "FAIL")

    def test_it_refuses_without_a_typed_yes(self):
        connection = FakePortalConnection()
        code, output = self.run_spike(connection, stdin=FakeTTY("y\n"))
        self.assertEqual(code, core.EXIT_USAGE)
        self.assertIn("not confirmed", output)
        self.assertNotIn("Start", [call.method for call in connection.calls])

    def test_the_full_spike_pastes_the_marker_twice_and_closes_the_session(self):
        connection = FakePortalConnection()
        clipboard = []
        code, output = self.run_spike(connection, stdin=FakeTTY("yes\n", "\n", "yes\n"),
                                      clipboard=clipboard.append)
        self.assertEqual(code, core.EXIT_OK, output)
        self.assertIn("PROBE available=true version=2 devices=7 keyboard=true", output)
        self.assertIn("START waiting…", output)
        self.assertIn("START response=0 devices=7 restore_token=absent", output)
        self.assertIn("OUR-GRANT devices=7 keyboard=yes clipboard=false streams=0", output)
        self.assertIn("KEYBOARD-ONLY=no", output)
        self.assertIn("NOTE AvailableDeviceTypes=7 in PROBE is the portal's capability", output)
        self.assertIn("MARKER WHISPER-DICTATE PORTAL TEST ", output)
        self.assertIn("Did the marker appear twice in the focused window? [y/N]", output)
        self.assertIn("PASTE-RESULT ok", output)
        self.assertIn("SESSION closed", output)
        self.assertNotIn("ABORT", output)
        self.assert_verdict(output, "PASS", **{"grant-keyboard": "yes", "paste": "ok"})
        self.assertEqual(len(clipboard), 1)
        self.assertTrue(clipboard[0].startswith("WHISPER-DICTATE PORTAL TEST "))
        self.assertEqual(len(connection.keysyms()), 8)
        self.assertEqual(connection.counts["Start"], 1)

    def test_the_verdict_block_is_the_last_thing_printed(self):
        connection = FakePortalConnection()
        _code, output = self.run_spike(connection, stdin=FakeTTY("yes\n", "\n", "y\n"),
                                       clipboard=lambda _text: None)
        self.assertEqual(output.strip().splitlines()[-1].strip(), "paste=ok")

    def test_a_keys_only_grant_says_keyboard_only_yes(self):
        connection = FakePortalConnection(
            responses={"Start": (0, {"devices": PORTAL.DEVICE_KEYBOARD,
                                     "clipboard_enabled": False, "streams": []})})
        code, output = self.run_spike(connection, stdin=FakeTTY("yes\n", "\n", "y\n"),
                                      clipboard=lambda _text: None)
        self.assertEqual(code, core.EXIT_OK, output)
        self.assertIn("OUR-GRANT devices=1 keyboard=yes clipboard=false streams=0", output)
        self.assertIn("KEYBOARD-ONLY=yes", output)
        self.assertNotIn("WARN  we asked types=1", output)
        self.assert_verdict(output, "PASS", **{"grant-keyboard": "yes", "paste": "ok"})

    def test_a_wider_grant_warns_but_still_has_the_keyboard(self):
        connection = FakePortalConnection()                     # Start grants devices=7
        code, output = self.run_spike(connection, stdin=FakeTTY("yes\n", "\n", "y\n"),
                                      clipboard=lambda _text: None)
        self.assertEqual(code, core.EXIT_OK, output)
        self.assertIn("WARN  we asked types=1 (keys only) but the grant is devices=7", output)
        self.assert_verdict(output, "PASS", **{"grant-keyboard": "yes"})

    def test_a_grant_without_the_keyboard_bit_is_the_d7_abort(self):
        connection = FakePortalConnection(responses={"Start": (0, {"devices": 6})})
        code, output = self.run_spike(connection, stdin=FakeTTY("yes\n"), paste=False)
        self.assertEqual(code, core.EXIT_USAGE)
        self.assertIn("ABORT-D7", output)
        self.assertIn("KEYBOARD-ONLY=no", output)
        self.assertEqual(connection.keysyms(), [])
        self.assertIn("Close", [call.method for call in connection.calls])   # session released
        self.assert_verdict(output, "FAIL", **{"grant-keyboard": "no"})

    def test_restore_proves_there_is_no_dialog_and_rotates_the_token(self):
        PORTAL.write_token("saved-token")
        connection = FakePortalConnection(restore_token="rotated-token")
        code, output = self.run_spike(connection, restore=True, paste=False,
                                      stdin=FakeTTY("yes\n"))
        self.assertEqual(code, core.EXIT_OK, output)
        self.assertIn("RESTORE no-dialog=true", output)
        self.assertEqual(PORTAL.read_token()["restore_token"], "rotated-token")
        self.assert_verdict(output, "PASS", restore="yes", paste="unconfirmed")

    def test_a_restore_the_portal_refused_is_not_a_proven_restore(self):
        PORTAL.write_token("saved-token")
        connection = FakePortalConnection(responses={"Start": (PORTAL.RESPONSE_CANCELLED, {})})
        code, output = self.run_spike(connection, restore=True, paste=False,
                                      stdin=FakeTTY("yes\n"))
        self.assertEqual(code, core.EXIT_USAGE)
        self.assertIn("ABORT  Start response=1", output)
        self.assert_verdict(output, "FAIL", restore="no")

    def test_restore_without_a_token_aborts_before_the_dialog(self):
        connection = FakePortalConnection()
        code, output = self.run_spike(connection, restore=True, stdin=FakeTTY("yes\n"))
        self.assertEqual(code, core.EXIT_USAGE)
        self.assertIn("--restore needs a stored token", output)
        self.assertNotIn("Start", [call.method for call in connection.calls])
        self.assert_verdict(output, "FAIL", restore="not-tested")

    def test_no_paste_still_opens_the_session_and_never_touches_the_clipboard(self):
        connection = FakePortalConnection()
        clipboard = []
        code, output = self.run_spike(connection, paste=False, stdin=FakeTTY("yes\n"),
                                      clipboard=clipboard.append)
        self.assertEqual(code, core.EXIT_OK, output)
        self.assertIn("--no-paste", output)
        self.assertIn("PASTE-RESULT unconfirmed (--no-paste", output)
        self.assertIn("note: the paste was not confirmed", output)
        self.assertEqual(clipboard, [])
        self.assertEqual(connection.keysyms(), [])
        self.assert_verdict(output, "PASS", paste="unconfirmed")

    def test_a_no_answer_is_a_failed_s0(self):
        connection = FakePortalConnection()
        code, output = self.run_spike(connection, stdin=FakeTTY("yes\n", "\n", "n\n"),
                                      clipboard=lambda _text: None)
        self.assertEqual(code, core.EXIT_USAGE, output)
        self.assertIn("PASTE-RESULT failed", output)
        self.assert_verdict(output, "FAIL", paste="failed")
        self.assertIn("reason: the marker did not appear twice", output)

    def test_an_empty_answer_is_a_failed_s0(self):
        connection = FakePortalConnection()
        code, output = self.run_spike(connection, stdin=FakeTTY("yes\n", "\n", "\n"),
                                      clipboard=lambda _text: None)
        self.assertEqual(code, core.EXIT_USAGE, output)
        self.assertIn("PASTE-RESULT failed", output)
        self.assert_verdict(output, "FAIL", paste="failed")

    def test_a_chord_failure_is_a_failed_s0(self):
        connection = FakePortalConnection(fail={"NotifyKeyboardKeysym": 2})
        code, output = self.run_spike(connection, stdin=FakeTTY("yes\n", "\n"),
                                      clipboard=lambda _text: None)
        self.assertEqual(code, core.EXIT_USAGE, output)
        self.assertIn("PASTE ctrl+v failed", output)
        self.assertIn("PASTE-RESULT failed", output)
        self.assert_verdict(output, "FAIL", paste="failed")

    def test_an_invalid_args_refusal_names_the_error_in_the_verdict(self):
        """The owner's S0 failure: the fix is visible in the copy, not only in the verdict."""
        connection = FakePortalConnection(errors={"NotifyKeyboardKeysym": (
            "org.freedesktop.DBus.Error.InvalidArgs",
            'Type of message, "(oa{sv}uu)", does not match expected type "(oa{sv}iu)"')})
        code, output = self.run_spike(connection, stdin=FakeTTY("yes\n", "\n"),
                                      clipboard=lambda _text: None)
        self.assertEqual(code, core.EXIT_USAGE, output)
        self.assertIn("PASTE ctrl+v failed: NotifyKeyboardKeysym -> "
                      "org.freedesktop.DBus.Error.InvalidArgs: Type of message", output)
        self.assertIn("PASTE-RESULT failed", output)
        self.assertIn("reason: a chord did not go out — ctrl+v: NotifyKeyboardKeysym -> "
                      "org.freedesktop.DBus.Error.InvalidArgs", output)
        self.assert_verdict(output, "FAIL", paste="failed")
        self.assertNotIn("Did the marker appear twice", output,
                         "nothing went out, so the owner is not asked whether it appeared")

    def test_the_chords_go_to_the_session_start_returned(self):
        connection = FakePortalConnection()
        expected = PORTAL.session_path(":1.42", "whisper_dictate_s0_session")
        _code, output = self.run_spike(connection, stdin=FakeTTY("yes\n", "\n", "y\n"),
                                       clipboard=lambda _text: None)
        self.assertIn(f"CREATE session={expected}", output)
        notified = [call for call in connection.calls if call.method == "NotifyKeyboardKeysym"]
        self.assertEqual(len(notified), 8)
        self.assertEqual({call.params[0] for call in notified}, {expected},
                         "every keysym call carries the session handle Start succeeded on")

    def test_a_run_without_a_clipboard_is_unconfirmed_not_failed(self):
        connection = FakePortalConnection()
        code, output = self.run_spike(connection, stdin=FakeTTY("yes\n"))
        self.assertEqual(code, core.EXIT_OK, output)
        self.assertIn("PASTE skipped: no clipboard available", output)
        self.assertIn("PASTE-RESULT unconfirmed (no clipboard", output)
        self.assert_verdict(output, "PASS", paste="unconfirmed")


@unittest.skipIf(PORTAL is None, "PyGObject/Gio is not installed — the portal spike needs it")
class PortalPasteAnswerTests(SandboxCase):
    """The paste question itself: only a TTY can be asked, and only `y` counts as proof."""

    def ask(self, stdin):
        lines = []
        answer = PORTAL._ask_paste(stdin, lines.append)
        return answer, "\n".join(lines)

    def test_yes_and_y_are_ok(self):
        for line in ("y\n", "yes\n", "Y\n"):
            answer, output = self.ask(FakeTTY(line))
            self.assertEqual(answer, "ok", line)
            self.assertIn("PASTE-RESULT ok", output)

    def test_no_enter_and_eof_are_failed(self):
        for lines in (("n\n",), ("\n",), ()):
            answer, output = self.ask(FakeTTY(*lines))
            self.assertEqual(answer, "failed", lines)
            self.assertIn("PASTE-RESULT failed", output)

    def test_without_a_tty_the_prompt_is_skipped(self):
        answer, output = self.ask(io.StringIO("y\n"))
        self.assertEqual(answer, "unconfirmed")
        self.assertIn("PASTE-RESULT unconfirmed", output)
        self.assertNotIn("[y/N]", output)
        self.assertEqual(self.ask(None)[0], "unconfirmed")


@unittest.skipIf(PORTAL is None, "PyGObject/Gio is not installed — the portal spike needs it")
class PortalCountdownTests(SandboxCase):
    """Enter only *starts* a countdown: the owner refocuses during it, so the chord lands there.

    The failure this prevents: the prompt used to ask for Enter *after* focusing the target, and
    pressing Enter pulls focus back to the terminal, so the marker went into the terminal.
    """

    def spike(self, *, delay=None, clipboard=None, stdin=None, sleep=None):
        connection = FakePortalConnection()
        stream = io.StringIO()
        code = PORTAL.selftest(stream=stream, connection=connection,
                               stdin=stdin or FakeTTY("yes\n", "\n", "y\n"),
                               clipboard=clipboard or (lambda _text: None),
                               start_timeout=2.0, sleep=sleep or (lambda _seconds: None),
                               flatpak_text="", delay=delay)
        return code, stream.getvalue(), connection

    def test_the_countdown_counts_five_to_one_and_the_chords_follow(self):
        code, output, connection = self.spike(delay=5)
        self.assertEqual(code, core.EXIT_OK, output)
        self.assertIn("PASTE  Focus the target text field now — pasting in 5…", output)
        positions = [output.index("pasting in 5…")]
        for remaining in (4, 3, 2, 1):
            positions.append(output.index(f"PASTE  {remaining}…"))
        self.assertEqual(positions, sorted(positions), f"the ticks are out of order:\n{output}")
        self.assertNotIn("PASTE  0…", output)
        self.assertLess(positions[-1], output.index("PASTE sending ctrl+v"),
                        "the last tick comes before the first chord")
        self.assertEqual(len(connection.keysyms()), 8)

    def test_the_marker_is_on_the_clipboard_before_the_countdown_starts(self):
        clipboard = []
        _code, output, _connection = self.spike(delay=3, clipboard=clipboard.append)
        self.assertEqual(len(clipboard), 1)
        self.assertTrue(clipboard[0].startswith("WHISPER-DICTATE PORTAL TEST "))
        self.assertLess(output.index("PASTE marker on the clipboard"),
                        output.index("pasting in 3…"))

    def test_no_chord_goes_out_while_the_countdown_runs(self):
        connection = FakePortalConnection()
        marks = []

        def sleep(seconds):
            marks.append((seconds, len(connection.keysyms())))

        code, output, _connection = self.spike(delay=5, sleep=sleep)
        self.assertEqual(code, core.EXIT_OK, output)
        ticks = [mark for mark in marks if mark[0] == 1]
        self.assertEqual(len(ticks), 5, f"one tick per second, got {marks}")
        self.assertEqual({sent for _seconds, sent in ticks}, {0},
                         "a keysym went out before the countdown finished")
        self.assertEqual(len(marks), 5 + 3 + 3, "the ticks, then three gaps per chord")

    def test_a_zero_delay_sends_at_once_without_ticks(self):
        code, output, connection = self.spike(delay=0)
        self.assertEqual(code, core.EXIT_OK, output)
        self.assertNotIn("pasting in", output)
        self.assertIn("PASTE_DELAY_SEC=0", output)
        self.assertLess(output.index("press Enter here"), output.index("PASTE sending ctrl+v"))
        self.assertEqual(len(connection.keysyms()), 8)

    def test_paste_delay_reads_the_environment_and_clamps(self):
        self.assertEqual(PORTAL.paste_delay({}), PORTAL.PASTE_DELAY_SEC)
        self.assertEqual(PORTAL.paste_delay({}, default=7), 7)
        self.assertEqual(PORTAL.paste_delay({"PASTE_DELAY_SEC": "3"}), 3)
        self.assertEqual(PORTAL.paste_delay({"PASTE_DELAY_SEC": "0"}), 0)
        self.assertEqual(PORTAL.paste_delay({"PASTE_DELAY_SEC": "-4"}), 0)
        self.assertEqual(PORTAL.paste_delay({"PASTE_DELAY_SEC": "9999"}),
                         PORTAL.PASTE_DELAY_MAX_SEC)
        self.assertEqual(PORTAL.paste_delay({"PASTE_DELAY_SEC": "soon"}),
                         PORTAL.PASTE_DELAY_SEC)
        self.assertEqual(PORTAL.paste_delay({"PASTE_DELAY_SEC": "   "}), PORTAL.PASTE_DELAY_SEC)

    def test_the_countdown_prints_one_tick_per_second_and_nothing_at_zero(self):
        lines, sleeps = [], []
        PORTAL.countdown(lines.append, 0, sleeps.append)
        self.assertEqual((lines, sleeps), ([], []))
        PORTAL.countdown(lines.append, 3, sleeps.append)
        self.assertEqual(lines, ["PASTE  Focus the target text field now — pasting in 3…",
                                 "PASTE  2…", "PASTE  1…"])
        self.assertEqual(sleeps, [1, 1, 1])


@unittest.skipIf(PORTAL is None, "PyGObject/Gio is not installed — the portal spike needs it")
class PortalOutcomeTests(SandboxCase):
    def test_the_verdict_needs_the_keyboard_bit(self):
        self.assertFalse(PORTAL.S0Outcome(restore="yes", paste="ok").passed)

    def test_a_dialog_on_restore_fails(self):
        outcome = PORTAL.S0Outcome(grant_keyboard=True, restore="no", paste="ok",
                                   reason="a dialog appeared again")
        self.assertFalse(outcome.passed)
        self.assertEqual(outcome.report()[0], "S0 RESULT FAIL")
        self.assertIn("  reason: a dialog appeared again", outcome.report())

    def test_a_failed_paste_fails_and_unconfirmed_does_not(self):
        self.assertFalse(PORTAL.S0Outcome(grant_keyboard=True, paste="failed").passed)
        self.assertTrue(PORTAL.S0Outcome(grant_keyboard=True, paste="unconfirmed").passed)
        self.assertTrue(PORTAL.S0Outcome(grant_keyboard=True, restore="yes", paste="ok").passed)


# A real `('KDE', 1, <[byte …]>)` grant from this machine (org.kde.konsole, asked for keys only).
KDE_GRANT_DATA = (
    "('KDE', 1, <[byte 0x00, 0x00, 0x00, 0x03, 0x00, 0x00, 0x00, 0x20, 0x00, 0x63, 0x00, 0x6c, "
    "0x00, 0x69, 0x00, 0x70, 0x00, 0x62, 0x00, 0x6f, 0x00, 0x61, 0x00, 0x72, 0x00, 0x64, 0x00, "
    "0x45, 0x00, 0x6e, 0x00, 0x61, 0x00, 0x62, 0x00, 0x6c, 0x00, 0x65, 0x00, 0x64, 0x00, 0x00, "
    "0x00, 0x01, 0x00, 0x00, 0x00, 0x00, 0x00, 0x0e, 0x00, 0x64, 0x00, 0x65, 0x00, 0x76, 0x00, "
    "0x69, 0x00, 0x63, 0x00, 0x65, 0x00, 0x73, 0x00, 0x00, 0x00, 0x03, 0x00, 0x00, 0x00, 0x00, "
    "0x01, 0x00, 0x00, 0x00, 0x24, 0x00, 0x73, 0x00, 0x63, 0x00, 0x72, 0x00, 0x65, 0x00, 0x65, "
    "0x00, 0x6e, 0x00, 0x53, 0x00, 0x68, 0x00, 0x61, 0x00, 0x72, 0x00, 0x65, 0x00, 0x45, 0x00, "
    "0x6e, 0x00, 0x61, 0x00, 0x62, 0x00, 0x6c, 0x00, 0x65, 0x00, 0x64, 0x00, 0x00, 0x00, 0x01, "
    "0x00, 0x00]>)")


@unittest.skipIf(PORTAL is None, "PyGObject/Gio is not installed — the portal spike needs it")
class PortalStoreTests(SandboxCase):
    def write_table(self, text):
        path = PORTAL.permission_store_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)

    def evidence(self, **kwargs):
        lines = []
        kwargs.setdefault("flatpak_text", "")
        PORTAL.permission_evidence(lines.append, **kwargs)
        return "\n".join(lines)

    def test_a_real_kde_grant_is_decoded(self):
        self.assertEqual(PORTAL.decode_kde_grant(KDE_GRANT_DATA),
                         {"clipboardEnabled": False, "devices": 1,
                          "screenShareEnabled": False})

    def test_an_unknown_grant_shape_is_ignored(self):
        for data in ("('KDE', 1, <[byte 0x01]>)", "not a grant", "", "('KDE', 1, <[]>)",
                     "('KDE', 1, <[byte 0xff, 0xff, 0xff, 0xff]>)"):
            self.assertEqual(PORTAL.decode_kde_grant(data), {}, data)

    def test_the_table_row_that_names_us_is_ours(self):
        self.write_table("[org.kde.krdpserver]\ndevices=7;\nclipboard=true;\nscreen=true;\n\n"
                         "[whisper-dictate]\ndevices=1;\nclipboard=false;\nscreen=false;\n")
        output = self.evidence()
        self.assertIn("[other] app=org.kde.krdpserver devices=7 clipboard=true screen=true", output)
        self.assertIn("[OURS] app=whisper-dictate devices=1 clipboard=false screen=false", output)
        self.assertIn("OUR-GRANT-STORE app=whisper-dictate devices=1 clipboard=false screen=false",
                      output)
        self.assertIn("REVOKE flatpak permission-remove remote-desktop whisper-dictate", output)
        self.assertNotIn("STORE-HINT", output, "a named row needs no empty-app-id hint")

    def test_no_row_is_claimed_when_none_matches(self):
        self.write_table("[org.kde.krdpserver]\ndevices=7;\nclipboard=true;\nscreen=true;\n")
        output = self.evidence()
        self.assertIn("[other] app=org.kde.krdpserver", output)
        self.assertNotIn("[OURS]", output)
        self.assertIn("OUR-GRANT-STORE not found (the dialog may name us differently)", output)
        self.assertIn("never changes the verdict", output)
        self.assertIn("REVOKE flatpak permission-remove remote-desktop <app-id>", output)

    def test_an_empty_app_id_with_this_runs_mask_is_a_hint_and_gives_the_revoke_example(self):
        """KDE's store often has our grant under no app id at all — a hint, never a claim."""
        self.write_table("[]\ndevices=1;\nclipboard=false;\nscreen=false;\n")
        output = self.evidence(granted=PORTAL.Opened(devices=1, clipboard_enabled=False))
        self.assertIn("[ours?] app=(empty) devices=1 clipboard=false screen=false", output)
        self.assertIn("STORE-HINT 1 row(s) have an empty app id and 1 match this run (devices=1)",
                      output)
        self.assertIn("*likely* ours", output)
        self.assertIn("hint, never a claim", output)
        self.assertIn("START devices above stays authoritative", output)
        self.assertIn("REVOKE no row is tagged OURS", output)
        self.assertIn('REVOKE flatpak permission-remove remote-desktop ""', output)
        self.assertNotIn("[OURS]", output)

    def test_an_empty_app_id_with_another_mask_is_neither_ours_nor_likely(self):
        self.write_table("[]\ndevices=7;\nclipboard=false;\nscreen=false;\n")
        output = self.evidence(granted=PORTAL.Opened(devices=1, clipboard_enabled=False))
        self.assertIn("[other] app=(empty) devices=7", output)
        self.assertIn("none matches this run (devices=1)", output)
        self.assertNotIn("*likely* ours", output)
        self.assertNotIn("[OURS]", output)

    def test_a_store_with_no_rows_at_all_says_it_is_informational(self):
        output = self.evidence()
        self.assertIn("OUR-GRANT-STORE not found", output)
        self.assertIn("never changes the verdict", output)
        self.assertIn("STORE-HINT no row has an empty app id either", output)
        self.assertIn("org.kde.krdpserver", output)
        self.assertIn("REVOKE flatpak permission-remove remote-desktop <app-id>", output)

    def test_not_found_does_not_change_the_verdict(self):
        stream = io.StringIO()
        code = PORTAL.selftest(stream=stream, connection=FakePortalConnection(),
                               stdin=FakeTTY("yes\n", "\n", "y\n"),
                               clipboard=lambda _text: None, start_timeout=2.0,
                               sleep=lambda _seconds: None, flatpak_text="")
        output = stream.getvalue()
        self.assertEqual(code, core.EXIT_OK, output)
        self.assertIn("OUR-GRANT-STORE not found", output)
        self.assertIn("S0 RESULT PASS", output)
        self.assertIn("  paste=ok", output)

    def test_an_empty_app_id_matching_the_grant_is_only_a_candidate(self):
        self.write_table("[]\ndevices=1;\nclipboard=false;\nscreen=false;\n")
        granted = PORTAL.Opened(devices=1, clipboard_enabled=False)
        output = self.evidence(granted=granted)
        self.assertIn("[ours?] app=(empty) devices=1 clipboard=false screen=false", output)
        self.assertIn("OUR-GRANT-STORE candidate app=(empty) devices=1", output)
        self.assertIn("not proven", output)
        self.assertNotIn("[OURS]", output)

    def test_an_empty_app_id_with_another_mask_is_not_a_candidate(self):
        self.write_table("[]\ndevices=7;\nclipboard=true;\nscreen=true;\n")
        granted = PORTAL.Opened(devices=1, clipboard_enabled=False)
        output = self.evidence(granted=granted)
        self.assertIn("[other] app=(empty) devices=7", output)
        self.assertIn("OUR-GRANT-STORE not found", output)

    def test_flatpak_rows_are_tagged_and_decoded(self):
        row = "\t".join(["remote-desktop", "OBJ1", "org.kde.konsole", "yes", KDE_GRANT_DATA])
        output = self.evidence(flatpak_text=row + "\n")
        self.assertIn("STORE `flatpak permissions` remote-desktop rows=1", output)
        self.assertIn("[other] object=OBJ1 app=org.kde.konsole devices=1 clipboard=false screen=false",
                      output)

    def test_a_flatpak_row_named_after_us_is_ours(self):
        row = "\t".join(["remote-desktop", "OBJ2", "whisper-dictate", "yes", KDE_GRANT_DATA])
        output = self.evidence(flatpak_text=row + "\n")
        self.assertIn("[OURS] object=OBJ2 app=whisper-dictate devices=1", output)
        self.assertIn("OUR-GRANT-STORE app=whisper-dictate devices=1 clipboard=false screen=false",
                      output)

    def test_the_spike_run_prints_the_store_evidence(self):
        self.write_table("[whisper-dictate]\ndevices=1;\nclipboard=false;\nscreen=false;\n")
        stream = io.StringIO()
        code = PORTAL.selftest(stream=stream, connection=FakePortalConnection(),
                               stdin=FakeTTY("yes\n", "\n", "y\n"),
                               clipboard=lambda _text: None, start_timeout=2.0,
                               sleep=lambda _seconds: None, flatpak_text="")
        output = stream.getvalue()
        self.assertEqual(code, core.EXIT_OK, output)
        self.assertIn("OUR-GRANT-STORE app=whisper-dictate", output)
        self.assertLess(output.index("OUR-GRANT-STORE"), output.index("S0 RESULT"))


class SandboxEnvironmentTests(unittest.TestCase):
    def test_the_sandbox_hides_the_session_bus_and_the_desktop(self):
        """No unit test and no `--self-test` may reach the real portal (a live KDE dialog)."""
        keys = ("DBUS_SESSION_BUS_ADDRESS", "XDG_CURRENT_DESKTOP")
        saved = {key: os.environ.get(key) for key in keys}
        os.environ["DBUS_SESSION_BUS_ADDRESS"] = "unix:path=/tmp/fake-bus"
        os.environ["XDG_CURRENT_DESKTOP"] = "KDE"
        try:
            with core.sandbox():
                for key in keys:
                    self.assertNotIn(key, os.environ)
            for key in keys:
                self.assertIn(key, os.environ, "the sandbox must restore the owner's environment")
            self.assertEqual(os.environ["XDG_CURRENT_DESKTOP"], "KDE")
        finally:
            for key, value in saved.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value


# --------------------------------------------------------------------------- KDE paste (S1–S4)
class FakeClock:
    """A monotonic clock the test moves by hand (the focus settle and the token backoff)."""

    def __init__(self, now: float = 1000.0):
        self.now = now

    def __call__(self) -> float:
        return self.now


class LogLines:
    """A `core.log` stand-in that keeps the lines in memory (the portal never writes the text)."""

    def __init__(self):
        self.lines: list[str] = []

    def __call__(self, message, **_kw):
        self.lines.append(str(message))

    def text(self) -> str:
        return "\n".join(self.lines)


def fake_paster(connection=None, **kwargs):
    """A `PortalPaste` on a fake connection: no bus, no dialog, no key ever pressed."""
    logger = kwargs.pop("logger", None) or LogLines()
    paste = PORTAL.PortalPaste(connection or FakePortalConnection(), logger=logger, **kwargs)
    return paste, logger


@unittest.skipIf(PORTAL is None, "PyGObject/Gio is not installed — the portal needs it")
class PasteConfigTests(SandboxCase):
    """PASTE_PORTAL / PASTE_CHORD: defaults, migration, normalisation, never a ConfigError."""

    def test_defaults_and_round_trip(self):
        self.assertEqual(core.Config().paste_portal, "auto")
        self.assertEqual(core.Config().paste_chord, "ctrl+v")
        self.make_config("http://127.0.0.1:8010", paste_portal="off", paste_chord="shift+insert")
        loaded = core.Config.load()
        self.assertEqual((loaded.paste_portal, loaded.paste_chord), ("off", "shift+insert"))
        raw = self.read(core.config_path())
        self.assertIn("PASTE_PORTAL=off", raw)
        self.assertIn("PASTE_CHORD=shift+insert", raw)
        self.assertEqual(stat.S_IMODE(os.stat(core.config_path()).st_mode), 0o600)

    def test_an_older_config_keeps_the_defaults_and_save_appends_both(self):
        os.makedirs(os.path.dirname(core.config_path()), exist_ok=True)
        with open(core.config_path(), "w", encoding="utf-8") as f:
            f.write("APP_URL=http://127.0.0.1:8010\nPASSWORD=\nMODEL=large-v3-turbo\n"
                    "LANGUAGE=auto\nMAX_SECONDS=300\n")
        os.chmod(core.config_path(), 0o600)
        loaded = core.Config.load()
        self.assertEqual((loaded.paste_portal, loaded.paste_chord), ("auto", "ctrl+v"))
        loaded.save()
        raw = self.read(core.config_path())
        self.assertIn("PASTE_PORTAL=auto", raw)
        self.assertIn("PASTE_CHORD=ctrl+v", raw)

    def test_a_bad_chord_logs_and_normalises(self):
        loaded = core.Config(app_url="http://127.0.0.1:8010", paste_chord="ctrl+shift+x").validate()
        self.assertEqual(loaded.paste_chord, "ctrl+v")
        self.assertIn("PASTE_CHORD 'ctrl+shift+x'", self.read(core.log_path()))
        self.assertEqual(core.Config(paste_chord="Shift+Insert").validate().paste_chord,
                         "shift+insert")
        self.assertEqual(core.Config(paste_chord="").validate().paste_chord, "ctrl+v")

    def test_a_bad_portal_value_is_auto(self):
        for raw in ("yes", "on", "banana"):
            self.assertEqual(core.Config(paste_portal=raw).validate().paste_portal, "auto", raw)
        for raw in ("no", "0", "false", "OFF"):
            self.assertEqual(core.Config(paste_portal=raw).validate().paste_portal, "off", raw)
        self.assertIn("PASTE_PORTAL 'banana'", self.read(core.log_path()))

    def test_the_chord_names_match_the_portal(self):
        self.assertEqual(set(core.PASTE_CHORDS), set(PORTAL.CHORDS))
        self.assertEqual(core.DEFAULT_PASTE_CHORD, "ctrl+v")


@unittest.skipIf(PORTAL is None, "PyGObject/Gio is not installed — the portal needs it")
class PortalPasteTests(SandboxCase):
    """The app's client: consent, token, the six open outcomes and the chord."""

    def test_first_grant_shows_a_dialog_and_saves_the_token(self):
        connection = FakePortalConnection(restore_token="fresh-token")
        paste, logs = fake_paster(connection)
        self.assertEqual(paste.open(), "ready")
        self.assertTrue(paste.dialog_shown)
        self.assertEqual(connection.counts.get("Start"), 1)
        self.assertFalse(PORTAL.read_token()["restore_token"] != "fresh-token")
        self.assertEqual(stat.S_IMODE(os.stat(PORTAL.token_path()).st_mode), 0o600)
        self.assertTrue(paste.token_rotated)
        self.assertIn("granted", logs.text())
        self.assertNotIn("fresh-token", logs.text())     # the token is never logged

    def test_a_remembered_consent_opens_without_a_dialog_and_rotates_the_token(self):
        PORTAL.write_token("old-token")
        connection = FakePortalConnection(restore_token="rotated-token")
        paste, _logs = fake_paster(connection)
        self.assertEqual(paste.open(), "ready")
        self.assertFalse(paste.dialog_shown)
        select = [call for call in connection.calls if call.method == "SelectDevices"][0]
        self.assertEqual(select.params[1]["restore_token"], "old-token")
        self.assertEqual(PORTAL.read_token()["restore_token"], "rotated-token")
        self.assertEqual(paste.settle_delay(), 0.0)      # no dialog, so no focus to settle

    def test_denied_cancelled_timeout_no_keyboard_and_unavailable(self):
        paste, logs = fake_paster(FakePortalConnection(responses={"Start": (1, {})}))
        self.assertEqual(paste.open(), "denied")
        self.assertEqual(paste.session, "")              # nothing to paste with
        self.assertIn("denied", logs.text())
        closes = [call for call in paste.connection().calls if call.method == "Close"]
        self.assertTrue(closes, "a refused dialog must not leave a session behind")

        paste, logs = fake_paster()
        paste.cancel("quit")
        self.assertEqual(paste.open(), "cancelled")
        self.assertNotIn("CreateSession", [call.method for call in paste.connection().calls])

        paste, logs = fake_paster(FakePortalConnection(responses={"Start": "silent"}),
                                  start_timeout=0.2)
        self.assertEqual(paste.open(), "timeout")
        self.assertIn("timeout", logs.text())

        paste, logs = fake_paster(FakePortalConnection(devices=2))
        self.assertEqual(paste.open(), "unavailable")
        self.assertIn("no keyboard bit", paste.detail)

        paste, logs = fake_paster(FakePortalConnection(owned=False))
        self.assertEqual(paste.open(), "unavailable")
        self.assertEqual([call.method for call in paste.connection().calls], ["NameHasOwner"])

        paste, logs = fake_paster(FakePortalConnection(version=1))
        self.assertEqual(paste.open(), "unavailable")

    def test_no_session_bus_is_unavailable_not_an_exception(self):
        def no_bus():
            raise PORTAL.PortalError("no session bus (DBUS_SESSION_BUS_ADDRESS is not set)")
        paste = PORTAL.PortalPaste(connect=no_bus, logger=LogLines())
        self.assertEqual(paste.open(), "unavailable")
        self.assertIn("no session bus", paste.detail)

    def test_the_open_is_idempotent(self):
        paste, _logs = fake_paster()
        self.assertEqual(paste.open(), "ready")
        self.assertTrue(paste.describe().startswith("ready (devices="), paste.describe())
        calls = len(paste.connection().calls)
        self.assertEqual(paste.open(), "ready")
        self.assertEqual(len(paste.connection().calls), calls)

    def test_both_chords_press_their_own_keysyms(self):
        for name in ("ctrl+v", "shift+insert"):
            paste, _logs = fake_paster()
            self.assertEqual(paste.open(), "ready")
            self.assertEqual(paste.chord(name), "pasted")
            self.assertEqual(paste.connection().keysyms(), list(PORTAL.CHORDS[name]))

    def test_a_bad_chord_pattern_falls_back_to_ctrl_v(self):
        paste, _logs = fake_paster()
        paste.open()
        self.assertEqual(paste.chord("ctrl+shift+p"), "pasted")
        self.assertEqual(paste.connection().keysyms(), list(PORTAL.CHORDS["ctrl+v"]))

    def test_a_chord_error_is_classified(self):
        for name, expected in (("org.freedesktop.portal.Error.NotAllowed", "denied"),
                               ("org.freedesktop.DBus.Error.InvalidArgs", "lost"),
                               ("org.freedesktop.DBus.Error.NoReply", "timeout"),
                               ("org.freedesktop.DBus.Error.UnknownObject", "lost"),
                               ("something new", "lost")):
            paste, logs = fake_paster(FakePortalConnection(
                errors={"NotifyKeyboardKeysym": (name, "refused")}))
            paste.open()
            self.assertEqual(paste.chord("ctrl+v"), expected, name)
            self.assertIn(expected, logs.text())

    def test_a_lost_session_sends_no_keysym_and_is_marked_lost(self):
        connection = FakePortalConnection()
        paste, logs = fake_paster(connection)
        paste.open()
        session = paste.session
        self.assertIsNotNone(paste._closed_subscription, "the Closed signal must be watched")
        connection.emit(session, 0, {})
        self.assertEqual(paste.chord("ctrl+v"), "lost")
        self.assertEqual(connection.keysyms(), [])
        self.assertEqual(paste.status, "lost")
        self.assertIn("session was closed", logs.text())

    def test_revoke_closes_deletes_and_says_off(self):
        PORTAL.write_token("tok")
        paste, logs = fake_paster()
        paste.open()
        session = paste.session
        self.assertTrue(paste.revoke())
        self.assertFalse(os.path.exists(PORTAL.token_path()))
        self.assertEqual(paste.status, "off")
        self.assertEqual(paste.session, "")
        self.assertIn(session, [call.path for call in paste.connection().calls
                                if call.method == "Close"])
        self.assertIn("revoked", logs.text())

    def test_the_focus_settles_only_after_a_consent_dialog(self):
        clock = FakeClock()
        paste, _logs = fake_paster(clock=clock)
        paste.open()                                     # a first grant: the dialog closed now
        self.assertAlmostEqual(paste.settle_delay(), PORTAL.PASTE_SETTLE_SEC)
        clock.now += PORTAL.PASTE_SETTLE_WINDOW_SEC + 1
        self.assertEqual(paste.settle_delay(), 0.0)
        self.assertEqual(paste.settle_delay(window=0.0), 0.0)
        # A remembered consent shows no dialog, so there is nothing to settle even at once.
        PORTAL.write_token("tok")
        remembered, _ = fake_paster(clock=clock)
        remembered.open()
        self.assertEqual(remembered.settle_delay(), 0.0)

    def test_error_text_and_pattern_helpers(self):
        self.assertEqual(PORTAL.chord_pattern("Shift+Insert"), "shift+insert")
        self.assertEqual(PORTAL.chord_pattern("nonsense"), "ctrl+v")
        self.assertEqual(PORTAL.classify_chord_error("... Error.NotAllowed: no"), "denied")
        self.assertEqual(PORTAL.classify_chord_error("Timeout was reached"), "timeout")


@unittest.skipIf(PORTAL is None, "PyGObject/Gio is not installed — the portal needs it")
class PortalWorkerTests(SandboxCase):
    """One thread owns the connection and runs the jobs in order."""

    def test_jobs_run_in_order_on_one_thread_with_one_connection(self):
        connection = FakePortalConnection()
        connects = []
        results = []
        worker = PORTAL.PortalWorker(
            connect=lambda: connects.append(1) or connection,
            post=lambda callback, result: results.append(callback(result)))
        threads = []

        def job(number):
            def run():
                threads.append(threading.current_thread().name)
                return number
            return run

        for number in (1, 2, 3):
            self.assertTrue(worker.submit(f"job{number}", job(number), lambda value: value))
        worker.wait(5.0)
        self.assertEqual(results, [1, 2, 3])
        self.assertEqual(len(set(threads)), 1, threads)
        self.assertNotEqual(threads[0], threading.current_thread().name)
        self.assertEqual(len(connects), 0, "the connection is only made when a job asks for it")
        self.assertIs(worker.connection(), connection)
        self.assertEqual(len(connects), 1)
        worker.stop()

    def test_a_failing_job_is_logged_and_still_answers(self):
        logs = LogLines()
        results = []
        worker = PORTAL.PortalWorker(connect=FakePortalConnection, logger=logs,
                                     post=lambda callback, result: results.append(result))

        def boom():
            raise RuntimeError("no")

        worker.submit("boom", boom, lambda value: value)
        worker.wait(5.0)
        self.assertEqual(results, [None])
        self.assertIn("portal job boom failed", logs.text())
        worker.stop()

    def test_stop_finishes_the_queued_job_first(self):
        done = []
        worker = PORTAL.PortalWorker(connect=FakePortalConnection,
                                     post=lambda callback, result: callback(result))
        worker.submit("late", lambda: done.append("ran") or "ok", lambda value: value)
        worker.stop()
        self.assertEqual(done, ["ran"])
        self.assertFalse(worker.submit("after", lambda: None))
        self.assertFalse(worker.alive)

    def test_the_paste_client_uses_the_worker_threads_connection(self):
        connection = FakePortalConnection()
        seen = []
        worker = PORTAL.PortalWorker(
            connect=lambda: seen.append(threading.current_thread().name) or connection,
            post=lambda callback, result: callback(result))
        paste = PORTAL.PortalPaste(connect=worker.connection, logger=LogLines())
        states = []
        worker.submit("open", paste.open, states.append)
        worker.wait(5.0)
        self.assertEqual(states, ["ready"])
        self.assertEqual(len(seen), 1)
        self.assertNotEqual(seen[0], threading.current_thread().name)
        worker.stop()


@unittest.skipIf(PORTAL is None, "PyGObject/Gio is not installed — the portal needs it")
class PortalDeliveryTests(SandboxCase):
    """`core.portal_deliver`: the clipboard keeps the text, the portal only presses the chord."""

    stub = TypingTests.stub
    failing_wtype = TypingTests.failing_wtype
    fake_xdotool = TypingTests.fake_xdotool
    xdotool_calls = TypingTests.xdotool_calls

    def test_arabic_is_never_sent_as_keysyms(self):
        """The structural rule: `press` only ever sees a chord name, never the transcript."""
        self.failing_wtype()
        self.fake_xdotool()
        os.environ["DISPLAY"] = ":99"
        copied = []
        pressed = []

        def press(pattern):
            pressed.append(pattern)
            return "pasted"

        via = core.portal_deliver("مرحبا من الاختبار", press,
                                  clipboard=lambda text: copied.append(text) or True)
        self.assertEqual(via, "portal-pasted")
        self.assertEqual(copied, ["مرحبا من الاختبار"])
        self.assertEqual(pressed, ["ctrl+v"])
        self.assertEqual(self.xdotool_calls(), [])       # nothing typed, no Ctrl+V from xdotool
        log_text = self.read(core.log_path())
        self.assertIn("characters via the KDE portal", log_text)
        self.assertNotIn("مرحبا", log_text)              # the text never reaches the log

    def test_the_chosen_chord_is_the_one_pressed(self):
        pressed = []
        core.portal_deliver("hi", lambda pattern: pressed.append(pattern) or "pasted",
                            copied="Gtk")
        self.assertEqual(pressed, ["ctrl+v"])
        core.portal_deliver("hi", lambda pattern: pressed.append(pattern) or "pasted",
                            copied="Gtk", pattern="Shift+Insert")
        self.assertEqual(pressed, ["ctrl+v", "shift+insert"])

    def test_denied_keeps_the_take_on_the_clipboard(self):
        copied = []
        via = core.portal_deliver("hello", lambda pattern: "denied",
                                  clipboard=lambda text: copied.append(text) or True)
        self.assertEqual(via, "portal-denied")
        self.assertEqual(copied, ["hello"])
        self.assertIn("denied the paste", self.read(core.log_path()))

    def test_a_lost_or_timed_out_portal_falls_back_to_the_chain(self):
        self.failing_wtype()
        self.fake_xdotool()
        os.environ["DISPLAY"] = ":99"
        for outcome in ("lost", "timeout", "unavailable", None):
            with open(os.path.join(self.box.root, "xdotool.txt"), "w"):
                pass
            via = core.portal_deliver("hello", lambda pattern, o=outcome: o,
                                      clipboard=lambda text: True)
            self.assertEqual(via, "pasted", outcome)
            self.assertEqual(self.xdotool_calls(), ["key --clearmodifiers ctrl+v"], outcome)
            self.assertIn("falling back to the clipboard chain", self.read(core.log_path()))

    def test_a_raising_press_never_loses_the_take(self):
        self.failing_wtype()
        self.fake_xdotool()
        os.environ.pop("DISPLAY", None)
        def press(pattern):
            raise RuntimeError("the worker broke")
        via = core.portal_deliver("hello", press, clipboard=lambda text: True)
        self.assertEqual(via, "copied")
        self.assertIn("portal paste failed (RuntimeError)", self.read(core.log_path()))

    def test_nothing_on_the_clipboard_means_no_chord(self):
        self.failing_wtype()
        self.stub("wl-copy", _WL_COPY_FAILS)
        pressed = []
        via = core.portal_deliver("hello", lambda pattern: pressed.append(pattern),
                                  clipboard=lambda text: False)
        self.assertIsNone(via)
        self.assertEqual(pressed, [])                    # the chord would paste the *old* clipboard
        self.assertIsNone(core.portal_deliver("", lambda pattern: "pasted"))

    def test_the_settle_wait_is_taken_before_the_chord(self):
        order = []
        with mock.patch.object(core.time, "sleep", lambda seconds: order.append(seconds)):
            core.portal_deliver("hello", lambda pattern: order.append("press") or "pasted",
                                copied="Gtk", settle=0.6)
        self.assertEqual(order, [0.6, "press"])
        self.assertIn("focus to settle", self.read(core.log_path()))


@unittest.skipIf(PORTAL is None, "PyGObject/Gio is not installed — the portal needs it")
class PortalEngineTests(SandboxCase):
    """`complete_delivery` books a portal paste exactly like the chain's own deliveries."""

    def engine(self, fake, **kwargs):
        # Never :8010: a developer's live app listens there and would answer the fake take itself.
        config = self.make_config(fake.url)
        return core.TakeEngine(config, logger=lambda msg, **_kw: core.log(msg), **kwargs)

    def take(self, engine) -> core.Result:
        self.assertIsNone(engine.start())
        result = engine.finish()
        self.assertEqual(result.outcome, "text", result.message)   # the take's own text
        return result

    def test_portal_pasted_is_done_pasted(self):
        with core.FakeApp() as fake:
            engine = self.engine(fake, clipboard=lambda text: True)
            result = self.take(engine)
            done = engine.complete_delivery(result, "portal-pasted")
        self.assertEqual(done.outcome, "done-pasted")
        self.assertEqual(done.typed_via, "portal")
        self.assertEqual(engine.state, "done-pasted")
        self.assertIn("via the KDE portal", self.read(core.log_path()))
        self.assertFalse(os.path.exists(os.path.join(core.runtime_dir(), "rec.wav")))

    def test_portal_denied_keeps_the_text_and_the_take(self):
        notes = []
        with core.FakeApp() as fake:
            engine = self.engine(fake, clipboard=lambda text: True, notifier=notes.append)
            result = self.take(engine)
            done = engine.complete_delivery(result, "portal-denied")
        self.assertEqual(done.outcome, "paste-denied")
        self.assertEqual(done.exit_code, core.EXIT_OK)
        self.assertEqual(done.text, result.text)         # still copyable
        self.assertEqual(engine.state, "paste-denied")
        self.assertIn("Not allowed to paste — press Ctrl+V", notes)
        self.assertFalse(engine._lock.held, "the take lock is released")

    def test_deliver_still_uses_the_chain(self):
        with core.FakeApp() as fake:
            engine = self.engine(fake, clipboard=lambda text: True)
            self.assertIsNone(engine.start())
            done = engine.deliver(engine.finish())       # the chain, not the portal (the app chooses)
        self.assertIn(done.outcome, ("done-typed", "done-pasted", "done-copied"))
        self.assertNotEqual(done.typed_via, "portal")


@unittest.skipIf(PORTAL is None, "PyGObject/Gio is not installed — the portal needs it")
class PasteAppTests(unittest.TestCase):
    """The app's portal wiring, driven on a real DictateApp with a fake worker (no display)."""

    @classmethod
    def setUpClass(cls):
        try:
            import gi                                    # noqa: F401
        except ImportError:
            raise unittest.SkipTest("PyGObject is not installed — the app module needs GTK3")
        cls.app = app_module()

    def setUp(self):
        self._sandbox = core.sandbox()
        self.box = self._sandbox.__enter__()
        self.applied = []

    def tearDown(self):
        self._sandbox.__exit__(None, None, None)

    def make_app(self, state: str = "idle", portal: str = "auto"):
        instance = self.app.DictateApp([])
        instance.config = core.Config(app_url="http://127.0.0.1:8010", paste_portal=portal,
                                      exists=True)
        instance.config.save()
        instance.state = state
        instance.no_pill = True
        instance.paste = FakePaste()
        instance._paste_worker = FakeWorker()
        instance._apply_result = lambda result: self.applied.append(result)
        return instance

    def kde_wayland(self):
        os.environ["WAYLAND_DISPLAY"] = "wayland-1"
        os.environ["XDG_CURRENT_DESKTOP"] = "KDE"
        self.addCleanup(os.environ.pop, "WAYLAND_DISPLAY", None)
        self.addCleanup(os.environ.pop, "XDG_CURRENT_DESKTOP", None)

    # -- the state machine -------------------------------------------------------
    def pump(self, rounds: int = 20):
        """Run the idle callbacks the app queued (`GLib.idle_add`) — no main loop, no window."""
        context = GLib.MainContext.default()
        for _ in range(rounds):
            if not context.pending():
                break
            context.iteration(False)

    def test_the_dialog_is_deferred_out_of_a_take(self):
        app = self.make_app(state="listening")
        self.kde_wayland()
        self.assertFalse(app._paste_open_async("start"))
        self.assertTrue(app._paste_deferred)
        self.assertEqual(app._paste_worker.jobs, [], "Start() must never run during a take")
        app.state = "idle"
        app._paste_rearm()
        self.pump()
        self.assertFalse(app._paste_deferred)
        self.assertIn("open", [label for label, _job, _cb in app._paste_worker.jobs])

    def test_a_shortcut_that_starts_a_take_still_asks_when_it_ends(self):
        """`whisper-dictate --toggle` starts the app straight into a take: ask once it is over."""
        app = self.make_app(state="listening")
        self.kde_wayland()
        app.initial_verbs = ["--toggle"]
        app._dispatch = lambda verb: None
        app._first_actions()
        self.assertTrue(app._paste_deferred)
        self.assertEqual(app._paste_worker.jobs, [])
        app.state = "idle"
        app._paste_rearm()
        self.pump()
        self.assertEqual([label for label, _j, _c in app._paste_worker.jobs], ["open"])

    def test_a_by_hand_start_announces_the_consent_dialog(self):
        """L10 defect 4: KDE ties the paste grant to how the app was launched, so a hand-run app can be asked
        again. It must not sit silently on `Waiting for permission…`: the log names the launch identity and a
        notification says where the dialog is."""
        app = self.make_app(state="idle")
        self.kde_wayland()
        app.no_pill = False                        # a pill is the thing that would look stuck
        app._show_paste_waiting = lambda: None     # no window in this suite; the notify is what is checked
        notes = []
        app._notify = lambda body, timeout_ms=3000, **_kw: notes.append(body)
        for key in ("INVOCATION_ID", "JOURNAL_STREAM"):
            os.environ.pop(key, None)
        try:
            self.assertTrue(app._paste_open_async("app start"))
        finally:
            app._paste_busy = False
        self.assertEqual(self.app.launch_identity(), "session")
        self.assertTrue(any("KDE dialog" in note for note in notes), notes)
        with open(core.log_path(), encoding="utf-8") as handle:
            self.assertIn("launched by session", handle.read())
        # the autostart unit is the identity KDE remembers: no extra notification there
        notes.clear()
        os.environ["INVOCATION_ID"] = "abc123"
        app._paste_busy = False
        try:
            app._paste_open_async("app start")
            self.assertEqual(self.app.launch_identity(), "unit")
        finally:
            os.environ.pop("INVOCATION_ID", None)
            app._paste_busy = False
        self.assertEqual(notes, [], "the unit's own start must not nag")
        self.assertEqual(self.app.launch_identity({"JOURNAL_STREAM": "8:x"}), "unit")
        self.assertEqual(self.app.launch_identity({}), "session")

    def test_a_ready_session_is_the_only_one_that_pastes(self):
        app = self.make_app()
        app.paste.status = "ready"
        self.assertTrue(app._portal_can_paste())
        app.paste.status = "denied"
        self.assertFalse(app._portal_can_paste())
        app.paste.status = "ready"
        app.config.paste_portal = "off"
        self.assertFalse(app._portal_can_paste())

    def test_open_done_returns_the_app_to_rest(self):
        app = self.make_app(state="paste-waiting")
        app._paste_open_done("ready")
        self.assertEqual(app.paste_state, "ready")
        self.assertEqual(app.state, "idle")

    def test_open_without_a_pill_sets_waiting(self):
        app = self.make_app()
        self.kde_wayland()
        self.assertTrue(app._paste_open_async("start"))
        self.assertEqual(app.paste_state, "waiting")
        self.assertEqual([label for label, _j, _c in app._paste_worker.jobs], ["open"])

    def test_off_and_unavailable_never_open(self):
        app = self.make_app(portal="off")
        self.kde_wayland()
        self.assertFalse(app._paste_open_async("start"))
        self.assertEqual(app.paste_state, "off")
        self.assertEqual(app._paste_worker.jobs, [])
        app = self.make_app()                            # auto, but an X11 session
        os.environ.pop("WAYLAND_DISPLAY", None)
        os.environ["XDG_CURRENT_DESKTOP"] = "KDE"
        self.addCleanup(os.environ.pop, "XDG_CURRENT_DESKTOP", None)
        self.assertFalse(app._paste_open_async("start"))
        self.assertEqual(app.paste_state, "unavailable")

    def test_a_declined_portal_says_why_in_the_log(self):
        """The installed app's silent decline: no portal line at all made this undiagnosable."""
        app = self.make_app(state="listening")
        os.environ["WAYLAND_DISPLAY"] = "wayland-1"
        os.environ["XDG_CURRENT_DESKTOP"] = "GNOME"
        self.addCleanup(os.environ.pop, "WAYLAND_DISPLAY", None)
        self.addCleanup(os.environ.pop, "XDG_CURRENT_DESKTOP", None)
        for key in ("XDG_SESSION_DESKTOP", "DESKTOP_SESSION"):
            if key in os.environ:
                value = os.environ.pop(key)
                self.addCleanup(os.environ.__setitem__, key, value)
        app.initial_verbs = ["--toggle"]
        app._dispatch = lambda verb: None
        app._first_actions()
        self.assertEqual(app.paste_state, "unavailable")
        with open(core.log_path(), encoding="utf-8") as handle:
            self.assertIn("portal: not used (only the KDE portal is supported)", handle.read())
        self.assertEqual(app._paste_worker.jobs, [], "a declined start opens no session")

    def test_paste_done_books_the_delivery(self):
        app = self.make_app(state="transcribing")
        engine = FakeEngineDelivery()
        app.paste.status = "lost"
        app._paste_done(engine, core.Result("text", text="hello"), "portal-pasted")
        self.assertEqual(engine.delivered, ["portal-pasted"])
        self.assertEqual(self.applied[0].outcome, "done-pasted")
        self.assertEqual(app.paste_state, "lost")     # a lost session re-arms at idle

    def test_paste_done_without_a_result_stays_on_the_clipboard(self):
        app = self.make_app(state="transcribing")
        engine = FakeEngineDelivery()
        app._paste_done(engine, core.Result("text", text="hello"), None)
        self.assertEqual(engine.delivered, ["copied"])

    # -- the delivery wiring -----------------------------------------------------
    def test_finish_idle_pastes_through_the_portal(self):
        """S2: the clipboard first, then only the chord — the chain never runs when it is ready."""
        app = self.make_app(state="transcribing")
        engine = FakeEngineDelivery()
        app.engine = engine
        app.paste.status = "ready"
        copied = []
        app._clipboard_set = lambda text: copied.append(text) or True
        app._finish_idle(core.Result("text", text="hello"))
        self.assertEqual(copied, ["hello"])
        self.assertEqual(engine.chain, [], "wtype/xdotool must not run when the portal can paste")
        self.assertEqual([label for label, _j, _c in app._paste_worker.jobs], ["paste"])
        _label, _job, callback = app._paste_worker.jobs[0]
        callback("portal-pasted")                        # the worker's answer, on the main loop
        self.assertEqual(engine.delivered, ["portal-pasted"])
        self.assertEqual(self.applied[-1].outcome, "done-pasted")

    def test_finish_idle_uses_the_chain_without_a_ready_portal(self):
        app = self.make_app(state="transcribing")
        engine = FakeEngineDelivery()
        app.engine = engine
        app.paste.status = "denied"                      # not ready: today's chain, unchanged
        app._clipboard_set = lambda text: True
        app._finish_idle(core.Result("text", text="hello"))
        self.assertEqual(engine.chain, ["hello"])
        self.assertEqual(app._paste_worker.jobs, [], "no chord without a session")
        self.assertEqual(self.applied[-1].outcome, "done-typed")

    def test_a_retry_is_delivered_through_the_portal_too(self):
        app = self.make_app(state="done-copied")
        engine = FakeEngineDelivery()
        app.engine = engine
        app.paste.status = "ready"
        app._clipboard_set = lambda text: True
        app._deliver_or_apply(core.Result("text", text="again"))
        self.assertEqual([label for label, _j, _c in app._paste_worker.jobs], ["paste"])
        self.assertEqual(engine.chain, [])
        self.assertEqual(app.state, "transcribing", "the take stays busy until the paste returns")

    def test_a_denied_dialog_returns_the_app_to_rest(self):
        app = self.make_app(state="paste-waiting")
        app._paste_open_done("denied")
        self.assertEqual(app.paste_state, "denied")
        self.assertEqual(app.state, "idle")

    def test_a_tray_only_app_leaves_the_waiting_header(self):
        app = self.make_app()                            # `--no-pill`: nothing but the tray to say it
        app.tray_refreshes = []
        app._refresh_tray = lambda: app.tray_refreshes.append(app.paste_state)
        self.kde_wayland()
        self.assertTrue(app._paste_open_async("start"))
        self.assertEqual(app.paste_state, "waiting")
        self.assertEqual(app.state, "idle", "no pill is opened without a window")
        app._paste_open_done("ready")
        self.assertEqual(app.paste_state, "ready")
        self.assertEqual(len(app.tray_refreshes), 2, "the tray must not stay on Waiting")

    def test_settings_probes_the_portal_once_not_every_poll(self):
        app = self.make_app()
        self.kde_wayland()
        self.assertTrue(app.paste_probe_async())
        self.assertFalse(app.paste_probe_async(), "busy: one probe at a time")
        app._paste_worker.jobs[0][2](("unknown", ""))     # the answer: the portal is usable
        self.assertFalse(app.paste_probe_async(), "the 500 ms poll must not ask again")
        self.assertEqual([label for label, _j, _c in app._paste_worker.jobs], ["probe"])

    def test_a_lost_session_re_arms_once_the_result_has_drained(self):
        app = self.make_app(state="done-pasted")
        app.paste.status = "lost"
        self.kde_wayland()
        app._hide_at = time.monotonic() + 8           # the `Done · pasted` drain is still running
        app._paste_rearm()
        self.pump()
        self.assertEqual(app._paste_worker.jobs, [], "no consent dialog over a draining result")
        app._hide_at = 0.0                            # the drain ran out: the app is at rest
        app._paste_rearm()
        self.pump()
        self.assertIn("open", [label for label, _j, _c in app._paste_worker.jobs])
        self.assertEqual(app.paste_state, "waiting")

    # -- Settings ----------------------------------------------------------------
    def test_allow_now_remembers_the_choice_and_asks(self):
        app = self.make_app(portal="off")
        self.kde_wayland()
        self.assertEqual(app.paste_allow(), "")
        self.assertEqual(core.Config.load().paste_portal, "auto")
        self.assertEqual([label for label, _j, _c in app._paste_worker.jobs], ["open"])
        app._paste_worker.jobs[0][2]("ready")            # the worker's answer, on the main loop
        self.assertEqual(app.paste_state, "ready")
        self.assertEqual(app.state, "idle")

    def test_allow_now_outside_kde_says_why(self):
        app = self.make_app(portal="off")
        os.environ.pop("WAYLAND_DISPLAY", None)
        message = app.paste_allow()
        self.assertIn("can't paste here", message)
        self.assertEqual(app._paste_worker.jobs, [])

    def test_revoke_writes_off_and_drops_the_grant(self):
        app = self.make_app()
        app.paste.status = "ready"
        self.assertEqual(app.paste_revoke(), "")
        self.assertEqual(core.Config.load().paste_portal, "off")
        self.assertEqual(app.paste_state, "off")
        self.assertEqual([label for label, _j, _c in app._paste_worker.jobs], ["revoke"])

    def test_allow_now_needs_a_saved_config(self):
        app = self.make_app()
        app.config.exists = False
        self.assertIn("Save the settings first", app.paste_allow())

    def test_quit_closes_the_session_and_stops_the_worker(self):
        app = self.make_app()
        app.paste.status = "ready"
        app.paste.session = "/org/freedesktop/portal/desktop/session/1_42/x"
        app._close_paste_session()
        self.assertEqual([label for label, _j, _c in app._paste_worker.jobs], ["close"])
        self.assertTrue(app._paste_worker.stopped)


class FakePaste:
    """The paste client's surface as the app uses it (no D-Bus)."""

    def __init__(self, status: str = "unknown"):
        self.status = status
        self.detail = ""
        self.session = ""
        self.opened = 0
        self.chords = []
        self.revoked = 0

    def open(self):
        self.opened += 1
        self.status = "ready"
        return self.status

    def chord(self, pattern):
        self.chords.append(pattern)
        return "pasted"

    def close(self):
        self.session = ""

    def revoke(self):
        self.revoked += 1
        self.status = "off"
        return True

    def settle_delay(self, *_args, **_kw):
        return 0.0


class FakeWorker:
    def __init__(self):
        self.jobs = []
        self.stopped = False

    def submit(self, label, job, callback=None):
        self.jobs.append((label, job, callback))
        return True

    def stop(self, timeout: float = 2.0):
        self.stopped = True

    def connection(self):
        return FakePortalConnection()


class FakeEngineDelivery:
    """`TakeEngine`'s two delivery entries: the chain (`deliver`) and the booking (`complete_delivery`)."""

    def __init__(self):
        self.delivered = []
        self.chain = []

    def deliver(self, result):
        self.chain.append(result.text)
        return core.Result("done-typed", text=result.text, typed_via="typed")

    def complete_delivery(self, result, via):
        self.delivered.append(via)
        return core.Result("done-pasted" if via == "portal-pasted" else via, text=result.text)


class PasteCopyTests(unittest.TestCase):
    """The words the pill, the tray and Settings show (pure, no display)."""

    @classmethod
    def setUpClass(cls):
        try:
            import gi                                    # noqa: F401
        except ImportError:
            raise unittest.SkipTest("PyGObject is not installed — the app module needs GTK3")
        cls.app = app_module()

    def test_the_waiting_pill(self):
        model = self.app.pill_model("paste-waiting")
        self.assertEqual((model.line1, model.line2), ("Waiting for permission…",
                                                      "Allow Whisper Dictate to paste"))
        self.assertIsNone(model.action, "no transcript yet, so no Copy")
        self.assertTrue(model.spinner)
        self.assertIsNone(model.drain, "a dialog does not time out the pill")
        with_text = self.app.pill_model("paste-waiting", text="hello")
        self.assertEqual(with_text.action, "Copy")
        slow = self.app.pill_model("paste-waiting", text="hello", paste_slow=True)
        self.assertEqual(slow.line2, "Still waiting — look behind this window")

    def test_the_denied_pill(self):
        model = self.app.pill_model("paste-denied", text="hello")
        self.assertEqual((model.line1, model.line2), ("Not allowed to paste",
                                                      "Copied instead — press Ctrl+V"))
        self.assertEqual(model.action, "Copy")
        self.assertEqual(model.tone, "error")
        self.assertEqual(model.drain, self.app.PASTE_HIDE)
        self.assertIsNone(self.app.pill_model("paste-denied").action)

    def test_the_tray_follows_both_states(self):
        self.assertEqual(self.app.tray_status("paste-waiting"), "transcribing")
        self.assertEqual(self.app.tray_labels("paste-waiting")["header"],
                         "Whisper Dictate · Waiting for permission…")
        self.assertFalse(self.app.tray_labels("paste-waiting")["action_enabled"])
        self.assertEqual(self.app.tray_status("paste-denied"), "error")
        self.assertEqual(self.app.tray_labels("paste-denied")["header"],
                         "Whisper Dictate · Not allowed to paste")

    def test_the_settings_row(self):
        ready = self.app.paste_status("ready")
        self.assertEqual((ready["value"], ready["button"]), ("Ready", "Revoke"))
        waiting = self.app.paste_status("waiting")
        self.assertEqual((waiting["value"], waiting["enabled"]), ("Not allowed yet", False))
        self.assertIn("behind this window", self.app.paste_status("waiting",
                                                                  waiting_long=True)["hint"])
        denied = self.app.paste_status("denied")
        self.assertEqual((denied["value"], denied["button"]), ("Not allowed yet", "Allow now"))
        off = self.app.paste_status("off")
        self.assertEqual(off["value"], "Off")
        self.assertEqual(self.app.paste_status("unknown", portal="off")["value"], "Off")
        unavailable = self.app.paste_status("unavailable", detail="no keyboard bit")
        self.assertEqual(unavailable["value"], "Not available")
        self.assertIn("no keyboard bit. Install ydotool", unavailable["hint"],
                      "the detail sentence needs its full stop before the ydotool hint")
        self.assertIn("Install ydotool", unavailable["hint"])
        self.assertIn("ydotool is installed", self.app.paste_status("unavailable",
                                                                    ydotool=True)["hint"])

    def test_where_the_portal_is_wanted(self):
        kde = {"WAYLAND_DISPLAY": "wayland-1", "XDG_CURRENT_DESKTOP": "KDE"}
        self.assertEqual(self.app.portal_wanted("auto", kde), (True, ""))
        self.assertEqual(self.app.portal_wanted("off", kde)[0], False)
        self.assertIn("not a Wayland session",
                      self.app.portal_wanted("auto", {"XDG_CURRENT_DESKTOP": "KDE"})[1])
        self.assertIn("only the KDE portal",
                      self.app.portal_wanted("auto", {"WAYLAND_DISPLAY": "wayland-1",
                                                      "XDG_CURRENT_DESKTOP": "GNOME"})[1])
        self.assertEqual(self.app.portal_wanted("auto", {})[0], False)

    def test_any_of_the_three_desktop_names_says_kde(self):
        """The host helper exported only the display and `XDG_SESSION_DESKTOP`; either name is enough."""
        for key, value in (("XDG_SESSION_DESKTOP", "KDE"),
                           ("DESKTOP_SESSION", "plasmawayland")):
            env = {"WAYLAND_DISPLAY": "wayland-1", key: value}
            self.assertEqual(self.app.portal_wanted("auto", env), (True, ""), key)
        # An explicit non-KDE name always wins: the bus is never consulted for it.
        def boom():
            raise AssertionError("the bus must not be asked when a desktop name is set")
        env = {"WAYLAND_DISPLAY": "wayland-1", "XDG_SESSION_DESKTOP": "GNOME"}
        self.assertFalse(self.app.portal_wanted("auto", env, kde_backend=boom)[0])

    def test_no_desktop_name_at_all_asks_the_bus_read_only(self):
        env = {"WAYLAND_DISPLAY": "wayland-1", "DBUS_SESSION_BUS_ADDRESS": "unix:path=/tmp/fake-bus"}
        asked = []
        self.assertEqual(self.app.portal_wanted(
            "auto", env, kde_backend=lambda: asked.append(True) or True), (True, ""))
        self.assertEqual(asked, [True])
        wanted, why = self.app.portal_wanted("auto", env, kde_backend=lambda: False)
        self.assertFalse(wanted)
        self.assertIn("KDE portal backend is not running", why)
        # No bus address: refuse without asking Gio (which could autolaunch a bus nobody started).
        wanted, why = self.app.portal_wanted("auto", {"WAYLAND_DISPLAY": "wayland-1"},
                                             kde_backend=lambda: True)
        self.assertFalse(wanted)
        self.assertIn("no session bus", why)
        self.assertIn("PASTE_PORTAL is off",
                      self.app.portal_wanted("off", env, kde_backend=lambda: True)[1])

    def test_paste_waiting_long_needs_the_waiting_state(self):
        instance = SimpleNamespace(state="paste-waiting", _paste_wait_since=time.monotonic() - 20)
        instance.paste_waiting_long = lambda: self.app.DictateApp.paste_waiting_long(instance)
        self.assertTrue(instance.paste_waiting_long())
        instance.state = "idle"
        self.assertFalse(instance.paste_waiting_long())


class CommandLineTests(SandboxCase):
    def test_version_without_a_display(self):
        env = os.environ.copy()
        env["DISPLAY"] = ""
        env.pop("WAYLAND_DISPLAY", None)
        done = subprocess.run([sys.executable, "-I", APP_FILE, "--version"], env=env,
                              capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("whisper-dictate", done.stdout)

    def test_unknown_option_exits_1(self):
        done = subprocess.run([sys.executable, "-I", APP_FILE, "--nonsense"],
                              capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, core.EXIT_USAGE)
        self.assertIn("unknown option", done.stderr)

    def test_no_display_degrades_to_the_headless_take(self):
        failing = os.path.join(self.box.root, "bin-broken-recorder")
        os.makedirs(failing, exist_ok=True)
        stub = os.path.join(failing, "pw-record")
        with open(stub, "w", encoding="utf-8") as f:
            f.write("#!/bin/sh\nexit 1\n")
        os.chmod(stub, 0o755)
        env = os.environ.copy()
        env["PATH"] = failing + os.pathsep + env["PATH"]
        env["DISPLAY"] = ""
        env.pop("WAYLAND_DISPLAY", None)
        env["GDK_BACKEND"] = "x11"
        done = subprocess.run([sys.executable, "-I", APP_FILE, "--toggle"], env=env,
                              capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, core.EXIT_RECORDING,
                         done.stdout + done.stderr)
        self.assertIn("pw-record", done.stdout + done.stderr)
        self.assertFalse(os.path.exists(os.path.join(core.runtime_dir(), "lock")))

    def test_self_test_exits_0(self):
        import io
        import re
        stream = io.StringIO()
        code = core.selftest(app_file=APP_FILE, stream=stream)
        output = stream.getvalue()
        self.assertEqual(code, 0, output)
        self.assertRegex(output, r"\d+ passed, 0 failed")
        self.assertIn("English target posts to /audio/translations only", output)
        self.assertIn("Arabic target transcribes then translates", output)

    def test_portal_test_refuses_without_a_display(self):
        """The spike never runs headless: it prints why and exits, with no app, bus or dialog."""
        env = os.environ.copy()
        env["DISPLAY"] = ""
        env.pop("WAYLAND_DISPLAY", None)
        env.pop("DBUS_SESSION_BUS_ADDRESS", None)
        done = subprocess.run([sys.executable, "-I", APP_FILE, "--portal-test", "--no-paste"],
                              env=env, capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, core.EXIT_USAGE, done.stdout + done.stderr)
        self.assertIn("needs your desktop session", done.stderr)


# --------------------------------------------------------------------------- GTK on Broadway
BROADWAY_PORT_BASE = 8080          # broadwayd listens for its browser canvas on 8080 + display


def broadway_port_free(number: int) -> bool:
    """Whether `8080 + display` can actually be bound here.

    broadwayd needs both its (abstract) socket and that TCP port; a daemon orphaned by an earlier run
    still holds the port, and broadwayd then prints "Listening" for the socket and exits with
    "Unable to listen to port N" — leaving Gtk.init_check() with no display at all.
    """
    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        probe.bind(("127.0.0.1", BROADWAY_PORT_BASE + number))
    except OSError:
        return False
    finally:
        probe.close()
    return True


def broadway_display_numbers():
    """The display numbers to try, starting at this pid's own, so two suites never pick the same."""
    base = 40 + os.getpid() % 20
    return [40 + (base - 40 + offset) % 20 for offset in range(20)]


def _kill_broadway(process) -> None:
    if process.poll() is None:
        process.kill()
    process.wait(timeout=5)
    if process.stdout is not None:
        process.stdout.close()


def launch_broadway(binary: str, number: int, settle: float = 0.3):
    """Start broadwayd on one display; None when it never bound its TCP port.

    The "Listening" line is printed for the socket *before* the TCP port is bound, so the process is
    polled again after a short settle: a late bind failure must be retried on another display instead
    of silently handing out a display GTK opens as None.
    """
    process = subprocess.Popen([binary, f":{number}"], stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, text=True)
    listening = False
    deadline = time.time() + 5
    while time.time() < deadline:
        if process.poll() is not None:
            break
        if not select.select([process.stdout], [], [], 0.1)[0]:
            continue
        line = process.stdout.readline()
        if not line:                              # stdout closed: the daemon is gone
            break
        if "Listening" in line:
            listening = True
            break
    if listening:
        time.sleep(settle)
        if process.poll() is None:
            return process
    _kill_broadway(process)
    return None


def start_broadway():
    """A private headless Broadway display, so real GTK windows can be drawn without X or Wayland."""
    binary = shutil.which("broadwayd")
    if binary is None:
        return None, None
    for number in broadway_display_numbers():
        if not broadway_port_free(number):
            continue
        process = launch_broadway(binary, number)
        if process is not None:
            return process, f":{number}"
    return None, None


def stop_broadway(process) -> None:
    if process is None:
        return
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)
    if process.stdout is not None:
        process.stdout.close()


class FakeWindowApp:
    """The DictateApp attributes a lone PillWindow or SettingsWindow touches, with no engine."""

    def __init__(self, config=None):
        self.config = config or core.Config(app_url="http://127.0.0.1:8010")
        self.applied = []
        self.logs = []
        self.state = "idle"                    # the status card's word for the app state
        self.watched = False
        # the KDE paste row: a Settings window reads these, and nothing here talks to a portal
        self.paste_state = "unknown"
        self.paste_detail = ""
        self._paste_busy = False
        self.paste_actions = []

    def _watch_shortcuts(self):
        self.watched = True

    def paste_waiting_long(self, seconds: float = 12.0):
        return False

    def paste_row(self):
        return app_module().paste_status(self.paste_state, portal=self.config.paste_portal)

    def paste_controllable(self):
        return True

    def paste_probe_async(self):
        self.paste_actions.append("probe")
        return False

    def paste_allow(self):
        self.paste_actions.append("allow")
        return ""

    def paste_revoke(self):
        self.paste_actions.append("revoke")
        return ""

    def set_pill_paused(self, value):
        pass

    def bubble_pressed(self):
        pass

    def bubble_released(self):
        pass

    def pill_action(self):
        pass

    def pill_destroyed(self):
        pass

    def settings_closed(self):
        pass

    def _load_config(self):
        """What the real app does on `open_settings`: the file is the truth, and `present` re-reads it."""
        try:
            self.config = core.Config.load()
        except core.ConfigError:
            pass
        return self.config

    def log(self, *args):
        self.logs.append(args[0] if args else "")

    def apply_config(self, config):
        self.config = config
        self.applied.append(config)


def gui_probe(display: str) -> int:
    """The GTK window checks, run in a child process on a Broadway display.

    Only a broadway display is ever opened here: the child is started with `GDK_BACKEND=broadway`
    and without DISPLAY/WAYLAND_DISPLAY, and this function draws nothing if GTK opens anything
    else — the suite must never put a window on the owner's live session.

    The probe also makes its **own** sandbox and holds it for the whole run, so `--gui-probe` by hand
    can never read or write the owner's real HOME. (A bare `core.sandbox().__enter__()` does not: its
    `finally` runs as soon as the temporary generator is collected, and `Config.save()` then writes
    the real `~/.config/whisper-asr/dictate.conf` — that is how a review probe overwrote it.)
    """
    if os.environ.get("GDK_BACKEND") != "broadway":
        print(f"FAIL environment: GDK_BACKEND is {os.environ.get('GDK_BACKEND')!r}, not 'broadway'")
        return 2
    runtime = os.environ.get("XDG_RUNTIME_DIR")     # the Broadway socket lives here, not in the box
    sandbox = core.sandbox()
    box = sandbox.__enter__()
    try:
        if runtime:
            os.environ["XDG_RUNTIME_DIR"] = runtime
        home = os.environ.get("HOME", "")
        config = os.path.abspath(core.config_path())
        if not (home and home.startswith(box.root) and config.startswith(box.root)):
            print(f"FAIL sandbox: HOME={home!r} config={config!r} are not under {box.root!r}")
            return 2
        return _gui_probe_body(display)
    finally:
        sandbox.__exit__(None, None, None)


def _gui_probe_body(display: str) -> int:
    """The checks themselves; `gui_probe` owns the sandbox and the display guard."""
    try:
        import cairo
        import gi
        gi.require_version("Gtk", "3.0")
        gi.require_version("Gdk", "3.0")
        from gi.repository import Gdk, Gtk
    except (ImportError, ValueError) as exc:
        print(f"SKIP PyGObject/GTK3 is not usable ({exc})")
        return 3
    ready, _argv = Gtk.init_check([sys.argv[0]])
    shown = Gdk.Display.get_default()
    kind = type(shown).__name__ if shown is not None else None
    if not ready or "Broadway" not in (kind or ""):
        print(f"FAIL display: GTK opened {kind} instead of Broadway")
        return 2
    print(f"display: {kind} {display}")
    app = load_app_module()
    screen = Gdk.Screen.get_default()
    loaded_provider = [None]

    def load_sheet(dark: bool) -> None:
        """Install the whole sheet for one scheme, as `DictateApp._reload_css` does on a theme flip.

        Replacing the previous provider is what makes the switch check measure the *resolved* colour per
        scheme: a single sheet loaded once would keep the light pair under a dark theme.
        """
        provider = Gtk.CssProvider()
        provider.load_from_data(app.style_css(dark).encode("utf-8"))
        if loaded_provider[0] is not None:
            Gtk.StyleContext.remove_provider_for_screen(screen, loaded_provider[0])
        Gtk.StyleContext.add_provider_for_screen(screen, provider,
                                                 Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        loaded_provider[0] = provider

    load_sheet(bool(Gtk.Settings.get_default().get_property("gtk-application-prefer-dark-theme")))

    def settle(rounds: int = 60) -> None:
        for _ in range(rounds):
            while Gtk.events_pending():
                Gtk.main_iteration()
        Gdk.Display.get_default().sync()

    def pump(seconds: float = 0.3) -> None:
        """Let a popover's popdown transition finish.

        Broadway advances GTK's animations only while events are pumped, and a reopen while the
        previous popdown still runs is ignored — so each picker check pumps between the two.
        """
        end = time.time() + seconds
        while time.time() < end:
            settle(1)

    def settled_client(pill, timeout: float = 2.0):
        """The window's client size, once its allocation agrees with it.

        Broadway intermittently serves one late frame whose toplevel allocation is the *server*
        rect — the 310 × 66 client plus 8 px of decoration — and every child is laid out 8 px
        wider (the 300 px shape reads 308, the 234 px line 242). Measured: 2 of 60 windows, and
        the frame after it is correct again. Each check below waits for that settled frame and
        takes its size from `get_size()`, so the inflated one cannot leak into a measurement.
        """
        deadline = time.time() + timeout
        size = pill.get_size()
        allocation = pill.get_allocation()
        while time.time() < deadline:
            size = pill.get_size()
            allocation = pill.get_allocation()
            if (allocation.width, allocation.height) == (size.width, size.height):
                settle()                          # the next frame has to agree too
                size = pill.get_size()
                allocation = pill.get_allocation()
                if (allocation.width, allocation.height) == (size.width, size.height):
                    return size
            time.sleep(0.02)
            settle()
        raise AssertionError(f"the allocation stayed {allocation.width} × {allocation.height} "
                             f"for a {size.width} × {size.height} client")

    class SkipCheck(Exception):
        """This check measures text with the owner's own font; a container's fallback font is not a failure."""

    def owner_font() -> bool:
        """`Noto Sans 10` is the owner's `gtk-font-name`; the pill's character budgets were measured with it."""
        name = str(Gtk.Settings.get_default().get_property("gtk-font-name") or "").strip().lower()
        return name.startswith("noto sans")

    def require_owner_font() -> None:
        name = str(Gtk.Settings.get_default().get_property("gtk-font-name") or "").strip()
        if not owner_font():
            raise SkipCheck(f"font is {name!r}, not the owner's Noto Sans 10")

    def set_theme(dark: bool) -> None:
        settings = Gtk.Settings.get_default()
        settings.set_property("gtk-theme-name", "Adwaita")
        settings.set_property("gtk-application-prefer-dark-theme", dark)
        settle()

    def make_pill():
        pill = app.PillWindow(FakeWindowApp())
        pill.show_bubble_mode()
        settle()
        settled_client(pill)
        return pill

    def pixel(image, x: int, y: int):
        """(r, g, b, a) of one pixel; ARGB32 is stored as B, G, R, A bytes on little-endian."""
        offset = y * image.get_stride() + x * 4
        blue, green, red, alpha = bytes(image.get_data())[offset:offset + 4]
        return (red / 255.0, green / 255.0, blue / 255.0, alpha / 255.0)

    def disc_and_glyph(pill):
        """The disc colour (away from the mic) and the glyph colour (inside the capsule)."""
        allocation = pill.surface.get_allocation()
        image = cairo.ImageSurface(cairo.FORMAT_ARGB32, allocation.width, allocation.height)
        pill.surface.draw(cairo.Context(image))
        image.flush()
        cx, cy = allocation.width // 2, allocation.height // 2
        return pixel(image, cx - 16, cy - 16), pixel(image, cx, cy - 6)

    def bubble_contrast(dark: bool) -> None:
        pill = make_pill()
        try:
            set_theme(dark)
            pill.surface.queue_draw()
            settle()
            background = pill.bubble_background()
            assert background[3] > 0.5, f"the theme gave the bubble no surface: {background}"
            disc, glyph = disc_and_glyph(pill)
            assert disc[3] == 1.0, f"the disc is not opaque: {disc}"
            assert core.contrast_ratio(disc, glyph) >= 4.5, f"disc {disc} against glyph {glyph}"
        finally:
            pill.destroy()
            settle(10)

    def fallback_contrast(dark: bool) -> None:
        """The old defect: a transparent surface forced to alpha 1 came out black."""
        pill = make_pill()
        try:
            pill.bubble_background = lambda: (0.0, 0.0, 0.0, 0.0)
            set_theme(dark)
            pill.surface.queue_draw()
            settle()
            disc, glyph = disc_and_glyph(pill)
            assert abs(disc[0] - core.BUBBLE_FALLBACK_DISC[0]) < 0.01, f"not the dark disc: {disc}"
            assert disc[0] > 0.05, f"the disc is pure black: {disc}"
            assert core.contrast_ratio(disc, glyph) >= 4.5, f"disc {disc} against glyph {glyph}"
        finally:
            pill.destroy()
            settle(10)

    def surface_source() -> None:
        """The surface is read from the pill box: a background on the box would cover the mic."""
        pill = make_pill()
        try:
            context = pill.surface.get_style_context()
            alpha = context.get_background_color(Gtk.StateFlags.NORMAL).alpha
            assert alpha <= 0.01, f"the EventBox has a background ({alpha}); it covers the mic"
            assert pill.bubble_background()[3] > 0.5, "the pill box gave no surface colour"
        finally:
            pill.destroy()
            settle(10)

    def window_recovery() -> None:
        """The owner's 2026-10-25 bug, on a real window.

        An out-of-band unmap leaves GTK's `get_visible()`/`get_mapped()` both saying the widget is
        fine, so the repair has to come from the screen state (`unmap-event`, WITHDRAWN). This is the
        regression the widget flags hid: repairing only when `get_mapped()` was False did nothing.
        """
        owner = FakeWindowApp()
        pill = app.PillWindow(owner)
        host = SimpleNamespace(pill=pill, no_pill=False, _quitting=False, _repair_at=0.0,
                               log=owner.log, _log=owner.log)
        try:
            pill.show_pill_mode()
            pill.render(app.PillModel("Transcribing…", "3.4 s of audio"))
            settle()
            assert pill.get_mapped(), "the pill did not map on the headless display"
            assert not pill.lost(), "a mapped pill is reported lost"
            assert "pill window mapped" in owner.logs, owner.logs
            assert not pill.spinner.get_visible() and not pill.drain.get_visible(), \
                "render's hidden children came back"

            pill.get_window().hide()                 # out of band: the WM unmaps, the widget stays up
            settle()
            assert "pill window unmapped" in owner.logs, owner.logs
            assert pill.get_visible() and pill.get_mapped(), \
                "GTK stopped reporting the widget visible: the probe no longer covers the defect"
            assert app.window_withdrawn(pill.get_window()), \
                f"the GdkWindow is not withdrawn: {pill.get_window().get_state()}"
            assert pill.lost(), "an out-of-band unmapped window is not reported lost"

            assert app.DictateApp._repair_pill(host), "the app did not repair the lost window"
            settle()
            assert pill.get_mapped(), "reassert did not map the window again"
            assert not app.window_withdrawn(pill.get_window()), pill.get_window().get_state()
            assert not pill.lost(), "the re-mapped window is still reported lost"
            assert not pill.spinner.get_visible() and not pill.drain.get_visible(), \
                "the repair re-showed children render() had hidden"
            assert owner.logs.count("pill window re-shown") == 1, owner.logs
            assert app.DictateApp._repair_pill(host) is False, "a healthy window was repaired again"
            assert owner.logs.count("pill window re-shown") == 1, owner.logs
            pill.hide()                               # an intentional hide is not the defect
            settle()
            assert owner.logs.count("pill window unmapped") == 1, owner.logs
        finally:
            pill.destroy()
            settle(10)

    def mode_sizes() -> None:
        """#42's shapes in windows that are 5 px larger per side, for 45a's shadow."""
        pill = app.PillWindow(FakeWindowApp())
        try:
            pill.show_bubble_mode()
            settle()
            assert tuple(pill.get_size_request()) == app.BUBBLE_WINDOW, pill.get_size_request()
            assert pill.get_resizable(), "GTK ignores resize() on a non-resizable window"
            assert (pill.get_default_size().width, pill.get_default_size().height) \
                == app.BUBBLE_WINDOW, pill.get_default_size()
            pill.show_pill_mode()
            assert pill._size_check_source is not None, "no post-map size check was armed"
            assert tuple(pill.get_size_request()) == app.PILL_WINDOW, pill.get_size_request()
            assert (pill.get_default_size().width, pill.get_default_size().height) \
                == app.PILL_WINDOW, pill.get_default_size()
            settle()
            pill.show_bubble_mode()                 # collapse ...
            settle()
            pill.show_pill_mode()                   # ... and a later take asks for the pill again
            assert pill.mode == "pill"
            assert tuple(pill.get_size_request()) == app.PILL_WINDOW, pill.get_size_request()
            settle()
        finally:
            pill.destroy()
            settle(10)

    def pill_shape_and_drain() -> None:
        """45c + 45i: the drawn pill is 300 × 56, and the drain bar stays inside its radius."""
        pill = app.PillWindow(FakeWindowApp())
        try:
            pill.show_pill_mode()
            pill.render(app.pill_model("done-typed", text="hello"))
            settle()
            time.sleep(app.SIZE_CHECK_MS / 1000.0 + 0.1)      # the post-map size check
            settle()
            client = settled_client(pill)                     # get_size(), never the server rect
            assert (client.width, client.height) == app.PILL_WINDOW, (client.width, client.height)
            box = pill.outer.get_allocation()
            assert (box.width, box.height) == (app.PILL_WIDTH, app.PILL_HEIGHT), \
                f"the pill renders {box.width} × {box.height}, not 300 × 56"
            bar = pill.drain.get_allocation()
            assert tuple(pill.drain.get_size_request()) == (app.DRAIN_WIDTH, app.DRAIN_HEIGHT), \
                pill.drain.get_size_request()
            assert (bar.width, bar.height) == (app.DRAIN_WIDTH, app.DRAIN_HEIGHT), \
                (bar.width, bar.height)
            border = 1                              # the .pill CSS border the margins sit inside
            assert bar.x - (box.x + border) == app.DRAIN_MARGIN_START, (bar.x, box.x)
            assert (box.y + box.height - border) - (bar.y + bar.height) \
                == app.DRAIN_MARGIN_BOTTOM, (bar.y, box.y, box.height)
            # The pill is inset at the bar's height by the corner curve: r − sqrt(r² − (r − 2)²).
            # 20 px of margin is clear of that 17.6 px inset, so the bar never crosses the corner.
            radius = app.PILL_RADIUS
            inset = radius - (radius ** 2 - (radius - app.DRAIN_MARGIN_BOTTOM) ** 2) ** 0.5
            assert bar.x - (box.x + border) >= inset, \
                f"the bar starts {bar.x - (box.x + border)} px in, needs {inset:.1f}"
            assert (box.x + box.width - border) - (bar.x + bar.width) >= inset, \
                "the bar runs out of the rounded corner"
        finally:
            pill.destroy()
            settle(10)

    def one_state(state_name, **kwargs):
        """A fresh pill, mapped and drawn in one state.

        A child-visibility change only re-allocates on the next frame, and a headless Broadway
        display has no client asking for frames, so each state is built from its own mapped window
        rather than re-rendered into one.
        """
        window = app.PillWindow(FakeWindowApp())
        window.show_pill_mode()
        window.render(app.pill_model(state_name, **kwargs))
        settle()
        time.sleep(app.SIZE_CHECK_MS / 1000.0 + 0.1)      # the post-map size check
        settle()
        settled_client(window)                            # never the decoration-inflated frame
        return window

    def collapsed_slot() -> None:
        """45b: no bars and no spinner means no slot, so the text starts at the inset and the
        quote gets the whole 234 px line (measured: 36 characters at 11.5 px)."""
        pill = one_state("done-pasted", text="hello")
        try:
            content = pill.middle.get_parent()          # P8.1 item 5: the preview row sits above it in `outer`
            assert not pill.left.get_visible(), "an empty level slot is still allocated"
            client = pill.get_size()
            assert client.width == app.PILL_WINDOW[0], (client.width, client.height)
            middle = pill.middle.get_allocation()
            assert middle.x - content.get_allocation().x == app.TEXT_INSET, \
                (middle.x, content.get_allocation().x)
            line = pill.line2.get_allocation()
            assert line.x == middle.x, (line.x, middle.x)
            # 45b: the line is what the 310 px client leaves after the shadow room, the .pill
            # border, the text inset and the copy button with its 10 px end margin. Deriving it
            # from the client size keeps a decoration-inflated allocation out of the measurement.
            border = 1                                   # .pill's CSS border, as in the drain check
            budget = (client.width - 2 * app.SHADOW_ROOM - 2 * border - app.TEXT_INSET
                      - (pill.action.get_allocation().width + 10))
            assert line.width == budget == 234, \
                f"the quote line got {line.width} px; a {client.width} px client leaves {budget}"
            # The quote budget is the measured fit: 36 characters plus quotes and ellipsis come
            # to 226 px, while the old 39-character budget rendered 244 px and was cut again.
            preview = app.quote_preview("x" * 80)
            assert len(preview) == app.QUOTE_CHARS + 3, len(preview)
            require_owner_font()                         # the px budget is this font's own measurement
            widest = pill.line2.create_pango_layout(preview).get_pixel_size()[0]
            if widest > line.width:
                raise AssertionError(f"the quote budget needs {widest} px of {line.width}")
            old = app.quote_preview("x" * 80, app.QUOTE_CHARS + 3)
            assert pill.line2.create_pango_layout(old).get_pixel_size()[0] > line.width, \
                "the probe no longer sees the overflow the quote budget guards against"
        finally:
            pill.destroy()
            settle(10)

        for state_name, spinner, bars, kwargs in (("listening", False, True, {"elapsed": 3}),
                                                  ("transcribing", True, False, {"duration": 3})):
            pill = one_state(state_name, **kwargs)
            try:
                content = pill.middle.get_parent()
                assert pill.left.get_visible(), f"{state_name}: the level slot is missing"
                assert pill.level.get_visible() == bars, (state_name, pill.level.get_visible())
                assert pill.spinner.get_visible() == spinner, (state_name, pill.spinner.get_visible())
                middle = pill.middle.get_allocation()
                assert middle.x - content.get_allocation().x == 16 + 34 + app.SLOT_GAP, \
                    (state_name, middle.x - content.get_allocation().x)
            finally:
                pill.destroy()
                settle(10)

    def quiet_line2_fits() -> None:
        """45d: the auto-stop count must survive on the longest target and the widest count.

        `Translate → Vietnamese · quiet 2.5 s` measured 198 px against the 190 px line 2 a take
        leaves the text (the 34 px level slot and the 36 px Stop button take the rest; the 30 s
        setting makes it 205 px), so Pango ellipsised the countdown itself. The target name is
        dropped while the count runs, which is what the copy assertions below measure.
        """
        pill = one_state("listening", mode="translate", translate_target="vi", quiet=30.0,
                         elapsed=12)
        try:
            line = pill.line2
            width = line.get_allocation().width
            assert width == 190, f"a take leaves line 2 {width} px, not the measured 190"
            assert line.get_text() == "Translate · quiet 30.0 s", line.get_text()

            require_owner_font()                         # px widths are this font's own measurement

            def fit(text: str) -> int:
                return line.create_pango_layout(text).get_pixel_size()[0]

            for code in core.TRANSLATE_TARGETS:
                text = app.pill_model("listening", mode="translate", translate_target=code,
                                      quiet=30.0).line2
                assert text == "Translate · quiet 30.0 s", (code, text)
            for text in ("Translate · quiet 2.5 s", "Translate · quiet 30.0 s",
                         "Dictate · quiet 2.5 s", "Dictate · Arabic · quiet 30.0 s"):
                assert fit(text) <= width, f"{text!r} needs {fit(text)} px of {width}"
            # The copy that overflowed, so the probe can never quietly stop covering it.
            for target in ("vi", "pt", "id"):
                old = f"Translate → {core.translate_target_name(target)} · quiet 2.5 s"
                assert fit(old) > width, f"{old!r} fits now: the probe lost its overflow"
        finally:
            pill.destroy()
            settle(10)

    def line2_written_only_on_change() -> None:
        """45d: the 100 ms tick calls `set_line2` 10×/s, so a repeat must cost nothing."""
        pill = one_state("listening", elapsed=4)
        try:
            calls = []
            original = pill.line2.set_text
            pill.line2.set_text = lambda text: (calls.append(text), original(text))[1]
            pill.set_line2("Dictate · quiet 1.2 s")
            pill.set_line2("Dictate · quiet 1.2 s")
            pill.set_line2("Dictate · quiet 1.3 s")
            assert calls == ["Dictate · quiet 1.2 s", "Dictate · quiet 1.3 s"], calls
            assert pill.line2.get_text() == "Dictate · quiet 1.3 s", pill.line2.get_text()
        finally:
            pill.destroy()
            settle(10)

    def bubble_press_hit_area() -> None:
        """45a: the 66 px window carries a 56 px disc, so only a press on the disc starts a take."""
        class PressApp(FakeWindowApp):
            presses = 0
            releases = 0

            def bubble_pressed(self):
                self.presses += 1

            def bubble_released(self):
                self.releases += 1

        owner = PressApp()
        pill = app.PillWindow(owner)
        try:
            pill.show_bubble_mode()
            settle()
            settled_client(pill)                  # the surface fills the settled window
            mask = pill.surface.get_events()
            assert mask & Gdk.EventMask.BUTTON_PRESS_MASK, mask
            assert mask & Gdk.EventMask.BUTTON_RELEASE_MASK, mask
            assert pill.surface.get_allocation().width == app.BUBBLE_WINDOW[0], \
                pill.surface.get_allocation()
            width, height = app.BUBBLE_WINDOW
            on_disc = SimpleNamespace(button=1, x=width // 2, y=height // 2)
            assert pill._on_bubble_press(pill.surface, on_disc) is True, \
                "a press on the disc was refused"
            assert owner.presses == 1 and pill._pressed, (owner.presses, pill._pressed)
            pill._on_bubble_release(pill.surface, SimpleNamespace(button=1))
            assert (owner.releases, pill._pressed) == (1, False), (owner.releases, pill._pressed)
            for x, y in ((1, 1), (width - 2, height - 2), (2, height // 2),
                         (width // 2, 1), (width // 2, height - 2)):
                started = pill._on_bubble_press(pill.surface, SimpleNamespace(button=1, x=x, y=y))
                assert started is False, f"the transparent band at ({x}, {y}) started a take"
                assert owner.presses == 1 and not pill._pressed, (x, y, owner.presses)
        finally:
            pill.destroy()
            settle(10)

    def shadow_rings() -> None:
        """45a: three rings under the disc and under the pill, fading away from the shape."""
        def alpha(image, x: int, y: int) -> float:
            stride = image.get_stride()
            return bytes(image.get_data())[y * stride + x * 4 + 3] / 255.0

        def draw(widget):
            allocation = widget.get_allocation()
            image = cairo.ImageSurface(cairo.FORMAT_ARGB32, allocation.width, allocation.height)
            widget.draw(cairo.Context(image))
            image.flush()
            return image

        pill = app.PillWindow(FakeWindowApp())
        try:
            pill.show_bubble_mode()
            settle()
            settled_client(pill)                  # measure the settled frame, not a late one
            allocation = pill.surface.get_allocation()
            image = draw(pill.surface)
            cx, cy = allocation.width // 2, allocation.height // 2
            radius = int(app.BUBBLE_SIZE / 2) - 1
            centre = cy + int(app.SHADOW_OFFSET_Y)      # the rings sit 1 px below the disc's centre

            def shade(distance: int) -> float:
                return alpha(image, cx, centre + distance)   # below the disc: no rim or disc edge

            assert alpha(image, cx, cy) > 0.99, "the disc is not painted"
            near = shade(radius + 1)            # the +1 ring, plus the two behind it
            mid = shade(radius + 2)             # the +2 ring, plus the +4 one
            outer = shade(radius + 3)           # the +4 ring alone
            outside = alpha(image, cx + radius + 5, centre)   # past the +4 ring, same row
            assert outside == 0.0, f"the shadow spills past its 5 px room: {outside}"
            assert 0.12 <= near <= 0.30, near
            assert 0.05 <= mid <= 0.20 and mid < near, (near, mid)
            assert 0.03 <= outer <= mid, (mid, outer)
            assert centre + radius + 5 <= allocation.height, "the disc has no room for the shadow"
        finally:
            pill.destroy()
            settle(10)

        pill = one_state("done-typed", text="hello")      # a second window: mode changes need a map
        try:
            image = draw(pill.surface)
            box = pill.outer.get_allocation()
            # 1 px of the +1 offset is hidden above the box, so the bands above are +1..+3 only.
            above = [alpha(image, box.x + box.width // 2, box.y - step) for step in (1, 2, 3, 4)]
            assert above[3] == 0.0, f"the pill shadow spills past its room: {above}"
            assert above[0] > above[1] > 0.0 and above[1] == above[2], above
            left = [alpha(image, box.x - step, box.y + box.height // 2) for step in (1, 2, 4, 5)]
            assert left[3] == 0.0, left
            assert left[0] > left[1] > left[2] > 0.0, left
        finally:
            pill.destroy()
            settle(10)

    # -- #55c-gtk "L1 revised": the sidebar window -------------------------------
    def walk(widget):
        yield widget
        if isinstance(widget, Gtk.Container):
            for child in widget.get_children():
                yield from walk(child)

    def row_texts(window, page):
        """`(title, subtitle)` per row, in page order — the text column is the row's first box.

        A caption row (`_caption`: a lone label, not a title+control pair) reads as `("", text)`.
        """
        out = []
        for listing in [w for w in walk(window.pages[page]["box"])
                        if isinstance(w, Gtk.ListBox)]:
            for row in listing.get_children():
                child = row.get_child()
                if isinstance(child, Gtk.Label):
                    out.append(("", child.get_text()))
                    continue
                text = child.get_children()[0]
                labels = [w for w in text.get_children() if isinstance(w, Gtk.Label)]
                pair = [label.get_text() for label in labels[:2]]
                out.append(tuple(pair + [""] * (2 - len(pair))))
        return out

    def fake_health(result=None):
        """The card's own probe, stubbed: no test here talks to a real app."""
        calls = []
        answer = dict(result or {"ok": True, "reason": "ok", "model": "large-v3-turbo",
                                 "ms": 96, "message": ""})
        original = app.core.test_connection

        def probe(config, timeout=0):
            calls.append(config.app_url)
            return dict(answer)

        app.core.test_connection = probe
        return calls, original

    def page_window(page):
        """A window whose first frame shows `page`: Broadway never re-allocates a page switch."""
        window = app.SettingsWindow(FakeWindowApp(core.Config(app_url="http://127.0.0.1:8010")))
        window.stack.set_visible_child_name(page)
        window.present()
        settle()
        return window

    def send_page_key(window, keyval) -> None:
        """One key press through the window's focus chain, the way GTK dispatches a real one.

        `Gtk.propagate_event` on the toplevel hands the event to the focus widget and then walks up its
        ancestors — the path a Gtk.ListBox or the sidebar's own list can intercept. Emitting on a box, or
        `gtk_test_widget_send_key`, skips that: it never proves the key reaches the page from where the focus is.
        """
        event = Gdk.Event.new(Gdk.EventType.KEY_PRESS)
        event.keyval = keyval
        event.window = window.get_window()
        Gtk.propagate_event(window, event)
        settle()

    def sidebar_row(window, title: str):
        """The sidebar's own row for a page title (GTK's scroller > viewport > list, one label per page)."""
        for listing in [w for w in walk(window.sidebar) if isinstance(w, Gtk.ListBox)]:
            for row in listing.get_children():
                if any(isinstance(w, Gtk.Label) and w.get_text() == title for w in walk(row)):
                    return row
        raise AssertionError(f"no sidebar row titled {title!r}")

    def wait_for(predicate, seconds: float = 3.0) -> bool:
        deadline = time.time() + seconds
        while time.time() < deadline:
            settle(2)
            if predicate():
                return True
            time.sleep(0.01)
        return False

    def write_shortcuts(**fields) -> None:
        path = core.shortcuts_state_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        state = {"mode": "toggle", "requested": "toggle", "hold_available": True,
                 "written_at": 1.0,
                 "chords": {"dictate": "Meta+Alt+D", "translate": "Meta+Alt+T"}}
        state.update(fields)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(state, handle)

    def settings_pages_and_copy() -> None:
        """Seven sidebar pages, every field and hint on its own page, Close/Apply, switches."""
        calls, original = fake_health()
        window = app.SettingsWindow(FakeWindowApp(core.Config(app_url="http://127.0.0.1:8010")))
        try:
            window.present()                    # mapped, so every page gets a real allocation
            settle()
            expected = app.settings_window_size(app.screen_height())
            assert (window.get_size().width, window.get_size().height) == expected, \
                (window.get_size(), expected)
            assert not window.get_resizable(), "45h's fixed size is kept"
            pages = [window.stack.get_child_by_name(name) for name in
                     ("connection", "shortcuts", "language", "cleanup", "recording", "paste",
                      "access")]
            assert all(pages), "a page is missing"
            titles = [window.stack.child_get_property(page, "title") for page in pages]
            assert titles[:6] == ["Connection", "Shortcuts", "Language & Model", "Clean up",
                                  "Recording", "Paste"], titles
            assert titles[6].startswith("Access"), titles   # the `!` is settings_access_marker's job
            connection = row_texts(window, "connection")
            assert connection[:3] == [
                ("App URL", "Where Whisper ASR runs."),
                ("Password", "Only if the app has one. Stored 0600."),
                (core.config_path(), "0600 · the same file and keys as the Mac app.")], connection
            # 62e: the Startup group plays General's role on this sidebar
            assert connection[3][0] == "Launch at login", connection
            assert "system tray" in connection[3][1], connection
            shortcuts = row_texts(window, "shortcuts")
            assert shortcuts[0] == ("Shortcut mode",
                                    "Press Meta+Alt+D to start, press again to stop."), shortcuts
            assert shortcuts[1:3] == [
                ("Dictate", "KDE shortcut · runs whisper-dictate --toggle"),
                ("Translate", "KDE shortcut · runs whisper-dictate --translate")], shortcuts
            # P8.1 items 3–4: the new keys' read-only rows follow.
            assert [title for title, _hint in shortcuts[3:]] == [t for t, _l in app.ACTION_ROWS.values()], shortcuts
            assert row_texts(window, "language") == [
                ("Model", "Used for every take."),
                ("Language", "Auto detects each take."),
                ("Translate target", "Where the second shortcut translates into.")], \
                row_texts(window, "language")
            recording = row_texts(window, "recording")
            assert recording[0] == (                                   # 62d: the mic comes first
                "Microphone", "Unplugged? The take uses the system default and the pill says so."), \
                recording
            assert recording[1:] == [
                ("Max seconds", "Stops and transcribes at the limit. 0 = no limit."),
                ("Stop after silence", "Stops by itself after you stop speaking. 0 = never."),
                ("Mic bubble", "Hold it to dictate; release to stop."),
                ("Show words while speaking", app.PREVIEW_HINT)], recording      # P8.1 item 5 (#76-2)
            cleanup = row_texts(window, "cleanup")
            # P8.1 item 2: the Tone per app link row follows the example (shown only with Per app).
            assert [title for title, _hint in cleanup] == [
                "Clean up", "Style", "", "Tone per app", "If the text model is slow", "Text model", "",
                "GPU sharing"], cleanup
            assert cleanup[1][1] == app.CLEANUP_STYLE_HINTS["light"], cleanup
            assert app.CLEANUP_STYLE_EXAMPLES["light"] in cleanup[2][1], cleanup
            assert cleanup[5][1] == "App-wide: console clean-up and translate use it too.", cleanup
            paste = row_texts(window, "paste")
            assert paste[0][0] == "Paste at the cursor" and "Allow now" in paste[0][1], paste
            assert paste[1] == ("When to paste", "The chord the app presses for you."), paste
            assert paste[2] == ("Restore clipboard", app.RESTORE_CLIPBOARD_HINT), paste      # 62f
            access = row_texts(window, "access")
            assert [title for title, _hint in access] == ["Paste grant", "Keyboard access", ""], access
            assert "Allow now" in access[0][1], access
            assert access[2][1] == app.ACCESS_KEYBOARD_NOTE, access
            # On/off rows are switches (owner approved the Mac-like look), not `On` check boxes.
            assert isinstance(window.auto_stop, Gtk.Switch), type(window.auto_stop)
            assert isinstance(window.mic_bubble, Gtk.Switch), type(window.mic_bubble)
            # 62e/62f: the two new switches, and every switch carries the contrast-fixed class
            assert isinstance(window.autostart, Gtk.Switch), type(window.autostart)
            assert isinstance(window.restore_clipboard, Gtk.Switch), type(window.restore_clipboard)
            for name in ("auto_stop", "mic_bubble", "autostart", "restore_clipboard"):
                switch = getattr(window, name)
                assert "wd-switch" in switch.get_style_context().list_classes(), name
            # #61b: the text model row is a MenuButton + Popover with grouped rows, never a ComboBox
            assert isinstance(window.text_model_button, Gtk.MenuButton), type(window.text_model_button)
            assert window.text_model_list.get_selection_mode() == Gtk.SelectionMode.SINGLE
            # 62d: the microphone picker is the same popover control, not a ComboBox
            assert isinstance(window.mic_button, Gtk.MenuButton), type(window.mic_button)
            # 58c: the three-way rows are linked radios with their indicator off; each option is named by its
            # tooltip ("Style: Formal"), and the row's title labels the group through a mnemonic relation.
            # P8.1 item 2 (#73-5): Style has six choices now — the menu picker, like Model and Language.
            assert isinstance(window.cleanup_style, Gtk.MenuButton), type(window.cleanup_style)
            assert window.cleanup_style.get_accessible().get_name() == "Style"
            for name, title in (("cleanup_mode", "Clean up"), ("gpu_policy", "GPU sharing")):
                buttons = window.pickers[name]["rows"]
                assert all(isinstance(b, Gtk.RadioButton) for b in buttons.values()), name
                assert not any(b.get_mode() for b in buttons.values()), name
                for value, button in buttons.items():
                    assert button.get_tooltip_text() == f"{title}: {dict(window.pickers[name]['labels'])[value]}", \
                        (name, value, button.get_tooltip_text())
                    assert button.get_accessible().get_name(), (name, value)
            for label in [w for w in walk(window.pages["cleanup"]["box"]) if isinstance(w, Gtk.Label)]:
                if label.get_text() in ("Clean up", "GPU sharing"):     # Style is a menu picker (P8.1 item 2)
                    target = label.get_mnemonic_widget()
                    assert isinstance(target, Gtk.RadioButton), (label.get_text(), target)
            # KDE convention: Close / Apply; the Test button lives in the status card.
            assert window.close_button.get_label() == "Close"
            assert window.save_button.get_label() == "Apply"
            assert window.test_button.get_label() == "Test connection"
            assert window.silence_units.get_text() == "seconds"
            # Every hint still fits the 500 px content column without being clipped.
            for page, attribute in (("shortcuts", "shortcut_hint"), ("language", "target_hint"),
                                    ("paste", "paste_hint"), ("access", "access_paste_hint"),
                                    ("cleanup", "cleanup_style_hint"),
                                    ("cleanup", "text_model_line"), ("recording", "mic_hint_label")):
                other = page_window(page)
                try:
                    label = getattr(other, attribute)
                    assert label.get_allocation().width > 0, (page, label.get_text())
                    assert label.get_layout().get_pixel_size()[0] <= label.get_allocation().width, \
                        (page, label.get_text(), label.get_layout().get_pixel_size(),
                         label.get_allocation().width)
                finally:
                    other.destroy()
                    settle(10)
            assert window.get_size().width == expected[0], "a row widened the window"
        finally:
            app.core.test_connection = original
            window.destroy()
            settle(10)

    def settings_rounded_boxes() -> None:
        """The design's own tree, and the end of the old 768 px form scroll.

        Per page: `Gtk.ScrolledWindow` > vertical box > `Gtk.Label.wd-heading` +
        `Gtk.Frame.wd-group` > `Gtk.ListBox.wd-boxed` (selection NONE, rows not activatable,
        `Gtk.Separator.wd-sep` headers with the 12 px inset). Each page's natural height stays
        under 500 px, so nothing needs the old 690 px form's 768 px scroll.
        """
        window = app.SettingsWindow(FakeWindowApp(core.Config(app_url="http://127.0.0.1:8010")))
        try:
            settle()
            for name, page in window.pages.items():
                scroll, box = page["scroll"], page["box"]
                assert isinstance(scroll, Gtk.ScrolledWindow), name
                assert scroll.get_policy()[0] == Gtk.PolicyType.NEVER, name
                assert not scroll.get_overlay_scrolling(), f"{name}: the bar would sit over a control"
                children = box.get_children()
                assert isinstance(children[0], Gtk.Label), (name, children[0])
                assert "wd-heading" in children[0].get_style_context().list_classes(), name
                frames = [child for child in children if isinstance(child, Gtk.Frame)]
                assert frames, f"{name}: no group card"
                for frame in frames:
                    assert "wd-group" in frame.get_style_context().list_classes(), name
                    assert frame.get_shadow_type() == Gtk.ShadowType.NONE, name
                    listing = frame.get_child()
                    assert isinstance(listing, Gtk.ListBox), name
                    assert "wd-boxed" in listing.get_style_context().list_classes(), name
                    assert listing.get_selection_mode() == Gtk.SelectionMode.NONE, name
                    rows = listing.get_children()
                    assert rows, name
                    assert rows[0].get_header() is None, f"{name}: the first row has a hairline"
                    for index, row in enumerate(rows):
                        assert not row.get_activatable(), f"{name}: row {index} is activatable"
                        assert not row.get_selectable(), f"{name}: row {index} is selectable"
                        if not index or not row.get_visible():   # a hidden row (Tone per app) draws nothing
                            continue
                        header = row.get_header()
                        assert isinstance(header, Gtk.Separator), (name, index, header)
                        assert "wd-sep" in header.get_style_context().list_classes(), name
                        assert header.get_margin_start() == 12, header.get_margin_start()
                natural = box.get_preferred_height()[1]
                # The Clean up page (#58c) is the tallest: six rows plus two captions. It is allowed to scroll
                # inside its own page; the others must still fit without one.
                cap = 620 if name == "cleanup" else 500
                assert natural <= cap, f"{name} is {natural} px tall: the old 768 px scroll is back"
            # The tallest page fits the window at its real size: nothing has to scroll.
            other = page_window("recording")
            try:
                scroll = other.pages["recording"]["scroll"]
                adjustment = scroll.get_vadjustment()
                assert scroll.get_allocation().height > 200, scroll.get_allocation().height
                assert adjustment.get_upper() <= adjustment.get_page_size() + 1, \
                    (adjustment.get_upper(), adjustment.get_page_size())
            finally:
                other.destroy()
                settle(10)
        finally:
            window.destroy()
            settle(10)

    def settings_status_card() -> None:
        """Running · connected · model · latency · paste grant · keyboard access · the two chords.

        The card reads the app's own state and the installer's file; its Test button is the existing
        `core.test_connection` path, run off the GTK thread (stubbed here: no real app).
        """
        calls, original = fake_health({"ok": True, "model": "cohere", "ms": 42, "message": ""})
        owner = FakeWindowApp(core.Config(app_url="http://127.0.0.1:8010", exists=True))
        window = app.SettingsWindow(owner)
        try:
            window.present()
            assert wait_for(lambda: bool(calls)), "the card never asked the app about itself"
            assert wait_for(lambda: window.chip_connection.get_text()
                            == "● Connected · cohere · 42 ms"), window.chip_connection.get_text()
            assert "wd-ok" in window.chip_connection.get_style_context().list_classes()
            owner.paste_state = "ready"
            window._refresh_paste_row()
            assert window.chip_paste.get_text() == "✓ Paste allowed", window.chip_paste.get_text()
            write_shortcuts(mode="hold", requested="hold", hold_available=True,
                            chords={"dictate": "Meta+Ctrl+D", "translate": "Meta+Alt+T"})
            window._refresh_paste_row()
            assert window.chip_access.get_text() == "✓ Keyboard access", window.chip_access.get_text()
            assert window.chip_mode.get_text() == "Meta+Ctrl+D · Hold to talk", \
                window.chip_mode.get_text()
            assert window.chip_target.get_text() == "Meta+Alt+T → English", \
                window.chip_target.get_text()
            for state, word in (("listening", "Recording"), ("transcribing", "Transcribing"),
                                ("idle", "Running")):
                owner.state = state
                window._refresh_status()
                assert window.state_chip.get_text() == word, (state, window.state_chip.get_text())
            window.test_button.clicked()
            assert wait_for(lambda: window.test_line.get_text().startswith("Connected ·")), \
                window.test_line.get_text()
            assert len(calls) >= 2, calls
        finally:
            app.core.test_connection = original
            window.destroy()
            settle(10)

    def settings_access_marker() -> None:
        """The sidebar's `!` shows only while the paste grant or hold's keyboard access is missing.

        `hold_available` is read through `hint_state` (W3): a machine with no `shortcuts.json` is a
        plain toggle install whose hold access was never measured, so it must not show a warning next
        to a hint that says all is well. The marker is also checked on the rendered sidebar label,
        not only on the stack child's property.
        """
        owner = FakeWindowApp(core.Config(app_url="http://127.0.0.1:8010"))
        window = app.SettingsWindow(owner)
        access = window.stack.get_child_by_name("access")
        try:
            settle()

            def title():
                return window.stack.child_get_property(access, "title")

            def sidebar_label():
                """What the sidebar actually renders for the Access row."""
                labels = [w for w in walk(window.sidebar) if isinstance(w, Gtk.Label)]
                hits = [label for label in labels if label.get_text().startswith("Access")]
                assert hits, [label.get_text() for label in labels]
                return hits[0].get_text()

            # No shortcuts.json at all: hold's access was never measured, so only the missing paste
            # grant is a gap — and the keyboard chip/row must agree with the hint.
            assert title() == "Access  !", title()
            assert sidebar_label() == "Access  !", sidebar_label()
            assert window.chip_access.get_text() == "✓ Keyboard access", window.chip_access.get_text()
            assert window.access_keyboard_value.get_text() == "Granted", \
                window.access_keyboard_value.get_text()
            owner.paste_state = "ready"                  # nothing missing at all
            window._refresh_paste_row()
            assert title() == "Access", title()
            assert sidebar_label() == "Access", sidebar_label()
            # A real gap: the installer measured no keyboard access.
            write_shortcuts(hold_available=False)
            window._refresh_paste_row()
            assert title() == "Access  !", "hold's keyboard access is missing: " + title()
            assert sidebar_label() == "Access  !", sidebar_label()
            assert window.chip_access.get_text() == "⚠ Keyboard access · hold needs a sign-in", \
                window.chip_access.get_text()
            assert window.access_keyboard_value.get_text() == "Needs a sign-in", \
                window.access_keyboard_value.get_text()
            write_shortcuts(hold_available=True)
            window._refresh_paste_row()
            assert title() == "Access", title()
            owner.paste_state = "unknown"                # the grant is missing again
            window._refresh_paste_row()
            assert title() == "Access  !", title()
            owner.paste_state = "off"                    # PASTE_PORTAL=off is a choice, not a gap
            owner.config.paste_portal = "off"
            write_shortcuts(hold_available=True)
            window._refresh_paste_row()
            assert title() == "Access", title()
        finally:
            window.destroy()
            settle(10)

    def settings_status_colours() -> None:
        """The status pair follows the theme at runtime and keeps ≥ 4.5:1 on the page's base colour.

        GTK3 rejects a `GtkSettings:gtk-application-prefer-dark-theme` selector, so `_load_css` picks
        the pair (setting, then the theme's resolved background) and reloads it on the notify signal.
        This drives the production path and measures the rendered colour against `@theme_base_color`.
        """
        owner = FakeWindowApp()
        host = SimpleNamespace(_css=None, _log=owner.log)
        host._dark_theme = app.DictateApp._dark_theme          # a staticmethod: no binding needed
        host._reload_css = app.DictateApp._reload_css.__get__(host)
        host._on_theme_changed = app.DictateApp._on_theme_changed.__get__(host)
        app.DictateApp._load_css(host)          # the production provider, added last so it wins
        window = app.SettingsWindow(owner)
        card = window.stack.get_parent().get_children()[0]
        ok = Gtk.Label(label="status")
        ok.get_style_context().add_class("wd-ok")
        warn = Gtk.Label(label="status")
        warn.get_style_context().add_class("wd-warn")
        card.pack_start(ok, False, False, 0)
        card.pack_start(warn, False, False, 0)
        settings = Gtk.Settings.get_default()
        try:
            window.present()
            ok.show()
            warn.show()
            settle()

            def colour(widget):
                c = widget.get_style_context().get_color(widget.get_style_context().get_state())
                return (round(c.red * 255), round(c.green * 255), round(c.blue * 255))

            def ratio(widget):
                listing = next(w for w in walk(window) if isinstance(w, Gtk.ListBox))
                c = listing.get_style_context().get_background_color(Gtk.StateFlags.NORMAL)
                base = (c.red, c.green, c.blue)
                return core.contrast_ratio(tuple(v / 255 for v in colour(widget)), base)

            settings.set_property("gtk-theme-name", "Adwaita")
            settings.set_property("gtk-application-prefer-dark-theme", False)
            settle()
            assert colour(ok) == (0x1d, 0x7a, 0x3c), colour(ok)
            assert colour(warn) == (0xa2, 0x5a, 0x00), colour(warn)
            assert ratio(ok) >= 4.5 and ratio(warn) >= 4.5, (ratio(ok), ratio(warn))
            settings.set_property("gtk-application-prefer-dark-theme", True)
            settle()
            assert colour(ok) == (0x5f, 0xd3, 0x8d), colour(ok)
            assert colour(warn) == (0xf5, 0xb3, 0x56), colour(warn)
            assert ratio(ok) >= 4.5 and ratio(warn) >= 4.5, (ratio(ok), ratio(warn))
        finally:
            settings.set_property("gtk-application-prefer-dark-theme", False)
            window.destroy()
            settle(10)

    def settings_switches_and_apply() -> None:
        """The switches write their keys; Apply validates, saves, stays open and re-probes (W1)."""
        core.Config(app_url="http://127.0.0.1:8010", auto_stop_silence=True,
                    show_mic_bubble=True, silence_sec=2.5).validate().save()
        calls, original = fake_health({"ok": True, "model": "cohere", "ms": 42, "message": ""})
        owner = FakeWindowApp(core.Config.load())
        window = app.SettingsWindow(owner)
        try:
            settle()
            window.auto_stop.set_active(False)
            window.mic_bubble.set_active(False)
            settle()
            assert not window.silence_sec.get_sensitive(), "the seconds stay live with the switch off"
            form = window.read_form()
            assert (form.auto_stop_silence, form.show_mic_bubble) == (False, False)
            window.url.set_text("not an address")
            window.save_button.clicked()
            settle()
            assert "APP_URL" in window.banner_label.get_text(), window.banner_label.get_text()
            assert core.Config.load().auto_stop_silence is True, "a refused form was saved"
            window.url.set_text("http://127.0.0.1:8010")
            window.save_button.clicked()
            settle()
            loaded = core.Config.load()
            assert (loaded.auto_stop_silence, loaded.show_mic_bubble) == (False, False), \
                (loaded.auto_stop_silence, loaded.show_mic_bubble)
            assert owner.applied, "the app was not told about the new config"
            assert "Saved" in window.banner_label.get_text(), window.banner_label.get_text()
            # W1: Apply asks the app again, so the card keeps connection/model/latency.
            assert wait_for(lambda: window.chip_connection.get_text()
                            == "● Connected · cohere · 42 ms"), window.chip_connection.get_text()
            assert calls, "Apply never re-probed the app"
            # KDE convention: Apply keeps the window up (the old 1.5 s auto-hide is gone).
            pump(1.8)
            assert window.get_visible(), "Apply hid the window after a save"
            assert window.get_mapped(), "Apply unmapped the window after a save"
        finally:
            app.core.test_connection = original
            window.destroy()
            settle(10)

    def settings_reopen_refreshes_every_field() -> None:
        """W2: Close keeps the window, so a reopen takes every field from the file.

        An unsaved edit left in the hidden window used to be written by the next Apply; now the
        pickers, spins and switches all follow the file again before anything can be saved.
        """
        calls, original = fake_health()
        core.Config(app_url="http://127.0.0.1:8010", model="large-v3-turbo", language="auto",
                    translate_target="en", max_seconds=300, auto_stop_silence=True,
                    silence_sec=2.5, show_mic_bubble=True,
                    paste_chord="ctrl+v").validate().save()
        owner = FakeWindowApp(core.Config.load())
        window = app.SettingsWindow(owner)
        try:
            window.present()
            settle()
            window._set_picker_value("model", "cohere")      # every kind of unsaved edit
            window._set_picker_value("language", "ar")
            window._set_translate_target("ar")
            window._set_picker_value("paste_chord", "shift+insert")
            window.max_seconds.set_value(60)
            window.auto_stop.set_active(False)
            window.silence_sec.set_value(1.0)
            window.mic_bubble.set_active(False)
            settle()
            window.close()                     # the WM button: hides, keeps the object
            settle()
            assert not window.get_visible()
            window.present()                   # the tray opens it again
            settle()
            assert window._picker_value("model") == "large-v3-turbo", window._picker_value("model")
            assert window._picker_value("language") == "auto", window._picker_value("language")
            assert window.translate_target_code == "en", window.translate_target_code
            assert window.translate_target.get_label() == "English", \
                window.translate_target.get_label()
            assert window._picker_value("paste_chord") == "ctrl+v", \
                window._picker_value("paste_chord")
            assert window.max_seconds.get_value() == 300, window.max_seconds.get_value()
            assert window.auto_stop.get_active() is True, "the switch kept the unsaved value"
            assert window.silence_sec.get_value() == 2.5, window.silence_sec.get_value()
            assert window.silence_sec.get_sensitive(), "the seconds went dead after a reopen"
            assert window.mic_bubble.get_active() is True, "the switch kept the unsaved value"
            # Apply writes the file's values, never the edits the reopen discarded.
            window.save_button.clicked()
            settle()
            loaded = core.Config.load()
            assert (loaded.model, loaded.language, loaded.translate_target) == \
                ("large-v3-turbo", "auto", "en"), \
                (loaded.model, loaded.language, loaded.translate_target)
            assert (loaded.max_seconds, loaded.silence_sec, loaded.auto_stop_silence,
                    loaded.show_mic_bubble, loaded.paste_chord) == (300, 2.5, True, True, "ctrl+v"), \
                (loaded.max_seconds, loaded.silence_sec, loaded.auto_stop_silence,
                 loaded.show_mic_bubble, loaded.paste_chord)
        finally:
            app.core.test_connection = original
            window.destroy()
            settle(10)

    def settings_accessible_names() -> None:
        """S1: a row's title is its control's accessible name (entries, switches, spins)."""
        window = app.SettingsWindow(FakeWindowApp(core.Config(app_url="http://127.0.0.1:8010")))
        try:
            settle()

            def title_of(widget):
                row = widget.get_parent()
                while row is not None and not isinstance(row, Gtk.ListBoxRow):
                    row = row.get_parent()
                assert row is not None, widget
                text = row.get_child().get_children()[0]
                return [w for w in text.get_children() if isinstance(w, Gtk.Label)][0]

            # The row's title names the one control it points at (the silence row points at its
            # switch; the spin beside it is the switch's own detail, not a second named control).
            named = ((window.url, "App URL"), (window.password, "Password"),
                     (window.max_seconds, "Max seconds"),
                     (window.auto_stop, "Stop after silence"), (window.mic_bubble, "Mic bubble"))
            for control, expected in named:
                label = title_of(control)
                assert not label.get_use_underline(), (expected, "use_underline is on")
                assert label.get_mnemonic_widget() is control, \
                    (expected, label.get_mnemonic_widget())
                accessible = control.get_accessible()
                assert accessible is not None, expected
                assert accessible.get_name() == expected, (expected, accessible.get_name())
        finally:
            window.destroy()
            settle(10)

    def settings_test_cannot_latch() -> None:
        """S3: a Test whose worker raises still ends — `_testing` can never stay true."""
        original = app.core.test_connection

        def boom(config, timeout=0):
            raise OSError("boom")

        app.core.test_connection = boom
        window = app.SettingsWindow(FakeWindowApp(core.Config(app_url="http://127.0.0.1:8010")))
        try:
            settle()
            window.test_button.clicked()
            assert wait_for(lambda: not window._testing), "`_testing` stayed latched"
            assert wait_for(lambda: "The check failed" in window.test_line.get_text()), \
                window.test_line.get_text()
            assert window.test_button.get_sensitive(), "the Test button stayed disabled"
            assert "⚠" in window.chip_connection.get_text(), window.chip_connection.get_text()
        finally:
            app.core.test_connection = original
            window.destroy()
            settle(10)

    def settings_chord_change_uses_kde() -> None:
        """`Change Key Combination…` is KDE's own editor: the app is asked to open it, never to rebind."""
        posts = []
        original = app.app_json

        def record(config, path, body=None, timeout=0):
            posts.append((path, body))
            return 202, {"id": "aid"}, ""

        app.app_json = record
        window = app.SettingsWindow(FakeWindowApp(core.Config(app_url="http://127.0.0.1:8010")))
        try:
            settle()
            listing = window.pickers["dictate_key"]["list"]
            action = next(row for row in listing.get_children() if hasattr(row, "picker_action"))
            before = window._picker_value("dictate_key")
            window._on_picker_row_activated(listing, action, "dictate_key")
            assert wait_for(lambda: bool(posts)), "Change Key Combination… never asked the app"
            assert posts == [("/api/dictate/actions", {"action": "open"})], posts
            assert window._picker_value("dictate_key") == before, "an action row moved the picker's value"
            assert "KDE's shortcut settings are open" in window.test_line.get_text(), \
                window.test_line.get_text()
        finally:
            app.app_json = original
            window.destroy()
            settle(10)

    def settings_single_key_rows() -> None:
        """#62c / L12: the ▾ lists the single keys, greys Super and Fn with the reason, greys the other
        action's key, and Apply writes the choice to shortcuts.json (kept as the installer's extra key)."""
        path = core.shortcuts_state_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"mode": "hold", "requested": "hold", "hold_available": True, "written_at": 1,
                       "chords": {"dictate": "Meta+Alt+D", "translate": "Meta+Alt+T"}}, handle)
        window = app.SettingsWindow(FakeWindowApp(core.Config(app_url="http://127.0.0.1:8010")))
        try:
            settle()
            picker = window.pickers["dictate_key"]
            assert set(picker["rows"]) == {"", "RightCtrl", "RightAlt", "RightMeta", "Fn"}, \
                sorted(picker["rows"])
            assert picker["rows"]["RightCtrl"].get_sensitive(), "Right Ctrl must be offered"
            assert picker["rows"]["RightAlt"].get_sensitive(), "Right Alt must be offered"
            assert not picker["rows"]["RightMeta"].get_sensitive(), "lone Super belongs to the launcher"
            assert "Application Launcher" in (picker["rows"]["RightMeta"].get_tooltip_text() or ""), \
                picker["rows"]["RightMeta"].get_tooltip_text()
            assert not picker["rows"]["Fn"].get_sensitive(), "Fn never reaches Linux"
            assert "firmware" in (picker["rows"]["Fn"].get_tooltip_text() or "")
            assert picker["label"].get_text() == "Meta+Alt+D", picker["label"].get_text()
            assert "Right Ctrl + C still copies" not in window.dictate_hint.get_text()
            # the translate row greys the key the dictate row holds (once one is picked)
            window._set_picker_value("dictate_key", "RightAlt")
            translate = window.pickers["translate_key"]["rows"]
            assert not translate["RightAlt"].get_sensitive(), "the two actions cannot share one key"
            assert "already the Dictate key" in (translate["RightAlt"].get_tooltip_text() or "")
            assert "Right Alt + a letter still types it" in window.dictate_hint.get_text(), \
                window.dictate_hint.get_text()
            window._on_save()
            settle()
            with open(path, encoding="utf-8") as handle:
                saved = json.load(handle)
            assert saved["single_keys"] == {"dictate": "RightAlt"}, saved.get("single_keys")
            assert saved["mode"] == "hold", saved
            assert saved["chords"]["translate"] == "Meta+Alt+T", saved
            assert saved["written_at"] == 1, "the installer's own keys must be kept"
            assert window.pickers["dictate_key"]["label"].get_text() == "Right Alt", \
                window.pickers["dictate_key"]["label"].get_text()
            assert window.chip_mode.get_text() == "Right Alt · Hold to talk", \
                window.chip_mode.get_text()
            assert "Hold Right Alt and speak — let go to stop" in window.shortcut_hint.get_text(), \
                window.shortcut_hint.get_text()
        finally:
            window.destroy()
            settle(10)

    def settings_chord_row_follows_the_file() -> None:
        """W3: the row reads the file's raw chord, never the saved single key, and follows a later rewrite.

        With Right Ctrl saved the row used to read `Key combination · Right Ctrl` while picking it switched
        dictation to `Meta+Ctrl+D`, and the row's own label kept whatever text it was built with.
        """
        write_shortcuts(mode="hold", chords={"dictate": "Ctrl+Shift+F9", "translate": "Meta+Alt+T"},
                        single_keys={"dictate": "RightCtrl"})
        window = app.SettingsWindow(FakeWindowApp(core.Config(app_url="http://127.0.0.1:8010")))
        try:
            settle()
            picker = window.pickers["dictate_key"]
            assert picker["label"].get_text() == "Right Ctrl", picker["label"].get_text()
            assert picker["row_labels"][""].get_text() == "Key combination · Ctrl+Shift+F9", \
                picker["row_labels"][""].get_text()
            # the owner rebinds in KDE (Change…) or the installer rewrites the chords while Settings is open
            write_shortcuts(mode="hold", chords={"dictate": "Meta+Ctrl+D", "translate": "Meta+Alt+T"},
                            single_keys={"dictate": "RightCtrl"})
            window._on_save()
            settle()
            assert picker["row_labels"][""].get_text() == "Key combination · Meta+Ctrl+D", \
                picker["row_labels"][""].get_text()
            assert picker["label"].get_text() == "Right Ctrl", "the single key did not change"
            assert window.chip_mode.get_text() == "Right Ctrl · Hold to talk", \
                window.chip_mode.get_text()
        finally:
            window.destroy()
            settle(10)

    def settings_mode_save_follows_the_file() -> None:
        """C2: the mode save follows shortcuts.json, keeps the window open and says what is in force."""
        write_shortcuts(mode="toggle", requested="toggle", hold_available=True)
        owner = FakeWindowApp(core.Config(app_url="http://127.0.0.1:8010"))
        window = app.SettingsWindow(owner)
        try:
            settle()
            window._set_picker_value("shortcut_mode", "hold")
            write_shortcuts(mode="hold", requested="hold", hold_available=True)   # the installer's answer
            window._mode_done("hold", {"ok": True, "fallback": False, "error": ""})
            settle()
            assert window._picker_value("shortcut_mode") == "hold", \
                window._picker_value("shortcut_mode")
            assert window.get_visible(), "a mode that applied must not close the window"
            assert window.banner_label.get_text() == "Saved — Shortcut mode is now Hold to talk.", \
                window.banner_label.get_text()
            assert window.chip_mode.get_text() == "Meta+Alt+D · Hold to talk", \
                window.chip_mode.get_text()
            assert "Hold Meta+Alt+D and speak" in window.shortcut_hint.get_text(), \
                window.shortcut_hint.get_text()
            assert owner.watched, "the listener was not started from the file"
        finally:
            window.destroy()
            settle(10)

    def settings_pickers() -> None:
        """The owner's 2026-10-27 bug: Model, Language and When to paste closed on the first click.

        Each one is the target picker's MenuButton + Popover + ListBox, so a click opens it on the
        stored value with that row focused; the press half of a click leaves it open (the combo's
        popup closed here); the release's `row-activated` picks; Escape closes without a change;
        Enter picks the focused row; Up/Down stay Gtk.ListBox's own and move the cursor. The value
        then round-trips through `read_form()`, `Config.save()` and `Config.load()`.
        """
        width = app.settings_window_size(app.screen_height())[0]

        def make_settings(config=None):
            window = app.SettingsWindow(
                FakeWindowApp(config or core.Config(app_url="http://127.0.0.1:8010")))
            settle()
            return window

        def key_event(keyval):
            event = Gdk.Event.new(Gdk.EventType.KEY_PRESS)
            event.keyval = keyval
            return event

        def press_row(row, listing):
            """The press half of a click on a row: no pick, and it must not dismiss the popover."""
            event = Gdk.Event.new(Gdk.EventType.BUTTON_PRESS)
            event.window = listing.get_window()
            event.x = event.y = 5
            event.button = 1
            event.time = 0
            row.emit("button-press-event", event)

        def open_picker(window, state, popover, expected_row, shown, count):
            """A click on the button, as the owner does it, then the popover it opens."""
            state["button"].clicked()
            settle()
            assert popover.get_visible(), "the click did not open the popover"
            assert len(shown) == count, f"{len(shown)} opens, expected {count}"
            assert state["list"].get_selected_row() is expected_row, \
                "opening did not select the stored row"
            # The row, not the list: a GtkListBox is not focusable, and Up/Down only move while
            # a row holds the focus (the popover would otherwise focus its scrolled window).
            assert window.get_focus() is expected_row, \
                f"opening focused {type(window.get_focus()).__name__}, not the stored row"

        app.MODEL_PRESETS = ("large-v3-turbo", "second-preset")   # the keyboard checks need two rows
        def one_picker(name, pick, other, *, custom=None):
            window = make_settings()
            try:
                state = window.pickers[name]
                popover = state["popover"]
                shown, closed = [], []
                popover.connect("show", lambda *_: shown.append(True))
                popover.connect("closed", lambda *_: closed.append(True))

                # 1. a click opens it on the stored value: label, value and focused row agree
                open_picker(window, state, popover, state["rows"][pick], shown, 1)
                assert state["label"].get_text() == state["labels"].get(pick, pick), \
                    state["label"].get_text()
                assert window._picker_value(name) == pick, window._picker_value(name)

                # 2. the press half of a click leaves it open (the KDE bug closed here)
                press_row(state["rows"][other], state["list"])
                settle(20)
                assert closed == [], f"{name}: the first press closed the popover"
                assert window._picker_value(name) == pick, f"{name}: a press changed the value"

                # 3. the release half is `row-activated`: it picks that row and closes
                state["list"].emit("row-activated", state["rows"][other])
                settle()
                pump()
                assert closed == [True], f"{name}: the pick did not close the popover ({closed})"
                assert window._picker_value(name) == other, window._picker_value(name)
                assert state["label"].get_text() == state["labels"][other], \
                    state["label"].get_text()

                # 4. Escape closes and leaves the value alone
                open_picker(window, state, popover, state["rows"][other], shown, 2)
                held = window._picker_value(name)
                assert state["list"].emit("key-press-event", key_event(Gdk.KEY_Escape)) is True
                settle()
                pump()
                assert closed == [True, True], f"{name}: Escape did not close ({closed})"
                assert window._picker_value(name) == held, f"{name}: Escape changed the value"

                # 5. Enter picks the row the cursor is on, and so does Space
                open_picker(window, state, popover, state["rows"][other], shown, 3)
                state["list"].select_row(state["rows"][pick])
                assert state["list"].emit("key-press-event", key_event(Gdk.KEY_Return)) is True
                settle()
                pump()
                assert closed == [True, True, True], f"{name}: Enter did not close ({closed})"
                assert window._picker_value(name) == pick, window._picker_value(name)
                open_picker(window, state, popover, state["rows"][pick], shown, 4)
                state["list"].select_row(state["rows"][other])
                assert state["list"].emit("key-press-event", key_event(Gdk.KEY_space)) is True
                settle()
                pump()
                assert window._picker_value(name) == other, f"{name}: Space did not pick"

                # 6. Up/Down/Home/End are not swallowed and they move the cursor
                first = next(iter(state["rows"]))
                window._set_picker_value(name, first)
                open_picker(window, state, popover, state["rows"][first], shown, 5)
                state["list"].emit("move-cursor", Gtk.MovementStep.DISPLAY_LINES, 1)
                settle(4)
                moved = state["list"].get_selected_row()
                assert moved is not None and moved is not state["rows"][first], \
                    f"{name}: Down did not move the cursor"
                state["list"].emit("move-cursor", Gtk.MovementStep.DISPLAY_LINES, -1)
                settle(4)
                assert state["list"].get_selected_row() is state["rows"][first], \
                    f"{name}: Up did not move it back"
                for keyval in (Gdk.KEY_Up, Gdk.KEY_Down, Gdk.KEY_Home, Gdk.KEY_End):
                    assert state["list"].emit("key-press-event", key_event(keyval)) is False, \
                        f"{name}: {Gdk.keyval_name(keyval)} was swallowed"
                state["list"].emit("key-press-event", key_event(Gdk.KEY_Escape))
                settle()
                pump()

                # 7. the form and the config round-trip, both directions
                window._set_picker_value(name, other)
                form = window.read_form()
                assert getattr(form, name) == other, (name, getattr(form, name))
                form.save()
                assert getattr(core.Config.load(), name) == other, name
                assert window.get_size().width == width, (name, window.get_size(), width)
                assert not state["scroll"].get_hscrollbar().get_mapped(), f"{name}: hscrollbar"

                if custom is not None:
                    state["entry"].set_text(custom)
                    settle(4)
                    assert state["value"] == custom, state["value"]
                    assert state["label"].get_text() == custom, state["label"].get_text()
                    assert window.get_size().width == width, \
                        f"a long custom name widened the window: {window.get_size()}"
                    form = window.read_form()
                    assert form.model == custom, form.model
                    form.save()
                    assert core.Config.load().model == custom, "a typed model name did not save"
            finally:
                window.destroy()
                settle(10)

        # Each picker on its own window: a popover is not meant to be reopened mid-transition.
        one_picker("language", "auto", "ar")
        one_picker("paste_chord", "ctrl+v", "shift+insert")
        one_picker("model", "large-v3-turbo", "second-preset",
                   custom="a-custom-model-name-long-enough-to-widen-the-window")

        # A saved config is what the window opens with: label, value and selected row.
        saved = core.Config(app_url="http://127.0.0.1:8010", model="large-v3-turbo", language="en",
                            paste_chord="shift+insert")
        saved.validate().save()
        window = make_settings(core.Config.load())
        try:
            for name, expected in (("model", "large-v3-turbo"), ("language", "en"),
                                   ("paste_chord", "shift+insert")):
                state = window.pickers[name]
                assert window._picker_value(name) == expected, (name, window._picker_value(name))
                assert state["label"].get_text() == state["labels"].get(expected, expected), \
                    (name, state["label"].get_text())
                assert state["list"].get_selected_row() is state["rows"][expected], name
                assert window.get_size().width == width, (name, window.get_size(), width)
        finally:
            window.destroy()
            settle(10)

    def zero_silence() -> None:
        config = core.Config(app_url="http://127.0.0.1:8010", silence_sec=0, exists=True)
        window = app.SettingsWindow(FakeWindowApp(config))
        try:
            assert window.silence_sec.get_adjustment().get_lower() == 0.0, "0 is not in the range"
            assert window.silence_sec.get_value() == 0.0, window.silence_sec.get_value()
            window.auto_stop.set_active(False)       # toggling must not rewrite the seconds
            window.auto_stop.set_active(True)
            assert window.silence_sec.get_value() == 0.0
            form = window.read_form()
            assert form.silence_sec == 0.0, form.silence_sec
            form.save()
            assert core.Config.load().silence_sec == 0.0, "a save rewrote SILENCE_SEC=0"
            with open(core.config_path(), encoding="utf-8") as handle:
                assert "SILENCE_SEC=0\n" in handle.read(), "SILENCE_SEC=0 was not written"
        finally:
            window.destroy()
            settle(10)

    def settings_close_hides() -> None:
        """The owner's bug (2026-10-29): closing Settings destroyed the app's last window, so the app quit."""
        core.Config(app_url="http://127.0.0.1:8010", exists=True).validate().save()
        calls, original = fake_health()
        window = app.SettingsWindow(FakeWindowApp(core.Config.load()))
        destroyed = []
        window.connect("destroy", lambda *_a: destroyed.append(1))
        try:
            window.present()
            settle()
            assert window.get_visible(), "the window did not open"
            assert window._paste_poll is not None, "the 500 ms paste poll did not start"
            window.close()                            # what the window manager's close button does
            settle()
            assert not window.get_visible(), "the close request did not hide the window"
            assert window._paste_poll is None, "the 500 ms paste poll kept running while hidden"
            assert not destroyed, "closing Settings destroyed it — the app would quit behind it"
            window.present()                          # the tray opens it again
            settle()
            assert window.get_visible(), "reopening did not show the hidden window again"
            assert window._paste_poll is not None, "the paste poll did not resume on reopen"
            assert not destroyed, "reopening rebuilt the window instead of showing it"
        finally:
            app.core.test_connection = original
            window.destroy()
            settle(10)

    def p81_pill_and_card() -> None:
        """P8.1 items 3–4: the edit pill's two compact buttons fit the 300 px pill, and the answer card lays out
        the answer, confirm and choose words (RTL for Arabic) with only copy/open/speak/answer buttons."""
        pill = one_state("done-edited", text="Could you send it?")
        try:
            assert pill.action.get_visible() and pill.action.get_label() == "Original", pill.action.get_label()
            assert pill.action2.get_visible() and pill.action2.get_label() == "Result", pill.action2.get_label()
            assert pill.get_size().width == app.PILL_WINDOW[0], pill.get_size().width
        finally:
            pill.destroy()
        pill = one_state("done-pasted", text="x")
        try:
            assert not pill.action2.get_visible(), "the second button leaked into a dictation"
            assert not pill.preview_label.get_visible(), "a preview row without words"
        finally:
            pill.destroy()
        # P8.1 item 5 (#76-1 A): the words grow the pill upward by two short lines; Arabic reads right to left.
        live = {"state": "live", "stable": "مرحبا بك في", "tentative": "الاجتماع"}
        pill = one_state("listening", elapsed=3, preview=live)
        try:
            assert pill.preview_label.get_visible(), "the preview row is hidden while there are words"
            assert pill.preview_label.get_direction() == Gtk.TextDirection.RTL, pill.preview_label.get_direction()
            height = pill.get_size().height
            assert height == app.PILL_WINDOW[1] + app.PREVIEW_EXTRA, (height, app.PILL_WINDOW)
            pill.render(app.pill_model("done-pasted", text="x"))
            settle()
            assert not pill.preview_label.get_visible(), "the words outlived the take"
            assert pill.size_now("pill") == app.PILL_WINDOW, pill.size_now("pill")
        finally:
            pill.destroy()

        class CardApp:
            def __init__(self):
                self.actions = []

            def card_action(self, action, arg=None):
                self.actions.append((action, arg))

            def card_hovered(self):
                pass

            def card_key(self, keyval, control):
                return False

        fake = CardApp()
        card = app.AnswerCard(fake)
        try:
            reply = core.parse_assistant_reply({
                "id": "t1", "status": "done", "understood": "Summarise “Weekly sync”",
                "answer": {"text": "[sample] Three decisions.", "lang": "en"},
                "sources": [{"title": "Weekly sync", "t": 812.4, "path": "/#/job/j1?t=812"}],
                "actions": [{"kind": "copy", "label": "Copy", "text": "[sample] Three decisions."},
                            {"kind": "open", "label": "Open recording", "path": "/#/job/j1"}],
                "speech": {"available": False, "reason": "no_voice"}})
            card.render(app.answer_card(reply))
            settle()
            labels = [b.get_label() for b in card.buttons_box.get_children()]
            assert labels == ["Read aloud", "Open recording", "Copy ↩"], labels
            assert not card.buttons["speak"].get_sensitive(), "Read aloud is live with no voice"
            assert card.body_label.get_text() == "[sample] Three decisions.", card.body_label.get_text()
            assert card.get_preferred_width()[0] >= app.CARD_WIDTH, card.get_preferred_width()
            card.buttons["copy"].clicked()
            assert fake.actions[-1] == ("copy", None), fake.actions
            arabic = core.parse_assistant_reply({"id": "t2", "status": "done", "understood": "لخص",
                                                 "answer": {"text": "مرحبا بك", "lang": "ar"}})
            card.render(app.answer_card(arabic))
            settle()
            assert card.body_label.get_direction() == Gtk.TextDirection.RTL, card.body_label.get_direction()
            choose = core.parse_assistant_reply({"id": "t3", "status": "choose", "answer": {"text": "Which one?"},
                                                 "choices": [{"token": "a", "label": "Weekly sync · 10 Nov"},
                                                             {"token": "b", "label": "Daily · 9 Nov"}]})
            card.render(app.answer_card(choose))
            settle()
            rows = [b.get_label() for b in card.choices_box.get_children()]
            assert rows == ["1  Weekly sync · 10 Nov", "2  Daily · 9 Nov"], rows
            card.choices_box.get_children()[1].clicked()
            assert fake.actions[-1] == ("choice", "b"), fake.actions
        finally:
            card.destroy()

    def pill_hover_and_offer() -> None:
        """62b: hovering a listening pill swaps the bars for a 28 px ×; the B2 offer carries Retry and its own ×.

        Owner, 30 Oct: the × never appeared for a synthetic pointer while Settings' tooltips did. The pointer is
        only ever over the EventBox's own GdkWindow (it covers the pill), and GTK3 delivers a crossing to the
        deepest window only, so the handlers are driven here by a real crossing event on that window — the
        same dispatch path a pointer uses — not by calling `_on_enter()` directly.
        """
        def crossing(pill, kind):
            event = Gdk.Event.new(kind)
            event.window = pill.surface.get_window()
            event.send_event = True
            event.detail = Gdk.NotifyType.ANCESTOR
            event.mode = Gdk.CrossingMode.NORMAL
            event.x = event.y = 10
            event.x_root = event.y_root = 10
            Gtk.main_do_event(event)
            settle()

        pill = one_state("listening", elapsed=12)
        try:
            assert pill.cancel is not None and pill.dismiss is not None
            mask = pill.surface.get_events()
            assert mask & Gdk.EventMask.ENTER_NOTIFY_MASK, "the pill's own window never asked for an enter"
            assert mask & Gdk.EventMask.LEAVE_NOTIFY_MASK, "the pill's own window never asked for a leave"
            assert not pill.cancel.get_visible(), "the × shows without a hover"
            assert pill.level.get_visible(), "the bars are gone before any hover"
            crossing(pill, Gdk.EventType.ENTER_NOTIFY)   # the pointer arrives
            assert pill._hover, "a crossing on the pill's window did not register a hover"
            assert pill.cancel.get_visible(), "hovering did not offer Cancel"
            assert not pill.level.get_visible(), "the bars and the × share the slot"
            assert pill.cancel.get_allocation().width >= 28, pill.cancel.get_allocation().width
            assert pill.cancel.get_accessible().get_name() == "Cancel the take", \
                pill.cancel.get_accessible().get_name()
            assert not pill.dismiss.get_visible(), "the offer's × leaked into a take"
            crossing(pill, Gdk.EventType.LEAVE_NOTIFY)
            assert not pill._hover, "a crossing on the pill's window did not register the leave"
            assert not pill.cancel.get_visible() and pill.level.get_visible(), "hover left the ×"
            assert pill.action.get_label() == "■", pill.action.get_label()
            assert "pill-stop" in pill.action.get_style_context().list_classes(), \
                pill.action.get_style_context().list_classes()
            # Defect 2 (belt-and-braces, W6): the stop glyph is white in both themes, whatever the theme's own
            # button colour is. The application CSS provider's priority already gave this at HEAD; this is the
            # measurement, not a reproduction of a colour bug.
            for dark in (False, True):
                set_theme(dark)
                widgets = [pill.action] + [child for child in pill.action.get_children()]
                for widget in widgets:
                    colour = widget.get_style_context().get_color(Gtk.StateFlags.NORMAL)
                    assert (round(colour.red, 2), round(colour.green, 2), round(colour.blue, 2)) \
                        == (1.0, 1.0, 1.0), (dark, widget, colour.red, colour.green, colour.blue)
            set_theme(False)
            # W4: a hover that was live when the pill went away must not carry into the next take
            host = SimpleNamespace(pill=pill, _hide_at=0.0, _hide_total=0.0, _pinned=False,
                                   state="listening", _retry_offer=False,
                                   _stop_ticker=lambda: None, _stop_idle_watch=lambda: None,
                                   _refresh_tray=lambda: None, _paste_rearm=lambda: None,
                                   _settle_result=lambda: None, log=lambda message: None)
            crossing(pill, Gdk.EventType.ENTER_NOTIFY)   # the pointer is parked over the pill
            assert pill.cancel.get_visible(), "the check needs a live hover to be meaningful"
            app.DictateApp.hide_pill(host)       # the take ends and the window goes away under the pointer
            settle()
            assert not pill._hover, "the pointer state survived the pill hiding"
            pill.show_pill_mode()                # take 2, pointer never moved
            pill.render(app.pill_model("listening"))
            settle()
            assert not pill.cancel.get_visible() and pill.level.get_visible(), \
                "take 2 opened on the previous take's hover instead of the real pointer state"
            crossing(pill, Gdk.EventType.ENTER_NOTIFY)   # …and a fresh hover still works on take 2
            assert pill.cancel.get_visible(), "the × stopped working after a take ended while hovered"
        finally:
            pill.destroy()
            settle(10)
        offer = app.PillWindow(FakeWindowApp())
        offer.show_pill_mode()
        offer.render(app.retry_offer_pill())
        settle()
        try:
            assert offer.line1.get_text() == "Settings changed", offer.line1.get_text()
            assert offer.line2.get_text() == "Retry the last take?", offer.line2.get_text()
            assert offer.action.get_label() == "Retry", offer.action.get_label()
            assert offer.dismiss.get_visible(), "the offer has no ×"
            assert offer.dismiss.get_accessible().get_name() == "Dismiss", \
                offer.dismiss.get_accessible().get_name()
            assert offer.action.get_allocation().width >= 36, offer.action.get_allocation().width
            assert not offer.left.get_visible(), "the offer keeps an empty level slot"
            # the two lines must fit the room the × and Retry leave (the copy is short on purpose)
            for line, text in ((offer.line1, "Settings changed"), (offer.line2, "Retry the last take?")):
                width = line.get_allocation().width
                assert width >= 150, (text, width)
                needed = line.create_pango_layout(text).get_pixel_size()[0]
                assert needed <= width, (text, needed, width)
        finally:
            offer.destroy()
            settle(10)

    def settings_cleanup_page() -> None:
        """58c/#61b: the three-way rows, the dimmed Off state and the grouped text model menu."""
        core.Config(app_url="http://127.0.0.1:8010", cleanup="off", cleanup_style="light",
                    cleanup_timeout_sec=15).validate().save()
        window = page_window("cleanup")
        try:
            assert window.chip_cleanup.get_text() == "Clean up · Off", window.chip_cleanup.get_text()
            assert not window.cleanup_style.get_sensitive(), "Style is live with Clean up off"
            assert not window.cleanup_timeout.get_sensitive(), "the seconds are live with Clean up off"
            assert window.cleanup_mode_hint.get_text() == app.CLEANUP_OFF_HINT, \
                window.cleanup_mode_hint.get_text()
            window.pickers["cleanup_mode"]["rows"]["on"].set_active(True)
            settle()
            assert window.cleanup_style.get_sensitive() and window.cleanup_timeout.get_sensitive()
            assert window.chip_cleanup.get_text() == "Clean up · Light", window.chip_cleanup.get_text()
            window._set_picker_value("cleanup_style", "formal")
            settle()
            assert window.cleanup_style_hint.get_text() == app.CLEANUP_STYLE_HINTS["formal"], \
                window.cleanup_style_hint.get_text()
            assert window.cleanup_style_example.get_text() == app.CLEANUP_STYLE_EXAMPLES["formal"]
            assert window.chip_cleanup.get_text() == "Clean up · Formal", window.chip_cleanup.get_text()
            # #61b: the picker's rows are the design's sections, with the saved model ticked
            window.text_model_state = {"source": "lmstudio", "model": "gemma-4-26b-a4b-qat",
                                      "ready": True, "base_url": "http://127.0.0.1:1234/v1",
                                      "builtin": {"models": [
                                          {"key": "3.5-2b", "label": "Qwen3.5 2B",
                                           "installed": True},
                                          {"key": "3.8-9b", "label": "Qwen3.8 9B",
                                           "installed": False}]}}
            window.text_model_lists = {"lmstudio": {
                "running": True, "base_url": "http://127.0.0.1:1234/v1",
                "models": [{"id": "gemma-4-26b-a4b-qat", "loaded": True,
                            "context_tokens": 131072, "size_bytes": 16750372454},
                           {"id": "lfm3-1.7b", "loaded": False, "context_tokens": 32768,
                            "size_bytes": 1288490189}]}}
            window._populate_text_model()
            settle()
            labels = text_model_menu_labels(window)
            assert any(text.startswith("LM Studio") for text in labels), labels
            assert "gemma-4-26b-a4b-qat" in labels, labels
            assert "Built-in · on the worker" in labels, labels
            assert "Qwen3.5 2B" in labels, labels
            assert "Refresh List" in labels and "More Options in Text model…" in labels, labels
            # C1: both action rows are usable, and activating Refresh really asks the app for a new list
            actions = {row.text_model_action: row for row in window.text_model_list.get_children()
                       if getattr(row, "text_model_action", None)}
            assert sorted(actions) == ["refresh", "wording"], sorted(actions)
            for action, row in actions.items():
                assert row.get_sensitive(), f"{action} is disabled"
            asked = []
            window._load_text_model = lambda menu=False, refresh=False: asked.append((menu, refresh))
            try:
                window._on_text_model_row_activated(window.text_model_list, actions["refresh"])
            finally:
                del window._load_text_model
            assert asked == [(True, True)], asked
            # opening the menu focuses the saved row, so Up/Down and Enter work without the mouse
            window._focus_text_model_row()
            settle()
            selected = window.text_model_list.get_selected_row()
            assert selected is not None and selected.text_model_pick["model"] == "gemma-4-26b-a4b-qat", \
                selected
            # a not-downloaded Built-in row is insensitive and cannot become a pending pick
            disabled = [row for row in window.text_model_list.get_children()
                        if isinstance(getattr(row, "text_model_pick", None), dict)
                        and row.text_model_pick.get("model") == "3.8-9b"][0]
            assert not disabled.get_sensitive(), "a not-downloaded model is clickable"
            window._on_text_model_row_activated(window.text_model_list, disabled)
            settle()
            assert window.text_model_pending is None, window.text_model_pending
            # …and a GPU read that lands after the owner moved the control leaves the pick alone
            window._set_picker_value("gpu_policy", "always")
            window.gpu_touched = True
            window._gpu_policy_loaded("off")
            settle()
            assert window.gpu_policy == "off", window.gpu_policy          # the truth is remembered
            assert window._picker_value("gpu_policy") == "always", \
                window._picker_value("gpu_policy")                       # but the control is not moved back
            target = [row for row in window.text_model_list.get_children()
                      if isinstance(getattr(row, "text_model_pick", None), dict)
                      and row.text_model_pick.get("model") == "lfm3-1.7b"][0]
            window._on_text_model_row_activated(window.text_model_list, target)
            settle()
            assert window.text_model_pending == {"source": "lmstudio", "model": "lfm3-1.7b"}, \
                window.text_model_pending
            assert "Changes when you press Apply" in window.text_model_line.get_text(), \
                window.text_model_line.get_text()
            assert window.text_model_label.get_text() == "lfm3-1.7b", window.text_model_label.get_text()
            assert app.text_model_put_body(window.text_model_pending) == {
                "source": "lmstudio", "model": "lfm3-1.7b"}
            # W2: a cold open (and a Refresh) draws its rows *before* the probe thread runs, so a hung LM Studio
            # (up to ~24 s) can never leave the owner staring at an empty popover.
            window.app.config = core.Config(app_url="http://127.0.0.1:8010", exists=True)
            window.text_model_state, window.text_model_lists = None, {}
            window.text_model_fetched = 0.0
            original_json = app.app_json

            def slow_json(config, path, body=None, method="GET", timeout=8):
                time.sleep(0.6)                  # a local server that does not answer
                return 0, None, "no answer"

            app.app_json = slow_json
            try:
                window._load_text_model(menu=True)
                assert "Looking for models…" in text_model_menu_labels(window), \
                    "a cold open drew nothing before the probe"
                window._load_text_model(menu=True, refresh=True)
                assert "Looking for models…" in text_model_menu_labels(window), \
                    "Refresh blanked the rows it already had"
            finally:
                app.app_json = original_json
        finally:
            window.destroy()
            settle(10)

    def settings_cleanup_reads_on_and_standard() -> None:
        """Owner, 30 Oct: the Clean up page must show what dictate.conf says. The live app showed Off / Light
        while the file said CLEANUP=on / CLEANUP_STYLE=standard; this reproduces the page from a temp HOME only
        (the owner's own file is never read or written by the suite)."""
        core.Config(app_url="http://127.0.0.1:8010", cleanup="on", cleanup_style="standard",
                    cleanup_timeout_sec=30).validate().save()
        window = page_window("cleanup")
        try:
            assert window._picker_value("cleanup_mode") == "on", window._picker_value("cleanup_mode")
            assert window._picker_value("cleanup_style") == "standard", \
                window._picker_value("cleanup_style")
            assert window.pickers["cleanup_mode"]["rows"]["on"].get_active(), "On is not the picked segment"
            assert window.pickers["cleanup_style"]["label"].get_text() == "Standard"
            assert window.chip_cleanup.get_text() == "Clean up · Standard", window.chip_cleanup.get_text()
            assert window.cleanup_style.get_sensitive(), "Style is dimmed although Clean up is on"
            assert int(window.cleanup_timeout.get_value()) == 30, window.cleanup_timeout.get_value()
            assert window.cleanup_style_hint.get_text() == app.CLEANUP_STYLE_HINTS["standard"], \
                window.cleanup_style_hint.get_text()
            # a reopen re-reads the same file (this window outlives a close)
            window._refresh_from_disk()
            settle()
            assert window._picker_value("cleanup_mode") == "on", window._picker_value("cleanup_mode")
            assert window.chip_cleanup.get_text() == "Clean up · Standard", window.chip_cleanup.get_text()
            # Apply writes back what the page shows, never a default
            window._on_save()
            settle()
            saved = core.Config.load()
            assert (saved.cleanup, saved.cleanup_style, int(saved.cleanup_timeout_sec)) == \
                ("on", "standard", 30), (saved.cleanup, saved.cleanup_style, saved.cleanup_timeout_sec)
        finally:
            window.destroy()
            settle(10)

    def settings_mic_row() -> None:
        """62d: the Microphone row names the fallback and flags a saved mic that is not connected."""
        core.Config(app_url="http://127.0.0.1:8010").validate().save()
        app.write_config_key("MIC_DEVICE", "alsa_input.gone")      # the GTK page owns this key
        window = app.SettingsWindow(FakeWindowApp(core.Config.load()))
        window.stack.set_visible_child_name("recording")
        window.present()
        settle()
        try:
            window.mic_sources = [{"name": "alsa_input.pci-0000_00_1f.3.analog-stereo",
                                   "label": "Built-in Audio", "default": True}]
            window._set_mic_rows()
            settle()
            picker = window.pickers["microphone"]
            assert picker["label"].get_text() == "Saved mic · not connected", picker["label"].get_text()
            assert "isn't connected" in window.mic_hint_label.get_text(), \
                window.mic_hint_label.get_text()
            assert "wd-warn" in window.mic_hint_label.get_style_context().list_classes(), \
                "a missing saved mic is not flagged"
            rows = [row.picker_value for row in picker["list"].get_children()]
            assert rows == ["", "alsa_input.pci-0000_00_1f.3.analog-stereo"], rows
            window._set_picker_value("microphone", "")
            settle()
            assert picker["label"].get_text() == "System default (Built-in Audio)", \
                picker["label"].get_text()
            assert "Unplugged?" in window.mic_hint_label.get_text(), window.mic_hint_label.get_text()
            assert "wd-warn" not in window.mic_hint_label.get_style_context().list_classes()
            # W1: no source list is no evidence (no pw-dump) — the hint must not claim the mic is gone
            window._set_picker_value("microphone", "alsa_input.gone")
            window.mic_sources = []
            window._set_mic_rows()
            settle()
            assert window.mic_hint_label.get_text() == "The take records from this device unless it's unplugged.", \
                window.mic_hint_label.get_text()
            assert "wd-warn" not in window.mic_hint_label.get_style_context().list_classes(), \
                "an unknown source list was flagged as a missing mic"
        finally:
            window.destroy()
            settle(10)

    def switch_paint(dark: bool, active: bool):
        """How GTK draws the switch in one state and scheme: `(track, knob, knob_left, resolved)`.

        A fresh window per measurement, because `gtk_widget_draw` draws a widget exactly once (a second call
        hands back an empty surface). The knob is a CSS *node*, not a widget, so its colour can only be read
        from the paint — and that is what the owner sees: the theme's slider gradient sits on top of a
        background-color, which is why an unchecked switch kept `colors.css`'s #4c566a knob in dark mode.
        """
        set_theme(dark)
        load_sheet(dark)
        # the state comes from the config the window is built with: `set_active` after the first frame leaves
        # the widget needing an allocation, and `gtk_widget_draw` then draws nothing at all. The fake's
        # `_load_config` re-reads the real file on present, so it is pinned to this config instead.
        fake = FakeWindowApp(core.Config(app_url="http://127.0.0.1:8010", restore_clipboard=active))
        fake._load_config = lambda: fake.config
        window = app.SettingsWindow(fake)
        window.stack.set_visible_child_name("paste")
        window.present()
        settle()
        try:
            switch = window.restore_clipboard
            assert switch.get_active() is active, (dark, active, "the window reset the switch")
            allocation = switch.get_allocation()
            image = cairo.ImageSurface(cairo.FORMAT_ARGB32, allocation.width, allocation.height)
            switch.draw(cairo.Context(image))
            image.flush()
            row = [pixel(image, x, allocation.height // 2) for x in range(allocation.width)]
            opaque = [(x, colour) for x, colour in enumerate(row) if colour[3] == 1.0]
            assert opaque, f"the switch drew nothing (dark={dark}, active={active})"
            white = [x for x, colour in opaque if core.relative_luminance(colour[:3]) >= 0.9]
            assert white, f"no white knob in the paint (dark={dark}, active={active})"
            knob_left = (min(white) + max(white)) / 2 < allocation.width / 2
            knob = row[(min(white) + max(white)) // 2]
            counts = {}
            for x, colour in opaque:
                if min(white) <= x <= max(white):
                    continue
                key = tuple(round(channel * 255) for channel in colour[:3])
                counts[key] = counts.get(key, 0) + 1
            assert counts, f"no track beside the knob (dark={dark}, active={active})"
            track = max(counts, key=counts.get)
            state = Gtk.StateFlags.CHECKED if active else Gtk.StateFlags.NORMAL
            resolved = switch.get_style_context().get_background_color(state)
            return (track, tuple(round(channel * 255) for channel in knob[:3]), knob_left,
                    (round(resolved.red * 255), round(resolved.green * 255),
                     round(resolved.blue * 255)))
        finally:
            window.destroy()
            settle(10)

    def settings_switches_are_readable() -> None:
        """Defect 3 (owner, 30 Oct): the knob is white in *both* states and schemes, and both tracks are the
        sheet's own — an OFF switch used to keep the theme's slider (#4c566a in dark), so ON and OFF looked like
        two different controls. The dark pair used to flip the knob to #1b1e20, which read as an inverted switch
        beside the light one. Every colour below is measured on the drawn widget for its own scheme, so a theme
        gradient covering the knob fails the check instead of passing on the sheet's text alone.
        """
        assert app.SWITCH_COLOURS["light"]["knob"] == app.SWITCH_COLOURS["dark"]["knob"] == "#ffffff", \
            "the knob is not white in both schemes"

        def rgb255(value: str):
            return tuple(int(value.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))

        def rgb01(value):
            return tuple(channel / 255.0 for channel in value)

        for dark, pair in ((False, app.SWITCH_COLOURS["light"]), (True, app.SWITCH_COLOURS["dark"])):
            for active in (False, True):
                track, knob, knob_left, resolved = switch_paint(dark, active)
                expected = rgb255(pair["on"] if active else pair["off"])
                assert track == expected, (dark, active, track, expected)
                assert resolved == expected, (dark, active, resolved, expected)
                assert knob == (255, 255, 255), (dark, active, knob)
                assert knob_left == (not active), (dark, active, "the knob did not travel")
                assert core.contrast_ratio(rgb01(knob), rgb01(track)) >= 3.0, (dark, active, track)
        # the sheet replaces the theme's insensitive colours too, so an unavailable switch has to dim itself
        # (the design's `.sw.dis`); read as the resolved CSS property, since `set_sensitive` re-allocates
        paste = page_window("paste")
        try:
            context = paste.restore_clipboard.get_style_context()

            def opacity(state):
                """The resolved `opacity` for one state (a float here; a GValue on other PyGObject builds)."""
                value = context.get_property("opacity", state)
                return value.get_double() if hasattr(value, "get_double") else float(value)

            assert opacity(Gtk.StateFlags.NORMAL) == 1.0
            assert opacity(Gtk.StateFlags.INSENSITIVE) == 0.45, \
                "an unavailable switch paints exactly like an available one"
        finally:
            paste.destroy()
            settle(10)
        set_theme(False)
        load_sheet(False)

    def text_model_menu_fits_the_window() -> None:
        """#61b (owner, 30 Oct): the popover fits inside the settings window, its rows have their insets, its
        list scrolls with PageDown, and no tooltip is left behind by the button."""
        window = page_window("cleanup")
        try:
            window.text_model_state = {"source": "lmstudio", "model": "lfm3-1.7b", "ready": True,
                                       "base_url": "http://10.244.0.200:1234/v1",
                                       "builtin": {"models": [
                                           {"key": "3.5-2b", "label": "Qwen3.5 2B",
                                            "installed": True},
                                           {"key": "3.8-4b", "label": "Qwen3.8 4B",
                                            "installed": False}]}}
            window.text_model_lists = {"lmstudio": {
                "running": True, "base_url": "http://10.244.0.200:1234/v1",
                "models": [{"id": name, "context_tokens": 4096, "size_bytes": 1900000000}
                           for name in ("home-3b-v3", "lfm3-1.7b", "lfm3-audio-2b",
                                        "lfm3-vl-2b", "nvidia-nemotron-3.5-bolt-e4b",
                                        "qwen3.8-4b", "text-embedding-nomic-embed-text-v1.5")]}}
            window._populate_text_model()
            settle()
            # the tooltip is gone for good: nothing on the button (or its label) may hover a tooltip up again,
            # including after the refresh that rewrites the closed label on every change
            window._refresh_text_model_row()
            settle()
            for widget in (window.text_model_button, window.text_model_label):
                assert not widget.get_has_tooltip(), widget
                assert widget.get_tooltip_text() is None, widget
            window.text_model_button.clicked()      # a click, as the owner opens it
            settle()
            pump()
            popover = window.text_model_button.get_popover()
            assert popover.get_visible(), "the click did not open the menu"
            client = window.get_size()
            width = popover.get_allocated_width()
            # GTK3 draws the popover as a child window of the settings window: anything wider is cut off and
            # no scroll can bring it back, so the width must leave both edges clear.
            assert width <= client.width - 2 * app.TEXT_MODEL_MENU_EDGE, \
                f"the menu is {width} px wide in a {client.width} px window"
            assert width <= client.width, (width, client)
            assert window.text_model_scroll.get_allocated_width() == \
                app.text_model_menu_width(client.width), \
                window.text_model_scroll.get_allocated_width()
            # GTK's own placement (gtkwindow.c `popover_get_rect`): centred on the button, then clamped so the
            # whole popover stays inside the window — measured here so a future width cannot break it.
            anchor_x = window.text_model_button.translate_coordinates(window, 0, 0)[0]
            anchor_width = window.text_model_button.get_allocation().width
            desired = anchor_x + anchor_width // 2 - width // 2
            left = max(0, min(desired, client.width - width))
            assert left >= 0 and left + width <= client.width, (left, width, client.width)
            # the rows keep their own insets, so the ✓ and a long name never touch the popover's border
            rows = [row for row in window.text_model_list.get_children()
                    if row.get_child() is not None and isinstance(row.get_child(), Gtk.Box)]
            assert rows, "the menu has no rows"
            for row in rows:
                assert row.get_child().get_margin_start() >= 12, row.get_child().get_margin_start()
                assert row.get_child().get_margin_end() >= 12, row.get_child().get_margin_end()
            # the list has its own scroll area: PageDown reaches the rows below the edge, Escape closes
            adjustment = window.text_model_scroll.get_vadjustment()
            assert adjustment.get_upper() > adjustment.get_page_size() + 24, \
                "the menu no longer needs a scroll, so this check proves nothing"
            assert adjustment.get_value() == 0.0, adjustment.get_value()
            event = Gdk.Event.new(Gdk.EventType.KEY_PRESS)
            event.keyval = Gdk.KEY_Page_Down
            for _ in range(4):                       # four pages is more than the list has
                assert window.text_model_list.emit("key-press-event", event) is True, \
                    "PageDown was not handled by the menu"
                settle()
            assert adjustment.get_value() == adjustment.get_upper() - adjustment.get_page_size(), \
                (adjustment.get_value(), adjustment.get_upper(), adjustment.get_page_size())
            last = window.text_model_list.get_children()[-1]
            bottom = last.get_allocation().y + last.get_allocation().height
            assert bottom <= adjustment.get_value() + adjustment.get_page_size() + 1, \
                f"the last row ends at {bottom}, the viewport at " \
                f"{adjustment.get_value() + adjustment.get_page_size()}"
            event = Gdk.Event.new(Gdk.EventType.KEY_PRESS)
            event.keyval = Gdk.KEY_Escape
            assert window.text_model_list.emit("key-press-event", event) is True, "Escape was not handled"
            settle()
            pump()
            assert not popover.get_visible(), "Escape left the menu open"
        finally:
            window.destroy()
            settle(10)

    def settings_cleanup_page_scrolls() -> None:
        """Owner, 30 Oct: the Clean up page is taller than the window; PageUp/PageDown scroll it and the Text
        model row and GPU sharing are reachable at the end."""
        window = page_window("cleanup")
        try:
            scroll = window.pages["cleanup"]["scroll"]
            adjustment = scroll.get_vadjustment()
            assert adjustment.get_upper() > adjustment.get_page_size() + 24, \
                (adjustment.get_upper(), adjustment.get_page_size())
            assert adjustment.get_value() == 0.0, adjustment.get_value()
            event = Gdk.Event.new(Gdk.EventType.KEY_PRESS)
            event.keyval = Gdk.KEY_Page_Down
            moved = []
            for _ in range(4):
                assert window.pages["cleanup"]["box"].emit("key-press-event", event) is True, \
                    "PageDown was not handled by the page"
                settle()
                moved.append(adjustment.get_value())
            assert moved[0] > 0, moved
            assert adjustment.get_value() == adjustment.get_upper() - adjustment.get_page_size(), \
                (adjustment.get_value(), adjustment.get_upper())
            # both rows the finding names are inside the viewport once the page is at its end
            top = adjustment.get_value()
            bottom = top + adjustment.get_page_size()
            for name, widget in (("GPU sharing", window.gpu_seg),
                                 ("Text model", window.text_model_button)):
                y = widget.translate_coordinates(window.pages["cleanup"]["box"], 0, 0)[1]
                assert top <= y and y + widget.get_allocated_height() <= bottom, \
                    f"{name} at {y} is outside {top}–{bottom}"
            # an ordinary key is never swallowed by the page scroll
            event = Gdk.Event.new(Gdk.EventType.KEY_PRESS)
            event.keyval = Gdk.KEY_a
            assert window.pages["cleanup"]["box"].emit("key-press-event", event) is False
            event.keyval = Gdk.KEY_Page_Up
            assert window.pages["cleanup"]["box"].emit("key-press-event", event) is True
            settle()
            assert adjustment.get_value() < top, "PageUp did not scroll back"

            # Owner/designer, 30 Oct (re-shoot of the installed build): the key has to reach the page from where
            # the focus is — a focused Gtk.ListBox handles PageUp/PageDown itself, and over the sidebar it used
            # to move the page selection (Clean up → Access). Both go through the window's own propagation, the
            # path a real key press takes; `emit` on the box bypasses the focus chain entirely.
            adjustment.set_value(0.0)
            settle()
            first_row = [w for w in walk(window.pages["cleanup"]["box"])
                         if isinstance(w, Gtk.ListBox)][0].get_children()[0]
            first_row.grab_focus()
            settle()
            assert first_row.is_focus(), "the page's first row never took the focus"
            send_page_key(window, Gdk.KEY_Page_Down)
            end = adjustment.get_upper() - adjustment.get_page_size()
            assert adjustment.get_value() == end, (adjustment.get_value(), end)
            assert window.stack.get_visible_child_name() == "cleanup", \
                "the page key moved the sidebar selection"
            # …and the same key over the sidebar scrolls the page instead of selecting the next one
            adjustment.set_value(0.0)
            settle()
            sidebar_row(window, "Clean up").grab_focus()
            settle()
            send_page_key(window, Gdk.KEY_Page_Down)
            assert adjustment.get_value() == end, (adjustment.get_value(), end)
            assert window.stack.get_visible_child_name() == "cleanup", \
                "PageDown over the sidebar selected the next page"
            send_page_key(window, Gdk.KEY_Page_Up)
            assert adjustment.get_value() == 0.0, adjustment.get_value()
        finally:
            window.destroy()
            settle(10)

    def text_model_menu_labels(window) -> list[str]:
        """The text of every titled row in the #61b popover (a separator has no title)."""
        labels = []
        for row in window.text_model_list.get_children():
            child = row.get_child()
            if not isinstance(child, Gtk.Box):
                continue                         # a separator row
            children = child.get_children()
            if len(children) < 2:
                continue
            for widget in children[1].get_children():
                if isinstance(widget, Gtk.Label):
                    labels.append(widget.get_text())
                    break
        return labels

    checks = (
        ("bubble contrast (light)", lambda: bubble_contrast(False)),
        ("bubble contrast (dark)", lambda: bubble_contrast(True)),
        ("transparent fallback (light)", lambda: fallback_contrast(False)),
        ("transparent fallback (dark)", lambda: fallback_contrast(True)),
        ("surface comes from the pill box", surface_source),
        ("an out-of-band unmap is repaired once", window_recovery),
        ("each mode requests its own size", mode_sizes),
        ("the pill keeps its 300 × 56 shape and drain", pill_shape_and_drain),
        ("the collapsed slot gives the text the line", collapsed_slot),
        ("the auto-stop count fits the longest target", quiet_line2_fits),
        ("a repeated line 2 is not rewritten", line2_written_only_on_change),
        ("only a press on the disc starts a take", bubble_press_hit_area),
        ("the shadow rings fade away from the shape", shadow_rings),
        ("zero silence survives the settings form", zero_silence),
        ("the seven pages and every field on its page", settings_pages_and_copy),
        ("the rounded boxes end the old 768 px scroll", settings_rounded_boxes),
        ("the status card follows the app, the grant and the file", settings_status_card),
        ("the Access ! shows only while a permission is missing", settings_access_marker),
        ("the status colours follow the theme and keep 4.5:1", settings_status_colours),
        ("the switches write their keys and Apply validates", settings_switches_and_apply),
        ("a reopen takes every field from the file (W2)", settings_reopen_refreshes_every_field),
        ("each row title names its control (S1)", settings_accessible_names),
        ("a failing Test never latches (S3)", settings_test_cannot_latch),
        ("Change... opens KDE's own shortcut editor", settings_chord_change_uses_kde),
        ("the single-key rows offer Right Ctrl and Right Alt", settings_single_key_rows),
        ("the combination row says the file's own chord", settings_chord_row_follows_the_file),
        ("a mode save follows the file and keeps the window open", settings_mode_save_follows_the_file),
        ("Model, Language and When to paste stay open on a click", settings_pickers),
        ("the pill's hover x and the B2 offer", pill_hover_and_offer),
        ("P8.1: the edit pill's two buttons and the answer card", p81_pill_and_card),
        ("the Clean up page, its Off state and the text model menu", settings_cleanup_page),
        ("the Clean up page reads on / standard from the file", settings_cleanup_reads_on_and_standard),
        ("the Microphone row names the mic a take uses", settings_mic_row),
        ("the switches' ON and OFF pairs are the sheet's own", settings_switches_are_readable),
        ("the #61b menu fits the window and scrolls by key", text_model_menu_fits_the_window),
        ("the Clean up page scrolls to its end by key", settings_cleanup_page_scrolls),
        ("closing Settings hides it and never destroys the last window", settings_close_hides),
    )
    failed = 0
    for name, check in checks:
        try:
            check()
        except SkipCheck as exc:
            print(f"SKIP {name} ({exc})")
        except AssertionError as exc:
            failed += 1
            print(f"FAIL {name}: {exc}")
        except Exception as exc:                    # the parent needs the reason, not a traceback
            failed += 1
            print(f"FAIL {name}: {type(exc).__name__}: {exc}")
        else:
            print(f"PASS {name}")
    return 1 if failed else 0


class _RecordingStdout:
    """The pipe a fake broadwayd prints on; records that its "Listening" line was read."""

    def __init__(self, process, file):
        self.process = process
        self.file = file

    def fileno(self):
        return self.file.fileno()

    def readline(self):
        line = self.file.readline()
        self.process.said = True
        return line

    def close(self):
        self.file.close()


class FakeBroadwayProcess:
    """A broadwayd stand-in: prints one "Listening" line, then dies or stays up."""

    def __init__(self, line: str, stays_alive: bool):
        read_fd, write_fd = os.pipe()
        os.write(write_fd, line.encode())
        os.close(write_fd)
        self._file = os.fdopen(read_fd, "r")
        self.stdout = _RecordingStdout(self, self._file)
        self.stays_alive = stays_alive
        self.said = False
        self.alive = True

    def poll(self):
        if self.stays_alive:
            return None if self.alive else 0
        return 1 if self.said else None       # exited as soon as it had printed its line

    def kill(self):
        self.alive = False

    terminate = kill

    def wait(self, timeout=None):
        self.alive = False
        return 0


class BroadwayHarnessTests(unittest.TestCase):
    """The headless display picker: a busy or dying display must be skipped, never handed out."""

    def test_a_busy_port_is_not_free(self):
        numbers = broadway_display_numbers()
        free = [number for number in numbers if broadway_port_free(number)]
        self.assertGreaterEqual(len(free), 2, "not enough free candidate Broadway ports")
        # A listener the harness meets must be seen as busy, and the next display is still usable.
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.addCleanup(listener.close)
        listener.bind(("127.0.0.1", BROADWAY_PORT_BASE + free[0]))
        listener.listen(1)
        self.assertFalse(broadway_port_free(free[0]))
        self.assertTrue(broadway_port_free(free[1]))

    def test_a_display_that_dies_before_binding_is_retried(self):
        """broadwayd prints "Listening" for its socket and then exits on a taken TCP port."""
        spawned = []

        def fake_popen(argv, **_kwargs):
            spawned.append(int(argv[1][1:]))
            return FakeBroadwayProcess("Listening on 0.0.0.0\n", stays_alive=len(spawned) > 1)

        module = sys.modules[__name__]
        with mock.patch.object(module.shutil, "which", return_value="/usr/bin/broadwayd"), \
                mock.patch.object(module, "broadway_port_free", return_value=True), \
                mock.patch.object(module.subprocess, "Popen", side_effect=fake_popen):
            process, display = start_broadway()
        self.addCleanup(stop_broadway, process)
        numbers = broadway_display_numbers()
        self.assertEqual(spawned, numbers[:2])        # the dead one first, then the next display
        self.assertEqual(display, f":{numbers[1]}")
        self.assertIsNotNone(process)

    def test_a_good_display_is_used_on_the_first_try(self):
        spawned = []

        def fake_popen(argv, **_kwargs):
            spawned.append(int(argv[1][1:]))
            return FakeBroadwayProcess("Listening on 0.0.0.0\n", stays_alive=True)

        module = sys.modules[__name__]
        with mock.patch.object(module.shutil, "which", return_value="/usr/bin/broadwayd"), \
                mock.patch.object(module, "broadway_port_free", return_value=True), \
                mock.patch.object(module.subprocess, "Popen", side_effect=fake_popen):
            process, display = start_broadway()
        self.addCleanup(stop_broadway, process)
        self.assertEqual(spawned, broadway_display_numbers()[:1])
        self.assertEqual(display, f":{broadway_display_numbers()[0]}")


class GuiWindowProbeTests(SandboxCase):
    """The real GTK windows, drawn on a Broadway display in a child process (never the owner's :0).

    What a headless display can settle is covered here: the widget-level drawing (W1), the size each
    mode requests plus the post-map retry (W2), the settings form round-trip (W5), the settings
    scrollbar geometry (the owner's 2026-10-24 bug), and #45's pill shape/drain (45c, 45i), collapsed
    level slot (45b), the auto-stop count on the longest target (45d), the bubble's disc-only hit
    area (45a), cairo shadow rings (45a) and the settings fold, size and picker chevron (45h).
    The real KWin geometry and the look under the owner's Plasma theme still need the owner's session.
    """

    CHECKS = ("bubble contrast (light)", "bubble contrast (dark)",
              "transparent fallback (light)", "transparent fallback (dark)",
              "surface comes from the pill box", "an out-of-band unmap is repaired once",
              "each mode requests its own size",
              "the pill keeps its 300 × 56 shape and drain",
              "the collapsed slot gives the text the line",
              "the auto-stop count fits the longest target",
              "a repeated line 2 is not rewritten",
              "only a press on the disc starts a take",
              "the shadow rings fade away from the shape",
              "zero silence survives the settings form",
              "the seven pages and every field on its page",
              "the rounded boxes end the old 768 px scroll",
              "the status card follows the app, the grant and the file",
              "the Access ! shows only while a permission is missing",
              "the status colours follow the theme and keep 4.5:1",
              "the switches write their keys and Apply validates",
              "a reopen takes every field from the file (W2)",
              "each row title names its control (S1)",
              "a failing Test never latches (S3)",
              "Change... opens KDE's own shortcut editor",
              "the single-key rows offer Right Ctrl and Right Alt",
              "a mode save follows the file and keeps the window open",
              "Model, Language and When to paste stay open on a click",
              "the pill's hover x and the B2 offer",
              "the Clean up page, its Off state and the text model menu",
              "the Clean up page reads on / standard from the file",
              "the Microphone row names the mic a take uses",
              "the switches' ON and OFF pairs are the sheet's own",
              "the #61b menu fits the window and scrolls by key",
              "the Clean up page scrolls to its end by key",
              "closing Settings hides it and never destroys the last window")

    def test_the_windows_on_a_headless_broadway_display(self):
        # Broadway's socket lives in XDG_RUNTIME_DIR, so it is started here, inside the sandbox
        # the child process then inherits (a class-level display would use another runtime dir).
        broadway, display = start_broadway()
        if broadway is None:
            self.skipTest("broadwayd is not installed — no headless GTK display")
        self.addCleanup(stop_broadway, broadway)
        env = os.environ.copy()
        env["GDK_BACKEND"] = "broadway"
        env["BROADWAY_DISPLAY"] = display
        env.pop("DISPLAY", None)
        env.pop("WAYLAND_DISPLAY", None)
        done = subprocess.run([sys.executable, "-I", os.path.abspath(__file__),
                               "--gui-probe", display],
                              env=env, capture_output=True, text=True, timeout=180)
        output = done.stdout + done.stderr
        self.assertEqual(done.returncode, 0, output)
        self.assertIn("display: GdkBroadwayDisplay", done.stdout, output)
        # The two checks that measure character widths with Pango rely on the owner's own Noto Sans 10: on a
        # container font they say SKIP (a different font is not a layout regression). Everything else must PASS.
        font_dependent = {"the collapsed slot gives the text the line",
                          "the auto-stop count fits the longest target"}
        for name in self.CHECKS:
            if name in font_dependent and f"SKIP {name} (" in output:
                continue
            self.assertIn(f"PASS {name}", output)
        self.assertNotIn("FAIL ", output)


# --------------------------------------------------------------------------- hold to talk (#48 C1)
HEADER_KEYCODES = "/usr/include/linux/input-event-codes.h"

# Our canonical name -> the header's own #define for it. Everything a hold chord can name is listed,
# so the table in dictate_evdev.py is checked against the kernel's header rather than against itself.
_KEYCODE_SOURCES = {
    "Meta": ("KEY_LEFTMETA", "KEY_RIGHTMETA"),
    "Ctrl": ("KEY_LEFTCTRL", "KEY_RIGHTCTRL"),
    "Alt": ("KEY_LEFTALT", "KEY_RIGHTALT"),
    "Shift": ("KEY_LEFTSHIFT", "KEY_RIGHTSHIFT"),
    "Space": ("KEY_SPACE",), "Tab": ("KEY_TAB",), "Escape": ("KEY_ESC",),
    "Enter": ("KEY_ENTER",), "Backspace": ("KEY_BACKSPACE",), "Delete": ("KEY_DELETE",),
    "Insert": ("KEY_INSERT",), "Home": ("KEY_HOME",), "End": ("KEY_END",),
    "PageUp": ("KEY_PAGEUP",), "PageDown": ("KEY_PAGEDOWN",), "Up": ("KEY_UP",),
    "Down": ("KEY_DOWN",), "Left": ("KEY_LEFT",), "Right": ("KEY_RIGHT",),
    "Print": ("KEY_SYSRQ",), "Pause": ("KEY_PAUSE",), "ScrollLock": ("KEY_SCROLLLOCK",),
    "CapsLock": ("KEY_CAPSLOCK",), "Menu": ("KEY_MENU",),
    "Mediaplay": ("KEY_PLAYPAUSE",), "Medianext": ("KEY_NEXTSONG",),
    "Mediaprev": ("KEY_PREVIOUSSONG",), "Mediastop": ("KEY_STOPCD",),
    "Volumeup": ("KEY_VOLUMEUP",), "Volumedown": ("KEY_VOLUMEDOWN",), "Mute": ("KEY_MUTE",),
    "-": ("KEY_MINUS",), "=": ("KEY_EQUAL",), "[": ("KEY_LEFTBRACE",), "]": ("KEY_RIGHTBRACE",),
    ";": ("KEY_SEMICOLON",), "'": ("KEY_APOSTROPHE",), "`": ("KEY_GRAVE",),
    "\\": ("KEY_BACKSLASH",), ",": ("KEY_COMMA",), ".": ("KEY_DOT",), "/": ("KEY_SLASH",),
    # lone keys (#59 / L12): the right-hand key only, so a chord's `Ctrl` group can never match one
    "RightCtrl": ("KEY_RIGHTCTRL",), "RightAlt": ("KEY_RIGHTALT",),
    "RightMeta": ("KEY_RIGHTMETA",),
}
for _letter in string.ascii_uppercase:
    _KEYCODE_SOURCES[_letter] = (f"KEY_{_letter}",)
for _digit in string.digits:
    _KEYCODE_SOURCES[_digit] = (f"KEY_{_digit}",)
for _number in range(1, 25):
    _KEYCODE_SOURCES[f"F{_number}"] = (f"KEY_F{_number}",)
del _letter, _digit, _number


def header_key_codes(path: str = HEADER_KEYCODES) -> dict:
    """`{"KEY_A": 30, …}` straight from the kernel's uapi header (the numbers, not our copy)."""
    codes = {}
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            match = re.match(r"#define\s+(KEY_[A-Z0-9_]+)\s+(\d+)\b", line)
            if match:
                codes[match.group(1)] = int(match.group(2))
    return codes


class EvdevKeycodeTests(unittest.TestCase):
    """The key table is the kernel's, spelled the way `parse_chord` spells a chord."""

    def test_every_entry_matches_the_header(self):
        if not os.path.exists(HEADER_KEYCODES):
            self.skipTest(f"{HEADER_KEYCODES} is not installed here")
        header = header_key_codes()
        missing = sorted(name for name, sources in _KEYCODE_SOURCES.items()
                         if any(source not in header for source in sources))
        self.assertEqual(missing, [], f"not in {HEADER_KEYCODES}")
        for name, sources in _KEYCODE_SOURCES.items():
            self.assertEqual(evdev.KEYCODES[name], tuple(header[source] for source in sources), name)

    def test_the_table_and_the_map_agree_both_ways(self):
        self.assertEqual(sorted(evdev.KEYCODES), sorted(_KEYCODE_SOURCES))
        for name, codes in evdev.KEYCODES.items():
            self.assertTrue(codes, name)
            self.assertTrue(all(isinstance(code, int) and 0 < code <= evdev.KEY_MAX for code in codes),
                            name)

    def test_the_table_covers_the_core_vocabulary_and_nothing_else(self):
        """Both ways: every key `parse_chord` can emit has a code, and every code is such a key."""
        names = set(evdev.KEYCODES)
        for modifier in core._MODIFIERS.values():
            self.assertIn(modifier, names, modifier)
            self.assertEqual(len(evdev.KEYCODES[modifier]), 2, f"{modifier}: left and right")
        for letter in string.ascii_uppercase:
            self.assertIn(letter, names, letter)
        for digit in string.digits:
            self.assertIn(digit, names, digit)
        for number in range(1, 25):
            self.assertIn(f"F{number}", names, number)
            self.assertTrue(core.is_solo_key(f"F{number}"))
        for named in core._NAMED_KEYS:
            canonical = core.parse_chord(f"Ctrl+{named}")[-1]
            self.assertIn(canonical, names, named)
        for lone in evdev.LONE_KEYS:
            # A lone key is a whole shortcut of its own, never a chord's key: one code, and only that one.
            self.assertEqual(core.parse_chord(lone), (lone,))
            self.assertEqual(len(evdev.KEYCODES[lone]), 1, lone)
        for name in names:
            if name in core._MODIFIERS.values() or name in string.ascii_uppercase \
                    or name in string.digits or name in evdev.LONE_KEYS:
                continue
            self.assertEqual(core.parse_chord(f"Ctrl+{name}")[-1], name, name)

    def test_a_lone_key_is_one_code_and_never_a_modifier_group(self):
        """Right Ctrl must not be reachable through `Ctrl`: a single key is the right-hand key only."""
        self.assertEqual(evdev.chord_codes(("RightCtrl",)), (frozenset({97}),))
        self.assertEqual(evdev.chord_codes(("RightAlt",)), (frozenset({100}),))
        self.assertEqual(evdev.chord_codes(("RightMeta",)), (frozenset({126}),))
        self.assertEqual(evdev.chord_codes("RightCtrl"), (frozenset({97}),))
        for lone in evdev.LONE_KEYS:
            self.assertTrue(evdev.is_lone_key(lone), lone)
            self.assertTrue(evdev.is_lone_chord((lone,)), lone)
        self.assertFalse(evdev.is_lone_chord(("F8",)))
        self.assertFalse(evdev.is_lone_chord(("Meta", "Alt", "D")))
        self.assertFalse(evdev.is_lone_chord(("Ctrl", "RightCtrl")))

    def test_modifiers_are_a_group_and_the_key_is_last(self):
        groups = evdev.chord_codes(("Meta", "Alt", "D"))
        self.assertEqual(groups, (frozenset({125, 126}), frozenset({56, 100}), frozenset({32})))
        self.assertEqual(evdev.chord_codes(("F8",)), (frozenset({66}),))
        self.assertEqual(evdev.chord_codes(("Shift", "Print")), (frozenset({42, 54}),
                                                                 frozenset({99})))

    def test_an_unknown_key_is_a_clear_error(self):
        for chord in ((), ("Hyper",), ("Meta",), ("D", "Meta"), ("Ctrl", "Hyper")):
            with self.assertRaises(ValueError, msg=chord) as caught:
                evdev.chord_codes(chord)
            self.assertTrue(str(caught.exception), chord)

    def test_the_struct_size_and_the_grab_number(self):
        self.assertIn(evdev.EVENT_SIZE, (16, 24))
        self.assertEqual(struct.calcsize(evdev.EVENT_FORMAT), evdev.EVENT_SIZE)
        self.assertEqual(evdev.EVIOCGRAB, 0x40044590)
        self.assertEqual(evdev.EVIOCGNAME & 0xFF, 0x06)
        self.assertEqual(evdev.eviocgbit(1, 96) & 0xFF, 0x21)


class ChordMatcherTests(unittest.TestCase):
    """The chord state machine, driven exactly as the listener drives it (no device, no thread)."""

    DOWN, UP, REPEAT = 1, 0, 2

    def setUp(self):
        self.matcher = evdev.ChordMatcher({"dictate": ("Meta", "Alt", "D"),
                                           "translate": ("Ctrl", "Alt", "T")})

    def feed(self, device, code, value):
        return self.matcher.feed(device, evdev.EV_KEY, code, value)

    def arm(self, device="kbd", codes=(125, 56, 32)):
        events = []
        for code in codes:
            events += self.feed(device, code, self.DOWN)
        return events

    def kinds(self, events):
        return [event.kind for event in events]

    def test_press_then_release(self):
        events = self.arm()
        self.assertEqual(self.kinds(events), ["press"])
        self.assertEqual(events[0].name, "dictate")
        self.assertEqual(self.matcher.active, "dictate")
        released = self.feed("kbd", 32, self.UP)
        self.assertEqual(self.kinds(released), ["release"])
        self.assertIsNone(self.matcher.active)

    def test_the_modifier_order_does_not_matter(self):
        for order in ((125, 56, 32), (56, 32, 125), (32, 125, 56), (126, 100, 32)):
            matcher = evdev.ChordMatcher({"dictate": ("Meta", "Alt", "D")})
            events = []
            for code in order:
                events += matcher.feed("kbd", evdev.EV_KEY, code, 1)
            self.assertEqual([event.kind for event in events], ["press"], order)

    def test_autorepeat_is_ignored(self):
        self.arm()
        self.assertEqual(self.feed("kbd", 32, self.REPEAT), [])
        self.assertEqual(self.kinds(self.feed("kbd", 32, self.UP)), ["release"])

    def test_a_modifier_release_never_stops_the_take(self):
        self.arm()
        self.assertEqual(self.feed("kbd", 125, self.UP), [])
        self.assertEqual(self.feed("kbd", 56, self.UP), [])
        self.assertEqual(self.matcher.active, "dictate")
        self.assertEqual(self.kinds(self.feed("kbd", 32, self.UP)), ["release"])

    def test_the_main_key_stops_exactly_once(self):
        self.arm()
        self.assertEqual(self.kinds(self.feed("kbd", 32, self.UP)), ["release"])
        self.assertEqual(self.feed("kbd", 32, self.UP), [])
        self.assertEqual(self.feed("kbd", 32, self.UP), [])

    def test_one_keystroke_reported_by_two_devices_is_one_press(self):
        self.assertEqual(self.feed("event9", 125, self.DOWN), [])
        self.assertEqual(self.feed("event10", 125, self.DOWN), [])
        self.assertEqual(self.feed("event9", 56, self.DOWN), [])
        self.assertEqual(self.feed("event10", 56, self.DOWN), [])
        self.assertEqual(self.kinds(self.feed("event9", 32, self.DOWN)), ["press"])
        self.assertEqual(self.feed("event10", 32, self.DOWN), [])          # the duplicate
        self.assertEqual(self.feed("event9", 32, self.UP), [])             # still held on event10
        self.assertEqual(self.kinds(self.feed("event10", 32, self.UP)), ["release"])

    def test_a_device_that_vanishes_mid_take_releases_the_chord(self):
        self.arm("kbd")
        events = self.matcher.drop("kbd")
        self.assertEqual([event.kind for event in events], ["release"])
        self.assertEqual(events[0].reason, "enod")
        self.assertIsNone(self.matcher.active)

    def test_a_device_that_vanishes_without_the_chord_changes_nothing(self):
        self.assertEqual(self.matcher.drop("kbd"), [])

    def test_syn_dropped_flushes_the_held_state_and_releases(self):
        self.arm()
        events = self.matcher.feed("kbd", evdev.EV_SYN, evdev.SYN_DROPPED, 0)
        self.assertEqual([event.kind for event in events], ["release"])
        self.assertEqual(events[0].reason, "syn-dropped")
        self.assertEqual(self.matcher.held, {})
        self.assertEqual(self.matcher._latched, set())
        # and the same chord works again afterwards
        self.assertEqual(self.kinds(self.arm()), ["press"])

    def test_recover_catches_a_missed_key_up(self):
        self.arm()
        del self.matcher.held[32]                    # the key-up never arrived
        events = self.matcher.recover(time.monotonic())
        self.assertEqual([event.kind for event in events], ["release"])
        self.assertEqual(events[0].reason, "missed-up")
        self.assertIsNone(self.matcher.active)
        self.assertEqual(self.matcher.recover(time.monotonic()), [])

    def test_recover_leaves_a_live_chord_alone(self):
        self.arm()
        self.assertEqual(self.matcher.recover(time.monotonic()), [])
        self.assertEqual(self.matcher.active, "dictate")

    def test_a_missed_modifier_key_up_does_not_wedge_the_chord(self):
        """Owner-reported 2026-10-29: one lost modifier key-up left the chord dead until the app restarted.

        A chord may only stay latched while its MAIN key is down. A modifier whose key-up never arrived stays
        "held" in the matcher, and requiring every key of the chord to be up kept that shortcut latched forever.
        """
        self.arm()
        self.assertEqual(self.kinds(self.feed("kbd", 32, self.UP)), ["release"])
        # The modifiers' key-ups never arrive (a dropped event — not a device removal, which `drop` handles).
        self.assertIn(125, self.matcher.held)
        self.assertIn(56, self.matcher.held)
        self.assertEqual(self.matcher.recover(time.monotonic()), [])
        self.assertNotIn("dictate", self.matcher._latched)
        events = []
        for code in (125, 56, 32):                  # a full press again: Meta is still "held" (a no-op), D is new
            events += self.feed("kbd", code, self.DOWN)
        self.assertEqual([(event.kind, event.name) for event in events], [("press", "dictate")])

    def test_a_duplicate_press_while_the_main_key_is_held_is_one_take(self):
        """The latch holds while the MAIN key is down: a second interface's press is not a second take."""
        self.arm()
        self.assertEqual(self.matcher._latched, {"dictate"})
        self.assertEqual(self.feed("kbd2", 32, self.DOWN), [])            # the same key through another interface
        self.assertEqual(self.kinds(self.feed("kbd", 32, self.UP)), [])   # still held on kbd2
        self.assertEqual(self.kinds(self.feed("kbd2", 32, self.UP)), ["release"])
        # The main key is up, so the latch is gone — the modifiers may still be held (a slow release) and the
        # chord must still fire again.
        self.assertEqual(self.matcher._latched, set())
        self.assertEqual(self.kinds(self.arm()), ["press"])

    def test_one_binding_at_a_time(self):
        events = self.arm(codes=(97, 100, 20))                            # Ctrl+Alt+T
        self.assertEqual([event.name for event in events], ["translate"])
        self.assertEqual(self.feed("kbd", 20, self.UP)[0].name, "translate")
        self.assertEqual(self.feed("kbd", 97, self.UP), [])
        self.assertEqual(self.feed("kbd", 100, self.UP), [])
        self.assertEqual([event.name for event in self.arm()], ["dictate"])

    def test_the_other_chord_fires_while_the_first_is_still_latched(self):
        """The latch is per chord: a slow modifier release from the dictate take must not eat translate."""
        self.assertEqual(self.kinds(self.arm()), ["press"])               # Meta+Alt+D fires
        self.assertEqual(self.kinds(self.feed("kbd", 32, self.UP)), ["release"])
        # Meta (125) and Alt (56) are still down. Dictate's latch went with its main key, and that is exactly what
        # lets the sibling chord fire with a modifier left over from the first take.
        self.assertEqual(self.matcher._latched, set())
        self.assertEqual(self.feed("kbd", 29, self.DOWN), [])             # + Ctrl
        fired = self.feed("kbd", 20, self.DOWN)                           # + T = Meta+Ctrl+Alt+T
        self.assertEqual([(event.kind, event.name) for event in fired], [("press", "translate")])
        # Translate's own main key is down: a duplicate press of it is not a second take.
        self.assertEqual(self.matcher._latched, {"translate"})
        self.assertEqual(self.feed("kbd", 20, self.DOWN), [])
        self.assertEqual(self.kinds(self.feed("kbd", 20, self.UP)), ["release"])
        for code in (125, 56, 29):
            self.assertEqual(self.feed("kbd", code, self.UP), [])
        self.assertEqual(self.matcher._latched, set())
        self.assertEqual(self.kinds(self.arm()), ["press"])

    def test_the_more_specific_chord_wins(self):
        matcher = evdev.ChordMatcher({"dictate": ("Meta", "D"), "translate": ("Ctrl", "Meta", "D")})
        events = []
        for code in (125, 29, 32):
            events += matcher.feed("kbd", evdev.EV_KEY, code, 1)
        self.assertEqual([event.name for event in events], ["translate"])

    def test_a_chord_needs_a_binding(self):
        with self.assertRaises(ValueError):
            evdev.ChordMatcher({})

    def test_other_event_types_are_ignored(self):
        self.assertEqual(self.feed("kbd", 32, self.DOWN), [])
        self.assertEqual(self.matcher.feed("kbd", 0x02, 32, 1), [])        # EV_REL
        self.assertEqual(self.matcher.feed("kbd", evdev.EV_SYN, 0, 0), [])  # SYN_REPORT


class FakeClock:
    """A clock the lone-key tests drive by hand (`ChordMatcher(clock=…)`)."""

    def __init__(self, now: float = 100.0):
        self.now = float(now)

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += float(seconds)


class LoneKeyMatcherTests(unittest.TestCase):
    """The single-key rules (#59 / L12): alone only · Hold = press/release · Press = tap/tap.

    No device, no thread: the matcher is fed the kernel's key codes, and the hold/tap windows are advanced
    with a fake clock (`recover()` is the tick that opens a hold, as the listener's loop calls it).
    """

    DEF, ALT, D, META = 97, 100, 32, 125                 # KEY_RIGHTCTRL, KEY_RIGHTALT, KEY_D, KEY_LEFTMETA
    BTN_LEFT, VOLUP, MUTE = 272, 115, 113                # a pointer button and two media keys reach us too (W1)

    def matcher(self, mode="hold", bindings=None):
        self.clock = FakeClock()
        return evdev.ChordMatcher(bindings or {"dictate": ("RightCtrl",),
                                              "translate": ("Ctrl", "Alt", "T")},
                                  mode=mode, clock=self.clock)

    @staticmethod
    def feed(matcher, code, value, device="kbd"):
        return matcher.feed(device, evdev.EV_KEY, code, value)

    def kinds(self, events):
        return [(event.kind, event.name, event.reason) for event in events]

    # -- Hold: down and alone → mic opens after 0.25 s → key-up ends the take ------------------
    def test_hold_opens_after_the_minimum_and_the_release_ends_it(self):
        matcher = self.matcher()
        self.assertEqual(self.feed(matcher, self.DEF, 1), [], "the mic must not open on the first press")
        self.clock.advance(0.10)
        self.assertEqual(matcher.recover(), [], "a combo could still start: nothing yet")
        self.assertIsNone(matcher.active)
        self.clock.advance(0.15)
        self.assertEqual(self.kinds(matcher.recover()), [("press", "dictate", "key")])
        self.assertEqual(matcher.active, "dictate")
        self.assertEqual(self.kinds(self.feed(matcher, self.DEF, 0)), [("release", "dictate", "key-up")])
        self.assertIsNone(matcher.active)

    def test_a_short_hold_sends_nothing(self):
        matcher = self.matcher()
        self.feed(matcher, self.DEF, 1)
        self.clock.advance(0.1)
        self.assertEqual(self.feed(matcher, self.DEF, 0), [])
        self.clock.advance(1.0)
        self.assertEqual(matcher.recover(), [])

    def test_a_combo_before_the_delay_never_opens_the_mic(self):
        """Right Ctrl + C: the take must never start — the owner's rule, and the Mac's 0.25 s delay."""
        matcher = self.matcher()
        self.feed(matcher, self.DEF, 1)
        self.clock.advance(0.05)
        self.assertEqual(self.feed(matcher, self.D, 1), [])
        self.clock.advance(0.30)
        self.assertEqual(matcher.recover(), [])
        self.assertIsNone(matcher.active)
        self.assertEqual(self.feed(matcher, self.D, 0), [])
        self.assertEqual(self.feed(matcher, self.DEF, 0), [], "a spoiled key must not fire on its release")

    def test_a_combo_after_the_mic_opened_drops_the_take(self):
        matcher = self.matcher()
        self.feed(matcher, self.DEF, 1)
        self.clock.advance(0.30)
        self.assertEqual(self.kinds(matcher.recover()), [("press", "dictate", "key")])
        self.assertEqual(self.kinds(self.feed(matcher, self.D, 1)), [("release", "dictate", "combo")])
        self.assertIsNone(matcher.active)
        self.assertEqual(self.feed(matcher, self.D, 0), [])
        self.assertEqual(self.feed(matcher, self.DEF, 0), [], "the combo was already reported")

    def test_autorepeat_is_ignored_and_a_repeat_never_spoils_the_hold(self):
        matcher = self.matcher()
        self.feed(matcher, self.DEF, 1)
        self.assertEqual(self.feed(matcher, self.DEF, 2), [])
        self.feed(matcher, self.D, 2)                       # a repeat of another key: not a combo
        self.clock.advance(0.30)
        self.assertEqual(self.kinds(matcher.recover()), [("press", "dictate", "key")])

    def test_a_second_interface_reporting_the_same_key_is_one_press(self):
        matcher = self.matcher()
        self.feed(matcher, self.DEF, 1, "event3")
        self.assertEqual(self.feed(matcher, self.DEF, 1, "event4"), [], "the duplicate")
        self.clock.advance(0.30)
        self.assertEqual(len(matcher.recover()), 1)
        self.assertEqual(self.feed(matcher, self.DEF, 0, "event3"), [])    # still held on event4
        self.assertEqual(len(self.feed(matcher, self.DEF, 0, "event4")), 1)

    def test_the_key_fires_again_on_the_next_hold(self):
        matcher = self.matcher()
        for expected in (1, 2):
            self.feed(matcher, self.DEF, 1)
            self.clock.advance(0.30)
            self.assertEqual(len(matcher.recover()), 1, expected)
            self.assertEqual(len(self.feed(matcher, self.DEF, 0)), 1, expected)

    def test_a_lone_key_pressed_with_another_key_held_never_arms(self):
        matcher = self.matcher()
        self.feed(matcher, self.D, 1)
        self.feed(matcher, self.DEF, 1)                     # not alone
        self.clock.advance(0.5)
        self.assertEqual(matcher.recover(), [])
        self.feed(matcher, self.D, 0)
        self.clock.advance(0.5)
        self.assertEqual(matcher.recover(), [], "it was not pressed on its own")

    def test_pending_timeout_counts_down_to_the_hold(self):
        matcher = self.matcher()
        self.assertEqual(matcher.pending_timeout(), float("inf"))
        self.feed(matcher, self.DEF, 1)
        self.assertAlmostEqual(matcher.pending_timeout(), evdev.LONE_HOLD_MIN, places=3)
        self.clock.advance(0.20)
        self.assertAlmostEqual(matcher.pending_timeout(), 0.05, places=3)
        self.clock.advance(0.10)
        self.assertEqual(matcher.pending_timeout(), 0.0)

    # -- Press: a clean tap is one event, whichever way the app uses it ------------------------
    def test_press_mode_a_tap_fires_once_on_the_release(self):
        matcher = self.matcher(mode="toggle")
        self.assertEqual(self.feed(matcher, self.DEF, 1), [])
        self.clock.advance(0.2)
        self.assertEqual(self.kinds(self.feed(matcher, self.DEF, 0)), [("press", "dictate", "tap")])
        self.assertIsNone(matcher.active)

    def test_press_mode_a_long_hold_is_not_a_tap(self):
        matcher = self.matcher(mode="toggle")
        self.feed(matcher, self.DEF, 1)
        self.clock.advance(0.8)
        self.assertEqual(self.feed(matcher, self.DEF, 0), [])

    def test_press_mode_a_combo_is_not_a_tap(self):
        matcher = self.matcher(mode="toggle")
        self.feed(matcher, self.DEF, 1)
        self.feed(matcher, self.D, 1)
        self.feed(matcher, self.D, 0)
        self.clock.advance(0.1)
        self.assertEqual(self.feed(matcher, self.DEF, 0), [])

    # -- the byte stream the kernel really sends ----------------------------------------------
    def test_a_device_that_vanishes_mid_hold_releases_the_take(self):
        matcher = self.matcher()
        self.feed(matcher, self.DEF, 1, "kbd")
        self.clock.advance(0.30)
        matcher.recover()
        events = matcher.drop("kbd")
        self.assertEqual(self.kinds(events), [("release", "dictate", "enod")])
        self.assertIsNone(matcher.active)
        self.assertIsNone(matcher._lone)

    def test_syn_dropped_forgets_the_held_key(self):
        matcher = self.matcher()
        self.feed(matcher, self.DEF, 1)
        self.assertEqual(matcher.feed("kbd", evdev.EV_SYN, evdev.SYN_DROPPED, 0), [])
        self.clock.advance(0.5)
        self.assertEqual(matcher.recover(), [])
        self.assertIsNone(matcher._lone)

    def test_the_sibling_chord_still_fires_while_the_lone_key_is_held(self):
        """Holding Right Ctrl and then pressing Ctrl+Alt+T: the lone key is spoiled, the chord fires."""
        matcher = self.matcher()
        self.feed(matcher, self.DEF, 1)
        self.clock.advance(0.30)
        matcher.recover()                                   # dictate is live
        # the first other key makes the lone key a combo member: the take is dropped at once
        self.assertEqual(self.kinds(self.feed(matcher, 29, 1)), [("release", "dictate", "combo")])
        self.feed(matcher, 56, 1)                           # Alt
        events = self.feed(matcher, 20, 1)                  # + T
        self.assertEqual(self.kinds(events), [("press", "translate", "chord")])
        self.assertEqual(len(self.feed(matcher, 20, 0)), 1)

    def test_a_chord_alone_is_untouched_by_the_lone_key_rules(self):
        matcher = self.matcher(bindings={"dictate": ("Meta", "Alt", "D")})
        for code in (self.META, 56, self.D):
            self.feed(matcher, code, 1)
        self.assertEqual(matcher.active, "dictate")
        self.assertEqual(len(self.feed(matcher, self.D, 0)), 1)

    # -- W1: only a key that can form a combo takes a lone take away ---------------------------
    def test_a_mouse_click_during_a_hold_take_does_not_drop_it(self):
        """A BTN_* press reaches us from the dongles that pass `is_keyboard`: it must not spoil the key.

        Before the fix every EV_KEY press was "another key", so clicking the mouse mid-take recorded nothing and
        said nothing (L12 review, W1).
        """
        matcher = self.matcher()
        self.feed(matcher, self.DEF, 1)
        self.clock.advance(0.30)
        self.assertEqual(self.kinds(matcher.recover()), [("press", "dictate", "key")])
        self.assertEqual(self.feed(matcher, self.BTN_LEFT, 1), [], "a mouse button is not another key")
        self.assertEqual(self.feed(matcher, self.BTN_LEFT, 0), [])
        self.assertEqual(self.kinds(self.feed(matcher, self.DEF, 0)),
                         [("release", "dictate", "key-up")])

    def test_a_media_key_during_a_hold_take_does_not_drop_it(self):
        for code in (self.VOLUP, self.MUTE, 226):                 # KEY_VOLUMEUP, KEY_MUTE, KEY_MEDIA
            with self.subTest(code=code):
                matcher = self.matcher()
                self.feed(matcher, self.DEF, 1)
                self.clock.advance(0.30)
                matcher.recover()
                self.assertEqual(self.feed(matcher, code, 1), [], evdev.code_name(code))
                self.assertEqual(self.kinds(self.feed(matcher, self.DEF, 0)),
                                 [("release", "dictate", "key-up")])

    def test_a_real_key_still_spoils_the_take(self):
        for code in (self.D, 63, 1):                    # a letter, F5, Escape
            with self.subTest(code=code):
                matcher = self.matcher()
                self.feed(matcher, self.DEF, 1)
                self.clock.advance(0.30)
                matcher.recover()
                self.assertEqual(self.kinds(self.feed(matcher, code, 1)),
                                 [("release", "dictate", "combo")], evdev.code_name(code))

    def test_a_mouse_button_already_held_does_not_stop_the_key_arming(self):
        """A drag with the mouse in hand must not block dictation: only combo-capable keys count as "alone"."""
        matcher = self.matcher()
        self.feed(matcher, self.BTN_LEFT, 1)
        self.feed(matcher, self.DEF, 1)
        self.clock.advance(0.30)
        self.assertEqual(self.kinds(matcher.recover()), [("press", "dictate", "key")])

    def test_a_media_key_the_owner_bound_in_a_chord_still_spoils(self):
        """The exclusion is about keys that can never be a shortcut: a bound media key is a real combo."""
        matcher = self.matcher(bindings={"dictate": ("RightCtrl",), "translate": ("Ctrl", "Mute")})
        self.feed(matcher, self.DEF, 1)
        self.clock.advance(0.30)
        matcher.recover()
        self.assertEqual(self.kinds(self.feed(matcher, self.MUTE, 1)),
                         [("release", "dictate", "combo"), ("press", "translate", "chord")],
                         "the bound key spoils the lone take and its own chord fires")

    # -- W2: a lost key-up must not keep the key dead -------------------------------------------
    def test_a_lost_key_up_heals_and_the_next_press_works(self):
        """No up ever arrives: after the longest take plus a margin the entry is released and forgotten."""
        matcher = self.matcher()
        self.feed(matcher, self.DEF, 1)
        self.clock.advance(0.30)
        self.assertEqual(self.kinds(matcher.recover()), [("press", "dictate", "key")])
        self.clock.advance(evdev.MAX_TAKE_SECONDS + evdev.LONE_HEAL_MARGIN + 1)
        self.assertEqual(self.kinds(matcher.recover()), [("release", "dictate", "missed-up")])
        self.assertIsNone(matcher._lone)
        self.assertNotIn(self.DEF, matcher.held)
        self.feed(matcher, self.DEF, 1)
        self.clock.advance(0.30)
        self.assertEqual(self.kinds(matcher.recover()), [("press", "dictate", "key")])

    def test_a_second_down_from_the_same_device_heals_at_once(self):
        """A device cannot send two downs for a key it still holds: the up was lost, so the press counts."""
        matcher = self.matcher()
        self.feed(matcher, self.DEF, 1, "kbd")
        self.clock.advance(0.30)
        matcher.recover()
        self.assertEqual(self.kinds(self.feed(matcher, self.DEF, 1, "kbd")),
                         [("release", "dictate", "missed-up")])
        self.clock.advance(0.30)
        self.assertEqual(self.kinds(matcher.recover()), [("press", "dictate", "key")])

    def test_a_key_up_on_one_interface_only_does_not_wedge_the_key(self):
        """Down on two interfaces, up on one: the take cannot end now, but the key must not stay dead.

        The refcount is what makes one physical press one press; when one node's up never comes the entry would
        otherwise stay "held" for ever (L12 review, W2).
        """
        matcher = self.matcher()
        self.feed(matcher, self.DEF, 1, "event3")
        self.feed(matcher, self.DEF, 1, "event4")
        self.clock.advance(0.30)
        self.assertEqual(len(matcher.recover()), 1)
        self.assertEqual(self.feed(matcher, self.DEF, 0, "event3"), [])   # event4 keeps it "held"
        self.clock.advance(evdev.MAX_TAKE_SECONDS + evdev.LONE_HEAL_MARGIN + 1)
        self.assertEqual(self.kinds(matcher.recover()), [("release", "dictate", "missed-up")])
        self.feed(matcher, self.DEF, 1, "event3")
        self.clock.advance(0.30)
        self.assertEqual(self.kinds(matcher.recover()), [("press", "dictate", "key")])

    def test_a_spoiled_key_with_no_take_is_forgotten_by_the_tick(self):
        """The spoiled state only had the release to clear it: lose that and the key needs the tick."""
        matcher = self.matcher()
        self.feed(matcher, self.DEF, 1, "event3")
        self.feed(matcher, self.DEF, 1, "event4")
        self.feed(matcher, self.D, 1)                   # a combo before the hold opened: no take
        self.feed(matcher, self.D, 0)
        self.assertEqual(self.feed(matcher, self.DEF, 0, "event3"), [])
        self.clock.advance(0.30)
        self.assertEqual(matcher.recover(), [])
        self.assertIsNone(matcher._lone, "a spoiled entry with no take must not stay armed")
        self.feed(matcher, self.DEF, 1, "event3")
        self.clock.advance(0.30)
        self.assertEqual(self.kinds(matcher.recover()), [("press", "dictate", "key")])


class FakeInputs:
    """Patch `dictate_evdev`'s four seams with real pipes, so the listener's select loop is real.

    Nothing here opens `/dev/input`: `_glob` lists made-up paths, `_open` returns a pipe's read end and
    `_ioctl` answers the capability bits a keyboard would.
    """

    def __init__(self, count: int = 1, deny: bool = False):
        self.paths = [f"/nowhere/input/event{index}" for index in range(count)]
        self.pipes = {}
        self.opens = []
        self.ioctls = []
        self.globs = []
        self.deny = deny
        self.read_error = None          # an errno for _read to raise instead of reading
        self.saved = None
        for path in self.paths:
            self.pipes[path] = os.pipe()
            os.set_blocking(self.pipes[path][0], False)

    # -- seams -------------------------------------------------------------------
    def open(self, path, flags):
        self.opens.append((path, flags))
        if self.deny:
            raise PermissionError(13, "Permission denied", path)
        read_fd, _write_fd = self.pipes[path]
        return os.dup(read_fd)                      # a fresh fd per open, like the kernel

    def ioctl(self, fd, request, buffer):
        self.ioctls.append((fd, request))
        if request == evdev.EVIOCGNAME:
            buffer[:8] = b"Fake KB\0"
        elif request == evdev.eviocgbit(0, evdev._EV_BIT_LEN):
            buffer[evdev.EV_KEY >> 3] |= 1 << (evdev.EV_KEY & 7)
        elif request == evdev.eviocgbit(evdev.EV_KEY, evdev._KEY_BIT_LEN):
            for code in (30, 44, 28):               # KEY_A, KEY_Z, KEY_ENTER
                buffer[code >> 3] |= 1 << (code & 7)
        elif request == evdev.EVIOCGVERSION:
            buffer[:4] = (1 << 16).to_bytes(4, "little")
        return buffer

    def read(self, fd, size):
        if self.read_error is not None:
            raise OSError(self.read_error, os.strerror(self.read_error))
        return os.read(fd, size)

    def glob(self, pattern):
        self.globs.append(pattern)
        return list(self.paths)

    # -- lifecycle ---------------------------------------------------------------
    def install(self, test):
        self.saved = (evdev._open, evdev._ioctl, evdev._read, evdev._glob)
        evdev._open, evdev._ioctl, evdev._read, evdev._glob = (
            self.open, self.ioctl, self.read, self.glob)
        test.addCleanup(self.restore)

    def restore(self):
        (evdev._open, evdev._ioctl, evdev._read, evdev._glob) = self.saved
        for read_fd, write_fd in self.pipes.values():
            for fd in (read_fd, write_fd):
                try:
                    os.close(fd)
                except OSError:
                    pass

    # -- driving -----------------------------------------------------------------
    def write(self, type_, code, value, path=None):
        os.write(self.pipes[path or self.paths[0]][1],
                 struct.pack(evdev.EVENT_FORMAT, 0, 0, type_, code, value))

    def key(self, code, value, path=None):
        self.write(evdev.EV_KEY, code, value, path)

    def add_path(self, path: str):
        self.pipes[path] = os.pipe()
        os.set_blocking(self.pipes[path][0], False)
        self.paths.append(path)
        return path

    def drop_path(self, path: str):
        self.paths.remove(path)

    def grabbed(self):
        return [request for _fd, request in self.ioctls if request == evdev.EVIOCGRAB]


def eventually(predicate, timeout: float = 3.0, interval: float = 0.02) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return bool(predicate())


class EvdevListenerTests(unittest.TestCase):
    """The thread, the real select loop, partial reads, hotplug and a stop that always returns."""

    def make(self, bindings=None, inputs=None, **kwargs):
        fake = inputs if inputs is not None else FakeInputs()
        fake.install(self)
        events, logs = [], []
        listener = evdev.EvdevListener(bindings or {"dictate": ("Meta", "Alt", "D")},
                                       sink=events.extend, logger=logs.append,
                                       tick=0.05, rescan=0.1, **kwargs)
        self.addCleanup(listener.stop)
        return fake, listener, events, logs

    def test_the_chord_starts_and_stops_a_take(self):
        fake, listener, events, logs = self.make()
        self.assertEqual(listener.start(), 1)
        fake.key(125, 1)
        fake.key(56, 1)
        fake.key(32, 1)
        self.assertTrue(eventually(lambda: [event.kind for event in events] == ["press"]), logs)
        fake.key(32, 0)
        self.assertTrue(eventually(lambda: [event.kind for event in events] == ["press", "release"]),
                        logs)
        self.assertIn("hold: listening on", logs[0])

    def test_a_lone_key_hold_opens_and_closes_through_the_real_loop(self):
        """The select loop must wake at the 0.25 s deadline itself, not at the 0.5 s recover tick."""
        fake, listener, events, logs = self.make(bindings={"dictate": ("RightCtrl",)}, mode="hold")
        self.assertEqual(listener.matcher.mode, "hold")
        listener.start()
        fake.key(97, 1)
        self.assertTrue(eventually(lambda: [event.reason for event in events] == ["key"]), logs)
        fake.key(97, 0)
        self.assertTrue(eventually(lambda: len(events) == 2), logs)
        self.assertEqual([(event.kind, event.reason) for event in events],
                         [("press", "key"), ("release", "key-up")])

    def test_a_lone_key_tap_in_press_mode_is_one_tap_event(self):
        fake, listener, events, logs = self.make(bindings={"dictate": ("RightAlt",)}, mode="toggle")
        listener.start()
        fake.key(100, 1)
        time.sleep(0.05)
        fake.key(100, 0)
        self.assertTrue(eventually(
            lambda: [(event.kind, event.reason) for event in events] == [("press", "tap")]), logs)

    def test_an_event_split_across_two_reads_is_put_back_together(self):
        fake, listener, events, logs = self.make()
        listener.start()
        payload = struct.pack(evdev.EVENT_FORMAT, 0, 0, evdev.EV_KEY, 32, 1)
        fake.key(125, 1)
        fake.key(56, 1)
        os.write(fake.pipes[fake.paths[0]][1], payload[:7])
        time.sleep(0.15)
        self.assertEqual(events, [], "half an event must not be read as one")
        os.write(fake.pipes[fake.paths[0]][1], payload[7:])
        self.assertTrue(eventually(lambda: [event.kind for event in events] == ["press"]), logs)

    def test_hotplug_adds_and_drops_a_device(self):
        fake, listener, events, logs = self.make()
        listener.start()
        self.assertEqual(listener.device_count, 1)
        fake.add_path("/nowhere/input/event9")
        self.assertTrue(eventually(lambda: listener.device_count == 2), logs)
        fake.key(125, 1, path="/nowhere/input/event9")
        fake.key(56, 1, path="/nowhere/input/event9")
        fake.key(32, 1, path="/nowhere/input/event9")
        self.assertTrue(eventually(lambda: [event.kind for event in events] == ["press"]), logs)
        fake.drop_path("/nowhere/input/event9")
        self.assertTrue(eventually(lambda: listener.device_count == 1), logs)
        self.assertTrue(eventually(lambda: [event.kind for event in events] == ["press", "release"]),
                        logs)
        self.assertEqual(events[-1].reason, "enod")

    def test_a_device_error_releases_the_chord(self):
        fake, listener, events, logs = self.make()
        listener.start()
        fake.key(125, 1)
        fake.key(56, 1)
        fake.key(32, 1)
        self.assertTrue(eventually(lambda: len(events) == 1), logs)
        fake.read_error = 19                                     # ENODEV
        fake.key(0, 1)                                           # the HUP a removed device gives
        self.assertTrue(eventually(lambda: len(events) == 2), logs)
        self.assertEqual((events[-1].kind, events[-1].reason), ("release", "enod"))

    def test_stop_returns_at_once(self):
        fake, listener, events, logs = self.make()
        listener.start()
        self.assertTrue(listener.running)
        started = time.monotonic()
        listener.stop()
        self.assertLess(time.monotonic() - started, 1.0)
        self.assertFalse(listener.running)
        self.assertEqual(listener.device_count, 0)

    def test_stop_before_start_is_harmless(self):
        _fake, listener, _events, _logs = self.make()
        listener.stop()
        listener.stop()
        self.assertFalse(listener.running)

    def test_no_grab_and_only_read_only_opens(self):
        fake, listener, _events, _logs = self.make()
        listener.start()
        fake.key(125, 1)
        time.sleep(0.1)
        listener.stop()
        self.assertEqual(fake.grabbed(), [], "EVIOCGRAB would take the keys from the focused app")
        self.assertTrue(fake.opens)
        for path, flags in fake.opens:
            self.assertEqual(flags & (os.O_WRONLY | os.O_RDWR), 0, (path, flags))
            self.assertTrue(flags & os.O_NONBLOCK, (path, flags))
            self.assertTrue(flags & os.O_CLOEXEC, (path, flags))
        self.assertTrue(all(not path.startswith("/dev/input") for path in [p for p, _f in fake.opens]))
        self.assertNotIn(evdev.EVIOCGRAB, [request for _fd, request in fake.ioctls])

    def test_no_keyboard_is_an_explicit_error(self):
        fake = FakeInputs(count=0)
        fake.install(self)
        listener = evdev.EvdevListener({"dictate": ("Meta", "Alt", "D")}, sink=lambda _e: None)
        with self.assertRaises(evdev.EvdevError) as caught:
            listener.start()
        self.assertEqual(caught.exception.kind, "failed")
        self.assertIn("no keyboard", str(caught.exception))

    def test_no_permission_is_its_own_error(self):
        fake = FakeInputs(count=1, deny=True)
        fake.install(self)
        listener = evdev.EvdevListener({"dictate": ("Meta", "Alt", "D")}, sink=lambda _e: None)
        with self.assertRaises(evdev.EvdevError) as caught:
            listener.start()
        self.assertEqual(caught.exception.kind, "no-permission")
        self.assertIn("input group", str(caught.exception))

    def test_a_failing_sink_is_logged_and_the_listener_keeps_going(self):
        fake, listener, _events, logs = self.make()

        def broken(_events):
            raise RuntimeError("boom")

        listener.sink = broken
        listener.start()
        fake.key(125, 1)
        fake.key(56, 1)
        fake.key(32, 1)
        self.assertTrue(eventually(lambda: any("the event sink failed" in line for line in logs)),
                        logs)
        self.assertTrue(listener.running)


class ShortcutStateFileTests(SandboxCase):
    """`shortcuts.json` and `listener.json`: 0600, atomic, and never a reason to crash."""

    def test_absent_shortcuts_json_means_toggle(self):
        state = core.read_shortcuts_state()
        self.assertEqual(state["mode"], "toggle")
        self.assertEqual(state["chords"], {})

    def test_a_written_file_round_trips(self):
        path = core.shortcuts_state_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"mode": "hold", "requested": "hold",
                       "chords": {"dictate": "Meta+Alt+D", "translate": "Meta+Alt+T"},
                       "hold_available": True, "written_at": 12.5}, handle)
        state = core.read_shortcuts_state()
        self.assertEqual(state["mode"], "hold")
        self.assertTrue(state["hold_available"])
        self.assertEqual(state["chords"], {"dictate": "Meta+Alt+D", "translate": "Meta+Alt+T"})
        self.assertEqual(state["written_at"], 12.5)

    def test_a_broken_file_never_takes_the_shortcut_away(self):
        path = core.shortcuts_state_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        for raw in ("", "{", "[]", '{"mode": "HOLD"', '{"mode": "weird", "chords": {"d": 1}}'):
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(raw)
            state = core.read_shortcuts_state()
            self.assertEqual(state["mode"], "toggle", raw)
            self.assertEqual(state["chords"], {}, raw)

    def test_requested_defaults_to_the_mode(self):
        path = core.shortcuts_state_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"mode": "hold"}, handle)
        self.assertEqual(core.read_shortcuts_state()["requested"], "hold")

    def test_listener_json_is_private_atomic_and_complete(self):
        path = core.write_listener_state({"state": "ready", "devices": 3, "reason": "",
                                          "pid": os.getpid(), "at": 7.0})
        self.assertEqual(path, core.listener_state_path())
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        self.assertEqual(data, {"state": "ready", "devices": 3, "reason": "", "pid": os.getpid(),
                                "at": 7.0})
        core.write_listener_state({"state": "off", "reason": "  toggle\n mode  "})
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        self.assertEqual((data["state"], data["reason"]), ("off", "toggle mode"))
        self.assertGreater(data["at"], 0)
        leftovers = [name for name in os.listdir(os.path.dirname(path)) if name.endswith(".tmp")]
        self.assertEqual(leftovers, [])

    def test_an_unknown_listener_state_is_refused(self):
        with self.assertRaises(ValueError):
            core.write_listener_state({"state": "almost"})

    # -- single keys (#59 / L12) -------------------------------------------------
    def write_state(self, data) -> str:
        path = core.shortcuts_state_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(data, handle)
        return path

    def test_a_single_key_in_the_chord_slot_is_the_shortcut(self):
        """The Mac's storage spelling: `chords.dictate = "RightMeta"` is a single key on Linux now, not the default."""
        self.write_state({"mode": "hold", "chords": {"dictate": "RightMeta",
                                                    "translate": "Ctrl+Alt+T"}})
        state = core.read_shortcuts_state()
        self.assertEqual(state["chords"], {"dictate": "RightMeta", "translate": "Ctrl+Alt+T"})
        self.assertEqual(state["single_keys"], {"dictate": "RightMeta"})

    def test_this_apps_single_key_outlives_an_installer_rewrite(self):
        path = self.write_state({"mode": "hold", "requested": "hold",
                                 "chords": {"dictate": "Meta+Alt+D", "translate": "Meta+Alt+T"},
                                 "hold_available": True, "written_at": 1})
        core.write_single_keys({"dictate": "RightCtrl"})
        # The installer's next Enable/set_shortcuts rewrites the keys it owns and keeps every other top-level one
        # (merge_state_extras): the choice must survive that, so it lives in `single_keys`, not in `chords`.
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        self.assertEqual(data["single_keys"], {"dictate": "RightCtrl"})
        self.assertEqual(data["mode"], "hold")
        self.assertEqual(data["written_at"], 1)
        self.assertEqual(core.read_shortcuts_state()["chords"]["dictate"], "RightCtrl")

    def test_write_single_keys_is_private_atomic_and_keeps_every_other_key(self):
        path = self.write_state({"mode": "toggle", "chords": {"dictate": "Meta+Alt+D",
                                                              "translate": "Meta+Alt+T"},
                                 "writer": "mac-app"})
        core.write_single_keys({"dictate": "RightAlt", "translate": ""})
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        self.assertEqual(data["single_keys"], {"dictate": "RightAlt"})
        self.assertEqual(data["writer"], "mac-app")
        self.assertEqual(data["chords"], {"dictate": "Meta+Alt+D", "translate": "Meta+Alt+T"})
        self.assertEqual(len(open(path, encoding="utf-8").read().splitlines()), 1)
        self.assertEqual([name for name in os.listdir(os.path.dirname(path))
                          if name.endswith(".tmp")], [])

    def test_write_single_keys_refuses_a_file_it_cannot_read(self):
        path = core.shortcuts_state_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write('{"mode": "hold", "chords": {')
        with self.assertRaises(ValueError):
            core.write_single_keys({"dictate": "RightCtrl"})
        with open(path, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), '{"mode": "hold", "chords": {',
                             "the installer's file must never be overwritten blind")

    def test_clearing_a_single_key_puts_the_mac_written_chord_slot_back(self):
        self.write_state({"mode": "hold", "chords": {"dictate": "RightCtrl",
                                                    "translate": "Meta+Alt+T"}})
        core.write_single_keys({})
        state = core.read_shortcuts_state()
        self.assertEqual(state["chords"]["dictate"], core.DEFAULT_SHORTCUTS["dictate"])
        self.assertEqual(state["single_keys"], {})

    def test_the_same_key_on_both_actions_falls_back_to_the_translate_default(self):
        self.write_state({"chords": {"dictate": "RightCtrl", "translate": "rightctrl"}})
        state = core.read_shortcuts_state()
        self.assertEqual(state["chords"], {"dictate": "RightCtrl",
                                           "translate": core.DEFAULT_SHORTCUTS["translate"]})
        self.assertEqual(state["single_keys"], {"dictate": "RightCtrl"})

    def test_fn_from_another_writer_is_refused_and_the_chord_stands(self):
        core._LOGGED_ONCE.clear()
        self.write_state({"chords": {"dictate": "Meta+Alt+D", "translate": "Meta+Alt+T"},
                          "single_keys": {"dictate": "Fn"}})
        state = core.read_shortcuts_state()
        self.assertEqual(state["chords"]["dictate"], "Meta+Alt+D")
        self.assertEqual(state["single_keys"], {})
        with open(core.log_path(), encoding="utf-8") as handle:
            self.assertIn("the dictate single key Fn is refused", handle.read())

    def test_right_super_from_a_mac_file_is_honoured_and_says_what_it_costs(self):
        """S1: the Mac writes `RightMeta`; Linux honours it but must not stay silent about the launcher."""
        core._LOGGED_ONCE.clear()
        self.write_state({"mode": "hold", "chords": {"dictate": "RightMeta",
                                                    "translate": "Ctrl+Alt+T"}})
        for _ in range(3):                              # read from a 2 s poll: one line, not a flood
            state = core.read_shortcuts_state()
        self.assertEqual(state["chords"]["dictate"], "RightMeta")
        with open(core.log_path(), encoding="utf-8") as handle:
            log = handle.read()
        self.assertEqual(log.count("shortcuts: the dictate single key is"), 1, log)
        self.assertIn("Plasma Application Launcher", log)
        self.assertNotIn("refused", log)

    def test_file_chords_reads_the_raw_chords_not_the_merged_state(self):
        """W3: the Settings row needs the file's own `chords`, or a single key makes it lie."""
        self.write_state({"mode": "hold", "chords": {"dictate": "Ctrl+Shift+F9",
                                                    "translate": "Meta+Alt+T"},
                          "single_keys": {"dictate": "RightCtrl"}})
        self.assertEqual(core.file_chords()["dictate"], "Ctrl+Shift+F9")
        self.assertEqual(core.read_shortcuts_state()["chords"]["dictate"], "RightCtrl")
        self.write_state({"mode": "hold", "chords": {"dictate": None, "translate": 7}})
        self.assertEqual(core.file_chords(), {}, "only written strings count")

    def test_file_chords_survives_a_missing_or_broken_file(self):
        self.assertEqual(core.file_chords(), {})
        core._LOGGED_ONCE.clear()
        path = core.shortcuts_state_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write('{"chords": [')
        self.assertEqual(core.file_chords(), {})

    def test_post_dictate_action_talks_to_the_app(self):
        fake = core.FakeApp()
        fake.start()
        self.addCleanup(fake.stop)
        config = self.make_config(fake.url, password="s3cret")
        self.assertTrue(core.post_dictate_action({"state": "ready", "devices": 2}, config))
        request = fake.requests[-1]
        self.assertEqual(request["path"], core.DICTATE_ACTION_PATH)
        self.assertEqual(request["headers"]["authorization"], "Bearer s3cret")
        self.assertEqual(json.loads(request["body"]), {"state": "ready", "devices": 2})
        fake.code = 503
        self.assertFalse(core.post_dictate_action({"state": "ready"}, config))

    def test_post_dictate_action_survives_an_unreachable_app(self):
        config = self.make_config(core.closed_port_url())
        self.assertFalse(core.post_dictate_action({"state": "ready"}, config))


class FakeEvdevListener:
    """The listener's surface as the app uses it (no thread, no device)."""

    instances = []

    def __init__(self, bindings, sink, logger=None, **kwargs):
        self.bindings = bindings
        self.sink = sink
        self.logger = logger
        self.mode = kwargs.get("mode")
        self.take_limit = kwargs.get("take_limit")
        self.started = 0
        self.stopped = 0
        FakeEvdevListener.instances.append(self)

    def start(self):
        if FakeEvdevListener.fail is not None:
            raise FakeEvdevListener.fail
        self.started += 1
        return 2

    def stop(self):
        self.stopped += 1


FakeEvdevListener.fail = None


class FakeEvdevModule:
    """`dictate_evdev` as the app imports it — the real exception class, a recording listener."""

    EvdevError = evdev.EvdevError
    EvdevListener = FakeEvdevListener


class HoldAppTests(unittest.TestCase):
    """The app's hold-to-talk wiring, driven on a real DictateApp with a fake listener."""

    @classmethod
    def setUpClass(cls):
        try:
            import gi                                    # noqa: F401
        except ImportError:
            raise unittest.SkipTest("PyGObject is not installed — the app module needs GTK3")
        cls.app = app_module()

    def setUp(self):
        self._sandbox = core.sandbox()
        self.box = self._sandbox.__enter__()
        FakeEvdevListener.instances = []
        FakeEvdevListener.fail = None

    def tearDown(self):
        FakeEvdevListener.fail = None
        self._sandbox.__exit__(None, None, None)

    def make_app(self):
        instance = self.app.DictateApp([])
        instance.config = core.Config(app_url="http://127.0.0.1:8010", exists=True)
        instance.config.save()
        instance.no_pill = True
        instance._evdev_module = FakeEvdevModule()
        instance.started, instance.stopped, instance.notified = [], 0, []
        instance.cancelled = 0
        instance._notify = lambda body, *_a, **_k: instance.notified.append(body)

        def start_take(mode="dictate"):
            instance.started.append(mode)
            instance.last_mode = "translate" if mode == "translate" else "dictate"
            instance.state = "listening"

        def stop_take(limit=False):
            instance.stopped += 1
            instance.state = "transcribing"

        def cancel_take():
            instance.cancelled += 1
            instance.state = "idle"
            instance._hold = ""

        instance.start_take = start_take
        instance.stop_take = stop_take
        instance.cancel_take = cancel_take
        return instance

    def write_shortcuts(self, mode="hold", dictate="Meta+Alt+D", translate="Meta+Alt+T",
                        hold_available=True, single_keys=None):
        path = core.shortcuts_state_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        payload = {"mode": mode, "requested": mode, "hold_available": hold_available,
                   "written_at": time.time(), "chords": {}}
        if dictate:
            payload["chords"]["dictate"] = dictate
        if translate:
            payload["chords"]["translate"] = translate
        if single_keys:
            payload["single_keys"] = dict(single_keys)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(payload, handle)
        return path


    def listener_state(self):
        with open(core.listener_state_path(), encoding="utf-8") as handle:
            return json.load(handle)

    def event(self, kind, name="dictate"):
        return evdev.Event(kind, name, "test")

    # -- a finished take must not lock the next press -----------------------------
    def test_a_press_after_a_finished_take_starts_a_new_take(self):
        """Owner-reported 2026-10-29: one take, then every press logged 'arrived while done-pasted; ignored'.

        A finished result keeps its state for the pill's dwell. Only a LIVE take may block a press — exactly what
        the KDE `--toggle` path already did — and the old result state must settle to `idle` first.
        """
        for outcome in ("done-pasted", "done-typed", "done-copied", "paste-denied", "nothing-heard",
                        "app-unreachable", "busy", "config-error"):
            with self.subTest(outcome=outcome):
                FakeEvdevListener.instances = []
                app = self.make_app()
                self.write_shortcuts()
                app._watch_shortcuts()
                app._listener_events([self.event("press")])
                self.assertEqual(app.started, ["dictate"])
                app._listener_events([self.event("release")])
                self.assertEqual(app.stopped, 1)
                app.state = outcome                      # what a finished take leaves behind
                seen = []
                inner = app.start_take
                app.start_take = lambda mode="dictate": (seen.append(app.state), inner(mode))[1]
                app._listener_events([self.event("press")])
                self.assertEqual(app.started, ["dictate", "dictate"], outcome)
                self.assertEqual(seen, ["idle"], "the result state must settle before the take starts")
                app._cleanup_runtime()

    def test_a_live_take_still_blocks_a_press(self):
        """The mirror rule must not turn a press during a take into a second take."""
        app = self.make_app()
        self.write_shortcuts()
        app._watch_shortcuts()
        app._listener_events([self.event("press")])
        app.state = "listening"
        app._listener_events([self.event("press")])
        self.assertEqual(app.started, ["dictate"])
        app.state = "transcribing"
        app._listener_events([self.event("press")])
        self.assertEqual(app.started, ["dictate"])
        app._cleanup_runtime()

    def test_a_result_with_no_window_settles_at_once(self):
        """`--no-pill`: there is no dwell to show, so the state must not stay `done-typed` (the same defect)."""
        app = self.make_app()
        app._apply_result(core.Result("done-typed", text="hello"))
        self.assertEqual(app.state, "idle")
        self.assertEqual(app.last_text, "hello")

    def test_hiding_the_pill_settles_a_finished_take_to_idle(self):
        """The dwell is over: the tray and the pill agree that the app is at rest again."""
        app = self.make_app()
        app.state = "done-pasted"
        app._hide_at = 123.0
        app._hide_total = 5.0
        app.hide_pill()
        self.assertEqual(app.state, "idle")
        self.assertEqual(app._hide_at, 0.0)
        self.assertEqual(app._hide_total, 0.0)

    def test_collapsing_to_the_bubble_settles_a_finished_take_to_idle(self):
        app = self.make_app()                            # no_pill: nothing to draw, the state still settles
        app.state = "done-copied"
        app.collapse_pill()
        self.assertEqual(app.state, "idle")

    # -- a chord change reaches the running listener ------------------------------
    def test_a_chord_change_restarts_the_running_listener(self):
        """The installer rewrites shortcuts.json: the running listener must be rebuilt from the new chords."""
        app = self.make_app()
        self.write_shortcuts(dictate="Meta+Alt+D", translate="Meta+Alt+T")
        app._watch_shortcuts()
        self.assertEqual(len(FakeEvdevListener.instances), 1)
        first = FakeEvdevListener.instances[0]
        app.state = "done-pasted"                        # the state the owner was stuck in when they edited
        self.write_shortcuts(dictate="Meta+Ctrl+D", translate="Meta+Alt+T")
        os.utime(core.shortcuts_state_path(), (time.time() + 5, time.time() + 5))
        app._watch_shortcuts()
        self.assertEqual(first.stopped, 1, "the old listener kept the old chords")
        self.assertEqual(len(FakeEvdevListener.instances), 2)
        second = FakeEvdevListener.instances[1]
        self.assertEqual(second.bindings["dictate"], ("Meta", "Ctrl", "D"))
        self.assertEqual(second.bindings["translate"], ("Meta", "Alt", "T"))
        # On the rebuilt listener the OLD chord does nothing and the new one fires.
        stale = evdev.ChordMatcher(second.bindings)
        for code in (125, 56, 32):                       # Meta+Alt+D
            self.assertEqual(stale.feed("kbd", evdev.EV_KEY, code, 1), [],
                             "the old chord must not fire on the new listener")
        fresh = evdev.ChordMatcher(second.bindings)
        fired = []
        for code in (125, 29, 32):                       # Meta+Ctrl+D
            fired += fresh.feed("kbd", evdev.EV_KEY, code, 1)
        self.assertEqual([(event.kind, event.name) for event in fired], [("press", "dictate")])
        # ... and the app itself takes the next press again (the edit is not a restart-only change).
        app._listener_events([self.event("press")])
        self.assertEqual(app.started, ["dictate"])
        app._cleanup_runtime()

    # -- the mode ----------------------------------------------------------------
    def test_first_actions_starts_the_listener_and_the_watch(self):
        app = self.make_app()
        self.write_shortcuts()
        app.show_idle_bubble = lambda: False
        app._paste_open_async = lambda *_a, **_k: False
        app._first_actions()
        self.assertEqual(len(FakeEvdevListener.instances), 1)
        self.assertIsNotNone(app._shortcuts_source)
        app._cleanup_runtime()
        self.assertEqual(FakeEvdevListener.instances[0].stopped, 1)
        self.assertIsNone(app._shortcuts_source)

    def test_first_actions_in_toggle_mode_starts_nothing(self):
        app = self.make_app()
        self.write_shortcuts(mode="toggle")
        app.show_idle_bubble = lambda: False
        app._paste_open_async = lambda *_a, **_k: False
        app._first_actions()
        self.assertEqual(FakeEvdevListener.instances, [])
        app._cleanup_runtime()

    def test_toggle_mode_never_starts_the_listener(self):
        app = self.make_app()
        self.write_shortcuts(mode="toggle")
        app._watch_shortcuts()
        self.assertEqual(FakeEvdevListener.instances, [])
        self.assertEqual(self.listener_state()["state"], "off")

    def test_hold_mode_starts_the_listener_with_both_chords(self):
        app = self.make_app()
        self.write_shortcuts()
        app._watch_shortcuts()
        self.assertEqual(len(FakeEvdevListener.instances), 1)
        listener = FakeEvdevListener.instances[0]
        self.assertEqual(listener.started, 1)
        self.assertEqual(listener.bindings, {"dictate": ("Meta", "Alt", "D"),
                                             "translate": ("Meta", "Alt", "T"), **hold_extras()})
        state = self.listener_state()
        self.assertEqual((state["state"], state["devices"], state["pid"]),
                         ("ready", 2, os.getpid()))

    # -- single keys (#59 / L12) -------------------------------------------------
    def test_press_mode_starts_the_listener_for_a_single_key_only(self):
        """#62c: KDE cannot bind a lone modifier, so a single key needs the listener in BOTH modes — and the
        key combinations still belong to KDE's hidden entries, so they must not be bound here as well."""
        app = self.make_app()
        self.write_shortcuts(mode="toggle", single_keys={"dictate": "RightCtrl"})
        app._watch_shortcuts()
        self.assertEqual(len(FakeEvdevListener.instances), 1)
        listener = FakeEvdevListener.instances[0]
        self.assertEqual(listener.mode, "toggle")
        self.assertEqual(listener.bindings, {"dictate": ("RightCtrl",)})
        self.assertEqual(self.listener_state()["state"], "ready")

    def test_hold_mode_binds_the_single_key_and_the_other_chord(self):
        app = self.make_app()
        self.write_shortcuts(single_keys={"dictate": "RightAlt"})
        app._watch_shortcuts()
        listener = FakeEvdevListener.instances[0]
        self.assertEqual(listener.mode, "hold")
        self.assertEqual(listener.bindings, {"dictate": ("RightAlt",),
                                             "translate": ("Meta", "Alt", "T"), **hold_extras()})

    def test_the_choice_survives_an_installer_rewrite_of_the_chords(self):
        """`single_keys` is a top-level key the installer keeps: an Enable that rewrites `chords` must not
        switch the owner back to the combination behind their back."""
        app = self.make_app()
        self.write_shortcuts(dictate="Meta+Alt+D", translate="Meta+Alt+T")
        core.write_single_keys({"dictate": "RightCtrl"})
        path = core.shortcuts_state_path()
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)                     # the installer's merge: its keys, then everything else
        data["chords"] = {"dictate": "Meta+Alt+D", "translate": "Meta+Alt+T"}
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(data, handle)
        app._watch_shortcuts()
        self.assertEqual(FakeEvdevListener.instances[0].bindings["dictate"], ("RightCtrl",))

    def test_a_press_mode_tap_starts_and_the_next_tap_stops(self):
        app = self.make_app()
        self.write_shortcuts(mode="toggle", single_keys={"dictate": "RightCtrl"})
        app._watch_shortcuts()
        tap = evdev.Event("press", "dictate", "tap")
        app._listener_events([tap])
        self.assertEqual(app.started, ["dictate"])
        self.assertEqual(app._hold, "listener")
        app._listener_events([tap])                       # the second tap ends the take it started
        self.assertEqual((app.stopped, app._hold), (1, ""))

    def test_a_tap_while_something_else_is_live_is_ignored(self):
        app = self.make_app()
        app.state = "transcribing"
        app._listener_events([evdev.Event("press", "dictate", "tap")])
        self.assertEqual(app.started, [])

    def test_a_combo_drops_the_take_without_transcribing(self):
        """Right Ctrl + C after the mic opened: the take is cancelled, not transcribed (`combo`, #59)."""
        app = self.make_app()
        self.write_shortcuts(single_keys={"dictate": "RightCtrl"})
        app._watch_shortcuts()
        app._listener_events([evdev.Event("press", "dictate", "key")])
        self.assertEqual(app.started, ["dictate"])
        app._listener_events([evdev.Event("release", "dictate", "combo")])
        self.assertEqual((app.cancelled, app.stopped, app._hold), (1, 0, ""))

    def test_a_dropped_take_says_so_once(self):
        """W1: a combo used to drop a live take silently, which reads as the app having died mid-take."""
        app = self.make_app()
        self.write_shortcuts(single_keys={"dictate": "RightCtrl"})
        app._watch_shortcuts()
        app._listener_events([evdev.Event("press", "dictate", "key")])
        app._listener_events([evdev.Event("release", "dictate", "combo")])
        self.assertEqual(app.notified, ["Take dropped — another key was pressed"])
        log = open(core.log_path(), encoding="utf-8").read()
        self.assertIn("another key joined the dictate single key — the take was dropped", log)

    def test_the_other_actions_tap_does_not_stop_a_live_take(self):
        """S2: in Press mode a tap of the other action's key is not "tap again" for the live take."""
        app = self.make_app()
        self.write_shortcuts(mode="toggle",
                             single_keys={"dictate": "RightCtrl", "translate": "RightAlt"})
        app._watch_shortcuts()
        app._listener_events([evdev.Event("press", "dictate", "tap")])
        self.assertEqual((app.started, app.state, app._hold), (["dictate"], "listening", "listener"))
        app._listener_events([evdev.Event("press", "translate", "tap")])
        self.assertEqual((app.stopped, app.state, app._hold), (0, "listening", "listener"))
        app._listener_events([evdev.Event("press", "dictate", "tap")])   # its own key: stop
        self.assertEqual((app.stopped, app._hold), (1, ""))

    def test_the_listener_is_told_the_take_limit(self):
        """W2: the heal window is the app's own MAX_SECONDS plus the module's margin, not a guess."""
        app = self.make_app()
        app.config = core.Config(app_url="http://127.0.0.1:8010", max_seconds=45, exists=True)
        self.write_shortcuts()
        app._watch_shortcuts()
        self.assertEqual(FakeEvdevListener.instances[0].take_limit, 45)
        matcher = evdev.ChordMatcher({"dictate": ("RightCtrl",)}, take_limit=45)
        self.assertAlmostEqual(matcher.lone_heal_after, 45 + evdev.LONE_HEAL_MARGIN)
        unlimited = evdev.ChordMatcher({"dictate": ("RightCtrl",)}, take_limit=0)
        self.assertEqual(unlimited.lone_heal_after, float("inf"), "0 = no limit: nothing to heal against")

    def test_a_held_key_release_stops_the_take(self):
        app = self.make_app()
        self.write_shortcuts(single_keys={"dictate": "RightCtrl"})
        app._watch_shortcuts()
        app._listener_events([evdev.Event("press", "dictate", "key")])
        app._listener_events([evdev.Event("release", "dictate", "key-up")])
        self.assertEqual((app.stopped, app.cancelled), (1, 0))


    def test_no_permission_is_reported_and_nothing_runs(self):
        app = self.make_app()
        FakeEvdevListener.fail = evdev.EvdevError("no-permission", "the user is not in input")
        self.write_shortcuts()
        app._watch_shortcuts()
        state = self.listener_state()
        self.assertEqual(state["state"], "no-permission")
        self.assertIn("input", state["reason"])
        self.assertIsNone(app.listener)

    def test_an_unusable_chord_falls_back_to_the_default(self):
        # GS-6 (coordinator, 30 Oct, like the Mac): a value Linux cannot listen for — a typo — is read as the
        # default chord, and the log says why. (A #59 single key stopped being "unusable" with L12: see below.)
        app = self.make_app()
        core._LOGGED_ONCE.clear()
        for value in ("Meta+Hyper", "Ctrl+Nowhere"):
            with self.subTest(value=value):
                FakeEvdevListener.instances.clear()
                self.write_shortcuts(dictate=value, translate="Ctrl+Alt+T")
                app._listener_wanted = None
                app._watch_shortcuts()
                self.assertEqual(FakeEvdevListener.instances[-1].bindings["dictate"], ("Meta", "Alt", "D"))
        log = open(core.log_path(), encoding="utf-8").read()
        self.assertIn("Meta+Hyper is refused (not a shortcut this Linux app can use yet)", log)

    def test_a_mac_written_single_key_is_now_a_real_shortcut(self):
        """L12: `chords.dictate = "RightMeta"` used to be refused as "not usable yet" — now it is the key."""
        app = self.make_app()
        self.write_shortcuts(dictate="RightMeta", translate="Ctrl+Alt+T")
        app._watch_shortcuts()
        listener = FakeEvdevListener.instances[-1]
        self.assertEqual(listener.bindings, {"dictate": ("RightMeta",),
                                             "translate": ("Ctrl", "Alt", "T"), **hold_extras()})
        self.assertEqual(listener.mode, "hold")

    def test_a_missing_module_leaves_a_toggle(self):
        app = self.make_app()
        app._evdev_module = None
        app._evdev_import_failed = True
        self.write_shortcuts()
        app._watch_shortcuts()
        self.assertEqual(self.listener_state()["state"], "failed")
        self.assertIsNone(app.listener)

    def test_a_changed_mode_stops_the_listener_without_a_restart(self):
        app = self.make_app()
        self.write_shortcuts()
        app._watch_shortcuts()
        listener = FakeEvdevListener.instances[0]
        self.write_shortcuts(mode="toggle")
        app._watch_shortcuts()
        self.assertEqual(listener.stopped, 1)
        self.assertIsNone(app.listener)
        self.assertEqual(self.listener_state()["state"], "off")

    def test_a_changed_chord_restarts_the_listener(self):
        app = self.make_app()
        self.write_shortcuts()
        app._watch_shortcuts()
        first = FakeEvdevListener.instances[0]
        self.write_shortcuts(dictate="Ctrl+Shift+F9")
        app._watch_shortcuts()
        self.assertEqual(first.stopped, 1)
        self.assertEqual(len(FakeEvdevListener.instances), 2)
        self.assertEqual(FakeEvdevListener.instances[1].bindings["dictate"],
                         ("Ctrl", "Shift", "F9"))

    def test_an_unchanged_file_does_not_restart_anything(self):
        app = self.make_app()
        self.write_shortcuts()
        app._watch_shortcuts()
        for _ in range(3):
            app._watch_shortcuts()
        self.assertEqual(len(FakeEvdevListener.instances), 1)
        self.assertEqual(FakeEvdevListener.instances[0].started, 1)

    def test_a_failed_start_is_retried_after_the_retry_window(self):
        app = self.make_app()
        FakeEvdevListener.fail = evdev.EvdevError("no-permission", "the user is not in input")
        self.write_shortcuts()
        app._watch_shortcuts()
        self.assertEqual(len(FakeEvdevListener.instances), 1)
        app._watch_shortcuts()                            # inside the window: no new attempt
        self.assertEqual(len(FakeEvdevListener.instances), 1)
        self.assertIsNone(app.listener)
        FakeEvdevListener.fail = None                     # the group was added / the keyboard plugged in
        app._listener_retry_at = time.monotonic() - 1      # 30 s later
        app._watch_shortcuts()
        self.assertEqual(len(FakeEvdevListener.instances), 2)
        self.assertIsNotNone(app.listener)
        state = self.listener_state()
        self.assertEqual((state["state"], state["devices"]), ("ready", 2))

    def test_a_retry_that_fails_again_does_not_rewrite_listener_json(self):
        app = self.make_app()
        FakeEvdevListener.fail = evdev.EvdevError("no-permission", "the user is not in input")
        self.write_shortcuts()
        app._watch_shortcuts()
        before = os.stat(core.listener_state_path()).st_mtime_ns
        time.sleep(0.01)
        app._listener_retry_at = time.monotonic() - 1
        app._watch_shortcuts()
        self.assertEqual(len(FakeEvdevListener.instances), 2, "the retry did run")
        self.assertEqual(os.stat(core.listener_state_path()).st_mtime_ns, before,
                         "the same sentence must not be rewritten every retry")

    def test_a_change_mid_take_waits_for_the_take(self):
        app = self.make_app()
        self.write_shortcuts()
        app._watch_shortcuts()
        app._hold = "listener"
        app.state = "listening"
        self.write_shortcuts(dictate="Ctrl+Shift+F9")
        app._watch_shortcuts()
        self.assertEqual(len(FakeEvdevListener.instances), 1)
        self.assertTrue(app._shortcuts_deferred)
        app._hold = ""
        app.state = "idle"
        app._watch_shortcuts()
        self.assertEqual(len(FakeEvdevListener.instances), 2)

    # -- the chord's press and release -------------------------------------------
    def test_the_press_starts_a_take_and_the_release_stops_it(self):
        app = self.make_app()
        app._listener_events([self.event("press")])
        self.assertEqual(app.started, ["dictate"])
        self.assertEqual(app._hold, "listener")
        app._listener_events([self.event("release")])
        self.assertEqual(app.stopped, 1)
        self.assertEqual(app._hold, "")
        app._listener_events([self.event("release")])            # a second release changes nothing
        self.assertEqual(app.stopped, 1)

    def test_the_translate_chord_uses_the_translate_mode(self):
        app = self.make_app()
        app._listener_events([self.event("press", "translate")])
        self.assertEqual(app.started, ["translate"])

    def test_a_press_during_a_live_take_is_ignored_and_its_release_consumed(self):
        """Only a live take blocks a press — the same rule `_toggle` uses."""
        for state in ("listening", "transcribing", "limit-reached"):
            app = self.make_app()
            app.state = state
            app._listener_events([self.event("press")])
            self.assertEqual(app.started, [], state)
            self.assertFalse(app._hold, state)
            app._listener_events([self.event("release")])
            self.assertEqual(app.stopped, 0, state)

    def test_a_press_while_the_paste_consent_is_waiting_starts_a_take(self):
        """`paste-waiting` is not a live take: `_toggle` starts one there, so the hold path does too."""
        app = self.make_app()
        app.state = "paste-waiting"
        app._listener_events([self.event("press")])
        self.assertEqual(app.started, ["dictate"])
        app._cleanup_runtime()

    def test_a_release_without_our_press_does_nothing(self):
        app = self.make_app()
        app.state = "listening"
        app._hold = "bubble"
        app._listener_events([self.event("release")])
        self.assertEqual(app.stopped, 0)
        self.assertEqual(app._hold, "bubble")

    def test_a_failed_start_leaves_nothing_to_release(self):
        app = self.make_app()
        app.start_take = lambda mode="dictate": None                  # stays idle
        app._listener_events([self.event("press")])
        self.assertEqual(app._hold, "")
        app._listener_events([self.event("release")])
        self.assertEqual(app.stopped, 0)

    def test_the_bubble_and_the_listener_do_not_steal_each_others_take(self):
        app = self.make_app()
        host = HoldHost()
        self.app.DictateApp.bubble_pressed(host)
        self.assertEqual(host._hold, "bubble")
        app._hold = "bubble"
        app.state = "listening"
        app._listener_events([self.event("press")])                 # ignored: not idle
        self.assertEqual(app.started, [])
        app._listener_events([self.event("release")])
        self.assertEqual(app.stopped, 0)
        app._hold = "listener"
        self.app.DictateApp.bubble_released(host)
        self.assertEqual(app._hold, "listener")

    # -- quitting ----------------------------------------------------------------
    def test_quitting_in_hold_mode_stops_the_listener_and_says_so(self):
        app = self.make_app()
        self.write_shortcuts()
        app._watch_shortcuts()
        listener = FakeEvdevListener.instances[0]
        app.quit_app()
        self.assertEqual(listener.stopped, 1)
        self.assertIn("Dictation is off until Whisper Dictate starts again.", app.notified)
        self.assertEqual(self.listener_state()["state"], "off")

    def test_quitting_in_toggle_mode_sends_no_notification(self):
        app = self.make_app()
        self.write_shortcuts(mode="toggle")
        app._watch_shortcuts()
        app.quit_app()
        self.assertEqual(app.notified, [])

    def test_a_hold_mode_that_never_started_says_nothing_on_quit(self):
        """The sentence is only true when the listener was really reading the keyboard."""
        app = self.make_app()
        FakeEvdevListener.fail = evdev.EvdevError("no-permission", "the user is not in input")
        self.write_shortcuts()
        app._watch_shortcuts()
        self.assertEqual(app._shortcut_mode, "hold")
        app.quit_app()
        self.assertEqual(app.notified, [])


class ShortcutModeSettingsTests(unittest.TestCase):
    """Settings → Shortcut → Shortcut mode (design #48 C2) — the HTTP ask, the copy, and the save path.

    No window is built and no display is needed: the fake app is a real HTTP server on 127.0.0.1, and the
    window is a stand-in whose methods the save path calls. The GTK class itself is only checked by the
    headless Broadway pass (that is where the picker is drawn).
    """

    @classmethod
    def setUpClass(cls):
        try:
            import gi                                    # noqa: F401
        except ImportError:
            raise unittest.SkipTest("PyGObject is not installed — the app module needs GTK3")
        cls.app = app_module()

    def setUp(self):
        self._sandbox = core.sandbox()
        self.box = self._sandbox.__enter__()

    def tearDown(self):
        self._sandbox.__exit__(None, None, None)

    def config(self, url: str, password: str = "") -> core.Config:
        """A config for the fake server only — a test must never reach the app that is really running."""
        return core.Config(app_url=url, password=password, exists=True)

    # -- the copy ---------------------------------------------------------------
    def test_every_hint_state_has_one_sentence(self):
        app = self.app
        hold = {"mode": "hold", "requested": "hold", "hold_available": True,
                "chords": {"dictate": "Ctrl+F9"}, "written_at": 1.0}
        self.assertEqual(app.shortcut_mode_hint(hold, {"state": "ready"}),
                         "Hold Ctrl+F9 and speak — let go to stop. The keys still reach the app "
                         "you're in.")
        toggle = dict(hold, mode="toggle", requested="toggle")
        self.assertEqual(app.shortcut_mode_hint(toggle, {"state": "off"}),
                         "Press Ctrl+F9 to start, press again to stop.")
        # The mode is hold but the listener could not read the keyboard: the file is the truth, and the
        # sentence says what happens instead.
        self.assertEqual(app.shortcut_mode_hint(hold, {"state": "no-permission"}),
                         app.NO_KEYBOARD_ACCESS)
        self.assertEqual(app.shortcut_mode_hint(hold, {"state": "failed", "reason": "no keyboard was found"}),
                         "Hold to talk isn't running — no keyboard was found. Dictation still works "
                         "with Press to start and stop.")
        # Asked for Hold and the grant did not take: the fallback sentence, not the generic one.
        asked = dict(toggle, requested="hold", hold_available=False)
        self.assertEqual(app.shortcut_mode_hint(asked, {"state": "off"}), app.FALLBACK_SENTENCE)
        no_access = dict(toggle, hold_available=False)
        self.assertEqual(app.shortcut_mode_hint(no_access, {"state": "off"}), app.NO_KEYBOARD_ACCESS)

    def test_a_single_key_has_its_own_sentence(self):
        """#62c: one lone key is *the key* (singular), a tap starts and stops it, and without keyboard access
        it is the key — not the mode — that stops working."""
        app = self.app
        hold = {"mode": "hold", "requested": "hold", "hold_available": True,
                "chords": {"dictate": "RightCtrl"}, "written_at": 1.0}
        self.assertEqual(app.shortcut_mode_hint(hold, {"state": "ready"}),
                         "Hold Right Ctrl and speak — let go to stop. The key still reaches the app "
                         "you're in.")
        toggle = dict(hold, mode="toggle", requested="toggle")
        self.assertEqual(app.shortcut_mode_hint(toggle, {"state": "off"}),
                         "Tap Right Ctrl to start, tap again to stop.")
        self.assertEqual(app.shortcut_mode_hint(hold, {"state": "no-permission"}),
                         app.NO_KEYBOARD_ACCESS_KEY.format(chord="Right Ctrl"))

    def test_a_file_from_before_c2_is_a_plain_toggle(self):
        """No written_at = no measurement: the hint must not claim the keyboard is unreadable."""
        state = core.read_shortcuts_state(os.path.join(self.box.home, "nope.json"))
        self.assertEqual(self.app.shortcut_mode_hint(self.app.hint_state(state)), self.app.TOGGLE_SENTENCE.format(
            chord=core.DEFAULT_SHORTCUTS["dictate"]))

    def test_the_reason_is_cleaned_and_never_empty(self):
        hold = {"mode": "hold", "hold_available": True, "chords": {}, "written_at": 1.0}
        self.assertIn("the key listener stopped",
                      self.app.shortcut_mode_hint(hold, {"state": "failed", "reason": "  "}))
        self.assertIn("no device",
                      self.app.shortcut_mode_hint(hold, {"state": "failed", "reason": "no\n device"}))

    # -- listener.json ----------------------------------------------------------
    def test_the_listener_record_is_read_and_freshness_checked(self):
        path = core.listener_state_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"state": "ready", "devices": 2, "reason": "", "pid": os.getpid()}, handle)
        self.assertEqual(self.app.read_listener_state(),
                         {"state": "ready", "devices": 2, "reason": ""})
        with open(path, "w", encoding="utf-8") as handle:      # another run's record: not this process
            json.dump({"state": "ready", "devices": 2, "pid": 1}, handle)
        self.assertEqual(self.app.read_listener_state()["state"], "off")
        with open(path, "w", encoding="utf-8") as handle:      # an unknown word: off, never a promise
            json.dump({"state": "READY", "devices": -4, "reason": 9, "pid": os.getpid()}, handle)
        self.assertEqual(self.app.read_listener_state(),
                         {"state": "off", "devices": 0, "reason": ""})
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("{not json")
        self.assertEqual(self.app.read_listener_state()["state"], "off")
        os.unlink(path)
        self.assertEqual(self.app.read_listener_state()["state"], "off")

    # -- the HTTP ask -----------------------------------------------------------
    def test_the_request_carries_the_mode_and_nothing_else(self):
        with FakeDictateApp() as fake:
            fake.mode = "hold"
            result = self.app.change_shortcut_mode(self.config(fake.url, password="s3cret"), "hold",
                                                   settle=2.0, sleep=lambda _s: None)
            self.assertTrue(result["ok"], result)
            post = [r for r in fake.requests if r["method"] == "POST"][0]
            self.assertEqual(json.loads(post["body"]),
                             {"action": "set_shortcuts", "mode": "hold"})
            self.assertEqual(post["headers"].get("authorization"), "Bearer s3cret")
            self.assertEqual([r["path"] for r in fake.requests][-1], "/api/dictate")

    def test_a_refusal_returns_the_apps_own_sentence(self):
        with FakeDictateApp() as fake:
            fake.post_code = 422
            fake.post_detail = '"mode" must be "hold" or "toggle"'
            result = self.app.change_shortcut_mode(self.config(fake.url), "hold", settle=1.0,
                                                   sleep=lambda _s: None)
            self.assertFalse(result["ok"])
            self.assertIn('"mode" must be "hold" or "toggle"', result["error"])
            self.assertEqual(len(fake.requests), 1)                      # no polling after a refusal

    def test_a_failed_installer_action_stops_the_wait(self):
        with FakeDictateApp() as fake:
            fake.action = {"id": "aid", "status": "failed", "error": "Shortcuts failed: invalid shortcut: "}
            result = self.app.change_shortcut_mode(self.config(fake.url), "hold", settle=2.0,
                                                   sleep=lambda _s: None)
            self.assertFalse(result["ok"])
            self.assertFalse(result["fallback"])
            self.assertEqual(result["error"], "Shortcuts failed: invalid shortcut: ")

    def test_a_finished_action_that_left_the_mode_reports_the_fallback(self):
        """The installer clamps hold to toggle (no keyboard access, or KDE would not let go): say so at once."""
        with FakeDictateApp() as fake:
            fake.mode = "toggle"
            fake.hold_available = False
            fake.action = {"id": "aid", "status": "done", "error": None}
            result = self.app.change_shortcut_mode(self.config(fake.url), "hold", settle=5.0,
                                                   sleep=lambda _s: None)
            self.assertFalse(result["ok"])
            self.assertTrue(result["fallback"])
            self.assertEqual(result["mode"], "toggle")
            self.assertFalse(result["hold_available"])
            # ... and the wait ended there, not at the deadline: one POST and a short poll, not five seconds.
            self.assertLess(len(fake.requests), 6, fake.requests)

    def test_the_settle_budget_covers_the_installers_worst_case(self):
        """`permission` may wait 120 s for the elevator and `shortcuts` ~15 s: the dialog must outlast both."""
        self.assertGreaterEqual(self.app.MODE_SETTLE_SEC, 150)

    def test_a_mode_that_never_arrives_times_out(self):
        with FakeDictateApp() as fake:
            fake.mode = "toggle"
            result = self.app.change_shortcut_mode(self.config(fake.url), "hold", settle=0.05,
                                                   sleep=lambda _s: None)
            self.assertFalse(result["ok"])
            self.assertIn("didn't switch", result["error"])

    def test_an_unreachable_app_is_one_sentence(self):
        config = core.Config(app_url=core.closed_port_url(), exists=True)
        result = self.app.change_shortcut_mode(config, "hold", settle=0.2, sleep=lambda _s: None)
        self.assertFalse(result["ok"])
        self.assertIn("Can't reach", result["error"])

    # -- the save path ----------------------------------------------------------
    def test_save_posts_the_mode_and_waits_instead_of_closing(self):
        window = FakeSettingsWindow(self.app, self.config(core.closed_port_url()), chosen="hold", saved="toggle")
        with mock.patch.object(self.app.GLib, "timeout_add", lambda *_a: 0):
            self.app.SettingsWindow._on_save(window)
        self.assertEqual(window.applied, [window.config.app_url])
        self.assertEqual(window.mode_posts, [("hold", window.config_called)])
        self.assertFalse(window.closes, "the window must stay open until the mode is applied")

    def test_apply_saves_and_keeps_the_window_open(self):
        """KDE convention (owner, 2026-10-29): Apply applies and stays; the old 1.5 s hide is gone."""
        window = FakeSettingsWindow(self.app, self.config(core.closed_port_url()), chosen="toggle", saved="toggle")
        scheduled = []
        with mock.patch.object(self.app.GLib, "timeout_add",
                               lambda ms, fn: scheduled.append((ms, fn)) or 0):
            self.app.SettingsWindow._on_save(window)
        self.assertEqual(window.mode_posts, [])
        self.assertEqual(scheduled, [], "Apply must not schedule a hide")
        self.assertEqual(window.hidden, 0, "Apply hid the window")
        self.assertEqual(window.applied, [window.config.app_url])
        self.assertEqual(window.banner, f"Saved — takes now go to {window.config.host_port()}.")
        self.assertEqual(window.tone, "ok")
        self.assertEqual(getattr(window, "probes", 0), 1,
                         "Apply did not re-probe, so the card would say 'Not checked' for the session")
        self.assertFalse(hasattr(self.app.SettingsWindow, "_close_after_save"),
                         "the auto-hide path still exists")

    def test_a_failed_platform_key_still_hands_the_saved_config_to_the_app(self):
        """The shared keys are written first; if MIC_DEVICE fails, the app must not keep running on the old file."""
        window = FakeSettingsWindow(self.app, self.config("http://127.0.0.1:8010"), chosen="toggle",
                                    saved="toggle")
        window._write_platform_keys = lambda: "Could not write MIC_DEVICE: permission denied"
        self.app.SettingsWindow._on_save(window)
        self.assertIn("Could not write MIC_DEVICE", window.banner)
        self.assertEqual(window.tone, "error")
        self.assertTrue(window.applied, "the running app kept the old config after a partial save")
        self.assertEqual(window.mode_posts, [], "a partial failure still applied the shortcut mode")

    def test_a_config_that_will_not_read_back_says_so_instead_of_raising(self):
        """W7: `save()` is wrapped, so the `Config.load()` right after it must be too (banner, return)."""
        window = FakeSettingsWindow(self.app, self.config("http://127.0.0.1:8010"), chosen="toggle",
                                    saved="toggle")
        with mock.patch.object(self.app.core.Config, "load",
                               side_effect=core.ConfigError("APP_URL must be an http:// or https:// URL")):
            self.app.SettingsWindow._on_save(window)          # a raise here would escape the GTK handler
        self.assertEqual(window.banner, "APP_URL must be an http:// or https:// URL")
        self.assertEqual(window.tone, "error")
        self.assertEqual(window.applied, [], "the app was handed a config that could not be read")
        self.assertEqual(getattr(window, "probes", 0), 0,
                         "Apply kept going after the file could not be read")

    def test_a_refused_mode_puts_the_control_back(self):
        window = FakeSettingsWindow(self.app, self.config(core.closed_port_url()), chosen="hold", saved="toggle")
        self.app.SettingsWindow._mode_done(window, "hold", {"ok": False, "error": "the app refused it"})
        self.assertEqual(window.picked, [("shortcut_mode", "toggle")])
        self.assertIn("Couldn't change the shortcut mode — the app refused it", window.banner)
        self.assertFalse(window.closes)
        self.assertFalse(window.listener_watched)

    def test_a_clamped_mode_reports_the_fallback_not_a_timeout(self):
        """The action finished and left toggle: the owner gets the access sentence, not 'didn't switch in time'."""
        window = FakeSettingsWindow(self.app, self.config(core.closed_port_url()), chosen="hold", saved="toggle")
        self.app.SettingsWindow._mode_done(window, "hold", {"ok": False, "fallback": True, "error": "",
                                                            "mode": "toggle", "hold_available": False})
        self.assertEqual(window.picked, [("shortcut_mode", "toggle")])
        self.assertEqual(window.banner, self.app.FALLBACK_SENTENCE)
        self.assertNotIn("in time", window.banner)
        self.assertFalse(window.listener_watched)

    def test_a_hold_that_could_not_own_the_chords_says_so(self):
        """Keyboard access is fine, so the reason is KDE: a different sentence, never the access one."""
        window = FakeSettingsWindow(self.app, self.config(core.closed_port_url()), chosen="hold", saved="toggle")
        self.app.SettingsWindow._mode_done(window, "hold", {"ok": False, "fallback": True, "error": "",
                                                            "mode": "toggle", "hold_available": True})
        self.assertEqual(window.banner, self.app.HOLD_UNAVAILABLE)
        self.assertEqual(window.picked, [("shortcut_mode", "toggle")])

    def test_an_applied_mode_follows_the_file_and_starts_the_listener(self):
        path = core.shortcuts_state_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"mode": "hold", "requested": "hold", "hold_available": True, "written_at": 1.0,
                       "chords": {"dictate": "Meta+Alt+D", "translate": "Meta+Alt+T"}}, handle)
        window = FakeSettingsWindow(self.app, self.config(core.closed_port_url()), chosen="hold", saved="toggle")
        scheduled = []
        with mock.patch.object(self.app.GLib, "timeout_add",
                               lambda ms, fn: scheduled.append((ms, fn)) or 0):
            self.app.SettingsWindow._mode_done(window, "hold", {"ok": True, "error": ""})
        self.assertEqual(window.picked, [("shortcut_mode", "hold")])     # the file is the truth
        self.assertTrue(window.listener_watched)
        self.assertEqual(window.shortcut_mode_saved, "hold")
        self.assertEqual(scheduled, [], "a mode that applied must not schedule a close")
        self.assertEqual(window.banner, "Saved — Shortcut mode is now Hold to talk.")
        self.assertEqual(window.tone, "ok")
        self.assertIn("Hold Meta+Alt+D and speak", window.hint)
        self.assertEqual(window.destroyed, 0)
        self.assertEqual(window.hidden, 0, "the window stays open: the owner closes it")

    def test_an_applied_toggle_names_the_mode_that_is_now_in_force(self):
        path = core.shortcuts_state_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"mode": "toggle", "requested": "toggle", "hold_available": True, "written_at": 1.0,
                       "chords": {"dictate": "Meta+Alt+D", "translate": "Meta+Alt+T"}}, handle)
        window = FakeSettingsWindow(self.app, self.config(core.closed_port_url()), chosen="toggle", saved="hold")
        self.app.SettingsWindow._mode_done(window, "toggle", {"ok": True, "error": ""})
        self.assertEqual(window.banner, "Saved — Shortcut mode is now Press to start and stop.")
        self.assertEqual(window.hint, "Press Meta+Alt+D to start, press again to stop.")
        self.assertEqual(window.hidden + window.destroyed, 0)

    def test_the_mode_saved_banner_uses_the_pickers_words(self):
        self.assertEqual(self.app.shortcut_mode_name("hold"), "Hold to talk")
        self.assertEqual(self.app.shortcut_mode_name("toggle"), "Press to start and stop")
        self.assertEqual(self.app.shortcut_mode_name("nonsense"), "Press to start and stop")

    # -- closing Settings -------------------------------------------------------
    def test_close_hides_the_window_instead_of_destroying_it(self):
        """Settings is often the app's only window: a destroy here makes Gtk.Application quit (owner bug)."""
        window = FakeSettingsWindow(self.app, self.config(core.closed_port_url()), chosen="toggle", saved="toggle")
        self.assertIsNone(self.app.SettingsWindow._hide_settings(window))
        self.assertEqual(window.hidden, 1)
        self.assertEqual(window.destroyed, 0)
        self.assertFalse(window.app_quit)

    def test_a_close_request_hides_and_never_falls_through_to_a_destroy(self):
        window = FakeSettingsWindow(self.app, self.config(core.closed_port_url()), chosen="toggle", saved="toggle")
        self.assertTrue(self.app.SettingsWindow._on_close_request(window), "the event must count as handled")
        self.assertEqual((window.hidden, window.destroyed), (1, 0))
        self.assertFalse(window.app_quit)

    def test_reopening_settings_re_reads_the_form_and_the_mode(self):
        """The window outlives a close now, so a reopen must show what the files say — not what it showed before."""
        path = core.shortcuts_state_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"mode": "hold", "requested": "hold", "hold_available": True, "written_at": 1.0,
                       "chords": {"dictate": "Meta+Alt+D", "translate": "Meta+Alt+T"}}, handle)
        window = FakeSettingsWindow(self.app, self.config("http://192.168.1.50:8010"), chosen="toggle",
                                    saved="toggle")
        self.app.SettingsWindow._refresh_from_disk(window)
        self.assertEqual(window.url_text, "http://192.168.1.50:8010")
        self.assertEqual(window.shortcut_mode_saved, "hold")
        self.assertEqual(window.picked[-1], ("shortcut_mode", "hold"))
        self.assertIn("Hold Meta+Alt+D and speak", window.hint)

    def test_settings_hides_on_a_close_request_and_never_quits_the_app(self):
        """The GTK wiring itself (no display here): `delete-event` handles the close, and no path quits."""
        import inspect
        wiring = inspect.getsource(self.app.SettingsWindow.__init__)
        self.assertIn('self.connect("delete-event", self._on_close_request)', wiring)
        self.assertNotIn("set_hide_on_close", wiring)   # a GTK4 call: absent here, it would raise on open
        self.assertIn("_refresh_from_disk", inspect.getsource(self.app.SettingsWindow.present))
        for name in ("_hide_settings", "_on_close_request"):
            source = inspect.getsource(getattr(self.app.SettingsWindow, name))
            self.assertNotIn("quit_app", source, name)
            self.assertNotIn(".quit(", source, name)
            self.assertNotIn("destroy(", source, name)
        # A save is a message, not a timer: neither the mode save nor a plain Apply closes the window.
        self.assertNotIn("_close_after_save", inspect.getsource(self.app.SettingsWindow._mode_done))
        self.assertNotIn("timeout_add", inspect.getsource(self.app.SettingsWindow._on_save))
        self.assertNotIn("_hide_settings", inspect.getsource(self.app.SettingsWindow._on_save))


class FakeDictateApp:
    """`/api/dictate` + `/api/dictate/actions` on 127.0.0.1 — the smallest stand-in for the real app."""

    def __init__(self):
        self.requests = []
        self.mode = "toggle"
        self.hold_available = True
        self.post_code = 202
        self.post_detail = "nope"
        self.action = None
        self._server = None
        self._thread = None
        self.url = ""

    def start(self) -> str:
        import http.server
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_args):
                pass

            def _reply(self, code: int, payload: dict) -> None:
                raw = json.dumps(payload).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):                      # noqa: N802
                outer.requests.append({"method": "GET", "path": self.path,
                                       "headers": {k.lower(): v for k, v in self.headers.items()},
                                       "body": b""})
                self._reply(200, {"shortcut_mode": outer.mode,
                                  "hold_available": outer.hold_available,
                                  "action": outer.action})

            def do_POST(self):                     # noqa: N802
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length)
                outer.requests.append({"method": "POST", "path": self.path,
                                       "headers": {k.lower(): v for k, v in self.headers.items()},
                                       "body": body})
                if outer.post_code >= 300:
                    self._reply(outer.post_code, {"detail": outer.post_detail})
                    return
                self._reply(202, {"id": "aid"})

        self._server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}"
        return self.url

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *_exc):
        self.stop()


class FakeSettingsWindow:
    """What SettingsWindow._on_save / _mode_done touch, with no GTK object at all."""

    def __init__(self, app, config, *, chosen: str, saved: str):
        self.app_module = app
        self.config = config
        self.chosen, self.saved = chosen, saved
        self.shortcut_mode_saved = saved
        self._paste_poll = None                 # no GLib source here: the hide path skips its removal
        self.shortcut_state = core.read_shortcuts_state()
        self.listener_state = {"state": "off", "devices": 0, "reason": ""}
        self.banner = ""
        self.tone = ""
        self.test_line = ""
        self.hint = ""
        self.closes = False
        self.hidden, self.destroyed, self.app_quit = 0, 0, False
        self.applied, self.mode_posts, self.picked, self.listener_watched = [], [], [], False
        self.config_called = None
        self.save_button = SimpleNamespace(set_sensitive=lambda _v: None)
        self.shortcut_hint = SimpleNamespace(set_text=self._set_hint)
        self.url = SimpleNamespace(set_text=lambda text: setattr(self, "url_text", text))
        self.password = SimpleNamespace(set_text=lambda text: setattr(self, "password_text", text))
        # W2: `_refresh_from_disk` now refreshes every field; these record what it wrote.
        self.max_seconds = SimpleNamespace(set_value=lambda value: setattr(self, "max_seconds_value", value))
        self.silence_sec = SimpleNamespace(
            set_value=lambda value: setattr(self, "silence_sec_value", value),
            set_sensitive=lambda value: setattr(self, "silence_sec_sensitive", value))
        self.auto_stop = SimpleNamespace(set_active=lambda value: setattr(self, "auto_stop_value", value))
        self.mic_bubble = SimpleNamespace(set_active=lambda value: setattr(self, "mic_bubble_value", value))
        # 58c/62e/62f: the widgets `_refresh_from_disk` now refreshes as well.
        self.cleanup_timeout = SimpleNamespace(
            set_value=lambda value: setattr(self, "cleanup_timeout_value", value))
        self.cleanup_slow_hint = SimpleNamespace(set_text=lambda text: None)
        self.restore_clipboard = SimpleNamespace(
            get_active=lambda: True, set_active=lambda value: setattr(self, "restore_value", value))
        self.autostart = SimpleNamespace(
            get_active=lambda: False, set_active=lambda value: setattr(self, "autostart_value", value),
            set_sensitive=lambda value: setattr(self, "autostart_sensitive", value))
        self.autostart_hint = SimpleNamespace(
            set_text=lambda text: setattr(self, "autostart_hint_text", text))
        self.mic_device = ""
        self.dictate_state = None                # `/api/dictate`: unknown until the background read lands
        self.app = SimpleNamespace(
            config=config,
            _load_config=lambda: config,
            apply_config=lambda cfg: (self.applied.append(cfg.app_url), setattr(self, "config_called", cfg)),
            _watch_shortcuts=lambda: setattr(self, "listener_watched", True),
            quit_app=lambda: setattr(self, "app_quit", True),   # a close path must never reach this
        )

    def _set_hint(self, text):
        self.hint = text

    def _shortcut_hint_text(self):
        return self.app_module.shortcut_mode_hint(
            self.app_module.hint_state(self.shortcut_state), self.listener_state)

    def read_form(self):
        return self.config

    def _picker_value(self, name):
        return self.chosen

    def _set_picker_value(self, name, value):
        self.picked.append((name, value))
        self.chosen = value
        self.shortcut_hint.set_text(self._shortcut_hint_text())

    def _set_translate_target(self, code):
        self.translate_target_code = code

    def _refresh_status(self, paste_row=None):
        """The card is a GTK concern; here it only has to be callable (and recorded)."""
        self.status_refreshes = getattr(self, "status_refreshes", 0) + 1

    # L12 / #62c: the single-key rows. `_on_save` writes their choice and `_refresh_from_disk` follows the file.
    key_saved = {"dictate": "", "translate": ""}

    def _file_single_key(self, key):
        return str((self.shortcut_state.get("single_keys") or {}).get(key) or "")

    def _save_single_keys(self):
        """The fake always shows the key combination, so the file's choice (none) is already right."""
        return ""

    def _probe_connection(self):
        """W1: Apply asks the app again; here the probe is recorded, never run."""
        self.probes = getattr(self, "probes", 0) + 1

    def _save_shortcut_mode(self, config, mode):
        self.mode_posts.append((mode, config))

    # 58c/62d/62e/62f/#61b: the Apply path's new steps. Each is recorded, and `_write_platform_keys` really writes
    # the two platform keys, so the test can read the file back.
    def _write_platform_keys(self):
        self.platform_keys = []
        for key in ("MIC_DEVICE", "RESTORE_CLIPBOARD"):
            self.app_module.write_config_key(key, "on" if key == "RESTORE_CLIPBOARD" else "")
            self.platform_keys.append(key)
        return ""

    def _apply_gpu_policy(self, config):
        self.gpu_applied = getattr(self, "gpu_applied", 0) + 1

    def _apply_text_model(self, config):
        self.text_model_applied = getattr(self, "text_model_applied", 0) + 1

    def _apply_autostart(self, config):
        self.autostart_applied = getattr(self, "autostart_applied", 0) + 1

    def _caption(self, listing, text):
        return SimpleNamespace(set_text=lambda value: None)

    def _set_mic_rows(self):
        self.mic_rows = getattr(self, "mic_rows", 0) + 1

    def _on_cleanup_mode_picked(self, value):
        self.cleanup_mode_hint = SimpleNamespace(set_text=lambda text: None)

    def _load_text_model(self, *_a, **_k):
        self.text_model_loads = getattr(self, "text_model_loads", 0) + 1

    def _load_gpu_policy(self):
        self.gpu_loads = getattr(self, "gpu_loads", 0) + 1

    def _load_dictate_state(self):
        self.dictate_loads = getattr(self, "dictate_loads", 0) + 1

    def _refresh_microphones(self):
        self.mic_loads = getattr(self, "mic_loads", 0) + 1

    def show_banner(self, text, tone):
        self.banner, self.tone = text, tone

    def set_test(self, text, tone=""):
        self.test_line = text

    def _hide_settings(self):
        """The real one: it only calls `hide()`, which the recorder above counts."""
        self.app_module.SettingsWindow._hide_settings(self)

    # what a real Gtk.Window would do, recorded instead (no display in this suite)
    def hide(self):
        self.hidden += 1

    def destroy(self):
        self.destroyed += 1

    def close(self):
        self.closes = True


class ListenerProbeTests(unittest.TestCase):
    """`--listener-probe`: parsing and dispatch, with the device layer faked (never a real device)."""

    @classmethod
    def setUpClass(cls):
        try:
            import gi                                    # noqa: F401
        except ImportError:
            raise unittest.SkipTest("PyGObject is not installed — the app module needs GTK3")
        cls.app = app_module()

    def setUp(self):
        self._sandbox = core.sandbox()
        self.box = self._sandbox.__enter__()

    def tearDown(self):
        self._sandbox.__exit__(None, None, None)

    def test_the_flags_are_parsed(self):
        args = self.app.parse_args(["--listener-probe", "--seconds", "3"])
        self.assertTrue(args.listener_probe)
        self.assertEqual(args.seconds, 3.0)
        self.assertEqual(self.app.parse_args(["--listener-probe", "--seconds=1.5"]).seconds, 1.5)
        self.assertEqual(self.app.parse_args(["--listener-probe"]).seconds, 0.0)

    def test_a_bad_seconds_value_is_an_unknown_option(self):
        args = self.app.parse_args(["--listener-probe", "--seconds", "soon"])
        self.assertTrue(args.unknown)

    def test_seconds_alone_is_a_usage_error(self):
        self.assertEqual(self.app.main([APP_FILE, "--seconds", "2"]), core.EXIT_USAGE)

    def test_the_probe_prints_the_chords_and_starts_no_take(self):
        called = {}

        def fake_probe(seconds, bindings, mode=None):
            called["seconds"], called["bindings"], called["mode"] = seconds, bindings, mode
            return 0

        with mock.patch.object(evdev, "probe", fake_probe), \
                mock.patch.object(sys, "stdout", io.StringIO()), \
                mock.patch.object(sys, "stderr", io.StringIO()):
            code = self.app.main([APP_FILE, "--listener-probe", "--seconds", "2"])
        self.assertEqual(code, core.EXIT_OK)
        self.assertEqual(called["seconds"], 2.0)
        self.assertEqual(called["mode"], "toggle", "the probe must honour the configured mode (S4/S5)")
        self.assertEqual(called["bindings"], {"dictate": ("Meta", "Alt", "D"),
                                              "translate": ("Meta", "Alt", "T")})
        self.assertFalse(os.path.exists(core.pid_path()), "the probe must not touch the live app")

    def test_a_hold_chord_from_shortcuts_json_is_the_one_watched(self):
        path = core.shortcuts_state_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"mode": "hold", "chords": {"dictate": "Ctrl+F9",
                                                  "translate": "Meta+Alt+T"}}, handle)
        called = {}
        with mock.patch.object(evdev, "probe",
                               lambda seconds, bindings, mode=None: called.update(
                                   bindings=bindings, mode=mode) or 0), \
                mock.patch.object(sys, "stdout", io.StringIO()), \
                mock.patch.object(sys, "stderr", io.StringIO()):
            self.assertEqual(self.app.main([APP_FILE, "--listener-probe"]), core.EXIT_OK)
        self.assertEqual(called["bindings"]["dictate"], ("Ctrl", "F9"))
        self.assertEqual(called["mode"], "hold")

    def test_the_press_mode_warning_no_longer_says_the_listener_is_unused(self):
        """L12: Press mode *does* read /dev/input for a single key — the old sentence was false."""
        stderr = io.StringIO()
        with mock.patch.object(evdev, "probe", lambda seconds, bindings, mode=None: 0), \
                mock.patch.object(sys, "stdout", io.StringIO()), \
                mock.patch.object(sys, "stderr", stderr):
            self.assertEqual(self.app.main([APP_FILE, "--listener-probe"]), core.EXIT_OK)
        text = stderr.getvalue()
        self.assertNotIn("does not use this listener", text)
        self.assertIn("Press mode", text)
        self.assertIn("a single key is read here", text)

    def test_the_probe_watches_a_single_key_in_press_mode(self):
        path = core.shortcuts_state_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"mode": "toggle", "chords": {"dictate": "Meta+Alt+D"},
                       "single_keys": {"dictate": "RightCtrl"}}, handle)
        called = {}
        with mock.patch.object(evdev, "probe",
                               lambda seconds, bindings, mode=None: called.update(
                                   bindings=bindings, mode=mode) or 0), \
                mock.patch.object(sys, "stdout", io.StringIO()), \
                mock.patch.object(sys, "stderr", io.StringIO()):
            self.assertEqual(self.app.main([APP_FILE, "--listener-probe"]), core.EXIT_OK)
        self.assertEqual(called["bindings"]["dictate"], ("RightCtrl",))
        self.assertEqual(called["mode"], "toggle", "Press mode: the tap is what the app acts on")


# --------------------------------------------------------------------------- GS-6: clean-up, Retry B, clipboard
def quiet(*_a, **_k):
    return None


class CleanupClientTests(SandboxCase):
    """POST /v1/text/cleanup against the fake app (never a model, never a provider key)."""

    def test_cleaned_request_shape_and_auth(self):
        with core.FakeApp() as fake:
            config = self.make_config(fake.url, password="s3cret")
            result = core.cleanup_text(config, "um so we meet", "standard", "ar", 20)
            self.assertEqual((result.kind, result.text, result.model),
                             ("cleaned", "[cleaned] um so we meet", "fake-text-2b"))
            request = fake.last_request
            self.assertEqual(request["path"], "/v1/text/cleanup")
            self.assertEqual(request["headers"].get("authorization"), "Bearer s3cret")
            self.assertEqual(json.loads(request["body"]),
                             {"text": "um so we meet", "style": "standard", "language": "ar", "timeout_sec": 20})

    def test_auto_language_is_not_sent_and_bad_values_are_normalised(self):
        body = json.loads(core.cleanup_body("x", "Chatty", "auto", 999))     # Casual is a style since P8.1
        self.assertEqual(body, {"text": "x", "style": "light", "timeout_sec": 120})

    def test_http_failures_fall_back(self):
        for code, payload, kind, fallback in (
                (502, {"error": "Couldn't clean up — LM Studio isn't answering", "code": "model_failed"},
                 "fallback", "failed"),
                (409, {"error": "No text model", "code": "no_text_model"}, "fallback", "no-text-model"),
                (504, {"error": "too slow", "code": "timeout"}, "fallback", "too-slow"),
                (422, {"error": "echo", "code": "dictionary_echo"}, "dictionary-echo", ""),
                (401, {"error": {"message": "invalid password"}}, "fallback", "failed")):
            with self.subTest(code=code), core.FakeApp(cleanup_code=code, cleanup_payload=payload) as fake:
                result = core.cleanup_text(self.make_config(fake.url), "words", "light", None, 15)
                self.assertEqual((result.kind, result.fallback), (kind, fallback))

    def test_unreachable_app_is_a_failure_not_a_crash(self):
        config = self.make_config(core.closed_port_url())
        result = core.cleanup_text(config, "words", "light", None, 15)
        self.assertEqual((result.kind, result.fallback, result.reason),
                         ("fallback", "failed", "the app didn't answer"))

    def test_the_client_deadline_wins_and_the_late_answer_is_ignored(self):
        with core.FakeApp(cleanup_delay=1.5) as fake:
            config = self.make_config(fake.url)
            started = time.monotonic()
            result = core.cleanup_text(config, "words", "light", None, 3, deadline=0.3)
            self.assertLess(time.monotonic() - started, 1.2)
            self.assertEqual((result.kind, result.fallback), ("fallback", "too-slow"))

    def test_default_wait_is_the_timeout_plus_two_seconds(self):
        call = core.CleanupCall(core.Config(), "x", "light", None, 15)
        self.assertEqual(call.wait_seconds, 17.0)

    def test_stop_returns_at_once(self):
        gate = threading.Event()

        def slow(_config, _body, _wait):
            gate.wait(5)
            return core.CleanupResult("cleaned", text="late")

        call = core.CleanupCall(core.Config(), "x", "light", None, 15, request=slow)
        threading.Timer(0.1, lambda: call.stop("as-spoken")).start()
        started = time.monotonic()
        self.assertEqual(call.wait().kind, "as-spoken")
        self.assertLess(time.monotonic() - started, 2.0)
        gate.set()
        self.assertFalse(call.stop("dropped"))        # already ended: the late answer changes nothing

    def test_a_client_bug_never_loses_the_take(self):
        def broken(*_a):
            raise RuntimeError("boom")
        result = core.CleanupCall(core.Config(), "x", "light", None, 15, request=broken).wait()
        self.assertEqual((result.kind, result.fallback), ("fallback", "failed"))

    def test_translate_sends_the_style_only_when_asked(self):
        with core.FakeApp(translated="texte") as fake:
            config = self.make_config(fake.url)
            core.translate_text(config, "hello", "fr")
            self.assertNotIn("style", json.loads(fake.last_request["body"]))
            core.translate_text(config, "hello", "fr", style="Formal")
            self.assertEqual(json.loads(fake.last_request["body"])["style"], "formal")

    def test_text_model_and_gpu_helpers(self):
        self.assertEqual(core.text_model_status_from({"source": "cloud"}), {"state": "cloud"})
        self.assertEqual(core.text_model_status_from({"source": "lmstudio", "ready": True, "model": "m-2b"}),
                         {"state": "ready", "model": "m-2b", "source": "LM Studio"})
        self.assertEqual(core.text_model_status_from({"source": "builtin", "ready": True,
                                                      "builtin": {"model": "mlx-1"}})["model"], "mlx-1")
        self.assertEqual(core.text_model_status_from({"ready": False, "reason": "off"}),
                         {"state": "no-model", "reason": "off"})
        config = self.make_config(core.closed_port_url())
        self.assertEqual(core.text_model_status(config)["state"], "unknown")
        self.assertIsNone(core.gpu_policy(config))
        self.assertEqual(core.set_gpu_policy(config, "smart"), "failed")
        with self.assertRaises(ValueError):
            core.set_gpu_policy(config, "sometimes")


class CleanupEngineTests(SandboxCase):
    """The take with clean-up on: states, As spoken, Retry clean-up (copies), never the text in the log."""

    def engine(self, config, mode="dictate", **kwargs):
        lines = []
        engine = core.TakeEngine(config, mode=mode, notifier=quiet,
                                 logger=lambda msg, **_kw: lines.append(str(msg)), **kwargs)
        return engine, lines

    def test_on_cleaned_end_to_end(self):
        with core.FakeApp(text="um so we meet tuesday") as fake:
            config = self.make_config(fake.url, password="pw-123", language="en")
            config.cleanup = "on"
            engine, lines = self.engine(config)
            self.assertIsNone(engine.start())
            result = engine.deliver(engine.finish())
            self.assertEqual(engine.history, ["listening", "transcribing", "cleaning-up", "typing", "done-typed"])
            self.assertTrue(result.cleaned)
            self.assertEqual(result.cleanup_model, "fake-text-2b")
            self.assertEqual(self.read(self.box.typed), "[cleaned] um so we meet tuesday")
            self.assertEqual(json.loads(fake.last_request["body"])["language"], "en")
            joined = "\n".join(lines)
            if os.path.exists(core.log_path()):
                joined += self.read(core.log_path())
            self.assertIn("cleaned (light", joined)
            self.assertNotIn("tuesday", joined)
            self.assertNotIn("pw-123", joined)

    def test_failed_cleanup_types_as_spoken_and_offers_retry(self):
        with core.FakeApp(text="um so", cleanup_code=502,
                          cleanup_payload={"error": "Couldn't clean up — LM Studio isn't answering"}) as fake:
            config = self.make_config(fake.url)
            config.cleanup = "on"
            engine, _ = self.engine(config)
            engine.start()
            result = engine.deliver(engine.finish())
            self.assertEqual(result.outcome, "done-typed-raw")
            self.assertEqual((result.fallback, result.fallback_reason), ("failed", "LM Studio isn't answering"))
            self.assertTrue(engine.can_retry_cleanup)
            self.assertEqual(self.read(self.box.typed), "um so")
            # Retry clean-up: the app works now; the cleaned text is COPIED, never typed again.
            fake.cleanup_code, fake.cleanup_payload = 200, None
            retried = engine.retry_cleanup()
            self.assertEqual(retried.outcome, "cleaned-copy")
            done = engine.complete_cleanup_copy(retried, True)
            self.assertEqual(done.outcome, "done-cleaned-copied")
            self.assertEqual(engine.history, ["cleaning-up", "done-cleaned-copied"])
            self.assertEqual(self.read(self.box.typed), "um so")
            self.assertFalse(engine.can_retry_cleanup)

    def test_retry_cleanup_failure_and_refused_clipboard_stay_as_spoken(self):
        with core.FakeApp(text="um so", cleanup_code=504, cleanup_payload={"code": "timeout"}) as fake:
            config = self.make_config(fake.url)
            config.cleanup = "on"
            engine, _ = self.engine(config)
            engine.start()
            engine.deliver(engine.finish())
            fake.cleanup_code, fake.cleanup_payload = 409, {"code": "no_text_model"}
            again = engine.retry_cleanup()
            self.assertEqual((again.outcome, again.fallback), ("done-typed-raw", "no-text-model"))
            self.assertTrue(engine.can_retry_cleanup)
            fake.cleanup_code, fake.cleanup_payload = 200, None
            refused = engine.complete_cleanup_copy(engine.retry_cleanup(), False)
            self.assertEqual((refused.outcome, refused.fallback_reason),
                             ("done-typed-raw", "the clipboard refused the cleaned text"))

    def test_as_spoken_pastes_now_and_ignores_the_late_answer(self):
        with core.FakeApp(text="um so", cleanup_delay=3.0) as fake:
            config = self.make_config(fake.url)
            config.cleanup = "on"
            engine, _ = self.engine(config)
            engine.start()
            box = {}
            worker = threading.Thread(target=lambda: box.setdefault("r", engine.finish()))
            worker.start()
            deadline = time.monotonic() + 5
            while engine.state != "cleaning-up" and time.monotonic() < deadline:
                time.sleep(0.02)
            self.assertFalse(engine.cancel_retry_cleanup())     # not a retry: only As spoken ends it
            self.assertTrue(engine.paste_as_spoken())
            worker.join(2)
            self.assertFalse(worker.is_alive())
            result = engine.deliver(box["r"])
            self.assertEqual((result.outcome, result.fallback, result.cleaned), ("done-typed", "", False))
            self.assertEqual(self.read(self.box.typed), "um so")
            self.assertFalse(engine.paste_as_spoken())

    def test_a_new_take_drops_a_retry_cleanup(self):
        engine, _ = self.engine(core.Config())
        engine.state, engine.kept_raw = "done-pasted-raw", "um so"
        gate = threading.Event()
        engine._cleanup_request = lambda *_a: (gate.wait(5), core.CleanupResult("cleaned", text="x"))[1]
        box = {}
        worker = threading.Thread(target=lambda: box.setdefault("r", engine.retry_cleanup(engine.config)))
        worker.start()
        deadline = time.monotonic() + 5
        while engine.state != "cleaning-up" and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertFalse(engine.paste_as_spoken())           # nothing to paste: the text is already typed
        self.assertTrue(engine.cancel_retry_cleanup())
        self.assertEqual(engine.state, "done-pasted-raw")
        worker.join(2)
        self.assertEqual(box["r"].outcome, "dropped")
        gate.set()

    def test_the_echo_guard_is_on_even_with_cleanup_off(self):
        vocab = {"on": True, "budget": 550, "terms": [{"term": t, "enabled": True}
                                                      for t in ("SABIC", "Aramco", "Riyadh")]}
        with core.FakeApp(text="SABIC, Aramco, Riyadh", vocabulary=vocab) as fake:
            engine, _ = self.engine(self.make_config(fake.url))
            engine.start()
            result = engine.deliver(engine.finish())
            self.assertEqual(result.outcome, "dictionary-echo")
            self.assertEqual(result.exit_code, core.EXIT_NOTHING)
            self.assertEqual(result.transcript, "SABIC, Aramco, Riyadh")
            self.assertEqual(self.read(self.box.typed), "")
            self.assertFalse(any(r["path"].endswith("/text/cleanup") for r in fake.requests))

    def test_other_targets_ride_the_style_and_skipped_cleans_in_the_target_language(self):
        with core.FakeApp(text="bonjour", translated="hello there") as fake:
            config = self.make_config(fake.url, translate_target="fr")
            config.cleanup = "on"
            engine, _ = self.engine(config, mode="translate")
            engine.start()
            result = engine.deliver(engine.finish())
            self.assertTrue(result.cleaned)
            self.assertEqual(engine.history, ["listening", "transcribing", "translating", "typing", "done-typed"])
            sent = json.loads([r for r in fake.requests if r["path"].endswith("/text/translate")][-1]["body"])
            self.assertEqual(sent["style"], "light")
        with core.FakeApp(text="bonjour", translate_skipped=True) as fake:
            config = self.make_config(fake.url, translate_target="fr")
            config.cleanup = "on"
            engine, _ = self.engine(config, mode="translate")
            engine.start()
            engine.deliver(engine.finish())
            self.assertIn("cleaning-up", engine.history)
            body = json.loads([r for r in fake.requests if r["path"].endswith("/text/cleanup")][-1]["body"])
            self.assertEqual(body["language"], "fr")


class RetryBTests(SandboxCase):
    """Owner 55b option B: a retry posts with the CURRENT password/address; the take stays frozen."""

    def test_retry_uses_the_current_password_and_keeps_the_language(self):
        with core.FakeApp(code=401) as fake:
            config = self.make_config(fake.url, password="old", language="ar")
            engine = core.TakeEngine(config, notifier=quiet, logger=quiet)
            engine.start()
            failed = engine.finish()
            self.assertEqual(failed.outcome, "wrong-password")
            self.assertTrue(engine.can_retry)
            # The owner fixes the password in Settings (and changes the language: not for this take).
            fixed = core.Config.load()
            fixed.password, fixed.language = "new", "en"
            fixed.save()
            self.assertTrue(engine.retry_offer(fixed))
            fake.code = 200
            result = engine.retry()
            self.assertEqual(result.outcome, "text")
            posted = [r for r in fake.requests if r["path"] == "/v1/audio/transcriptions"][-1]
            self.assertEqual(posted["headers"].get("authorization"), "Bearer new")
            self.assertIn(b'name="language"\r\n\r\nar', posted["body"])
            self.assertFalse(engine.can_retry)

    def test_retry_after_a_failed_paste_pastes_the_kept_text(self):
        with core.FakeApp(text="ready words") as fake:
            engine = core.TakeEngine(self.make_config(fake.url), notifier=quiet, logger=quiet)
            engine.start()
            text = engine.finish()
            failed = engine.complete_delivery(text, None)
            self.assertEqual(failed.outcome, "typing-failed")
            self.assertTrue(engine.can_retry)
            before = len(fake.requests)
            again = engine.retry()
            self.assertEqual((again.outcome, again.text), ("text", "ready words"))
            self.assertEqual(len(fake.requests), before)           # nothing re-sent
            self.assertEqual(engine.deliver(again).outcome, "done-typed")


class FakeClipboard:
    def __init__(self, content="owner's words"):
        self.content = content
        self.restored = []

    def snapshot(self):
        return None if self.content is None else core.ClipboardSnapshot([("text/plain", self.content.encode())])

    def text(self):
        return self.content

    def restore(self, snap):
        self.restored.append(snap)
        self.content = snap.entries[0][1].decode() if snap.entries else ""
        return True


class ClipboardKeeperTests(SandboxCase):
    def keeper(self, clip):
        timers = []
        keeper = core.ClipboardKeeper(clip, logger=quiet, schedule=lambda secs, fn: timers.append(fn) or fn)
        return keeper, timers

    def test_restores_the_owners_clipboard_after_a_paste(self):
        clip = FakeClipboard()
        keeper, timers = self.keeper(clip)
        keeper.prepare()
        clip.content = "dictated"                     # our text went on the clipboard and was pasted
        keeper.pasted("dictated")
        timers[-1]()
        self.assertEqual(clip.content, "owner's words")

    def test_never_restores_over_a_newer_copy(self):
        clip = FakeClipboard()
        keeper, timers = self.keeper(clip)
        keeper.prepare()
        clip.content = "dictated"
        keeper.pasted("dictated")
        clip.content = "the owner copied this meanwhile"
        timers[-1]()
        self.assertEqual(clip.restored, [])

    def test_left_for_a_manual_paste_is_not_restored(self):
        clip = FakeClipboard()
        keeper, timers = self.keeper(clip)
        keeper.prepare()
        keeper.left()
        keeper.pasted("dictated")                     # nothing prepared any more: no restore scheduled
        self.assertEqual(timers, [])

    def test_a_paste_while_a_restore_is_pending_keeps_the_owners_snapshot(self):
        clip = FakeClipboard()
        keeper, timers = self.keeper(clip)
        keeper.prepare()
        clip.content = "first"
        keeper.pasted("first")
        keeper.prepare()                              # second take before the 0.4 s: still ours
        clip.content = "second"
        keeper.pasted("second")
        timers[0]()                                   # the old timer is stale
        self.assertEqual(clip.restored, [])
        timers[-1]()
        self.assertEqual(clip.content, "owner's words")

    def test_cancel_drops_a_pending_restore(self):
        clip = FakeClipboard()
        keeper, timers = self.keeper(clip)
        keeper.prepare()
        clip.content = "dictated"
        keeper.pasted("dictated")
        keeper.cancel()
        timers[-1]()
        self.assertEqual(clip.restored, [])

    def test_an_unreadable_clipboard_is_never_restored(self):
        clip = FakeClipboard(content=None)
        keeper, timers = self.keeper(clip)
        keeper.prepare()
        keeper.pasted("dictated")
        self.assertEqual(timers, [])

    def test_type_text_paths(self):
        # wtype typed it: the clipboard was never touched, nothing is restored.
        clip = FakeClipboard()
        keeper, timers = self.keeper(clip)
        self.assertEqual(core.type_text("hello", keeper=keeper, logger=quiet), "typed")
        self.assertEqual((timers, clip.restored), ([], []))
        # No typer: the clipboard path with an xdotool Ctrl+V -> restore later.
        os.unlink(os.path.join(self.box.bin, "wtype"))
        with mock.patch.object(core, "_xdotool", return_value="/usr/bin/xdotool"), \
                mock.patch.object(core, "_run_typer", return_value=(True, "")):
            how = core.type_text("héllo", clipboard=lambda t: setattr(clip, "content", t) or True,
                                 keeper=keeper, logger=quiet)
        self.assertEqual(how, "pasted")
        timers[-1]()
        self.assertEqual(clip.content, "owner's words")

    def test_portal_paths(self):
        clip = FakeClipboard()
        keeper, timers = self.keeper(clip)
        keeper.prepare()                              # the GUI prepares before its own clipboard write
        clip.content = "words"
        self.assertEqual(core.portal_deliver("words", lambda _p: "pasted", copied="Gtk", keeper=keeper,
                                             logger=quiet), "portal-pasted")
        timers[-1]()
        self.assertEqual(clip.content, "owner's words")
        keeper.prepare()
        clip.content = "words"
        self.assertEqual(core.portal_deliver("words", lambda _p: "denied", copied="Gtk", keeper=keeper,
                                             logger=quiet), "portal-denied")
        self.assertEqual(len(timers), 1)              # denied: the text stays for the owner's Ctrl+V

    def test_system_clipboard_commands(self):
        calls = []

        def run(argv, **kwargs):
            calls.append((argv, kwargs.get("input")))
            out = {"--list-types": b"text/html\ntext/plain;charset=utf-8\nimage/png\n"}.get(argv[-1], b"data")
            return SimpleNamespace(returncode=0, stdout=out)

        clip = core.SystemClipboard(run=run, which=lambda n: "/usr/bin/" + n,
                                    environ={"WAYLAND_DISPLAY": "wayland-0"})
        snap = clip.snapshot()
        self.assertEqual(snap.entries, [("text/plain;charset=utf-8", b"data")])
        self.assertTrue(clip.restore(snap))
        self.assertEqual(calls[-1], (["wl-copy", "--type", "text/plain;charset=utf-8"], b"data"))
        self.assertTrue(clip.restore(core.ClipboardSnapshot([])))
        self.assertEqual(calls[-1][0], ["wl-copy", "--clear"])
        none = core.SystemClipboard(run=run, which=lambda n: None, environ={})
        self.assertIsNone(none.snapshot())
        self.assertFalse(none.restore(snap))
        self.assertEqual(core.preserved_type(["image/png", "text/uri-list"]), "image/png")
        self.assertIsNone(core.preserved_type([]))

    def test_restore_clipboard_is_read_but_never_written(self):
        os.makedirs(os.path.dirname(core.config_path()), exist_ok=True)
        with open(core.config_path(), "w", encoding="utf-8") as f:
            f.write("APP_URL=http://127.0.0.1:8010\nRESTORE_CLIPBOARD=off\n")
        os.chmod(core.config_path(), 0o600)
        config = core.Config.load()
        self.assertFalse(config.restore_clipboard)
        config.save()
        self.assertEqual(self.read(core.config_path()).count("RESTORE_CLIPBOARD"), 1)
        config.save(os.path.join(self.box.root, "fresh.conf"))
        self.assertNotIn("RESTORE_CLIPBOARD", self.read(os.path.join(self.box.root, "fresh.conf")))
        self.assertTrue(core.Config().restore_clipboard)


class RefusalReadTests(SandboxCase):
    def test_a_refused_chord_is_logged_once(self):
        path = os.path.join(self.box.root, "shortcuts.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"mode": "hold", "chords": {"dictate": "Ctrl+C", "translate": "Meta+Alt+T"}}, f)
        core._LOGGED_ONCE.clear()
        for _ in range(3):
            self.assertEqual(core.read_shortcuts_state(path)["chords"]["dictate"], "Meta+Alt+D")
        self.assertEqual(self.read(core.log_path()).count("is refused"), 1)


class CleanupPillTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            import gi                                    # noqa: F401
        except ImportError:
            raise unittest.SkipTest("PyGObject is not installed — the GUI helpers need GTK3")
        cls.app = app_module()

    def test_58d_strings(self):
        app = self.app
        m = app.pill_model("cleaning-up", phase_seconds=2.4, text_model="google/gemma-4-26b-a4b-qat")
        self.assertEqual((m.line1, m.line2, m.action), ("Cleaning up…", "00:02 · gemma-4-26b", "As spoken"))
        m = app.pill_model("cleaning-up", cleanup_retry=True)
        self.assertEqual((m.line2, m.action), ("Retrying · text model", None))
        m = app.pill_model("done-pasted", cleaned=True, text="So we meet.")
        self.assertEqual((m.line1, m.action), ("Done · cleaned up", "Copy"))
        self.assertEqual(app.pill_model("done-pasted", text="x").line1, "Done · pasted")
        m = app.pill_model("done-pasted-raw", fallback="too-slow")
        self.assertEqual((m.line1, m.line2, m.action), ("Pasted as spoken", "Clean-up took too long", "Retry"))
        m = app.pill_model("done-copied-raw", fallback="failed", fallback_reason="lM Studio isn't answering")
        self.assertEqual((m.line1, m.line2), ("Copied as spoken", "LM Studio isn't answering"))
        m = app.pill_model("done-typed-raw", fallback="no-text-model")
        self.assertEqual((m.line2, m.action), ("No text model — set one in System → Text model", "Set Up"))
        m = app.pill_model("done-cleaned-copied")
        self.assertEqual((m.line1, m.line2), ("Cleaned text copied", "Press Ctrl+V to use it"))
        m = app.pill_model("dictionary-echo")
        self.assertEqual((m.line1, m.line2, m.action, m.tone),
                         ("Didn't paste", "That sounded like your dictionary list", "Copy", "error"))
        self.assertEqual(app.short_model("qwen3.5-2b"), "qwen3.5-2b")
        self.assertEqual(app.short_model("plain"), "plain")
        self.assertEqual(app.tray_status("cleaning-up"), "cleaning")
        self.assertEqual(app.tray_labels("cleaning-up")["header"], "Whisper Dictate · Cleaning up…")
        self.assertEqual(app.tray_status("dictionary-echo"), "error")
        self.assertIn("cleaning-up", app.LIVE_STATES)

    def host(self, state, engine=None):
        app = self.app
        calls = []
        host = SimpleNamespace(state=state, engine=engine, _cleanup_retry=False, calls=calls,
                               config=core.Config(app_url="http://127.0.0.1:8010"))
        for name in ("stop_take", "copy_last", "open_settings", "retry_take", "open_wording",
                     "retry_cleanup_take", "paste_as_spoken"):
            setattr(host, name, (lambda n: lambda *a, **k: calls.append(n))(name))
        host.pill_model = lambda: app.pill_model(state, fallback="too-slow")
        host._log = quiet
        return host

    def test_pill_actions(self):
        app = self.app
        for state, expected in (("cleaning-up", "paste_as_spoken"), ("done-pasted-raw", "retry_cleanup_take"),
                                ("app-unreachable", "retry_take"), ("dictionary-echo", "copy_last")):
            with self.subTest(state=state):
                host = self.host(state)
                host._pinned, host._hide_at, host.pill = False, 0.0, None
                app.DictateApp.pill_action(host)
                self.assertEqual(host.calls, [expected])

    def test_a_new_press_drops_a_retry_cleanup(self):
        engine = SimpleNamespace(cancel_retry_cleanup=lambda: True, state="done-pasted-raw")
        host = self.host("cleaning-up", engine)
        host._cleanup_retry = True
        self.app.DictateApp._drop_retry_cleanup(host)
        self.assertEqual((host.state, host._cleanup_retry), ("done-pasted-raw", False))

    def test_a_dropped_retry_answer_is_ignored(self):
        engine = object()
        host = self.host("idle", engine)
        host._apply_result = lambda r: host.calls.append("applied")
        self.app.DictateApp._retry_cleanup_done(host, engine, core.Result("dropped"))
        self.app.DictateApp._retry_cleanup_done(host, object(), core.Result("cleaned-copy"))
        self.assertEqual(host.calls, [])


# --------------------------------------------------------------------------- GS-6 QA (independent verification)
QA_SPOKEN = "um so we uh we meet tuesday"
QA_PASSWORD = "qa-pw-4471"


class GS6QABase(SandboxCase):
    """A take through the real engine + core.log (so `secret=` scrubbing is what is checked), against FakeApp."""

    def setUp(self):
        super().setUp()
        core._LOGGED_ONCE.clear()

    def log_text(self) -> str:
        return self.read(core.log_path()) if os.path.exists(core.log_path()) else ""

    def assert_clean_log(self, *secrets):
        text = self.log_text()
        for secret in secrets:
            if secret:
                self.assertNotIn(secret, text)

    def take(self, fake, *, mode="dictate", deliver=True, **engine_kwargs):
        engine = core.TakeEngine(core.Config.load(), mode=mode, notifier=quiet, logger=core.log, **engine_kwargs)
        self.assertIsNone(engine.start())
        result = engine.finish()
        if deliver:
            result = engine.deliver(result)
        return engine, result

    def cleanup_requests(self, fake):
        return [r for r in fake.requests if r["path"] == core.CLEANUP_PATH]


class GS6QAOutcomeTests(GS6QABase):
    """Every clean-up answer, end to end: what is typed, the state, the reason, and a clean log."""

    MATRIX = (
        # name, status, payload, outcome, typed, fallback, reason
        ("cleaned", 200, None, "done-typed", "[cleaned] " + QA_SPOKEN, "", ""),
        ("guard", 200, {"text": QA_SPOKEN, "cleaned": False, "reason": "guard:length"},
         "done-typed", QA_SPOKEN, "", ""),
        ("504", 504, {"error": "Clean-up took longer than 15 s", "code": "timeout"},
         "done-typed-raw", QA_SPOKEN, "too-slow", ""),
        ("409", 409, {"error": "No text model is configured", "code": "no_text_model"},
         "done-typed-raw", QA_SPOKEN, "no-text-model", ""),
        ("502", 502, {"error": "Couldn't clean up — LM Studio isn't answering", "code": "model_failed"},
         "done-typed-raw", QA_SPOKEN, "failed", "LM Studio isn't answering"),
        ("401", 401, {"error": {"message": "invalid password"}},
         "done-typed-raw", QA_SPOKEN, "failed", "the app rejected the password"),
        ("404", 404, {"detail": "Not Found"},
         "done-typed-raw", QA_SPOKEN, "failed", "this app build has no clean-up yet"),
        ("422 bad_style", 422, {"error": "unsupported style: x", "code": "bad_style"},
         "done-typed-raw", QA_SPOKEN, "failed", "unsupported style: x"),
        ("200 without text", 200, {"cleaned": True},
         "done-typed-raw", QA_SPOKEN, "failed", "the app returned no text"),
        ("422 dictionary_echo", 422, {"error": "Heard only your dictionary words", "code": "dictionary_echo"},
         "dictionary-echo", "", "", ""),
    )

    def test_outcome_matrix(self):
        for name, status, payload, outcome, typed, fallback, reason in self.MATRIX:
            with self.subTest(answer=name):
                open(self.box.typed, "w").close()
                with core.FakeApp(text=QA_SPOKEN, cleanup_code=status, cleanup_payload=payload) as fake:
                    self.make_config(fake.url, password=QA_PASSWORD, language="en")
                    conf = core.Config.load()
                    conf.cleanup = "on"
                    conf.save()
                    engine, result = self.take(fake)
                    self.assertEqual(result.outcome, outcome)
                    self.assertEqual(self.read(self.box.typed), typed)
                    self.assertEqual((result.fallback, result.fallback_reason), (fallback, reason))
                    self.assertEqual(len(self.cleanup_requests(fake)), 1)
                    self.assertEqual(engine.history[:3], ["listening", "transcribing", "cleaning-up"])
                    self.assertEqual(engine.can_retry_cleanup, outcome.endswith("-raw"))
                    if outcome == "dictionary-echo":
                        self.assertEqual(result.exit_code, core.EXIT_NOTHING)
                        self.assertEqual(result.transcript, QA_SPOKEN)       # Copy still has the words
                        self.assertFalse(engine.can_retry)
                    self.assert_clean_log(QA_SPOKEN, "[cleaned]", QA_PASSWORD)

    def test_network_error_after_the_transcript_is_as_spoken(self):
        closed = core.closed_port_url()

        def unreachable(config, body, wait):
            return core._cleanup_request(dataclasses_replace(config, app_url=closed), body, wait)

        with core.FakeApp(text=QA_SPOKEN) as fake:
            self.make_config(fake.url, password=QA_PASSWORD)
            conf = core.Config.load()
            conf.cleanup = "on"
            conf.save()
            engine, result = self.take(fake, cleanup_request=unreachable)
            self.assertEqual((result.outcome, result.fallback, result.fallback_reason),
                             ("done-typed-raw", "failed", "the app didn't answer"))
            self.assertEqual(self.read(self.box.typed), QA_SPOKEN)
            self.assert_clean_log(QA_SPOKEN, QA_PASSWORD)

    def test_client_deadline_then_the_late_answer_changes_nothing(self):
        with core.FakeApp(text=QA_SPOKEN, cleanup_delay=1.2) as fake:
            self.make_config(fake.url)
            conf = core.Config.load()
            conf.cleanup = "on"
            conf.save()
            started = time.monotonic()
            engine, result = self.take(fake, cleanup_deadline=0.3)
            self.assertLess(time.monotonic() - started, 1.1)
            self.assertEqual((result.outcome, result.fallback), ("done-typed-raw", "too-slow"))
            history = list(engine.history)
            time.sleep(1.4)                                  # the cleaned answer arrives now: ignored
            self.assertEqual(engine.state, "done-typed-raw")
            self.assertEqual(engine.history, history)
            self.assertEqual(self.read(self.box.typed), QA_SPOKEN)   # typed once, as spoken

    def test_the_wait_is_the_configured_timeout_plus_two_seconds(self):
        for raw, sent, wait in (("30", 30, 32.0), ("600", 120, 122.0), ("1", 3, 5.0), ("soon", 15, 17.0)):
            with self.subTest(timeout=raw), core.FakeApp(text=QA_SPOKEN) as fake:
                seen = []

                def record(config, body, w):
                    seen.append((json.loads(body), w))
                    return core.CleanupResult("cleaned", text="ok")

                self.make_config(fake.url)
                with open(core.config_path(), "a", encoding="utf-8") as f:
                    f.write(f"CLEANUP=on\nCLEANUP_TIMEOUT_SEC={raw}\n")
                engine, _ = self.take(fake, cleanup_request=record)
                self.assertEqual(seen[0][0]["timeout_sec"], sent)
                self.assertEqual(seen[0][1], wait)
                self.assertEqual(core.CleanupCall(engine.config, "x", "light", None, raw).wait_seconds, wait)

    def test_as_spoken_is_refused_outside_a_running_cleanup(self):
        engine = core.TakeEngine(core.Config(), notifier=quiet, logger=quiet)
        for state in ("idle", "listening", "transcribing", "done-typed-raw"):
            engine.state = state
            self.assertFalse(engine.paste_as_spoken())


def dataclasses_replace(obj, **changes):
    import dataclasses
    return dataclasses.replace(obj, **changes)


class GS6QARetryTests(GS6QABase):
    """Retry B: the CURRENT address/password from dictate.conf; language, mode, target and style stay frozen."""

    def edit_conf(self, **changes):
        conf = core.Config.load()
        for key, value in changes.items():
            setattr(conf, key, value)
        conf.save()

    def test_retry_cleanup_uses_the_current_password_and_the_frozen_style_and_language(self):
        with core.FakeApp(text=QA_SPOKEN, cleanup_code=401,
                          cleanup_payload={"error": {"message": "invalid password"}}) as fake:
            self.make_config(fake.url, password="old-pw", language="ar")
            self.edit_conf(cleanup="on", cleanup_style="formal")
            engine, result = self.take(fake)
            self.assertEqual((result.outcome, result.fallback_reason),
                             ("done-typed-raw", "the app rejected the password"))
            self.edit_conf(password="new-pw", language="en", cleanup_style="light")
            fake.cleanup_code, fake.cleanup_payload = 200, None
            retried = engine.retry_cleanup()                     # re-reads dictate.conf itself
            self.assertEqual(retried.outcome, "cleaned-copy")
            last = self.cleanup_requests(fake)[-1]
            self.assertEqual(last["headers"].get("authorization"), "Bearer new-pw")
            body = json.loads(last["body"])
            self.assertEqual((body["style"], body["language"]), ("formal", "ar"))
            self.assertEqual(self.read(self.box.typed), QA_SPOKEN)   # copied, never typed twice
            self.assert_clean_log(QA_SPOKEN, "old-pw", "new-pw")

    def test_retry_translate_uses_the_current_password_and_the_frozen_target(self):
        with core.FakeApp(text="bonjour", translate_code=503,
                          translate_payload={"error": "translation failed"}) as fake:
            self.make_config(fake.url, password="old-pw", translate_target="fr", language="ar")
            engine, result = self.take(fake, mode="translate", deliver=False)
            self.assertEqual(result.outcome, "translate-failed")
            self.assertTrue(engine.can_retry)
            self.edit_conf(password="new-pw", translate_target="de", language="en")
            self.assertTrue(engine.retry_offer(core.Config.load()))
            fake.translate_code = 200
            again = engine.retry_translate()
            self.assertEqual(again.outcome, "text")
            sent = [r for r in fake.requests if r["path"] == core.TEXT_TRANSLATE_PATH][-1]
            self.assertEqual(sent["headers"].get("authorization"), "Bearer new-pw")
            body = json.loads(sent["body"])
            self.assertEqual((body["target"], body.get("source")), ("fr", "ar"))

    def test_audio_retry_keeps_the_frozen_cleanup_style_and_mode(self):
        with core.FakeApp(text=QA_SPOKEN, code=401) as fake:
            self.make_config(fake.url, password="old-pw", language="ar")
            self.edit_conf(cleanup="on", cleanup_style="formal")
            engine, result = self.take(fake, deliver=False)
            self.assertEqual(result.outcome, "wrong-password")
            self.edit_conf(password="new-pw", cleanup="off", cleanup_style="light", language="en")
            fake.code = 200
            again = engine.retry()
            self.assertEqual(again.outcome, "text")
            self.assertTrue(again.cleaned)                       # CLEANUP stays the take's (on)
            self.assertIn("cleaning-up", engine.history)
            body = json.loads(self.cleanup_requests(fake)[-1]["body"])
            self.assertEqual((body["style"], body["language"]), ("formal", "ar"))
            self.assertEqual(self.cleanup_requests(fake)[-1]["headers"].get("authorization"), "Bearer new-pw")

    def test_without_a_dictate_conf_the_retry_keeps_the_takes_connection(self):
        with core.FakeApp(text=QA_SPOKEN, code=503,
                          payload={"error": {"message": "worker offline"}}) as fake:
            self.make_config(fake.url, password="old-pw")
            engine, result = self.take(fake, deliver=False)
            self.assertTrue(engine.can_retry)
            os.unlink(core.config_path())
            fake.code, fake.payload = 200, None
            engine.retry()
            posted = [r for r in fake.requests if r["path"] == "/v1/audio/transcriptions"][-1]
            self.assertEqual(posted["headers"].get("authorization"), "Bearer old-pw")

    def test_a_failed_paste_retry_pastes_the_cleaned_text_without_a_new_call(self):
        with core.FakeApp(text=QA_SPOKEN) as fake:
            self.make_config(fake.url)
            self.edit_conf(cleanup="on")
            engine, ready = self.take(fake, deliver=False)
            self.assertTrue(ready.cleaned)
            failed = engine.complete_delivery(ready, None)
            self.assertEqual(failed.outcome, "typing-failed")
            self.assertTrue(engine.can_retry)
            before = len(fake.requests)
            again = engine.retry()
            self.assertEqual((again.text, again.cleaned), ("[cleaned] " + QA_SPOKEN, True))
            self.assertEqual(len(fake.requests), before)
            done = engine.deliver(again)
            self.assertEqual(done.outcome, "done-typed")
            self.assertFalse(engine.can_retry)

    def test_a_dropped_retry_cleanup_can_be_retried_again(self):
        engine = core.TakeEngine(core.Config(), notifier=quiet, logger=quiet)
        engine.state, engine.kept_raw = "done-typed-raw", QA_SPOKEN
        gate = threading.Event()
        engine._cleanup_request = lambda *_a: (gate.wait(5), core.CleanupResult("cleaned", text="late"))[1]
        box = {}
        worker = threading.Thread(target=lambda: box.setdefault("r", engine.retry_cleanup(engine.config)))
        worker.start()
        deadline = time.monotonic() + 5
        while engine.state != "cleaning-up" and time.monotonic() < deadline:
            time.sleep(0.01)
        while engine._call is None and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertTrue(engine.cancel_retry_cleanup())
        worker.join(2)
        gate.set()
        self.assertEqual(box["r"].outcome, "dropped")
        self.assertEqual(engine.state, "done-typed-raw")
        self.assertTrue(engine.can_retry_cleanup)                # the kept text is still there
        self.assertEqual(engine.kept_raw, QA_SPOKEN)


class GS6QAEchoTests(GS6QABase):
    VOCAB = {"on": True, "budget": 550,
             "terms": [{"term": t, "enabled": True} for t in ("SABIC", "Nawaf Al-Harbi", "Aramco", "Riyadh")]}

    def test_the_echo_guard_covers_the_translate_target_path(self):
        with core.FakeApp(text="SABIC، Aramco، Riyadh", vocabulary=self.VOCAB) as fake:
            self.make_config(fake.url, translate_target="fr")
            engine, result = self.take(fake, mode="translate")
            self.assertEqual(result.outcome, "dictionary-echo")
            self.assertEqual(self.read(self.box.typed), "")
            self.assertFalse([r for r in fake.requests if r["path"] == core.TEXT_TRANSLATE_PATH])

    def test_the_echo_guard_covers_an_audio_retry(self):
        with core.FakeApp(text="SABIC, Nawaf Al-Harbi, Aramco", vocabulary=self.VOCAB, code=503,
                          payload={"error": {"message": "worker offline"}}) as fake:
            self.make_config(fake.url)
            engine, result = self.take(fake, deliver=False)
            self.assertTrue(engine.can_retry)
            fake.code, fake.payload = 200, None
            again = engine.retry()
            self.assertEqual(again.outcome, "dictionary-echo")
            self.assertEqual(engine.deliver(again).outcome, "dictionary-echo")
            self.assertEqual(self.read(self.box.typed), "")
            self.assertFalse(engine.can_retry)
            self.assert_clean_log("SABIC, Nawaf")

    def test_ordinary_dictation_naming_the_terms_is_typed(self):
        spoken = "I met Nawaf Al-Harbi from SABIC and Aramco in Riyadh, then flew home"
        with core.FakeApp(text=spoken, vocabulary=self.VOCAB) as fake:
            self.make_config(fake.url)
            _engine, result = self.take(fake)
            self.assertEqual(result.outcome, "done-typed")
            self.assertEqual(self.read(self.box.typed), spoken)


class GS6QAConfigTests(GS6QABase):
    def test_timeout_edges_follow_python_float(self):
        for raw, expected in (("1e3", 120), ("-5", 3), ("nan", 15), (" 20 ", 20), ("1_000", 120),
                              ("0x10", 15), ("infinity", 15), ("2.5", 3), ("3.5", 4), (None, 15), ("", 15)):
            with self.subTest(raw=raw):
                self.assertEqual(core.parse_cleanup_timeout(raw), expected)

    def test_load_then_save_writes_the_normalised_spelling_and_keeps_other_keys(self):
        os.makedirs(os.path.dirname(core.config_path()), exist_ok=True)
        with open(core.config_path(), "w", encoding="utf-8") as f:
            f.write("APP_URL=http://127.0.0.1:8010\nCLEANUP=' Translate-Only '\nCLEANUP_STYLE=FORMAL\n"
                    "CLEANUP_TIMEOUT_SEC=2.5\nCUSTOM_THING=\"keep me\"\n")
        os.chmod(core.config_path(), 0o600)
        conf = core.Config.load()
        self.assertEqual((conf.cleanup, conf.cleanup_style, conf.cleanup_timeout_sec), ("translate-only", "formal", 3))
        conf.save()
        raw = self.read(core.config_path())
        for line in ("CLEANUP=translate-only", "CLEANUP_STYLE=formal", "CLEANUP_TIMEOUT_SEC=3",
                     'CUSTOM_THING="keep me"'):
            self.assertIn(line, raw)
        self.assertNotIn("RESTORE_CLIPBOARD", raw)               # read only: never written by Linux

    def test_cleanup_applies_matrix(self):
        for mode, take, expected in (("on", "dictate", True), ("on", "translate", True),
                                     ("translate-only", "dictate", False), ("translate-only", "translate", True),
                                     ("off", "translate", False), ("garbage", "translate", False)):
            self.assertEqual(core.cleanup_applies(mode, take), expected, (mode, take))


class GS6QAShortcutReadTests(GS6QABase):
    def write_state(self, chords, **extra):
        path = core.shortcuts_state_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(dict({"mode": "hold", "chords": chords}, **extra), f)

    def test_a_refused_chord_is_logged_once_across_polls(self):
        self.write_state({"dictate": "Ctrl+V", "translate": "Meta+Alt+T"})
        for _ in range(5):
            state = core.read_shortcuts_state()
        self.assertEqual(state["chords"], {"dictate": "Meta+Alt+D", "translate": "Meta+Alt+T"})
        self.assertEqual(self.log_text().count("dictate shortcut Ctrl+V is refused"), 1)

    def test_both_refused_get_both_defaults(self):
        self.write_state({"dictate": "Shift+D", "translate": "Ctrl+C"})
        self.assertEqual(core.read_shortcuts_state()["chords"],
                         {"dictate": "Meta+Alt+D", "translate": "Meta+Alt+T"})

    def test_a_default_taken_by_the_other_key_in_another_spelling_is_dropped(self):
        self.write_state({"dictate": "Shift+D", "translate": "alt+meta+d"})
        self.assertEqual(core.read_shortcuts_state()["chords"], {"translate": "alt+meta+d"})

    def test_f_keys_and_print_keep_any_modifier(self):
        for chord in ("Shift+F8", "Ctrl+Shift+F5", "Meta+F12", "Shift+Print", "F8"):
            with self.subTest(chord=chord):
                core._LOGGED_ONCE.clear()
                self.write_state({"dictate": chord, "translate": "Meta+Alt+T"})
                self.assertEqual(core.read_shortcuts_state()["chords"]["dictate"], chord)
                self.assertNotIn("refused", self.log_text())

    def test_every_refusal_vector_is_refused_on_reading_too(self):
        with open(os.path.join(HERE, "..", "testdata", "chords.json"), encoding="utf-8") as f:
            vectors = json.load(f)["refusals"]
        for case in vectors:
            if case["linux"] is None:
                continue
            with self.subTest(chord=case["text"]):
                self.write_state({"dictate": case["text"], "translate": "Meta+Alt+T"})
                self.assertEqual(core.read_shortcuts_state()["chords"]["dictate"], "Meta+Alt+D")


class GS6QAClipboardTests(GS6QABase):
    def test_the_default_delays_are_1_0_and_1_5_seconds(self):
        # Review W4 (fix round): longer than the Mac's 0.4 s on purpose — a Linux Ctrl+V lands later.
        seen = []
        clip = FakeClipboard()
        keeper = core.ClipboardKeeper(clip, logger=quiet, schedule=lambda secs, fn: seen.append(secs) or fn)
        keeper.prepare()
        clip.content = "dictated"
        keeper.pasted("dictated")
        keeper.prepare()
        keeper.pasted("dictated", portal=True)
        self.assertEqual(seen, [1.0, 1.5])
        self.assertEqual((core.CLIPBOARD_RESTORE_DELAY, core.CLIPBOARD_RESTORE_DELAY_PORTAL), (1.0, 1.5))

    def test_a_real_timer_restores_and_logs_no_contents(self):
        lines = []
        clip = FakeClipboard(content="owner secret clipboard")
        keeper = core.ClipboardKeeper(clip, logger=lambda m, **_k: lines.append(str(m)), delay=0.05)
        keeper.prepare()
        clip.content = "dictated words"
        keeper.pasted("dictated words")
        deadline = time.monotonic() + 2
        while clip.content != "owner secret clipboard" and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertEqual(clip.content, "owner secret clipboard")
        # a changed clipboard and a failed restore log no contents either
        keeper.prepare()
        clip.content = "dictated words"
        keeper.pasted("dictated words")
        clip.content = "a newer copy"
        time.sleep(0.2)
        self.assertEqual(clip.content, "a newer copy")
        clip.restore = lambda snap: False
        keeper.prepare()
        clip.content = "dictated words"
        keeper.pasted("dictated words")
        time.sleep(0.2)
        joined = "\n".join(lines)
        self.assertIn("clipboard restored", joined)
        self.assertIn("changed meanwhile", joined)
        self.assertIn("could not restore", joined)
        for secret in ("owner secret", "dictated words", "a newer copy"):
            self.assertNotIn(secret, joined)

    def test_restore_off_means_the_gui_builds_engines_without_a_keeper(self):
        try:
            import gi                                    # noqa: F401
        except ImportError:
            self.skipTest("PyGObject is not installed — the GUI helpers need GTK3")
        app = app_module()
        keeper = core.ClipboardKeeper(FakeClipboard(), logger=quiet)
        for flag, expected in ((True, keeper), (False, None)):
            host = SimpleNamespace(config=core.Config(app_url="http://127.0.0.1:8010", restore_clipboard=flag),
                                   keeper=keeper, _log=quiet, _notify=quiet, _clipboard_set=lambda t: True)
            engine = app.DictateApp._new_engine(host, "dictate")
            self.assertIs(engine.keeper, expected)


class GS6QARealRecordingTests(GS6QABase):
    """QA_RECORDINGS=dir of 16 kHz WAVs (converted from ~/Downloads in Docker; never committed). Each one goes through
    the real engine as the recorder's output, against FakeApp (no model, no key): the upload is the recording byte
    for byte, clean-up on and off, and the log never holds the sample transcript or the password."""

    def recordings(self):
        folder = os.environ.get("QA_RECORDINGS", "")
        found = sorted(os.path.join(folder, n) for n in os.listdir(folder) if n.endswith(".wav")) if folder and \
            os.path.isdir(folder) else []
        if not found:
            self.skipTest("QA_RECORDINGS not set (a real-recording run is manual)")
        return found

    def install_recorder(self, wav):
        stub = os.path.join(self.box.bin, "pw-record")
        with open(stub, "w", encoding="utf-8") as f:
            f.write("#!/usr/bin/env python3\nimport shutil, signal, sys, time\n"
                    "out = [a for a in sys.argv[1:] if not a.startswith('-')][-1]\n"
                    f"shutil.copyfile({wav!r}, out)\n"
                    "signal.signal(signal.SIGINT, lambda *_: sys.exit(0))\n"
                    "signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))\n"
                    "while True:\n    time.sleep(0.05)\n")
        os.chmod(stub, 0o755)

    def test_real_recordings_through_the_core(self):
        for wav in self.recordings():
            with open(wav, "rb") as f:
                audio = f.read()
            for cleanup, status in (("off", 200), ("on", 200), ("on", 504), ("on", 409)):
                with self.subTest(wav=os.path.basename(wav), cleanup=cleanup, status=status):
                    open(self.box.typed, "w").close()
                    self.install_recorder(wav)
                    with core.FakeApp(text=QA_SPOKEN, cleanup_code=status,
                                      cleanup_payload=None if status == 200 else {"code": "x"}) as fake:
                        self.make_config(fake.url, password=QA_PASSWORD)
                        with open(core.config_path(), "a", encoding="utf-8") as f:
                            f.write(f"CLEANUP={cleanup}\n")
                        engine, result = self.take(fake)
                        posted = [r for r in fake.requests if r["path"] == "/v1/audio/transcriptions"][-1]
                        self.assertIn(audio, posted["body"])           # the recording, byte for byte
                        expected = ("[cleaned] " + QA_SPOKEN) if (cleanup, status) == ("on", 200) else QA_SPOKEN
                        self.assertEqual(self.read(self.box.typed), expected)
                        raw = cleanup == "on" and status != 200
                        self.assertEqual(result.outcome, "done-typed-raw" if raw else "done-typed")
                        self.assertFalse(os.path.exists(engine.wav_path))   # the take is cleaned up
                        self.assert_clean_log(QA_SPOKEN, QA_PASSWORD)


# --------------------------------------------------------------------------- GS-6 QA repros (fixed in the fix round)
# Moved verbatim from test_gs6_qa_bugs.py (QA-1, QA-3, QA-4): each failed before its fix.
WAYLAND = {"WAYLAND_DISPLAY": "wayland-0"}


def qa_which(name):
    return "/usr/bin/" + name


class QADone:
    def __init__(self, code=0, out=b""):
        self.returncode, self.stdout = code, out


class QAFakeWl:
    """wl-paste / wl-copy as `SystemClipboard(run=...)` sees them. `hang` = calls that time out (owner not answering)."""

    def __init__(self, content=b"owner's words", hang=()):
        self.content, self.hang, self.calls = content, set(hang), []

    def __call__(self, argv, **kw):
        self.calls.append(list(argv))
        key = " ".join(argv[:2])
        if key in self.hang:
            raise subprocess.TimeoutExpired(argv, core.CLIPBOARD_TOOL_TIMEOUT)
        if argv[:2] == ["wl-paste", "--list-types"]:
            return QADone(0, b"text/plain;charset=utf-8\n")
        if argv[0] == "wl-paste":
            return QADone(0, self.content)
        if argv[:2] == ["wl-copy", "--clear"]:
            self.content = b""
            return QADone(0)
        if argv[0] == "wl-copy":
            self.content = kw.get("input", b"")
            return QADone(0)
        return QADone(1)


class GS6QAClipboardReadFailureTests(unittest.TestCase):
    """BUG QA-1: a clipboard that could not be READ (wl-paste timed out or failed) is taken for an EMPTY clipboard,
    so after the paste the keeper 'restores' emptiness (`wl-copy --clear`) instead of leaving the clipboard alone."""

    def test_a_read_timeout_is_not_an_empty_clipboard(self):
        clip = core.SystemClipboard(run=QAFakeWl(hang={"wl-paste --list-types"}), which=qa_which, environ=WAYLAND)
        self.assertIsNone(clip.snapshot(), "a timed-out read must mean 'unknown' (None), not 'empty' ([])")

    def test_an_unreadable_clipboard_is_never_cleared_after_a_paste(self):
        wl = QAFakeWl(hang={"wl-paste --list-types"})
        clip = core.SystemClipboard(run=wl, which=qa_which, environ=WAYLAND)
        timers = []
        keeper = core.ClipboardKeeper(clip, logger=lambda *_a, **_k: None,
                                      schedule=lambda secs, fn: timers.append(fn) or fn)
        keeper.prepare()                                  # the owner's clipboard does not answer in 2 s
        wl.hang.clear()
        wl.content = b"dictated words"                    # our text went on and was pasted
        keeper.pasted("dictated words")
        for fire in timers:
            fire()
        self.assertNotIn(["wl-copy", "--clear"], wl.calls, "the clipboard was cleared")
        self.assertEqual(wl.content, b"dictated words")


class GS6QACleanupCallTests(unittest.TestCase):
    """BUG QA-2 (low): `CleanupCall.stop()` before `wait()` still sends the request (a text-model call nobody reads)."""

    def test_a_call_stopped_before_it_started_sends_nothing(self):
        sent = []

        def request(_config, body, _wait):
            sent.append(body)
            return core.CleanupResult("cleaned", text="late")

        call = core.CleanupCall(core.Config(), "words", "light", None, 15, request=request)
        self.assertTrue(call.stop("as-spoken"))
        self.assertEqual(call.wait().kind, "as-spoken")
        time.sleep(0.2)
        self.assertEqual(sent, [], "a stopped clean-up still POSTed /v1/text/cleanup")


class GS6QAAsSpokenWindowTests(unittest.TestCase):
    """BUG QA-3 (low): between `_transition('cleaning-up')` and the CleanupCall being created, As spoken (and a new
    press dropping a Retry clean-up) returns False and is lost — the pill already shows the button."""

    def test_as_spoken_right_after_cleaning_up_appears_is_not_lost(self):
        engine = core.TakeEngine(core.Config(), notifier=lambda *a, **k: None, logger=lambda *a, **k: None)
        gate, entered = threading.Event(), threading.Event()
        original = engine._cleanup_call

        def slow_cleanup_call(text, language):
            entered.set()
            gate.wait(2)                                   # the GUI ticker sees `cleaning-up` here
            return original(text, language)

        engine._cleanup_call = slow_cleanup_call
        engine._cleanup_request = lambda *_a: (time.sleep(1.0), core.CleanupResult("cleaned", text="cleaned"))[1]
        box = {}
        worker = threading.Thread(target=lambda: box.setdefault("r", engine._clean_up("spoken", None, 0.0)))
        worker.start()
        entered.wait(2)
        self.assertEqual(engine.state, "cleaning-up")
        pressed = engine.paste_as_spoken()
        gate.set()
        worker.join(3)
        self.assertTrue(pressed, "As spoken was pressed while the pill showed it, and was ignored")
        self.assertEqual(box["r"].text, "spoken")




class GS6FixRoundTests(SandboxCase):
    """Fix round (coordinator, 30 Oct): review W1–W6, S1–S3, the QA cosmetics."""

    def test_w1_any_unreadable_answer_is_unknown_never_empty(self):
        for code in (1, -1):
            run = lambda argv, **kw: SimpleNamespace(returncode=code, stdout=b"")      # noqa: E731
            clip = core.SystemClipboard(run=run, which=qa_which, environ=WAYLAND)
            self.assertIsNone(clip.types())
            self.assertIsNone(clip.snapshot())
            self.assertIsNone(clip.text())

        def oserror(argv, **kw):
            raise OSError("gone")
        self.assertIsNone(core.SystemClipboard(run=oserror, which=qa_which, environ=WAYLAND).snapshot())

    def test_w3_a_password_manager_entry_is_never_read_or_restored(self):
        wl = QAFakeWl()
        wl_types = lambda argv, **kw: (QADone(0, b"text/plain\nx-kde-passwordManagerHint\n")   # noqa: E731
                                       if argv[:2] == ["wl-paste", "--list-types"] else wl(argv, **kw))
        clip = core.SystemClipboard(run=wl_types, which=qa_which, environ=WAYLAND)
        snap = clip.snapshot()
        self.assertTrue(snap.private)
        self.assertNotIn(["wl-paste", "--no-newline", "--type", "text/plain"], wl.calls)
        lines, timers = [], []
        keeper = core.ClipboardKeeper(clip, logger=lambda m, **_k: lines.append(m),
                                      schedule=lambda secs, fn: timers.append(fn) or fn)
        keeper.prepare()
        keeper.pasted("dictated")
        self.assertEqual(timers, [])
        self.assertIn("paste: not restoring a password-manager entry", lines)

    def test_main_thread_guard_takes_no_snapshot_on_the_main_thread(self):
        clip = FakeClipboard()
        reads = []
        clip.snapshot = lambda: reads.append(1) or core.ClipboardSnapshot([("text/plain", b"x")])
        timers = []
        keeper = core.ClipboardKeeper(clip, logger=quiet, main_thread_guard=True,
                                      schedule=lambda secs, fn: timers.append(fn) or fn)
        keeper.prepare()                          # this test runs on the main thread
        keeper.pasted("dictated")
        self.assertEqual((reads, timers), ([], []))
        worker = threading.Thread(target=keeper.prepare)
        worker.start()
        worker.join(2)
        self.assertEqual(reads, [1])              # off the main thread it reads as usual
        keeper.prepare()                          # already prepared by the worker: kept, no read here
        clip.content = "dictated"
        keeper.pasted("dictated")
        self.assertEqual(len(timers), 1)

    def test_s3_a_new_paste_while_the_clipboard_is_read_wins(self):
        clip = FakeClipboard()
        timers = []
        keeper = core.ClipboardKeeper(clip, logger=quiet, schedule=lambda secs, fn: timers.append(fn) or fn)
        keeper.prepare()
        clip.content = "first"
        keeper.pasted("first")
        original_text = clip.text

        def text_then_new_paste():
            clip.text = original_text
            keeper.prepare()                      # a second take starts while the first restore reads
            return original_text()
        clip.text = text_then_new_paste
        timers[0]()
        self.assertEqual(clip.restored, [])       # the first restore stood down

    def test_w5_a_stale_failed_wav_is_never_sent(self):
        os.makedirs(core.state_dir(), exist_ok=True)
        with open(core.failed_wav_path(), "wb") as f:
            f.write(b"RIFF" + b"\0" * 4000)      # left by another take / an older run
        with core.FakeApp() as fake:
            engine = core.TakeEngine(self.make_config(fake.url), notifier=quiet, logger=quiet)
            engine.state = "app-unreachable"
            self.assertFalse(engine.can_retry)
            self.assertIsNone(engine.retry())
            self.assertFalse(any(r["method"] == "POST" for r in fake.requests))

    def test_w5_a_kept_text_retry_deletes_the_failed_wav(self):
        with core.FakeApp(text="ready words") as fake:
            engine = core.TakeEngine(self.make_config(fake.url), notifier=quiet, logger=quiet)
            engine.start()
            text = engine.finish()
            engine.complete_delivery(text, None)          # typing-failed: the WAV is kept too
            self.assertTrue(os.path.exists(core.failed_wav_path()))
            done = engine.deliver(engine.retry())
            self.assertEqual(done.outcome, "done-typed")
            self.assertFalse(os.path.exists(core.failed_wav_path()))
            self.assertIsNone(engine.retry())             # nothing left to re-send

    def test_w5_a_retry_that_fails_again_can_be_retried(self):
        with core.FakeApp(code=503, payload={"error": {"message": "worker offline"}}) as fake:
            engine = core.TakeEngine(self.make_config(fake.url), notifier=quiet, logger=quiet)
            engine.start()
            self.assertEqual(engine.finish().outcome, "worker-offline")
            self.assertEqual(engine.retry().outcome, "worker-offline")
            self.assertTrue(engine.can_retry)
            fake.code, fake.payload = 200, None
            self.assertEqual(engine.retry().outcome, "text")

    def test_s2_a_drop_that_loses_the_race_is_not_a_drop(self):
        engine = core.TakeEngine(core.Config(), notifier=quiet, logger=quiet)
        engine.state, engine.kept_raw = "done-pasted-raw", "spoken"
        gate = threading.Event()
        engine._cleanup_request = lambda *_a: (gate.wait(5), core.CleanupResult("cleaned", text="clean"))[1]
        box = {}
        worker = threading.Thread(target=lambda: box.setdefault("r", engine.retry_cleanup(engine.config)))
        worker.start()
        deadline = time.monotonic() + 5
        while engine._call is None and time.monotonic() < deadline:
            time.sleep(0.01)
        call = engine._call
        gate.set()
        call._done.wait(2)                         # the answer won
        self.assertFalse(engine.cancel_retry_cleanup())
        worker.join(2)
        self.assertEqual(box["r"].outcome, "cleaned-copy")

    def test_a_non_string_chord_falls_back_to_the_default(self):
        path = os.path.join(self.box.root, "shortcuts.json")
        for value in (5, ["Ctrl", "D"], {"key": "D"}, True):
            with self.subTest(value=value):
                with open(path, "w", encoding="utf-8") as f:
                    json.dump({"mode": "hold", "chords": {"dictate": value, "translate": "Ctrl+Alt+T"}}, f)
                self.assertEqual(core.read_shortcuts_state(path)["chords"],
                                 {"dictate": "Meta+Alt+D", "translate": "Ctrl+Alt+T"})
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"mode": "hold", "chords": {"dictate": None, "translate": "Ctrl+Alt+T"}}, f)
        self.assertEqual(core.read_shortcuts_state(path)["chords"], {"translate": "Ctrl+Alt+T"})


class GS6FixRoundGuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            import gi                                    # noqa: F401
        except ImportError:
            raise unittest.SkipTest("PyGObject is not installed — the GUI helpers need GTK3")
        cls.app = app_module()

    def host(self, engine, state="app-unreachable"):
        calls = []
        host = SimpleNamespace(state=state, engine=engine, config=core.Config(app_url="http://127.0.0.1:8010"),
                               config_error="", last_mode="dictate", calls=calls, _message="", _hide_at=0.0,
                               _transcribe_started=0.0, _last_transcribe_second=-1, _cleanup_retry=False)
        for name in ("_load_config", "_show_pill", "_refresh_pill", "_refresh_tray", "_start_ticker"):
            setattr(host, name, (lambda n: lambda *a, **k: calls.append(n))(name))
        host._log = quiet
        host._new_engine = lambda mode: engine
        return host

    def test_qa2_retry_runs_on_a_worker_and_finishes_on_the_loop(self):
        app = self.app
        main = threading.current_thread()
        seen = {}

        class Engine:
            last_transcript = ""

            def retry(self, mode, current):
                seen["thread"] = threading.current_thread()
                seen["current"] = current
                return core.Result("text", text="again")

        engine = Engine()
        host = self.host(engine)
        idle = []
        host._retry_done = lambda *a: app.DictateApp._retry_done(host, *a)
        host._deliver_or_apply = lambda result: host.calls.append(("deliver", result.text))
        with mock.patch.object(app.GLib, "idle_add", side_effect=lambda fn, *a: idle.append((fn, a))):
            app.DictateApp.retry_take(host)
            deadline = time.monotonic() + 3
            while not idle and time.monotonic() < deadline:
                time.sleep(0.01)
        self.assertEqual(host.state, "transcribing")       # the pill says so while the worker runs
        self.assertIsNot(seen["thread"], main)
        self.assertEqual(seen["thread"].name, "dictate-post")
        self.assertIs(seen["current"], host.config)
        fn, args = idle[0]
        fn(*args)
        self.assertIn(("deliver", "again"), host.calls)

    def test_qa2_a_retry_with_nothing_kept_starts_a_new_take(self):
        app = self.app
        engine = SimpleNamespace(last_transcript="", retry=lambda mode, current: None)
        host = self.host(engine)
        host.start_take = lambda mode: host.calls.append(("start", mode, host.state))
        app.DictateApp._retry_done(host, engine, None, None)
        self.assertIn(("start", "dictate", "idle"), host.calls)

    def test_qa2_a_crashing_retry_never_leaves_the_pill_on_transcribing(self):
        app = self.app

        def boom(mode, current):
            raise RuntimeError("x")
        engine = SimpleNamespace(last_transcript="", retry=boom)
        host = self.host(engine)
        host._retry_done = lambda *a: None
        idle = []
        with mock.patch.object(app.GLib, "idle_add", side_effect=lambda fn, *a: idle.append(a)):
            app.DictateApp.retry_take(host)
            deadline = time.monotonic() + 3
            while not idle and time.monotonic() < deadline:
                time.sleep(0.01)
        self.assertEqual(idle[0][1].outcome, "http-error")

    def test_s1_a_crashing_retry_cleanup_still_reports_back(self):
        app = self.app

        def boom(current):
            raise RuntimeError("x")
        engine = SimpleNamespace(can_retry_cleanup=True, retry_cleanup=boom, state="done-pasted-raw")
        host = self.host(engine, state="done-pasted-raw")
        host._enter_cleaning = lambda: setattr(host, "state", "cleaning-up")
        host._retry_cleanup_done = lambda *a: app.DictateApp._retry_cleanup_done(host, *a)
        idle = []
        with mock.patch.object(app.GLib, "idle_add", side_effect=lambda fn, *a: idle.append((fn, a))):
            self.assertTrue(app.DictateApp.retry_cleanup_take(host))
            deadline = time.monotonic() + 3
            while not idle and time.monotonic() < deadline:
                time.sleep(0.01)
        fn, args = idle[0]
        fn(*args)
        self.assertEqual((host.state, host._cleanup_retry), ("done-pasted-raw", False))

    def test_the_app_keeper_never_reads_on_the_gtk_loop(self):
        with open(APP_FILE, encoding="utf-8") as f:
            self.assertIn("main_thread_guard=True", f.read())


# --------------------------------------------------------------------------- P5 S10: call recording (engine half)
def _tone(count: int, value: int = 1000) -> list:
    return [value] * count


def _pcm_of(path: str) -> list:
    """The samples of a mono WAV, read the way an uploader would (past its `data` chunk header)."""
    with open(path, "rb") as handle:
        data = handle.read()
    offset = core.wav_data_offset(data[:4096])
    return list(array.array("h", data[offset:len(data) - (len(data) - offset) % 2]))


def _parse_form(headers: dict, body: bytes) -> list:
    """[(field name, filename or None, bytes)] of a multipart request, in order."""
    import email
    from email import policy
    message = email.message_from_bytes(
        b"Content-Type: " + headers["content-type"].encode() + b"\r\n\r\n" + body, policy=policy.HTTP)
    return [(part.get_param("name", header="content-disposition"), part.get_filename(), part.get_payload(decode=True))
            for part in message.iter_parts()]


PACTL_SOURCE_OUTPUTS = [
    {"index": 11, "corked": False, "properties": {"application.process.binary": "zoom", "application.name": "ZOOM VoiceEngine",
                                                  "application.process.id": "4242", "object.serial": "501"}},
    {"index": 12, "corked": True, "properties": {"application.process.binary": "firefox", "application.name": "Firefox"}},
    {"index": 13, "corked": False, "properties": {"application.process.binary": "pw-record", "application.name": "pw-record"}},
    {"index": 14, "corked": False, "properties": {"application.process.binary": "gnome-sound-recorder"}},
]
PACTL_SINK_INPUTS = [
    {"index": 21, "corked": False, "properties": {"application.process.binary": "zoom", "application.process.id": "4242",
                                                  "object.serial": "777"}},
    {"index": 22, "corked": False, "properties": {"application.process.binary": "electron", "application.name": "Teams",
                                                  "application.process.id": "99", "object.serial": "800"}},
    {"index": 23, "corked": False, "properties": {"application.process.binary": "Chrome", "object.serial": "801"}},
]


class CallsEngineBase(SandboxCase):
    def setUp(self):
        super().setUp()
        self.root = os.path.join(self.box.root, "calls")

    def only_stubs_on_path(self, **scripts) -> str:
        """A PATH holding nothing but stub binaries: a test can never reach a real pw-record or pactl."""
        bindir = os.path.join(self.box.root, "stubs")
        os.makedirs(bindir, exist_ok=True)
        for name, body in scripts.items():
            path = os.path.join(bindir, name.replace("_", "-"))
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(body)
            os.chmod(path, 0o755)
        os.environ["PATH"] = bindir
        return bindir

    def make_call(self, call_id: str, *, you=None, others=(), **meta) -> str:
        folder = os.path.join(self.root, call_id)
        core.private_dir(folder)
        _write_wav(os.path.join(folder, "you.wav"), you if you is not None else _tone(16000))
        for offset_ms, samples in others:
            _write_wav(os.path.join(folder, f"others-{offset_ms}.wav"), samples)
        core.write_call_meta(folder, {"call_id": call_id, "started_at": "2026-11-18T10:00:00+01:00", "app": "zoom",
                                      "tap": "app", "event": None, "marks": [], **meta})
        return folder


class CallsDetectionTests(CallsEngineBase):
    def test_the_allowlist_is_matched_by_binary_then_by_name_casefolded(self):
        self.assertEqual(core.meeting_app_for("Zoom", "").id, "zoom")
        self.assertEqual(core.meeting_app_for("electron", "Teams").id, "teams")       # Electron reports "electron"
        self.assertEqual(core.meeting_app_for("google-chrome", "").id, "chrome")
        self.assertTrue(core.meeting_app_for("chromium", "").is_browser)
        self.assertIsNone(core.meeting_app_for("gnome-sound-recorder", "Sound Recorder"))
        self.assertIsNone(core.meeting_app_for("pw-record", "pw-record"))               # our own recorder never matches
        self.assertEqual(core.MEETING_APP_IDS, ("zoom", "teams", "webex", "slack", "discord", "chrome", "edge",
                                                "firefox", "brave", "vivaldi", "opera"))
        self.assertEqual(core.meeting_app_for("vivaldi-bin", "").id, "vivaldi")

    def test_streams_become_one_user_per_allowlisted_app(self):
        users = core.parse_audio_users(PACTL_SOURCE_OUTPUTS, PACTL_SINK_INPUTS)
        by_id = {core.meeting_app_for(u["binary"], u["name"]).id: u for u in users}
        self.assertEqual(sorted(by_id), ["chrome", "teams", "zoom"])
        self.assertEqual((by_id["zoom"]["input"], by_id["zoom"]["output"], by_id["zoom"]["pid"], by_id["zoom"]["serials"]),
                         (True, True, 4242, ["777"]))
        self.assertEqual((by_id["teams"]["input"], by_id["teams"]["output"], by_id["teams"]["serials"]),
                         (False, True, ["800"]))              # only a sink-input: the call app is not on the mic
        self.assertEqual(by_id["chrome"]["serials"], ["801"])
        self.assertEqual(core.parse_audio_users("not a list", None), [])
        self.assertEqual(core.parse_audio_users([{"properties": "bad"}, 7], []), [])

    def test_pactl_output_is_read_and_a_missing_or_broken_pactl_is_none(self):
        data = os.path.join(self.box.root, "data")
        os.makedirs(data)
        for name, rows in (("source-outputs", PACTL_SOURCE_OUTPUTS), ("sink-inputs", PACTL_SINK_INPUTS)):
            with open(os.path.join(data, name), "w", encoding="utf-8") as handle:
                json.dump(rows, handle)
        script = f'#!/bin/sh\ncase "$*" in\n  *source-outputs*) /bin/cat {data}/source-outputs;;\n' \
                 f'  *sink-inputs*) /bin/cat {data}/sink-inputs;;\n  get-default-sink) echo sink-example;;\nesac\n'
        self.only_stubs_on_path(pactl=script)
        self.assertEqual(len(core.list_audio_users()), 3)
        self.assertEqual(core.default_sink(), "sink-example")
        with open(os.path.join(data, "sink-inputs"), "w", encoding="utf-8") as handle:
            handle.write("{not json")
        self.assertIsNone(core.list_audio_users())
        self.only_stubs_on_path()
        os.unlink(os.path.join(self.box.root, "stubs", "pactl"))
        self.assertIsNone(core.list_audio_users())              # no pactl: the Calls page says "needs pactl"


class CallsStoreTests(CallsEngineBase):
    def test_a_streaming_header_is_repaired_from_the_file_size(self):
        path = os.path.join(self.box.root, "crash.wav")
        _write_wav(path, _tone(100))
        with open(path, "r+b") as handle:                        # what pw-record leaves when it is killed
            handle.seek(4)
            handle.write(b"\xff\xff\xff\xff")
            handle.seek(40)
            handle.write(b"\x00\x00\x00\x00")
            handle.seek(0, 2)
            handle.write(b"\x01")                                # a torn last sample
        self.assertTrue(core.repair_wav_header(path))
        with open(path, "rb") as handle:
            data = handle.read()
        self.assertEqual(int.from_bytes(data[40:44], "little"), 200)
        self.assertEqual(int.from_bytes(data[4:8], "little"), 36 + 200)
        self.assertEqual(_pcm_of(path)[:3], [1000, 1000, 1000])
        self.assertFalse(core.repair_wav_header(os.path.join(self.box.root, "missing.wav")))

    def test_others_are_laid_at_their_offsets_with_silence_in_the_gap_and_at_the_end(self):
        folder = self.make_call("c1", you=_tone(9000), others=[(0, _tone(100, 1000)), (500, _tone(50, 2000))])
        you, others = core.call_wavs(folder)
        self.assertEqual([offset for offset, _ in others], [0, 500])
        out = os.path.join(self.box.root, "others.wav")
        core.assemble_others(others, 9000 * 2, out)
        samples = _pcm_of(out)
        self.assertEqual(len(samples), 9000)                      # padded to the You length
        self.assertEqual((samples[0], samples[99], samples[100], samples[7999]), (1000, 1000, 0, 0))
        self.assertEqual((samples[8000], samples[8049], samples[8050]), (2000, 2000, 0))
        core.assemble_others([], 400, out)                        # no Others file at all: silence, still a valid WAV
        self.assertEqual(_pcm_of(out), [0] * 200)

    def test_call_ids_are_validated_and_never_leave_the_folder(self):
        folder = self.make_call("c1700000000")
        for bad in ("", "..", "../c1", "a/b", "c1;rm", "x" * 65, None, 5):
            self.assertFalse(core.valid_call_id(bad), repr(bad))
            self.assertFalse(core.delete_call(self.root, bad))
            self.assertFalse(core.upload_call(self.make_config("http://127.0.0.1:1"), self.root, bad).ok)
        outside = os.path.join(self.box.root, "outside")
        os.makedirs(outside)
        os.symlink(outside, os.path.join(self.root, "c2"))       # a planted symlink is not a call folder
        self.assertFalse(core.delete_call(self.root, "c2"))
        self.assertTrue(os.path.isdir(outside))
        self.assertEqual([row["id"] for row in core.pending_calls(self.root)], ["c1700000000"])
        self.assertTrue(core.delete_call(self.root, "c1700000000"))
        self.assertFalse(os.path.exists(folder))

    def test_pending_calls_are_the_folders_with_audio_oldest_first(self):
        self.make_call("c2", started_at="2026-11-18T11:00:00+01:00", event={"title": "Sync"})
        self.make_call("c1", started_at="2026-11-18T09:00:00+01:00")
        core.private_dir(os.path.join(self.root, "c3"))           # an empty folder is not a call
        rows = core.pending_calls(self.root)
        self.assertEqual([row["id"] for row in rows], ["c1", "c2"])
        self.assertEqual((rows[1]["title"], rows[1]["app"]), ("Sync", "zoom"))

    def test_marks_are_added_to_call_json_atomically(self):
        folder = self.make_call("c1")
        self.assertTrue(core.add_call_mark(folder, 12.34))
        self.assertTrue(core.add_call_mark(folder, 20))
        self.assertEqual(core.read_call_meta(folder)["marks"], [{"t": 12.3, "note": ""}, {"t": 20.0, "note": ""}])
        self.assertFalse(core.add_call_mark(os.path.join(self.root, "nope"), 1))


_ARGV_STUB = "#!{python}\nimport os, sys\nwith open(os.environ['STUB_LOG'], 'a') as f:\n    f.write(' '.join(sys.argv[1:]) + '\\n')\n"


class CallsRecordingTests(CallsEngineBase):
    def stub_tools(self, setpriv: bool = True):
        log = os.path.join(self.box.root, "argv.log")
        os.environ["STUB_LOG"] = log
        scripts = {"pw_record": _ARGV_STUB.format(python=sys.executable) + core._STUB_PW_RECORD.split("\n", 1)[1],
                   "pactl": "#!/bin/sh\n[ \"$1\" = get-default-sink ] && echo sink-example\n"}
        if setpriv:
            scripts["setpriv"] = "#!/bin/sh\necho \"setpriv $*\" >> \"$STUB_LOG\"\nshift 2\nexec \"$@\"\n"
        self.only_stubs_on_path(**scripts)
        return log

    def argv_lines(self, log: str) -> list:
        with open(log, encoding="utf-8") as handle:
            return handle.read().splitlines()

    def test_the_app_stream_is_recorded_by_its_serial_and_the_mic_by_its_node(self):
        log = self.stub_tools()
        recording = core.CallRecording("c1", root=self.root, app=core.meeting_app("zoom"), tap="app", mic="mic-example",
                                       serials=["777"])
        recording.start()
        try:
            lines = self.argv_lines(log)
            self.assertEqual(len([line for line in lines if line.startswith("setpriv --pdeathsig INT")]), 2)
            mic = next(line for line in lines if "you.wav" in line and not line.startswith("setpriv"))
            others = next(line for line in lines if "others-" in line and not line.startswith("setpriv"))
            self.assertEqual(mic, f"--format=s16 --rate=16000 --channels=1 --target mic-example "
                                  f"{self.root}/c1/you.wav")
            self.assertRegex(others, r"^--format=s16 --rate=16000 --channels=1 --target 777 -P node\.dont-reconnect=true "
                                     + re.escape(self.root) + r"/c1/others-\d+\.wav$")
            folder = os.path.join(self.root, "c1")
            self.assertEqual(stat.S_IMODE(os.stat(self.root).st_mode), 0o700)
            self.assertEqual(stat.S_IMODE(os.stat(folder).st_mode), 0o700)
            for name in os.listdir(folder):
                self.assertEqual(stat.S_IMODE(os.stat(os.path.join(folder, name)).st_mode), 0o600, name)
            meta = core.read_call_meta(folder)
            self.assertEqual((meta["call_id"], meta["app"], meta["tap"], meta["event"], meta["marks"]),
                             ("c1", "zoom", "app", None, []))
            self.assertRegex(meta["started_at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d$")
            you_db, others_db = recording.levels()
            self.assertTrue(-30 < you_db < 0 and -30 < others_db < 0)
            self.assertTrue(recording.add_mark())
            self.assertEqual(len(core.read_call_meta(folder)["marks"]), 1)
            recording.retarget(["777"])                           # the same stream: nothing restarts
            self.assertEqual(len(core.call_wavs(folder)[1]), 1)
            recording.retarget(["888"])                           # a new stream: a new others-<ms>.wav
            self.assertEqual(len(core.call_wavs(folder)[1]), 2)
            self.assertIn("--target 888 -P node.dont-reconnect=true", self.argv_lines(log)[-1])
        finally:
            recording.stop()
        self.assertEqual([n for n in os.listdir(os.path.join(self.root, "c1")) if n.endswith(".out")], [])

    def test_a_manual_call_or_an_ambiguous_app_records_the_default_sink_monitor(self):
        log = self.stub_tools(setpriv=False)
        for serials, app, tap in (([], None, "all"), (["1", "2"], core.meeting_app("chrome"), "app"),
                                  (["777"], core.meeting_app("zoom"), "all")):
            shutil.rmtree(self.root, ignore_errors=True)
            open(log, "w").close()
            recording = core.CallRecording("c1", root=self.root, app=app, tap=tap, serials=serials)
            recording.start()
            recording.stop()
            others = next(line for line in self.argv_lines(log) if "others-" in line)
            self.assertIn("--target sink-example -P stream.capture.sink=true", others, (serials, tap))
            self.assertNotIn("--target mic", self.argv_lines(log)[0])      # empty MIC_DEVICE: the system default

    def test_start_failures_are_errors_not_silence(self):
        self.only_stubs_on_path()
        with self.assertRaises(core.MissingTool):
            core.CallRecording("c1", root=self.root).start()
        self.stub_tools()
        os.unlink(os.path.join(self.box.root, "stubs", "pactl"))     # nothing to record Others from
        with self.assertRaises(core.RecorderError):
            core.CallRecording("c1", root=self.root).start()
        self.assertRaises(ValueError, core.CallRecording, "../c1", root=self.root)


class CallsUploadTests(CallsEngineBase):
    EVENT = {"ical_uid": "uid-example", "starts_at": "2026-11-18T10:00:00+01:00", "title": "Weekly sync",
             "attendees": [{"name": "Alex Example", "email": "alex@example.com"}]}

    def test_the_upload_posts_the_exact_fields_and_deletes_the_folder_only_after_201(self):
        folder = self.make_call("c1", you=_tone(16000), others=[(250, _tone(160, 2000))], event=self.EVENT,
                                marks=[{"t": 3.5, "note": ""}])
        with core.FakeApp() as fake:
            config = self.make_config(fake.url, language="ar", model="cohere")
            result = core.upload_call(config, self.root, "c1")
            post = next(r for r in fake.requests if r["method"] == "POST")
        self.assertEqual((result.ok, result.job_id, result.job_url, result.reason),
                         (True, "job-example-1", "/#/job/job-example-1", ""))
        self.assertFalse(os.path.exists(folder))
        self.assertEqual((post["path"], post["headers"]["content-length"]), ("/api/jobs", str(len(post["body"]))))
        parts = _parse_form(post["headers"], post["body"])
        self.assertEqual([name for name, *_ in parts], ["model", "source", "channels", "recorded_at", "marks", "meeting",
                                                        "language", "file", "file_others"])
        form = {name: value for name, _file, value in parts}
        self.assertEqual((form["model"], form["source"], form["channels"], form["language"]),
                         (b"cohere", b"meeting", b"2", b"ar"))
        self.assertEqual(form["recorded_at"], b"2026-11-18T10:00:00+01:00")
        self.assertEqual(json.loads(form["marks"]), [{"note": "", "t": 3.5}])
        self.assertEqual(form["meeting"].decode(), json.dumps(
            {"detected_app": "zoom", "event": self.EVENT, "platform": "zoom", "title": "Weekly sync"}, sort_keys=True))
        self.assertEqual([filename for _n, filename, _v in parts[-2:]], ["you.wav", "others.wav"])
        self.assertEqual(len(form["file"]), 44 + 32000)
        self.assertEqual(len(form["file_others"]), 44 + 32000)           # padded to the You length
        self.assertEqual(form["file_others"][44 + 250 * 32:44 + 250 * 32 + 2], (2000).to_bytes(2, "little"))

    def test_no_language_field_on_auto_and_no_meeting_extras_for_a_manual_call(self):
        self.make_call("c1", app=None, tap="all")
        with core.FakeApp() as fake:
            core.upload_call(self.make_config(fake.url, language="auto"), self.root, "c1")
            post = next(r for r in fake.requests if r["method"] == "POST")
        form = {name: value for name, _f, value in _parse_form(post["headers"], post["body"])}
        self.assertNotIn("language", form)
        self.assertEqual(form["meeting"], b"{}")

    def test_a_refusal_keeps_the_folder_and_leaves_no_temp_files(self):
        folder = self.make_call("c1")
        with core.FakeApp(jobs_code=500) as fake:
            result = core.upload_call(self.make_config(fake.url), self.root, "c1")
        self.assertEqual((result.ok, result.reason), (False, "the app said no"))
        self.assertEqual(sorted(os.listdir(folder)), ["call.json", "others-0.wav"][:0] or ["call.json", "you.wav"])

    def test_an_unreachable_app_keeps_the_folder(self):
        folder = self.make_call("c1")
        result = core.upload_call(self.make_config(core.closed_port_url()), self.root, "c1")
        self.assertFalse(result.ok)
        self.assertIn("cannot reach the app", result.reason)
        self.assertTrue(os.path.isdir(folder))
        self.assertTrue(core.upload_call(self.make_config(core.closed_port_url()), self.root, "c9").reason)   # no folder

    def test_a_crashed_recording_is_repaired_before_it_is_sent(self):
        folder = self.make_call("c1")
        with open(os.path.join(folder, "you.wav"), "r+b") as handle:
            handle.seek(40)
            handle.write(b"\x00\x00\x00\x00")
        with core.FakeApp() as fake:
            result = core.upload_call(self.make_config(fake.url), self.root, "c1")
            post = next(r for r in fake.requests if r["method"] == "POST")
        self.assertTrue(result.ok)
        form = {name: value for name, _f, value in _parse_form(post["headers"], post["body"])}
        self.assertEqual(len(form["file"]), 44 + 32000)

    def test_meeting_json_drops_what_is_null_and_sorts_keys(self):
        self.assertEqual(core.meeting_json(None, None), "{}")
        self.assertEqual(core.meeting_json(core.meeting_app("chrome"), None), '{"detected_app": "chrome"}')
        self.assertEqual(core.meeting_json(core.meeting_app("slack"), {"title": "Standup"}),
                         '{"detected_app": "slack", "event": {"title": "Standup"}, "platform": "other", "title": "Standup"}')


class CallsServerTests(CallsEngineBase):
    def test_consent_is_read_and_acknowledged_as_the_linux_client(self):
        with core.FakeApp() as fake:
            config = self.make_config(fake.url)
            self.assertIs(core.consent_state(config), False)
            self.assertTrue(core.acknowledge_consent(config))
            self.assertIs(core.consent_state(config), True)
            post = next(r for r in fake.requests if r["method"] == "POST")
            self.assertEqual(json.loads(post["body"]), {"acknowledged": True, "client": "linux"})
        self.assertIsNone(core.consent_state(self.make_config(core.closed_port_url())))     # unknown: show the notice
        self.assertFalse(core.acknowledge_consent(self.make_config(core.closed_port_url())))

    def test_the_calendar_event_is_the_first_item_as_the_upload_event(self):
        item = {"uid": "uid-example", "starts_at": "2026-11-18T10:00:00+01:00", "ends_at": "2026-11-18T10:45:00+01:00",
                "title": "Weekly sync", "attendees": [{"name": "Alex Example", "email": "alex@example.com"},
                                                      {"name": "", "email": "sam@example.com"}, {"name": ""}]}
        with core.FakeApp(calendar_items=[item, {"uid": "other"}]) as fake:
            event = core.calendar_now(self.make_config(fake.url))
            self.assertTrue(fake.requests[-1]["path"].endswith("margin_min=5"))
        self.assertEqual(event, {"ical_uid": "uid-example", "starts_at": "2026-11-18T10:00:00+01:00",
                                 "ends_at": "2026-11-18T10:45:00+01:00", "title": "Weekly sync",
                                 "attendees": [{"name": "Alex Example", "email": "alex@example.com"},
                                               {"name": "sam@example.com", "email": "sam@example.com"}]})
        with core.FakeApp() as fake:
            self.assertIsNone(core.calendar_now(self.make_config(fake.url)))                 # nothing on now
        self.assertIsNone(core.calendar_now(self.make_config(core.closed_port_url())))


# P8.1 (dictate/linux/test_p81.py) runs in this same process, so `make dictate-linux-test` picks it up without a
# new Makefile line. Prefixed, so no class here is ever shadowed by one there.
import test_p81 as _p81                                                 # noqa: E402

for _name in dir(_p81):
    _value = getattr(_p81, _name)
    if isinstance(_value, type) and issubclass(_value, unittest.TestCase) and _value.__module__ == _p81.__name__:
        globals()[f"P81_{_name}"] = _value
del _name, _value


if __name__ == "__main__":
    if "--gui-probe" in sys.argv:
        _index = sys.argv.index("--gui-probe")
        raise SystemExit(gui_probe(sys.argv[_index + 1] if len(sys.argv) > _index + 1 else ""))
    unittest.main(verbosity=2)
