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
