# #46 decisions — Cleaned vs Original · pair page + per-run model

Separate file on purpose: `../decisions.md` is written by another designer for other stages.
Mirrored into `../decisions.md` as short rows under “#46 — approved 2026-10-26”.

## Approved 2026-10-26

**The owner approved every recommendation in this file.** No question was left open, nothing was “kept”, and no
item was modified.

- **46a · 46b · 46c · 46d · 46e · 46f · 46g · 46h · 46i** — approved exactly as drawn (**A**).
- **All 8 follow-up questions were answered by the owner on 2026-10-26, exactly as recommended** — the `⋯` menu,
  `/v1`/MCP staying original-only, run-log retention, the partial-failure phrase, the run counter, the phone target
  sizes, the persistence rules and the job-page entry point. See “The eight answered items” below. **Nothing in
  this file is open.**
- The **architect's five API-level recommendations** from the first pass are folded into these cells (one id space,
  the mockup's `a–i`): dedicated route → **46a**, per-run override that never writes the global setting → **46c**,
  one copy + a metadata-only run log → **46d**, a non-destructive **Cancel** → **46e**, per-side `Copy`/`Download`
  → **46b**. Nothing from that pass was dropped or re-decided.
- Settled by the drawn design, so also approved: the **run log is visible** on the page (`3 runs on this
  transcript`, A5), the producer label is **frozen at run time**, the **phone scrolls the page** (no inner scroll),
  a re-run **always confirms** (including with the same model), the **cloud confirm is asked on every run**, and
  the cleaned side is **read-only** while the original keeps its existing line editing.
- Approval is a **design record**: at approval time `web/`, `app/`, `worker/` and `dictate/` were untouched, no
  route, table or endpoint had been added, nothing was deployed, and the per-run override was **not in the API**.
- Spec: `p46-cleanup-pair.md` · Prototype: `../changes/46-cleanup-pair.js` (18 states) ·
  Captures: `../review-out/p46-cleanup-pair/` (CURRENT vs NEW, 2560×1440 and 390×844, 2×, light + dark, composed
  at native pixel width, never downscaled).

## The nine approved changes

| # | Change | Effort | Decision | Why it is right |
|---|---|---|---|---|
| 46a | **One page, both copies.** New route `#/cleanup/{id}` (a sibling of `#/compare/{id}`, Compare's card and grid), original left, cleaned right, paired by `idx`; no third `Both` segment state and no repeat of the `Original / Cleaned` switch on this page. | M | **approved (A)** | A switch can only ever show one copy; a grid row that holds both makes “this line ↔ that line” and “scroll together” structural instead of a synchronisation effect. Pairing by `idx` is the only key that survives a re-run. |
| 46b | **The pair + word diff + per-side actions.** `TIME │ Original (large-v3) │ Cleaned (<model>)`, `del` in the original and `ins` in the cleaned, `All lines` / `Only differences (n)` (remembered **per browser**, A7), the legend, and `Copy` / `Download` per side (`?cleaned=0` or `=1`, `…_original.txt` / `…_cleaned.txt`, no combined file). | M | **approved (A)** | The diff is the point of putting them side by side; per-side export is what makes the page usable without going back to the job page. A combined file would hide which copy the user is exporting. |
| 46c | **Per-run text model.** The shared text-model picker in the card header (four sources, 460 px popover / 390 × 562 bottom sheet), always starting from the **saved** Text model (A7), one run only, `☐ Make it my default` off by default; cloud needs its confirm on **every** run; the trigger names the model **the run uses** while it runs. | L | **approved (A)** | The owner's second half of the request. A per-run choice is the only version that lets you try a model without changing the console's default; `Make it my default` keeps the old convenience as an explicit act. |
| 46d | **Attribution strip + three stale reasons.** `Cleaned by <source> · <model> · <sec> · <at>`, `n of N lines changed · m words`, `no line dropped` (plus `· 2 parts kept as heard` when some batches failed, A4); one sentence per stale cause (edits / hidden lines shown / transcript swapped), edited lines marked on the **original** side with an amber rule + `edited`; **`3 runs on this transcript`** (includes the current run, A5) opens the run log, newest 10 rows of all retained runs (A3). | M | **approved (A)** | “Which model made this?” must be answerable on the page, and it must survive a settings change — hence a frozen label. Stale copies are the normal case after editing; each cause gets its own sentence instead of one vague “out of date”. |
| 46e | **A run you can watch and stop.** Progress + `3 of 7 batches` + `Stop`, a **non-destructive cancel** (`POST …/cleanup/cancel`) and — on a re-run — the previous copy **stays on screen** until the new one is ready; `Clean up again` always confirms first. | M | **approved (A)** | Today the only way to stop a run also deletes the copy you had. Keeping the copy and cancelling the run are two different acts and must not share one button. |
| 46f | **A failed re-run never claims the previous copy.** The error note names the run that failed **and** the model that actually made the copy below; the copy, its strip and its mode stay unchanged. | S | **approved (A)** | This is a real defect today: the row's `provider`/`model` are rewritten at the start of a re-run while the old `segments` remain, so a failed run misattributes a good copy. The page must not repeat that. |
| 46g | **A swapped transcript is a banner.** When a variant replaced the transcript, the grid is replaced by one explanation + `Clean up again`; the copy is marked stale with reason `transcript` instead of being shown misaligned. | S | **approved (A)** | Also a real defect today: `variants.use` rewrites the segments and never invalidates the copy. A misaligned pair is worse than no pair — it looks authoritative. |
| 46h | **Phone.** Stacked pairs (time · `Original` label · text · `Cleaned` label · text), model trigger full width on its own row, primary + `⋯` row, two side-action rows, page scrolls (no inner scroll), 390 px wide in every state; side actions **40 px** and confirm buttons **44 px** (A6). | S | **approved (A)** | Two columns at 390 would give ~150 px of text per side; stacking keeps both copies readable and preserves the pair order. Measured: 358 px card, `scrollWidth = clientWidth = 390`. |
| 46i | **Phone picker** as a full-bleed bottom sheet (390 × 562, y 282–844), searchable, same groups, same `Make it my default`. | XS | **approved (A)** | The 460 px popover cannot fit a 390 px card; the app already uses this bottom-sheet pattern for the local-index drawer and the link dialog. |

Order of work: **46a + 46b** → **46c** → **46d** → **46e** → **46f** → **46g** → **46h** → **46i**.
46f/46g are backend correctness fixes and are worth landing *with* 46a so the new page is never built on the
misattributing path.

## The eight answered items — approved 2026-10-26

These were the follow-up questions. The owner answered **every one exactly as recommended**, so they are decisions
now, not questions. None of them adds a screen: each is one menu, one label, one phrase or a CSS value.

| # | Item | Approved answer | Where it lands |
|---|---|---|---|
| A1 | **`⋯` (“Clean-up options”) menu contents** | `Delete the cleaned copy` (destructive, existing `.confirm` + `DELETE …/cleanup`) · `Copy the run log` · `Open the job`. No other item. | card header `⋯` (46d) |
| A2 | **`/v1`, the OpenAI-compatible routes and MCP** | **Original only, always** — they never read the cleaned copy. The page's footer only promises that the *transcript page's* exports follow the `Original / Cleaned` switch. | backend contract (§9.6) |
| A3 | **Run-log retention** | Keep **every** run for the life of the job, cascade-deleted with it. The popover shows the **newest 10** and names the total (`12 runs on this transcript`). Metadata only — no cleaned text per run. | 46d + `cleanup_runs` |
| A4 | **Partial failure** | Add **`· 2 parts kept as heard`** to the strip when `failed_batches > 0`, and keep the existing warning note. The page never claims a clean copy when parts fell back to the original. | 46d strip copy |
| A5 | **Run counter** | **`3 runs on this transcript`** — it **includes the current run** (the popover lists it as `kept`). The word “earlier” is gone. | 46d strip link |
| A6 | **Phone target sizes** | **40 px** for the per-side `Copy` / `Download` buttons and the segmented control, **44 px** for the confirm buttons (`Cancel` / `Clean up again` / `Send and clean up`). CSS only, no new state. The drawn captures still show 34/38 px and are re-captured after the build. | 46h / 46i |
| A7 | **Persistence** | `Only differences` is remembered **per browser**, for this page only — never in the URL and never on the job page's `Show changes`. The picker **always starts from the saved Text model**, never from the last per-run override. | 46b / 46c |
| A8 | **Job-page entry point** | The `Text` group's **`Cleaned`** side gains **`Open side by side ↗`**, and **`Clean up again`** joins the job page's `⋯` menu — both open `#/cleanup/{id}`. The `Original / Cleaned` switch itself stays. | job page (no new page) |

Nothing else was added or changed by these answers: **46a–46i stay exactly as approved**, and the only copy edits
against the drawings are the run counter (A5) and the partial-failure phrase (A4).

## Build notes — defects/limits the design must fix (not owner questions)

- **Backend (pre-existing, must not be inherited):** failed re-run misattributes the stored copy (`start()`
  writes `provider`/`model`, `_fail()` keeps `segments`); a transcript swap never invalidates the copy
  (`variants.use`); `DELETE …/cleanup` is the only stop and deletes the previous copy. 46f / 46g / 46e cover them.
- **Prototype render inconsistencies** (the design intent is unambiguous, the prototype is not):
  - while a run is in flight the header trigger shows the *saved* source with the *run's* model
    (`Built-in · qwen2.5-7b` in `46e` / `46-states-1` cell 5) — the build must show the **run's** source **and**
    model (`LM Studio · qwen2.5-7b`), and for a first run the model actually picked;
  - in `confirm-cloud` the `⋯` button disappears (`hasCopy` excludes that state) — it must stay;
  - `pickerButton()` takes an argument it ignores and `prog()` has two identical branches — dead code, no copy
    or visual change.
- **Geometry kept on purpose:** the phone sheet is full-bleed (x 0–390) while the card is inset 16 px — measured,
  `scrollWidth = 390`, no overflow.
- **Long transcripts:** `Compare.tsx` renders every row with no windowing. A one-hour meeting is ~700 rows × 2
  cells on this page — the build must window the pair (reuse `Transcript.tsx`'s windowing) or the page will jank
  on the owner's laptop. Not a new visual state; no copy change.
- **`.confirm` collision:** the page’s notes use `.cunote.confirm`, and the app also has a global `.confirm`
  panel (the shipped remove bar renders boxed). Scope the note's rule to `.cpair .cunote.confirm` so the two
  cannot restyle each other.
- **Contrast:** the only new text-on-surface pair is `edited` (`--amber` on `--surface`, 10.5 px/600) —
  computed **5.43 : 1** light, **10.7 : 1** dark; the amber rule duplicates the word, so colour is never the only
  signal.
