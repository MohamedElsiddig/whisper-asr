# #45 Mic bubble + pill states — decisions (approved)

> Records **only** change #45 (the mic bubble, the pill's new states, the two settings rows).
> **Approved by the owner on 2026-10-24**, all recommendations accepted. **Implementation is paused** —
> nothing is built until the owner says continue. `dictate/`, `web/`, `app/`, `worker/` untouched.

Sheet `mockups/p45-mic-bubble.html`, scenes `mockups/p45-mic-bubble-scenes.html`, spec
`mockups/p45-mic-bubble.md`, captures `review-out/p45-mic-bubble/` — 2256 px per change sheet
(2× of 1128), scene pairs 10244 × 2880 (desktop) and 1564 × 1688 (390 phone), **true 2×, never
downscaled**. Every app screenshot is the real widget rendered headlessly by the shipped code; sample
data only.

**Why this pass exists:** the bubble and the two settings rows were built from a direct owner request
without a mockup. #42 approved “hidden at rest — tray only”, a 300 × 56 pill with a shadow, and a
500-wide settings window with no scroll; the built app differs on all four. Owners decisions below.

## Approved 2026-10-24 — the owner's answers

| # | Question | Answer |
|---|---|---|
| 1 | Shadow on the bubble **and** the pill (45a) | **yes** — both, shadow + 28 % rim |
| 2 | Collapse the empty level slot in Done/error states (45b) | **yes** |
| 3 | Auto-stop wording (45d) | **A — `Auto-stopped · N s of audio`** (the owner's string; option B not used) |
| 4 | Quote width (45b) | **300 px pill + the collapsed slot → ~45 characters** (no wider pill) |
| 5 | `Done · pasted` 8 s + tooltip (45e) | **yes** |
| 6 | Pill size (45i) | **spec stays 300 × 56** — the shipped 308 × 59 is a **defect to correct**, not a new spec; placement keeps centring on 300 |
| 7 | Settings sections (45h) | **yes** — fold `Mic bubble` into `Dictation`, drop the `Pill` header |
| 8 | Settings height (45h) | **500 × min(768, screen − 120), no scroll** at that height |

**Implementation is paused at the owner's request.** When it resumes: 45a → 45b → 45c → 45i(size) are
the pill/bubble geometry pass, 45d → 45g the copy pass, 45h the settings pass, 45f waits for the KDE
portal. Rows are mirrored into `../decisions.md` when the work lands, not before.

| # | Change | Decision | Owner's note |
|---|---|---|---|
| 45a | **Shadow on the bubble and the pill.** Real numbers: the light disc is `#f6f5f4` → **1.03:1** against a near-white wallpaper, and the shipped rim is 16 % → 1.32:1; the mic glyph is 11.61 / 10.42 so the *content* is fine, the **hit area** is not. Draw the shadow #42 promised (three cairo rings, α .05/.07/.10, r + 1/+2/+4, y + 1) and lift the rim to 28 % (**1.65:1** on `#f2f2f2`), on the bubble **and** the pill. Rejected option B: an always-dark HUD disc (15:1 light, **1.05:1** on a dark wallpaper — inverts, and drops #42's “follow the desktop theme”). | **approved** | shadow on both |
| 45b | **Collapse the empty level slot in every non-listening state.** `Done · typed`, `Done · pasted`, `Copied`, permission and every error state keep the 34 px bar slot + 12 px gap with nothing in it, so text starts at x = 62 and the quote is cut at **~34 characters**. Hide the block when there are neither bars nor a spinner → text at x = 16, quote **~45 characters**. No copy change, no other geometry. | **approved** | yes |
| 45c | **Keep the drain bar inside the pill.** The 2 px auto-hide bar is a child of the pill box and GTK 3 does not clip children to the 28 px radius, so it crosses both bottom corners and pokes out of the shape in every Done / error state. Bar → 260 × 2, margin-start 20, margin-bottom 2 (the pill is inset 17.6 px at y = 54, so this is inside). | **approved** | |
| 45d | **Show the auto-stop before it fires, and name it after.** While the `SilenceTracker` counts, line 2 = `Dictate · quiet 1.2 s` (counts to `SILENCE_SEC`, the same value the Settings spin edits). Afterwards the transcribing line is the owner's string **`Auto-stopped · N s of audio`**. No toast, no fourth dismissable state. | **approved** | **option A** — `Auto-stopped · N s of audio`; option B (`· N s of quiet`) not used |
| 45e | **`Done · pasted` gets a way back.** `xdotool` sends Ctrl+V and a Wayland-native window may ignore it, so “pasted” can be wrong while the pill vanishes after 5 s. Same words, **8 s**, tooltip on line 1 `Pasted with Ctrl+V — if nothing appeared, press Copy.`; the action stays `Copy`. | **approved** | yes |
| 45f | **`Waiting for permission…` — the KDE portal paste (new state, no code yet).** `Waiting for permission…` / `Allow Whisper Dictate to paste`, spinner in the level slot, **no action** (KWin's dialog is the action); after 12 s line 2 → `Still waiting — look behind this window`; denied → `Not allowed to paste` / `Copied instead — press Ctrl+V` + `Copy`, 8 s; allowed → the existing `Done · pasted`. If the portal is unavailable the app keeps today's `xdotool` path and this state never appears. | **approved** | copy approved; waits for the portal |
| 45g | **The clipboard fallback names the one thing left to do.** `Done · copied` / `press Ctrl+V to paste` (5 s) → **`Copied` / `Press Ctrl+V to paste`**, 8 s, action `Copy`, quiet tone. Line 1 names the remaining job; sentence case matches every other meta line; 5 s is short for a manual paste. | **approved** | |
| 45h | **Settings: 500 wide, no one-row section, and nothing cut.** Measured on the shipped window: minimum width **552** (approved 500), form needs **786** in a **576** viewport, `seconds of quiet (0 = never)` clipped at the right, the `Mic bubble` row below the fold under an empty `Pill` header. Proposed: compact `Stop after silence` control (checkbox `On` + spin + `seconds`, the rest in a one-line hint → minimum 431), drop the `Pill` section (`Mic bubble` last under `Dictation`), both switches `On`, one-line hints, **500 × min(768, screen − 120)** so the tightened 670 px content is fully visible with **no scroll**, scroller only as the small-screen fallback, chevron on `Translate target`. | **approved** | fold into Dictation; 768 capped at screen − 120, no scroll |
| 45i | **Record what supersedes #42, instead of leaving the spec wrong.** (1) #42 open question 2 was answered “hidden at rest — tray only”; the owner's later request makes the **persistent bubble the default** (`Mic bubble` on, `--no-pill` still wins). (2) The pill renders **308 × 59** while placement still centres on 300 — **the spec stays 300 × 56 and the 308 × 59 render is a defect**. (3) The quote shows **~34** characters, not 60 (45b gets ~45). (4) The settings window is **552 × 829** with a scroller, not 500 × 740 (45h). | **approved** | spec 300 × 56; fix the render |

## Measured (2×)

| | CSS | Notes |
|---|---|---|
| Bubble / pill as rendered | 56 × 56 · **308 × 59** (spec 300 × 56) | 4× cairo renders, transparent, Adwaita light + dark |
| Disc vs wall, light | 1.03 near-white · 1.15 green tint · 1.26 light panel · 2.98 slate | unchanged by the proposal, on purpose |
| Rim vs wall | 1.32 → **1.65** (white) · 1.31 → **1.42** (light panel) | 16 % → 28 % |
| Glyph on disc | **11.61** light · **10.42** dark | the identifier passes AA |
| Left slot | 34 + 12 px, empty in 9 of 17 states | 45b recovers ~46 px (~11 characters) |
| Drain bar | 268 × 2 at x 16 | pokes 7.9 px past the curve; 45c insets it to 260 × 2 at 20 |
| Settings | 552 × 829 · form 786 / viewport 576 | proposed 500 × min(768, screen − 120) · content **670** |
| Sheets | 2256 × 368 … 2216 | 2× of the 1128 sheet; nothing downscaled |
| Scenes | 10244 × 2880 (2560 × 1440) · 1564 × 1688 (390 × 844) | pairs composed at native pixel width |

## Status

**Approved 2026-10-24** — 45a–45i approved, the eight answers are in the block above. No open questions
remain for design.

**Implementation paused** (owner, 2026-10-24) until an explicit “continue”. Nothing in `dictate/`,
`web/`, `app/` or `worker/` has been changed by #45; rows move to `../decisions.md` when the work lands.

Not proposed here: any change to the recorder, the API, the tray menu, the notifications, the config
keys or the log; a Wayland-native layer-shell HUD; removing `dictate.sh`; a Mac-side change.
