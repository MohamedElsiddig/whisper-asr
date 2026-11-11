"""Which app a take goes into (P8.1 item 2) — COPIED unchanged from `whisper-dictate` (GTK 3, class `ActiveWindow`,
branch head a8fb2af) because that script imports Gtk 3 at load time and can't be imported next to Gtk 4. It only uses
Gio/GLib. Dedupe into a shared module when the GTK 3 app is retired. The caption (browser title) is never logged.
"""
import contextlib
import os
import threading
import time
import uuid

from gi.repository import Gio, GLib

import dictate_core as core

KWIN_COOLDOWN = 60.0              # after 3 failed KWin lookups, the next try waits this long


class ActiveWindow:
    """P8.1 item 2 — which app a take goes into, per desktop (LAPTOP-B checks this on KDE Plasma 6 Wayland).

    KDE Wayland: a one-shot KWin script (`core.kwin_active_window_script`) is loaded over D-Bus
    (`org.kde.KWin /Scripting loadScript` → `run` → `unloadScript`) and calls `Report` on this app's own D-Bus object
    with the window's class, desktop-file name and — for a known browser only — its caption. X11: `xprop`. GNOME
    Wayland and anything else: no app (the server's default tone). `lookup()` blocks for at most
    `core.ACTIVE_WINDOW_TIMEOUT` and must run on a WORKER thread: the script's answer is a D-Bus call the GTK main
    loop dispatches. The caption is used for the site key only and is never logged.
    """

    def __init__(self, logger, environ=None):
        self.log = logger
        self.backend = core.active_window_backend(environ)
        self.connection = None
        self._registration = 0
        self._pending = {}
        self._lock = threading.Lock()
        self._failures = 0
        self._retry_at = 0.0

    def register(self, connection) -> bool:
        """Export the `Report` method on the app's session-bus connection (main thread, at startup)."""
        if self.backend != "kwin" or connection is None or self._registration:
            return bool(self._registration)
        try:
            node = Gio.DBusNodeInfo.new_for_xml(core.KWIN_REPORT_XML)
            self._registration = connection.register_object(core.KWIN_REPORT_PATH, node.interfaces[0],
                                                            self._on_call, None, None)
            self.connection = connection
        except Exception as exc:                  # noqa: BLE001 — no app id on Linux is the default tone, not an error
            self.log(f"app lookup: the KWin answer path could not be registered ({exc.__class__.__name__}); "
                     "takes use the default tone")
            self.backend = "none"
            return False
        return True

    def _on_call(self, _connection, sender, _path, _iface, method, parameters, invocation):
        """`Report` from the one-shot script: accepted only for a pending token AND from KWin's own bus name
        (`GetNameOwner("org.kde.KWin")`, read when the lookup started); the slot is taken under the lock, once."""
        if method != "Report":
            invocation.return_dbus_error("org.freedesktop.DBus.Error.UnknownMethod", method)
            return
        token, cls, desk, caption = parameters.unpack()
        with self._lock:
            slot = self._pending.get(token)
            if slot is not None and slot.get("owner") and sender != slot["owner"]:
                slot = None                       # someone else on the bus: never an answer
            if slot is not None:
                self._pending.pop(token, None)
        if slot is None:
            invocation.return_dbus_error("org.freedesktop.DBus.Error.AccessDenied", "not a pending lookup")
            return
        slot["found"] = {"class": cls, "desktop": desk, "title": caption}
        slot["event"].set()
        invocation.return_value(None)

    def lookup(self) -> dict | None:
        """`{class, desktop, title}` of the focused window, or None. Worker thread only."""
        if self.backend == "x11":
            found = core.x11_active_window()
            return {"class": found[0], "desktop": "", "title": found[1]} if found else None
        if self.backend == "kwin" and self.connection is not None:
            if self._failures >= 3 and time.monotonic() < self._retry_at:
                return None                       # three in a row: rest for a minute, then try KWin again
            return self._kwin()
        return None

    def _failed(self) -> None:
        self._failures += 1
        if self._failures >= 3:
            self._retry_at = time.monotonic() + KWIN_COOLDOWN

    def _kwin(self) -> dict | None:
        token = uuid.uuid4().hex
        plugin = f"{core.KWIN_SCRIPT_NAME}-{token[:8]}"
        path = ""
        slot = {"event": threading.Event(), "found": None, "owner": ""}
        loaded = False
        try:
            owner = self.connection.call_sync(
                "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "GetNameOwner",
                GLib.Variant("(s)", ("org.kde.KWin",)), GLib.VariantType.new("(s)"), Gio.DBusCallFlags.NONE, 1000,
                None)
            slot["owner"] = owner.unpack()[0]
            with self._lock:
                self._pending[token] = slot
            path = core.write_private_file(core.app_runtime_dir(), f"{plugin}-", ".js",
                                           core.kwin_active_window_script(self.connection.get_unique_name(),
                                                                          token).encode("utf-8"))
            reply = self.connection.call_sync(
                "org.kde.KWin", "/Scripting", "org.kde.kwin.Scripting", "loadScript",
                GLib.Variant("(ss)", (path, plugin)), GLib.VariantType.new("(i)"), Gio.DBusCallFlags.NONE, 1000,
                None)
            number = reply.unpack()[0]
            loaded = number >= 0
            if not loaded:
                raise RuntimeError("loadScript refused the script")
            ran = False
            for object_path in (f"/Scripting/Script{number}", f"/{number}"):   # Plasma 6, then Plasma 5
                try:
                    self.connection.call_sync("org.kde.KWin", object_path, "org.kde.kwin.Script", "run", None, None,
                                              Gio.DBusCallFlags.NONE, 1000, None)
                    ran = True
                    break
                except GLib.Error:
                    continue
            if not ran:
                raise RuntimeError("the script could not be run")
            if slot["event"].wait(core.ACTIVE_WINDOW_TIMEOUT):
                self._failures = 0
            else:
                # S7: a KWin that never answers counts like an error — after 3 the lookup rests for a minute.
                self._failed()
                self.log("app lookup: KWin did not answer in time; this take uses the default tone")
        except Exception as exc:                  # noqa: BLE001 — a lookup that fails is "no app", never a broken take
            self._failed()
            self.log(f"app lookup: KWin did not answer ({exc.__class__.__name__}); this take uses the default tone")
        finally:
            if loaded:
                with contextlib.suppress(Exception):
                    self.connection.call_sync("org.kde.KWin", "/Scripting", "org.kde.kwin.Scripting", "unloadScript",
                                              GLib.Variant("(s)", (plugin,)), None, Gio.DBusCallFlags.NONE, 1000,
                                              None)
            if path:
                with contextlib.suppress(OSError):
                    os.unlink(path)
            with self._lock:
                self._pending.pop(token, None)
        return slot["found"]


