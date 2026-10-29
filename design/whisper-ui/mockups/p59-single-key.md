# #59 — Single-key dictation shortcut (Whisper Dictate for macOS) — spec

Design only, 2026-10-29. Owner (29 Oct): "why can't I set one key … like Fn … or like the other command button".
Mockup `mockups/p59-single-key.html` (open it with no query for the full sheet; `?scene=A1&theme=dark&h=480` for one window),
captures `review-out/p59-single-key/` (`tools/p59-review.cjs`, run with `tools/run.sh`). CURRENT = the real built
Settings render (`review-out/p58-built`, `--render-p58`); NEW = mockup with the built metrics (Settings.swift, Components.swift,
Theme.swift). All data **[sample]**. Builds on #55c (D1 Settings), #55a (menu), #55d (permissions), #58.

## Purpose
Let the owner dictate with one key, the way OpenWhispr and SuperWhisper do: **Right ⌘**, **Fn / 🌐**, or **Right ⌥** (spare).
The chord shortcuts (⌃⌥D / ⌃⌥T) keep working exactly as today and stay the default.

## Behaviour (all variants)
| | Hold to talk | Press to start and stop |
|---|---|---|
| Start | key goes down **alone**; audio starts at once, the pill appears after 0.25 s | a **tap**: down and up within 0.5 s with no other key or click in between |
| Stop | key comes up | the next tap |
| Another key pressed while the key is down (Right ⌘ + C) | the take is dropped silently: no pill, no sound, nothing sent | not a tap: nothing happens |
| Held under 0.25 s and released alone | nothing (too short) | a tap: starts |
| esc while recording | cancels (unchanged) | cancels (unchanged) |

- The key is only **listened to**, never swallowed: Right ⌘ + C still copies, Fn + ↑ still pages up, Right ⌥ + E still types an accent.
- Left ⌘, left ⌥, ⌃ and ⇧ alone are not offered (too common in combos).
- Translate keeps its chord (⌃⌥T) or takes a **different** single key; both can't be the same key.
- Restore Defaults returns to ⌃⌥D / ⌃⌥T and Press to start and stop (unchanged).
- Secure text fields (passwords): macOS hides keys from listeners, so the single key does nothing there — the chord still works. One line in the README, not in the UI.

### Why a permission appears (technical, decides 59d)
Today's chords are Carbon `RegisterEventHotKey` (pressed + released) and need no permission. A lone modifier is not a hot key;
it can only be heard through a **listen-only `CGEventTap`** on `flagsChanged` (+ `keyDown` / mouse down to spot combos), keyed by
virtual key code: Right ⌘ `0x36`, Right ⌥ `0x3D`, Fn `0x3F` (`.function` flag). macOS gates that behind **Input Monitoring**
(`CGPreflightListenEventAccess` / `CGRequestListenEventAccess`). The tap is installed **only while a single key is set**; with chords
only, nothing changes and Input Monitoring stays "Not needed" (already the 55d wording: "Only for Hold to talk on a single key such as Fn").

### Fn / 🌐 caveat
macOS acts on 🌐 itself unless System Settings → Keyboard → "Press 🌐 key to" is **Do Nothing**. Read
`defaults read com.apple.HIToolbox AppleFnUsageType` (0 Do Nothing · 1 Change Input Source · 2 Show Emoji & Symbols · 3 Start Dictation),
re-check when Settings opens and on app activation. "Open Keyboard Settings" opens
`x-apple.systempreferences:com.apple.Keyboard-Settings.extension`. Fn reaches macOS from Apple keyboards; most others never send it.

## Changes (independent, recommended order 59a → 59d → 59b → 59c → 59e → 59f)

| # | Change | Effort | Impact |
|---|---|---|---|
| 59a | Pick a single key in the Dictate row. **Variant A (recommended):** a 26 × 26 ▾ button right of the 128 pt field opens an NSMenu: `Record a Shortcut…` · section `Single key`: `Right Command ⌘` · `Fn / Globe 🌐` · `Right Option ⌥` (✓ on the current one) · `Use Default ⌃⌥D`. The field then reads `Right ⌘` / `Fn 🌐` / `Right ⌥`; × returns to the default. **Variant B:** no new button; while the field listens it also accepts a lone tap of those keys (hint "Press the keys, or tap Right ⌘, Fn 🌐 or Right ⌥ alone."), left ⌘ alone refused ("Left ⌘ alone is for shortcuts — tap Right ⌘, Fn or Right ⌥."). | M | High |
| 59b | Hints. Dictate row hint with a single key: `Counts only on its own — Right ⌘ + C still copies.` (Fn: `Fn + ↑ still pages up`, Right ⌥: `Right ⌥ + E still types an accent`). Shortcut mode hint: Hold `Hold Right ⌘ and speak — let go to stop.` · Press `Tap Right ⌘ to start, tap again to stop.` Footer: `Hold to talk: Hold Right ⌘ and speak — let go to stop. · Single key: pressed with another key it never starts a take.` | S | Medium |
| 59c | Fn caveat: when Fn is the key and `AppleFnUsageType ≠ 0`, an amber row inside the card under Dictate: **macOS opens Emoji & Symbols on 🌐** / `Set "Press 🌐 key to" to Do Nothing, or both will happen.` + `Open Keyboard Settings` (wording follows the setting: Changes Input Source / Starts Dictation). When it is Do Nothing: one quiet line `✓ macOS 🌐 key is set to Do Nothing · works on Apple keyboards`. Header chip turns amber: `⚠ Fn 🌐 · set 🌐 key to Do Nothing`. | S | High (Fn is useless without it) |
| 59d | Input Monitoring: with a single key set and the permission missing, an amber row under Dictate **Input Monitoring is off** / `Without it Whisper Dictate can't hear Right ⌘ on its own.` + `Allow Input Monitoring…` (first time: the system prompt; after a denial it opens Privacy & Security → Input Monitoring). Header chip `⚠ Right ⌘ · needs Input Monitoring` (opens Permissions), sidebar `!` on Permissions. Permissions page row: `— Not needed` → `⚠ Not allowed` + `Allow Input Monitoring…` / `✓ Allowed` with why `To hear Right ⌘ on its own (your single-key shortcut). Not needed for key combinations.` First-run window unchanged (chords are the default). | M | High (required to work) |
| 59e | Translate: the same ▾ menu; the Dictate key is greyed with `Dictate · ⌘`. If the same key arrives anyway (variant B tap, a hand-edited shortcuts.json) the row refuses it in red: `Right ⌘ is already the Dictate key — pick another.` and keeps ⌃⌥T (same pattern as today's "That's already the … shortcut"). Translate hint with a single key: `Into English · on its own only — Right ⌥ + E still types an accent.` | S | Medium |
| 59f | Header chip on every page: `Right ⌘ · Press to start and stop` / `Right ⌘ · Hold to talk` (bold lead, as today). Menu-bar menu: `Start Dictation` / `Stop and Transcribe` show `Right ⌘` as plain secondary text in the key-equivalent column (an NSMenu key equivalent can't be a lone modifier — use an attributed title with a right tab stop, same font/colour as system key equivalents); `Shortcut Mode` row shows the current mode on the right (`Hold to Talk ›`), its submenu ends with a disabled `Dictation key: Right ⌘`. | S | Medium |

Min size: the window is 840 × 620 by default and 840 × 480 minimum (the width can't shrink), so every new element was checked at 840 wide
in both heights, light and dark: **no horizontal overflow** (`review-out/p59-single-key/overflow-check.txt`). Budget at 840: content
596 pt, card row 572 pt = label ≥ 180 + 16 + control 158 (field 128 + 4 + ▾ 26). Warning rows wrap their text; their button never
shrinks. Header shortcut chips: worst case `⚠ Right ⌘ · needs Input Monitoring` + `⌃⌥T → English` ≈ 330 pt of the ≈ 370 pt chip column.
No segmented control was added (the Clean up overflow).

## Variant comparison (59a)
| | A · ▾ menu (recommended) | B · lone tap in the recorder |
|---|---|---|
| Discoverable | yes, the options are listed by name | no, you must know to tap a lone key |
| Fn | works even when macOS grabs 🌐 (pressing it to record would open Emoji & Symbols) | the tap that records it also fires macOS's 🌐 action |
| Mistakes | none to refuse | left ⌘ / ⌃ / ⇧ alone need refusal messages |
| New UI | one 26 pt button per row | none |
| Accessibility | menu reachable by keyboard and VoiceOver | relies on a physical key gesture |

**Recommendation: A.** It names the three keys, avoids the Fn trap, and needs no new refusal copy. B can be added later without changing A.

## States drawn
Press mode (A0/A1), Hold mode (A2), menu open (A1, E1), variant B listening/refused (B1/B2), Fn warning/ok (C1/C2), Input
Monitoring off on Shortcuts (D1) and Permissions (D2) and allowed (D3), Translate single key (E1), conflict (E2), menu idle /
recording / hold + submenu (59f). Loading/empty don't apply; the error state is the refused key (B2, E2).

## Copy (exact)
Menu: `Record a Shortcut…` · `Single key` · `Right Command` ⌘ · `Fn / Globe` 🌐 · `Right Option` ⌥ · `Use Default` ⌃⌥D. Field: `Right ⌘`,
`Fn 🌐`, `Right ⌥`. Warnings and hints as in the table above. VoiceOver names: "Right Command", "Function (Globe)", "Right Option";
the ▾ button "Shortcut options" (menu, haspopup).

## Accessibility
Warnings are text + icon + tint (colour is never the only signal); amber ink on the tinted row keeps the 4.5:1 tokens (`Theme.warn`).
▾ is 26 × 26 pt like the field height (desktop ≥ 24 pt control, matches the existing field); focus ring on ▾ and the menu items
(system). The single key also works with Full Keyboard Access off — the menu is reached with Tab + Space.

## Storage
`shortcuts.json` (the owner-approved Mac writer, 29 Oct): `chords.dictate` / `chords.translate` accept `RightMeta`, `RightAlt`, `Fn`
alongside `Ctrl+Alt+D`. `dictate.conf` is untouched. The console Dictation card (55e) shows the same display string (`Right ⌘`).

## Linux parity (dictate/linux, laptop session)
KGlobalAccel can't tell right from left or deliver a lone modifier's release, so on Linux a single key goes through the existing
evdev listener (`dictate_evdev.py`, `input` group) in **both** modes: `KEY_RIGHTMETA`, `KEY_RIGHTALT` (Fn is handled in keyboard
firmware and usually never reaches evdev → Mac-only). The ChordMatcher already drops a chord when another key interferes; a
single-key rule = "arm on the key alone, cancel on any other key". The Linux app must refuse (not crash on) `Fn` in a shortcuts.json.
Not part of this Mac change; a follow-up row if the owner wants it.

## Implementation checklist (frontend / Swift)
- `ShortcutField`: add the ▾ `Menu` (borderless 26 × 26, `chevron.down`) to the right inside `ShortcutsPage` rows; field width stays 128.
- `Chord`/`ShortcutCapture`: a `SingleKey` case (`RightMeta`, `RightAlt`, `Fn`) with `display`, `voiceOver`, `comboExample`; `check()` refuses the other row's key with `"<key> is already the <Dictate|Translate> key — pick another."`.
- `DictateDevices`: `SingleKeyTap` — listen-only `CGEventTap` (`.listenOnly`, `flagsChanged|keyDown|leftMouseDown|rightMouseDown`), installed only while a single key is set; state machine per the Behaviour table (0.25 s pill delay, 0.5 s tap window); re-enable on `tapDisabledByTimeout`; tests with an injectable event source (no real tap in tests, like `HotKeyBackend`).
- Permissions: `inputMonitoring` row status from `CGPreflightListenEventAccess()` when a single key is set; button `Allow Input Monitoring…` → `CGRequestListenEventAccess()` once, then `x-apple.systempreferences:com.apple.preference.security?Privacy_ListenEvent`. Header chip and sidebar `!` via the existing `dictateProblem` path.
- Fn: read `AppleFnUsageType` (CFPreferences, `com.apple.HIToolbox`) on Settings open / app activation; the sub-row only when Fn is the key.
- `UIText.modeHint`: "Tap … / tap again" for single keys; the Dictate/Translate row hints; footer line.
- Menu: attributed title with a right tab for the key column; `Shortcut Mode` row value + submenu footer.
- Spacing: sub-rows `margin 0 12 10`, padding `8 10`, radius 8, warn tint 7 % (dark 10 %), border 22 % (dark 30 %); ok line 11 pt secondary with `Theme.ok` tick.
- Tests: tap vs hold vs combo sequences (⌘ down, C down → no take); hold < 0.25 s; same key on both rows refused; Fn usage 0/1/2/3 → row text; Input Monitoring missing → chip/row/`!`; Restore Defaults clears the tap; `--render-ui` scenes for the review at 840 × 620 and 840 × 480 (no overflow).
