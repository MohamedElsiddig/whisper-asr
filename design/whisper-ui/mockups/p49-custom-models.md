# #49 · Add a custom clean-up model from a registry — spec (proposed, awaiting owner)

> **Approved 2026-10-26.** The owner approved every recommendation (49a–49g and Q1–Q8); see
> `p49-custom-models-decisions.md`. Approval is **design only**.

Design only. **No code exists for any of this**: `worker/`, `app/`, `web/` and `dictate/` are untouched, nothing
was restarted, no model was downloaded, no network call was made to add anything. The proposal extends the
**approved #47** rows (`p47-registry.md`, approved 2026-10-26) and the shipped #44 panel; it supersedes nothing.

| | |
|---|---|
| Spec | this file |
| Decisions | `p49-custom-models-decisions.md` (49a–49g + 7 owner questions) |
| Sheet | `p49-custom-models.html` (self-contained: inline CSS, inline diagrams, light/dark) |
| Prototype | `../changes/49-custom-models.js` — layered on `../changes/47-registry.js`, injected into the real `#tmcard` |
| Captures | `../review-out/p49-custom-models/` — 2× device pixels, light + dark, never downscaled |
| Tools | `../tools/p49-review.cjs` (`ONLY=pairs,states,measure`, `THEME=light\|dark`, `FORCE=1`), `../tools/p49-probe.cjs` |

**Sample data, stated plainly.**
- **ModelScope does not exist in v1** — it is drawn as a disabled source with `Coming soon`.
- Every **Qwen3.5 / Qwen3.8 file, size, quant and repo** in the flow is **illustrative**. Where a repo really
  exists (`unsloth/Qwen3.5-4B-GGUF`, `Apache-2.0`) the name is real; the file list and the sizes are the kind
  of list the Hub returns, not a captured response.
- The **card, the GPU** (`NVIDIA GeForce RTX 4070 Laptop GPU`), **8.0 GB VRAM**, the band verdict, the Qwen2.5
  rows, `Test`/`Refresh`, the context row and the Whisper tick are the **real machine** (read from
  `/api/textmodel` at capture time).
- **No API contract is implemented.** The shapes in §7 are what the worker would have to publish; they follow
  the architect's #49 evaluation and the existing `/api/textmodel` + `/text/*` routes.

---

## 1 · What this is, and for whom

Today the built-in clean-up model list is whatever the registry ships: Qwen2.5 today, Qwen3.5 after #47. If the
owner wants a model nobody pinned — a newer quant, a different family, a smaller 2B for a laptop he is
borrowing — there is no way in, short of a rebuild.

#49 adds **one quiet entry** (`Add model…`) on the Model row and **one dialog** that ends with a normal built-in
row: a GGUF from Hugging Face, downloaded by the worker, checksum-verified, usable like any registry model, and
removable from disk or from the list.

Who uses it: the owner, on the laptop (8 GB card) and on the phone. The task is *"I read about a 4B that should
fit — can I try it here without breaking my setup?"* The answer must never leave the card in a half-state: either
a normal row or nothing changed.

## 2 · Where it lives (49g)

```
┌ Text model   cleans up and translates a transcript ······························ ● Ready ┐
│ [LM Studio ●][Ollama ○][Built-in ●][Cloud ●]                                              │
│ This card   NVIDIA GeForce RTX 4070 Laptop GPU                                            │
│             8.0 GB VRAM · fits if Whisper is unloaded                                     │
│ Model       [qwen2.5-3b-instruct ⌄]  Legacy                 ○ Not loaded   [Remove from disk]
│             2.0 GB on disk · 3.1 GB when loaded · llama.cpp        Add model… · 1.3 GB of 24 GB used
│             Still works — kept for older installs.                                        │
│             Not on this card: 9B and 7B need 16 GB VRAM — this card has 8.0 GB.            │
│ Context     [32K · +2.3 GB ⌄]                                                             │
└──────────────────────────────────────────────────────────────────────────────────────────┘
```

The entry sits at the **right end of the Model row's facts line** — the line that already answers "what is on
disk" — as a 11.5 px link plus the custom-models budget:

| Why there | Why not a card button |
|---|---|
| It is next to the numbers it changes (`1.3 GB of 24 GB used`) | The card header's top-right already holds `Test` + `Refresh` (#44 answer 7) and the pill |
| It is where the model list lives; `Add model…` is about that list | A third button competes with the row's one action slot (#44b) |
| It reads as "more models", not as a primary action | This is a rare, optional action, not a primary one |

On a phone the link wraps onto its own row under the facts, 44 px tall, left-aligned — it is the only control in
the row that is not the one action slot.

## 3 · The dialog — four steps, one question each

The app's own modal shell is reused class-for-class: `.li-back` + `.li-dlg` (`520 px` centred on desktop, the
bottom sheet at ≤700), `.lh` header, `.lb` body, `.lf` footer, `.li-fld` field, `.li-help`, `.li-err` — all
shipped in change 36. New classes are `.cm-*` only: the step chip, the radio cards, the file rows, the licence
block.

> #47's `.p47conf` is an **inline** confirm inside the row. A four-step flow cannot live in a 123 px row, so the
> dialog uses the app's modal — the same surface the *From a link* dialog already uses. The **look** of the
> destructive/blocked parts (`.li-err`, `.confirm`, `.rmbtn`) is #47's; the shell is #36's. Nothing new is
> invented for the frame.

### Step 1 · Source (49a)

```
┌ Add a model                                  Step 1 of 4 · Source   ✕ ┐
│ Where does the model come from?                                       │
│ The worker downloads one GGUF file and keeps it beside the built-in models. │
│ (•) Hugging Face                                                      │
│     Any public GGUF repo — unsloth, Qwen, lmstudio-community.          │
│ ( ) ModelScope                                        COMING SOON     │
│     A second registry, with its own CDN and licence metadata.          │
│ Only public repositories. The worker has no account and no token, so a │
│ private or gated repo cannot be fetched.                               │
├───────────────────────────────────────────────────────────────────────┤
│ [Cancel]                                              [Continue]      │
└───────────────────────────────────────────────────────────────────────┘
```

- Two **radio cards** (63 px), not a select: the source decides everything that follows, and a disabled
  `ModelScope` is more honest as a visible, explained option than as a hidden one.
- `Coming soon` is a chip, and the card is `aria-disabled` with the reason in words.
- `Continue` is enabled because Hugging Face is preselected.

### Step 2 · Repository (49b)

```
┌ Add a model                              Step 2 of 4 · Repository   ✕ ┐
│ Which repository?                                                     │
│ Paste the id from the model page URL — the part after huggingface.co/ │
│ ⌕ [ owner/name — e.g. unsloth/Qwen3.5-4B-GGUF                     ]   │
│ ⚠ That isn't a repository id. Use owner/name, like unsloth/Qwen3.5-4B-GGUF. │
│ Public GGUF repositories only. The repository's licence and files are  │
│ read before anything is downloaded.                                   │
├───────────────────────────────────────────────────────────────────────┤
│ [Cancel]                                              [Continue]      │
└───────────────────────────────────────────────────────────────────────┘
```

- The field takes **`owner/name` only** (49b). A pasted `…/resolve/main/x.gguf` URL is the classic mistake and
  gets the id error — the worker never accepts a direct file URL.
- `Continue` runs `POST /api/textmodel/custom/inspect` (repo only): the worker resolves `main` → commit sha,
  reads the licence and the GGUF header, and lists the files. While it runs, the footer button reads
  `Checking…`, the body shows `Reading the repository…` with a spinner, and the field is read-only.
- Errors (verbatim from the worker, see §6): bad id, no public repo, file gone from the revision.

### Step 3 · File (49c, 49d)

```
┌ Add a model                                    Step 3 of 4 · File   ✕ ┐
│ Which file?                                                           │
│ unsloth/Qwen3.5-4B-GGUF   6 GGUF files · sizes from Hugging Face       │
│ (•) Qwen3.5-4B-Q4_K_M.gguf  Q4_K_M  2.6 GB                            │
│     qwen35 · 256K trained context                                      │
│ ( ) Qwen3.5-4B-Q5_K_M.gguf  Q5_K_M  3.1 GB                            │
│ …                                                                     │
│ ( ) Qwen3.5-9B-BF16.gguf  BF16  17.9 GB                                │
│     Too big for one file — the limit is 12 GB.                         │
│ The quant is the quality/size trade-off. Q4_K_M is the usual choice; a  │
│ bigger quant costs VRAM, not speed.                                    │
├───────────────────────────────────────────────────────────────────────┤
│ [Back]                                                [Continue]      │
└───────────────────────────────────────────────────────────────────────┘
```

- One row per **single-file** GGUF, `name · quant chip · size` on the first line, `arch · trained context` on the
  second. A blocked row is greyed, `aria-disabled`, with the reason where the meta line would be.
- Three block reasons, each verbatim: too big for one file (12 GB cap), a split file, an architecture this
  worker's llama.cpp cannot load.
- The list is scrollable inside the sheet; the footer never moves.

### Step 4 · Licence and this card (49c, 49d)

```
┌ Add a model                    Step 4 of 4 · Licence and this card   ✕ ┐
│ Licence and this card                                                 │
│ Apache-2.0 · unsloth/Qwen3.5-4B-GGUF · Qwen3.5-4B-Q4_K_M.gguf          │
│ Licence            Apache-2.0  View licence ↗                          │
│ This card          8.0 GB VRAM · fits if Whisper is unloaded           │
│ Disk               2.6 GB on disk · needs a first load to size         │
│ Custom models      3.9 GB of 24 GB used after this model               │
│ Pinned to commit 7f3c1a2 — a later repo update won't change this model.│
│ ☑ I'll use this model under its licence.                               │
│ The file is checked against Hugging Face's size and SHA-256 before it   │
│ is used. It is kept on this machine and nothing is sent anywhere.      │
├───────────────────────────────────────────────────────────────────────┤
│ [Back]                                                 [Add model]    │
└───────────────────────────────────────────────────────────────────────┘
```

- `.kv` rows, the app's own label/value pattern. Every number is the worker's: the VRAM verdict is the card's
  band for this model, the disk figure is the file's size from the Hub, and the "when loaded" figure is
  **estimated** until the first load measures it (49c rule: never invent a peak).
- The **tick is required** (49c). `Add model` stays disabled until it is on.
- Blocked here: no licence named, the model does not fit this card, the custom budget is full, the 5-model cap.
  Each one disables the tick *and* the primary, and says why.

### After Add

The dialog closes, the row appears under a **`Custom`** group in the Model list, and the download starts. Because
the row's facts describe the **saved** model, a download that is not the saved one is **named**:

```
Model   [qwen2.5-3b-instruct ⌄]  Legacy              ○ Not loaded    [Remove from disk]
        2.0 GB on disk · 3.1 GB when loaded · llama.cpp     Add model… · 1.3 GB of 24 GB used
        Still works — kept for older installs.
        Not on this card: 9B and 7B need 16 GB VRAM — this card has 8.0 GB.
        Qwen3.5-4B-Q4_K_M ▮▮▮▯▯▯▯ 42% · 1.1 / 2.6 GB                       [Cancel]
```

When it finishes: `Added — Qwen3.5-4B-Q4_K_M is ready to use.` (green), the budget line becomes
`3.9 GB of 24 GB used`, and the row is **selectable but not selected** — adding a model never changes the model
in use.

## 4 · Row states (all drawn in `49-rows-2560-*`)

| State | Row |
|---|---|
| **Installed, idle** | select shows the model · chip `Custom` · `○ Not loaded` · `Remove from disk` (quiet) · facts `2.6 GB on disk · 3.7 GB when loaded (estimated) · llama.cpp · Apache-2.0` |
| **Loaded** | slot becomes `Unload` · `Remove from disk` disabled · `In memory — unload it to remove it.` (47f-A) |
| **Downloading** | named progress line + `Cancel` · `Remove from disk` disabled |
| **Failed (checksum)** | slot `Retry download` · quiet `Remove from list` · `Download failed — the file didn't match its checksum.` |
| **In the list, not on disk** | slot `Download` · quiet `Remove from list` · `2.6 GB · not on disk yet · Apache-2.0` |
| **Download cancelled** | `Download cancelled.` (the shipped copy) + `Download` |
| **Blocked by this card** | listed, greyed, reason on the card (#47's merged `.p47lim` line) |

Lisibility: the row's `Custom` chip is a label, never a button; `Remove from disk` and `Remove from list` are the
same quiet `.rmbtn` (as #47f), never two red buttons.

## 5 · Copy (exact)

**Verbatim from the architect/worker** (do not reword):

| Where | Text |
|---|---|
| Entry | `Add model…` · `<n> GB of 24 GB used` |
| List group | `Custom` |
| Bad id | `That isn't a repository id. Use owner/name, like unsloth/Qwen3.5-4B-GGUF.` |
| No public repo | `Hugging Face has no public <repo> — it may not exist, be private, or need signing in, which this worker doesn't do.` |
| Too big for one file | `Too big for one file — the limit is 12 GB.` |
| Split file | `Split (multi-part) GGUFs aren't supported yet — pick a single-file quant.` |
| Unsupported arch | `This worker's llama.cpp does not support <arch> — update the worker.` |
| Licence row | `Licensed <licence> · View licence` |
| Tick | `I'll use this model under its licence.` |
| Added | `Added — <model> is ready to use.` |
| Custom facts | `<disk> GB on disk · <loaded> GB when loaded (estimated) · llama.cpp · <licence>` |
| Loaded block | `In memory — unload it to remove it.` |
| Checksum | `Download failed — the file didn't match its checksum.` |
| Remove | `Remove from disk` · `Remove from list` |
| Progress | `42% · 1.1 / 2.6 GB` |

**Proposed by this design** (the worker's own sentence wins when it lands):

| Where | Text |
|---|---|
| Dialog title | `Add a model` · `Step 2 of 4 · Repository` |
| Step 1 | `Where does the model come from?` · `The worker downloads one GGUF file and keeps it beside the built-in models.` · `Hugging Face` · `Any public GGUF repo — unsloth, Qwen, lmstudio-community.` · `ModelScope` · `A second registry, with its own CDN and licence metadata.` · `Coming soon` · `Only public repositories. The worker has no account and no token, so a private or gated repo cannot be fetched.` |
| Step 2 | `Which repository?` · `Paste the id from the model page URL — the part after huggingface.co/.` · `owner/name — e.g. unsloth/Qwen3.5-4B-GGUF` · `Public GGUF repositories only. The repository's licence and files are read before anything is downloaded.` · `Reading the repository…` · `Checking…` |
| File gone | `That file is not in the repository at this revision any more. Open the repository again.` |
| Step 3 | `Which file?` · `<n> GGUF files · sizes from Hugging Face` · `The quant is the quality/size trade-off. Q4_K_M is the usual choice; a bigger quant costs VRAM, not speed.` |
| Step 4 | `Licence and this card` · `Licence` · `This card` · `Disk` · `Custom models` · `2.6 GB on disk · needs a first load to size` · `3.9 GB of 24 GB used after this model` · `Pinned to commit <sha8> — a later repo update won't change this model.` · `The file is checked against Hugging Face's size and SHA-256 before it is used. It is kept on this machine and nothing is sent anywhere.` |
| No licence | `Hugging Face doesn't name a licence for this repository, so the model can't be added.` |
| Too big for this card | `This model needs 16 GB VRAM — this card has 8.0 GB.` |
| Disk full | `Custom models are using 24 GB of 24 GB — remove one to add another.` |
| Cap | `You can add up to 5 custom models — remove one first.` |
| Buttons | `Cancel` · `Continue` · `Back` · `Add model` · `Checking…` · `Unload` · `Download` · `Retry download` · `Cancel` |

## 6 · Errors, each in the step where it can happen

| # | Step | What happened | Where it shows |
|---|---|---|---|
| 1 | 1 | ModelScope picked | impossible: the card is disabled with `Coming soon` |
| 2 | 2 | `owner/name` malformed (incl. a pasted URL) | `.li-err` under the field, field `data-bad`, focus stays in the field |
| 3 | 2 | repo missing / private / gated (HF answers 401 for all three) | the 404 sentence, verbatim |
| 4 | 2 | HF unreachable | `.li-err` `Hugging Face didn't answer — check this machine's connection.` + `Retry` |
| 5 | 2 | file gone from the revision | step 2 again, `That file is not in the repository at this revision any more.` |
| 6 | 3 | no GGUF in the repo | `.li-err` `That repository has no GGUF files.` + `Back` |
| 7 | 3 | arch unsupported | the row is disabled with the sentence; `Continue` stays off if only blocked rows exist |
| 8 | 4 | licence absent | `.li-err` + tick disabled + `Add model` disabled |
| 9 | 4 | licence `other` with a name | allowed: the licence row reads `Other — qwen-research · View licence`, the tick is still required |
| 10 | 4 | does not fit this card | `.li-err` + tick disabled + `Add model` disabled + `This card` reads `too small for this model` |
| 11 | 4 | 24 GB budget full | `.li-err` + disabled, and the `Custom models` row reads `24 GB of 24 GB used` |
| 12 | 4 | 5 models already | `.li-err` + disabled |
| 13 | after | download cancelled | row: `Download cancelled.` + `Download` |
| 14 | after | checksum mismatch | row: `Download failed — the file didn't match its checksum.` + `Retry download` + `Remove from list` |
| 15 | after | disk write fails | row: `Couldn't write the file — <reason>.` + `Retry download` + `Remove from list` |

Rules: one error at a time, always next to the control that caused it, never a toast; the primary is disabled
when the reason cannot be fixed from the dialog, and the way out is named.

## 7 · Contract the UI needs (not implemented)

Extends the #47 `builtin.models[]` row shape with `custom: true`, `licence`, `repo`, `revision`, and a top-level
`custom` block. Routes follow the architect's §S1–S2 shape:

| Call | Purpose | Answer |
|---|---|---|
| `POST /api/textmodel/custom/inspect` `{source:"hf", repo}` | validate + list | `{repo, revision, licence:{id,name,url}, files:[{name,size,quant,arch,context,single,blocked_reason}], disk:{used_mb,total_mb,models}}` — 422/404 with the verbatim sentences |
| `POST /api/textmodel/custom/model` `{source, repo, file, revision, licence_ack:true}` | add + start the download | the same `builtin` block the card already polls |
| `DELETE /api/textmodel/custom/model?model=<id>` | `Remove from list` / after `Remove from disk` | the `builtin` block |
| existing `/builtin/download`, `/builtin/download/cancel`, `/builtin/model`, `/builtin/unload` | download / stop / remove the file / free VRAM | unchanged |

The added model's id is `custom-<slug>-<sha256[:8]>` (stable across renames); the card's `<select>` value is that
id, its label is the **file stem** (`Qwen3.5-4B-Q4_K_M`) because no registry label exists.

## 8 · Measurements

| | Desktop 2560×1440 | Phone 390×844 |
|---|---|---|
| Card, #47 base | 1135 × 503 | 358 × 803 |
| Card with the entry | 1135 × 504 | 358 × 803 |
| Model row | 983 × 123 | 358, label above value |
| Facts line | 957 × 18 | 330 × 63 (two rows) |
| `Add model…` | 70 × 18 | 70 × **44** |
| Dialog | 520 wide; step 1 359, step 2 ~330, step 3 471, step 4 428 tall | 390 wide, bottom sheet, ≤92vh, body scrolls |
| Dialog body | 518 wide | 358 wide |
| Source card | 486 × 63 | 358 × ~84 |
| File row | 486 × ~58 (three lines when blocked) | 358 × ~92 |
| Licence block / tick | 486 × 42 | 358 × 52 |
| Footer buttons | 84 × 31 | 40 px tall, split |
| Page horizontal scroll | none (`2560 = 2560`) | none (`390 = 390`) |

The dialog is 520 px because that is the shipped modal width (change 36); the file list is the only step that
scrolls, and it scrolls **inside** the body so the footer never moves.

## 9 · Accessibility

- **Radios, not divs**: `input type="radio"` inside a `<label>` card, so the whole card is the target (63 px
  desktop / 84 px phone) and the arrow keys work natively. A blocked card is `input disabled` **and** the card
  carries `aria-disabled` + the reason in words.
- The step is announced: `Step 2 of 4 · Repository` in the header, `aria-labelledby` → `Add a model`, and the
  body's `<h4>` names the question.
- Focus: lands on the `.lb`'s first control when a step opens, returns to the trigger (`Add model…`) on close or
  `Cancel`, and **stays in the field** when it is the field that is wrong (`aria-invalid` + `aria-describedby` →
  the `.li-err`).
- Errors are `role="alert"`; each is text, never colour alone, and each names the fix.
- The tick is a real checkbox with a 42 px row target; `Add model` is `disabled` until it is on, and disabled
  buttons keep their readable label (no `opacity:.3`).
- Contrast from the shipped tokens: `.li-help` `--faint` on `--surface` 5.4 / 5.9; `.li-err` `--red` on
  `--red-soft` 5.07 / 6.23; the disabled card text `--faint` on `--inset` 4.8 / 5.3; `Coming soon` `--faint`
  on `--surface` 5.4 / 5.9; the selection `--primary` on `--primary-soft` 4.68 / 6.57 (**AA at 13 px**).
- Targets: radios 16 px with a 63/84 px label; buttons 31 / 40; `Add model…` 44 px on a phone; the file row is
  the target, not the 16 px radio.
- `<dialog>` semantics: `role="dialog" aria-modal="true"`, `Esc` closes, `Tab` stays inside, and the phone sheet
  keeps the shipped drag-handle + close button.

## 10 · Found while drawing (pre-existing, not part of #49)

1. **`.li-dlg .lb` cannot scroll a long body.** The flex item has `overflow:auto` but no `min-height: 0`, so a
   tall step pushes the footer past the sheet instead of shrinking the body. #49's step 3 is the first body long
   enough to hit it (fixed in the prototype with `.cm-dlg .lb { min-height: 0 }`; the link dialog never showed it).
2. **`.li-dlg` has no step pattern.** Every existing dialog is one question; the header has room for a step chip
   (`.cm-step`) but nothing in the shipped CSS supplies one.
3. **`.tmodel .kv dd > .btn, .tmodel .kv dd > .tmst { margin-left:auto }`** splits *two* right-hand controls across
   the row (visible in the loaded state: `Unload` mid-row, `Remove from disk` at the end). #47's 47f-A already
   has this; #49 does not change it, but a `.cm-slot` wrapper would fix it for both.
4. **The registry's own 7B is multi-part** (`-00001-of-00002`), so "split GGUFs aren't supported" is true for
   *adding* only — the card must not imply the shipped 7B is broken.

## 11 · Handoff checklist

**Worker**
- [ ] `worker/cuda/textmodels.py`: `MODELS` becomes a declarative table (per #47) **plus** a separate
      `custom.json` (repo, revision, file, licence, sha256, id) merged into the list at boot with `custom: true`.
- [ ] `POST /text/custom/inspect`: `owner/name` only (`^[\w.-]+/[\w.-]+$`), resolve `main` → commit sha, read
      the licence from `cardData.license`, read the GGUF header (arch, context) with a ranged GET of the KV block,
      list files with `size` + `lfs.oid`, and classify each as ok/blocked with the §5 sentences.
- [ ] Caps in one place, env-overridable: 12 GiB per file, 24 GiB total, 5 models.
- [ ] `POST /text/custom/model`: quarantine `.incoming/<sha>.part`, verify size then sha256, atomic rename into
      `TEXT_MODELS_DIR`, then publish in `/health` with `group:"custom"`.
- [ ] `DELETE /text/custom/model`: file only (409 while loaded or downloading); the entry stays until removed
      from the list, which is the app's `custom.json` edit.
- [ ] Never fetch a URL the caller supplies; never send credentials; allowlist the HF host + its CDN.

**App**
- [ ] `app/src/whisper_app/textmodel_api.py`: three passthrough routes + the `custom` block in `GET /api/textmodel`.
- [ ] `builtin.models[]` validation stops being `BUILTIN_SIZES` (per #47) and accepts `custom-*` ids.

**Frontend (`TextModel.tsx`, `builtin.ts`, `vram.ts`)**
- [ ] `Model` row: facts line becomes `.cm-facts` with the quiet `.cm-add` link + `<n> GB of 24 GB used`.
- [ ] `Custom` `<optgroup>` after `Legacy`; label = file stem; value = `custom-…` id.
- [ ] `AddModelDialog.tsx` on the shipped `.li-dlg` shell, 4 steps, `Esc`/back/close, focus rules from §9.
- [ ] New CSS only: `.cm-facts .cm-add .cm-use .cm-tag .cm-new .cm-dl .cm-step .cm-src .cm-soon .cm-repo
      .cm-files .cm-file .cm-quant .cm-tick .cm-sum` — everything else is `.li-*`, `.kv`, `.btn`, `.pill`, `.rmbtn`.
- [ ] States: every row in §4 + every error in §6; `Add model` disabled until the tick.
- [ ] Phone: sheet ≤92vh, body scrolls, file rows stack, 40 px buttons, `scrollWidth = clientWidth = 390`.

**Tests**
- [ ] A pasted `resolve/main/….gguf` URL → the id error, no request leaves the worker.
- [ ] Inspect answers with a blocked file → that row is disabled and `Continue` refuses if it is the only file.
- [ ] Add → the row downloads → installed → selectable, and the **saved** model is unchanged.
- [ ] Remove from disk keeps the entry; Remove from list drops it; both are refused while loaded/downloading.
- [ ] 12 GB / 24 GB / 5-model caps produce their sentences, not a generic failure.
- [ ] 390 px: no horizontal scroll, sheet body scrolls, footer visible.

## 12 · Questions — answered 2026-10-26 (every recommended option)

1. **Budget lines** — keep both: the row (`1.3 GB of 24 GB used`) and step 4 (`3.9 GB of 24 GB used after this
   model`). **A.**
2. **Revision** — show the pinned commit in step 4: `Pinned to commit 7f3c1a2 — a later repo update won't change
   this model.` **A.**
3. **After Add** — the new model is **not** selected; the green `Added — … is ready to use.` says it is
   available. **A.**
4. **`Remove from list`** — next to `Remove from disk`, quiet, same `.rmbtn` (not in a `⋯`). **A.**
5. **Band `off`** — keep `Add model…` (the file downloads; it just cannot run yet). **A.**
6. **A failed download** — `Retry download` + `Remove from list`, no third action. **A.**
7. **ModelScope** — visible, disabled, `Coming soon`. **A.**
8. **Dialog width** — keep the app's 520 px; step 3 stays a scrolling list. **A.**

## 13 · Files

| File | What |
|---|---|
| `mockups/p49-custom-models.md` | this spec |
| `mockups/p49-custom-models-decisions.md` | 49a–49g with recommendations, alternatives, the 7 questions, the empty owner block |
| `mockups/p49-custom-models.html` | the review sheet |
| `changes/49-custom-models.js` | the prototype (layered on `47-registry.js`), 19 states |
| `tools/p49-review.cjs` · `p49-probe.cjs` | pairs, state sheets, measurements · the live card probe |
| `review-out/p49-custom-models/49*.png` | pairs + dialog/row/phone state sheets, 2×, light + dark |
| `review-out/p49-custom-models/measurements.json` | the numbers in §8 |
