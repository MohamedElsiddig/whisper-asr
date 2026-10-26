"""KDE Wayland paste through the Remote Desktop portal — the **S0 spike** only.

`docs/KDE-WAYLAND-PASTE-PLAN.md` §1.3 (the D-Bus contract) and §2 (S0) are the spec for this file.

Three rules this module is built on:

* **Gio/GLib only.** No GTK import and no third-party package: `whisper-dictate` imports this lazily
  for `--portal-test`, and `dictate_core` / `dictate.sh` never import it at all.
* **Owner-run only.** `selftest()` opens a real KDE consent dialog and presses keys into the owner's
  session. An agent must never run `whisper-dictate --portal-test`; the owner runs it (§2). `selftest()`
  therefore refuses to start unless stdin is a TTY and the operator types `yes`, and `Start` is called
  from nowhere else in the codebase.
* **Nothing here is in the live typing path yet.** S1 adds the async client (`open`, `chord`, `revoke`)
  and S2 wires it into `type_text`; this file only proves that KDE grants a keyboard-only session.

The transcript never passes through this module: S0 pastes a timestamp marker, S1 pastes the clipboard.
"""
from __future__ import annotations

import dataclasses
import json
import os
import stat
import subprocess
import sys
import tempfile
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
PORTAL_PATH = "/org/freedesktop/portal/desktop"
RD_IFACE = "org.freedesktop.portal.RemoteDesktop"
REQUEST_IFACE = "org.freedesktop.portal.Request"
SESSION_IFACE = "org.freedesktop.portal.Session"
PROPERTIES_IFACE = "org.freedesktop.DBus.Properties"
DBUS_IFACE = "org.freedesktop.DBus"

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
            raise PortalError(f"{method} failed: {exc.message}") from exc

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
    try:
        connection.call_sync(PORTAL_BUS, PORTAL_PATH, RD_IFACE, "NotifyKeyboardKeysym",
                             GLib.Variant("(oa{sv}uu)", (session, {}, keysym, state)),
                             GLib.VariantType("()"), NO_AUTO_START, timeout_ms, None)
    except GLib.Error as exc:
        raise PortalError(f"NotifyKeyboardKeysym failed: {exc.message}") from exc


# --------------------------------------------------------------------------- permission evidence
def permission_evidence(say) -> None:
    """Print what the portal stored and the exact command that revokes it (R10: no KDE KCM)."""
    path = permission_store_path()
    sections: list[str] = []
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            for line in handle:
                stripped = line.strip()
                if stripped.startswith("[") and stripped.endswith("]"):
                    sections.append(stripped[1:-1])
    except OSError:
        say(f"STORE no permission table at {path} (nothing granted yet)")
    else:
        say(f"STORE {path} sections={','.join(sections) or '(none)'}")

    try:
        done = subprocess.run(["flatpak", "permissions"], capture_output=True, text=True,
                              timeout=5)
    except (OSError, subprocess.SubprocessError) as exc:
        say(f"STORE `flatpak permissions` unavailable ({exc.__class__.__name__})")
    else:
        rows = [line.strip() for line in done.stdout.splitlines() if "remote-desktop" in line]
        say(f"STORE `flatpak permissions` remote-desktop rows={len(rows)}")
        for row in rows:
            say(f"  {row}")

    app_id = sections[0] if len(sections) == 1 else "<app-id>"
    say(f"REVOKE flatpak permission-remove remote-desktop {app_id}")
    say("REVOKE (the <app-id> is the section name above, or the app column of the flatpak row)")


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


def _wait_for_enter(stdin, say) -> None:
    """Let the owner focus the window the marker should land in before the chords go out."""
    say("PASTE  focus the window that should receive the marker, then press Enter here…")
    try:
        if stdin is not None and stdin.isatty():
            stdin.readline()
    except (OSError, ValueError):
        pass


def selftest(stream=None, restore: bool = False, paste: bool = True, *, connection=None,
             clipboard=None, stdin=None, start_timeout: float = START_TIMEOUT_SEC,
             sleep=time.sleep) -> int:
    """`whisper-dictate --portal-test`: §2's S0 spike. Owner-run only — it opens the real dialog."""
    out = stream if stream is not None else sys.stdout

    def say(text: str = "") -> None:
        print(text, file=out, flush=True)

    operator_stdin = stdin if stdin is not None else sys.stdin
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
        return core.EXIT_USAGE

    found = probe(bus)
    say(found.describe())
    if not found.available:
        say(f"ABORT  {found.reason}")
        return core.EXIT_USAGE

    if not _consent(operator_stdin, say):
        return core.EXIT_USAGE

    token = read_token(stream=out)
    say(f"TOKEN {'present' if token else 'absent'} at {token_path()}"
        f"{' (0600)' if token else ''}")
    if restore and not token:
        say("ABORT  --restore needs a stored token: run once without --restore, "
            "tick “in the future” in the KDE dialog, then try --restore.")
        return core.EXIT_USAGE

    portal = Portal(bus, out=out, start_timeout=start_timeout)
    say("CHECK the KDE dialog comes next: tick “in the future” if it is shown, and STOP (D7) "
        "if it asks for a screen or a window selection.")
    try:
        opened = portal.open((token or {}).get("restore_token", ""))
        if opened.error:
            say(f"ABORT  {opened.error}")
            return core.EXIT_USAGE
        say(f"START response={opened.response} devices={opened.devices} "
            f"restore_token={'present' if opened.restore_token else 'absent'} "
            f"clipboard_enabled={str(opened.clipboard_enabled).lower()} streams={opened.streams}")
        if restore:
            fast = opened.seconds < RESTORE_FAST_SEC
            say(f"RESTORE no-dialog={str(fast).lower()} ({opened.seconds:.2f} s)"
                f"{'' if fast else ' — a dialog appeared again: the grant is not persisted'}")
        if not opened.keyboard:
            say(f"ABORT-D7  the portal granted devices={opened.devices} without the keyboard bit "
                f"({DEVICE_KEYBOARD}). Do not build S1: ship the fallback (D7) and stop here.")
            return core.EXIT_USAGE
        if opened.restore_token:
            saved = write_token(opened.restore_token, stream=out)
            say(f"TOKEN {'rewritten' if token else 'saved'} 0600"
                f"{'' if saved else ' (write failed)'}")

        failures = 0
        if paste:
            marker = marker_text()
            if clipboard is None:
                say("PASTE skipped: no clipboard available in this process")
            else:
                clipboard(marker)
                say(f"PASTE marker on the clipboard: {marker}")
                _wait_for_enter(operator_stdin, say)
                for name in ("ctrl+v", "shift+insert"):
                    say(f"PASTE sending {name} …")
                    error = send_chord(bus, opened.session, name, sleep=sleep)
                    if error:
                        failures += 1
                        say(f"PASTE {name} failed: {error}")
                    else:
                        say(f"PASTE {name} sent")
                say("CHECK the marker should now appear twice where the cursor was, once per chord;")
                say("CHECK tick “in the future” in the dialog if it was shown, then run --restore.")
        else:
            say("CHECK --no-paste: only the dialog and the grant were tested.")

        permission_evidence(say)
        return core.EXIT_USAGE if failures else core.EXIT_OK
    finally:
        portal.close()


if __name__ == "__main__":                                     # pragma: no cover
    raise SystemExit(selftest())
