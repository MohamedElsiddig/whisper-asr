# #47 decisions — Text model · Built-in registry rows

Separate file on purpose: `../decisions.md` is written by another designer for other stages.
Mirrored into `../decisions.md` as short rows under “#47 — approved 2026-10-26”.

## 47g added — 2026-10-26 (owner)

The owner asked for a **custom Context value** after the #47 approval; it is recorded as **47g** and approved the
same day. It **supersedes the fixed 44f list** (8K / 16K / 32K, nothing else selectable): the presets stay, and a
fourth option `Custom…` uses the model's own maximum. Nothing else in #47 changes.

## Approved 2026-10-26

**The owner approved every recommendation in this file.** No question was left open, nothing was “kept”, and no
item was modified:

- **47a · 47b · 47c · 47e · 47f** — approved exactly as drawn (**yes**).
- **47d** — approved as **A: no prompt** (no “switch?” nag when a Legacy model is saved).
- **Q1 · Q2 · Q3 · Q4 · Q5** — all answered with the **recommended option** (Q1 A, Q2 A, Q3 A, Q4 A, Q5 A), see
  “Answers recorded as approved” below.
- Approval is **design only**: `web/`, `app/`, `worker/` and `dictate/` were not touched, nothing was deployed.
  The registry contents and the llama.cpp bump are still the separate registry-refresh proposal (§“Not in this
  document”), which this approval does not cover.

- Spec: `p47-registry.md` · Sheet: `p47-registry.html` · Prototype: `../changes/47-registry.js`
- Captures: `../review-out/p47-registry/` (CURRENT vs NEW at 2560×1440 and 390×844, 2×, light + dark, composed
  1:1, never downscaled)
- **Renumbered from #46** (the owner gave #46 to Cleaned vs Original). No image was sent before the rename.
- **Extends #44; supersedes nothing.** 44a–44f stay as approved.

## Approved changes — #47a–#47f (owner, 2026-10-26)

| # | Change | Effort | Recommendation | Why |
|---|---|---|---|---|
| 47a | **The rows come from the registry, not from the code.** `models[]` gains `key · short · group · status · suggested · supported · disk_mb`; the card renders the worker's order and never sorts, disables or hides a row itself. `suggested` is only ever true on a row that is supported **and** allowed on this card. The `Model` row grows from 2 to 5 rows: 98 → 123 px at 2560 (card 478 → 503), ~128 → 176 px at 390 (card 709 → 757). | M | **yes** | This is the only way the list can follow Qwen generations without a UI release; it is also what makes the “too big”/“too old” sentences honest. |
| 47b | **Tier, without a second chooser.** A 22 px chip next to the select describes the **selected** row — `Suggested` (primary-soft) or `Legacy` (neutral) — and nothing for a plain row; the list is grouped in two `<optgroup>`s, `Current` then `Legacy`, the suggested row first. The chip is never a button and never changes the choice. | S | **yes** | At 5 rows the select alone cannot say “you are on the old generation”; the chip does, at one line, with no banner and no extra control. |
| 47c | **Blocked rows stay listed, one sentence per cause.** A row this card cannot hold (9B/7B on 8 GB) or this worker cannot load (`supported: false`) stays in the list as a greyed option, and the card prints **one line per cause**: one row → the backend's own sentence; several rows → `Not on this card: 9B and 7B need 16 GB VRAM — this card has 8.0 GB.` / `This worker's llama.cpp is too old for the Qwen3.5 models — rebuild the worker.` Never one line per row (that would be 3 identical sentences). | S | **yes** | Keeps #44b's rule (“disabled **and** the reason on the card”) while staying readable at 5 rows. |
| 47d | **No nag when Legacy is saved.** The legacy row keeps the chip and the footnote `Still works — kept for older installs.`; nothing asks the owner to switch, ever. Variant B (a one-time line + `Use qwen3.5-4b`, drawn as cell 8) is the alternative. | XS | **A — no prompt** | The owner already has 2.5-3B installed and working; a “switch?” line on every visit is noise, and the suggestion is already visible as the first row of `Current`. |
| 47e | **Phone.** Label above the value (free from `.kv` ≤ 700), select full width 40 px, chip 24 px on its own line under the select, action 36 px at the right of the status line, reasons wrap to two lines, confirm spans the row. Measured: card 709 → 757, `scrollWidth = clientWidth = 390`. | S | **yes** | Same geometry as #44e; nothing new to learn. |
| 47g | **Context: presets + `Custom…` (native max).** The `Context` select keeps 8K / 16K / 32K and gains `Custom…`, which opens an inline panel in the same row: the app's own `.num-in` number field + `K`, the range (`8K to 256K — this model's own maximum`), an estimate costed from **this model's measured per-token slope** (`40K · +5.2 GB (estimated) · fits after Whisper is unloaded`), and `Cancel` / `Apply`. Over the card → `64K · +8.4 GB (estimated) · needs 10.0 GB — this card has 8.0 GB` with `Apply` off; out of range → `This model's maximum is 256K.`; the worker's 507 (`Not enough VRAM … at 46K. Whisper holds 1.5 GB of this card's 8.0 GB.`) keeps the previous context and offers `Turn on Unload Whisper` / `Use a smaller context`. **It never clamps** a typed value. Once this card has run at that value it is published as measured and the label drops `(estimated)`. | M | **approved** | The owner asked for it: the built-in models ship with 32K–256K windows and the fixed list threw that away. The cost is one select option, one inline panel and two worker fields (`native_ctx`, `kv_mb_per_1k`) — no new route, no modal. |
| 47i | **Suggested moves to `qwen3.5-2b` (owner, 2026-10-26).** On this card the 4B cannot meet the 32K VRAM bar, so the `Suggested` chip goes to the **2B**, and the select's first row is the 2B. The **4B stays listed and selectable** — never Suggested — with one honest line when it is saved: `~4.2 GB at 16K · ~5.8 GB at 32K — too big to keep Whisper resident.` The migration target is the 2B for the same reason (`Downloading qwen3.5-2b… clean-ups still use qwen2.5-3b.`). | S | **approved** | the recommendation has to be the model that actually fits this card; the 4B is better prose and worse memory. |
| 47h | **Registry refresh — Qwen2.5 dropped (owner, 2026-10-26).** No `Legacy` group, no 2.5 row anywhere; one `Current` list: `qwen3.5-4b` (**Suggested**), `qwen3.5-2b`, `qwen3.5-9b`, `qwen3.8-4b`, `qwen3.8-9b`. The 3.8 rows are community distills: option text `· English only`, card sub-line `Community distill · English only`, never `Suggested`; while thinking suppression is missing they are **blocked with one sentence** (`A reasoning model — it writes a thinking block before every line, so it is not usable for clean-up yet.`), and post-strip they are usable with an `experimental` tag. The merged 9B sentence becomes `Not on this card: 3.5-9B and 3.8-9B need at least 12 GB VRAM — this card has 8.0 GB.` A 2.5 install is migrated: new model selected, old file kept `until this one is ready`, removed after the gates. | M | **approved** | the 2.5 rows are two generations behind and the owner does not want them offered any more; the distills are worth listing but not worth trusting silently. |
| 47f | **Remove from disk** (owner addition). A quiet destructive action at the right end of the row while the model is installed and not loaded/downloading; inline confirm `Remove qwen2.5-3b from disk?` · `Frees 2.0 GB. Your settings and the choice stay.` · `Cancel` / `Remove`; result `Removed — 2.0 GB freed.` and the slot back to `Download`. Blocked: loaded → `Unload` in the slot (variant A) or the reason `In memory — it unloads 5 minutes after the last clean-up.` (variant B); downloading → `Wait for the download to finish.`. Size from `disk_mb`, never a client estimate. | M | **yes, with variant A** | It is the same `.confirm` pattern as the swap tick, it never deletes settings, and variant A turns a 5-minute dead end into one click using a route that already exists (`POST /api/textmodel/builtin/unload`). |

Suggested order: **47a + 47b together** (the select and its labels are one control), then **47c**, then **47f**,
then **47e** (CSS only), then 47d (it is an explicit *non*-change, nothing to build).

## The five questions — answers recorded as approved (2026-10-26)

Each answer is the **recommended** option in bold below; the owner approved the whole set on 2026-10-26.

**Q1 · Where should “Suggested” live? — approved: A**
- **A (recommended, drawn) — APPROVED:** a small chip next to the model box, showing the tier of the model you have
  picked (`Suggested`, or `Legacy` when you are on Qwen2.5). Inside the dropdown, the list is split into `Current`
  and `Legacy` and the suggested row is first.
- **B:** no chip on the card at all — the tier only exists as the group header inside the dropdown. Less noise,
  but you cannot tell at a glance whether your saved model is the old generation.
- **C:** show `Suggested` on the *suggested* row even when you have another model selected (“Suggested: qwen3.5-4b”
  next to the box). Most explicit, but it is a permanent recommendation and reads as a nag.

**Q2 · When your saved model is Legacy, should the card say anything? — approved: A (no prompt)**
- **A (recommended, drawn) — APPROVED:** only the chip `Legacy` and one line, `Still works — kept for older installs.`
  Nothing asks you to switch. (This is also change 47d.)
- **B (drawn as cell 8):** a one-time line `A newer model is available for this card. Use qwen3.5-4b`, which
  disappears once you either switch or dismiss it. More push, needs a “dismissed” setting to remember.

**Q3 · When the model is loaded in memory and you want to remove it — what should the card do? — approved: A**
- **A (recommended, drawn as cell 11) — APPROVED:** the row's action slot becomes `Unload`; `Remove from disk` stays
  greyed with `In memory — unload it to remove it.` One click, then Remove works. Uses
  `POST /api/textmodel/builtin/unload`, which already exists.
- **B (drawn as cell 12):** no new action; `Remove from disk` is greyed and the line says
  `In memory — it unloads 5 minutes after the last clean-up.` Nothing to build, but removal waits up to 5 minutes.

**Q4 · How should the blocked rows be named in the merged sentence? — approved: A (short names)**
- **A (recommended, drawn) — APPROVED:** short names — `Not on this card: 9B and 7B need 16 GB VRAM — this card has 8.0 GB.`
- **B:** full labels — `qwen3.5-9b-instruct and qwen2.5-7b-instruct need 16 GB VRAM…` (unambiguous, one line
  becomes two on a phone).

**Q5 · Button sizes. — approved: A (keep `.btn.sm`)** Row actions in this app are `.btn.sm` (28 px desktop /
36 px phone). Keeping that for `Remove from disk` matches every other row; a 32 px one-off would look heavier than
its neighbours.
- **A (recommended, drawn) — APPROVED:** keep `.btn.sm`.
- **B:** make every row action 32 px (a change to the whole app, not this card).

### Answers at a glance

| Question | Asked | Approved answer |
|---|---|---|
| Q1 | Chip on the card, or tier only inside the dropdown? | **A** — 22 px chip for the selected row + `Current` / `Legacy` groups, suggested row first |
| Q2 | Anything said when a Legacy model is saved? | **A** — chip + `Still works — kept for older installs.`, never a prompt (47d) |
| Q3 | Model loaded in memory when removing | **A** — slot becomes `Unload` (existing route), then `Remove from disk` works |
| Q4 | Names in the merged “Not on this card” sentence | **A** — short names (`9B and 7B`) |
| Q5 | Button size for row actions | **A** — keep `.btn.sm` (28 px desktop / 36 px phone) |

## Not in this document

- The **registry contents themselves** (`Qwen3.5-4B` as the suggested default, the 2B tier, the 9B gate, the
  llama.cpp bump) — that is the registry-refresh proposal with its own seven questions, **still open**. #47 only
  makes the card able to show whatever the worker publishes.
- **Deleting the default model from disk** (`DELETE /api/textmodel/builtin/model` on the row that is the saved
  choice) is allowed by the backend today; this design keeps the choice and offers `Download`, which is what the
  card shows. **Recorded as approved by the 2026-10-26 approval** (no change asked: removal is allowed and the
  saved choice + settings stay).

## Owner answers — 2026-10-26 (registry follow-up)

- **Q1** — the 4B cannot meet the 32K bar on this card: **`3.5-2b` is the `Suggested` row** (47i); `3.5-4b`
  stays listed and selectable with its real cost, never Suggested **on this card**.
- **Q2 = A** — an **explicitly picked un-gated model is selectable with a warning** (`Not tested on this card
  yet — it may be slow or fail.`), not greyed out. Auto-run still refuses an un-gated target (a *migrated*
  choice can never be un-gated).
- **Q3 = `3.5-2b`** — `DEFAULT_ID` **and** the migration target for a saved 2.5 key; 1.2 GiB download, 2.5 GB
  @16K, 3.3 GB @32K, co-resident with Whisper. `3.5-4b` remains available with its cost.
- **Q4 = yes** — `suggested` stays **computed** (largest eligible Current row for the card): on a ≥12 GB card
  `3.5-4b` can become Suggested, on this card it is `3.5-2b`.
- **D1/D3/D4/D6 stand:** hard 507 on `peak_mb` with a warn on `need_mb`; 65 536 context cap; snap down to a
  multiple of 256 with the message; 5 rows.

## Build notes — 2026-10-28 (implementation)

**Build notes, not owner decisions.** These four points differ from the drawn copy as built; each needs an owner
yes/no (recorded here so the mockup and the app can be brought back into line one way or the other).

1. **4B cost numbers are computed, not the drawn pair.** The card reads `base_mb 3170` + `kv_mb_per_1k 64` from the
   registry and shows **~4.1 GB at 16K · ~5.1 GB at 32K**, not the illustrative `~4.2 / ~5.8` in 47i; 47g's
   "measured per-token slope" rule requires computing from the payload, and the 4B slope is **estimated, not
   measured** (only the 2B ran on this card's real GPU).
2. **Range hint says `8K to 64K — the worker's maximum`** (the D3 65 536 cap), not the mockup's
   `— this model's own maximum`.
3. **The 507 sentence shape changed:** shipped as
   `Not enough VRAM for a 64K context: it needs 4822 MB and this card has 3642 MB free after unloading Whisper.`
   instead of 47g's `Not enough VRAM to load the clean-up model at 46K. Whisper holds 1.5 GB of this card's 8.0 GB.`
   — same information, MB rather than GB, and it names the free figure **after** the unload.
4. **Two new 502 sentences** are not in the design: one for a reasoning model that only produced a thinking block
   and one for an empty answer (only reachable on the 3.8 distill rows).

## Owner answers — 2026-10-28 (after the live run)

- **Arabic quality — accepted, no change.** The 2B's rewrite of Egyptian colloquial into MSA (`ممكن تبعت` →
  `يمكنني إرسال`) was not a defect: his test audio mixed a colloquial sentence with an original MSA one, so
  normalising to MSA was correct. **`3.5-2b` stays the Suggested row; no model swap, no prompt change, and no
  chasing colloquial output.**
- **Build notes 1–4 above — keep the computed/truthful wording.** Where the drawn mockup and the shipped sentence
  disagree, the **shipped** sentence wins when it is the truthful one. Each difference stays recorded above; nothing
  is reverted to the drawn copy.

