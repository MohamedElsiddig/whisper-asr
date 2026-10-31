# #65 Text-to-speech engine choice (DR-1 console follow-up): spec, proposed

Design only, 2026-10-30. Nothing is built, committed or written to the live app. Owner decisions in `decisions.md` override
this spec. Source: HANDOFF DR-1 ("Open — console form"), owner 30 Oct: Paradee is the English default, LFM3 is the Arabic
default, and LFM3 can also be chosen for English.

- **Problem in the built form** (`web/src/components/WyomingForm.tsx`, read only): `engine = lang === "ar" ? "lfm3" : "paradee"`.
  1. The `Speak EN (LFM3)` preset, or editing an English LFM3 listener, shows Paradee with Paradee voices and none of them selected.
     Save then sends `engine: paradee` + `voice: en_female`, which returns **422 bad_voice**.
  2. The Arabic form lists all four LFM3 voices, two of them English.
  3. The LFM3 engine line shows the disk size as `2417.08 MB` and says "made on this machine", although the voice is made on the GPU worker.
- **Sheet:** `mockups/p65-tts-engine-choice.html`. It is self-contained: snapshots of the NEW card with the deployed CSS, embedded fonts, desktop + 390 frames and a Dark toggle.
- **Prototype:** `changes/65-tts-engine-choice.js` (`P65.apply`).
- **Captures:** `review-out/p65-tts-engine-choice/` (`tools/p65-review.cjs` via `tools/run.sh`). They are read-only: non-GET requests are aborted and provider routes are stubbed. GET `/api/wyoming`, `/api/tts/models` and `/api/workers` are fetched live and then given **[sample]** data: the DR-1 preset, the LFM3 row as gpu-laptop 192.168.1.50 reports it, listeners and HA 192.168.1.60. :9000 is a Mac without LFM3 and has no listeners. 65a3 uses the real Mac data.
- **CURRENT** is the deployed, built form and rows rendering that data. Each NEW is drawn on top of the earlier #65 changes.
- `scrollWidth = 390` in every NEW state (`raw/overflow.json`).

## Changes

| # | Change | Effort | Impact |
|---|---|---|---|
| 65a | **Engine choice for English text-to-speech.** The read-only engine line becomes two radio cards (the approved 56e `.ha-eng` pattern): **Paradee** `default` · `About 15× faster · uses no GPU memory`, and **LFM3-Audio** · `Uses about 3.3 GB of gpu-laptop's GPU, shared with Whisper`. Under the cards is one status line for the chosen engine (`LFM3-Audio · on gpu-laptop's GPU ● installed` / `Paradee · this machine's CPU · 8.46 MB ● installed` + `Open Workers & models`). Arabic has one engine, so it keeps the read-only line, now reading `LFM3-Audio · Arabic · gpu-laptop's GPU · about 3.3 GB` (GPU memory, not the 2417.08 MB disk size). Where LFM3 is not available (this Mac), the card is greyed: `Runs on the Linux GPU worker — not available here` (same words as the Arabic button today). The sample line says `made on gpu-laptop` for LFM3. The engine comes from the row or preset, which fixes the 422. | S | high |
| 65b | **Voices filtered by engine + language.** Only the chosen engine's voices that speak the listener's language: English LFM3 shows `Female` (default) · `Male`; Arabic shows `Female` (default) · `Male`; Paradee shows its four. `default` = that language's default (`en_female` is not flagged `default` by the API; use `tts.language_default`'s rule: the engine default if it speaks the language, else the language's first voice). `Home Assistant can pick another of the 2`. | S | high |
| 65c | **LFM3-Audio not downloaded / downloading.** The card stays selectable with an amber `Not downloaded yet` (or `Downloading · 41 %`). The status button reads **`Download in Voices`**: it opens Machines & models → Voices and never downloads by itself. The hint reads `Nothing downloads by itself. You can save now; it speaks once LFM3-Audio is downloaded.` Play stays disabled with the built hint. | S | medium |
| 65d | **Presets strip**: `Speak · English · LFM3-Audio (Female) :10315` sits between `Speak · English · Paradee (Heart) :10314` and `Speak · Arabic · LFM3-Audio (Female) :10316`. No UI change: the built strip renders it from the API order. It stays hidden where LFM3 isn't available (built `presetOk`). At 390 px it is the widest button and still fits. | — | low |
| 65e | *(optional)* **Listener row**: an LFM3-Audio row names its GPU worker: `voice: Female · GPU · gpu-laptop` (today `voice: Female · GPU`). Paradee is unchanged (`voice: Heart · CPU`). | S | low |

Recommended order: 65a → 65b → 65c → 65e (65d needs only a confirmation).

## Behaviour (65a/65b)

- **Initial engine:** `editing.engine` → `seed.engine` (the preset's `engine`; `FormSeed` and the preset `onClick` in `HomeAssistant.tsx` must pass it) → the language default (en → paradee, ar → lfm3).
- **Language switch:**
  - English → Arabic sets the engine to LFM3-Audio (the only one).
  - Arabic → English goes back to **Paradee** (the English default). LFM3 is one click away. *(Q2)*
  - Either way the voice is reset to that language's default.
- **Engine switch:** the voice is reset to the new engine's default for the language. While editing, send `engine` and the explicit `voice` together.
- **Kind switch to Text-to-speech:** the engine is the language default.
- **Not available here (Mac):** the LFM3 card is disabled with its reason, not hidden *(Q1)*. Arabic stays disabled as today.
- **Keyboard / a11y:** the cards are a native radio group (`role=radiogroup`, labelled "Engine"), so the arrow keys move between them. A disabled card keeps its reason in the visible text. State is never shown by colour alone (text `Not downloaded yet`, `installed`).

## States in the sheet

English LFM3 (65a alone, then 65a+b) · English Paradee · this Mac (LFM3 greyed) · Arabic · English not downloaded ·
Arabic downloading · rows. Not drawn because the built strings are unchanged: worker offline and failed download (built `vstateDot` +
56j strips).

## Implementation checklist (frontend-dev)

1. `WyomingForm.tsx`
   - Add an `engine` state, initialised as in Behaviour above.
   - Derive `vrow` from it.
   - Filter `vrow.voices` by `languages.includes(lang)`.
   - Compute the language default for the `default` tag and for `chosen`.
   - Render the English choice with the existing `engineCard`-style markup (`.ha-eng`, one `name` per form).
   - Submit `engine`.
2. `FormSeed` + preset `onClick` in `HomeAssistant.tsx`: pass `engine: p.engine`.
3. Copy (exact):
   - `About 15× faster · uses no GPU memory`
   - `Uses about 3.3 GB of <worker>'s GPU, shared with Whisper` (the worker name comes from `engines.tts.lfm3.worker_id` via `workers`; GB from `vram_mb`)
   - `Runs on the Linux GPU worker — not available here`
   - `Not downloaded yet` / `Downloading · N %`
   - `Download in Voices`
   - `Nothing downloads by itself. You can save now; it speaks once LFM3-Audio is downloaded.`
   - The sample line ends `made on <worker>, nothing is sent out.` for LFM3.
4. The Arabic engine line shows `about X GB` from `vram_mb` instead of `size_bytes` for GPU engines.
5. 65e: `engineSub` appends `· <worker name>` for `engine === "lfm3"`.
6. Tests:
   - The Speak EN (LFM3) preset posts `engine lfm3` + `voice en_female`.
   - Editing an English LFM3 row selects LFM3 and `en_female`.
   - The Arabic form lists 2 voices.
   - English Paradee lists 4.
   - en→ar→en goes back to Paradee and resets the voice.
   - Mac: the LFM3 card is disabled with its reason.
   - Absent: the button opens models, and no download call is made (spy on `api.downloadVoice`).
   - At 390 px, `scrollWidth == 390`.

## Open questions

1. On a machine without LFM3 (this Mac), show the LFM3 card greyed with the reason (recommended, as drawn) or hide the choice?
2. When switching Arabic → English, go back to Paradee (recommended, the owner's English default) or keep LFM3?
3. 65e: name the GPU worker in the row (`voice: Female · GPU · gpu-laptop`), yes or no?
