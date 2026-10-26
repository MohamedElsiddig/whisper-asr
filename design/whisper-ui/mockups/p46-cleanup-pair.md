# #46 Cleaned vs Original · side-by-side clean-up page — spec (approved 2026-10-26, design only)

> **Approved 2026-10-26.** The owner approved every recommendation in `p46-cleanup-pair-decisions.md`
> (46a–46i, all option **A**), then answered **all 8 follow-up items exactly as recommended** (A1–A8: the `⋯` menu,
> `/v1`/MCP original-only, run-log retention, the partial-failure phrase, the run counter, the phone target sizes,
> the persistence rules and the job-page entry point) — §11. This file is a **design record**: it changes no code;
> at approval time `web/`, `app/`, `worker/` and `dictate/` were untouched and nothing was deployed.

Owner request, 2026-10-26: *“I want the cleaned and the original side by side, like Compare models, and pick the
model for the clean-up there.”* This page is that view. It is **not** a rewrite of P3.8 S5 (#38): the clean-up
itself, its prompts, the cloud confirm and the `?cleaned=` exports stay exactly as they are.

| | |
|---|---|
| Spec | this file |
| Decisions | `p46-cleanup-pair-decisions.md` (46a–46i, approved) |
| Prototype | `../changes/46-cleanup-pair.js` — injected on the real console, 18 states via `window.__C46` |
| Captures | `../review-out/p46-cleanup-pair/` — `46a…46i` (CURRENT vs NEW), `46-states-{1,2}-2560-*`, `46-states-390-*`, `measurements.json`, `_raw/`, `_probe/` |
| Tools | `../tools/p46-review.cjs` (pairs, states, measurements), `../tools/p46-probe.cjs` (reads today's job page) |
| Sheet | none — there is no separate HTML sheet for #46; the prototype plus the two state columns are the sheet |

**Sample data.** The machine, GPU (`NVIDIA GeForce RTX 4070 Laptop GPU`), **8.0 GB VRAM**, the model names
(`Qwen3.5-2B`, `Qwen2.5-3B`, `deepseek-v4.1-flash`) and the picker's real states (`LM Studio — not running`) are
real. **Everything inside the transcript is sample data** — the file name `planning sync.m4a`, `1 min 12 s`,
the 12 lines, `2.4 s`, `43%`, `3 of 7 batches`, `13 words`, the run counter (drawn as `2 earlier runs`, renamed
`3 runs on this transcript` by A5) and the run-log rows. The owner's
recording is private and its text stays out of the repo. CURRENT is the real app on a real job (a 4-segment
recording); every clean-up mutation was intercepted during capture (PATCH/POST/DELETE on `/api/jobs/…` answered
from the job's own GET), so no capture could change the archive.

---

## 1 · What this is

Today a finished job has an **`Original | Cleaned`** switch in the transcript toolbar (`Text` group) plus a
**Show changes** toggle: one column at a time, the other copy is a click and a scroll away, and there is no way to
see *which* model produced the cleaned text or to clean up **again with a different model** without going to
System → Wording (a global setting).

Who uses it: the owner, on the laptop (2560, 8 GB 4070) and on the phone (390). The task at a glance changes from
*“show me the cleaned text”* to **“does this copy agree with the original, which model made it, and how do I try
another model?”**

The rule the whole page follows, and the reason it exists:

> **The original transcript is never changed. A clean-up is a second copy.**
> The page shows both, aligned line by line, and names the model that produced the copy at the moment it ran —
> not the model that happens to be selected now.

## 2 · The page — one route, one card (46a)

- Route **`#/cleanup/{id}`**, a sibling of `#/compare/{id}` (Compare's card, grid, diff and toolbar are reused —
  `.page > .card.cmp`, `.ch.cmph`, `.cstrip`, `.ctool`, `.cgrid/.crow/.ctag`, `.dw`, `.clab`, `.foot`, `.cprog`,
  `.cstart`, `.cunote`, `.seg`). New classes are prefixed `cp` / scoped to `.cpair`.
- One **grid row holds both cells**, so “scroll together” and “this line matches that line” are structural, not a
  sync effect. Rows are paired by **`idx`**, never by start time.
- No third `Both` segment state, and the old `Original | Cleaned` switch is **not** repeated on this page — this
  page *is* both. On the job page the switch stays for reading/exporting one copy (unchanged behaviour).

## 3 · Layout — desktop (2560 × 1440, measured)

```
← planning sync.m4a   1 min 12 s · 12 lines            MODEL [Built-in · Qwen3.5-2B ▾]  [✨ Clean up again] [⋯]
──────────────────────────────────────────────────────────────────────────────────────────────────────────────
Cleaned by Built-in · Qwen3.5-2B · 2.4 s · 26 Oct, 09:42 │ 7 of 12 lines changed · 13 words │ no line dropped │
same transcript, two versions │ 3 runs on this transcript
──────────────────────────────────────────────────────────────────────────────────────────────────────────────
[All lines | Only differences (7)]  word original only  word cleaned only    [Original] Copy Download  [Cleaned] Copy Download
──────────────────────────────────────────────────────────────────────────────────────────────────────────────
TIME   Original  large-v3                          │  Cleaned  Qwen3.5-2B
00:00  Okay, so, um — this is the Q3 planning …  │  Okay, so, um — this is the Q3 planning session for the Qimam Platform.
…
──────────────────────────────────────────────────────────────────────────────────────────────────────────────
The original transcript is never changed — a clean-up is a second copy. …
```

- Card **2284 px** wide (a plain `.page` with no KPI/recorder row, exactly like Compare); today's job card is
  1930 px. Header 2282 × 44, strip 39, toolbar 54, grid 573 (column header 39, rows 45), footer 38 —
  **751 px** for the finished state.
- The primary action sits **top-right of the card** (`Clean up again`), with the `⋯` next to it; the page-level
  back arrow is at the top-left. One primary per view.
- The model trigger sits **left of the primary**, labelled `Model` (11 px micro-label), so the choice reads as
  “what will run”, not as a filter on the text.

## 4 · Layout — phone (390 × 844, measured)

- Card 358 px (x = 16), page scrolls (**no inner scroll**): the finished state is **3 000 px** tall for 12 stacked
  rows. `documentElement.scrollWidth = clientWidth = 390` in every captured state — no horizontal scroll.
- Header: back arrow · file name · `1 min 12 s · 12 lines`; then the model trigger **full width** (328 × 30) on
  its own row, then `Clean up again` (flex) + `⋯` (44 × 44) on the next.
- Strip wraps to three lines: `Cleaned by … · 26 Oct, 09:42` ▸ `7 of 12 lines changed · 13 words   no line
  dropped` ▸ `3 runs on this transcript` (`same transcript, two versions` is hidden at ≤ 700).
- Toolbar (356 × 178): the segmented control goes full width (34 px buttons drawn; **40 px approved**, A6), then
  the legend, then **two rows** — `[Original] Copy Download` and `[Cleaned] Copy Download` (34 px buttons drawn;
  **40 px approved**, A6; side chip 72 × 24).
- Each row stacks **time · `Original` label · original text · `Cleaned` label · cleaned text** — one pair, never
  two columns 170 px wide. At ≤ 700 px the column header row is hidden and every cell carries its own
  `Original` / `Cleaned` label (the app's existing `.clab` rule), so a pair stays readable without the header.
- Confirm buttons (`Cancel` / `Clean up again` / `Send and clean up`) are **44 px** (A6). The drawn captures still
  show 34/38 px; the build applies 40/44 and the review images are re-captured after it.

## 5 · The per-run model (46c)

`Model` opens the **shared text-model picker** (the one the Wording card uses) as a 460 px popover,
**right-aligned under the trigger** (x 2020–2480; trigger 172 × 30 at 2308–2480); on a phone it is a **full-bleed
bottom sheet, 390 × 562** (x 0–390, top 282, bottom 844).

- Grouped by source: `LM Studio`, `Ollama`, `Built-in`, `Cloud`, each with a right-aligned state
  (`not running` / `8.0 GB VRAM · fits if Whisper is unloaded` / `asks before every clean-up`).
- A source that is not running is not an empty list: `Start LM Studio, then ↻ Refresh`.
- Rows: name, one sub-line (`on this machine · 2.0 GB`, `not downloaded`, `OpenCode Go · key saved`), a right
  meta (`16k` / `4.4 GB` / `leaves this machine`), `✓` on the current pick, a `suggested` badge on the
  suggested built-in row, and a **greyed, non-selectable** row for a model that cannot run here (e.g. 4B not
  downloaded) — never hidden.
- Footer: `☐ Make it my default` + `↻ Refresh`. **The pick is per run**; `Make it my default` is the only way it
  becomes the global Text model (`PUT /api/textmodel`), and it is off by default. The picker **always opens on the
  saved** Text model, never on the previous run's override (A7).
- Menu (the `⋯` next to the primary): `Delete the cleaned copy` (destructive, `.confirm`, `DELETE …/cleanup`) ·
  `Copy the run log` · `Open the job` — nothing else (A1).
- While a run is in flight the trigger names **the model that run is using** (not the saved choice) and is
  disabled — a second run cannot be started by changing the picker.

## 6 · The approved changes 46a–46i

Each is one independently applicable change; the captures named are CURRENT vs NEW, 2×, light + dark.

| # | Change | States it introduces | Evidence |
|---|---|---|---|
| **46a** | **Both copies on one page instead of a switch.** A dedicated `#/cleanup/{id}` route (Compare's card) with the original left and the cleaned copy right, paired row by row by `idx`. Today: one column at a time, and flipping to Cleaned hides the original. | `done` | `46a-today-*`, `46a-today-flipped-*` |
| **46b** | **The pair itself:** a `TIME │ Original (large-v3) │ Cleaned (<model>)` table with the word diff (`del` in the original, `ins` in the cleaned), `All lines` / `Only differences (n)`, the legend, and **per-side** `Copy` / `Download` (Original or Cleaned — one side at a time, no combined file). | `done`, `onlydiff` | `46b-pair-*` |
| **46c** | **Per-run text model** in the card header: the shared picker over the four sources, one run only, optional `Make it my default`; the cloud needs a confirm on **every** run. | `picker`, `confirm-cloud` | `46c-picker-*`, `46i-phone-picker-*` |
| **46d** | **Attribution strip + stale reasons.** `Cleaned by <source> · <model> · <sec> · <date>` and `n of N lines changed · m words`, plus `· 2 parts kept as heard` when some batches failed (A4); the three stale reasons (edits, hidden lines shown, transcript swapped) each get their own sentence, an edited line keeps an amber rule + `edited` on the **original** side, and **`3 runs on this transcript`** (current run included, A5) opens the run log (newest 10 of all retained runs, A3). | `stale-edits`, `stale-filter`, `notready`, `runs` | `46d-attribution-*` |
| **46e** | **A run you can watch and stop, without losing the copy.** Progress + batch count + `Stop`; a **re-run keeps the previous copy on screen** until the new one is ready; `Stop` is non-destructive. | `running`, `running-again`, `confirm-reclean` | `46e-running-*` |
| **46f** | **A failed re-run must not claim the previous copy.** The failure line names the run that failed **and** the model that actually made the copy below; the copy and its attribution stay. | `failed`, `failed-again` | `46f-failed-*` |
| **46g** | **A swapped transcript is a banner, not a silently misaligned grid.** When a variant replaced the transcript, the grid is replaced by one explanation + `Clean up again`. | `stale-transcript` | `46g-swapped-*` |
| **46h** | **Phone:** stacked pairs, full-width model trigger under the title, two action rows for the sides, the page (not the card) scrolls, 390 px wide everywhere; side actions **40 px**, confirm buttons **44 px** (A6). | `done` @390 | `46h-phone-*`, `46-states-390-*` |
| **46i** | **Phone picker** as a full-bleed bottom sheet (390 × 562), searchable, with the same groups and `Make it my default`. | `picker` @390 | `46i-phone-picker-*` |

Order of work: **46a + 46b** (route, grid, per-side actions) → **46c** (override) → **46d** → **46e** →
**46f** → **46g** (backend invalidation) → **46h** (CSS) → **46i** (sheet CSS).

## 7 · States and exact copy

| State | What is on screen |
|---|---|
| `done` | Strip + toolbar + grid + footer; header primary `Clean up again`. |
| `onlydiff` | The same grid with only the changed rows (`Only differences (7)` pressed). |
| `picker` | The model popover/sheet open over the card; trigger `aria-expanded=true`. |
| `nocopy` | Start block + header primary `Clean up transcript`; no strip, no grid. |
| `running` | Progress block only (no grid), trigger naming the run's model, `Stop`. |
| `running-again` | Progress **above** the strip + previous grid; sub-line says the copy stays. |
| `failed` | Start block in error tone + `Try again` / `Change model`; no strip. |
| `failed-again` | Error note under the strip + the previous grid and **its** attribution. |
| `stale-edits` | Info note + `edited` marks on the original side of the changed lines. |
| `stale-filter` | Info note only (the copy does not cover the lines that were hidden). |
| `stale-transcript` | Banner instead of the grid; one primary `Clean up again`. |
| `confirm-reclean` | `confirm` note above the grid with `Cancel` / `Clean up again`. |
| `confirm-cloud` | `ask` note above the grid with `Cancel` / `Send and clean up`. |
| `notready` | Error note: the copy's model is no longer on this machine + `Choose a model`. |
| `runs` | The run-log popover under `3 runs on this transcript`. |
| `empty` | `This recording has no transcript, so there is nothing to clean up.` + `Back to the transcript`. |
| `notfound` | `Job not found` + `It may have been deleted.` + `Open History`. |
| `loading` | `Loading the cleaned text…` with a spinner (no skeleton, no empty grid). |

### Copy (exact strings, as drawn)

**Header** — back button `aria-label="Back to the transcript"`; `Model` (micro-label); trigger
`aria-label="Text model for the clean-up: <model>, <source>"`; primary `Clean up again` / `Clean up transcript`;
`⋯` `aria-label="Clean-up options"`.

**Strip** — `Cleaned by Built-in · Qwen3.5-2B` · `2.4 s` · `26 Oct, 09:42` ¦ `7 of 12 lines changed` ·
`13 words` ¦ `no line dropped` ¦ `same transcript, two versions` (desktop only) ¦ `3 runs on this transcript`.

- When `failed_batches > 0` the strip appends **`· 2 parts kept as heard`** (A4) and the page keeps the existing
  warning note; a partly-failed copy is never shown as a full clean-up. This is a variant of `done`, not a new
  state: no extra block, no extra colour.
- The run counter **includes the current run** (A5): the popover's first row is the copy on screen, marked `kept`.

**`⋯` menu** — `Delete the cleaned copy` · `Copy the run log` · `Open the job` (A1).

**Job page (the entry point, A8)** — the `Text` group's **`Cleaned`** side gains `Open side by side ↗`; the job
page's `⋯` menu gains `Clean up again`. Both open `#/cleanup/{id}`. The `Original / Cleaned` switch stays as it is.

**Toolbar** — `All lines` · `Only differences (7)` · legend `word original only` / `word cleaned only` ·
`[Original]` `Copy` / `Download` · `[Cleaned]` `Copy` / `Download`
(`aria-label`s: `Copy the original text`, `Download the original as .txt`, `Copy the cleaned text`,
`Download the cleaned text as .txt`).

**Column headers** — `Time` · `Original` + `large-v3` · `Cleaned` + `Qwen3.5-2B`.

**Footer** — `The original transcript is never changed — a clean-up is a second copy. Copy and Download above take
the side you pick; exports on the transcript page follow the Original | Cleaned switch.`

**Notes**

- edits — **`3 lines edited since this clean-up.`** `The original keeps your edits; this copy is out of date.`
- hidden lines — **`2 hidden lines were shown after this clean-up.`** `The cleaned text doesn't cover them.`
- failed re-run — **`Cleaning up with LM Studio · qwen2.5-7b failed.`** `The copy below is still from Built-in ·
  Qwen3.5-2B.` + `Try again` · `Change model` · dismiss
- model gone — **`Qwen3.5-2B isn't on this machine any more.`** `The copy below was made with it. Pick another
  model, or download it in System → Wording.` + `Choose a model` · dismiss
- re-clean — **`Clean up again with Qwen3.5-2B?`** `The cleaned text is replaced. The original stays.` +
  `Cancel` · `Clean up again`
- cloud — **`Send 12 lines (905 characters) to OpenCode Go · deepseek-v4.1-flash?`** `The text leaves this
  machine.` + `Cancel` · `Send and clean up`

**Progress** — `Cleaning up with Qwen3.5-2B…` (first run) / `Cleaning up with LM Studio · qwen2.5-7b…` (re-run) ·
`43%` · `3 of 7 batches` · `Stop`; sub-line first run `The original transcript stays as it is; nothing is replaced
until the clean-up finishes.`, re-run `The copy below was made by Built-in · Qwen3.5-2B and stays until the new one
is ready.`

**No copy yet** — `Cleaning up fixes names, terms, capitalisation and punctuation. It never rewrites the meaning,
and the original transcript stays exactly as it is.` / `Built-in · Qwen3.5-2B is selected. Change it with Model
above; the clean-up runs here on this machine.`

**First run failed** — `The clean-up failed: the text model stopped answering.` (role=alert) / `The original
transcript is unchanged — nothing was replaced, and exports still use it.` + `Try again` (primary) · `Change model`.

**Transcript swapped** — `The transcript was replaced after this clean-up.` / `The copy in this job was written
from the previous transcript (Large-v3) by Built-in · Qwen3.5-2B on 26 Oct, 09:42, so its lines no longer line up
with the one you have now. The original is safe — only the copy is out of date.` + `Clean up again`.

**Run log** — title `Runs on this transcript`; rows `26 Oct, 09:42` · `Qwen3.5-2B` · `Built-in` · `kept · 7 lines`
/ `25 Oct, 21:10` · `qwen2.5-7b` · `LM Studio` · `failed · no answer` / `24 Oct, 18:03` · `Qwen2.5-3B` ·
`Built-in` · `replaced`. Every run is kept for the life of the job (A3); the popover shows the **newest 10** and
names the total.

**Picker** — title `Text model`; `aria-label="Text model for this clean-up"`; close `aria-label="Close"`; search
`Search models…` + `↑↓ Enter Esc`; groups `LM Studio` · `Ollama` · `Built-in` · `Cloud`; footer `Make it my
default` · `↻ Refresh`.

## 8 · Interactions

- **Picker** — opens on click/`Enter`; `↑`/`↓` move, `Enter` picks, `Esc` closes and returns focus to the trigger;
  search filters by model name and hides a group with no match; a greyed row is skipped by the keyboard; pick →
  focus returns to the trigger and the trigger shows the new `source · model`.
- **Clean up (again)** — with no copy: starts immediately (cloud → confirm first). With a copy: always asks
  (`confirm-reclean`), including a re-run with the **same** model; `Esc` cancels, focus returns to the primary.
- **Cloud** — the confirm is asked on **every** run, never remembered; its numbers are computed from the current
  transcript (`12 lines (905 characters)`).
- **Stop** — `POST /api/jobs/{id}/cleanup/cancel`; the run stops, the **previous copy stays** and keeps its
  attribution; the strip then shows its normal line (nothing claims the stopped run).
- **Copy / Download** — per side: `?cleaned=0` / `?cleaned=1`; `Copy` copies the whole side as plain lines
  (timestamps off, matching the transcript's copy behaviour); `Download` writes `…_original.txt` /
  `…_cleaned.txt`.
- **Only differences** — a segmented button pair with `aria-pressed`; remembered **per browser** for this page
  only (A7), never in the URL, and never on the job page's `Show changes` toggle.
- **Run log** — a popover under the link (fixed bottom sheet at ≤ 700 px); `Esc` and an outside click close it;
  newest 10 rows of the retained runs (A3).
- **`⋯` menu** — `Delete the cleaned copy` (destructive; same `.confirm`, then `DELETE …/cleanup`, and the page
  falls back to the `nocopy` state) · `Copy the run log` · `Open the job` (A1). `Esc` closes it; focus returns to
  the trigger.
- **Job page → this page** — `Open side by side ↗` on the `Cleaned` side and `Clean up again` in the job page's
  `⋯` menu both open `#/cleanup/{id}` (A8).
- **Keyboard reach** — every row action, the toggle, the strip link and the primary are tabbable in reading
  order; the grid is `role="table"` with `row`/`cell`, so a screen reader reads a pair as one row.

## 9 · Data contract the page assumes

> The per-run override is **not in the API today**; it ships with this change. Everything else already exists.

1. **Route** `#/cleanup/{id}`; the page reads `GET /api/jobs/{id}` (segments + `cleanup`) and
   `GET /api/jobs/{id}/cleanup`; polls while `status = running`.
2. **Start with a per-run model** — `POST /api/jobs/{id}/cleanup` body
   `{source?, model?, provider_id?, confirm_cloud?}`. The override is **per run and never writes** the global Text
   model setting; `base_url` is refused per run (`422`); a probe happens only when an override is sent;
   `Make it my default` → `PUT /api/textmodel`.
3. **One cleaned copy + a metadata-only run log.** A re-run **replaces** the copy (after the confirm); the run log
   keeps one row per attempt: `at`, `source`, `model`, `outcome` (`kept` | `failed` | `replaced`), `lines`, `error`.
   No previous cleaned text is kept. Every run is retained for the life of the job and **cascade-deleted with it**
   (A3); the API returns the newest 10 plus the total, the page prints `3 runs on this transcript` (A5) and
   `· 2 parts kept as heard` when `failed_batches > 0` (A4). The strip's producer fields are **frozen at run time**
   (`model_label`), so a later settings change never rewrites the attribution of an existing copy.
4. **Cancel** — new `POST /api/jobs/{id}/cleanup/cancel`: stops the task, **keeps** the current copy and its
   attribution. Today the only stop is `DELETE …/cleanup`, which also deletes the previous copy.
5. **Stale reasons** — `edits` (already stored as `status="stale"` + `lines_edited`), `filter` (hidden lines were
   shown after the copy) and `transcript` (a variant swap). The page needs `stale_reason` + a count; a
   `transcript` swap replaces the grid with the banner instead of showing a misaligned one.
6. **Exports** — unchanged: `?cleaned=0|1` (absent = the job's stored `cleanup_mode`), cleaned files suffixed
   `_cleaned`. **`/v1`, the OpenAI-compatible routes and MCP read the original only, always** (A2) — they never
   return the cleaned copy, whatever `cleanup_mode` says. The page's footer only promises that the *transcript
   page's* exports follow the `Original / Cleaned` switch.
7. **Three pre-existing defects this change must fix, not inherit** (found in the code while reading it):
   - a **failed re-run** overwrites the row's `provider`/`model` at start while keeping the old `segments`
     (`cleanup.py` `start()` / `_fail()`), so the stored copy is misattributed — exactly the state 46f draws;
   - a **transcript swap** (`variants.use`) rewrites `segments` and never touches `cleanups`, leaving a `done`
     copy whose `idx` alignment is wrong — 46g's banner has no trigger today;
   - the only way to **stop** a run (`DELETE …/cleanup`) also deletes the previous good copy — 46e needs
     `cancel`.

## 10 · Measurements (real console, 2×)

| | 2560 × 1440 | 390 × 844 |
|---|---|---|
| Card | 2284 × 751 (done); header 44, strip 39, toolbar 54, grid 573, footer 38 | 358 × 3 000 (done, 12 rows) — page scrolls |
| Today's job card, same screen | 1 930 × 515.7 (the real 4-line recording used as CURRENT) | 358 × 941 |
| Grid row / column header | 45 / 39 px | stacked pair; column labels repeated per row |
| Stale note | 2 282 × 45 | wraps (not measured separately) |
| Model trigger | 172 × 30, right of the title, left of the primary | 328 × 30, own row, full width |
| Picker | 460 × 401 at x 2 020–2 480 (right-aligned to the card) | 390 × 562, x 0–390, y 282–844 (bottom sheet) |
| Toolbar @390 | — | 356 × 178 (two action rows) |
| Phone action sizes | — | **40 px** side buttons + segmented control, **44 px** confirm buttons (A6; the drawn captures show 34/38 px and are re-captured after the build) |
| Horizontal scroll | 2 560 = 2 560 | **390 = 390** in every captured state |

`.cunote` tones used by the notes already exist in the app (`info`, `err`, `confirm` = red-soft, `ask` =
amber-soft). **Contrast:** no new text pair is introduced except the `edited` label — `--amber` on `--surface`
computes to **5.43 : 1** light (`#b54708` on `#ffffff`) and **10.7 : 1** dark (`#fbbf24` on `#121722`), so it
passes AA at 10.5 px/600; the amber rule is redundant with the label, so colour is never the only signal.

## 11 · The eight answers — approved 2026-10-26

All eight follow-up items were answered **exactly as recommended**; nothing is open. Full wording in
`p46-cleanup-pair-decisions.md` §“The eight answered items”.

| # | Answer |
|---|---|
| A1 | `⋯` = `Delete the cleaned copy` · `Copy the run log` · `Open the job` |
| A2 | `/v1`, OpenAI-compatible and MCP read the **original only**, always |
| A3 | Keep **every** run for the life of the job (cascade-deleted with it); the popover shows the newest 10 and names the total |
| A4 | Partial failure appends `· 2 parts kept as heard` to the strip |
| A5 | Run counter = **`3 runs on this transcript`** (includes the current run) |
| A6 | Phone: **40 px** side actions + segmented control, **44 px** confirm buttons |
| A7 | `Only differences` remembered per browser; the picker always starts from the saved Text model |
| A8 | Job page: `Open side by side ↗` on the `Cleaned` side + `Clean up again` in its `⋯` menu |

Everything else in this spec is unchanged, and the only copy deltas against the drawings are A4 and A5.

## 12 · Implementation checklist (frontend unless marked)

**Web**
- [ ] `web/src/lib/router.ts`: add `"cleanup"` to `Page`, parse `#/cleanup/:id`, `hrefFor.cleanup(id)`.
- [ ] `web/src/components/Shell.tsx`: `TITLES.cleanup = ["Clean up", "/ cleaned vs original"]` + nav/sidebar
      behaviour (the page is not a nav item).
- [ ] `web/src/App.tsx`: `{route.page === "cleanup" && route.jobId && <CleanupPage jobId={route.jobId} />}`.
- [ ] New `web/src/pages/CleanupPage.tsx`: header, strip, toolbar, grid, footer, all 18 states; reuse
      `.card.cmp` classes (no new card shape).
- [ ] Reuse `web/src/lib/compare.ts` (`alignRows`, `summarize`, `Tok`) for the pair + word diff; do **not** write a
      second differ. Rows keyed by `idx`.
- [ ] Reuse `web/src/lib/cleanup.ts` (`normaliseCleanup`, `diffOf`, `cloudAskText`, `failureText`,
      `cleanupProgress`) and add `staleReason`, `runs` normalisers.
- [ ] `web/src/components/ModelPicker.tsx` → `ModelCombo` inside a `cpick` trigger + `pkwrap` popover (460 px
      desktop, full-bleed sheet ≤ 700 px); `Make it my default` calls `PUT /api/textmodel`; the per-run pick goes
      only in the start body.
- [ ] `web/src/api/client.ts`: `startCleanup(id, {source, model, provider_id, confirm_cloud})`,
      `cancelCleanup(id)`, `getRuns(id)`.
- [ ] `web/src/api/types.ts`: `CleanupRun`, `TextModelPick`, `stale_reason`, and the extended `Cleanup`.
- [ ] Per-side `Copy` / `Download` using the existing transcript helpers + `?cleaned=0|1`.
- [ ] **Window the pair** for long jobs (reuse `Transcript.tsx`'s windowing — `Compare.tsx` renders every row and
      would jank at ~700 pairs).
- [ ] Scope the note styles to `.cpair .cunote` (the global `.confirm` panel must not restyle them).
- [ ] `⋯` menu: `Delete the cleaned copy` (confirm → `DELETE …/cleanup` → the page drops to `nocopy`),
      `Copy the run log`, `Open the job` (A1).
- [ ] Strip: `3 runs on this transcript` (includes the current run) and `· 2 parts kept as heard` when
      `failed_batches > 0` (A4, A5); run-log popover shows the newest 10 + the total (A3).
- [ ] `Only differences` persisted per browser for this page; the picker always initialises from the saved Text
      model (A7).
- [ ] Job page (`web/src/components/ExportBar.tsx`, the `tgrp-text` group): `Open side by side ↗` on the `Cleaned`
      side + `Clean up again` in the job page's `⋯` menu, both to `#/cleanup/{id}` (A8; the `Original / Cleaned`
      switch stays).
- [ ] Phone CSS (≤ 700): trigger full row, primary + `⋯` row, seg full width, two side rows, stacked pair rows,
      sheet over the viewport, no horizontal scroll; side actions + seg **40 px**, confirms **44 px** (A6).

**App (backend)**
- [ ] `app/src/whisper_app/cleanup.py`: `CleanupRequest` gains `source`, `model`, `provider_id`; resolve the
      override for this run only; refuse `base_url` (`422`); probe only when an override is sent.
- [ ] `app/src/whisper_app/cleanup.py`: freeze `model_label` (source + model + `sec` + `at`) per run; never rewrite
      it on a re-run until that run succeeds.
- [ ] `app/src/whisper_app/cleanup.py` + `db.py`: `cleanup_runs` (metadata only) written at start/finish/fail/cancel;
      **kept for the life of the job, cascade-deleted with it**; `GET …/cleanup` returns the newest 10 + the total
      (A3).
- [ ] `app/src/whisper_app/cleanup.py`: `POST /api/jobs/{id}/cleanup/cancel` — stop, keep the copy + attribution.
- [ ] `app/src/whisper_app/cleanup.py`: `_fail()` keeps the previous copy's producer fields; `start()` no longer
      overwrites them before the run succeeds.
- [ ] `app/src/whisper_app/variants.py` `use()`: invalidate the cleaned copy (`stale_reason="transcript"` + `stale`
      in the job payload) — the page must never show a misaligned pair.
- [ ] Filter change → `stale_reason="filter"` when lines that the copy did not cover become visible.
- [ ] `GET /api/jobs/{id}/cleanup` → add `runs[]` (newest first) and `stale_reason`.
- [ ] **No change** to `/v1`, the OpenAI-compatible routes or MCP: they keep reading the original only, whatever
      `cleanup_mode` says (A2) — add a regression test rather than code.

**Tests**
- [ ] Start with an override does not change `PUT /api/textmodel`'s stored value (and `Make it my default` does).
- [ ] `base_url` in a per-run override → `422`.
- [ ] Cancel keeps the previous copy, its `model_label` and its `mode`; a cancelled first run leaves no copy.
- [ ] Failed re-run: the copy's `provider`/`model`/`sec` are the **old** run's; the run log records the failure.
- [ ] Transcript swap → cleaned copy marked stale with reason `transcript`; the page shows the banner, not the grid.
- [ ] `⋯ → Delete the cleaned copy` removes only the copy (original intact) and the page returns to `nocopy`;
      the run log row records nothing new (A1).
- [ ] Run counter includes the current run; `failed_batches > 0` adds `· 2 parts kept as heard` (A4, A5).
- [ ] `/v1` + MCP still return the **original** text when `cleanup_mode = cleaned` (A2 regression).
- [ ] Run log: every run retained, cascade-deleted with the job, newest 10 returned + total (A3).
- [ ] Web: route parse, all 18 states render their exact copy, picker keyboard (↑↓ Enter Esc), confirm focus
      return, `onlydiff` filter count and its per-browser persistence, picker opening on the saved model, per-side
      copy/download URLs, menu actions, no horizontal scroll at 390 (Playwright).
- [ ] Visual: re-capture CURRENT vs NEW at 2560 and 390, 2×, light + dark, after the build.

## 13 · Files in this change

- `p46-cleanup-pair.md` (this spec), `p46-cleanup-pair-decisions.md` (46a–46i, approved)
- `../changes/46-cleanup-pair.js` — prototype (18 states)
- `../tools/p46-review.cjs`, `../tools/p46-probe.cjs`
- `../review-out/p46-cleanup-pair/`: `46a-today-*`, `46a-today-flipped-*`, `46b-pair-*`, `46c-picker-*`,
  `46d-attribution-*`, `46e-running-*`, `46f-failed-*`, `46g-swapped-*`, `46h-phone-*`, `46i-phone-picker-*`
  (each `-2560-{light,dark}` / `-390-{light,dark}`), `46-states-{1,2}-2560-{light,dark}`, `46-states-390-{light,dark}`,
  `measurements.json`, `_raw/`, `_probe/`
