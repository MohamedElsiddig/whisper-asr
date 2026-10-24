#!/usr/bin/env python3
"""Tests for the Whisper Dictate Linux app (design #42).

    python3 -I dictate/linux/test_whisper_dictate.py

No display, no microphone, no real app and no Docker: every test runs in a temp HOME/XDG sandbox with
fake `pw-record` / `wtype` / `notify-send` on PATH and a fake HTTP app on 127.0.0.1. The GUI classes are
never constructed here (that is the manual X11 check); the app module is only imported for its pure
helpers, and that part skips with a printed reason when PyGObject is unavailable.
"""
import array
import importlib.machinery
import importlib.util
import json
import os
import select
import shutil
import socket
import stat
import subprocess
import sys
import time
import unittest
from types import SimpleNamespace
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
APP_FILE = os.path.join(HERE, "whisper-dictate")
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import dictate_core as core                                             # noqa: E402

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
                             model="large-v3", language="ar", max_seconds=60)
        config.save()
        mode = stat.S_IMODE(os.stat(core.config_path()).st_mode)
        self.assertEqual(mode, 0o600)
        loaded = core.Config.load()
        self.assertTrue(loaded.exists)
        self.assertEqual((loaded.app_url, loaded.password, loaded.model, loaded.language,
                          loaded.max_seconds),
                         ("http://127.0.0.1:8010", "s3cret", "large-v3", "ar", 60))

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
                      "ctrl+alt+d"):
            self.assertTrue(core.validate_chord(chord), chord)
        self.assertEqual(core.parse_chord("ctrl+alt+d"), ("Ctrl", "Alt", "D"))

    def test_rejects(self):
        for chord in ("", "D", "Meta", "Meta+Alt", "Hyper+D", "Meta+D+E", "Meta++D", "Ctrl+F36",
                      "Meta+NotAKey"):
            self.assertFalse(core.validate_chord(chord), chord)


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
        for state in ("idle", "listening", "transcribing", "error"):
            icon = core.tray_icon(state, icons)
            self.assertEqual(icon["kind"], "file", state)
            self.assertTrue(icon["path"].endswith(f"{core.TRAY_ICONS[state]}.svg"))
        fallback = core.tray_icon("listening", os.path.join(self.box.root, "missing"))
        self.assertEqual(fallback["kind"], "stock")
        self.assertEqual(fallback["name"], core.STOCK_TRAY_ICON)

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
                "error": "No text model is configured — pick one in Settings → Wording",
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


# --------------------------------------------------------------------------- app module
def load_app_module():
    loader = importlib.machinery.SourceFileLoader("whisper_dictate_app", APP_FILE)
    spec = importlib.util.spec_from_loader("whisper_dictate_app", loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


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

    def start_take(self, mode: str = "dictate"):
        self.started.append(mode)
        self.state = self.start_state

    def stop_take(self):
        self.stopped += 1
        self.state = "transcribing"


class FakePill:
    """Records which mode the app asked the window for: bubble, pill, or really hidden."""

    def __init__(self):
        self.mode = None

    def show_bubble_mode(self):
        self.mode = "bubble"

    def show_pill_mode(self):
        self.mode = "pill"

    def hide(self):
        self.mode = "hidden"

    def get_visible(self):
        return self.mode not in (None, "hidden")


class FakeEngine:
    """A take engine as the 100 ms ticker sees it: the limit poll, the elapsed time and the WAV tail."""

    def __init__(self, limit: bool = False, elapsed: float = 3.4):
        self.limit = limit
        self._elapsed = elapsed
        self.wav_path = "/nonexistent/take.wav"       # wav_meter treats a missing file as silence
        self.limit_polls = 0

    def limit_hit(self) -> bool:
        self.limit_polls += 1
        return self.limit

    def elapsed(self) -> float:
        return self._elapsed


class FakeSilence:
    """Stands in for core.SilenceTracker (which has its own tests): fires on the first feed."""

    def __init__(self, fires: bool = True):
        self.fires = fires
        self.feeds = 0

    def update(self, now: float, rms: float) -> bool:
        self.feeds += 1
        return self.fires


class FakeWindow:
    """The PillWindow calls a tick makes: visibility, levels, timer, drain, pointer state."""

    def __init__(self, visible: bool = True, held=None):
        self.visible = visible
        self.held = held
        self.levels = None
        self.timer = None
        self.drain = None

    def get_visible(self):
        return self.visible

    def pointer_held(self):
        return self.held

    def set_levels(self, levels):
        self.levels = levels

    def set_timer(self, text):
        self.timer = text

    def set_drain_fraction(self, fraction):
        self.drain = fraction


def tick_host(app, pill=None, engine=None, silence=None, state: str = "listening"):
    """A DictateApp stand-in for the ticker: the real _tick/_on_limit/_on_auto_stop, fakes elsewhere."""
    host = SimpleNamespace(
        pill=pill, no_pill=pill is None, state=state, engine=engine,
        config=core.Config(app_url="http://127.0.0.1:8010", max_seconds=300, silence_sec=2.5),
        _hold=False, _silence=silence, _ticker=0xBEEF, _hide_at=0.0, _hide_total=0.0,
        _paused=False, _pinned=False, _auto_stopped=False,
        _transcribe_started=time.monotonic(), _last_tray_second=-1, _last_transcribe_second=-1,
        stops=[], notes=[], tray=[])
    host._tick = lambda: app.DictateApp._tick(host)
    host._start_ticker = lambda: app.DictateApp._start_ticker(host)
    host._on_limit = lambda: app.DictateApp._on_limit(host)
    host._on_auto_stop = lambda: app.DictateApp._on_auto_stop(host)
    host._refresh_tray = lambda: host.tray.append(host.state)
    host._refresh_pill = lambda: None
    host.pill_model = lambda: app.PillModel("00:03", "Dictate", "Stop", bars=True)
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
    host = SimpleNamespace(pill=pill, no_pill=no_pill, state=state, _ticker=None,
                           _hide_at=0.0, _hide_total=0.0, _pinned=False,
                           config=core.Config(app_url="http://127.0.0.1:8010",
                                              show_mic_bubble=show_mic_bubble))
    host._bubble_enabled = app.DictateApp._bubble_enabled
    host.bubble_wanted = lambda: app.DictateApp.bubble_wanted(host)
    host._collapse_to_bubble = lambda: app.DictateApp._collapse_to_bubble(host)
    host._stop_ticker = lambda: setattr(host, "_ticker", None)
    host.hide_pill = lambda: pill.hide()
    host._refresh_tray = lambda: None
    host.show_idle_bubble = lambda: app.DictateApp.show_idle_bubble(host)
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
        copied = app.pill_model("done-copied", text="hello")
        self.assertEqual((copied.line1, copied.line2), ("Done · copied", "press Ctrl+V to paste"))
        pasted = app.pill_model("done-pasted", text="hello")
        self.assertEqual((pasted.line1, pasted.line2, pasted.action, pasted.drain),
                         ("Done · pasted", "“hello”", "Copy", 5.0))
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
        self.assertIn("Code: ar", window.target_hint.value)
        self.assertIn("text model", window.target_hint.value)
        app.SettingsWindow._set_translate_target(window, "klingon")
        self.assertEqual(window.translate_target_code, "en")
        self.assertEqual(window.translate_target.value, "English")
        self.assertIn("Whisper's own translate", window.target_hint.value)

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

    def test_quote_preview(self):
        self.assertEqual(self.app.quote_preview("  hello   world "), "“hello world”")
        long_text = "x" * 80
        preview = self.app.quote_preview(long_text)
        self.assertTrue(preview.endswith("…”"))
        self.assertEqual(len(preview), 60 + 2 + 1)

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

    def test_headless_fallback_helpers(self):
        app = self.app
        self.assertEqual(app.headless_argv(["toggle"]), [])
        self.assertEqual(app.headless_argv(["translate"]), ["--translate"])
        self.assertEqual(app.headless_argv(["cancel"]), ["--cancel"])
        self.assertTrue(app.find_headless_script(APP_FILE).endswith("dictate.sh"))

    # -- the idle mic bubble (hold to dictate) -----------------------------------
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
        host.pill_model = lambda: app.PillModel("00:03", "Dictate", "Stop", bars=True)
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

    def test_take_mode_follows_the_tray_translate_item(self):
        app = self.app

        class Item:
            def __init__(self, active):
                self.active = active

            def get_active(self):
                return self.active

        for active, expected in ((True, "translate"), (False, "dictate")):
            host = SimpleNamespace(_menu_items={"translate": Item(active)})
            self.assertEqual(app.DictateApp._take_mode(host), expected)
        self.assertEqual(app.DictateApp._take_mode(SimpleNamespace(_menu_items={})), "dictate")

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

    def test_bubble_and_pill_geometry(self):
        app = self.app
        self.assertEqual(app.BUBBLE_SIZE, 56)
        self.assertEqual(app.PillWindow.window_size("bubble"), (56, 56))
        self.assertEqual(app.PillWindow.window_size("pill"), (app.PILL_WIDTH, app.PILL_HEIGHT))
        # the bubble sits where the pill does: bottom-centre of the work area, same gap
        self.assertEqual(core.pill_position((0, 0, 2560, 1440), 56, 56, app.PILL_GAP),
                         (1252, 1312))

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
        self.assertEqual(calls, [(app.PILL_WIDTH, app.PILL_HEIGHT)])
        self.assertIsNone(stub._size_check_source)
        calls.clear()
        stub.get_allocation = lambda: SimpleNamespace(width=app.PILL_WIDTH,
                                                      height=app.PILL_HEIGHT)
        self.assertFalse(app.PillWindow._ensure_mode_size(stub))
        self.assertEqual(calls, [])
        stub.mode = "bubble"
        stub._size_check_source = 8
        stub.get_allocation = lambda: SimpleNamespace(width=300, height=56)
        self.assertFalse(app.PillWindow._ensure_mode_size(stub))
        self.assertEqual(calls, [(app.BUBBLE_SIZE, app.BUBBLE_SIZE)])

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
        self.assertIn("_on_auto_stop_toggled", inspect.getsource(app.SettingsWindow.__init__))


# --------------------------------------------------------------------------- subprocess paths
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


# --------------------------------------------------------------------------- GTK on Broadway
def start_broadway():
    """A private headless Broadway display, so real GTK windows can be drawn without X or Wayland."""
    binary = shutil.which("broadwayd")
    if binary is None:
        return None, None
    number = 40 + (os.getpid() % 20)
    process = subprocess.Popen([binary, f":{number}"], stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, text=True)
    line = ""
    deadline = time.time() + 5
    while time.time() < deadline:
        if select.select([process.stdout], [], [], 0.1)[0]:
            line = process.stdout.readline()
            if "Listening" in line:
                return process, f":{number}"
        if process.poll() is not None:
            break
    process.kill()
    process.wait(timeout=5)
    if process.stdout is not None:
        process.stdout.close()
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

    def log(self, *args):
        pass

    def apply_config(self, config):
        self.config = config
        self.applied.append(config)


def gui_probe(display: str) -> int:
    """The GTK window checks, run in a child process on a Broadway display.

    Only a broadway display is ever opened here: the child is started with `GDK_BACKEND=broadway`
    and without DISPLAY/WAYLAND_DISPLAY, and this function draws nothing if GTK opens anything
    else — the suite must never put a window on the owner's live session.
    """
    if os.environ.get("GDK_BACKEND") != "broadway":
        print(f"FAIL environment: GDK_BACKEND is {os.environ.get('GDK_BACKEND')!r}, not 'broadway'")
        return 2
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
    provider = Gtk.CssProvider()
    provider.load_from_data(app.APP_CSS.encode("utf-8"))
    Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), provider,
                                             Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

    def settle(rounds: int = 60) -> None:
        for _ in range(rounds):
            while Gtk.events_pending():
                Gtk.main_iteration()
        Gdk.Display.get_default().sync()

    def set_theme(dark: bool) -> None:
        settings = Gtk.Settings.get_default()
        settings.set_property("gtk-theme-name", "Adwaita")
        settings.set_property("gtk-application-prefer-dark-theme", dark)
        settle()

    def make_pill():
        pill = app.PillWindow(FakeWindowApp())
        pill.show_bubble_mode()
        settle()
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

    def mode_sizes() -> None:
        pill = app.PillWindow(FakeWindowApp())
        try:
            pill.show_bubble_mode()
            settle()
            assert tuple(pill.get_size_request()) == (app.BUBBLE_SIZE, app.BUBBLE_SIZE), \
                pill.get_size_request()
            assert pill.get_resizable(), "GTK ignores resize() on a non-resizable window"
            assert (pill.get_default_size().width, pill.get_default_size().height) \
                == (app.BUBBLE_SIZE, app.BUBBLE_SIZE), pill.get_default_size()
            pill.show_pill_mode()
            assert pill._size_check_source is not None, "no post-map size check was armed"
            assert tuple(pill.get_size_request()) == (app.PILL_WIDTH, app.PILL_HEIGHT), \
                pill.get_size_request()
            assert (pill.get_default_size().width, pill.get_default_size().height) \
                == (app.PILL_WIDTH, app.PILL_HEIGHT), pill.get_default_size()
            settle()
            pill.show_bubble_mode()                 # collapse ...
            settle()
            pill.show_pill_mode()                   # ... and a later take asks for the pill again
            assert pill.mode == "pill"
            assert tuple(pill.get_size_request()) == (app.PILL_WIDTH, app.PILL_HEIGHT), \
                pill.get_size_request()
            settle()
        finally:
            pill.destroy()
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

    def settings_scroller() -> None:
        """The owner's bug: the form's scrollbar was drawn over the right edge of the combos."""
        window = app.SettingsWindow(FakeWindowApp(core.Config(app_url="http://127.0.0.1:8010")))
        try:
            settle()
            scroll = window.form_scroll
            form = window.form                          # the scroller wraps the form in a viewport
            bar = scroll.get_vscrollbar()
            assert window.get_size().width == 500, f"the form widened the window: {window.get_size()}"
            assert not scroll.get_overlay_scrolling(), "overlay scrolling draws the bar over the form"
            assert scroll.get_policy()[0] == Gtk.PolicyType.NEVER, scroll.get_policy()
            assert not scroll.get_hscrollbar().get_mapped(), "a horizontal scrollbar appeared"
            gutter = form.get_margin_end()
            assert gutter == app.FORM_GUTTER >= 8, (gutter, app.FORM_GUTTER)
            assert form.get_allocation().height > scroll.get_allocation().height and bar.get_mapped(), \
                "the form is not scrolling, so the scrollbar overlap was not exercised"
            # get_allocation() reads 0 for an overlay bar, so translate to the scroller's space.
            # The clearance is the fix, so assert the measured gap and not the order: equality still
            # passes when the bar sits on top of the rows (no gutter: 0 px) and when an overlay bar
            # (6 px on Adwaita) takes back half the gutter.
            bar_x = bar.translate_coordinates(scroll, 0, 0)[0]
            form_clear = bar_x - form.get_allocation().width
            assert form_clear >= app.FORM_GUTTER - 1, \
                f"the scrollbar starts {form_clear} px past the form, not {app.FORM_GUTTER} clear"
            for name, widget in (("Model", window.model), ("Language", window.language),
                                 ("Translate target", window.translate_target),
                                 ("Mic bubble", window.mic_bubble),
                                 ("Translate target hint", window.target_hint)):
                x = widget.translate_coordinates(scroll, 0, 0)[0]
                clear = bar_x - (x + widget.get_allocation().width)
                assert clear >= app.FORM_GUTTER - 1, \
                    f"{name} keeps {clear} px clear of the scrollbar, not {app.FORM_GUTTER}"
            # "0 = never" is narrower than a clamped row: wrapped, never clipped
            units = window.silence_units
            assert units.get_text().replace("\n", " ") == "seconds of quiet (0 = never)", \
                units.get_text()
            assert units.get_line_wrap(), "the units label cannot reflow on a larger font"
            assert units.get_allocation().width >= units.get_preferred_width()[0], \
                f"the 0 = never label is clipped: {units.get_allocation().width} of " \
                f"{units.get_preferred_width()[0]}"
            assert units.get_layout().get_pixel_size()[0] <= units.get_allocation().width, \
                units.get_layout().get_pixel_size()
            assert units.get_layout().get_line_count() == 2, units.get_layout().get_line_count()
        finally:
            window.destroy()
            settle(10)

    checks = (
        ("bubble contrast (light)", lambda: bubble_contrast(False)),
        ("bubble contrast (dark)", lambda: bubble_contrast(True)),
        ("transparent fallback (light)", lambda: fallback_contrast(False)),
        ("transparent fallback (dark)", lambda: fallback_contrast(True)),
        ("surface comes from the pill box", surface_source),
        ("each mode requests its own size", mode_sizes),
        ("zero silence survives the settings form", zero_silence),
        ("the scrollbar keeps clear of the settings form", settings_scroller),
    )
    failed = 0
    for name, check in checks:
        try:
            check()
        except AssertionError as exc:
            failed += 1
            print(f"FAIL {name}: {exc}")
        except Exception as exc:                    # the parent needs the reason, not a traceback
            failed += 1
            print(f"FAIL {name}: {type(exc).__name__}: {exc}")
        else:
            print(f"PASS {name}")
    return 1 if failed else 0


class GuiWindowProbeTests(SandboxCase):
    """The real GTK windows, drawn on a Broadway display in a child process (never the owner's :0).

    What a headless display can settle is covered here: the widget-level drawing (W1), the size each
    mode requests plus the post-map retry (W2), the settings form round-trip (W5) and the settings
    scrollbar geometry (the owner's 2026-10-24 bug). The real KWin geometry and the look under the
    owner's Plasma theme still need the owner's session.
    """

    CHECKS = ("bubble contrast (light)", "bubble contrast (dark)",
              "transparent fallback (light)", "transparent fallback (dark)",
              "surface comes from the pill box", "each mode requests its own size",
              "zero silence survives the settings form",
              "the scrollbar keeps clear of the settings form")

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
        for name in self.CHECKS:
            self.assertIn(f"PASS {name}", output)
        self.assertNotIn("FAIL ", output)


if __name__ == "__main__":
    if "--gui-probe" in sys.argv:
        _index = sys.argv.index("--gui-probe")
        raise SystemExit(gui_probe(sys.argv[_index + 1] if len(sys.argv) > _index + 1 else ""))
    unittest.main(verbosity=2)
