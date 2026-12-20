# #41 Search by meaning — decisions (proposed)

> This file records **only** change #41 (P3.8 · S7). It is a *proposal*; nothing here is approved yet.
> Approved decisions stay in `../decisions.md`, which this file does not edit.

## Proposed 2026-10-23 — P3.8 · S7: **Search by meaning** (#41a–#41e) — **proposed, awaiting owner**

Design only; nothing built (`web/`, `app/`, `worker/` untouched; containers not restarted; no index built, no model
downloaded). Sheet `mockups/p38-semantic.html`, spec `mockups/p38-semantic.md`, prototype
`changes/41-semantic.js` injected **on top of the approved `35-search.js`**, captures
`review-out/p38-semantic/` (2560×1440 and 390×844, 2×, light + dark; sheets composed at 5120 desktop / 1600 phone,
never downscaled). S7 of `docs/plans/P38-PLAN.md`.

**Baseline:** the approved-but-unbuilt #35 search page. CURRENT = #35 word search for the same query and sample
data; NEW = #41 on top, so only the meaning layer differs. **Every result and every index number is sample data**
(300 recordings, 14 MB, “Weekly sync.m4a” and friends): the index does not exist and no real recording was
transcribed for this review.

| # | Change | Decision | Owner's note |
|---|---|---|---|
| 41a | **`Search by meaning` switch** in the field row, right of the word field (163 × 30 desktop, 14 px gap), **off by default**, remembered per browser + mirrored in the URL (`#/search?q=…&by=meaning`). While on, one line under the field row: `Finds the same meaning, not just the same words — runs on this machine.` (27 px desktop, 2 lines / 44 px at 390). Phone: own row, label left / switch right, 328 × 32. **Off state is #35 plus the switch — no explanation, no strip, no badges, count line still `newest first`.** Rejected: a second switch in the filter row next to `Include filtered lines` (a mode is not a filter; two identical switches read as the same control). | **proposed** | |
| 41b | **Mixed results — why each line is in the list.** When both kinds are present every snippet gets a **badge**: `word` (primary, 4.68:1 light / 6.57:1 dark) or `meaning` (violet, 5.09 / 6.06) — a 66 px badge column before the timestamp on desktop (row 34 px), and at 390 the badge moves **beside the timestamp** so the snippet keeps the full 260 px (a 3-column grid left ~150 px of text, evidence `41b-results-phone-*.png`). Badges appear **only when the list is mixed** — with one kind the `<mark>` already says why. Badged on **both** kinds, not only meaning, because the 2-line clamp can hide the `<mark>`. **Ordering: one ranked list, `best match first`** (word hits rank high, meaning hits by closeness; no second rule, no divider) and the count line reads `9 results in 3 recordings · 5 by meaning`. Jump-to-time, grouping by recording, `dir=auto`/`lang=ar` unchanged. New scoped pair `--sem-soft` / `--sem-border` (light `#f4f0ff` / `#ded2fb`, dark `#221a38` / `#3a2c5e`); `--violet` already ships. | **proposed** | |
| 41c | **Local index strip + drawer on the Search page**, between the filters and the count line, only while the mode is on. Ready: `● Local index · 300 recordings · 14 MB` + `built 2 h ago` + `Details ⌄` (37 px). Building: `● Building index · 41% · 120 of 300 recordings` + `about 2 min left` + `Stop`, 2 px bar at 41 %; results are word hits only and the count line says `word matches only for now`. Error: red `Couldn't build the index — the database is out of space.` + `Retry`, word hits only. Drawer (`--inset`, 5 rows): `Built 26 Oct 12:04 · 2 h ago` · `Indexed 300 recordings · 1,284 paragraphs` · `Size 14 MB` · `Model local multilingual · 118 MB on disk` · `Nothing leaves this machine — the text is embedded here and the vectors stay in the local database.` + `Rebuild index` (secondary) and `Delete index` (danger, optional — open question 6). At 390 the strip is one line (`built …` hidden, `Details`/`Stop`/`Retry` stay). | **proposed** | |
| 41d | **“No index yet” callout** so the page never dead-ends: `Search by meaning needs a local index` · `It reads your transcripts once and stores a small vector for each paragraph — 300 recordings, about 4 minutes, 14 MB.` · primary `Build index`, secondary `Turn off` · `Nothing leaves this machine.` Turning the switch on **does not** start a 4-minute CPU job by itself. Word hits stay below the callout (`word matches only`). At 390 the buttons stack full width with `Build index` at the bottom. | **proposed** | |
| 41e | **Option B, not recommended — the index as a card in System → Wording** (`41e-options-*.png`, right): `Local index` card with the same switch, one status line and `Rebuild` / `Delete`, landing in a half-width grid column next to the two dashed *Next stage* cards. Rejected because the mode and its index belong together (turning the switch on with no index must be recoverable in one click) and Wording is “how words are written”. Drawn so the owner can choose. | **proposed (alternative)** | |

Not proposed here: a semantic index on the worker/GPU (S7 runs on the **CPU in the app container**, per
`docs/plans/P38-PLAN.md`); semantic search on the API (`/v1` stays word-free, like vocabulary, D5); re-ranking controls;
a similarity percentage on a hit.

### Measured (real console, 2×)

| | 2560×1440 | 390×844 |
|---|---|---|
| Switch | 163 × 30, field row 58 px | 328 × 32, own row; field row 108 px |
| Explanation line | 1074 × 27 | 356 × 44 (2 lines) |
| Index strip | 1074 × 37 | 356 × 39 |
| Snippet with badges | 34 px, columns `66px 54px …` | 93 px, columns `50px 260px` (badge in row 1) |
| Card height (mixed results) | 641 px | 817 px |
| Scroll width | 2560 | **390** (no horizontal scroll in any state) |
| Contrast | word 4.68 · meaning 5.09 · strip 5.40 · note 5.40 · count 4.97 | dark: 6.57 · 6.06 · 5.94 · 5.94 · 7.93 |

### Open questions for the owner (recommendations in **bold**)

1. Badge labels **`word` / `meaning`** / `words` / `by meaning`?
2. Ordering **one ranked list, `best match first`** / word hits always pinned first / two sections?
3. Where the index lives **A · Search page strip + drawer** / B · Wording tab card (both drawn)?
4. Mode remembered **per browser + in the URL** / a server setting shared by every device?
5. `Rebuild index` behind **`Details ⌄`** / always visible in the strip?
6. `Stop` while building and `Delete index` — **in v1** / later?
7. Keep the count suffix **`· 5 by meaning`** / drop it?
8. Badges **only when the list is mixed** / always on every row?
9. The embedding model is downloaded once (~118 MB): say so in the callout (**recommended**) — and where does it
   come from (the app image, or a first-run fetch)?

Answers are recorded here, one change at a time, and the approved ones move to `../decisions.md`.
