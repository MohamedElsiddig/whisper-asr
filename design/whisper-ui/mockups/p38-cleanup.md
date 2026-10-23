# #37 Text model · #38 Clean up transcript — spec (proposed, awaiting owner)

P3.8 · **S5**. Design only; no production file was touched (`web/`, `app/`, `worker/` untouched, no
container restarted). Owner decisions live in `../decisions.md`; this stage's proposals are recorded in
`p38-cleanup-decisions.md`. The owner's answers override this spec.

| | |
|---|---|
| Sheet | `p38-cleanup.html` (light/dark toggle; `?theme=dark` pins it) |
| Prototypes | `../changes/37-text-model.js` (Wording tab), `../changes/38-cleanup.js` (job view) — injected into the real console |
| Captures | `../review-out/p38-cleanup/` (2560×1440 and 390×844, 2×, light + dark; sheets composed at 5120 / 1600, never downscaled) |
| Tools | `../tools/p38-cleanup-review.cjs` (CURRENT/NEW + states + options), `../tools/p38-cleanup-sample.cjs` (sample data + API mocks) |

**Every filename, name, model, latency, size and sentence in every image is sample data.** The app's one
real job is the owner's private recording, so the job view is the real app rendering a sample job served
to the browser only (nothing is written). The shell, cards, toolbar, tokens and components are the real
ones.

---

## 1 · What this is

Two changes that ship together, because the second is useless without the first:

- **#37 — Text model** (`System → Wording`, right column). Replaces the dashed *Text model · Next stage*
  placeholder shipped in #33. One card that answers: *which model cleans up (and translates) a
  transcript, is it running, and does it work?* Four sources, one at a time: **LM Studio**, **Ollama**,
  **Built-in**, **Cloud**.
- **#38 — Clean up transcript** (a finished job). One manual button in the job toolbar, then an
  **Original | Cleaned** switch, an optional **Show changes** diff, and a state line under the toolbar.
  The original transcript is never modified.

Who uses it: the owner, mostly on the laptop, occasionally on the phone. The task on the Wording tab is
*"is my text model ready?"* — a status you can read at a glance, not a setup wizard. The task on a job is
*"fix the names and the punctuation, then keep the original"* — one click, and nothing leaves the machine
unless the owner chose the cloud.

## 2 · #37 — the Text model card

```
┌ Text model   cleans up and translates a transcript ························ ● Ready ┐
│ [LM Studio ●][Ollama ○][Built-in ⊘][Cloud ○]                                        │
│ Base URL   [http://localhost:1234/v1        ]   ● Running                            │
│ Model      [qwen2.5-7b-instruct          ⌄ ]   32k context · 4.7 GB · loaded         │
│ ✓ Works · 0.8 s                                          [ Test ]  [ Refresh ]        │
│ Clean up sends the transcript lines to this model. Nothing else leaves this machine.  │
└──────────────────────────────────────────────────────────────────────────────────────┘
```

| Zone | Content | Notes |
|---|---|---|
| Header | `Text model` · note `cleans up and translates a transcript` · status pill | Pill is the at-a-glance answer: `Ready` · `Needs a model` · `Not set up` · `Not available here` · `Not downloaded` · `Off` · `Ready · cloud` · `Test failed` |
| Source seg | `LM Studio` `Ollama` `Built-in` `Cloud`, each with a status dot | ● green = detected/running · ○ hollow = not running · ⊘ = not available on this machine. The dot is redundant: the selected panel states it in words, and each button's `aria-label` says `LM Studio, detected` |
| Panel | Only the selected source's rows | `.kv` rows (`Base URL`, `Model`, `Provider`, `Runs on`) — the same label/value pattern as every Settings card |
| Footer | Result + **Test** + **Refresh** | `.fbar`: message left, buttons right. `Test` is the only action that costs anything; it is never automatic |
| Footnote | What is sent and where | The one place the privacy rule is stated |

Saves on change (no Save button), like the Vocabulary card next to it: picking a source, a provider or a
model is the save. `Refresh` re-detects LM Studio/Ollama and re-reads their model list.

### Sources

| Source | Detected | Panel | Not available |
|---|---|---|---|
| **LM Studio** | `http://localhost:1234/v1`, auto | `Base URL` + `● Running`; `Model` picker; Test | `● Not running` + start hint + Refresh |
| **Ollama** | `http://localhost:11434/v1`, auto | same shape | same |
| **Built-in** | Mac only (**D1 = A**) | `qwen2.5-3b-instruct` · `installed · 2.1 GB · MLX` · `this Mac · Apple M4 · loaded when needed`; or `Not downloaded` + **Download** (`2.1 GB`) | On Linux/CUDA: `Not available here` + the VRAM reason + `Use LM Studio` / `Use Ollama` |
| **Cloud** | needs a saved provider key | warning block + `Allow cloud clean-up` switch + `Provider` + `Model` + Test | `Off`: provider/model disabled, Test disabled |

The model picker reuses the shipped provider picker (`ModelPicker`): a `.pkf` field, and a `.pkpop`
popover with search, rows (`id`, display name, `32k · 4.7 GB`), a `Loaded` badge, and a footer
`4 models · read from LM Studio` + `Refresh`. On a phone the popover is already the bottom sheet.

### Copy (exact)

| Where | Text |
|---|---|
| Title / note | `Text model` · `cleans up and translates a transcript` |
| Pills | `Ready` · `Needs a model` · `Not set up` · `Not available here` · `Not downloaded` · `Off` · `Ready · cloud` · `Test failed` |
| Rows | `Base URL` · `Model` · `Provider` · `Runs on` |
| Status | `Running` · `Not running` |
| Buttons | `Test` · `Refresh` · `Download` |
| Test ok / failed | `✓ Works · 0.8 s` · `✗ No answer from localhost:1234 — is the local server on?` |
| No model | `Needs a model` · `No model loaded` · `Load an instruct model in LM Studio, then Refresh.` · `No model to test yet.` |
| Nothing running | `Not set up` · `Nothing is running on this machine` · `Start LM Studio or Ollama — Whisper ASR looks for both automatically. The built-in model runs on the Mac only.` · `No text model found.` |
| Built-in on CUDA | `Not available here` · `Built-in runs on the Mac` · `This machine transcribes on the GPU worker, and Whisper already uses its 8 GB of VRAM — a text model there would push Whisper out.` · `Use LM Studio` · `Use Ollama` |
| Built-in on the Mac | `installed · 2.1 GB · MLX` · `this Mac · Apple M4 · loaded when needed` · `One-time download · 2.1 GB` · hint `Loaded when a clean-up starts and unloaded after 5 minutes idle, so it doesn't hold memory.` |
| Cloud | `The transcript text leaves this machine` · `Lines are sent to the provider below. Audio stays here, and the original transcript is kept.` · `Allow cloud clean-up` · `You'll be asked before every clean-up.` · `Cloud clean-up is off.` · `Ready · cloud` · `key saved · tested 2 h ago` · `128k context · about $0.001 per clean-up` |
| Footnotes | `Clean up sends the transcript lines to this model. Nothing else leaves this machine.` · cloud: `Your provider key is used. Nothing is sent until you allow it here and confirm each clean-up.` |
| Picker | `Search models…` · `Loaded` · `4 models · read from LM Studio` · `Refresh` |

### Rules

1. **One source at a time.** The seg is the setting; the panel is its state. No two models are ever
   configured "just in case".
2. **Detection never blocks.** A source that is not running is still selectable — you may start LM Studio
   after choosing it, and `Refresh` re-checks. Only Built-in on Linux is a dead end, and it says why.
3. **Built-in is Mac-only** (D1 = A). On the CUDA worker the reason is the VRAM, in one sentence, with a
   way out (the two local sources).
4. **Cloud is off by default** and needs two separate acts (D3): the switch here, then a confirm on every
   clean-up. The warning names what leaves and what does not.
5. **Nothing is tested automatically.** Opening the tab must not call a model.
6. **Not in this change:** the Clean up card in the Wording tab (still the #33 placeholder), semantic
   search, translation UI.

## 3 · #38 — Clean up on a finished job

```
VIEW [Timestamps|Full text] [Compare models] | TEXT [Original|Cleaned] ⋯ Show changes (•) | TRANSCRIPT [Copy][Download] … DOCUMENTS [Generate]
──────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
ⓘ Exports and documents use the cleaned text — files are saved as …_cleaned.txt.
```

| Element | Behaviour |
|---|---|
| `Text` group | Own group between **View** and **Transcript** (recommended A; B = inside View, see `38e`) |
| `Clean up transcript` | One click, manual (**D8**). No clean-up exists yet → this is the only control in the group |
| Running | The button becomes `⟳ Cleaning up 3/7`, disabled, plus a 2 px progress line on the bottom edge of the sticky bar. The Original transcript stays readable while it runs |
| `Original \| Cleaned` | Appears **only when a clean-up exists**. `Original` is active when it finishes (D8) |
| `⋯` | `Clean up again` · `Remove clean-up` (red) |
| `Show changes` | Switch, only in **Cleaned**. Marks changed words (dotted underline + `was: …` tooltip) and changed lines (2 px left rule) |
| State line | One `.cunote` row under the toolbar, inside the card; colour + icon + text |

### States

| State | What is drawn |
|---|---|
| **Idle** | `[Clean up transcript]` only; nothing else changes |
| **No text model** | The button is present and explains itself when pressed: `No text model yet. Set one up in Wording to clean up a transcript.` + `Set up a text model` (→ `#/system?tab=text`). No dead disabled button |
| **Running** | `⟳ Cleaning up 3/7` + progress line; the transcript stays on Original |
| **Done** | Switch appears, **still on Original** (D8): `✓ Cleaned text is ready · 8 lines changed` + `View cleaned` + dismiss |
| **Cleaned** | The switch is on Cleaned; the D9 line is permanent (not dismissible) |
| **Show changes on** | Changed words underlined (hover: `was: Kimam`), changed lines carry a left rule. Known prototype limit: on a 390 px screen the `was: …` tooltip can run past the card's right edge — the build must clamp it (max-width + flip near the edge) |
| **Failed** | `Clean up failed — the original transcript is unchanged.` + `Try again`; the group returns to a `Try again` button; no switch (nothing to switch to) |
| **Remove confirm** | Inline `.confirm` bar: `Remove the cleaned text? The original transcript stays, and exports go back to the original.` + `Cancel` / `Remove` |
| **Cloud confirm** (D3) | Inline bar: `Send 14 lines (905 characters) to OpenAI · gpt-4o-mini? The text leaves this machine.` + `Cancel` / `Send and clean up` |
| **Clean-up menu** | `Clean up again` · `Remove clean-up` |
| **Download menu (Cleaned)** | Header `Cleaned text` / `Saved as …_cleaned.txt`, each item carries `cleaned` |

### Copy (exact)

| Where | Text |
|---|---|
| Group label | `Text` (hidden on a phone, like every other `.tlab`) |
| Buttons | `Clean up transcript` · `Cleaning up 3/7` · `Try again` · `View cleaned` · `Cancel` · `Remove` · `Send and clean up` |
| Seg | `Original` · `Cleaned` |
| Switch | `Show changes` |
| Menu | `Clean up again` · `Remove clean-up` |
| No model | `No text model yet.` `Set one up in Wording to clean up a transcript.` · `Set up a text model` |
| Done | `Cleaned text is ready` `· 8 lines changed` |
| Failed | `Clean up failed — the original transcript is unchanged.` `The text model stopped answering.` |
| Cleaned (D9) | `Exports and documents use the cleaned text — files are saved as …_cleaned.txt.` |
| Remove | `Remove the cleaned text?` `The original transcript stays, and exports go back to the original.` |
| Cloud | `Send 14 lines (905 characters) to OpenAI · gpt-4o-mini?` `The text leaves this machine.` |
| Download menu | `Cleaned text` · `Saved as …_cleaned.txt` · `cleaned` |
| Documents | `Documents · cleaned` |

### Rules

1. **The original is never touched.** A clean-up is a second copy (`cleanups`); `Remove` deletes only that
   copy. A failed clean-up leaves the job exactly as it was.
2. **Manual only** (D8). Nothing cleans up on its own after transcription, and the view never flips by
   itself — the switch is the owner's move.
3. **Clean up fixes names, terms, capitalisation and punctuation.** It never rewrites the meaning; a line
   the model cannot handle is left as it was, not dropped.
4. **Exports and documents follow the switch** (D9): files are named `…_cleaned.txt`, and the state line
   says so while Cleaned is active.
5. **Cloud asks every time** (D3). The allow switch in Wording is not consent for the next transcript.
6. **Diff is a reading aid, not an audit.** `Show changes` marks what the model changed; the original is
   always one click away.
7. **Phone:** the toolbar wraps instead of scrolling sideways (`38f`), so `Copy`, `Download` and
   `Generate` — unreachable at 390 px today — become one tap away.

## 4 · Measurements (2560×1440 / 390×844)

| | Desktop (2560) | Phone (390) |
|---|---|---|
| Text model card | 1135 × 314 px (was: an 83 px dashed placeholder) | 358 × 505 px |
| Source seg | 382 × 40 (buttons 105 × 30) | 330 × 86 (2 × 2 grid, buttons 158 × 36) |
| `.kv` row | 983 × 49 | 356 × 74 (label above value) |
| Base URL field / picker | 320 × 30 | 330 × 36 (full width) |
| Footer | 48 px; Test 47 × 28 | 56 px; Test and Refresh split the width, 36 px tall |
| Job toolbar | 1928 × 59; content 1928 (no overflow) | 356 × 201 with `38f` (4 rows); 356 × 56 today, content 861 → a sideways scroller |
| `Text` group | 391 × 40 (seg 161, `⋯` 40 × 31) | 346 × 40 (own row) |
| State line | 1928 × 37 | 356 × 80 (2 lines) |
| Page scroll | none | none (`scrollWidth` 390) |

## 5 · Frontend checklist

**#37**
- [ ] New `web/src/components/TextModel.tsx` card, mounted in `System.tsx`'s `#stpanel-text` right column,
      replacing the first `NextStageCards` deck (keep the Clean up deck until #39/#40).
- [ ] Reuse `ModelPicker`'s `.pkf`/`.pkpop`/`.pks`/`.pkl`/`.pkft` markup for the model list; do not write a
      second picker.
- [ ] Reuse `.seg`, `.kv`, `.fbar`, `.pill`, `.field`, `.sel`, `.sw2`, `.link` — no new component primitives.
- [ ] New CSS only for: `.tmseg` (seg spacing), `.tmdot` (the three dot states), `.tmnote`, `.tmwarn`,
      `.tmallow`, `.tm .field/.pkf` widths. Keep it in one `/* change 37 */` block in `styles.css`.
- [ ] Settings shape: `text_model = { source, base_url, model, cloud_provider, cloud_model, cloud_allowed }`;
      save on change; `GET /api/textmodel/detect` returns `{lmstudio:{running,models[]}, ollama:{...}, builtin:{available,installed,size}}`.
- [ ] States to implement: loading, nothing detected, not running, no model, test ok, test failed, built-in
      unavailable (linux), built-in download (`POST /api/textmodel/builtin/download` + progress), cloud off,
      cloud allowed, save error (`Couldn't save the text model.` + `Retry`).
- [ ] Do not call a model on mount. `Test` is the only call, and it is user-initiated.
- [ ] `aria-label` on each seg button carries the state in words; the dot is `aria-hidden`.

**#38**
- [ ] `ExportBar.tsx`: new `Text` group between the View and Transcript groups (a `tsep` on each side),
      driven by `job.cleanup`.
- [ ] `job.cleanup = { status: "running"|"done"|"failed", progress, lines_changed, words_changed,
      provider, model, error, sec }` on `JobDetail` (P38-PLAN data model: `cleanups`).
- [ ] `POST /api/jobs/{id}/cleanup` (409 when no text model), `DELETE /api/jobs/{id}/cleanup`,
      `GET /api/jobs/{id}?cleaned=1` or `segments_cleaned` in the detail payload — the switch must not
      refetch the whole job on every toggle.
- [ ] Keep the view state in `localStorage["transcriptText"] = "original"|"cleaned"` next to
      `transcriptView`, but **reset to Original when a job is opened** (D8).
- [ ] Diff: the backend returns per-segment changed ranges (word indices) or the aligned pairs; do not diff
      in the browser at render time.
- [ ] Exports: `?cleaned=1` on `/export.*`, `_cleaned` in the file name; documents read the same flag.
- [ ] Reuse `.confirm` for both confirmations (no modal); `.cunote` is a new row class (one block).
- [ ] `aria-live="polite"` on the running button and the state line; `aria-pressed` on the switch seg.
- [ ] Phone (`38f`): `.acts.tb { flex-wrap: wrap }` + `.tgrow { display:none }` + Documents full width at
      ≤1180 px, and the toolbar seg buttons at 12.5 px / 9 px padding ≤700 px. Verify
      `scrollWidth === clientWidth` on `.acts.tb` and no page scroll at 390.

## 6 · Open questions (recommendations first)

1. **Text group placement** — A: own `Text` group between View and Transcript (**recommended**, drawn in
   `38c`), or B: inside the View group right after `Timestamps | Full text` (`38e`)?
2. **`Show changes`** — a switch in the toolbar (**recommended**) or an item in the `⋯` menu?
3. **After a clean-up** — `⋯` holds `Clean up again` + `Remove clean-up` (**recommended**), or keep a
   visible `Clean up again` button and put only `Remove` in the menu?
4. **Phone toolbar** — wrap so every action is reachable (**recommended**, `38f`, costs ~3 extra rows and
   the sticky bar becomes ~330 px), or keep today's sideways scroller?
5. **Sticky on a phone** — keep the toolbar pinned (today) or let it scroll away at ≤700 px when it wraps?
6. **Wording tab** — leave the `Clean up` placeholder for #39/#40 (**recommended**), or turn it into a
   one-line summary card (model + last clean-up) now?
7. **Built-in on Linux** — show it unavailable with the VRAM reason (**recommended**, it explains the
   architecture) or hide it entirely on non-Mac machines?
8. **Progress** — batch count `3/7` (**recommended**) or a percentage?
9. **Cloud** — allow switch in Wording + confirm per action (**recommended**, D3), or confirm only?
10. **Labels** — `Clean up transcript` (button) / `Cleaned` (seg) / `Clean up` (menu) — or `Clean up` /
    `Cleaned text` throughout?

### Found while drawing (pre-existing, not part of #37/#38)

- **The job toolbar overflows at 1280 px**: `.acts.tb` is `flex-wrap: nowrap`, so with the two-column job
  layout `Copy`, `Download` and `Generate` are pushed outside the card and clipped (measured: 1068 px of
  content in a 648 px bar; `Generate` ends at x = 1294 with a 1280 px page). At 390 px it is a sideways
  scroller (861 px of content in 356), so those actions are off-screen until swiped. `38f` fixes both:
  wrapped, the phone toolbar measures `scrollWidth = clientWidth = 356`.
- **`Compare models` + the View seg do not fit one phone row**: 352 px of content in a 328 px padded row.
  `38f` also drops the toolbar seg buttons to 12.5 px / 9 px padding at ≤700 px (View group → 323 px), so
  the row no longer overflows.
