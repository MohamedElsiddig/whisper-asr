# #82 — Resume a recording into the same note (A61, P9 stage S8) — spec + build checklist

Owner, 13 Nov (P9 build Q3): A61 is **in** the P9 build, but was never drawn in #79. Design only: no `web/`, `app/` or
`dictate/` change; nothing built or committed. Sources: `docs/plans/P9-NOTES-PLAN.md` §3.1 (`note_sources` link table with
`position`, "v1: one; A61: several"), §3.3 ("several jobs = one transcript with `--- recording 2 (<date>) ---` separators,
job id kept for citations"), stage S8; `docs/plans/P9-BUILD-PLAN.md`; decisions #79 (79-1M, 79-2 A, 79-3 A, 79-4, 79-8 A, 79-10,
79-16 approved 11 Nov).

Prototype `changes/82-resume.js` (injected after `changes/79-notes.js`), captures `review-out/p82/` (`tools/p82-review.cjs`),
mockup `mockups/p82-resume-recording.html` (self-contained DOM snapshots of every NEW view and state; Dark and Phone 390 px
toggles). **P9 is not built**, so CURRENT is the **approved #79 note page** drawn by `79-notes.js` on the VITE_MOCK preview
of today's web source (78-1 C bubbles), 2560×1440 and 390×844, 2×, light and dark. **Every note, part, name (Sara, Omar,
Lina, Speaker 3), time, file name and text is [sample].**

## 1. Who and what

The owner records a meeting, stops (break, lunch, a call drops, day 2 of a workshop) and later wants to **carry on in the
same note**: one set of his own notes, one AI summary, one chat, one export — not two notes to merge by hand. At a glance on
the note: **how many parts, when each was recorded, which one I'm looking at**, and **whether the summary covers all of
them**.

**Smallest set that makes the story work:** start from the note (82-1) → the existing Transcribe page records/uploads into it
(82-2) → the note shows its parts (82-3) → the summary covers all parts (82-4) → removing/deleting a part is safe (82-5).
The rest (82-6 … 82-9) are one-line follow-ons of the same data.

**Left out (say no unless the owner asks):**
- **Mac / Linux mini app** — dictations never create notes (79 rule) and the mini app's call recording arrives in P5; its
  "Add Last Dictation to Notes" (79-13) already appends *text* to the Inbox note. P5 can reuse 82-2's `note_id` field.
- **A note picker on Transcribe** ("pick any note to record into") — starting from the note covers it; one entry point.
- **Merging speakers across parts** (Speaker 1 in part 1 = Speaker 2 in part 2) — P4 finds speakers per recording;
  remembered voices (People) already name the same person in every part (82-7).
- **Reordering parts, one player across parts, per-part summaries, a part cap** (the summary's existing 413 `too_long`
  covers very long notes).

## 2. Changes (independent; one image set each)

| # | Change | Effort · impact | Recommendation |
|---|---|---|---|
| 82-1 | **Record more** on the note bar (`● Record more`, left of Share; also in ⋯) → opens Transcribe set to this note | S · high | yes |
| 82-2 | **Transcribe knows the target**: above Record / Upload / From a link, a chip "▤ Goes into note **Thursday standup** as part 2 · the next recording, upload or link only · ✕ Don't add" | S · high | yes |
| 82-3 | **A note with several parts (pick one).** **A** · a **Parts** row under the note bar: `PARTS 2 · 24:16 [1 11 Nov 04:15 18:04 ⋯] [2 11 Nov 09:30 06:12 ⋯]`; the selected part is the page's recording (header, KPI, player, Transcript, Compare, Clean up unchanged); Your notes / AI Summary / chat are the note's · **B** · one long Transcript with `— Part 2 · 11 Nov 09:30 · 06:12 —` dividers and one player over 24:16 | A: M · high · B: L | **A** |
| 82-4 | **One AI summary for the whole note**: meta "from your notes, 3 marks and 2 parts (24 min)"; time links name the part (`P1 00:09`, `P2 00:15`) and open that part at that time; adding/removing a part → **Out of date** with the reason + Regenerate (never automatic, as 79-4); chat cites (79-16) and search hits (79-9) use the same `P2 00:15` form | S · high | yes |
| 82-5 | **Part ⋯ menu + edge states**: Open part · Show in History · **Remove from this note…** (recording stays in History without a note; confirm) · Delete recording… (the existing delete confirm). States: recording · transcribing % · audio deleted (retention) · a part's recording deleted (the others renumber, a quiet line says so) · last part gone → the approved 79-2 "recording deleted" note | S · medium | yes |
| 82-6 | **Notes list, preview and History show parts**: row chip `♫ 24:16 · 2 parts`, preview `2 parts · 24:16 · Sara, You, Omar, Speaker 3`, History link `▤ Note · Thursday standup · part 1 of 2` | S · medium | yes |
| 82-7 | **Speakers across parts**: each part finds its own speakers (P4, per recording); remembered voices are named in every part; on a part ≥ 2 one info line "Speakers are found in each part on its own. Sara was named from her remembered voice; Speaker 3 is new in this part — name it here." Summary / chat show unnamed speakers as "Speaker 3 (part 2)" | S · medium | yes |
| 82-8 | **Consent when continuing**: no new dialog (79-8 stays once ever, call audio + Live); while 82-2's chip is set, the 79-8 line reads "Recording others again? Tell everyone, including anyone who joined since." (AR: «تسجّل آخرين مجددًا؟ أخبر الجميع، ومنهم من انضم بعد ذلك.») | S · medium | yes |
| 82-9 | **Your notes: marks per part** — "Marks from the recordings" grouped `Part 1 · 11 Nov 04:15` / `Part 2 · 11 Nov 09:30`, links `P1 00:16` | S · low | yes |

Recommended review order: **82-3 → 82-1 → 82-2 → 82-4 → 82-5 → 82-8 → 82-6 → 82-7 → 82-9** (the layout decides
everything; then how a part is started; then the summary — the main value; then safety and consent).

### 82-3 A vs B

| | **A · parts row** | B · one merged transcript |
|---|---|---|
| Re-run as Arabic, Compare models, Clean up, Download | per part, unchanged (they are per recording) | unclear which recording they act on — need per-part rework |
| Player | the part's own, unchanged | a new player across files |
| KPI cards | the selected part's | need a combined version |
| Reading the whole meeting | switch part (2 clicks) or the export / summary | scroll once |
| Build | a row + `?part=` (the part = `#/job/{id}`) | new transcript + player code |

**A**, because every per-recording tool keeps working untouched; the summary, chat and export already read all parts.

## 3. Anatomy and states

- **Note bar (82-1):** `← Notes · NOTE · Meetings ▾ · Thursday standup · pin … [● Record more] [Share] [⋯]`. "Record more"
  is a secondary button (`.btn sm`) with the red record dot; Share stays as is; one primary per view is unchanged (none in
  the bar). Shown on every note, including a note without audio (its first recording becomes part 1). Phone: the bar wraps
  as today; the label stays.
- **Transcribe (82-2):** chip inside the drop zone, above the buttons, `role=status`; it applies to the **next** job started
  from this page (Record, Upload file, From a link), then clears; ✕ Don't add clears it. URL `#/transcribe?note=<note-id>`
  so a reload keeps it. If the note was deleted meanwhile, the job is made as usual (normal auto-note) and a toast says
  "The note was deleted — this recording got its own note."
- **Parts row (82-3 A):** under the note bar, only when the note has **2 or more** parts (one part = today's page, no row).
  Label `PARTS`, total `2 · 24:16`, one button per part: number badge, date-time, length (mono), ⋯. Selected =
  `aria-current`, primary outline. Order = `note_sources.position` (time added). Phone: the row scrolls sideways (as the
  tab bar), the `PARTS` label hides. States: **recording** (`● Recording · 04:12`, red outline), **transcribing**
  (`Transcribing 40%` blue chip), **audio deleted** (grey chip; transcript, summary links still work, Play is off as on any
  job without audio).
- **Summary (82-4):** single-part notes keep plain `00:09` links (no change). Links are built from the stored `job_id`, so
  numbers follow the current order; a link to a part that is gone shows the grey chip "part removed" (not a link).
- **Remove from this note (82-5):** `role=alertdialog`: "Remove part 1 from this note? The recording standup.m4a
  stays in History, without a note. Your notes stay here; the AI summary is marked out of date." Cancel · **Remove from
  note**. The removed recording does not get a new note (it shows 79-10 "Not in Notes yet · Add to notes").
- **Retention / deletes (82-5):** transcript retention or a History delete removes the part (cascade); the others renumber
  and the row says "a part was deleted 12 Nov". When no part is left, the note follows the approved rule (kept with
  "Recording deleted" if it has your text, removed if it was an untouched auto note). Audio retention changes nothing but
  the chip.
- **Languages:** a note's summary language is the first part's (`notes.lang`); a later Arabic part in an English note is
  still summarised (the 79-4 English/recording-language switch applies to the note).

## 4. Accessibility

Parts row is `role=group aria-label="Parts of this note"`; each part is a button named "Part 2, 11 Nov 09:30, 06:12" with
`aria-current` on the open one, arrow keys move between parts; the ⋯ button is named "Part 2 actions" and opens a `menu`;
`P2 00:15` links are named "Play part 2 from 00:15"; recording/transcribing states carry words, not only colour; the 82-2
chip is `role=status` and its ✕ is a real button "Don't add to this note"; 32 px targets desktop, 44 px on phone (parts
buttons grow to 44 px there). Contrast reuses the #79 tokens (primary-soft, amber, red outlines ≥ 3:1, text ≥ 4.5:1).

## 5. Build checklist (backend-dev + frontend-dev; after the owner's decisions)

**Backend (`notes.py`, `notes_api.py`, `api.py` job create, `notes_ai.py`):**
1. `POST /api/jobs` (upload, record, link) accept an optional `note_id` (Live creates no job: its final upload carries it); on create, insert `note_sources(note_id,
   job_id, position = max+1)` in the same transaction; 404 `note_not_found` / 409 `note_in_trash` → the client falls back to
   a normal job (toast). The auto-create hook already skips jobs that have a `note_sources` row.
2. `DELETE /api/notes/{id}/jobs/{job_id}` (plan S8) = Remove from note; marks the summary stale (`input_hash` changes).
3. `Note.jobs[]` ordered by `position` (already in the type); `NoteListItem` total length = sum of `audio_sec`.
4. Summary/chat input: one transcript with `--- part 2 (<date>) ---` separators (plan §3.3); speaker prefix for unnamed
   speakers in parts ≥ 2: `Speaker 3 (part 2)`; citations keep `job_id` (already in the schema).
5. Tests: attach on create (record, upload, link), position order, 404/409 fallbacks, remove keeps the job with no note,
   job delete / retention cascade renumbers, last part gone → existing trigger, summary stale after attach/detach, cites per
   part, `--- part n ---` separators, Arabic part in an English note.

**Frontend:**
1. `NoteBar.tsx`: Record more → `#/transcribe?note=<id>`.
2. `NewTranscription.tsx`: read `note` from the route, fetch the title, chip + ✕, send `note_id` with the next job only;
   82-8 line text while set (EN/AR).
3. New `components/NoteParts.tsx` (≥ 2 parts) under the note bar; part = `#/job/{id}?tab=…` keeping the tab; ⋯ menu;
   states; phone scroll; the `notes` live topic refreshes it.
4. `NoteSummary.tsx` / `NoteChat.tsx` / Notes search: time link label `P{n} MM:SS` when the note has ≥ 2 parts, target
   `#/job/{job_id}?t=`; "part removed" chip when the job is gone.
5. `Notes.tsx` row + preview chip, `History.tsx` link suffix "part n of m"; `NoteEditor.tsx` marks grouped per part.
6. Export (79-7): the transcript section gets a `Part n · date` heading per part (no image; same order).
7. Tests: parts row only at ≥ 2, current part, phone 390 px no overflow, chip set/cleared after one job, Don't add, 82-8
   line text, P-labels, removed-part chip, remove confirm wording, Arabic RTL.

## 6. Re-running the captures

```sh
docker run -d --name p82-mockvite -p 127.0.0.1:5182:5174 -v "$PWD/web:/web:ro" -w /web node:22.23.4 \
  sh -c "cp -r /web /tmp/w; cd /tmp/w && rm -rf node_modules && npm ci --no-audit --no-fund && VITE_MOCK=1 npx vite --host 0.0.0.0 --port 5174 --strictPort"
IP=$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' p82-mockvite)
APP_URL=http://$IP:5174 design/whisper-ui/tools/run.sh p82-review.cjs html=1      # args: only=3,4 theme=light vp=desktop nostates=1
docker rm -f p82-mockvite
```

## 7. Open questions

1. 82-3: **A** (parts row, recommended) or B (one merged transcript)?
2. 82-2: should the next **upload / link** also go into the note (proposed), or only **Record**?
3. 82-5: a part removed from a note — recording stays **without a note** (proposed) or gets its **own new note**?
4. Summary language for mixed-language notes = **the first part's** (proposed) — OK?
5. Mini app / Mac "record into a note": **left out of P9** (P5 brings the mini app's call recording) — OK?
