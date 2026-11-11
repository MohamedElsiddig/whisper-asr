"""Welcome / pairing (#77 "Pair Whisper Dictate" on Linux, mini-gtk4-pairing): an AdwNavigationView with
Step 1 Connect (server, pairing code, Pair; "Use a key or password instead" and "Whisper ASR runs on this computer" as
links, 77-7 B / 77-11), the "Trust This Server?" AdwAlertDialog with the SPKI fingerprint (77-9 B: TOFU, a changed key
is a hard stop with Keep Blocked as the default), then Paired + Step 2 Permissions.

Network calls run on worker threads; the code and the key are never logged."""
from __future__ import annotations

import threading

from gi.repository import Adw, GLib, Gtk


from .. import VERSION, conf, pairing, server_url, tls
from . import widgets as w

TRUST_DELAY_MS = 1000           # 77-9 window 4 (owner, 11 Nov): after a take, Trust is disabled for 1 s


def trust_dialog(issue: tls.Issue, on_trust, on_cancel=None, *, after_take: bool = False,
                 parent=None) -> Adw.AlertDialog:
    """First contact: Cancel · **Trust This Server**. Changed: **Keep Blocked** · Trust the New Certificate… → a second
    confirm. Nothing is pinned until the owner says so."""
    lines = issue.now.short_lines
    fingerprint = w.label(f"{lines[0]}\n{lines[1]}", xalign=0.5, css=["wd-fingerprint", "card"])
    fingerprint.update_property([Gtk.AccessibleProperty.LABEL], [f"Fingerprint {issue.now.short}"])
    if issue.kind == "changed":
        dialog = Adw.AlertDialog.new(
            "Certificate Changed",
            f"{issue.host} now shows a different key than the one you trusted. Nothing was sent. If you didn't "
            "re-make the certificate on the server, keep it blocked.")
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        if issue.pinned is not None:
            box.append(w.label(f"Trusted · {issue.pinned.short_lines[0]}", css=["dim-label", "wd-mono"], xalign=0.5))
        box.append(w.label("Now", css=["dim-label"], xalign=0.5))
        box.append(fingerprint)
        dialog.set_extra_child(box)
        dialog.add_response("keep", "Keep Blocked")
        dialog.add_response("trust", "Trust the New Certificate…")
        dialog.set_response_appearance("trust", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("keep")
        dialog.set_close_response("keep")

        def respond(_d, response):
            if response == "trust":
                confirm = Adw.AlertDialog.new("Trust the New Certificate?",
                                              "Only do this if you re-made the certificate on the server "
                                              "(make tls ROTATE_KEY=1). Compare the fingerprint with the console first.")
                confirm.add_response("cancel", "Cancel")
                confirm.add_response("trust", "Trust It")
                confirm.set_response_appearance("trust", Adw.ResponseAppearance.DESTRUCTIVE)
                confirm.set_default_response("cancel")
                confirm.set_close_response("cancel")
                confirm.connect("response", lambda _c, r: on_trust(issue) if r == "trust" else
                                (on_cancel and on_cancel()))
                confirm.present(parent)
            elif on_cancel is not None:
                on_cancel()

        dialog.connect("response", respond)
        return dialog
    dialog = Adw.AlertDialog.new(
        "Trust This Server?",
        f"First contact with {issue.host}. Compare the certificate with the one Whisper ASR shows.")
    dialog.set_extra_child(fingerprint)
    dialog.add_response("cancel", "Cancel")
    dialog.add_response("trust", "Trust This Server")
    dialog.set_response_appearance("trust", Adw.ResponseAppearance.SUGGESTED)
    dialog.set_default_response("trust")
    dialog.set_close_response("cancel")
    if after_take:
        dialog.set_response_enabled("trust", False)
        GLib.timeout_add(TRUST_DELAY_MS, lambda: dialog.set_response_enabled("trust", True) and False)
    dialog.connect("response", lambda _d, r: on_trust(issue) if r == "trust" else (on_cancel and on_cancel()))
    return dialog


class WelcomeWindow(Adw.Window):
    def __init__(self, app_window, *, pair=None, probe=None, background=True):
        super().__init__(title="Welcome", default_width=640, default_height=600, modal=False)
        self.main = app_window
        self.controller = app_window.controller
        self.credentials = app_window.credentials
        self._pair = pair or (lambda url, code: pairing.pair(url, code, version=VERSION))
        self._probe = probe or (lambda url: tls.probe(url, trust=self.controller.trust))
        self.background = background
        self.paired_name = ""

        self.nav = Adw.NavigationView()
        self.nav.add(self._connect_page())
        self.set_content(self.nav)
        self.set_size_request(360, 480)

    # -- step 1 --------------------------------------------------------------------------------------------------
    def _connect_page(self) -> Adw.NavigationPage:
        view = Adw.ToolbarView()
        view.add_top_bar(Adw.HeaderBar())
        self.toasts = Adw.ToastOverlay()
        scroller = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18, margin_top=12, margin_bottom=18,
                       margin_start=18, margin_end=18)
        icon = Gtk.Image(icon_name=w.app_icon(), pixel_size=40, halign=Gtk.Align.CENTER,
                         css_classes=["wd-welcome-icon"])
        body.append(icon)
        body.append(w.label("Connect to Whisper ASR", xalign=0.5, css=["title-1"], wrap=True))
        step = w.label("", xalign=0.5, wrap=True, css=["dim-label"])
        step.set_markup("Step 1 of 2 · On the server: API keys → <b>Pair Whisper Dictate</b>, then type the code here.")
        step.set_justify(Gtk.Justification.CENTER)
        body.append(step)

        fields = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["boxed-list"])
        self.server = Adw.EntryRow(title="Server")
        config = self.controller.config
        self.server.set_text(config.app_url if config is not None and config.exists else "https://")
        self.server.connect("changed", lambda *_a: self._server_changed())
        fields.append(self.server)
        self.code = Adw.EntryRow(title="Pairing code")
        self.code.add_css_class("wd-mono")
        self.code.connect("changed", self._code_changed)
        self.code.connect("entry-activated", lambda *_a: self.pair())
        fields.append(self.code)
        self.server_note = Adw.ActionRow(title="", visible=False)
        self.server_note.add_prefix(Gtk.Image(icon_name="dialog-warning-symbolic"))
        fields.append(self.server_note)
        body.append(fields)

        self.pair_button = w.button("Pair", css=["suggested-action", "pill"], on_click=self.pair)
        self.pair_button.set_halign(Gtk.Align.CENTER)
        self.pair_button.set_size_request(240, -1)
        body.append(self.pair_button)
        links = self.links = Gtk.Box(spacing=12, halign=Gtk.Align.CENTER)
        links.append(Gtk.LinkButton(label="Use a key or password instead", uri="about:key"))
        links.append(Gtk.LinkButton(label="Whisper ASR runs on this computer", uri="about:local"))
        for link in (links.get_first_child(), links.get_last_child()):
            link.connect("activate-link", self._link)
        body.append(links)

        self.paired_row = Adw.ActionRow(title="", visible=False)
        self.paired_row.add_prefix(Gtk.Image(icon_name="object-select-symbolic", css_classes=["success"]))
        self.paired_row.add_suffix(w.button("Unpair", on_click=self.unpair))
        self.step2_row = Adw.ActionRow(title="Step 2 of 2 · Permissions",
                                       subtitle="Allow paste · assign shortcuts (portals)", activatable=True,
                                       visible=False)
        self.step2_row.add_suffix(Gtk.Image(icon_name="go-next-symbolic"))
        self.step2_row.connect("activated", lambda *_a: self.nav.push(self._permissions_page()))
        done = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["boxed-list"])
        done.append(self.paired_row)
        done.append(self.step2_row)
        self.done_list = done
        done.set_visible(False)
        body.append(done)

        clamp = Adw.Clamp(maximum_size=560, child=body)
        scroller.set_child(clamp)
        self.toasts.set_child(scroller)
        view.set_content(self.toasts)
        bottom = Gtk.Box(margin_top=8, margin_bottom=8, margin_start=12, margin_end=12)
        later = w.button("Later", on_click=self.close)
        self.continue_button = w.button("Continue", css=["suggested-action"],
                                        on_click=lambda: self.nav.push(self._permissions_page()))
        self.continue_button.set_sensitive(False)
        self.continue_button.set_hexpand(True)
        self.continue_button.set_halign(Gtk.Align.END)
        bottom.append(later)
        bottom.append(self.continue_button)
        view.add_bottom_bar(bottom)
        self._server_changed()
        return Adw.NavigationPage(title="Welcome", child=view, tag="connect")

    def _server_changed(self) -> None:
        verdict, sentence = server_url.evaluate(self.server.get_text())
        self.server_note.set_visible(verdict in ("warn",) or (verdict == "refuse" and self.server.get_text().strip()
                                                              not in ("", "https://", "http://")))
        self.server_note.set_title(sentence)
        self.server.remove_css_class("error")

    def _code_changed(self, entry) -> None:
        text = entry.get_text()
        formatted = pairing.format_typing(text)
        if formatted != text:
            entry.set_text(formatted)
            entry.set_position(-1)

    def _link(self, link) -> bool:
        if link.get_uri() == "about:local":
            self.server.set_text(server_url.LOCAL_URL)
            self.use_local()
        else:
            self.nav.push(self._key_page())
        return True                                          # handled: never open the about: URI

    def toast(self, text: str) -> None:
        self.toasts.add_toast(Adw.Toast.new(text))

    def _run(self, work, done) -> None:
        if not self.background:
            done(work())
            return

        def thread():
            result = work()
            GLib.idle_add(lambda: done(result) and False)

        threading.Thread(target=thread, daemon=True, name="dictate-welcome").start()

    # -- pairing -------------------------------------------------------------------------------------------------
    def pair(self) -> None:
        url = self.server.get_text().strip().rstrip("/")
        verdict, sentence = server_url.evaluate(url)
        if verdict == "refuse":
            self.server.add_css_class("error")
            self.toast(sentence)
            return
        if pairing.normalise_code(self.code.get_text()) is None:
            self.code.add_css_class("error")
            self.toast(pairing.Failure("malformed").message)
            return
        self.code.remove_css_class("error")
        self.pair_button.set_sensitive(False)
        self.pair_button.set_label("Pairing…")

        def work():
            decision = self._probe(url)                     # https: the verdict before the code leaves this computer
            if decision is not None and decision.kind != "proceed":
                return decision
            return self._pair(url, self.code.get_text())

        self._run(work, lambda result: self._paired(url, result))

    def _paired(self, url, result) -> None:
        self.pair_button.set_sensitive(True)
        self.pair_button.set_label("Pair")
        if isinstance(result, tls.Decision):
            self.ask_trust(result.issue, then=self.pair)
            return
        if isinstance(result, pairing.Failure):
            if result.kind == "certificate" and result.issue is not None:
                self.ask_trust(result.issue, then=self.pair)
                return
            self.code.add_css_class("error")
            self.toast(result.message)
            return
        self.save_server(url, result.key)
        self.show_paired(result.name.replace("Whisper Dictate — ", "") or pairing.device_name(), result.prefix)

    def save_server(self, url: str, secret: str) -> str:
        # The pin trusted a moment ago for THIS origin goes to TLS_PIN with the address (fresh install: QA bug 1).
        self.credentials.change_server(url, self.controller.trust.pin(server_url.origin_of(url) or ""))
        where = self.credentials.set_secret(url, secret)
        self.controller.load_config()
        self.main.refresh_server()
        return where

    def show_paired(self, name: str, prefix: str) -> None:
        self.paired_name = name
        where = "key in the keyring" if self.credentials.where() == conf.AUTH_KEYRING else "key in dictate.conf"
        self._signed_in(f"Paired as “{name}”", f"{prefix} · {where}")

    def use_local(self) -> None:
        url = server_url.LOCAL_URL
        self.credentials.change_server(url)
        self.controller.load_config()
        self._signed_in("This computer — no sign-in needed", url)
        self.main.refresh_server()

    def _signed_in(self, title: str, subtitle: str) -> None:
        """77-11 "then": the code, Pair and the links give way to the Paired row and Step 2 (fits the window)."""
        self.paired_row.set_title(title)
        self.paired_row.set_subtitle(subtitle)
        for widget in (self.code, self.pair_button, self.links):
            widget.set_visible(False)
        for widget in (self.paired_row, self.step2_row, self.done_list):
            widget.set_visible(True)
        self.continue_button.set_sensitive(True)

    def unpair(self) -> None:
        self.main.unpair()
        for widget in (self.code, self.pair_button, self.links):
            widget.set_visible(True)
        for widget in (self.paired_row, self.step2_row, self.done_list):
            widget.set_visible(False)
        self.continue_button.set_sensitive(False)

    def ask_trust(self, issue: tls.Issue, then=None) -> None:
        def trusted(chosen):
            self.main.trust(chosen)
            if then is not None:
                then()

        dialog = trust_dialog(issue, trusted, parent=self)
        dialog.present(self)

    # -- key / password ------------------------------------------------------------------------------------------
    def _key_page(self) -> Adw.NavigationPage:
        view = Adw.ToolbarView()
        view.add_top_bar(Adw.HeaderBar())
        page = Adw.PreferencesPage()
        group = Adw.PreferencesGroup(title="Use a key or password",
                                     description="A key from the console (API keys) is safest; the console password "
                                                 "works too. Kept in the keyring.")
        secret = Adw.PasswordEntryRow(title="Key or password", show_apply_button=True)
        warning = Adw.ActionRow(title="", visible=False)
        warning.add_prefix(Gtk.Image(icon_name="dialog-warning-symbolic"))

        def apply(_row):
            url = self.server.get_text().strip().rstrip("/")
            verdict, sentence = server_url.evaluate(url)
            if verdict == "refuse":
                self.toast(sentence)
                return
            value = secret.get_text()
            if server_url.password_blocked(url, server_url.credential_kind(value), ""):
                warning.set_title("Not encrypted — the password would cross the network in the clear. "
                                  "Pair instead, or use https.")
                warning.set_visible(True)
                return
            where = self.save_server(url, value)
            self._signed_in("Signed in with a key" if value.startswith(server_url.KEY_PREFIX)
                            else "Signed in with the password",
                            "in the keyring" if where == conf.AUTH_KEYRING else "in dictate.conf (0600)")
            self.nav.pop()

        secret.connect("apply", apply)
        group.add(secret)
        group.add(warning)
        page.add(group)
        view.set_content(page)
        return Adw.NavigationPage(title="Key or Password", child=view)

    # -- step 2 --------------------------------------------------------------------------------------------------
    def _permissions_page(self) -> Adw.NavigationPage:
        from . import settings as pages
        view = Adw.ToolbarView()
        view.add_top_bar(Adw.HeaderBar())
        page = Adw.PreferencesPage()
        group = Adw.PreferencesGroup(title="Step 2 of 2 · Permissions",
                                     description="KDE asks once for each. You can change them later in Access.")
        group.add(pages.paste_row(self.main))
        shortcuts = Adw.ActionRow(title="Shortcuts", subtitle="Assign Dictate and Translate in KDE System Settings")
        shortcuts.add_suffix(w.button("Open…", on_click=self.main.open_kde_shortcuts))
        group.add(shortcuts)
        page.add(group)
        view.set_content(page)
        bottom = Gtk.Box(margin_top=8, margin_bottom=8, margin_start=12, margin_end=12)
        finish = w.button("Done", css=["suggested-action"], on_click=self.close)
        finish.set_hexpand(True)
        finish.set_halign(Gtk.Align.END)
        bottom.append(finish)
        view.add_bottom_bar(bottom)
        return Adw.NavigationPage(title="Permissions", child=view, tag="permissions")
