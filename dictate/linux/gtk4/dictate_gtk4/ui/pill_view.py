"""The floating pill and the answer card (spec §2 rows 2 and 7, `mini-gtk4-pill`, `mini-gtk4-assistant-edit`): a
libadwaita `.osd` capsule — level bars / spinner / status icon, two lines, Stop or the result's buttons, the live
preview's two lines above — and the #75-4 A answer card, on ONE gtk4-layer-shell overlay surface.

Words come from the controller (`view()` = the GTK 3 `pill_model`, `card` = `answer_card`); this module only lays them
out. Placement is the spike-1 recipe: OVERLAY, bottom anchor, margin 72, exclusive zone 0, namespace
`whisper-dictate-pill`, no monitor (KWin picks the active output). Keyboard NONE — never focused. The answer
card asks for the keyboard (ON_DEMAND, for Escape / Return / 1–3) only once the pointer enters it, so it never takes
the typing from the app you are in when it maps; KWin then focuses it on a click."""
from __future__ import annotations

import os

from gi.repository import Adw, Gdk, Gtk, Pango

import dictate_core as core

from .. import pill
from . import widgets as w

PILL_WIDTH = 370                  # the approved mockup's pill (GTK 3 drew 300)
CARD_WIDTH = 360                  # #75-4 A
CARD_BODY_HEIGHT = 168            # the answer shows ~8 lines, then scrolls
WAVE = (10, 16, 22, 16, 10)       # bar heights before any level (the mockup's glyph)

PILL_CSS = """
window.wd-pill-window { background: transparent; }
.wd-pill { border-radius: 30px; padding: 10px 10px 10px 18px; }
.wd-pill.osd { background-color: alpha(black, 0.85); }   /* .osd's 70 % reads grey on a light wallpaper (approved image) */
.wd-pill-preview { padding: 4px 8px 6px 0; font-size: 1.05em; }
.wd-pill-line1 { font-weight: bold; font-size: 1.15em; }
.wd-pill-line2 { opacity: 0.8; }
.wd-pill-edit { color: var(--purple-1, #dc8add); opacity: 1; }
.wd-pill button.wd-pill-button { border-radius: 999px; padding: 4px 14px; font-weight: bold; }
.wd-pill button.wd-stop { min-width: 38px; min-height: 38px; padding: 0; background-color: @destructive_bg_color;
  color: @destructive_fg_color; }
.wd-answer { padding: 16px; border-radius: 18px; background-color: @popover_bg_color; }
.wd-answer-title { font-weight: bold; font-size: 1.05em; }
.wd-answer button.pill { padding: 6px 18px; }
"""
_CSS_LOADED = []


def _load_css() -> None:
    display = Gdk.Display.get_default()
    if display is None or _CSS_LOADED:
        return
    provider = Gtk.CssProvider()
    provider.load_from_string(PILL_CSS) if hasattr(provider, "load_from_string") else \
        provider.load_from_data(PILL_CSS.encode("utf-8"), -1)
    Gtk.StyleContext.add_provider_for_display(display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    _CSS_LOADED.append(provider)


def layer_shell(log, environ=None):
    """The Gtk4LayerShell module when the pill can be a layer surface, else None (logged once by the caller's single
    start-up call: the app then uses notifications + the tray state, as part 1 did)."""
    env = os.environ if environ is None else environ
    if pill.placement(env) != "layer-shell":
        log(f"pill: off — gtk4-layer-shell is not preloaded ({pill.LAYER_SHELL_SO} missing or not a Wayland "
            "session); using notifications and the tray icon")
        return None
    try:
        import gi
        gi.require_version("Gtk4LayerShell", "1.0")
        from gi.repository import Gtk4LayerShell
    except (ImportError, ValueError) as exc:
        log(f"pill: off — the Gtk4LayerShell typelib is missing ({exc.__class__.__name__}); using notifications")
        return None
    if not Gtk4LayerShell.is_supported():
        log("pill: off — the compositor has no layer-shell; using notifications")
        return None
    return Gtk4LayerShell


def _icon_for(state: str, model) -> str:
    if state == "done-edited":
        return "document-edit-symbolic"
    if model.tone == "error":
        return "dialog-error-symbolic"
    if state.startswith("done") or state in core.RAW_OUTCOMES:
        return "object-select-symbolic"
    return ""


class PillView(Gtk.Box):
    """The `.osd` capsule. `on_action(label)` for Stop / Copy / Retry / Original / Result / Open / Set Up,
    `on_cancel()` for ×."""

    def __init__(self, on_action, on_cancel):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, accessible_role=Gtk.AccessibleRole.STATUS,
                         css_classes=["osd", "wd-pill"], width_request=PILL_WIDTH)
        self._on_action, self._on_cancel = on_action, on_cancel
        self._levels = []
        self._buttons_key = None
        self.preview = Gtk.Label(xalign=0.0, wrap=True, lines=2, ellipsize=Pango.EllipsizeMode.END,
                                 wrap_mode=Pango.WrapMode.WORD_CHAR, css_classes=["wd-pill-preview"], visible=False)
        self.append(self.preview)
        row = Gtk.Box(spacing=12)
        self.lead = Gtk.Stack(valign=Gtk.Align.CENTER)
        self.bars = Gtk.DrawingArea(content_width=28, content_height=28)
        self.bars.set_draw_func(self._draw_bars)
        self.spinner = Gtk.Spinner(width_request=22, height_request=22)
        self.icon = Gtk.Image(pixel_size=20)
        for name, child in (("bars", self.bars), ("spinner", self.spinner), ("icon", self.icon)):
            self.lead.add_named(child, name)
        texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True, valign=Gtk.Align.CENTER)
        self.line1 = w.label(css=["wd-pill-line1"])                # never cut: the pill grows; line 2 ellipsises
        self.line2 = w.label(css=["wd-pill-line2"], ellipsize=True)
        texts.append(self.line1)
        texts.append(self.line2)
        self.buttons = Gtk.Box(spacing=6, valign=Gtk.Align.CENTER)
        for child in (self.lead, texts, self.buttons):
            row.append(child)
        self.append(row)

    def render(self, model, *, state: str = "", mode: str = "dictate", levels=None) -> None:
        self._levels = list(levels or [])
        lead = "bars" if model.bars else "spinner" if model.spinner else ""
        icon = "" if lead else _icon_for(state, model)
        self.lead.set_visible(bool(lead or icon))
        if lead or icon:
            self.lead.set_visible_child_name(lead or "icon")
            self.icon.set_from_icon_name(icon or None)
            for tone in ("success", "error"):
                self.icon.remove_css_class(tone)
            if icon in ("dialog-error-symbolic", "object-select-symbolic"):
                self.icon.add_css_class("error" if model.tone == "error" else "success")
        self.spinner.set_spinning(bool(model.spinner))
        self.bars.queue_draw()
        self.line1.set_label(model.line1)
        self.line2.set_label(model.line2)
        self.line2.set_visible(bool(model.line2))
        (self.line2.add_css_class if mode == "edit" and state == "listening" else self.line2.remove_css_class)(
            "wd-pill-edit")
        self.line1.set_tooltip_text(model.tooltip)
        preview = model.preview
        self.preview.set_visible(bool(preview))
        if preview:
            self.preview.set_markup(preview[0])
            self.preview.set_direction(Gtk.TextDirection.RTL if preview[1] else Gtk.TextDirection.LTR)
        self.update_property([Gtk.AccessibleProperty.LABEL],
                             [" — ".join(p for p in (model.line1, model.line2) if p) or "Whisper Dictate"])
        key = (model.action, model.action2, bool(model.cancel and (not model.action or model.offer)))
        if key != self._buttons_key:
            self._buttons_key = key
            self._build_buttons(*key)

    def _build_buttons(self, action, action2, cancel) -> None:
        while (child := self.buttons.get_first_child()) is not None:
            self.buttons.remove(child)
        if action == "Stop":
            if action2:                                 # P5 S10 call pill: Mark / Fix before the Stop circle
                self.buttons.append(w.button(action2, css=["wd-pill-button"],
                                             on_click=lambda: self._on_action(action2)))
            self.buttons.append(w.button(icon="media-playback-stop-symbolic", tooltip="Stop",
                                         css=["circular", "destructive-action", "wd-stop"],
                                         on_click=lambda: self._on_action("Stop")))
        else:
            for label in (action, action2):
                if label:
                    self.buttons.append(w.button(label, css=["wd-pill-button"],
                                                 on_click=lambda l=label: self._on_action(l)))
        if cancel:
            self.buttons.append(w.button(icon="window-close-symbolic", tooltip="Cancel", css=["circular"],
                                         on_click=self._on_cancel))

    def _draw_bars(self, area, cr, width, height) -> None:
        color = area.get_color()
        if len(self._levels) == 2:                      # P5 S10 (#80-3 A): a call's You / Others meters, 0..1
            accent = Adw.StyleManager.get_default().get_accent_color_rgba()
            for index, (value, ink) in enumerate(zip(self._levels, (color, accent))):
                bar = core.MIN_BAR + max(0.0, min(1.0, float(value or 0))) * (core.MAX_BAR - core.MIN_BAR)
                cr.set_source_rgba(ink.red, ink.green, ink.blue, 1.0)
                cr.rectangle(width / 2.0 - 8 + index * 10, (height - bar) / 2.0, 6, bar)
                cr.fill()
            return
        heights = self._levels or WAVE                  # the waveform glyph until the first level arrives
        bar, gap = 4, 3
        x0 = (width - (5 * bar + 4 * gap)) / 2.0
        cr.set_source_rgba(color.red, color.green, color.blue, 1.0)
        for index, value in enumerate(heights[:5]):
            value = max(core.MIN_BAR, min(core.MAX_BAR, int(value)))
            cr.rectangle(x0 + index * (bar + gap), (height - value) / 2.0, bar, value)
        cr.fill()


class CardView(Gtk.Box):
    """The answer / confirm / choose card (`answer_card()` words) and the P5 S10 call prompt / notice
    (`pill.call_words`: avatar, ⋯ menu, warning lines). `on_action(action, arg=None)`."""

    def __init__(self, on_action):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=8, css_classes=["card", "wd-answer"],
                         width_request=CARD_WIDTH, accessible_role=Gtk.AccessibleRole.DIALOG)
        self._on_action = on_action
        self.update_property([Gtk.AccessibleProperty.LABEL], ["Whisper Dictate answer"])

    def render(self, card: dict, speaking: bool = False) -> None:
        while (child := self.get_first_child()) is not None:
            self.remove(child)
        rtl = bool(card.get("rtl"))
        direction = Gtk.TextDirection.RTL if rtl else Gtk.TextDirection.LTR

        def text(value, css=(), wrap=True):
            label = w.label(value, css=css, wrap=wrap)
            label.set_direction(direction)
            return label

        call = str(card.get("kind", "")).startswith("call")
        self.update_property([Gtk.AccessibleProperty.LABEL], [card["title"] if call else "Whisper Dictate answer"])
        head = Gtk.Box(spacing=10)
        if card.get("avatar"):                          # #80-1 A: the meeting app's initials, never a vendor logo
            head.append(Adw.Avatar(size=34, text=card["avatar"], show_initials=True, valign=Gtk.Align.CENTER))
        elif call:                                      # a manual call: the app's own glyph
            head.append(Gtk.Image(icon_name=w.app_icon(), pixel_size=28, css_classes=["accent"]))
        else:
            head.append(Gtk.Image(icon_name="dialog-question-symbolic", css_classes=["accent"],
                                  valign=Gtk.Align.START))
        titles = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True, spacing=2, valign=Gtk.Align.CENTER)
        titles.append(text(card.get("title") or "", ["wd-answer-title"]))
        if card.get("meta"):
            titles.append(text(card["meta"], ["dim-label" if call else "success", "caption"]))
        head.append(titles)
        if not call:                                    # the call prompt has no ×: Escape / Not now (Mac parity)
            head.append(w.button(icon="window-close-symbolic", tooltip="Close (Escape)", css=["flat", "circular"],
                                 valign=Gtk.Align.START, on_click=lambda: self._on_action("dismiss")))
        self.append(head)
        if call and card.get("body"):                   # the consent notice is short and must never be clipped
            self.append(text(card["body"], ["body"]))
        elif card.get("body"):
            scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_height=True,
                                        max_content_height=CARD_BODY_HEIGHT)
            scroll.set_child(text(card["body"], ["body"]))
            self.append(scroll)
        for title, path in card.get("sources") or []:
            link = w.button(f"▶ {title}", css=["flat", "accent"], tooltip="Open this recording in the browser",
                            on_click=lambda p=path: self._on_action("link", p))
            link.set_halign(Gtk.Align.END if rtl else Gtk.Align.START)
            self.append(link)
        for index, title, meta, token in card.get("choices") or []:
            self.append(w.button(f"{index}  {title}" + (f" · {meta}" if meta else ""),
                                 on_click=lambda t=token: self._on_action("choice", t)))
        for note, css in ((card.get("cloud"), "dim-label"), (card.get("warning"), "warning"),
                          (card.get("footer"), "dim-label"), (card.get("blocked"), "warning")):
            if note:
                self.append(text(note, [css, "caption"]))
        row = Gtk.Box(spacing=8, halign=Gtk.Align.END, margin_top=4)
        if card.get("menu"):
            row.append(self._menu(card["menu"]))
        for action, label, enabled, default, tooltip in card.get("buttons") or []:
            if action == "speak" and speaking:
                label = "Stop"
            accent = default or label == card.get("accent")
            button = w.button(label, css=["pill"] + (["suggested-action"] if accent else []), tooltip=tooltip,
                              on_click=lambda a=action: self._on_action(a))
            if label.startswith("● "):                  # the screen reader says "Record", not the dot
                button.update_property([Gtk.AccessibleProperty.LABEL], [label[2:]])
            button.set_sensitive(bool(enabled))
            row.append(button)
        self.append(row)

    def _menu(self, items) -> Gtk.MenuButton:
        """#80-1 A ⋯: Not This Call · Never for <app> · Calls Settings… (a popover from the layer surface)."""
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        popover = Gtk.Popover(child=box)
        for action, label in items:
            item = w.button(label, css=["flat"], on_click=lambda a=action: (popover.popdown(), self._on_action(a)))
            item.get_child().set_xalign(0.0)
            box.append(item)
        more = Gtk.MenuButton(icon_name="view-more-horizontal-symbolic", popover=popover, tooltip_text="More options",
                              css_classes=["circular"], valign=Gtk.Align.CENTER)
        more.update_property([Gtk.AccessibleProperty.LABEL], ["More options"])
        return more


class LayerShellPill(Gtk.Window):
    """The one surface. `shell` is the Gtk4LayerShell module (None: a plain window — the render probe)."""

    def __init__(self, controller, shell=None, application=None):
        super().__init__(title="Whisper Dictate", decorated=False, resizable=False, css_classes=["wd-pill-window"],
                         application=application)
        _load_css()
        self.controller = controller
        self.shell = shell
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin_top=8, margin_bottom=8,
                      margin_start=8, margin_end=8)                       # room for the card's shadow
        self.card = CardView(controller.card_action)
        hover = Gtk.EventControllerMotion()
        hover.connect("enter", lambda *_a: self._keyboard(True))
        self.card.add_controller(hover)
        self.pill = PillView(controller.pill_action, controller.pill_cancel)
        box.append(self.card)
        box.append(self.pill)
        self.set_child(box)
        self._card_key = None
        self._layout = None
        self.keyboard = False                               # ON_DEMAND asked (the pointer is on the card)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self._on_key)
        self.add_controller(keys)
        if shell is not None:
            shell.init_for_window(self)
            shell.set_namespace(self, pill.NAMESPACE)
            shell.set_layer(self, shell.Layer.OVERLAY)
            shell.set_anchor(self, shell.Edge.BOTTOM, True)
            shell.set_margin(self, shell.Edge.BOTTOM, pill.MARGIN - 8)     # + the box's 8 px shadow room
            shell.set_exclusive_zone(self, 0)
            shell.set_keyboard_mode(self, shell.KeyboardMode.NONE)

    def render(self, model, *, state: str = "", mode: str = "dictate", card=None, levels=None,
               speaking: bool = False) -> None:
        showing_card = card is not None
        # By value: the call prompt is rebuilt every tick, and a redraw would close its ⋯ popover and the keyboard.
        if showing_card and (card, speaking) != self._card_key:
            self._card_key = (card, speaking)
            self.card.render(card, speaking)
        if not showing_card:
            self._card_key = None
        self.card.set_visible(showing_card)
        has_pill = bool(model.line1) and not showing_card
        self.pill.set_visible(has_pill)
        if has_pill:
            self.pill.render(model, state=state, mode=mode, levels=levels)
        layout = (has_pill, self._card_key, bool(has_pill and model.preview), state)
        if layout == self._layout:                          # the 100 ms tick: words and bars only
            return
        self._layout = layout
        self._keyboard(False)                               # a new card waits for the pointer again
        if has_pill or showing_card:
            self.set_default_size(1, 1)                   # shrink to the content when it changes
            self.set_visible(True)
        else:
            self.set_visible(False)

    def _keyboard(self, wanted: bool) -> None:
        self.keyboard = wanted and self.card.get_visible()
        if self.shell is not None:
            self.shell.set_keyboard_mode(self, self.shell.KeyboardMode.ON_DEMAND if self.keyboard
                                         else self.shell.KeyboardMode.NONE)

    def _on_key(self, _controller, keyval, _code, modifiers) -> bool:
        name = {Gdk.KEY_Escape: "Escape", Gdk.KEY_Return: "Return", Gdk.KEY_KP_Enter: "Return",
                Gdk.KEY_1: "1", Gdk.KEY_2: "2", Gdk.KEY_3: "3"}.get(keyval)
        if name is None:
            return False
        return self.controller.card_key(name, bool(modifiers & Gdk.ModifierType.CONTROL_MASK))
