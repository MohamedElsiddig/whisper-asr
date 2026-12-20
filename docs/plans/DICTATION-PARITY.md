# Dictation parity — Mac (Swift) vs Linux (GTK)

> **Purpose:** Feature comparison of the macOS and Linux dictation apps. · **Audience:** developers · **Status:** historical (design record)

Kept as design history; current behaviour is documented in [API-CONTRACT.md](../API-CONTRACT.md) and [OPERATIONS.md](../OPERATIONS.md).

Owner standing rule, 30 Oct (`design/whisper-ui/decisions.md`, last entries): both dictation apps have the same features,
except what a platform can't do. This table is the tracker. **Verified in the code on 2026-10-30**: Mac = the committed
tree at `37b3e37` (`git show HEAD:dictate/mac/...`; the uncommitted #59 single-key work is "in progress", not counted);
Linux = `dictate/linux/` (`dictate_core.py`, `whisper-dictate`, `dictate_evdev.py`, `paste_portal.py`, `dictate.sh`) plus
`worker/dictate-install.sh` where it owns Linux state.

Legend: ✅ built · 🟡 partial / different behaviour · ❌ missing · — not applicable on this platform (platform limit).
Gap owner: **MAC** = logic in `dictate_core.py` (or the installer/app) + headless tests in Docker, written on the Mac ·
**LAPTOP REQUIRED** = GTK/tray/KDE/evdev wiring + desktop checks on the laptop · **DESIGN first** = GTK mockup needed and
owner-approved before the laptop builds (GTK pattern: 55c-gtk L1 rounded grouped boxes, `Gtk.Switch` for on/off,
Close/Apply; already-approved GTK designs: 55c-gtk, 58c Clean up page, 58d pill states + tray cleaning icon).
Stages: GS-6 (Linux clean-up core, Mac-built, "MD") · L10 (GTK wiring + desktop checks) · L12 (Linux single key) ·
#59 (Mac single key) · #61 (text model picker, proposed) · new (no stage yet).
Paths: `M/` = `dictate/mac/Sources/`, `L/` = `dictate/linux/`, `T/` = `dictate/testdata/`.

## 1. Feature table

### Keys and takes

| Feature | Mac | Linux | Shared vector | Gap owner | Stage |
|---|---|---|---|---|---|
| Dictate + translate keys, defaults | ✅ ⌃⌥D / ⌃⌥T, Carbon hot keys (`M/DictateDevices/HotKeys.swift`, `Chord.defaultDictate/Translate`) | ✅ Meta+Alt+D / Meta+Alt+T: KDE command shortcuts in toggle mode, evdev listener in hold mode (`DEFAULT_SHORTCUTS`, `dictate_evdev.py`) | `T/chords.json` `defaults` | — | — |
| Chord grammar (mods + one key; F1–F24/Print/Pause/ScrollLock alone) | ✅ `Chord.grammar` = `parse_chord` | ✅ `parse_chord` | `T/chords.json` `chords` (43) | — | — |
| Refused chords | ✅ ⌥/⌥⇧-only (`Chord.parse`), ⇧+key, ⌘+key, ⌘⇧+key, ⌘V (`Chord.hotKeyRefusal`, also from shortcuts.json); dictate = translate refused (`parsePair`) | ✅ GS-6 (owner 30 Oct): Shift+key, Ctrl+V / Shift+Insert, Ctrl or Meta (+Shift) + A C F N O P Q R S T V W X Y Z (`chord_refusal`; installer `chord_refusal`/`valid_chord`; a refused or unreadable chord in shortcuts.json → default, logged once); server refuses an identical pair | `chords.json` `refusals` (24) + `refusal_files` (Linux reads; `mac_refused` column for the Mac suite, not wired yet) | MAC suite: assert `mac_refused` · server `host.py`/`dictate_api.py` should use the same rule | GS-6 |
| Press to start/stop (toggle) | ✅ `TakeCoordinator.pressed(.key)` | ✅ `whisper-dictate --toggle/--translate` → `_toggle` | none | — | — |
| Hold to talk (release ends the take) | ✅ Carbon release, `StopReason.holdRelease`; key-repeat filter (`keysDown`) | ✅ evdev `_listener_pressed/_released`; needs keyboard access (input group, installer) | none | — | — |
| Mic bubble = hold | ✅ `Trigger.bubble`, `PillModel` | ✅ `bubble_pressed/released` | none | — | — |
| Silence auto-stop (AUTO_STOP_SILENCE, SILENCE_SEC, SILENCE_RMS) + pill "quiet n s" | ✅ `Take.level` + silence tracker | ✅ `SilenceTracker`, `_tick` | `T/conf.json` (keys/values only) | MAC: add a tracker vector (optional) | new |
| Max seconds → "Limit reached" | ✅ `Take.tick`, `.limitReached` | ✅ `TakeEngine.limit_hit`, `_on_limit` | conf.json (key) | — | — |
| Cancel a take | ✅ esc hot key while listening, pill hover ×, menu Cancel (`HotKeys.escapeID`, `StatusMenu.cancel`) | 🟡 `--cancel` verb only; no pill ×, no tray Cancel, no Esc | none | DESIGN first → LAPTOP REQUIRED | new (with L10) |
| Single key (lone key, hold/tap, never inside a combo) | 🟡 **in progress (#59)**: uncommitted `M/DictateCore/SingleKey.swift`, `M/DictateDevices/SingleKeyTap.swift` | ❌ (L12: Right Ctrl/Alt/Super, Fn only if the kernel sees it; step 1 key probe) | none yet — add `T/singlekey.json` (event sequence → start/stop/none) | MAC (pure state machine in core + vector) · LAPTOP REQUIRED (evdev wiring) · DESIGN first (GTK row) | #59 / L12 |
| Shortcut mode: Settings ↔ menu/tray sync | ✅ Settings picker + menu `Shortcut Mode` submenu, both write shortcuts.json, watcher re-applies (`ShortcutWriter`, `FileChangeWatcher`; GS-5 stale-mode bug fixed) | 🟡 Settings picker only → console `set_shortcuts` → installer (`change_shortcut_mode`); **no tray mode item**; 2 s poll keeps Settings honest | none | DESIGN first (tray radio items, 55c-gtk L2 fallback) → LAPTOP REQUIRED | L10 |
| Editing chords | ✅ in-app recorder + Restore Defaults (`ShortcutCapture`, `ShortcutWriter.set`), rollback if another app holds it | 🟡 `Change…` opens KDE's editor (toggle); hold mode chords only via the console | `chords.json` | — (platform: KDE owns toggle chords) | — |
| shortcuts.json writer + unknown-key merge | ✅ app writes; unknown top-level keys kept (`ShortcutsState.extra`) | ✅ GS-6: installer merges (`merge_state_extras`: other writers' top-level keys kept, before ours, one line); app reads only; a #59 single key in the chord slot reads as the default until L12 | `T/shortcuts.json` (installer writer + Linux reader) | MAC suite could read it | — |

### Config file

| Feature | Mac | Linux | Shared vector | Gap owner | Stage |
|---|---|---|---|---|---|
| dictate.conf parse/validate/save (0600, atomic, comments + unknown keys kept, refuses group-readable) | ✅ `M/DictateCore/Config.swift`, `ShellConf.swift` | ✅ `Config.load/validate/save` | `T/conf.json`, `conf-linux-in.conf`, `conf-linux-saved.conf`, `conf-mac-saved.conf` (both suites) | — | — |
| Shared keys APP_URL … SHOW_MIC_BUBBLE | ✅ | ✅ | conf.json | — | — |
| Clean-up keys CLEANUP / CLEANUP_STYLE / CLEANUP_TIMEOUT_SEC | ✅ `CleanupMode/Style/Timeout.parse` | ✅ GS-6 `normalise_cleanup_mode/style`, `parse_cleanup_timeout`; saved (appended like the Mac) | `T/cleanup.json` `config` (both suites) | — | GS-6 |
| Platform keys | Mac-only MIC_DEVICE, RESTORE_CLIPBOARD, LAUNCH_AT_LOGIN | Linux-only PASTE_PORTAL, PASTE_CHORD | conf.json `platform_files` | — | — |
| Translate targets list (26) | ✅ `TranslateTargets.swift` | ✅ `TRANSLATE_TARGETS` | count/first only (`test_translate_targets`) | MAC: move the list into a vector | new (S) |

### Clean-up (GS-5 on Mac, owner-verified 30 Oct)

| Feature | Mac | Linux | Shared vector | Gap owner | Stage |
|---|---|---|---|---|---|
| POST /v1/text/cleanup, style, timeout +2 s, classification (cleaned / guarded / echo / fallback) | ✅ `AppClient.cleanupText`, `classifyCleanup` (`Cleanup.swift`) | ✅ GS-6 `CleanupCall`, `classify_cleanup`; `dictate.sh` too | `cleanup.json` `answers`, `flows` (both suites) | — | GS-6 |
| Pill "Cleaning up…" + As spoken | ✅ `PillContent` cleaningUp, `.pasteAsSpoken` | ✅ engine `cleaning-up` + `paste_as_spoken`; GTK pill state + action wired (`cleanup_pill`, 58d strings) — desktop check LAPTOP REQUIRED | `cleanup.json` `flows` | LAPTOP REQUIRED (look + KDE check) | L10 |
| Pasted/Copied as spoken — reason; Retry clean-up (copies, never re-pastes) | ✅ `pastedRaw/copiedRaw`, `retryCleanup`, `cleanedCopied` | ✅ `done-{typed,pasted,copied}-raw`, `retry_cleanup` → `complete_cleanup_copy`, `done-cleaned-copied`; a new press drops it; GTK pill wired | `answers` (pill line 2) | LAPTOP REQUIRED (desktop check) | L10 |
| "Done · cleaned up", no-text-model "Set Up", menu "Paste as Spoken" | ✅ | 🟡 pill states + Set Up (opens Wording) wired; tray "Paste as spoken" item not built (tray design first) | partly | DESIGN first (tray) → LAPTOP REQUIRED | L10 |
| Client dictionary-echo guard (always on, even with clean-up off) + "Didn't paste" pill with Copy | ✅ `VocabularyEcho.isEcho`, `Take.swift:578`, `PillContent .dictionaryEcho` | ✅ `is_vocabulary_echo` on every transcript (app + `dictate.sh`), `dictionary-echo` outcome, pill + Copy wired | `cleanup.json` `echo` | — | GS-6 |
| Translate-only mode; style rides on /v1/text/translate | ✅ `CleanupMode.translateOnly`, `AppClient.translate(style:)` | ✅ `cleanup_applies`, `translate_text(style=)`, skipped → clean-up in the target language | `cleanup.json` `flows` | — | GS-6 |
| Tray/menu "cleaning" icon + status | ✅ `MenuContent` `.cleaning` | 🟡 tray header "Cleaning up…"; the busy icon until 58d's `whisper-dictate-cleaning-symbolic.svg` is installed | none | LAPTOP REQUIRED | L10 |

### Retry, translate, audio, paste

| Feature | Mac | Linux | Shared vector | Gap owner | Stage |
|---|---|---|---|---|---|
| Pill Retry of a failed take (kept audio) | ✅ `TakeCoordinator.retry` (memory) | ✅ `TakeEngine.retry` (failed WAV on disk) | none | — | — |
| Retry B: retry uses the CURRENT APP_URL/PASSWORD, language/mode/target frozen | ✅ `retry()` → `refreshConnection`, vocabulary invalidated | ✅ `TakeEngine.refresh_connection`; `retry`/`retry_translate(current)`; GUI passes the re-read config | `T/retry.json` (Linux reads; Mac suite not wired yet) | MAC suite: read retry.json | GS-6 |
| B2: pill offer "Settings changed — Retry the last take?" after a URL/password save | ✅ `PillContent.retryOffer` | 🟡 rule built (`retry_offer(new_config)`, `can_retry`; `apply_config` logs the hook); GTK offer not built | `retry.json` `offer` | DESIGN first → LAPTOP REQUIRED | L10 |
| Menu "Retry Last Take" while a retryable take exists | ✅ `StatusMenu.retryLast`, `canRetry` | ❌ | none | DESIGN first → LAPTOP REQUIRED | L10 |
| Retry of a failed translation only (never re-records) | ✅ `retryTranslate` | ✅ `retry_translate` | none | — | — |
| Retry of a failed paste (keeps text) | ✅ `keptText` | ✅ `kept_text` → `retry()` re-pastes, nothing re-sent | `retry.json` `can_retry` | — | GS-6 |
| Translate into English (`/v1/audio/translations`; server: text model first, Large-v3 backup, 018737d) | ✅ client unchanged | ✅ client unchanged | server tests | — (server-side) | — |
| Other targets: transcribe → /v1/text/translate | ✅ (+style when clean-up applies) | ✅ `_transcribe_and_translate` (+ style, `translating` state) | `cleanup.json` `flows` | — | GS-6 |
| Mic selection (MIC_DEVICE) | ✅ Settings → Recording → Microphone (`AudioDevices.swift`) | ❌ `pw-record` default source only | none | MAC (core: `--target` + config key) · DESIGN first (GTK row) · LAPTOP REQUIRED | new |
| Missing-mic fallback notice ("Using …") | ✅ `PillContent.micNotice` | ❌ | none | as above | new |
| Device change mid-take: restart capture into the same take | ✅ capture epoch, 3-restart cap, "Microphone changed" | ❌ | none | LAPTOP REQUIRED (PipeWire) | new |
| Paste | ✅ clipboard + CGEvent ⌘V (Accessibility), else Copied (`Paster.swift`) | ✅ RemoteDesktop portal → wtype → xdotool → clipboard (+Ctrl+V), PASTE_CHORD (`portal_deliver`, `type_text`) | none | — (platform) | — |
| Restore clipboard after paste | ✅ RESTORE_CLIPBOARD, 0.4 s | ✅ GS-6 `ClipboardKeeper` + `SystemClipboard` (wl-paste/wl-copy, xclip; one representation), portal + clipboard/Ctrl+V paths, 1.0 s / 1.5 s after a portal press (later than the Mac on purpose), unreadable = left alone, password-manager entries skipped, never read on the GTK loop; RESTORE_CLIPBOARD read only | none (fakes in unit tests) | LAPTOP REQUIRED (KDE check; GTK switch DESIGN first) | GS-6 → L10 |
| Copy Last Transcript | ✅ menu item + last-transcript quote | 🟡 tray item, no quote line | none | DESIGN first (with tray work) | L10 |

### Pill, menu/tray, Settings, app

| Feature | Mac | Linux | Shared vector | Gap owner | Stage |
|---|---|---|---|---|---|
| Pill states (listening, transcribing, limit, done, copied, nothing heard, errors, first run) | ✅ `PillContent.swift` | ✅ `pill_model` (+ Linux-only paste-waiting/denied) | none — candidate `T/pill.json` (state → line 1/2/action) | MAC (vector) | new |
| Hover pauses dwell; dwell times | ✅ `PillModel` (hover × cancel, dwell paused) | 🟡 dwell paused on hover (`_on_enter/_on_leave`); no × cancel | none | DESIGN first | new |
| Menu/tray header + status per state | ✅ `MenuContent` (idle, recording, transcribing, translating, cleaning, error, offline) | 🟡 `tray_labels`/`tray_status`: no cleaning, no offline header detail | none | LAPTOP REQUIRED | L10 |
| Menu/tray items | ✅ Start Dictation, Cancel, Paste as Spoken, Translate into X, Last transcript + quote, Retry Last Take, Copy Last, Shortcut Mode ›, Restart (Accessibility), Open Whisper ASR, Settings…, Quit | 🟡 Start dictation, Translate (checkbox mode switch), Copy last, Settings…, Quit | none | DESIGN first → LAPTOP REQUIRED | L10 |
| Connection status | ✅ background probe 30 s / 10 s offline, menu "Can't reach the app" + Try Again (`Connection.swift`) | 🟡 Settings status card probe on open + `Test` button; tray offline only after a failed take | none | MAC (core probe) → LAPTOP REQUIRED (tray) | new |
| Settings pages | ✅ General, Shortcuts, Language & Model, Clean up, Recording, Paste, Permissions | 🟡 Connection, Shortcuts, Language & Model, Recording, Paste, Access — **no Clean up page** | none | LAPTOP REQUIRED (58c approved) | L10 |
| Settings → text model row (read-only + Open Wording) and GPU sharing Off/Smart/Always (`/api/gpu-share`) | ✅ `TextModelRow`, `GpuPolicy` | ❌ | none (API contract) | MAC (core HTTP helpers) → LAPTOP REQUIRED (58c) | GS-6 → L10 |
| Text model picker in Settings → Clean up | ❌ proposed (#61 mockup `p61-textmodel-picker.html`, no decision yet) | ❌ | none | DESIGN first (both) | #61 |
| Settings save + refresh | ✅ auto-save on close/resign, reload on open, outside edits merged (W2), clean-up status refreshed on page open | 🟡 Apply button, full reload from disk on every open (`_refresh_from_disk`); no live merge while open | none | — (accepted platform pattern, 55c-gtk Close/Apply) | — |
| Permissions / onboarding | ✅ 55d first-run window (Microphone, Accessibility; Input Monitoring for #59) + Permissions page | ✅ first-run pill + banner; Access page (portal grant + Revoke, keyboard access) | none | — (platform) | — |
| Single instance | ✅ `SingleInstance.swift` lock | ✅ Gio app id + `dictate.sock` | none | — | — |
| Launch at login / autostart | ✅ Settings → General toggle (LAUNCH_AT_LOGIN) | 🟡 installer/console `set_autostart` only, not in GTK Settings | none | DESIGN first → LAPTOP REQUIRED | new |
| Logging (0600, password scrubbed, never the transcript) | ✅ `Log.swift` | ✅ `log(secret=)` | none | — | — |
| Model / language pickers | ✅ | ✅ | none | — | — |

## 2. Gaps, in build order

**1. GS-6 — Linux clean-up + Retry core (MAC writes now, Docker tests).** Effort **L** overall.
- CLEANUP/STYLE/TIMEOUT parsing in `Config` + `cleanup.json` `config` (S).
- `cleanup_text()` + classification against `cleanup.json` `answers` (M); `TakeEngine` states `cleaning-up`,
  `done-pasted-raw`, `done-copied-raw`, `done-cleaned-copied`, As spoken, Retry clean-up, `flows` vectors (M).
- Client dictionary-echo guard on every transcript, `echo` vectors (S).
- Translate style on `/v1/text/translate`, translate-only mode (S).
- Retry B: retry builds its request from the re-read config, take frozen; retry of a failed paste; new `T/retry.json`
  read by both suites (S–M). B2 rule ("settings changed while a retryable take exists") as a core predicate (S).
- Text model status + GPU policy HTTP helpers for Settings (S).

**2. Shared-vector hardening (MAC now).** S each.
- Hot-key refusals in `chords.json` with a Linux rule set (Shift+key, the PASTE_CHORD pair, Ctrl+C/X/Z…) — needs an owner
  yes on the Linux list; then enforce in `parse_chord`/Settings.
- `T/shortcuts.json` + installer merge (keep unknown keys) in `worker/dictate-install.sh` — prerequisite for L12.
- Translate target list and pill copy vectors (optional).

**3. L10 — GTK wiring + desktop checks (LAPTOP REQUIRED, after GS-6 RV entry).** Effort **M–L**.
- Already approved, build now: GTK Clean up page (58c: mode, style, timeout, text model row, GPU sharing), pill nine
  states + tray cleaning icon (58d).
- **DESIGN first** (Mac designs, owner approves, then laptop builds): tray menu parity (Cancel, Paste as Spoken, Last
  transcript quote, Retry Last Take, Shortcut Mode radio items, Open Whisper ASR, offline header + Try Again); B2 pill
  offer in GTK; pill hover × cancel.
- Desktop checks: portal paste, Plasma light/dark, Retry B with a changed password.

**4. #59 → L12 — single key.** Mac #59 in progress (M). Linux: MAC writes the hold/tap/combo state machine in
`dictate_core.py` + `T/singlekey.json` (both suites) (M); LAPTOP REQUIRED: key probe (step 1), evdev wiring for lone
Right Ctrl/Alt/Super, Fn if the kernel sees it (M); **DESIGN first**: GTK Shortcuts row with the single-key menu
(Linux variant of 59a/59b/59e; no Input Monitoring, keyboard-access row instead) (S).

**5. #61 — text model picker.** **DESIGN first** for Mac (pending owner decision) and a GTK version of the same row (S);
core helper MAC (S); GTK build LAPTOP REQUIRED (S).

**6. New — mic and app parity.** Effort **M**.
- Mic selection: `MIC_DEVICE` semantics on Linux (PipeWire node name, `pw-record --target`), fallback notice — MAC
  core (S) + **DESIGN first** GTK Recording row (S) + LAPTOP REQUIRED (device list, unplug test) (M). Mid-take device
  change restart: LAPTOP REQUIRED (M).
- Launch at login switch in GTK Settings (via the existing `set_autostart` action): **DESIGN first** (S) + laptop (S).
- Background connection probe + tray offline state: MAC core (S) + laptop tray (S).
- Restore clipboard after paste on Linux: owner call first (optional, S).

GTK screens that still need a mockup before the laptop builds: tray menu (full parity set), B2 pill offer + pill ×
cancel, single-key Shortcuts row (L12), text model picker (#61), Microphone row, Launch at login row. Clean up page and
clean-up pill states are already approved (58c/58d).
