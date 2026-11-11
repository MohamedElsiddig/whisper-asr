"""Small libadwaita helpers shared by the pages. libadwaita owns colours and contrast (spec §3: the 55c-gtk CSS and its
colour tables are dropped); the only app CSS is layout: the status dot, monospace fingerprints and the history cards."""
from __future__ import annotations

import os

from gi.repository import Adw, Gdk, Gtk, Pango

APP_CSS = """
.wd-dot { font-size: 9px; }
.wd-mono { font-family: monospace; }
.wd-fingerprint { font-family: monospace; font-size: 15px; padding: 10px 16px; border-radius: 12px; }
.wd-take-text { padding: 10px 12px; border-radius: 10px; }
.wd-sidebar-status { margin-top: -2px; }
.wd-welcome-icon { border-radius: 18px; padding: 14px; background: @accent_bg_color; color: @accent_fg_color; }
.wd-meta { font-size: 0.9em; }
.wd-failed-title { color: @error_color; }
"""

ADW_HAS_TOGGLE_GROUP = hasattr(Adw, "ToggleGroup")      # libadwaita ≥ 1.7


APP_ICON = "whisper-dictate-idle-symbolic"
# A hicolor-layout theme dir: GTK only recolours (symbolic) icons found in a theme, not loose files in a search path.
# whisper-dictate-idle-symbolic.svg is a copy of dictate/linux/icons' (the GTK 3 app's own copy stays untouched).
ICONS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "icons")


def app_icon() -> str:
    """The app's own waveform glyph (dictate/linux/icons) when the icon theme can find it, else the stock mic."""
    display = Gdk.Display.get_default()
    if display is not None and Gtk.IconTheme.get_for_display(display).has_icon(APP_ICON):
        return APP_ICON
    return "audio-input-microphone-symbolic"


def load_css() -> None:
    display = Gdk.Display.get_default()
    if display is None:
        return
    theme = Gtk.IconTheme.get_for_display(display)
    if os.path.isdir(ICONS_DIR) and ICONS_DIR not in theme.get_search_path():
        theme.add_search_path(ICONS_DIR)                 # wd-translate-symbolic, the app's waveform glyph
    provider = Gtk.CssProvider()
    provider.load_from_string(APP_CSS) if hasattr(provider, "load_from_string") else \
        provider.load_from_data(APP_CSS.encode("utf-8"), -1)
    Gtk.StyleContext.add_provider_for_display(display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)


def label(text: str = "", *, css=(), xalign: float = 0.0, wrap: bool = False, ellipsize: bool = False,
          selectable: bool = False) -> Gtk.Label:
    widget = Gtk.Label(label=text, xalign=xalign)
    for name in css:
        widget.add_css_class(name)
    if wrap:
        widget.set_wrap(True)
        widget.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
    if ellipsize:
        widget.set_ellipsize(Pango.EllipsizeMode.END)
        widget.set_single_line_mode(True)
    if selectable:
        widget.set_selectable(True)
    return widget


def button(text: str = "", *, icon: str = "", css=(), tooltip: str = "", on_click=None, valign=Gtk.Align.CENTER):
    widget = Gtk.Button(label=text) if text else Gtk.Button(icon_name=icon)
    if text and icon:
        content = Adw.ButtonContent(label=text, icon_name=icon)
        widget.set_child(content)
    for name in css:
        widget.add_css_class(name)
    if tooltip:
        widget.set_tooltip_text(tooltip)
    if not text and tooltip:
        widget.update_property([Gtk.AccessibleProperty.LABEL], [tooltip])
    widget.set_valign(valign)
    if on_click is not None:
        widget.connect("clicked", lambda *_a: on_click())
    return widget


def combo_row(title: str, items, selected_key, *, subtitle: str = "", search: bool = False, on_change=None):
    """AdwComboRow over (key, label) pairs; `on_change(key)` after the user picks."""
    keys = [k for k, _l in items]
    row = Adw.ComboRow(title=title)
    if subtitle:
        row.set_subtitle(subtitle)
    model = Gtk.StringList.new([l for _k, l in items])
    row.set_model(model)
    if search:
        row.set_expression(Gtk.PropertyExpression.new(Gtk.StringObject, None, "string"))
        row.set_enable_search(True)
    if selected_key in keys:
        row.set_selected(keys.index(selected_key))
    row._keys = keys                                       # noqa: SLF001 — read back in the handler
    if on_change is not None:
        def changed(widget, _pspec):
            index = widget.get_selected()
            if 0 <= index < len(keys):
                on_change(keys[index])
        row.connect("notify::selected", changed)
    return row


def toggle_group(items, active: str, on_change=None) -> Gtk.Widget:
    """AdwToggleGroup (libadwaita 1.7); linked toggle buttons on an older libadwaita (spec §4 version floor)."""
    if ADW_HAS_TOGGLE_GROUP:
        group = Adw.ToggleGroup()
        for name, text in items:
            group.add(Adw.Toggle(name=name, label=text))
        group.set_active_name(active)
        group.set_valign(Gtk.Align.CENTER)
        if on_change is not None:
            group.connect("notify::active-name", lambda g, _p: on_change(g.get_active_name()))
        return group
    box = Gtk.Box(css_classes=["linked"], valign=Gtk.Align.CENTER)
    first = None
    for name, text in items:
        toggle = Gtk.ToggleButton(label=text)
        if first is None:
            first = toggle
        else:
            toggle.set_group(first)
        toggle.set_active(name == active)
        if on_change is not None:
            toggle.connect("toggled", lambda t, n=name: t.get_active() and on_change(n))
        box.append(toggle)
    return box


def chord_accelerator(chord: str) -> str:
    """`Meta+Ctrl+D` → `<Super><Control>d` for Gtk.ShortcutLabel (key caps)."""
    names = {"Meta": "<Super>", "Ctrl": "<Control>", "Alt": "<Alt>", "Shift": "<Shift>"}
    parts = [p for p in str(chord or "").split("+") if p]
    if len(parts) < 2:
        return ""
    key = parts[-1]
    return "".join(names.get(p, "") for p in parts[:-1]) + (key.lower() if len(key) == 1 else key)


def set_clipboard(text: str) -> bool:
    display = Gdk.Display.get_default()
    if display is None:
        return False
    display.get_clipboard().set(text)
    return True
