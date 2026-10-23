# #39 Edit a line · #40 Vocabulary suggestions — spec (proposed, awaiting owner)

P3.8 · **S6**. Design only; no production file was touched (`web/`, `app/`, `worker/` untouched, containers
not restarted). Owner decisions live in `../mockups/p38-editing-decisions.md`; the owner's answers override
this spec.

| | |
|---|---|
| Sheet | `p38-editing.html` (light/dark toggle; `?theme=dark` pins it) |
| Prototypes | `../changes/39-edit-line.js`, `../changes/40-suggestions.js` (injected into the real console) |
| Captures | `../review-out/p38-editing/` (2560×1440 and 390×844, 2×, light + dark) |
| Tools | `../tools/edit-review.cjs` (CURRENT vs NEW, states), `../tools/edit-sheet.cjs` (sheet), `../tools/edit-numbers.cjs` (measurements) |

**Every transcript line and every term in every image is sample data.** The app has a real job; its own
transcript stays out of the repo, so the captures run `tools/pre-edit-sample.js`, which hides the real
transcript and inserts a sample one with the real classes. The card, toolbar, player, stats and CSS are the
real ones.

---

## 1 · What this is

Whisper gets names wrong, and the owner fixes them by hand — today by re-typing the line somewhere else,
or not at all. Two changes close that loop:

- **#39** — you can fix a line **in place**: a pencil on the line, a field the same size and font as the
  text, `Save` / `Cancel`, `Enter` / `Esc`, and a one-step `Undo`.
- **#40** — the fix is remembered as a **suggestion**. If it looks like a name or a term, it waits in the
  Wording tab until the owner presses Add. Nothing is ever added automatically, and A/B compare runs are
  excluded (another model's wording is not a correction).

Who uses it: the owner, proofreading a finished recording on the laptop (most of the time) and on the
phone. The task on the job page is *"fix this line without losing my place"*; the task in Wording is
*"what is Whisper being told, and what did I already fix?"*.

## 2 · #39 · The line

### 2.1 Anatomy (Timestamps)

```
┌ 62px ─┬───────────────────────────── text ─────────────────────────────┬ 26px ┐
│ 00:08 │ نواف الحربي قال إن الفريق يحتاج موافقة قبل يوم الخميس.            │  (✎) │
└───────┴───────────────────────────────────────────────────────────────┴──────┘
```

| | |
|---|---|
| Pencil column | **26 px, always reserved** (desktop), 30 px on a phone — nothing shifts when it appears |
| Pencil | 26 × 26 hit area, 14 px stroke icon, `--faint` (5.4:1 light / 5.6:1 dark), radius 7 |
| Visible | `opacity 0` → `1` on **row hover** and on **`focus-within`**; on a phone **always visible at 0.55** |
| Hover | pencil gets `--surface` + `--btn-shadow` + `--primary` icon (it lifts off the row's `--inset`) |
| Focus | the pencil is a real `<button>`, so Tab reaches it and `:focus-visible` shows the 2 px ring |
| Grid | `62px minmax(0,1fr) 26px`; 2-channel rows become `62px 58px minmax(0,1fr) 26px` |
| Row | 42 px + 2 px gap; the text keeps its 16 px / 1.75 (17 px on a phone) |

Measured at 2560: row **1902 × 42**, text column **1774**, pencil **26 × 26**. At 390: row **340 × 76**,
text column **216**, pencil **30 × 30** at `opacity .55`.

### 2.2 Editing

The `<p>` is replaced by a field in the **same grid area**, same font and line-height, `--surface`
background, 1 px `--primary` border, radius 8:

```
│ 00:08 │ ┌──────────────────────────────────────────────────────────┐
│       │ │ نواف الحربي قال إن الفريق يحتاج موافقة قبل يوم الخميس.     │   ← textarea, grows
│       │ └──────────────────────────────────────────────────────────┘
│       │ Enter to save · Esc to cancel                  Cancel  Save
```

| | |
|---|---|
| Field | `16px/1.75`, padding 7 × 10, `dir` inherited from the line (`rtl` for Arabic, `--arabic` font) |
| Growth | auto-height up to **32 % of the window height**, then it scrolls; the footer stays below it |
| Footer | hint at the inline start, `Cancel` + `Save` at the inline end (`direction: ltr`, so the button order never flips); 28 px desktop / 40 px phone |
| Row while editing | `--inset` background, the pencil is hidden, `align-items: start` |
| Timestamp | stays visible and still seeks — the player, marks and the rest of the list are untouched |
| Playback | while a row is editing the list stops auto-scrolling with the audio, so the field cannot jump away |
| Measured | field **1810 × 42**, footer 28, `Save` **50 × 28**, row 92 px (desktop); field **256 × 74**, `Save` **64 × 40**, row 138 px (phone) |

### 2.3 States

| State | What is drawn |
|---|---|
| **read** | nothing new — the pencil is in the DOM at `opacity 0` |
| **hover / focus** | row `--inset`, pencil visible |
| **editing** | field + footer; `Save` enabled, `Cancel` enabled; the timestamp keeps its place |
| **saving** | field `disabled` (muted, `--inset`), `Saving…`, both buttons disabled, `aria-busy` |
| **saved** | the line shows the new text; under it `✓ Line saved` (`--green-ink`) + `Undo`, 8 s, then it goes |
| **save failed** | the editor stays open with the draft; `Couldn't save this line. Try again.` under the footer, `role=alert`, `Save` still enabled |
| **empty field** | `Save` disabled + `A line can't be empty.` after a save attempt |
| **long line** | the field grows to the cap and scrolls; `Save` / `Cancel` stay visible below |
| **RTL / Arabic** | field `dir=rtl` + `--arabic`; the footer stays LTR so `Save` is always the last button |
| **filtered line** | editable once revealed; its `hidden · filler` tag is not shown while editing |
| **read-only** | a variant transcript or the Cleaned view: no pencils at all (see 2.5) |

### 2.4 Keyboard

| Key | Does |
|---|---|
| `Tab` → pencil, `Enter` | opens the editor, field focused, caret at the end |
| `Enter` | saves (a line is one sentence block — no newline) |
| `Shift` + `Enter` | ignored |
| `Esc` | cancels, draft discarded, focus back on the pencil |
| `Tab` inside the editor | hint → `Cancel` → `Save` → the next line's pencil; focus stays in the row until saved or cancelled |

### 2.5 Full text, Original/Cleaned, variants, marks

- **Full text (39b)** — sentences are inline, so a pencil at the end of a sentence reflows the paragraph under
  the pointer. Both options show the pencils once per **hovered paragraph** (one reflow, stable while the
  pointer moves inside it):
  - **A (recommended)** the pencil switches to **Timestamps**, scrolls that line to the middle and opens the
    editor there — one editor, one set of states, no new mode.
  - **B** the editor opens **in place**, inside the paragraph; the paragraph breaks at that sentence and
    rejoins on save — nicer, but a second editor implementation and a second set of states.
  - On a phone there is no hover: Full text draws **no pencils** and keeps **tap = seek**; editing happens in
    Timestamps, where the pencils are always visible. One tap on the view toggle away.
- **Cleaned (change 38)** — edits always change the **original**. The Cleaned view is read-only: no pencils,
  and one hint line above the text: `Editing applies to the original. Cleaned lines follow it.` If the original
  changed after the last clean-up, the Cleaned view's state line under the toolbar says
  `3 lines edited since the clean-up`, and `⋯ → Clean up again` refreshes it (#38 keeps that action in the menu).
  While a clean-up is stale, **exports and documents that follow Cleaned are stale too** — open question 8.
- **A/B variants** — evidence, not a transcript you own: no pencils, and their text never feeds the vocabulary.
- **Marks** — time-based, they do not move. **Exports / Copy / documents** read the stored text, so a saved
  edit is in them; an already generated document is only refreshed by its own Regenerate.

## 3 · #40 · Suggestions

### 3.1 Where

Inside the **Vocabulary card**, between the term list and the footnote (the card's existing `--inset`/`--border`
zones), so a pending suggestion sits next to the list it will join. The two *Next stage* cards on the right are
not touched.

```
┌ Vocabulary ······························ [Filter terms] [Import] [Export ▾] ┐
│ [ Add a name or word… ]                                            [ Add ]  │
├────────────────────────────────────────────────────────────────────────────┤
│ 412 / 550 characters used for the Whisper prompt          ██████████░░░░░░  │
├────────────────────────────────────────────────────────────────────────────┤
│ Nawaf Al-Harbi                    (switch)  (delete)                        │
│ …list (unchanged, 302 px, scrolls)…                                        │
├────────────────────────────────────────────────────────────────────────────┤
│ Suggested from your edits (3)          Only from your own edits — …  Add all 3│
│  Nawaf Al-Harbi   from “nawaf al harbi”                     Add   Dismiss    │
│  “the request from Nawaf Al-Harbi about the budget” · recording-2.m4a · 12:48 · 3 edits │
│  …2 more…                                                                   │
├────────────────────────────────────────────────────────────────────────────┤
│ Sent with every final transcript and the next Live session. /v1 keeps its own │
└────────────────────────────────────────────────────────────────────────────┘
```

| Zone | Content |
|---|---|
| Header | `Suggested from your edits` + count chip (hidden at 0) · the explanation · `Add all 3` at the inline end |
| Row | corrected term (`dir=auto`, `--arabic` for Arabic) · `from “what Whisper wrote”` · one-line context in quotes · `Recording · 12:48` (a link to `#/job/{id}?t=…`) · `3 edits` |
| Buttons | `Add` and `Dismiss`, both outline (the card's only primary stays the Add-term field) |
| List | 3–4 rows visible, scrolls at 212 px; newest first; **cap 20** |
| After Add | the row leaves; the card footer says `Added “SABIC”` + `Undo` for 8 s (the vocabulary card's existing `fbar`) |

Measured: panel **213 px** (header + 3 rows at 54 px) at 2560; the card goes **541 → 754 px** with 7 terms.
At 390 the panel is **477 px** (rows 124 px, buttons 40 px), the card 1 146 px, and the **page** scrolls — no
inner scroll on a phone.

### 3.2 States

| State | What is drawn |
|---|---|
| **none** | header (no chip) + `Nothing yet.` `Correct a line in a transcript and the fix shows up here.` |
| **few (1–3)** | rows as above |
| **many (20)** | `20` chip, `Add all 20`, the list scrolls, and one line under it: `Only the newest 20 are kept — older suggestions are dropped.` |
| **all dismissed** | `All caught up.` `You dismissed 3 suggestions.` + `Undo` |
| **add failed** | row keeps its text, `Couldn't add “SABIC”. Try again.` (`role=alert`), the button becomes `Retry` |
| **duplicate** | `Already in your vocabulary` replaces the context; only `Dismiss` stays |
| **after Add** | footer `Added “SABIC”` + `Undo`, or `Added 3 terms` + `Undo` for Add all |
| **loading / error (list)** | the card's existing `Loading vocabulary…` / `Couldn't load the vocabulary.` + `Retry` cover it; the panel is not drawn separately |

## 4 · Copy (exact)

| Where | Text |
|---|---|
| Pencil | label `Edit this line` · `Edit this sentence` (Full text) |
| Editor hint | `Enter to save · Esc to cancel` (hidden on a phone) |
| Editor buttons | `Save` · `Cancel` · saving: `Saving…` |
| Saved | `✓ Line saved` + `Undo` |
| Save failed | `Couldn't save this line. Try again.` |
| Empty field | `A line can't be empty.` |
| Cleaned view | `Editing applies to the original. Cleaned lines follow it.` |
| Cleaned, stale | `3 lines edited since the clean-up` · `Clean up again` (in the `⋯` menu, per #38) |
| Panel title | `Suggested from your edits` + count |
| Explanation | `Only from your own edits — nothing is added until you press Add. A/B compare runs are ignored.` |
| Row | `from “nawaf al harbi”` · `“the request from Nawaf Al-Harbi about the budget”` · `recording-2.m4a · 12:48` · `3 edits` |
| Row buttons | `Add` · `Dismiss` · `Retry` |
| Add all | `Add all 3` · `Add all 20` |
| None | `Nothing yet.` `Correct a line in a transcript and the fix shows up here.` |
| All dismissed | `All caught up.` `You dismissed 3 suggestions.` + `Undo` |
| Add failed | `Couldn't add “SABIC”. Try again.` |
| Duplicate | `Already in your vocabulary` |
| Cap | `Only the newest 20 are kept — older suggestions are dropped.` |
| After Add | `Added “SABIC”` · `Added 3 terms` + `Undo` |

## 5 · Rules

1. **Edit scope.** Only a finished job's **original** transcript is editable. Variants and the Cleaned view are
   read-only. Running and queued jobs have no pencils (the text is still streaming).
2. **One editor at a time.** Opening a second line saves nothing: the open editor must be saved or cancelled
   first (the pencil of another row is inert while a row is editing).
3. **Save is a round trip.** The row shows `Saving…` until the server answers; on failure the draft is kept.
   No optimistic text.
4. **Undo is one step, per line, 8 s.** It re-saves the previous text (a `PATCH` with the old value). Because
   the server compares against the ASR text, reverting also withdraws the suggestion.
5. **Suggestions come only from edits.** A candidate needs a saved line edit on a finished job. Clean-up,
   variants, imports and `/v1` jobs create none.
6. **Names and terms only.** A substitution of 1–4 words, similarity ≥ 0.5, and the new text looks name-like
   (capitalised or rare token). Re-phrasings, punctuation and filler fixes are ignored.
7. **Never automatic.** A candidate is `status=pending`; only `Add` / `Add all` writes a term. The prompt never
   sees a candidate.
8. **Cap 20**, newest first; the 21st drops the oldest. `Add all` adds every row shown in one request.
9. **Duplicates** are matched case-insensitively like the vocabulary itself (`casefold()`); the row resolves to
   `Already in your vocabulary` instead of an error.
10. **Budget.** Adding can push the 550-character prompt budget over: the meter turns amber and shows
    `N terms won't fit` exactly as in #33. Suggestions are never silently dropped.
11. **Live.** A term added here reaches the **next** Live session (the snapshot rule from S1), not the one
    recording now.

## 6 · Backend contract (for the implementing stage)

```
PATCH  /api/jobs/{id}/segments/{idx}        { text }        → SegmentEdit { idx, text, edited_at, candidates }
       422 empty / > 2000 chars, 404 unknown idx, 409 job not done
GET    /api/jobs/{id}/edits                                 → [{ idx, from, to, at }]   (for "edited since clean up")

GET    /api/vocabulary/suggestions                          → { items: Suggestion[], count }
POST   /api/vocabulary/suggestions/{id}/accept              → { term: Term }   409 duplicate → resolve as duplicate
POST   /api/vocabulary/suggestions/{id}/dismiss             → 204
POST   /api/vocabulary/suggestions/accept  { ids: [...] }   → { added, terms, skipped: [{id, why}] }

type Suggestion = { id, term, from, job_id, filename, idx, t, edits, score, created_at }
```

- `t` is the segment's start (seconds) so the row can link to `#/job/{id}?t=…` (change 35d's jump state).
- A candidate is created **in the same transaction** as the edit, from the ASR original vs the new text;
  `edits` counts how many saved edits produced it (2 edits of the same pair = one candidate, `edits: 2`).
- `accept` is idempotent: accepting an already-accepted id returns the term (200), not a 409.
- Dismissed candidates keep their row (`status=dismissed`) so a later identical edit does not resurface
  immediately; a new edit of the same pair after 7 days does.
- `/v1` jobs are never editable through this endpoint (they are not in the console).

## 7 · Accessibility

- The pencil is a real button with a label (`Edit this line` / `Edit this sentence`); it is in the tab order even
  when invisible, and `:focus-visible` reveals it (opacity is never the only signal — the ring is).
- The editor is a `<textarea>` with the line's text; `aria-label` is the line's timestamp
  (`Edit line at 00:08`). `aria-busy` while saving; the error is `role=alert`; the saved line is `role=status`.
- Focus goes to the field on open, back to the pencil on cancel, and to the next line's pencil after save.
- Colour is never the only signal: `✓ Line saved` is text, `Saving…` is text, the failure is text + icon.
- The suggestion list is a `<ul>`; each row's buttons are labelled `Add “SABIC”` / `Dismiss “SABIC”` for screen
  readers (visually `Add` / `Dismiss`), and the count chip is folded into the panel heading.
- Targets: 26 px pencil desktop (the row is 42 px and the whole pencil cell is clickable), 30 px on a phone;
  buttons 28 / 40 px; the suggestion rows' buttons 28 / 40 px.
- No horizontal scroll: `scrollWidth == 2560` and `== 390` measured with the prototypes applied.

## 8 · Numbers and contrast

- Line: row 42 px + 2 gap; pencil 26 × 26 (`opacity 0 → 1`), phone 30 × 30 (`opacity .55`); editor field
  1810 × 42 at 16 px/1.75; row while editing 92 px. Phone: row 76 px, field 256 × 74, row 138 px.
- Vocabulary card: 1135 × 541 with 7 terms → **754** with the panel (panel **213**); phone 358 × 1 146
  (panel **477**), page scrolls.
- Suggestion row 54 px desktop / 124 px phone.
- Contrast (light / dark): pencil `--faint` **5.4 / 5.6** · `from` + context `--muted` **4.97 / 7.0** ·
  recording link `--primary` **5.2 / 7.9** · count chip `--primary` on `--primary-soft` **4.9 / 7.6** ·
  `✓ Line saved` `--green-ink` **4.83 / 8.3** · error `--red` **5.5 / 6.4** · editor border `--primary` (UI,
  ≥ 3) · disabled `Saving…` 5.4 / 5.9.

## 9 · Frontend checklist (after approval)

1. `components/Icons.tsx` — add `i-edit` (24 grid, stroke 2, same style as the sprite).
2. `components/Transcript.tsx` — `SegRow`: pencil button + editor; `Para`/`FullText`: sentence pencils (39b A).
   One `useLineEditor()` hook owns `{ idx, draft, state, error }`, `Enter`/`Esc`, `Escape` → `onCancel`.
3. `components/JobCard.tsx` — pass `onEditSegment` + `readOnly` down; pause `follow` while editing; clear the
   editor on job change.
4. `api/client.ts` + `api/types.ts` — `editSegment`, `jobEdits`, `suggestions`, `acceptSuggestion`,
   `dismissSuggestion`, `acceptAllSuggestions`.
5. `components/Vocabulary.tsx` — `<Suggestions/>` between `.voc-listwrap` and `.voc-foot`; reuse `.fbar` for
   Add/Dismiss undo; hide the panel's chip at 0.
6. `styles.css` — `.ed`, `.edw/.edf/.edfoot/.ederr/.edok`, `.sug*` from `changes/39-edit-line.js` and
   `changes/40-suggestions.js` (drop the demo hooks, keep the phone rules).
7. Tests: Enter saves / Esc cancels / empty disabled / error keeps the draft / undo re-saves the old text /
   RTL field direction / no horizontal scroll at 390 / suggestion cap 20 / duplicate resolves / a variant edit
   produces no candidate / `Add all` reports `Added N terms`.
8. QA in the browser: 2560×1440, 1280×800, 390×844, light + dark, with a real Arabic job and a real edit.

## 10 · Open questions

1. **39b**: Full text — **A** pencil opens the line in Timestamps (recommended) or **B** edit in place?
2. Phone: pencil on **every** line (drawn) or only on the line you last tapped?
3. `✓ Line saved` + `Undo` **inside the row** (drawn, 8 s) or in a card footer bar like the vocabulary card?
4. #40: `from “nawaf al harbi”` (drawn) or the literal `nawaf al harbi → Nawaf Al-Harbi`, which repeats the
   title?
5. #40: does the Wording tab need a signal outside the tab (a dot) or is the panel enough?
6. Should a row show its evidence (`3 edits`, drawn) or just the term and the line?
7. Should editing be possible while a **Live** session is running (the transcript is a draft there)? Current
   answer: no — Live stays read-only.
8. After an edit, the cleaned text (and `_cleaned` exports, D9) is out of date. Mark the clean-up **stale** and
   keep exporting the cleaned text (drawn: a state line, `Clean up again` in the menu), or **flip exports back to
   Original** until it is re-cleaned? Recommendation: mark it stale and say so in the Download menu
   (`Cleaned text · 3 lines out of date`).

## 11 · Files

| File | What |
|---|---|
| `mockups/p38-editing.html` | self-contained sheet: anatomy, every state, Full text A/B, Cleaned rule, the #40 panel and states, copy, numbers, checklist, questions |
| `mockups/p38-editing.md` | this spec |
| `mockups/p38-editing-decisions.md` | the proposed changes 39a–40b, one row each |
| `changes/39-edit-line.js` | injected prototype on the real job page (`window.__E = { state, row, full }`) |
| `changes/40-suggestions.js` | injected prototype on the real Wording tab (`window.__G = { state, n }`) |
| `tools/pre-edit-sample.js` | sample transcript lines on the real job page |
| `tools/edit-review.cjs` | CURRENT vs NEW, the line zoomed, every state, Full text A/B, Wording tab, suggestion states |
| `tools/edit-sheet.cjs` | the sheet → PNG (1300 and 390, light + dark) |
| `tools/edit-numbers.cjs` | every measurement quoted above |
| `review-out/p38-editing/39a-*` | CURRENT vs NEW, the whole page, 2560×1440 and 390×844, light + dark |
| `review-out/p38-editing/39a2-*` | the same lines zoomed, CURRENT vs NEW, native 2× |
| `review-out/p38-editing/39b-*` | the line in every state, desktop and phone, light + dark |
| `review-out/p38-editing/39c-*` | Full text A vs B, desktop (a phone keeps Full text read-only) |
| `review-out/p38-editing/40a-*` | CURRENT vs NEW Wording tab, 2560×1440 and 390×844, light + dark |
| `review-out/p38-editing/40b-*` | the suggestions panel in every state |
| `review-out/p38-editing/sheet-*.png` | the sheet at 1300 and 390, light + dark |
| `review-out/p38-editing/measure.json` | the measurements |
