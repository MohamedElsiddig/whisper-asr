# #49 · Add a custom clean-up model — decisions (**approved 2026-10-26**)

> **Approved 2026-10-26.** The owner approved every recommendation: **49a–49g** as drawn, and **Q1–Q8** each with
> the recommended option. Approval is **design only** — `worker/`, `app/`, `web/` and `dictate/` are untouched,
> nothing is built, no route or `custom.json` exists.

Separate file on purpose: `../decisions.md` is maintained by the other designers for the other changes; the
approval is mirrored there as a short `## #49` block.

Spec: `p49-custom-models.md` · Sheet: `p49-custom-models.html` · Prototype: `../changes/49-custom-models.js`
(layered on the approved `47-registry.js`) · Captures: `../review-out/p49-custom-models/` (2× device pixels,
light + dark, never downscaled).

**Nothing is built.** No route exists, `custom.json` does not exist, ModelScope does not exist. The Qwen3.5 /
Qwen3.8 rows and every size in the flow are **illustrative**; the card, GPU and Qwen2.5 rows are the real machine.

---

## Approved 2026-10-26 — #49 Add a custom model — **approved, every recommendation**

| # | Change | Effort | Decision | Why |
|---|---|---|---|---|
| 49a | **Hugging Face in v1, ModelScope visible but not available.** Step 1 is two radio cards; `ModelScope` is disabled with a `Coming soon` chip and one line saying what it is. Hugging Face is preselected, so the step is one keystroke (`Continue`). | S | **approved — A:** Hugging Face only** | One adapter means one set of error sentences, one CDN allowlist and one licence reader. ModelScope's API answers `200` with an error body and its CDN is a different domain — a second adapter is a second failure surface, and it buys nothing today (the models the owner wants are on HF). The disabled card costs 63 px and tells the truth about the roadmap. |
| 49b | **The field takes `owner/name`, never a file URL.** A pasted `…/resolve/main/x.gguf` URL gets the worker's own sentence (`That isn't a repository id…`). The dialog then resolves the repo, lists its single-file GGUFs and takes the file from the list. | S | **approved — A:** no direct URL, in v1 or later** | A URL breaks the two invariants the whole design rests on: the size ceiling is known *before* the download, and the sha256 is checked *before* the file is renamed into place. It would also drag the SSRF/redirect/allowlist stack into the worker for no user benefit — the repo id is on the same page as the file. |
| 49c | **Licence is required, unknown is refused.** Step 4 shows `Licensed Apache-2.0 · View licence`, a required tick (`I'll use this model under its licence.`) and the card verdict. A repo with no licence named cannot be added; `other` + a `license_name` is allowed through the tick. The peak is `estimated` until the first real load measures it. | S | **approved — A:** tick + refuse unknown** | The user is choosing to run someone else's weights; one tick is the minimum record that they saw the licence. Refusing "unknown" keeps the list clean of unpinned community uploads with no terms, and `other` covers the Qwen-research style licences that name themselves. Never invent a VRAM peak: `needs a first load to size` is honest, and it becomes a measured number after the first run. |
| 49d | **Caps, in one place.** 12 GiB per file, 24 GiB for all custom models, 5 models; all env-overridable. The row shows `<n> GB of 24 GB used`, step 4 shows `3.9 GB of 24 GB used after this model`, and a blocked row names the cap that stopped it (`Too big for one file — the limit is 12 GB.`, `Custom models are using 24 GB of 24 GB — remove one to add another.`). | S | **approved — A:** 12 / 24 / 5** | The card's own disk is a laptop SSD shared with Whisper models; 24 GB is roomy for 8 GB-card models (2–5 GB each) without letting one repo eat the disk. 12 GB per file refuses the BF16-of-9B class that could never load on this card anyway, before a byte is fetched. |
| 49e | **Two removals, two meanings.** `Remove from disk` deletes the file and keeps the entry (so a row can be re-downloaded); `Remove from list` drops the entry, and only appears when nothing is on disk. Both are the quiet `.rmbtn`; both are refused while loaded or downloading (47f-A's `Unload`/`Wait for the download to finish.`). | M | **approved — A:** keep the entry** | Losing a downloaded 2.6 GB file because you wanted it out of a dropdown is the wrong default; and a custom model the owner added deliberately should not vanish on a stray click. The two labels also make the two outcomes obvious without a menu. |
| 49f | **Revision pinned at add time.** The dialog resolves `main` → commit sha; the download and the stored entry use that sha, and the id is `custom-<slug>-<sha256[:8]>`. A later push to the repo cannot change what this machine runs. **No UI surface** beyond the id (see Q2). | S | **approved — A:** pin at add time** | A mutable branch is not a model identity: without a pin, a "same" repo can swap the file under an existing row and the checksum would only fail later. Pinning costs one API call and makes `Remove from disk` + re-download reproducible. |
| 49g | **`Add model…` is a quiet link at the right end of the Model row's facts line**, with the budget next to it (`· 1.3 GB of 24 GB used`) — not a third button in the card header. On a phone it wraps to its own 44 px row under the facts. | S | **approved — A:** quiet link on the row** | The card header's top-right is already `Test` + `Refresh` (#44 answer 7); the row's action slot is the one action for the selected model (#44b). Adding a third button makes a rare, optional action look like the main one. The link sits exactly where the model list and the disk numbers are. |

Suggested order: **49g + 49a + 49b together** (the entry and the first two steps are one flow), then **49c**
(licence/verdict — the step that can block), then **49d** (caps; mostly copy), then **49e** (the two removals),
then **49f** (pin — invisible, but it must land with the first download or the entries are unpinned).

### The alternative, for the record

| # | Alternative | Why it is not recommended |
|---|---|---|
| 49a-B | Both Hugging Face **and** ModelScope in v1 | A second adapter (its own auth-less resolve, its own CDN domain, its own error dialect where failures come back as HTTP 200 with a `Code` body) for models that are on HF anyway. It also doubles the licence-metadata problem: ModelScope returned an empty `LicenseLink` for the one repo checked. |
| 49b-B | Accept a direct `.gguf` URL as well | No size or licence before the download, no sha256 to check against, and the worker becomes a general-purpose fetcher (SSRF, redirects, allowlists). The id is one copy-paste away on the same page. |
| 49c-B | Add without a tick when the licence is permissive (Apache/MIT) | The tick is not about the terms, it is about the record: *this machine may use these weights*. A "permissive = no tick" rule means the record depends on a string the Hub might change. |
| 49c-C | Publish a computed "when loaded" figure for custom models | llama.cpp's KV cost is not derivable for every architecture (hybrid SSM models have no simple formula), and a wrong number on this card is worse than `estimated`. Measure on first load, then replace the word. |
| 49d-B | One global cap shared with Whisper models | Whisper models are the app's own; custom text models are the owner's experiments. One budget would let an experiment evict the ASR model. |
| 49e-B | One `Remove` that always deletes the file and the entry | Destroys 2.6 GB on a single click with no way back except re-downloading; and it makes "keep the entry, free the disk" impossible — which is exactly what an 8 GB laptop owner wants every few weeks. |
| 49f-B | Track `main`, re-resolve on every download | A row can silently become a different file; the stored sha256 then fails the checksum and the owner sees a "corrupt download" for a model that was never corrupt. |
| 49g-B | A `+ Add model` button in the card header, next to `Test`/`Refresh` | It reads as a primary action, competes with `Test`, and separates the action from the list it changes. |

## Answers — recorded as approved (2026-10-26)

Every question was answered with the **recommended** option. The owner approved the whole set on 2026-10-26
("each recommended option").

**1 · Sources — Hugging Face only, or both?**
- **A (recommended, drawn):** Hugging Face works; ModelScope is listed and disabled with `Coming soon`.
- **B:** both in v1 — double adapter, double error copy, and ModelScope's CDN is a different registrable domain.

**2 · A direct GGUF URL — allow it or not?**
- **A (recommended, drawn):** no. The field takes `owner/name`; a pasted URL gets the id sentence.
- **B:** allow `…/resolve/main/file.gguf` too — loses the pre-download size/licence/sha checks.

**3 · Licence strictness.**
- **A (recommended, drawn):** tick required always; a repo that names no licence is refused; `other` + name is
  allowed through the tick; the peak stays `estimated` until measured.
- **B:** no tick for permissive licences (the record then depends on a Hub field).
- **C:** compute the peak for every custom model (not derivable for all architectures).

**4 · Caps.**
- **A (recommended, drawn):** 12 GiB per file · 24 GiB total · 5 models, env-overridable, each with its own
  sentence.
- **B:** one cap shared with the Whisper models (an experiment could evict the ASR model).

**5 · Deletability.**
- **A (recommended, drawn):** `Remove from disk` keeps the entry; `Remove from list` only when nothing is on disk.
- **B:** one `Remove` that deletes both.

**6 · Revision pinning.**
- **A (recommended, drawn):** pin `main` → commit sha at add time; id carries the sha256 prefix.
- **B:** follow `main` on every download.

**7 · `Add model…` placement.**
- **A (recommended, drawn):** a quiet link at the right end of the Model row's facts line, with the budget
  (`1.3 GB of 24 GB used`).
- **B:** a `+ Add model` button in the card header next to `Test`/`Refresh`.

## The questions, with the answers recorded

1. **Two places show the budget** — the row (`1.3 GB of 24 GB used`) and step 4 (`3.9 GB of 24 GB used after
   this model`). Keep both (**recommended**: one answers "how full", the other "will this fit"), or only step 4?
2. **Show the pinned commit?** 49f is invisible today. Add one line in step 4 (`Pinned to commit 7f3c1a2 — a
   later repo update won't change this model`) (**recommended**: it is the only visible proof the pin exists),
   or keep it invisible?
3. **After Add, select the new model?** Recommended **no** — adding is not switching; the green
   `Added — … is ready to use.` line says it is available.
4. **`Remove from list`** — next to `Remove from disk`, quiet (**recommended**), or inside a `⋯` menu so no row
   ever shows two destructive labels?
5. **Band `off`** (no local text model at all): keep `Add model…` (the file downloads fine, it just cannot run)
   (**recommended**), or hide it until the card can run a model?
6. **A failed download** — `Retry download` + `Remove from list` (**recommended**), or a third
   `Delete the partial file`?
7. **ModelScope** — visible + disabled + `Coming soon` (**recommended**), or absent until it ships?
8. **The 520 px dialog** — keep the shipped modal width (**recommended**, it is the app's own dialog), or widen
   step 3 to 620 px so the file rows fit on one line?

## Build notes — 2026-10-28 (implementation)

1. **The delete route's query parameter is `?model=`, not `?id=`** (spec §7 corrected): both halves and the
   contract use `model`, matching the other text-model routes. Recorded here so the web half is not built from the
   old spelling.
2. **`.incoming/<sha>.part` is not used**: downloads keep the existing in-folder `<file>.gguf.part` quarantine (the
   downloader already counts, cancels and sweeps it), same volume, same atomic rename. No second staging dir.
3. **The repository field also accepts a full `https://huggingface.co/<org>/<repo>` URL**, optionally
   `/tree/<rev>` (owner addition 2026-10-28), normalised to repo + revision; a direct `.gguf` URL and any other
   host are refused with their own sentences.
4. **The arch gate is the image's own table**: `SUPPORTED_ARCHITECTURES` is derived from the built `libllama.so`
   (`LLM_ARCH_NAMES`, llama.cpp 0.25.3 / lib 0.5.0 inside `llama-cpp-python 0.3.36`) and a test re-derives it, so a
   rebuilt worker fails the test instead of publishing a false "does not support X".
5. **A probe result is not a sentence about the architecture when the header named none** — that case uses
   `This worker's llama.cpp could not load <file> — try another quant, or update the worker.`
6. **New copy not in the approved spec** (truthful, shipped; listed for the owner's yes/no): the two inspect
   warnings (`The GGUF header of N file(s) could not be read…`, `Only the first N GGUF files were read.`),
   `Hugging Face doesn't publish a checksum for this file, so it can't be verified.` (non-LFS files),
   `This model's memory use isn't known, so the context can't be checked against this card.` (409, `context_unknown`),
   `Custom models need a worker update — update the worker to add models.`, `The worker took too long to read the
   repository — try again.`, and the load-failed sentence in 5.
7. **A custom row never publishes a peak**, so the row reads `<disk> GB on disk · needs a first load to size ·
   llama.cpp · <licence>` instead of the drawn `3.7 GB when loaded (estimated)`. The worker's `peak_mb` is `null`
   and `vram_unknown: true` for every custom row (49c: never invent a peak), so the drawn `(estimated)` branch is
   unreachable until a real load measures it. Truthful wording kept; owner yes/no owed.
8. **Step 4's `This card` line reuses the saved model's band verdict** (`fits if Whisper is unloaded`, etc.) unless
   the chosen file alone is larger than the card, so for a big file on a small card it can quote a verdict the
   worker never made for that file. The file list's per-row block reasons and the add-time worker refusal still
   stop a file that cannot run; the sentence is the open copy question. Owner yes/no owed.

## Owner answers

**Approved 2026-10-26 — every recommendation, nothing modified.** Recorded here in the owner's terms; the
detail of each answer is in the block above.

| # | Answer | Date | Note |
|---|---|---|---|
| 49a | **approved** — Hugging Face in v1; ModelScope stays visible, disabled, `Coming soon` | 2026-10-26 | |
| 49b | **approved** — `owner/name` only, never a direct GGUF URL | 2026-10-26 | |
| 49c | **approved** — licence tick required; a repo with no named licence is refused; peak stays `estimated` until the first load | 2026-10-26 | |
| 49d | **approved** — 12 GiB per file · 24 GiB total · 5 models, env-overridable, each cap with its own sentence | 2026-10-26 | |
| 49e | **approved** — `Remove from disk` keeps the entry; `Remove from list` only when nothing is on disk | 2026-10-26 | |
| 49f | **approved** — resolve `main` → commit SHA at add time; id carries the sha256 prefix | 2026-10-26 | |
| 49g | **approved** — quiet `Add model…` at the right end of the Model row's facts line, with the budget | 2026-10-26 | |
| Q1 | **A — both budget lines** (row `1.3 GB of 24 GB used`, step 4 `3.9 GB of 24 GB used after this model`) | 2026-10-26 | |
| Q2 | **A — show the pinned commit** in step 4 (`Pinned to commit 7f3c1a2 — a later repo update won't change this model`) | 2026-10-26 | drawn in the prototype and the sheet; in the spec §3 step 4 |
| Q3 | **A — no**: adding a model never selects it; the green `Added — … is ready to use.` says it is available | 2026-10-26 | |
| Q4 | **A — `Remove from list` next to `Remove from disk`**, quiet, same `.rmbtn` | 2026-10-26 | |
| Q5 | **A — keep `Add model…` when the band is `off`** (the file downloads fine; it just cannot run yet) | 2026-10-26 | |
| Q6 | **A — `Retry download` + `Remove from list`**, no third action | 2026-10-26 | |
| Q7 | **A — ModelScope visible + disabled + `Coming soon`** | 2026-10-26 | |
| Q8 | **A — keep the 520 px dialog** (the app's own modal width) | 2026-10-26 | step 3 stays a scrolling list |
