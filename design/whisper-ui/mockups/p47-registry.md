# #47 Text model · Built-in registry rows — spec (approved 2026-10-26, design only)

> **Approved 2026-10-26.** The owner approved every recommendation in `p47-registry-decisions.md` (47a–47f,
> Q1–Q5 all option **A**). Design only: still no `web/`, `app/`, `worker/` or `dictate/` change.

> **Renumbered.** This mockup was first drawn as **#46**. The owner assigned #46 to the *Cleaned vs Original
> side-by-side view*, so everything here is **#47** (`p47-*`, `47a–47f`, `review-out/p47-registry/`). No image
> was sent before the rename, so nothing was re-sent.

P3.8 / #44 follow-up · **extends #44, supersedes nothing.** #44a–#44f stay exactly as approved (This card row,
bands, swap tick, download slot, context selector, error copy, phone rules). This change touches **one row** of
that panel — `Model` — because the built-in model list is no longer two hard-coded Qwen2.5 entries.

Design only: `web/`, `app/` and `worker/` are untouched, nothing was restarted, nothing committed.

| | |
|---|---|
| Spec | this file |
| Decisions | `p47-registry-decisions.md` (#47a–#47f + owner questions) |
| Sheet | `p47-registry.html` (self-contained; tokens, rows, copy, measurements) |
| Prototype | `../changes/47-registry.js` — injected into the real `#tmcard` (System → Wording) |
| Captures | `../review-out/p47-registry/` — 2× device pixels, light + dark, composed 1:1 (never downscaled) |
| Tools | `../tools/p47-registry-review.cjs` (CURRENT/NEW + state grids), `../tools/p47-probe.cjs` |

**Sample data.** The card, the GPU (`NVIDIA GeForce RTX 4070 Laptop GPU`), `8.0 GB VRAM`, Whisper's figures and
the two Qwen2.5 rows are **real** (read from `/api/textmodel` at capture time). Every **Qwen3.5** row is sample
data from the registry proposal: `2.6 / 1.2 / 5.3 GB` on disk, `3.7 / 2.3 / 6.6 GB` when loaded at **16K**.
The sheet pins the card to the built-in model's 16K default so the rows are comparable; **the live card is
currently on 32K**, which is why today's 3B row reads `4.3 GB when loaded` and the sheet's reads `3.1 GB`.

---

## 1 · What this is

One row inside the existing **Text model** card (`System → Wording`), Built-in source. Today it is a two-option
`<select>` (`qwen2.5-3b-instruct`, `qwen2.5-7b-instruct`) plus a facts line and the 7B reason. The registry now
has five rows across two generations with three meanings — *suggested for this card*, *legacy but fine*, and
*cannot run here* — and the row has to show that without a paragraph and without moving the choice.

Who uses it: the owner, on the laptop (8 GB RTX 4070) and on the phone. The question at a glance changes from
*“3B or 7B?”* to *“which clean-up model is right for this card, and is the one I have still supported?”*

## 2 · The rule — the worker decides, the card renders

New/changed fields per row of `builtin.models[]` (the existing `id · label · quant · size_bytes · peak_mb ·
kv_mb · min_total_mb · installed · download` stay):

| Field | Type | Meaning |
|---|---|---|
| `key` | string | what `PUT /api/textmodel {builtin_model}` and the download route take (`"3b"`, `"3.5-4b"`). **Explicit** — the card never parses a label to find a family |
| `short` | string | the name used in a merged reason line (`"9B"`, `"7B"`) |
| `group` | `"current" \| "legacy"` | which `<optgroup>` it belongs to (`Current` = Qwen3.5, `Legacy` = Qwen2.5) |
| `status` | `"suggested" \| "legacy" \| "available"` | drives the chip and the legacy footnote |
| `suggested` | bool | **only ever `true` on a row that is `supported` and allowed on this card**; the worker picks it, the card never scores models |
| `supported` | bool | this worker's llama.cpp can load this architecture |
| `disabled_reason` | string \| null | the backend's own sentence for this row (already shipped for the 7B) |
| `disk_mb` | number \| null | what `Remove from disk` frees (the file on disk, not the loaded peak) |

**Ordering belongs to the worker**: `models[]` arrives in display order — the suggested row first, then the
other usable rows by ascending size, then the blocked rows. The card renders that order and **never sorts**,
just as it never compares `min_total_mb` with `total_mb`.

**What the card must not do:** recompute a band, disable a row the backend allowed, hide a row the backend
listed, or invent a size. Every number on the row is a published field formatted with `fmtGB`.

## 3 · Layout

```
┌ Text model   cleans up and translates a transcript ······························ ● Ready ┐
│ [LM Studio ●][Ollama ○][Built-in ●][Cloud ●]                                              │
│ This card   NVIDIA GeForce RTX 4070 Laptop GPU                                            │
│             8.0 GB VRAM · fits if Whisper is unloaded                                     │
│ Model       [qwen2.5-3b-instruct ⌄]  Legacy             ● Not loaded   [Remove from disk] │
│             2.0 GB on disk · 3.1 GB when loaded · llama.cpp                               │
│             Still works — kept for older installs.                                        │
│             Not on this card: 9B and 7B need 16 GB VRAM — this card has 8.0 GB.            │
│ Context     [16K · +1.1 GB ⌄]                                                             │
└──────────────────────────────────────────────────────────────────────────────────────────┘
```

| Zone | Content | Notes |
|---|---|---|
| `Model` select | every row the backend listed, in its order, in two `<optgroup>`s | a blocked row is `<option disabled>` with its reason as `title` — **and** the reason on the card |
| chip | `Suggested` · `Legacy` · nothing | describes the **selected** row only; 22 px (24 on phone); never a second action |
| right slot | `Download` / `Cancel` / `Retry download` / `● Loaded` / `● Not loaded` / `Remove from disk` | #44b's one-action rule unchanged; Remove is the only addition (47f) |
| facts | `<disk> GB on disk · <loaded> GB when loaded · llama.cpp` | loaded figure at the worker's `n_ctx` |
| legacy footnote | `Still works — kept for older installs.` | only while the saved row is `legacy` |
| reasons | one line per **cause** (§4) | two causes at most: too big for this card, runtime too old |

**Where the action sits.** Nothing moves: the action slot stays at the right end of the `Model` row, and
`Remove from disk` is the last item on that line, quiet at rest (muted text, no border), red only on hover or
focus. `Test` / `Refresh` stay top-right of the card (#44 answer 7). The card still closes with the footnote and
its bottom padding.

## 4 · The reason lines — one per cause, never one per row

Five rows with two blocked models would mean two identical-looking sentences. The card merges by **cause**:

| Rows blocked | Line on the card |
|---|---|
| 1 row too big | the backend's own sentence, verbatim: `9B needs 16 GB VRAM — this card has 12.0 GB.` |
| 2+ rows too big | `Not on this card: 9B and 7B need 16 GB VRAM — this card has 12.0 GB.` (`short` names, `min_total_mb` / 1000, card = `total_mb`) |
| runtime too old, one row | that row's `disabled_reason` verbatim |
| runtime too old, the whole Current group | `This worker's llama.cpp is too old for the Qwen3.5 models — rebuild the worker.` |
| runtime too old, some rows | `This worker's llama.cpp is too old for 4B and 9B — rebuild the worker.` |

Two lines maximum, in that order, in the card's existing muted `11.5 px` sub style. The per-row sentence also
stays in the option's `title`, but it is **never the only place** it appears (the #44b rule).

## 5 · Copy (exact)

| Where | Text |
|---|---|
| Group labels | `Current` · `Legacy` |
| Chips | `Suggested` · `Legacy` |
| Facts | `2.0 GB on disk · 3.1 GB when loaded · llama.cpp` (`· MLX` on a Mac) |
| Legacy footnote | `Still works — kept for older installs.` |
| Too big, 1 row | `9B needs 16 GB VRAM — this card has 12.0 GB.` |
| Too big, 2+ rows | `Not on this card: 9B and 7B need 16 GB VRAM — this card has 8.0 GB.` |
| Runtime too old | `This worker's llama.cpp is too old for the Qwen3.5 models — rebuild the worker.` |
| Variant B only (not recommended) | `A newer model is available for this card.` + `Use qwen3.5-4b` |
| Remove action (47f) | `Remove from disk` |
| Remove confirm (47f) | `Remove qwen2.5-3b from disk?` · `Frees 2.0 GB. Your settings and the choice stay.` · `Cancel` · `Remove` |
| Removed (47f) | `Removed — 2.0 GB freed.` + the slot becomes `Download` |
| Remove blocked, loaded (47f-A) | slot shows `Unload`; line `In memory — unload it to remove it.` |
| Remove blocked, loaded (47f-B) | line `In memory — it unloads 5 minutes after the last clean-up.` |
| Remove blocked, downloading | `Wait for the download to finish.` |

## 6 · States (all drawn; desktop cells 1–14, phone 6)

| # | State | What is drawn |
|---|---|---|
| 1 | **47a** saved = `qwen3.5-4b`, not downloaded | chip `Suggested`, `Download` in the action slot, facts at 2.6 / 3.7 GB |
| 2 | **47b** saved = `qwen2.5-3b` (installed, the daily case) | chip `Legacy`, facts, `Still works…`, merged reason line |
| 3 | **47c** 12 GB card, two blocked rows | `Not on this card: 9B and 7B need 16 GB VRAM — this card has 12.0 GB.`; tick shown off + why (#44c) |
| 4 | **47a** the suggested row installed and loaded | chip + `● Loaded` + `Remove from disk` on one line |
| 5 | **47e** the worker's llama.cpp is too old | the three Qwen3.5 rows listed, greyed, one rebuild sentence; the legacy row still works |
| 6 | **47a** downloading the suggested model | `Cancel` replaces `Download`, progress + `42% · 1.1 / 2.6 GB` under the row, `Test` disabled |
| 7 | **47d** legacy saved, suggested installed | nothing asks you to switch |
| 8 | **47d-B** the rejected variant | one line + `Use qwen3.5-4b` |
| 9 | **47f** installed, idle | `Remove from disk` quiet at the right end |
| 10 | **47f** confirm | `Remove qwen2.5-3b from disk?` / `Frees 2.0 GB. Your settings and the choice stay.` / `Cancel` `Remove` |
| 11 | **47f-A** loaded (recommended) | slot = `Unload`, `Remove from disk` disabled, `In memory — unload it to remove it.` |
| 12 | **47f-B** loaded (alternative) | status `● Loaded`, Remove disabled, `In memory — it unloads 5 minutes after the last clean-up.` |
| 13 | **47f** downloading the model | Remove disabled + `Wait for the download to finish.` |
| 14 | **47f** removed | `Not downloaded` + `Download`, green `Removed — 2.0 GB freed.`, `Test` disabled |

Phone cells: 47a, 47b, 47e, 47f-A, 47f confirm, 47f removed. Every phone cell: `scrollWidth = clientWidth = 390`.

## 7 · Interactions

- **Save on change** (unchanged): picking a row is one `PUT {builtin_model: key}`, no Save button, optimistic
  then rolled back with the backend's sentence on refusal.
- **A blocked row cannot be picked**: it is `disabled` in the list, so the browser skips it with the keyboard
  and announces it as disabled; the reason is visible on the card.
- **The chip never changes the choice.** It is a label, not a button — no “switch to suggested” affordance.
- **Remove** (47f): the row asks once, inline. `Cancel` restores the row; `Remove` is the only red button; `Esc`
  cancels; nothing is deleted until `Remove`. After success the row says `Removed — 2.0 GB freed.` and offers
  `Download`; the saved choice, the context and the swap tick are untouched.
- **Keyboard:** a real `<select>`, a real `<button>`; focus returns to the `Remove from disk` button after
  `Cancel`, and to the row (now `Download`) after a successful removal.
- **No request on mount** beyond `/api/textmodel`; opening the list costs nothing.

## 8 · Measurements (2× captures, 2560×1440 and 390×844)

| | Desktop (2560) | Phone (390) |
|---|---|---|
| Card today (live, 32K) | 1135 × 478 | 358 × 709 |
| Card with #47 (5 rows, 16K) | 1135 × 503 | 358 × 757 |
| `Model` row | 98 → **123** px | ~128 → **176** px |
| Select | 176 × 30 (was 164) | 330 × 40 |
| Chip | 60 × 22 (`Suggested`) / 54 × 22 (`Legacy`) | 61 × 24 |
| Row action (`Remove from disk`) | 123 × 28 (the app's `.btn.sm`) | 131 × 36, right-aligned on the status line |
| Confirm strip (47f) | full row width, 1 line + buttons | full row width, sub wraps to 2 lines |
| Page horizontal scroll | none (`2560 = 2560`) | none (`390 = 390`) |

`fmtGB` divides by 1024, so the 3B at 16K reads `3.1 GB when loaded` here while the #44 table says `3.2 GB`
(measured). Same number, different rounding; the card must keep the app's formatter so it never disagrees with
*Workers & models*.

## 9 · Accessibility

- The state is always **words**: chips, `disabled_reason` lines, `Loaded` / `Not loaded`. Colour is never the
  only signal, and the dots stay `aria-hidden`.
- Grouping is real `<optgroup>` semantics; a disabled `<option>` is announced disabled with its label.
- `Remove from disk` carries `aria-label="Remove qwen2.5-3b-instruct from disk"` — the row's select holds the
  model, a screen-reader user must not have to infer it.
- The confirm is `role="alertdialog"`, `aria-labelledby` → the question, focus lands on `Cancel`, `Esc` closes.
- Contrast: `Suggested` = `--primary` on `--primary-soft` (6.4:1 light, ≥7:1 dark); `Legacy` = `--text-2` on
  `--inset`; the result line uses `--green-ink` (4.83:1 light, 8.28:1 dark); `Remove from disk` at rest is
  `--text-2` (≥10:1) and turns `--red` on hover/focus.
- Targets: select 40 px and the confirm buttons 36 px on phone; the row action is the app's own `.btn.sm`
  (28 px desktop / 36 px phone) because every other row action in the app is that size — deliberately not a
  one-off 32 px (see §11 Q5).
- `<select>` + `<option disabled>` + `title` degrade to plain HTML with no JS.

## 10 · 47f · Remove from disk (owner addition)

The app and worker already delete (`DELETE /api/textmodel/builtin/model?model=<key>`, worker `DELETE /text/model`;
409 while loaded or downloading, 404 when absent). Nothing deletes the saved choice.

- The action appears **only** while the row is `installed` and neither loaded nor downloading.
- The confirm quotes `disk_mb` (fallback `size_bytes`) — **never a client estimate**.
- The loaded state must not be a dead end: the recommended variant puts `Unload` in the row's action slot (the
  app already has `POST /api/textmodel/builtin/unload`), so one click unblocks Remove. Variant B is drawn too.
- After success the worker's own state drives the row: `installed: false`, `Not downloaded`, `Download`.
- Copy decisions: **`Your settings and the choice stay.`** — the model stays the saved choice, so the row keeps
  its chip and offers `Download`; the card never silently switches to another model.

## 11 · Implementation checklist

**Worker / app contract**

- [ ] `worker/cuda/textmodels.py`: make the registry a declarative table with `key`, `short`, `group`, `status`,
      `supported`, `min_total_mb`, `disk_mb`, `revision` + `sha256`; keep Qwen2.5-3B as the default until the
      owner says otherwise (registry-refresh plan, Q2).
- [ ] `supported` comes from the worker's own llama.cpp (`arch` + a capability check), never from a version
      string in the card.
- [ ] `models_info()` emits `key`, `short`, `group`, `status`, `suggested`, `supported`, `disk_mb`,
      `disabled_reason`; `suggested` is set by the worker's policy for this card, not by the app.
- [ ] `PUT /api/textmodel` accepts any `key` the registry publishes (drop `builtin_model in {"3b","7b"}`).
- [ ] `DELETE /api/textmodel/builtin/model?model=<key>` already exists — the app forwards it unchanged.
- [ ] `GET /api/textmodel` → `builtin.models[]` reaches the card unchanged (no re-sorting, no filtering).

**Frontend**

- [ ] `web/src/lib/vram.ts`: add `key · short · group · status · suggested · supported` to `BuiltinModelRow`;
      `chipFor(row)`, `groupOptions(models)` (order preserved), `reasonLines(models, card)` (the §4 merge),
      `legacyNote(row)`, `removeBlockedReason(row, state)`.
- [ ] `TextModel.tsx`: the `Model` `<dd>` renders select + chip + slot + facts + footnote + reasons; the chip is
      a `.pill` and **not** a button.
- [ ] `Remove from disk` → `.btn.sm.rmbtn` (new CSS block) with the inline `.confirm`; `Unload` in the slot for
      the loaded state; `role="alertdialog"`, `Esc`, focus return.
- [ ] Delete the `disabledModelReason()` single-first-match helper — it printed one row's reason as if it
      covered them all.
- [ ] New CSS only: `.p47chip`, `.p47chip.sugg`, `.p47chip.leg`, `.p47lim`, `.p47done`, `.rmbtn`, `.p47conf`.
      Everything else reuses `.kv .sel .pill .sub .tmst .confirm .cbar .btn`.
- [ ] Phone: chips 24 px, select 40 px, `Remove from disk` 36 px right-aligned on the status line, confirm spans
      the row; `scrollWidth = clientWidth = 390`.

**Tests**

- [ ] Group rendering: 5 rows → `Current` (3) + `Legacy` (2), order preserved exactly as published.
- [ ] A row with `supported: false` renders `disabled` and the rebuild sentence appears once, not per row.
- [ ] Two blocked rows → one merged line naming both `short` names and this card's GB.
- [ ] `suggested: true` on a row that is `supported: false` → no Suggested chip (the backend is corrected, not
      the UI).
- [ ] The card never computes a band: grep for `total_mb` comparisons in `vram.ts` returns only formatting.
- [ ] Remove: hidden unless `installed`, disabled while `loaded`/`downloading`, confirm quotes `disk_mb`,
      success flips to `Not downloaded` + `Download`, `Test` disabled.
- [ ] 390 px: no horizontal scroll, chip 24 px, remove 36 px, confirm full width.

## 12 · Open questions

See `p47-registry-decisions.md` — five questions, each with a recommendation.
