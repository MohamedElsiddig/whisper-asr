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

    def test_assistant_waits_for_the_pill(self):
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
