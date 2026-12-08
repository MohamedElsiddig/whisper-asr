#!/usr/bin/env python3
"""NEW side: render the built GTK 4 windows (sample data, no server) to PNG at 2×, light or dark.

    python3 -I shoot_gtk4.py <out-dir> <light|dark>

Runs in the test image on a private broadwayd. Writes <surface>-<theme>.png per surface."""
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "tests"))
import _paths  # noqa: E402,F401
import render_util  # noqa: E402

OUT, THEME = sys.argv[1], sys.argv[2]
PROC, _DISPLAY = render_util.start_broadway()
if PROC is None:
    print("no broadwayd", file=sys.stderr)
    raise SystemExit(2)

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk  # noqa: E402

import sample  # noqa: E402
from dictate_gtk4 import tls  # noqa: E402
from dictate_gtk4.ui import widgets as w  # noqa: E402
from dictate_gtk4.ui.welcome import WelcomeWindow, trust_dialog  # noqa: E402
from dictate_gtk4.ui.window import MainWindow  # noqa: E402

Adw.init()
w.load_css()
render_util.no_animations()
Adw.StyleManager.get_default().set_color_scheme(
    Adw.ColorScheme.FORCE_DARK if THEME == "dark" else Adw.ColorScheme.FORCE_LIGHT)
os.makedirs(OUT, exist_ok=True)
SIZE = (860, 720)


class App(Adw.Application):
    pass


app = App(application_id="com.whisperasr.Dictate.Shots")
app.register(None)


def window(server=None, items=None, url=sample.HOST_URL, size=SIZE):
    home = tempfile.mkdtemp(prefix="wd4-shot-")
    ctl, creds = sample.make_controller(home, server=server, url=url)
    win = MainWindow(app, ctl, creds, history_load=sample.history_load(items), history_act=sample.history_act([]),
                     mic_sources=sample.MICS, background=False)
    win.set_default_size(*size)
    win.present()
    render_util.pump(0.4)
    return win


def shoot(widget, name):
    render_util.pump(0.5)
    size = render_util.save_png(widget, os.path.join(OUT, f"{name}-{THEME}.png"))
    print(f"{name}-{THEME}.png {size[0]}x{size[1]}")


main = window()
for key in ("connection", "shortcuts", "language", "cleanup", "recording", "paste", "access"):
    main.show_page(key)
    shoot(main, f"settings-{key}")
main.show_page("calls")
shoot(main, "settings-calls")
scroller = main.content_stack.get_child_by_name("calls")      # Broadway caps the window at 768 px: scroll capture
while not isinstance(scroller, Gtk.ScrolledWindow):
    scroller = scroller.get_first_child()
scroller.get_vadjustment().set_value(scroller.get_vadjustment().get_upper())
shoot(main, "settings-calls-end")
main.controller.calls._detect_available = False         # no pactl: the "Can't see meeting apps" row
main.show_page("calls")
shoot(main, "settings-calls-no-pactl")
main.show_page("history")
render_util.pump(0.3)
main.history.open_first()
shoot(main, "history")
main.close()

empty = window(items=[])
empty.show_page("history")
shoot(empty, "history-empty")
empty.close()

keyed = window(server=sample.SERVER_KEY)
keyed.show_page("cleanup")
shoot(keyed, "settings-cleanup-key")
keyed.show_page("connection")
shoot(keyed, "settings-connection-paired")
keyed.close()

fresh = window(url="http://127.0.0.1:8010")
fresh.controller.config.exists = False
welcome = WelcomeWindow(fresh, background=False)
welcome.set_default_size(640, 620)
welcome.server.set_text("https://gpu-laptop.local:8443")
welcome.code.set_text("KXPT7M3Q")
welcome.present()
welcome.set_focus(None)
shoot(welcome, "welcome")
issue = tls.Issue("untrusted", "https://gpu-laptop.local:8443", sample.FINGERPRINT, subject="gpu-laptop.local")
dialog = trust_dialog(issue, lambda _i: None, parent=welcome)
dialog.present(welcome)
render_util.pump(1.6)
shoot(welcome, "welcome-trust")
dialog.force_close()
welcome.show_paired("Work laptop", "wak_k3x9…")
shoot(welcome, "welcome-paired")
changed = tls.Issue("changed", "https://gpu-laptop.local:8443", tls.Fingerprint(b"\x7a" * 32),
                    pinned=sample.FINGERPRINT)
dialog = trust_dialog(changed, lambda _i: None, parent=welcome)
dialog.present(welcome)
render_util.pump(1.6)
shoot(welcome, "welcome-changed")
dialog.force_close()

narrow = window(size=(390, 760))
narrow.show_page("history")
narrow.split.set_show_content(True)
render_util.pump(0.5)
shoot(narrow, "history-narrow")

# P8.2 part 2: the pill surface as a plain window (Broadway has no layer-shell), one shot per approved state.
from dictate_gtk4.ui import pill_view  # noqa: E402

pill_ctl, _creds = sample.make_controller(tempfile.mkdtemp(prefix="wd4-pill-"))
pill_ctl.config.language = "en"                         # the mockup's `Dictate · English`
surface = pill_ctl.surface = pill_view.LayerShellPill(pill_ctl, None)
for scene, fields in sample.pill_scenes():
    sample.show_scene(pill_ctl, fields)
    shoot(surface, f"pill-{scene}")
call_surface = pill_view.LayerShellPill(sample.CallSurfaceController(), None)      # P5 S10 call states
for scene, view in sample.call_scenes():
    sample.show_call(call_surface, view)
    shoot(call_surface, scene)
render_util.stop(PROC)
