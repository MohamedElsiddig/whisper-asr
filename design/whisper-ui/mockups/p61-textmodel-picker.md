# #61 — Choose the text model in Settings → Clean up (Mac + Linux GTK) — proposed 2026-10-30

Owner, 30 Oct: "is it possible to choose the model from here right away". Today the row is read-only:
`Text model · Chosen in Whisper ASR → System → Wording.` + `● gemma-4-26b-a4b-qat · LM Studio  Open Wording ↗`
(`GET /api/textmodel`, `TextModelRow` in `dictate/mac/Sources/WhisperDictate/Settings.swift`).

Files
- Mac sheet `p61-textmodel-picker.html` (every state; `?scene=<K>&h=480|620&scroll=end&theme=light|dark` renders one window).
- GTK sheet `p61-textmodel-picker-gtk.html` (the #58c L1-rounded Breeze skin + fonts copied verbatim from `p58-dictation-cleanup.html`).
- Captures `../review-out/p61-textmodel-picker/` from `../tools/p61-review.cjs` (file:// only; no app, no provider, no LM Studio calls).
- CURRENT (Mac) = the real built render `review-out/p58-built/58a-full-cleanup-*.png` (`--render-p58`, 840 × 860), shown as an
  840 × 620 / 840 × 480 window scrolled to the end (main column cropped, sidebar re-joined). CURRENT (GTK) = the approved #58c
  mockup: the Linux Clean up page isn't built yet (laptop).
- All model names, sizes, contexts and timings are **[sample]**.

## Changes

| # | Change | Effort | Impact |
|---|---|---|---|
| 61a | **Mac: the Text model row becomes a pop-up.** Same card, same place. Row: `Text model` / hint `App-wide: console clean-up and translate use it too.` · pop-up (236 pt, model id in mono, `Built-in`/`Cloud` tag when not LM Studio) · one status line under it with `Open Wording ↗` on the right. Saves at once (Mac Settings have no Save). | M | High: owner's ask |
| 61b | **GTK parity**: the same row in Linux Settings → Clean up (L1 rounded): `Gtk.ComboBox` (224 px) with the same sections, words and states; `Gtk.LinkButton` `Open Wording`. Applies on **Apply** like the rest of the GTK page (Q3). | M | Parity rule |
| 61c | **Backend: LM Studio sizes** in `GET /api/textmodel/models?source=lmstudio` (`size_bytes` from LM Studio's `/api/v1/models`, which `lmstudio.py` already reads; `_models_from_payload` drops it today). Without it the menu shows `loaded · context` only. | S | Nice to have |

Recommended order: 61c (tiny) → 61a → 61b.

## The menu (variant A, recommended)

Pop-up semantics: the checked item sits over the button (NSPopUpButton / GTK combo popup); it can extend past the window.

```
LM Studio · localhost:1234          (header; spinner while the probe runs)
✓ gemma-4-26b-a4b-qat     ● loaded · 15.6 GB · 128K
  lfm3-1.7b                          1.2 GB · 32K
  qwen3.5-4b-instruct                2.7 GB · 32K
Ollama · localhost:11434            (only when Ollama answered)
  llama3.2:3b                        2.0 GB · 128K
Built-in · on the worker
  Qwen3.5 2B                  downloaded · 1.4 GB
  Qwen3.8 4B                      not downloaded    (disabled; download stays in Wording)
Cloud · OpenAI
  gpt-4o-mini              not used for dictation   (disabled, D3)
Refresh List
More Options in Wording…
```

- Variant B (`MB`): only the saved source's models + `Refresh List` / `Other Sources in Wording…`. Simpler, but a Built-in
  or Ollama switch still needs the console; the owner asked for "right away", so A.
- Data: `GET /api/textmodel` (saved choice + built-in rows, no model call) when the page opens; the LM Studio / Ollama
  lists come from `GET /api/textmodel/models?source=…` **only when the menu opens** (60 s cache; `Refresh List` = `&refresh=1`).
  The console's own rule: opening the page never calls a model.
- Writing: `PUT /api/textmodel` exactly like the console card — LM Studio/Ollama `{source, model}`; Built-in
  `{source:"builtin", builtin_model:<key>}`. Never `provider_id`/cloud from here. Same password header as every other call.
- Cloud items are never selectable from dictation (D3 + owner 29 Oct "dictation never uses a cloud text model").

## States (status line under the pop-up; `Open Wording ↗` always on the right)

| Key | Pop-up | Line |
|---|---|---|
| R ready | saved model | `● Loaded in LM Studio · 128K context` |
| NL not loaded | saved model | `○ Not loaded · LM Studio loads it on the first clean-up (a few seconds)` |
| ML loading the list | menu open, saved model checked | header spinner + disabled `Looking for models…`; line `Looking for models in LM Studio…` |
| NR LM Studio not running | saved model, amber ⚠ | `⚠ LM Studio isn't running — start it, or pick a Built-in model.`; menu: `LM Studio · not running` / `No answer from localhost:1234` (disabled), Built-in still pickable |
| SV saving | disabled, new model | spinner `Saving…` (`role=status`) |
| OK saved | new model | `✓ Saved — dictation and Whisper ASR now use lfm3-1.7b.` for 4 s, then the normal line |
| LD model being loaded | new model | spinner `Loading into LM Studio… 4 s · the first clean-up waits for it` (while a clean-up/test is loading it; read from the probe's `loaded` / residency) |
| PW refused 401 | back to the saved model | `⊗ Not saved — Whisper ASR refused the password. Check it in General.` (GTK: `in Connection.`) |
| ER error / no answer | back to the saved model | `⊗ Not saved — Whisper ASR didn't answer. Still using <saved>.` (other errors: the app's own sentence) |
| BZ 409 busy (Built-in) | back | `⊗ Not saved — the worker is busy with a job. Try again in a moment.` |
| CL Wording on Cloud | `⚠ gpt-4o-mini  Cloud` amber | `⚠ Cloud isn't used for dictation — pick a local model.`; picking a local model switches the app's source (Q2) |
| NM no model | `Choose a model…` | `⚠ No text model yet — takes are pasted as spoken.` (header chip stays `Clean up · Light · no text model`) |
| OF app offline | `—` disabled | `⚠ Can't reach Whisper ASR (the app didn't answer).` |
| LONG long id | middle-truncated, full id in the tooltip and the menu | normal |
| BIS Built-in chosen | `Qwen3.5 2B  Built-in` | `○ On the worker · loads when a clean-up starts` |
| PEND (GTK only) | new model + accent `•` | `ⓘ Changes when you press Apply · now <saved>`; Apply highlighted |

## Layout and metrics
- Mac: unchanged card/row metrics (#58a built). The row grows by one 16 pt status line (~20 pt). Label column ≥ 180 pt; the
  hint fits one line at 840 pt. Checked: no sideways overflow or clipped labels in any state at 840 × 480 (and GTK 800 × 480),
  light + dark (`p61-review.cjs` sweep).
- GTK: `Gtk.ComboBox` 224 px wide, 28 px tall (Breeze); popup rows 26 px, section headers insensitive bold rows, separators.
- Header chip, GPU sharing row, Dictionary note, settings-file line: unchanged.

## Accessibility
- Pop-up: label "Text model, <model>"; menu items announce the hint (`loaded · 15.6 GB · 128K context`); disabled items keep
  their reason as text ("not used for dictation", "not downloaded").
- Status line is a live region for Saving / Saved / Not saved / Loading. Colour is never the only signal (⚠ / ⊗ / ✓ / spinner
  + words). Amber/red/green are the existing `Theme` tokens (AA on both themes, as #58a).
- Keyboard: Space/↓ opens, arrows move, Return picks, Esc closes without saving. GTK: the same via the combo.

## Hand-off checklist (after approval)
- Mac `TextModelRow` → pop-up (`Picker(.menu)` or `NSPopUpButton` wrapper with section headers + disabled rows) + status line;
  keep `Open Wording ↗` (`app.actions.openWording()`).
- `AppClient`: `textModelState()` (full GET incl. `builtin.models`), `textModelList(source:refresh:)`, `setTextModel(_:)` → `PUT`
  with an answer enum like `GpuPolicyAnswer` (`saved(state)`, `wrongPassword`, `refused(String)`, `failed`).
- Revert the pop-up to the server's state after any refusal; refresh the header chip from the PUT answer.
- Shared test vectors in `dictate/testdata/` (menu building from GET + models payloads, PUT bodies per source, cloud
  disabled, refusal mapping) so the GTK app (`dictate/linux`) passes the same cases; update `docs/plans/DICTATION-PARITY.md`.
- Tests: FakeApp `PUT /api/textmodel` (200 / 401 / 409 / 500 / timeout), probe slow / LM Studio down, cloud saved,
  no model, long id truncation, 840 × 480 render (`--render-p58` gets the new states).
- 61c: forward `size_bytes` in `_models_from_payload` (null-safe), test with the fake LM Studio.

## Open questions
1. Menu: **A** grouped by source (recommended) or **B** only the saved source?
2. Picking a local model while Wording is on **Cloud** switches the whole app off Cloud. Allow it straight away (recommended,
   the hint says app-wide) or ask first with a confirm?
3. GTK: save on **Apply** like the rest of its page (recommended, shown as `PEND`), or at once like the Mac?
4. 61c: add LM Studio sizes to the list (recommended), or show `loaded · context` only?
