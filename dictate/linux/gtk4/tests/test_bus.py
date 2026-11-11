#!/usr/bin/env python3
"""Private-bus checks (the file re-executes itself in `dbus-run-session`, so it never touches a live session bus):

* the tray: our StatusNotifierItem registers with a fake `org.kde.StatusNotifierWatcher`, Plasma's view of the menu
  (`GetLayout`, `GetGroupProperties`) has the approved rows, a click (`Event … clicked`) reaches the app, a menu change
  emits `LayoutUpdated`, and no label carries a transcript (W5);
* the keyring: a real Secret Service (gnome-keyring, unlocked with a throwaway password) round-trips the paired key
  through `SecretStore`, per origin.
"""
import os
import shutil
import subprocess
import sys
import time
import unittest

if not os.environ.get("WD4_IN_BUS") and shutil.which("dbus-run-session"):
    env = dict(os.environ, WD4_IN_BUS="1")
    env.pop("DBUS_SESSION_BUS_ADDRESS", None)
    raise SystemExit(subprocess.call(["dbus-run-session", "--", sys.executable, "-I", "-B",
                                      os.path.abspath(__file__)] + sys.argv[1:], env=env))

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _paths  # noqa: E402,F401

import gi  # noqa: E402

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

from dictate_gtk4 import tray_model, tray_sni  # noqa: E402
from dictate_gtk4.keyring_store import SecretStore  # noqa: E402

HAS_BUS = bool(os.environ.get("DBUS_SESSION_BUS_ADDRESS"))

WATCHER_XML = """
<node><interface name="org.kde.StatusNotifierWatcher">
  <method name="RegisterStatusNotifierItem"><arg type="s" direction="in"/></method>
</interface></node>
"""


def call(bus, name, path, iface, method, args, reply):
    """An async call, with the main loop spun until the answer is in (both ends live in this one thread)."""
    box = []
    bus.call(name, path, iface, method, args, GLib.VariantType.new(reply) if reply else None,
             Gio.DBusCallFlags.NONE, 2000, None, lambda c, r: box.append(r))
    if not spin(lambda: box):
        raise AssertionError(f"{method}: no answer")
    return bus.call_finish(box[0]).unpack()


def spin(predicate, timeout=3.0):
    context = GLib.MainContext.default()
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        context.iteration(False)
        time.sleep(0.005)
    return predicate()


@unittest.skipUnless(HAS_BUS, "no private session bus (dbus-run-session missing)")
class TrayOnBus(unittest.TestCase):
    def setUp(self):
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        self.registered = []
        info = Gio.DBusNodeInfo.new_for_xml(WATCHER_XML).interfaces[0]

        def call(_c, sender, _p, _i, method, params, invocation):
            self.registered.append((sender, params.unpack()[0]))
            invocation.return_value(None)

        self.watcher_obj = self.bus.register_object("/StatusNotifierWatcher", info, call, None, None)
        self.watcher_name = Gio.bus_own_name_on_connection(self.bus, "org.kde.StatusNotifierWatcher",
                                                           Gio.BusNameOwnerFlags.NONE, None, None)
        self.clicked = []
        # the item gets its own connection, so the "Plasma" side below calls it over the bus like Plasma would
        self.item_bus = Gio.DBusConnection.new_for_address_sync(
            Gio.dbus_address_get_for_bus_sync(Gio.BusType.SESSION, None),
            Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
        self.item = tray_sni.TrayItem(self.clicked.append, connection=self.item_bus, icon_theme_path="/icons")
        self.item.set_menu(tray_model.menu_items(header="Whisper Dictate · Ready · gpu-laptop.local",
                                                 chords={"dictate": "Meta+Ctrl+D"}, has_last_text=True))
        self.assertTrue(self.item.start())

    def tearDown(self):
        self.item.stop()
        self.bus.unregister_object(self.watcher_obj)
        Gio.bus_unown_name(self.watcher_name)
        self.item_bus.close_sync(None)

    def menu(self, method, args, reply):
        return call(self.bus, self.item.bus_name, tray_sni.MENU_PATH, "com.canonical.dbusmenu", method, args, reply)

    def test_registers_and_serves_the_menu(self):
        self.assertTrue(spin(lambda: self.registered and self.item.registered), self.item.error)
        self.assertEqual(self.registered[0][1], self.item.bus_name)
        props = call(self.bus, self.item.bus_name, tray_sni.SNI_PATH, "org.freedesktop.DBus.Properties", "GetAll",
                     GLib.Variant("(s)", ("org.kde.StatusNotifierItem",)), "(a{sv})")[0]
        self.assertEqual(props["Menu"], tray_sni.MENU_PATH)
        self.assertEqual(props["IconThemePath"], "/icons")
        self.assertTrue(props["ItemIsMenu"])
        revision, (root, _p, children) = self.menu("GetLayout", GLib.Variant("(iias)", (0, -1, [])), "(u(ia{sv}av))")
        self.assertEqual(root, 0)
        labels = [c[1].get("label") for c in children if c[1].get("type") != "separator"]
        self.assertEqual(labels, ["Whisper Dictate · Ready · gpu-laptop.local", "Start Dictation",
                                  "Translate into English", "Edit Selection by Voice", "Ask Assistant",
                                  "Copy Last Transcript", "Dictation History…", "Open Whisper ASR", "Settings…",
                                  "Quit Whisper Dictate"])
        start = next(c for c in children if c[1].get("label") == "Start Dictation")
        self.assertEqual(start[1]["shortcut"], [["Super", "Control", "d"]])
        self.assertEqual(start[1]["icon-name"], "audio-input-microphone-symbolic")
        header = children[0]
        self.assertFalse(header[1]["enabled"])
        group = self.menu("GetGroupProperties", GLib.Variant("(aias)", ([start[0]], ["label"])), "(a(ia{sv}))")[0]
        self.assertEqual(group, [(start[0], {"label": "Start Dictation"})])
        self.assertGreaterEqual(revision, 1)

    def test_click_reaches_the_app_and_disabled_rows_do_not(self):
        _rev, (_r, _p, children) = self.menu("GetLayout", GLib.Variant("(iias)", (0, -1, [])), "(u(ia{sv}av))")
        by_label = {c[1].get("label"): c[0] for c in children}
        for label in ("Settings…", "Whisper Dictate · Ready · gpu-laptop.local"):
            self.menu("Event", GLib.Variant("(isvu)", (by_label[label], "clicked", GLib.Variant("s", ""), 0)), "()")
        self.assertTrue(spin(lambda: self.clicked == ["settings"]))
        missing = self.menu("EventGroup", GLib.Variant("(a(isvu))", ([(999, "clicked", GLib.Variant("s", ""), 0)],)),
                            "(ai)")[0]
        self.assertEqual(missing, [999])

    def test_layout_updated_on_change(self):
        seen = []
        sub = self.bus.signal_subscribe(self.item.bus_name, "com.canonical.dbusmenu", "LayoutUpdated",
                                        tray_sni.MENU_PATH, None, Gio.DBusSignalFlags.NONE,
                                        lambda *a: seen.append(a[5].unpack()))
        spin(lambda: self.item.registered)
        self.item.set_menu(tray_model.menu_items("listening"))
        self.assertTrue(spin(lambda: seen))
        self.bus.signal_unsubscribe(sub)
        _rev, (_r, _p, children) = self.menu("GetLayout", GLib.Variant("(iias)", (0, -1, [])), "(u(ia{sv}av))")
        self.assertIn("Stop and Transcribe", [c[1].get("label") for c in children])


def start_keyring():
    """gnome-keyring-daemon on this private bus, its login collection unlocked with a throwaway password."""
    binary = shutil.which("gnome-keyring-daemon")
    if binary is None:
        return None
    os.environ.setdefault("XDG_DATA_HOME", os.path.join(os.environ["HOME"], ".local", "share"))
    proc = subprocess.run([binary, "--unlock", "--components=secrets", "--daemonize"],
                          input=b"throwaway-test-password\n", capture_output=True, timeout=10)
    for line in proc.stdout.decode().splitlines():
        if "=" in line:
            key, value = line.split("=", 1)
            os.environ[key] = value
    return proc.returncode == 0


@unittest.skipUnless(HAS_BUS, "no private session bus")
class KeyringOnBus(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ok = start_keyring()

    def test_round_trip_per_origin(self):
        if not self.ok:
            self.skipTest("gnome-keyring-daemon could not start")
        store = SecretStore()
        self.assertTrue(store.available)
        if not store.store("https://gpu-laptop.local:8443", "wak_test_one", "gpu-laptop.local"):
            self.skipTest(f"the test keyring refused the item ({store.last_error})")
        self.assertTrue(store.store("https://other.invalid", "wak_test_two"))
        self.assertEqual(store.lookup("https://gpu-laptop.local:8443"), "wak_test_one")
        self.assertEqual(store.lookup("https://other.invalid"), "wak_test_two")
        self.assertTrue(store.clear("https://gpu-laptop.local:8443"))
        self.assertIsNone(store.lookup("https://gpu-laptop.local:8443"))
        self.assertEqual(store.lookup("https://other.invalid"), "wak_test_two")


if __name__ == "__main__":
    unittest.main(verbosity=1)
