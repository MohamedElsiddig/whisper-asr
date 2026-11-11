#!/usr/bin/env python3
"""CURRENT side: the real GTK 3 Settings window (`dictate/linux/whisper-dictate`, untouched) shown on a private Xvfb at
GDK_SCALE=2 (the app's own X11 backend) with the same [sample] values as the NEW side, one window per page, read back
from the X server. No window manager runs, so there is no title bar (Plasma draws it on KDE).

    GTK_THEME=Adwaita[:dark] python3 -I shoot_gtk3.py <out-dir> <light|dark>

The server calls are stubbed (connected · large-v3-turbo · 42 ms, the sample text model): no network."""
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
LINUX = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, LINUX)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "tests"))
OUT, THEME = sys.argv[1], sys.argv[2]
home = tempfile.mkdtemp(prefix="wd3-shot-")
os.environ.update(HOME=home, XDG_CONFIG_HOME=os.path.join(home, ".config"),
                  XDG_STATE_HOME=os.path.join(home, ".local/state"), XDG_DATA_HOME=os.path.join(home, ".local/share"))
import subprocess  # noqa: E402
import time  # noqa: E402

PROC = subprocess.Popen(["Xvfb", ":91", "-screen", "0", "2400x2000x24", "-nolisten", "tcp"],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
time.sleep(1.0)
os.environ.update(DISPLAY=":91", GDK_BACKEND="x11", GDK_SCALE="2")
os.environ.pop("WAYLAND_DISPLAY", None)

import test_whisper_dictate as t3  # noqa: E402

app = t3.app_module()
core = app.core
Gtk, Gdk = app.Gtk, app.Gdk

core.test_connection = lambda config, timeout=5: {"ok": True, "reason": "ok", "model": "large-v3-turbo", "ms": 42,
                                                  "message": ""}
core.text_model_status = lambda config: {"state": "ready", "model": "sample-7b-instruct", "source": "LM Studio"}
core.gpu_policy = lambda config: "smart"
app.app_json = lambda config, path, body=None, timeout=5, method=None: (
    200, {"installed": True, "autostart": True, "shortcut_mode": "toggle"}, "")


def settle(rounds=80):
    for _ in range(rounds):
        while Gtk.events_pending():
            Gtk.main_iteration()
    Gdk.Display.get_default().sync()


config = core.Config(app_url="https://gpu-laptop.local:8443", password="sample-password", model="large-v3-turbo",
                     language="auto", translate_target="ar", cleanup="on", cleanup_style="light")
os.makedirs(os.path.dirname(core.config_path()), mode=0o700, exist_ok=True)
config.save()
os.makedirs(os.path.dirname(core.shortcuts_state_path()), mode=0o700, exist_ok=True)
with open(core.shortcuts_state_path(), "w", encoding="utf-8") as handle:
    handle.write('{"mode": "toggle", "requested": "toggle", "chords": {"dictate": "Meta+Ctrl+D", '
                 '"translate": "Meta+Alt+T"}, "hold_available": true}\n')
os.chmod(core.shortcuts_state_path(), 0o600)
os.makedirs(OUT, exist_ok=True)

# The app's own sheet (#55c-gtk), as DictateApp._load_css loads it — the light or dark status pair.
settings = Gtk.Settings.get_default()
settings.set_property("gtk-application-prefer-dark-theme", THEME == "dark")
provider = Gtk.CssProvider()
provider.load_from_data(app.style_css(THEME == "dark").encode("utf-8"))
Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

for page in ("connection", "shortcuts", "language", "cleanup", "recording", "paste", "access"):
    owner = t3.FakeWindowApp(core.Config.load())
    owner.paste_state = "ready"
    window = app.SettingsWindow(owner)
    if window.stack.get_child_by_name(page) is None:
        names = [window.stack.child_get_property(c, "name") for c in window.stack.get_children()]
        raise SystemExit(f"no GTK 3 page {page!r}: {names}")
    window.stack.set_visible_child_name(page)
    window.present()
    settle()
    window.move(0, 0)
    settle()
    time.sleep(0.3)
    settle()
    gdk_window = window.get_window()
    width, height = gdk_window.get_width(), gdk_window.get_height()
    pixbuf = Gdk.pixbuf_get_from_window(gdk_window, 0, 0, width, height)
    pixbuf.savev(os.path.join(OUT, f"gtk3-settings-{page}-{THEME}.png"), "png", [], [])
    print(f"gtk3-settings-{page}-{THEME}.png {pixbuf.get_width()}x{pixbuf.get_height()}")
    window.destroy()
    settle(10)
PROC.terminate()
