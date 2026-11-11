"""Whisper Dictate for Linux — the GTK 4 + libadwaita app (P12, design `p12-gtk4-mini-app`, decisions P12-1/P12-2).

KDE Plasma 6 only (owner, 11 Nov). It sits beside the GTK 3 app (`dictate/linux/whisper-dictate`, untouched) and reuses
`dictate_core.py`, `paste_portal.py` and `dictate_evdev.py` unchanged. Pure modules (no Gtk import) are unit-tested in
Docker; the `ui` package is the only place that imports Gtk 4 / Adw.

Stubs waiting for the laptop spikes (docs/LINUX-GTK4-HANDOFF.md): `pill.py` (gtk4-layer-shell) and
`shortcuts_portal.py` (org.freedesktop.portal.GlobalShortcuts).
"""

VERSION = "1.1.0"
CLIENT_NAME = "linux"
APP_ID = "com.whisperasr.Dictate"
