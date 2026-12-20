# #62 — Linux GTK dictation parity screens (design only, proposed 2026-10-30)

Owner standing rule (30 Oct): the Linux app gets every Mac dictation feature unless the platform can't. This sheet
designs the GTK screens `docs/plans/DICTATION-PARITY.md` lists as "DESIGN first", plus the owner's 30 Oct Linux decisions
(refused shortcuts, restore clipboard). Nothing built or committed.

- Mockup: `mockups/p62-gtk-parity.html` (self-contained, fonts inlined; `?theme=dark`, `?scene=<id>`).
- Captures: `review-out/p62-gtk-parity/62{a..f}-*-{light,dark}.png`, raw scenes in `raw/`, `overflow-check.txt` (clean).
  Script: `tools/run.sh p62-review.cjs` (Docker, no network).
- **CURRENT** = the built `dictate/linux/whisper-dictate` (L1-rounded Settings, `_build_tray`, `pill_model`), **redrawn
  from the code**: no screenshot of the built GTK app exists on the Mac (the owner verified it on the laptop, 29 Oct).
  Both sides draw the 58c "Clean up" sidebar entry and chip (approved, not built yet), so only the #62 change differs.
- Size: the GTK window's default, 692 × 768 (500 content + 168 sidebar + 24 chrome; height = min(768, screen − 120)).
  Breeze and Breeze Dark colours, 2×. Inter stands in for Noto Sans. Data **[sample]**.
- Blue left bar on a row or menu item = new in #62.

## Building blocks (reuse; no new widget types)

| Need | GTK 3 widget (already in `whisper-dictate`) |
|---|---|
| Picker | `Gtk.MenuButton` + `Gtk.Popover` + `Gtk.ListBox` (`_menu_picker`; ComboBoxText is broken on the owner's Plasma) |
| On/off | `Gtk.Switch` (55c-gtk) |
| Row | `_row(group, title, hint, control)` in a `Gtk.Frame.wd-group` > `Gtk.ListBox.wd-boxed` |
| Warning row | a normal row with `wd-warn` title and an amber wash (new CSS class `wd-row-warn`: `background-color: alpha(#f59e0b, 0.10)`) |
| Error hint | the row's hint label with a red span (`settings-error`, #c01c28 light / #ff7b72 dark) + plain text after it |
| Tray | `Gtk.Menu` of `Gtk.MenuItem` / `Gtk.RadioMenuItem` / `Gtk.SeparatorMenuItem` exported by Ayatana AppIndicator (dbusmenu) |
| Pill | `PillWindow` (300 × 56): left slot 34 px, text, action button 36 px |

## 62a — Tray menu parity

Mac order (`StatusMenu.swift`), Title Case (also the KDE HIG rule for menu items):

```
Whisper Dictate · <Idle | Listening 00:07 | Transcribing… | Cleaning up… | <failure title>>   (insensitive)
— or, when the app can't be reached —
Can't reach the app                                   (insensitive)
127.0.0.1:9000 — is Whisper ASR running?               (insensitive)
Try Again
───
Start Dictation            Meta+Alt+D   → "Stop and Transcribe" while listening; "Transcribing…"/"Cleaning up…" greyed while busy
Cancel                     Esc          (only while listening)
Paste as Spoken                         (only while cleaning up, not during a Retry clean-up)
Translate into <target>    Meta+Alt+T   (an action, like the Mac — replaces today's check item)
───
Last transcript                         (insensitive, only when there is one)
“<first ~44 chars>…”                    (insensitive)
Retry Last Take                         (only while a failed take with kept audio exists and nothing is live)
Copy Last Transcript
───
Shortcut Mode ▸   ( ) Press to Start and Stop · (•) Hold to Talk · ─ · Dictation key: Right Ctrl (insensitive, single key only)
───
Open Whisper ASR
Settings…
───
Quit Whisper Dictate
```

- **Shortcut Mode** radio items call the same path as the Settings picker (`set_shortcuts` → installer), so the two stay
  in sync through `shortcuts.json`; the item is hidden offline (as on the Mac) and greyed while a mode change is applying.
- **Offline**: driven by a background probe (Mac: 30 s while it answers, 10 s while it doesn't; MAC core), not only after
  a failed take. Tray icon = the ⊘ "offline" icon (55a).
- **Esc**: KDE has no way to take Esc globally without stealing it from every app. Proposal: the evdev listener (input
  group) watches Esc only while listening; the key still reaches the focused app. Without keyboard access the item is
  plain `Cancel` (no key text).
- **Key column**: dbusmenu has a `shortcut` property that Plasma draws right-aligned; GTK exports it only for items with a
  `Gtk.AccelLabel` accelerator (never registered as a real accelerator — the global chord stays KDE's / the listener's).
  Must be verified on the laptop. Fallback (`62a-states`, last pane): no key column, `Cancel (Esc)` in the label.
- **What an AppIndicator menu can't show** (Plasma): bold/coloured/italic text (header and quote are plain greyed
  items), tooltips, custom widgets (no level meter, no buttons inside rows), icons only as theme names (we use none).
  The `Listening 00:07` timer updates through dbusmenu property changes; Plasma refreshes an open menu, to verify.
- Left-click on the tray icon opens the menu on Plasma (AppIndicator has no activate). Optional: middle-click =
  Start Dictation via `set_secondary_activate_target` (open question 4).
- Not ported: the Mac's `Restart Whisper Dictate to finish` (Accessibility); Linux's analogue is the sign-out after keyboard
  access, already said in Settings.

## 62b — Pill: B2 offer + hover × cancel

- **B2 (owner, 29 Oct)**: after **Apply** changes App URL or Password while the last take failed with its audio kept, the
  pill shows `Settings changed` / `Retry the last take?` + **Retry** + **×**. Retry = option B: current URL/password, the
  take's language/mode/target frozen. Tooltip on Retry: `Retry with the new settings (the same language and mode)`.
  Dwell = the paste dwell (8 s), paused on hover; × dismisses (the take stays retryable from the tray's Retry Last Take).
  Layout in 300 px: text 16 px from the left, Retry 36 px tall, × a 28 px flat round button, 10 px end margin.
- **Hover ×**: while listening, hovering the pill swaps the level bars (34 × 24 slot) for a 28 px round × (tooltip
  `Cancel · Esc`, or `Cancel` without keyboard access); the Stop button is unchanged. Same as 55b on the Mac.
  The pill never takes focus (`set_accept_focus(False)`), clicks still land, as with today's action button.
- Also shown (62d): `Using Built-in Audio` on line 2 for the first 4 s when the saved mic is missing.

## 62c — Shortcuts: single key, keyboard access, refusals

- **Pick**: a ▾ `Gtk.MenuButton` next to each chord chip replaces `Change…`. Popover: `Change Key Combination…` (opens
  KDE's editor in Press mode, the console's Dictation card in Hold mode — today's Change… behaviour) · **Single key**:
  `Right Ctrl` · `Right Alt` · `Right Super` · `Fn` *(only when the L12 probe saw KEY_FN on this machine; hidden
  otherwise)* · `Use Default  Meta+Alt+D`. Selected item ticked. The chip then reads `Right Ctrl`.
- **Rules (same as #59)**: held alone = Hold to talk, tapped alone = Press to start and stop, pressed with any other key it
  never starts a take. Stored as `chords.dictate = "RightCtrl"` in `shortcuts.json` (needs a vector change, see Q2).
- **Copy**:
  - Dictate hint: `Counts only on its own — Right Ctrl + C still copies.` (Right Alt: `— Right Alt + a letter still types
    it.`; Right Super: `— Right Super + L still locks the screen.`)
  - Mode hint: Hold `Hold Right Ctrl and speak — let go to stop. The key still reaches the app you're in.`; Press
    `Tap Right Ctrl to start, tap again to stop.`
  - Note under the card: `Single key: pressed with another key it never starts a take. Right Ctrl is read by the keyboard
    listener, not KDE, so it works in both modes.`
  - Status chip: `Right Ctrl · Hold to talk`; Shortcut Mode submenu footer `Dictation key: Right Ctrl`; tray
    `Start Dictation   Right Ctrl`.
- **Keyboard access**: KDE can't bind a lone modifier as a command shortcut, so a single key always needs the evdev
  listener → the `input` group, **in both modes** (today only Hold needs it). Without it: amber row `⚠ Keyboard access
  needed` / `A single key is read from the keyboard (the input group). Until you sign out and back in, Meta+Alt+D keeps
  working.` + `Grant Keyboard Access…` (the installer's existing permission step); chip `⚠ Right Ctrl · needs keyboard
  access`; sidebar `Access !`; Access page hint adds "Needed for Hold to talk and a single key."
- **Right Super caveat** (to verify in L12): Plasma opens the Application Launcher on a lone Super tap, and the listener
  can't swallow keys. Amber row `⚠ Plasma opens the launcher on Super` / `A tap on Right Super also opens the Application
  Launcher. Use Hold to talk, or pick Right Ctrl.` + `Open KDE Shortcuts` (kcm_keys). Chip amber.
- **Translate** menu greys the Dictate key (`Right Ctrl   Dictate`); same key → red `Right Ctrl is already the Dictate key
  — pick another.` + `Meta+Alt+T is kept.`
- **Refusals (owner, 30 Oct)** — same rule set as the Mac, from `chords.json`, shown under the row in red text + the
  plain sentence `<old chord> is kept.` (the chord is rolled back, as on the Mac):
  | Chord | Message |
  |---|---|
  | Shift + letter / digit / Space / Tab | `Shift+D is how you type — add Ctrl, Alt or Super.` |
  | Ctrl+V, Shift+Insert (the paste chords) | `Ctrl+V is how Whisper Dictate pastes — pick another.` |
  | Ctrl / Super + a common editing letter | `Ctrl+C is a standard shortcut — add Alt.` |
  | Same single key on both | `Right Ctrl is already the Dictate key — pick another.` |
  KDE's editor can still set a refused chord (KDE owns it); the app reads it back from `shortcuts.json`, refuses it,
  restores the previous chord through the installer and shows the line until the next Apply/Close.
- Recommended default: **Right Ctrl** (no desktop side effect, present on most laptops; Right Alt is AltGr on many
  layouts, Right Super triggers the launcher).

## 62d — Recording → Microphone

- First row of the Recording card: `Microphone` / `Unplugged? The take uses the system default and the pill says so.` +
  picker (210 px, ellipsised; full name in the tooltip).
- Items: `System default (<default source>)` first, then each PipeWire **source** (monitors and virtual nodes hidden),
  by description with the profile suffix dropped (`Built-in Audio Analog Stereo` → `Built-in Audio`). Stored as
  `MIC_DEVICE=<node.name>` (empty = default); recording uses `pw-record --target <node.name>`.
- Saved mic missing: button `Saved mic · not connected`, hint in amber `<name> isn't connected — takes use the system
  default until it's back.`; the pill shows `Using Built-in Audio` for the first 4 s (62b).
- List refreshes when the popover opens (`pw-dump`/`wpctl`), never blocks the window.

## 62e — Connection → Startup → Launch at login

- New group `Startup` at the end of the Connection page (the GTK app has no "General" page; Connection plays that role):
  `Launch at login` / `Starts when you sign in to Plasma, in the system tray.` + `Gtk.Switch`.
- Applied on **Apply** through the installer's `set_autostart` (`~/.config/autostart/whisper-dictate.desktop`); state read
  from that file on open. Not installed from the console: switch insensitive, hint `Install Whisper Dictate from the
  console first (System → This machine).`

## 62f — Paste → Restore clipboard (owner, 30 Oct)

- Third row of the Paste card: `Restore clipboard` / `Puts back what you had copied, 0.4 s after pasting.` (the Mac's
  words) + `Gtk.Switch`, on by default (`RESTORE_CLIPBOARD`, shared key). Restores only if nothing else changed the
  clipboard meanwhile. Clipboard-only results (`Copied`) never restore.

## Accessibility

- Every warning/error carries text and a ⚠ or sentence, never colour alone. Status colours are the built pair
  (`#1d7a3c`/`#a25a00` light, `#5fd38d`/`#f5b356` dark, ≥ 4.5:1); red `#b3261e`/`#ff7b72` ≥ 4.5:1 on the row base.
- New buttons: ▾ 28 × 28 (desktop ≥ 32 target via row padding — open question 6), pill × 28 px inside a 34 px slot.
  Accessible names: `Dictate shortcut options`, `Translate shortcut options`, `Dismiss`, `Cancel the take`.
- Popovers keep keyboard navigation (Up/Down, Enter, Escape) like the existing pickers.

## Implementation checklist (laptop, after approval; MAC writes the core parts)

1. MAC core (`dictate_core.py` + vectors): Linux refusal rules in `chords.json`; `RightCtrl` added to
   `single-keys.json` (Q2); single-key state machine; `MIC_DEVICE` + `--target`; `RESTORE_CLIPBOARD`; B2 predicate;
   background connection probe; tray label model (`tray_labels` → full Mac `MenuContent` parity) with headless tests.
2. LAPTOP: `_build_tray` items + visibility per state; RadioMenuItem submenu wired to `set_shortcuts`; accel-label key
   column probe on Plasma (keep or fall back).
3. LAPTOP: `PillWindow` hover swap (level ↔ ×), B2 offer state with Retry + ×.
4. LAPTOP: Shortcuts ▾ popover, single-key rows, keyboard-access row, Super caveat, refusal hints; evdev single-key + Esc.
5. LAPTOP: Recording Microphone picker (PipeWire list), Connection Startup switch, Paste Restore clipboard switch.
6. Test ideas: shortcut mode changed in the tray shows in an open Settings within 2 s; B2 offer only when URL/password
   changed and a retryable take exists; Right Ctrl + C never starts a take; unplug the saved mic mid-session → default +
   pill notice; refused KDE chord rolled back; restore clipboard skipped when another app copied within 0.4 s; Plasma
   light/dark screenshots of every new state.
