#!/usr/bin/env python3
"""Shared dictate.conf + shortcut vectors (dictate/testdata/), the Linux half.

    python3 -I dictate/linux/test_shared_vectors.py          (run it in Docker on the Mac: host stays clean)

The Mac suite (dictate/mac/Tests/DictateCoreTests/SharedVectorTests.swift) reads the same JSON files, so the
two config parsers and the two chord grammars cannot drift apart. `single-keys.json` is the #59/L12 single-key
vocabulary (the Mac's keys and the Linux column). The round trip is checked across both:
Linux writes conf-linux-saved.conf (checked here byte for byte), the Mac writes conf-mac-saved.conf from it
(checked byte for byte by the Mac suite), and this file reads the Mac's output back. `REGEN=1` rewrites
conf-linux-saved.conf from the current Linux code (review the diff before committing it).
No network, no display, no real config: every file lives in a temp dir.
"""
import contextlib
import dataclasses
import json
import math
import os
import shutil
import stat
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(os.path.dirname(HERE), "testdata")
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import dictate_core as core                                             # noqa: E402
import dictate_evdev as evdev                                           # noqa: E402

with open(os.path.join(DATA, "conf.json"), encoding="utf-8") as _f:
    CONF = json.load(_f)
with open(os.path.join(DATA, "chords.json"), encoding="utf-8") as _f:
    CHORDS = json.load(_f)
with open(os.path.join(DATA, "cleanup.json"), encoding="utf-8") as _f:
    CLEANUP = json.load(_f)
with open(os.path.join(DATA, "retry.json"), encoding="utf-8") as _f:
    RETRY = json.load(_f)
with open(os.path.join(DATA, "meeting.json"), encoding="utf-8") as _f:
    MEETING = json.load(_f)
with open(os.path.join(DATA, "shortcuts.json"), encoding="utf-8") as _f:
    SHORTCUTS = json.load(_f)
with open(os.path.join(DATA, "single-keys.json"), encoding="utf-8") as _f:
    SINGLE_KEYS = json.load(_f)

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


class Refusals(Sandbox):
    """Owner 30 Oct: the chords a dictation key may never be (chords.json `refusals`)."""

    def test_vectors(self):
        for vec in CHORDS["refusals"]:
            with self.subTest(text=vec["text"]):
                self.assertEqual(core.chord_refusal(core.parse_chord(vec["text"])), vec["linux"])
                self.assertEqual(core.refusal_for_text(vec["text"]), vec["linux"])

    def test_safe_single_keys_stay_allowed(self):
        for key in [f"F{n}" for n in range(1, 25)] + ["Print", "Pause", "ScrollLock"]:
            for mods in ("", "Shift+", "Ctrl+", "Meta+", "Ctrl+Shift+"):
                with self.subTest(chord=mods + key):
                    self.assertIsNone(core.refusal_for_text(mods + key))

    def test_the_defaults_are_never_refused(self):
        for text in list(core.DEFAULT_SHORTCUTS.values()) + list(CHORDS["defaults"]["mac"].values()):
            self.assertIsNone(core.refusal_for_text(text), text)

    def test_a_refused_chord_in_shortcuts_json_falls_back_to_the_default(self):
        path = os.path.join(self.tmp, "shortcuts.json")
        for vec in CHORDS["refusal_files"]:
            with self.subTest(chords=vec["chords"]):
                with open(path, "w", encoding="utf-8") as f:
                    json.dump({"mode": "hold", "chords": vec["chords"]}, f)
                self.assertEqual(core.read_shortcuts_state(path)["chords"], vec["linux"])


class CleanupConfig(Sandbox):
    """cleanup.json `config`: raw dictate.conf values -> the stored spelling (bad values -> the defaults)."""

    def stored_cleanup(self, cfg):
        return {"CLEANUP": cfg.cleanup, "CLEANUP_STYLE": cfg.cleanup_style,
                "CLEANUP_TIMEOUT_SEC": str(cfg.cleanup_timeout_sec)}

    def test_defaults(self):
        self.assertEqual(self.stored_cleanup(core.Config()), CLEANUP["config"]["defaults"])
        self.assertEqual([k for k in core.KNOWN_KEYS if k.startswith("CLEANUP")], CLEANUP["config"]["keys"])

    def test_files(self):
        for vec in CLEANUP["config"]["files"]:
            with self.subTest(name=vec["name"]):
                path = self.write(vec["text"])
                cfg = core.Config.load(path)
                got = self.stored_cleanup(cfg)
                for key, value in vec["expect"].items():
                    self.assertEqual(got[key], value, key)
                # Saved as that spelling: a bad value is written back as the default.
                cfg.save(path)
                with open(path, encoding="utf-8") as f:
                    lines = f.read().splitlines()
                for key, value in vec["expect"].items():
                    self.assertIn(f"{key}={value}", lines)

    def test_applies(self):
        self.assertFalse(core.cleanup_applies("off", "dictate"))
        self.assertTrue(core.cleanup_applies("on", "dictate"))
        self.assertTrue(core.cleanup_applies("on", "translate"))
        self.assertFalse(core.cleanup_applies("translate-only", "dictate"))
        self.assertTrue(core.cleanup_applies("translate-only", "translate"))


class CleanupEcho(unittest.TestCase):
    def test_cases(self):
        for vec in CLEANUP["echo"]["cases"]:
            with self.subTest(text=vec["text"]):
                prompt = vec.get("prompt", CLEANUP["echo"]["prompt"])
                self.assertEqual(core.is_vocabulary_echo(vec["text"], prompt), vec["echo"])


class CleanupAnswers(unittest.TestCase):
    def test_answers(self):
        for vec in CLEANUP["answers"]:
            with self.subTest(name=vec["name"]):
                if "status" in vec:
                    got = core.classify_cleanup(vec["status"], json.dumps(vec["body"]).encode("utf-8"))
                else:
                    got = core.classify_cleanup_transport(vec["transport"])
                self.assertEqual(got.kind, vec["result"])
                if "text" in vec:
                    self.assertEqual(got.text, vec["text"])
                if vec["result"] == "guarded":
                    self.assertEqual(got.reason, vec["reason"])
                if vec["result"] == "fallback":
                    self.assertEqual(got.fallback, vec["fallback"])
                    if "reason" in vec:
                        self.assertEqual(got.reason, vec["reason"])
                    if "pill" in vec:
                        self.assertEqual(core.cleanup_fallback_line(got.fallback, got.reason), vec["pill"])


TRANSCRIPT = "um so we uh we meet tuesday"
_ANSWERS = {
    "200": (200, {"text": "So we meet Tuesday.", "cleaned": True, "style": "light", "model": "sample-model"}),
    "200-guard": (200, {"text": TRANSCRIPT, "cleaned": False, "reason": "guard:length"}),
    "409": (409, {"error": "No text model is configured", "code": "no_text_model"}),
    "422-echo": (422, {"error": "Heard only your dictionary words", "code": "dictionary_echo"}),
    "502": (502, {"error": "Couldn't clean up — LM Studio isn't answering", "code": "model_failed"}),
    "504": (504, {"error": "Clean-up took longer than 15 s", "code": "timeout"}),
}


class CleanupFlows(unittest.TestCase):
    """cleanup.json `flows`: mode × target × CLEANUP × answer -> the take's states and what was pasted. The
    recorder is the sandbox stub, the app is mocked at the HTTP-function level (no network, no model)."""

    def run_flow(self, vec):
        calls, translate_styles = [], []

        def cleanup_request(config, body, wait):
            calls.append(json.loads(body))
            if vec["answer"] == "timeout":
                import time
                time.sleep(wait + 0.5)
                return core.CleanupResult("cleaned", text="late")
            status, payload = _ANSWERS[vec["answer"]]
            return core.classify_cleanup(status, json.dumps(payload).encode("utf-8"))

        def translate_text(config, text, target, source=None, timeout=0, style=None, headers=None):
            translate_styles.append(style)
            return core.TranslateResult(True, text="texte traduit", code=200)

        with core.sandbox():
            config = core.Config(app_url="http://127.0.0.1:9", translate_target=vec["target"],
                                 cleanup=vec["cleanup"])
            config.validate()
            engine = core.TakeEngine(config, mode=vec["mode"], logger=lambda *_a, **_k: None,
                                     notifier=lambda *_a, **_k: None, cleanup_request=cleanup_request,
                                     cleanup_deadline=0.3 if vec["answer"] == "timeout" else None)
            post = core.PostResult("ok", "ok", 200, TRANSCRIPT, "")
            with mock.patch.object(core, "fetch_vocabulary_prompt", return_value=""), \
                    mock.patch.object(core, "post_audio", return_value=post), \
                    mock.patch.object(core, "translate_text", side_effect=translate_text):
                self.assertIsNone(engine.start())
                result = engine.finish()
            pasted = []
            if result.outcome == "text":
                pasted.append(result.text)
                result = engine.complete_delivery(result, "pasted")
        return engine, result, pasted, calls, translate_styles

    def test_flows(self):
        for vec in CLEANUP["flows"]["cases"]:
            with self.subTest(name=vec["name"]):
                engine, _result, pasted, calls, styles = self.run_flow(vec)
                self.assertEqual(engine.history, vec["history"])
                self.assertEqual(pasted, vec["pasted"])
                self.assertEqual(len(calls), vec["cleanup_calls"])
                if "cleanup_language" in vec:
                    self.assertEqual(calls[0].get("language"), vec["cleanup_language"])
                if "translate_style" in vec:
                    self.assertEqual(styles, [vec["translate_style"]])


class RetryVectors(Sandbox):
    """retry.json: Retry B uses the current APP_URL/PASSWORD only; can_retry; the B2 offer rule."""

    def take(self):
        t = RETRY["take"]
        config = core.Config(app_url=t["APP_URL"], password=t["PASSWORD"], model=t["MODEL"],
                             language=t["LANGUAGE"], translate_target=t["TRANSLATE_TARGET"],
                             cleanup_style=t["CLEANUP_STYLE"])
        config.validate()
        return core.TakeEngine(config, logger=lambda *_a, **_k: None, notifier=lambda *_a, **_k: None)

    @staticmethod
    def stored(engine):
        c = engine.config
        return {"APP_URL": c.app_url, "PASSWORD": c.password, "MODEL": c.model, "LANGUAGE": c.language,
                "TRANSLATE_TARGET": engine.target, "CLEANUP_STYLE": c.cleanup_style}

    def test_connection(self):
        for vec in RETRY["connection"]:
            with self.subTest(name=vec["name"]):
                path = core.config_path()
                if os.path.exists(path):
                    os.unlink(path)
                if vec["current"] is not None:
                    os.makedirs(os.path.dirname(path), exist_ok=True)
                    with open(path, "w", encoding="utf-8") as f:
                        f.write(vec["current"])
                    os.chmod(path, 0o600)
                engine = self.take()
                self.assertEqual(engine.refresh_connection(), vec["changed"])
                got = self.stored(engine)
                for key, value in vec["expect"].items():
                    self.assertEqual(got[key], value, key)

    def make_failed(self, engine, failure, kept):
        engine.state = failure
        if kept == "audio":
            os.makedirs(core.state_dir(), exist_ok=True)
            with open(core.failed_wav_path(), "wb") as f:
                f.write(b"RIFF" + b"\0" * 4000)
            engine._kept_audio = True
        elif kept == "transcript":
            engine.last_transcript = "kept words"
        elif kept == "text":
            engine.kept_text = core.Result("text", text="ready words")

    def test_can_retry(self):
        for vec in RETRY["can_retry"]:
            with self.subTest(failure=vec["failure"], kept=vec["kept"]):
                with contextlib.suppress(OSError):
                    os.unlink(core.failed_wav_path())
                engine = self.take()
                self.make_failed(engine, vec["failure"], vec["kept"])
                self.assertEqual(engine.can_retry, vec["can_retry"])

    def test_offer(self):
        names = {"APP_URL": "app_url", "PASSWORD": "password", "MODEL": "model"}
        for vec in RETRY["offer"]:
            with self.subTest(changed=vec["changed"], can_retry=vec["can_retry"]):
                engine = self.take()
                if vec["can_retry"]:
                    self.make_failed(engine, "translate-failed", "transcript")
                new = dataclasses.replace(engine.config,
                                          **{names[k]: v for k, v in vec["changed"].items()})
                self.assertEqual(engine.retry_offer(new), vec["offer"])


class ShortcutsReader(Sandbox):
    """shortcuts.json: another writer's keys never disturb what the app reads."""

    # dictate/testdata/shortcuts.json is Mac-owned and describes the pre-L12 Linux reader: a #59 single key in
    # the chord slot was "the default chord until L12". L12 landed (owner, 30 Oct — Right Ctrl the Linux
    # default), so that one case's expected value is pinned here instead of in the shared file. Reported to the
    # Mac so the file can say it in its own `about`; every other case is read straight from the file.
    L12_LONE_KEY_CASES = {"a #59 single key in the chord slot: Linux uses its default until L12": "RightMeta"}

    def test_cases(self):
        path = os.path.join(self.tmp, "shortcuts.json")
        for vec in SHORTCUTS["cases"]:
            with self.subTest(name=vec["name"]):
                with open(path, "w", encoding="utf-8") as f:
                    f.write(vec["before_text"] if "before_text" in vec else json.dumps(vec["before"]))
                state = core.read_shortcuts_state(path)
                expect = dict(vec["read"])
                lone = self.L12_LONE_KEY_CASES.get(vec["name"])
                if lone is not None:
                    expect["chords"] = dict(expect["chords"], dictate=lone)
                self.assertEqual({"mode": state["mode"], "chords": state["chords"]}, expect)


# The kernel code behind each `linux` name in single-keys.json. The app's own suite checks the table against
# /usr/include/linux/input-event-codes.h; this pins the numbers so the vectors can be read anywhere.
LINUX_KEY_CODES = {"KEY_RIGHTCTRL": 97, "KEY_RIGHTALT": 100, "KEY_RIGHTMETA": 126}
LINUX_KEY_NAMES = {"KEY_RIGHTCTRL": "RightCtrl", "KEY_RIGHTALT": "RightAlt",
                   "KEY_RIGHTMETA": "RightMeta"}


class SingleKeyVectors(Sandbox):
    """#59 / L12: dictate/testdata/single-keys.json — the Mac's single keys and the Linux column.

    The file is Mac-owned and two of its rows predate the owner's Linux decision (reported, not edited here):
    `keys` has no RightCtrl row although Right Ctrl is the Linux default, and `spellings` still says `RightCtrl`
    is not a single key. The Linux behaviour is asserted in `test_the_owner_linux_keys`; the rows that agree
    with it are read from the file.
    """

    def test_the_owner_linux_keys(self):
        """The owner (30 Oct): Right Ctrl is the default single key, Right Alt the alternative, Super hidden
        (Plasma's launcher owns lone Meta), Fn refused with a reason."""
        self.assertEqual(core.DEFAULT_SINGLE_KEY, "RightCtrl")
        self.assertEqual(core.SINGLE_KEY_CHOICES[0], "RightCtrl")
        self.assertEqual(core.SINGLE_KEY_CHOICES[1], "RightAlt")
        self.assertEqual(evdev.KEYCODES["RightCtrl"], (LINUX_KEY_CODES["KEY_RIGHTCTRL"],))
        self.assertEqual(evdev.KEYCODES["RightAlt"], (LINUX_KEY_CODES["KEY_RIGHTALT"],))
        self.assertEqual(core.parse_chord("RightCtrl"), ("RightCtrl",))

    def test_the_keys_table(self):
        """`keys[].linux` = what the Linux app must do with that spelling (null = refused, with a reason)."""
        for row in SINGLE_KEYS["keys"]:
            with self.subTest(text=row["text"]):
                if row["linux"] is None:
                    self.assertFalse(core.validate_chord(row["text"]))
                    self.assertIn("firmware", core.refusal_for_text(row["text"]) or "")
                    continue
                self.assertEqual(core.parse_chord(row["text"]), (core.single_key(row["text"]),))
                self.assertEqual(evdev.KEYCODES[row["text"]], (LINUX_KEY_CODES[row["linux"]],))

    def test_the_spellings(self):
        for row in SINGLE_KEYS["spellings"]:
            with self.subTest(text=row["text"]):
                if row["text"].strip().lower() == "rightctrl":
                    # The owner's Linux decision arrived after this row was written from the Mac's key list.
                    self.assertEqual(core.single_key(row["text"]), "RightCtrl")
                    self.assertTrue(core.validate_chord(row["text"]))
                    continue
                self.assertEqual(core.single_key(row["text"]), row["single"])
                if row["single"] is None:
                    continue
                if row["single"] in core.SINGLE_KEYS:
                    self.assertEqual(core.parse_chord(row["text"]), (row["single"],))
                else:
                    # `Fn` reads as a single key on the Mac and is refused on Linux (firmware), with a reason.
                    self.assertIn("firmware", core.refusal_for_text(row["text"]) or "")
        self.assertEqual(core.single_key("Right Meta"), None, "a spaced spelling is not a single key")

    def test_the_files_column(self):
        """`files`: a shortcuts.json `chords` object -> the shortcut each Linux action ends up with."""
        path = os.path.join(self.tmp, "shortcuts.json")
        for vec in SINGLE_KEYS["files"]:
            with self.subTest(chords=vec["chords"]):
                with open(path, "w", encoding="utf-8") as f:
                    json.dump({"mode": "hold", "chords": vec["chords"]}, f)
                chords = core.read_shortcuts_state(path)["chords"]
                for name in ("dictate", "translate"):
                    expect = vec[f"linux_{name}"]
                    if expect is None:
                        # refused: the action's own default chord is used
                        self.assertEqual(chords.get(name), core.DEFAULT_SHORTCUTS[name], name)
                    elif expect in LINUX_KEY_CODES:
                        self.assertEqual(chords.get(name), LINUX_KEY_NAMES[expect], name)
                    else:
                        self.assertEqual(chords.get(name), expect, name)


# The Mac's bundle ids in meeting.json -> the Linux binary of the same app (the vectors are not changed).
VECTOR_BINARY = {"us.zoom.xos": "zoom", "com.google.Chrome.helper.Renderer": "chrome",
                 "com.apple.VoiceMemos": "gnome-sound-recorder"}


class MeetingVectors(unittest.TestCase):
    """dictate/testdata/meeting.json through the Linux CallMachine (the Mac's MeetingTests.vectors)."""

    @staticmethod
    def users(ids):
        return [{"binary": VECTOR_BINARY[i], "name": "", "pid": 100 + n, "input": True, "output": True}
                for n, i in enumerate(ids)]

    @staticmethod
    def event(step):
        def db(key):
            return -math.inf if step.get(key) is None else float(step[key])     # null = digital silence
        kind = step["ev"]
        return {"mic": lambda: ("mic", {"users": MeetingVectors.users(step["users"])}),
                "dictating": lambda: ("dictating", {"value": step["value"]}),
                "answer": lambda: ("answer", {"answer": step["answer"]}),
                "levels": lambda: ("levels", {"you": db("you"), "others": db("others")}),
                "uploaded": lambda: ("uploaded", {"url": step["url"]}),
                "failed": lambda: ("failed", {"reason": step["reason"]}),
                "event": lambda: ("event", {"event": {"title": step.get("title")}}),
                }.get(kind, lambda: (kind, {}))()

    def test_every_case(self):
        self.assertEqual(len(MEETING["cases"]), 26)
        passed = 0
        for case in MEETING["cases"]:
            setup = case.get("setup", {})
            machine = core.CallMachine()
            machine.detect = setup.get("detect", True)
            if "enabled" in setup:
                machine.enabled = set(setup["enabled"])
            if setup.get("consent"):
                machine.step("consentOK", -1)
            for i, step in enumerate(case["steps"]):
                name, data = self.event(step)
                effects = machine.step(name, float(step["t"]), **data)
                at = f"{case['name']} step {i} (t={step['t']}, {step['ev']})"
                if "state" in step:
                    self.assertEqual(machine.state, step["state"], f"{at}: state")
                if "effects" in step:
                    self.assertEqual(effects, step["effects"], f"{at}: effects")
                if "warning" in step:
                    self.assertEqual(machine.warning if machine.state == "recording" else None, step["warning"],
                                     f"{at}: warning")
                if "title" in step:
                    self.assertEqual(machine.title if machine.state in ("prompt", "notice", "recording", "callEnded")
                                     else None, step["title"], f"{at}: title")
            passed += 1
        print(f"meeting vectors: {passed}/26")


if __name__ == "__main__":
    unittest.main(verbosity=1)
