"""Our own tray icon: `org.kde.StatusNotifierItem` + `com.canonical.dbusmenu` over Gio D-Bus (spec §3 Tray, option a).

GTK 4 has no tray API and AyatanaAppIndicator3 links GTK 3, so the item is exported by hand (Gio only, no new
dependency). Plasma draws the menu from `GetLayout`; clicks come back as `Event(id, "clicked")`. The menu rows come from
`tray_model.menu_items` (text-free, W5). The watcher (`org.kde.StatusNotifierWatcher`) is watched, so a Plasma restart
re-registers the item.
"""
from __future__ import annotations

import os

from gi.repository import Gio, GLib

from . import tray_model

SNI_PATH = "/StatusNotifierItem"
MENU_PATH = "/MenuBar"
WATCHER = "org.kde.StatusNotifierWatcher"
WATCHER_PATH = "/StatusNotifierWatcher"

SNI_XML = """
<node>
  <interface name="org.kde.StatusNotifierItem">
    <property name="Category" type="s" access="read"/>
    <property name="Id" type="s" access="read"/>
    <property name="Title" type="s" access="read"/>
    <property name="Status" type="s" access="read"/>
    <property name="WindowId" type="i" access="read"/>
    <property name="IconThemePath" type="s" access="read"/>
    <property name="IconName" type="s" access="read"/>
    <property name="IconPixmap" type="a(iiay)" access="read"/>
    <property name="OverlayIconName" type="s" access="read"/>
    <property name="AttentionIconName" type="s" access="read"/>
    <property name="ToolTip" type="(sa(iiay)ss)" access="read"/>
    <property name="ItemIsMenu" type="b" access="read"/>
    <property name="Menu" type="o" access="read"/>
    <method name="ContextMenu"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
    <method name="Activate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
    <method name="SecondaryActivate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
    <method name="Scroll"><arg type="i" direction="in"/><arg type="s" direction="in"/></method>
    <signal name="NewTitle"/>
    <signal name="NewIcon"/>
    <signal name="NewToolTip"/>
    <signal name="NewStatus"><arg type="s"/></signal>
  </interface>
</node>
"""

MENU_XML = """
<node>
  <interface name="com.canonical.dbusmenu">
    <property name="Version" type="u" access="read"/>
    <property name="TextDirection" type="s" access="read"/>
    <property name="Status" type="s" access="read"/>
    <property name="IconThemePath" type="as" access="read"/>
    <method name="GetLayout">
      <arg type="i" direction="in"/><arg type="i" direction="in"/><arg type="as" direction="in"/>
      <arg type="u" direction="out"/><arg type="(ia{sv}av)" direction="out"/>
    </method>
    <method name="GetGroupProperties">
      <arg type="ai" direction="in"/><arg type="as" direction="in"/><arg type="a(ia{sv})" direction="out"/>
    </method>
    <method name="GetProperty">
      <arg type="i" direction="in"/><arg type="s" direction="in"/><arg type="v" direction="out"/>
    </method>
    <method name="Event">
      <arg type="i" direction="in"/><arg type="s" direction="in"/><arg type="v" direction="in"/>
      <arg type="u" direction="in"/>
    </method>
    <method name="EventGroup">
      <arg type="a(isvu)" direction="in"/><arg type="ai" direction="out"/>
    </method>
    <method name="AboutToShow"><arg type="i" direction="in"/><arg type="b" direction="out"/></method>
    <method name="AboutToShowGroup">
      <arg type="ai" direction="in"/><arg type="ai" direction="out"/><arg type="ai" direction="out"/>
    </method>
    <signal name="ItemsPropertiesUpdated"><arg type="a(ia{sv})"/><arg type="a(ias)"/></signal>
    <signal name="LayoutUpdated"><arg type="u"/><arg type="i"/></signal>
    <signal name="ItemActivationRequested"><arg type="i"/><arg type="u"/></signal>
  </interface>
</node>
"""


def _once(fn, *args) -> bool:
    """An idle callback that runs once (GLib repeats one that returns True)."""
    fn(*args)
    return False


def _variant(value) -> GLib.Variant:
    if isinstance(value, bool):
        return GLib.Variant("b", value)
    if isinstance(value, int):
        return GLib.Variant("i", value)
    if isinstance(value, list):
        return GLib.Variant("aas", value)
    return GLib.Variant("s", str(value))


def item_properties(row: dict, names=None) -> dict:
    props = tray_model.properties(row)
    if names:
        props = {k: v for k, v in props.items() if k in names}
    return {k: _variant(v) for k, v in props.items()}


def layout_variant(rows: list[dict], revision: int, parent: int = 0, names=None) -> GLib.Variant:
    """The `GetLayout` answer `(u(ia{sv}av))`: a flat menu under the root (id 0)."""
    numbered = tray_model.numbered(rows)
    children = [GLib.Variant("(ia{sv}av)", (number, item_properties(row, names), []))
                for number, row in numbered.items()]
    if parent != 0:
        row = numbered.get(parent)
        root = (parent, item_properties(row, names) if row else {}, [])
    else:
        root = (0, {"children-display": GLib.Variant("s", "submenu")}, children)
    return GLib.Variant("(u(ia{sv}av))", (revision, root))


class TrayItem:
    """Owns `org.kde.StatusNotifierItem-<pid>-1`, exports both objects and registers with the watcher.

    `on_action(row_id)` runs on the main loop for a clicked row; `on_activate()` for a left click on the icon.
    """

    def __init__(self, on_action, on_activate=None, *, icon_theme_path: str = "", connection=None):
        self.on_action = on_action
        self.on_activate = on_activate
        self.icon_theme_path = icon_theme_path
        self.rows: list[dict] = tray_model.menu_items()
        self.revision = 1
        self.icon_name = "whisper-dictate-idle-symbolic"
        self.tooltip = "Whisper Dictate"
        self.status = "Active"
        self.bus_name = f"org.kde.StatusNotifierItem-{os.getpid()}-1"
        self.connection = connection
        self._ids = []
        self._owner_id = 0
        self._watch_id = 0
        self.registered = False
        self.error = ""

    # -- lifecycle -----------------------------------------------------------------------------------------------
    def start(self) -> bool:
        try:
            if self.connection is None:
                self.connection = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        except GLib.Error as exc:
            self.error = exc.message
            return False
        sni = Gio.DBusNodeInfo.new_for_xml(SNI_XML).interfaces[0]
        menu = Gio.DBusNodeInfo.new_for_xml(MENU_XML).interfaces[0]
        self._ids.append(self.connection.register_object(SNI_PATH, sni, self._sni_call, self._sni_get, None))
        self._ids.append(self.connection.register_object(MENU_PATH, menu, self._menu_call, self._menu_get, None))
        self._owner_id = Gio.bus_own_name_on_connection(self.connection, self.bus_name,
                                                        Gio.BusNameOwnerFlags.NONE, None, None)
        self._watch_id = Gio.bus_watch_name_on_connection(self.connection, WATCHER, Gio.BusNameWatcherFlags.NONE,
                                                          self._watcher_up, self._watcher_down)
        return True

    def stop(self) -> None:
        if self.connection is None:
            return
        for registration in self._ids:
            self.connection.unregister_object(registration)
        self._ids = []
        if self._owner_id:
            Gio.bus_unown_name(self._owner_id)
            self._owner_id = 0
        if self._watch_id:
            Gio.bus_unwatch_name(self._watch_id)
            self._watch_id = 0

    def _watcher_up(self, connection, _name, _owner):
        connection.call(WATCHER, WATCHER_PATH, WATCHER, "RegisterStatusNotifierItem",
                        GLib.Variant("(s)", (self.bus_name,)), None, Gio.DBusCallFlags.NONE, 2000, None,
                        self._registered)

    def _registered(self, connection, result):
        try:
            connection.call_finish(result)
            self.registered = True
            self.error = ""
        except GLib.Error as exc:
            self.registered = False
            self.error = exc.message

    def _watcher_down(self, _connection, _name):
        self.registered = False

    # -- updates -------------------------------------------------------------------------------------------------
    def set_menu(self, rows: list[dict]) -> None:
        if rows == self.rows:
            return
        self.rows = rows
        self.revision += 1
        self._emit(MENU_PATH, "com.canonical.dbusmenu", "LayoutUpdated", GLib.Variant("(ui)", (self.revision, 0)))

    def set_icon(self, name: str, tooltip: str = "") -> None:
        if name != self.icon_name:
            self.icon_name = name
            self._emit(SNI_PATH, "org.kde.StatusNotifierItem", "NewIcon", None)
        if tooltip and tooltip != self.tooltip:
            self.tooltip = tooltip
            self._emit(SNI_PATH, "org.kde.StatusNotifierItem", "NewToolTip", None)

    def _emit(self, path, iface, signal, params):
        if self.connection is None:
            return
        try:
            self.connection.emit_signal(None, path, iface, signal, params)
        except GLib.Error:
            pass

    # -- StatusNotifierItem --------------------------------------------------------------------------------------
    def _sni_get(self, _conn, _sender, _path, _iface, name):
        values = {
            "Category": GLib.Variant("s", "ApplicationStatus"),
            "Id": GLib.Variant("s", "whisper-dictate"),
            "Title": GLib.Variant("s", "Whisper Dictate"),
            "Status": GLib.Variant("s", self.status),
            "WindowId": GLib.Variant("i", 0),
            "IconThemePath": GLib.Variant("s", self.icon_theme_path),
            "IconName": GLib.Variant("s", self.icon_name),
            "IconPixmap": GLib.Variant("a(iiay)", []),
            "OverlayIconName": GLib.Variant("s", ""),
            "AttentionIconName": GLib.Variant("s", ""),
            "ToolTip": GLib.Variant("(sa(iiay)ss)", (self.icon_name, [], "Whisper Dictate", self.tooltip)),
            "ItemIsMenu": GLib.Variant("b", True),
            "Menu": GLib.Variant("o", MENU_PATH),
        }
        return values.get(name)

    def _sni_call(self, _conn, _sender, _path, _iface, method, _params, invocation):
        if method == "Activate" and self.on_activate is not None:
            GLib.idle_add(_once, self.on_activate)
        invocation.return_value(None)

    # -- dbusmenu ------------------------------------------------------------------------------------------------
    def _menu_get(self, _conn, _sender, _path, _iface, name):
        return {"Version": GLib.Variant("u", 3), "TextDirection": GLib.Variant("s", "ltr"),
                "Status": GLib.Variant("s", "normal"),
                "IconThemePath": GLib.Variant("as", [self.icon_theme_path] if self.icon_theme_path else [])}.get(name)

    def _menu_call(self, _conn, _sender, _path, _iface, method, params, invocation):
        numbered = tray_model.numbered(self.rows)
        if method == "GetLayout":
            parent, _depth, names = params.unpack()
            invocation.return_value(layout_variant(self.rows, self.revision, parent, set(names) or None))
        elif method == "GetGroupProperties":
            ids, names = params.unpack()
            wanted = ids or list(numbered)
            out = [(i, item_properties(numbered[i], set(names) or None)) for i in wanted if i in numbered]
            invocation.return_value(GLib.Variant("(a(ia{sv}))", (out,)))
        elif method == "GetProperty":
            number, name = params.unpack()
            props = item_properties(numbered.get(number, {"kind": "item"}))
            if name in props:
                invocation.return_value(GLib.Variant("(v)", (props[name],)))
            else:
                invocation.return_dbus_error("com.canonical.dbusmenu.Error", "no such property")
        elif method == "Event":
            number, event, _data, _ts = params.unpack()
            self._event(numbered, number, event)
            invocation.return_value(None)
        elif method == "EventGroup":
            (events,) = params.unpack()
            missing = []
            for number, event, _data, _ts in events:
                if number in numbered:
                    self._event(numbered, number, event)
                else:
                    missing.append(number)
            invocation.return_value(GLib.Variant("(ai)", (missing,)))
        elif method == "AboutToShow":
            invocation.return_value(GLib.Variant("(b)", (False,)))
        elif method == "AboutToShowGroup":
            invocation.return_value(GLib.Variant("(aiai)", ([], [])))
        else:
            invocation.return_dbus_error("org.freedesktop.DBus.Error.UnknownMethod", method)

    def _event(self, numbered, number, event):
        row = numbered.get(number)
        if event != "clicked" or row is None or row.get("kind") != "item" or not row.get("enabled", True):
            return
        row_id = row["id"]
        GLib.idle_add(_once, self.on_action, row_id)
