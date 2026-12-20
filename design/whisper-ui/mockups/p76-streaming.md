# #76 — Streaming dictation preview (P8.1 item 5) — spec

Design only: no `web/`, `app/` or `dictate/` change. Plan: `docs/plans/P8.1-PLAN.md` → Item 5 (owner Option A: the live words show
**in the pill only**; the document changes once, at release, exactly as today). Owner answers 10 Nov, all recommended: S1 the
preview uses the same model as the final (Turbo); S2 in Auto, no words before the first language check; S3 the translate key
previews the **source**; S4 the edit key previews the **instruction**; S5 preview on by default on the Mac with a
"Show words while speaking" switch; S6 a console master **Live preview** switch, on; S7 history keeps only the small preview
record, never the words; S8 the preview gives way to Home Assistant / Live / jobs; S9 1 s first window; S10 pill style = this
review.

Prototype `changes/76-streaming.js` (76-3), captures `review-out/p76/` (`tools/p76-review.cjs` console, `tools/p76-mac.cjs`
Mac, shared drawing `tools/p75-maclib.cjs`). Console base = the current web source (#71–#73 live, #74 card row from the
working tree) in a `VITE_MOCK=1` Vite in Docker, read-only. Mac CURRENT = the installed app's renders (`--render-ui` 55b,
`--render-p58` 58b, 58a Recording); the edit listening pill in row 8 is the approved #74 drawing (being built). All preview
words are **[sample]**. #76 is drawn on today's base, not on the #75 proposals (not yet decided), so each image shows only
its own change.

## 1. Who and what

While the owner talks, he wants to see that it is hearing him correctly, without the text landing in the document. At a
glance: *words are coming* · *which part is settled and which may still change* · *the take is still recording*. At release:
*the real transcription is running now* (the preview may differ from what is pasted). Secondary: why there is no preview.

## 2. Changes (one image set each; recommended order 76-1 → 76-2 → 76-3)

| # | Change | Effort · impact |
|---|---|---|
| 76-1 | **Mac pill live preview** (A grow to 2 lines · B one line in today's pill · C caption bubble) + every state | M · high |
| 76-2 | **Mac Settings → Recording**: "Show words while speaking" switch (`PREVIEW`, on) | S · medium |
| 76-3 | **Console Dictation card**: master **Live preview** switch after Clean up (#71-7 switch, `dictation_preview`, on) | S · medium |

## 3. 76-1 Mac pill

### 3.1 Options

| | **A · grows upward to 2 lines (recommended)** | B · one line in today's 300 × 56 pt | C · caption bubble above the pill |
|---|---|---|---|
| Size | 300 × 94 pt while words exist (56 pt before the first words); grows **upward**, so the stop button and bars stay put | unchanged 300 × 56 pt | the pill unchanged + a 300 pt bubble (up to 3 lines) 8 pt above |
| Words shown | ~12–16 (two 13 pt lines), the tail kept with a leading "…" | ~6, line 1 scrolls; the timer and mode drop to line 2 | ~20 (three 14 pt lines) |
| Pros | enough context to catch a wrong word, one element, today's controls untouched | no size change at all | the most text |
| Cons | a taller pill while talking | 6 words is too little to judge; the scrolling line is tiring to read; timer smaller | a second floating element that can cover the text field you are dictating into; two shadows |

**Recommendation: A.** It shows a useful amount of text in one element that is still the pill the owner knows, keeps the
stop button and level bars exactly where they are, and grows away from the cursor area.

### 3.2 Rules (A)

- Text area: 2 lines × 13 pt (line height 17 pt), padding 6 pt, above today's row (bars · `00:12` · `Dictate · English` · stop).
  The **tail** is always visible; earlier lines scroll off the top with a leading "…".
- **Settled words** (`stable`) in the label colour; **still-changing words** (`tentative`) in the secondary colour
  (`T2`, ≥ 4.5:1 on the pill). Not colour alone: tentative words are always the last few and are replaced in place; VoiceOver
  reads only settled text, at most every 2 s.
- **RTL**: paragraph direction from the first strong character (`dictate/testdata/preview.json`); Arabic right-aligned, the tail
  on the left edge, "…" at the right. Arabic + English terms: natural bidi; hyphenated Latin terms use a non-breaking hyphen.
- **Before the first words** (and in Auto until the ~1.5 s language check, S2): today's 56 pt pill, no empty box.
- **Translate key** (S3): the words are what you say (source language); line 2 `Translate → English · on release`; blue bars.
- **Edit key** (S4): the words are the instruction; line 2 keeps #74's `Edit · “first words of the selection…”`; purple bars.
  The selection is never sent to the preview.
- **Busy** (worker held by Home Assistant / Live / a job for > 5 s): words dim (`T3`), line 2 `Dictate · preview paused`;
  bars keep moving (recording continues). Back to normal on the next successful push.
- **Unavailable / stopped** (cloud worker, Parakeet + Auto, model missing, error mid-take): today's pill; line 2 gains
  `· no preview` (only when the preview was on and failed; switched off = exactly today's pill, no note).
- **Release**: the words stay, **dimmed**, while the final pass runs (`Transcribing… 14.2 s of audio · large-v3-turbo`);
  then today's result pill (the final text, which may differ). Cancel / Esc: the pill closes as today.
- No preview words are ever pasted, copied, logged or stored.

### 3.3 States drawn (`p76-1-mac-preview-states-*`)

1 before the first words · 2 first words · 3 English settled vs changing · 4 Arabic RTL · 5 Arabic + English terms · 6 long take
(tail) · 7 translate (source) · 8 edit (instruction) · 9 paused (busy) · 10 unavailable · 11 released → transcribing (dimmed) ·
12 the result pill (unchanged).

## 4. 76-2 Mac Settings → Recording

A new last row in the Recording group (after Mic bubble): **Show words while speaking** · "Words appear in the pill as you
talk; the pasted text is still checked first." · switch, **on** (`PREVIEW=on` in dictate.conf, shared with Linux; published in
`dictate.json` as `preview.enabled`). When the console master switch is off: the switch is disabled (greyed) and the sub line
reads "Turned off in the console — System → Dictation → Live preview." No menu checkmark item (one place to change it; the
menu is already long after #74/#75) — see open question 3.

## 5. 76-3 Console Dictation card

Row **Live preview** after *Clean up*: #71-7 switch (`dictation_preview`, default on) · `.sub` one line · `How this works`
(ⓘ, tooltip / `aria-label`: "The words in the pill are a preview. When you stop, the whole take is transcribed again, cleaned
up and pasted exactly as before. The preview gives way to Home Assistant, Live and jobs, and is never stored.").

| State | Switch | Sub line |
|---|---|---|
| on (default) | On | words appear in the pill while you speak · Mac: on |
| off | Off | no device shows words while speaking · takes are unchanged |
| Mac switch off | On | … · Mac: off in Whisper Dictate → Settings → Recording |
| cloud default worker | On + amber `Not available` | the default worker is a cloud service — audio is only sent once, at release |
| older Mac app | On | … · Mac: this app version has no preview — update Whisper Dictate |

Saves on toggle (like *Keep dictation history*, #72-2). The Dictation page's "streamed" mark (plan §5 web option A) is not
proposed: `steps.preview` shows in the opened entry's Steps only (`Preview shown — first words 1.3 s · 14 runs`), plan option B.

## 6. Accessibility

Pill: the text area is a live region updated at most every 2 s with settled words only; tentative words are not announced.
Contrast: settled text 14:1, tentative `T2` ≥ 4.5:1 light and dark; dimmed (paused/released) `T3` is decorative (the state is in
line 2's words). Console switch per #71-7 (`role=switch`, labelled, `aria-describedby` the sub line); How this works is a
button with the full text as its label; 44 px on a phone.

## 7. Implementation checklist

1. Mac (S4): `PillContent` preview area (A), `PillModel.preview {stable, tentative, seq, state: none|live|paused|off|failed}`,
   height animation 56 → 94 pt upward (0.15 s, none with Reduce Motion), RTL rule from `preview.json`, release keeps the words
   dimmed; `Settings.swift` Recording row + disabled state from `dictate.json` `preview`; `PREVIEW` key round-trip;
   `PillContentTests` (fits 300 pt, two lines, RTL, tail, every state string); re-render with a `--render-p76` mode.
2. Web (S3): `api/types.ts` `Settings.dictation_preview`, `DictateInfo.preview`, `steps.preview`; `DictationCard.tsx` row +
   switch (saves on toggle, error inline); `lib/dictations.ts` long step "Preview shown — first words 1.3 s · 14 runs";
   tests: toggle sends `PUT /api/settings {dictation_preview}`, the five sub-line states, 390 px no overflow.
3. Linux (LAPTOP-B, later): the GTK pill text row + RTL vectors; `PREVIEW` key.

## 8. Re-running the captures

Same preview container as `p75-assistant.md` §10, then
`APP_URL=http://$IP:5174 THEME=light design/whisper-ui/tools/run.sh p76-review.cjs` (per theme) and
`APP_URL=http://$IP:5174 design/whisper-ui/tools/run.sh p76-mac.cjs` (sources in `review-out/p76/src/`: 55b-pill-*, 58b-pill-*,
58a-full-recording-* from `--render-ui` / `--render-p58`).
