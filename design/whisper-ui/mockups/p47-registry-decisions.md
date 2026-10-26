# #47 decisions — Text model · Built-in registry rows

Separate file on purpose: `../decisions.md` is written by another designer for other stages.
Mirrored into `../decisions.md` as short rows under “#47 — approved 2026-10-26”.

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
