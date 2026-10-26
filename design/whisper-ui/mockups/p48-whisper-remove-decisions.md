# #48 decisions — Whisper model rows · Remove from disk

Separate file on purpose: `../decisions.md` is written by another designer for other stages.
Mirrored into `../decisions.md` as short rows under “#48 — approved 2026-10-26”.
Owner addition, 2026-10-26 (“add Remove from disk to the model rows”).

## Approved 2026-10-26

**The owner approved every recommendation in this file.** No question was left open, nothing was “kept”, and no
item was modified:

- **48a · 48b · 48c · 48d** — approved exactly as drawn (**yes**).
- **Q1 · Q2 · Q3 · Q4** — all answered with the **recommended option** (Q1 A, Q2 A, Q3 A, Q4 A), see
  “Answers recorded as approved” below.
- Approval is **design only**: `web/`, `app/`, `worker/` and `dictate/` were not touched, nothing was deployed;
  #44 / #45 are untouched.

- Spec: `p48-whisper-remove.md` · Sheet: `p48-whisper-remove.html`
- Prototype: `../changes/48-whisper-remove.js` · Captures: `../review-out/p48-whisper-remove/`
- Companion change on the other screen: **#47f** (`p47-registry-decisions.md`) — same action, same confirm shape.

## Approved changes — #48a–#48d (owner, 2026-10-26)

| # | Change | Effort | Recommendation | Why |
|---|---|---|---|---|
| 48a | **The action, the question, the result.** `Remove from disk` sits at the right end of the row, after `● installed` and the `Live` / `Final` tags, quiet at rest and red on hover/focus. One inline confirm quotes the row's **own** size: `Remove whisper-large-v3-turbo from disk?` · `Frees 1.6 GB. Recordings and transcripts are not touched.` · `Cancel` / `Remove`. After success the row becomes `not downloaded` + `Download` and keeps `Removed — 1.6 GB freed.` | M | **yes** | The size is on the row, the consequence is in the sentence, and nothing is deleted until `Remove`. Reuses `.confirm`, `.btn.sm`, `.wsdot` — no new row shape. |
| 48b | **Blocked states say the real way out.** In memory → that row's action disabled with `In use — it unloads after 5 minutes idle.` Downloading → `Wait for the download to finish.` A transcribing job → **one** line under the list, `The GPU is transcribing — models can't be removed until the job finishes.` (not the same sentence twice on two rows). | S | **yes** | The CUDA worker has no Whisper unload route, so “unload it first” would be a dead end; naming the 5-minute idle unload is the truth. One line for a list-wide block is quieter and easier to read. |
| 48c | **Mac**: no buttons at all; one muted line in the Models header, `Managed by LM Studio — remove it there.` The rows keep today's status. | XS | **yes** | On the Mac the models live in the LM Studio folder and the native worker has no delete route. The line comes from the backend (`can_remove: false` + reason), not from a platform check in the UI. |
| 48d | **Phone (390).** The action joins the status line (36 px, right), the reason line wraps to two lines, the confirm spans the row with `Cancel` / `Remove` splitting the width. Measured: row 96 → 114, list 426 → 462, `scrollWidth = clientWidth = 390`. | XS | **yes** | The ≤1900 px two-line row already puts the status on its own line; the action rides along and nothing new is needed above 700 px. |

Suggested order: **48a → 48b → 48c → 48d** (48c and 48d are one-liners and can ship with 48a).

## The four questions — answers recorded as approved (2026-10-26)

Each answer is the **recommended** option in bold below; the owner approved the whole set on 2026-10-26.

**Q1 · What happens when a model is in memory? — approved: A** (the CUDA worker keeps one Whisper model resident,
and there is no unload route today)
- **A (recommended, drawn) — APPROVED:** the action is greyed and the row says `In use — it unloads after 5 minutes
  idle.` You delete it after it unloads. Nothing new to build.
- **B:** add a Whisper `Unload` action to the Worker card first (a new worker route, a new button in another
  card) so deletion is immediate. Bigger, and the Worker card is not part of this change.

**Q2 · When a job is transcribing, how should the block read? — approved: A**
- **A (recommended, drawn) — APPROVED:** one line under the list — `The GPU is transcribing — models can't be
  removed until the job finishes.` — plus both actions greyed.
- **B:** the same sentence under each row (two identical lines).

**Q3 · Button size. — approved: A (keep `.btn.sm`)** Row actions are `.btn.sm` (28 px desktop / 36 px phone)
everywhere in this app.
- **A (recommended, drawn) — APPROVED:** keep `.btn.sm` for `Remove from disk`, like `Download`.
- **B:** 32 px for every row action (an app-wide change).

**Q4 · Should deleting the model that is currently set as *Live* or *Final* be allowed? — approved: A (allowed)**
- **A (recommended, drawn) — APPROVED:** allowed — removing the file does not change the setting; the row turns
  into `not downloaded` + `Download`, and the next transcription will ask for the model per the existing
  “model missing” banner.
- **B:** refuse it (`409`) until another model is chosen. Safer-looking, but it can strand the user with a
  setting they cannot clear without a model on disk.

### Answers at a glance

| Question | Asked | Approved answer |
|---|---|---|
| Q1 | Model held in memory | **A** — action greyed, `In use — it unloads after 5 minutes idle.`; no new Whisper unload route |
| Q2 | GPU transcribing | **A** — one line under the list + both actions greyed |
| Q3 | Button size for row actions | **A** — keep `.btn.sm` (28 px desktop / 36 px phone) |
| Q4 | Removing the model set as `Live` / `Final` | **A** — allowed; the setting stays, the row turns into `not downloaded` + `Download` |

## Not in this document

- The **backend route itself** (still open, **not covered by the #48 approval**: which shape, and whether the worker
  also deletes its own stale `.lock` / partial download folders; the CUDA worker has no Whisper delete route yet).
  The spec carries the contract the UI assumes.
- Removing **the app's own uploads, audio, jobs or transcripts** — explicitly out of scope, and the confirm says
  so.
