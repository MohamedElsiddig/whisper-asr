"""Whisper Dictate for Linux — the GTK 4 + libadwaita app (P12, design `p12-gtk4-mini-app`, decisions P12-1/P12-2).

KDE Plasma 6 only (owner, 11 Nov). It sits beside the GTK 3 app (`dictate/linux/whisper-dictate`, untouched) and reuses
`dictate_core.py`, `paste_portal.py` and `dictate_evdev.py` unchanged. Pure modules (no Gtk import) are unit-tested in
Docker; the `ui` package is the only place that imports Gtk 4 / Adw.

P8.2 part 2 (after both laptop spikes passed, docs/plans/LINUX-GTK4-HANDOFF.md): the pill on gtk4-layer-shell
(`pill.py`, `ui/pill_view.py`) and global shortcuts through org.freedesktop.portal.GlobalShortcuts
(`shortcuts_portal.py`).
"""

VERSION = "1.1.0"
CLIENT_NAME = "linux"
APP_ID = "com.whisperasr.Dictate"
