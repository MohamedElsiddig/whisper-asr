#!/usr/bin/env python3
"""GTK 4 Whisper Dictate — the pure parts: URL policy, TLS pins (shared vectors), pairing, conf + secrets, server state,
history rows, tray rows, the shortcut portal request and the pill placement decision. No display, no bus."""
import base64
import datetime
import json
import os
import stat
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _paths  # noqa: E402,F401

import dictate_core as core  # noqa: E402
from dictate_gtk4 import conf, history, pairing, pill, server_state, server_url, shortcuts_portal, tls  # noqa: E402
from dictate_gtk4 import gtk3_helpers as g3  # noqa: E402
from dictate_gtk4 import tray_model  # noqa: E402
from dictate_gtk4.keyring_store import SecretStore  # noqa: E402
from sample import CHROME, call_view  # noqa: E402


# --------------------------------------------------------------------------- URL policy (shared vectors)
class ServerUrlPolicy(unittest.TestCase):
    def test_shared_vectors(self):
        cases = _paths.load_json("server_url_policy.json")["cases"]
        self.assertGreater(len(cases), 30)
        for case in cases:
            verdict, _text = server_url.evaluate(case["url"])
            self.assertEqual(verdict, case["expect"], f"{case['url']!r}: {case['why']}")

    def test_origin_and_display(self):
        self.assertEqual(server_url.origin_of("HTTPS://GPU-Laptop.local:443/x"), "https://gpu-laptop.local")
        self.assertEqual(server_url.origin_of("http://[::1]:9000"), "http://[::1]:9000")
        self.assertEqual(server_url.display_host("https://192.168.1.50:8443"), "192.168.1.50")
        self.assertTrue(server_url.is_remote("https://gpu-laptop.local:8443"))
        self.assertFalse(server_url.is_remote("http://127.0.0.1:9000"))

    def test_password_over_plain_http(self):
        self.assertTrue(server_url.password_blocked("http://gpu-laptop.local:9000", "password", ""))
        self.assertFalse(server_url.password_blocked("http://gpu-laptop.local:9000", "password",
                                                     "http://gpu-laptop.local:9000"))
        self.assertFalse(server_url.password_blocked("http://gpu-laptop.local:9000", "key", ""))
        self.assertFalse(server_url.password_blocked("http://127.0.0.1:9000", "password", ""))
        self.assertFalse(server_url.password_blocked("https://gpu-laptop.local:8443", "password", ""))
        self.assertEqual(server_url.credential_kind("wak_abc"), "key")
        self.assertEqual(server_url.credential_kind("hunter2"), "password")


# --------------------------------------------------------------------------- TLS pins (shared vectors)
class TlsPins(unittest.TestCase):
    def test_shared_vectors(self):
        data = _paths.load_json("tls_pins.json")
        for vector in data["vectors"]:
            info = tls.parse_certificate(base64.b64decode(vector["cert_der_b64"]))
            self.assertIsNotNone(info, vector["name"])
            self.assertEqual(info.fingerprint.b64, vector["spki_sha256_b64"], vector["name"])
            self.assertEqual(info.fingerprint.short, vector["short"], vector["name"])
            self.assertEqual(tls.Fingerprint.from_pin("sha256/" + vector["spki_sha256_b64"]), info.fingerprint)
            self.assertTrue(info.subject.endswith(".invalid"), info.subject)
            self.assertIsNotNone(info.not_after)
        for bad in data["malformed"]:
            self.assertIsNone(tls.parse_certificate(base64.b64decode(bad["cert_der_b64"])), bad["name"])
        self.assertIsNone(tls.parse_certificate(b""))
        self.assertIsNone(tls.parse_certificate(None))

    def test_pin_text(self):
        fp = tls.Fingerprint(bytes(range(32)))
        self.assertEqual(tls.Fingerprint.from_pin(fp.pin), fp)
        self.assertIsNone(tls.Fingerprint.from_pin("sha1/abc"))
        self.assertIsNone(tls.Fingerprint.from_pin("sha256/!!!"))
        self.assertIsNone(tls.Fingerprint.from_pin("sha256/" + base64.b64encode(b"short").decode()))
        self.assertEqual(fp.short_lines, ("0001 0203 0405 0607", "0809 0A0B 0C0D 0E0F"))

    def _info(self, n):
        return tls.CertificateInfo(tls.Fingerprint(bytes([n]) * 32), "x.invalid", None)

    def test_trust_rules(self):
        origin = "https://gpu-laptop.local:8443"
        store = tls.TrustStore()
        changes = []
        store.on_pin_change = lambda o, p: changes.append((o, p))
        first = store.decide(origin, self._info(1), False)
        self.assertEqual(first.kind, "untrusted")                 # first contact: ask
        self.assertEqual(store.issue(origin).kind, "untrusted")
        store.approve(first.issue)                                # Trust This Server
        self.assertEqual(changes, [(origin, self._info(1).fingerprint)])
        self.assertEqual(store.decide(origin, self._info(1), False).link, "pinned")
        changed = store.decide(origin, self._info(2), True)       # pinned + other key = hard stop, CA or not
        self.assertEqual(changed.kind, "changed")
        self.assertEqual(changed.issue.pinned, self._info(1).fingerprint)
        self.assertIsNotNone(store.blocking_issue(origin + "/v1"))
        store.forget(origin)
        self.assertIsNone(store.pin(origin))
        self.assertEqual(store.decide(origin, self._info(3), True).link, "ca")
        self.assertEqual(store.decide(origin, self._info(4), False).kind, "changed")   # Mac review S1
        self.assertIsNone(store.blocking_issue("http://gpu-laptop.local:9000"))

    def test_load_keeps_ca_memory_when_unchanged(self):
        origin = "https://a.invalid"
        store = tls.TrustStore()
        store.decide(origin, self._info(5), True)
        store.load(None, origin)                                  # re-reading an unchanged conf keeps it
        self.assertEqual(store.decide(origin, self._info(6), False).kind, "changed")

    def test_issue_from_error(self):
        issue = tls.Issue("changed", "https://a.invalid", tls.Fingerprint(b"\x01" * 32))
        import urllib.error
        wrapped = urllib.error.URLError(tls.CertificateStop(issue))
        self.assertIs(tls.issue_from_error(wrapped), issue)
        self.assertIsNone(tls.issue_from_error(urllib.error.URLError(OSError("refused"))))
        self.assertIn("changed", issue.message)


# --------------------------------------------------------------------------- pairing
class Pairing(unittest.TestCase):
    def test_codes(self):
        self.assertEqual(pairing.normalise_code(" kxpt 7m3q "), "KXPT-7M3Q")
        self.assertEqual(pairing.normalise_code("KXPT-7M3Q"), "KXPT-7M3Q")
        self.assertIsNone(pairing.normalise_code("KXPT-7M3"))
        self.assertIsNone(pairing.normalise_code("KXPI-7M3Q"))    # I is not in the alphabet
        self.assertIsNone(pairing.normalise_code("KXPT-7M1Q"))    # nor 1
        for dash in "\u2013\u2014\u2212\u2010":                  # a smart-dash en dash must not break a code
            self.assertEqual(pairing.normalise_code(f"KXPT{dash}7M3Q"), "KXPT-7M3Q")
        self.assertEqual(pairing.format_typing("kxpt7m"), "KXPT-7M")
        self.assertEqual(pairing.format_typing("kxp"), "KXP")

    def test_body_and_device(self):
        body = json.loads(pairing.request_body("KXPT-7M3Q", "work\x07 laptop ", "1.1.0"))
        self.assertEqual(body, {"code": "KXPT-7M3Q", "device": {"name": "work laptop", "client": "linux/1.1.0"}})
        self.assertEqual(pairing.device_name("x" * 100), "x" * 64)
        self.assertEqual(pairing.device_name("\x01"), "Linux")

    def test_classify(self):
        ok = pairing.classify(201, {"key": "wak_secret", "key_id": "k1", "name": "Whisper Dictate — lap"})
        self.assertEqual(ok.key_id, "k1")
        self.assertNotIn("wak_secret", repr(ok))                  # never in a log line
        self.assertEqual(pairing.classify(201, {}).kind, "bad_reply")
        self.assertEqual(pairing.classify(401, None).kind, "bad_code")
        self.assertEqual(pairing.classify(409, {"error": {"code": "code_used"}}).kind, "code_used")
        self.assertEqual(pairing.classify(409, {"error": {"code": "too_many_keys"}}).kind, "key_limit")
        self.assertEqual(pairing.classify(422, None).kind, "bad_device")
        busy = pairing.classify(429, None, {"Retry-After": "60"})
        self.assertEqual((busy.kind, busy.retry_after), ("too_many", 60))
        self.assertIn("60 s", busy.message)
        self.assertEqual(server_state.classify(401, {"error": {"code": "key_revoked"}}, 5)["line"], "Sign-in refused — pair again")
        self.assertEqual(server_state.classify(401, None, 5)["line"], "Sign-in refused")
        self.assertEqual(pairing.classify(404, None).kind, "unsupported")
        self.assertEqual(pairing.classify(500, None).message, "The server answered HTTP 500.")
        self.assertEqual(pairing.Failure("bad_code").message, pairing.CODE_DID_NOT_WORK)
        self.assertEqual(pairing.Failure("code_used").message, pairing.CODE_ALREADY_USED)

    def test_unpair_outcomes(self):
        import urllib.error

        def opener(status):
            class O:
                def open(self, *_a, **_k):
                    raise urllib.error.HTTPError("https://a.invalid", status, "x", {}, None)
            return O()
        for status, want in ((401, "already_gone"), (410, "already_gone"), (500, "not_reached")):
            self.assertEqual(pairing.unpair("https://a.invalid", "wak_x", opener=opener(status)), want)

    def test_malformed_code_sends_nothing(self):
        class Boom:
            def open(self, *_a, **_k):
                raise AssertionError("nothing may be sent")
        self.assertEqual(pairing.pair("https://a.invalid", "nope", opener=Boom()).kind, "malformed")
        self.assertEqual(pairing.pair("ftp://a", "KXPT-7M3Q", opener=Boom()).kind, "unreachable")


# --------------------------------------------------------------------------- conf + secrets
class FakeSecret:
    """The part of gi.repository.Secret the store uses, in memory."""

    class SchemaFlags:
        NONE = 0

    class SchemaAttributeType:
        STRING = 0

    COLLECTION_DEFAULT = "default"

    class Schema:
        @staticmethod
        def new(name, flags, attrs):
            return (name, tuple(attrs))

    def __init__(self):
        self.items = {}
        self.fail = False

    def _check(self):
        if self.fail:
            raise RuntimeError("org.freedesktop.Secret.Error.IsLocked: the collection is locked")

    def password_store_sync(self, schema, attrs, collection, label, secret, cancellable):
        self._check()
        self.items[attrs["origin"]] = (label, secret)
        return True

    def password_lookup_sync(self, schema, attrs, cancellable):
        self._check()
        item = self.items.get(attrs["origin"])
        return item[1] if item else None

    def password_clear_sync(self, schema, attrs, cancellable):
        self._check()
        return self.items.pop(attrs["origin"], None) is not None


def read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


class ConfAndSecrets(unittest.TestCase):
    def setUp(self):
        self.path = os.path.join(os.environ["XDG_CONFIG_HOME"], "whisper-asr", f"t-{self.id()}.conf")
        os.makedirs(os.path.dirname(self.path), mode=0o700, exist_ok=True)
        core.Config(app_url="https://gpu-laptop.local:8443", password="hunter2").save(self.path)

    def test_write_key_keeps_lines(self):
        with open(self.path, "a", encoding="utf-8") as handle:
            handle.write("# mine\nCUSTOM=1\n")
        conf.write_key("TLS_PIN", "sha256/abc=", self.path)
        conf.write_key("TLS_PIN", "sha256/def=", self.path)
        text = read(self.path)
        self.assertEqual(text.count("TLS_PIN="), 1)
        self.assertIn("TLS_PIN=sha256/def=", text)
        self.assertIn("# mine", text)
        self.assertIn("CUSTOM=1", text)
        self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)
        with self.assertRaises(ValueError):
            conf.write_key("APP_URL", "x", self.path)

    def test_migrate_to_keyring_and_back(self):
        fake = FakeSecret()
        creds = conf.Credentials(SecretStore(fake), self.path)
        config = core.Config.load(self.path)
        self.assertTrue(creds.migrate(config))
        self.assertEqual(fake.items["https://gpu-laptop.local:8443"][1], "hunter2")
        self.assertNotIn("hunter2", read(self.path))    # out of the file
        self.assertEqual(conf.server_keys(self.path)["auth"], "keyring")
        self.assertEqual(conf.load_config(creds, self.path).password, "hunter2")
        self.assertIn("keyring", creds.note())
        # a save of a config that carries the secret never writes it back
        loaded = conf.load_config(creds, self.path)
        loaded.model = "cohere"
        conf.save_config(loaded, creds, self.path)
        self.assertNotIn("hunter2", read(self.path))
        self.assertFalse(creds.migrate(conf.load_config(creds, self.path)))       # once only

    def test_no_libsecret_keeps_the_file(self):
        creds = conf.Credentials(SecretStore(load=False), self.path)
        self.assertFalse(creds.store.available)
        self.assertFalse(creds.migrate(core.Config.load(self.path)))
        self.assertEqual(creds.set_secret("https://gpu-laptop.local:8443", "wak_k"), "conf")
        self.assertEqual(core.Config.load(self.path).password, "wak_k")
        self.assertIn("No keyring", creds.note())

    def test_locked_keyring_falls_back(self):
        fake = FakeSecret()
        fake.fail = True
        store = SecretStore(fake)
        creds = conf.Credentials(store, self.path)
        self.assertEqual(creds.set_secret("https://gpu-laptop.local:8443", "wak_k"), "conf")
        self.assertIn("locked", store.last_error)

    def test_secret_per_origin(self):
        fake = FakeSecret()
        creds = conf.Credentials(SecretStore(fake), self.path)
        creds.set_secret("https://a.invalid", "wak_a")
        creds.set_secret("https://b.invalid:8443", "wak_b")
        self.assertEqual(set(fake.items), {"https://a.invalid", "https://b.invalid:8443"})
        creds.forget("https://a.invalid")
        self.assertEqual(set(fake.items), {"https://b.invalid:8443"})


# --------------------------------------------------------------------------- server state
class ServerState(unittest.TestCase):
    def test_classify(self):
        data = {"auth": {"via": "key", "key": {"id": "k", "name": "n", "prefix": "wak_k3x9"},
                         "can_change_settings": False},
                "worker": {"online": True, "model": "large-v3-turbo"}, "history": {"enabled": True},
                "assistant": {"enabled": False}, "text_model": {"source": "lmstudio", "model": "m", "ready": True},
                "gpu_share": {"policy": "smart"}}
        st = server_state.classify(200, data, 42)
        self.assertEqual(st["line"], "Connected · 42 ms")
        self.assertFalse(st["can_change_settings"])
        self.assertEqual(st["text_model"]["state"], "ready")
        self.assertEqual(st["gpu_policy"], "smart")
        self.assertFalse(st["assistant"])
        self.assertEqual(server_state.classify(0, None, 0)["state"], "unreachable")
        self.assertEqual(server_state.classify(401, None, 0)["state"], "password")
        fallback = {"state": "connected", "line": "old"}
        self.assertIs(server_state.classify(404, None, 0, fallback=fallback), fallback)

    def test_certificate_state(self):
        import urllib.error
        issue = tls.Issue("changed", "https://gpu-laptop.local:8443", tls.Fingerprint(b"\x02" * 32))
        st = server_state.classify(0, None, 0, urllib.error.URLError(tls.CertificateStop(issue)))
        self.assertEqual((st["state"], st["line"]), ("certificate", "Certificate changed"))

    def test_tray_header_is_text_free(self):
        self.assertEqual(server_state.tray_header({"state": "connected"}, "https://gpu-laptop.local:8443"),
                         "Whisper Dictate · Ready · gpu-laptop.local")
        self.assertEqual(server_state.tray_header(None, "", "listening"), "Whisper Dictate · Recording")
        self.assertIn("Can't reach", server_state.tray_header({"state": "unreachable"}, "http://127.0.0.1:9000"))


# --------------------------------------------------------------------------- history
def entry(**kw):
    base = {"id": "take-0001", "created_at": "2026-11-11T13:21:00.000Z", "client": "linux", "mode": "dictate",
            "target": None, "app": {"id": None, "name": "Kate"}, "status": "ok", "audio_available": True,
            "audio_sec": 4.0, "model": "large-v3-turbo",
            "text": {"spoken": "um so the meeting moved", "translated": None, "cleaned": "So the meeting moved.",
                     "copy": "So the meeting moved.", "delivered": "cleaned", "truncated": False},
            "steps": {"transcribe": {"status": "ok", "sec": 1.2, "model": "large-v3-turbo"},
                      "cleanup": {"status": "ok", "style": "light", "sec": 0.8},
                      "paste": {"status": "pasted", "via": "portal"}}}
    base.update(kw)
    return base


class History(unittest.TestCase):
    def test_row_text_first(self):
        r = history.row(entry(), datetime.timezone.utc)
        self.assertEqual(r["title"], "So the meeting moved.")
        self.assertEqual(r["meta"], "13:21 · Kate · Pasted · Light")
        self.assertEqual(r["icon"], history.MODE_ICONS["dictate"])
        self.assertFalse(r["rtl"])

    def test_arabic_rtl_and_translate(self):
        ar = "سأرسل التقرير قبل نهاية اليوم"
        item = entry(mode="translate", target="ar", app={"name": "Firefox"},
                     text={"spoken": "I'll send it", "translated": ar, "cleaned": None, "copy": ar,
                           "delivered": "translated"})
        r = history.row(item, datetime.timezone.utc)
        self.assertTrue(r["rtl"])
        self.assertIn("Translated → Arabic", r["meta"])
        d = history.detail(item)
        self.assertTrue(d["blocks"][0]["rtl"])
        self.assertEqual(d["blocks"][0]["label"], "Translated → Arabic (pasted)")

    def test_failed_with_retry(self):
        item = entry(status="failed", text={"spoken": None, "translated": None, "cleaned": None, "copy": None},
                     steps={"transcribe": {"status": "failed", "code": "worker_offline"}}, audio_sec=6.2,
                     app={"name": "Konsole"})
        r = history.row(item, datetime.timezone.utc)
        self.assertTrue(r["failed"])
        self.assertTrue(r["retry"])
        self.assertEqual(r["title"], "Failed · Can't reach the worker")
        self.assertIn("6 s of audio kept", r["meta"])

    def test_edit_and_assistant(self):
        ed = entry(mode="edit", text={"instruction": "make it polite", "original": "send the draft",
                                      "edited": "Could you send the draft, please?",
                                      "copy": "Could you send the draft, please?", "spoken": "make it polite"},
                   steps={"edit": {"status": "ok"}, "paste": {"status": "pasted"}})
        r = history.row(ed, datetime.timezone.utc)
        self.assertIn("✎ “make it polite”", r["meta"])
        self.assertIn("Replaced", r["meta"])
        self.assertEqual([b["label"] for b in history.detail(ed)["blocks"]], ["Result", "Original"])
        self.assertFalse(history.detail(ed)["can_reclean"])
        asked = entry(mode="assistant", text={"command": "summarise", "answer": "Three points.",
                                              "copy": "Three points."},
                      steps={"assistant": {"status": "ok"}})
        self.assertIn("Answered", history.row(asked)["meta"])

    def test_retranscribe_choices(self):
        def keys(models, sec):
            return [k for k, _label in history.retranscribe_choices(models, sec)]
        both = {"cohere-transcribe-2", "large-v3-turbo-ar"}
        self.assertEqual(keys(both, 6.2), [None, "turbo", "turbo-ar"])         # Cohere is the default
        self.assertEqual(keys(both, 2.0), [None, "turbo-ar"])                  # too short for Cohere
        self.assertEqual(keys(set(), 6.2), [None])                             # not installed / unknown
        self.assertEqual(history.retranscribe_choices(both, 6.2)[0][1], "Cohere Transcribe 2 (default)")
        self.assertEqual(history.retranscribe_choices(None, 6.2), [(None, "Default")])

    def test_retranscribe_omits_the_default_model(self):
        with mock.patch.object(history, "_call", return_value=(202, {})) as call:
            history.retranscribe(None, "d1")
            history.retranscribe(None, "d1", model="turbo")
        self.assertEqual([c.args[3] for c in call.call_args_list],
                         [{"cleanup": True}, {"model": "turbo", "cleanup": True}])

    def test_status_words(self):
        spoken = entry(text={"spoken": "x", "copy": "x", "delivered": "spoken"},
                       steps={"cleanup": {"status": "client-timeout"}, "paste": {"status": "pasted"}})
        self.assertEqual(history.status_word(spoken), "Pasted as spoken")
        self.assertEqual(history.status_word(entry(steps={"paste": {"status": "copied"}})), "Copied")
        self.assertEqual(history.status_word(entry(steps={"retranscribe": {"status": "running"}})), "Re-transcribing")
        self.assertEqual(history.status_word(entry(steps={})), "Not pasted")

    def test_search_and_filter(self):
        items = [entry(), entry(id="b", mode="translate", target="ar",
                                text={"spoken": "deadline friday", "copy": "x"}), "junk"]
        self.assertEqual(len(history.filter_items(items, "meeting")), 1)
        self.assertEqual(len(history.filter_items(items, "KATE")), 2)    # the app name is searched too
        self.assertEqual(len(history.filter_items(items, "", "translate")), 1)
        self.assertEqual(len(history.filter_items(items, "nothing-like-this")), 0)
        self.assertEqual(len(history.filter_items(items, "meeting", local_search=False)), 2)

    def test_steps_line_has_no_text(self):
        line = history.step_line(entry())
        self.assertEqual(line, "✓ Transcribed 1.2 s · large-v3-turbo  ✓ Cleaned up Light 0.8 s  ✓ Pasted · Ctrl+V")
        self.assertNotIn("meeting", line)

    def test_paths_and_messages(self):
        self.assertEqual(history.list_path(True, " friday "), "/api/dictations?limit=50&q=friday")
        self.assertEqual(history.list_path(False, "friday"), "/v1/dictations?limit=20")
        self.assertEqual(history.action_message(204, None), "")
        self.assertIn("console password", history.action_message(401, None))
        self.assertIn("retention", history.action_message(409, {"code": "audio_gone"}))


# --------------------------------------------------------------------------- tray rows
class Tray(unittest.TestCase):
    CHORDS = {"dictate": "Meta+Ctrl+D", "translate": "Meta+Alt+T", "edit": "Meta+Ctrl+E", "assistant": "Meta+Ctrl+A"}

    def ids(self, rows):
        return [r["id"] for r in rows if r["kind"] != "separator"]

    def test_approved_order(self):
        rows = tray_model.menu_items(header="Whisper Dictate · Ready · gpu-laptop.local", chords=self.CHORDS,
                                     target="ar", has_last_text=True)
        self.assertEqual(self.ids(rows), ["header", "start", "translate", "edit", "assistant", "copy", "history",
                                          "console", "settings", "quit"])
        labels = {r["id"]: r.get("label") for r in rows}
        self.assertEqual(labels["translate"], "Translate into Arabic")
        self.assertEqual(labels["history"], "Dictation History…")
        self.assertEqual(labels["quit"], "Quit Whisper Dictate")
        start = rows[[r["id"] for r in rows].index("start")]
        self.assertEqual(start["shortcut"], [["Super", "Control", "d"]])

    def test_states(self):
        listening = tray_model.menu_items("listening", chords=self.CHORDS)
        self.assertEqual(listening[2]["label"], "Stop and Transcribe")
        self.assertIn("cancel", self.ids(listening))
        self.assertFalse(next(r for r in listening if r["id"] == "translate")["enabled"])
        cert = tray_model.menu_items(certificate="changed")
        self.assertIn("certificate", self.ids(cert))
        self.assertFalse(next(r for r in cert if r["id"] == "start")["enabled"])     # 77-12: Start disabled
        off = tray_model.menu_items(assistant=False, can_retry=True, reachable=False)
        self.assertNotIn("assistant", self.ids(off))
        self.assertIn("try_again", self.ids(off))
        self.assertIn("retry", self.ids(off))
        self.assertFalse(next(r for r in off if r["id"] == "copy")["enabled"])

    def test_text_free(self):
        """W5: nothing but fixed words — the transcript can't reach a label by any argument."""
        rows = tray_model.menu_items("idle", header="Whisper Dictate · Ready · host", has_last_text=True)
        allowed = {"Whisper Dictate · Ready · host", "Start Dictation", "Translate into English",
                   "Edit Selection by Voice", "Ask Assistant", "Copy Last Transcript", "Dictation History…",
                   "Open Whisper ASR", "Settings…", "Quit Whisper Dictate"}
        self.assertEqual({r["label"] for r in rows if r["kind"] != "separator"}, allowed)

    def test_properties(self):
        self.assertEqual(tray_model.properties({"kind": "separator"}), {"type": "separator"})
        header = tray_model.properties({"kind": "header", "label": "A_B", "enabled": True})
        self.assertEqual(header, {"label": "A__B", "enabled": False})
        self.assertEqual(tray_model.dbus_shortcut("RightCtrl"), [])
        self.assertEqual(tray_model.dbus_shortcut("Meta+Alt+F8"), [["Super", "Alt", "F8"]])
        self.assertEqual(tray_model.dbus_shortcut("not a chord+"), [])
        self.assertEqual(tray_model.icon_state("listening", mode="translate"), "translating")
        self.assertEqual(tray_model.icon_state("idle", certificate=True), "error")


# --------------------------------------------------------------------------- P5 S10 calls: pill words + tray rows
class CallWords(unittest.TestCase):
    def buttons(self, card):
        return [(b[0], b[1], b[2], b[3]) for b in card["buttons"]]

    def test_idle_is_nothing(self):
        self.assertEqual(pill.call_words(call_view()), (None, None))
        self.assertEqual(pill.call_words(None), (None, None))

    def test_prompt(self):
        model, card = pill.call_words(call_view("prompt"))
        self.assertIsNone(model)
        self.assertEqual((card["kind"], card["title"], card["meta"], card["avatar"]),
                         ("call-prompt", "Record this call?", "Teams · Q4 launch sync · 10:00–10:45", "Teams"))
        self.assertEqual(card["footer"], "Let everyone know you're recording.")
        self.assertEqual([a for a, _l in card["menu"]], ["notThisCall", "never", "settings"])
        self.assertEqual(card["menu"][1][1], "Never for Teams")
        self.assertEqual(self.buttons(card), [("notNow", "Not now", True, False), ("record", "● Record", True, True)])
        self.assertEqual(g3.card_return_action(card, 1.0), "record")          # Return = Record
        self.assertIsNone(card["warning"])
        _m, browser = pill.call_words(call_view("prompt", app=CHROME, title=None))
        self.assertEqual(browser["meta"], "Google Chrome is using the microphone")
        _m, cloud = pill.call_words(call_view("prompt", cloud="Groq"))
        self.assertEqual(cloud["warning"], "Groq (cloud) transcribes it — the call audio leaves this computer.")
        _m, manual = pill.call_words(call_view("prompt", app=None, title=None))
        self.assertEqual((manual["title"], manual["avatar"], manual.get("menu")), ("Record a call", None, None))
        self.assertEqual(manual["buttons"][0][:2], ("notNow", "Cancel"))

    def test_prompt_before_consent_and_notice(self):
        _m, first = pill.call_words(call_view("prompt", first_time=True))
        self.assertEqual(first["buttons"][1][1], "● Record…")
        _m, notice = pill.call_words(call_view("notice", consent_text="Tell everyone."))
        self.assertEqual((notice["kind"], notice["title"], notice["body"]),
                         ("call-notice", "Before you record other people", "Tell everyone."))
        self.assertEqual(self.buttons(notice), [("cancel", "Cancel", True, False),
                                                ("understand", "● I understand · Record", True, False)])
        self.assertIsNone(g3.card_return_action(notice, 5.0))                # no Return on the consent notice
        self.assertEqual(notice["accent"], "● I understand · Record")
        self.assertNotIn("menu", notice)

    def test_blocked(self):
        _m, card = pill.call_words(call_view("prompt", blocked=True))
        self.assertFalse(card["buttons"][1][2])
        self.assertEqual(card["blocked"], "Sign in with the password to record calls")
        self.assertIsNone(g3.card_return_action(card, 1.0))
        _m, notice = pill.call_words(call_view("notice", blocked=True))
        self.assertFalse(notice["buttons"][1][2])

    def test_recording_and_warnings(self):
        model, card = pill.call_words(call_view("recording"))
        self.assertIsNone(card)
        self.assertEqual((model.line1, model.line2, model.action, model.action2, model.bars),
                         ("12:04 · Call", "Q4 launch sync · Teams", "Stop", "Mark", True))
        manual, _c = pill.call_words(call_view("recording", app=None, title=None))
        self.assertEqual(manual.line2, "Your mic and this computer's sound")
        silent, _c = pill.call_words(call_view("recording", warning="othersSilent"))
        self.assertEqual((silent.line2, silent.action, silent.action2), ("Others are silent", "Stop", "Fix"))
        self.assertTrue(silent.tooltip)
        quiet, _c = pill.call_words(call_view("recording", warning="micQuiet"))
        self.assertEqual((quiet.line2, quiet.action2), ("Your mic is quiet", "Mark"))

    def test_after_the_call(self):
        ended, _c = pill.call_words(call_view("callEnded", ended_for=30))
        self.assertEqual((ended.line1, ended.line2, ended.action, ended.action2),
                         ("Call ended?", "Teams left · stops in 01:30", "Keep", "Stop"))
        uploading, _c = pill.call_words(call_view("uploading"))
        self.assertEqual((uploading.line1, uploading.spinner, uploading.action), ("Uploading the call…", True, None))
        done, _c = pill.call_words(call_view("done", job_url="/#/job/j1"))
        self.assertEqual((done.line1, done.action), ("Transcribing Q4 launch sync", "Open"))
        failed, _c = pill.call_words(call_view("failed", reason="cannot reach the app at https://gpu-laptop"))
        self.assertEqual((failed.line1, failed.line2, failed.action, failed.tone, failed.cancel),
                         ("Upload failed", "Kept on this computer", "Retry", "error", True))
        self.assertEqual(failed.tooltip, "Cannot reach the app at https://gpu-laptop — Retry uploads it again")
        self.assertIsNone(pill.call_words(call_view("failed"))[0].tooltip)


class CallTray(unittest.TestCase):
    def ids(self, rows):
        return [r["id"] for r in rows if r["kind"] != "separator"]

    def test_idle_rows_after_ask_assistant(self):
        rows = tray_model.menu_items(call=call_view())
        ids = self.ids(rows)
        self.assertEqual(ids[ids.index("assistant") + 1:ids.index("assistant") + 3], ["call_record", "call_detect"])
        record = next(r for r in rows if r["id"] == "call_record")
        self.assertEqual((record["label"], record["enabled"]), ("Record a Call", True))
        self.assertNotIn("call_retry", ids)
        self.assertNotIn("call_record", self.ids(tray_model.menu_items()))     # no call engine: no call rows

    def test_detect_toggle(self):
        on = next(r for r in tray_model.menu_items(call=call_view()) if r["id"] == "call_detect")
        self.assertEqual(on["label"], "Ask to Record Calls")
        self.assertEqual(tray_model.properties(on)["toggle-type"], "checkmark")
        self.assertEqual(tray_model.properties(on)["toggle-state"], 1)
        off = next(r for r in tray_model.menu_items(call=call_view(detect=False)) if r["id"] == "call_detect")
        self.assertEqual(tray_model.properties(off)["toggle-state"], 0)
        self.assertNotIn("toggle-type", tray_model.properties({"label": "Settings…"}))

    def test_recording(self):
        rows = tray_model.menu_items(header="Whisper Dictate · Ready · host", call=call_view("recording"))
        self.assertEqual(self.ids(rows)[:3], ["header", "call_mark", "call_stop"])
        self.assertEqual(rows[0]["label"], "● Recording call · 12:04")
        self.assertEqual([r["label"] for r in rows[1:3]], ["Add Mark", "Stop Recording Call"])
        for row_id in ("start", "translate", "edit", "assistant"):
            self.assertFalse(next(r for r in rows if r["id"] == row_id)["enabled"], row_id)
        self.assertNotIn("call_record", self.ids(rows))
        self.assertNotIn("Q4 launch sync", " ".join(r.get("label", "") for r in rows))   # W5: no event title
        self.assertIn("call_stop", self.ids(tray_model.menu_items(call=call_view("callEnded"))))
        self.assertEqual(tray_model.icon_state("listening"), "listening")

    def test_pending_and_blocked(self):
        rows = tray_model.menu_items(call=call_view(pending=2))
        labels = {r["id"]: r["label"] for r in rows if r["kind"] == "item"}
        self.assertEqual((labels["call_retry"], labels["call_show"]), ("Retry Call Upload (2)", "Show Unsent Calls"))
        uploading = tray_model.menu_items(call=call_view("uploading", pending=1))
        self.assertFalse(next(r for r in uploading if r["id"] == "call_retry")["enabled"])
        self.assertFalse(next(r for r in uploading if r["id"] == "call_record")["enabled"])
        blocked = tray_model.menu_items(call=call_view(blocked=True))
        self.assertFalse(next(r for r in blocked if r["id"] == "call_record")["enabled"])
        listening = tray_model.menu_items("listening", call=call_view())
        self.assertFalse(next(r for r in listening if r["id"] == "call_record")["enabled"])


# --------------------------------------------------------------------------- pill + portal (their pure parts)
class PillAndPortal(unittest.TestCase):
    def test_portal_request(self):
        self.assertEqual(shortcuts_portal.preferred_trigger("Meta+Ctrl+D"), "LOGO+CTRL+d")
        request = shortcuts_portal.bind_request({"dictate": "Meta+Ctrl+D"})
        self.assertEqual([a for a, _o in request], ["dictate", "translate", "edit", "assistant"])
        self.assertEqual(request[0][1]["preferred_trigger"].unpack(), "LOGO+CTRL+d")
        self.assertNotIn("preferred_trigger", request[1][1])
        self.assertEqual(shortcuts_portal.request_path(":1.42", "wd7"),
                         "/org/freedesktop/portal/desktop/request/1_42/wd7")

    def test_pill_placement(self):
        self.assertEqual(pill.placement({"WAYLAND_DISPLAY": "wayland-0",
                                         "LD_PRELOAD": "/usr/lib/libgtk4-layer-shell.so"}), "layer-shell")
        self.assertEqual(pill.placement({"WAYLAND_DISPLAY": "wayland-0"}), "none")
        self.assertEqual(pill.placement({"LD_PRELOAD": "libgtk4-layer-shell.so"}), "none")
        said = []
        stand_in = pill.NotifyPill(said.append)
        stand_in.show(pill.PillModel("app-unreachable", "Can't reach the app", "Retry from the tray"))
        stand_in.show(pill.PillModel("done-pasted", "Pasted"))
        self.assertEqual(said, ["Can't reach the app — Retry from the tray"])

    def test_launcher_preload(self):
        """The launcher re-runs itself with LD_PRELOAD only on Wayland, only when the .so exists, only once."""
        wayland = {"WAYLAND_DISPLAY": "wayland-0", "LD_PRELOAD": "/opt/other.so"}
        env = pill.preload_env(wayland, exists=lambda path: path == pill.LAYER_SHELL_SO)
        self.assertEqual(env["LD_PRELOAD"], "/opt/other.so " + pill.LAYER_SHELL_SO)
        self.assertEqual(pill.placement(env), "layer-shell")
        self.assertIsNone(pill.preload_env(env, exists=lambda _p: True))           # already preloaded: no loop
        self.assertIsNone(pill.preload_env(wayland, exists=lambda _p: False))      # not installed: fallback
        self.assertIsNone(pill.preload_env({"DISPLAY": ":0"}, exists=lambda _p: True))  # X11: never preloaded
        self.assertEqual(pill.without_preload(env["LD_PRELOAD"]), "/opt/other.so")   # children don't inherit it
        self.assertEqual(pill.without_preload(pill.LAYER_SHELL_SO), "")

    def test_pill_words_are_the_gtk3_ones(self):
        """The pill draws `g3.pill_model` (the GTK 3 copy): the states the approved images show."""
        listening = g3.pill_model("listening", elapsed=7, mode="dictate", language="en")
        self.assertEqual((listening.line1, listening.line2, listening.action, listening.bars),
                         ("00:07", "Dictate · English", "Stop", True))
        edit = g3.pill_model("listening", elapsed=3, mode="edit", edit={"instruction": "make it polite"})
        self.assertTrue(edit.line2.startswith("Edit"))
        replaced = g3.pill_model("done-edited", text="Thank you")
        self.assertEqual((replaced.action, replaced.action2), ("Original", "Result"))
        error = g3.pill_model("app-unreachable", app_url="https://gpu-laptop.local:8443")
        self.assertEqual((error.line1, error.action, error.tone, error.drain),
                         ("Can't reach the app", "Retry", "error", 8.0))
        arabic = g3.pill_model("listening", elapsed=9, preview={"state": "live", "stable": "مرحبا بكم",
                                                                 "tentative": "في الاجتماع"})
        self.assertTrue(arabic.preview[1])                                           # right to left
        thinking = g3.pill_model("thinking", assistant={"command": "What did I decide?"})
        self.assertEqual((thinking.line1, thinking.cancel, thinking.spinner), ("Thinking…", True, True))


# --------------------------------------------------------------------------- copies of GTK 3 code stay identical
class Gtk3Copies(unittest.TestCase):
    """gtk3_helpers.py, active_window.ActiveWindow and controller.listener_bindings are copies (the GTK 3 script loads
    Gtk 3 at import). If the GTK 3 source changes, this fails until the copy is regenerated (tools/copy_gtk3_helpers.sh)."""

    @staticmethod
    def defs(path):
        import ast
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        tree = ast.parse(text)
        return {node.name: ast.get_source_segment(text, node) for node in tree.body
                if isinstance(node, (ast.FunctionDef, ast.ClassDef))}

    def test_copies_match(self):
        gtk3 = self.defs(os.path.join(_paths.LINUX, "whisper-dictate"))
        pkg = os.path.join(_paths.GTK4, "dictate_gtk4")
        helpers = self.defs(os.path.join(pkg, "gtk3_helpers.py"))
        self.assertGreater(len(helpers), 15)
        for name, source in helpers.items():
            self.assertEqual(source, gtk3[name], name)
        self.assertEqual(self.defs(os.path.join(pkg, "active_window.py"))["ActiveWindow"], gtk3["ActiveWindow"])
        copied = self.defs(os.path.join(pkg, "controller.py"))["listener_bindings"]
        import ast

        def code(text):                         # the same statements; the docstring and comments may differ
            return [ast.dump(stmt) for stmt in ast.parse(text).body[0].body[1:]]

        self.assertEqual(code(copied), code(gtk3["listener_bindings"]))

    def test_copied_constants_match(self):
        import ast

        def consts(path):
            with open(path, encoding="utf-8") as handle:
                tree = ast.parse(handle.read())
            return {node.targets[0].id: ast.dump(node.value) for node in tree.body
                    if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name)}
        gtk3 = consts(os.path.join(_paths.LINUX, "whisper-dictate"))
        helpers = consts(os.path.join(_paths.GTK4, "dictate_gtk4", "gtk3_helpers.py"))
        self.assertIn("ASSISTANT_DWELL", helpers)
        for name, value in helpers.items():               # every constant the copied pill functions read
            self.assertEqual(value, gtk3[name], name)


if __name__ == "__main__":
    unittest.main(verbosity=1)
