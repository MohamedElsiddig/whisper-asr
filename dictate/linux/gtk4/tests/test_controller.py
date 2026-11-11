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
from dictate_gtk4 import conf, controller, tls  # noqa: E402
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


if __name__ == "__main__":
    unittest.main(verbosity=1)
