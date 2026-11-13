"""Pure helpers COPIED byte-for-byte from `whisper-dictate` (the GTK 3 app, branch head a8fb2af), because that script
imports Gtk 3 at load time and cannot be imported next to Gtk 4. Regenerate with `tools/copy_gtk3_helpers.sh`; the test
`test_pure.Gtk3Helpers` checks every copied function still matches its GTK 3 source. Dedupe into a shared module when the
GTK 3 app is retired. Covered: the microphone list (62d), launch at login (62e), the KDE paste row (45f), the app JSON
call, the shortcut-mode change through the host installer, and (P8.2 part 2) the pill's words: `pill_model` with its
clean-up / edit / preview / assistant states and the answer card (`answer_card`, `card_return_action`).
"""
import contextlib
import dataclasses
import http.client
import json
import os
import subprocess
import time
import urllib.error
import urllib.request

import dictate_core as core
from gi.repository import GLib

# The GTK 3 constants the copied pill functions read (same values; test_pure.Gtk3Copies checks each one).
DONE_HIDE = 5.0
PASTE_HIDE = 8.0                  # a paste/copy the user may have to redo: the error dwell, not 5 s
ERROR_HIDE = 8.0
QUOTE_CHARS = 35                  # measured on the real pill: the collapsed slot leaves line 2
RECENT_COPIED_HIDE = 2.0          # the `Copied · Mail 13:21` pill after a Recent Dictations click
PASTED_TOOLTIP = "Pasted with Ctrl+V — if nothing appeared, press Copy."
ASSISTANT_LINE = "Ask about your recordings"      # P8.1 item 4 (#75-4 state 1)
NO_VOICE_HELP = "No voice installed — download one in System → Voices"
COMPANION_OFFLINE_HELP = "The voice companion is offline — start it in System → Voices"
ASSISTANT_DWELL = core.ASSISTANT_ANSWER_DWELL
ASSISTANT_NOTICE = core.ASSISTANT_NOTICE_DWELL
PREVIEW_DIM = "55%"               # still-changing words (and every word once paused or after release)
EDIT_NOTICE_HIDE = 4.0            # P8.1 item 3: a refusal before anything was sent (no selection, a password field)
RAW_STATES = core.RAW_OUTCOMES
LANGUAGE_NAMES = {"ar": "Arabic", "en": "English"}
WORDING_PATH = "/#/system?tab=text"     # the console's System → Text model (the 58d `Set Up` action)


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




@dataclasses.dataclass
class PillModel:
    line1: str
    line2: str
    action: str | None = None
    bars: bool = False
    spinner: bool = False
    tone: str = "normal"                   # normal | error | muted
    drain: float | None = None             # seconds until auto-hide
    tooltip: str | None = None             # line 1's tooltip, when the state has to explain itself
    cancel: bool = False                   # 62b: hovering swaps the level bars for a × that cancels the take
    offer: bool = False                    # 62b B2: "Settings changed — Retry the last take?" (own ×, no Stop)
    action2: str | None = None             # P8.1 item 3 (#74-3): `Replaced · [Original] [Result]`
    preview: tuple | None = None           # P8.1 item 5: (Pango markup, rtl) of the words so far, or None


def quote_preview(text: str, limit: int = QUOTE_CHARS) -> str:
    collapsed = " ".join(str(text or "").split())
    if not collapsed:
        return ""
    shortened = collapsed[:limit] + ("…" if len(collapsed) > limit else "")
    return f"“{shortened}”"


def host_port(url: str) -> str:
    return str(url or "").split("://", 1)[-1]


def short_model(name) -> str:
    """#58b/58d line 2: `gemma-4-26b` from `google/gemma-4-26b-a4b-qat` — the publisher dropped and the name cut
    after its size (`26b`, `1.7b`, `350m`); a name without a size is kept whole; none is `text model`."""
    name = str(name or "")
    if not name:
        return "text model"
    base = name.split("/")[-1]
    parts = base.split("-")
    for index, part in enumerate(parts):
        low = part.lower()
        if low[-1:] in ("b", "m") and low[:-1] and low[0].isdigit() and all(
                c.isdigit() or c == "." for c in low[:-1]):
            return "-".join(parts[:index + 1])
    return base


def cleanup_pill(state: str, *, text: str = "", fallback: str = "", fallback_reason: str = "",
                 text_model: str = "", cleanup_retry: bool = False, phase_seconds: float = 0.0,
                 cleaned: bool = False) -> PillModel | None:
    """58d: the GTK pill's clean-up states (the Mac's #58b strings, Ctrl+V). None when `state` is not one."""
    short = short_model(text_model)
    if state == "cleaning-up":
        if cleanup_retry:
            return PillModel("Cleaning up…", f"Retrying · {short}", None, spinner=True,
                             tooltip="Cleaning the text again — it is copied when ready. A new take stops it.")
        return PillModel("Cleaning up…", f"{core.mmss(phase_seconds)} · {short}", "As spoken", spinner=True,
                         tooltip="Cleaning up with the text model. As spoken pastes the words now.")
    if state in ("done-typed", "done-pasted") and cleaned:
        return PillModel("Done · cleaned up", quote_preview(text), "Copy", drain=PASTE_HIDE,
                         tooltip=f"Cleaned by {short}, pasted with Ctrl+V.")
    if state == "done-copied" and cleaned:
        return PillModel("Copied · cleaned up", "Press Ctrl+V to paste", "Copy", tone="muted",
                         drain=PASTE_HIDE)
    if state in RAW_STATES:
        copied = state == "done-copied-raw"
        title = "Copied as spoken" if copied else "Pasted as spoken"
        lead = ("The text as spoken is on the clipboard — press Ctrl+V. " if copied
                else "The text was typed as spoken. ")
        line = core.cleanup_pill_line(fallback, fallback_reason)
        if fallback == "no-text-model":
            return PillModel(title, line, "Set Up", drain=ERROR_HIDE,
                             tooltip=lead + "No text model is set up — pick one in Whisper ASR → System → Text model.")
        return PillModel(title, line, "Retry", drain=ERROR_HIDE,
                         tooltip=lead + core.cleanup_fallback_line(fallback, fallback_reason) + ". "
                         "Retry cleans it again and copies it.")
    if state == "done-cleaned-copied":
        return PillModel("Cleaned text copied", "Press Ctrl+V to use it", "Copy", drain=PASTE_HIDE,
                         tooltip="The cleaned text is on the clipboard — the text already typed is unchanged.")
    if state == "dictionary-echo":
        return PillModel("Didn't paste", "That sounded like your dictionary list", "Copy", tone="error",
                         drain=ERROR_HIDE,
                         tooltip=core.DICTIONARY_ECHO_MESSAGE + " — Copy puts what was heard on the clipboard.")
    return None


def edit_copied_line(reason: str) -> str:
    """Why the edited text was copied instead of pasted (#74-3, Linux words)."""
    return {"terminal": "Terminal · press Ctrl+Shift+V", "moved": "Selection changed · press Ctrl+V",
            "read-only": "Read-only text · press Ctrl+V"}.get(reason, "Couldn't paste · press Ctrl+V")


def edit_pill(state: str, *, text: str = "", reason: str = "", copy_reason: str = "", rejected: bool = False,
              op: str | None = None, code: str = "", message: str = "", timeout: int = core.EDIT_TIMEOUT_DEFAULT,
              edit_key: str = "Meta+Alt+E", phase_seconds: float = 0.0, instruction: str = "") -> PillModel | None:
    """P8.1 item 3 (#74-3, the Mac's states in the GTK pill). None when `state` is not an edit state."""
    if state == "editing":
        said = quote_preview(instruction, 18) if instruction else "your instruction"
        return PillModel("Editing…", f"{core.mmss(phase_seconds)} · {said}", None, spinner=True,
                         tooltip="The text model is rewriting the selection — × stops it; nothing is pasted then.",
                         cancel=True)
    if state == "done-edited":
        return PillModel("Replaced · Ctrl+Z to undo", quote_preview(text, 24), "Original", action2="Result",
                         drain=PASTE_HIDE,
                         tooltip="The edited text replaced the selection — Ctrl+Z in the app brings the original "
                                 "back. Original and Result copy, they never paste.")
    if state == "done-edit-copied":
        return PillModel("Edited text copied", edit_copied_line(copy_reason), "Copy", tone="muted",
                         drain=PASTE_HIDE,
                         tooltip={"terminal": "Terminals are copy-only (a pasted line break could run a command).",
                                  "moved": "Another app came to the front or the selection changed, so nothing was "
                                           "pasted."}.get(copy_reason, "Nothing could paste here.")
                         + " The edited text is on the clipboard.")
    if state == "edit-unchanged":
        return PillModel("Not changed", core.edit_reason_words(reason, op), "Result" if rejected else None,
                         tone="muted", drain=ERROR_HIDE,
                         tooltip="The text model's rewrite was refused — the text is unchanged."
                                 + (" Result copies the refused rewrite." if rejected else ""))
    if state == "edit-not-an-edit":
        return PillModel("That isn't an edit", "Try “make it shorter”", None, tone="muted", drain=ERROR_HIDE,
                         tooltip="Say how to change the selected text — a question or a command is refused.")
    if state == "edit-timeout":
        return PillModel("Edit took too long", f"Text unchanged · {timeout} s", "Retry", tone="error",
                         drain=ERROR_HIDE)
    if state == "edit-failed":
        if code == "no_text_model":
            return PillModel("No text model", "Set one in System → Text model · text unchanged", "Set Up", tone="error",
                             drain=ERROR_HIDE)
        detail = " ".join(str(message or "").split())
        return PillModel("Couldn't edit", detail or "text unchanged", "Retry", tone="error", drain=ERROR_HIDE)
    if state == "edit-no-selection":
        return PillModel("Select some text first", f"Then press {edit_key} and say the change", None, tone="muted",
                         drain=EDIT_NOTICE_HIDE)
    if state == "edit-secure":
        return PillModel("Can't edit a password field", "Nothing was read", None, tone="muted",
                         drain=EDIT_NOTICE_HIDE)
    if state == "edit-too-long":
        return PillModel("Selection too long to edit", "Max 20 000 characters", None, tone="muted",
                         drain=EDIT_NOTICE_HIDE)
    if state == "edit-no-tool":
        return PillModel("Can't read the selection", "Install wl-clipboard (or xclip on X11)", None, tone="muted",
                         drain=ERROR_HIDE)
    return None


def preview_markup(snapshot: dict | None, *, dim_all: bool = False,
                   limit: int = core.PREVIEW_PILL_CHARS) -> tuple[str, bool] | None:
    """#76-1 A: the words so far as Pango markup — settled words normal, still-changing words dimmed (all of them
    while paused or after release), the tail kept with `…`, and whether the paragraph reads right to left. None
    while there are no words (today's pill)."""
    if not snapshot or snapshot.get("state") not in ("live", "paused"):
        return None
    stable, tentative = core.preview_split(snapshot.get("stable", ""), snapshot.get("tentative", ""), limit)
    if not (stable or tentative):
        return None
    rtl = core.preview_direction(" ".join(p for p in (stable, tentative) if p)) == "rtl"
    dim = dim_all or snapshot.get("state") == "paused"
    parts = []
    if stable:
        text = GLib.markup_escape_text(stable)
        parts.append(f'<span alpha="{PREVIEW_DIM}">{text}</span>' if dim else text)
    if tentative:
        parts.append(f'<span alpha="{PREVIEW_DIM}">{GLib.markup_escape_text(tentative)}</span>')
    return " ".join(parts), rtl


def preview_note(snapshot: dict | None) -> str:
    """Line 2's note: `no preview` (refused, or stopped by an error), `preview paused` (the worker busy > 5 s)."""
    state = (snapshot or {}).get("state")
    if state == "failed":
        return "no preview"
    if state == "paused":
        return "preview paused"
    return ""


def assistant_step_title(step: str) -> str:
    """`summarising part 2 of 4` → `Summarising… part 2 of 4`; any other step capitalised with `…`."""
    words = " ".join(str(step or "").split()).split(" ", 1)
    if not words[0]:
        return "Working…"
    head = words[0][:1].upper() + words[0][1:]
    return f"{head}… {words[1]}" if len(words) > 1 and words[1] else f"{head}…"


def assistant_pill(state: str, *, reply=None, failure: dict | None = None, command: str = "", app_url: str = "",
                   can_retry: bool = False, speaking: dict | None = None) -> PillModel | None:
    """P8.1 item 4 (#75-4): the assistant's pill states. None when `state` is not one (the card draws the rest)."""
    if state == "assistant-speaking":
        voice = str((speaking or {}).get("voice") or "Voice")
        return PillModel("Reading aloud…", voice[:1].upper() + voice[1:], "Stop", drain=ASSISTANT_DWELL,
                         tooltip="Reading the answer aloud — Stop or Escape ends it.")
    if state == "thinking":
        said = quote_preview(command, 26) if command else "your question"
        if reply is not None and reply.status == "running" and reply.progress and reply.progress.get("step"):
            line = " · ".join(p for p in (reply.understood or said, short_model(reply.model) if reply.model else "")
                              if p)
            return PillModel(assistant_step_title(reply.progress["step"]), line, None, spinner=True, cancel=True,
                             tooltip="The assistant is working on it. × cancels.")
        return PillModel("Thinking…", (reply.understood if reply is not None and reply.understood else said), None,
                         spinner=True, cancel=True,
                         tooltip="The assistant is working on it. × cancels; nothing is pasted.")
    if state != "assistant-notice":
        return None
    retry = "Retry" if can_retry else None
    if failure is not None:
        code, detail = failure.get("code", ""), " ".join(str(failure.get("detail") or "").split())
        notices = {
            "no_text_model": ("Needs a text model", "Set one in the console", "Set Up", "error"),
            "assistant_off": ("The assistant is off", "Turn it on in the console", "Open", "muted"),
            "busy": ("The assistant is busy", "Try again in a moment", retry, "muted"),
            "expired": ("That question expired", "Ask again", None, "muted"),
            "used": ("That question expired", "Ask again", None, "muted"),
            "unknown_token": ("That question expired", "Ask again", None, "muted"),
            "not_found": ("That question expired", "The app restarted — ask again", None, "muted"),
            "unauthorized": ("Wrong password", "Check Settings → Password", "Open", "error"),
            "unreachable": ("Can't reach the app", host_port(app_url), retry, "error"),
            "timeout": ("The answer took too long", "Nothing changed", retry, "error"),
            "client_timeout": ("The answer took too long", "Nothing changed · 2:05", retry, "error"),
            "no_assistant_endpoint": ("No assistant in this app", "Update Whisper ASR to ask questions", None,
                                      "muted"),
            "text_too_long": ("I can't do that", "Try a shorter question", None, "muted"),
            "text_required": ("Nothing heard", "Press the key, ask, press it again", None, "muted"),
            "bad_request": ("I can't do that", "Try a shorter question", None, "muted"),
        }
        title, line, action, tone = notices.get(code, ("The assistant failed", detail or "Nothing changed", retry,
                                                       "error"))
        return PillModel(title, line, action, tone=tone, drain=ASSISTANT_NOTICE, tooltip=detail or None)
    if reply is None:
        return PillModel("The assistant failed", "Nothing changed", retry, tone="error", drain=ASSISTANT_NOTICE)
    said = " ".join(str(reply.answer or "").split()) or None
    if reply.status == "cancelled":
        return PillModel("Cancelled", said or "Nothing was done", None, tone="muted", drain=ASSISTANT_NOTICE)
    if reply.status == "refused":
        if reply.error_code == "no_match":
            return PillModel("Couldn't find it", said or "No recording has that name", None, tone="muted",
                             drain=ASSISTANT_NOTICE, tooltip=said)
        if reply.error_code == "no_provider":
            return PillModel("No document provider", "Add one in the console",
                             "Open" if reply.open_action else None, tone="muted", drain=ASSISTANT_NOTICE)
        return PillModel("I can't do that", "Try “summarise my last recording”", None, tone="muted",
                         drain=ASSISTANT_NOTICE, tooltip=said)
    detail = said or " ".join(str(reply.error_detail or "").split()) or None
    words = {"timeout": ("The answer took too long", "Nothing changed"),
             "model_failed": ("The text model failed", detail or "Nothing changed"),
             "bad_summary": ("Couldn't write a summary", "Nothing changed — try again"),
             "expired": ("That question expired", "Ask again")}
    title, line = words.get(reply.error_code or "", ("The assistant failed", detail or "Nothing changed"))
    return PillModel(title, line, None if reply.error_code == "expired" else retry, tone="error",
                     drain=ASSISTANT_NOTICE, tooltip=detail)


def _clock(seconds: float) -> str:
    seconds = max(0, int(-(-float(seconds) // 1)))
    return f"{seconds // 60}:{seconds % 60:02d}"


def answer_card(reply, *, can_speak: bool = False, shown_for: float = 0.0) -> dict | None:
    """#75-4 A: the answer / confirm / choose card as words and buttons (the AnswerCard window draws it).

    buttons: `(action, label, enabled, default, tooltip)`; action ∈ speak · open · copy · cancel · go. A documents
    or cloud Go is never the plain Return (Ctrl+Return or a click)."""
    if reply is None:
        return None
    if reply.status == "done":
        meta = " · ".join(p for p in (reply.model, reply.provider if reply.cloud else None,
                                      f"{reply.sec:.1f} s" if reply.sec is not None else None) if p)
        buttons = []
        reason = (reply.speech or {}).get("reason")
        if reply.has_speak or (reply.speech or {}).get("available") or reason in ("no_voice", "companion_offline"):
            help_text = ("Read the answer aloud" if can_speak else
                         COMPANION_OFFLINE_HELP if reason == "companion_offline" else NO_VOICE_HELP)
            buttons.append(("speak", "Read aloud", bool(can_speak), False, help_text))
        if reply.open_action:
            label = reply.open_action["label"]
            buttons.append(("open", label, True, False, f"{label} in the browser"))
        if reply.copy_text:
            buttons.append(("copy", "Copy", True, True, "Copy the answer — nothing is pasted (Return)"))
        numbered = len(reply.sources) > 1
        sources = []
        for index, source in enumerate(reply.sources[:5]):
            at = f" {core.mmss(source['t'])}" if source.get("t") is not None else ""
            sources.append(((f"[{index + 1}] " if numbered else "") + source["title"] + at, source["path"]))
        rtl = reply.rtl
        cloud = (f"Answered by {reply.provider or 'a cloud model'} (cloud): the matching transcript lines left this "
                 "machine. Audio stayed here.") if reply.cloud else None
        return {"kind": "answer", "title": reply.understood or "Answer", "meta": meta, "body": reply.answer or "",
                "rtl": rtl, "sources_label": "المصدر" if rtl else ("Sources" if len(sources) > 1 else "Source"),
                "sources": sources, "cloud": cloud, "buttons": buttons, "choices": [], "footer": None,
                "dwell": ASSISTANT_DWELL}
    if reply.status == "confirm":
        prompt = (reply.confirm or {}).get("prompt") or reply.answer or ""
        left = max(0.0, float((reply.confirm or {}).get("expires_sec") or core.ASSISTANT_TOKEN_SEC) - shown_for)
        question, go = {"documents": ("Generate documents?", "Generate"),
                        "summarise": ("Summarise this recording?", "Summarise"),
                        "record": ("Open the Record page?", "Open"),
                        "translate_transcript": ("Translate this transcript?", "Translate"),
                        "ask": ("Answer this question?", "Go")}.get(reply.intent or "", ("Go ahead?", "Go"))
        rtl = reply.rtl or core.text_direction(prompt) == "rtl"
        guarded = reply.intent == "documents" or reply.cloud or "(cloud" in prompt or "سحابي" in prompt
        meta = " · ".join(p for p in (reply.understood, f"expires in {_clock(left)}") if p)
        buttons = [("cancel", "Cancel", True, False, "Cancel — nothing is done (Escape)"),
                   ("go", go, True, not guarded,
                    f"{go} — click or press Ctrl+Return (it leaves this machine or costs money)" if guarded
                    else f"{go} (Return)")]
        return {"kind": "confirm", "title": prompt if rtl else question, "meta": meta, "body": "" if rtl else prompt,
                "rtl": rtl, "sources_label": "", "sources": [], "cloud": None, "buttons": buttons, "choices": [],
                "footer": None, "guarded": guarded, "dwell": max(1.0, left), "token": (reply.confirm or {}).get("token")}
    if reply.status == "choose":
        left = max(0.0, core.ASSISTANT_TOKEN_SEC - shown_for)
        choices = []
        for index, choice in enumerate(reply.choices[:3]):
            parts = choice["label"].split(" · ")
            choices.append((index + 1, parts[0], " · ".join(parts[1:]), choice["token"]))
        title = " ".join(str(reply.answer or "").split()) or "Which one?"
        return {"kind": "choose", "title": title, "meta": f"{len(choices)} recordings match · expires in {_clock(left)}",
                "body": "", "rtl": reply.rtl, "sources_label": "", "sources": [], "cloud": None,
                "buttons": [("cancel", "Cancel", True, False, "Cancel — nothing is done (Escape)")],
                "choices": choices, "footer": f"Press 1–{len(choices)}" if len(choices) > 1 else "Press 1",
                "dwell": max(1.0, left)}
    return None


def card_return_action(card: dict | None, shown_for: float, control: bool = False) -> str | None:
    """What Return (Ctrl+Return) does `shown_for` seconds after the card showed: nothing in the first 0.6 s."""
    if card is None or shown_for < core.ASSISTANT_RETURN_GUARD:
        return None
    if control and card.get("guarded"):
        return "go"
    for action, _label, enabled, default, _tip in card.get("buttons") or []:
        if default and enabled:
            return action
    return None


def retry_offer_pill() -> PillModel:
    """62b B2: after Apply changed App URL/Password while a failed take kept its audio (the Mac's own offer).

    The take is retried with the *current* settings; its language, mode and target stay frozen (option B).
    """
    return PillModel("Settings changed", "Retry the last take?", "Retry", drain=PASTE_HIDE,
                     tooltip="Retry with the new settings (the same language and mode).",
                     offer=True)


def pill_model(state: str, *, elapsed: float = 0.0, mode: str = "dictate",
               model: str = "large-v3-turbo", language: str = "auto", text: str = "",
               duration: float = 0.0, message: str = "", app_url: str = "",
               waiting: bool = False, auto_stopped: bool = False, quiet: float | None = None,
               paste_slow: bool = False,
               translate_target: str = core.DEFAULT_TRANSLATE_TARGET, cleaned: bool = False,
               fallback: str = "", fallback_reason: str = "", text_model: str = "",
               cleanup_retry: bool = False, phase_seconds: float = 0.0,
               mic_notice: str = "", edit: dict | None = None, assistant: dict | None = None,
               preview: dict | None = None) -> PillModel:
    """The drawn states plus the failure states, with the §7 copy (and 58d's clean-up states).

    `edit` (P8.1 item 3): the edit take's facts — preview, selection state, copy reason, refused rewrite, op, code,
    timeout, key, instruction."""
    model = _pill_model(state, elapsed=elapsed, mode=mode, model=model, language=language, text=text,
                        duration=duration, message=message, app_url=app_url, waiting=waiting,
                        auto_stopped=auto_stopped, quiet=quiet, paste_slow=paste_slow,
                        translate_target=translate_target, cleaned=cleaned, fallback=fallback,
                        fallback_reason=fallback_reason, text_model=text_model, cleanup_retry=cleanup_retry,
                        phase_seconds=phase_seconds, mic_notice=mic_notice, edit=edit, assistant=assistant)
    # P8.1 item 5 (#76-1 A): the words while listening; dimmed under Transcribing… until the final text is in.
    if preview and state in ("listening", "transcribing", "limit-reached"):
        model.preview = preview_markup(preview, dim_all=state != "listening")
        note = preview_note(preview)
        if state == "listening" and note and quiet is None:
            model.line2 = f"{model.line2} · {note}"
    return model


def _pill_model(state: str, *, elapsed: float, mode: str, model: str, language: str, text: str, duration: float,
                message: str, app_url: str, waiting: bool, auto_stopped: bool, quiet: float | None,
                paste_slow: bool, translate_target: str, cleaned: bool, fallback: str, fallback_reason: str,
                text_model: str, cleanup_retry: bool, phase_seconds: float, mic_notice: str, edit: dict | None,
                assistant: dict | None) -> PillModel:
    assistant = dict(assistant or {})
    asked = assistant_pill(state, reply=assistant.get("reply"), failure=assistant.get("failure"),
                           command=assistant.get("command", ""), app_url=app_url,
                           can_retry=bool(assistant.get("can_retry")), speaking=assistant.get("speaking"))
    if asked is not None:
        return asked
    if state == "listening" and mode == "assistant":
        return PillModel(core.mmss(elapsed), ASSISTANT_LINE if quiet is None else f"Ask · quiet {quiet:.1f} s",
                         "Stop", bars=True, cancel=True, tooltip="Ask about your recordings, then stop.")
    edit = dict(edit or {})
    edited = edit_pill(state, text=text, reason=edit.get("reason", ""), copy_reason=edit.get("copy_reason", ""),
                       rejected=bool(edit.get("rejected")), op=edit.get("op"), code=edit.get("code", ""),
                       message=message, timeout=edit.get("timeout", core.EDIT_TIMEOUT_DEFAULT),
                       edit_key=edit.get("key", "Meta+Alt+E"), phase_seconds=phase_seconds,
                       instruction=edit.get("instruction", ""))
    if edited is not None:
        return edited
    if state == "listening" and mode == "edit":
        preview = edit.get("preview") or ""
        second = f"Edit · {preview}" if preview else "Edit · reading the selection…"
        if quiet is not None:
            second = f"Edit · quiet {quiet:.1f} s"
        return PillModel(core.mmss(elapsed), second, "Stop", bars=True, cancel=True,
                         tooltip="Say how to change the selected text, then stop.")
    cleanup = cleanup_pill(state, text=text, fallback=fallback, fallback_reason=fallback_reason,
                           text_model=text_model, cleanup_retry=cleanup_retry,
                           phase_seconds=phase_seconds, cleaned=cleaned)
    if cleanup is not None:
        return cleanup
    if state == "listening":
        if mode == "translate":
            # 45d: the auto-stop count gets the tail of line 2, and while it runs the target name
            # is dropped: `Translate → Vietnamese · quiet 2.5 s` is 198 px against the 190 px line
            # the level slot and the Stop button leave (205 px at the 30 s setting), so Pango
            # ellipsised the countdown itself. `Translate · quiet 30.0 s` is 123 px.
            second = "Translate"
            if quiet is None:
                second += f" → {core.translate_target_name(translate_target)}"
        else:
            second = "Dictate"
            if language in LANGUAGE_NAMES:
                second += f" · {LANGUAGE_NAMES[language]}"
        if quiet is not None:                 # 45d: the auto-stop counts up before it fires
            second += f" · quiet {quiet:.1f} s"
        if mic_notice and quiet is None:      # 62d: a missing saved mic names the one actually used
            second = mic_notice
        return PillModel(core.mmss(elapsed), second, "Stop", bars=True, cancel=True)
    if state == "transcribing":
        if auto_stopped:
            second = f"Auto-stopped · {core.human_duration(duration)} of audio"
        elif waiting:
            second = "still waiting — the app is busy"
        else:
            second = f"{core.human_duration(duration)} of audio · {model}"
        return PillModel("Transcribing…", second, None, spinner=True)
    if state == "limit-reached":
        return PillModel("Limit reached", f"Transcribing {core.human_duration(duration)} of audio",
                         None, spinner=True)
    if state == "done-typed":
        return PillModel("Done · typed", quote_preview(text), "Copy", drain=DONE_HIDE)
    if state == "done-pasted":
        # The clipboard got it and an xdotool Ctrl+V was sent: a native Wayland window may ignore
        # that keystroke, so the quote, Copy and the 8 s error dwell (with the tooltip) stay.
        return PillModel("Done · pasted", quote_preview(text), "Copy", drain=PASTE_HIDE,
                         tooltip=PASTED_TOOLTIP)
    # 45f: the KDE portal asks for its grant while the app sits at rest. `Copy` only appears when
    # there is a transcript to copy, and the copy explains itself when the dialog opened behind us.
    if state == "paste-waiting":
        second = ("Still waiting — look behind this window" if paste_slow
                  else "Allow Whisper Dictate to paste")
        return PillModel("Waiting for permission…", second,
                         "Copy" if text else None, spinner=True, tone="muted")
    if state == "paste-denied":
        # The transcript is on the clipboard (D2), so nothing is lost: say what to do instead.
        return PillModel("Not allowed to paste", "Copied instead — press Ctrl+V",
                         "Copy" if text else None, tone="error", drain=PASTE_HIDE)
    if state == "done-copied":
        # 45g: line 1 names the one thing left to do, and 5 s is too short for a manual paste.
        return PillModel("Copied", "Press Ctrl+V to paste", "Copy", tone="muted", drain=PASTE_HIDE)
    if state == "nothing-heard":
        return PillModel("Nothing heard",
                         f"{core.human_duration(duration)} of audio — try again", "Retry",
                         tone="muted", drain=ERROR_HIDE)
    if state == "app-unreachable":
        return PillModel("Can't reach the app", host_port(app_url), "Retry", tone="error",
                         drain=ERROR_HIDE)
    if state == "wrong-password":
        return PillModel("Wrong password", "Check Settings → Password", "Open", tone="error",
                         drain=ERROR_HIDE)
    if state == "recorder-failed":
        return PillModel("Couldn't record", "pw-record didn't start", "Retry", tone="error",
                         drain=ERROR_HIDE)
    if state == "translate-failed":
        detail = " ".join(str(message or "").split())
        prefix = "Couldn't translate — "
        if detail.startswith(prefix):
            detail = detail[len(prefix):]
        return PillModel("Couldn't translate", detail or "the app didn't answer", "Retry",
                         tone="error", drain=ERROR_HIDE)
    if state == "first-run":
        return PillModel("Set up Whisper Dictate", "No config yet — two fields", "Open")
    if state == "recent-copied":
        # P8.1 item 1 (#72-4): a Recent Dictations row was clicked — copied, never pasted.
        return PillModel(message or "Copied", "Press Ctrl+V to paste", None, tone="muted",
                         drain=RECENT_COPIED_HIDE, tooltip="Copied to the clipboard — press Ctrl+V to paste")
    if state == "idle":
        return PillModel("", "", None)
    # A failure's reason is one line and the label ellipsises it at the line's width (234 px, ~36
    # characters); cutting it here as well only shortened what the tooltip could have carried.
    detail = " ".join(str(message or "").split())
    action = "Open" if state == "config-error" else "Retry"
    return PillModel("Failed", detail or "something went wrong", action, tone="error",
                     drain=ERROR_HIDE)


def source_host(base_url: str) -> str:
    """`localhost:1234` from a source's Base URL (`http://127.0.0.1:1234/v1` → `127.0.0.1:1234`)."""
    text = str(base_url or "").rstrip("/")
    for suffix in ("/api/v1", "/v1"):
        if text.endswith(suffix):
            text = text[:-len(suffix)]
            break
    return host_port(text)


# -- #61b: the text model picker ------------------------------------------------------------------------------
TEXT_MODEL_TITLES = {"lmstudio": "LM Studio", "ollama": "Ollama", "builtin": "Built-in", "cloud": "Cloud"}
TEXT_MODEL_MENU_HEIGHT = 340
# Owner, 30 Oct: GTK3 draws a popover as a child window of the settings window (`popover_realize` in
# gtkwindow.c), so anything wider than the window is cut at its edge and no scroll can bring it back. The
# popover's width is therefore requested explicitly from the window's own width, and kept `EDGE` clear of
# both sides; `min/max-content-width` cannot do this (they are only applied when the scroller has a
# scrollbar on that axis — `gtk_scrolled_window_measure` reads them under `hscrollbar_policy != NEVER`).
TEXT_MODEL_MENU_EDGE = 24          # the gap the popover keeps from the window's edge (design: `right:14px`)
TEXT_MODEL_MENU_WIDTH = 300        # its inner width when the window is wide enough (the #61b sheet's 300 px)
TEXT_MODEL_MENU_MIN_WIDTH = 200    # …and it never squeezes below this, even on a short screen
TEXT_MODEL_TTL_SEC = 60.0          # #61b: opening the menu again within a minute does not re-ask LM Studio


def text_model_menu_width(window_width) -> int:
    """The popover's inner width for a settings window this wide (see TEXT_MODEL_MENU_EDGE).

    Measured on the owner's 692 px client: 300 px inner + 30 px of GTK padding = 330 px, so the popover is
    362 px narrower than the window's usable width and GTK's own clamp (`popover_get_rect` in gtkwindow.c,
    which centres it on the button and then pins it inside the window) has nothing left to cut off.
    """
    width = int(window_width or 0)
    if width <= 0:
        return TEXT_MODEL_MENU_WIDTH
    return max(TEXT_MODEL_MENU_MIN_WIDTH, min(TEXT_MODEL_MENU_WIDTH, width - 2 * TEXT_MODEL_MENU_EDGE))


def text_model_menu_height(window_height) -> int:
    """The list's cap: the design's 340 px, or the window less its own two edges on a short screen."""
    height = int(window_height or 0)
    if height <= 0:
        return TEXT_MODEL_MENU_HEIGHT
    return max(160, min(TEXT_MODEL_MENU_HEIGHT, height - 2 * TEXT_MODEL_MENU_EDGE))


def text_model_cache_hit(fetched: float, has_lists: bool, now: float, refresh: bool = False,
                         ttl: float = TEXT_MODEL_TTL_SEC) -> bool:
    """Is the last menu answer still good? `Refresh List` (`refresh=True`) always says no."""
    if refresh or not has_lists or not fetched:
        return False
    return now - fetched < ttl


def text_model_label(state: dict | None) -> str:
    """The closed picker's text: the model id, or `Choose a model…`."""
    state = state if isinstance(state, dict) else {}
    model = str(state.get("model") or "")
    if not model:
        return "Choose a model…"
    if state.get("source") == "builtin":
        return f"{model} · Built-in"
    return model


def text_model_owns_source(state: dict | None) -> str:
    source = str((state or {}).get("source") or "lmstudio")
    return source if source in TEXT_MODEL_TITLES else "lmstudio"


def format_size(size_bytes) -> str:
    """`1.4 GB` from a byte count; `""` when it is unknown (the picker then shows only the context)."""
    try:
        value = float(size_bytes or 0)
    except (TypeError, ValueError):
        return ""
    if value <= 0:
        return ""
    return f"{value / (1024 ** 3):.1f} GB"


def format_context(tokens) -> str:
    try:
        value = int(tokens or 0)
    except (TypeError, ValueError):
        return ""
    if value <= 0:
        return ""
    return f"{round(value / 1024)}K"


def model_row_hint(row: dict) -> str:
    """`loaded · 15.6 GB · 128K` for one model row (the parts that are known, never an invented figure)."""
    parts = []
    if row.get("loaded"):
        parts.append("loaded")
    size = format_size(row.get("size_bytes"))
    if size:
        parts.append(size)
    context = format_context(row.get("context_tokens"))
    if context:
        parts.append(context)
    if row.get("installed") is False:
        parts.append("not downloaded")
    return " · ".join(parts)


def text_model_rows(state: dict | None, lists: dict | None, *, saved: dict | None = None) -> list[dict]:
    """The picker's rows: one header per source, its models, then Refresh and More Options (design #61b).

    `state` is `GET /api/textmodel`; `lists` maps a source to its `GET /api/textmodel/models` answer (None = not
    fetched yet). Cloud is never selectable (D3: dictation never sends the text to a cloud model); a Built-in row
    that is not installed stays visible and disabled, with `not downloaded` as its reason.
    """
    state = state if isinstance(state, dict) else {}
    lists = lists if isinstance(lists, dict) else {}
    saved = saved if isinstance(saved, dict) else state
    saved_source = text_model_owns_source(saved)
    saved_model = str(saved.get("model") or "")
    current = state
    rows: list[dict] = []

    def add_models(source: str) -> None:
        answer = lists.get(source)
        label = TEXT_MODEL_TITLES[source]
        if source == "ollama" and answer is None and source != saved_source:
            return                                   # design #61b: the Ollama block appears only when it answers
        builtin_block = current.get("builtin") if isinstance(current.get("builtin"), dict) else {}
        if source == "builtin" and isinstance(builtin_block.get("models"), list):
            models = [{"key": m.get("key") or m.get("id"), "name": m.get("label") or m.get("name"),
                       "installed": m.get("installed") is not False,
                       "size_bytes": m.get("size_bytes")} for m in builtin_block["models"]]
            answer = answer or {"running": builtin_block.get("available") is not False,
                                "models": []}          # the worker's own block is the list: no probe needed
        else:
            models = (answer or {}).get("models") or []
        running = (answer or {}).get("running", True)
        detail = (answer or {}).get("detail")
        if answer is not None and not running:
            if source == "ollama" and source != saved_source:
                return                               # it was never the saved source: no empty Ollama section
            rows.append({"kind": "header", "title": f"{label} · not running", "hint": detail or ""})
            return
        if source == "builtin":
            rows.append({"kind": "header", "title": f"{label} · on the worker"})
        else:
            base = str((answer or {}).get("base_url") or (current.get("base_url") if source == saved_source
                                                          else "") or "")
            rows.append({"kind": "header", "title": f"{label}{' · ' + source_host(base) if base else ''}"})
        if answer is None:
            rows.append({"kind": "item", "title": "Looking for models…", "enabled": False})
            return
        for model in models:
            key = str(model.get("key") or model.get("id") or "")
            name = str(model.get("name") or key)
            installed = model.get("installed") is not False
            checked = (source == saved_source and saved_model == key)
            rows.append({"kind": "item", "title": name, "hint": model_row_hint(model),
                         "enabled": bool(installed), "checked": checked,
                         "pick": {"source": source, "model": key}})
        if not models:
            rows.append({"kind": "item", "title": "No models found", "enabled": False})

    add_models("lmstudio")
    add_models("ollama")
    add_models("builtin")
    rows.append({"kind": "separator"})
    rows.append({"kind": "header", "title": "Cloud", "hint": "not used for dictation"})
    rows.append({"kind": "item", "title": "Cloud isn't used for dictation — pick a local model.",
                 "enabled": False})
    rows.append({"kind": "separator"})
    # An action row carries no `checked`/`pick`: it is always usable (C1 — the popover defaulted it disabled,
    # which made `Refresh List` and `More Options…` dead and `refresh=1` unreachable).
    rows.append({"kind": "action", "title": "Refresh List", "action": "refresh", "enabled": True})
    rows.append({"kind": "action", "title": "More Options in Text model…", "action": "wording",
                 "enabled": True})
    return rows


def text_model_line(state: dict | None, *, pending: dict | None = None, notice: str = "",
                    saved: dict | None = None) -> str:
    """The one line under the picker (design #61b states). `notice` is a ✓/⚠/⊗ sentence that outranks it."""
    if notice:
        return notice
    saved = saved if isinstance(saved, dict) else state
    state = state if isinstance(state, dict) else {}
    if pending:
        now = str((saved or {}).get("model") or "no model")
        return f"ⓘ Changes when you press Apply · now {now}"
    if state.get("state") == "unknown":
        return "⚠ Can't reach Whisper ASR (the app didn't answer)."
    if state.get("cloud") or state.get("source") == "cloud":
        return f"⚠ {CLEANUP_CLOUD_LINE}"
    if state.get("ready") and state.get("model"):
        context = format_context(state.get("context_tokens"))
        source = TEXT_MODEL_TITLES.get(str(state.get("source") or ""), "")
        tail = " · ".join(part for part in (source, f"{context} context" if context else "") if part)
        return f"● {state['model']}" + (f" · {tail}" if tail else "")
    if state.get("state") == "no-model" or not state.get("model"):
        return f"⚠ {CLEANUP_NO_MODEL_LINE}"
    return f"⚠ {state.get('reason') or 'The text model is not reachable.'}"


def text_model_put_body(pick: dict | None) -> dict | None:
    """The `PUT /api/textmodel` body for one pick; None when the pick cannot be saved from dictation (cloud)."""
    if not isinstance(pick, dict):
        return None
    source = str(pick.get("source") or "")
    model = str(pick.get("model") or "")
    if source in ("lmstudio", "ollama") and model:
        return {"source": source, "model": model}
    if source == "builtin" and model:
        return {"source": "builtin", "builtin_model": model}
    return None


