"""STUB — global shortcuts through `org.freedesktop.portal.GlobalShortcuts` (spec §3 Global shortcuts).

Waits for LAPTOP SPIKE 2 (docs/LINUX-GTK4-HANDOFF.md): on Plasma 6 Wayland, does the portal deliver `Activated` AND
`Deactivated` for a bound chord, so Hold to talk works without the input group? Until that is proven on the laptop the
app keeps today's two working paths, both through the shared core:

  * Press mode chords: KDE custom commands (`whisper-dictate --toggle` / `--translate` / `--edit` / `--assistant`, or the
    same verbs on `whisper-dictate-gtk4`) → the command socket `core.CommandServer` this app owns.
  * Hold mode and single keys (Right Ctrl / Right Alt): `dictate_evdev.EvdevListener` (needs the input group).

What is real here: the request the spike will send (`bind_request`, pure, tested) and the interface the app calls.
`PortalShortcuts.available()` is False, so nothing in the app depends on the portal yet.
"""
from __future__ import annotations

from gi.repository import GLib

PORTAL = "org.freedesktop.portal.Desktop"
PATH = "/org/freedesktop/portal/desktop"
IFACE = "org.freedesktop.portal.GlobalShortcuts"

ACTIONS = (("dictate", "Dictate"), ("translate", "Translate"), ("edit", "Edit selection"),
           ("assistant", "Ask assistant"))
_PORTAL_KEYS = {"Meta": "LOGO", "Ctrl": "CTRL", "Alt": "ALT", "Shift": "SHIFT"}


def preferred_trigger(chord: str) -> str:
    """`Meta+Ctrl+D` → `LOGO+CTRL+d` (the XDG shortcuts spec's trigger syntax; only a hint — KDE asks the user)."""
    parts = [p.strip() for p in str(chord or "").split("+") if p.strip()]
    if not parts:
        return ""
    mods = [_PORTAL_KEYS.get(p, p.upper()) for p in parts[:-1]]
    key = parts[-1]
    return "+".join(mods + [key.lower() if len(key) == 1 else key])


def bind_request(chords: dict) -> list:
    """The `a(sa{sv})` list for BindShortcuts: one entry per action, description + preferred_trigger."""
    out = []
    for action, description in ACTIONS:
        options = {"description": GLib.Variant("s", description)}
        trigger = preferred_trigger(chords.get(action, ""))
        if trigger:
            options["preferred_trigger"] = GLib.Variant("s", trigger)
        out.append((action, options))
    return out


class PortalShortcuts:
    """The interface the app will use once spike 2 passes. Every method is a no-op until then."""

    def __init__(self, on_pressed=None, on_released=None, logger=None):
        self.on_pressed = on_pressed
        self.on_released = on_released
        self.logger = logger or (lambda _m: None)

    def available(self) -> bool:
        return False                                     # STUB: flip after LAPTOP SPIKE 2

    def bind(self, chords: dict) -> bool:                # CreateSession → BindShortcuts(bind_request(chords))
        self.logger("shortcuts portal: not wired yet (P12 spike 2)")
        return False

    def configure(self) -> bool:                         # ConfigureShortcuts (portal v2) — the Change… button
        return False

    def close(self) -> None:
        return None
