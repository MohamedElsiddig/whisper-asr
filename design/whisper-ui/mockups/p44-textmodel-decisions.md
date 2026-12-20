# #44 decisions — Text model · Built-in decided by the card's VRAM

Separate file on purpose: `../decisions.md` is written by another designer for other stages.

Approved by the owner on 2026-10-24 (“this approved”), with the answers in the section at the end.

Spec: `p44-textmodel.md`. Prototype: `../changes/44-textmodel-vram.js`. Captures:
`../review-out/p44-textmodel/` (10 sheets — CURRENT vs NEW at 2560×1440 and 390×844, 2×, light + dark, composed
1:1, never downscaled). **The 12 GB, 24 GB Mac and 4 GB cards in the state sheets are simulated; cells 1–9 and
13 show this machine's live worker (RTX 4070 Laptop, 8.0 GB VRAM, Whisper large-v3-turbo 1.5 GB).**

Supersedes **D1 = A** (`docs/plans/P38-PLAN.md`: built-in text model on the Mac only). That rule is why the card
today shows `Built-in runs on the Mac` on every CUDA machine, including this one.

## Approved 2026-10-24 — #44a–e

| # | Change | Effort | Decision | Owner's note |
|---|---|---|---|---|
| 44a | **This card decides, not the platform.** Replace `Built-in runs on the Mac` with a `This card` row (`NVIDIA GeForce RTX 4070 Laptop GPU`) + one verdict sentence with real numbers: `8.0 GB VRAM · fits if Whisper is unloaded` · `12.0 GB VRAM · both models fit` · `4.0 GB VRAM · too small for the clean-up model`. Three bands, worker-owned: **room ≥ 11.5 GB**, **swap 6.0–11.5 GB**, **off < 6.0 GB** (or `total − Whisper < 4.5 GB`). Too small → `Not available on this card` + `needs 4.5 GB… has 4.0 GB` + `Use LM Studio` / `Use Ollama`; no memory reported → `—` and the same way out. Built-in's seg dot turns ● when the card is eligible. Measured: the card grows 218 → 429 px at 2560, 336 → 640 px at 390. The Mac stays supported with the same rule on unified memory. | M | **approved** | |
| 44b | **Model row + the download action.** `qwen2.5-3b-instruct` (default, `2.0 GB on disk · 3.2 GB when loaded · llama.cpp`), `qwen2.5-7b-instruct` only on ≥ 16 GB — below that the option is disabled **and** the reason is on the card (`7B needs 16 GB VRAM — this card has 12.0 GB.`), never only in a tooltip. One slot at the right of the row holds **either** the status (`Loaded` / `Not loaded`) **or** the one action: `Download` → `42% · 0.8 / 2.0 GB` + the existing `.pbar` + `Cancel` → `Retry download` with `Download failed — the file didn't match its checksum.` The action sits at the top of the card (Model row), never at its bottom edge. | M | **approved** | |
| 44c | **“Unload Whisper while cleaning up” — the enabler.** One switch on the `swap` band, **on** by default, with the cost in one sentence: `Whisper gives back 1.5 GB while the clean-up runs; the next transcription reloads it (about 4 s).` On a `room` card it is shown **off and disabled** with `Not needed — this card holds both models.` Turning it off on a `swap` card asks first (inline `.confirm`: `Cleaning up needs Whisper's 1.5 GB. With this off, a clean-up can fail with "Not enough VRAM".` · `Cancel` / `Use anyway`), then leaves an amber line with `Turn it back on`. | M | **approved** | |
| 44d | **Errors that name the fix.** A clean-up that hit the worker's VRAM-short refusal shows it **in the card**: pill `Not enough VRAM`, red block `Not enough VRAM to load the clean-up model.` `Whisper holds 1.5 GB of this card's 8.0 GB.` + one primary `Turn on Unload Whisper`. GPU busy → `Test` disabled and `The GPU is transcribing right now — clean up when the job finishes.` Download failure, cancelled download and “worker reports no memory” each get their own line instead of a generic failure. | S | **approved** | |
| 44e | **Phone (390).** Label-above-value rows, select 40 px full width, switch row 44 px tall (whole row is the target), footer buttons split the width, `Turn it back on` 44 px. Measured: card 358 × 640 (was 336), tallest state 736, `scrollWidth = clientWidth = 390`, the page grows to 1682 px so the last pixel of the card is reachable. | S | **approved** | |

Not approved by this document. Answers are recorded one change at a time.

## Suggested order

44a first (it is the wrong sentence on every CUDA machine today and needs no download path), then 44c (it is
what makes 8 GB cards work), then 44b (needs the download routes), then 44d, then 44e. 44d can ship inside 44a
if the build is small; 44e is CSS only.

## Open questions for the owner (recommendations in the spec §11)

1. Thresholds: 6.0 / 11.5 / 16.0 GB with the `total − Whisper < 4.5 GB` guard (**recommended**) or purely
   computed per machine?
2. Tick on a large card: shown disabled + reason (**recommended**) or hidden?
3. Tick default on an 8 GB card: **on** (**recommended**) or off behind the confirm?
4. 7B below 16 GB: listed and disabled (**recommended**) or not listed?
5. `This card` + `8.0 GB VRAM` (**recommended**) or `This GPU` / `8 GB`?
6. `Download` at the right of the Model row (**recommended**) or in the card header?
7. `Test` / `Refresh` stay in the footer (**recommended**) or move up next to `Download`?
8. Mac: same bands on unified memory (**recommended**) or Mac-specific wording?

## Free fix offered with this stage

`.pill.ok` in **light** mode is `--green` on `--green-soft` = **4.18:1** at 12 px (needs 4.5) — every green pill,
including the top bar's `Healthy`. `--green-ink` (4.83:1) fixes it with no layout change. Not a numbered change
because it is not this card's; say yes/no and it goes in with 44a.

## Owner answers — approved 2026-10-24

All recommendations accepted; **the built-in runtime runs in Docker** (inside the CUDA worker image), never on the
host — the owner explicitly does not want scattered host installs. Model weights live in
`worker/cuda/models/text/` (bind-mounted volume), so they survive image rebuilds and nothing is installed
system-wide. (The Mac keeps its existing `~/whisper-env` worker exception.)

1. **Thresholds** `off < 6.0 GB`, `swap 6.0–11.5 GB`, `room ≥ 11.5 GB`, `7B ≥ 16 GB`, plus the
   `total − Whisper < 4.5 GB → off` guard — **yes**.
2. Swap tick on large cards: **shown, off and disabled, with `Not needed — this card holds both models.`**
3. Tick default on an 8 GB swap card: **on**.
4. 7B below 16 GB: **listed but disabled**, with the reason on the card.
5. Labels: **`This card` / `N GB VRAM`**.
6. Download action: **at the right of the Model row** (not the card header).
7. `Test` / `Refresh`: **card header top-right** (owner’s “no action flush with a bottom edge” rule); the footer
   keeps real bottom padding regardless.
8. Same bands on a Mac’s **unified memory**, with the wording “unified memory” instead of VRAM.

Also accepted: the free `.pill.ok` contrast fix (`--green-ink`).

### 44f — selectable context (owner, 2026-10-24: “do both”)

**Approved:** the built-in model gets a **Context** selector — **8K / 16K / 32K**, default **16K** —
shown LM-Studio-style with the measured cost per option (`8K · +0.3 GB`, `16K · +0.6 GB`,
`32K · +1.2 GB`; real numbers from the worker, not estimates). The worker publishes `n_ctx` and
`context_options[{n_ctx, kv_mb, total_mb}]`; changing it reloads the model (Stop/Reload). **Never
truncate:** the app splits clean-up batches to fit the selected context; a single batch that still
cannot fit returns a clear split-smaller error. On an 8 GB swap card 16K is the default; 32K stays
selectable with its larger memory figure shown.
