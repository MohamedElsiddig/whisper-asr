"""The app window (mini-gtk4-settings-* / -history): AdwNavigationSplitView — the sidebar keeps today's seven pages plus
History, with the status line under the app name; the content is the page with its own header bar and a toast overlay.
Below 600 sp the split view collapses (one column, back button), so it works from a phone-width window up."""
from __future__ import annotations

import shutil
import subprocess
import threading

from gi.repository import Adw, Gio, GLib, Gtk

import dictate_core as core

from .. import conf, gtk3_helpers as g3, pairing, server_url, tls
from . import settings as pages, widgets as w
from .history_page import HistoryPage

APPLY_DELAY_MS = 600            # spin rows: save once the value rests, not on every step


class MainWindow(Adw.ApplicationWindow):
    def __init__(self, application, controller, credentials, *, history_load=None, history_act=None,
                 mic_sources=None, background=True):
        super().__init__(application=application, title="Whisper Dictate")
        self.controller = controller
        self.credentials = credentials
        self.background = background
        self.mic_sources = mic_sources if mic_sources is not None else []
        self._pending = {}
        self.set_default_size(880, 680)
        self.set_size_request(360, 400)

        self.split = Adw.NavigationSplitView(min_sidebar_width=220, max_sidebar_width=280,
                                             sidebar_width_fraction=0.28)
        self.split.set_sidebar(self._sidebar())
        self.content_title = Adw.WindowTitle(title="Connection")
        self.toasts = Adw.ToastOverlay()
        self.content_stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        self.toasts.set_child(self.content_stack)
        content_view = Adw.ToolbarView()
        header = Adw.HeaderBar()
        header.set_title_widget(self.content_title)
        content_view.add_top_bar(header)
        content_view.set_content(self.toasts)
        self.content_page = Adw.NavigationPage(title="Connection", child=content_view, tag="content")
        self.split.set_content(self.content_page)
        self.set_content(self.split)
        breakpoint = Adw.Breakpoint.new(Adw.BreakpointCondition.parse("max-width: 600sp"))
        breakpoint.add_setter(self.split, "collapsed", True)
        self.add_breakpoint(breakpoint)

        self.history = HistoryPage(self, load=history_load, act=history_act, background=background,
                                   chord=core.shortcut_display(controller.chords().get("dictate", "Meta+Alt+D")))
        self.content_stack.add_named(self.history, "history")
        self.current = ""
        self.controller.listeners.append(self._controller_changed)
        self.controller.trust.on_pin_change = self._pin_changed
        self._controller_changed()
        self.show_page("connection")

    # -- sidebar -------------------------------------------------------------------------------------------------
    def _sidebar(self) -> Adw.NavigationPage:
        view = Adw.ToolbarView()
        header = Adw.HeaderBar(show_end_title_buttons=False)
        title = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER)
        title.append(w.label("Whisper Dictate", css=["heading"]))
        status = Gtk.Box(spacing=5, css_classes=["wd-sidebar-status"])
        self.status_dot = w.label("●", css=["wd-dot", "dim-label"])
        self.status_text = w.label("Not tested yet", css=["dim-label", "caption"], ellipsize=True)
        status.append(self.status_dot)
        status.append(self.status_text)
        title.append(status)
        header.set_title_widget(title)
        view.add_top_bar(header)
        self.nav = Gtk.ListBox(css_classes=["navigation-sidebar"])
        self.nav.connect("row-selected", self._nav_selected)
        self.nav_rows = {}
        for key, title_text, icon, _builder in pages.PAGES + (("history", "History", "document-open-recent-symbolic",
                                                              None),):
            row = Gtk.ListBoxRow()
            box = Gtk.Box(spacing=12, margin_top=6, margin_bottom=6, margin_start=6, margin_end=6)
            box.append(Gtk.Image(icon_name=icon))
            box.append(w.label(title_text))
            row.set_child(box)
            row.key = key
            self.nav.append(row)
            self.nav_rows[key] = row
        self.nav.set_header_func(self._nav_header)
        scroller = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
        scroller.set_child(self.nav)
        view.set_content(scroller)
        return Adw.NavigationPage(title="Whisper Dictate", child=view, tag="sidebar")

    @staticmethod
    def _nav_header(row, _before) -> None:
        """A hairline above History, as drawn: the seven settings pages, then History."""
        if getattr(row, "key", "") == "history" and row.get_header() is None:
            row.set_header(Gtk.Separator(margin_top=6, margin_bottom=6, margin_start=12, margin_end=12))

    def _nav_selected(self, _list, row) -> None:
        if row is not None and getattr(row, "key", None):
            self.show_page(row.key)
            self.split.set_show_content(True)

    def show_page(self, key: str) -> None:
        titles = {k: t for k, t, _i, _b in pages.PAGES}
        titles["history"] = "History"
        if key not in titles:
            return
        self.current = key
        if key == "history":
            self.content_stack.set_visible_child_name("history")
            self.history.reload()
        else:
            self._rebuild(key)
        self.content_title.set_title(titles[key])
        self.content_page.set_title(titles[key])
        row = self.nav_rows.get(key)
        if row is not None and self.nav.get_selected_row() is not row:
            self.nav.select_row(row)

    def _rebuild(self, key: str) -> None:
        builder = next(b for k, _t, _i, b in pages.PAGES if k == key)
        old = self.content_stack.get_child_by_name(key)
        page = builder(self)
        if old is not None:
            self.content_stack.remove(old)
        self.content_stack.add_named(page, key)
        self.content_stack.set_visible_child_name(key)

    # -- status --------------------------------------------------------------------------------------------------
    def _controller_changed(self) -> None:
        state = self.controller.server or {}
        text = state.get("line") or ("Not set up yet" if not getattr(self.controller.config, "exists", False)
                                     else "Not tested yet")
        self.status_text.set_text(text)
        for name in ("success", "error", "warning", "dim-label"):
            self.status_dot.remove_css_class(name)
        kind = state.get("state")
        self.status_dot.add_css_class("success" if kind == "connected" else
                                      ("error" if kind in ("certificate", "password", "unreachable", "http")
                                       else "dim-label"))
        self.status_dot.update_property([Gtk.AccessibleProperty.LABEL], [text])

    def refresh_server(self) -> None:
        def then(_state):
            if self.current in ("connection", "cleanup"):
                self._rebuild(self.current)

        self.controller.probe(then=then)

    # -- saving --------------------------------------------------------------------------------------------------
    def toast(self, text: str) -> None:
        if text:
            self.toasts.add_toast(Adw.Toast.new(text))

    def apply(self, mutate, message: str) -> bool:
        """Read dictate.conf, change one thing, save (atomic, 0600, the secret never written back), toast."""
        try:
            config = conf.load_config(self.credentials, self.credentials.path)
        except core.ConfigError as exc:
            self.toast(str(exc))
            return False
        mutate(config)
        try:
            config.validate()
            conf.save_config(config, self.credentials, self.credentials.path)
        except (core.ConfigError, OSError) as exc:
            self.toast(f"Not saved — {exc}")
            return False
        self.controller.load_config()
        self.controller.changed()
        self.toast(message)
        return True

    def apply_later(self, key: str, mutate, message: str) -> None:
        source = self._pending.pop(key, 0)
        if source:
            GLib.source_remove(source)

        def fire():
            self._pending.pop(key, None)
            self.apply(mutate, message)
            return False

        self._pending[key] = GLib.timeout_add(APPLY_DELAY_MS, fire)

    def write_key(self, key: str, value: str, message: str) -> None:
        try:
            conf.write_key(key, value, self.credentials.path)
        except (OSError, ValueError) as exc:
            self.toast(f"Not saved — {exc}")
            return
        self.controller.load_config()
        self.toast(message)

    # -- server / certificate ------------------------------------------------------------------------------------
    def _pin_changed(self, origin: str, pin) -> None:
        config = self.controller.config
        if config is None or server_url.origin_of(config.app_url) != origin:
            return
        try:
            conf.write_key("TLS_PIN", pin.pin if pin is not None else "", self.credentials.path)
        except OSError as exc:
            self.toast(f"Couldn't save the trust decision ({exc.strerror or exc.__class__.__name__})")

    def trust(self, issue: tls.Issue) -> None:
        self.controller.trust.approve(issue)
        self.toast(f"Trusted · {issue.now.short_lines[0]}")
        self.refresh_server()

    def review_certificate(self, issue: tls.Issue, *, after_take: bool = False) -> None:
        from .welcome import trust_dialog
        trust_dialog(issue, self.trust, after_take=after_take, parent=self).present(self)

    def forget_certificate(self, origin: str) -> None:
        self.controller.trust.forget(origin)
        self.toast("Certificate forgotten — you'll be asked on the next connection")
        self._rebuild("connection")

    def unpair(self) -> None:
        config = self.controller.config
        if config is None:
            return
        key, url = config.password, config.app_url

        def work():
            return pairing.unpair(url, key) if key.startswith(server_url.KEY_PREFIX) else "not_reached"

        def done(outcome):
            self.credentials.forget(url)
            self.controller.load_config()
            self.toast({"revoked": "Unpaired — the key was revoked on the server",
                        "already_gone": "Already removed on the server"}.get(
                outcome, "Unpaired here — revoke the key in the console too"))
            self.refresh_server()

        self._run(work, done)

    def set_gpu_policy(self, policy: str, row) -> None:
        config = self.controller.config
        self._run(lambda: core.set_gpu_policy(config, policy),
                  lambda answer: self.toast(f"Saved — GPU sharing {policy}" if answer == policy
                                            else "GPU sharing not changed — needs the console password"))

    def change_mode(self, mode: str) -> None:
        config = self.controller.config
        self.toast("Asking the installer to switch the mode…")

        def done(result):
            if result.get("ok"):
                self.toast(f"Saved — Shortcut mode is now {dict(g3.SHORTCUT_MODE_ITEMS)[mode]}")
            elif result.get("fallback"):
                self.toast("Stayed on Press to start and stop — keyboard access isn't granted")
            else:
                self.toast(f"Mode not changed — {result.get('error')}")
            self.controller.watch_shortcuts()
            if self.current == "shortcuts":
                self._rebuild("shortcuts")

        self._run(lambda: g3.change_shortcut_mode(config, mode), done)

    def paste_button(self, label: str) -> None:
        if label == "Revoke":
            conf_ok = self.apply(lambda c: setattr(c, "paste_portal", "off"), "Revoked — takes stop at the clipboard")
            portal, worker = self.controller.portal, self.controller.portal_worker
            if conf_ok and portal is not None and worker is not None:
                worker.submit("revoke", portal.revoke, None)
            self.controller.paste_state = "off"
        else:
            self.apply(lambda c: setattr(c, "paste_portal", "auto"), "Look for the KDE dialog")
            if not self.controller.open_portal("Allow now"):
                self.toast("The KDE portal can't paste in this session")
        if self.current in ("paste", "access"):
            self._rebuild(self.current)

    # -- outside -------------------------------------------------------------------------------------------------
    def open_uri(self, uri: str) -> None:
        try:
            Gio.AppInfo.launch_default_for_uri(uri, None)
        except GLib.Error as exc:
            self.toast(f"Couldn't open it ({exc.message})")

    def open_console(self, path: str = "/") -> None:
        config = self.controller.config
        if config is not None and config.exists:
            self.open_uri(config.app_url.rstrip("/") + path)

    def open_kde_shortcuts(self) -> None:
        """Change…: KDE's editor for our portal shortcuts (ConfigureShortcuts, portal v2), else KDE's Shortcuts page."""
        portal = self.controller.shortcuts
        if portal is not None and portal.configure():
            return
        binary = shutil.which("systemsettings") or shutil.which("kcmshell6")
        if binary is None:
            self.toast("Open System Settings → Keyboard → Shortcuts")
            return
        subprocess.Popen([binary, "kcm_keys"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)

    def open_welcome(self) -> None:
        app = self.get_application()
        if app is not None and hasattr(app, "open_welcome"):
            app.open_welcome()

    def _run(self, work, done) -> None:
        if not self.background:
            done(work())
            return

        def thread():
            result = work()
            GLib.idle_add(lambda: done(result) and False)

        threading.Thread(target=thread, daemon=True, name="dictate-ui").start()

