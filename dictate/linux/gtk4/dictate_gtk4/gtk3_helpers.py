"""Pure helpers COPIED byte-for-byte from `whisper-dictate` (the GTK 3 app, branch head a8fb2af), because that script
imports Gtk 3 at load time and cannot be imported next to Gtk 4. Regenerate with `tools/copy_gtk3_helpers.sh`; the test
`test_pure.Gtk3Helpers` checks every copied function still matches its GTK 3 source. Dedupe into a shared module when the
GTK 3 app is retired. Covered: the microphone list (62d), launch at login (62e), the KDE paste row (45f), the app JSON
call and the shortcut-mode change through the host installer.
"""
import contextlib
import http.client
import json
import os
import subprocess
import time
import urllib.error
import urllib.request

import dictate_core as core


def short_source_name(description: str, name: str = "") -> str:
    """A source's label with the profile suffix dropped (`Built-in Audio Analog Stereo` → `Built-in Audio`)."""
    text = " ".join(str(description or "").split())
    if not text:
        return str(name or "Microphone")
    for suffix in core.SOURCE_PROFILE_SUFFIXES:
        if text.endswith(suffix) and len(text) > len(suffix):
            return text[:-len(suffix)].strip()
    return text


def sources_from_pw_dump(payload) -> list[dict]:
    """The capture sources in a `pw-dump` document, as `[{name, label, default}]`, default first.

    `Audio/Source` nodes only, and the monitor/virtual nodes are dropped: a monitor of a sink is not a microphone,
    and offering `… .monitor` would record the speakers. The default comes from WirePlumber's metadata
    (`default.audio.source`, else `default.configured.audio.source`), the same value `wpctl status` marks with `*`.
    """
    nodes = payload if isinstance(payload, list) else []
    default = ""
    for obj in nodes:
        if not isinstance(obj, dict) or obj.get("type") != "PipeWire:Interface:Metadata":
            continue
        for entry in obj.get("metadata") or []:
            if not isinstance(entry, dict):
                continue
            key = str(entry.get("key") or "")
            if key not in ("default.audio.source", "default.configured.audio.source"):
                continue
            value = entry.get("value")
            name = value.get("name") if isinstance(value, dict) else value
            if key == "default.audio.source" and isinstance(name, str):
                default = name                       # the runtime default wins over the configured one
            elif isinstance(name, str) and not default:
                default = name
    rows = []
    for obj in nodes:
        if not isinstance(obj, dict) or obj.get("type") != "PipeWire:Interface:Node":
            continue
        props = ((obj.get("info") or {}).get("props") or {})
        if str(props.get("media.class") or "") != "Audio/Source":
            continue
        name = str(props.get("node.name") or "")
        if not name or name.endswith(".monitor") or str(props.get("node.virtual") or "") == "true":
            continue
        rows.append({"name": name,
                     "label": short_source_name(props.get("node.description")
                                                or props.get("node.nick"), name),
                     "default": name == default})
    rows.sort(key=lambda row: (not row["default"], row["label"].lower()))
    return rows


def pipewire_sources(timeout: float = 3.0, runner=None) -> list[dict]:
    """`pw-dump` → `sources_from_pw_dump`; [] when PipeWire or `pw-dump` is not there. Never raises."""
    run = runner or subprocess.run
    try:
        done = run(["pw-dump"], capture_output=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError, ValueError):
        return []
    if getattr(done, "returncode", 1) != 0:
        return []
    raw = getattr(done, "stdout", b"") or b""
    try:
        return sources_from_pw_dump(json.loads(raw.decode("utf-8", "replace")))
    except (ValueError, UnicodeDecodeError):
        return []


def default_source_label(sources) -> str:
    for row in sources or []:
        if row.get("default"):
            return str(row.get("label") or row.get("name") or "")
    return ""


def mic_menu_items(device: str, sources) -> "list[tuple[str, str]]":
    """The picker's rows: the system default first, then every source by its short label."""
    default = default_source_label(sources)
    first = f"System default ({default})" if default else "System default"
    return [("", first)] + [(row["name"], row["label"]) for row in sources or []]


def mic_label(device: str, sources) -> str:
    """What the closed picker reads; a saved node that is gone says so instead of pretending."""
    device = core.normalise_mic_device(device)
    if not device:
        default = default_source_label(sources)
        return f"System default ({default})" if default else "System default"
    for row in sources or []:
        if row["name"] == device:
            return row["label"]
    return "Saved mic · not connected"


def mic_hint(device: str, sources) -> str:
    """The row's hint: the plain sentence, or the amber one naming a mic that is not plugged in.

    An empty list is not evidence against the saved device (no `pw-dump`, a headless start): `resolve_mic_target`
    keeps the device in that case, so the hint must not claim it is missing either (W1 — it left the row amber
    and lying).
    """
    device = core.normalise_mic_device(device)
    if not device:
        return "Unplugged? The take uses the system default and the pill says so."
    names = {str(row.get("name") or "") for row in sources or []}
    if not names:
        return "The take records from this device unless it's unplugged."
    if device in names:
        return "The take records from this device."
    return f"{device} isn't connected — takes use the system default until it's back."


def resolve_mic_target(device: str, sources) -> tuple[str, str]:
    """`(target, notice)` for one take: the `pw-record --target` to use and what the pill says about it.

    A saved node that is not in the last PipeWire list is **not** handed to `pw-record` (it would fail the take);
    the system default records instead and the pill names it. An unknown list (no `pw-dump`, a headless start) is
    not evidence against the saved device, so it is kept as it is.
    """
    device = core.normalise_mic_device(device)
    if not device:
        return "", ""
    names = {str(row.get("name") or "") for row in sources or []}
    if not names or device in names:
        return device, ""
    default = default_source_label(sources)
    return "", (f"Using {default}" if default else "Using the system default")


def mic_notice(device: str, sources) -> str:
    """The pill's line 2 for the first seconds of a take whose saved mic is missing (`Using Built-in Audio`)."""
    return resolve_mic_target(device, sources)[1]


def take_mic_target(device: str, sources, *, fallback: bool = False) -> tuple[str, str]:
    """`(target, notice)` for one take, with W3's fallback: the saved mic just failed mid-take.

    A fallback take is recorded from the PipeWire default with no `--target` at all, and the pill names the
    default it really used, so an unplugged headset degrades instead of failing the take.
    """
    if fallback:
        return "", f"Using {default_source_label(sources) or 'the system default'}"
    return resolve_mic_target(device, sources)


AUTOSTART_FILE = "whisper-dictate.desktop"


def autostart_path(environ=None) -> str:
    env = os.environ if environ is None else environ
    config = env.get("XDG_CONFIG_HOME") or os.path.join(
        env.get("HOME") or os.path.expanduser("~"), ".config")
    return os.path.join(config, "autostart", AUTOSTART_FILE)


def launch_identity(environ=None) -> str:
    """How this process was started, as far as the KDE portal's grant is concerned: `unit` or `session`.

    systemd sets `INVOCATION_ID` (and `JOURNAL_STREAM`) for a unit's own processes; a hand-run app has neither.
    The portal remembers the paste grant per launch identity, so a by-hand start may ask again — the log line and
    the notification say so instead of leaving the pill on "Waiting for permission…".
    """
    env = os.environ if environ is None else environ
    return "unit" if (env.get("INVOCATION_ID") or env.get("JOURNAL_STREAM")) else "session"


def autostart_enabled(path: str | None = None) -> bool:
    return os.path.isfile(path or autostart_path())


def launch_at_login_row(enabled: bool, installed: bool) -> tuple[str, str, bool]:
    """(hint, tooltip, sensitive) for the Startup row; the console installs the app, the switch only follows."""
    if not installed:
        return ("Install Whisper Dictate from the console first (System → This machine).", "", False)
    return ("Starts when you sign in to Plasma, in the system tray.",
            "Writes ~/.config/autostart/whisper-dictate.desktop", True)


DESKTOP_KEYS = ("XDG_CURRENT_DESKTOP", "XDG_SESSION_DESKTOP", "DESKTOP_SESSION")
# `KDE` and, when a launcher only exports it, Plasma's session name (e.g. `plasmawayland`).
KDE_DESKTOP_HINTS = ("kde", "plasma")


def desktop_names(environ=None) -> list[str]:
    """The desktop names this session exports, in the order the KDE check reads them; unset ones gone."""
    env = os.environ if environ is None else environ
    names = []
    for key in DESKTOP_KEYS:
        value = str(env.get(key) or "").strip()
        if value:
            names.append(value)
    return names


def kde_backend_running() -> bool:
    """Read-only bus check for xdg-desktop-portal-kde; False when `paste_portal` is not installed."""
    try:
        import paste_portal as module
    except ImportError:                                  # an install from before #45
        return False
    return module.kde_backend_running()


def portal_wanted(portal: str, environ=None, kde_backend=None) -> tuple[bool, str]:
    """(wanted, why-not) for the KDE paste: `auto` on a Wayland/KDE session is the only yes.

    The portal exists to reach a native Wayland window (`wtype` is blocked by KWin and an X11
    Ctrl+V does not reach it), so X11 keeps today's chain and never asks for a grant.

    "KDE" is read from `XDG_CURRENT_DESKTOP`, `XDG_SESSION_DESKTOP` **or** `DESKTOP_SESSION`: a
    launcher (the host helper's `systemd-run`) can export the Wayland display and none of the first
    one, which silently disabled the portal on the owner's own session. When none of the three is set
    at all, the session bus is asked instead — read-only, `NameHasOwner` of the KDE portal backend —
    so a KDE desktop is still recognised without starting a portal or opening a dialog.
    """
    env = os.environ if environ is None else environ
    if str(portal or "").strip().lower() == "off":
        return False, "PASTE_PORTAL is off"
    if not env.get("WAYLAND_DISPLAY"):
        return False, "this is not a Wayland session"
    names = desktop_names(env)
    if any(hint in name.lower() for name in names for hint in KDE_DESKTOP_HINTS):
        return True, ""
    if names:
        return False, "only the KDE portal is supported"
    if not env.get("DBUS_SESSION_BUS_ADDRESS"):
        return False, "no desktop name is set and there is no session bus to ask"
    check = kde_backend if kde_backend is not None else kde_backend_running
    if check():
        return True, ""
    return False, "no desktop name is set and the KDE portal backend is not running"


PASTE_HINT_YDOTOOL_YES = " ydotool is installed, so typing at the cursor still works."
PASTE_HINT_YDOTOOL_NO = (" Install ydotool to type at the cursor instead — the app never installs "
                         "it for you.")


def paste_status(state: str, *, portal: str = core.DEFAULT_PASTE_PORTAL, detail: str = "",
                 ydotool: bool = False, waiting_long: bool = False) -> dict:
    """The Settings → Dictation `Paste at the cursor` row: value, hint and the button's label.

    Pure, so every sentence and button state is testable without a display. `state` is the app's
    portal state (`paste_portal.STATUS_*`); `portal` is the saved config value.
    """
    if str(portal or "").strip().lower() == "off" or state == "off":
        return {"value": "Off", "state": "off", "button": "Allow now", "enabled": True,
                "hint": "Takes stop at the clipboard — press Ctrl+V yourself."}
    if state == "ready":
        return {"value": "Ready", "state": "ready", "button": "Revoke", "enabled": True,
                "hint": "Pastes the transcript at the cursor (Ctrl+V or Shift+Insert)."}
    if state == "waiting":
        return {"value": "Not allowed yet", "state": "waiting", "button": "Allow now",
                "enabled": False,
                "hint": "Allow Whisper Dictate to paste in the KDE dialog"
                        + (" — look behind this window." if waiting_long else ".")}
    if state == "unavailable":
        why = (detail or "").strip() or "This session can't paste by itself."
        if not why.endswith((".", "!", "?")):
            why += "."
        return {"value": "Not available", "state": "unavailable", "button": "Allow now",
                "enabled": True,
                "hint": why + (PASTE_HINT_YDOTOOL_YES if ydotool else PASTE_HINT_YDOTOOL_NO)}
    return {"value": "Not allowed yet", "state": state or "unknown", "button": "Allow now",
            "enabled": True,
            "hint": "KDE hasn't allowed the paste yet — press Allow now to ask again."}


DICTATE_INFO_PATH = "/api/dictate"
DICTATE_ACTIONS_PATH = "/api/dictate/actions"
MODE_POLL_SEC = 0.5            # how often a save asks whether the host published the new mode yet
MODE_SETTLE_SEC = 180.0        # above the installer's worst case: 120 s elevator + ~15 s shortcuts + helper
AUTOSTART_SETTLE_SEC = 60.0    # `set_autostart` is one file write plus the helper's own round trip
SHORTCUT_MODE_ITEMS = (("hold", "Hold to talk"), ("toggle", "Press to start and stop"))


def app_json(config, path: str, body: dict | None = None,
             timeout: float = core.HEALTH_TIMEOUT, method: str | None = None) -> tuple[int, object, str]:
    """One JSON call to the app: `(status, data, error)`; an unreachable app is an error, never an exception."""
    data = json.dumps(body).encode("utf-8") if body is not None else None
    request = urllib.request.Request(config.app_url + path, data=data,
                                     method=method or ("POST" if data is not None else "GET"))
    request.add_header("Accept", "application/json")
    if data is not None:
        request.add_header("Content-Type", "application/json")
    if config.password:
        request.add_header("Authorization", f"Bearer {config.password}")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status = int(getattr(response, "status", 200))
            payload = response.read(1024 * 1024)
    except urllib.error.HTTPError as exc:
        try:
            payload = exc.read(1024 * 1024)
        except Exception:                                    # noqa: BLE001 — a body is a bonus
            payload = b""
        finally:
            with contextlib.suppress(Exception):
                exc.close()
        parsed = None
        try:
            parsed = json.loads(payload.decode("utf-8", "replace"))
        except (ValueError, UnicodeDecodeError):
            parsed = None
        message = ""
        if isinstance(parsed, dict):
            message = str(parsed.get("detail") or parsed.get("error") or "")
        return int(exc.code), parsed, message or f"The app answered HTTP {exc.code}."
    except (urllib.error.URLError, http.client.HTTPException, OSError, TimeoutError):
        return 0, None, f"Can't reach {config.app_url}"
    try:
        parsed = json.loads(payload.decode("utf-8", "replace"))
    except (ValueError, UnicodeDecodeError):
        parsed = None
    return status, parsed, ""


def set_shortcut_mode(config, mode: str) -> dict:
    """POST `set_shortcuts` with only the mode; the installer keeps the chords it has. `{ok, id, error}`."""
    status, data, error = app_json(config, DICTATE_ACTIONS_PATH,
                                   {"action": "set_shortcuts", "mode": mode})
    if error:
        return {"ok": False, "id": None, "error": error}
    if not 200 <= status < 300:
        return {"ok": False, "id": None, "error": f"The app refused the change (HTTP {status})."}
    aid = data.get("id") if isinstance(data, dict) else None
    return {"ok": True, "id": aid, "error": ""}


def change_shortcut_mode(config, mode: str, *, settle: float = MODE_SETTLE_SEC,
                         sleep=time.sleep) -> dict:
    """Ask for the new mode and wait until `GET /api/dictate` reports it; `{ok, fallback, error}`.

    The action runs on the host (two installer steps), so the wait is on the published state rather than on
    the 202. It ends early, not at the deadline, when the action failed — or finished and left the mode it was
    given, which is the installer's honest clamp (no keyboard access, or KDE would not release the chords).
    """
    posted = set_shortcut_mode(config, mode)
    if not posted["ok"]:
        return {"ok": False, "fallback": False, "error": posted["error"]}
    deadline = time.monotonic() + max(0.0, settle)
    last_error = ""
    while True:
        status, data, error = app_json(config, DICTATE_INFO_PATH)
        if error:
            last_error = error
        elif 200 <= status < 300 and isinstance(data, dict):
            if data.get("shortcut_mode") == mode:
                return {"ok": True, "fallback": False, "error": ""}
            action = data.get("action") if isinstance(data.get("action"), dict) else {}
            if posted["id"] and action.get("id") == posted["id"]:
                if action.get("status") == "failed":
                    return {"ok": False, "fallback": False,
                            "error": str(action.get("error") or "the installer failed")}
                if action.get("status") == "done":
                    return {"ok": False, "fallback": True, "error": "",
                            "mode": data.get("shortcut_mode"),
                            "hold_available": bool(data.get("hold_available"))}
        else:
            last_error = f"The app answered HTTP {status}."
        if time.monotonic() >= deadline:
            return {"ok": False, "fallback": False,
                    "error": last_error or "the app didn't switch in time"}
        sleep(MODE_POLL_SEC)


