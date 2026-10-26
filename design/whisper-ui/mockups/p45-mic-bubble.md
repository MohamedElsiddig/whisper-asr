# #45 · Mic bubble, pill states, and the two new settings rows (design pass)

**Status:** **approved 2026-10-24** (all recommendations accepted — see `p45-mic-bubble-decisions.md`).
Design only — `dictate/`, `web/`, `app/`, `worker/` untouched. **Implementation paused** until the owner
says continue.
Sheet `p45-mic-bubble.html`, scenes `p45-mic-bubble-scenes.html`, captures
`review-out/p45-mic-bubble/` (2×, nothing downscaled), decisions `p45-mic-bubble-decisions.md`.

The bubble and `Stop after silence` / `Mic bubble` were built straight from the owner's request
**without** a mockup (design-review parity owed). This pass reviews what shipped against the approved
#42, fixes what does not read, and designs the one state that has no code yet — the KDE portal paste.

**Every screenshot of the app is the real widget**, rendered by the shipped code headlessly
(`broadwayd`, GTK 3.24.52, Adwaita light/dark, 4× cairo). The proposals re-render the same widgets with
the proposed layout/copy; nothing was drawn by hand except where the sheet says so. All names,
transcripts and timestamps are sample data.

---

## 1 · Who and what

Two surfaces, one engine. Nothing here changes the recorder, the POST, the config file or the API.

| Surface | When | Job in this pass |
|---|---|---|
| **Mic bubble** 56 × 56, bottom-centre | idle, while the app runs (setting) | be findable on any wallpaper; hold → talk → release |
| **Pill** 308 × 59 (spec 300 × 56) | a take, or a message | say what is happening, and what the user has to do |
| **Settings window** | on demand | hold the two new rows without breaking the approved layout |

## 2 · What the real thing looks like today (measured, not remembered)

Real numbers from the rendered widgets:

| Thing | Spec (#42) | Rendered |
|---|---|---|
| Pill | 300 × 56, r 28 | **308 × 59** (children's minimum wins; placement still centres on 300 → 4 px off) |
| Pill shadow | “1 px border + a two-layer shadow” | **no shadow**; rim = fg at 16 % |
| Bubble disc | follows the desktop theme | `#f6f5f4` on Adwaita light → **1.03:1** against a near-white wallpaper |
| Mic glyph on the disc | — | 11.61 light / 10.42 dark (fine) |
| Quote preview | 60 characters | label ellipsises at **~34** characters |
| Settings window | 500 × 740, no scroll | **552 × 829**; form needs **786** in a **576** viewport |
| `Stop after silence` inline hint | — | clipped at the right edge (`…(0 = never)`) |
| `Mic bubble` row | — | **below the fold**; only the empty `Pill` header shows |
| Translate target | picker | reads as an entry (no chevron) |

## 3 · The changes (one at a time)

### 45a — Give the bubble and the pill the shadow #42 approved

CURRENT: 16 % rim, no shadow. On a near-white wallpaper the disc is 1.03:1 and the control's *hit
area* is invisible (the glyph is fine at 11.6:1). NEW: the same disc, plus a cairo shadow — three
rings, α .05 / .07 / .10 at r + 1 / + 2 / + 4, offset y + 1 — and the rim at **28 %** (1.32 → 1.65:1
against `#f2f2f2`). Applied to the pill as well (its edge has the same problem over a pale window).
Implementation: cairo in the existing `draw` handlers, not CSS (`GTK3` paints a toplevel's CSS
`box-shadow` outside the allocation only if the window is RGBA *and* the widget has margins — the
cairo rings are 12 lines and work on both surfaces).

Rejected: **B — always a dark HUD disc.** It wins on a light wallpaper (15:1) and inverts on a dark one
(1.05:1), and it throws away #42's “follow the desktop theme”.

### 45b — Collapse the empty level slot in non-listening states

When there are no bars and no spinner the left 34 px block and its 12 px gap stay in the layout, so
`Done · pasted` starts at x = 62 and the quote is cut at ~34 characters. NEW: hide the block unless
`bars` or `spinner` — text starts at x = 16, the quote reaches **~45** characters, nothing else moves.
This is the cheapest legibility win in the whole pill: every Done / error / permission state gains a third
of a line.

Decided: **300 px pill + the collapsed slot (~45 characters)** — no wider pill (question 4).

### 45c — The drain bar must stay inside the rounded pill

`drain` is a 2 px child of the pill box; GTK does not clip children to the 28 px radius, so the blue
line crosses both bottom corners and pokes out of the shape (visible in every Done and error state).
NEW: bar 260 × 2 at margin-start 20, margin-bottom 2 — inside the straight run at that height
(the pill is inset 17.6 px at y = 54). Rendered both ways in the sheet.

### 45d — Make the auto-stop visible before it fires

Nothing tells the user the silence timer is running; the state only appears afterwards. NEW:

- while the `SilenceTracker` counts: line 2 becomes `Dictate · quiet 1.2 s` (counts up to
  `SILENCE_SEC`, the same value the Settings row edits), bars naturally at floor;
- after the stop: `Transcribing…` + **`Auto-stopped · 4.2 s of audio`** (the owner's string — option A,
  default) or **`Auto-stopped · 2.5 s of quiet`** (option B, names the cause and drops the model name).
  Decided: **option A, `Auto-stopped · N s of audio`** (question 3).

No new dismissable state, no toast: the pill is already the surface for both.

### 45e — `Done · pasted` gets a way back

`xdotool` sends Ctrl+V; a Wayland-native window can ignore it, so “pasted” can be wrong while the pill
disappears after 5 s. NEW: same words, **8 s** (the error dwell), and a tooltip on line 1:
`Pasted with Ctrl+V — if nothing appeared, press Copy.` The action stays `Copy` (it re-copies).

### 45f — `Waiting for permission…` (new, no code yet)

The portal path (`org.freedesktop.portal.RemoteDesktop`) puts KWin's own dialog on screen; the pill must
not claim to be transcribing, must survive a dialog that opened behind the window, and must recover.

| Step | Line 1 | Line 2 | Action |
|---|---|---|---|
| 0–12 s | `Waiting for permission…` | `Allow Whisper Dictate to paste` | — (the dialog is the action) |
| > 12 s | `Waiting for permission…` | `Still waiting — look behind this window` | — |
| denied | `Not allowed to paste` | `Copied instead — press Ctrl+V` | `Copy` |
| allowed | `Done · pasted` | the quote | `Copy` |

Left slot: spinner (same slot as transcribing). No cancel — the dialog owns the decision. When the
portal is unavailable the app keeps today's `xdotool` path and this state never appears.

### 45g — The clipboard fallback names the one thing left to do

CURRENT `Done · copied` / `press Ctrl+V to paste`, 5 s. NEW `Copied` / `Press Ctrl+V to paste`, 8 s,
action `Copy`, quiet tone. Reason: line 1 should name the remaining job, and 5 s is short for a manual
paste. Sentence case matches every other meta line.

### 45h — Settings: the two rows, the one-row section, and the fold

Measured defects: window minimum width 552 (approved 500), form 786 inside a 576 viewport, the
`Stop after silence` hint clipped, and the `Mic bubble` row below the fold under an empty `Pill` header.

NEW:

- **500 wide** again — the compact `Stop after silence` control (checkbox `On` + spin + `seconds`, the
  rest in the hint) brings the minimum to 431 < 460.
- **`Pill` section removed**; `Mic bubble` sits at the end of `Dictation` (a section header for one row
  is noise).
- Both switches labelled **`On`** — consistent, and the row title already says what is on.
- Hints on one line each: `Stops by itself after you stop speaking. 0 = never.` ·
  `Hold it to dictate; release to stop.` · `Where the second shortcut translates into.`
- **Height 500 × min(768, screen − 120)**: the tightened content is 670 px, so one 768 window shows
  every row and the footer; the scroller stays as the small-screen fallback only (nothing is cut on a
  768-tall laptop because the window shrinks and the form scrolls).
- `Translate target` keeps the popover and gains a **chevron** so it stops looking like an entry.

## 4 · Copy (final)

See the copy table in the sheet (`#copy`): 17 pill states, the tooltip, and the four settings strings
above. New or changed strings in this pass are exactly:

`Dictate · quiet 1.2 s` · `Waiting for permission…` · `Allow Whisper Dictate to paste` ·
`Still waiting — look behind this window` · `Not allowed to paste` · `Copied instead — press Ctrl+V` ·
`Copied` · `Press Ctrl+V to paste` · `Pasted with Ctrl+V — if nothing appeared, press Copy.` ·
`Stops by itself after you stop speaking. 0 = never.` · `Hold it to dictate; release to stop.` ·
`Where the second shortcut translates into.`

Unchanged on purpose: `Auto-stopped · N s of audio`, `Done · typed`, `Done · pasted`, `Nothing heard`,
`Can't reach the app`, `Wrong password`, `Couldn't record`, `Limit reached`, `Set up Whisper Dictate`,
the tray, the notifications, the config keys and the API.

## 5 · Deviations from approved #42 (flagged, not silently accepted)

| #42 | Shipped | Verdict |
|---|---|---|
| Hidden at rest — tray only (open q. 2, recommended) | persistent bubble, default on | Owner asked for it → supersedes. Recorded in `decisions.md` when approved. |
| 300 × 56, r 28 | 308 × 59, still centred as if 300 | 4 px off-centre; **decided: spec stays 300 × 56 and the 308 × 59 render is the defect** (question 6) |
| 1 px border + two-layer shadow | 16 % rim, no shadow | 45a |
| Settings 500 wide, no scroll | 552 wide, form scrolls 576 / 786 | 45h |
| Sections: Connection · Dictation · Shortcut | + `Pill` (one row) | 45h: fold into `Dictation` |
| Done 5 s, errors 8 s | paste/copy outcomes 5 s | 45e / 45g: 8 s |
| 60-character quote | ~34 characters rendered | 45b → ~45; **no wider pill** (question 4) |
| Settings 740 tall | 829 forced | 45h: `min(768, screen − 120)` |

## 6 · Accessibility

- Bubble glyph 11.61 light / 10.42 dark on the disc — the identifying content passes AA at any size.
  The shadow is what makes the 56 px target findable over a pale wallpaper; the rim goes to 28 % so the
  boundary is 1.65:1 instead of 1.32:1 against white (still below 3:1 — the disc is not the identifier,
  the mic is; stated openly rather than papered over).
- Pill: timer 18.1 / 15.1, meta line 6.11 / 7.63, red error meta 5.1 / 5.6, `Copy`/`Retry` label on the
  rim (AA at 10.5 px), stop square white on `#e5484d` 3.91 (icon, ≥ 3:1). No state uses colour alone:
  each has its own words, and error states use the red meta *and* the wording.
- Target sizes: bubble 56, pill action 36, settings controls 31 (GTK default) / switches 44 on the row.
- No new focus behaviour: the bubble and pill still never take focus (so text lands in the editor), and
  the permission dialog is the only focus-taking surface — which is why the pill says where it is.
- Text: all strings sentence case, `dir=auto` for the quote (Arabic transcripts), `mm:ss` tabular.

## 7 · Handoff checklist (frontend / GTK engineer)

1. `PillWindow._draw_bubble` — draw the shadow rings before the disc; rim alpha 0.16 → 0.28. Same rings
   for `.pill` (a `draw` handler on `outer`, or a dedicated `DrawingArea` behind it).
2. `PillWindow.render` — `self.left.set_visible(model.bars or model.spinner)`.
3. `drain` — `set_margin_start(20)`, `set_size_request(260, 2)`, `set_margin_bottom(2)`; keep the 2 px
   height and the `#2563eb` 0.9 fill.
4. `pill_model("listening")` — when the silence tracker is active, line 2 = `… · quiet {s:.1f} s`;
   needs the tracker's elapsed quiet, which `SilenceTracker` already holds.
5. `DONE_HIDE` (5 s) → a second constant `PASTE_HIDE = 8.0` for `done-pasted` / `done-copied`;
   tooltip on `line1` for `done-pasted`.
6. `done-copied` copy → `Copied` / `Press Ctrl+V to paste`.
7. New states `paste-waiting`, `paste-denied` in `pill_model`, wired from the portal path when it lands.
8. `SettingsWindow`: drop the `Pill` section, move the `Mic bubble` row under `Dictation`, both checkboxes
   `On`, hint texts above, `set_default_size(500, min(768, screen − 120))`, chevron on the picker.
9. Tests to update: `test_whisper_dictate.py` (pill_model copy, drain margins, left-slot visibility,
   settings rows/labels), `--self-test` unaffected, and one Broadway capture of each state (the harness
   used here is `/tmp`-only; ask for it if it should live in `dictate/linux/`).

## 8 · Files

| File | What |
|---|---|
| `mockups/p45-mic-bubble.html` | the sheet: 45a–45h, the copy table, the deviations table |
| `mockups/p45-mic-bubble-scenes.html` | 2560 × 1440 and 390 × 844 scenes, CURRENT vs NEW |
| `mockups/p45-mic-bubble.md` | this spec |
| `mockups/p45-mic-bubble-decisions.md` | proposed decisions 45a–45h + 6 open questions |
| `tools/p45-review.cjs` | captures the sheet sections at 2× and composes the scene pairs |
| `review-out/p45-mic-bubble/gtk/*.png` | the real widget renders (4×, transparent) the sheet embeds |
| `review-out/p45-mic-bubble/45*-*.png` | per-change pairs, 2256 px wide (2× of 1128) |
| `review-out/p45-mic-bubble/scene-*-*.png` | in-situ pairs, 10244 × 2880 desktop · 1564 × 1688 phone |
