"""The floating pill (spec §2 row 2, `mini-gtk4-pill`), pure half: the notice filter and the layer-shell decision.

Spike 1 (LAPTOP-B, 11 Nov) passed on Plasma 6 Wayland: gtk4-layer-shell from Python works when the library is
preloaded (`LD_PRELOAD=/usr/lib/libgtk4-layer-shell.so`, typelib `Gtk4LayerShell-1.0`). The launcher re-runs itself
with that preload when the library exists (`preload_env`), so the autostart entry, the .desktop file and a hand start
all get it. The surface itself is `ui/pill_view.LayerShellPill` (OVERLAY layer, bottom anchor, margin 72, keyboard
NONE except while the answer card shows, exclusive zone 0, namespace `whisper-dictate-pill`, no set_monitor).

Without the library the app keeps part 1's fallback: no pill, the tray icon per state and notifications
(`NotifyPill`). Errors are notified in both modes (the pill shows them 8 s as well); never the transcript.
"""
from __future__ import annotations

import dataclasses
import os

import dictate_core as core

from . import gtk3_helpers as g3

LAYER_SHELL_LIB = "libgtk4-layer-shell.so"
# shortcut: Arch's path only (the owner's laptop, spike 1); add Debian's multiarch .so.0 if another distro needs it.
LAYER_SHELL_SO = "/usr/lib/libgtk4-layer-shell.so"
NAMESPACE = "whisper-dictate-pill"
MARGIN = 72


@dataclasses.dataclass
class PillModel:
    """What the pill shows for one state (the GTK 3 `pill_model` fields the GTK 4 surface needs)."""
    state: str
    line1: str = ""
    line2: str = ""
    accessible_name: str = "Whisper Dictate"


def layer_shell_preloaded(environ=None) -> bool:
    """The launcher must preload the library before libwayland (spec §3 Pill placement)."""
    env = os.environ if environ is None else environ
    return LAYER_SHELL_LIB in (env.get("LD_PRELOAD") or "")


def placement(environ=None) -> str:
    """'layer-shell' when it can work (KDE Wayland + preload), else 'none' (GNOME dropped: no fallback window)."""
    env = os.environ if environ is None else environ
    wayland = bool(env.get("WAYLAND_DISPLAY"))
    return "layer-shell" if wayland and layer_shell_preloaded(env) else "none"


def preload_env(environ=None, exists=os.path.exists) -> dict | None:
    """The environment to re-run the launcher with (layer-shell preloaded), or None: already preloaded, not a
    Wayland session, or the library is not installed (then the app falls back to notifications)."""
    env = dict(os.environ if environ is None else environ)
    if layer_shell_preloaded(env) or not env.get("WAYLAND_DISPLAY") or not exists(LAYER_SHELL_SO):
        return None
    env["LD_PRELOAD"] = " ".join(p for p in (env.get("LD_PRELOAD", ""), LAYER_SHELL_SO) if p)
    return env


def without_preload(value: str) -> str:
    """LD_PRELOAD minus the layer-shell library: the app's children (wl-copy, the browser, pw-play) must not load it."""
    return " ".join(p for p in str(value or "").split() if LAYER_SHELL_LIB not in p)


class NotifyPill:
    """The notice filter: `show()` forwards errors to the notifier (with or without the layer-shell pill)."""

    # States that need no notification: a paste, or a copy the engine already announced ("press Ctrl+V").
    QUIET_STATES = ("idle", "busy", "listening", "transcribing", "done-typed", "done-pasted", "done-copied",
                    "paste-denied", "done-copied-raw", "done-edited")

    def __init__(self, notify):
        self._notify = notify
        self.shown: PillModel | None = None

    def show(self, model: PillModel) -> None:
        self.shown = model
        if model.state not in self.QUIET_STATES and model.line1:
            self._notify(f"{model.line1}{' — ' + model.line2 if model.line2 else ''}")

    def hide(self) -> None:
        self.shown = None


# --------------------------------------------------------------------------- P5 S10 calls (#80-1/2/3 A, Mac parity)
CALL_REMINDER = "Let everyone know you're recording."
CALL_NOTICE_TITLE = "Before you record other people"
CALL_NOTICE_SMALL = ("Whisper Dictate never joins the call or announces anything in it. Asked once: it counts on this "
                     "computer, the Mac app and the console.")
CALL_BLOCKED = "Sign in with the password to record calls"
CALL_AUTO_STOP = 120                              # CallMachine autoStop: Call ended? stops by itself after 2 min


def _call_line(view) -> str:
    """`Teams · Q4 launch sync · 10:00–10:45` / `Google Chrome is using the microphone` / the manual call's line."""
    app, title = view.get("app"), view.get("title")
    if app is None:
        return title or "Records your mic and everything this computer plays"
    if app.get("is_browser") and not title:
        return f"{app['name']} is using the microphone"
    return " · ".join(p for p in (app["name"], title, view.get("when") if title else None) if p)


def _call_card(view) -> dict:
    """The prompt / one-time notice as an `answer_card`-shaped dict (CardView draws it on the pill surface)."""
    app, notice, blocked = view.get("app"), view["state"] == "notice", bool(view.get("blocked"))
    cloud = view.get("cloud")
    if cloud:
        name = cloud if isinstance(cloud, str) else "A cloud worker"
        cloud = f"{name} (cloud) transcribes it — the call audio leaves this computer."
    record = "● I understand · Record" if notice else "● Record…" if view.get("first_time") else "● Record"
    card = {"kind": "call-notice" if notice else "call-prompt", "avatar": app["name"] if app else None,
            "title": "Record this call?" if app else "Record a call", "meta": _call_line(view),
            "warning": cloud, "blocked": CALL_BLOCKED if blocked else None, "accent": record}
    if notice:
        card.update(title=CALL_NOTICE_TITLE, body=view.get("consent_text") or "",
                    footer=CALL_NOTICE_SMALL, warning=None)
        # No Return on the notice (Mac review W3): a stray Return must not acknowledge consent; `accent` paints it.
        card["buttons"] = [("cancel", "Cancel", True, False, "Don't record (Escape)"),
                           ("understand", record, not blocked, False, "Record — you won't be asked again")]
        return card
    card["footer"] = CALL_REMINDER
    if app:
        card["menu"] = [("notThisCall", "Not This Call"), ("never", f"Never for {app['name']}"),
                        ("settings", "Calls Settings…")]
    card["buttons"] = [("notNow", "Not now" if app else "Cancel", True, False, "Don't record this call (Escape)"),
                       ("record", record, not blocked, True, "Record this call (Return)")]
    return card


def call_words(view) -> tuple:
    """(PillModel | None, card | None) for the call view (`calls.CallController.view()`); (None, None) when idle."""
    view = view or {}
    state = view.get("state", "idle")
    if state in ("prompt", "notice"):
        return None, _call_card(view)
    app = view.get("app") or {}
    if state == "recording":
        t = core.mmss(view.get("elapsed") or 0)
        line2 = " · ".join(p for p in (view.get("title"), app.get("name")) if p) or "Your mic and this computer's sound"
        warning = view.get("warning")
        if warning == "othersSilent":
            return g3.PillModel(f"{t} · Call", "Others are silent", "Stop", bars=True, action2="Fix",
                                tooltip="Nothing is heard from the meeting app — check Call audio in Settings"), None
        if warning == "micQuiet":
            return g3.PillModel(f"{t} · Call", "Your mic is quiet", "Stop", bars=True, action2="Mark",
                                tooltip="Your microphone is quiet — check it is the one you speak into"), None
        return g3.PillModel(f"{t} · Call", line2, "Stop", bars=True, action2="Mark"), None
    if state == "callEnded":
        left = max(0, CALL_AUTO_STOP - (view.get("ended_for") or 0))
        return g3.PillModel("Call ended?", f"{app.get('name') or 'The call'} left · stops in {core.mmss(left)}",
                            "Keep", action2="Stop", tooltip="Stops by itself after 2 minutes"), None
    if state == "uploading":
        return g3.PillModel("Uploading the call…", "Kept until it's in", spinner=True), None
    if state == "done":
        return g3.PillModel(f"Transcribing {view.get('title') or 'the call'}", "In Whisper ASR", "Open"), None
    if state == "failed":
        # Mac CallPill wording: "Kept on this computer" always fits; the (often long) reason goes in the tooltip.
        reason = (view.get("reason") or "").strip()
        return g3.PillModel("Upload failed", "Kept on this computer", "Retry", tone="error", cancel=True, offer=True,
                            tooltip=f"{reason[:1].upper()}{reason[1:]} — Retry uploads it again" if reason else None), None
    return None, None
