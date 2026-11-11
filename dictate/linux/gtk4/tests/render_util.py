"""Headless GTK 4 for the render probe and the captures: a private broadwayd (no X, no Wayland) and a widget → PNG
snapshot through the Cairo renderer at any scale. Import BEFORE Gtk: it sets GDK_BACKEND/BROADWAY_DISPLAY."""
import os
import shutil
import socket
import subprocess
import time

BASE = 8080


def _port_free(number: int) -> bool:
    probe = socket.socket()
    try:
        probe.bind(("127.0.0.1", BASE + number))
        return True
    except OSError:
        return False
    finally:
        probe.close()


def start_broadway(binary_name: str = "gtk4-broadwayd"):
    """(process, display) or (None, None). Sets GDK_BACKEND=broadway + BROADWAY_DISPLAY for this process."""
    binary = shutil.which(binary_name)
    if binary is None:
        return None, None
    for number in range(60, 80):
        if not _port_free(number):
            continue
        proc = subprocess.Popen([binary, f":{number}"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(0.6)
        if proc.poll() is None:
            os.environ["GDK_BACKEND"] = "broadway"
            os.environ["BROADWAY_DISPLAY"] = f":{number}"
            return proc, f":{number}"
    return None, None


def stop(proc) -> None:
    if proc is not None and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


def no_animations() -> None:
    """Broadway's frame clock does not run without a browser attached: transitions would never finish."""
    from gi.repository import Gtk
    settings = Gtk.Settings.get_default()
    if settings is not None:
        settings.set_property("gtk-enable-animations", False)


def pump(seconds: float = 0.3) -> None:
    from gi.repository import GLib
    context = GLib.MainContext.default()
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        while context.pending():
            context.iteration(False)
        time.sleep(0.01)


def snapshot_texture(widget, scale: float = 2.0):
    """The widget as drawn now, rendered by a Cairo renderer at `scale` (2.0 = HD). Returns a Gdk.Texture."""
    import gi
    gi.require_version("Graphene", "1.0")
    gi.require_version("Gsk", "4.0")
    from gi.repository import Graphene, Gsk, Gtk
    width, height = widget.get_width(), widget.get_height()
    if width <= 0 or height <= 0:
        return None
    paintable = Gtk.WidgetPaintable.new(widget)
    snap = Gtk.Snapshot()
    snap.scale(scale, scale)
    paintable.snapshot(snap, width, height)
    node = snap.to_node()
    if node is None:
        return None
    renderer = Gsk.CairoRenderer()
    display = widget.get_display()
    if hasattr(renderer, "realize_for_display"):
        renderer.realize_for_display(display)
    else:
        renderer.realize(None)
    rect = Graphene.Rect().init(0, 0, width * scale, height * scale)
    texture = renderer.render_texture(node, rect)
    renderer.unrealize()
    return texture


def save_png(widget, path: str, scale: float = 2.0, tries: int = 20) -> tuple[int, int]:
    texture = None
    for _ in range(tries):                     # a page built a moment ago has no frame yet: wait for one
        texture = snapshot_texture(widget, scale)
        if texture is not None:
            break
        pump(0.1)
    if texture is None:
        return 0, 0
    texture.save_to_png(path)
    return texture.get_width(), texture.get_height()
