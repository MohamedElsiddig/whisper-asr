"""The seven settings pages as AdwPreferencesPage (mini-gtk4-settings-*, P12-2). Every row applies at once — no Apply
button (owner, 11 Nov) — and a toast confirms; an entry row applies on Enter / its ✓ and shows `error` styling when the
value is refused. Same dictate.conf keys as the GTK 3 app and the Mac."""
from __future__ import annotations

import os
import shutil

from gi.repository import Adw, GLib, Gtk

import dictate_core as core

from .. import conf, gtk3_helpers as g3, server_url
from . import widgets as w

MODEL_PRESETS = ("large-v3-turbo", "large-v3")
LANGUAGE_ITEMS = (("auto", "Auto"), ("ar", "Arabic"), ("en", "English"))
LANGUAGE_HINTS = {"auto": "Auto detects each take", "ar": "Every take is Arabic", "en": "Every take is English"}
CLEANUP_ITEMS = (("off", "Off"), ("on", "On"), ("translate-only", "Translate only"))
STYLE_ITEMS = (("auto", "Per app"), ("light", "Light"), ("standard", "Standard"), ("formal", "Formal"),
               ("casual", "Casual"), ("plain", "Plain"))
STYLE_EXAMPLES = {"auto": "The tone follows the app — rules live in the console",
                  "light": "“um so we uh we meet tuesday” → “So we meet Tuesday.”",
                  "standard": "Tidier sentences, same words",
                  "formal": "Full sentences, no contractions",
                  "casual": "Relaxed, chat-style",
                  "plain": "Rules only — no text model"}
GPU_ITEMS = (("off", "Off"), ("smart", "Smart"), ("always", "Always swap"))
GPU_HINTS = {"off": "Never frees Whisper for the text model", "smart": "Frees Whisper only when the text model doesn't fit",
             "always": "Frees Whisper before every clean-up"}
PASTE_CHORD_ITEMS = (("ctrl+v", "Ctrl+V"), ("shift+insert", "Shift+Insert"))
SINGLE_KEY_ITEMS = (("", "None"), ("RightCtrl", "Right Ctrl"), ("RightAlt", "Right Alt"))
ACTION_ROWS = (("dictate", "Dictate"), ("translate", "Translate"), ("edit", "Edit selection"),
               ("assistant", "Ask assistant"))
CALL_TAP_ITEMS = (("app", "Only the meeting app"), ("all", "Everything this computer plays"))
GTK4_AUTOSTART = "whisper-dictate.desktop"            # the installer's entry: one app, one autostart (GTK 3 is gone)


def _page(title: str, icon: str) -> Adw.PreferencesPage:
    page = Adw.PreferencesPage(title=title, icon_name=icon)
    return page


def _group(title: str = "", description: str = "") -> Adw.PreferencesGroup:
    group = Adw.PreferencesGroup()
    if title:
        group.set_title(title)
    if description:
        group.set_description(description)
    return group


def _host(url: str) -> str:
    return server_url.display_host(url) or url


# --------------------------------------------------------------------------- Connection
def connection_page(win) -> Adw.PreferencesPage:
    ctl, creds = win.controller, win.credentials
    config = ctl.config or core.Config()
    page = _page("Connection", "network-server-symbolic")

    server = _group("Server", creds.note())
    url_row = Adw.EntryRow(title="App URL", show_apply_button=True)
    url_row.set_text(config.app_url if config.exists else "")
    plain_row = Adw.ActionRow(title=server_url.PLAIN_WARNING, visible=False)
    plain_row.add_prefix(Gtk.Image(icon_name="dialog-warning-symbolic"))
    plain_row.add_css_class("warning")

    def show_verdict(text):
        verdict, _sentence = server_url.evaluate(text)
        plain_row.set_visible(verdict == "warn")

    def apply_url(row):
        text = row.get_text().strip()
        verdict, sentence = server_url.evaluate(text)
        if verdict == "refuse":
            row.add_css_class("error")
            win.toast(sentence)
            return
        row.remove_css_class("error")
        try:
            creds.change_server(text.rstrip("/"))      # a new origin starts signed out, unpinned (B2)
        except (OSError, core.ConfigError) as exc:
            win.toast(f"Not saved — {exc}")
            return
        ctl.load_config()
        ctl.changed()
        win.toast(f"Saved — takes now go to {_host(text)}")
        win.show_page("connection")
        win.refresh_server()

    url_row.connect("apply", apply_url)
    url_row.connect("changed", lambda r: (r.remove_css_class("error"), show_verdict(r.get_text())))
    show_verdict(url_row.get_text())
    server.add(url_row)

    key = (ctl.server or {}).get("key") if (ctl.server or {}).get("via") == "key" else None
    if key:
        paired = Adw.ActionRow(title=f"Paired as “{key.get('name') or 'this computer'}”",
                               subtitle=f"{key.get('prefix') or 'wak_'}… · key in the keyring")
        paired.add_prefix(Gtk.Image(icon_name="object-select-symbolic", css_classes=["success"]))
        paired.add_suffix(w.button("Unpair", on_click=win.unpair))
        server.add(paired)
    else:
        # The secret never goes into a widget: the row only says one is saved; typing replaces it.
        saved = bool(config.password) or creds.blocked
        password = Adw.PasswordEntryRow(title="Password · saved — type to replace" if saved else "Password",
                                        show_apply_button=True)

        def apply_password(row):
            where = creds.set_secret((ctl.config or config).app_url, row.get_text())
            ctl.load_config()
            win.toast("Saved to the keyring" if where == conf.AUTH_KEYRING else "Saved in dictate.conf (0600)")
            win.refresh_server()

        password.connect("apply", apply_password)
        server.add(password)
    pair = Adw.ActionRow(title="Pair with a code", subtitle="Safer than a password — see Pairing", activatable=True)
    pair.add_suffix(Gtk.Image(icon_name="go-next-symbolic"))
    pair.connect("activated", lambda *_a: win.open_welcome())
    server.add(pair)
    server.add(plain_row)
    page.add(server)

    status = _group()
    state = ctl.server or {}
    line = state.get("line") or "Not tested yet"
    if state.get("state") == "connected" and state.get("model"):
        line = f"Connected · {state['model']} · {state.get('ms')} ms"
    test_row = Adw.ActionRow(title=line)
    icon = "object-select-symbolic" if state.get("state") == "connected" else (
        "dialog-warning-symbolic" if state else "network-idle-symbolic")
    test_row.add_prefix(Gtk.Image(icon_name=icon, css_classes=["success"] if state.get("state") == "connected"
                                  else (["warning"] if state else [])))
    test_row.add_suffix(w.button("Test", on_click=win.refresh_server))
    status.add(test_row)
    cert = certificate_row(win)
    if cert is not None:
        status.add(cert)
    page.add(status)

    startup = _group("Startup")
    autostart = Adw.SwitchRow(title="Launch at login", subtitle="Starts when you sign in to Plasma, in the system tray")
    autostart.set_active(os.path.isfile(autostart_path()))
    autostart.connect("notify::active", lambda row, _p: win.toast(set_autostart(row.get_active())))
    startup.add(autostart)
    page.add(startup)

    files = _group("Settings file")
    path_row = Adw.ActionRow(title="<tt>" + GLib.markup_escape_text(
        core.config_path().replace(os.path.expanduser("~"), "~")) + "</tt>", subtitle="Same file and keys as the Mac app")
    path_row.add_suffix(w.button(icon="folder-open-symbolic", css=["flat"], tooltip="Open the folder",
                                 on_click=lambda: win.open_uri("file://" + os.path.dirname(core.config_path()))))
    files.add(path_row)
    page.add(files)
    return page


def certificate_row(win):
    """`Pinned · AB12 CD34 EF56 7890` + Forget / `Not trusted yet` + Review / `Changed` + Review (77-9)."""
    config = win.controller.config
    address = server_url.parse(config.app_url) if config else None
    if address is None or not address.is_https:
        return None
    trust = win.controller.trust
    issue = trust.issue(address.origin)
    pin = trust.pin(address.origin)
    if issue is not None and issue.kind == "changed":
        row = Adw.ActionRow(title="Certificate changed", subtitle="Nothing is sent until you review it")
        row.add_prefix(Gtk.Image(icon_name="dialog-error-symbolic", css_classes=["error"]))
        row.add_suffix(w.button("Review…", on_click=lambda: win.review_certificate(issue)))
    elif pin is not None:
        row = Adw.ActionRow(title="Certificate", subtitle=f"Pinned · {pin.short_lines[0]}")
        row.add_prefix(Gtk.Image(icon_name="channel-secure-symbolic"))
        row.add_suffix(w.button("Forget", css=["flat"], on_click=lambda: win.forget_certificate(address.origin)))
    elif issue is not None:
        row = Adw.ActionRow(title="Certificate", subtitle="Not trusted yet")
        row.add_suffix(w.button("Review…", on_click=lambda: win.review_certificate(issue)))
    else:
        row = Adw.ActionRow(title="Certificate", subtitle="Trusted by the system" if trust.link(address.origin) == "ca"
                            else "Checked on the next connection")
        row.add_prefix(Gtk.Image(icon_name="channel-secure-symbolic"))
    return row


def autostart_path() -> str:
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, "autostart", GTK4_AUTOSTART)


def set_autostart(on: bool) -> str:
    """The autostart entry the installer writes too (same file, same Exec), so the switch and the console agree."""
    path = autostart_path()
    try:
        if on:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            binary = shutil.which("whisper-dictate") or shutil.which("whisper-dictate-gtk4") or "whisper-dictate"
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("[Desktop Entry]\nType=Application\nName=Whisper Dictate\n"
                             f'Exec="{binary}"\nIcon=audio-input-microphone\nTerminal=false\n'
                             "StartupWMClass=whisper-dictate\nX-GNOME-Autostart-enabled=true\n")
            return "Saved — starts when you sign in"
        if os.path.exists(path):
            os.unlink(path)
        return "Saved — won't start at sign-in"
    except OSError as exc:
        return f"Couldn't change Launch at login ({exc.strerror or exc})"


# --------------------------------------------------------------------------- Shortcuts
def shortcuts_page(win) -> Adw.PreferencesPage:
    ctl = win.controller
    state = ctl.shortcut_state or core.read_shortcuts_state()
    chords = core.action_chords(state)
    page = _page("Shortcuts", "input-keyboard-symbolic")

    mode = _group("Mode")
    current = str(state.get("mode") or "toggle")
    first = None
    for key, title, subtitle in (("hold", "Hold to talk", "Hold the keys and speak — let go to stop"),
                                 ("toggle", "Press to start and stop", "Press once to start, again to stop")):
        check = Gtk.CheckButton(valign=Gtk.Align.CENTER)
        if first is None:
            first = check
        else:
            check.set_group(first)
        check.set_active(key == current)
        row = Adw.ActionRow(title=title, subtitle=subtitle, activatable_widget=check)
        row.add_prefix(check)
        check.connect("toggled", lambda c, k=key: c.get_active() and k != current and win.change_mode(k))
        mode.add(row)
    page.add(mode)

    portal = ctl.shortcuts
    actions = _group("Global shortcuts",
                     "Assigned by KDE through the GlobalShortcuts portal — no keyboard access needed, Hold too"
                     if portal is not None else "Assigned in KDE System Settings → Shortcuts")
    change = w.button("Change…", tooltip="Opens KDE's editor for these shortcuts" if portal is not None
                      else "Opens KDE's shortcut settings", on_click=lambda: win.open_kde_shortcuts())
    actions.set_header_suffix(change)
    assistant_on = (ctl.server or {}).get("assistant") is not False
    for name, title in ACTION_ROWS:
        if name == "assistant" and not assistant_on:
            continue
        row = Adw.ActionRow(title=title)
        chord = chords.get(name, "")
        accel = w.chord_accelerator(chord)
        trigger = (portal.triggers.get(name) or "") if portal is not None else ""
        if trigger:                                       # what KDE actually bound (it may differ from the hint)
            row.add_suffix(w.label(trigger, css=["dim-label"]))
        elif accel:
            row.add_suffix(Gtk.ShortcutLabel(accelerator=accel, valign=Gtk.Align.CENTER))
        elif chord:
            row.add_suffix(w.label(core.shortcut_display(chord), css=["dim-label"]))
        else:
            row.add_suffix(w.label("Not set", css=["dim-label"]))
        actions.add(row)
    page.add(actions)

    single = _group("Single key")
    singles = (state.get("single_keys") or {}) if isinstance(state.get("single_keys"), dict) else {}
    selected = core.single_key(singles.get("dictate") or "") or ""

    def pick(key):
        try:
            core.write_single_keys({"dictate": key, "translate": singles.get("translate") or ""})
        except (OSError, ValueError) as exc:
            win.toast(f"Couldn't save the single key ({exc.__class__.__name__})")
            return
        ctl.watch_shortcuts()
        win.toast(f"Saved — {core.shortcut_display(key)} is the dictation key" if key else "Saved — no single key")

    single.add(w.combo_row("Dictate with", SINGLE_KEY_ITEMS, selected,
                           subtitle="Right Ctrl / Right Alt alone — needs keyboard access", on_change=pick))
    page.add(single)
    return page


# --------------------------------------------------------------------------- Language & Model
def language_page(win) -> Adw.PreferencesPage:
    config = win.controller.config or core.Config()
    page = _page("Language & Model", "preferences-desktop-locale-symbolic")
    group = _group()
    models = list(MODEL_PRESETS) + ([config.model] if config.model not in MODEL_PRESETS else [])
    group.add(w.combo_row("Model", [(m, m) for m in models], config.model, subtitle="Used for every take",
                          on_change=lambda m: win.apply(lambda c: setattr(c, "model", m),
                                                        f"Saved — the next take uses {m}")))
    language = w.combo_row("Language", LANGUAGE_ITEMS, config.language, subtitle=LANGUAGE_HINTS.get(config.language, ""))

    def set_language(key):
        language.set_subtitle(LANGUAGE_HINTS.get(key, ""))
        win.apply(lambda c: setattr(c, "language", key), f"Saved — {dict(LANGUAGE_ITEMS)[key]}")

    language.connect("notify::selected", lambda r, _p: set_language(LANGUAGE_ITEMS[r.get_selected()][0]))
    group.add(language)
    targets = core.translate_targets_ordered()
    group.add(w.combo_row("Translate target", targets, config.translate_target, search=True,
                          subtitle="Where the Translate shortcut translates into",
                          on_change=lambda t: win.apply(lambda c: setattr(c, "translate_target", t),
                                                        f"Saved — Translate goes into "
                                                        f"{core.translate_target_display_name(t)}")))
    page.add(group)
    return page


# --------------------------------------------------------------------------- Clean Up
def cleanup_page(win) -> Adw.PreferencesPage:
    ctl = win.controller
    config = ctl.config or core.Config()
    server = ctl.server or {}
    read_only = server.get("can_change_settings") is False
    page = _page("Clean Up", "edit-clear-all-symbolic")

    group = _group("Clean up dictated text")
    mode_row = Adw.ActionRow(title="Clean up", subtitle="Tidy the words with the text model, then paste")
    mode_row.add_suffix(w.toggle_group(CLEANUP_ITEMS, config.cleanup,
                                       on_change=lambda k: win.apply(lambda c: setattr(c, "cleanup", k),
                                                                     f"Saved — clean-up {dict(CLEANUP_ITEMS)[k]}")))
    group.add(mode_row)
    # The six P8.1 item 2 tones don't fit a toggle group (mockup drew three): a combo row, like the Mac's pop-up (73-5).
    style = w.combo_row("Style", STYLE_ITEMS, config.cleanup_style, subtitle=STYLE_EXAMPLES.get(config.cleanup_style, ""))

    def set_style(key):
        style.set_subtitle(STYLE_EXAMPLES.get(key, ""))
        win.apply(lambda c: setattr(c, "cleanup_style", key), f"Saved — style {dict(STYLE_ITEMS)[key]}")

    style.connect("notify::selected", lambda r, _p: set_style(STYLE_ITEMS[r.get_selected()][0]))
    group.add(style)
    slow = Adw.SpinRow.new_with_range(core.CLEANUP_TIMEOUT_RANGE[0], core.CLEANUP_TIMEOUT_RANGE[1], 1)
    slow.set_title("If the text model is slow")
    slow.set_subtitle("Paste as spoken after this many seconds")
    slow.set_value(config.cleanup_timeout_sec)
    slow.connect("notify::value", lambda r, _p: win.apply_later(
        "cleanup_timeout_sec", lambda c: setattr(c, "cleanup_timeout_sec", int(r.get_value())),
        f"Saved — as spoken after {int(r.get_value())} s"))
    group.add(slow)
    page.add(group)

    model = _group("Text model", "App-wide: console clean-up and translate use it too. Dictionary terms are kept.")
    tm = server.get("text_model") or {}
    if tm.get("state") == "ready":
        title, subtitle = tm.get("model") or "", f"{tm.get('source') or ''} · ready".strip(" ·")
    elif tm.get("state") == "cloud":
        title, subtitle = "Cloud", "Cloud isn't used for dictation — pick a local model."
    elif tm:
        title, subtitle = "No text model yet", "Takes are pasted as spoken"
    else:
        title, subtitle = "Text model", "Shown once the server answers"
    if read_only:                                          # a paired key never opens /api: show, don't pick
        tm_row = Adw.ActionRow(title="Text model", subtitle=subtitle)
        tm_row.add_suffix(w.label(title, css=["dim-label"]))
        tm_row.add_suffix(w.button(icon="adw-external-link-symbolic", css=["flat"], tooltip="Choose in the console",
                                   on_click=lambda: win.open_console("/#/system?tab=text")))
        model.add(tm_row)
    else:
        model.add(text_model_picker(win, title, subtitle))
    policy = server.get("gpu_policy") or "smart"
    if read_only:
        gpu = Adw.ActionRow(title="GPU sharing", subtitle=GPU_HINTS.get(policy, ""))
        gpu.add_suffix(w.label(dict(GPU_ITEMS).get(policy, policy), css=["dim-label"]))
        model.add(gpu)
        lock = Adw.ActionRow(title="Set in the console", subtitle="Read-only: this computer signs in with a key.")
        lock.add_prefix(Gtk.Image(icon_name="system-lock-screen-symbolic"))
        lock.add_suffix(w.button("Open console", css=["flat"], on_click=lambda: win.open_console("/")))
        model.add(lock)
    else:
        gpu = w.combo_row("GPU sharing", GPU_ITEMS, policy, subtitle=GPU_HINTS.get(policy, ""))
        gpu.connect("notify::selected", lambda r, _p: win.set_gpu_policy(GPU_ITEMS[r.get_selected()][0], r))
        model.add(gpu)
    page.add(model)
    return page


def text_model_picker(win, title: str, subtitle: str) -> Adw.ComboRow:
    """#61b in GTK 4: the models LM Studio / Ollama / Built-in offer, read fresh each time the page is built (so a
    console change shows on reopen), saved with PUT /api/textmodel — the same call as the GTK 3 picker."""
    config = win.controller.config
    row = Adw.ComboRow(title="Text model", subtitle=subtitle)
    row.set_model(Gtk.StringList.new([title or "Looking for models…"]))
    row.set_sensitive(False)
    row._picks = []                                        # noqa: SLF001 — index -> {source, model}

    def fetch():
        status, state = core._app_get_json(config, core.TEXT_MODEL_PATH)   # noqa: SLF001 — the core's own call
        lists = {}
        if status == 200 and isinstance(state, dict):
            for source in ("lmstudio", "ollama", "builtin"):
                code, answer = core._app_get_json(config, f"{core.TEXT_MODEL_PATH}/models?source={source}", 8)  # noqa: SLF001
                if code == 200 and isinstance(answer, dict):
                    lists[source] = answer
        return status, state, lists

    def loaded(result):
        status, state, lists = result
        if status != 200 or not isinstance(state, dict):
            row.set_subtitle("Couldn't read the models — " + ("needs the console password" if status == 401
                                                              else "Whisper ASR didn't answer"))
            return
        items = [r for r in g3.text_model_rows(state, lists) if r.get("kind") == "item" and r.get("pick")
                 and r.get("enabled")]
        if not items:
            row.set_subtitle("No local models found — start LM Studio's server")
            return
        sources = {r["pick"]["source"] for r in items}
        labels = [r["title"] + (f" · {g3.TEXT_MODEL_TITLES[r['pick']['source']]}" if len(sources) > 1 else "")
                  for r in items]
        row._picks = [r["pick"] for r in items]          # noqa: SLF001
        row.set_model(Gtk.StringList.new(labels))
        checked = next((i for i, r in enumerate(items) if r.get("checked")), Gtk.INVALID_LIST_POSITION)
        row.set_selected(checked)
        row.set_sensitive(True)
        row.connect("notify::selected", picked)

    def picked(widget, _pspec):
        index = widget.get_selected()
        if not 0 <= index < len(widget._picks):            # noqa: SLF001
            return
        body = g3.text_model_put_body(widget._picks[index])  # noqa: SLF001
        if body is None:
            return
        name = body.get("model") or body.get("builtin_model") or ""
        widget.set_subtitle("Saving…")

        def saved(result):
            status, _data = result
            text = {200: f"Saved — dictation and Whisper ASR now use {name}",
                    401: "Not saved — needs the console password",
                    409: "Not saved — the worker is busy with a job; try again in a moment"}.get(
                status, "Not saved — Whisper ASR didn't answer")
            widget.set_subtitle(text if status != 200 else f"{g3.TEXT_MODEL_TITLES.get(body['source'], '')} · ready")
            win.toast(text)
            if status == 200:
                win.refresh_server()                     # the cached server state (pill line, tray) follows

        win._run(lambda: core._app_get_json(config, core.TEXT_MODEL_PATH, 20, method="PUT", body=body),  # noqa: SLF001
                 saved)

    win._run(fetch, loaded)                                # noqa: SLF001
    return row


# --------------------------------------------------------------------------- Recording
def recording_page(win) -> Adw.PreferencesPage:
    config = win.controller.config or core.Config()
    page = _page("Recording", "audio-input-microphone-symbolic")
    sources = win.mic_sources
    group = _group()
    group.add(w.combo_row("Microphone", g3.mic_menu_items(config.mic_device, sources), config.mic_device,
                          subtitle=g3.mic_hint(config.mic_device, sources).replace(" and the pill says so", ""),
                          on_change=lambda name: win.write_key("MIC_DEVICE", name, "Saved — microphone changed")))
    limit = Adw.SpinRow.new_with_range(0, 3600, 10)
    limit.set_title("Max seconds")
    limit.set_subtitle("0 = no limit")
    limit.set_value(config.max_seconds)
    limit.connect("notify::value", lambda r, _p: win.apply_later(
        "max_seconds", lambda c: setattr(c, "max_seconds", int(r.get_value())),
        f"Saved — stops at {int(r.get_value())} s" if r.get_value() else "Saved — no limit"))
    group.add(limit)
    page.add(group)

    silence = _group()
    stop = Adw.SwitchRow(title="Stop after silence", subtitle="Stops by itself after you stop speaking")
    stop.set_active(config.auto_stop_silence)
    seconds = Adw.SpinRow.new_with_range(0.5, 10, 0.5)
    seconds.set_title("Seconds of silence")
    seconds.set_digits(1)
    seconds.set_value(config.silence_sec or core.DEFAULT_SILENCE_SEC)
    seconds.set_sensitive(config.auto_stop_silence)
    stop.connect("notify::active", lambda r, _p: (seconds.set_sensitive(r.get_active()), win.apply(
        lambda c: setattr(c, "auto_stop_silence", r.get_active()),
        "Saved — stops after silence" if r.get_active() else "Saved — runs until you stop it")))
    seconds.connect("notify::value", lambda r, _p: win.apply_later(
        "silence_sec", lambda c: setattr(c, "silence_sec", float(r.get_value())),
        f"Saved — {r.get_value():g} s of silence"))
    silence.add(stop)
    silence.add(seconds)
    page.add(silence)

    extras = _group()
    bubble = Adw.SwitchRow(title="Mic bubble", subtitle="Hold it to dictate; release to stop")
    bubble.set_active(config.show_mic_bubble)
    bubble.set_tooltip_text("Drawn by the pill, which comes after the laptop spike — the setting is kept")
    bubble.connect("notify::active", lambda r, _p: win.apply(lambda c: setattr(c, "show_mic_bubble", r.get_active()),
                                                             "Saved"))
    extras.add(bubble)
    preview = Adw.SwitchRow(title="Show words while speaking", subtitle="Live preview in the pill")
    preview.set_active(config.preview)
    preview.connect("notify::active", lambda r, _p: win.write_key("PREVIEW", core.bool_value(r.get_active()), "Saved"))
    if (win.controller.server or {}).get("preview") is False:
        preview.set_sensitive(False)
        preview.set_subtitle("Turned off in the console — System → Dictation → Live preview.")
    extras.add(preview)
    page.add(extras)
    return page


# --------------------------------------------------------------------------- Calls (P5 S10, #80-6 A)
def calls_page(win) -> Adw.PreferencesPage:
    keys = conf.meeting_keys(win.credentials.path)
    page = _page("Calls", "call-start-symbolic")

    record = _group("Record calls")
    if win.controller.calls.view()["detect_available"] is False:
        missing = Adw.ActionRow(title="Can't see meeting apps", subtitle="Needs pactl (pipewire-pulse)")
        missing.add_prefix(Gtk.Image(icon_name="dialog-warning-symbolic", css_classes=["warning"]))
        record.add(missing)
    detect = Adw.SwitchRow(title="Ask to record calls",
                           subtitle="When a meeting app uses the mic for 8 s. Nothing records until you press Record.")
    detect.set_active(keys["detect"])
    detect.connect("notify::active", lambda r, _p: win.write_key(
        "MEETING_DETECT", core.bool_value(r.get_active()),
        "Saved — asks to record calls" if r.get_active() else "Saved — never asks; Record a Call is in the tray"))
    record.add(detect)
    record.add(w.combo_row("Call audio", CALL_TAP_ITEMS, keys["tap"], subtitle="What the other side is recorded from",
                           on_change=lambda k: win.write_key("MEETING_TAP", k,
                                                             f"Saved — records {dict(CALL_TAP_ITEMS)[k].lower()}")))
    record.add(Adw.ActionRow(title="When the call ends", subtitle="Asks after 30 s · stops by itself after 2 min"))
    page.add(record)

    apps = _group("Meeting apps", "Off = never asked for that app")
    on = set(keys["apps"])
    browsers = [a for a in core.MEETING_APPS if a.is_browser]

    def switch(title, ids, prefix, subtitle=""):
        row = Adw.SwitchRow(title=title, subtitle=subtitle)
        row.add_prefix(prefix)
        row.set_active(all(i in on for i in ids))

        def toggled(r, _p):
            (on.update if r.get_active() else on.difference_update)(ids)
            win.write_key("MEETING_APPS", ",".join(i for i in core.MEETING_APP_IDS if i in on),
                          f"Saved — {'asks' if r.get_active() else 'never asks'} for {title}")
        row.connect("notify::active", toggled)
        apps.add(row)

    for app in (a for a in core.MEETING_APPS if not a.is_browser):
        switch(app.name, [app.id], Adw.Avatar(size=32, text=app.name, show_initials=True))
    switch("Browsers", [a.id for a in browsers], Adw.Avatar(size=32, icon_name="web-browser-symbolic"),
           ", ".join(a.name for a in browsers) + " · for Meet and Teams on the web")
    page.add(apps)

    calendar = _group("Calendar")
    console = Adw.ActionRow(title="Console calendars",
                            subtitle="Microsoft 365, Google and calendar links are set up in the console.")
    link = w.button("Open ↗", css=["flat"], tooltip="Open the console's calendars in the browser",
                    on_click=lambda: win.open_console("/#/system?tab=connections"))
    link.update_property([Gtk.AccessibleProperty.LABEL], ["Open the console's calendars in the browser"])
    console.add_suffix(link)
    calendar.add(console)
    page.add(calendar)
    return page


# --------------------------------------------------------------------------- Paste
def paste_row(win, title: str = "Paste at the cursor") -> Adw.ActionRow:
    ctl = win.controller
    config = ctl.config or core.Config()
    status = g3.paste_status(ctl.paste_state, portal=config.paste_portal,
                             ydotool=shutil.which("ydotool") is not None)
    ready = status["state"] == "ready"
    subtitle = "Allowed by KDE · pastes where you were typing" if ready else status["hint"]
    row = Adw.ActionRow(title=title, subtitle=subtitle)
    row.add_prefix(Gtk.Image(icon_name="object-select-symbolic" if ready else "dialog-information-symbolic",
                             css_classes=["success"] if ready else ["dim-label"]))
    action = w.button(status["button"], on_click=lambda: win.paste_button(status["button"]))
    action.set_sensitive(status["enabled"])
    row.add_suffix(action)
    return row


def paste_page(win) -> Adw.PreferencesPage:
    config = win.controller.config or core.Config()
    page = _page("Paste", "edit-paste-symbolic")
    group = _group()
    group.add(paste_row(win))
    group.add(w.combo_row("Paste with", PASTE_CHORD_ITEMS, config.paste_chord, subtitle="The keys the app presses for you",
                          on_change=lambda k: win.apply(lambda c: setattr(c, "paste_chord", k),
                                                        f"Saved — pastes with {dict(PASTE_CHORD_ITEMS)[k]}")))
    restore = Adw.SwitchRow(title="Restore clipboard", subtitle="Puts back what you had copied after pasting")
    restore.set_active(config.restore_clipboard)
    restore.connect("notify::active", lambda r, _p: win.write_key("RESTORE_CLIPBOARD", core.bool_value(r.get_active()),
                                                                  "Saved"))
    group.add(restore)
    page.add(group)
    return page


# --------------------------------------------------------------------------- Access
def access_page(win) -> Adw.PreferencesPage:
    page = _page("Access", "security-high-symbolic")
    group = _group()
    group.add(paste_row(win))
    portal = win.controller.shortcuts
    shortcuts = Adw.ActionRow(title="Global shortcuts",
                              subtitle="GlobalShortcuts portal — no keyboard access needed" if portal is not None
                              else "KDE custom commands (the GlobalShortcuts portal isn't available)")
    shortcuts.add_prefix(Gtk.Image(icon_name="dialog-information-symbolic", css_classes=["dim-label"]))
    shortcuts.add_suffix(w.button("Change…", on_click=win.open_kde_shortcuts))
    group.add(shortcuts)
    listener = read_listener()
    needs = listener.get("state")
    keyboard = Adw.ActionRow(title="Keyboard access",
                             subtitle="Only needed for a single key (Right Ctrl / Right Alt)" if portal is not None
                             else "Only needed for a single key (Right Ctrl / Right Alt) and Hold to talk")
    keyboard.add_prefix(Gtk.Image(icon_name="dialog-information-symbolic", css_classes=["dim-label"]))
    word = {"ready": "Granted", "no-permission": "Not granted", "failed": "Not working", "off": "Not needed"}.get(
        needs, "Not needed")
    keyboard.add_suffix(w.label(word, css=["dim-label"]))
    group.add(keyboard)
    page.add(group)
    return page


def read_listener() -> dict:
    import json
    try:
        with open(core.listener_state_path(), encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


PAGES = (("connection", "Connection", "network-server-symbolic", connection_page),
         ("shortcuts", "Shortcuts", "input-keyboard-symbolic", shortcuts_page),
         ("language", "Language & Model", "preferences-desktop-locale-symbolic", language_page),
         ("cleanup", "Clean Up", "edit-clear-all-symbolic", cleanup_page),
         ("recording", "Recording", "audio-input-microphone-symbolic", recording_page),
         ("calls", "Calls", "call-start-symbolic", calls_page),
         ("paste", "Paste", "edit-paste-symbolic", paste_page),
         ("access", "Access", "security-high-symbolic", access_page))

