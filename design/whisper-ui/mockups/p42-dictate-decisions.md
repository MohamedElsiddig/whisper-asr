# #42 Whisper Dictate (Linux) — decisions (approved)

> This file records **only** change #42 (P8 · Linux half). The owner **approved it on 2026-10-24**;
> approved decisions are mirrored in `../decisions.md`.

## Approved 2026-10-24 — P8 · **Whisper Dictate: floating pill + tray + settings** (#42a–#42h)

Design only. `dictate/`, `web/`, `app/`, `worker/` untouched; nothing installed; no container touched.
Refocused after the owner rejected "script + settings window": this is now a **Wispr-Flow/OpenWhispr-style
floating dictation app**, not a dialog bolted onto `dictate.sh`.

Sheet `mockups/p42-dictate.html`, desktop scenes `mockups/p42-dictate-scenes.html`, icons
`mockups/p42-dictate-icons/`, spec `mockups/p42-dictate.md`, captures `review-out/p42-dictate/`
(2×, light + dark; desktop pairs composed at 5164 px for 1280×800 and 10384 px for 2560×1440 — true 2×,
never downscaled).

**Verified on the laptop before drawing:** Wayland session, `DISPLAY=:0` (XWayland), GTK 3.24.52,
PyGObject 3.58, AyatanaAppIndicator3 + AppIndicator3 typelibs, `pw-record`, `wtype`, `notify-send`,
`zenity`, `xdotool`; **no `wl-copy`**, **no GtkLayerShell**. (The GTK 4 typelib does load in a probe —
GTK 3 + X11 is still the target, because `set_keep_above`/`move()` only work under the X backend.)
**Every transcript, name, timestamp and wallpaper in the mockups is sample data.**

| # | Change | Decision | Owner's note |
|---|---|---|---|
| 42a | **The pill** — 300 × 56, radius 28, bottom-centre, 72 px above the work area, fixed size in every state. Left: 5-bar mic level (34 × 24, 3 px bars, RMS). Middle: timer `00:12` (14.5/600, tabular) over one 11.5 px line (`Dictate` / `Dictate · Arabic detected` / `Translate → English`). Right: 36 px `Stop` (red `#e5484d`, white square) or the state's action (`Copy`, `Retry`, `Open`). 8 states drawn: listening, listening-translate, transcribing (spinner, `7.8 s of audio · large-v3-turbo`, no cancel — the POST is already in), done (`Done · typed` + a 60-char preview + `Copy`, 5 s auto-hide with a 2 px drain bar, hover pauses), nothing-heard (`Nothing heard` / `0.4 s of audio — try again`, neutral — no red), app-unreachable (`Can't reach the app` / `127.0.0.1:8010`, 8 s + notification, `Retry` re-posts the kept `failed.wav`), couldn't-record (`pw-record didn't start`), first-run (`Set up Whisper Dictate` / `No config yet — two fields`). Failures map from the script's exit codes 0/1/2/3/4, not invented. | **approved** | |
| 42b | **Pill behaviour: no focus, always on top, and a documented fallback.** GTK3 toplevel, undecorated, `set_keep_above(True)`, `set_accept_focus(False)`, `set_focus_on_map(False)`, `set_skip_taskbar_hint`, `set_skip_pager_hint`, `UTILITY` hint, launched with `GDK_BACKEND=x11`. Placement recomputed on every show from the **pointer's** monitor work area (`x = wa.x + (wa.width−300)/2`, `y = wa.y + wa.height−56−72`). Because it never takes focus, a take started from the pill still types into the window you were in (`wtype`); if `wtype` fails the text goes to `Gtk.Clipboard` and the pill says `Copied · press Ctrl+V to paste` (**`wl-copy` is missing on this host**, so the clipboard is GTK's, not the script's). Fallback order if KWin refuses to keep it above (fullscreen app, per-window rule): tray icon → notification with `Listening 00:12` and a `Stop` action → `--no-pill`. No start notification while the pill maps. | **approved** | |
| 42c | **Tray icon + menu (AyatanaAppIndicator3).** Symbolic 24-grid icons so Plasma recolours them for a light or dark panel — the state is therefore a **shape**: outline mic (idle), filled mic (listening), filled + 5 px dot (transcribing), outline + knocked-out `!` badge (error). Shared by `set_icon_theme_path` + `set_icon_full`. Menu: header `Whisper Dictate · Idle/Listening 00:12/Transcribing…`, `Start dictation` → `Stop and transcribe` → `Transcribing…` (disabled), `Translate into English` (checkable, ✓ in Breeze's icon column), `Copy last transcript` (disabled when empty), `Settings…`, `Quit`. Recommendation: drop to **3** shapes (merge transcribing into listening) if the 4th does not read at 20 px — the panel strips and 68 px zooms are in the sheet to judge it. | **approved** | |
| 42d | **Settings window + first run, writing the existing config.** 500 wide, one column: Connection (`App URL`, `Password` masked), Dictation (`Model`, `Language` Auto/Arabic/English, `Max seconds`), Shortcut (the two commands with `Copy` + the KDE line), footer `Test connection` · `Cancel` · `Save`. Test line green `Connected · large-v3-turbo · 96 ms`, red `Wrong password — the app answered 401.` or `Can't reach http://127.0.0.1:8010`; Save stays enabled when the test fails. First run = a banner `First run — check the address, then press Save.`, not a wizard; saved = green `Saved — takes now go to 127.0.0.1:8010.` + auto-close 1.5 s. Writes `~/.config/whisper-asr/dictate.conf` atomically, `0600`, unknown keys kept, password never logged — the script reads the same file, so the two cannot disagree. | **approved** | |
| 42e | **Entry points and one instance.** KDE shortcuts point at `whisper-dictate --toggle` / `--translate`; no argument starts the tray only; `--settings` opens the window; `--no-pill` for debugging. A second press reaches the running app through `$XDG_RUNTIME_DIR/whisper-asr/dictate.sock` (`0600`, verbs `toggle|translate|cancel|status`) — the take lock the script already uses stays the second guard so two recorders can never run. If the app is not running the command starts it and then begins the take; if the GUI cannot start at all it falls back to `dictate.sh`'s headless take. `.desktop` entry (`Exec=…/whisper-dictate`, `Icon=audio-input-microphone`, `StartupWMClass=whisper-dictate`, `Actions=Settings`) in `~/.local/share/applications/`. Unchanged on purpose: config keys, log, notification words, API contract, exit codes. | **approved** | |
| 42f | **Wayland caveats written into the design, not discovered later.** The global shortcut is set by the owner in System Settings and the app can neither register nor verify it (KGlobalAccel over D-Bus is possible on Plasma, **not** proposed for v1) — the hint in the pill/menu is documentation. Keep-above and positioning depend on the X11 backend and on KWin; no GtkLayerShell is installed, so a Wayland-native HUD is out of scope. What the owner sees when the pill can't be placed: the tray icon still carries the state and the notification carries `Stop`. | **approved** | |
| 42g | **Options B and C, drawn beside A (both recommended against).** **B — tray + pill, no settings window:** start/stop and the last take work, but App URL / password / model mean hand-editing a `0600` shell file — exactly the first thing a new machine needs (effort M). **C — one normal window, no floating pill:** the pill's content in a 264 × 150 window you must keep in front; clicking it steals focus, so the text lands in the wrong place, and the two properties that make this surface work (keep-above, no focus) are gone (effort M). Drawn so the owner can choose. | **proposed (alternative)** | |
| 42h | **Parity kept deliberately.** The notification app name `Whisper Dictate` and the notification bodies stay the script's (`Listening…`, `Done`, `Copied — press Ctrl+V to paste`, `Failed: …`), so existing muscle memory and the log stay valid; the new strings are only the pill, tray menu, settings and the two new errors (`Can't reach http://127.0.0.1:8010 — is the app running?`). | **approved** | |

Not proposed here: a Mac-side change (the Swift menu-bar app is another agent's); any new package
(`wl-copy`, `yad`, `kdialog`, tkinter, GtkLayerShell); a Wayland-native layer-shell HUD; KGlobalAccel
self-registration; a per-app history longer than the tray's last transcript; changing the API.

### Measured (2×)

| | CSS | Notes |
|---|---|---|
| Pill | 300 × 56, r 28 | same in all 8 states |
| Level / timer / meta / action | 34 × 24 · 14.5/600 · 11.5/400 · 36 × 36 r 18 | meta ellipsis at 172 px |
| Stop square | white on `#e5484d` = 3.91 | `#ff6b6b` behind white is 2.78 — not used |
| Pill second line | 6.11 light · 7.63 dark | AA at 11.5 px |
| Settings window | 500 wide, rows 44, control 31 | 1361 px tall for the 2×2 grid |
| Tray icon | 24 grid, 20 px on panel, 68 px zoom | badge is 8 px of the 24 grid |
| Desktop pairs | 1280×800 and 2560×1440 @2× | 5164 × 1706 · 10384 × 3015 |

### Open questions for the owner (recommendations in **bold**)

1. Pill size/place — **300 × 56, bottom-centre of the pointer's screen, 72 px up** / wider / top / above the cursor?
2. Hidden at rest — **tray only** / a small always-visible pill?
3. Pill theme — **follow the desktop theme** / always a dark HUD?
4. Tray — **4 shapes as drawn** / 3 (merge transcribing into listening)?
5. Auto-hide — **Done 5 s, errors 8 s, hover pins** / keep until dismissed?
6. Typing — **always type at the cursor + keep a copy in the tray** / type only for shortcut takes?
7. Autostart with the session — **yes** / no?
8. Keep `dictate.sh` as the headless fallback and let it forward to the socket — **yes** / retire it?
9. App icon — **stock microphone** / a custom mark (must also read at 16 px in the tray)?

Answers are recorded here, one change at a time, and the approved ones move to `../decisions.md`.
