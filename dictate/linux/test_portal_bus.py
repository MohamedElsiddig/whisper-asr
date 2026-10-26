#!/usr/bin/env python3
"""Private-bus integration for `paste_portal` — the D-Bus contract, not the GUI.

    python3 -I dictate/linux/test_portal_bus.py

The file re-executes itself inside `dbus-run-session`, so it can never take over
`org.freedesktop.portal.Desktop` on the session bus you are using (passing the wrapper explicitly —
`dbus-run-session -- python3 -I …` — nests harmlessly and works the same).

Two things only the real bus can prove (plan §4):

* the **request path** arithmetic — the fake service builds
  `/org/freedesktop/portal/desktop/request/<sender without ':' and '.'→'_'>/<handle_token>` from
  the caller's own unique name, exactly as xdg-desktop-portal does, and the client only sees the
  Response if it subscribed to that same path;
* **subscribe-before-call** — the fake emits `Response` *before* it returns the request handle, so a
  client that subscribed after the call would lose it and time out.

The fake service owns `org.freedesktop.portal.Desktop` inside the throwaway bus and answers
CreateSession/SelectDevices/Start itself. It opens **no** KDE dialog and presses **no** keys: the
keysym calls are only recorded. The re-exec means an inherited `DBUS_SESSION_BUS_ADDRESS` (the owner's
live session) is never used.
"""
import io
import os
import select
import shutil
import subprocess
import sys
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import gi                                                              # noqa: E402

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib                                    # noqa: E402

import paste_portal as portal                                          # noqa: E402

HAS_BUS = bool(os.environ.get("DBUS_SESSION_BUS_ADDRESS"))
SERVICE = os.path.abspath(__file__)
READY = "READY"

NODE_XML = """
<node>
  <interface name="org.freedesktop.DBus.Properties">
    <method name="Get">
      <arg type="s" direction="in"/>
      <arg type="s" direction="in"/>
      <arg type="v" direction="out"/>
    </method>
  </interface>
  <interface name="org.freedesktop.portal.RemoteDesktop">
    <method name="CreateSession">
      <arg type="a{sv}" direction="in"/>
      <arg type="o" direction="out"/>
    </method>
    <method name="SelectDevices">
      <arg type="o" direction="in"/>
      <arg type="a{sv}" direction="in"/>
      <arg type="o" direction="out"/>
    </method>
    <method name="Start">
      <arg type="o" direction="in"/>
      <arg type="s" direction="in"/>
      <arg type="a{sv}" direction="in"/>
      <arg type="o" direction="out"/>
    </method>
    <method name="NotifyKeyboardKeysym">
      <arg type="o" direction="in"/>
      <arg type="a{sv}" direction="in"/>
      <arg type="i" direction="in"/>
      <arg type="u" direction="in"/>
    </method>
  </interface>
  <interface name="org.freedesktop.portal.Request">
    <method name="Close"/>
  </interface>
  <interface name="org.freedesktop.portal.Session">
    <method name="Close"/>
  </interface>
</node>
"""


# --------------------------------------------------------------------------- the fake service
def serve() -> int:
    """Child process: own the portal name on this private bus and answer from a script."""
    connection = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    node = Gio.DBusNodeInfo.new_for_xml(NODE_XML)
    registered = set()

    def say(text: str) -> None:
        print(text, flush=True)

    def ensure(path: str, interface_name: str) -> None:
        if (path, interface_name) in registered:
            return
        info = node.lookup_interface(interface_name)
        connection.register_object(path, info, handle, None, None)
        registered.add((path, interface_name))

    def handle(_connection, _sender, object_path, interface_name, method_name, parameters,
               invocation):
        params = parameters.unpack() if parameters is not None else ()
        caller = invocation.get_sender()
        say(f"CALL {interface_name}.{method_name} path={object_path} sender={caller}")
        if interface_name == portal.PROPERTIES_IFACE:
            values = {"version": 2, "AvailableDeviceTypes": 7}
            invocation.return_value(GLib.Variant("(v)", (GLib.Variant("u", values[params[1]]),)))
            return
        if method_name == "Close":
            say(f"CLOSE {object_path}")
            invocation.return_value(None)
            return
        if method_name == "NotifyKeyboardKeysym":
            # The fake declares the portal's own signature, so GDBus rejects a wrong one with
            # InvalidArgs — exactly what the real xdg-desktop-portal does (`i`, not `u`, keysym).
            say(f"KEYSYM-SIG {parameters.get_type_string()} "
                f"keysym={parameters.get_child_value(2).get_type_string()} "
                f"state={parameters.get_child_value(3).get_type_string()}")
            say(f"KEYSYM {params[2]} {params[3]}")
            invocation.return_value(None)
            return

        options = params[-1]
        request = portal.request_path(caller, options["handle_token"])
        ensure(request, portal.REQUEST_IFACE)
        say(f"REQPATH {request}")
        results = {}
        if method_name == "CreateSession":
            session = portal.session_path(caller, options["session_handle_token"])
            ensure(session, portal.SESSION_IFACE)
            results = {"session_handle": GLib.Variant("s", session)}
            say(f"SESSION {session}")
        elif method_name == "Start":
            if str(options["handle_token"]).startswith("silent"):
                say(f"NOSIGNAL {request}")
                invocation.return_value(GLib.Variant("(o)", (request,)))
                return
            results = {"devices": GLib.Variant("u", 7),
                       "restore_token": GLib.Variant("s", "fake-restore-token"),
                       "clipboard_enabled": GLib.Variant("b", False),
                       "streams": GLib.Variant("a(ua{sv})", [])}

        # Before the reply: a client that subscribed after the call would lose this Response.
        say(f"EMIT path={request} code=0")
        connection.emit_signal(None, request, portal.REQUEST_IFACE, "Response",
                               GLib.Variant("(ua{sv})", (0, results)))
        invocation.return_value(GLib.Variant("(o)", (request,)))

    ensure(portal.PORTAL_PATH, portal.PROPERTIES_IFACE)
    ensure(portal.PORTAL_PATH, portal.RD_IFACE)
    owned = connection.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus",
                                 "org.freedesktop.DBus", "RequestName",
                                 GLib.Variant("(su)", (portal.PORTAL_BUS, 4)),   # DO_NOT_QUEUE
                                 GLib.VariantType("(u)"), Gio.DBusCallFlags.NONE, 5000, None)
    if owned.unpack()[0] != 1:                                           # 1 = primary owner
        print(f"SERVICE could not own {portal.PORTAL_BUS}", flush=True)
        return 1
    say(READY)
    GLib.MainLoop().run()
    return 0


# --------------------------------------------------------------------------- the client side
class LineReader:
    """Reads the child's complete lines with a deadline, so a hang is a failure, not a wait."""

    def __init__(self, stream):
        self.stream = stream
        self.buffer = ""
        self.seen: list[str] = []

    def read(self, timeout: float = 10.0) -> str:
        deadline = time.monotonic() + timeout
        while "\n" not in self.buffer:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise AssertionError(f"the fake portal printed nothing for {timeout}s; "
                                     f"seen: {self.seen}")
            ready, _, _ = select.select([self.stream], [], [], remaining)
            if not ready:
                continue
            chunk = os.read(self.stream.fileno(), 4096)
            if not chunk:
                raise AssertionError(f"the fake portal exited; seen: {self.seen}")
            self.buffer += chunk.decode()
        line, _, self.buffer = self.buffer.partition("\n")
        return line

    def expect(self, predicate, timeout: float = 10.0) -> str:
        """The next line matching `predicate`, skipping (but remembering) the others."""
        deadline = time.monotonic() + timeout
        while True:
            remaining = max(0.01, deadline - time.monotonic())
            line = self.read(remaining)
            if predicate(line):
                return line
            self.seen.append(line)


@unittest.skipUnless(HAS_BUS, "no session bus inside the dbus-run-session wrapper")
class PortalBusTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.child = subprocess.Popen([sys.executable, "-I", SERVICE, "--serve"],
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        cls.lines = LineReader(cls.child.stdout)
        if cls.lines.read(20) != READY:
            cls.child.kill()
            raise AssertionError(f"the fake portal did not start: {cls.child.stderr.read()}")

    @classmethod
    def tearDownClass(cls):
        cls.child.terminate()
        try:
            cls.child.wait(timeout=5)
        except subprocess.TimeoutExpired:                                # pragma: no cover
            cls.child.kill()
        cls.child.stdout.close()
        cls.child.stderr.close()

    def setUp(self):
        self.connection = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        self.sender = self.connection.get_unique_name()

    def test_probe_open_chord_and_close_over_a_real_bus(self):
        found = portal.probe(self.connection)
        self.assertTrue(found.available, found.reason)
        self.assertEqual((found.version, found.devices), (2, 7))

        session_portal = portal.Portal(self.connection, out=io.StringIO(), start_timeout=5.0)
        opened = session_portal.open(token_base="happy")
        self.assertEqual(opened.error, "", opened)
        self.assertEqual(opened.response, 0)
        self.assertEqual(opened.devices, 7)
        self.assertEqual(opened.restore_token, "fake-restore-token")
        self.assertEqual(opened.session, portal.session_path(self.sender, "happy_session"))

        # The service built the request paths from our unique name and emitted before replying.
        start_path = portal.request_path(self.sender, "happy_start")
        consumed = []
        while True:
            line = self.lines.read(10)
            consumed.append(line)
            if line == f"EMIT path={start_path} code=0":
                break
        for step in ("create", "select", "start"):
            self.assertIn(f"REQPATH {portal.request_path(self.sender, f'happy_{step}')}",
                          consumed)
        self.assertIn(f"SESSION {opened.session}", consumed)

        self.assertEqual(portal.send_chord(self.connection, opened.session, "ctrl+v"), "")
        # The wire contract, asserted where the service received it: the keysym is a signed int
        # (`i`) and the state stays `u`. `(oa{sv}uu)` is InvalidArgs on the real portal — the chord
        # silently never goes out, which is exactly what the owner's first S0 run hit.
        wire = self.lines.expect(lambda text: text.startswith("KEYSYM-SIG "))
        self.assertEqual(wire, "KEYSYM-SIG (oa{sv}iu) keysym=i state=u")
        for keysym, state in portal.CHORDS["ctrl+v"]:
            self.lines.expect(lambda text, k=keysym, s=state: text == f"KEYSYM {k} {s}")

        session_portal.close()
        self.lines.expect(lambda text: text == f"CLOSE {opened.session}")

    def test_a_timeout_sends_request_close_over_the_bus(self):
        opened = portal.Portal(self.connection, out=io.StringIO(),
                               start_timeout=0.4).open(token_base="silent")
        self.assertEqual(opened.response, None)
        self.assertEqual(opened.error, "timeout")
        request = portal.request_path(self.sender, "silent_start")
        self.lines.expect(lambda text: text == f"CLOSE {request}", timeout=5)


if __name__ == "__main__":
    if "--serve" in sys.argv[1:]:
        raise SystemExit(serve())
    if "--inner" in sys.argv[1:]:
        unittest.main(verbosity=2, argv=[sys.argv[0]])     # `--inner` is ours, not unittest's
    else:
        # Own private bus: the owner's session bus is not a place to impersonate the portal.
        wrapper = shutil.which("dbus-run-session")
        if not wrapper:
            print("SKIP: dbus-run-session is not installed; the private-bus test needs it")
            raise SystemExit(0)
        raise SystemExit(subprocess.call([wrapper, "--", sys.executable, "-I", SERVICE,
                                          "--inner"]))
