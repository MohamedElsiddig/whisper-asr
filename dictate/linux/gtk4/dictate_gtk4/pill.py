"""STUB — the floating pill (spec §2 row 2, `mini-gtk4-pill`): a libadwaita `.osd` capsule on a gtk4-layer-shell
overlay surface (layer OVERLAY, anchor bottom, margin 72, keyboard interactivity NONE, exclusive zone 0).

Waits for LAPTOP SPIKE 1 (docs/LINUX-GTK4-HANDOFF.md): does `gi.require_version("Gtk4LayerShell", "1.0")` work from
Python on KWin with `LD_PRELOAD=libgtk4-layer-shell.so` in the launcher, is the surface above full-screen apps and never
focused? Until then the app has NO pill: the tray icon changes per state (listening / transcribing / cleaning / error)
and errors arrive as notifications (`Gio.Notification`, never the transcript).

`PillModel` is the interface the real surface will draw; `NotifyPill` is the stand-in the app uses today.
"""
from __future__ import annotations

import dataclasses
import os

LAYER_SHELL_LIB = "libgtk4-layer-shell.so"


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


class NotifyPill:
    """Today's stand-in: nothing on screen; `show()` forwards errors to the notifier. Swap for `LayerShellPill`."""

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

    @property
    def visible(self) -> bool:
        return False                                     # nothing is drawn: callers settle results at once


class LayerShellPill:                                    # pragma: no cover — LAPTOP SPIKE 1
    """Placeholder for the real surface (Gtk.Window + Gtk4LayerShell + `.osd` CSS + bars draw func)."""

    def __init__(self, *_args, **_kwargs):
        raise NotImplementedError("the layer-shell pill waits for P12 spike 1 on the laptop")
