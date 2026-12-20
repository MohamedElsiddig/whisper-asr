# #78 — P4 Speakers — spec + build checklist

Design only: no `web/`, `app/`, `worker/` or `dictate/` change; nothing built or committed. Plan: `docs/plans/P4-SPEAKERS-PLAN.md`
(owner answers 10 Nov, **all 12 recommendations**: speakers found automatically on uploads / recordings / links over 1 minute,
off for API, dictation and Home Assistant · opt-in voiceprints with a consent tick, per-recording fingerprints, **Forget all
voices** · calls: Others split into people, your side only with "several people around one mic" · echo lines hidden first ·
HA who-is-speaking in Recent first (D1), never security · People & voices placement = this review, all three drawn ·
Clear all history keeps voices). §6 lists the web surfaces; decision #52c reserved the **Speakers** tab.

Prototype `changes/78-speakers.js`, captures `review-out/p78/` (`tools/p78-review.cjs`, sample data `tools/p78-sample.cjs`,
helpers `tools/p78-probe.cjs`, `tools/p78-dom.cjs`). Base = the current web source (#71 layout d + #72–#77 built) in a
`VITE_MOCK=1` Vite in Docker (container `p78-mockvite`, host port 5178), read-only: every non-GET is aborted (History's
`POST /api/search` is answered from the sample, never forwarded), provider `/models` and `/test` stubbed. The two preview jobs
`conversation.m4a` (mono upload) and `call-…webm` (two-channel call) get **[sample]** lines: an invented community-garden
committee meeting (Sara, You, Speaker 3 → "Nadia") and an invented supplier call (Omar, Lina). Never real meeting content.
Every image: 2560×1440 and 390×844, 2×, light and dark; CURRENT left/top, NEW right/bottom; 0 px sideways overflow measured
(`review-out/p78/measure*.json`).

**Owner, 11 Nov: 78-1 = C (chat bubbles, You on the right)** — overrides the A recommendation below. Every image that shows
transcript lines (78-2, 78-3, 78-4, 78-5 CURRENT, 78-6, 78-7, 78-9, 78-13) is captured with C on **both** sides (CURRENT\*),
so only the named change differs. 78-12 is drawn on 78-11 B. 78-8, 78-10, 78-11, 78-14 and 78-15 show no transcript lines and
stay on today's base.

## 1. Who and what

The owner records meetings and calls (often Arabic or mixed) and reads them back later. At a glance he must see **who said
each line** and **how many people spoke**; when the app guesses wrong he must be able to **fix a name or a line in one or two
clicks**, and a name he gives must **stick in later recordings** if he wants it to. Voiceprints are biometric data, so
remembering a voice is always an explicit, consented act, local only and easy to undo. Secondary: talk time, match scores,
re-run with a speaker count, Home Assistant guesses.

## 2. Changes (one image set each, review order)

| # | Change | Effort · impact | Recommendation |
|---|---|---|---|
| 78-1 | Speaker labels + colours in the transcript | M · high | **decided: C** (owner, 11 Nov) |
| 78-2 | Name a speaker (popover / phone sheet) | M · high | as drawn |
| 78-3 | Remember this voice — consent notice | S · high | as drawn |
| 78-4 | Change the speaker of one line | S · medium | as drawn |
| 78-5 | Speakers tab | M · high | as drawn (after Transcript) |
| 78-6 | Status while finding speakers | S · medium | as drawn |
| 78-7 | Calls: Others split into people | S · high | **A** "Speaker 1/2" |
| 78-8 | "Several people at this mic" tick | S · medium | as drawn |
| 78-9 | Call echo lines hidden / shown | S · high | as drawn |
| 78-10 | Settings: Find speakers + Hide call echo | S · medium | as drawn |
| 78-11 | Where People & voices lives | S · high | **B** Dictionary tab, second tile |
| 78-12 | A person: voices, recognise, forget | M · high | as drawn |
| 78-13 | Names in Copy / Download / documents | S · medium | as drawn |
| 78-14 | History: who said it + person filter | S · low | as drawn |
| 78-15 | Home Assistant Recent: Speaker (a guess) | S · low | as drawn |

## 3. Transcript page

### 78-1 Labels — **decided C** (owner, 11 Nov)
**Built as C (bubbles):** each speaker turn is a bubble group in the speaker's tint (soft fill + border from the palette), the
name label at the top of the group (a button: rename), one bubble per line with its own timestamp chip (top right, seeks),
consecutive lines of one speaker joined (2 px gap, inner corners 4 px), 12 px between groups. You on the right (primary
tint), everyone else on the left; max width min(72 %, 760 px) desktop, 92 % on the phone (You still right-aligned). Before
speakers are found (or on jobs without speakers) the lines are one neutral group on the left with no name, so the layout does
not jump when names arrive. Calls as today: You right / Others left in neutral `--faint` text (52e contrast). Editing (#39):
the line pencil stays in the bubble on hover/focus. The options drawn for the review:
- **A** — the shipped `SpeakerChip` grows to N speakers. A name chip at the first line of each turn; the person's next lines
  show a 3 px bar in the chip's colour (a button, aria-label "Speaker: Sara — change for this line"). 8 px extra space before
  a new turn. Desktop grid `62px 104px 1fr 26px`; phone: chip in row 1 beside the time, continuation lines keep their text on
  row 1 next to the bar (no extra row).
- **B** — a name column (plain coloured text, no pill) only at turn starts. Calmer, but the name is less obviously clickable.
- **C** — chat bubbles, You on the right (the shared P4/P9 option). Best for 2-person calls, poor for 4+ people and long
  meetings; keep it for P9's optional layout.
- (Designer's earlier recommendation was A; the owner chose C.)
- **Palette (8 slots, ordinal = slot; "You" keeps primary blue):** violet `#6d28d9/#f3effe`, teal `#0f6b63/#e3f4f1`,
  amber `#8a4b08/#fbf0dc`, magenta `#a2195e/#fcebf3`, green `#17663a/#e6f4ea`, sky `#0b5f86/#e2f1f8`, orange
  `#a3400c/#fdeee4`, olive `#56620f/#eff3dc`; dark: `#c4b5fd/#241c3f`, `#5eead4/#0c2724`, `#fcd34d/#2b2210`,
  `#f9a8d4/#331828`, `#86efac/#102617`, `#7dd3fc/#0b2431`, `#fdba74/#2f1b0c`, `#d9f99d/#1d2510` (borders in
  `changes/78-speakers.js`). Text on chip: light 5.6–6.5:1, dark 8.7–13.6:1; You 4.68 / 6.57 (today's). The name is always
  written, so colour is never the only signal. Slot 9+ wraps.
- Full text view: the chip leads each paragraph (today's rule: a paragraph starts at a speaker change).

### 78-2 Name a speaker
Click/Enter on the name label at the top of a bubble group → popover anchored under it (phone: bottom sheet with scrim, 44 px rows):
header chip + "6 lines · 1:21 talk" + ✕ · **Name** field (autofocus) with a list: `+ New person "Nadia"` first, then
"or pick someone" (people from 78-12, neutral initials, "voice remembered" / "no voice yet") · `This is me` · `Remember this
voice` + "Name Nadia automatically in new recordings. Stays on this computer." · "Renames all 6 lines of Speaker 3 in this
recording." · footer `Merge with…` link · Cancel · **Save** (the one primary). Enter saves, Esc closes. The rename shows on
every line at once. Picking an existing person sets `person_id`; a typed new name creates a person **without** a voice
(open question 3). `Remember this voice` is disabled with the reason when the speaker has < 30 s or no fingerprint.

### 78-3 Remember this voice — consent
Save with the tick → modal (`li-dlg` pattern): "Remember Nadia's voice?" · one sentence on what a voiceprint is · three ✓
lines (stays on this computer, never exported / API / HA unless switched on · see and delete on the People page · a guess,
never a lock) · boxed tick **"Nadia agreed to have her voice remembered"** (required, sets `consent_at`) · Cancel ·
**Remember voice** (disabled until ticked). States: later people get the short form (tick still required); "This is me"
needs no tick; too little speech (< 30 s) explains and offers the sample route; done → toast "Nadia's voice remembered.
Also found in 2 older recordings · Review" (uses stored per-recording fingerprints).

### 78-4 Change one line's speaker
Hovering or focusing a bubble shows a small ▾ button (22 × 20, top right next to the timestamp; always visible on touch); it
opens a menu "This line · 01:24":
radio list of the recording's speakers (chips) · New speaker · divider · `Rename Speaker 3… (all 6 lines)` (→ 78-2).
A moved line gets a quiet `MOVED` tag (like `hidden · …`), kept on re-run (`speaker_manual`). Keyboard: Tab to the chip,
Enter, arrows, Enter.

### 78-5 Speakers tab
Tab order `Transcript · Speakers 3 · Compare models · Clean up · Summary` (count chip = speakers found; #52c: the tab appears
only when the phase ships). Panel (max 1 400 px): header "3 speakers · found automatically · 2 min ago · 2 recognised" +
`Re-run speakers ▾` (secondary). Table: Speaker (chip + "Recognised · 86% match" / "This is you" / "Named by you" / "Not
named yet") · Talk time (bar in the speaker colour + `2:02 · 41%`) · Lines · Voice (`✓ Remembered` or `Remember voice`
button → 78-3) · Play (a sample of that voice) · Rename (→ 78-2) · ⋯ (Merge into…, Show their lines, This is me, Forget this
voice). Footer: "Wrong split? ⋯ → Merge into…, or re-run with the number of people · How this works". Phone: each row a
card, 40 px buttons, header button full width.
States: running (skeleton rows, "about 1 min left · the transcript is ready to use"), Re-run popover (How many people spoke?
Auto · 2 · 3 · 4 · 5 · 6+; "Names you gave are kept. Lines you moved by hand stay"; calls add the 78-8 tick), failed (red
strip + Try again), audio deleted (strip; Play disabled; rename/merge still work), under 1 minute (empty state + `Find
speakers` primary), one voice found.

### 78-6 Status while finding speakers
The job is ✓ Done at once. Under the toolbar a neutral strip `◌ Finding speakers… · about 1 min · names appear on the lines
when it's done` (`role=status`), and a dot on the Speakers tab (the Clean up dot pattern, a11y "Speakers, running").
Queued: "Waiting to find speakers · after 1 other recording". Done: strip gone, the neutral group splits into named bubbles via the `job` SSE event, tab
gets its count. Failed: red strip "Couldn't find speakers — <reason>. The transcript is fine." + Try again. Skipped (< 1 min,
API, dictation, HA): no strip, no tab until `Find speakers` is used from… the Speakers tab is hidden, so the action lives in
the toolbar's ⋯ / Re-run menu (open question 6).

### 78-7 Calls
Drawn on C: "You" stays the L channel (right, primary tint). R ("Others") is split: **A** `Speaker 1 · Speaker 2` (same words as uploads; once
named it doesn't matter) or **B** `Others 1 · Others 2` (says which side). Drawn in today's per-line chip style so only the
names and tints change.

### 78-8 Several people at this mic
Transcribe → Options → under `Source: Mic + call audio` a sub-row **Your side** `☐ Several people at this mic` + hint "Tick
when others in your room are on the call too — your side is split into people as well". Only shown for Mic + call audio.
After the call the same tick is in the Speakers tab's Re-run popover. (Capture note: the headless browser can't share call
audio, so Source is drawn pressed as Chrome shows it.)

### 78-9 Call echo
Echo lines (`filter_reason = "echo"`) leave the transcript like other hidden lines. One dashed note at the top of the list
(the `nomic` pattern): "**3 lines hidden as call echo** — your mic picked up the call from your speakers. Headphones avoid
it. · Show them"; the toolbar shows `Hidden lines: 3 (show)`. Shown: dimmed with the tag `hidden · echo` (title "the call's
sound reached your mic through the speakers"). Switch off (78-10): the note says echo isn't hidden and where to turn it on.

### 78-10 Settings
Transcription defaults (Storage & access, #71-8) gains two #71-7 switch rows: **Find speakers** On — "uploads, recordings
and links over 1 minute · not the API, dictation or Home Assistant"; **Hide call echo** On — "on calls, hide lines your mic
picked up from the speakers · each call can show them again". The tile summary adds "· speakers on". Same Save as the card.

## 4. People & voices

### 78-11 Placement — **decided C** (owner, 11 Nov: its own "People" page in the sidebar)
- **A** — a fifth tile in System → Storage & access (next to Retention and Clear all history: the privacy home).
- **B (recommended)** — a second tile in System → Dictionary, next to the words: people's names are words Whisper should
  spell (open question 4: offer a person's name to the Dictionary), it is a low-traffic list, the tab has one section today,
  and #52's open question 3 already pointed here.
- **C** — its own sidebar page `People` (+ a 6th phone tab, which crowds the 5-tab phone bar).
- Tile: `People & voices` · `● 3 recognised` · "4 people · 4 voices". Section: header + **Add person** (primary); a row per
  person: initial (neutral; "You" in primary), name + `me` tag, "2 voices · 2:07 · in 14 recordings", switches
  **Recordings** / **Home Assistant** (recognise / recognise_ha; without a voice: "Remember a voice to recognise Lina"),
  `Details ▾` (#71-5 pattern). Danger row **Forget all voices** (the Clear all history pattern) with counts. Footer: "Voices
  stay on this computer — never exported, never sent to a text model or the API. A speaker name is a guess and never unlocks
  anything. How this works".

### 78-12 A person (on the People page)
Drawn on the People page (78-11 C): sidebar `Transcribe · History · Notes · Dictation · People | System · API`, page title
"People / who the app can name", the People & voices card as the page body (max width as other pages).

### 78-12T Navigation with Notes and People
Sidebar gets People after Dictation (two-heads icon). Phone: the existing `.mtabs` row (already `overflow-x: auto`) holds 7
tabs in one row and scrolls sideways; a 14 px fade on the left and 28 px on the right shows there is more; on navigation the
open tab is scrolled into view (centred); 40 px tab height kept. No "More" menu, no second row.
Details open inside the row: **Voices** list (source recording or "Voice sample · recorded here", date, length, Play,
Remove) · `Record a voice sample…` · `Find in past recordings` · `Rename` · `Delete person…` (danger, right) · "Sara agreed
on 4 Nov · voices stay on this computer". States: record dialog (text to read aloud, timer + meter, required agreed tick,
Save voice enabled after 30 s); find result strip "Found Sara in 2 more recordings — named there now · Review"; Forget all
voices confirm (`confirm` alertdialog, counts, dangerfill button); after forgetting (no voices, switches replaced by the
hint, danger button disabled, green strip); empty ("No people yet …").

## 5. Elsewhere

- **78-13 Exports** — Copy menu: `Copy text` ("names at each change") · `Copy with timestamps and speakers` (now on uploads
  too); txt `[00:00] Sara: …`, srt/vtt `[Speaker 3] …`, json `speaker` + `speaker_name`; documents attribute action items to
  names. Names are resolved at the moment of copy/download/generate. No vectors anywhere.
- **78-14 History** — each search snippet starts with the speaker chip; a filter select `Anyone · You · Sara · … · Speaker
  not named` after statuses.
- **78-15 Home Assistant** — Last requests (STT) gains `Speaker (a guess)`: chip + match % / "not sure" / "–", and one hint
  line "a guess from the voices you allowed for Home Assistant … never used to unlock anything; Home Assistant doesn't
  receive it". Only people with the Home Assistant switch on are matched.

## 6. Accessibility
Chips and bars are buttons with "Speaker: <name> — rename or change"; popover = `role=dialog` with focus trap and return to
the chip; line menu = `menu` with `menuitemradio`; consent modal `aria-modal`, the primary disabled until the tick (the tick's
label says why). Name always written (colour never alone). Targets ≥ 32 px desktop / 40–44 px phone (sheet rows 44 px).
Status strips `role=status`, failures `role=alert`. Arabic lines stay RTL; chips are `dir=ltr` like today.

## 7. Implementation checklist (frontend + backend notes)
1. Speaker model `{key, name, slot, me}`; palette tokens `--s1…--s8` (+ soft, border) in `styles.css` light/dark.
2. `Transcript.tsx` (**C, decided**): bubble list — group by `speaker_key` turn, name button on the first bubble, per-line
   timestamp chip (seek), line ▾ button, You right; neutral single group when no speakers; Windowed keeps working (estimate
   ~70 px per bubble); the #39 editor opens inside the bubble. Full text: a name label per paragraph by key.
3. `SpeakerPopover` (desktop popover / phone sheet) — name combobox, people list, This is me, Remember, Merge; PATCH
   `/api/jobs/{id}/speakers/{key}`; Remember → `ConsentDialog` → POST `/api/people/{id}/voiceprints`.
4. Line menu → PATCH `/api/jobs/{id}/segments/{idx}/speaker`; `moved` tag from `speaker_manual`.
5. `Job.tsx`: `speakers` tab (after transcript, count, dot while running) + `SpeakersPanel` with states; Re-run popover →
   POST `/speakers/run` with `{num}` / `min,max`; `one_mic` for calls.
6. JobCard: status strip from `job.speakers.status`; SSE `job` refetch replaces chips.
7. NewTranscription Options: `Your side` row when Source = call; sends `several_on_mic` (new contract field, open question 7).
8. Echo: `hiddenReason("echo")` = "echo", title text; the list note; count in `Hidden lines`.
9. `TranscriptionDefaultsCard`: `speakers_auto`, `echo_filter` rows.
10. People & voices section + tile (placement per decision), `Details ▾` rows, record-sample dialog, Forget all (POST
    `/api/voices/forget` with counts), SSE `people` topic.
11. ExportBar labels; backend `_who()` names; documents prompt rule.
12. History: `speaker_name` on `SearchHit` (additive) + person filter param.
13. HomeAssistant Recent: `speaker {name, score} | {unsure} | null` on `WyRecentStt` (additive).
14. Tests: palette contrast (vitest), chip/bar a11y names, popover keyboard, consent required, phone 390 no overflow, both
    themes; Playwright screenshots 2560/390 light/dark before the owner tests.

## 8. Open questions
1. ~~78-1~~ answered: C (owner, 11 Nov). 2. 78-7: "Speaker 1" or "Others 1"? 3. A typed new name: create a person in People (no voice) so it is
   offered next time (proposed), or keep it as a label for this recording only? 4. 78-11: A, B or C — and with B, offer a
   person's name to the Dictionary when they are added (proposed: a one-click "Add to Dictionary" chip, not automatic)?
5. Speakers tab after Transcript (proposed) or at the end before Summary? 6. Skipped recordings (< 1 min): `Find speakers`
   in the Re-run ▾ menu on the job header (proposed) or always show the Speakers tab with its empty state? 7. "Several
   people at this mic" — per recording only (proposed) or also a remembered default? 8. Show the match % to the owner
   (proposed, as "86% match") or only "Recognised"?

## 9. Re-running the captures
```sh
docker run -d --name p78-mockvite -p 127.0.0.1:5178:5174 -v "$PWD/web:/web:ro" -v p78-web-nm:/web/node_modules -w /web node:22.23.4 \
  sh -c "cp -r /web /tmp/w; cd /tmp/w && rm -rf node_modules && npm ci --no-audit --no-fund && VITE_MOCK=1 npx vite --host 0.0.0.0 --port 5174 --strictPort"
IP=$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' p78-mockvite)
APP_URL=http://$IP:5174 design/whisper-ui/tools/run.sh p78-review.cjs            # ONLY=1,2 · THEME=light · 2nd arg desktop|phone
docker rm -f p78-mockvite && docker volume rm p78-web-nm
```
