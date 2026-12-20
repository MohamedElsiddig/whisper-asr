# Linux GTK 4 mini app (P8.2 part 1; first filed as "P12") — handoff to LAPTOP-B (written on the Mac, 11 Nov)

> **Purpose:** Handoff notes for the GTK 4 Linux dictation app. · **Audience:** developers · **Status:** historical (design record)

Kept as design history; current behaviour is documented in [API-CONTRACT.md](../API-CONTRACT.md) and [OPERATIONS.md](../OPERATIONS.md).

Owner plan, 11 Nov ("option 2"): the Mac writes the GTK 4 + libadwaita app, **LAPTOP-B pulls it, runs it on KDE Plasma 6
Wayland, tests and fixes**. Nothing here ran on a real KDE session. Design: `design/whisper-ui/mockups/p12-gtk4-mini-app.html`
+ `-spec.md`, decisions P12-1 / P12-2 (KDE Plasma 6 only, instant apply, History in the app, libadwaita look OK).

- **Branch:** the P12 worktree branch (based on `main` + the merged P8.1 GTK 3 branch `a8fb2af`). Not pushed, merged or
  installed. The GTK 3 app (`dictate/linux/whisper-dictate`) and `dictate_core.py` / `paste_portal.py` /
  `dictate_evdev.py` are **unchanged** — keep testing P8.1 on GTK 3 in parallel.
- **Tests (Docker only):** `make dictate-linux-gtk4-test` — `test_pure` 39 · `test_tls_live` 6 · `test_bus` 9 ·
  `test_controller` 37 · `test_render` 20 (Broadway) · `smoke_app.sh` (the real app on a private bus). Image:
  `dictate/linux/gtk4/Dockerfile.test` (Debian trixie, GTK 4.18.6, libadwaita 1.7.6, PyGObject 3.50, pinned).
- **Review captures:** `sh dictate/linux/gtk4/tools/capture.sh` → `design/whisper-ui/review-out/p12/built/`
  (`p12-built-<surface>-{light,dark}.png` = real GTK 3 render | built GTK 4; `p12-approved-vs-built-*` = mockup | built).

## What is built (`dictate/linux/gtk4/dictate_gtk4/`, launcher `dictate/linux/whisper-dictate-gtk4`)
| Piece | File | Notes |
|---|---|---|
| Settings, 7 pages as AdwPreferencesPage + History in an AdwNavigationSplitView | `ui/window.py`, `ui/settings.py` | instant apply + toast, no Apply/Close; collapses below 600 sp |
| History page | `ui/history_page.py`, `history.py` | `/api/dictations` with the password (search on the server, actions); `/v1/dictations?limit=20` with a paired key (local search, actions disabled: a key never opens `/api`) |
| Welcome / pairing (#77) | `ui/welcome.py`, `pairing.py` | Pair with a code, key/password link, "runs on this computer" → `http://127.0.0.1:9000`, Step 2 permissions |
| Trust This Server? / Certificate Changed | `ui/welcome.py` `trust_dialog`, `tls.py` | SPKI pin (shared `tls_pins.json`), TOFU; changed = hard stop, **Keep Blocked** default + second confirm; after a take Trust is disabled 1 s (77-9 w4) |
| Pinning for every call | `tls.install()` | the process-wide urllib opener judges the handshake before any byte is sent, so the unchanged `dictate_core` is pinned too; redirects refused |
| URL rules + the one secret gate | `server_url.py`, `conf.load_config` | shared `server_url_policy.json`; a console password bound for plain http on another machine is withheld from EVERY call (takes, the 30 s probe, History, Test, GPU sharing) unless `ALLOW_PLAIN_PASSWORD=<origin>`; a key is never withheld |
| Changing the server | `conf.Credentials.change_server` | a new origin starts signed out and unpinned: `TLS_PIN`, `ALLOW_PLAIN_PASSWORD`, `PASSWORD` cleared, `AUTH=keyring` (remote) / `conf` (this computer); the old origin's keyring item stays but is never sent; pairing writes the just-trusted pin with the address |
| Secret in the keyring | `keyring_store.py`, `conf.py` | libsecret per origin; `AUTH=keyring`, `PASSWORD=` empty; a plain `PASSWORD=` migrates once at start; no libsecret → stays in the 0600 conf and the Server group says so |
| Tray | `tray_sni.py`, `tray_model.py` | own `org.kde.StatusNotifierItem` + `com.canonical.dbusmenu` over Gio; rows as in mini-gtk4-tray, shortcuts + icons, text-free (W5); Review Certificate… / Pair Again… / Try Again rows when they apply |
| Takes | `controller.py` | dictate / translate / edit via the shared `TakeEngine`; command socket (`whisper-dictate --toggle` from KDE reaches it), evdev single key + Hold, KDE paste portal, failed-take Retry |

Copies of GTK 3 code (that script loads Gtk 3 at import): `gtk3_helpers.py` (regenerate with
`tools/copy_gtk3_helpers.sh`), `active_window.ActiveWindow`, `controller.listener_bindings`. `test_pure.Gtk3Copies` fails
if the GTK 3 source changes and a copy is stale.

## P8.2 part 2 — the pill and the portal (built on the Mac, 11 Nov; after both spikes below passed)
| Piece | File | Notes |
|---|---|---|
| Layer-shell pill | `ui/pill_view.py` `LayerShellPill` (+ `PillView`, `CardView`) | one surface: OVERLAY, bottom anchor, margin 72, exclusive zone 0, namespace `whisper-dictate-pill`, no `set_monitor`; keyboard NONE, also when the answer card maps; ON_DEMAND only once the pointer enters the card (then KWin focuses it on a click: Escape / Return / Ctrl+Return / 1–3) |
| Pill words | `controller.view()` → `gtk3_helpers.pill_model` (the GTK 3 copy) | listening (timer, mode, Stop, level bars), live preview (two lines above, RTL for Arabic), transcribing, done (Copy), errors (Retry, 8 s **and** a notification), clean-up, edit listening / Replaced (Original / Result copy, never paste), assistant thinking (×) and notices |
| Assistant | `controller._start_assistant` … `card_key` | Ask Assistant is live: `core.AssistantSession` → the #75-4 A card (Read aloud / Open Recording / Copy, confirm and choose cards, 30 s dwell); Read aloud = `/v1/audio/speech` → `pw-play`/`paplay` |
| LD_PRELOAD | `whisper-dictate-gtk4`, `pill.preload_env` | on Wayland, when `/usr/lib/libgtk4-layer-shell.so` exists, the launcher re-runs itself once with it preloaded — so the autostart entry, a .desktop file and a hand start all get it; a failed re-run falls through to notification mode, and the app drops the library from `LD_PRELOAD` once up, so wl-copy, the browser and pw-play don't inherit it. Missing → log line `pill: off — …`, then part 1's notifications + tray state; Ask Assistant then refuses ("needs the pill") |
| Global shortcuts | `shortcuts_portal.py` `PortalShortcuts` | `version` ≥ 1 → Registry.Register(`whisper-dictate-gtk4`, "App info not found" logged and ignored) → CreateSession → BindShortcuts (dictate / translate / edit / assistant, preferred triggers from today's chords); each Request.Response subscribed before the call. Activated → press, Deactivated → release, timed with `time.monotonic()` (KDE sends 0). The portal owns the chords only after a BindShortcuts that returned shortcuts (`on_bound`); a cancel / refusal keeps the KDE entries + evdev, and Session.Closed or the portal leaving the bus hands them back (`on_lost`). Settings says "Assigned by KDE" only while bound |
| Hold / Press | `controller.portal_pressed` / `portal_released` | Hold: press starts, release stops; a release < 0.25 s after the recorder started cancels (nothing recorded — the hold is timed from the end of the ~0.3 s recorder start). Press: Activated toggles, Deactivated ignored. No input group needed |
| One take per press | `controller.first_of_press` | a portal press and a KDE command entry (`whisper-dictate --toggle`) for the same action within 0.6 s: the second is dropped. With the portal bound, evdev keeps only the single keys (Right Ctrl / Right Alt — still need the input group) |
| Change… | `window.open_kde_shortcuts` | ConfigureShortcuts (portal v2) when bound, else `kcm_keys` as before. Shortcuts page shows KDE's `trigger_description` once bound; Access says keyboard access is only for a single key |

Tests for part 2: `test_controller` (`Pill`, `PortalKeys`: dwell + hide, error notified, edit copies, answer/choose card keys,
cancel, no assistant without the pill, hold / slip / press / dedupe / evdev single keys only), `test_bus`
(`ShortcutsPortalOnBus`: a fake portal v2 on the private bus — Register refused, CreateSession, BindShortcuts, Activated /
Deactivated with timestamp 0, ConfigureShortcuts, a hold through the real controller with the KDE entry firing too),
`test_pure` (launcher preload rules, the GTK 3 words, copied constants), `test_render` (`PillRender`: the fallback
path — Broadway has no layer-shell — and every pill state drawn as a plain window, light + dark, Arabic RTL, card keys).
Captures: `p12-approved-vs-built-pill-{light,dark}.png`, `p12-approved-vs-built-assistant-edit-{light,dark}.png`.

## The two spikes (both PASS — kept for the record)
1. **Spike 1 — pill on gtk4-layer-shell.** `pill.py`: `NotifyPill` stands in (no window; errors as notifications, never
   the transcript; the tray icon changes per state). To test: install `gir1.2-gtk4layershell-1.0`, start with
   `LD_PRELOAD=libgtk4-layer-shell.so whisper-dictate-gtk4`, then in Python: `gi.require_version("Gtk4LayerShell", "1.0")`,
   overlay layer, anchor bottom, margin 72, keyboard interactivity NONE, exclusive zone 0. Prove: above a full-screen
   app, never takes focus, follows the screen. Then write `LayerShellPill` (the `.osd` pill, bars, preview, edit and the
   assistant answer card). Until then **Ask Assistant** says "comes with the pill" and sends nothing.
   - **Spike 1 result (LAPTOP-B, 11 Nov): PASS on Plasma 6 Wayland.** Arch package `gtk4-layer-shell` 1.3.0 (not `gir1.2-…`). With `LD_PRELOAD=/usr/lib/libgtk4-layer-shell.so`, the typelib is `Gtk4LayerShell-1.0` and `is_supported()` = True.
     - Settings: OVERLAY, bottom anchor, margin 72, keyboard NONE, exclusive zone 0, namespace `whisper-dictate-pill`. `is_layer_window` = True.
     - The pill showed bottom-centre on the external monitor, above the app, with a transparent window around the rounded `.osd` label. Owner confirmed with a photo.
     - `is_active()` stayed False for all 45 s while the owner kept typing in other windows, so it never takes focus.
     - PyGObject gotcha: `get_layer()` / `get_keyboard_mode()` return plain enums (no `.value_nick`).
     - Not separately checked: above a full-screen window (OVERLAY is above full screen by protocol), and moving to the other monitor (no `set_monitor` = the compositor picks the active output).
2. **Spike 2 — GlobalShortcuts portal.** `shortcuts_portal.py`: `bind_request()` is built and tested; `available()` is
   False. Prove on Plasma 6 Wayland: CreateSession → BindShortcuts → `Activated` **and** `Deactivated` arrive (Hold
   without the input group?), and whether ConfigureShortcuts exists (the Change… button; today it opens `kcm_keys`).

   - **Spike 2 result (LAPTOP-B, 11 Nov): PASS on Plasma 6 Wayland. Hold to talk works through the portal without the input group.**
     - The portal `version` is **2**, so **ConfigureShortcuts exists** and the Change… button can call it instead of opening `kcm_keys`.
     - `CreateSession` returned at once. `BindShortcuts` showed KDE's dialog with the `preferred_trigger` (`CTRL+ALT+d`) pre-filled; the owner allowed it, and the response carried `trigger_description` `Ctrl+Alt+D`.
     - The owner held the chord 3 times. Each press gave **`Activated` then `Deactivated`**, with releases after about 0.82 s, 0.87 s and 0.59 s of wall-clock time.
     - **Gotchas:**
       - KDE sends **timestamp 0** in both signals, so measure the hold with the app's own monotonic clock.
       - `org.freedesktop.host.portal.Registry.Register(app_id)` fails with "App info not found" unless an installed `.desktop` file matches the id. The installed app should register its real desktop id (`whisper-dictate-gtk4`) before `CreateSession`, so KDE lists the shortcuts under the app name. Without it, the bind still works.
       - Subscribe to `Request.Response` before calling (the token path is `/org/freedesktop/portal/desktop/request/<sender>/<token>`).
     - Script: CreateSession → BindShortcuts → listen; about 90 lines of Gio, nothing installed.

## How to run on the laptop
```
git pull && git checkout <branch>
python3 dictate/linux/whisper-dictate-gtk4 --version
whisper-dictate --quit           # the GTK 3 app owns the command socket while it runs: run only one of the two
python3 dictate/linux/whisper-dictate-gtk4          # tray + Settings; verbs: --toggle --translate --edit --cancel --settings --history --quit
```
Needs (distro packages, not pip): `gir1.2-gtk-4.0`, `gir1.2-adw-1` (≥ 1.4; 1.7 for AdwToggleGroup — older falls back to
linked buttons), `gir1.2-secret-1`. Check the distro's libadwaita version first. It runs from the repo; the installer
(`worker/dictate-install.sh`) was **not** changed. Launch at login writes its own `~/.config/autostart/whisper-dictate-gtk4.desktop`.

## KDE test checklist — P8.2 part 2 (LAPTOP REQUIRED)
Install `gtk4-layer-shell` (Arch) first; start with `python3 dictate/linux/whisper-dictate-gtk4` (no LD_PRELOAD by hand).
- [ ] Log has no `pill: off`; a take shows the dark pill bottom-centre, 72 px up, on the monitor you are using; it never
      takes focus (keep typing in Kate while it records) and sits above a full-screen video.
- [ ] Listening: timer counts, bars move with your voice, Stop works by mouse; the shortcut stops / cancels as before.
- [ ] Live preview (console → Dictation → Live preview on): words appear above the pill, two lines; an Arabic take reads
      right to left; the pill shrinks back after the take.
- [ ] Done · Copy; error (stop the app) shows "Can't reach the app" 8 s **and** a Plasma notification; Retry works.
- [ ] Edit (select text, Meta+Alt+E, "make it polite"): purple line, Editing…, Replaced with Original / Result — each
      copies (never pastes).
- [ ] Ask Assistant from the shortcut and from the tray: Thinking… (× cancels), then the answer card above the pill.
      **Keep typing in Kate while the card appears: no keystroke may land in the card** (keyboard NONE on map). Move the
      pointer onto the card and click: then Escape closes, Return (after 0.6 s) copies, Open Recording opens the
      console, Read aloud plays when a voice is installed; a "which one?" question takes 1–3. Check that hovering alone
      does not take focus from Kate (ON_DEMAND = focus on click).
- [ ] Uninstall `gtk4-layer-shell` (or rename the .so): app starts, logs `pill: off` once, takes still work with
      notifications + the tray icon, Ask Assistant says it needs the pill.
- [ ] Portal shortcuts: first start shows KDE's dialog with the four shortcuts pre-filled (today's chords); they are
      listed under the app name only when an installed `whisper-dictate-gtk4.desktop` exists. Press **Cancel** in that
      dialog once: Settings must not say "Assigned by KDE", and the old KDE entries / Right Ctrl keep working.
- [ ] `systemctl --user restart xdg-desktop-portal` while the app runs: the log says the session was lost and the KDE
      entries + evdev take over again (restart the app to bind again).
- [ ] Hold mode (`shortcuts.json` mode hold) **without** the input group: hold Ctrl+Alt+D → records, release → stops; a
      quick tap (under 0.25 s) records nothing. Press mode: press starts, press again stops.
- [ ] One take per press: with the old KDE custom command on the same chord still present, a press starts ONE take
      (no start-then-stop); the log shows no second take.
- [ ] Right Ctrl single key still works (input group), and does not double-fire with the portal.
- [ ] Settings → Shortcuts → Change… opens KDE's editor for our shortcuts (ConfigureShortcuts); the row shows KDE's chord
      after a change (reopen Settings). Access page: "Keyboard access — Only needed for a single key".
- [ ] Known risk to check: switching Settings → Shortcuts mode to Hold still goes through the installer, which may clamp
      to Press without the input group even though the portal no longer needs it.

## KDE test checklist — part 1 (LAPTOP REQUIRED)
- [ ] App starts, tray icon appears; Plasma draws the menu with icons and shortcuts; every row works; no transcript in it.
- [ ] Left-click on the icon opens Settings; Plasma restart → the icon comes back (watcher re-register).
- [ ] KDE shortcut `whisper-dictate --toggle` starts/stops a take in the GTK 4 app; single key (Right Ctrl) and Hold work.
- [ ] Take pastes through the KDE portal (Allow once at start); Copy Last Transcript; **clipboard via wl-copy** on Wayland works.
- [ ] Every Settings row saves at once with a toast and matches dictate.conf; the GTK 3 app reads the same file correctly.
- [ ] The combo rows / popovers open and stay open on KDE (the GTK 3 "closes on first click" bug is gone?).
- [ ] Keyring: password moves to KWallet at start; KWallet disabled → the Server group says "No keyring…" and takes still work.
- [ ] Pair with a real code against the HTTPS app: Trust This Server dialog shows the console's fingerprint; key ends up in
      KWallet, `TLS_PIN` in dictate.conf; a take works. Then `make tls ROTATE_KEY=1` on the server → next take stops
      before recording, Certificate Changed, Keep Blocked default.
- [ ] Password over `http://<LAN>`: take refused "Password not sent"; a paired key over http still works.
- [ ] History: real takes, search, mode filter, open/copy, Re-transcribe…, Re-run Clean-up, Delete (password), Retry on a
      failed take; with a paired key the actions are disabled. Arabic rows right-aligned.
- [ ] Light/dark follows Plasma; accent; narrow window collapses; Tab/Enter/Esc work; Orca reads the rows.
- [ ] Both spikes above, results written back here.

## Known differences from the approved images
- Clean Up → Style is a combo row with the six P8.1 tones (the mockup drew three toggles); Text model is read-only with a
  console link (no picker yet — `shortcut:` comment in `ui/settings.py`).
- Global shortcuts show KDE's chords as key caps until the portal binds (then KDE's own trigger text); Change… opens
  KDE's Shortcuts page only when the portal is not there.
- Part 2: no idle mic bubble (opt-in in the mockup; not asked for) — the Mic bubble switch still only writes its key.
- Part 2 copy follows the GTK 3 `pill_model`, except the owner's "Pasted · cleaned up" for a cleaned paste (changed
  in `controller.pill_words`, not in the GTK 3 app). Still different from the illustrative mockup: "Replaced · Ctrl+Z
  to undo" + a quote on one line (line 1 is never cut — the pill grows and the quote ellipsises), edit listening shows
  the selection, not the instruction, and the card meta is the model · seconds (mockup: "Searched recordings · last 7
  days").
- Part 2: the pill is 85 % black (libadwaita `.osd` is 70 % and read grey on a light wallpaper next to the approved
  image); the card uses `@popover_bg_color` (the `.card` colour is translucent in dark on a transparent surface).
- Part 2: the engine's Cleaning up… / Editing… phases are read from `engine.state` on the 100 ms tick.
- Separate app id `com.whisperasr.Dictate.Gtk4`, launcher `whisper-dictate-gtk4` and autostart
  `whisper-dictate-gtk4.desktop` while both apps exist. **Owner, 11 Nov: when GTK 3 retires, the GTK 4 app takes over
  GTK 3's app id (`com.whisperasr.Dictate`), launcher (`whisper-dictate`) and autostart (`whisper-dictate.desktop`).**
  Not done yet.
