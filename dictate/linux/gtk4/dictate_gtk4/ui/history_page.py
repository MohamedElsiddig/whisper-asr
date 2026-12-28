"""History page (#72 on Linux, mini-gtk4-history, owner-approved): search, mode filter, text-first rows, ONE take opened
in place (texts + Copy, the step line, Re-transcribe…, Re-run Clean-up, Delete with a confirm), Arabic rows right to
left, failed takes with Retry, and an AdwStatusPage when there is nothing to show. Texts live in memory only."""
from __future__ import annotations

import threading

from gi.repository import Adw, GLib, Gtk

from .. import history
from . import widgets as w

SEARCH_DELAY_MS = 300


class HistoryPage(Gtk.Box):
    """`load(config, console) -> dict` (history.fetch) and `act(kind, id, **kw) -> (status, data)` are injected, so the
    render probe and the captures use sample data without a server."""

    def __init__(self, win, *, load=None, act=None, chord: str = "Meta+Ctrl+D", tz=None, background=True):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.win = win
        self._load = load or (lambda config, console, query: history.fetch(config, console=console, query=query))
        self._act = act or self._default_act
        self.chord = chord
        self.tz = tz
        self.background = background
        self.items: list[dict] = []
        self.console = True
        self.opened = None
        self._search_source = 0
        self._generation = 0

        bar = Gtk.Box(spacing=8, margin_top=12, margin_bottom=6, margin_start=12, margin_end=12)
        self.search = Gtk.SearchEntry(placeholder_text="Search dictations", hexpand=True)
        self.search.update_property([Gtk.AccessibleProperty.LABEL], ["Search dictations"])
        self.search.connect("search-changed", self._search_changed)
        bar.append(self.search)
        self.mode = Gtk.DropDown.new_from_strings([label for _k, label in history.MODE_ITEMS])
        self.mode.update_property([Gtk.AccessibleProperty.LABEL], ["Mode"])
        self.mode.connect("notify::selected", lambda *_a: self._render())
        bar.append(self.mode)
        clamp_bar = Adw.Clamp(maximum_size=760, child=bar)
        self.append(clamp_bar)

        self.stack = Gtk.Stack(vexpand=True)
        self.list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["boxed-list"], valign=Gtk.Align.START)
        self.list.connect("row-activated", self._row_activated)
        scroller = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
        scroller.set_child(Adw.Clamp(maximum_size=760, child=self.list, margin_top=6, margin_bottom=18,
                                     margin_start=12, margin_end=12))
        self.stack.add_named(scroller, "list")
        self.status = Adw.StatusPage(icon_name="document-open-recent-symbolic")
        self.status_button = w.button("Try Again", css=["pill"], on_click=self.reload)
        self.status_button.set_halign(Gtk.Align.CENTER)
        self.status.set_child(self.status_button)
        self.stack.add_named(self.status, "status")
        spinner_box = Gtk.Box(halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        spinner = Adw.Spinner() if hasattr(Adw, "Spinner") else Gtk.Spinner(spinning=True)
        spinner.set_size_request(32, 32)
        spinner_box.append(spinner)
        self.stack.add_named(spinner_box, "loading")
        self.append(self.stack)

    # -- data ----------------------------------------------------------------------------------------------------
    def reload(self) -> None:
        config = self.win.controller.config
        if config is None or not config.exists:
            self._show_status("Not Set Up Yet", "Connect to Whisper ASR first.", retry=False)
            return
        server = self.win.controller.server or {}
        console = server.get("can_change_settings") is not False
        query = self.search.get_text()
        self._generation += 1
        generation = self._generation
        if not self.items:
            self.stack.set_visible_child_name("loading")

        def work():
            answer = self._load(config, console, query)
            GLib.idle_add(self._loaded, generation, answer)

        if self.background:
            threading.Thread(target=work, daemon=True, name="dictate-history").start()
        else:
            self._loaded(generation, self._load(config, console, query))

    def _loaded(self, generation, answer) -> bool:
        if generation != self._generation:
            return False
        self.console = bool(answer.get("console"))
        if answer.get("state") == "error":
            self.items = []
            self._show_status(history.ERROR_TITLE, answer.get("message") or "", retry=True,
                              icon="network-offline-symbolic")
            return False
        if answer.get("state") == "off":
            self.items = []
            self._show_status(history.OFF_TITLE, history.OFF_BODY, retry=False)
            return False
        self.items = answer.get("items") or []
        self._render()
        return False

    def _show_status(self, title, body, *, retry: bool, icon="document-open-recent-symbolic") -> None:
        self.status.set_title(title)
        self.status.set_description(body)
        self.status.set_icon_name(icon)
        self.status_button.set_visible(retry)
        self.stack.set_visible_child_name("status")

    def _search_changed(self, _entry) -> None:
        if self._search_source:
            GLib.source_remove(self._search_source)
        self._search_source = GLib.timeout_add(SEARCH_DELAY_MS, self._search_now)

    def _search_now(self) -> bool:
        self._search_source = 0
        if self.console:
            self.reload()                       # the server searches (all 50 newest that match)
        else:
            self._render()
        return False

    def mode_key(self) -> str:
        index = self.mode.get_selected()
        return history.MODE_ITEMS[index][0] if 0 <= index < len(history.MODE_ITEMS) else "all"

    def _render(self) -> None:
        shown = history.filter_items(self.items, self.search.get_text(), self.mode_key(),
                                     local_search=not self.console)
        child = self.list.get_first_child()
        while child is not None:
            following = child.get_next_sibling()
            self.list.remove(child)
            child = following
        if not shown:
            if self.items:
                self._show_status(history.NO_MATCH_TITLE, history.NO_MATCH_BODY, retry=False,
                                  icon="edit-find-symbolic")
            else:
                self._show_status(history.EMPTY_TITLE, history.EMPTY_BODY.format(chord=self.chord), retry=False)
            return
        for item in shown:
            self.list.append(self._row(item))
        self.stack.set_visible_child_name("list")

    # -- rows ----------------------------------------------------------------------------------------------------
    def _row(self, item: dict) -> Gtk.ListBoxRow:
        data = history.row(item, self.tz)
        row = Gtk.ListBoxRow(activatable=not data["failed"])
        row.item = item
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        head = Gtk.Box(spacing=12, margin_top=10, margin_bottom=10, margin_start=12, margin_end=12)
        icon = Gtk.Image(icon_name=data["icon"], valign=Gtk.Align.CENTER)
        if data["failed"]:
            icon.add_css_class("error")
        head.append(icon)
        texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True)
        title = w.label(data["title"], ellipsize=True, css=["wd-failed-title"] if data["failed"] else ())
        if data["rtl"]:
            title.set_direction(Gtk.TextDirection.RTL)
        texts.append(title)
        texts.append(w.label(data["meta"], ellipsize=True, css=["dim-label", "wd-meta"]))
        head.append(texts)
        if data["failed"]:
            retry = w.button("Retry", on_click=lambda: self.retry(item))
            retry.set_sensitive(data["retry"])
            head.append(retry)
        else:
            row.chevron = Gtk.Image(icon_name="go-next-symbolic", valign=Gtk.Align.CENTER)
            head.append(row.chevron)
        outer.append(head)
        row.revealer = Gtk.Revealer(transition_type=Gtk.RevealerTransitionType.SLIDE_DOWN)
        outer.append(row.revealer)
        row.set_child(outer)
        accessible = f"{data['meta']}" if data["failed"] else f"{data['title']}, {data['meta']}"
        row.update_property([Gtk.AccessibleProperty.LABEL], [accessible])
        return row

    def _row_activated(self, _list, row) -> None:
        if getattr(row, "revealer", None) is None:
            return
        if self.opened is row:
            self._close(row)
            return
        if self.opened is not None:
            self._close(self.opened)
        self.open_row(row)

    def open_row(self, row) -> None:
        row.revealer.set_child(self._detail(row.item))
        row.revealer.set_reveal_child(True)
        row.chevron.set_from_icon_name("go-down-symbolic")
        row.add_css_class("wd-opened")
        self.opened = row

    def _close(self, row) -> None:
        row.revealer.set_reveal_child(False)
        row.chevron.set_from_icon_name("go-next-symbolic")
        self.opened = None

    def open_first(self) -> None:
        row = self.list.get_row_at_index(0)
        if row is not None and getattr(row, "revealer", None) is not None:
            self.open_row(row)

    def _detail(self, item: dict) -> Gtk.Widget:
        info = history.detail(item)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin_start=16, margin_end=16,
                      margin_bottom=14)
        for block in info["blocks"]:
            box.append(w.label(block["label"], css=["heading"]))
            card = Gtk.Box(spacing=8, css_classes=["card", "wd-take-text"])
            text = w.label(block["text"], wrap=True, selectable=True)
            text.set_hexpand(True)
            if block["rtl"]:
                text.set_direction(Gtk.TextDirection.RTL)
            card.append(text)
            card.append(w.button(icon="edit-copy-symbolic", css=["flat"], tooltip=f"Copy {block['label'].lower()}",
                                 valign=Gtk.Align.START, on_click=lambda t=block["text"]: self.copy(t)))
            box.append(card)
        if info["steps"]:
            box.append(w.label(info["steps"], wrap=True, css=["dim-label", "wd-meta"]))
        actions = Gtk.Box(spacing=8, margin_top=4)
        retranscribe = w.button("Re-transcribe…", on_click=lambda: self.ask_retranscribe(item))
        reclean = w.button("Re-run Clean-up", on_click=lambda: self.run("reclean", item))
        delete = w.button("Delete", css=["destructive-action"], on_click=lambda: self.ask_delete(item))
        delete.set_hexpand(True)
        delete.set_halign(Gtk.Align.END)
        retranscribe.set_sensitive(info["can_retranscribe"] and self.console)
        reclean.set_sensitive(info["can_reclean"] and self.console)
        delete.set_sensitive(info["can_delete"] and self.console)
        if not self.console:
            for button in (retranscribe, reclean, delete):
                button.set_tooltip_text("This needs the console — a paired key can't change history")
        actions.append(retranscribe)
        if info["can_reclean"] or item.get("mode") in ("dictate", "translate"):
            actions.append(reclean)
        actions.append(delete)
        box.append(actions)
        return box

    # -- actions -------------------------------------------------------------------------------------------------
    def copy(self, text: str) -> None:
        w.set_clipboard(text)
        self.win.toast("Copied")

    def retry(self, item: dict) -> None:
        """A failed take: the kept local take (same id) when it is this one, else the server's re-transcribe."""
        ctl = self.win.controller
        engine = ctl.engine
        if engine is not None and ctl.can_retry() and item.get("id") in (engine.answered_id, engine.dictation_id):
            ctl.retry()
            self.win.toast("Retrying the take…")
            return
        self.run("retranscribe", item, cleanup=True)

    def ask_retranscribe(self, item: dict) -> None:
        config = self.win.controller.config

        def work():
            GLib.idle_add(self._retranscribe_dialog, item, history.installed_models(config))

        if self.background:
            threading.Thread(target=work, daemon=True, name="dictate-history-models").start()
        else:
            self._retranscribe_dialog(item, history.installed_models(config))

    def _retranscribe_dialog(self, item: dict, installed: "set | None") -> None:
        dialog = Adw.AlertDialog.new("Re-transcribe This Take?", "Nothing is pasted — the new text replaces this one "
                                                                  "in History.")
        extra = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        choices = history.retranscribe_choices(installed, item.get("audio_sec"))
        models = Gtk.DropDown.new_from_strings([label for _k, label in choices])
        cleanup = Gtk.CheckButton(label="Clean up again", active=True)
        extra.append(models)
        extra.append(cleanup)
        dialog.set_extra_child(extra)
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("go", "Re-transcribe")
        dialog.set_response_appearance("go", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("go")
        dialog.set_close_response("cancel")

        def done(_d, response):
            if response == "go":
                self.run("retranscribe", item, model=choices[models.get_selected()][0],
                         cleanup=cleanup.get_active())

        dialog.connect("response", done)
        dialog.present(self.win)

    def ask_delete(self, item: dict) -> None:
        dialog = Adw.AlertDialog.new("Delete This Dictation?", "Its text and audio are removed from Whisper ASR.")
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("delete", "Delete")
        dialog.set_response_appearance("delete", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")
        dialog.connect("response", lambda _d, r: r == "delete" and self.run("delete", item))
        dialog.present(self.win)

    def run(self, kind: str, item: dict, **kwargs) -> None:
        config = self.win.controller.config
        done_words = {"retranscribe": "Re-transcribing…", "reclean": "Cleaned up again", "delete": "Deleted"}

        def work():
            status, data = self._act(config, kind, item.get("id") or "", **kwargs)
            GLib.idle_add(finished, status, data)

        def finished(status, data):
            message = history.action_message(status, data)
            self.win.toast(message or done_words[kind])
            if not message:
                self.reload()
            return False

        if self.background:
            threading.Thread(target=work, daemon=True, name="dictate-history-action").start()
        else:
            finished(*self._act(config, kind, item.get("id") or "", **kwargs))

    @staticmethod
    def _default_act(config, kind, dictation_id, **kwargs):
        if kind == "retranscribe":
            return history.retranscribe(config, dictation_id, kwargs.get("model"),
                                        kwargs.get("cleanup", True))
        if kind == "reclean":
            return history.reclean(config, dictation_id)
        return history.delete(config, dictation_id)
