# #68 — Whisper Turbo · Arabic dialects (design spec, 7 Nov)

Status: **proposed**. Owner decisions in `decisions.md` #68 win over this spec. Design only: nothing in `web/` is changed.

- Prototype: `changes/68-arabic-dialect.js` (static DOM edits injected into the built pages; states listed in its header)
- Captures: `review-out/p68-arabic-dialect/<change>-<slug>-<desktop|phone>-<light|dark>.png`, made by
  `tools/run.sh p68-review.cjs` (helpers in `tools/p68-lib.cjs`). CURRENT is always the real built app on :8010, read-only:
  every non-GET is aborted, `/api/providers/*` is stubbed, and `/api/wyoming` is served as a frozen copy with
  [sample] addresses and Last requests, so the owner's real commands never load. Desktop 2560×1440 and phone 390×844
  at 2×, sheets composed at 5120 px (desktop) and 1600 px (phone; 2400 px with three panels).

## Purpose

The owner wants Assist AR (port 10302) to understand spoken Arabic dialects, Sudanese included. The S1 spike showed the
fine-tuned Turbo keeps dialect words where Large-v3 turns them into formal Arabic. For now the model is for Home
Assistant only; the console, Live and dictation come later, after the owner compares it with Large-v3.

Who sees it: the owner, in System → Machines & models (download it) and System → Connections (the listener).
What they must see at a glance: is it downloaded, which listener uses it, and is Large-v3 answering in the meantime.

## Names and copy

| Where | Text |
|---|---|
| Full name (listener engine card, table, notes) | **Whisper Turbo · Arabic dialects** |
| Short name (Models row, Last requests, hints) | **Turbo · Arabic dialects** |
| Language chip | `Arabic only` (neutral, like `English only` and Supertonic's `Arabic only`) |
| Models row id | `whisper-large-v3-turbo-ar` (same pattern as `whisper-large-v3-turbo`; the worker id is `large-v3-turbo-ar`) |
| Speed column | `spoken dialects · ~25× realtime` + `3.2 GB download · 1.6 GB on disk` |
| About line | `Turbo fine-tuned on 13 Arabic dialects incl. Sudanese · no word list · oddadmix · Apache-2.0` |

## 68a — System → Models row

Placed after Large-v3 and before Parakeet, so the Whisper rows stay together. It uses the existing `.mrow`. Its own
parts: the name wraps onto two lines (id, then the label and the chip), and an `About` line uses the Parakeet `Runs on`
style (`.p57-dev`). The size column shows **1.6 GB**, the size on disk after conversion. The speed column's second line
says what the download costs.

| State | Status column | Line under the row |
|---|---|---|
| Not downloaded | ○ not downloaded · **Download** | none |
| Downloading | `1 of 2 · 41% · 1.3 / 3.2 GB · 2 min left` + bar + Cancel | "Step 2 converts it on this machine's processor (about a minute). Transcription keeps working meanwhile." |
| **Converting** (new) | `2 of 2 · converting · about a minute · 0:24` + a striped bar (no fake %) + Cancel | "Converting on the processor, no graphics memory. The 3.2 GB original is deleted once the 1.6 GB copy is ready. Cancel keeps the download, so converting again takes only the minute." |
| Ready, not loaded | ● installed · `Assist AR` tag · Remove from disk | none |
| Ready, in VRAM | ● installed · `Assist AR` · ● in VRAM · Unload | none |
| Download failed | ● not downloaded (red) · Retry download | red line: "Download failed: <worker's error>" |
| Conversion failed | ● not converted (red) · **Retry conversion** | red box: "Conversion failed. <reason>. The 3.2 GB download is kept, so Retry only converts (about a minute)." |
| Checksum mismatch | ● checksum mismatch (red) · Retry download | red box: "The download doesn't match the pinned file, so it was deleted and nothing was installed. Retry downloads it again; if it happens twice, the file changed upstream — nothing will be used until the app is updated." |

- The `Assist AR` tag works like `Live` / `Final` on the other rows: it lists the listener(s) that use the model.
- One download at a time still applies (the other rows' Download buttons stay disabled while this one downloads or converts).
- It is **not** in the Final / Live radios. One `mnote` under the VRAM note: "Turbo · Arabic dialects answers Home
  Assistant's Arabic listeners only for now — it isn't offered for Final or Live yet."
- Phone: the row stacks like the others (status and buttons under the speed); the lines and red boxes come last (`order: 7`).

## 68b — the listener form and table

**Form (Edit / New listener, speech-to-text).** The 4th slot of `.ha-eng` (the grid already has 4 columns) holds
`Whisper Turbo · Arabic dialects [Arabic only]` · "spoken dialects incl. Sudanese · GPU · no word list".
- English listener: the card is disabled (dashed) with "Arabic only: set the language to Arabic". This mirrors
  Parakeet on an Arabic listener.
- The Large-v3 card drops "best for Arabic": "most accurate · any language · GPU".
- `Runs on` hint: "Turbo · Arabic dialects swaps in on the worker's GPU the first time (a few seconds)."
- Language switched to Arabic on a **new** listener: the card is picked by default (today it picks Large-v3). This
  matches the `assist_ar` preset.
- **Not downloaded** (68b5): the card stays selectable and the form can still be saved. The card text turns amber:
  "not downloaded · Large-v3 answers until it is". A hint under the cards reads "Nothing downloads by itself. You can
  save now; Large-v3 answers until Turbo · Arabic dialects is downloaded (3.2 GB, then about a minute to convert)."
  with a `Download in Models` button. This is the same pattern as the Supertonic voice hint.

**Dictionary (owner: off for this model).** The `Use Dictionary terms` box stays on the form but is disabled, with the
reason: "Off: Turbo · Arabic dialects doesn't take a word list. Your setting is kept for the other engines." While
Large-v3 is answering, the box shows ticked and reads "Only while Large-v3 answers. Turbo · Arabic dialects doesn't
take a word list." The stored `vocabulary` value is never changed. "No word list" also appears on the engine card and
in the Models row's About line, the same way Parakeet says it.

**Table, after the automatic switch of Assist AR (68b3).** The Engine cell reads `Whisper Turbo · Arabic dialects`.
- **A (recommended):** a one-time blue info strip under the row: "**Assist AR now uses Whisper Turbo · Arabic
  dialects.** It keeps the dialect words Large-v3 turned into formal Arabic. To go back, Edit → Whisper Large-v3."
  · `Got it`. One button: going back is done in Edit, not by a second button. Dismissing it is stored server-side, so
  the strip shows once on every device.
- B: no strip. A quiet line in the Engine cell, "switched from Large-v3 on 7 Nov", stays until the next edit.

**Table, model not downloaded yet (68b4).**
- **A (recommended):** switch now. The Engine cell adds an amber line, "Large-v3 answers until it's downloaded". An
  amber strip reads "**Whisper Turbo · Arabic dialects isn't downloaded yet,** so Large-v3 answers Assist AR. 3.2 GB
  download, 1.6 GB on disk." · `Download` (it starts the worker download; the strip then shows the row's progress).
  When the download finishes, the one-time note from 68b3 A replaces it.
- B: stay on Large-v3. The cell reads "→ Turbo · Arabic dialects once it's downloaded" and a blue strip says it switches
  by itself · `Download`.
- In both, Last requests tag an answer by Large-v3 as `fallback · not downloaded` (the existing `.ha-fb` chip).

## 68c — Last requests: Home Assistant's language hint (optional)

In Details → Last requests, under `Answered`, a muted line appears only when the hint differs from the listener's
language: "Home Assistant asked for English · answered in Arabic". It is neutral, not a warning: the fixed language is
working as designed. The Engine column shows `Turbo · Arabic dialects`. It wraps on the phone. The data is the
`language_hint` the S3 backend logs; with no hint, or a matching one, nothing is shown.

## Accessibility

- The chips and status words carry meaning in text (`not converted`, `checksum mismatch`), never only in colour.
- The conversion bar is `role=progressbar` with `aria-valuetext="converting, about a minute"` (no invented percentage),
  inside the `role=status` / `aria-live=polite` wrapper the download already uses.
- The failure boxes are `role=alert`. The info and amber strips are `role=status`.
- The disabled engine card and the disabled Dictionary box keep their reason as visible text, not only in a title.
- Contrast: only existing tokens are used (`--amber` on `--amber-soft`, `--primary` on `--primary-soft`,
  `--red` on `--red-soft`). All of them already pass AA in both themes in the shipped strips. No new colours.
- Buttons are the existing `.btn sm` (32 px desktop; the phone layout makes them 44 px).

## Implementation checklist (frontend, after approval)

1. `lib/models.ts`: add `turbo-ar` to `MODELS` (label `Turbo · Arabic dialects`, name `whisper-large-v3-turbo-ar`,
   languages `["ar"]`, promptable false, size 1_617_884_929, download 3_235_581_408, licence/About text). Keep it out
   of `MODEL_KEYS`, the Final/Live radios, `ModelSelect` and `LiveModelSeg` (listeners only, S7 later). Add
   `isArabicOnly` next to `isEnglishOnly`.
2. `Models.tsx` `ModelRow`: the two-line name (`.mrow.p68-row .mid` wrap), the About line, the
   `3.2 GB download · 1.6 GB on disk` second line, the `Assist AR` uses-tag from the listeners that use it, and the new
   states from the worker's download status: `downloading` (step 1 of 2), `converting` (step 2 of 2, elapsed time,
   Cancel), `convert_failed` (Retry conversion), `checksum_mismatch`. Ask backend-dev for the exact status/phase names.
3. `ModelsSection`: the one-line note under the VRAM note while `turbo-ar` is offered.
4. `WyomingForm.tsx`: the 4th `engineCard` (off unless `lang === "ar"`); Large-v3's new description; the default on
   Arabic is `turbo-ar`; the not-downloaded amber text + hint + `Download in Models` (`openModels`); the Dictionary box
   disabled with the reason (send nothing new: `vocabulary` stays as stored); the `Runs on` hint.
5. `HomeAssistant.tsx` / `lib/wyoming.ts`: `MODEL_LABEL['turbo-ar']`; the 68b3 / 68b4 strips (from the listener's
   `engine_state` + a server-side "migration note seen" flag); the `fallback · not downloaded` tag; the 68c line from
   `language_hint`.
6. CSS: reuse `.mrow`, `.mdl`, `.pbar`, `.ha-why amber`, `.ha-fb`, `.ktag`. New only: `.pbar.ind` (striped, honours
   `prefers-reduced-motion`), `.mrow > .mline` / `.mbad`, `.ha-why.info`, `.ha-ask`, `.chk.off`. Copy them from the
   prototype's CSS block.
7. Tests: an English listener can't pick the card; Arabic defaults to it; a not-downloaded save is allowed and the hint
   shows; the Dictionary box is disabled and a PATCH never sends `vocabulary`; each Models state renders its words and
   button; Retry conversion calls the convert route, not download; the 68c line only shows when the hint differs;
   no horizontal scroll at 390 px.
