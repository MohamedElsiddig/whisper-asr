"""Global shortcuts through `org.freedesktop.portal.GlobalShortcuts` (spec §3 Global shortcuts, P8.2 part 2).

Spike 2 (LAPTOP-B, 11 Nov) passed on Plasma 6 Wayland: portal version 2, `Activated` and `Deactivated` for every press,
so Hold to talk works WITHOUT the input group. Flow: host Registry.Register(desktop id) → CreateSession →
BindShortcuts (KDE shows its dialog with our preferred triggers the first time) → Activated / Deactivated.
`ConfigureShortcuts` (v2) is the Settings "Change…" button. Gotchas from the spike: KDE sends timestamp 0 (the app
times holds with its own monotonic clock), Register fails with "App info not found" unless the .desktop file is
installed (ignored: the bind still works), and Request.Response is subscribed BEFORE each call.

The evdev single key (Right Ctrl / Right Alt alone) stays on `dictate_evdev` — a portal shortcut is always a chord.
"""
from __future__ import annotations

import secrets

from gi.repository import Gio, GLib

PORTAL = "org.freedesktop.portal.Desktop"
PATH = "/org/freedesktop/portal/desktop"
IFACE = "org.freedesktop.portal.GlobalShortcuts"
REQUEST_IFACE = "org.freedesktop.portal.Request"
REGISTRY_IFACE = "org.freedesktop.host.portal.Registry"
DESKTOP_ID = "whisper-dictate-gtk4"                      # the installed .desktop file's id (KDE lists it by name)
CALL_TIMEOUT_MS = 5000

ACTIONS = (("dictate", "Dictate"), ("translate", "Translate"), ("edit", "Edit selection"),
           ("assistant", "Ask assistant"))
_PORTAL_KEYS = {"Meta": "LOGO", "Ctrl": "CTRL", "Alt": "ALT", "Shift": "SHIFT"}


def preferred_trigger(chord: str) -> str:
    """`Meta+Ctrl+D` → `LOGO+CTRL+d` (the XDG shortcuts spec's trigger syntax; only a hint — KDE asks the user)."""
    parts = [p.strip() for p in str(chord or "").split("+") if p.strip()]
    if not parts:
        return ""
    mods = [_PORTAL_KEYS.get(p, p.upper()) for p in parts[:-1]]
    key = parts[-1]
    return "+".join(mods + [key.lower() if len(key) == 1 else key])


def bind_request(chords: dict) -> list:
    """The `a(sa{sv})` list for BindShortcuts: one entry per action, description + preferred_trigger."""
    out = []
    for action, description in ACTIONS:
        options = {"description": GLib.Variant("s", description)}
        trigger = preferred_trigger(chords.get(action, ""))
        if trigger:
            options["preferred_trigger"] = GLib.Variant("s", trigger)
        out.append((action, options))
    return out


def request_path(unique_name: str, token: str) -> str:
    """Where the portal will put the Request object for `token` (`:1.42` → `1_42`)."""
    return f"{PATH}/request/{unique_name.lstrip(':').replace('.', '_')}/{token}"


class PortalShortcuts:
    """`on_pressed(action)` on Activated, `on_released(action)` on Deactivated, both on the main loop. `on_bound()`
    once BindShortcuts returned shortcuts (never on a cancel, a refusal or an empty answer); `on_lost()` when the
    session closes or the portal leaves the bus."""

    def __init__(self, on_pressed=None, on_released=None, logger=None, connection=None, on_bound=None, on_lost=None):
        self.on_pressed = on_pressed
        self.on_released = on_released
        self.on_bound = on_bound
        self.on_lost = on_lost
        self.logger = logger or (lambda _m: None)
        self._bus = connection
        self._version: int | None = None
        self.session = ""
        self.triggers: dict = {}                         # action → KDE's trigger description, after the bind
        self._subs = []
        self._watch = 0

    def _connection(self):
        if self._bus is None:
            try:
                self._bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            except GLib.Error:
                return None
        return self._bus

    def version(self) -> int:
        if self._version is None:
            self._version = 0
            bus = self._connection()
            if bus is not None:
                try:
                    reply = bus.call_sync(PORTAL, PATH, "org.freedesktop.DBus.Properties", "Get",
                                          GLib.Variant("(ss)", (IFACE, "version")), GLib.VariantType("(v)"),
                                          Gio.DBusCallFlags.NONE, CALL_TIMEOUT_MS, None)
                    self._version = int(reply.unpack()[0])
                except GLib.Error:
                    self._version = 0
        return self._version

    def available(self) -> bool:
        return self.version() >= 1

    @property
    def bound(self) -> bool:
        return bool(self.session and self.triggers)

    # -- the request dance -----------------------------------------------------------------------------------------
    def _request(self, method: str, args_for, on_response) -> None:
        """Subscribe to Request.Response at the predicted path, then call. `args_for(token)` builds the arguments."""
        bus = self._connection()
        token = "wd" + secrets.token_hex(6)
        path = request_path(bus.get_unique_name() or "", token)
        sub = []

        def response(_c, _sender, _path, _iface, _signal, params):
            bus.signal_unsubscribe(sub[0])
            code, results = params.unpack()
            if code != 0:
                self.logger(f"shortcuts portal: {method} ended ({'cancelled' if code == 1 else 'failed'})")
                return
            on_response(results)

        sub.append(bus.signal_subscribe(PORTAL, REQUEST_IFACE, "Response", path, None, Gio.DBusSignalFlags.NONE,
                                        response))

        def called(_bus, result):
            try:
                bus.call_finish(result)
            except GLib.Error as exc:
                bus.signal_unsubscribe(sub[0])
                self.logger(f"shortcuts portal: {method} refused ({exc.message})")

        bus.call(PORTAL, PATH, IFACE, method, args_for(token), None, Gio.DBusCallFlags.NONE, -1, None, called)

    def bind(self, chords: dict) -> bool:
        """Register → CreateSession → BindShortcuts(bind_request(chords)); Activated / Deactivated from then on."""
        if not self.available() or self.session:
            return False
        bus = self._connection()
        try:
            bus.call_sync(PORTAL, PATH, REGISTRY_IFACE, "Register", GLib.Variant("(sa{sv})", (DESKTOP_ID, {})),
                          None, Gio.DBusCallFlags.NONE, CALL_TIMEOUT_MS, None)
        except GLib.Error as exc:                        # "App info not found" when not installed: the bind still works
            self.logger(f"shortcuts portal: not registered as {DESKTOP_ID} ({exc.message})")
        for signal in ("Activated", "Deactivated", "ShortcutsChanged"):
            self._subs.append(bus.signal_subscribe(PORTAL, IFACE, signal, PATH, None, Gio.DBusSignalFlags.NONE,
                                                   self._signal))

        def created(results):
            self.session = str(results.get("session_handle") or "")
            if not self.session:
                return
            self._subs.append(bus.signal_subscribe(PORTAL, "org.freedesktop.portal.Session", "Closed", self.session,
                                                   None, Gio.DBusSignalFlags.NONE, lambda *_a: self._lost("closed")))
            request = bind_request(chords)
            self._request("BindShortcuts", lambda token: GLib.Variant(
                "(oa(sa{sv})sa{sv})", (self.session, request, "", {"handle_token": GLib.Variant("s", token)})),
                self._bound)

        self._watch = Gio.bus_watch_name_on_connection(bus, PORTAL, Gio.BusNameWatcherFlags.NONE, None,
                                                       lambda *_a: self._lost("left the bus"))
        self._request("CreateSession", lambda token: GLib.Variant("(a{sv})", ({
            "handle_token": GLib.Variant("s", token),
            "session_handle_token": GLib.Variant("s", "wds" + secrets.token_hex(6))},)), created)
        return True

    def _bound(self, results) -> None:
        self._set_triggers(results.get("shortcuts") or [])
        self.logger(f"shortcuts portal: bound {len(self.triggers)} shortcut(s)")
        if self.triggers and self.on_bound is not None:
            self.on_bound()

    def _lost(self, why: str) -> None:
        if not self.session:
            return
        self.logger(f"shortcuts portal: session {why}; back to the KDE entries and the evdev listener")
        self.session = ""
        self.triggers = {}
        if self.on_lost is not None:
            self.on_lost()

    def _set_triggers(self, shortcuts) -> None:
        self.triggers = {name: str(opts.get("trigger_description") or "") for name, opts in shortcuts}

    def _signal(self, _c, _sender, _path, _iface, signal, params):
        values = params.unpack()
        if values[0] != self.session:
            return
        if signal == "ShortcutsChanged":
            self._set_triggers(values[1])
            return
        name = values[1]                                 # values[2] is KDE's timestamp: 0, so never read
        handler = self.on_pressed if signal == "Activated" else self.on_released
        if handler is not None:
            handler(name)

    def configure(self) -> bool:
        """ConfigureShortcuts (portal v2): KDE's own editor for our shortcuts — the Settings "Change…" button."""
        if not self.session or self.version() < 2:
            return False
        try:
            self._connection().call_sync(PORTAL, PATH, IFACE, "ConfigureShortcuts",
                                         GLib.Variant("(osa{sv})", (self.session, "", {})), None,
                                         Gio.DBusCallFlags.NONE, CALL_TIMEOUT_MS, None)
        except GLib.Error as exc:
            self.logger(f"shortcuts portal: ConfigureShortcuts failed ({exc.message})")
            return False
        return True

    def close(self) -> None:
        bus = self._bus
        if self._watch:
            Gio.bus_unwatch_name(self._watch)
            self._watch = 0
        for sub in self._subs:
            bus.signal_unsubscribe(sub)
        self._subs = []
        if self.session and bus is not None:
            try:
                bus.call_sync(PORTAL, self.session, "org.freedesktop.portal.Session", "Close", None, None,
                              Gio.DBusCallFlags.NONE, CALL_TIMEOUT_MS, None)
            except GLib.Error:
                pass
        self.session = ""
