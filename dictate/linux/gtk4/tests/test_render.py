#!/usr/bin/env python3
"""Headless render probe (private broadwayd): every page, History, Welcome and the certificate dialog are built with
sample data, drawn to a texture in light and dark, and checked for what the approved design and the owner's rules say —
no Apply button, instant save + toast, eight sidebar rows, text-first history rows with Arabic right to left, the empty
state, the Trust / Keep Blocked defaults, labelled icon-only buttons, and the narrow (phone-width) layout."""
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _paths  # noqa: E402,F401
import render_util  # noqa: E402

PROC, DISPLAY = render_util.start_broadway()

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gtk, Pango  # noqa: E402

import dictate_core as core  # noqa: E402
import sample  # noqa: E402
from dictate_gtk4 import conf, tls  # noqa: E402

HAVE_DISPLAY = PROC is not None and Gtk.init_check() if hasattr(Gtk, "init_check") else PROC is not None
if HAVE_DISPLAY:
    Adw.init()
    from dictate_gtk4.ui import widgets as w  # noqa: E402
    from dictate_gtk4.ui.welcome import WelcomeWindow, trust_dialog  # noqa: E402
    from dictate_gtk4.ui.window import MainWindow  # noqa: E402
    w.load_css()
    render_util.no_animations()
    APP = Adw.Application(application_id="com.whisperasr.Dictate.RenderProbe")
    APP.register(None)


def walk(widget):
    yield widget
    child = widget.get_first_child()
    while child is not None:
        yield from walk(child)
        child = child.get_next_sibling()


def labels(widget):
    out = []
    for item in walk(widget):
        if isinstance(item, Gtk.Label):
            out.append(item.get_label())
        elif isinstance(item, Gtk.Button) and item.get_label():
            out.append(item.get_label())
        elif isinstance(item, Adw.PreferencesRow):
            out.append(item.get_title())
    return out


@unittest.skipUnless(HAVE_DISPLAY, "no broadwayd")
class Render(unittest.TestCase):
    def window(self, *, server=None, items=None, size=(860, 720), url=sample.HOST_URL):
        self.home = tempfile.mkdtemp(prefix="wd4-render-")
        ctl, creds = sample.make_controller(self.home, server=server, url=url)
        self.acted = []
        win = MainWindow(APP, ctl, creds, history_load=sample.history_load(items),
                         history_act=sample.history_act(self.acted), mic_sources=sample.MICS, background=False)
        win.set_default_size(*size)
        win.present()
        render_util.pump(0.3)
        self.addCleanup(win.destroy)
        return win

    def drawn(self, widget):
        render_util.pump(0.2)
        for _ in range(20):
            texture = render_util.snapshot_texture(widget, 1.0)
            if texture is not None:
                return texture
            render_util.pump(0.1)
        return None

    def test_every_page_draws_in_light_and_dark(self):
        manager = Adw.StyleManager.get_default()
        for scheme in (Adw.ColorScheme.FORCE_LIGHT, Adw.ColorScheme.FORCE_DARK):
            manager.set_color_scheme(scheme)
            win = self.window()
            for key in ("connection", "shortcuts", "language", "cleanup", "recording", "calls", "paste", "access",
                        "history"):
                win.show_page(key)
                texture = self.drawn(win)
                self.assertIsNotNone(texture, key)
                self.assertGreater(texture.get_width(), 600, key)
            win.destroy()
        manager.set_color_scheme(Adw.ColorScheme.DEFAULT)

    def test_no_apply_button_and_eight_pages(self):
        win = self.window()
        sidebar = [getattr(row, "key", None) for row in walk(win.nav) if isinstance(row, Gtk.ListBoxRow)]
        self.assertEqual(sidebar, ["connection", "shortcuts", "language", "cleanup", "recording", "calls", "paste",
                                   "access", "history"])
        for key in ("connection", "shortcuts", "language", "cleanup", "recording", "calls", "paste", "access"):
            win.show_page(key)
            render_util.pump(0.05)
            words = labels(win.content_stack.get_visible_child())
            self.assertNotIn("Apply", words, key)
            self.assertNotIn("Close", words, key)
        self.assertEqual(win.status_text.get_text(), "Connected · 42 ms")

    def test_instant_apply_writes_conf_and_toasts(self):
        win = self.window()
        toasts = []
        win.toast = toasts.append
        win.show_page("language")
        self.assertTrue(win.apply(lambda c: setattr(c, "model", "large-v3"), "Saved — the next take uses large-v3"))
        self.assertEqual(core.Config.load(win.credentials.path).model, "large-v3")
        self.assertEqual(toasts, ["Saved — the next take uses large-v3"])
        with open(win.credentials.path, encoding="utf-8") as handle:
            self.assertNotIn("sample-password", handle.read())          # the keyring secret is never written back
        self.assertFalse(win.apply(lambda c: setattr(c, "max_seconds", -5), "x"))
        win.write_key("PREVIEW", "off", "Saved")
        self.assertFalse(core.Config.load(win.credentials.path).preview)

    def test_history_rows_and_opened_take(self):
        win = self.window()
        win.show_page("history")
        render_util.pump(0.1)
        rows = [r for r in walk(win.history.list) if isinstance(r, Gtk.ListBoxRow)]
        self.assertEqual(len(rows), 4)
        texts = labels(win.history.list)
        self.assertIn("So the meeting moved to Wednesday at ten.", texts)
        self.assertIn("Failed · Can't reach the app", texts)
        arabic = next(l for l in walk(rows[1]) if isinstance(l, Gtk.Label) and l.get_label().startswith("سأرسل"))
        self.assertEqual(arabic.get_direction(), Gtk.TextDirection.RTL)
        win.history.open_first()
        render_util.pump(0.1)
        opened = labels(rows[0])
        for word in ("Cleaned (pasted)", "Spoken", "Re-transcribe…", "Re-run Clean-up", "Delete"):
            self.assertIn(word, opened)
        self.assertTrue(any("Transcribed 1.2 s" in t for t in opened))
        self.assertIsNotNone(self.drawn(win))
        win.history.run("reclean", sample.ITEMS[0])
        self.assertEqual(self.acted[-1][:2], ("reclean", "take-0001"))
        win.history.mode.set_selected(4)                                 # Assistant: nothing matches
        render_util.pump(0.05)
        self.assertEqual(win.history.status.get_title(), "No Matches")

    def test_paired_key_is_read_only(self):
        win = self.window(server=sample.SERVER_KEY)
        win.show_page("history")
        render_util.pump(0.1)
        win.history.open_first()
        buttons = [b for b in walk(win.history.list) if isinstance(b, Gtk.Button) and b.get_label() == "Delete"]
        self.assertFalse(buttons[0].get_sensitive())
        win.show_page("cleanup")
        self.assertIn("Read-only: this computer signs in with a key.", [
            r.get_subtitle() for r in walk(win.content_stack.get_visible_child()) if isinstance(r, Adw.ActionRow)])
        win.show_page("connection")
        self.assertIn("Paired as “Work laptop”", labels(win.content_stack.get_visible_child()))

    def test_text_model_picker_lists_and_saves(self):
        calls = []

        def fake(config, path, timeout=0, *, method="GET", body=None):
            calls.append((method, path, body))
            if path == core.TEXT_MODEL_PATH and method == "GET":
                return 200, {"source": "lmstudio", "model": "qwen3.8-4b", "state": "ready"}
            if path.startswith(core.TEXT_MODEL_PATH + "/models?source=lmstudio"):
                return 200, {"running": True, "models": [{"key": "qwen3.8-4b"}, {"key": "lfm3-1.7b"}]}
            if method == "PUT":
                return 200, {"source": "lmstudio", "model": body["model"]}
            return 404, None

        with mock.patch.object(core, "_app_get_json", fake):
            win = self.window()
            win.show_page("cleanup")
            render_util.pump(0.2)
            row = [r for r in walk(win.content_stack.get_visible_child())
                   if isinstance(r, Adw.ComboRow) and r.get_title() == "Text model"][0]
            names = [row.get_model().get_string(i) for i in range(row.get_model().get_n_items())]
            self.assertEqual(names, ["qwen3.8-4b", "lfm3-1.7b"])
            self.assertEqual(row.get_selected(), 0)                       # the saved model is ticked
            self.assertFalse([c for c in calls if c[0] == "PUT"])          # showing it saves nothing
            row.set_selected(1)
            render_util.pump(0.1)
        self.assertIn(("PUT", core.TEXT_MODEL_PATH, {"source": "lmstudio", "model": "lfm3-1.7b"}), calls)

    def test_calls_page_writes_the_meeting_keys(self):
        win = self.window()
        win.show_page("calls")
        page = win.content_stack.get_visible_child()
        rows = {r.get_title(): r for r in walk(page) if isinstance(r, Adw.PreferencesRow)}
        for title in ("Ask to record calls", "Call audio", "When the call ends", "Zoom", "Teams", "Browsers",
                      "Console calendars"):
            self.assertIn(title, rows)
        self.assertTrue(rows["Zoom"].get_active())                       # missing MEETING_APPS = every app on
        rows["Zoom"].set_active(False)
        rows["Browsers"].set_active(False)
        keys = conf.meeting_keys(win.credentials.path)
        self.assertNotIn("zoom", keys["apps"])
        self.assertFalse([a for a in keys["apps"] if core.meeting_app(a).is_browser])
        self.assertIn("teams", keys["apps"])
        rows["Call audio"].set_selected(1)
        rows["Ask to record calls"].set_active(False)
        keys = conf.meeting_keys(win.credentials.path)
        self.assertEqual((keys["tap"], keys["detect"]), ("all", False))
        win.show_page("calls")
        rows = {r.get_title(): r for r in walk(win.content_stack.get_visible_child())
                if isinstance(r, Adw.PreferencesRow)}
        self.assertFalse(rows["Zoom"].get_active())
        self.assertEqual(rows["Call audio"].get_selected(), 1)

    def test_empty_state(self):
        win = self.window(items=[])
        win.show_page("history")
        render_util.pump(0.1)
        self.assertEqual(win.history.stack.get_visible_child_name(), "status")
        self.assertEqual(win.history.status.get_title(), "No Dictations Yet")
        self.assertIn("Meta+Ctrl+D", win.history.status.get_description())

    def test_icon_only_buttons_are_labelled(self):
        win = self.window()
        for key in ("connection", "cleanup", "calls", "history"):
            win.show_page(key)
            if key == "history":
                win.history.open_first()
            render_util.pump(0.05)
            for button in walk(win.content_stack.get_visible_child()):
                if isinstance(button, Gtk.Button) and not button.get_label() and button.get_icon_name() \
                        and button.get_ancestor(Adw.EntryRow) is None and button.get_ancestor(Adw.SpinRow) is None:
                    self.assertTrue(button.get_tooltip_text(), f"{key}: {button.get_icon_name()} has no name")

    def test_narrow_window_collapses(self):
        win = self.window(size=(390, 760))
        render_util.pump(0.3)
        self.assertTrue(win.split.get_collapsed())

    def test_welcome_and_trust(self):
        win = self.window(url="http://127.0.0.1:8010")
        welcome = WelcomeWindow(win, background=False,
                                probe=lambda url: tls.Decision("untrusted", issue=tls.Issue(
                                    "untrusted", "https://gpu-laptop.local:8443", sample.FINGERPRINT)),
                                pair=lambda url, code: self.fail("the code must not be sent before the trust"))
        self.addCleanup(welcome.destroy)
        welcome.present()
        render_util.pump(0.2)
        texts = labels(welcome)
        for word in ("Connect to Whisper ASR", "Pair", "Later", "Continue"):
            self.assertIn(word, texts)
        self.assertFalse(welcome.continue_button.get_sensitive())
        welcome.server.set_text("https://gpu-laptop.local:8443")
        welcome.code.set_text("kxpt7m3q")
        self.assertEqual(welcome.code.get_text(), "KXPT-7M3Q")
        asked = []
        welcome.ask_trust = lambda issue, then=None: asked.append(issue)
        welcome.pair()
        self.assertEqual(asked[0].kind, "untrusted")
        self.assertIsNotNone(self.drawn(welcome))
        # "Whisper ASR runs on this computer" fills 127.0.0.1 and needs no sign-in
        welcome.use_local()
        self.assertTrue(welcome.continue_button.get_sensitive())
        self.assertEqual(core.Config.load(win.credentials.path).app_url, "http://127.0.0.1:9000")

    def test_pairing_saves_key_in_keyring_and_pin(self):
        from dictate_gtk4 import pairing
        win = self.window(url="http://127.0.0.1:8010")
        welcome = WelcomeWindow(win, background=False, probe=lambda url: tls.Decision("proceed", "pinned"),
                                pair=lambda url, code: pairing.PairedKey("wak_newkey", "k9", "Whisper Dictate — lap"))
        self.addCleanup(welcome.destroy)
        welcome.server.set_text("https://gpu-laptop.local:8443")
        welcome.code.set_text("KXPT-7M3Q")
        welcome.pair()
        self.assertTrue(welcome.paired_row.get_visible())
        self.assertEqual(welcome.paired_row.get_title(), "Paired as “lap”")
        self.assertEqual(conf.server_keys(win.credentials.path)["auth"], "keyring")
        self.assertEqual(win.controller.config.password, "wak_newkey")
        with open(win.credentials.path, encoding="utf-8") as handle:
            self.assertNotIn("wak_newkey", handle.read())
        issue = tls.Issue("untrusted", "https://gpu-laptop.local:8443", sample.FINGERPRINT)
        win.trust(issue)                                                  # Trust This Server → TLS_PIN saved
        self.assertEqual(conf.server_keys(win.credentials.path)["tls_pin"], sample.FINGERPRINT.pin)


    def test_fresh_install_pairing_pins_and_takes_start(self):
        """QA bug 1: no dictate.conf → Pair → Trust This Server → key saved AND TLS_PIN saved → a take may start."""
        from dictate_gtk4 import pairing
        win = self.window(url="http://127.0.0.1:8010")
        os.unlink(win.credentials.path)
        win.controller.load_config()
        issue = tls.Issue("untrusted", "https://gpu-laptop.local:8443", sample.FINGERPRINT)
        decisions = iter([tls.Decision("untrusted", issue=issue), tls.Decision("proceed", "pinned")])
        welcome = WelcomeWindow(win, background=False, probe=lambda url: next(decisions),
                                pair=lambda url, code: pairing.PairedKey("wak_fresh", "k1", "Whisper Dictate — lap"))
        self.addCleanup(welcome.destroy)
        welcome.ask_trust = lambda chosen, then=None: (win.trust(chosen), then and then())
        welcome.server.set_text("https://gpu-laptop.local:8443")
        welcome.code.set_text("KXPT-7M3Q")
        welcome.pair()
        keys = conf.server_keys(win.credentials.path)
        self.assertEqual((keys["tls_pin"], keys["auth"]), (sample.FINGERPRINT.pin, "keyring"))
        win.controller.load_config()
        self.assertIsNone(win.controller.refusal())
        self.assertFalse(welcome.code.get_visible())                         # the paired state replaces the form
        self.assertTrue(welcome.step2_row.get_visible())

    def test_changing_the_url_signs_out(self):
        win = self.window()
        win.show_page("connection")
        row = next(r for r in walk(win.content_stack.get_visible_child()) if isinstance(r, Adw.EntryRow))
        row.set_text("https://second.invalid:8443")
        row.emit("apply")
        keys = conf.server_keys(win.credentials.path)
        self.assertEqual(keys["tls_pin"], "")
        self.assertEqual(win.controller.config.app_url, "https://second.invalid:8443")
        self.assertEqual(win.controller.config.password, "")

    def test_the_secret_never_enters_a_widget(self):
        win = self.window()
        win.show_page("connection")
        rows = [r for r in walk(win.content_stack.get_visible_child()) if isinstance(r, Adw.PasswordEntryRow)]
        self.assertEqual(rows[0].get_text(), "")
        self.assertEqual(rows[0].get_title(), "Password · saved — type to replace")

    def test_translate_rows_use_the_translate_glyph(self):
        theme = Gtk.IconTheme.get_for_display(Gtk.Window().get_display())
        self.assertTrue(theme.has_icon("wd-translate-symbolic"))
        self.assertTrue(theme.has_icon(w.APP_ICON))

    def test_trust_dialog_defaults(self):
        issue = tls.Issue("untrusted", "https://gpu-laptop.local:8443", sample.FINGERPRINT)
        first = trust_dialog(issue, lambda _i: None)
        self.assertEqual(first.get_default_response(), "trust")
        self.assertEqual(first.get_close_response(), "cancel")
        self.assertEqual(first.get_response_label("trust"), "Trust This Server")
        after_take = trust_dialog(issue, lambda _i: None, after_take=True)
        self.assertFalse(after_take.get_response_enabled("trust"))       # 77-9 window 4: 1 s stray-Return guard
        changed = trust_dialog(tls.Issue("changed", issue.origin, tls.Fingerprint(b"\x01" * 32),
                                         pinned=sample.FINGERPRINT), lambda _i: None)
        self.assertEqual(changed.get_default_response(), "keep")
        self.assertEqual(changed.get_close_response(), "keep")
        self.assertEqual(changed.get_response_appearance("trust"), Adw.ResponseAppearance.DESTRUCTIVE)


@unittest.skipUnless(HAVE_DISPLAY, "no broadwayd")
class PillRender(unittest.TestCase):
    """P8.2 part 2. Broadway has no layer-shell, so (1) the fallback path is what the app takes here, and (2) the pill
    surface is drawn as a plain window (`shell=None`) — the same widgets the layer surface holds."""

    def setUp(self):
        from dictate_gtk4.ui import pill_view
        self.pill_view = pill_view
        home = tempfile.mkdtemp(prefix="wd4-pill-")
        self.ctl, _creds = sample.make_controller(home)
        self.surface = self.ctl.surface = pill_view.LayerShellPill(self.ctl, None)
        self.addCleanup(self.surface.destroy)

    def show(self, name):
        sample.show_scene(self.ctl, dict(sample.pill_scenes())[name])
        render_util.pump(0.2)

    def test_fallback_without_layer_shell(self):
        said = []
        self.assertIsNone(self.pill_view.layer_shell(said.append, {"WAYLAND_DISPLAY": "wayland-0"}))
        self.assertIsNone(self.pill_view.layer_shell(said.append, {}))
        self.assertEqual(len(said), 2)
        self.assertIn("notifications", said[0])

    def test_every_state_draws_light_and_dark(self):
        manager = Adw.StyleManager.get_default()
        for scheme in (Adw.ColorScheme.FORCE_LIGHT, Adw.ColorScheme.FORCE_DARK):
            manager.set_color_scheme(scheme)
            for name, _fields in sample.pill_scenes():
                self.show(name)
                self.assertTrue(self.surface.get_visible(), name)
                texture = None
                for _ in range(20):                             # a resized surface needs a frame first
                    texture = render_util.snapshot_texture(self.surface, 1.0)
                    if texture is not None:
                        break
                    render_util.pump(0.1)
                self.assertIsNotNone(texture, name)
                self.assertGreaterEqual(texture.get_width(), self.pill_view.PILL_WIDTH, name)
        manager.set_color_scheme(Adw.ColorScheme.DEFAULT)

    def test_listening_and_result_words(self):
        self.show("listening")
        self.assertIn("00:07", labels(self.surface.pill))
        self.assertEqual(self.surface.pill.lead.get_visible_child_name(), "bars")
        stop = [b for b in walk(self.surface.pill) if isinstance(b, Gtk.Button)]
        self.assertEqual([b.get_tooltip_text() for b in stop], ["Stop"])
        self.show("edit-replaced")
        self.assertIn("Replaced · Ctrl+Z to undo", labels(self.surface.pill))
        self.assertEqual(self.surface.pill.line1.get_ellipsize(), Pango.EllipsizeMode.NONE)   # never cut
        self.assertIn("Original", labels(self.surface.pill))
        self.assertIn("Result", labels(self.surface.pill))
        sample.show_scene(self.ctl, {"state": "idle", "card": None})
        self.assertFalse(self.surface.get_visible())

    def test_arabic_preview_is_right_to_left(self):
        self.show("preview-ar")
        self.assertTrue(self.surface.pill.preview.get_visible())
        self.assertEqual(self.surface.pill.preview.get_direction(), Gtk.TextDirection.RTL)
        self.show("preview")
        self.assertEqual(self.surface.pill.preview.get_direction(), Gtk.TextDirection.LTR)

    def test_answer_card_buttons_and_keys(self):
        self.show("answer")
        self.assertFalse(self.surface.pill.get_visible())
        found = labels(self.surface.card)
        for word in ("Read aloud", "Open Recording", "Copy", "▶ Weekly sync · 10 Nov · 12:40"):
            self.assertIn(word, found)
        buttons = {b.get_label(): b for b in walk(self.surface.card) if isinstance(b, Gtk.Button) and b.get_label()}
        self.assertFalse(buttons["Read aloud"].get_sensitive())         # no voice installed
        self.assertTrue(buttons["Copy"].has_css_class("suggested-action"))
        self.assertFalse(self.surface.keyboard)                          # W2: shown without taking the keyboard
        hover = [c for c in self.surface.card.observe_controllers() if isinstance(c, Gtk.EventControllerMotion)][0]
        hover.emit("enter", 10.0, 10.0)
        self.assertTrue(self.surface.keyboard)                           # the pointer on the card: ON_DEMAND
        self.ctl._assistant_engine = None
        self.assertTrue(self.surface._on_key(None, Gdk.KEY_Escape, 0, 0))
        self.assertIsNone(self.ctl.card)
        self.assertFalse(self.surface.get_visible())


@unittest.skipUnless(HAVE_DISPLAY, "no broadwayd")
class CallRender(unittest.TestCase):
    """P5 S10 (#80-1/2/3 A): the call prompt, notice and pill on the same surface, from plain `view()` dicts."""

    def setUp(self):
        from dictate_gtk4.ui import pill_view
        self.ctl = sample.CallSurfaceController()
        self.surface = pill_view.LayerShellPill(self.ctl, None)
        self.addCleanup(self.surface.destroy)

    def show(self, name):
        sample.show_call(self.surface, dict(sample.call_scenes())[name])
        render_util.pump(0.2)

    def buttons(self, widget):
        return [b for b in walk(widget) if isinstance(b, Gtk.Button) and b.get_mapped()]

    def test_every_call_state_draws_light_and_dark(self):
        manager = Adw.StyleManager.get_default()
        for scheme in (Adw.ColorScheme.FORCE_LIGHT, Adw.ColorScheme.FORCE_DARK):
            manager.set_color_scheme(scheme)
            for name, _view in sample.call_scenes():
                self.show(name)
                self.assertTrue(self.surface.get_visible(), name)
                texture = None
                for _ in range(20):
                    texture = render_util.snapshot_texture(self.surface, 1.0)
                    if texture is not None:
                        break
                    render_util.pump(0.1)
                self.assertIsNotNone(texture, name)
        manager.set_color_scheme(Adw.ColorScheme.DEFAULT)

    def test_prompt_card(self):
        self.show("call-prompt")
        self.assertFalse(self.surface.pill.get_visible())
        found = labels(self.surface.card)
        for word in ("Record this call?", "Teams · Q4 launch sync · 10:00–10:45", "Let everyone know you're recording.",
                     "Not now", "● Record"):
            self.assertIn(word, found)
        self.assertTrue([a for a in walk(self.surface.card) if isinstance(a, Adw.Avatar)])
        self.assertNotIn("window-close-symbolic", [b.get_icon_name() for b in self.buttons(self.surface.card)])
        record = next(b for b in self.buttons(self.surface.card) if b.get_label() == "● Record")
        self.assertTrue(record.has_css_class("suggested-action"))
        self.assertTrue(Gtk.test_accessible_has_property(record, Gtk.AccessibleProperty.LABEL))
        more = next(b for b in walk(self.surface.card) if isinstance(b, Gtk.MenuButton))
        self.assertEqual(more.get_tooltip_text(), "More options")
        self.assertTrue(Gtk.test_accessible_has_property(more, Gtk.AccessibleProperty.LABEL))
        items = [b.get_label() for b in walk(more.get_popover()) if isinstance(b, Gtk.Button)]
        self.assertEqual(items, ["Not This Call", "Never for Teams", "Calls Settings…"])
        first = self.surface.card.get_first_child()
        self.show("call-prompt")                                         # the 1 s tick: same words, no rebuild
        self.assertIs(self.surface.card.get_first_child(), first)
        record.emit("clicked")
        self.assertEqual(self.ctl.acted[-1], ("card", "record"))
        for key, name in ((Gdk.KEY_Return, "Return"), (Gdk.KEY_Escape, "Escape")):
            self.assertTrue(self.surface._on_key(None, key, 0, 0))        # the existing card rule (card_key)
            self.assertEqual(self.ctl.acted[-1], ("key", name))

    def test_notice_and_blocked(self):
        self.show("call-notice")
        understand = next(b for b in self.buttons(self.surface.card) if b.get_label() == "● I understand · Record")
        self.assertTrue(understand.has_css_class("suggested-action"))
        self.assertIn("Before you record other people", labels(self.surface.card))
        self.show("call-prompt-blocked")
        record = next(b for b in self.buttons(self.surface.card) if b.get_label() == "● Record")
        self.assertFalse(record.get_sensitive())
        self.assertIn("Sign in with the password to record calls", labels(self.surface.card))

    def test_recording_pill_buttons(self):
        self.show("call-recording")
        self.assertFalse(self.surface.card.get_visible())
        self.assertEqual(self.surface.pill.lead.get_visible_child_name(), "bars")
        self.assertEqual(self.surface.pill._levels, [0.45, 0.8])
        named = [b.get_label() or b.get_tooltip_text() for b in self.buttons(self.surface.pill)]
        self.assertEqual(named, ["Mark", "Stop"])
        self.buttons(self.surface.pill)[0].emit("clicked")
        self.assertEqual(self.ctl.acted[-1], ("pill", "Mark"))
        self.show("call-others-silent")
        self.assertEqual([b.get_label() or b.get_tooltip_text() for b in self.buttons(self.surface.pill)],
                         ["Fix", "Stop"])
        self.show("call-ended")
        self.assertEqual([b.get_label() for b in self.buttons(self.surface.pill)], ["Keep", "Stop"])
        self.show("call-failed")
        failed = self.buttons(self.surface.pill)
        self.assertEqual([b.get_label() or b.get_tooltip_text() for b in failed], ["Retry", "Cancel"])
        failed[1].emit("clicked")
        self.assertEqual(self.ctl.acted[-1], ("pill", "×"))
        self.show("call-uploading")
        self.assertEqual(self.surface.pill.lead.get_visible_child_name(), "spinner")


def tearDownModule():
    render_util.stop(PROC)


if __name__ == "__main__":
    unittest.main(verbosity=1)
