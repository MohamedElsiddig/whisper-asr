#!/usr/bin/env python3
"""The take controller with fakes (no display, no microphone, no network): item 6's "nothing recorded" stops, the
keyring secret reaching the take, start/stop/deliver, the socket verbs, the evdev hold events, and no dictated text in
any notification."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _paths  # noqa: E402,F401

import dictate_core as core  # noqa: E402
from dictate_gtk4 import calls, conf, controller, tls  # noqa: E402
from dictate_gtk4.keyring_store import SecretStore  # noqa: E402
from test_pure import FakeSecret  # noqa: E402

SECRET_TEXT = "the quarterly numbers are confidential"


class Scheduler:
    def __init__(self):
        self.timeouts = []

    def idle(self, fn, *args):
        fn(*args)

    def timeout(self, ms, fn):
        self.timeouts.append((ms, fn))
        return len(self.timeouts)

    def cancel(self, _source):
        pass


class FakeEngine:
    def __init__(self, config, mode, outcome="done-pasted"):
        self.config, self.mode, self.outcome = config, mode, outcome
        self.started = self.finished = self.cancelled = self.delivered = False
        self.app = "unset"
        self.keeper = None
        self.can_retry = False
        self.wav_path = "/nonexistent.wav"
        self.selection_state = ""

    def start(self):
        self.started = True
        return None

    def set_app(self, app):
        self.app = app

    def elapsed(self):
        return 3.0

    def limit_hit(self):
        return False

    def finish(self, limit=False):
        self.finished = True
        return core.Result("text", text=SECRET_TEXT)

    def deliver(self, result):
        self.delivered = True
        return core.Result(self.outcome, text=result.text, message="the app answered HTTP 503")

    def cancel(self):
        self.cancelled = True
        return True

    def retry(self, mode, current):
        return core.Result("text", text=SECRET_TEXT)


class Base(unittest.TestCase):
    URL = "http://127.0.0.1:9000"

    def setUp(self):
        self.path = os.path.join(os.environ["XDG_CONFIG_HOME"], "whisper-asr", f"c-{self.id()}.conf")
        os.makedirs(os.path.dirname(self.path), mode=0o700, exist_ok=True)
        if os.path.exists(self.path):
            os.unlink(self.path)
        core.Config(app_url=self.URL, password="").save(self.path)
        self.secrets = FakeSecret()
        self.creds = conf.Credentials(SecretStore(self.secrets), self.path)
        self.trust = tls.TrustStore()
        self.engines = []
        self.notes = []
        self.logs = []

        def factory(config, mode):
            engine = FakeEngine(config, mode)
            self.engines.append(engine)
            return engine

        self.ctl = controller.TakeController(self.creds, trust=self.trust, scheduler=Scheduler(),
                                             notify=lambda body, *a, **k: self.notes.append(body),
                                             log=lambda m, **k: self.logs.append(m), engine_factory=factory,
                                             spawn=lambda fn, name: fn())
        self.ctl.load_config()

    def tearDown(self):
        for text in self.notes + self.logs:
            self.assertNotIn(SECRET_TEXT, text)            # never the transcript in a notification or the log


class Takes(Base):
    def test_take_pastes_and_keeps_last_text(self):
        self.assertTrue(self.ctl.start("dictate"))
        self.assertEqual(self.ctl.state, "listening")
        self.assertIsNone(self.engines[0].app)               # no app lookup backend: set at once, never waits
        self.ctl.stop()
        self.assertTrue(self.engines[0].delivered)
        self.assertEqual(self.ctl.state, "idle")             # no pill to dwell on: at rest at once
        self.assertEqual(self.ctl.last_text, SECRET_TEXT)
        self.assertEqual(self.notes, [])                     # a paste needs no notification

    def test_toggle_and_socket_verbs(self):
        self.ctl.dispatch("toggle")
        self.assertEqual(self.ctl.state, "listening")
        status = self.ctl.socket_handler("status")
        self.assertIn('"recording": true', status)
        self.assertIn('"app": "gtk4"', status)
        self.assertEqual(self.ctl.socket_handler("toggle"), "ok")
        self.assertTrue(self.engines[0].finished)
        self.ctl.dispatch("translate")
        self.assertEqual(self.engines[1].mode, "translate")
        self.ctl.dispatch("cancel")
        self.assertTrue(self.engines[1].cancelled)
        seen = []
        self.ctl.verb_handlers.append(seen.append)
        self.ctl.dispatch("settings")
        self.assertEqual(seen, ["settings"])

    def test_failure_is_notified_without_text(self):
        self.ctl._engine_factory = lambda config, mode: self.engines.append(FakeEngine(config, mode, "http-error")) \
            or self.engines[-1]
        self.ctl.start("dictate")
        self.ctl.stop()
        self.assertEqual(self.notes, ["Failed — the app answered HTTP 503"])

    def test_assistant_needs_the_pill(self):
        class Asking(FakeEngine):
            def finish(self, limit=False):
                return core.Result("assistant", text=SECRET_TEXT)
        self.ctl._engine_factory = lambda config, mode: Asking(config, mode)
        self.ctl.start("assistant")
        self.ctl.stop()
        self.assertIn("pill", self.notes[0])

    def test_hold_events(self):
        class Event:
            def __init__(self, kind, name="dictate", reason=""):
                self.kind, self.name, self.reason = kind, name, reason
        self.ctl._events([Event("press")])
        self.assertEqual(self.ctl.state, "listening")
        self.ctl._events([Event("release")])
        self.assertTrue(self.engines[0].finished)
        self.ctl._events([Event("press")])
        self.ctl._events([Event("release", reason="combo")])
        self.assertTrue(self.engines[1].cancelled)
        self.assertIn("another key", self.notes[-1])

    def test_first_run_opens_welcome(self):
        os.unlink(self.path)
        opened = []
        self.ctl.on_first_run = lambda: opened.append(True)
        self.assertFalse(self.ctl.start())
        self.assertEqual(opened, [True])
        self.assertEqual(self.engines, [])

    def test_listener_bindings(self):
        bindings, problems = controller.listener_bindings({"mode": "toggle", "chords": {"dictate": "RightCtrl"}})
        self.assertEqual(bindings, {"dictate": ("RightCtrl",)})
        self.assertEqual(problems, [])
        bindings, _ = controller.listener_bindings({"mode": "hold", "chords": {"dictate": "Meta+Alt+D"}})
        self.assertEqual(bindings["dictate"], ("Meta", "Alt", "D"))
        self.assertIn("edit", bindings)


class FakeSurface:
    """Stands in for ui/pill_view.LayerShellPill: records what the pill would draw."""

    def __init__(self):
        self.renders = []

    def render(self, model, *, state="", mode="dictate", card=None, levels=None, speaking=False):
        self.renders.append((state, model, card))

    @property
    def last(self):
        return self.renders[-1]


class FakeSession:
    """Stands in for core.AssistantSession (no HTTP)."""
    made = []

    def __init__(self, config, dictation_id, app, on_update=None, logger=None):
        self.on_update, self.asked, self.answers, self.cancelled, self.closed = on_update, [], [], False, False
        self.last = None
        FakeSession.made.append(self)

    def ask(self, command):
        self.asked.append(command)

    def answer(self, token, accept):
        self.answers.append((token, accept))

    def cancel(self):
        self.cancelled = True

    def close(self):
        self.closed = True

    def reply(self, **fields):
        reply = core.AssistantReply(id="t1", **fields)
        self.last = {"kind": "reply", "reply": reply}
        self.on_update(self.last)


class Pill(Base):
    """P8.2 part 2: with the layer-shell surface, results dwell on the pill; the assistant answers on the card."""

    def setUp(self):
        super().setUp()
        self.surface = self.ctl.surface = FakeSurface()
        self.clip = []
        self.ctl.clipboard = lambda text: self.clip.append(text) or True
        self.scheduler = self.ctl.scheduler

    def fire_last_timeout(self):
        _ms, fn = self.scheduler.timeouts[-1]
        fn()

    def test_listening_then_done_dwells_then_hides(self):
        self.ctl.start("dictate")
        state, model, _card = self.surface.last
        self.assertEqual((state, model.line1, model.action, model.bars), ("listening", "00:03", "Stop", True))
        self.ctl.stop()
        self.assertEqual(self.ctl.state, "done-pasted")              # dwells on the pill (no longer idle at once)
        self.assertEqual(self.scheduler.timeouts[-1][0], 8000)         # PASTE_HIDE
        self.fire_last_timeout()
        self.assertEqual(self.ctl.state, "idle")
        self.assertEqual(self.surface.last[1].line1, "")               # idle: the surface hides

    def test_error_shows_8s_and_notifies_without_text(self):
        self.ctl._engine_factory = lambda config, mode: self.engines.append(FakeEngine(config, mode, "http-error")) \
            or self.engines[-1]
        self.ctl.start("dictate")
        self.ctl.stop()
        _state, model, _card = self.surface.last
        self.assertEqual((model.line1, model.action, model.tone), ("Failed", "Retry", "error"))
        self.assertEqual(self.scheduler.timeouts[-1][0], 8000)
        self.assertEqual(self.notes, ["Failed — the app answered HTTP 503"])

    def test_a_cleaned_paste_reads_pasted(self):
        """Owner, 11 Nov: "Pasted · cleaned up" (the GTK 3 copy says "Done · cleaned up" — changed in the GTK 4 view)."""
        self.ctl.state, self.ctl.last_text = "done-pasted", SECRET_TEXT
        self.ctl._last_result = core.Result("done-pasted", text=SECRET_TEXT, cleaned=True)
        self.assertEqual(self.ctl.pill_words().line1, "Pasted · cleaned up")
        self.ctl.state = "done-typed"
        self.assertEqual(self.ctl.pill_words().line1, "Done · cleaned up")

    def test_edit_original_and_result_copy_never_paste(self):
        self.ctl._last_result = core.Result("done-edited", text="Thank you kindly", transcript="thanks", edit=True)
        self.assertTrue(self.ctl.copy_edit_part("Original"))
        self.ctl.pill_action("Result")
        self.assertEqual(self.clip, ["thanks", "Thank you kindly"])

    def assistant(self):
        FakeSession.made = []
        original = core.AssistantSession
        core.AssistantSession = FakeSession
        self.addCleanup(setattr, core, "AssistantSession", original)

        class Asking(FakeEngine):
            answered_id, dictation_id, app = "d1", "d1", None
            reported = []

            def finish(self, limit=False):
                return core.Result("assistant", text="What did I decide about the vendor call?")

            def report_assistant(self, outcome, answered=True):
                self.reported.append(outcome)

        Asking.reported = []
        self.ctl._engine_factory = lambda config, mode: self.engines.append(Asking(config, mode)) or self.engines[-1]
        self.ctl.start("assistant")
        self.ctl.stop()
        self.assertEqual(self.ctl.state, "thinking")
        self.assertEqual(self.surface.last[1].line1, "Thinking…")
        return FakeSession.made[-1], Asking.reported

    def test_assistant_answer_card_keys(self):
        session, reported = self.assistant()
        self.assertEqual(session.asked, ["What did I decide about the vendor call?"])
        session.reply(status="done", understood="What did I decide?", answer=SECRET_TEXT,
                      actions=[{"kind": "open", "label": "Open Recording", "path": "/#/recordings/r1"}],
                      sources=[{"title": "Weekly sync", "t": None, "path": "/#/recordings/r1"}])
        card = self.surface.last[2]
        self.assertEqual(card["kind"], "answer")
        self.assertEqual([(b[1], b[2]) for b in card["buttons"]],
                         [("Read aloud", False), ("Open Recording", True), ("Copy", True)])   # no voice yet
        self.assertTrue(self.ctl.card_key("Return"))                   # within the 0.6 s guard: nothing
        self.assertEqual(self.clip, [])
        self.ctl._card_shown_at -= 1.0
        self.ctl.card_key("Return")                                    # Copy is the default
        self.assertEqual(self.clip, [SECRET_TEXT])
        self.assertEqual(reported, ["copied"])
        self.assertTrue(self.ctl.card_key("Escape"))
        self.assertIsNone(self.ctl.card)
        self.assertIsNone(self.surface.last[2])

    def test_assistant_choose_card_number_keys(self):
        session, _reported = self.assistant()
        session.reply(status="choose", answer="Which one?",
                      choices=[{"token": "c1", "label": "Weekly sync · 10 Nov"},
                               {"token": "c2", "label": "Vendor call · 7 Nov"}])
        self.assertEqual(self.surface.last[2]["kind"], "choose")
        self.assertFalse(self.ctl.card_key("x"))
        self.assertTrue(self.ctl.card_key("2"))
        self.assertEqual(session.answers, [("c2", True)])
        self.assertEqual(self.ctl.state, "thinking")

    def test_assistant_cancel_and_new_take_drop_the_question(self):
        session, _reported = self.assistant()
        self.ctl.pill_cancel()                                         # × while thinking
        self.assertTrue(session.cancelled)
        self.assertEqual(self.ctl.state, "assistant-notice")
        self.assertEqual(self.surface.last[1].line1, "Cancelled")

    def test_without_surface_the_assistant_is_not_asked(self):
        self.ctl.surface = None
        FakeSession.made = []
        original = core.AssistantSession
        core.AssistantSession = FakeSession
        self.addCleanup(setattr, core, "AssistantSession", original)

        class Asking(FakeEngine):
            def finish(self, limit=False):
                return core.Result("assistant", text=SECRET_TEXT)
        self.ctl._engine_factory = lambda config, mode: Asking(config, mode)
        self.ctl.start("assistant")
        self.ctl.stop()
        self.assertEqual(FakeSession.made, [])
        self.assertIn("needs the pill", self.notes[0])
        self.assertEqual(self.ctl.state, "idle")


class PortalKeys(Base):
    """Activated / Deactivated from the GlobalShortcuts portal (KDE's timestamp is 0: the app's own clock)."""

    def hold_mode(self):
        self.ctl.shortcut_state = {"mode": "hold"}

    def test_hold_to_talk(self):
        self.hold_mode()
        self.ctl.portal_pressed("dictate")
        self.assertEqual(self.ctl.state, "listening")
        self.ctl._portal_down["dictate"] -= 0.8                         # held 0.8 s
        self.ctl.portal_released("dictate")
        self.assertTrue(self.engines[0].finished)

    def test_a_slip_records_nothing(self):
        self.hold_mode()
        self.ctl.portal_pressed("translate")
        self.assertEqual(self.engines[0].mode, "translate")
        self.ctl.portal_released("translate")                          # released at once (< 0.25 s)
        self.assertTrue(self.engines[0].cancelled)
        self.assertFalse(self.engines[0].finished)

    def test_a_slip_records_nothing_with_a_slow_recorder_start(self):
        """QA: the recorder start blocks ~0.3 s; that time is not "held" (KDE's Deactivated arrives after it)."""
        import time

        class SlowStart(FakeEngine):
            def start(self):
                time.sleep(0.3)
                return super().start()

        self.hold_mode()
        self.ctl._engine_factory = lambda config, mode: self.engines.append(SlowStart(config, mode)) or self.engines[-1]
        self.ctl.portal_pressed("dictate")
        self.ctl.portal_released("dictate")
        self.assertTrue(self.engines[0].cancelled)
        self.assertFalse(self.engines[0].finished)

    def test_portal_lost_during_a_hold_stops_the_take(self):
        """No Deactivated after Session.Closed / the portal leaving: the hold take stops instead of running to the limit."""
        self.hold_mode()
        self.ctl.portal_pressed("dictate")
        self.ctl.portal_lost()
        self.assertTrue(self.engines[0].finished)
        self.assertEqual(self.ctl._hold, "")
        self.ctl.portal_lost()                                         # nothing held: nothing happens
        self.assertEqual(len(self.engines), 1)

    def test_press_mode_toggles_on_activated_only(self):
        self.ctl.portal_pressed("dictate")
        self.ctl.portal_released("dictate")
        self.assertEqual(self.ctl.state, "listening")
        self.ctl._press = None                                         # the next press, later
        self.ctl.portal_pressed("dictate")
        self.assertTrue(self.engines[0].finished)

    def test_one_take_per_press_with_the_old_kde_entry(self):
        self.ctl.portal_pressed("dictate")
        self.ctl.dispatch("toggle")                                    # the KDE command entry on the same chord
        self.assertEqual(self.ctl.state, "listening")
        self.assertEqual(len(self.engines), 1)
        self.ctl.cancel()
        self.ctl._press = None
        self.ctl.dispatch("toggle")                                    # the other order
        self.ctl.portal_pressed("dictate")
        self.assertEqual(self.ctl.state, "listening")
        self.assertEqual(len(self.engines), 2)

    def test_the_portal_owns_the_chords(self):
        started = []

        class Listener:
            def __init__(self, bindings, **_kw):
                started.append(bindings)

            def start(self):
                return 1

            def stop(self):
                pass

        class Evdev:
            EvdevListener, EvdevError = Listener, OSError

        self.ctl.evdev = Evdev
        state = {"mode": "hold", "chords": {"dictate": "Meta+Alt+D", "translate": "RightCtrl"}}
        self.ctl.apply_shortcuts(state)
        self.assertIn("dictate", started[-1])
        self.ctl.shortcuts = object()
        self.ctl.apply_shortcuts(state)
        self.assertEqual(started[-1], {"translate": ("RightCtrl",)})   # the single key stays on evdev


class RemoteServer(Base):
    URL = "https://gpu-laptop.local:8443"

    def test_keyring_secret_reaches_the_take(self):
        self.assertEqual(self.creds.set_secret(self.URL, "wak_paired"), "keyring")
        self.ctl.start()
        self.assertEqual(self.engines[0].config.password, "wak_paired")
        with open(self.path, encoding="utf-8") as handle:
            self.assertNotIn("wak_paired", handle.read())

    def test_changed_certificate_records_nothing(self):
        origin = "https://gpu-laptop.local:8443"
        conf.write_key("TLS_PIN", tls.Fingerprint(b"\x01" * 32).pin, self.path)
        self.ctl.load_config()
        self.assertEqual(self.trust.pin(origin), tls.Fingerprint(b"\x01" * 32))
        self.trust.decide(origin, tls.CertificateInfo(tls.Fingerprint(b"\x02" * 32), "", None), True)
        reviewed = []
        self.ctl.on_certificate = reviewed.append
        self.assertFalse(self.ctl.start())
        self.assertEqual(self.engines, [])                   # the recorder never started
        self.assertEqual(reviewed[0].kind, "changed")
        self.assertEqual(self.notes, ["Certificate changed · nothing recorded · review it"])


class PlainHttpPassword(Base):
    URL = "http://gpu-laptop.local:9000"

    def test_password_not_sent(self):
        self.creds.set_secret(self.URL, "console-password")
        self.assertFalse(self.ctl.start())
        self.assertEqual(self.engines, [])
        self.assertIn("Password not sent", self.notes[0])
        conf.write_key("ALLOW_PLAIN_PASSWORD", "http://gpu-laptop.local:9000", self.path)   # Send Anyway
        self.assertTrue(self.ctl.start())

    def test_a_key_is_never_blocked(self):
        self.creds.set_secret(self.URL, "wak_device")
        self.assertTrue(self.ctl.start())


class SecretGate(Base):
    """B1: one gate — a console password bound for plain http on another machine is withheld from EVERY call."""
    URL = "http://gpu-laptop.local:9000"

    def capture(self):
        import urllib.request
        seen = []

        def urlopen(request, *a, **k):
            seen.append(dict(request.header_items()))
            raise OSError("no network in the test")

        original = urllib.request.urlopen
        urllib.request.urlopen = urlopen
        self.addCleanup(setattr, urllib.request, "urlopen", original)
        return seen

    def test_no_authorization_on_state_history_test_gpu(self):
        from dictate_gtk4 import history, server_state
        self.creds.set_secret(self.URL, "console-password")
        config = conf.load_config(self.creds, self.path)
        self.assertEqual(config.password, "")
        self.assertTrue(self.creds.blocked)
        seen = self.capture()
        server_state.fetch(config)
        history.fetch(config, console=True)
        core.test_connection(config)
        core.set_gpu_policy(config, "smart")
        self.assertEqual(len(seen), 4)
        for headers in seen:
            self.assertNotIn("Authorization", headers)

    def test_send_anyway_and_keys_pass(self):
        self.creds.set_secret(self.URL, "console-password")
        conf.write_key("ALLOW_PLAIN_PASSWORD", "http://gpu-laptop.local:9000", self.path)
        self.assertEqual(conf.load_config(self.creds, self.path).password, "console-password")
        self.creds.set_secret(self.URL, "wak_device")
        conf.write_key("ALLOW_PLAIN_PASSWORD", "", self.path)
        self.assertEqual(conf.load_config(self.creds, self.path).password, "wak_device")
        self.assertFalse(self.creds.blocked)

    def test_a_settings_save_never_loses_the_withheld_password(self):
        cfg = core.Config.load(self.path)                                           # no keyring: PASSWORD= in the file
        cfg.password = "console-password"
        cfg.save(self.path)
        config = conf.load_config(self.creds, self.path)
        config.model = "large-v3"
        conf.save_config(config, self.creds, self.path)
        self.assertEqual(core.Config.load(self.path).password, "console-password")


class ServerChange(Base):
    """B2: a new origin starts signed out and unpinned; the same origin keeps everything."""
    URL = "https://gpu-laptop.local:8443"

    def test_new_origin_drops_secret_pin_and_send_anyway(self):
        self.creds.set_secret(self.URL, "wak_first")
        conf.write_key("TLS_PIN", tls.Fingerprint(b"\x01" * 32).pin, self.path)
        conf.write_key("ALLOW_PLAIN_PASSWORD", "http://old.invalid", self.path)
        self.creds.change_server("https://second.invalid:8443")
        keys = conf.server_keys(self.path)
        self.assertEqual((keys["tls_pin"], keys["allow_plain_password"], keys["auth"]), ("", "", "keyring"))
        self.assertEqual(conf.load_config(self.creds, self.path).password, "")     # the first key is not sent here
        self.assertIn("https://gpu-laptop.local:8443", self.secrets.items)         # …and is not lost either

    def test_second_server_is_not_a_changed_certificate(self):
        conf.write_key("TLS_PIN", tls.Fingerprint(b"\x01" * 32).pin, self.path)
        self.ctl.load_config()
        second = tls.Fingerprint(b"\x02" * 32)
        self.creds.change_server("https://second.invalid:8443", second)
        self.ctl.load_config()
        self.assertEqual(self.trust.pin("https://second.invalid:8443"), second)
        self.trust.decide("https://second.invalid:8443", tls.CertificateInfo(second, "", None), False)
        self.assertIsNone(self.ctl.certificate_issue())

    def test_same_origin_keeps_it_all(self):
        self.creds.set_secret(self.URL, "wak_first")
        self.creds.change_server(self.URL + "/")
        self.assertEqual(conf.load_config(self.creds, self.path).password, "wak_first")

    def test_local_server_uses_the_conf(self):
        self.creds.change_server("http://127.0.0.1:9000")
        self.assertEqual(conf.server_keys(self.path)["auth"], "conf")

    def test_keyring_written_before_the_file_is_blanked(self):
        self.creds.set_secret(self.URL, "")                                         # start from a conf password
        conf.write_key("AUTH", "conf", self.path)
        cfg = core.Config.load(self.path)
        cfg.password = "pw-in-file"
        cfg.save(self.path)
        self.secrets.password_lookup_sync = lambda *a: "something else"            # the read-back disagrees
        self.assertEqual(self.creds.set_secret(self.URL, "wak_new"), "conf")
        self.assertEqual(core.Config.load(self.path).password, "wak_new")           # kept in the file, not lost


    def test_a_dismissed_keyring_is_asked_again(self):
        self.creds.set_secret(self.URL, "wak_first")
        self.creds._cache.clear()                                                   # a fresh start
        self.secrets.fail = True                                                    # KWallet locked, prompt dismissed
        self.assertEqual(conf.load_config(self.creds, self.path).password, "")
        self.secrets.fail = False                                                   # unlocked now
        self.assertEqual(conf.load_config(self.creds, self.path).password, "wak_first")

    def test_a_failed_write_never_binds_the_old_secret_to_the_new_origin(self):
        cfg = core.Config.load(self.path)
        conf.write_key("AUTH", "conf", self.path)
        cfg.password = "old-secret"
        cfg.save(self.path)
        real = conf.write_key

        def failing(key, value, path=None):
            if key == "AUTH":
                raise OSError(28, "No space left on device")
            return real(key, value, path)

        conf.write_key = failing
        try:
            with self.assertRaises(OSError):
                self.creds.change_server("https://second.invalid:8443")
        finally:
            conf.write_key = real
        after = core.Config.load(self.path)
        self.assertEqual(after.app_url, self.URL)                                   # APP_URL is written last
        self.assertEqual(after.password, "")                                        # the old secret went first

    def test_send_anyway_never_survives_an_origin_change(self):
        conf.write_key("ALLOW_PLAIN_PASSWORD", "http://second.invalid", self.path)
        self.creds.change_server("http://second.invalid")
        self.assertEqual(conf.server_keys(self.path)["allow_plain_password"], "")

    def test_revoked_key_says_pair_again(self):
        self.creds.set_secret(self.URL, "wak_revoked")
        self.ctl.load_config()
        line1, line2 = controller.result_line(core.Result("wrong-password"), paired=True)
        self.assertEqual((line1, line2), ("Sign-in refused", "pair again in Settings"))
        self.ctl._apply(core.Result("wrong-password", message="set PASSWORD in dictate.conf"))
        self.assertEqual(self.notes[-1], "Sign-in refused — pair again in Settings")


class FakeRecording:
    """Stands in for core.CallRecording: no pw-record, nothing on disk but what the test puts there."""
    made = []

    def __init__(self, call_id, *, root, app, tap, mic, serials, logger):
        self.call_id, self.root, self.app, self.tap, self.mic, self.serials = call_id, root, app, tap, mic, serials
        self.folder = os.path.join(root, call_id)
        self.started = self.stopped = False
        self.marks = 0
        self.targets = []
        self.db = (-20.0, -25.0)
        FakeRecording.made.append(self)

    def start(self):
        if getattr(FakeRecording, "fail", None):
            raise core.RecorderError(FakeRecording.fail)
        self.started = True
        os.makedirs(self.folder, exist_ok=True)
        with open(os.path.join(self.folder, "you.wav"), "wb") as handle:
            handle.write(b"x" * 100)

    def stop(self):
        self.stopped = True

    def levels(self):
        return self.db

    def add_mark(self):
        self.marks += 1
        return True

    def retarget(self, serials):
        self.targets.append(list(serials))


ZOOM = {"binary": "zoom", "name": "", "pid": 7, "input": True, "output": True, "serials": ["777"]}


class Calls(Base):
    """P5 S10: the call controller on fakes (no pactl, no pw-record, no network, no real clock)."""

    def setUp(self):
        super().setUp()
        FakeRecording.made, FakeRecording.fail = [], None
        self.clock = [1000.0]
        self.opened, self.written, self.uploads, self.acks = [], [], [], []
        self.poll = [ZOOM]
        self.consent_known = True
        self.ack_ok = True
        self.upload_ok = True
        self.keys = {"detect": True, "apps": list(core.MEETING_APP_IDS), "tap": "app"}
        self.event = {"title": "Weekly sync", "starts_at": "2026-11-18T10:00:00+00:00",
                      "ends_at": "2026-11-18T10:45:00+00:00"}
        self.root = os.path.join(os.environ["XDG_STATE_HOME"], "whisper-asr", "calls-test-" + self.id().split(".")[-1])
        self.cc = self.ctl.calls = calls.CallController(
            self.ctl, scheduler=self.ctl.scheduler, spawn=lambda fn, name: fn(), now=lambda: self.clock[0],
            users=lambda: self.poll, recorder=FakeRecording, upload=self.fake_upload,
            consent=lambda config: self.consent_known, ack=self.fake_ack, calendar=lambda config: self.event,
            keys=lambda path: dict(self.keys), write_key=lambda key, value, path: self.written.append((key, value)),
            root=self.root)
        self.ctl._open_console = lambda path: self.opened.append(path) or True
        self.verbs = []
        self.ctl.verb_handlers.append(self.verbs.append)
        self.ctl.load_config()

    def fake_ack(self, config):
        self.acks.append(config.app_url)
        return self.ack_ok

    def fake_upload(self, config, root, call_id, logger):
        self.uploads.append(call_id)
        return core.CallUpload(True, "job-1", "/#/job/job-1") if self.upload_ok else core.CallUpload(False, reason="the app said no")

    def tick(self, seconds=1):
        for _ in range(seconds):
            self.clock[0] += 1
            self.cc._tick()

    def prompt(self):
        self.tick(10)                                        # the mic is seen at 2 s (a poll); 8 s later it prompts
        self.assertEqual(self.cc.view()["state"], "prompt")

    def record(self):
        self.prompt()
        self.cc.card_action("record")
        self.assertEqual(self.cc.view()["state"], "recording")

    def test_a_meeting_app_on_the_mic_for_8_seconds_prompts_with_the_calendar_event(self):
        self.tick(9)
        self.assertEqual(self.cc.view()["state"], "idle")
        self.tick(1)
        view = self.cc.view()
        self.assertEqual((view["state"], view["app"], view["title"]),
                         ("prompt", {"id": "zoom", "name": "Zoom", "is_browser": False}, "Weekly sync"))
        self.assertEqual((view["when"] is not None, view["first_time"], view["blocked"], view["detect_available"]),
                         (True, False, False, True))
        self.assertIn("recording", view["consent_text"])

    def test_record_starts_you_and_the_apps_stream_and_stop_uploads_then_open_shows_the_job(self):
        self.record()
        rec = FakeRecording.made[0]
        self.assertEqual((rec.call_id, rec.app.id, rec.tap, rec.serials, rec.started), ("c1010", "zoom", "app", ["777"], True))
        self.tick(2)
        self.assertEqual(self.cc.view()["levels"], (40 / 60, 35 / 60))
        self.cc.mark()
        self.assertEqual((rec.marks, self.cc.view()["marks"]), (1, 1))
        self.cc.pill_action("Stop")
        self.assertTrue(rec.stopped)
        self.assertEqual(self.uploads, ["c1010"])
        view = self.cc.view()
        self.assertEqual((view["state"], view["job_url"]), ("done", "/#/job/job-1"))
        self.cc.pill_action("Open")
        self.assertEqual(self.opened, ["/#/job/job-1"])
        self.assertEqual(self.cc.view()["state"], "idle")

    def test_first_time_shows_the_notice_and_understand_records_even_if_the_save_fails(self):
        self.consent_known = False
        self.prompt()
        self.cc.card_action("record")
        self.assertEqual((self.cc.view()["state"], self.cc.view()["first_time"]), ("notice", True))
        self.assertEqual(FakeRecording.made, [])                      # nothing records before "I understand"
        self.cc.card_key("Return")                                    # a stray Return never acknowledges
        self.assertEqual((self.cc.view()["state"], self.acks), ("notice", []))
        self.ack_ok = False
        self.cc.card_action("understand")
        self.assertEqual(len(self.acks), 1)
        self.assertEqual(self.cc.view()["state"], "recording")
        self.assertTrue(any("not saved" in line for line in self.logs))

    def test_return_records_on_the_prompt_only_after_0_6_seconds_and_escape_is_not_now(self):
        self.prompt()
        self.cc._card_at = self.clock[0]                              # it just appeared
        self.assertTrue(self.cc.card_key("Return"))
        self.assertEqual(self.cc.view()["state"], "prompt")           # a stray Return: nothing recorded
        self.clock[0] += 1
        self.cc.card_key("Return")
        self.assertEqual(self.cc.view()["state"], "recording")
        self.cc.stop()
        self.cc.dismiss()
        self.poll = []
        self.cc.manual()
        self.assertEqual(self.cc.view()["state"], "recording")

    def test_escape_on_the_prompt_is_not_now(self):
        self.prompt()
        self.assertTrue(self.cc.card_key("Escape"))
        self.assertEqual(self.cc.view()["state"], "idle")

    def test_never_writes_meeting_apps_without_the_app_and_not_this_call_stays_quiet(self):
        self.prompt()
        self.cc.card_action("never")
        self.assertEqual(self.written, [("MEETING_APPS", "teams,webex,slack,discord,chrome,edge,firefox,brave,vivaldi,opera")])
        self.assertEqual(self.cc.view()["state"], "idle")
        self.keys["apps"] = ["zoom"]
        self.cc.machine.enabled.add("zoom")
        self.tick(20)
        self.assertEqual(self.cc.view()["state"], "idle")             # prompted once per mic session

    def test_settings_asks_the_app_for_the_calls_page(self):
        self.prompt()
        self.cc.card_action("settings")
        self.assertEqual(self.verbs, ["calls"])
        self.assertEqual(self.cc.view()["state"], "prompt")

    def test_a_failed_upload_keeps_the_call_and_retry_goes_again(self):
        self.upload_ok = False
        self.record()
        self.cc.stop()
        view = self.cc.view()
        self.assertEqual((view["state"], view["reason"]), ("failed", "the app said no"))
        self.upload_ok = True
        self.cc.pill_action("Retry")
        self.assertEqual((self.uploads, self.cc.view()["state"]), (["c1010", "c1010"], "done"))

    def test_a_start_failure_says_why_and_retry_just_dismisses(self):
        FakeRecording.fail = "pw-record didn't start: no node"
        self.prompt()
        self.cc.card_action("record")
        view = self.cc.view()
        self.assertEqual((view["state"], view["reason"]), ("failed", "Couldn't record: pw-record didn't start: no node"))
        self.assertEqual(self.uploads, [])
        self.cc.pill_action("Retry")
        self.assertEqual(self.cc.view()["state"], "idle")

    def test_a_call_kept_on_disk_is_counted_and_retry_uploads_it(self):
        folder = os.path.join(self.root, "c5")
        core.private_dir(folder)
        with open(os.path.join(folder, "you.wav"), "wb") as handle:
            handle.write(b"x" * 100)
        self.cc.start()
        self.assertEqual(self.cc.view()["pending"], 1)
        self.cc.retry()
        self.assertEqual((self.uploads, self.cc.view()["pending"]), (["c5"], 1))      # the fake kept the folder

    def test_the_call_ends_after_30_s_and_stops_by_itself_after_2_minutes(self):
        self.record()
        self.poll = []
        self.tick(33)                                                 # 30 s after the app was last on the mic
        self.assertEqual(self.cc.view()["state"], "callEnded")
        self.tick(30)
        self.assertEqual(round(self.cc.view()["ended_for"]), 31)   # ended at 1042, now 1073
        self.cc.pill_action("Keep")
        self.assertEqual(self.cc.view()["state"], "recording")
        self.tick(200)
        self.assertEqual(self.cc.view()["state"], "recording")        # Keep means keep: no second question

    def test_a_call_that_ended_stops_by_itself(self):
        self.record()
        self.poll = []
        self.tick(30 + 3 + 120)
        self.assertEqual((self.cc.view()["state"], self.uploads), ("done", ["c1010"]))
        self.assertTrue(FakeRecording.made[0].stopped)

    def test_the_apps_new_stream_is_followed(self):
        self.record()
        self.poll = [dict(ZOOM, serials=["888"])]
        self.tick(2)
        self.assertIn(["888"], FakeRecording.made[0].targets)

    def test_a_key_cannot_record_calls(self):
        self.creds.set_secret(self.URL, "wak_paired")
        self.ctl.load_config()
        self.tick(12)                                        # no prompt at all: it could never record
        self.assertTrue(self.cc.view()["blocked"])
        self.cc.manual()
        self.assertEqual((self.cc.view()["state"], FakeRecording.made), ("idle", []))

    def test_manual_record_and_the_off_switch(self):
        self.poll = []
        self.cc.manual()
        self.assertEqual((self.cc.view()["state"], FakeRecording.made[0].tap, FakeRecording.made[0].app), ("recording", "all", None))
        self.cc.set_detect(False)
        self.assertEqual((self.written, self.cc.view()["detect"]), ([("MEETING_DETECT", "off")], False))

    def test_a_detection_switch_off_never_prompts_and_missing_pactl_is_reported(self):
        self.keys["detect"] = False
        self.tick(20)
        self.assertEqual(self.cc.view()["state"], "idle")
        self.keys["detect"] = True
        self.poll = None
        self.tick(4)
        self.assertFalse(self.cc.view()["detect_available"])

    def test_dictating_blocks_the_prompt_and_a_recording_blocks_dictating(self):
        self.assertTrue(self.ctl.start("dictate"))                     # a take is live: the controller tells the calls
        self.tick(20)
        self.assertEqual(self.cc.view()["state"], "idle")
        self.ctl.cancel()
        self.record()
        self.assertFalse(self.ctl.start("dictate"))                    # one microphone: refused, the call goes on
        self.assertEqual((self.engines[0].started, len(self.engines), self.cc.view()["state"]), (True, 1, "recording"))

    def test_the_controller_routes_the_pill_card_and_keys_to_the_call(self):
        self.prompt()
        self.ctl.card_action("notNow")
        self.assertEqual(self.cc.view()["state"], "idle")
        self.poll = []
        self.ctl.calls.manual()
        self.ctl.pill_action("Stop")
        self.assertEqual(self.cc.view()["state"], "done")
        self.ctl.pill_cancel()
        self.assertEqual(self.cc.view()["state"], "idle")

    def test_the_pill_surface_shows_the_call_and_not_the_take(self):
        surface = self.ctl.surface = FakeSurface()
        self.record()
        state, model, card = surface.last
        self.assertEqual((model.line1[-6:], model.bars, card), ("· Call", True, None))
        self.cc.stop()
        self.assertEqual(surface.last[1].action, "Open")

    def test_shutdown_stops_the_streams_and_keeps_the_folder(self):
        self.record()
        self.cc.shutdown()
        self.assertTrue(FakeRecording.made[0].stopped)
        self.assertTrue(os.path.isdir(FakeRecording.made[0].folder))
        self.assertFalse(self.cc._tick())


    def test_nothing_records_before_i_understand_and_the_ack_is_sent_once(self):
        self.consent_known = False
        self.prompt()
        self.cc.card_action("record")
        self.assertEqual((self.cc.view()["state"], FakeRecording.made), ("notice", []))
        self.cc.card_key("Return")                               # a stray Return never acknowledges
        self.assertEqual((self.cc.view()["state"], self.acks), ("notice", []))
        self.cc.card_action("understand")
        self.assertEqual((self.cc.view()["state"], len(self.acks), len(FakeRecording.made)), ("recording", 1, 1))

    def test_a_kept_call_is_retried_by_a_fresh_controller_after_a_restart(self):
        self.record()
        self.upload_ok = False
        self.cc.stop()
        self.assertEqual(self.cc.view()["state"], "failed")
        fresh = calls.CallController(self.ctl, scheduler=self.ctl.scheduler, spawn=lambda fn, name: fn(),
                                     now=lambda: self.clock[0], users=lambda: [], recorder=FakeRecording,
                                     upload=self.fake_upload, consent=lambda c: True, ack=self.fake_ack,
                                     calendar=lambda c: None, keys=lambda p: dict(self.keys),
                                     write_key=lambda *a: None, root=self.root)
        fresh.start()
        self.assertEqual(fresh.view()["pending"], 1)
        self.upload_ok = True
        fresh.retry()
        self.assertEqual((self.uploads[-1], fresh.view()["pending"]), ("c1010", 1))   # fake upload does not delete

    def test_a_take_is_refused_while_recording_and_no_prompt_while_dictating(self):
        self.record()
        self.assertFalse(self.ctl.start("dictate"))

    def test_a_lingering_failed_call_pill_never_hijacks_a_dictation_take(self):
        self.upload_ok = False
        self.record()
        self.cc.stop()
        self.assertEqual(self.cc.view()["state"], "failed")
        self.ctl.surface = FakeSurface()
        self.assertTrue(self.ctl.start("dictate"))
        self.assertEqual(self.ctl.surface.last[0], "listening")      # the take's pill, not the call's
        self.ctl.pill_action("Stop")                                       # Stop acts on the take, not the call
        self.assertTrue(self.engines[-1].finished)
        self.assertEqual(self.cc.view()["state"], "failed")
        self.assertTrue(self.ctl.start("dictate"))
        self.ctl.pill_cancel()                                             # x acts on the take, the call pill stays
        self.assertEqual((self.cc.view()["state"], self.ctl.state), ("failed", "idle"))

    def test_a_lingering_failed_call_pill_never_covers_a_finished_take(self):
        self.upload_ok = False
        self.record()
        self.cc.stop()
        self.ctl.surface = FakeSurface()
        self.ctl.state = "paste-denied"                                    # a take that ended, with its buttons
        self.ctl.refresh_pill()
        self.assertEqual(self.ctl.surface.last[0], "paste-denied")         # the take's pill, not the call's
        copied = []
        self.ctl.copy_last = lambda: copied.append(1)
        self.ctl.pill_action("Copy")                                       # the take's button acts on the take
        self.assertEqual((copied, self.cc.view()["state"]), ([1], "failed"))

    def test_a_lingering_failed_call_pill_never_hides_an_assistant_card(self):
        self.upload_ok = False
        self.record()
        self.cc.stop()
        self.ctl.state, self.ctl.card = "idle", object()                  # an answer card shows while state is idle
        self.assertIsNone(self.ctl._call_view())

    def test_an_error_in_a_tick_is_logged_and_the_timer_lives_on(self):
        self.cc._read_levels = lambda: 1 / 0
        self.cc.machine.state = "recording"
        self.assertTrue(self.cc._tick())
        self.assertIn("call: tick failed (ZeroDivisionError)", self.logs)

    def test_a_failed_consent_post_keeps_the_notice_for_next_time(self):
        self.consent_known, self.ack_ok = False, False
        self.prompt()
        self.cc.card_action("record")
        self.cc.card_action("understand")
        self.assertEqual((self.cc.view()["state"], self.cc.view()["first_time"]), ("recording", True))

    def test_a_late_consent_answer_after_cancel_starts_nothing(self):
        self.cc._acknowledged(True)
        self.assertEqual((self.cc.view()["state"], FakeRecording.made), ("idle", []))

    def test_a_stale_unknown_consent_answer_after_i_understand_is_ignored(self):
        self.cc._consent_needed = False
        self.cc._prepared(None, None)
        self.assertFalse(self.cc.view()["first_time"])

    def test_a_failed_retry_of_a_kept_call_tells_the_owner(self):
        folder = os.path.join(self.root, "c5")
        core.private_dir(folder)
        with open(os.path.join(folder, "you.wav"), "wb") as handle:
            handle.write(b"x" * 100)
        self.upload_ok = False
        said = []
        self.ctl.say = lambda *a, **k: said.append(a)
        self.cc.start()
        self.cc.retry()
        self.assertEqual(said, [("Call upload failed", "the app said no")])
        self.assertEqual(self.cc.view()["pending"], 1)


if __name__ == "__main__":
    unittest.main(verbosity=1)
