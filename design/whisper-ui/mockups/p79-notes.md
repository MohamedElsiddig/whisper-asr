# #79 — Notes & Collaboration (P9) — spec + build checklist

Design only: no `web/`, `app/` or `dictate/` change; nothing built or committed. Plan: `docs/P9-NOTES-PLAN.md` (owner, 10 Nov:
**"agreed on all"** — 1 auto note per finished console recording (Settings switch, no backfill) · 2 notes without audio · 3 note
page = the transcript page + two tabs, designer shows both · 4 last 20 versions · 5 the cloud note is enough · 6 summary in the
recording's language + English switch · 7 notes survive recording deletion · 8 Share = export HTML/PDF/Markdown · 9 email Copy /
mail app / Gmail link · 10 word search now · 11 one Inbox note from the Mac · 12 templates/connectors later · 13 resume later ·
14 consent notice wording approved here).

Prototype `changes/79-notes.js` (console 79-1..79-12), captures `review-out/p79/` (`tools/p79-review.cjs` console,
`tools/p79-mac.cjs` Mac, `tools/p79-probe.cjs` base probe). Console base = the current web source (#71 d + #72–#77 built) in
a `VITE_MOCK=1` Vite in Docker (own container `p79-mockvite`, host port 5179, reset to `scenario=done`), read-only (non-GET
aborted, provider `/models` and `/test` stubbed); 2560×1440 + 390×844, 2×, light + dark. The mock's `standup-thursday.m4a`
is served as a console recording (`source: record`) so it can carry a note. Mac CURRENT = the installed app's renders
(`--render-p75`: 75b menu, pill 10) in `review-out/p79/src/`, plus a facsimile of `StatusMenu.swift`'s idle items (macOS draws
the real NSMenu; it can't be captured offscreen). **Every note, folder, name (Sara, Omar, Lina, Karim, Nour Studio), note text,
summary, question, answer, email and Arabic text is [sample]** — invented, no meeting content.

Owner updates (11 Nov, during the review): **78-1 = C** (chat bubbles, You on the right) — every #79 image that shows
transcript lines (79-1Mb, 79-2, 79-3, 79-7) is captured with the bubbles on **both** sides (the standup gets [sample]
speakers Sara · You · Omar, drawn by `changes/78-speakers.js` `labelsC`); **79-1 = A, then "a mix of A and B" → 79-1M**
(below); 79-9 is drawn on 79-1M. 80-10 (Meeting box) is not shown: no #79 image uses a calendar meeting job.

Layering: 79-1, 79-2, 79-4, 79-8, 79-10, 79-11, 79-12 are drawn on today's base. A new tab or panel can't exist without a
place to live, so 79-3, 79-5, 79-6, 79-7 are drawn on **79-2 A (recommended)** on both sides (labelled BASE), and 79-9 on
**79-1 B**. 79-4 is drawn in **today's Summary tab**, so it shows only the summary (the panel is the same under 79-2 A or B).

## 1. Who and what

The owner records meetings and calls, uploads talks, and dictates on the Mac. At a glance on a note he must see: **what was
decided and what's next (with who and when it was said)**, **his own notes**, and **is the summary current**. Secondary: model,
versions, export, Q&A history. On the Notes page: **which notes exist, where, and which are new / out of date**.

## 2. Changes (one image set each)

| # | Change | Where | Options (rec.) | Effort · impact |
|---|---|---|---|---|
| 79-1 | **Notes sidebar item + workspace** (folders, list, pinned, Trash, empty) | new `#/notes` | A three panes · **B folders + list** · C list + folder chips | M · high |
| 79-2 | **Note page** | `#/job/{id}` (A) / `#/note/{id}` (B) | **A transcript page + note bar + `Your notes`, `AI Summary` tabs** · B its own page | M · high |
| 79-3 | **Your notes editor** + autosave, conflict, versions (20) | note page | **A light rich editor** (Markdown underneath) · B Markdown + Write/Preview | M · high |
| 79-4 | **AI Summary panel** (5 sections, [MM:SS], meta, stale, failed-kept, flags, cloud, language switch, no model) | Summary tab | — | M · high |
| 79-5 | **Ask your note** (citations, "Not in this note", history) | AI Summary tab | **A column beside the summary** · B drawer from the note bar | M · medium |
| 79-6 | **Follow-up email draft** | AI Summary header | **A dialog** · B panel above the summary | S · medium |
| 79-7 | **Share → Export** (PDF/HTML/Markdown, parts, copy to Downloads) | note bar | — | S · medium |
| 79-8 | **Consent notice** (wording EN + AR for approval), the line after it, reset | Transcribe → Record | **A one-time dialog** · B note in the Record ▾ menu | S · high |
| 79-9 | **Notes search** (words in your text + what was said, grouped per note) | Notes page | — | S · medium |
| 79-10 | **History ↔ Notes**: "Note · title" link under the file name; no-note recordings get *Add to notes* | History, note page | — | S · medium |
| 79-11 | **Clear all history**: "Also delete notes" tick box (unticked) | System → Storage & access → Retention | — | S · medium |
| 79-12 | **Notes tile**: *Note for each recording* switch (on), Trash 30 days | System → Storage & access | — | S · medium |
| 79-13 | **Mac: send a dictation to Notes** | Mac menu | **A "Add Last Dictation to Notes"** · B ⌥ alternates in Recent Dictations | S · medium |
| 79-14 | **Mac: Open Notes** | Mac menu | — | S · low |
| 79-15 | **Mac: assistant "add to my notes"** answer card states | Mac answer card (#75-4 A) | — | S · medium |

Recommended review order: **79-2 → 79-1 → 79-4 → 79-3 → 79-5 → 79-8 → 79-10 → 79-12 → 79-6 → 79-7 → 79-9 → 79-11 → 79-13
→ 79-15 → 79-14** (where a note lives decides everything else; then the summary — the main value; then the consent wording,
which the owner must approve; then the edges).

## 3. Console

### 79-1 Notes workspace (B recommended)

Sidebar: `Transcribe · History · Notes · Dictation` + Settings `System · API` (#52a reserved Notes in the first group).
Phone tabs become six and the strip scrolls in one row (52c rule; `.mtabs` already `overflow-x: auto`); no page overflow
(measured 0 px). Top bar `Notes / all notes`.

| | A · three panes | **B · folders + list** | C · list + chips |
|---|---|---|---|
| Opens a note | preview pane, then *Open note* | the note page (one click) | the note page |
| Room per row at 2560 | ~520 px (cramped) | full width (title, preview, chips, date) | full width |
| Folder actions | in the column | in the column (⋯ on hover) | ⋯ next to the chips — hidden |
| Phone | stacks to B | folder picker + list | chips scroll |
| Duplication with the note page | the preview repeats it | none | none |

**Recommendation: B.** A note already has a full page (79-2), so a third pane is a second, smaller copy of it; B mirrors
History (list → page), keeps folders visible on desktop and becomes `All notes · 10 ▾` + list on a phone.

Anatomy (B): card `Notes · 10 notes · 4 folders` + **+ New note** (the one primary, top-right) · search row (79-9) · folder
column: `All notes 10` · FOLDERS `Personal 3 · Meetings 5 · Videos 1 · Clients 1` · `+ New folder` · `Trash 1` · list header
`All notes · pinned first, then newest` + sort select · rows: pin glyph + title (Arabic titles RTL), date (mono), one-line
preview, chips: folder (in *All notes* only) · duration (♫ 18:04, `· You + Others` for a two-channel call, `· audio deleted`)
or `Text only` · summary state (`Summary` green · `Out of date` amber · `Writing · part 3 of 12` blue · none) · source
(`From Whisper Dictate` teal for the Inbox, `From a link`).
States (sheet `p79-1S-states-*`): **empty** (`.sempty` "No notes yet — every recording you make, upload or import from a link
gets a note here…" + New note) · **folder ⋯** (Rename · Move up · Delete folder… → "Its 1 note moves to [Personal ▾]"; the
three seeded folders can be renamed, not deleted) · **Trash** ("deleted for good after 30 days", per row `Deleted for good in
22 days`, Restore, Delete forever…, header *Empty Trash…*) · **loading** (fixed-height skeleton rows, #71-11) · error = the
#71-11 red strip with Try again.

### 79-1M The owner's mix (after "do A", 11 Nov) — supersedes the A/B/C pick for the build once confirmed

- **Window ≥ 1600 px:** A — folders (220) · list (≤ 620) · read-only preview of the selected row (chips: folder, duration +
  speakers, summary state; title + date + file; AI summary purpose, next steps with owner chips and `[MM:SS]`, outcomes,
  your text; "Read-only preview · edit, ask and export on the note page"). **Open note** (primary, top-right of the preview)
  or a **double-click** on the row opens the full note page.
- **Below 1600 px (e.g. a 1280 px laptop window):** B — folders · list; one click opens the note page. No preview.
- **Phone:** list (folder picker above it) → the note page.
- **Note page** = 79-2 A, drawn on the approved 78-1 C chat-bubble transcript; the note bar starts with **← Notes** (phone:
  the arrow only, `aria-label="Back to Notes"`), which restores the folder, scroll position and selection; the page opens on
  the tab used last (default *Your notes*).
- Build: one `Notes.tsx` with a CSS breakpoint (`min-width: 1600px` shows the preview column); the selection lives in the URL
  (`#/notes?folder=meetings&sel=<note-id>`) so ← Notes and a reload restore it.

### 79-2 Note page (A recommended)

| | **A · transcript page + note bar + 2 tabs** | B · its own page |
|---|---|---|
| Places per recording | one (`#/job/{id}`) | two (note page + transcript page) |
| Compare / Clean up / player | same page, same tabs | a link away |
| Reuses | 52c hub, tab strip, KPI cards (owner: never removed) | new layout |
| Owner/architect recommendation | ✓ (Q3) | |

**Recommendation: A.** One place per recording; the disabled Summary tab becomes the real one; nothing moves for people who
come from History. Anatomy: a **note bar** at the top of the job card — `NOTE` micro-label · folder button `Meetings ▾`
(move) · the title (click to rename) · pin toggle · right: **Share** · ⋯ (Rename, Move to…, Pin, Delete note…) — then the
unchanged job header and the strip `Transcript · Your notes · AI Summary · Compare models · Clean up`. From Notes the page
opens on *Your notes* (`?tab=notes`) and the sidebar lights **Notes**, crumb `Notes / Meetings / Thursday standup`; from
History it opens on *Transcript* and lights History (as today). States: **no audio** — no job header, tabs `Your notes ·
AI Summary`, KPI cards kept; **recording deleted** — header "Recording deleted 4 Nov — your notes, the AI summary and
questions are kept", tabs `Your notes · AI Summary` (owner Q7).

### 79-3 Your notes editor (A recommended)

A · toolbar `H · B · I | • list · ☐ checklist · link` + right `● Saved 14:02` and **Versions · 12**; content width capped at
1 180 px; stored as Markdown (the plan's subset). Below the text, **Marks from the recording** (`[00:16] retention`) — the
live bookmarks, read-only, seek the player. B · monospace Markdown with `Write | Preview`. **Recommendation: A** — checklists
and headings without syntax; same storage. Autosave: 1 s after typing stops; a version is kept every 2 min of typing (max
20). States: Saving… · Saved hh:mm · **changed in another tab** (amber: *Show theirs* / **Keep mine**) · **couldn't save**
(red, text kept in the tab, retries every 5 s, Try again) · **Versions** side list (Now, Today 13:40, Yesterday 17:12 …
"last 20 kept"), a past version opens read-only with **Restore this version** · empty (hint "Write your notes — agenda,
decisions, to-dos. They feed the AI summary.").

### 79-4 AI Summary

Header: ✦ `AI summary` + meta (`sample-7b-instruct · local · 11 Nov 14:06 · from your notes, 2 marks and the 18 min
transcript`; cloud: chip `☁ cloud · OpenAI` + model) · right: **Copy ▾** (all / as Markdown), **Regenerate**. Sections in this
fixed order, each with a quiet *Copy*: **Purpose** (1–2 lines) · **Key subjects** · **Major outcomes / decisions** ·
**Immediate next steps** (checkbox look, owner chip only when the name is in the recording or the notes) · **Discussion**.
`[MM:SS]` = blue mono chips that seek the player (Transcript tab, `?t=`). Footer: "ⓘ AI summary — check it against the
transcript." + flags (`numbers not checked`, `1 owner removed — not named in the recording`). Column max 980 px (Ask sits to
the right in 79-5 A). States (sheet): **not written** (`.sempty`, **Write summary** = the one primary, model + time estimate)
· **writing** (part 2 of 4, bar, Cancel, "You can leave this page") · **out of date** (amber strip + Regenerate; never
automatic) · **failed, old kept** (red strip + Try again) · **flags** · **cloud** (meta chip; before the first run the
existing note "The transcript text leaves this machine" under the button — owner Q5: the note is enough) · **Arabic
recording** (RTL, Arabic headings, `Summary language [العربية | English]` — owner Q6) · **no text model** (button to System →
Text & documents).

### 79-5 Ask your note (A recommended)

A · a 420 px card beside the summary: `Ask your note — answers from this note only`, input + **Ask**, answers newest first:
the question (teal `Q`), the answer with superscript cites, then the cited lines (`1 Your notes · "…"`, `2 [00:03] "…"`),
meta `model · 5.8 s` + Copy; "Not in this note…" in italics; *Show 3 earlier questions* (50 kept). B · an **Ask** button in
the note bar opens a 440 px drawer on any tab. **Recommendation: A** — the summary and the questions are read together; no
overlay hiding the transcript; on a phone it stacks under the summary. States: empty (two example questions), answering,
no text model.

### 79-16 Chat with your notes (owner addition, 11 Nov)

- **a · note page:** the Ask card (79-5 A) becomes **Chat about this note**: header `Chats · 3 ▾` (saved threads: title,
  time, message count) + **+ New chat**; line "Answers come only from this note · the chat is saved with it"; messages as
  bubbles (yours right, blue-soft; answers left, with superscript cites and the cited lines below — `Your notes · "…"`,
  `[00:36] Sara: "…"`, `AI summary · Immediate next steps`); a follow-up answer says "follows on from the question above";
  composer `Ask a follow-up…` + **Send**. States: "I couldn't find that in this note — …" (italic), Answering…, saved chats
  open, cloud line "Cloud text model (OpenAI): your notes and transcripts leave this machine for each answer."
- **b · Notes page:** a **Chat** button next to + New note. Window ≥ 1600 px: the right pane switches `Preview | Chat`;
  narrower and phone: a side sheet. Scope select `All notes · 10 ▾` (or the selected folder, e.g. `Meetings · 5`) +
  **+ New chat**; answers cite **note title + [MM:SS] + quote** (Arabic notes RTL); meta "searched 10 notes". States:
  "I couldn't find that in your notes. I looked through All notes (10 notes), every folder — notes, summaries and
  transcripts.", folder scope, cloud line.
- Build: `NoteChat.tsx` shared by both places (props: scope = note id | folder | all); threads saved per note (and one
  workspace list for b); follow-ups send the previous turns (capped) with the passages; citations validated as in 79-5.

### 79-6 Follow-up email (A recommended)

Button **Follow-up email** in the AI Summary header → A · dialog (B · panel above the summary). Fields: Tone `Formal |
Casual` · To (empty, "the app never fills them") · Subject · Body (editable) · ✓ "Nothing is sent by this app — you send it
from your own mail." Footer: Rewrite · Open in mail app · Open in Gmail ↗ · **Copy** (primary). States: casual, writing,
too long for a link (mail/Gmail disabled, "use Copy"). **A** because it is a short, focused task over the page.

### 79-7 Share → Export

Dialog `Share · export this note`: Format `PDF | HTML | Markdown` · Include ☑ Your notes · ☑ AI summary · ☑ Transcript ·
☑ with timestamps · ☐ Audio (disabled: "never in an export — it carries other people's voices") · Save ☐ "Also keep a copy
in ~/Downloads/whisper-asr/" · "The file is yours to send — nothing is uploaded. Links that others can open come later, off
by default." · **Export PDF** (label follows the format). States: making, downloaded (+ copy path), PDF failed (HTML/MD still
work), Markdown.

### 79-8 Consent notice (A recommended) — wording for approval

**EN** — title **Recording other people?** · "Tell everyone on the call or in the room that you're recording, and get their
OK before you start. Recording laws differ by country and state — in some places everyone has to agree." · small: "A
reminder, not legal advice. Shown once; dictation never asks." · buttons Cancel · **I understand — start recording**.
**AR** — **هل تسجّل أشخاصًا آخرين؟** · "أخبر كل من في المكالمة أو في الغرفة أنك تسجّل، واحصل على موافقتهم قبل البدء. تختلف قوانين
التسجيل من بلد لآخر، وفي بعض الأماكن يجب أن يوافق الجميع." · "هذا تذكير وليس استشارة قانونية. يظهر مرة واحدة، ولا يظهر عند الإملاء." ·
إلغاء · **فهمت — ابدأ التسجيل**. Language follows the browser (`lang` starts with `ar`).
A · a dialog on the first console Record of call audio or Live; B · the same text at the top of the Record ▾ menu with an
*I understand* link, call audio disabled until then. **A** because it can't be missed and is answered once; B hides it in a
menu most people never open. After acknowledging: one line under the Record row "⚠ Recording others? Tell them and get their
OK." (owner: visible in the recording flow); System → Storage & access → Transcription defaults gets **Recording notice ·
Acknowledged 11 Nov · Show it again**. Never shown for dictation; P5's mini app uses the same text via `GET /api/consent`.

### 79-9 Notes search

On the Notes page: `Search notes and what was said` + *Search by meaning* switch ("covers the recordings; your text is searched
by words"). Results grouped per note, newest first, `3 notes · 5 matches for "timeline"` + Clear; per note up to 3 hit lines
with a kind label `Your notes · Transcript ([MM:SS]) · Summary · Title`, the word marked.

### 79-10 History ↔ Notes

History rows with a note get `▤ Note · <title>` under the file name (link to the note page, `?tab=notes`); phone 2-line rows
get the same line. A recording without a note (API/MCP/HA, or created before notes): the *Your notes* tab shows `.sempty`
"Not in Notes yet" + **Add to notes** [Meetings ▾].

### 79-11 Clear all history

Description: "… Kept: notes (unless you tick them), workers, settings, vocabulary, providers." Confirm gains an **unticked**
box **Also delete notes** — "10 notes with their summaries, questions and versions, the Trash and your folders. Unticked:
notes stay and lose their recording." The danger button stays *Delete everything*.

### 79-12 Notes tile

Storage & access tiles: Retention · Transcription defaults · **Notes** (`● On · a note per recording · Trash 30 d`) · Access
password · API keys. Section: **Note for each recording** (#71-7 switch, on, saves on toggle) + "Recordings you make, upload or
import from a link get a note (links → Videos, the rest → Meetings). Dictation, API, MCP and Home Assistant never do. Older
recordings: Add to notes on their page." · Trash `30 days — then deleted for good` · `Open Notes · 10 notes · 4 folders`.

## 4. Mac (Whisper Dictate)

- **79-13 A (recommended)** · menu item **Add Last Dictation to Notes** after *Copy Last Transcript* (disabled when there is no
  take or the server has no Notes) → pill `Added to Notes · Inbox · Personal · 13:02 [Open]`. B · holding ⌥ in *Recent
  Dictations* turns every row into "Add to Notes: …" + hint line. A is visible and covers the common case ("keep what I just
  said"); B is hidden behind a modifier.
- **79-14** · **Open Notes** under *Open Whisper ASR* → `<app URL>/#/notes`.
- **79-15** · assistant intent `note_add` ("add to my notes …", "note that …", "أضف إلى ملاحظاتي …") on #75-4 A's card with a
  new teal check glyph: **added** (quote, `Inbox · Personal · 7 entries · Open in Notes ↗`, Undo · Open Note · **Done ↩**,
  Undo 8 s) · **model-picked → asks first** (Cancel esc · **Add ⌘↩**, expires 2:00) · Arabic (RTL quote) · **older server**
  ("Couldn't add to notes", Try Again · **Copy ↩**). Today the same words get "I can't do that".

## 5. Accessibility

Note bar title is a real `<h2>` with an inline rename button; the tab strip keeps `role=tablist` and arrow keys; summary
section headings are `<h4>` in order; `[MM:SS]` chips are links named "Play from 00:09"; owner chips are text, not colour;
status chips carry words (Summary / Out of date / Writing); the consent dialog is `role=alertdialog`, focus on the primary,
Esc = Cancel; the drawer/dialogs trap focus and return it; editor toolbar buttons have names and `aria-pressed`; autosave
state is `role=status`; 44 px targets on phone (inputs 42 px, buttons 40 px as the shipped phone styles); contrast reuses
tokens (amber/green/blue/teal chips ≥ 4.5:1 per #34d/#75). Arabic text is `dir=rtl lang=ar` in `--arabic`.

## 6. Build checklist (frontend-dev; after the owner's decisions)

1. `lib/router.ts`: `notes` page + `#/notes?folder=&q=`; job tabs `notes` and `summary` (keep `summary` id); 79-2 B only if
   chosen: `#/note/{id}`. `Shell.tsx`: NAV adds Notes after History (`SETTINGS_FROM` = 4); phone strip scrolls.
2. `pages/Notes.tsx` (new): card + search + folder column / phone folder select + list; rows; Trash; folder menu; empty /
   loading / error via `.sempty` + #71-11. Live updates on the `notes` topic (#69).
3. `components/NoteBar.tsx` (new) in `JobCard` when the job has a note; title rename, folder move, pin, Share, ⋯.
4. `components/NoteEditor.tsx` (new; A: a light editor writing Markdown — e.g. a small contenteditable with list/checklist
   commands, no heavy dependency) + `Versions` side list; autosave debounce 1 s, `base_updated_at` → conflict strip.
5. `Job.tsx` `SummaryPanel` → `NoteSummary.tsx`: states above; `AskCard.tsx`; `EmailDialog.tsx` (reuse `.li-dlg`);
   `ExportDialog.tsx`.
6. `NewTranscription.tsx`: consent dialog before the first call-audio/Live Record (`GET/POST /api/consent`), the line after.
7. `History.tsx`: note link line; `HistoryBlock.tsx`: the Notes tick box (sends `include_notes`).
8. `StorageCards.tsx`: Notes tile + section; Transcription defaults: *Recording notice* row.
9. Tests (vitest in `node:22.23.4`): list/folders/Trash; editor autosave + conflict + restore; summary states incl. stale and
   failed-kept; ask cites seek the player; email Copy/mailto disabled when long; export parts; consent shown once; History link;
   clear-history tick; 390 px no overflow; Arabic RTL.

**Mac (S7):** `StatusMenu.swift`: *Add Last Dictation to Notes* (79-13 A) + *Open Notes*; pill `Added to Notes`; assistant
`note_add` card states (79-15) in `AnswerCard`; `--render-p79` mode for the post-build check; `FakeApp.swift` replies.

## 7. Re-running the captures

```sh
docker run -d --name p79-mockvite -p 127.0.0.1:5179:5174 -v "$PWD/web:/web:ro" -w /web node:22.23.4 \
  sh -c "cp -r /web /tmp/w; cd /tmp/w && rm -rf node_modules && npm ci --no-audit --no-fund && VITE_MOCK=1 npx vite --host 0.0.0.0 --port 5174 --strictPort"
IP=$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' p79-mockvite)
APP_URL=http://$IP:5174 design/whisper-ui/tools/run.sh p79-review.cjs            # args: only=1,2 theme=light vp=desktop nostates=1
A="$HOME/Applications/Whisper Dictate.app/Contents/MacOS/WhisperDictate"; "$A" --render-p75 <dir>   # copy 75b-menu-*, 75b-pill-10-* to review-out/p79/src/
APP_URL=http://$IP:5174 design/whisper-ui/tools/run.sh p79-mac.cjs               # ONLY=13 THEME=dark
docker rm -f p79-mockvite
```
