"""The Adw.Application: wires the take controller, the command socket, the tray (own SNI), the evdev listener, the KDE
paste portal, the TLS pin store and the windows. KDE Plasma 6 only."""
from __future__ import annotations

import os
import shutil
import sys
import threading

from gi.repository import Adw, GLib, Gio

import dictate_core as core

from .. import (APP_ID, conf, controller as ctl_mod, gtk3_helpers as g3, pill, server_state, shortcuts_portal,
               tls, tray_model)
from ..active_window import ActiveWindow
from ..keyring_store import SecretStore
from . import pill_view, widgets as w

GTK4_APP_ID = APP_ID + ".Gtk4"      # its own id while it runs beside the GTK 3 app (they share the command socket)


class DictateApplication(Adw.Application):
    def __init__(self, verbs=None, *, icons_dir: str = ""):
        super().__init__(application_id=GTK4_APP_ID, flags=Gio.ApplicationFlags.DEFAULT_FLAGS)
        self.initial_verbs = list(verbs or [])
        self.icons_dir = icons_dir
        self.window = None
        self.welcome = None
        self.tray = None
        self.server = None
        self.controller = None
        self.credentials = None

    # -- life cycle ----------------------------------------------------------------------------------------------
    def do_startup(self):
        Adw.Application.do_startup(self)
        w.load_css()
        self.hold()                                       # a tray app lives without a window
        tls.install(tls.SHARED)                           # every urllib call in this process is pin-checked
        self.credentials = conf.Credentials(SecretStore())
        keeper = core.ClipboardKeeper(logger=self.log, main_thread_guard=True)
        finder = ActiveWindow(self.log)
        self.controller = ctl_mod.TakeController(self.credentials, trust=tls.SHARED, notify=self.notify,
                                                 clipboard=self.clipboard_set, log=self.log, keeper=keeper,
                                                 active_window=finder, evdev=self._module("dictate_evdev"))
        ctl = self.controller
        shell = pill_view.layer_shell(self.log)
        if shell is not None:
            ctl.surface = pill_view.LayerShellPill(ctl, shell)
        rest = pill.without_preload(os.environ.get("LD_PRELOAD", ""))   # loaded now; children don't inherit it
        if rest:
            os.environ["LD_PRELOAD"] = rest
        else:
            os.environ.pop("LD_PRELOAD", None)
        ctl.on_first_run = self.open_welcome
        ctl.on_certificate = self._certificate
        ctl.listeners.append(self._refresh_tray)
        ctl.verb_handlers.append(self._verb)
        config = ctl.load_config()
        if config.exists and self.credentials.migrate(config):
            self.log("the password moved from dictate.conf to the keyring")
            ctl.load_config()
        elif self.credentials.store.last_error:
            self.log(f"keyring: {self.credentials.store.last_error}")       # the service's reason, never a secret
        finder.register(self.get_dbus_connection())
        self._start_server()
        self._start_tray()
        self._start_portal()
        ctl.watch_shortcuts()
        self._start_shortcuts()
        GLib.timeout_add(ctl_mod.SHORTCUT_WATCH_MS, ctl.watch_shortcuts)
        GLib.timeout_add(ctl_mod.APP_WATCH_MS, ctl.watch_app)
        ctl.probe()
        ctl.adopt_failed_take()
        ctl.calls.start()                                 # P5 S10: kept calls, then the 1 s tick
        Adw.StyleManager.get_default().connect("notify::dark", lambda *_a: self._refresh_tray())
        GLib.idle_add(self._first_actions)

    def do_activate(self):
        self.open_settings()

    def _first_actions(self) -> bool:
        ctl = self.controller
        if ctl.config_error:
            self.notify(f"Failed: {ctl.config_error}")
        elif not ctl.config.exists:
            self.open_welcome()
        for verb in self.initial_verbs:
            ctl.dispatch(verb)
        if ctl.config.exists:
            ctl.open_portal("app start")
        return False

    def quit_app(self) -> None:
        self.controller.shutdown()
        if self.server is not None:
            self.server.close()
        if self.tray is not None:
            self.tray.stop()
        self.release()
        self.quit()

    def log(self, message, **_kw) -> None:
        core.log(message)

    def notify(self, body: str, timeout_ms: int = 3000, **_kw):
        return core.notify(body, timeout_ms, logger=self.log)

    @staticmethod
    def _module(name):
        try:
            return __import__(name)
        except ImportError:
            return None

    # -- clipboard: on Wayland a window-less client can't own the selection, so wl-copy does it -------------------
    def clipboard_set(self, text: str) -> bool:
        # shortcut: wl-copy on Wayland (a window-less Wayland client can't own the selection); LAPTOP-B checks it.
        if os.environ.get("WAYLAND_DISPLAY") and shutil.which("wl-copy"):
            return False                                  # core falls through to wl-copy
        return w.set_clipboard(text)

    # -- command socket ------------------------------------------------------------------------------------------
    def _start_server(self) -> None:
        try:
            self.server = core.CommandServer(self.controller.socket_handler)
            self.log(f"command socket {core.socket_path()} ready ({self.server.start()})")
        except core.SocketBusy:
            self.server = None
            self.log("the command socket is owned by another instance (the GTK 3 app?)")
        except OSError as exc:
            self.server = None
            self.log(f"cannot open the command socket: {exc.strerror or exc}")

    def _verb(self, verb: str) -> None:
        if verb == "settings":
            self.open_settings()
        elif verb in ("history", "calls"):
            self.open_settings(verb)
        elif verb == "quit":
            self.quit_app()

    # -- tray ----------------------------------------------------------------------------------------------------
    def _start_tray(self) -> None:
        from .. import tray_sni
        self.tray = tray_sni.TrayItem(self._tray_action, on_activate=self.open_settings, icon_theme_path=self.icons_dir,
                                      connection=self.get_dbus_connection())
        if not self.tray.start():
            self.log(f"tray: not shown ({self.tray.error})")
        self._refresh_tray()

    def _refresh_tray(self) -> None:
        if self.tray is None:
            return
        ctl = self.controller
        config = ctl.config or core.Config()
        issue = ctl.certificate_issue()
        server = ctl.server or {}
        header = server_state.tray_header(server, config.app_url if config.exists else "", ctl.state)
        call = ctl.calls.view()
        rows = tray_model.menu_items(ctl.state, header=header, chords=ctl.chords(), target=config.translate_target,
                                     has_last_text=bool(ctl.last_text), can_retry=ctl.can_retry(),
                                     reachable=False if server.get("state") in ("unreachable", "http") else True,
                                     certificate=issue.kind if issue else "", assistant=server.get("assistant"),
                                     sign_in_refused=server.get("state") == "password", call=call)
        self.tray.set_menu(rows)
        scheme = "dark" if Adw.StyleManager.get_default().get_dark() else "light"
        state = "listening" if call["state"] in tray_model.CALL_LIVE else ctl.state     # the mic is the call's
        icon = tray_model.icon_state(state, offline=server.get("state") == "unreachable", mode=ctl.mode,
                                     certificate=issue is not None)
        self.tray.set_icon(core.tray_icon_name(icon, scheme), header)

    def _tray_action(self, row_id: str) -> None:
        ctl = self.controller
        if row_id == "start":
            ctl.toggle("dictate")
        elif row_id in ("translate", "edit", "assistant"):
            ctl.toggle(row_id)
        elif row_id == "cancel":
            ctl.cancel()
        elif row_id == "retry":
            ctl.retry()
        elif row_id == "copy":
            ctl.copy_last()
        elif row_id == "history":
            self.open_settings("history")
        elif row_id == "console":
            self._open_console()
        elif row_id == "settings":
            self.open_settings()
        elif row_id == "certificate":
            self._certificate(ctl.certificate_issue())
        elif row_id == "pair":
            self.open_welcome()
        elif row_id == "try_again":
            ctl.probe()
        elif row_id == "quit":
            self.quit_app()
        elif row_id.startswith("call_"):
            self._call_action(row_id)

    def _call_action(self, row_id: str) -> None:
        engine = self.controller.calls
        if row_id == "call_record":
            engine.manual()
        elif row_id == "call_detect":
            engine.set_detect(not engine.view().get("detect"))
        elif row_id == "call_mark":
            engine.mark()
        elif row_id == "call_stop":
            engine.stop()
        elif row_id == "call_retry":
            engine.retry()
        elif row_id == "call_show":
            try:
                Gio.AppInfo.launch_default_for_uri(Gio.File.new_for_path(core.calls_dir()).get_uri(), None)
            except GLib.Error:
                pass

    def _open_console(self) -> None:
        config = self.controller.config
        if config is not None and config.exists:
            try:
                Gio.AppInfo.launch_default_for_uri(config.app_url, None)
            except GLib.Error:
                pass

    # -- GlobalShortcuts portal: chords press / release here; evdev keeps the single keys ---------------------------
    def _start_shortcuts(self) -> None:
        ctl = self.controller
        portal = shortcuts_portal.PortalShortcuts(on_pressed=ctl.portal_pressed, on_released=ctl.portal_released,
                                                  logger=self.log, connection=self.get_dbus_connection())
        if not portal.available():
            self.log("shortcuts portal: not available; KDE command entries and the evdev listener as before")
            return
        portal.on_bound = lambda: self._shortcuts_owner(portal)
        portal.on_lost = lambda: self._shortcuts_owner(None)
        portal.bind(ctl.chords())

    def _shortcuts_owner(self, portal) -> None:
        """The portal owns the chords only while a bind that returned shortcuts holds; else evdev + KDE entries."""
        ctl = self.controller
        if portal is None:
            ctl.portal_lost()
        ctl.shortcuts = portal
        ctl.apply_shortcuts(ctl.shortcut_state)
        self._refresh_tray()

    # -- paste portal --------------------------------------------------------------------------------------------
    def _start_portal(self) -> None:
        wanted, why = g3.portal_wanted(self.controller.config.paste_portal if self.controller.config else "auto")
        module = self._module("paste_portal")
        if not wanted or module is None:
            self.controller.paste_state = "off" if "off" in why else "unavailable"
            self.log(f"portal: not used ({why or 'paste_portal.py is not installed'})")
            return
        worker = module.PortalWorker(logger=self.log)
        self.controller.portal_worker = worker
        self.controller.portal = module.PortalPaste(connect=worker.connection, logger=self.log)

    # -- windows -------------------------------------------------------------------------------------------------
    def _ensure_window(self):
        if self.window is None:
            from .window import MainWindow
            self.window = MainWindow(self, self.controller, self.credentials, mic_sources=[])
            self.window.connect("close-request", self._window_closed)
            threading.Thread(target=self._load_mics, daemon=True, name="dictate-mics").start()
        return self.window

    def _load_mics(self) -> None:
        sources = g3.pipewire_sources()
        GLib.idle_add(lambda: setattr(self.window, "mic_sources", sources) if self.window else None)

    def _window_closed(self, *_a) -> bool:
        self.window = None
        return False

    def open_settings(self, page: str = "connection") -> None:
        window = self._ensure_window()
        window.show_page(page)
        window.present()

    def open_welcome(self) -> None:
        from .welcome import WelcomeWindow
        window = self._ensure_window()
        if self.welcome is None:
            self.welcome = WelcomeWindow(window)
            self.welcome.connect("close-request", lambda *_a: setattr(self, "welcome", None) or False)
        self.welcome.present()

    def _certificate(self, issue) -> None:
        if issue is None:
            return
        window = self._ensure_window()
        window.present()
        window.review_certificate(issue, after_take=True)


def run(verbs, icons_dir: str = "") -> int:
    app = DictateApplication(verbs, icons_dir=icons_dir)
    return app.run([sys.argv[0]])
