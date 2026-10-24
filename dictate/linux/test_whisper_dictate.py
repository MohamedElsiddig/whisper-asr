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
import shutil
import socket
import stat
import subprocess
import sys
import time
import unittest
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

    def test_pill_geometry(self):
        self.assertEqual(core.pill_position((0, 0, 2560, 1440)), (1130, 1312))
        self.assertEqual(core.pill_position((100, 50, 1280, 800)), (590, 722))

    def test_durations(self):
        self.assertEqual(core.mmss(12), "00:12")
        self.assertEqual(core.mmss(372), "06:12")
        self.assertEqual(core.human_duration(0.4), "0.4 s")
        self.assertEqual(core.human_duration(7.8), "7.8 s")
        self.assertEqual(core.human_duration(12.0), "12 s")
        self.assertEqual(core.human_duration(300), "5:00")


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


if __name__ == "__main__":
    unittest.main(verbosity=2)
