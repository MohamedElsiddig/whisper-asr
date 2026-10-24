# #42 · Whisper Dictate — floating pill + tray + settings (Linux, design only)

**Status:** proposal, 2026-10-24. Nothing built. `dictate/`, `web/`, `app/`, `worker/` untouched.
Sheet `p42-dictate.html`, desktop scenes `p42-dictate-scenes.html`, icons
`p42-dictate-icons/`, captures `review-out/p42-dictate/`. Decisions: `p42-dictate-decisions.md`
(this file does not edit `../decisions.md`).

Owner direction (2026-10-24, after rejecting "script + settings window"): **a real floating dictation
app like Wispr Flow / OpenWhispr** — a pill that appears over whatever you are doing, a tray icon for
the rest, one settings window. The Linux half of P8 stops being a script with a dialog bolted on.

---

## 1 · Who and why

You dictate into Slack, a mail draft, a terminal, an editor. You are not going to open a window,
paste, and close it. Today the only feedback is a notification that says `Listening…` and text that
appears (or doesn't) at the cursor — you cannot see the timer, whether the mic hears you, whether the
app answered, or what was said last time.

Three surfaces, one engine:

| Surface | When | Job |
|---|---|---|
| **Pill** 300 × 56, always on top, no focus | only while a take is live or just finished | state, timer, level, mode, Stop / Copy / Retry |
| **Tray icon** + menu | always, once the app is running | idle state, start/stop, translate mode, last transcript, Settings, Quit |
| **Settings window** | first run, or on demand | URL, password, model, language, max seconds, shortcut commands, Test, Save |

It is the same recorder, the same POST, the same `wtype`, the same `~/.config/whisper-asr/dictate.conf`
(0600) and the same log as `dictate.sh`. The script keeps working as the headless fallback.

---

## 2 · The pill

**300 × 56, radius 28**, bottom-centre of the screen the pointer is on, **72 px above the work area's
bottom edge** (so it clears a 40–48 px panel), 1 px border + a two-layer shadow. It never takes focus.

```
┌────────────────────────────────────────────────────┐
│  ▮▮▮▮▮   00:12                                  (■) │  56
│           Dictate · Arabic detected                │
└────────────────────────────────────────────────────┘
   34      timer 14.5/600        11.5 meta    36
```

| Element | Size | Notes |
|---|---|---|
| Pill | 300 × 56, r 28 | fixed in every state, so it never jumps |
| Mic level | 34 × 24 | 5 bars, 3 px wide, gap 3, heights 6–22 px from RMS |
| Timer | 14.5 px / 600 | tabular numerals, `mm:ss` |
| Second line | 11.5 px / 400 | one line, ellipsis at 172 px |
| Action | 36 × 36, r 18 | `Stop` (red, white square) · `Copy` / `Retry` (outlined text button) |
| Auto-hide | 2 px bar | only when the state will disappear by itself |

**States** (8 drawn): listening · listening-translate · transcribing · done · done-nothing-heard ·
error-app · error-mic · first-run. Copy in §7.

**Behaviour**

- Appears on `--toggle` (after the first press) and while transcribing; hides on Done after 5 s.
- **Hover pauses the auto-hide**; clicking `Copy` pins it until the next take.
- Errors stay 8 s, leave the tray icon in the error state and send a notification with the text — the
  pill may be covered by a fullscreen window and must not be the only channel.
- `Stop` is the only live control while recording. Transcribing has none (the POST is already in;
  cancelling would throw the audio away).
- No start notification while the pill maps: the pill *is* the signal. Notifications are kept for the
  cases the pill cannot cover (error, clipboard fallback, no pill).
- The mode is frozen when the take starts, so the second press is always the plain `--toggle`.

**Typing.** The pill never takes focus, so a take started from the pill or the tray still types into
the window you were in. `wtype` types; if it fails the text goes to the clipboard through
`Gtk.Clipboard` (`wl-copy` is **not** installed on this host) and the pill says
`Copied · press Ctrl+V to paste`.

---

## 3 · The tray icon and menu

AyatanaAppIndicator3 (`AyatanaAppIndicator3` 0.1 is installed; `AppIndicator3` exists as a fallback).
Plasma shows it through the status-notifier protocol.

- **Symbolic** icon (24 grid, `-symbolic` suffix) so Plasma recolours it for a light or dark panel.
  The state must therefore be a **shape**: outline mic (idle) · filled mic (listening) · filled + dot
  (transcribing) · outline + knocked-out `!` badge (error). Sources in `p42-dictate-icons/` (24 grid,
  `currentColor`).
- Icon path supplied with `indicator.set_icon_theme_path(...)` + `set_icon_full(name, desc)`.
- If Plasma turns out **not** to recolour a status-notifier icon from a theme path, ship the same four
  shapes as a fixed two-tone set for dark panels and check the light panel by hand — that is the one
  unknown here, and it is a one-file fix (`#2e3436` instead of `currentColor`).
- Menu: header `Whisper Dictate · <state>`, `Start dictation` / `Stop and transcribe` /
  `Transcribing…` (disabled), `Translate into English` (checkable), separator,
  `Copy last transcript` (disabled when empty), `Settings…`, separator, `Quit`.
- One item changes with the state; nothing else moves.

**Recommendation:** ship **3** shapes if the 4th does not read at 20 px — transcribing and listening
both mean "in use", and the menu header already says which. Drawn 4 so the owner can judge
(open question 4).

---

## 4 · Settings window

500 wide, GTK3, one column, no tabs. Opened from the tray, from the pill's first run, or
`whisper-dictate --settings`.

- **Connection:** `App URL` (`http://127.0.0.1:8010`) · `Password` (masked, `Only if the app has one. Stored 0600.`)
- **Dictation:** `Model` (`large-v3-turbo`, editable combo) · `Language` (`Auto` / `Arabic` / `English`) · `Max seconds` (`300`, `0 = no limit`)
- **Shortcut:** `whisper-dictate --toggle` and `whisper-dictate --translate`, each with `Copy`, plus
  `KDE: System Settings → Shortcuts → Add Command. Press once to start, again to stop.`
- **Footer:** `Test connection` (left) · `Cancel` · `Save` (suggested).
- **Test line:** `Connected · large-v3-turbo · 96 ms` / `Can't reach http://127.0.0.1:8010` /
  `Wrong password — the app answered 401.` Save is allowed even when the test fails (the URL may be
  temporarily down).
- **First run:** a blue banner `First run — check the address, then press Save.` — no wizard.
- **Saved:** green banner `Saved — takes now go to 127.0.0.1:8010.`, auto-close after 1.5 s.

Writes the same file the script reads, atomically, mode 0600, unknown keys preserved, password never
logged. Written before the next take, so the two can never disagree.

---

## 5 · Entry points and coexistence

```
KDE shortcut  whisper-dictate --toggle      ┐
KDE shortcut  whisper-dictate --translate   ├─→ one instance (Gio app id + $XDG_RUNTIME_DIR/whisper-asr/dictate.sock)
tray / pill   start · stop · settings       │      ├─ running → send toggle|translate|cancel, show the pill
app launcher  whisper-dictate --settings    ┘      └─ not running → start the app, then begin the take
                                                        └─ GUI can't start → dictate.sh headless take
```

- `whisper-dictate` with **no argument** starts the app with the tray only; the pill stays hidden.
- The take lock the script already uses stays the second guard: two recorders can never run.
- `dictate.sh` keeps working (SSH, broken Python, no display). Recommended small addition: if the
  socket answers, forward the press to the app instead of printing `Already running`.
- `.desktop` entry: `Exec=…/whisper-dictate`, `Icon=audio-input-microphone`,
  `StartupWMClass=whisper-dictate`, plus a `Settings` action. Install to
  `~/.local/share/applications/`.
- Unchanged on purpose: config keys, log path and contents, notification wording, API contract
  (`/v1/audio/transcriptions`, `/v1/audio/translations`, vocabulary prompt as `prompt`,
  `Authorization: Bearer`), exit codes 0/1/2/3/4.

---

## 6 · Platform: Wayland session, XWayland pill

Verified on this laptop: KDE Wayland session, `DISPLAY=:0` (XWayland), GTK 3.24.52 present, PyGObject
3.58, AyatanaAppIndicator3 present, `pw-record` / `wtype` / `notify-send` / `zenity` / `xdotool`
present, **`wl-copy` missing**, **GtkLayerShell missing**. (A probe also loads the GTK 4 typelib;
the design still targets GTK 3 on purpose — `set_keep_above` + `move()` below only work under the X11
backend, and GtkLayerShell is not available for a Wayland-native HUD.)

- Launch with `GDK_BACKEND=x11` set before `import Gtk`.
- `Toplevel` + `set_decorated(False)` + `set_resizable(False)` + `set_keep_above(True)` +
  `set_accept_focus(False)` + `set_focus_on_map(False)` + `set_skip_taskbar_hint(True)` +
  `set_skip_pager_hint(True)` + `set_type_hint(Gdk.WindowTypeHint.UTILITY)`. `POPUP` (override-redirect)
  is the fallback if KWin still manages the window.
- Position from `Gdk.Display.get_monitor_at_point(pointer)` + `monitor.get_workarea()`;
  `x = wa.x + (wa.width - 300) / 2`, `y = wa.y + wa.height - 56 - 72`.
- Rounded pill: transparent toplevel (`set_app_paintable` + rgba visual) + a `Gtk.Box` with a CSS
  background and `border-radius: 28px`.
- KWin may still refuse to keep it above (per-window rules, a fullscreen app, a different monitor
  layout). **Fallback, in this order:** tray icon shows the state → notification carries
  `Listening 00:12` with a `Stop` action → the app still works without any pill (`--no-pill`).
- The shortcut is set by the owner in System Settings; the app cannot register or verify it. The hint
  is documentation, not a live binding. (KGlobalAccel over D-Bus could register it later — not
  proposed for v1.)

---

## 7 · Copy

### Pill

| State | Line 1 | Line 2 | Button |
|---|---|---|---|
| listening | `00:12` | `Dictate` · `Dictate · Arabic detected` · `Translate → English` | `Stop` |
| transcribing | `Transcribing…` | `7.8 s of audio · large-v3-turbo` — after 20 s `still waiting — the app is busy` | — |
| done | `Done · typed` | first 60 chars in quotes, ellipsis | `Copy` |
| done, no wtype | `Done · copied` | `press Ctrl+V to paste` | `Copy` |
| nothing heard | `Nothing heard` | `0.4 s of audio — try again` | `Retry` |
| app unreachable | `Can't reach the app` | `127.0.0.1:8010` | `Retry` |
| recorder failed | `Couldn't record` | `pw-record didn't start` | `Retry` |
| limit reached | `Limit reached` | `Transcribing 5:00 of audio` | — |
| first run | `Set up Whisper Dictate` | `No config yet — two fields` | `Open` |

### Tray

`Whisper Dictate` · `Idle` / `Listening 00:12` / `Transcribing…` / `Can't reach the app` ·
`Start dictation` / `Stop and transcribe` / `Transcribing…` · `Translate into English` ·
`Copy last transcript` · `Settings…` · `Quit`

### Settings

`Whisper Dictate — Settings` · `Connection` · `App URL` / `Where Whisper ASR runs.` ·
`Password` / `Only if the app has one. Stored 0600.` · `Dictation` · `Model` / `Used for every take.` ·
`Language` / `Auto detects each take.` · `Max seconds` / `Stops and transcribes at the limit. 0 = no limit.` ·
`Shortcut` · `Dictate` · `Translate` · `Copy` · `KDE: System Settings → Shortcuts → Add Command. Press once to start, again to stop.` ·
`Test connection` · `Cancel` · `Save` · `Close`
Test: `Connected · large-v3-turbo · 96 ms` · `Can't reach http://127.0.0.1:8010` · `Wrong password — the app answered 401.`
Banners: `First run — check the address, then press Save.` · `Saved — takes now go to 127.0.0.1:8010.`

### Notifications (unchanged words where the script has them)

`Listening… press the shortcut again to stop` · `Done` · `Copied — press Ctrl+V to paste` ·
`Can't reach http://127.0.0.1:8010 — is the app running?` · `Failed: …`

---

## 8 · Measured (2×)

| | CSS | PNG |
|---|---|---|
| Pill | 300 × 56, r 28 | 600 × 112 |
| Level bars | 5 × (3 × 6–22), gap 3 | — |
| Stop button | 36 × 36, r 18 | 72 × 72 |
| Pill on screen | 72 px above the work area | — |
| Sheet sections | 1128 wide · states 754, tray 561, settings 1361, coexist 645, options 280 | 2256 wide |
| Desktop 1280 pair | 1280 × 800 each side | 5164 × 1706 |
| Desktop 2560 pair | 2560 × 1440 each side | 10384 × 3015 |
| Pill zoom pair | 700 × 170 each side | 2724 × 438 |

Contrast (WCAG 2.1): pill timer 18.1 light / 15.1 dark · pill second line 6.1 / 7.6 · stop square
3.9 both (icon, needs 3:1) · settings body 6.0 / 7.2 · faint labels 4.9 / 5.5 · green 4.9 / 8.9 ·
red 5.1 / 5.6 · `Save` white on `#2563eb` 5.2. The record red `#ff6b6b` is **not** used behind white
(2.8:1) — the stop square stays `#e5484d`.

---

## 9 · GTK3 implementation checklist

1. **Files** — `dictate/linux/whisper-dictate` (python3, executable), `dictate/linux/icons/*.svg`
   (4 files from `p42-dictate-icons/`), `dictate/linux/whisper-dictate.desktop`. Reuse the script's
   logic by factoring recorder / POST / vocabulary / typing into one module both entry points import,
   so the two can't drift.
2. **Backend before import** — `os.environ.setdefault("GDK_BACKEND", "x11")`, then
   `gi.require_version("Gtk", "3.0")`; try `AyatanaAppIndicator3` 0.1, fall back to `AppIndicator3`
   0.1, then to no tray (notification only).
3. **App object** — `Gtk.Application(application_id="com.whisperasr.Dictate",
   flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)`. Arguments: `--toggle`, `--translate`,
   `--cancel`, `--settings`, `--quit`, `--no-pill`, `--self-test`, `--version`.
4. **Single instance** — the Gio app id covers GUI uniqueness; add the Unix socket
   `$XDG_RUNTIME_DIR/whisper-asr/dictate.sock` (stream, `0600`) accepting `toggle|translate|cancel|status`
   for `dictate.sh` and for a second command-line press. Keep the script's take lock as the second guard.
5. **Pill window** — flags in §6; `gtk_widget_set_opacity` not needed; CSS class `.pill` with
   `border-radius: 28px`, `background`, `border`, and a `box-shadow` via a second cairo-drawn layer
   (GTK3 CSS has no box-shadow on toplevels).
6. **Placement** — recompute on every show (not once at startup): the pointer's monitor, its
   work area, 72 px above the bottom.
7. **Level meter** — read the tail of the WAV every 100 ms, `array("h")`, RMS → 5 bar heights with a
   floor of 6 px. **Do not use `audioop`** (removed in Python 3.13). `GLib.timeout_add(100, …)`.
8. **Recording** — `pw-record --format=s16 --rate=16000 --channels=1 <tmp>`; stop with SIGINT → TERM →
   KILL as the script does; same `MAX_SECONDS` watchdog (stops *and* transcribes).
9. **HTTP** — `urllib.request` only (no new dependency). `Authorization: Bearer` when a password is
   set; map 401 → the "wrong password" state, connection refused → "can't reach". Keep the script's
   exit-code semantics for `--self-test`.
10. **Typing** — `wtype` with the text on stdin; on failure `Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).set_text(...)`
    and the `Copied` state. Never type when the transcription is empty.
11. **Tray** — `Indicator.new("whisper-dictate", "whisper-dictate-idle-symbolic", CATEGORY_APPLICATION_STATUS)`,
    `set_icon_theme_path(os.path.join(dirname(__file__), "icons"))`, `set_status(ACTIVE)`,
    `set_menu(menu)`; rebuild the menu's labels (not the menu) on state change.
12. **Settings** — one `Gtk.Grid` of rows; write atomically: `tempfile` in the same dir + `os.chmod(0o600)`
    + `os.replace`; keep unknown keys and comments where practical; never log the password.
13. **Tests (no display needed)** — `--self-test` drives the state machine with a fake `pw-record`,
    fake `wtype` and a fake HTTP server (the pattern `dictate/linux/test_dictate.sh` already uses):
    listening → transcribing → done, 401 → password state, refused → unreachable, empty → nothing heard,
    `MAX_SECONDS` → limit reached. Then one X11 check with `DISPLAY=:0`: the pill maps, is above, and
    `xdotool getwindowfocus` is **unchanged** after clicking `Stop`.
14. **Keep** the config file, the log, the notification wording and the exit codes exactly (see §5).

---

## 10 · Options

| | A — pill + tray + settings **(recommended)** | B — tray + pill, no settings | C — one normal window |
|---|---|---|---|
| Feel | Wispr Flow / OpenWhispr | lighter | a pinned window |
| First run | two fields, one Save | hand-edit a 0600 shell file | one window, manual |
| Copy / retry / history | yes | yes | yes |
| Focus risk | none (`accept_focus(False)`) | none | clicking it steals focus — text lands in the wrong place |
| Effort | L (~700 lines + 4 icons + .desktop) | M | M |
| Installs | none | none | none |

A is recommended because the first thing a new machine needs — where the app is, and whether it
answers — is exactly the thing B cannot do, and C throws away the two properties (keep-above, no
focus) that make a floating dictation surface work.

---

## 11 · Open questions (recommendations in **bold**)

1. Pill size and place: **300 × 56, bottom-centre of the pointer's screen, 72 px up** / wider (360) for a longer preview / top-centre / above the cursor?
2. Hidden when idle (**recommended — tray only**) or a small always-visible pill?
3. Pill theme: **follow the desktop theme** / always a dark HUD?
4. Tray states: **4 as drawn** / 3 (merge transcribing into listening)?
5. Auto-hide: **Done 5 s, errors 8 s, hover pins** / keep Done until dismissed?
6. Typing: **always type at the cursor and keep a copy in the tray** / type only for shortcut takes, keep pill takes in the pill?
7. Start with the session (autostart entry) — **yes** / no?
8. Keep `dictate.sh` as the headless fallback and let it forward to the app when the socket answers — **yes** / retire it?
9. App icon: **stock microphone** / a custom mark (extra work, and it must also work at 16 px in the tray)?

---

## 12 · Files

| File | What |
|---|---|
| `design/whisper-ui/mockups/p42-dictate.html` | the review sheet: pill states, anatomy, tray, settings, coexist, options, copy |
| `design/whisper-ui/mockups/p42-dictate-scenes.html` | desktop scenes, CURRENT vs NEW, 1280×800 and 2560×1440 |
| `design/whisper-ui/mockups/p42-dictate-icons/*.svg` | 4 symbolic tray icons, 24 grid |
| `design/whisper-ui/mockups/p42-dictate.md` | this spec |
| `design/whisper-ui/mockups/p42-dictate-decisions.md` | proposed decisions 42a–42h |
| `design/whisper-ui/tools/p42-pill.cjs` | captures the sheet sections at 2×, light + dark |
| `design/whisper-ui/tools/p42-scenes.cjs` | captures the desktop pairs + the pill zoom crop |
| `design/whisper-ui/review-out/p42-dictate/` | all PNGs |
