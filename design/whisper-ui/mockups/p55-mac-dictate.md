# #55 · Whisper Dictate for macOS (design only)

**Status:** proposed 2026-10-29, nothing built. `dictate/`, `web/`, `app/`, `worker/`, `docs/` untouched.
Sheet `p55-mac-dictate.html` (self-contained, light/dark toggle, Inter embedded as the SF Pro stand-in),
console prototype `../changes/55e-mac-dictation-card.js`, captures `../review-out/p55-mac-dictate/`
(script `../tools/p55-review.cjs`, read-only: non-GET aborted, provider models/test stubbed, `/Users/<name>` masked).
All transcripts, versions and permission states in the mockups are **[sample]**.

**Rule:** mirror the approved Linux app — #42 (pill, tray, settings), #42i (setup card), #45 (bubble, pill copy,
auto-stop), #48 C2 (hold to talk) — same features and strings; only the platform idiom changes. Each change
below shows the Linux equivalent (redrawn from its spec, labelled) on the left.

Platform facts the design relies on: `NSStatusItem` template images are tinted by macOS (so state = shape);
`NSPanel` with `.nonactivatingPanel` never takes focus; Carbon `RegisterEventHotKey` reports **press and
release**, so ⌃⌥D hold-to-talk needs **no** Input Monitoring; pasting = posting ⌘V with `CGEvent`, which needs
**Accessibility**; macOS draws its own orange mic indicator while recording.

---

## 55a · Menu-bar extra — icons + menu · effort M

- **What:** six template icons on the Linux 24 grid, drawn at 18 pt: idle (outline mic), recording (filled),
  transcribing (filled + dot), translating (filled + arrow), error (outline + knocked-out `!`), no app
  connection (dimmed mic + ⊘). Four are the Linux shapes unchanged; translating and offline are new.
- **Why:** offline is persistent (app down) and error is per take, so they need different shapes; Linux folds
  both into error.
- **Menu (idle):** `Whisper Dictate · Idle` · `Start Dictation ⌃⌥D` · `Translate into English ⌃⌥T` ·
  `Last transcript` header + 45-char quote + `Copy Last Transcript` · `Shortcut Mode ›` (`Press to Start and
  Stop` / `Hold to Talk`, ticked) · `Open Whisper ASR` · `Settings… ⌘,` · `Quit Whisper Dictate ⌘Q`.
- **States:** recording → header `Recording 00:12`, `Stop and Transcribe`, `Cancel  esc`, Translate disabled;
  transcribing → `Transcribing…` disabled; offline → `Can't reach the app` + `127.0.0.1:9000 — is Whisper ASR
  running?` + `Try Again`, both take actions disabled.
- **Differences from Linux:** translate is an action with its shortcut, not a checkable mode; mode is in the menu
  as well as in Settings; Title Case (Apple HIG), same words.
- **Owner, 2026-10-29: the mic icon is rejected.** Five non-mic directions, each with all six states as shapes on an
  18 pt grid (0.5 pt snapped): `review-out/p55-mac-dictate/55a-icon-variants-{light,dark}.png`, sources
  `p55-icons/<direction>/<state>.svg` (generator `../tools/p55-icons.cjs`). 1 Voice bars (brand mark) — **pick** ·
  2 Speech bubble + wave · 3 Cursor + sound · 4 W-wave monogram · 5 Sound ripple. The chosen mark can later replace
  the Linux tray icon (same shapes as symbolic SVGs) and, for 1, already is the console's brand mark — neither is
  changed here.

## 55b · Recording pill + mic bubble · effort M

- **What:** non-activating `NSPanel`, all Spaces + full-screen, HUD material that follows Light/Dark; 300 × 56
  pill and 56 × 56 bubble as #45 (shadow + rim; empty level slot collapsed, so the quote is ~45 characters).
- **Placement:** **A (recommended)** bottom-centre of the screen with the pointer, 24 pt above `visibleFrame`
  (clears the Dock on any side). **B (option)** under the text caret via Accessibility, falling back to A.
- **States/copy (as Linux):** `00:12` / `Dictate · Arabic` · `Translate → English` · `Dictate · quiet 1.2 s` ·
  `Transcribing…` / `7.8 s of audio · large-v3-turbo` · `Auto-stopped · 3.2 s of audio` · `Done · pasted`
  (8 s, tooltip `Pasted with ⌘V — if nothing appeared, press Copy.`) · `Copied` / `Press ⌘V to paste` ·
  `Nothing heard` · `Can't reach the app` · `Wrong password` / `Check Settings → General` · `Couldn't
  translate` · `Limit reached`. **New:** `Translating…` / `into Arabic · text model` (non-English target) and
  `Microphone is off` / `Allow it in System Settings` + `Open` (replaces `pw-record didn't start`).
- **Cancel (new, Linux has none on screen):** hovering the pill turns the level slot into a 32 pt `×`
  (tooltip `Cancel · esc`); `esc` is registered only while a take records; menu `Cancel`. The audio is
  discarded and nothing is typed. No cancel while transcribing (#42a: the POST is already in).
- **Timing:** Done 5 s; pasted, copied and errors 8 s; hover pins (as #45).

## 55c · Settings window · effort M — modified: owner asked for a better design

The first proposal (toolbar tabs, five panes) is kept on the sheets as **CURRENT proposal**. Owner, 2026-10-29:
"suggest a better design for it". Three directions, each next to it, light + dark at real window size, plus a 2×
crop of the part that matters: sheet `p55-settings-variants.html`, captures
`review-out/p55-mac-dictate/55c-settings-variants-{light,dark}.png` and `55c-crop-{current,d1-status,d2-popover,d3-tryit}-*.png`
(script `../tools/p55-settings.cjs`).

**Fixes in every direction (coordinator):** password stored **0600 in `~/.config/whisper-asr/dictate.conf`**, not
the Keychain (ad-hoc signing re-prompts after each rebuild); it is the **same file as Linux** — shared keys `MODEL`,
`LANGUAGE`, `TRANSLATE_TARGET`, `AUTO_STOP_SILENCE`, `SILENCE_SEC`, `SILENCE_RMS`, `MAX_SECONDS`, `SHOW_MIC_BUBBLE`
keep the Linux format, Mac-only keys added (`MIC_DEVICE`, `RESTORE_CLIPBOARD`, `LAUNCH_AT_LOGIN`); the Voice bars
mark is the app's identity (a mic symbol only for Recording/the mic picker). Fields, lists and hints stay #42/#45/C2's.

| | Direction | What it is | Trade-off |
|---|---|---|---|
| **D1** | **System Settings style (pick)** | Sidebar General · Shortcuts · Language & Model · Recording · Paste · Permissions (the 55d rows, `!` badge when one is missing); a status header on every page: Voice bars tile, `Ready`, `● Connected · large-v3-turbo · 96 ms`, `✓ Microphone`, `⚠ Accessibility · copies instead`, `⌃⌥D · Press to start and stop`, `⌃⌥T → English`, `Test Connection`. Footer: settings file path + `Show in Finder`. | Health at a glance; each field in one place; the layout Mac users know. |
| D2 | Menu-bar popover first | Left click on the icon → popover: `Dictate ⌃⌥D` / `Translate ⌃⌥T`, Shortcut `Press · Hold`, Language `Auto · Arabic · English`, Translate into, Microphone + live meter, Paste at the cursor, last transcript + Copy, `All Settings… ⌘,`. All Settings = URL, password, Test, shortcuts, model, silence, max seconds, bubble, restore clipboard, launch at login. | Fastest daily; two places to look; little room for permission detail. |
| D3 | One page + Try it | One scrolling page of the grouped sections, a fixed right panel: big level meter, `Hold to try` / `or hold ⌃⌥D`, the result `[sample] …`, `1.9 s of audio · large-v3-turbo · answered in 0.6 s`, checks for mic, app, shortcut, Accessibility. Nothing is pasted. | Best first setup; long page; the panel is idle most of the time. |

**Recommendation: D1** — the owner sees connection, permissions and shortcuts at a glance on every page, with every
field in exactly one place; D3's test can later become a `Try it` button in D1's header.

### 55c-gtk · the Linux GTK Settings, same three directions · effort M — proposed

Owner: "also create one for the GTK app as well". CURRENT = today's approved window (#42d / #45h / C2), redrawn.
Captures `55c-gtk-settings-variants-{light,dark}.png` and `55c-gtk-crop-{current,l1-status,l2-panel,l3-tryit}-*.png`.
Every Linux-only field stays: `Paste at the cursor` with the KDE portal grant + `Revoke`, `When to paste`
(Ctrl+V / Shift+Insert), chords `Meta+Ctrl+D` / `Meta+Alt+T` **owned by KDE** (shown with `Change…`, rebound through
KGlobalAccel), `Password … Stored 0600.`, the same `dictate.conf`; Breeze look; Voice bars in the title bar and header.

- **L1 · GtkStackSidebar + status header (pick, = D1):** Connection · Shortcuts · Language & Model · Recording · Paste ·
  Access (portal grant + keyboard access for hold, the C2 `input` group). Header: `● Connected · …`, `✓ Paste allowed`,
  `⚠ Keyboard access · hold needs a sign-in`, chords + mode. KDE convention `Apply` / `Close` instead of Save/Cancel.
  Ends today's 768 px scroll.
- **L2 · Tray quick panel + All Settings:** a StatusNotifierItem menu is dbusmenu — labels, check/radio items,
  separators, submenus, icons, **no custom widgets** (no segmented control, meter or text field). The panel must
  therefore be a small undecorated popup window above the tray, and AyatanaAppIndicator always opens the menu on left
  click, so the app has to implement SNI itself (`ItemIsMenu=false`, `Activate(x, y)`, ~200 lines of Gio D-Bus). On
  Plasma Wayland the popup runs under XWayland: no anchoring to the tray icon, coordinates can be off on scaled or
  multi-monitor setups, focus may need a click — **medium reliability**. The fallback that always works is drawn too:
  Language and Shortcut mode as radio items and Translate target as a submenu in the tray menu.
- **L3 · One page + Try it:** as D3, with `or press Meta+Ctrl+D`, `Microphone · PipeWire default`,
  `Shortcut Meta+Ctrl+D (KDE)`, `Paste allowed (portal)`.

**Recommendation: L1** — same direction as D1, so the two apps look and behave alike (sidebar, status header, same
page names except Permissions ↔ Access), and it uses only stock GTK 3 widgets.

#### L1 revised — rounded grouped boxes (owner: "for GTK3 can we do some rounded boxes like in Mac?")

`review-out/p55-mac-dictate/55c-gtk-l1-rounded-{light,dark}.png` = CURRENT (approved window, redrawn) | first L1
(square Breeze frames) | **revised L1**; 2× crop of one group `55c-gtk-crop-l1-rounded-group-{light,dark}.png`.
CSS `p55-gtk-rounded.css` (load with a `Gtk.CssProvider` at `STYLE_PROVIDER_PRIORITY_APPLICATION`).

- **Look:** each group is a rounded card (radius 10, 1 px border at 16 % of the text colour, base background),
  rows 40 px min with 8/12 padding, title + subtitle left and control right, inset hairline separators, bold group
  headings above the cards; status header radius 12; sidebar selection becomes a rounded pill with 8 px margins.
- **Widgets:** `Gtk.Stack` + `Gtk.StackSidebar` (`.wd-side`); per page `Gtk.ScrolledWindow` > vertical box >
  `Gtk.Label.wd-heading` + `Gtk.Frame.wd-group` > `Gtk.ListBox.wd-boxed` (`selection-mode NONE`, rows not activatable);
  hairlines from `set_header_func` (a `Gtk.Separator.wd-sep`, margin-start 12).
- **Breeze / dark mode:** only named colours (`@theme_base_color`, `@theme_fg_color`, `@theme_selected_bg_color`,
  `@success_color`, `@warning_color`) and our own class names, so Breeze, Breeze Dark and any other GTK theme recolour
  it and the rest of the window keeps the user's theme. Subtitles at 70 % of the text colour stay ≥ 4.5:1 on the Breeze
  base colour in light and dark.
- **What GTK 3 can't do the Mac way:** (1) no child clipping to a radius, so the first/last rows carry the corner radius
  themselves; (2) a row border can't be inset with CSS, hence `set_header_func` separators; (3) no vibrancy/blur
  sidebar (flat base colour); (4) no unified title/toolbar — KWin draws the title bar (server-side), so no large
  in-content title like D1; (5) `box-shadow` works but is subtle and costs nothing to drop; (6) native macOS-style
  switches are possible (`Gtk.Switch`, Breeze-styled) but the approved `On` checkboxes are kept unless the owner
  asks; (7) `font-size: smaller` is the only relative size used — GTK 3 has no `rem`.


## 55d · First-run permissions · effort S–M

- **What:** one `Set up Whisper Dictate` window on first start (and from Settings → Paste / the card's link):
  a row per permission with why, live status (polled every 1 s, so it updates when you return from System
  Settings) and one button.
- **Rows:** Microphone — `To hear you while you dictate. Required.` → `Allow Microphone…` (system prompt), after
  a denial `Open System Settings`. Accessibility — `To paste the text where your cursor is. Without it, the text
  is copied and you press ⌘V.` → `Open System Settings`; while away: `Waiting…` + `Turn on Whisper Dictate in the
  list, then come back — this updates by itself.` Input Monitoring — `Not needed` (only for hold on a single key
  such as Fn).
- **Status words + shapes:** `Allowed` ✓ · `Not allowed` ! · `Not asked yet` ○ · `Waiting…` spinner ·
  `Not needed` –. Footer: `App: 127.0.0.1:9000 · connected`, `Later`, `Done` (enabled once the mic is allowed).
- **Done state:** `You're set` / `Press ⌃⌥D anywhere to dictate, or hold the mic bubble.`

## 55e · Console: Dictation card on a Mac · effort M

- **Today:** `DictationCard` returns nothing when `platform !== "linux"` (real capture, left).
- **What:** the shipped #42i card, same header/actions/footer/uninstall confirm, with Mac rows: Dictate `⌃⌥D`
  and Translate → English `⌃⌥T` (`Change`) · **Shortcut mode** (`.sel`, C2 hint) · **Permissions** (Microphone /
  Accessibility / Input Monitoring as `.pill ok|warn|neutral` with ✓ / ! / – and a short reason) · **Launch at
  login** (`starts with your Mac`) · Uninstall `Removes the app, its login item and the two shortcuts. Your
  settings are kept unless you tick the box.` Footer `Whisper Dictate 0.1.0 · running · 127.0.0.1:9000` ·
  `Open Privacy & Security`.
- **Not set up:** `Dictate anywhere on this Mac — press a shortcut, speak, the text is typed where you are.`;
  plan: app `~/Applications` · shortcuts · launch at login · permissions `the app asks on first start`.
- **States:** installing/removing/turning off/error reuse #42i verbatim. The chip stays `Ready` when only
  Accessibility is missing (dictation works, ends at `Copied`).
- **Data:** `/api/dictate` gains `permissions {microphone, accessibility, input_monitoring}` read by the host
  helper from the app's status file; `kde_ok`/`Open Keyboard Settings`/`Copy command` are hidden on darwin.
- **Captures:** 2560 × 1440 and 390 × 844 (2×, light + dark) + 2× zoom pairs; one new CSS block (`.dperm`).

---

## Open questions (recommendation in bold)

1. Default chords — **⌃⌥D / ⌃⌥T** (avoids macOS's own Dictation key and common ⌘ shortcuts) / other?
2. Pill placement — **A, bottom-centre above the Dock (= #45)** / B, under the text caret?
3. Cancel — **hover `×` + `esc` during a take + menu item** / menu only (Linux parity)?
4. Offline icon — **its own ⊘ shape** / reuse the error shape like Linux?
5. Translate in the menu — **an action with ⌃⌥T** / a checkable mode as on Linux?
6. Hold to talk on a single key (e.g. Fn) — **not in v1, so no Input Monitoring** / offer it (asks for Input Monitoring)?
7. Settings direction — **D1 / L1 sidebar + status header** / D2 / L2 popover first / D3 / L3 one page + Try it (55c, 55c-gtk)?
8. Menu case — **Title Case per Apple HIG, same words** / Linux sentence case verbatim?
9. Restore clipboard default — **on** / off?

## Implementation checklist (after approval)

- Swift app `dictate/mac/` (menu-bar only, `LSUIElement`), `NSStatusItem` with six template PDFs/SVGs from the
  sheet's symbols; `NSPanel` HUD (`NSVisualEffectView.material = .hudWindow`/`.popover` by appearance).
- Same HTTP contract, log hygiene and exit semantics as `dictate_core.py`; same config keys.
- Hot keys via `RegisterEventHotKey` (press + release for hold); `esc` registered only during a take.
- Paste: save pasteboard → write text → post ⌘V (`CGEvent`) → restore after 1 s if enabled; no Accessibility →
  `Copied` state.
- Console: `DictationCard` darwin branch reusing the 42i markup; `.dperm` block from `55e-mac-dictation-card.js`.
- Tests: icon per state, pill state table (copy strings), permission poller, hold press/release, clipboard
  restore, card darwin snapshot at 2560 and 390.
