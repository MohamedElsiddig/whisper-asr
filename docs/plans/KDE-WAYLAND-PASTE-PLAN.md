# KDE Wayland paste — plan (P8 close-out)

> **Purpose:** Plan for pasting dictation into native KDE Wayland windows. · **Audience:** developers · **Status:** historical (design record)

Kept as design history; current behaviour is documented in [API-CONTRACT.md](../API-CONTRACT.md) and [OPERATIONS.md](../OPERATIONS.md).

> Status: **plan only**, nothing implemented. Owner decisions D1–D8 are final.
> Produced with `architect` on 2026-10-26; condensed from its full report. The spike (§2) is the gate.

## Why

`wtype` is blocked by KWin (no `zwp_virtual_keyboard_v1`), so today the app types into XWayland windows and
otherwise falls back to clipboard + `xdotool` Ctrl+V, which **native Wayland windows ignore**. The approved
path is the KDE **Remote Desktop portal** (`org.freedesktop.portal.RemoteDesktop`, **keyboard only**): the
transcript still goes on the clipboard (lossless Arabic), and the portal only presses the chord.

## Verified on this machine (2026-10-26, read-only)

- KDE Wayland (kwin 6.8.1), `xdg-desktop-portal 1.22.1`, `xdg-desktop-portal-kde 6.8.1`; portal Desktop owned.
- RemoteDesktop **version 2**, `AvailableDeviceTypes = 7` (keyboard 1, pointer 2, touchscreen 4).
- KDE drives KWin's own virtual keyboard (`org.kde.kwin.VirtualKeyboard`) — no `/dev/uinput`, no host package.
- `persist_mode` (u) and `restore_token` (s) are **SelectDevices** options (v2); `Start` returns `devices`,
  `restore_token`, `clipboard_enabled`, `streams`.
- KDE dialog strings (from the binary): `Allow %1 to gain remote control privileges?`,
  `%1 wants take over the pointer and keyboard.`, fallback `An unidentifiable application …`, persistence
  checkbox `%1 will be able to take over the pointer and keyboard in the future.`, buttons `Allow` / `Deny`.
- Grants live in the portal permission store (table `remote-desktop`, per app id); `~/.config/xdg-desktop-portal/`
  does not exist yet → no grant today.
- PyGObject/Gio already a required installer component → **no new dependency, nothing on the host**.

## Decisions (owner)

D1 consent once ever (`persist_mode=2` + 0600 restore token) · D2 clipboard keeps the transcript · D3 Ctrl+V,
`Shift+Insert` as an option · D4 `ydotool` detect + hint only, never installed by us · D5 `Waiting for
permission…` with `Copy` while the dialog is open · D6 dialog at app start (or `Allow now`), never during a
take · **D7 if KDE needs a screen selection: drop the portal, fallback only** · D8 uninstall deletes the token,
keeps the config, tells the owner how to revoke.

## §1 Components

| Where | What |
|---|---|
| `dictate/linux/paste_portal.py` (**new**, Gio only, no GTK import) | probe, session open/close, chord, token, `selftest()` |
| `dictate/linux/dictate_core.py` | 2 config keys, `type_text(..., paster=None)` chain, `TakeEngine.complete_delivery()` refactor, `sandbox()` pops `DBUS_SESSION_BUS_ADDRESS` |
| `dictate/linux/whisper-dictate` | `--portal-test`, session lifecycle + worker thread, `paste-waiting`/`paste-denied` pill/tray, Settings rows, quit closes the session |
| `worker/dictate-install.sh` | KDE-Wayland "no package needed" note; uninstall always removes `portal-token`/`paste.json` + revoke hint |
| docs | this plan, README, API-CONTRACT note, HANDOFF evidence, checklist |

Chain: `portal ready → clipboard + portal chord`; otherwise today's `wtype → xdotool type →
clipboard + xdotool ctrl+v → clipboard` unchanged. **Only the chord is synthesized, never the transcript.**

### D-Bus contract

```
PORTAL_BUS  = org.freedesktop.portal.Desktop
PORTAL_PATH = /org/freedesktop/portal/desktop
RD_IFACE    = org.freedesktop.portal.RemoteDesktop
CreateSession(options)            (a{sv})  -> o   handle_token, session_handle_token
SelectDevices(session, options)   (oa{sv}) -> o   handle_token, types=1, persist_mode=2, restore_token?
Start(session, parent_window, o)  (osa{sv})-> o   parent_window="", handle_token only; DIALOG HERE
NotifyKeyboardKeysym(session, {}, keysym(i), state(u))  state 1 press / 0 release — `i`, not `u`:
                                                  a wrong keysym type is InvalidArgs and no chord is sent
Session.Close() / Request.Close()                 release / abandon
Response(u, a{sv})  on the request path: 0 ok, 1 cancelled, 2 other
Closed(a{sv})       on the session path = session lost
version (u) >= 2 and AvailableDeviceTypes & 1 are the gates
request path = /org/freedesktop/portal/desktop/request/<sender without ':' and '.'->'_'>/<handle_token>
subscribe to Response BEFORE the call; re-subscribe to the returned path if it differs
```
Chords: `ctrl+v` = Control_L↓ `v`↓ `v`↑ Control_L↑ (keysyms 0xffe3/0x76; evdev 29/47);
`shift+insert` = 0xffe1/0xff63 (42/110). 15 ms gaps, 5 s chord budget, stuck-modifier guard.
Threading: clipboard on the main thread; all portal calls on a worker thread with its own
`GLib.MainContext`, result back via `GLib.idle_add`; the take stays "busy" until the paste completes.
Token: `state_dir()/portal-token`, atomic write, **0600**, JSON `{version, restore_token, persist_mode, saved_at}`;
never in `dictate.conf` (D8 needs it deletable while the config is kept); wrong mode → rewrite 0600 + log, never raise.

## §2 S0 spike — owner-run, the gate for everything else

`whisper-dictate --portal-test` (and `--portal-test --restore`):
environment block → probe (`NameHasOwner`, `version`, `AvailableDeviceTypes`) → token state → CreateSession →
SelectDevices (`types=1`, `persist_mode=2`, token if present) → **Start** (dialog) → `devices & 1` check
(`ABORT-D7` if not) → marker on the clipboard → Enter → **focus countdown** → paste the **marker** twice
(Ctrl+V, Shift+Insert) → print the permission-store rows and the exact revoke command. `--restore` proves no
dialog.
Safety: aborts unless stdin is a TTY and the owner types `yes`; agents must never trigger a real prompt.

The paste step is deliberately two-stage: the marker goes on the clipboard **first**, and the Enter prompt
only *starts* a countdown (`PASTE  Focus the target text field now — pasting in 5… 4… 3… 2… 1…`, one flushed
tick per second, `PASTE_DELAY_SEC` default 5, `0` sends at once). Pressing Enter pulls the focus back to the
terminal, so this is the only order in which the owner can refocus the target window and have the chord land
there. The chords are sent only after the last tick.

A chord that does not go out must name its cause: `PASTE <chord> failed: <portal method> -> <D-Bus error
name>: <message>` (e.g. `NotifyKeyboardKeysym -> org.freedesktop.DBus.Error.InvalidArgs: Type of message, …`),
and the same text is repeated in the verdict's `reason:`. The first S0 run failed with nothing but "a chord
did not go out": the keysym was marshalled as `u` instead of `i`, so xdg-desktop-portal answered `InvalidArgs`.
The private-bus fake now declares the portal's own introspection, so that mismatch fails a test, not a run.

The permission store is **evidence only** and never part of the verdict (`S0 RESULT` is `grant-keyboard` /
`restore` / `paste`). KDE records grants under `org.kde.krdpserver` or with an empty app id, so `OUR-GRANT-STORE
not found` is informational; an empty app id is printed as `STORE-HINT` ("*likely* ours"), never as a claim,
and `START devices` (`KEYBOARD-ONLY`) stays authoritative. When no row is tagged `OURS`, the revoke example is
the empty-app-id form, `flatpak permission-remove remote-desktop ""`.

Owner checks: dialog wording/name (Whisper Dictate vs "unidentifiable" — a finding, not an abort), **no screen
picker**, tick the "in the future" checkbox if shown, marker appears twice in a text editor, `--restore` shows
no dialog. Stop and ship fallback only (D7) if: a screen picker appears, `devices` lacks the keyboard bit, a
dialog appears on every restore run, or the chord never reaches a native Wayland window.

## §3 Stages

- **S1** `paste_portal.py`: `Probe`, `read/write/delete_token`, `PortalPaste.probe/state/open/close/chord/revoke/describe`
  (`open → granted|denied|cancelled|timeout|no-keyboard|unavailable`; `chord → pasted|denied|lost|unavailable|timeout`).
- **S2** app wiring: lazily built after the window exists; `auto` + Wayland + KDE → open at start; `paste-waiting`
  while the dialog is open (Copy only if a transcript exists); take end → clipboard, then worker thread chord,
  `complete_delivery` on the main thread; `quit_app()` closes the session; log lines (never the transcript/token).
- **S3** Settings under **Dictation**: `Paste at the cursor` value `Ready` / `Not allowed yet` / `Not available`
  (with the `ydotool` hint) / `Off`, button `Allow now` / `Revoke`, `Waiting for permission…` in the existing
  status label (never freezes); `When to paste` = `Ctrl+V` / `Shift+Insert`. Config keys `PASTE_PORTAL`
  (`auto|off`, default `auto`) and `PASTE_CHORD` (`ctrl+v|shift+insert`, default `ctrl+v`); an older config
  loads defaults and Save appends both; a bad chord logs and normalises, never a `ConfigError`.
- **S4** installer note + uninstall token removal + docs/checklist. Optional (skip unless asked): `paste.json`
  exposed through `GET /api/dictate`.

## §4 Tests (headless only)

Fake injected connection for everything (no bus, no dialog): consent remembered + token rotated; token mode
644 ignored/rewritten; denied/cancelled/timeout; portal absent/version 1/no keyboard bit; session lost mid-take
(no keysym sent, no `Start` during a take); clipboard fallback keeps the take; both chords exact + pacing +
abort releases; chain order (wtype/xdotool not run when the portal is ready); **Arabic transcript never sent as
keysyms** (structural assertion); config defaults/migration/normalisation; pill states (45f) + tray + settings
states and width; installer checks. One private-bus integration file (`dbus-run-session`) for the request-path
arithmetic and subscribe-before-call. `--portal-test` and the real dialog are **owner-run only**; `sandbox()`
must strip the session bus so no unit test can reach the real portal.

## §5 Risks / open questions

R1 dialog may need a screen pick → D7 abort. R2 dialog may not name us → copy fix. R3 persistence checkbox may
need ticking → documented instruction. R4 grant across reboot → S0 checks it. R5 XWayland + native both work
(portal injects into the focused window). R6 Plasma drift → probe only. R7 standing session may show a KDE
"remote control" indicator → S0 observes; fallback is per-paste sessions. R8 a persisted grant is powerful →
0600 token, Revoke, uninstall removal, documented revoke command. R9 never `call_sync` on the GTK thread.
R10 no KDE revoke KCM installed → docs use the command S0 prints.

Open (recommendations): Q1 keep 45e/45g in the #45 batch (they are already approved there) — the portal stage
adds only `paste-waiting`/`paste-denied`; Q2 timeout copy `Couldn't paste` / `Copied instead — press Ctrl+V`
(needs an owner yes); Q3 the same two pill rows when the dialog opens at start, Copy only with a transcript;
Q4 keep one standing session unless the indicator bothers the owner; Q5 skip the web card field in this stage.

## §6 Order

1. build `--portal-test` (backend-dev, 0.5 d) → 2. **owner runs the spike** (0.5 d) → 3. `paste_portal.py`
(2 d) → 4. core keys/chain (0.5 d) → 5. app wiring (1.5 d) → 6. Settings (1 d) → 7. installer/docs (0.5 d) →
8. QA (1 d) → 9. review → 10. reinstall + owner test + commit. S1 and S4 may overlap; 5/6 are the same file.
