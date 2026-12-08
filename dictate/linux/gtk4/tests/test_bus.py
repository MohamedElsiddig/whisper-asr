#!/usr/bin/env python3
"""Private-bus checks (the file re-executes itself in `dbus-run-session`, so it never touches a live session bus):

* the tray: our StatusNotifierItem registers with a fake `org.kde.StatusNotifierWatcher`, Plasma's view of the menu
  (`GetLayout`, `GetGroupProperties`) has the approved rows, a click (`Event … clicked`) reaches the app, a menu change
  emits `LayoutUpdated`, and no label carries a transcript (W5);
* the GlobalShortcuts portal (P8.2 part 2): a fake portal (version 2, timestamp 0, Register refused) — Register →
  CreateSession → BindShortcuts with each Request.Response subscribed first, Activated / Deactivated → press /
  release, ConfigureShortcuts, and a hold through the real controller with the old KDE entry firing too (one take);
* the keyring: a real Secret Service (gnome-keyring, unlocked with a throwaway password) round-trips the paired key
  through `SecretStore`, per origin.
"""
import os
import shutil
import subprocess
import sys
import threading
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

from dictate_gtk4 import conf, controller, shortcuts_portal, tray_model, tray_sni  # noqa: E402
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

    def test_call_detect_is_a_checkmark(self):
        """P5 S10 (#80-4): `Ask to Record Calls` carries dbusmenu toggle-type/-state, and a click reaches the app."""
        spin(lambda: self.item.registered)
        view = {"state": "idle", "detect": True, "pending": 0}
        self.item.set_menu(tray_model.menu_items(call=view))
        _rev, (_r, _p, children) = self.menu("GetLayout", GLib.Variant("(iias)", (0, -1, [])), "(u(ia{sv}av))")
        number, props, _c = next(c for c in children if c[1].get("label") == "Ask to Record Calls")
        self.assertEqual((props["toggle-type"], props["toggle-state"]), ("checkmark", 1))
        self.item.set_menu(tray_model.menu_items(call=dict(view, detect=False)))
        state = self.menu("GetProperty", GLib.Variant("(is)", (number, "toggle-state")), "(v)")[0]
        self.assertEqual(state, 0)
        self.menu("Event", GLib.Variant("(isvu)", (number, "clicked", GLib.Variant("s", ""), 0)), "()")
        self.assertTrue(spin(lambda: self.clicked == ["call_detect"]))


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


PORTAL_XML = """
<node>
  <interface name="org.freedesktop.portal.GlobalShortcuts">
    <method name="CreateSession"><arg type="a{sv}" direction="in"/><arg type="o" direction="out"/></method>
    <method name="BindShortcuts"><arg type="o" direction="in"/><arg type="a(sa{sv})" direction="in"/>
      <arg type="s" direction="in"/><arg type="a{sv}" direction="in"/><arg type="o" direction="out"/></method>
    <method name="ConfigureShortcuts"><arg type="o" direction="in"/><arg type="s" direction="in"/>
      <arg type="a{sv}" direction="in"/></method>
    <property name="version" type="u" access="read"/>
  </interface>
  <interface name="org.freedesktop.host.portal.Registry">
    <method name="Register"><arg type="s" direction="in"/><arg type="a{sv}" direction="in"/></method>
  </interface>
</node>
"""


@unittest.skipUnless(HAS_BUS, "no private session bus")
class ShortcutsPortalOnBus(unittest.TestCase):
    """A fake xdg-desktop-portal GlobalShortcuts (version 2, KDE's habits: timestamp 0, Register refused when the
    .desktop file is not installed) against the real PortalShortcuts and TakeController."""

    def setUp(self):
        self.calls = []
        self.bind_answer = "ok"
        self.session = "/org/freedesktop/portal/desktop/session/test/s1"
        node = Gio.DBusNodeInfo.new_for_xml(PORTAL_XML)

        def method(_c, sender, _p, iface, name, params, invocation):
            args = params.unpack()
            self.calls.append((name, args))
            if name == "Register":
                invocation.return_dbus_error("org.freedesktop.portal.Error.Failed", "App info not found")
                return
            if name == "ConfigureShortcuts":
                invocation.return_value(None)
                return
            if name == "BindShortcuts" and self.bind_answer == "refused":
                invocation.return_dbus_error("org.freedesktop.portal.Error.Failed", "no")
                return
            options = args[-1]
            path = shortcuts_portal.request_path(sender, options["handle_token"])
            invocation.return_value(GLib.Variant("(o)", (path,)))
            if name == "CreateSession":
                results = {"session_handle": GLib.Variant("s", self.session)}
            else:
                results = {"shortcuts": GLib.Variant("a(sa{sv})", [
                    (action, {"description": GLib.Variant("s", "x"), "trigger_description": GLib.Variant(
                        "s", "Ctrl+Alt+D" if action == "dictate" else "")}) for action, _o in args[1]])}
            code = 1 if name == "BindShortcuts" and self.bind_answer == "cancelled" else 0
            self.bus.emit_signal(sender, path, "org.freedesktop.portal.Request", "Response",
                                 GLib.Variant("(ua{sv})", (code, {} if code else results)))

        # The portal runs on its own thread and main context: the app makes blocking calls (version, Register,
        # ConfigureShortcuts) that a same-thread fake could never answer.
        ready = threading.Event()
        self.loop = None

        def serve():
            context = GLib.MainContext.new()
            context.push_thread_default()
            self.bus = Gio.DBusConnection.new_for_address_sync(
                Gio.dbus_address_get_for_bus_sync(Gio.BusType.SESSION, None),
                Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
                None, None)
            for iface in node.interfaces:
                self.bus.register_object(shortcuts_portal.PATH, iface, method, lambda *_a: GLib.Variant("u", 2),
                                         None)
            self.bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                               "RequestName", GLib.Variant("(su)", (shortcuts_portal.PORTAL, 4)), None,
                               Gio.DBusCallFlags.NONE, 2000, None)
            self.loop = GLib.MainLoop.new(context, False)
            ready.set()
            self.loop.run()
            self.bus.close_sync(None)

        self.thread = threading.Thread(target=serve, daemon=True)
        self.thread.start()
        ready.wait(5)
        self.client = Gio.DBusConnection.new_for_address_sync(
            Gio.dbus_address_get_for_bus_sync(Gio.BusType.SESSION, None),
            Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
        self.events = []
        self.logs = []
        self.owner = []
        self.portal = shortcuts_portal.PortalShortcuts(on_pressed=lambda a: self.events.append(("press", a)),
                                                       on_released=lambda a: self.events.append(("release", a)),
                                                       logger=self.logs.append, connection=self.client,
                                                       on_bound=lambda: self.owner.append("bound"),
                                                       on_lost=lambda: self.owner.append("lost"))

    def tearDown(self):
        self.portal.close()
        self.client.close_sync(None)
        self.loop.quit()
        self.thread.join(5)

    def emit(self, signal, action):
        self.bus.emit_signal(None, shortcuts_portal.PATH, shortcuts_portal.IFACE, signal,
                             GLib.Variant("(osta{sv})", (self.session, action, 0, {})))   # KDE: timestamp 0

    def bind(self):
        self.assertEqual(self.portal.version(), 2)
        self.assertTrue(self.portal.available())
        self.assertTrue(self.portal.bind({"dictate": "Meta+Ctrl+D", "edit": "Meta+Ctrl+E"}))
        self.assertTrue(spin(lambda: self.portal.triggers), self.logs)

    def test_register_create_bind_then_press_and_release(self):
        self.bind()
        names = [name for name, _a in self.calls]
        self.assertEqual(names, ["Register", "CreateSession", "BindShortcuts"])   # Register first
        self.assertEqual(self.calls[0][1][0], "whisper-dictate-gtk4")
        self.assertTrue(any("App info not found" in line for line in self.logs))  # logged, then carried on
        bound = dict(self.calls[2][1][1])
        self.assertEqual(sorted(bound), ["assistant", "dictate", "edit", "translate"])
        self.assertEqual(bound["dictate"]["preferred_trigger"], "LOGO+CTRL+d")
        self.assertEqual(self.portal.session, self.session)
        self.assertEqual(self.portal.triggers["dictate"], "Ctrl+Alt+D")
        self.emit("Activated", "dictate")
        self.emit("Deactivated", "dictate")
        self.assertTrue(spin(lambda: len(self.events) == 2))
        self.assertEqual(self.events, [("press", "dictate"), ("release", "dictate")])

    def test_cancel_or_refusal_never_takes_the_chords(self):
        """W1: a cancelled or refused BindShortcuts leaves the chords to evdev + the KDE entries (on_bound not called)."""
        for answer in ("cancelled", "refused"):
            self.bind_answer = answer
            self.portal.session = ""
            self.calls.clear()
            self.assertTrue(self.portal.bind({"dictate": "Meta+Ctrl+D"}))
            self.assertTrue(spin(lambda: any(n == "BindShortcuts" for n, _a in self.calls)))
            spin(lambda: False, 0.3)
            self.assertFalse(self.portal.bound, answer)
            self.assertEqual(self.owner, [], answer)

    def test_session_closed_hands_the_chords_back(self):
        self.bind()
        self.assertEqual(self.owner, ["bound"])
        self.bus.emit_signal(None, self.session, "org.freedesktop.portal.Session", "Closed",
                             GLib.Variant("(a{sv})", ({},)))
        self.assertTrue(spin(lambda: self.owner == ["bound", "lost"]), self.owner)
        self.assertFalse(self.portal.bound)

    def test_configure_shortcuts(self):
        self.assertFalse(self.portal.configure())                       # no session yet
        self.bind()
        self.assertTrue(self.portal.configure())
        self.assertEqual(self.calls[-1], ("ConfigureShortcuts", (self.session, "", {})))

    def test_hold_through_the_controller(self):
        """The real TakeController on the portal: hold 0.4 s of wall clock (timestamp 0) → one take, stopped."""
        from test_controller import FakeEngine, Scheduler        # the same fakes as the controller suite
        from test_pure import FakeSecret

        engines = []
        ctl = controller.TakeController(conf.Credentials(SecretStore(FakeSecret()), self.conf_path()),
                                        scheduler=Scheduler(), notify=lambda *a, **k: None, log=lambda *a, **k: None,
                                        engine_factory=lambda c, m: engines.append(FakeEngine(c, m)) or engines[-1],
                                        spawn=lambda fn, name: fn())
        ctl.load_config()
        ctl.shortcut_state = {"mode": "hold"}
        self.portal.on_pressed, self.portal.on_released = ctl.portal_pressed, ctl.portal_released
        self.bind()
        self.emit("Activated", "dictate")
        self.assertTrue(spin(lambda: ctl.state == "listening"))
        ctl.dispatch("toggle")                                          # the old KDE entry on the same chord
        self.assertEqual((ctl.state, len(engines)), ("listening", 1))   # one take per press
        spin(lambda: False, 0.4)
        self.emit("Deactivated", "dictate")
        self.assertTrue(spin(lambda: engines[0].finished))
        self.assertEqual(len(engines), 1)

    @staticmethod
    def conf_path():
        import tempfile
        import dictate_core as core
        path = os.path.join(tempfile.mkdtemp(prefix="wd4-bus-"), "dictate.conf")
        core.Config(app_url="http://127.0.0.1:9000", password="").save(path)
        return path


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
