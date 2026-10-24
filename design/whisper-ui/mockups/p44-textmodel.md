# #44 Text model · Built-in decided by the card's VRAM — spec (proposed, awaiting owner)

P3.8 follow-up · supersedes **D1 = A** (“built-in runs on the Mac only”). Design only; no production file
was touched (`web/`, `app/`, `worker/` untouched, nothing restarted). Owner decisions live in
`p44-textmodel-decisions.md`; the owner's answers override this spec.

| | |
|---|---|
| Sheet | none — the prototype is the deliverable (there is no separate HTML sheet: every capture is the real app) |
| Prototype | `../changes/44-textmodel-vram.js` — injected into the real `#tmcard` (System → Wording) |
| Captures | `../review-out/p44-textmodel/` — 10 sheets, 2× device pixels, light + dark, composed 1:1 (never downscaled) |
| Tools | `../tools/p44-textmodel-review.cjs` (CURRENT/NEW + state grids), `../tools/p44-measure.cjs`, `../tools/p44-current.cjs` |

**Every number in a simulated card is sample data** and is labelled as such in the sheet footnotes. Cells
1–9 and 13 of the state sheet show **this machine**: the live worker's `NVIDIA GeForce RTX 4070 Laptop
GPU`, `8.0 GB VRAM`, Whisper `large-v3-turbo` 1.5 GB (read from `/api/health` at capture time). The 12 GB,
24 GB (Mac) and 4 GB cells are simulated. The shell, cards, tokens and components are the real ones.

---

## 1 · What this is

One source panel inside the existing **Text model** card (`System → Wording`). The card already lists four
sources — **LM Studio · Ollama · Built-in · Cloud** — and this change touches **Built-in only**; the three
other panels stay exactly as shipped in #37.

The question the panel must answer at a glance used to be *“am I on a Mac?”*. It becomes *“does **this
card** have room for a local clean-up model, and what does it cost?”* The old answer was a dead end
(`Built-in runs on the Mac`) on every CUDA machine — including this one, which has a perfectly usable 8 GB
card. On an 8 GB card the clean-up model does fit, because Whisper can step aside for the half-minute the
clean-up runs.

Who uses it: the owner, on the laptop (8 GB RTX 4070) and occasionally on the phone. The task is
*“is the built-in ready, and what will a clean-up cost me?”* — one status, one trade-off, one action.

## 2 · The rule (proposed; the worker decides, the card only renders)

| | Value | Meaning |
|---|---|---|
| Need | **4.5 GB** | the model's own 3.2 GB peak + ~1.7 GB for the runtime and the desktop's reserve |
| `room` | total **≥ 11.5 GB** | Whisper and the clean-up model both stay resident; no swap |
| `swap` | **6.0–11.5 GB** | available **only** with *Unload Whisper while cleaning up*; Whisper's VRAM is released, the model loads, runs, is released, and the next transcription reloads Whisper (~4 s) |
| `off` | total **< 6.0 GB**, or `total − Whisper < 4.5 GB` | not available on this card; LM Studio / Ollama are the way out |
| 7B model | total **≥ 16 GB** | below that the option is listed and disabled, with the reason on the card |

On this machine: 8.0 GB VRAM → `swap` → the tick is offered **on**, Whisper gives back 1.5 GB, and the card
says both in one sentence. Nothing is hardcoded to a platform: a Mac worker reports unified memory and the
same bands apply (`24.0 GB unified memory · both models fit`).

## 3 · Layout

```
┌ Text model   cleans up and translates a transcript ······························ ● Ready ┐
│ [LM Studio ●][Ollama ○][Built-in ●][Cloud ●]                                              │
│ This card   NVIDIA GeForce RTX 4070 Laptop GPU                                            │
│             8.0 GB VRAM · fits if Whisper is unloaded                                     │
│ Model       [qwen2.5-3b-instruct ⌄]                      ○ Not loaded        [ Download ] │
│             2.0 GB on disk · 3.2 GB when loaded · llama.cpp                               │
│ ┌───────────────────────────────────────────────────────────────────────────────────────┐ │
│ │ (●—)  Unload Whisper while cleaning up                                                │ │
│ │       Whisper gives back 1.5 GB while the clean-up runs; the next transcription       │ │
│ │       reloads it (about 4 s).                                                         │ │
│ └───────────────────────────────────────────────────────────────────────────────────────┘ │
│ ✓ Works · 1.2 s                                                    [ Test ] [ Refresh ]   │
│ Loaded when a clean-up starts and unloaded after 5 minutes idle. Nothing leaves this machine. │
└──────────────────────────────────────────────────────────────────────────────────────────┘
```

| Zone | Content | Notes |
|---|---|---|
| Header | `Text model` · note · **status pill** | Pill = can it work: `Ready` · `Ready · loaded` · `Downloading 42%` · `Not downloaded` · `Download failed` · `Not available` · `Not enough VRAM` |
| Seg | four sources, unchanged | Built-in's dot turns ● when the card is `swap`/`room` (today it is ⊘ everywhere on CUDA) |
| `This card` row | GPU name; `8.0 GB VRAM · <verdict>` | The verdict is three plain phrases — `both models fit` · `fits if Whisper is unloaded` · `too small for the clean-up model`. Real numbers, no bar, no chart |
| `Model` row | select (3B / 7B) · facts line · status or action | Facts: `2.0 GB on disk · 3.2 GB when loaded · llama.cpp` (Mac: `MLX`). Right slot is **either** a status (`Loaded` / `Not loaded`) **or** the one action (`Download` / `Cancel` / `Retry download`) — never both |
| Swap block | switch + one sentence | Only on `swap` and `room`. On `room` it is shown **off and disabled** with `Not needed — this card holds both models.` |
| Footer | result + `Test` + `Refresh` | Unchanged from #37: the card's own action row, right-aligned, followed by the footnote and 10 px of padding |
| Footnote | what is loaded and what leaves | `Loaded when a clean-up starts and unloaded after 5 minutes idle. Nothing leaves this machine.` |

Phone (390): the header wraps (pill on its own row, as today), `This card` / `Model` become label-above-value,
the select is full width and 40 px, the switch row is 44 px tall, the footer buttons split the width. Card
420 → 640 px tall; `scrollWidth = clientWidth = 390` (no sideways scroll).

**Where the action sits.** `Download` / `Cancel` / `Retry download` is the right end of the **Model row** —
the same place the Whisper model rows put theirs on *Workers & models*, and the top third of the card. It is
never at the card's bottom edge; the card always closes with the footnote and 10 px padding (owner rule,
#42i). `Test` / `Refresh` stay in the footer where #37 put them.

## 4 · Copy (exact)

| Where | Text |
|---|---|
| Header | `Text model` · `cleans up and translates a transcript` |
| Pills | `Ready` · `Ready · loaded` · `Downloading 42%` · `Not downloaded` · `Download failed` · `Not available` · `Not enough VRAM` |
| Rows | `This card` · `Model` |
| This card · value | the GPU name (`NVIDIA GeForce RTX 4070 Laptop GPU`), `Apple M4 Pro`, or `—` when unknown |
| This card · verdict | `8.0 GB VRAM · fits if Whisper is unloaded` · `12.0 GB VRAM · both models fit` · `4.0 GB VRAM · too small for the clean-up model` · `24.0 GB unified memory · both models fit` |
| This card · unknown | `The GPU worker does not report its memory.` |
| Model facts | `2.0 GB on disk · 3.2 GB when loaded · llama.cpp` (`· MLX` on a Mac) |
| Model status | `Loaded` · `Not loaded` |
| Model disabled | `7B needs 16 GB VRAM — this card has 12.0 GB.` |
| Buttons | `Download` · `Cancel` · `Retry download` · `Test` · `Refresh` |
| Download | `42% · 0.8 / 2.0 GB` (the app's existing download line) · `Download failed — the file didn't match its checksum.` |
| Tick | `Unload Whisper while cleaning up` |
| Tick · on | `Whisper gives back 1.5 GB while the clean-up runs; the next transcription reloads it (about 4 s).` |
| Tick · not needed | `Not needed — this card holds both models.` |
| Tick · off | `Whisper stays loaded — 1.5 GB of this card's 8.0 GB.` |
| Confirm (turning it off) | `Cleaning up needs Whisper's 1.5 GB. With this off, a clean-up can fail with "Not enough VRAM".` + `Cancel` · `Use anyway` |
| After “Use anyway” | `Whisper will not be unloaded. A clean-up may fail with "Not enough VRAM".` + `Turn it back on` |
| VRAM short (worker 507) | `Not enough VRAM to load the clean-up model.` `Whisper holds 1.5 GB of this card's 8.0 GB.` + `Turn on Unload Whisper` |
| GPU busy | `The GPU is transcribing right now — clean up when the job finishes.` |
| Not available (too small) | `Not available on this card` · `The clean-up model needs 4.5 GB of VRAM; this card has 4.0 GB.` · `Use LM Studio` · `Use Ollama` |
| Not available (no memory) | `Not available here` · `This GPU worker does not report its memory, so the clean-up model can't be sized.` · links as above |
| Test | `✓ Works · 1.2 s` |
| Footnote | `Loaded when a clean-up starts and unloaded after 5 minutes idle. Nothing leaves this machine.` |

## 5 · States (all drawn in `44-states-2560-*`; 1–4 also at 390)

| # | State | What is drawn |
|---|---|---|
| 1 | **Ready, no model downloaded** (8 GB) | pill `Not downloaded` (amber); `Download` at the right of the Model row; tick already on |
| 2 | **Downloading** | pill `Downloading 42%`; `Cancel`; `42% · 0.8 / 2.0 GB` + the app's `.pbar`; `Test` disabled |
| 3 | **Download failed** | pill `Download failed`; `Retry download`; red `Download failed — the file didn't match its checksum.` |
| 4 | **Installed, not loaded** | pill `Ready`; `○ Not loaded`; tick on with the cost line; `Test` enabled |
| 5 | **Loaded** | pill `Ready · loaded`; `● Loaded`; `✓ Works · 1.2 s` |
| 6 | **Swap turned off → confirm** | switch off + inline `.confirm` with `Cancel` / `Use anyway` (nothing changes until one is pressed) |
| 7 | **Swap off (accepted)** | amber line `Whisper will not be unloaded…` + `Turn it back on`; Tick line reads `Whisper stays loaded — 1.5 GB of this card's 8.0 GB.` |
| 8 | **Not enough VRAM** (a clean-up already failed) | pill `Not enough VRAM`; red block naming the numbers, one primary `Turn on Unload Whisper` |
| 9 | **GPU busy** | pill `Ready · loaded`; `Test` disabled; `The GPU is transcribing right now — clean up when the job finishes.` |
| 10 | **12 GB — both fit** | `12.0 GB VRAM · both models fit`; switch shown **off + disabled** with `Not needed — this card holds both models.` |
| 11 | **12 GB — 7B disabled** | `7B needs 16 GB VRAM — this card has 12.0 GB.` on the card, and the 7B option disabled in the select |
| 12 | **4 GB — not available** | pill `Not available`; `Not available on this card` + `needs 4.5 GB… has 4.0 GB` + `Use LM Studio` / `Use Ollama`; no Model row, no dead buttons |
| 13 | **Worker reports no memory** | `This card —` + `The GPU worker does not report its memory.`; no invented numbers; same way out |
| 14 | **Mac · unified memory** | `Apple M4 Pro`, `24.0 GB unified memory · both models fit`, `· MLX`; not a special case |

## 6 · Interactions

- **Save on change**, like the rest of the card: picking a model, flipping the tick → one `PUT`, no Save button.
- **Tick off on a `swap` card** requires the inline confirm. `Cancel` restores the switch; `Use anyway` stores
  it and leaves the amber line until it is turned back on. On a `room` card the switch is disabled (no confirm).
- **Download** streams progress from the server; `Cancel` stops it and leaves the model `Not downloaded`;
  `Retry download` restarts. One download at a time; `Test` stays disabled until it is installed.
- **Test** is still the only call that costs anything and is never automatic. Opening the tab must not load
  a model, start a download or touch the GPU worker beyond the cached `/health` snapshot.
- **Refresh** re-reads `/api/textmodel` and the worker's `/health`; it does not unload anything.
- **Keyboard:** the switch is a real checkbox (Space), the select a real `<select>`, buttons keep the app's
  focus ring. `Esc` inside the confirm cancels it (same as `.confirm` elsewhere).
- **No hover-only information.** The 7B reason is on the card; the swap cost is a sentence, not a tooltip.

## 7 · Measurements (this machine, 2560×1440 and 390×844, 2×)

| | Desktop (2560) | Phone (390) |
|---|---|---|
| Card, Built-in today | 1135 × 218 | 358 × 336 |
| Card, Built-in new (state 4) | 1135 × 429 | 358 × 640 |
| Panel block (rows + tick + footer) | 1133 × 320 | — |
| `This card` row | 150 label / 63 tall | stacked, 2 lines |
| Model row select | 164 × 30 | 330 × 40 |
| Model row action (`Download`) | 75 wide, right end | below the select, right-aligned |
| Tick block | 1133 × 75 | 356 × 109 (switch 48 × 44) |
| Footer | 1133 × 48 | 356 × 66 (two buttons split) |
| Tallest state (8 · VRAM short) | 1135 × 497 | 358 × 736 |
| Page horizontal scroll | none (`2560 = 2560`) | none (`390 = 390`) |

## 8 · Accessibility

- The pill **and** the verdict sentence carry the state in words; the dots are `aria-hidden`. Colour is never
  the only signal (`Not available` is text, not just a grey pill).
- The switch is `<input type="checkbox">` inside its label, so the whole row is the target (44 px on phone).
- `role="progressbar"` with `aria-valuenow` on the download bar; `role="alert"` on the VRAM-short block;
  `role="alertdialog"` on the “Use anyway” confirm; the busy reason is plain text next to a disabled `Test`.
- Focus rings come from the app (`:focus-visible`); `Turn it back on` is a 32 px target on desktop, 44 px on phone.
- Numbers use the app's own formatter (`fmtGB`, 1 decimal) so the card, the KPI tile and *Workers & models*
  can never disagree about the same card.

## 9 · Implementation checklist

**Backend / worker (contract — nothing built yet)**

- [ ] Worker `GET /health`: add a `text_model` block — `band` (`off|swap|room|unknown`), `reason`,
      `total_mb`, `free_mb`, `need_mb`, `whisper_mb` (the model that would be unloaded), `gpu_name`,
      `mem_kind`, `runtime`, `models[]` (`id`, `label`, `size_bytes`, `peak_mb`, `installed`, `min_total_mb`,
      `download {status,bytes,total,error}`), `loaded`, `evicted_whisper`, `unload_whisper` (effective),
      `unload_default`. The **worker** owns the thresholds; the app never recomputes a band.
- [ ] Worker `POST /text/download {model}` · `POST /text/download/cancel` · `DELETE /text/model {model}`;
      download state reused from the Whisper downloader shape so the UI can keep one progress component.
- [ ] Worker `POST /text/generate` honours `unload_whisper`: release Whisper → load → generate → release;
      report `evicted_whisper` so the app can say the next transcription reloads it. Refuse with the existing
      VRAM-short status when it still does not fit, and name the numbers.
- [ ] App `GET /api/textmodel`: add a `builtin` object (the worker block above, plus `available`, the saved
      `model` and `unload_whisper`). `PUT /api/textmodel` accepts `builtin_model` (`3b|7b`) and
      `unload_whisper` (`true|false|null` = band default). Keep `sources[]` in the same shape.
- [ ] Server-side guards: `7b` refused below 16 GB with a 409 and the same sentence; `unload_whisper=false`
      on a `swap` card is accepted but flagged (`risk: true`) so the UI can show the amber line.
- [ ] `DELETE` the old `BUILTIN_UNAVAILABLE` (“Built-in runs on the Mac…”) string and its platform test.

**Frontend**

- [ ] `web/src/lib/vram.ts`: `bandLabel()`, `verdictLine()`, `fmtGB` reuse — formatting only, no thresholds.
- [ ] `web/src/components/TextModel.tsx`: replace the `source === "builtin"` block with `<BuiltinPanel>`;
      keep the seg, the pill slot, the footer and the footnote where they are.
- [ ] Reuse `.kv`, `.sel`, `.sw2`, `.pbar`, `.btn`, `.pill`, `.tmnote`, `.confirm`, `.fbar`, `.link`. New CSS in
      one `/* change 44 */` block: `.p44tick`, `.p44why`, `.p44warn`, `.p44fix`, `.p44prog`, `.p44gpu` — and
      nothing that already exists.
- [ ] Use `--green-ink`, not `--green`, for green pill text (see §10: 4.18:1 today).
- [ ] States to build: not downloaded, downloading, cancelled, download failed, installed, loaded, busy,
      swap off (confirm + accepted), VRAM short, `room`, 7B disabled, too small, memory unknown, Mac unified.
- [ ] The tick is a checkbox, not a button; the select lists 7B as `disabled` **and** the reason is on the card.
- [ ] No request on mount beyond `/api/textmodel`; `Test` and `Download` are the only costly actions.
- [ ] Phone: label-above-value rows (free from `.kv` at ≤700), select 40 px, switch 44 px, footer split,
      `scrollWidth = clientWidth = 390`.

**Tests**

- [ ] Band unit tests: 4.0 → `off`, 6.0 → `swap`, 8.0 → `swap`, 11.5 → `room`, 12.0 → `room`, 24.0 unified → `room`;
      unknown → `unknown`; 8.0 with a 2.9 GB Whisper and `total − whisper < 4.5` → `off`.
- [ ] `unload_whisper` default per band (on for `swap`, off/disabled for `room`, absent for `off`).
- [ ] Tick off on `swap` shows the confirm and stores nothing until `Use anyway`.
- [ ] A worker 507 maps to state 8, not to the job's error banner only.
- [ ] 7B request on a 12 GB card → 409 with the same sentence the card shows.
- [ ] Render at 390: no horizontal scroll, switch target ≥ 44 px, `aria-pressed`/`aria-checked` correct.

## 10 · Found while drawing (not part of #44, but cheap to fix in the same build)

- **Green pills fail AA in light mode.** `.pill.ok` is `--green` (#12855b) on `--green-soft` (#e7f7f0) =
  **4.18:1** at 12 px; `--green-ink` (#0b7a53) is 4.83:1. This affects the top-bar `Healthy` pill, `Ready` here,
  and every green pill in the app. One token swap, no layout change.
- **`.dot` is a global utility class.** Naming a pill `pill ok dot` in the prototype collapsed it to 7 × 7 px —
  any build must not put `.dot` on a `.pill` (the prototype uses `.p44live` for the pill's own dot).
- **A much taller card on a phone is scrollable already** (the page grows from 1378 → 1682 px and the card is
  reachable to its last pixel), so no page-level fix is needed for the swap block — measured, not assumed.

## 11 · Open questions (recommendations first)

1. **Thresholds** — keep the three bands at **6.0 / 11.5 / 16.0 GB** with the extra `total − Whisper < 4.5 GB → off`
   rule (**recommended**: simple to explain, no flicker), or drop the bands and decide purely from
   `total − Whisper's real size` each time?
2. **Tick on a card with room** — shown **off + disabled** with `Not needed — this card holds both models.`
   (**recommended**: the rule stays discoverable), or hidden entirely?
3. **Tick default on an 8 GB card** — **on** (**recommended**: it is what makes the feature work there), or off
   behind the confirm?
4. **7B below 16 GB** — listed but disabled with the reason on the card (**recommended**), or not listed at all?
5. **Wording** — `This card` and `8.0 GB VRAM` (**recommended**, matches the worker's own numbers and the KPI
   tile) or `This GPU` / `8 GB`?
6. **Where Download lives** — the right end of the Model row (**recommended**, same as *Workers & models*), or
   the card header next to the pill?
7. **Test / Refresh** — stay in the footer (**recommended**), or move up next to Download?
8. **Mac** — same bands on unified memory (**recommended**, `24.0 GB unified memory · both models fit`), or keep
   today's Mac-specific wording?

## Measured context costs (2026-10-24, real 3B GGUF)

| Context | Loaded VRAM | KV cost | Safe batch | Max input |
|---|---|---|---|---|
| 8K | 2.6 GB | 0.58 GB | 6,912 chars | 15,360 |
| **16K (default)** | **3.2 GB** | **1.15 GB** | 15,104 chars | 31,744 |
| 32K | 4.3 GB | 2.30 GB | 31,488 chars | 64,512 |

llama.cpp allocates ~1.9× the textbook f16 KV (≈71 KB/token at 3B); the published numbers are the measured
slope, not the theoretical one. 7B estimates: 6.0 / 6.9 / 8.7 GB total at 8K/16K/32K.
