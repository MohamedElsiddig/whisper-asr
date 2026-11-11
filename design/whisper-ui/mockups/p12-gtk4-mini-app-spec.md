# P12 exploration · illustrative — Whisper Dictate for Linux: GTK 3 today → GTK 4 + libadwaita

Parked phase P12. Exploration only: **no decisions.md rows, nothing committed, nothing built.** Every value in the
mockups is **[sample]**. Owner direction (11 Nov, via the coordinator): GTK 4 is the preferred direction; Qt 6 + Kirigami
is kept as one secondary overview image.

- Mockup: `design/whisper-ui/mockups/p12-gtk4-mini-app.html` (self-contained; `?theme=light|dark`)
- Captures: `design/whisper-ui/review-out/p12/mini-gtk4-<surface>-{light,dark}.png` (2560 × 1440 viewport, 2×),
  script `design/whisper-ui/tools/p12-gtk4-shot.cjs` (Docker, `tools/run.sh`)
- Secondary: `review-out/p12/kde-overview-3way-settings-light.png` (GTK 3 | GTK 4 | Kirigami) from
  `mockups/p12-kde-mini-app.html`; Kirigami notes in `p12-kde-mini-app-spec.md`

CURRENT in every image is drawn from `dictate/linux/whisper-dictate` (widgets, labels, hints, the 55c-gtk CSS and its
switch/status colours). Surfaces that GTK 3 does not have yet (live preview, edit, assistant) are drawn as the approved
Mac designs ported to today's pill and are labelled "not built".

## 1. Purpose and users
The owner (and anyone on a Plasma 6 laptop) dictates into any app. At a glance they need: is it listening, what did it
hear, did it paste. Settings are visited rarely; history and pairing occasionally. The rebuild should keep every
feature and dictate.conf key, look current on Plasma, and remove the hand-written window workarounds.

## 2. Surfaces (CURRENT → NEW)
| # | Surface | CURRENT (GTK 3) | NEW (GTK 4 + libadwaita) |
|---|---|---|---|
| 1 | Tray | AyatanaAppIndicator3 + Gtk.Menu → dbusmenu | our own StatusNotifierItem + DBusMenu over D-Bus (Gio), or libayatana-appindicator-glib (GTK-free). Plasma still draws a Breeze menu. Adds P8.1 rows, shortcuts, icons; *Dictation History…* opens the History page. Text-free (W5). No popover on the tray. |
| 2 | Pill | 300 × 56 capsule, theme colours, cairo shadow, watch/repair code to stay on top | libadwaita `.osd` pill (dark, white bars, red Stop) on a **gtk4-layer-shell** overlay: bottom-centre, 72 px margin, keyboard interactivity none. Live preview grows upward (76-1 A). Errors also post a GNotification. |
| 2b | Pill on GNOME | — | no layer-shell in Mutter → a normal window Mutter centres; not kept on top; may take focus. Shown as the orange panel. |
| 3–5 | Settings, 7 tabs | Gtk.StackSidebar + status card on every page + Close/Apply | AdwNavigationSplitView: the same 7 pages as AdwPreferencesPage + **History**; status line under the app name; **instant apply** with AdwToast; AdwEntryRow / AdwComboRow / AdwSpinRow / AdwSwitchRow / AdwToggleGroup |
| 6 | History | last take in memory only | History page: search, mode filter, text-first rows, one take opened in place (Cleaned + Spoken + Copy, step line, Re-transcribe…, Re-run Clean-up, Delete), Arabic RTL rows, Retry on failed; AdwStatusPage when empty |
| 7 | Edit / Assistant | (port of 74-3 / 75-4 A) | same states in the `.osd` pill; the answer as a libadwaita card on the same layer-shell surface |
| 8 | First run + pairing | banner on Connection page + "Set up" pill | Welcome window (AdwNavigationView): Step 1 Connect (server, pairing code, **Pair**, "Use a key or password instead", "Whisper ASR runs on this computer"), AdwAlertDialog "Trust This Server?" with fingerprint, Step 2 Permissions (portals) — 77-7 B / 77-9 B / 77-11 content |

### States to carry over unchanged (copy from `pill_model`, `cleanup_pill`, `paste_status`, `tray_menu_items`)
listening (translate, quiet count, mic notice) · transcribing (waiting, auto-stopped) · limit reached · cleaning up
(As spoken / retry) · done typed / pasted / copied / raw · paste waiting / denied · nothing heard · can't reach the app ·
wrong password · couldn't record / translate · dictionary echo · settings changed → Retry offer · first run.
Long text: the pill quote stays at 35 chars + "…"; history rows ellipsise one line; RTL rows right-aligned.

### Interactions and keyboard
- Pill: never focused; Stop/× by mouse; the shortcut stops/cancels. Esc closes the answer card only when it is focused.
- Settings: Ctrl+F searches rows (AdwPreferencesPage search), Esc closes popovers, Enter applies an entry row.
- History: type to search; Enter on a row opens it; Ctrl+C on an opened text copies.

### Accessibility
libadwaita gives AA text and focus rings in light and dark; the `.osd` pill is white on 74 % black (≥ 7:1). Status is
never colour-only (icon + word). Targets: rows ≥ 50 px, buttons 32–38 px. The pill and answer card need explicit
accessible names (layer-shell surfaces are easy to leave unlabelled). RTL: rows set `direction` per text.

## 3. Porting notes (GTK 3 → GTK 4, not a rewrite)
**What stays as is (reused unchanged)**
- `dictate_core.py` (TakeEngine, Config/dictate.conf, HTTP, shortcuts.json, retry/keep-audio), `paste_portal.py`
  (KDE RemoteDesktop portal + wtype + clipboard chain), `dictate_evdev.py` (single-key listener), `dictate.sh`
  (headless), the icons, `test_shared_vectors.py`, `test_portal_bus.py`.
- In `whisper-dictate`, the pure copy/data functions (`pill_model`, `cleanup_pill`, `tray_menu_items`, `tray_labels`,
  `paste_status`, mic, autostart, text-model rows, shortcut hints) and the tests that pin them — most of
  `test_whisper_dictate.py` keeps passing as is.
- Python + PyGObject stay: `gi.require_version("Gtk", "4.0")`, `"Adw", "1"`.

**What changes**
- **Widgets.** Gtk.Window/Box packing → GTK 4 (`append`, no `show_all`, no `pack_start`); event signals → event
  controllers; cairo `draw` → `Gtk.DrawingArea.set_draw_func` or CSS for the level bars; the 55c-gtk CSS and its
  switch/status colour tables are dropped (libadwaita owns contrast).
- **Menus.** GTK 4 has no Gtk.Menu; in-app menus are GMenuModel + GtkPopoverMenu. The four hand-built picker popovers
  (written because ComboBoxText closed on first click on KDE) become AdwComboRow / GtkDropDown with search — verify the
  KDE click bug is really gone on the laptop.
- **Tray.** GTK 4 has no tray API and AyatanaAppIndicator3 links GTK 3. Options: (a) our own
  `org.kde.StatusNotifierItem` + `com.canonical.dbusmenu` exporter over Gio D-Bus (≈ 300 lines, no new dependency;
  build the menu from the existing `tray_menu_items`), (b) `libayatana-appindicator-glib` (GTK-free, GMenuModel) if the
  distro ships it. Either way Plasma draws the menu, so W5 (no transcript in the menu) still applies.
- **Pill placement.** `gtk4-layer-shell` (KWin speaks wlr-layer-shell): overlay layer, anchor bottom, margin 72,
  keyboard interactivity none, exclusive zone 0. From Python it must be loaded **before libwayland** —
  `LD_PRELOAD=libgtk4-layer-shell.so` in the launcher/autostart `.desktop` Exec line. This replaces `pill_lost`,
  `reassert`, `off_screen`, the shadow band and the screen-height guess. On GNOME (no layer-shell) fall back to a plain
  undecorated window and say so in Settings.
- **Global shortcuts.** Register Dictate / Translate / Edit selection / Ask assistant with the **GlobalShortcuts
  portal** (`org.freedesktop.portal.GlobalShortcuts`: CreateSession → BindShortcuts; `Activated` / `Deactivated`
  signals; `ConfigureShortcuts` where the portal version has it — that is the *Change…* button). This replaces the KDE
  custom commands (`whisper-dictate --toggle`) and the "Add Command" instructions. `Deactivated` may give Hold to talk
  without the input group — **spike on Plasma 6 Wayland**. A lone modifier (Right Ctrl/Alt) still needs `dictate_evdev`.
  GNOME has the same portal from GNOME 48.
- **Settings model.** libadwaita is instant-apply: each row writes dictate.conf (atomic, 0600, as today) on change;
  entry rows apply on Enter/✓; a toast confirms; validation errors show on the row (AdwEntryRow `error` style). The
  GTK 3 "Apply validates, then saves" step and its banner go away; the B2 "settings changed → Retry last take?" offer
  stays (now after an entry row applies).
- **Secrets.** Password/paired key via libsecret (`gi.repository.Secret`) → Secret Service; on Plasma 6 KWallet serves
  it (check it is enabled on the laptop). dictate.conf keeps the URL only; migrate an existing `PASSWORD=` once.
- **Notifications.** `Gio.Notification` (portal / org.freedesktop.Notifications): errors with Retry/Settings actions;
  never the transcript or answer (Plasma keeps notification history).

## 4. What libadwaita ignores on KDE (honest)
- **Theme:** Breeze-GTK and the Plasma colour scheme are ignored; the app looks like GNOME (Adwaita colours, CSD
  header bar, pill buttons). Light/dark follows the portal `color-scheme`.
- **Accent:** libadwaita ≥ 1.6 reads `accent-color` from the Settings portal; xdg-desktop-portal-kde reports Plasma's
  accent on recent Plasma 6 (verify version) and libadwaita snaps it to the nearest of its 9 accents — KDE's #3daee9
  becomes Adwaita blue/teal, not an exact match.
- **Decorations:** client-side; button layout follows `gtk-decoration-layout` that kde-gtk-config writes, but the
  buttons are Adwaita's, not Breeze's.
- **Version floor:** AdwToggleGroup needs libadwaita 1.7, AdwNavigationSplitView/AdwSpinRow 1.4, AdwAlertDialog 1.5.
  Older distros need fallbacks (linked toggle buttons). Check what the laptop's distro ships before building.
- **GNOME users:** no tray without the AppIndicator extension; the pill is a normal window (centred, not on top).

## 5. Recommendation (for when P12 is unparked)
GTK 4 + libadwaita as a port, not a rewrite: keep Python, `dictate_core`, the portal paste chain and the pure copy
functions; rewrite only the three window classes (pill, settings, tray) plus History and Welcome. Do the two spikes
first on the laptop: (1) gtk4-layer-shell from Python on KWin, (2) GlobalShortcuts portal press/release for Hold.

Open questions (owner):
1. Instant apply (libadwaita) or keep an explicit Apply (today, and the Mac)?
2. History in the mini app (new page), or keep it console-only and only add *Dictation History…* → console?
3. Is the GNOME look on Plasma acceptable, given the pill and settings no longer follow the Breeze colours?
4. Support GNOME at all (pill not on top there), or Plasma-only?

## 6. Implementation checklist (frontend, later)
- Reuse: everything in §3 "stays"; icons; dictate.conf keys incl. platform keys (`MIC_DEVICE`, `RESTORE_CLIPBOARD`).
- New classes: `PillSurface` (layer-shell, `.osd` CSS, bars draw func), `SettingsWindow` (AdwApplicationWindow +
  AdwNavigationSplitView, 7 AdwPreferencesPage + History), `HistoryPage` (`/api/dictations`, live `dictations` events),
  `WelcomeWindow` (AdwNavigationView, pairing calls from #77), `TrayItem` (SNI + DBusMenu), `Shortcuts` (portal).
- Tokens: libadwaita defaults only; app accents limited to edit purple / assistant teal inside the pill text.
- Tests: keep the pure-function tests; add headless tests for the DBusMenu layout (from `tray_menu_items`), the
  portal BindShortcuts request, and the layer-shell fallback decision; Broadway/Xvfb render checks for light/dark.
- QA on the laptop (LAPTOP REQUIRED): KWin layer-shell pill above full-screen apps and never focused; portal
  shortcuts incl. release; paste chain unchanged; KDE popover click bug gone; KWallet secret round-trip.
