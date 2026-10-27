# #52 · Structure pass — spec (proposed, design only)

> **Design only, 2026-10-27.** No `web/`, `app/`, `worker/`, `docs/` file is touched; nothing is committed; nothing was written
> to the live app (every non-GET request is aborted by the capture scripts). The owner answers 52a–52f one at a time in
> `../decisions.md` (§52).

| | |
|---|---|
| Spec | this file |
| Sheet | `p52-structure.html` — self-contained, light/dark toggle (`?theme=dark`), desktop + 390 px |
| Prototypes | `../changes/52a-nav-map.js` · `52b-history-search.js` (`__S52={q,meaning}`) · `52c-transcript-hub.js` (`__S52={tab,later}`) · `52d-simple-transcribe.js` (`__S52={open}`) · `52e-consistency.js` · `52f-phone.js`; capture helper `52-pre-sample.js` (not a proposal) |
| Captures | `../review-out/p52-structure/` — 2×, light + dark, 2560×1440 and 390×844, one change per image; `measure.json`, `contrast.json` |
| Tools | `../tools/p52-lib.cjs` (read-only guard), `p52-probe.cjs` (measures), `p52-review.cjs` (`ONLY=a..f THEME=`), `p52-sheet.cjs` (sheet + contrast), `p52-measure2.cjs` (52d card), `p52-crop.cjs` |
| Run | `JOB=<job-id> design/whisper-ui/tools/run.sh p52-review.cjs` (Docker; app at `host.docker.internal:9000`) |

**Data, stated plainly.** Every CURRENT is the real console on `:9000` with the owner's 3 real jobs. Before any screenshot
`52-pre-sample.js` replaces transcript lines, document titles, the saved-to path and `/Users/<name>` paths with **[sample]** text
(privacy; the images may be committed). History search snippets (“budget”) and the Summary tab are **sample**. Rows, buttons,
spacing and every number below are measured on the real app (`measure.json`). The probe's unredacted raw shots were deleted.

**Revisits approved decisions — the owner's call, said up front:** 52b replaces **#35a/#35c** (Search as its own page + the
History link) and changes **#35e** (5 phone tabs → 4). 52c replaces **#46a**'s dedicated `#/cleanup/{id}` page and #26's
`#/compare/{id}` page with tabs (both URLs keep working), and moves the open transcript off Transcribe (changes where #15/#16/#18's
job card lives; the card itself is unchanged). Nothing else approved is touched; no colours, fonts or component styles change.

---

## 52a · Navigation map — S · medium

**Problem (measured).** 7 routes, 5 nav items. `#/compare/{id}` and `#/cleanup/{id}` light **no** sidebar item (`aria-current`
on 0 of 5). History and Search both list recordings, with different bars and defaults (`Last 7 days` vs `Any time`). The open
transcript lives inside Transcribe (`#/job/{id}` renders the Transcribe page). P4 speakers, P5 meetings/calendars/action items,
P8 dictation history and P9 notes/AI Summary have no home.

**Proposal.** Sidebar: `Transcribe · History · Notes (P9, when built)` then a `Settings` micro-label over `System · API`.
A transcript highlights **History**. Phone tabs 5 → 4 (`Transcribe · History · System · API`), shared evenly. Future homes:
transcript tabs for P4 Speakers / P5 Action items / P9 Summary (52c); History's Source filter for P8 Dictation and P5 Meeting;
a System tab `Connections` for calendars (ICS, Google, Microsoft 365) and P9 connectors; Notes as the only new page.
Old links redirect (`#/search?q=` → `#/history?q=`, `#/compare/{id}` → `#/job/{id}?tab=compare`).

Images: `52a-map-desktop-{light,dark}.png` (best), `52a-map-phone-*`, `52a-sidebar-desktop-*`, `52a-tabs-phone-*`.

## 52b · Search folds into History — M · medium

**Problem.** Two pages answer “find that recording”: History searches **file names** (field 320 × 30), Search searches **what
was said** (field 640 × 38, own card centred at 840 px, no card header). Filters differ (History: Language · Status · `Last 7
days`; Search: Language · `Any time` · Include filtered lines). History has no Model or Source column even though every job has
`model` and `source`.

**Proposal.** One card `All recordings`. Row 1: field `Search file names and what was said` (32 px; 44 px / 16 px text on a phone)
+ the shipped `Search by meaning` switch (#41a, unchanged). Row 2: `All · Arabic · English` · `Any time` · `Any model` ·
`Any source` (Upload · Recording · Call · Link, later Dictation · Meeting) · `All statuses` · `Clear` (only when filtered).
Empty field = today's table + **Model** and **Source** columns. Typed query = only matching recordings, count line
`2 recordings · 4 matches for “budget”`, each row gets a `3 matches` chip and up to 3 snippet links under it (#35b anatomy,
`word`/`meaning` badges from #41b). Index strip/callout (#41c/d) move with the switch. Date default becomes **Any time** (one
vocabulary). `Include filtered lines` moves into the Status select as `Include filtered lines`.

**States.** Loading: rows skeleton. No match: the `.sempty` pattern (52e3) with `Clear filters`. Index not built + meaning on:
#41d callout above the table. Error: the existing inline `Couldn't load jobs: …` row.

Images: `52b-history-search-desktop-*` (best), `52b-history-search-phone-*`.

## 52c · The transcript page is the hub — M · high

**Problem.** Opening a transcript shows it **below** the New transcription card, KPIs and runtime line, with the speed chart and
request log beside it. On a phone the transcript header starts at **y = 1,353** (1.6 screens) and the page is **11,722 px** tall
with an 85-line job. Compare and Clean up are separate pages reached from two toolbar buttons, with an icon-only `←` back button.

**Proposal.** `#/job/{id}` shows one recording: job header (unchanged, `Upload another ▾` stays), then a tab strip using the
System page's `.sttabs`: `Transcript · Compare models · Clean up · Summary`, later `Speakers` (P4) and `Action items` (P5) — a
future tab appears only when its phase ships. The toolbar loses `Compare models ▾` and `Clean up transcript` (they are tabs; the
`TEXT` group label goes). Top bar: `History / <file name>`. Compare and Clean up panels are the shipped cards (#26, #46) without
their own header. `?tab=` deep links; `#/compare/{id}` and `#/cleanup/{id}` redirect to their tab. Phone: the strip scrolls in
one row (40 px tabs) — measured: `Summary` starts past the right edge at 390 px (open question 4).

**States.** Summary empty: `No summary yet` + one primary `Write summary` (P9, placeholder). Running clean-up: the tab shows the
existing progress (#46e) and a small dot on the tab. Compare not run: the shipped `Run Turbo` card.

Images: `52c-hub-desktop-*` (best), `52c-cleanup-tab-desktop-*`, `52c-summary-tab-desktop-*`, `52c-hub-phone-*`.

## 52d · Simpler Transcribe — M · high

**Problem.** The New transcription card shows **13 interactive controls** before anything starts (3 language buttons, Worker,
Model, Names, Choose file, Record, From a link, Microphone, 2 source buttons, Live) plus a browser notice; **438 px** tall at 2560,
**933 px** on a phone (more than one screen). Two filled
primaries are on screen at once (`Choose file` 99 × 31 and `Upload another` 129 × 28).

**Proposal — Option A (recommended).** One row: **`● Record ▾`** (the only filled button; ▾ = `Mic only` / `Mic + call audio`)
· `Upload file` · `From a link`. Heading `Record, upload, or drop a file here`; the whole box still takes a drop. One summary line
says what will be used (`Auto · Default · This Mac · Default · Large-v3 · Mic only · Live off`). Everything else sits behind
**`Options ⌄`** at the card's top-right (`aria-expanded`), which opens the shipped controls inline (desktop) or as the shipped
bottom sheet (phone). The browser notice (`Call audio needs Chrome or Brave…`) moves to the ▾ menu next to `Mic + call audio`.
Measured (`tools/p52-measure2.cjs`): card **438 → 247 px** at 2560, **933 → 373 px** at 390; controls **13 → 5**. **Option B:** `Record · Upload · Link` mode seg + one `Start recording` button — one more click for
Upload and Link, so not recommended.

Images: `52d-transcribe-desktop-*` (best; closed + open), `52d-transcribe-phone-*`.

## 52e · Consistency pass — S · medium

| # | Found on the real app | Fix (reuse a shipped pattern) |
|---|---|---|
| e1 | History toolbar: field **30**, language seg **40**, selects **30** px in one row | all **32**; seg uses `.seg.sm` sizing |
| e2 | Clean up page failure = red sentence + buttons below, indented 13 px more than Compare's button (x 281 vs 268); the job card shows the same kind of failure as a tinted strip with actions on the right | Clean up page uses the job card's strip |
| e3 | 3 empty patterns: History = one grey table row (`No jobs match these filters.`), Search = `.sempty` (icon, 14.5 px heading), `Job not found` = `.empty` 14 px | one: `.sempty` — icon · heading · one line · one button (`Clear filters`) |
| e4 | Two filled primaries on Transcribe (`Choose file`, `Upload another`) | `Upload another` = soft split like `Generate documents` (moot if 52c) |
| e5 | No sidebar item lit on Compare / Clean up | covered by 52a/52c |
| e6 | Contrast (`contrast.json`): dark — every sampled small text ≥ **5.58:1**; light — `Others` speaker chip **4.48:1** (11 px `--muted` on `--inset`), the only AA miss | chip text `--faint` (4.86:1); dark unchanged |

Images: `52e1-toolbar-heights-*`, `52e2-failure-pattern-*` (best), `52e3-empty-states-*`, `52e4-one-primary-*`.

## 52f · Phone 390 × 844 — S · high on phone

| # | Page | Found | Fix |
|---|---|---|---|
| f1 | History | table 740 px wide inside a 356 px card: Status and Open start off-screen; names wrap to 3 lines | 2-line rows: name (1 line, ellipsis) + `date · duration · language · status`; the row opens the job; `⋯` 44 px |
| f2 | Transcribe | 4 KPI cards + runtime line ≈ 330 px before the card | one line `● Healthy · 15.5× realtime · 0.0 min today` + `Details` → System |
| f3 | Job page | Timestamps / Full text 30 px; line timestamp chips 51 × 30; line edit 30 × 30; strip `Try again` 26 px; Clean up model picker 30 px; Search switch 30 px | 40 px (the phone's shipped button/tab height) |
| f4 | all | no horizontal page scroll anywhere (scrollWidth 390 = clientWidth) | keep |

Images: `52f1-history-phone-*` (best), `52f2-transcribe-phone-*`, `52f3-targets-phone-*`.

---

## Recommended order

1. **52e** (S) — no structural change, fixes visible today. 2. **52f** (S). 3. **52d** (M). 4. **52c** (M) — unlocks P4/P5/P9
tabs. 5. **52b** (M). 6. **52a** (S) — mostly falls out of 52b + 52c (nav item removal, highlight, Settings label).
52a/52b/52c depend on each other's routing; build them in one stage if approved together.

## Accessibility notes

Tabs: `role=tablist/tab/tabpanel`, arrow keys, `aria-selected`; future tabs are not rendered (not disabled). `Options` is a
disclosure button with `aria-expanded` + `aria-controls`. Snippet links keep #35b's single-link rows. Colour is never the only
signal (status words stay). Focus rings unchanged. Phone targets 40–44 px.

## Implementation checklist (frontend, after approval)

- Reuse: `.sttabs` (System), `.sempty`, `.seg.sm`, `.split.soft`, `.mbanner`-style strip, `LinkDialog`, `MicPicker`, bottom sheet.
- Router: `history` gains `q/by/lang/range/model/source/status`; `search` → redirect; `job` gains `tab`; `compare`/`cleanup` →
  redirect to `job?tab=`; `Page` loses `search/compare/cleanup` from the nav type.
- Remove from `ExportBar`: `Compare models ▾`, `Clean up transcript`, the `TEXT` label. Keep Documents.
- Tests: deep-link redirects; tab keyboard nav; History query → snippet rows; phone 390 scrollWidth = 390 on every page;
  40 px targets on the job page; `.spk.oth` ≥ 4.5:1 light.

## Open questions

1. 52b — OK to retire the Search page (#35a) and the 5th phone tab (#35e)?
2. 52d — primary = **Record** (2 of your 3 jobs are recordings) or keep **Upload** as the primary?
3. 52a — P4 voice fingerprints in **Dictionary** (with names) or their own System tab `People`?
4. 52c phone — tab strip **scrolls** in one row (drawn) or **wraps** to two rows?
5. 52f3 — 40 px (shipped phone height) or 44 px for transcript-line targets?
