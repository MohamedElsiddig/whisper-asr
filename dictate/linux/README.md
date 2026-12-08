# Whisper Dictate — Linux (Wayland)

Press a shortcut once, speak, press it again — or hold the round mic bubble — and the text is typed at
your cursor by your own Whisper model. Wayland has no hold-to-talk on a shortcut (KDE delivers only
the key press), so the shortcut is a toggle and holding lives on the on-screen bubble. Nothing is
installed by this script and nothing runs in Docker — it talks to the app you already run.

Two entry points share one engine (`dictate_core.py`), one config file, one log and one set of exit
codes:

| Entry point | What it is |
|---|---|
| `whisper-dictate` | **the app** (design #42): floating pill + tray icon + settings window, GTK3 |
| `dictate.sh` | the headless fallback for SSH, a broken Python or no display (GS-6: + clean-up and the dictionary guard) |
| `whisper-dictate-gtk4` | **P12, in testing (KDE Plasma 6 only):** the GTK 4 + libadwaita app — Settings + History window, Welcome/pairing with certificate pinning, own tray; P8.2 part 2: the pill on gtk4-layer-shell (needs `/usr/lib/libgtk4-layer-shell.so`; without it notifications + tray) with live preview, edit and the assistant answer card, and global shortcuts through the GlobalShortcuts portal (Hold without the input group). Run only one of the two apps. See `docs/LINUX-GTK4-HANDOFF.md`; tests `make dictate-linux-gtk4-test` |

## The app — `whisper-dictate`

At rest it is a **56 × 56 round mic bubble** at the bottom of the screen: hold it with the mouse to
dictate, release to stop and transcribe. While a take runs it expands into a floating **300 × 56
pill** (mic level, timer, `Dictate` / `Translate → Arabic`, `Stop`), then shows `Done · typed` with a
35-character preview and a `Copy` button, and after the 5 s drain it collapses back to the bubble
(`Done · pasted` and `Copied` stay 8 s, because a paste can still need you; while a take is listening, hovering the
pill swaps the level bars for a `×` that cancels it, #62b);
failures say `Can't reach the app`, `Couldn't record`, `Nothing heard`, `Couldn't translate` or `Limit
reached`. Neither the bubble nor the pill takes focus, so the text still lands in the window you were
in. A **tray icon** carries the state (idle, recording, transcribing, translating, **cleaning up**, error,
app unreachable) and its menu is the Mac's own (design #62a, owner-approved 2026-10-30): the status line,
`Start Dictation` / `Stop and Transcribe`, `Cancel`, `Paste as Spoken` (while cleaning up), `Translate into
<target>` (an action, like the Mac's), `Last transcript` (a plain label — the menu never carries the
text, see below), `Retry Last Take`, `Copy Last
Transcript`, `Shortcut Mode ▸` (the same two modes the Settings picker writes), `Open Whisper ASR`,
`Settings…` and `Quit Whisper Dictate`. The menu is **text-free** (W5, privacy): the `dbusmenu` is readable
by every process in the session, so it never shows the dictation — `Copy Last Transcript` puts it on the
clipboard and the pill is the only place a preview appears. When the app can't be reached the header becomes
`Can't reach the app` + `<host:port> — is Whisper ASR running?` and `Try Again` (a 30 s background probe
drives it), Start/Translate grey out and `Shortcut Mode` hides. The **settings window** (design #55c-gtk
"L1 revised", owner-approved 2026-10-29) is a `Gtk.StackSidebar` with seven pages — **Connection ·
Shortcuts · Language & Model · Clean up · Recording · Paste · Access** — over the same
`~/.config/whisper-asr/dictate.conf` (atomically, 0600, unknown keys kept). A rounded **status card** on every page shows the app's state, `Connected · <model> ·
<n> ms`, the paste grant, hold's keyboard access and the two chords, with the **Test connection** button;
the sidebar marks **Access** with `!` while the paste grant or hold's keyboard access is missing. Each
page is one or two rounded groups with a hairline between rows; on/off rows are **switches**; the footer
is KDE's **Close / Apply**: `Apply` validates, saves and **stays open** (the banner says
`Saved — takes now go to <host>.`), and `Close` only hides the window, which keeps the app and its
hold-to-talk listener alive.

- **Connection:** `App URL`, `Password` (`Stored 0600.`), the config file's own path and **Open folder**
  (it opens `~/.config/whisper-asr` in the file manager), and a **Startup** group with `Launch at login`
  (#62e): the switch follows `~/.config/autostart/whisper-dictate.desktop` and Apply asks the host helper
  (`set_autostart`); it is greyed with `Install Whisper Dictate from the console first` on an app the
  console never installed.
- **Shortcuts:** `Shortcut mode` (Hold to talk / Press to start and stop, with the one-sentence hint),
  `Dictate` (`Meta+Ctrl+D`) and `Translate` (`Meta+Alt+T`) — the key combinations are **owned by KDE**, so
  `Change Key Combination…` opens KDE's own shortcut editor; each row's ▾ also offers a **single key**
  (`Right Ctrl`, `Right Alt`) that this app reads itself, with `Right Super` and `Fn` greyed and their reason
  (see *Single key* below).
- **Language & Model:** `Model` (also takes a typed name that is not one of the two presets),
  `Language`, and `Translate target` — a button that opens a scrollable list of the 26 targets (it stays
  open while you click; Up/Down + Enter to pick, Escape to close). All four pickers are menu buttons with
  a chevron and a popover list, because a Gtk.ComboBoxText's popup closed on its first click on KDE
  (owner, 2026-10-24 and 2026-10-27).
- **Clean up** (#58c, owner-approved 2026-10-29): `Clean up` Off · On · Only the translate key, `Style`
  Light · Standard · Formal with its one-line hint and example, `If the text model is slow` (3–120 s),
  the **text model picker** (#61b: a menu button with LM Studio / Ollama / Built-in sections, sizes and
  context, `Refresh List`, `More Options in Text model…`; cloud is never selectable; the menu stays inside the
  window and PageUp/PageDown scroll its list), its one status line and
  `GPU sharing` Off · Smart · Always swap (the app's own setting, read and written through `/api/gpu-share`).
  A text model pick and the GPU sharing choice apply with **Apply**; the reload, the model list and the GPU
  policy read in the background, so the window never waits on LM Studio. `Clean up` Off dims Style and the
  slow row.
- **Recording:** `Microphone` (#62d: `System default (<default source>)` or one of the PipeWire capture
  sources, stored as `MIC_DEVICE=<node.name>` and used as `pw-record --target`; a saved mic that is gone
  says `Saved mic · not connected` in amber and takes fall back to the default, with the pill showing
  `Using <default>` for the first 4 s; an unplugged headset that the 60 s source watch missed still fails
  the take once — it is then recorded again from the system default with no `--target` (W3), so the take
  degrades instead of saying `Couldn't record`; with no source list at all (no `pw-dump`) the row says the
  device is used unless unplugged and never claims it is gone; the headless `dictate.sh` always records
  from the system default),
  `Max seconds`, `Stop after silence` (switch + seconds), `Mic bubble`.
- **Paste** (KDE Wayland): `Paste at the cursor` with its `Allow now` / `Revoke` button, `When to
  paste` (`Ctrl+V` / `Shift+Insert`), and `Restore clipboard` (#62f, `RESTORE_CLIPBOARD`, on by default):
  what you had copied comes back a moment after the paste, never over a clipboard something else changed.
  After an Apply that changed App URL or Password while the last take is still retryable, the pill offers
  `Settings changed` / `Retry the last take?` (see *Clean-up, Retry and the clipboard* below).
- **Access:** the same KDE paste grant and hold's keyboard access (the `input` group), each with its own
  sentence.

The window is **692 × min(768, screen − 120)** — the 500 px content column plus the sidebar
and the window's margins; every page
is shorter than the window, so nothing needs the old whole-form scroll, and on a shorter screen each page
scrolls inside the window. The rounded boxes and the status card are the design's own
`p55-gtk-rounded.css`, embedded in the app (only `dictate/linux/` is installed) and loaded through one
`Gtk.CssProvider`; it uses named theme colours, so Breeze and Breeze Dark recolour it. The two status
colours are the exception: the theme's `@success_color` / `@warning_color` are only 1.99–2.87:1 on a
light base, so `✓` / `⚠` use the mockup's own explicit pair — `#1d7a3c` / `#a25a00` on a light theme,
`#5fd38d` / `#f5b356` on a dark one (4.60–9.90:1 measured across Breeze light, Adwaita light/dark
and Breeze dark bases; the tightest is `#a25a00` on Breeze light's `#eff0f1` at 4.60) — picked from
`gtk-application-prefer-dark-theme` and, when that says light, from the theme's resolved background, and
reloaded if the theme changes while the app runs.

Run it from the repo:

```sh
dictate/linux/whisper-dictate              # tray + the idle mic bubble
dictate/linux/whisper-dictate --toggle     # what the shortcut calls
dictate/linux/whisper-dictate --translate  # into the target chosen in Settings
dictate/linux/whisper-dictate --settings   # the settings window
dictate/linux/whisper-dictate --quit
```

Arguments: `--toggle`, `--translate`, `--cancel`, `--settings`, `--quit`, `--no-pill` (tray +
notifications only), `--self-test` (fake-driven engine and socket checks, no display needed),
`--listener-probe [--seconds N]` (the keyboards the listener can read; see *Hold to talk* below),
`--portal-test [--restore] [--no-paste]` (the KDE portal spike below), `--version`.

- **No focus, always on top.** GTK3 toplevel launched with `GDK_BACKEND=x11` (the Wayland session runs
  XWayland): undecorated, keep-above, `set_accept_focus(False)`, `UTILITY` hint, no taskbar/pager entry,
  placed on the pointer's monitor 72 px above its work area. The toplevel is 5 px larger per side than
  the shape it draws, because the cairo shadow (three rings, α .05/.07/.10, y + 1 — design #45 45a)
  has to be painted outside the disc and the pill; the decided 56 × 56 bubble and 300 × 56 pill are
  what you see, and the rim is 28 %. If KWin refuses to keep it above, the tray
  icon still carries the state and errors are also notifications.
- **Hold to dictate (the mic bubble).** One window in two shapes: at rest the 56 × 56 bubble, during a
  take the 300 × 56 pill, and back to the bubble when the Done drain runs out (it never vanishes). If
  the window goes away — the compositor destroys it, or it is unmapped while GTK still reports it as
  shown (checked against the actual screen state, not just the widget flags) — the app rebuilds or
  re-maps it itself: the take's tick during a take, a 2 s watch at rest. It logs `pill window
  recreated` / `pill window re-shown` (one line per repair attempt, at most every 2 s, so a window
  that cannot be recovered never floods the log). A KDE `.desktop` shortcut only reports the
  key *press*, so in **toggle** mode holding the shortcut cannot work and the bubble
  is the hold-to-talk surface instead; **hold** mode reads the keyboard itself so the chord's release
  ends the take (see *Hold to talk* below). Press starts a take (in the tray's translate mode when that is
  on), release stops and transcribes; if the take already ended (silence auto-stop, the 300 s limit,
  cancel) the release does nothing. Tooltip `Hold to dictate`. `SHOW_MIC_BUBBLE=off` (Settings →
  Recording → Mic bubble) keeps the old behaviour for the idle state: no window until a take starts.
  Once the level slot is empty (any Done or failure state) it is hidden rather than left blank, so
  the words start at the pill's inset and the quote gets the whole line. `--no-pill` is
  tray-and-notifications only — no window at all, but the take is still watched: the `MAX_SECONDS`
  limit and the silence auto-stop run as usual (tray state, notification, then it transcribes), they
  only have nothing to draw.
- **Auto-stop after silence.** Once speech has been heard, `SILENCE_SEC` (default 2.5 s) below
  `SILENCE_RMS` (default 0.01, about −40 dBFS) stops and transcribes the take by itself; it never
  triggers before the first speech, and any sound restarts the wait. Settings → Recording →
  `Stop after silence` (`On` + seconds, the hint says `Stops by itself after you stop speaking.
  0 = never.`, and `0` is kept as-is on Apply). While the watch counts, the pill's second line reads
  `Dictate · quiet 1.2 s` (up to `SILENCE_SEC`), so the stop never comes out of nowhere; afterwards it
  reads `Auto-stopped · 3.2 s of audio` while it transcribes — it never claims `Done` before the
  POST — and the log records it. The manual Stop, the shortcut and the 300 s `MAX_SECONDS` watchdog all
  still work.
- **One instance.** The Gio app id plus `$XDG_RUNTIME_DIR/whisper-asr/dictate.sock` (0600, verbs
  `toggle|translate|cancel|status`). A second `whisper-dictate` press, and `dictate.sh` itself, forward
  the verb and exit 0. A stale socket is taken over. The pid file is
  `$XDG_RUNTIME_DIR/whisper-asr/dictate.pid`, removed on quit. The script's take lock remains the second
  guard, so two recorders can never run at once.
- **No display, no crash.** `whisper-dictate --toggle` with no display `exec`s `dictate.sh`'s headless
  take and passes its exit code through; `--settings` says so on stderr. A missing tray typelib falls
  back to notifications, and a missing icon falls back to the stock microphone icon with a log line.
- **Same contract as the script:** `POST /v1/audio/transcriptions` / `/v1/audio/translations`,
  multipart with `model`, `response_format`, optional `language` and `prompt`, `Authorization: Bearer`
  when a password is set, the same log (`~/.local/state/whisper-asr/dictate.log`, never the transcript or
  the password), the same failed take at `~/.local/state/whisper-asr/failed.wav`, and exit codes
  0/1/2/3/4.
- **Translate target.** The second shortcut translates into the language picked in
  **Settings → Language & Model → Translate target** (stored as `TRANSLATE_TARGET` in the config, `en` by
  default; a missing key means English, and an unknown code falls back to English with a log line). The
  target is frozen when the take starts, like the mode, and the pill/tray show its English name.
  - **English** (the default): unchanged — one `POST /v1/audio/translations`, Whisper's own translate
    task, no text model needed.
  - **Any other language:** the take is transcribed first with the normal fields (configured `MODEL`,
    `LANGUAGE`, the vocabulary prompt), then `POST /v1/text/translate {"text", "target", "source"}`
    runs, with `source` set from `LANGUAGE` (or `null` when it is `auto`). The vocabulary terms are
    applied server-side for that call — the app does not send them. No text model configured on the
    server is the common failure: the pill says `Couldn't translate` + the server's reason, a
    notification carries `Couldn't translate — …`, **nothing is typed**, the original transcript stays
    in `Copy last transcript`, and `Retry` re-runs only the translation (it never re-records). A
    translation failure maps to exit code **3** (app/HTTP) and is never retried automatically.
  - English is always the safe choice: it needs no text model and is the fastest.
- **Typing:** `wtype` with the text on stdin. KWin has no virtual-keyboard protocol, so on KDE Wayland
  it fails (`Compositor does not support the virtual keyboard protocol`) and the app tries `xdotool`:
  `xdotool type` for Latin/ASCII text when `DISPLAY` is set (an XWayland target), else the GTK clipboard
  plus an `xdotool key ctrl+v`. Only when that paste fails does it fall back to `Copied` /
  `Press Ctrl+V to paste` (8 s, quiet tone, `Copy`); the fallbacks are logged with their reason,
  never the text.
- **Icons (55a, approved 2026-10-29):** the console's **Voice bars** mark as six 18 × 18 **symbolic**
  SVGs, `icons/whisper-dictate-{idle,listening,busy,translating,error,offline}-symbolic.svg` —
  `currentColor` only and no hardcoded colour, so Plasma recolours them for a light or dark panel.
  The tray picks one per state:
  - **idle** — the five outline bars;
  - **listening** — recording: the bars knocked out of a filled rounded square;
  - **busy** — transcribing: the filled square with three dots (also `limit-reached` and
    `paste-waiting`, where the app is waiting on something);
  - **translating** — recording's square plus the → badge, used for a **translate take** while it
    records and while it waits on the app (instead of listening/busy);
  - **error** — the outline bars plus the knocked-out `!` badge, for a per-take failure;
  - **offline** — the dimmed bars plus ⊘, used when the app can't be reached (`app-unreachable`)
    instead of the error icon.

  The geometry is copied from `design/whisper-ui/mockups/p55-icons/bars/` (same 18 × 18 viewBox, five
  bars on the 0.5 pt grid); the console brand mark is unchanged.
- **Install layout** the app resolves at startup: `dictate_core.py` and `icons/` either next to the app,
  or in `~/.local/share/whisper-dictate/` (what the installer uses), or under `$WHISPER_DICTATE_HOME`.
  The **three** menu entries are written by the installer itself (`worker/dictate-install.sh`), not from
  a file in this folder: the visible **Whisper Dictate** entry (opens the tray/settings, **no** shortcut
  chord), and two hidden entries that carry the chords — **dictate** (`Exec=… --toggle`) and
  **translate** (`Exec=… --translate`). KDE launches the entry whose `X-KDE-Shortcuts` matches, so the
  chord must sit on an entry that actually performs the verb. An older two-entry install is migrated on
  the next **Enable dictation** (the existing dictate chord moves to the hidden entry). A chord is 1–4
  modifiers plus a key (`Meta+Alt+D`), or a **single safe key** with none: `F1`–`F24`, `Print`, `Pause`
  or `ScrollLock` — a bare letter or digit would type into the window the owner is in, so those (and
  `Space`, `Enter`, `Tab`, the modifiers themselves) still need one. Changing a chord applies **at once**:
  after `kbuildsycoca6`, the installer pushes the pair through KGlobalAccel's D-Bus API
  (`setShortcut`, flags `6` = `SetPresent|NoAutoloading`), which updates the live grab and
  `~/.config/kglobalshortcutsrc`. KDE is detected from the three desktop variables, and — because the
  host helper is a systemd user service with **none** of them — from a read-only
  `NameHasOwner("org.kde.kglobalaccel")` on the session bus when the environment is empty; a rebind that
  cannot run logs `shortcuts: live rebind skipped (<reason>)` instead of going quiet (2026-10-27,
  owner-reported: a new chord used to need a restart, then silently did nothing through the helper).
- **Not verified yet:** a real press by the owner of a *changed* KDE shortcut (a synthetic `xdotool` F8 take
  plus the KGlobalAccel read-back proved the rebind here), a real microphone take through the pill, holding the
  bubble on the real session (its press/release and the collapse back; the sizes it asks for and the
  post-map retry are covered headlessly, the actual KWin geometry is not), a real hold of the shortcut
  in hold mode (the listener reads this box's keyboards — 10 pass the "is it a keyboard" test — but
  whether the NuPhy reports one keystroke twice and the KWin hold/release timing still need the owner's
  own press; nothing in the test suite opens `/dev/input`), the silence auto-stop on real
  speech and room noise, the real `/v1/text/translate` endpoint and text model, and the visual look on
  the KDE panel/desktop — all of that needs the owner's desktop.
- **Tests:** `python3 -I dictate/linux/test_whisper_dictate.py` — no display, mic, app or Docker (temp
  HOME/XDG, fake `pw-record`/`wtype`/`notify-send`, a fake HTTP app on 127.0.0.1). It covers the config
  round-trip (`TRANSLATE_TARGET`, `AUTO_STOP_SILENCE`, `SILENCE_SEC`, `SILENCE_RMS`, `SHOW_MIC_BUBBLE`,
  `PASTE_PORTAL`, `PASTE_CHORD`, including defaults for an older config and `SILENCE_SEC=0` = never
  stop), shortcuts, both translate
  paths (English = Whisper only; other = transcript + `POST /v1/text/translate`), translation failures
  (409/502/422/refused) with retry-without-recording, every pill state and exit-code mapping, the
  silence watch (never before speech, the configured quiet stretch, a new word restarting it, one-shot),
  the bubble/hold decisions (press starts, release stops, release after an auto-stop is a no-op, hidden
  when the setting is off), the quiet countdown's copy and its tick, the socket verbs (including stale-socket takeover and second-instance
  forwarding), the installed-layout resolver, the icon fallback, log hygiene and the typing chain
  (`wtype` → `xdotool` → clipboard/Ctrl+V, with fake helpers and `DISPLAY` cleared). Hold to talk is
  covered without a device: the key table is checked against `/usr/include/linux/input-event-codes.h`
  and against `parse_chord`'s own vocabulary both ways, the chord rules (autorepeat, a modifier released
  first, one release per take, one keystroke reported by two devices, a vanished device, `SYN_DROPPED`,
  a missed key-up, the latch, two chords) are driven through the matcher, and the listener runs over real
  pipes with its four device seams patched — so the select loop, partial reads, hotplug, `stop()` under a
  second and "no `EVIOCGRAB`, every open `O_RDONLY`" are real checks with `/dev/input` never opened.
  `dictate/linux/Dockerfile.test` ships `broadwayd`, `pycairo` and a few fonts so that the window probe also
  runs in Docker (`make dictate-linux-test`); the two checks that compare *character widths* with Pango print
  `SKIP` unless the font is the owner's own `Noto Sans 10`.
  The GTK windows are constructed in a **headless Broadway child process** (`broadwayd`, no X/Wayland,
  the child refuses to draw if GTK opens anything but Broadway): it checks that the bubble's disc and
  mic glyph keep their contrast in a light and a dark theme (and fall back to a dark disc with a light
  glyph when the theme has no surface), that each mode asks for its own size with a post-map retry,
  that the drawn pill is 300 × 56 with its drain bar inside the 28 px radius, that the empty level slot
  is hidden (and drawn when it has bars or a spinner), that the shadow rings fade outward and stop
  inside their 5 px room, that a listening pill offers the hover `×` and the B2 offer shows its `Retry` and `×`
  (the hover is a real crossing event on the pill's own GdkWindow, which is where GTK3 delivers one), and that
  the stop glyph is white in both themes (the L10 defect); and the settings window: the seven sidebar
  pages with every field and hint on its own page, the Clean up page's dimmed Off state, the #61b text model menu
  (grouped sections, the saved row ticked, a pick staged for Apply, the popover fitted inside the window, its
  rows' own insets and PageDown reaching the last row), the Microphone row's two states, the ON
  switch's own colour pair (a white knob in both schemes) and the two new switches, the rounded
  `Gtk.Frame.wd-group` > `Gtk.ListBox.wd-boxed` boxes with their inset
  hairlines, the pages' natural heights and PageUp/PageDown scrolling a page taller than the window
  (the Clean up page reaches its Text model row and GPU sharing that way), the status card
  (state, connection/model/latency, paste grant, keyboard access, both chords, and its `Test connection`
  button going through the same `core.test_connection` path), the `!` on Access appearing only while a
  permission is missing, the switches and `Apply`'s validation, `Change…` asking the app to open KDE's
  shortcut editor, a mode save following `shortcuts.json` and keeping the window open, Close hiding the
  window instead of destroying it (the 2026-10-29 fix), and a `SILENCE_SEC=0` form round-trip. The real
  KWin geometry and the look under the owner's Plasma theme still need the desktop session;
  `whisper-dictate --self-test` additionally runs the fake-driven engine sequence from the app itself.

## Clean-up, Retry and the clipboard (P8 GS-6 — parity with the Mac app)

- **Clean-up** (`CLEANUP=off|on|translate-only`, `CLEANUP_STYLE=light|standard|formal`, `CLEANUP_TIMEOUT_SEC` 3–120,
  defaults off / light / 15 — same keys and rules as the Mac, shared vectors in `dictate/testdata/cleanup.json`).
  With it on, the transcript goes to `POST /v1/text/cleanup` (the app's System → Text model text model, never a cloud
  one) and the client waits the timeout + 2 s. Translate into English is cleaned as English; other targets send the
  style on `/v1/text/translate` (one model call). Any failure pastes the words **as spoken** (`done-*-raw`, the pill
  says why); `As spoken` on the pill pastes at once while it cleans; `Retry` after "Pasted as spoken" **copies**
  the cleaned text, never types it twice, and a new press drops it. `dictate.sh` does the same (no pill: a
  notification), using `dictate_core.py` from next to itself or the installed copy.
- **Dictionary guard** (always on, also with clean-up off): a transcript that is only your dictionary list is
  never pasted (`Didn't paste`, Copy keeps the words); `dictate.sh` exits 4.
- **Retry B** (owner 55b): Retry posts with the **current** `APP_URL`/`PASSWORD` from dictate.conf; the take's
  language, model, mode and target stay frozen. A failed paste is retried from the kept text (nothing re-sent).
  **Retry Last Take** is in the tray menu while a failed take kept its audio, and **B2** (owner, 29 Oct) puts the
  offer on the pill itself: `Settings changed` / `Retry the last take?` with `Retry` (tooltip *Retry with the new
  settings (the same language and mode)*) and a `×`, shown for 8 s after an Apply that changed App URL or Password
  while the last take is still retryable; the `×` dismisses it and the tray item stays. Retry runs on a worker
  thread like a stop, so the pill shows Transcribing… / Cleaning up… (with As spoken); only the audio THIS take
  kept is ever re-sent.
- **Clipboard restore** (owner, 30 Oct): when the text went in through the clipboard and a paste chord (the KDE
  portal, or the clipboard + Ctrl+V fallback), the previous clipboard comes back 1.0 s later (1.5 s after a portal
  press — longer than the Mac's 0.4 s because a Linux Ctrl+V reaches the app later) — only if the clipboard still
  holds our text. A clipboard that can't be read is left alone (never cleared), a password manager's entry
  (`x-kde-passwordManagerHint`) is never read or restored, and the clipboard is never read on the GTK loop.
  Text left for your own Ctrl+V (Copied / portal denied) is never restored over;
  `wtype`/`xdotool type` never touch the clipboard. `wl-paste`/`wl-copy` (Wayland) or `xclip` (X11) restore one
  representation (text first, else an image). `RESTORE_CLIPBOARD=off` in dictate.conf turns it off — and
  **Settings → Paste → Restore clipboard** (#62f) is the switch that writes that key. Clipboard contents are never
  logged.
- **Refused shortcuts** (owner, 30 Oct): Shift+key, Ctrl+V / Shift+Insert (this app's paste chords) and Ctrl or
  Meta (+Shift) + A C F N O P Q R S T V W X Y Z are refused by the installer, and a refused or unreadable chord in
  `shortcuts.json` (a non-string value, or a lone `Fn`, which Linux cannot hear) is read as the default and logged;
  the installer still publishes an installed refused chord as it is, with `refused: {key: why}` in its status, and
  replaces it with the default on the next Enable
  (`dictate/testdata/chords.json` `refusals`). F1–F24, Print, Pause and ScrollLock stay allowed.

## Hold to talk (the shortcut's own release)

KDE reports only the key **press** of a global shortcut, so "hold the shortcut, speak, let go" cannot be
built on KGlobalAccel. In **hold** mode the app therefore reads the keyboard itself: a thread inside the
same `whisper-dictate` process opens `/dev/input/event*` (pure stdlib — `struct`/`fcntl`/`select`, no
`python-evdev`, no root, no systemd, no uinput, no udev rule, no second daemon) and ends the take on the
**main key's release**. Toggle is the default and is byte-for-byte what it was; hold mode is switched on
by the mode in `shortcuts.json` — from **Settings → Shortcuts → Shortcut mode**, or by the card's Enable.

- **Where the choice lives:** `~/.local/state/whisper-asr/shortcuts.json`, written by
  `worker/dictate-install.sh` only — `{mode: "toggle"|"hold", requested, chords: {dictate, translate},
  hold_available, written_at}`. It is not in `dictate.conf`: the web card runs inside the app's container
  and cannot write host config, and a shell rewrite of the 0600 config (it holds the password) is risk
  with no gain. The app re-reads the file every 2 s, so a change applies without a restart (a change made
  *during* a take waits for that take to end). A missing, truncated or unknown file means `toggle` — never
  a chord that is held by neither KDE nor this app. Do not hand-write it: the installer also hands the
  chord over in KDE (below), and setting `hold` by hand would leave KDE's press firing `--toggle` *and*
  the listener starting a take, and the two would race.
- **One owner per mode.** `toggle`: KDE owns both chords — the hidden `.desktop` entries carry
  `X-KDE-Shortcuts` and are bound through KGlobalAccel. `hold`: the listener owns them — the installer
  writes the two hidden entries **without** `X-KDE-Shortcuts` and releases the live grabs through
  KGlobalAccel (`setShortcut … 0` plus the remembered override), so no sign-out is needed and KDE presses
  nothing on its own. That release is **confirmed before `hold` is published**: the call must be accepted,
  no key may be read back and the saved chord must be forgotten. When it cannot be confirmed (no session
  bus, a wedged KGlobalAccel) the install still succeeds but says `toggle` with `requested: hold` and one
  honest sentence — `Hold to talk isn't available — KDE still holds the chords (…), so Press to start and
  stop stays on (…)` — because a chord owned by both KDE's `--toggle` and the listener would start two
  takes that stop each other. Going back to toggle publishes `toggle` first, waits (bounded, ~6 s) for the
  app to stop its listener, and only then hands the chord to KDE. `requested` remembers what was asked for
  even when the session fell back, so the next Enable after signing in gets hold without setting it again —
  but a chord-only edit never changes the mode.

- **The permission, and what it means.** `/dev/input/event*` is `0660 root:input`, so the user must be in
  the **`input`** group (`sudo usermod -aG input "$USER"`, then log out and back in — a group change
  applies to new sessions only). Be clear about the cost: a process that can read evdev can see **every
  keystroke of every application**, including passwords typed elsewhere. That is why it is only ever
  done in hold mode or when a **single key** is chosen (KGlobalAccel cannot bind a lone modifier, so a lone
  key always needs the listener — in both modes), by the app you installed, on your own machine. The
  installer asks once, through the same pkexec/passwordless-sudo path Enable uses for packages (step
  **Keyboard access**, next to System packages), and never asks when the owner chose Press to start and stop
  with key combinations only. If the group is not in effect yet (it needs a sign-out) the install falls back
  to toggle for that session and records `requested: hold`, so the next Enable after signing in gets hold. If
  no keyboard can be opened the listener reports `no-permission` and nothing is read; Settings says exactly
  that, and the log says to add the group.
- **No grab, so nothing is swallowed.** `EVIOCGRAB` is never called (the module's tests assert the ioctl
  recorder never sees `0x40044590`). Reading an evdev device does not consume events for anyone else:
  the chord keys still reach the focused window, and an ordinary `D` still types a `D`. The chord is a
  shortcut — the same modifiers still work in other apps while it is held.
- **The chord must not be a plain letter.** A bare letter or digit would type into the window you are
  in, so `parse_chord` refuses it (only `F1`–`F24`, `Print`, `Pause` and `ScrollLock` work alone). Hold
  mode uses the same chords as toggle: `Meta+Alt+D` dictates, `Meta+Alt+T` translates.
- **One chord key ends the take.** Every modifier plus the main key arm the chord, in any order; left and
  right modifiers are the same key, and `Alt` also matches AltGr (as KDE does). Releasing a modifier
  never stops a take — only the main key does — and a chord stays latched only while its **main key** is
  down: holding it never fires twice, a modifier still held from one take never blocks the other chord,
  and a modifier whose key-up was lost cannot wedge the shortcut (the next press of the main key fires
  again; before 2026-10-29 one missed modifier key-up left the chord dead until the app restarted).
  Autorepeat is ignored. If the kernel drops events (`SYN_DROPPED`)
  the held state is flushed and an active take is stopped; if a device disappears (`ENODEV`) the take it
  broke is stopped too. This box reports one keystroke on several interfaces at once (the NuPhy dongle on
  two event nodes, three Razer dongles and a RustDesk virtual keyboard also pass the "is it a keyboard"
  test), so a key is counted per device and a press only fires on 0 → 1 — one physical press is one take.
- **Every take ends ready for the next press.** A finished result (`Done`, `Copied`, `Nothing heard`, …) is
  a pill message, not a state the app stays in: the message dwells, and the next chord press starts a new
  take exactly as the KDE toggle key does. When the dwell ends (hidden, or collapsed back to the bubble)
  the app settles to `idle`, so the tray and the pill agree. Before 2026-10-29 the state stayed
  `done-pasted`/`nothing-heard`/… and every later press was logged `arrived while …; ignored` — the
  shortcut looked dead until a restart.
- **Check it without dictating:** `whisper-dictate --listener-probe` lists the keyboards the listener can
  read; `--listener-probe --seconds 10` also prints every key event it sees (including the chord's or the
  single key's `press`/`release` verdict) for ten seconds. It follows `shortcuts.json`'s mode, so a single
  key reads as a hold or as a tap exactly as it will when the app runs. It starts no take and types nothing
  — but it prints every key you press while it runs, so run it yourself and press nothing secret. No device
  is grabbed.
- **Headless stays a toggle.** `dictate.sh` (SSH, a no-display fallback, the keyboard-shortcut entry on a
  machine without the app) has no listener: a press starts, a press stops, exactly as before. In hold mode
  the chord belongs to the running app, so a press that reaches the script instead prints `hold mode needs
  the running app; using a toggle take` on stderr and does the toggle it always did — no new config key,
  no new exit code. Quitting says `Dictation is off until Whisper Dictate starts again.`
- **Settings → Shortcuts → Shortcut mode** is Hold to talk / Press to start and stop, with one sentence
  under it: the hold hint (`Hold <chord> and speak — let go to stop. The keys still reach the app you're
  in.`), the toggle hint, the no-keyboard-access sentence, or `Hold to talk isn't running — <reason>.
  Dictation still works with Press to start and stop.` With a single key the same sentences say *the key*:
  `Hold Right Ctrl and speak — let go to stop. The key still reaches the app you're in.` / `Tap Right Ctrl to
  start, tap again to stop.` Apply posts the change to the app (`set_shortcuts` with `mode`), waits for
  `GET /api/dictate` to report it, then re-reads `shortcuts.json` and starts or stops the listener itself. A
  refusal puts the control back and says why — the file is the truth, never the control.

## Single key (Right Ctrl) — #59 / L12

The owner's parity request with the Mac's #59 (30 Oct): dictation from **one key**, the way Fn / Right ⌘ work
there. On this laptop the L12 step-1 probe found the usable keys, and the owner chose:

| key | offered | why |
|---|---|---|
| **Right Ctrl** (`KEY_RIGHTCTRL` 97) | **yes — the default** | free in KDE (KGlobalAccel cannot bind a lone modifier), on every laptop keyboard |
| **Right Alt** (`KEY_RIGHTALT` 100) | yes | AltGr only when combined with another key |
| Right Super (`KEY_RIGHTMETA` 126) | **hidden from the menu**, with the reason — but honoured if the Mac wrote it | Plasma's `activate application launcher` owns a lone Meta |
| `Fn` | **refused**, with the reason | the keyboard firmware handles Fn; the kernel never sends it |
| Menu, Right Shift | not offered | not in the approved list (#62c) |

- **The rules are the Mac's** (`dictate/testdata/single-keys.json`), applied to a real evdev stream:
  the key counts **on its own only** — another key while it is down makes it a combo member, so
  Right Ctrl + C still copies and no take ever starts for it. Only a key that could be part of a hold
  shortcut counts: a **mouse button or a media key** (volume, mute, play/pause, brightness — the same
  dongles that pass the "is it a keyboard" test report them) does not take a live take away. **Hold to
  talk:** after the key has stayed down alone for **0.25 s** the microphone opens (a quick combo therefore
  never flashes the mic), and the key-up ends the take; a combo that arrives after the mic opened drops the
  take (`combo` → cancelled, not transcribed) and **says so**: the log names the key and the owner gets a
  `Take dropped — another key was pressed` notification. **Press:** down and up alone within **0.5 s** is a
  tap — a tap starts the take and a tap of *the same* action's key stops it (a tap of the other key never
  stops a live take). Auto-repeat is ignored, and the per-chord latch still applies while the key is down.
- **A lost key-up cannot leave the key dead.** A second key-down from a device that still "holds" the key
  means its release was lost: the take it opened ends (`missed-up`) and the press counts as a new one. When
  one interface of this keyboard reports the down and another the up, or an event is dropped, the entry is
  released and forgotten once it has been down longer than the longest take (`MAX_SECONDS` + 10 s), so a
  single lost event never needs an unplug or a restart.
- **Where it lives:** `~/.local/state/whisper-asr/shortcuts.json`'s `chords.dictate` (the Mac's storage
  spelling, `RightCtrl`) or this app's own `single_keys: {dictate, translate}` object, which the installer's
  `merge_state_extras` keeps as an unknown top-level key — so an Enable, a Retry or a KDE chord edit cannot
  silently switch the owner back. A single key written into `chords` by the Mac is read as itself — Right
  Super included, with one log line saying that a lone tap also opens Plasma's Application Launcher, so the
  choice is never honoured in silence. The **same key on both actions is refused** (translate falls back to
  `Meta+Alt+T`, like the Mac's 59e), and a lone `Fn` is refused with its sentence in the log.
- **It needs the `input` group in both modes** (unlike Hold to talk, which only needs it in hold mode): KDE
  cannot deliver a lone key at all. Without it the Settings row says so and the chip reads
  `⚠ Right Ctrl · needs keyboard access`.
- **What is untouched:** KDE still owns the two key combinations in Press mode, and no device is ever
  grabbed — Right Ctrl still reaches the focused app.

- **Verify / diagnose:** `whisper-dictate --self-test` includes the listener's pure checks (the chord
  rules, and that nothing in it opens `/dev/input`); the key table against
  `/usr/include/linux/input-event-codes.h` is checked by the test suite, not by `--self-test`. The app
  writes `~/.local/state/whisper-asr/listener.json` (0600) on every start, stop and failure:
  `{"state": "ready"|"off"|"no-permission"|"failed", "devices": N, "reason": "…", "pid": P, "at": T}`.
  `worker/dictate-install.sh status` publishes it (with `shortcut_mode`, `hold_available` and
  `chords_owned`: `listener` while hold is in force **and** the listener reports `ready`, `kde` while the
  hidden entry carries the chord, `none` when dictation is off or nobody holds the key) through
  `run/helper/dictate.json`, so the card shows the same words Settings does. The log says `hold: the
  shortcut's release ends the take (N keyboard(s), …)` when it is live, and a start that failed (no
  `input` group yet, no keyboard yet) is retried every 30 s on the same 2 s tick, so fixing the
  permission or plugging a keyboard in needs no restart.

## Pasting on KDE Wayland (the Remote Desktop portal)

KWin has no `zwp_virtual_keyboard_v1`, so `wtype` fails there, and a native Wayland window ignores the
synthetic `xdotool` Ctrl+V. The fix (`docs/KDE-WAYLAND-PASTE-PLAN.md`) is KDE's **Remote Desktop
portal**, keyboard only: the transcript still goes on the clipboard (Arabic stays correct) and the
portal presses **only the chord** — the transcript is never synthesized as keystrokes.

**In the app (S1–S4).** On a KDE Wayland session with `PASTE_PORTAL=auto` (the default) the app asks
KDE for a keyboard-only grant **once**, at app start or from **Settings → Paste → Paste at the cursor → Allow now**, never during a take. "KDE" is read from `XDG_CURRENT_DESKTOP`,
`XDG_SESSION_DESKTOP` or `DESKTOP_SESSION`; when a launcher exports none of them (the host helper's
`systemd-run` does not), the app asks the session bus instead — read-only, `NameHasOwner` of
`org.freedesktop.impl.portal.desktop.kde` — so a KDE session is still recognised, without starting a
portal or a dialog. X11 and a non-KDE desktop keep the clipboard chain and never ask. When the portal
is declined at start the log says why (`portal: not used (…)`) instead of staying silent. Tick
KDE's "… in the future" box and the grant is
remembered: the restore token lives in `~/.local/state/whisper-asr/portal-token` (JSON, 0600) and later
starts open the session with **no dialog**. Then:

- A take whose transcript is ready puts the text on the clipboard and a worker thread presses one
  chord; the app stays busy until the paste returns. `PASTE_CHORD=ctrl+v` (default) or `shift+insert`,
  picked under **Settings → Paste → When to paste**.
- While KDE's dialog is open the pill reads `Waiting for permission…` (`Still waiting — look behind
  this window` after 12 s), with `Copy` only when there is a transcript. A refused dialog gives
  `Not allowed to paste / Copied instead — press Ctrl+V` (8 s, `Copy`), and the text is still on the
  clipboard.
- If the portal is missing, not v2, has no keyboard bit, the session is lost, or the chord times out,
  the take falls back to today's chain (`wtype` → `xdotool` → clipboard) and the app re-arms the
  session at rest. Nothing is ever lost to the portal.
- **Settings → Paste → Paste at the cursor** shows `Ready` / `Not allowed yet` / `Not available` / `Off`, with
  `Allow now` or `Revoke`. Revoke closes the session, deletes the token and writes `PASTE_PORTAL=off`
  (takes then stop at the clipboard). When the portal is unavailable the row explains why and adds the
  `ydotool` hint: if `ydotool` is installed typing still works; the app **never installs it**.
- Quit closes the session (`Session.Close()`); the log names the outcome (`portal: ready`, `portal:
  pasted with ctrl+v`, `portal: lost — …`) and never the transcript or the token.
- **Uninstall** deletes the token but keeps `dictate.conf` (D8), and prints KDE's own revoke command,
  because Plasma has no page for the grant: `flatpak permission-remove remote-desktop ""`.

The S0 spike below is still the diagnostic when the app's own path says `Not available` or a chord
never lands; its verdict is what decides D7 (it passed on 2026-10-26: keyboard only, no screen). It
talks to the same portal: one command that asks KDE for keyboard control, pastes a marker twice and
prints what the portal stored.

```sh
dictate/linux/whisper-dictate --portal-test             # in a terminal, on your desktop session
dictate/linux/whisper-dictate --portal-test --restore   # after the first run: no dialog any more
dictate/linux/whisper-dictate --portal-test --no-paste  # only the dialog and the grant, no chords
PASTE_DELAY_SEC=8 dictate/linux/whisper-dictate --portal-test   # a longer focus countdown
```

The spike waits 5 s after Enter on purpose: pressing Enter pulls the focus back to the terminal, so
only a countdown lets you click into the target first. A **take** needs no such wait — you are already
in the field; only a paste within a few seconds of a consent dialog waits 0.6 s for the focus to
settle.

Run it from this folder (or refresh the installed copy with **Enable dictation** first): the
`whisper-dictate` on `PATH` is the copy installed under `~/.local/share/whisper-dictate`, and an older
install does not know `--portal-test` yet.

**Owner-run only.** The spike opens a real KDE consent dialog and presses keys into your session, so an
agent must never run it. It refuses to start unless stdin is a TTY and you type `yes`; `dictate_core`'s
sandbox drops `DBUS_SESSION_BUS_ADDRESS` (and `XDG_CURRENT_DESKTOP`) so no unit test or `--self-test`
can reach the portal.

What you should see, in order:

1. `ENVIRONMENT` — `session=wayland`, `desktop=KDE`, `session_desktop=`/`desktop_session=` (the other
   two names the KDE check reads), your displays, `session_bus=present`.
2. `PROBE available=true version=2 devices=7 keyboard=true`. `ABORT` here means no portal for this
   session (nothing is granted, nothing is changed).
3. `TOKEN present|absent` — never the token itself.
4. `CREATE session=…`, `SELECT types=1(keys) persist_mode=2 restore_token=…`, then
   `START waiting…` and the KDE dialog: **"Allow … to gain remote control privileges?"** Tick the
   **"… in the future"** checkbox. The name may read *"An unidentifiable application"* — that is a
   finding to report, not an abort. **Stop (D7) if the dialog asks for a screen or a window.**
5. `START response=0 devices=…`, then `OUR-GRANT devices=<u> keyboard=yes|no clipboard=true|false
   streams=<n>` and `KEYBOARD-ONLY=yes|no` (`yes` only when `devices=1`). Remember that
   `AvailableDeviceTypes=7` in `PROBE` is the portal's *capability*, not our grant. A grant without the
   keyboard bit is `ABORT-D7`.
6. `PASTE marker on the clipboard`, then the marker alone as `MARKER WHISPER-DICTATE PORTAL TEST
   <timestamp>`. Focus the text editor **after** you press Enter here — pressing Enter pulls the
   focus back to the terminal, so the spike waits first and then counts down: `PASTE  Focus the target
   text field now — pasting in 5… 4… 3… 2… 1…` and only after the last tick sends Ctrl+V and
   Shift+Insert. `PASTE_DELAY_SEC` sets the countdown (default 5, `0` sends at once, clamped to 0–60).
   The same marker should then appear **twice**. Answer `Did the marker appear twice in the focused
   window? [y/N]`: the spike prints `PASTE-RESULT ok|failed` (`unconfirmed` when nothing could be
   asked).
7. A chord that does not go out prints the portal's own error, with the D-Bus error name, so the
   cause is unambiguous — e.g. a wire-signature mismatch reads
   `PASTE ctrl+v failed: NotifyKeyboardKeysym -> org.freedesktop.DBus.Error.InvalidArgs: Type of
   message, …`, and the same text appears in the verdict's `reason:`. (`NotifyKeyboardKeysym` takes a
   **signed** int keysym: `(oa{sv}iu)`. It was `u` in the first spike, which is exactly that
   `InvalidArgs` — fixed, and now asserted on a private bus.)
8. Then the store rows, each tagged `OURS`/`other`/`ours?` (an empty app id with the same mask is only
   a candidate), `OUR-GRANT-STORE …` or `OUR-GRANT-STORE not found`, the exact revoke command, and
   `SESSION closed`. **The store never changes the verdict**: KDE attributes grants to
   `org.kde.krdpserver` or to no app id at all, so `not found` only means the table cannot be
   attributed, and an empty app id is reported as `STORE-HINT` — *likely* ours, never a claim. `START
   devices` (the `KEYBOARD-ONLY` line) is the authority. When no row is tagged `OURS`, the revoke
   example is the empty-app-id one: `flatpak permission-remove remote-desktop ""`.

**One verdict, one exit code.** The last thing printed is a single block —
`S0 RESULT PASS|FAIL` with `grant-keyboard=`, `restore=yes|no|not-tested` and
`paste=ok|failed|unconfirmed`, plus `reason:` when it fails. `--restore` prints `restore=yes` only when
the session opened with no dialog inside the 5 s window. The command exits **0 only for `PASS`**; a
failed or unanswered paste, a dialog on `--restore`, or a missing keyboard bit exits 1.

**Stop and ship the fallback only (D7) if:** the dialog asks for a screen or window selection,
`OUR-GRANT` shows `keyboard=no`, a dialog appears again on `--restore`, or the chord never reaches a
native Wayland window. A `KEYBOARD-ONLY=no` `WARN` is a finding to report, not a stop on its own.

The grant lives in the portal permission store, not in `dictate.conf`: the restore token is
`~/.local/state/whisper-asr/portal-token` (JSON, 0600, a wrong mode is repaired and logged). The spike
prints the revoke command (`flatpak permission-remove remote-desktop <app-id>`) because KDE ships no
remote-desktop KCM; Settings → Revoke and the uninstaller do the same work in the app (the uninstaller
deletes the token and keeps `dictate.conf`). The store is read from both places it can live: the INI
table at `~/.config/xdg-desktop-portal/remote-desktop` (a fallback store; often absent) and `flatpak
permissions`. When only the flatpak store has rows, the app id is usually empty or a KDE name, so a row
is only `OURS` when its name contains `whisper`/`dictate`.

Tests: `python3 -I dictate/linux/test_portal_bus.py` — it re-executes itself inside `dbus-run-session`,
so it never uses your session bus — plus the portal section of `test_whisper_dictate.py` (probe gates,
token round-trip, option shapes, response codes, timeouts, both chords **and their wire signature**,
the focus countdown and its `PASTE_DELAY_SEC` clamping, the TTY refusal, the `OUR-GRANT`/`KEYBOARD-ONLY`
lines, store attribution with its informational `not found` path and empty-app-id hint, an
`InvalidArgs` refusal naming itself in the verdict, the paste question's `y`/`n`/Enter/EOF/no-TTY
answers, the verdict block and its exit codes — and, for the app, `portal_deliver`'s clipboard-first
order, `complete_delivery`'s `done-pasted`/`paste-denied` booking, the app's deferred `Start()`, the
worker-thread + `idle_add` hand-off, the pill/tray/settings words and the token's uninstall). The
private-bus file drives a fake portal service that declares the portal's own introspection:
request-path arithmetic, subscribe-before-call, and GDBus rejecting a wrong `NotifyKeyboardKeysym`
signature the way the real portal does. **Verified on the owner's session (S0, 2026-10-26):** the real
dialog granted keyboard only (no screen), `--restore` opened **no** dialog, and both chords pasted the
marker. **Not verified yet:** the in-app paste after a real take (the paste happens on the installed app,
which only the owner can drive).

## P8.1 — history, tone per app, edit by voice, the assistant key, the live preview

Built on the Mac (11 Nov) from the approved Mac designs (#72–#76) adapted to this pill and tray; **LAPTOP-B tests it on
KDE** — the step-by-step list is `docs/LINUX-P8.1-HANDOFF.md`. All of it lives in `dictate_core.py` (rules, calls,
engine) and `whisper-dictate` (pill, tray, card, desktop pieces); tests in `test_p81.py` (run by
`make dictate-linux-test`).

- **Dictation history (item 1).** Every take carries `X-Dictation-Id` (a UUID v4, reused by Retry) +
  `X-Dictation-Client: linux/<version>` / `-Mode` / `-Target`; the id the app answers with is used for every later
  call and for the outcome report (`POST /v1/dictations/{id}/report`, 2 s, fire and forget: typed · ctrl-v · portal ·
  denied · copied + reason · failed, `delivered`, `total_sec`, clean-up `client-timeout` / `as-spoken`). No id in the
  answer (history off, an older app) = no report. One failed take is kept as `failed.wav` + `failed.json` (`{id,
  mode, target}`, 0600) in `~/.local/state/whisper-asr/`, so **Retry Last Take** after a restart re-sends the same id.
  Tray: **Recent Dictations** (last 5; a click copies, never pastes; the pill says `Copied · App HH:MM`) and **Open
  Dictation History…**. The rows show time · app · Copy, never the words (W5: the tray menu is readable by every
  process in the session).
- **Tone per app (item 2).** `CLEANUP_STYLE` gains `casual`, `plain` and `auto` (**Per app**; a new install starts
  there, an existing file keeps `light`); Settings → Clean up → Style is a six-item menu plus **Edit Tone per app ↗**.
  The app a take goes into: **KDE Wayland** — a one-shot KWin script loaded over D-Bus calls back this app's own
  D-Bus object (`/com/whisperasr/Dictate/ActiveWindow`); **X11** — `xprop`; **GNOME Wayland** — none (default tone).
  The window's `.desktop` file gives the name and `Categories=`. For a known browser the window caption is matched
  locally against the fixed site list (`gmail`, `slack`, …) and only the key is sent — never the caption.
- **Edit selection by voice (item 3, Meta+Alt+E).** Select text, press, say how to change it, press again. The
  selection is the **primary selection** (`wl-paste --primary`, X11 `xclip -selection primary -o`; no Ctrl+C
  fallback); a password manager's entry is refused unread. The rewrite (`POST /v1/text/edit`, `EDIT_TIMEOUT_SEC`,
  default 30) is pasted over the selection only when the same text is still selected in the same app and the app is
  not a terminal (`dictate/testdata/edit.json`); otherwise it is copied. Pill: `Replaced · Ctrl+Z to undo [Original]
  [Result]` (both copy), `Edited text copied`, `Not changed [Result]`, `Edit took too long [Retry]`, …
- **Ask assistant (item 4, Meta+Alt+A).** Press, ask about your recordings, press again. The answer opens in a 360 px
  card (Escape closes, Return copies, 1–3 picks, Ctrl+Return for a documents/cloud Go): Copy · Open (only console
  `/#/` pages under APP_URL) · Read aloud (`/v1/audio/speech` → `pw-play`/`paplay`). Nothing is ever pasted. Tray:
  **Ask Assistant**, **Show Last Answer…**.
- **Live preview (item 5).** While a take listens, the new samples of `rec.wav` stream to the preview every ~0.4 s
  on a worker thread; the pill grows upward with the words so far (changing words dimmed, Arabic right to left).
  The final upload is byte-identical either way. `PREVIEW=on|off` (Settings → Recording → **Show words while
  speaking**, greyed when the console's Live preview switch is off).
- **The two new keys in Press mode:** the installer binds Dictate and Translate only, so run
  `whisper-dictate --register-keys` once (hidden `whisper-dictate-edit.desktop` / `-assistant.desktop`, KDE binds
  them at the next sign-in; `--unregister-keys` removes them). In Hold mode the app's own key listener holds
  Meta+Alt+E / Meta+Alt+A (shortcuts.json `chords.edit` / `chords.assistant` when set). `--edit` / `--assistant` work
  as commands for any desktop's own shortcut settings.

## Calls — meeting detection and call recording (P5 S10, GTK 4 app)

The Mac's approved #80 designs in GTK 4: the same prompt, pill and Calls page.

- **Ask to record.** When Zoom, Teams, Webex, Slack, Discord or a browser (Chrome, Edge, Firefox, Brave, Vivaldi, Opera) uses the mic
  for 8 s, the pill surface shows **Record this call?** (`Teams · <event> · 10:00–10:45`, or `Chrome is using the
  microphone`), *Let everyone know you're recording.*, ⋯ (Not This Call · Never for <app> · Calls Settings…) ·
  **Not now** · **● Record**. It never takes the keyboard from the call; point at it, then Return = Record and
  Escape = Not now. The first Record shows the one-time notice **Before you record other people** with **● I
  understand · Record** (no Return there). An amber line says when a cloud worker would transcribe it. A paired
  `wak_` key can't record calls (Record greyed: *Sign in with the password to record calls*).
- **Recording.** The pill shows two meters (You, Others), `12:04 · Call`, the event and app, **Mark** and Stop.
  `Others are silent` + **Fix** (opens Calls settings) and `Your mic is quiet` replace line 2. After the meeting app
  stops: **Call ended? Keep / Stop** (stops by itself after 2 min), then *Uploading the call…*, *Transcribing <title>*
  + **Open**, or *Upload failed* + **Retry** (the call stays on this computer).
- **Tray.** **Record a Call** and **✓ Ask to Record Calls** after Ask Assistant. While recording: `● Recording call ·
  12:04`, **Add Mark**, **Stop Recording Call**, dictation disabled. Kept calls: **Retry Call Upload (n)** and **Show
  Unsent Calls** (opens `~/.local/state/whisper-asr/calls/`). No event title ever goes into the menu (W5).
- **Settings → Calls.** Ask to record calls (`MEETING_DETECT`), Call audio *Only the meeting app* / *Everything this
  computer plays* (`MEETING_TAP` = `app` / `all`), a switch per meeting app plus one for Browsers (`MEETING_APPS`,
  off = never asked), **Console calendars — Open ↗**. Detection needs `pactl` (pipewire-pulse); without it the page
  says so.

## Setup (4 steps)

1. **Dependencies:** `pw-record` (PipeWire), `curl`, `python3`, `wtype` (already installed), and
   `notify-send` if you want the toasts. `xdotool` is the fallback on KDE Wayland (where `wtype` has no
   protocol); `wl-copy` is used only if both fail and the GTK clipboard is unavailable. **One-click path:
   System → This machine → Enable dictation** installs whichever of these (plus GTK 3, an AppIndicator
   typelib, `kbuildsycoca6` on KDE) are missing, so this list is only for a manual setup.
2. **Config:** `mkdir -p ~/.config/whisper-asr && cp dictate/linux/dictate.conf.example ~/.config/whisper-asr/dictate.conf && chmod 600 ~/.config/whisper-asr/dictate.conf`, then set `APP_URL` (laptop: `http://127.0.0.1:8010`) and `PASSWORD` if the app's access password is set.
3. **Shortcut 1 (dictate):** KDE → System Settings → Shortcuts → Add → Command:
   `~/Documents/whisper-asr/dictate/linux/dictate.sh` (full path — KDE does not expand `~`, so use
   `/home/<you>/…`). GNOME → Settings → Keyboard → Custom Shortcuts, same command.
4. **Shortcut 2 (translate into English):** the same command with `--translate`
   (uses `POST /v1/audio/translations`, implemented and verified).

### The paste grant and *how the app was started* (known limitation, L10)

KDE's portal remembers the Remote Desktop grant per **launch identity**. Started by its autostart unit
(`app-whisper\x2ddictate@autostart.service`, which is what **Launch at login** switches on) the grant is restored
silently. Started **by hand** — a terminal, a script, `./whisper-dictate` from a checkout — KDE may show the
consent dialog again even though it was allowed before, and that dialog opens **behind** the window, so the app
looks stuck on `Waiting for permission…` (observed while capturing the #62 CURRENT screens, 2026-10-30).

What the app does about it now: the log line says which identity it thinks it is —
`portal: opening the paste session (app start; launched by session, a saved grant exists)` — and a hand-started
run also sends `Whisper Dictate needs permission to paste — look for the KDE dialog`, so the dialog is never
silent. The recovery is one click: **Settings → Paste → Allow now** (or the same row on **Access**).

Not fixed here, on purpose: the saved token is a single file (`~/.local/state/whisper-asr/portal-token`), so two
identities overwrite each other's restore token, and the real identity is decided by the portal itself (it is not
exposed to the client). Verifying a per-identity token needs a live probe on the owner's session — sign in with the
unit, allow, quit, start by hand, allow again — which is why this is documented rather than guessed at.

## Notes

- **Press to start, press to stop.** The first press starts recording (`pw-record`, 16 kHz mono WAV in
  `$XDG_RUNTIME_DIR/whisper-asr-dictate/`); the second press stops it, posts it, types the text and
  deletes the take. The mode is fixed when the recording starts, so the second press is always the
  plain command — even when the take started with `--translate`. In the app, holding the mic bubble is
  the same pair with the mouse, and `Stop after silence` can end the take on its own (the app only:
  the headless script is unchanged).
- **`--cancel`** (a third shortcut, optional) throws the current take away: no request, nothing typed. The
  tray's `Cancel` and the pill's hover `×` do the same. The desktop's own **Esc** is *not* taken globally: KDE has
  no way to receive one key without stealing it from every app, so this waits for the L12 single-key work (the
  design's own proposal is to read Esc in the listener only while a take runs).
- **Tray menu columns:** the menu items carry no shortcut column. dbusmenu can only draw one through a real GTK
  accelerator, and registering Meta+Alt+D there would fire it a second time alongside KDE's own; the design's own
  fallback (no key column) is what ships until a live Plasma check proves otherwise.
- **Max duration:** 300 s by default (`MAX_SECONDS` in the config; `0` = no limit). At the limit the
  take stops and is transcribed like a normal second press, and the toast says why.
- **Text goes in at the cursor**: on KDE Wayland, once the portal grant is in place (see *Pasting on KDE
  Wayland*), a take goes on the clipboard and the app presses one chord through KDE — the text survives
  Arabic and reaches native Wayland windows. Elsewhere (or when the portal is off/unavailable): `wtype`
  first, then `xdotool` (`type` for Latin text, or a Ctrl+V after the clipboard took it), then the
  clipboard alone with a toast asking you to press Ctrl+V. An X11 `Ctrl+V` cannot reach a native Wayland
  window — the pill keeps `Copy` next to `Done · pasted` for 8 s, with the tooltip `Pasted with Ctrl+V —
  if nothing appeared, press Copy.` Nothing is typed when the transcription fails.
- **Vocabulary:** the saved terms from the app (Wording) are sent as the Whisper `prompt` in the same
  `Names and terms: …` shape the app itself uses, capped at the app's budget. If the app can't be asked,
  the take is still transcribed, just without the terms.
- **Password:** if the app has one, put it in the config (mode 0600). The script refuses a
  group/world-readable config, never logs the password or the transcript (log:
  `~/.local/state/whisper-asr/dictate.log`), and sends `Authorization: Bearer <password>`.
- **Failures keep the audio:** a take that could not be sent/typed is copied to
  `~/.local/state/whisper-asr/failed.wav` (the toast/exit code says so), so it isn't lost.
- **Exit codes:** 0 ok · 1 usage/config/dependency · 2 recording · 3 app/HTTP · 4 nothing heard.
- **The Caddy/`https://app.local` URL is not needed here:** dictation runs on the laptop and talks to
  loopback. Use the HTTP URL in `APP_URL` unless you deliberately point it somewhere else.
- **`--translate` works:** the app serves `/v1/audio/translations` (Whisper translate task) and
  `/v1/text/translate` for other targets. The **app** reads `TRANSLATE_TARGET` from the config and picks
  its target in Settings; the **headless script** is unchanged and still translates to English only, so
  SSH/fallback takes always use Whisper's translate task.
- **Tests:** `sh dictate/linux/test_dictate.sh` — no microphone, no app, no Docker (fake `pw-record`,
  `wtype`, `wl-copy`, `curl`, `notify-send` on `PATH`).
- **The Mac half is separate:** the Swift menu-bar app (`Whisper Dictate`) is built by another session
  from the same folder; it shares the same API contract (including `/v1/text/translate` for non-English
  targets), not this app.
