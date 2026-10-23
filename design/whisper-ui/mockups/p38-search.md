# #35 Search across transcripts — spec (proposed, awaiting owner)

P3.8 · **S3**. Design only; no production file was touched (`web/`, `app/`, `worker/` untouched, containers not
restarted). Owner decisions live in `../decisions.md`; the owner's answers override this spec.

| | |
|---|---|
| Sheet | `p38-search.html` (light/dark toggle; `?theme=dark` pins it) |
| Prototype | `../changes/35-search.js` (injected into the real console, `window.__S`) |
| Captures | `../review-out/p38-search/` (2560×1440 and 390×844, 2×, light + dark) |
| Tools | `../tools/search-review.cjs` (CURRENT/NEW, states, entry, jump, options), `../tools/search-sheet.cjs` |

**Every result in every image is sample data** (“Weekly sync.m4a” and friends): no real recording was
transcribed for this review, so meeting content stays out of the repo. The shell, page, tokens and classes are the
real ones; the results list is the proposed component.

---

## 1 · What this is

Today the only way to find something you heard is to open recordings one by one. History's field filters **file
names**, so “budget” finds `budget-review.m4a` but never the sentence where the number was agreed. S3 indexes every
transcript segment in SQLite FTS5 (Arabic-aware, prefix matching) and adds a page that answers one question:
**“which recording said this, and when?”** — then opens it at that moment.

Who uses it: the owner, mostly on the laptop, sometimes on the phone, usually after a meeting (“where did we say the
budget was approved?”). At a glance they need: the recording, the line, the timestamp, and one click to the audio.
Everything else (filters, counts, pagination) is secondary.

Not in this change: semantic/meaning search (S7, opt-in, later). No toggle is drawn — a disabled switch would
promise something that does not exist yet.

## 2 · Entry point — recommendation

**A · its own page `#/search` + a nav item, between History and System.** Recommended.

| | Today | New |
|---|---|---|
| Nav | Transcribe · History · System · API | Transcribe · History · **Search** · System · API |
| Phone tabs | 4 tabs | 5 tabs (fits at 390 once the tab padding is 11 px — measured **24 px overflow** with today's 14 px) |
| Title | — | `Search` · crumb `/ all transcripts` |
| History | file-name filter only | + a `Search transcripts` link in the card header (desktop) |

Why a page rather than a box inside History:

1. **Two different searches.** History answers “which recording is this?” (job rows: date, duration, worker, status,
   export CSV). Search answers “which line said this?” (groups of snippets, timestamps). Putting both in one card
   makes one filter row serve two data types — on a phone the toolbar grows to five rows before the first result
   (`35e-options-phone.png`).
2. **Room.** A hit needs a filename, a timestamp, two lines of text and a “N matches” count; three hits per
   recording. That does not fit in a table row.
3. **A URL.** `#/search?q=budget` is bookmarkable and returns the same screen; an inline mode has no address.
4. **Phone.** The fifth tab is one tap from every page; no new chrome.

Rejected: **B** Files | Words inside History (drawn in `35e-options-*.png`) and **C** a field in the top bar / ⌘K
overlay (not drawn: needs an overlay, a global key handler and the same results list, and the app has no command
palette today).

## 3 · The page

One card, no page header (the top bar already says `Search · all transcripts`).

```
┌ card ────────────────────────────────────────────────────────────────────────────┐
│ [⌕ Search all transcripts                                    ✕]   640×38        │  .sbar
│ [ All | Arabic | English ]  [ Any time ▾ ]  [⚪ Include filtered lines]          │  .sfilt
│ 22 results in 4 recordings                                        newest first   │  .smeta
│ ─────────────────────────────────────────────────────────────────────────────── │
│ 📄 Weekly sync.m4a  [12 matches]   26 Oct · 14:02 · large-v3 · ar · 26:14│ .sg
│   02:14  …ناقشنا الـ budget مع فريق المنتج…                                     │ .snip
│   13:32  The budget for Q4 is approved, so we can start hiring next month.       │
│   21:05  So the remaining budget goes to the migration work, not the dashboard.  │
│   Show 9 more in this recording ⌄                                                │
│ ┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄ │
│ Showing 22 of 48 results                                    [ Show more results ]│ .tfoot (only when paged)
└──────────────────────────────────────────────────────────────────────────────────┘
```

| | 2560×1440 | 390×844 |
|---|---|---|
| Page column | **1120 px**, centred (`#p-search { max-width: 1120px; margin: 0 auto }`) | full width (390), card 358 |
| Field | 640 × 38, radius 8, `--btn-border`, focus ring `--primary` + 3 px `--primary-soft` halo | 328 × 44, 16 px text (no iOS zoom) |
| Filter row | seg 202 × 40 · select 116 × 38 · switch 44 × 30 | seg 328 × 44 (one row) · select 153 × 40 + switch on the next row |
| Count line | 28 px, 12 px `--muted`, numbers in `--text` | 29 px, 12.5 px, “newest first” hidden |
| Result group | 179 px | 287 px |
| Snippet row | 36 px, 2-line clamp, text ≤ 620 px | 67 px (2 lines) |
| Timestamp chip | 49 × 22, mono 11.5 | 49 × 22 (the row is the target, ≥ 44) |
| Results scroll | `max-height: calc(100vh - 300px)` | `max-height: min(58vh, 560px)` |

The bar and the filters never scroll away because only `.sres` scrolls — the card itself is content-height, like
History's card (no stretched empty card).

**Why 1120 px and not full width:** search results are prose, not a data table. At 2560 the app's cards are 2,300 px
wide; a 2,300 px line of Arabic right-aligned away from its timestamp is unreadable. The column keeps every snippet
within ~620 px of its timestamp. (Open question 3 — the owner may prefer full width.)

Filters:

- **Language** `All · Arabic · English` — the same `.seg` as History (change 12), same meaning (`jobs.language`).
- **Date** `Any time · Last 7 days · Last 30 days · Last year` — default **Any time** (searching everything is the
  point; History's default 7 days is about a job list).
- **Include filtered lines** — off by default. Whisper filler lines hidden by decisions 20/21 are not searched
  unless this is on; the count line then says `· includes hidden filler lines` so the number never changes silently.
- **Count** `22 results in 4 recordings` (singular `1 result in 1 recording`), `aria-live="polite"`, numbers bold.

## 4 · Result anatomy

Group header: file icon + filename (a link to the job) · `12 matches` chip · meta `26 Oct · 14:02 ·
whisper-large-v3 · Arabic · 26:14`. The meta wraps to its own line under the filename on a phone (21 px indent).

Each snippet is **one link** (`<a href="#/job/{id}?t=812.4">`), so the whole row is the target:

- `tchip` — `13:32`, mono, `--muted` on `--surface`, border `--border`; on hover it turns `--primary`.
- text — 13 px `--text-2`, `dir="auto"`, `lang="ar"` when the line contains Arabic (Noto Sans Arabic, as in the
  transcript), 2-line clamp with ellipsis.
- `<mark>` — `--primary` on `--primary-soft`, 4.68:1 (light) / 6.57:1 (dark). The ranges come from the index, not
  from a client-side regex: Arabic normalisation (diacritics, alef/ya/ta-marbuta variants) is the index's job.
- `aria-label` / `title` — `Open Weekly sync.m4a at 13:32`.

Per group: `Show N more in this recording ⌄` expands in place (best 3 by default). The last 3 px of the group are
the divider to the next recording. Nothing is hidden behind a click that the user cannot see.

**Pagination**: `Showing 22 of 48 results` + `Show more results` in the card footer (cursor, like History's
`Load more`). The footer only exists when there is a next page.

## 5 · States

| State | What the card shows |
|---|---|
| **Before typing** | centred: 38 px search glyph in a circle, `Search every transcript`, `Words and names, Arabic or English. A result opens the recording at the moment it was said.`, faint `Every finished transcript is searched, even when its audio has been deleted.` No count line. |
| **Typing / loading** (250 ms debounce) | count line `Searching…` (`aria-live`), 3 skeleton groups shaped like real rows (44 px chip + line), `aria-busy="true"`. No layout jump when results land. |
| **Results** | §3–4. |
| **No results** | `No matches for “budgetary”` (the query echoed, wrapping), `Try a shorter word — search matches the start of words. Arabic and English are matched as written.`, and `Lines hidden as Whisper filler are not searched — include them above.` (only when the switch is off). No count line — the block is the message. |
| **Error** | one red row, `Couldn't search: the index is being rebuilt (2 of 4 recordings).` + `Retry` on the right, `role="alert"`. The query and filters stay, so Retry repeats the same search. |
| **Many results** | footer pagination (§4). |
| **Long query** | the field scrolls, the no-results block wraps (`overflow-wrap:anywhere`), the URL keeps the query. |
| **RTL** | snippets `dir="auto"` + `lang="ar"`, right-aligned inside the 620 px text column; timestamps stay LTR on the left, exactly like the transcript's `.segs` list. |

Copy, verbatim: see the sheet §7.

## 6 · History gets one link (35c)

In `All jobs`' header, right after `newest first` and before `Export CSV` (which keeps `margin-left:auto`):
`⌕ Search transcripts` — 12 px, 600, `--primary`, no border, 13 px icon. It is navigation, not an action, so it
does not get a button box. Measured: the link is **130 × 25** and the header stays **44 px** — no layout shift, and
`Export CSV` does not move.

**How the two differ** (this is what the copy has to carry):

| | History field | Search page |
|---|---|---|
| Searches | **file names** (`Search file names`) | **every spoken line** |
| Result | one row per job | groups of snippets with timestamps |
| Filters | language, status, date range (job attributes) | language, date range, hidden lines |
| Action | open the job, export CSV | jump to the second it was said |

On a phone there is **no link**: the Search tab is always one tap away, and a third header row would push the table
down (`35c-entry-phone-*.png` shows the 4 → 5 tabs instead).

## 7 · Jumping to a hit (35d)

`#/job/{id}?t=812.4` — on load:

1. The job opens in **Timestamps** view even if this browser last used Full text (a full-text block cannot be
   scrolled to a segment).
2. The target segment scrolls to the middle of the transcript panel and takes focus (`tabindex="-1"`), so a screen
   reader reads it next.
3. It **flashes once** — 1.4 s from `color-mix(primary 24%)` to `--primary-soft` — and keeps a 3 px `--primary`
   inset bar on its left plus the primary timestamp chip. The bar (not the colour alone) is the signal that survives
   `prefers-reduced-motion` (no animation, highlight only).
4. The player **seeks to 812.4 and stays paused**. Autoplay would start a meeting recording in whatever room the
   phone is in; the user presses play when ready.
5. A note under the job header: `⌕ Opened at 13:32 · “budget”` with `×`. Dismissing it clears `?t=` with
   `history.replaceState`, so a reload does not flash again and a copied URL still points at the job.
6. Audio deleted (retention): the player shows its existing “audio deleted” state, the note still reads
   `Opened at 13:32` and the segment is highlighted — the text is the point.
7. `t` past the last segment: the last segment is used; `t` under the first: the first.

## 8 · Phone (35e)

- 5 tabs at 390: `.mtabs { gap: 3px; padding: 8px 12px } .mtabs a { padding: 0 11px }` — measured **24 px overflow**
  with today's 14 px padding, 0 after. Nothing else about the tab strip changes.
- Field full width, 44 px, 16 px text; the clear button is 32 × 32.
- Filter rows as in §3; the language seg is full width with 34 px buttons (the app's phone `.seg`).
- Results: 2-line snippets, meta under the filename, `Show N more` 40 px tall, `.sres` capped at 58vh so the bar and
  the footer stay visible.
- Nothing scrolls the page horizontally: `document.scrollWidth` is 390 in every capture.

## 9 · API contract (proposal for the backend)

```
GET /api/search?q=budget&lang=ar&since=2026-10-01T00:00:00Z&filtered=0&limit=20&cursor=…
→ {
    total: 22, recordings: 4, next_cursor: "…" | null,
    items: [{
      job_id, filename, created_at, model, language, audio_sec,
      match_count: 12,
      matches: [{ start: 812.4, text: "The budget for Q4 is approved…", ranges: [[4, 10]] }]   // ≤ 3, best first
    }]
  }
```

`ranges` are character offsets into `text` (from FTS5 `highlight()`/`snippet()` with `\u0001…\u0002` markers), so the
client never re-derives a match. `filtered=1` includes segments hidden by the filler rules (decision 20/21).
Search covers finished jobs only; a running or failed job is not indexed yet.

## 10 · Frontend checklist

- `lib/router.ts` — `Page` gets `search`; parse `#/search` with `q`, `lang`, `since`, `filtered`; parse `?t=` on
  `#/job/:id` into `route.at`; `hrefFor.search(q?)`.
- `components/Shell.tsx` — nav + `MobileTabs` item (`search` icon) between History and System;
  `TITLES.search = ["Search", "/ all transcripts"]`; the phone `.mtabs` padding change.
- `pages/Search.tsx` — debounce 250 ms, `reqId` guard (copy History's), state machine
  `empty | loading | ready | error`, `Show more` cursor, URL sync (`replaceState`, so Back does not replay every
  keystroke).
- `components/SearchResults.tsx` — groups, 3 snippets + expand, `<mark>` from `ranges`, `aria-label` per link.
- `components/Transcript.tsx` / `Player.tsx` — accept `at`; force Timestamps; scroll + flash + focus; `seek(at,false)`.
- `pages/History.tsx` — the `Search transcripts` link (desktop only, `hidden` ≤700 px).
- Styles: new `.srch*`, `.sg*`, `.snip`, `.tchip`, `.jump*`, `.srchlink` (all in `changes/35-search.js`); the
  `--faint` fix for `.sg-n`.
- Tests: router (`#/search?q=`, `?t=`), debounce, the four copy states, group → href, cursor, jump focus/seek,
  5 tabs at 390, RTL snippet `dir`.

## 11 · Open questions (recommendations in bold)

1. Nav label **Search** / Find / Transcripts?
2. Entry **A page + nav** / B inside History / C top-bar field?
3. Page width **1120 px reading column** / full width like History?
4. Default range **Any time** / Last 7 days (History's default)?
5. “Include filtered lines” in v1 **yes, default off** — needs `filtered` in the index?
6. **3 snippets + “Show N more”** / all matches inline?
7. Jump **seeks paused** / plays from that moment?
8. History link **desktop only** / also an icon button on the phone header?

## 12 · Rejected while drawing

- **A toggle for semantic search** — S7 is not built; a disabled control promises a feature that does not exist.
- **Sorting control** (newest / best match) — FTS5 has `bm25`, but “best” is meaningless to the owner; newest-first
  matches History and the mental model (“the meeting I just had”).
- **Filters in a popover on desktop** — three controls fit one 38 px row; a popover hides state that changes results.
- **Timestamp chip as the only link** — 49 × 22 is not a phone target; the whole snippet is the link instead.
- **Right-aligning the timestamp for RTL snippets** — the transcript puts timestamps on the left for Arabic too
  (`.segs li`); consistency wins.
- **Auto-expanding a group when it has ≤5 matches** — the count chip already says how many; silent expansion makes
  groups different heights for no reason.
