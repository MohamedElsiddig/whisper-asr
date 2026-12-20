"""KDE Wayland paste through the Remote Desktop portal — the app's paste backend.

`docs/plans/KDE-WAYLAND-PASTE-PLAN.md` §1.3 (the D-Bus contract), §2 (the S0 spike) and §3 (S1–S4) are the
spec for this file.

Three rules this module is built on:

* **Gio/GLib only.** No GTK import and no third-party package: `whisper-dictate` imports this lazily,
  and `dictate_core` / `dictate.sh` never import it at all.
* **The spike stays owner-run only.** `selftest()` opens a real KDE consent dialog and presses keys
  into the owner's session. An agent must never run `whisper-dictate --portal-test`; the owner runs it
  (§2). `selftest()` therefore refuses to start unless stdin is a TTY and the operator types `yes`.
  `PortalPaste.open()` (the app's own path) does open a real dialog too, but only from the app the
  owner started, at app start or from Settings → Allow now — never from a test: the tests inject a
  fake connection and `dictate_core.sandbox()` drops the session bus.
* **Only the chord is synthesized, never the transcript.** `PortalPaste.chord()` presses Ctrl+V or
  Shift+Insert; the transcript itself goes on the clipboard, so Arabic survives.

Threading: every call here blocks (the chord budget is 5 s, the consent dialog longer), so the app runs
them on one `PortalWorker` thread and the GTK loop never waits on the portal. The bus connection is
Gio's shared session connection, so the portal's `Response`/`Closed` signals are dispatched by whichever
main loop iterates that context — in the app, the GTK loop — and the worker's own wait loop drains it
too; both callbacks only set a field and quit the worker's loop, so either thread may run them. Results
come back to the GTK loop through `GLib.idle_add`.

The paste step is two-stage on purpose: the marker goes on the clipboard **first**, then Enter only
*starts* a countdown — so the owner can refocus the target window while the countdown runs and the chord
lands there, not in the terminal that received the Enter. `PASTE_DELAY_SEC` (default 5) tunes it and `0`
sends at once.

The spike ends with exactly one `S0 RESULT PASS|FAIL` block (`grant-keyboard`, `restore`, `paste`) and
exits 0 only for `PASS`, so the owner's run is readable from the output alone.
"""
from __future__ import annotations

import dataclasses
import io
import json
import os
import queue
import re
import stat
import subprocess
import sys
import tempfile
import threading
import time

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib                                  # noqa: E402

try:
    import dictate_core as core
except ImportError:                                                  # a bare checkout, not installed
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import dictate_core as core

# --------------------------------------------------------------------------- D-Bus contract (§1.3)
PORTAL_BUS = "org.freedesktop.portal.Desktop"
# xdg-desktop-portal-kde's own name. Owning it identifies a KDE session without going near the
# frontend portal (which GNOME owns too) and without starting anything.
KDE_BACKEND_BUS = "org.freedesktop.impl.portal.desktop.kde"
PORTAL_PATH = "/org/freedesktop/portal/desktop"
RD_IFACE = "org.freedesktop.portal.RemoteDesktop"
REQUEST_IFACE = "org.freedesktop.portal.Request"
SESSION_IFACE = "org.freedesktop.portal.Session"
PROPERTIES_IFACE = "org.freedesktop.DBus.Properties"
DBUS_IFACE = "org.freedesktop.DBus"

# The portal's own signatures (§1.3), spelled out so a wrong one is a diff, not a silent refusal.
KEY_SYMBOL_SIGNATURE = "(oa{sv}iu)"   # session, options, keysym (signed i!), state (u)
GDBUS_ERROR_PREFIX = "GDBus.Error:"    # how a remote error's name reaches us in `exc.message`

DEVICE_KEYBOARD = 1
PERSIST_MODE_PERSISTENT = 2                 # D1: consent once ever, remembered by the portal
RESPONSE_OK, RESPONSE_CANCELLED, RESPONSE_OTHER = 0, 1, 2
KEY_PRESS, KEY_RELEASE = 1, 0

NO_AUTO_START = Gio.DBusCallFlags.NO_AUTO_START   # a probe must never start a portal service

KEY_CTRL_L, KEY_SHIFT_L, KEY_V, KEY_INSERT = 0xFFE3, 0xFFE1, 0x76, 0xFF63
CHORDS = {
    "ctrl+v": ((KEY_CTRL_L, KEY_PRESS), (KEY_V, KEY_PRESS),
               (KEY_V, KEY_RELEASE), (KEY_CTRL_L, KEY_RELEASE)),
    "shift+insert": ((KEY_SHIFT_L, KEY_PRESS), (KEY_INSERT, KEY_PRESS),
                     (KEY_INSERT, KEY_RELEASE), (KEY_SHIFT_L, KEY_RELEASE)),
}

TOKEN_BASE = "whisper_dictate_s0"
TOKEN_NAME = "portal-token"
TOKEN_VERSION = 2

CREATE_TIMEOUT_SEC = 5.0
CHORD_TIMEOUT_MS = 5000
START_TIMEOUT_SEC = 120.0
RESTORE_FAST_SEC = 5.0
CHORD_GAP_SEC = 0.015

PASTE_DELAY_SEC = 5                 # countdown between Enter and the first chord: time to refocus
PASTE_DELAY_MAX_SEC = 60

# A consent dialog hands the focus back when it closes, so the first chord after one waits for the
# compositor to give the target field its focus again (see `PortalPaste.settle_delay`). A normal take
# needs no delay at all: the owner is already in the field when the take ends.
PASTE_SETTLE_SEC = 0.6
PASTE_SETTLE_WINDOW_SEC = 10.0

# The states the app and Settings show. `open()` and `chord()` only ever return one of these.
STATUS_OFF = "off"                   # PASTE_PORTAL=off, or the grant was revoked in Settings
STATUS_UNAVAILABLE = "unavailable"   # no portal / version < 2 / no keyboard bit / no session bus
STATUS_UNKNOWN = "unknown"           # never tried (X11, or the app just started)
STATUS_WAITING = "waiting"           # the consent dialog is open
STATUS_READY = "ready"               # a keyboard-only session is open, the chord can be pressed
STATUS_DENIED = "denied"             # the dialog was refused (Deny and Esc look the same on the wire)
STATUS_TIMEOUT = "timeout"           # the dialog was never answered
STATUS_LOST = "lost"                 # the session we held is gone
STATUS_CANCELLED = "cancelled"       # we abandoned our own dialog (quit / revoke)
STATUSES = (STATUS_OFF, STATUS_UNAVAILABLE, STATUS_UNKNOWN, STATUS_WAITING, STATUS_READY,
            STATUS_DENIED, STATUS_TIMEOUT, STATUS_LOST, STATUS_CANCELLED)

# How a failed `NotifyKeyboardKeysym` is read back: a refusal is the portal saying no, a timeout is the
# bus not answering, and everything else ("no such object", `InvalidArgs`, a closed session) means the
# session we held is gone — never a reason to keep retrying.
CHORD_DENIED_HINTS = ("denied", "notallowed", "not allowed", "permission")
CHORD_TIMEOUT_HINTS = ("timeout", "timed out", "noreply", "no reply")


class PortalError(RuntimeError):
    """A portal call that did not answer; the message is safe to print (never a token)."""


# --------------------------------------------------------------------------- pure helpers
def request_path(sender: str, handle_token: str) -> str:
    """The request path the portal builds for us: receiver's unique name, `:` dropped, `.` → `_`.

    `:1.42` + `whisper_dictate_s0_create` →
    `/org/freedesktop/portal/desktop/request/1_42/whisper_dictate_s0_create`.
    """
    name = str(sender or "")
    if name.startswith(":"):
        name = name[1:]
    return f"{PORTAL_PATH}/request/{name.replace('.', '_')}/{handle_token}"


def session_path(sender: str, session_token: str) -> str:
    """The session handle CreateSession's `session_handle_token` deterministically produces."""
    name = str(sender or "")
    if name.startswith(":"):
        name = name[1:]
    return f"{PORTAL_PATH}/session/{name.replace('.', '_')}/{session_token}"


def marker_text(now: str | None = None) -> str:
    """The paste marker: a timestamp, never part of a transcript (the spike pastes no speech)."""
    stamp = now or time.strftime("%Y-%m-%d %H:%M:%S")
    return f"WHISPER-DICTATE PORTAL TEST {stamp}"


def environment_lines(environ: dict | None = None) -> list[str]:
    """The session the owner is testing on. The bus address itself is never printed."""
    env = os.environ if environ is None else environ
    if env.get("WAYLAND_DISPLAY"):
        session = "wayland"
    elif env.get("DISPLAY"):
        session = "x11"
    else:
        session = "none"
    return [
        f"session={session}",
        f"desktop={env.get('XDG_CURRENT_DESKTOP') or '-'}",
        # A launcher (the host helper's `systemd-run`) can drop `XDG_CURRENT_DESKTOP` and keep one of
        # these, so they are the other two names the KDE check reads.
        f"session_desktop={env.get('XDG_SESSION_DESKTOP') or '-'}",
        f"desktop_session={env.get('DESKTOP_SESSION') or '-'}",
        f"wayland_display={env.get('WAYLAND_DISPLAY') or '-'}",
        f"display={env.get('DISPLAY') or '-'}",
        f"session_bus={'present' if env.get('DBUS_SESSION_BUS_ADDRESS') else 'missing'}",
    ]


def permission_store_path(environ: dict | None = None) -> str:
    """Where xdg-desktop-portal keeps the grants, per §1.3 (`~/.config/xdg-desktop-portal/…`)."""
    env = os.environ if environ is None else environ
    base = env.get("XDG_CONFIG_HOME") or os.path.join(
        env.get("HOME") or os.path.expanduser("~"), ".config")
    return os.path.join(base, "xdg-desktop-portal", "remote-desktop")


def response_name(code) -> str:
    return {RESPONSE_OK: "ok", RESPONSE_CANCELLED: "cancelled",
            RESPONSE_OTHER: "other-error", None: "none"}.get(code, "unknown")


def error_name(exc) -> str:
    """The D-Bus error name a remote call answered with (`org.freedesktop.DBus.Error.…`), or "".

    PyGObject formats a remote error as `GDBus.Error:<name>: <message>`; a purely local error has no
    name at all, and that difference is what tells the owner "the portal refused this" from
    "this process broke".
    """
    text = str(getattr(exc, "message", "") or str(exc)).strip()
    if not text.startswith(GDBUS_ERROR_PREFIX):
        return ""
    return text[len(GDBUS_ERROR_PREFIX):].split(":", 1)[0].strip()


def describe_error(exc) -> str:
    """`<d-bus error name>: <message>` — never a bare "failed", so a refusal is unambiguous."""
    text = str(getattr(exc, "message", "") or str(exc)).strip()
    name = error_name(exc)
    if not name:
        return text
    detail = text[len(GDBUS_ERROR_PREFIX) + len(name):].lstrip(": ").strip()
    return f"{name}: {detail}" if detail else name


def paste_delay(environ: dict | None = None, default: int = PASTE_DELAY_SEC) -> int:
    """Seconds between Enter and the first chord: `PASTE_DELAY_SEC`, clamped to `0..60`.

    `0` is allowed (the test hook, and a deliberate no-countdown run); a missing or unreadable value
    falls back to the default, never to something wild.
    """
    env = os.environ if environ is None else environ
    raw = str(env.get("PASTE_DELAY_SEC", "") or "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        core.log(f"PASTE_DELAY_SEC={raw!r} is not a whole number; using {default}")
        return default
    return max(0, min(PASTE_DELAY_MAX_SEC, value))


def countdown(say, seconds: int, sleep=time.sleep) -> None:
    """Print one tick per second, each flushed, so the owner can refocus before the chord goes out.

    The first tick carries the instruction; the rest are bare numbers. `seconds=0` prints nothing,
    which is the test hook and the "paste at once" run.
    """
    for remaining in range(int(seconds), 0, -1):
        if remaining == int(seconds):
            say(f"PASTE  Focus the target text field now — pasting in {remaining}…")
        else:
            say(f"PASTE  {remaining}…")
        sleep(1)


# --------------------------------------------------------------------------- probe
@dataclasses.dataclass
class Probe:
    """The three gates of §1.3: owned name, `version >= 2`, and the keyboard device bit."""

    available: bool
    version: int = 0
    devices: int = 0
    reason: str = ""

    @property
    def keyboard(self) -> bool:
        return bool(self.devices & DEVICE_KEYBOARD)

    def describe(self) -> str:
        text = (f"PROBE available={str(self.available).lower()} version={self.version} "
                f"devices={self.devices} keyboard={str(self.keyboard).lower()}")
        return f"{text} ({self.reason})" if self.reason else text


def session_bus():
    """The session bus, or `PortalError`. Refuses to autolaunch a bus nobody started."""
    if not os.environ.get("DBUS_SESSION_BUS_ADDRESS"):
        raise PortalError("no session bus (DBUS_SESSION_BUS_ADDRESS is not set)")
    try:
        return Gio.bus_get_sync(Gio.BusType.SESSION, None)
    except GLib.Error as exc:
        raise PortalError(f"no session bus: {exc.message}") from exc


def kde_backend_running(connect=None, timeout_ms: int = 1000) -> bool:
    """Read-only: is xdg-desktop-portal-kde owned on the session bus? Never a call to the portal.

    `NameHasOwner` with `NO_AUTO_START` only asks the bus's name table, so this can neither launch a
    service nor raise a consent dialog — safe at app start. A missing bus or a failed call is `False`,
    never an exception: the caller only uses this to name a desktop that exports no name.
    """
    if not os.environ.get("DBUS_SESSION_BUS_ADDRESS"):
        return False
    try:
        connection = (connect or session_bus)()
    except PortalError:
        return False
    try:
        reply = connection.call_sync(DBUS_IFACE, "/org/freedesktop/DBus", DBUS_IFACE, "NameHasOwner",
                                     GLib.Variant("(s)", (KDE_BACKEND_BUS,)),
                                     GLib.VariantType("(b)"), NO_AUTO_START, timeout_ms, None)
        return bool(reply.unpack()[0])
    except (GLib.Error, TypeError, ValueError):
        return False


def _get_property(connection, name: str, timeout_ms: int = int(CREATE_TIMEOUT_SEC * 1000)) -> int:
    try:
        reply = connection.call_sync(PORTAL_BUS, PORTAL_PATH, PROPERTIES_IFACE, "Get",
                                     GLib.Variant("(ss)", (RD_IFACE, name)),
                                     GLib.VariantType("(v)"), NO_AUTO_START, timeout_ms, None)
    except GLib.Error as exc:
        raise PortalError(f"{name}: {exc.message}") from exc
    return int(reply.unpack()[0])


def probe(connection, timeout_ms: int = int(CREATE_TIMEOUT_SEC * 1000)) -> Probe:
    """NameHasOwner + Properties.Get, with `NO_AUTO_START`: evidence, never a side effect."""
    try:
        owned = connection.call_sync(DBUS_IFACE, "/org/freedesktop/DBus", DBUS_IFACE, "NameHasOwner",
                                     GLib.Variant("(s)", (PORTAL_BUS,)), GLib.VariantType("(b)"),
                                     NO_AUTO_START, timeout_ms, None)
    except GLib.Error as exc:
        return Probe(available=False, reason=f"NameHasOwner failed: {exc.message}")
    if not owned.unpack()[0]:
        return Probe(available=False,
                     reason=f"{PORTAL_BUS} is not running (NO_AUTO_START; start xdg-desktop-portal-kde)")
    try:
        version = _get_property(connection, "version", timeout_ms)
        devices = _get_property(connection, "AvailableDeviceTypes", timeout_ms)
    except PortalError as exc:
        return Probe(available=False, reason=str(exc))
    if version < 2:
        return Probe(available=False, version=version, devices=devices,
                     reason=f"portal version {version} < 2 (no persist_mode/restore_token)")
    if not devices & DEVICE_KEYBOARD:
        return Probe(available=False, version=version, devices=devices,
                     reason=f"AvailableDeviceTypes={devices} has no keyboard bit")
    return Probe(available=True, version=version, devices=devices)


# --------------------------------------------------------------------------- restore token
def token_path() -> str:
    return os.path.join(core.state_dir(), TOKEN_NAME)


def _token_log(message: str, stream=None) -> None:
    core.log(f"portal token: {message}")
    if stream is not None:
        print(f"TOKEN {message}", file=stream, flush=True)


def read_token(stream=None) -> dict | None:
    """The stored grant, or None. A wrong mode is repaired (0600) and bad JSON ignored — never raised."""
    path = token_path()
    try:
        mode = stat.S_IMODE(os.stat(path).st_mode)
    except OSError:
        return None
    if mode != 0o600:
        _token_log(f"mode {oct(mode)} is too open; rewriting 0600", stream)
        try:
            os.chmod(path, 0o600)
        except OSError as exc:
            _token_log(f"could not chmod 0600 ({exc.strerror})", stream)
            return None
    try:
        with open(path, encoding="utf-8") as handle:
            payload = json.load(handle)
    except (OSError, ValueError) as exc:
        _token_log(f"unreadable, ignoring it ({exc.__class__.__name__})", stream)
        return None
    if not isinstance(payload, dict) or not isinstance(payload.get("restore_token"), str) \
            or not payload["restore_token"]:
        _token_log("no restore_token in it, ignoring it", stream)
        return None
    return payload


def write_token(restore_token: str, *, version: int = TOKEN_VERSION,
                persist_mode: int = PERSIST_MODE_PERSISTENT, stream=None) -> bool:
    """Atomic 0600 write of `{version, restore_token, persist_mode, saved_at}`; never raises."""
    if not restore_token:
        return False
    payload = {"version": int(version), "restore_token": str(restore_token),
               "persist_mode": int(persist_mode),
               "saved_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    directory = core.state_dir()
    temporary = ""
    try:
        os.makedirs(directory, mode=0o700, exist_ok=True)
        handle_fd, temporary = tempfile.mkstemp(prefix=".portal-token.", dir=directory)
        os.fchmod(handle_fd, 0o600)
        with os.fdopen(handle_fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, token_path())
    except OSError as exc:
        _token_log(f"could not be saved ({exc.strerror or exc.__class__.__name__})", stream)
        if temporary:
            try:
                os.unlink(temporary)
            except OSError:
                pass
        return False
    return True


def delete_token(stream=None) -> bool:
    """Remove the stored grant (D8: the uninstaller does this and keeps the config). Never raises."""
    try:
        os.unlink(token_path())
    except FileNotFoundError:
        return False
    except OSError as exc:
        _token_log(f"could not be deleted ({exc.strerror or exc.__class__.__name__})", stream)
        return False
    return True


# --------------------------------------------------------------------------- one portal session
@dataclasses.dataclass
class Reply:
    response: int | None = None          # None: the call or the wait failed
    results: dict = dataclasses.field(default_factory=dict)
    seconds: float = 0.0
    request: str = ""
    error: str = ""


@dataclasses.dataclass
class Opened:
    session: str = ""
    response: int | None = None
    devices: int = 0
    restore_token: str = ""
    clipboard_enabled: bool = False
    streams: int = 0
    seconds: float = 0.0
    error: str = ""

    @property
    def keyboard(self) -> bool:
        return bool(self.devices & DEVICE_KEYBOARD)


class _ResponseWaiter:
    """Collects the `Response` signal for one request and waits for it with a bounded main loop."""

    def __init__(self):
        self.response = None
        self.results: dict = {}
        self.timed_out = False
        self._loop = None

    def callback(self, _connection, _sender, _path, _interface, _signal, parameters) -> None:
        try:
            code, results = parameters.unpack()
        except (TypeError, ValueError):                 # a malformed Response is still a response
            code, results = RESPONSE_OTHER, {}
        self.response = int(code)
        self.results = dict(results or {})
        if self._loop is not None and self._loop.is_running():
            self._loop.quit()

    def _on_timeout(self):
        self.timed_out = True
        if self._loop is not None and self._loop.is_running():
            self._loop.quit()
        return GLib.SOURCE_REMOVE

    def wait(self, timeout_sec: float) -> bool:
        if self.response is not None:                   # already delivered (a fake may answer at once)
            return True
        loop = GLib.MainLoop()
        self._loop = loop
        source = GLib.timeout_add(max(1, int(timeout_sec * 1000)), self._on_timeout)
        try:
            loop.run()
        finally:
            self._loop = None
            if not self.timed_out:
                GLib.source_remove(source)
        return self.response is not None


class Portal:
    """The blocking calls S0 needs: a probe, one session, chords, a close. No GTK, no threads."""

    def __init__(self, connection, *, out=None, start_timeout: float = START_TIMEOUT_SEC):
        self.connection = connection
        self.out = out if out is not None else sys.stdout
        self.start_timeout = start_timeout
        self.session = ""

    # -- plumbing -------------------------------------------------------------------------
    def say(self, text: str) -> None:
        print(text, file=self.out, flush=True)

    def call(self, interface: str, method: str, parameters, reply_type,
             timeout_ms: int = int(CREATE_TIMEOUT_SEC * 1000), path: str = PORTAL_PATH):
        try:
            return self.connection.call_sync(PORTAL_BUS, path, interface, method, parameters,
                                             reply_type, NO_AUTO_START, timeout_ms, None)
        except GLib.Error as exc:
            raise PortalError(f"{method} -> {describe_error(exc)}") from exc

    def subscribe(self, path: str, waiter: _ResponseWaiter) -> int:
        return self.connection.signal_subscribe(PORTAL_BUS, REQUEST_IFACE, "Response", path, None,
                                                Gio.DBusSignalFlags.NONE, waiter.callback)

    def unsubscribe(self, subscription: int) -> None:
        try:
            self.connection.signal_unsubscribe(subscription)
        except Exception:                                  # noqa: BLE001 — a fake may not implement it
            pass

    def request(self, method: str, parameters, handle_token: str, *, reply_type,
                timeout_sec: float, waiting: str | None = None,
                timeout_ms: int = int(CREATE_TIMEOUT_SEC * 1000)) -> Reply:
        """Subscribe to the guessed path, call, re-subscribe if it differs, wait for Response."""
        guess = request_path(self.connection.get_unique_name(), handle_token)
        waiter = _ResponseWaiter()
        subscription = self.subscribe(guess, waiter)
        try:
            try:
                reply = self.call(RD_IFACE, method, parameters, reply_type, timeout_ms)
            except PortalError as exc:
                return Reply(error=str(exc))
            path = str(reply.unpack()[0])
            if path != guess:                        # the portal owns the path; follow its answer
                self.unsubscribe(subscription)
                subscription = self.subscribe(path, waiter)
            if waiting:
                self.say(waiting)
            started = time.monotonic()
            if not waiter.wait(timeout_sec):
                self.close_request(path)
                return Reply(request=path, seconds=time.monotonic() - started, error="timeout")
            return Reply(response=waiter.response, results=waiter.results, request=path,
                         seconds=time.monotonic() - started)
        finally:
            self.unsubscribe(subscription)

    def close_request(self, path: str) -> None:
        """`Request.Close()` on timeout: abandon the dialog instead of leaving it up."""
        try:
            self.call(REQUEST_IFACE, "Close", GLib.Variant("()", ()), GLib.VariantType("()"),
                      path=path)
        except PortalError:
            pass

    # -- session --------------------------------------------------------------------------
    def open(self, restore_token: str = "", *, token_base: str = TOKEN_BASE,
             start_timeout: float | None = None) -> Opened:
        """CreateSession → SelectDevices (keyboard only, persist, token if any) → Start (dialog)."""
        timeout = self.start_timeout if start_timeout is None else start_timeout
        created = self.request(
            "CreateSession",
            GLib.Variant("(a{sv})", ({
                "handle_token": GLib.Variant("s", f"{token_base}_create"),
                "session_handle_token": GLib.Variant("s", f"{token_base}_session"),
            },)),
            f"{token_base}_create", reply_type=GLib.VariantType("(o)"),
            timeout_sec=CREATE_TIMEOUT_SEC)
        if created.response != RESPONSE_OK:
            return Opened(response=created.response,
                          error=created.error or f"CreateSession response={created.response}")
        self.session = str(created.results.get("session_handle")
                           or session_path(self.connection.get_unique_name(),
                                           f"{token_base}_session"))
        self.say(f"CREATE session={self.session}")

        options = {
            "handle_token": GLib.Variant("s", f"{token_base}_select"),
            "types": GLib.Variant("u", DEVICE_KEYBOARD),        # keyboard only: no pointer, no screen
            "persist_mode": GLib.Variant("u", PERSIST_MODE_PERSISTENT),
        }
        if restore_token:
            options["restore_token"] = GLib.Variant("s", restore_token)
        selected = self.request("SelectDevices", GLib.Variant("(oa{sv})", (self.session, options)),
                                f"{token_base}_select", reply_type=GLib.VariantType("(o)"),
                                timeout_sec=CREATE_TIMEOUT_SEC)
        self.say("SELECT types=1(keys) persist_mode=2 "
                 f"restore_token={'yes' if restore_token else 'no'}")
        if selected.response != RESPONSE_OK:
            return Opened(session=self.session, response=selected.response,
                          error=selected.error or f"SelectDevices response={selected.response}")

        started = self.request(
            "Start",
            GLib.Variant("(osa{sv})", (self.session, "",
                                       {"handle_token": GLib.Variant("s", f"{token_base}_start")})),
            f"{token_base}_start", reply_type=GLib.VariantType("(o)"),
            timeout_sec=timeout, waiting="START waiting…")
        if started.response != RESPONSE_OK:
            return Opened(session=self.session, response=started.response, seconds=started.seconds,
                          error=started.error or f"Start response={started.response} "
                                                 f"({response_name(started.response)})")
        results = started.results
        return Opened(session=self.session, response=started.response,
                      devices=int(results.get("devices") or 0),
                      restore_token=str(results.get("restore_token") or ""),
                      clipboard_enabled=bool(results.get("clipboard_enabled", False)),
                      streams=len(results.get("streams") or []),
                      seconds=started.seconds)

    def close(self) -> None:
        """`Session.Close()`: release the grant this run held open."""
        if not self.session:
            return
        try:
            self.call(SESSION_IFACE, "Close", GLib.Variant("()", ()), GLib.VariantType("()"),
                      path=self.session)
            self.say("SESSION closed")
        except PortalError as exc:
            self.say(f"SESSION close failed ({exc})")
        finally:
            self.session = ""


# --------------------------------------------------------------------------- chords
def send_chord(connection, session: str, pattern: str, *, gap: float = CHORD_GAP_SEC,
               timeout_ms: int = CHORD_TIMEOUT_MS, sleep=time.sleep) -> str:
    """Send one chord (4 keysyms, `gap` between them). Returns "" on success, else the error.

    A modifier is always released, even when a call fails halfway, so a failure can never leave
    Control or Shift held down.
    """
    steps = CHORDS[pattern]
    pressed: list[int] = []
    error = ""
    try:
        for index, (keysym, state) in enumerate(steps):
            if state == KEY_PRESS:
                pressed.append(keysym)
            elif keysym in pressed:
                pressed.remove(keysym)
            _notify_keysym(connection, session, keysym, state, timeout_ms)
            if index < len(steps) - 1:
                sleep(gap)
    except (GLib.Error, PortalError) as exc:
        error = str(exc)
    finally:
        for keysym in reversed(pressed):
            try:
                _notify_keysym(connection, session, keysym, KEY_RELEASE, timeout_ms)
            except (GLib.Error, PortalError) as exc:
                error = error or str(exc)
    return error


def _notify_keysym(connection, session: str, keysym: int, state: int, timeout_ms: int) -> None:
    """One keysym down/up. The wire signature is the portal's, not ours:

    `NotifyKeyboardKeysym(o session_handle, a{sv} options, i keysym, u state)` — the keysym is a
    **signed** int. `u` there is not merely a type nit: the portal answers
    `org.freedesktop.DBus.Error.InvalidArgs` and the chord silently never goes out (the owner's
    first S0 run). `NotifyKeyboardKeycode` has the same shape.
    """
    try:
        connection.call_sync(PORTAL_BUS, PORTAL_PATH, RD_IFACE, "NotifyKeyboardKeysym",
                             GLib.Variant(KEY_SYMBOL_SIGNATURE, (session, {}, keysym, state)),
                             GLib.VariantType("()"), NO_AUTO_START, timeout_ms, None)
    except GLib.Error as exc:
        raise PortalError(f"NotifyKeyboardKeysym -> {describe_error(exc)}") from exc


def classify_chord_error(text: str) -> str:
    """Read a failed chord back: `denied` (refused), `lost` (session gone) or `timeout`.

    The portal's refusals are named on the wire, and the session ones say so ("no such object").
    Anything unrecognised counts as `lost`, so the caller falls back to the clipboard instead of
    looping: a paste that cannot be proven must never lose the take.
    """
    lowered = str(text or "").lower()
    if any(hint in lowered for hint in CHORD_DENIED_HINTS):
        return STATUS_DENIED
    if any(hint in lowered for hint in CHORD_TIMEOUT_HINTS):
        return STATUS_TIMEOUT
    return STATUS_LOST


def chord_pattern(name: str) -> str:
    """`ctrl+v` / `shift+insert`, otherwise `ctrl+v` with a log line (never a bad config error)."""
    text = str(name or "").strip().lower().replace(" ", "")
    if text in CHORDS:
        return text
    core.log(f"PASTE_CHORD {name!r} is not a paste chord; using ctrl+v")
    return "ctrl+v"


# --------------------------------------------------------------------------- the app's client (S1)
class PortalPaste:
    """One portal session for the app: probe, open, chord, close, revoke — synchronous, no GTK.

    Every method blocks, so the app calls them from its `PortalWorker` thread and never from the GTK
    main loop. `open()` is the **only** place `Start()` is called outside the S0 spike, and the app
    calls it at app start or from Settings → Allow now, never during a take (D6).

    `status` is the one word the app and Settings show; `detail` is a short, safe sentence (never the
    transcript, never the token).
    """

    def __init__(self, connection=None, *, connect=None, clock=time.monotonic, logger=core.log,
                 start_timeout: float = START_TIMEOUT_SEC, token_base: str = TOKEN_BASE):
        self._connection = connection
        self._connect = connect or session_bus
        self.clock = clock
        self.log = logger
        self.start_timeout = start_timeout
        self.token_base = token_base
        self.session = ""
        self.status = STATUS_UNKNOWN
        self.detail = ""
        self.restore_token = ""
        self.token_rotated = False
        self.dialog_shown = False
        self._consent_closed_at: float | None = None
        self._lost = False
        self._cancelled = False
        self._portal: Portal | None = None
        self._closed_subscription = None

    # -- plumbing -------------------------------------------------------------------------
    def connection(self):
        """The bus connection (injected, else this thread's session bus). Raises `PortalError`."""
        if self._connection is not None:
            return self._connection
        self._connection = self._connect()
        return self._connection

    def _portal_or_new(self) -> Portal:
        if self._portal is None:
            self._portal = Portal(self.connection(), out=io.StringIO(),
                                  start_timeout=self.start_timeout)
        return self._portal

    def _set(self, status: str, detail: str = "") -> str:
        self.status = status
        self.detail = detail
        return status

    def describe(self) -> str:
        """`ready (devices=1)` — the Settings row's short evidence, safe to show and log."""
        return f"{self.status} ({self.detail})" if self.detail else self.status

    # -- probe / open ---------------------------------------------------------------------
    def probe(self) -> Probe:
        try:
            connection = self.connection()
        except PortalError as exc:
            return Probe(available=False, reason=str(exc))
        return probe(connection)

    def cancel(self, reason: str = "cancelled") -> None:
        """Abandon our own dialog (quit, Revoke): the wait ends and no chord is ever pressed."""
        self._cancelled = True
        self._set(STATUS_CANCELLED, reason)

    def open(self) -> str:
        """Create → Select (keyboard only, persistent) → Start. Returns the status word.

        A stored token is passed as `restore_token`, so a remembered consent opens the session with no
        dialog (D1). A rotated token is written back 0600. Deny and Esc are both Response 1 on the
        wire, so both read as `denied`.
        """
        if self.status == STATUS_READY and self.session and not self._lost:
            return self.status
        if self._cancelled:
            return STATUS_CANCELLED
        found = self.probe()
        if not found.available:
            return self._log_set(STATUS_UNAVAILABLE, found.reason or "the portal is not usable")
        token = read_token()
        has_token = bool(token)
        self._set(STATUS_WAITING, "the consent dialog is open")
        self.log("portal: asking KDE for a keyboard-only session"
                 f"{' (remembered consent)' if has_token else ' (the dialog comes now)'}")
        try:
            opened = self._portal_or_new().open((token or {}).get("restore_token", ""),
                                                token_base=self.token_base)
        except PortalError as exc:
            return self._log_set(STATUS_UNAVAILABLE, str(exc))
        if opened.response == RESPONSE_OK:
            self._consent_closed_at = self.clock()
            # No token means a dialog certainly came; a stored one that still took its time did too.
            self.dialog_shown = (not has_token) or opened.seconds >= RESTORE_FAST_SEC
        if self._cancelled:
            return self._log_set(STATUS_CANCELLED, "the app stopped while the dialog was open")
        if opened.error == "timeout":
            return self._log_set(STATUS_TIMEOUT, "the consent dialog was not answered")
        if opened.response != RESPONSE_OK:
            self._portal_or_new().close()
            return self._log_set(STATUS_DENIED,
                                 "the consent dialog was refused (Deny and Esc look the same)")
        if not opened.keyboard:
            self._portal_or_new().close()
            return self._log_set(STATUS_UNAVAILABLE,
                                 f"the grant (devices={opened.devices}) has no keyboard bit")
        self.session = opened.session
        self.restore_token = opened.restore_token
        self._lost = False
        self._watch_session()
        if opened.restore_token and opened.restore_token != (token or {}).get("restore_token"):
            self.token_rotated = write_token(opened.restore_token)
            if self.token_rotated:
                self.log("portal: the restore token was rotated and saved 0600")
        self.log(f"portal: granted (keyboard only, device mask {opened.devices}"
                 f"{', no dialog' if not self.dialog_shown else ''})")
        return self._set(STATUS_READY, f"devices={opened.devices}")

    def _log_set(self, status: str, detail: str) -> str:
        self.log(f"portal: {status} — {detail}")
        return self._set(status, detail)

    # -- the chord ------------------------------------------------------------------------
    def chord(self, pattern: str = "ctrl+v") -> str:
        """Press one chord into the focused window: `pasted` | `denied` | `lost` | `unavailable` | `timeout`.

        Only the chord is synthesized. A failure never closes the session: a `lost` one is marked so
        the app re-arms at rest, and the caller falls back to the clipboard with the take intact.
        """
        if self._lost:
            return STATUS_LOST
        if self.status != STATUS_READY or not self.session:
            return STATUS_UNAVAILABLE
        name = chord_pattern(pattern)
        try:
            error = send_chord(self.connection(), self.session, name)
        except PortalError as exc:
            error = str(exc)
        if not error:
            self.log(f"portal: pasted with {name}")
            return "pasted"
        outcome = classify_chord_error(error)
        self.log(f"portal: {outcome} ({error})")
        if outcome == STATUS_LOST:
            self._lost = True
            self._log_set(STATUS_LOST, error)
        return outcome

    # -- session lifetime -----------------------------------------------------------------
    def _watch_session(self) -> None:
        """Subscribe to `Closed` on the session path: that signal means the grant is gone."""
        if self._closed_subscription is not None or not self.session:
            return
        try:
            self._closed_subscription = self.connection().signal_subscribe(
                PORTAL_BUS, SESSION_IFACE, "Closed", self.session, None,
                Gio.DBusSignalFlags.NONE, self._on_closed)
        except Exception as exc:                            # noqa: BLE001 — a fake may not implement it
            self.log(f"portal: could not watch the session ({exc.__class__.__name__})")

    def _on_closed(self, *_args) -> None:
        self._lost = True
        self._log_set(STATUS_LOST, "the session was closed by the portal")

    def _unwatch_session(self) -> None:
        if self._closed_subscription is None:
            return
        try:
            self.connection().signal_unsubscribe(self._closed_subscription)
        except Exception:                                   # noqa: BLE001
            pass
        self._closed_subscription = None

    def close(self) -> None:
        """`Session.Close()`: release a session we opened (quit, revoke). Never raises."""
        self._unwatch_session()
        if self._portal is not None and (self.session or self._portal.session):
            self._portal.close()
            self.log("portal: session closed")
        self.session = ""
        self._lost = False

    def revoke(self) -> bool:
        """Drop the grant: close the session and delete the token (D8/Settings → Revoke)."""
        self.close()
        removed = delete_token()
        self.restore_token = ""
        self.dialog_shown = False
        self._consent_closed_at = None
        self._log_set(STATUS_OFF, "the grant was revoked" + ("" if removed else " (no token)"))
        return removed

    # -- focus settle ---------------------------------------------------------------------
    def settle_delay(self, window: float = PASTE_SETTLE_WINDOW_SEC,
                     delay: float = PASTE_SETTLE_SEC) -> float:
        """Seconds to wait before the first chord, 0.0 for a normal take.

        A take needs no delay: the owner is already in the target field when it ends. A consent dialog
        does hand the focus back when it closes, so for a few seconds after one the app waits
        `delay` before pressing the chord — long enough for the compositor to focus the field again,
        and far shorter than the spike's human-paced countdown.
        """
        if not self.dialog_shown or self._consent_closed_at is None:
            return 0.0
        if self.clock() - self._consent_closed_at > float(window):
            return 0.0
        return max(0.0, float(delay))


# --------------------------------------------------------------------------- the worker thread
def _post_idle(callback, result) -> None:
    """Default result delivery: on the GUI's main loop, never on the portal thread."""
    GLib.idle_add(callback, result)


class PortalWorker:
    """The one thread that runs the portal calls in order and reports back on the GTK loop.

    A session belongs to the unique bus name of the connection that created it, and Gio caches one
    session-bus connection per process — so CreateSession, the chord and Close all run here on one
    thread with that same connection, and the GUI only ever submits a job. Every result comes back
    through `post` (`GLib.idle_add` by default), never on the portal thread.
    """

    def __init__(self, *, connect=None, post=None, logger=core.log,
                 name: str = "whisper-dictate-portal"):
        self._connect = connect or session_bus
        self._post = post or _post_idle
        self.log = logger
        self._queue: queue.Queue = queue.Queue()
        self._connection = None
        self._lock = threading.Lock()
        self._stopped = False
        self._thread = threading.Thread(target=self._run, name=name, daemon=True)
        self._thread.start()

    def connection(self):
        """This thread's session bus (Gio's shared connection), created once; `PortalPaste` gets this."""
        with self._lock:
            if self._connection is None:
                self._connection = self._connect()
            return self._connection

    def submit(self, label: str, job, callback=None) -> bool:
        """Queue one job. False when the worker has stopped (quit is in progress)."""
        if self._stopped:
            return False
        self._queue.put((label, job, callback))
        return True

    def _run(self) -> None:
        while True:
            item = self._queue.get()
            if item is None:
                return
            label, job, callback = item
            try:
                result = job()
            except Exception as exc:                        # noqa: BLE001 — one bad job must not stop it
                self.log(f"portal job {label} failed: {exc.__class__.__name__}: {exc}")
                result = None
            if callback is not None:
                try:
                    self._post(callback, result)
                except Exception as exc:                    # noqa: BLE001
                    self.log(f"portal job {label}: result delivery failed "
                             f"({exc.__class__.__name__})")

    @property
    def alive(self) -> bool:
        return self._thread.is_alive()

    def stop(self, timeout: float = 2.0) -> None:
        """Let the queued jobs finish (a `Close` is one of them), then end the thread."""
        if self._stopped:
            return
        self._stopped = True
        self._queue.put(None)
        self._thread.join(timeout)
        if self._thread.is_alive():
            self.log("portal: the worker thread did not stop in time (a daemon; it dies with us)")

    def wait(self, timeout: float = 5.0) -> bool:
        """Block until the queue is drained (tests and quit). True when the thread ended."""
        self._thread.join(timeout)
        return not self._thread.is_alive()


# --------------------------------------------------------------------------- permission evidence
OURS_HINTS = ("whisper", "dictate")
STORE_TABLE = "remote-desktop"


@dataclasses.dataclass
class StoreRow:
    """One persisted grant. `None` means the source does not show that field (never a guess)."""

    app: str = ""
    obj: str = ""
    devices: int | None = None
    clipboard: bool | None = None
    screen: bool | None = None


def app_id_is_ours(app_id: str) -> bool:
    """Only the name decides: `whisper`/`dictate` in the app id. A matching mask is a candidate."""
    name = str(app_id or "").lower()
    return any(hint in name for hint in OURS_HINTS)


def _read_uint(raw: bytes, offset: int) -> int:
    if offset + 4 > len(raw):
        raise IndexError("short")
    return int.from_bytes(raw[offset:offset + 4], "big")


def decode_kde_grant(data: str) -> dict:
    """Best-effort decode of KDE's `('KDE', 1, <[byte …]>)` grant, for the store evidence only.

    `xdg-desktop-portal-kde` stores the SelectDevices options as a Qt `QDataStream` map: an entry
    count, then per entry a UTF-16BE key, its variant type and the value (`1` bool, `3` uint), plus
    Qt's one flag byte. Anything that does not parse exactly returns `{}` — this is evidence, never a
    decision, so a shape change only costs the `devices=` field on those rows.
    """
    start, end = data.find("<["), data.find("]>")
    if start < 0 or end <= start:
        return {}
    try:
        raw = bytes(int(part, 16) for part in re.findall(r"0x([0-9a-fA-F]{2})", data[start:end]))
        count = _read_uint(raw, 0)
        if count > 32:
            return {}
        values: dict = {}
        offset = 4
        for _ in range(count):
            size = _read_uint(raw, offset)
            offset += 4
            key = raw[offset:offset + size].decode("utf-16-be")
            offset += size
            kind = _read_uint(raw, offset)
            offset += 5                          # skip that type id, then Qt's flag byte
            if kind == 1:                        # bool
                values[key] = bool(raw[offset])
                offset += 1
            elif kind == 3:                      # uint
                values[key] = _read_uint(raw, offset)
                offset += 4
            else:
                return {}
    except (IndexError, UnicodeDecodeError, ValueError):
        return {}
    return values if offset <= len(raw) else {}


def _row_from(values: dict, *, app: str, obj: str = "") -> StoreRow:
    return StoreRow(app=str(app or ""), obj=obj,
                    devices=values.get("devices"),
                    clipboard=values.get("clipboardEnabled"),
                    screen=values.get("screenShareEnabled"))


def parse_table(text: str) -> list[StoreRow]:
    """The fallback store's shape: `[app-id]`, then `devices=7;`, `clipboard=true;`, `screen=true;`."""
    rows: list[StoreRow] = []
    current: StoreRow | None = None
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            current = StoreRow(app=stripped[1:-1])
            rows.append(current)
            continue
        if current is None or "=" not in stripped:
            continue
        key, _, value = stripped.replace(";", "").partition("=")
        key, value = key.strip().lower(), value.strip().lower()
        if key == "devices" and value.isdigit():
            current.devices = int(value)
        elif key == "clipboard":
            current.clipboard = value in ("1", "true", "yes")
        elif key == "screen":
            current.screen = value in ("1", "true", "yes")
    return rows


def parse_flatpak_rows(text: str) -> list[StoreRow]:
    """The `remote-desktop` lines of `flatpak permissions`: table, object, app, permissions, data."""
    rows: list[StoreRow] = []
    for line in text.splitlines():
        parts = line.split("\t")
        if len(parts) < 5 or parts[0] != STORE_TABLE:
            continue
        rows.append(_row_from(decode_kde_grant(parts[-1]), app=parts[2], obj=parts[1]))
    return rows


def _flatpak_permissions(say) -> str | None:
    """`flatpak permissions` output, or None when the command cannot run (never a portal call)."""
    try:
        done = subprocess.run(["flatpak", "permissions"], capture_output=True, text=True,
                              timeout=5)
    except (OSError, subprocess.SubprocessError) as exc:
        say(f"STORE `flatpak permissions` unavailable ({exc.__class__.__name__})")
        return None
    return done.stdout


def _flag(value: bool | None) -> str:
    return "?" if value is None else str(bool(value)).lower()


def _mask(value: int | None) -> str:
    return "?" if value is None else str(value)


def _same_grant(row: StoreRow, granted: "Opened | None") -> bool:
    """A row is only a *candidate* for us: same devices/clipboard as this run and no screen share."""
    return bool(granted is not None and row.devices == granted.devices
                and row.clipboard == granted.clipboard_enabled and row.screen is False)


def permission_evidence(say, *, granted: "Opened | None" = None, table_path: str | None = None,
                        flatpak_text: str | None = None) -> None:
    """Tag every store row `OURS`/`other`, name our grant, print the exact revoke command (R10).

    Attribution is by app id only (`OURS`), or by an empty app id whose mask equals this run's grant
    (`ours?`, explicitly not proven). Nothing is ever labelled ours without one of those, and nothing
    here decides the verdict: `START devices` does (`KEYBOARD-ONLY`). KDE routinely records the grant
    under `org.kde.krdpserver` or with no app id at all, so an empty app id is reported as a *hint*
    and the empty-app-id row is the revoke example when no row is tagged OURS.
    """
    path = table_path or permission_store_path()
    rows: list[StoreRow] = []
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            table_rows = parse_table(handle.read())
    except OSError:
        say(f"STORE no table at {path} (the grants may live in the flatpak store)")
    else:
        rows.extend(table_rows)
        say(f"STORE {path} rows={len(table_rows)}")

    if flatpak_text is None:
        flatpak_text = _flatpak_permissions(say)
    if flatpak_text is not None:
        extra = parse_flatpak_rows(flatpak_text)
        say(f"STORE `flatpak permissions` remote-desktop rows={len(extra)}")
        rows.extend(extra)

    ours: list[StoreRow] = []
    candidates: list[StoreRow] = []
    empty: list[StoreRow] = []
    for row in rows:
        tag = "other"
        if app_id_is_ours(row.app):
            tag = "OURS"
            ours.append(row)
        elif not row.app:
            empty.append(row)
            if _same_grant(row, granted):
                tag = "ours?"
                candidates.append(row)
        where = f"object={row.obj} " if row.obj else ""
        say(f"  [{tag}] {where}app={row.app or '(empty)'} devices={_mask(row.devices)} "
            f"clipboard={_flag(row.clipboard)} screen={_flag(row.screen)}")

    for row in ours:
        say(f"OUR-GRANT-STORE app={row.app} devices={_mask(row.devices)} "
            f"clipboard={_flag(row.clipboard)} screen={_flag(row.screen)}")
    for row in candidates:
        say(f"OUR-GRANT-STORE candidate app=(empty) devices={_mask(row.devices)} "
            f"clipboard={_flag(row.clipboard)} screen={_flag(row.screen)} "
            "— same mask as this run, but the app id is empty (not proven)")
    if not ours and not candidates:
        say("OUR-GRANT-STORE not found (the dialog may name us differently) — rows above are the "
            "raw table; this is informational and never changes the verdict")
    if not ours:
        grant = f"devices={granted.devices}" if granted is not None else "devices=?"
        if candidates:
            say(f"STORE-HINT {len(empty)} row(s) have an empty app id and {len(candidates)} match "
                f"this run ({grant}): KDE often records the application with no id at all, so that "
                "one is *likely* ours — a hint, never a claim. START devices above stays "
                "authoritative.")
        elif empty:
            say(f"STORE-HINT {len(empty)} row(s) have an empty app id but none matches this run "
                f"({grant}); ours may be recorded under another name (often org.kde.krdpserver). "
                "A hint only: the verdict never depends on the store.")
        else:
            say("STORE-HINT no row has an empty app id either — the grants are attributed elsewhere "
                "(often org.kde.krdpserver). Informational only: the verdict never depends on it.")

    if ours:
        say(f"REVOKE flatpak permission-remove {STORE_TABLE} {ours[0].app}")
        say("REVOKE (that is the app id of the row tagged OURS above)")
    elif empty:
        say("REVOKE no row is tagged OURS: if ours is the empty-app-id row above, revoke that one")
        say(f'REVOKE flatpak permission-remove {STORE_TABLE} ""')
        say('REVOKE (the empty app id is the second argument verbatim: a pair of quotes)')
    else:
        say(f"REVOKE flatpak permission-remove {STORE_TABLE} <app-id>")
        say("REVOKE (the <app-id> is the app column of our row above, or the table's section name)")


# --------------------------------------------------------------------------- the spike
def _consent(stdin, say) -> bool:
    """Owner-only gate: a TTY and a typed `yes`, before any portal call."""
    try:
        if stdin is None or not stdin.isatty():
            say("ABORT  refusing to run: stdin is not a TTY, so this is not the owner at a terminal.")
            return False
        say("Type yes to continue (the KDE dialog comes after this):")
    except (OSError, ValueError):
        say("ABORT  refusing to run: stdin cannot be read as a TTY.")
        return False
    try:
        answer = (stdin.readline() or "").strip().lower()
    except (OSError, ValueError):
        answer = ""
    if answer != "yes":
        say("ABORT  not confirmed (nothing was sent to the portal)")
        return False
    return True


def _wait_for_enter(stdin, say, delay: int = PASTE_DELAY_SEC) -> None:
    """Enter only *starts* the countdown: it refocuses the terminal, so refocus the target after it."""
    if delay > 0:
        say(f"PASTE  press Enter here, then focus the target text field during the "
            f"{delay}-second countdown.")
    else:
        say("PASTE  press Enter here, then focus the target text field (PASTE_DELAY_SEC=0: "
            "the chords go out at once).")
    try:
        if stdin is not None and stdin.isatty():
            stdin.readline()
    except (OSError, ValueError):
        pass


def _ask_paste(stdin, say) -> str:
    """`ok` when the owner saw the marker twice, else `failed`; `unconfirmed` without a TTY.

    An empty answer means "no", so a bare Enter (or a closed stdin) is a failed S0, never a pass.
    """
    try:
        if stdin is None or not stdin.isatty():
            say("PASTE-RESULT unconfirmed (stdin is not a TTY: nobody can look at the window)")
            return "unconfirmed"
        say("Did the marker appear twice in the focused window? [y/N]")
        answer = (stdin.readline() or "").strip().lower()
    except (OSError, ValueError):
        say("PASTE-RESULT unconfirmed (stdin could not be read)")
        return "unconfirmed"
    if answer in ("y", "yes"):
        say("PASTE-RESULT ok")
        return "ok"
    say("PASTE-RESULT failed")
    return "failed"


@dataclasses.dataclass
class S0Outcome:
    """The three S0 signals. `PASS` means none of them was disproved; `unconfirmed` is not `failed`."""

    grant_keyboard: bool = False
    restore: str = "not-tested"              # yes | no | not-tested
    paste: str = "unconfirmed"               # ok | failed | unconfirmed
    reason: str = ""

    @property
    def passed(self) -> bool:
        return bool(self.grant_keyboard and self.restore != "no" and self.paste != "failed")

    def report(self) -> list[str]:
        lines = [f"S0 RESULT {'PASS' if self.passed else 'FAIL'}",
                 f"  grant-keyboard={'yes' if self.grant_keyboard else 'no'}",
                 f"  restore={self.restore}",
                 f"  paste={self.paste}"]
        if self.passed and self.paste == "unconfirmed":
            lines.append("  note: the paste was not confirmed (--no-paste, no clipboard or no TTY) — "
                         "prove it with a run that pastes")
        if not self.passed:
            lines.append(f"  reason: {self.reason or 'a signal above did not hold'}")
        return lines


def _finish(say, outcome: S0Outcome) -> int:
    """Print the one verdict block last and return the exit code: 0 only for `PASS`."""
    say("")
    for line in outcome.report():
        say(line)
    return core.EXIT_OK if outcome.passed else core.EXIT_USAGE


def _session_evidence(say, portal: "Portal", *, capability: int, token: dict | None,
                      restore: bool, paste: bool, stdin, clipboard, sleep,
                      delay: int = PASTE_DELAY_SEC,
                      flatpak_text: str | None = None) -> S0Outcome:
    """Open the session, prove the grant, paste twice, confirm it. Always closes the session."""
    outcome = S0Outcome()
    say("CHECK the KDE dialog comes next: tick “in the future” if it is shown, and STOP (D7) "
        "if it asks for a screen or a window selection.")
    try:
        opened = portal.open((token or {}).get("restore_token", ""))
        if opened.error:
            say(f"ABORT  {opened.error}")
            outcome.reason = opened.error
            if restore:
                outcome.restore = "no"           # asked for a silent reopen and did not get one
            return outcome
        say(f"START response={opened.response} devices={opened.devices} "
            f"restore_token={'present' if opened.restore_token else 'absent'} "
            f"clipboard_enabled={str(opened.clipboard_enabled).lower()} streams={opened.streams}")
        say(f"OUR-GRANT devices={opened.devices} "
            f"keyboard={'yes' if opened.keyboard else 'no'} "
            f"clipboard={_flag(opened.clipboard_enabled)} streams={opened.streams}")
        keys_only = opened.devices == DEVICE_KEYBOARD
        say(f"KEYBOARD-ONLY={'yes' if keys_only else 'no'}")
        say(f"NOTE AvailableDeviceTypes={capability} in PROBE is the portal's capability, not our "
            f"grant: our grant is devices={opened.devices}.")
        if not keys_only:
            say(f"WARN  we asked types={DEVICE_KEYBOARD} (keys only) but the grant is "
                f"devices={opened.devices}: check the store row below before trusting it.")
        if restore:
            fast = opened.seconds < RESTORE_FAST_SEC
            outcome.restore = "yes" if fast else "no"
            say(f"RESTORE no-dialog={str(fast).lower()} ({opened.seconds:.2f} s)"
                f"{'' if fast else ' — a dialog appeared again: the grant is not persisted'}")
        if not opened.keyboard:
            say(f"ABORT-D7  the portal granted devices={opened.devices} without the keyboard bit "
                f"({DEVICE_KEYBOARD}). Do not build S1: ship the fallback (D7) and stop here.")
            outcome.reason = f"the grant has no keyboard bit (devices={opened.devices})"
            return outcome
        outcome.grant_keyboard = True
        if opened.restore_token:
            saved = write_token(opened.restore_token, stream=portal.out)
            say(f"TOKEN {'rewritten' if token else 'saved'} 0600"
                f"{'' if saved else ' (write failed)'}")

        if not paste:
            say("CHECK --no-paste: only the dialog and the grant were tested.")
            say("PASTE-RESULT unconfirmed (--no-paste: the chords were not sent)")
        elif clipboard is None:
            say("PASTE skipped: no clipboard available in this process")
            say("PASTE-RESULT unconfirmed (no clipboard in this process)")
        else:
            marker = marker_text()
            clipboard(marker)
            say("PASTE marker on the clipboard")
            say(f"MARKER {marker}")
            _wait_for_enter(stdin, say, delay)
            countdown(say, delay, sleep)       # only now: the countdown starts after the Enter
            chord_error = ""
            for name in ("ctrl+v", "shift+insert"):
                say(f"PASTE sending {name} …")
                error = send_chord(portal.connection, opened.session, name, sleep=sleep)
                if error:
                    chord_error = chord_error or f"{name}: {error}"
                    say(f"PASTE {name} failed: {error}")
                else:
                    say(f"PASTE {name} sent")
            say("CHECK the marker should now appear twice where the cursor was, once per chord;")
            say("CHECK tick “in the future” in the dialog if it was shown, then run --restore.")
            if chord_error:
                say("PASTE-RESULT failed")
                outcome.paste = "failed"
                outcome.reason = f"a chord did not go out — {chord_error}"
            else:
                outcome.paste = _ask_paste(stdin, say)
                if outcome.paste == "failed":
                    outcome.reason = "the marker did not appear twice where the cursor was"

        permission_evidence(say, granted=opened, flatpak_text=flatpak_text)
        return outcome
    finally:
        portal.close()


def selftest(stream=None, restore: bool = False, paste: bool = True, *, connection=None,
             clipboard=None, stdin=None, start_timeout: float = START_TIMEOUT_SEC,
             sleep=time.sleep, flatpak_text: str | None = None,
             delay: int | None = None) -> int:
    """`whisper-dictate --portal-test`: §2's S0 spike. Owner-run only — it opens the real dialog.

    `delay` is the countdown before the first chord; None reads `PASTE_DELAY_SEC` (default 5).
    """
    out = stream if stream is not None else sys.stdout

    def say(text: str = "") -> None:
        print(text, file=out, flush=True)

    seconds = paste_delay() if delay is None else max(0, int(delay))
    operator_stdin = stdin if stdin is not None else sys.stdin
    outcome = S0Outcome()
    say(f"whisper-dictate portal test (S0 spike) {core.VERSION}")
    say("OWNER-RUN ONLY: this opens a real KDE consent dialog and presses two chords. "
        "An agent must never run it.")
    say("ENVIRONMENT")
    for line in environment_lines():
        say(f"  {line}")

    try:
        bus = connection if connection is not None else session_bus()
    except PortalError as exc:
        say(f"ABORT  {exc}")
        outcome.reason = str(exc)
        return _finish(say, outcome)

    found = probe(bus)
    say(found.describe())
    if not found.available:
        say(f"ABORT  {found.reason}")
        outcome.reason = found.reason
        return _finish(say, outcome)

    if not _consent(operator_stdin, say):
        outcome.reason = "not confirmed at the terminal, so nothing was sent to the portal"
        return _finish(say, outcome)

    token = read_token(stream=out)
    say(f"TOKEN {'present' if token else 'absent'} at {token_path()}"
        f"{' (0600)' if token else ''}")
    if restore and not token:
        say("ABORT  --restore needs a stored token: run once without --restore, "
            "tick “in the future” in the KDE dialog, then try --restore.")
        outcome.reason = "--restore was asked for without a stored token"
        return _finish(say, outcome)

    portal = Portal(bus, out=out, start_timeout=start_timeout)
    outcome = _session_evidence(say, portal, capability=found.devices, token=token,
                                restore=restore, paste=paste, stdin=operator_stdin,
                                clipboard=clipboard, sleep=sleep, delay=seconds,
                                flatpak_text=flatpak_text)
    return _finish(say, outcome)


if __name__ == "__main__":                                     # pragma: no cover
    raise SystemExit(selftest())
