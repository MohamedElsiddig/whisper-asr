# #48 Whisper model rows · Remove from disk — spec (approved 2026-10-26, design only)

> **Approved 2026-10-26.** The owner approved every recommendation in `p48-whisper-remove-decisions.md`
> (48a–48d, Q1–Q4 all option **A**). Design only: still nothing built in `web/`, `app/`, `worker/` or
> `dictate/`; the worker-side delete route remains open (see the decisions file, “Not in this document”).

Owner addition (2026-10-26): the built-in card gets **#47f**, and the Whisper rows on **System → Workers &
models** get this compact change. Same pattern, same copy structure, different screen. Design only; nothing
built, nothing committed; #44 and #45 are untouched.

| | |
|---|---|
| Spec | this file |
| Decisions | `p48-whisper-remove-decisions.md` (#48a–#48d + owner questions) |
| Sheet | `p48-whisper-remove.html` (self-contained) |
| Prototype | `../changes/48-whisper-remove.js` — injected into the real `.models` list |
| Captures | `../review-out/p48-whisper-remove/` — 2×, light + dark, composed 1:1 |
| Tools | `../tools/p48-remove-review.cjs`, `../tools/p48-probe.cjs` |

**What is real in the captures:** the Models list, `whisper-large-v3-turbo` 1.6 GB / `whisper-large-v3` 3.1 GB,
both `installed`, the `Live` / `Final` tags, the worker cache line and this CUDA worker.
**What is simulated:** `in VRAM`, `transcribing`, `downloading`, `removed`, `both removed`, and the Mac line —
those card states are drawn from the sheet, not forced on the live worker.

## 1 · What this is

One row per Whisper model inside the **Worker** card (`System → Workers & models`). Today a row ends at its
status (`● installed` + `Live` / `Final` tags) and the only model action in the app is `Download`. There is no
way to reclaim disk space from the console, although the CUDA worker keeps a whole GGUF/CT2 folder per model.

The task: *“what is on this disk, how big is it, and how do I get rid of it safely?”* — one quiet action per
installed row, one inline question, one result line, and honest reasons while the worker is busy.

## 2 · Layout

```
MODELS   Worker cache: worker/cuda/models → /models
┌────────────────────────────────────────────────────────────────────────────────────────────┐
│ whisper-large-v3-turbo  Turbo          1.6 GB   fast · ~35–45× realtime   ● installed  Live  Remove from disk │
└────────────────────────────────────────────────────────────────────────────────────────────┘
┌────────────────────────────────────────────────────────────────────────────────────────────┐
│ whisper-large-v3  Large-v3             3.1 GB   more accurate, slower …   ● installed  Final Remove from disk │
└────────────────────────────────────────────────────────────────────────────────────────────┘
```

| Zone | Content | Notes |
|---|---|---|
| Action slot | `Remove from disk` **inside `.mst`**, after the status pill and the `Live` / `Final` tags | quiet at rest (muted text, no border), red text + red-soft background on hover/focus |
| Confirm | full-row strip under the row (`.confirm`: red-soft, red border), same shape as the swap-tick confirm | `Remove whisper-large-v3-turbo from disk?` · `Frees 1.6 GB. Recordings and transcripts are not touched.` · `Cancel` / `Remove` |
| Reason line | full-row muted line under the row | only while the action is blocked, one sentence |
| Result line | full-row green line under the row | `Removed — 1.6 GB freed.`; the row then shows `not downloaded` + `Download` |
| List-level blocker | one `.rmblock` line directly under the list | a running job: `The GPU is transcribing — models can't be removed until the job finishes.` |
| Mac header | one muted line in `.mh2` | `Managed by LM Studio — remove it there.`; **no buttons** on the rows |

Nothing else on the card moves: the folder line, `Final transcripts:` / `Live:` radios and the one-model-in-VRAM
note stay where they are.

## 3 · Copy (exact)

| Where | Text |
|---|---|
| Action | `Remove from disk` |
| Confirm title | `Remove whisper-large-v3-turbo from disk?` (the row's own model id, the row's own size) |
| Confirm sub | `Frees 1.6 GB. Recordings and transcripts are not touched.` |
| Confirm buttons | `Cancel` · `Remove` |
| Blocked — in memory | `In use — it unloads after 5 minutes idle.` |
| Blocked — a job is running | `The GPU is transcribing — models can't be removed until the job finishes.` |
| Blocked — its own download | `Wait for the download to finish.` |
| Result | `Removed — 1.6 GB freed.` |
| Mac | `Managed by LM Studio — remove it there.` |

The size in the confirm is the row's own figure (`1.6 GB` from `size_bytes` via the app's `modelGb`), so the row
and the question can never disagree. The confirm adds only what the figure does not say: **what is not touched**.

## 4 · States (8, all drawn at 2560 and 390)

| # | State | What is drawn |
|---|---|---|
| 1 | **48a** installed, idle (this worker today) | both rows: status + tags + `Remove from disk` |
| 2 | **48a** confirm | the turbo row asks; `Cancel` / `Remove`; the other row keeps its action |
| 3 | **48b** in VRAM (resident) | that row's action disabled; `In use — it unloads after 5 minutes idle.`; the other row stays removable |
| 4 | **48b** the GPU is transcribing | both actions disabled + **one** list-level line (not two identical lines) |
| 5 | **48b** downloading that model | that row's action disabled; `Wait for the download to finish.` |
| 6 | **48c** Mac (LM Studio folder) | no action at all; `Managed by LM Studio — remove it there.` in the list header |
| 7 | **48a** removed | `not downloaded` + `Download`, `Removed — 1.6 GB freed.` |
| 8 | **48a** both removed | the list with nothing on disk; each row offers `Download` |

## 5 · Interactions

- **One action per row.** `Remove from disk` replaces nothing: the status pill and the tags stay, and a row that
  is not installed shows `Download` (unchanged).
- **The confirm is inline**, under its own row, and asks about exactly that model with exactly its size.
  `Cancel` closes, `Remove` calls `DELETE …`; `Esc` cancels; focus lands on `Cancel`.
- **While blocked**, the button is `disabled` and the reason is a visible line — never a tooltip only.
- **After success** the row re-reads the worker (`loadHealth()`): `installed: false`, the size disappears from
  disk, `Removed — 1.6 GB freed.` stays until the next state change.
- **The GTX/Mac difference is the backend's**: the app renders `can_remove: false` + `remove_blocked_reason` from
  the API. The card never decides “this is a Mac so hide the button”.
- **Jobs, transcripts, audio and settings are never touched** — the confirm says so, and the endpoint must too.

## 6 · Measurements (2× captures)

| | Desktop (2560) | Phone (390) |
|---|---|---|
| Models list | 1133 × 216 → **236** | 356 × 426 → **462** |
| Model row | 1107 × 38 → **48** | 330 × 96 → **114** |
| Action button | 123 × 28 (`.btn.sm`), right end of `.mst` | 131 × 36, on the status line |
| Confirm strip | full row width, title + sub on one line, buttons right | full width, sub wraps to 2 lines, buttons split |
| Row overflow | `scrollWidth − clientWidth = 0` on both rows (the ≤1900 two-line layout unchanged) | `scrollWidth = clientWidth = 390` |

At 2560 the status column is 336 px and holds `installed` (60) + tag (32) + button (123) + gaps — no wrap. At
≤1900 px the row is already two lines (`order` 3 = speed, 4 = status), so the action simply joins the status
line; the new reason/confirm lines get `order: 5` / `7` so they never jump above the name.

## 7 · Accessibility

- `Remove from disk` carries `aria-label="Remove whisper-large-v3-turbo from disk"`; the visible text stays
  short so the row does not grow.
- Disabled buttons keep the app's inset disabled look (not just a lighter grey) so “blocked” reads as a state,
  not as a label; the reason is also plain text next to it.
- Confirm is `role="alertdialog"` with `aria-labelledby` → the question; `Remove` is the only
  `.dangerfill` button on the screen; `Cancel` has focus first; `Esc` closes.
- The result line is `role="status"` (polite) and uses `--green-ink` (4.83:1 light / 8.28:1 dark).
- The list-level job blocker is `role="status"` and names the way out in words; colour is not the only signal.
- Targets: 28 px desktop / 36 px phone, the app's own `.btn.sm` (see 48d Q3).

## 8 · Implementation checklist

**Backend (contract only — nothing built)**

- [ ] `DELETE /api/workers/{worker_id}/models/{model_id}` (or `/api/models/remove`) → `{ removed: bool,
      freed_mb, model_id }`; guarded **409** while the model is resident, while any job is transcribing on that
      worker, or while that model is downloading; **404** when absent; never deletes jobs, audio, transcripts,
      settings or the saved `final_model` / `live_model`.
- [ ] Worker: delete the model's own cache folder only (HF-style snapshot dir), keep the parent `models/`;
      answer `freed_mb` from the real folder size.
- [ ] `/health` → `worker.models[]`: add `disk_mb` (folder size), `can_remove` (bool) and
      `remove_blocked_reason` (`in_use` / `transcribing` / `downloading` / `managed_externally`), so the Mac's
      native worker answers `can_remove: false, reason: "Managed by LM Studio — remove it there."`
- [ ] `web/src/api/client.ts`: `removeModel(workerId, modelId)`.
- [ ] The download/VRAM error blocks already exist — reuse them, do not add a second error surface.

**Frontend**

- [ ] `Models.tsx` `ModelRow`: `Remove from disk` inside `.mst` when `installed && !downloading`, using
      `can_remove` / `remove_blocked_reason` from the API (never `platform === "darwin"`).
- [ ] Inline confirm → `role="alertdialog"`, `Esc`, focus on `Cancel`, `Remove` = `.btn.sm.dangerfill`.
- [ ] `rmline` (reason) / `rmline.done` (result) / `rmblock` (job) — new CSS only, `order` 5/7 inside the
      ≤1900 media query; everything else reuses `.mrow .mst .wsdot .tag .btn .confirm .mnote`.
- [ ] `loadHealth()` after a successful removal (the existing download flow does the same).
- [ ] Mac: one muted `.fold.rmmac` line in `.mh2`; the rows keep today's status only.
- [ ] Phone: 36 px action on the status line, confirm full width, buttons split.

**Tests**

- [ ] `can_remove: false` → no button anywhere in that row + the backend's reason is visible.
- [ ] Resident / transcribing / downloading → `disabled` + the matching sentence; a running job shows **one**
      line for the whole list.
- [ ] Confirm quotes the row's own size; `Cancel` deletes nothing; `Remove` calls the endpoint once.
- [ ] After success: `not downloaded` + `Download`, `Removed — N GB freed.`, `install` state re-read.
- [ ] 409 from the backend mid-click → the sentence lands in the existing error line, the row does not flip.
- [ ] 390 px: no horizontal scroll; action 36 px; confirm buttons split.

## 9 · Open questions

See `p48-whisper-remove-decisions.md` — four questions with recommendations.
