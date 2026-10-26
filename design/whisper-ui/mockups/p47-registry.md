# #47 Text model · Built-in registry rows — spec (approved 2026-10-26, design only)

> **Approved 2026-10-26.** The owner approved every recommendation in `p47-registry-decisions.md` (47a–47f,
> Q1–Q5 all option **A**). **47g** (Context: presets + `Custom…`, owner addition, same day) is approved too and
> **supersedes the fixed 44f 8K/16K/32K list**. Design only: still no `web/`, `app/`, `worker/` or `dictate/`
> change.

> **Registry decision, 2026-10-26 — Qwen2.5 is dropped.** No `Legacy` group and no 2.5 row anywhere (card,
> picker, downloader). One flat `Current` list: **`qwen3.5-2b` (Suggested)**, `qwen3.5-4b`, `qwen3.5-9b`,
> **`qwen3.8-4b`**, **`qwen3.8-9b`** (community distills, English only, never `Suggested`). The 3.8 rows are
> blocked until thinking suppression ships, then usable with an `experimental` tag. Everything else from
> #47/47g stands. Existing 2.5 installs are migrated (§10c) — the old file is kept until the new model is ready.
> Captures: `47-states-2560/390-*` (the list, the chips, the reasons, 47f) and `47-migrate-2560-*` (the 3.8 rows
> and the migration), light + dark, 2×.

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
| `group` | `"current"` | one group; the field is kept so an older worker cannot break the card, but **no `Legacy` exists** |
| `status` | `"suggested" \| "available"` | drives the `Suggested` chip (the `Legacy` value is gone) |
| `distill` | bool | a community distill: the card prints `Community distill · English only` and never marks it `Suggested` |
| `reasoning` | bool | a thinking model: **blocked** until the strip is shipped, then usable with an `experimental` tag |
| `suggested` | bool | **only ever `true` on a row that is `supported` and allowed on this card**; the worker picks it, the card never scores models |
| `supported` | bool | this worker's llama.cpp can load this architecture |
| `disabled_reason` | string \| null | the backend's own sentence for this row (already shipped for the 7B) |
| `disk_mb` | number \| null | what `Remove from disk` frees (the file on disk, not the loaded peak) |

**Ordering belongs to the worker**: `models[]` arrives in display order — the suggested row first, then the
other usable rows by ascending size, then the blocked rows (`3.5-9B`, `3.8-9B`, and the 3.8 rows while the strip
is missing). The card renders that order and **never sorts**,
just as it never compares `min_total_mb` with `total_mb`.

**What the card must not do:** recompute a band, disable a row the backend allowed, hide a row the backend
listed, or invent a size. Every number on the row is a published field formatted with `fmtGB`.

## 3 · Layout

```
┌ Text model   cleans up and translates a transcript ······························ ● Ready ┐
│ [LM Studio ●][Ollama ○][Built-in ●][Cloud ●]                                              │
│ This card   NVIDIA GeForce RTX 4070 Laptop GPU                                            │
│             8.0 GB VRAM · fits if Whisper is unloaded                                     │
│ Model       [qwen3.5-2b-instruct ⌄]  Suggested         ● Loaded       [Remove from disk] │
│             1.3 GB on disk · 2.3 GB when loaded · llama.cpp                               │
│             Not on this card: 3.5-9B and 3.8-9B need at least 12 GB VRAM — this card has 8.0 GB. │
│             A reasoning model — it writes a thinking block before every line, so it is not  │
│             usable for clean-up yet.                                                        │
│ Context     [16K · +1.1 GB ⌄]                                                             │
└──────────────────────────────────────────────────────────────────────────────────────────┘
```

| Zone | Content | Notes |
|---|---|---|
| `Model` select | every row the backend listed, in its order, in two `<optgroup>`s | a blocked row is `<option disabled>` with its reason as `title` — **and** the reason on the card |
| chip | `Suggested` · `experimental` · nothing | `experimental` only on a community distill that is actually usable (post-strip) |
| right slot | `Download` / `Cancel` / `Retry download` / `● Loaded` / `● Not loaded` / `Remove from disk` | #44b's one-action rule unchanged; Remove is the only addition (47f) |
| facts | `<disk> GB on disk · <loaded> GB when loaded · llama.cpp` | loaded figure at the worker's `n_ctx` |
| distill footnote | `Community distill · English only` | only while the saved row is a distill |
| reasons | one line per **cause** (§4) | three causes at most: too big for this card, a reasoning model without the strip, runtime too old |

**Where the action sits.** Nothing moves: the action slot stays at the right end of the `Model` row, and
`Remove from disk` is the last item on that line, quiet at rest (muted text, no border), red only on hover or
focus. `Test` / `Refresh` stay top-right of the card (#44 answer 7). The card still closes with the footnote and
its bottom padding.

## 4 · The reason lines — one per cause, never one per row

Five rows with two blocked models would mean two identical-looking sentences. The card merges by **cause**:

| Rows blocked | Line on the card |
|---|---|
| 1 row too big | `Not on this card: 3.5-9B needs at least 12 GB VRAM — this card has 8.0 GB.` |
| 2+ rows too big | `Not on this card: 3.5-9B and 3.8-9B need at least 12 GB VRAM — this card has 8.0 GB.` (`short` names, `min_total_mb` / 1000, card = `total_mb`) |
| a 3.8 row while the strip is missing | `A reasoning model — it writes a thinking block before every line, so it is not usable for clean-up yet.` (once, whatever the number of rows) |
| runtime too old, one row | that row's `disabled_reason` verbatim |
| runtime too old, the whole Current group | `This worker's llama.cpp is too old for the Qwen3.5 models — rebuild the worker.` |
| runtime too old, some rows | `This worker's llama.cpp is too old for 4B and 9B — rebuild the worker.` |

Two lines maximum, in that order, in the card's existing muted `11.5 px` sub style. The per-row sentence also
stays in the option's `title`, but it is **never the only place** it appears (the #44b rule).

## 5 · Copy (exact)

| Where | Text |
|---|---|
| Group labels | none — one flat list (the `Legacy` group is gone) |
| Chips | `Suggested` (on `qwen3.5-2b`) · `experimental` (a usable distill) |
| The 4B, when selected | `~4.2 GB at 16K · ~5.8 GB at 32K — too big to keep Whisper resident.` |
| Facts | `2.0 GB on disk · 3.1 GB when loaded · llama.cpp` (`· MLX` on a Mac) |
| Distill footnote | `Community distill · English only` |
| Post-strip note | `Experimental — it may write a short reasoning block before a line; the clean-up drops it.` |
| Too big, 1 row | `Not on this card: 3.5-9B needs at least 12 GB VRAM — this card has 8.0 GB.` |
| Too big, 2+ rows | `Not on this card: 3.5-9B and 3.8-9B need at least 12 GB VRAM — this card has 8.0 GB.` |
| Reasoning, blocked | `A reasoning model — it writes a thinking block before every line, so it is not usable for clean-up yet.` |
| Runtime too old | `This worker's llama.cpp is too old for the Qwen3.5 models — rebuild the worker.` |
| Option text (distill) | `qwen3.8-4b-distill · English only` |
| Migration, kept | `Your old clean-up model (2.0 GB) is kept until this one is ready.` + `Remove from disk` |
| Migration, downloading | `Downloading qwen3.5-4b… clean-ups still use qwen2.5-3b.` |
| Migration, done | `Removed the old model — 2.0 GB freed.` |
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
| 15 | **47g** the row with `Custom…` | select 32K, `Custom…` in the list (captures `47-ctx-*`) |
| 16 | **47g** `Custom…` open, 40K | estimate fits, `Apply` on |
| 17 | **47g** 64K | `needs 10.0 GB — this card has 8.0 GB`, `Apply` off, the 64 stays typed |
| 18 | **47g** 300K on a 256K model | `This model's maximum is 256K.`, `Apply` off |
| 19 | **47g** applied and measured | option `40K (custom) · +5.2 GB`, green measured line |
| 20 | **47g** worker 507 | the old context stays, the worker's sentence + both ways out |
| 21 | **registry** five rows, no `Legacy` | `Suggested` on `qwen3.5-4b`; the two 9B rows blocked (`47-states-2560-*`) |
| 22 | **registry** the merged 9B sentence | `Not on this card: 3.5-9B and 3.8-9B need at least 12 GB VRAM — this card has 8.0 GB.` |
| 23 | **registry** a 12 GB card | nothing is blocked except the 3.8 reasoning pair; the tick is off + why |
| 24 | **3.8 blocked** | `A reasoning model — …` once, the rows listed and greyed (`47-migrate-2560-*`) |
| 25 | **3.8 post-strip** | the same rows selectable, `experimental` chip + note when saved |
| 26 | **3.8 saved** | `Community distill · English only` under the facts, option text `… · English only` |
| 27 | **migration · kept** | `Your old clean-up model (2.0 GB) is kept until this one is ready.` + quiet `Remove from disk` |
| 28 | **migration · downloading** | `Downloading qwen3.5-4b… clean-ups still use qwen2.5-3b.` + progress + `Cancel` |
| 29 | **migration · done** | `Removed the old model — 2.0 GB freed.` |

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
| Card with #47 (5 rows, no Legacy) | 1135 × 503 | 358 × 774 |
| Select / Model row (new registry) | 226 × 30 / 123 px | 330 × 40 / 192 px |
| `Model` row | 98 → **123** px | ~128 → **176** px |
| Select | 176 × 30 (was 164) | 330 × 40 |
| Chip | 60 × 22 (`Suggested`) / 54 × 22 (`Legacy`) | 61 × 24 |
| Row action (`Remove from disk`) | 123 × 28 (the app's `.btn.sm`) | 131 × 36, right-aligned on the status line |
| Confirm strip (47f) | full row width, 1 line + buttons | full row width, sub wraps to 2 lines |
| 47i · the 4B's cost line | one muted-amber line under the facts | wraps to two lines |
| 47g · the Context panel | ≈940 × 96 (full value column) | ≈330 × 150 |
| 47g · the number field | 78 × 30 (`.num-in`) | 96 × 40 |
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

## 10c · The registry change and the 2.5 migration (owner, 2026-10-26)

**List.** One group, five rows, in the worker's order:

| Row | Option text | Chip | On this 8 GB card |
|---|---|---|---|
| `3.5-2b` | `qwen3.5-2b-instruct` | **Suggested** | usable — the one that meets the 32K bar on this card |
| `3.5-4b` | `qwen3.5-4b-instruct` | — (listed, selectable) | usable, but `~5.8 GB` at 32K — too big to keep Whisper resident |
| `3.5-9b` | `qwen3.5-9b-instruct` | — | blocked: `needs at least 12 GB VRAM` |
| `3.8-4b` | `qwen3.8-4b-distill · English only` | — (never Suggested) | **blocked while the strip is missing**; usable + `experimental` after it ships |
| `3.8-9b` | `qwen3.8-9b-distill · English only` | — | blocked by both causes; the card prints both lines |

**The 3.8 rows are honest about what they are.** A community distill is labelled `Community distill · English
only` (a sub-line while it is the saved model, and in the option text so the list shows it). While thinking
suppression is not shipped they are **blocked with one sentence**, listed not hidden:

> `A reasoning model — it writes a thinking block before every line, so it is not usable for clean-up yet.`

Post-strip the same rows are selectable, carry the `experimental` chip when saved, and the card adds
`Experimental — it may write a short reasoning block before a line; the clean-up drops it.` The screens are drawn
both ways (`47-migrate-2560-*`, cells 1–2) so the difference is visible.

**Migration off 2.5.** The old model is *not* in the registry any more, so nothing can be "dead-selected":

| Moment | What the card shows |
|---|---|
| the saved choice was 2.5 | `qwen3.5-4b (Suggested)` is selected, and one quiet line: `Your old clean-up model (2.0 GB) is kept until this one is ready.` — with a quiet `Remove from disk` once the new model is installed |
| while the new model downloads | `Downloading qwen3.5-4b… clean-ups still use qwen2.5-3b.` + the progress line + `Cancel` |
| after the gates | `Removed the old model — 2.0 GB freed.` (green), the row is the normal `qwen3.5-4b` row |

| the saved model is the 4B | one amber line says what it costs at a full window: `~4.2 GB at 16K · ~5.8 GB at 32K — too big to keep Whisper resident.` — it stays selectable, it is just not what the card recommends |

The order matters: **download → gate (Test) → remove**. The card never deletes the working model before a new
one can replace it, and the choice never points at a row that no longer exists.

## 10b · 47g · Context: presets + `Custom…` (owner addition, approved 2026-10-26)

**Supersedes the fixed 44f list** (8K / 16K / 32K, nothing else selectable). The presets stay; a fourth option
`Custom…` lets the owner use the model's own window.

```
Context   [32K · +4.2 GB ⌄]                      ← presets unchanged, then `Custom…`
          Changing the context reloads the model.

Context   [Custom… ⌄]
          ┌──────────────────────────────────────────────────────────────────────────┐
          │ Context size  [ 40 ] K   8K to 256K — this model's own maximum            │
          │ 40K · +5.2 GB (estimated) · fits after Whisper is unloaded                │
          │                                            [ Cancel ]  [ Apply ]          │
          └──────────────────────────────────────────────────────────────────────────┘
          Changing the context reloads the model.
```

| Zone | Content | Notes |
|---|---|---|
| Option | `Custom…` after the presets | the applied value becomes its own option: `40K (custom) · +5.2 GB` |
| Panel | inline in the same `dd` — no modal | one number does not deserve a dialog |
| Field | the app's `.num-in` + a `K` suffix | 78 × 30 desktop, 96 × 40 phone; **no slider** (the app has none) |
| Range hint | `8K to 256K — this model's own maximum` | the worker's `ctx_min` / `native_ctx`, never the card's guess |
| Estimate | `<k>K · +<kv> GB (estimated) · <verdict>` | KV from the measured slope × tokens, plus the model's measured base |
| Verdict | `fits after Whisper is unloaded` · `both models fit` · `needs 10.0 GB — this card has 8.0 GB` | the same bands as 44b; free VRAM **with Whisper unloaded** |
| Actions | `Cancel` · `Apply` | `Apply` disabled when out of range or over the card — the typed number is never corrected |
| Measured | `40K · 5.2 GB measured on this card.` (green) | once the worker has really run at that value |

**Copy (exact).**

| Where | Text |
|---|---|
| Option | `Custom…` · `40K (custom) · +5.2 GB` |
| Panel | `Context size` · `K` · `8K to 256K — this model's own maximum` |
| Estimate · fits (swap band) | `40K · +5.2 GB (estimated) · fits after Whisper is unloaded` |
| Estimate · fits (room band) | `40K · +5.2 GB (estimated) · both models fit` |
| Estimate · too big | `64K · +8.4 GB (estimated) · needs 10.0 GB — this card has 8.0 GB` |
| Out of range | `This model's maximum is 256K.` · `The smallest context is 8K.` |
| Measured | `40K · 5.2 GB measured on this card.` |
| Worker 507 | `Not enough VRAM to load the clean-up model at 46K. Whisper holds 1.5 GB of this card's 8.0 GB.` + `Turn on Unload Whisper` · `Use a smaller context` |
| Buttons | `Cancel` · `Apply` |

**Rules.**

1. **Never clamp.** A number the worker refuses stays in the field; the card says why and leaves `Apply` off.
   The one thing that changes *after* a refusal is the run, not the typed value.
2. **The worker owns the arithmetic.** The card multiplies the published slope by tokens and formats it; it
   never invents a KV cost, a maximum or a verdict.
3. **Estimated vs measured is words, not colour.** `(estimated)` disappears only when the worker republishes
   that value as measured, and a green line then says so.
4. **Two ways out of a 507** — turn on `Unload Whisper` (the existing tick) or pick a smaller context.
5. **The presets do not move.** 8K / 16K / 32K keep their measured costs and their order.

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

**47g — Context: presets + `Custom…`**

- [ ] Worker `/health`: per model `native_ctx` (the model's own maximum) and `kv_mb_per_1k` (the **measured**
      slope, the same number that already costs the presets); per context option `nCtx · kvMb · totalMb ·
      measured|estimated`; and `ctx_min` / `ctx_max` for the saved model.
- [ ] `PUT /api/textmodel {builtin_n_ctx}` accepts anything in `[ctx_min, ctx_max]`; outside → 422 with the
      worker's own sentence (`This model's maximum is 256K.` / `The smallest context is 8K.`). **Never clamp.**
- [ ] A reload that cannot fit returns the existing 507 with the numbers (`Not enough VRAM … at 46K. Whisper
      holds 1.5 GB of this card's 8.0 GB.`); the saved value is **not** changed by the refusal.
- [ ] `vram.ts`: `ctxCustomEstimate(b, model, k)` = `base_mb + k/1024 × kv_mb_per_1k`; `ctxFits(b, totalMb)` uses
      free VRAM **with Whisper unloaded** (`total − whisper_worst`); `ctxRange(b)` from the worker's min/max.
- [ ] `TextModel.tsx`: the `Context` `<select>` gains `Custom…`; the panel (`.p47ctx`) sits in the same `dd` with
      `.num-in` + `K`, the estimate line, `Cancel` / `Apply`; `Apply` is `disabled` when out of range or over the
      card; the applied custom value becomes its own option (`40K (custom) · +5.2 GB`) and drops `(estimated)`
      once the worker publishes it as measured.
- [ ] No slider (the app has none); no modal (it is one number); `Esc` cancels the panel, focus returns to the
      select, `Enter` applies when valid.
- [ ] Phone: select 40 px, panel full width, `.num-in` 96 × 40, estimate wraps, buttons 36 px split,
      `scrollWidth = clientWidth = 390`.

**Tests**

- [ ] 47g: 40K on this 8 GB card → `fits after Whisper is unloaded`, Apply on; 64K → `needs 10.0 GB — this card
      has 8.0 GB`, Apply off, and the typed 64 **stays in the field**.
- [ ] 47g: 300K on a 256K model → `This model's maximum is 256K.`, Apply off.
- [ ] 47g: a 507 on apply keeps the previous context and shows both ways out.
- [ ] 47g: after one real load at the custom value the label loses `(estimated)` and the green line appears.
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
