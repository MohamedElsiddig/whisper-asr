# #57 English fast engines (Parakeet v2 + LFM3-Audio): spec, proposed

Design only, 2026-10-29. Nothing is built, committed or written to the live app. Sources: `docs/plans/PARAKEET-PLAN.md`
(§4 behaviour, §7 screens, §10 "all 16 approved" + the 29 Oct notes) and `docs/plans/WYOMING-PLAN.md` (§4 LFM3-Audio, §12).
Owner decisions override this spec.

- **Sheet:** `mockups/p57-english-engines.html`, self-contained (real `styles.css`, fonts and icon sprite embedded; the
  fragments are the injected states dumped from the real page), light/dark toggle, desktop + 375 px phone frames.
- **Prototype:** `changes/57-english-engines.js`, injected on the real page (`window.__S52 = {state}`).
- **Captures:** `review-out/p57-english-engines/`, made with `tools/p57-review.cjs` (read-only: non-GET aborted,
  provider `/models` + `/test` stubbed). Fragments for the sheet: `tools/p57-dump.cjs`; sheet: `tools/p57-sheet.py`.
- **Images:** `57x-<slug>-zoom-{light,dark}.png` = 2560×1440 at 2×, cropped to what changes (CURRENT/BEFORE on top,
  NEW below). `-desktop-` = the full 2560×1440 viewport side by side. `-phone-` = 390×844 at 2×.
- **[sample]:** every Parakeet / LFM3 row, state, size and model value, the laptop rows (drawn on the Mac page:
  the live app is the Mac), `gpu-laptop`; transcript lines are masked `[sample]`; `/Users/<name>`.

**Fixed by the owner (not redesigned here):** defaults unchanged, both engines opt-in; Parakeet English only,
falls back to **Large-v3** with a visible note; Auto uses Whisper detection and picks Parakeet only at English
p ≥ 0.8; Dictionary not applied and said so; Live with Parakeet only when the language is English; no word
timestamps; CC-BY-4.0 credit on the row; laptop "Runs on: CPU / GPU" (S0-L sets the default). LFM3-Audio: English
only, through LM Studio, no timestamps, misses proper nouns, context 20480 (~3.3 GB, owner figure), Turbo fallback
after 5 s (Wyoming), shown only when LM Studio has it, #54 residency (load only if not loaded; unload only ours).
**56e** (engine picker + English-only guard in the HA form) is approved and only referenced here: the same words
("English only") and the same disable-with-reason rule.

**Rules followed:** shipped classes only (`.mrow .ktag .tag .mem .wsdot .seg.sm .mdef .radio .sel .wsel .mvram
.mreason .orow .ohint .btn.sm`), new CSS prefixed `p57-`; "English only" is a neutral `.ktag`, never a warning
colour; disabled options keep a reason in words (colour never the only signal); one primary per view (Record /
Run <model>); phone targets 36–40 px, `scrollWidth = 390` in every captured state (`raw/measure.json`).

## Changes

| # | Change | Effort | Impact |
|---|---|---|---|
| 57a | Model rows: Parakeet v2 + LFM3-Audio (Mac, laptop CPU, laptop GPU) | M | high |
| 57b | Job page: fallback note | S | high |
| 57c | Transcribe → Options: model picker + English guard + Auto behaviour | S | high |
| 57d | Default radios + fallback model picker | S | medium |
| 57e | Compare: B model picker (3+ models) | M | medium |
| 57f | Live with an English-only engine | S | medium |
| 57g | Dictionary note (card, job, names field) | S | medium |
| 57h | Error / empty states | S | medium |
| 57i | History: Model column + filter | S | low |
| 57j | Phone layout | S | medium |
| 57k | API page: model ids (text only, no image) | S | low |

### 57a · Model rows (Workers & models)

- **Problem:** the list knows two Whisper rows; Parakeet needs a third with its limits visible, LFM3-Audio is not a
  worker model at all (LM Studio serves it), and on the laptop Parakeet can run on CPU or GPU.
- **Proposal:** two rows in the existing `.mrow` grid, after Large-v3.
  - Parakeet: `parakeet-tdt-0.6b-v2` · `Parakeet v2` · chip `English only` · `2.5 GB` (laptop CPU `0.7 GB`) ·
    `fastest · English recordings` · licence line `NVIDIA Parakeet TDT 0.6B v2 · CC-BY-4.0`.
    Status/actions as on the other rows: `Download` → progress → `installed` (+ `in RAM` / `in VRAM`) → `Unload` /
    `Remove from disk` (laptop); Mac keeps `Managed by LM Studio — remove it there.`
  - Laptop only, a full-width sub-line: `Runs on [CPU | GPU]` + one consequence line —
    CPU `CPU · 0.7 GB files · no VRAM — the GPU stays free for Large-v3`;
    GPU `GPU · 2.5 GB files · about 3 GB VRAM — swaps with Large-v3 (one model in VRAM)`.
    Switching to a device whose files are missing downloads them (the row shows the normal progress).
  - LFM3-Audio: `lfm3-audio-2b` · `LFM3-Audio` · chips `English only` `LM Studio` · `3.3 GB` (memory at 20K context) ·
    `fast · English · no timestamps` · `LiquidAI LFM3-Audio-2B · LFM licence`.
    No Download / Remove (LM Studio owns the files). States: `not loaded · loads on first use` · `loaded in LM Studio`
    + `20K context` + `Unload` (only an instance we loaded, #54) · `LM Studio not running` (57h).
    The row appears only when LM Studio lists the model.
  - Footer: Mac `… LFM3-Audio is listed because LM Studio has it.`; laptop `Only one Whisper model stays in VRAM.
    Parakeet v2 on the CPU needs none; LFM3-Audio's memory is held by LM Studio.`
- **Images:** 57a (Mac), 57a2 (laptop CPU), 57a3 (laptop GPU).
- **Open:** Q1, Q2, Q3.

### 57b · Job page: fallback note

- **Problem:** a job asked for Parakeet (or LFM3) may run on Whisper; the meta line would just say `large-v3`.
- **Proposal:** one neutral strip between the header and the tabs (same place as the 52c tab strip, not a warning):
  `Asked for Parakeet v2 · Arabic detected · transcribed with Large-v3` /
  `Asked for LFM3-Audio · LM Studio wasn't running · transcribed with Large-v3`. The meta line keeps the model
  that really ran. Driven by `model_requested` + `model_note`; the History row shows `fallback from Parakeet v2` (57i).
- **States:** fallback (language), fallback (LM Studio down / 5 s budget), none (no strip).
- **Images:** 57b, 57b2.

### 57c · Transcribe → Options: model picker, English guard, Auto

- **Proposal:** the Model select gains two options, grouped `Any language` (Turbo, Large-v3) / `English only`
  (`Parakeet v2 (English only)`, `LFM3-Audio (English only)` (the 220 px select cuts longer labels)). When an English-only model is
  picked, one note under the row, by language:
  - Auto: `Auto: English → Parakeet v2 · anything else → Large-v3. Change` (link to Workers & models, 57d).
  - Arabic: `Arabic uses Large-v3 — Parakeet v2 is English only.`
  - English: no note.
  The summary line under Record follows (`Parakeet v2, else Large-v3` / `Large-v3`).
- **Images:** 57c (Auto, recommended), 57c2 (picker open), 57c3 (Arabic).
- **Open:** Q4 (LFM3 for console jobs).

### 57d · Default radios + fallback picker

- **Proposal:** `Final transcripts:` and `Live:` gain `Parakeet v2 (English)`. With Parakeet as Final, a sub-line
  `Other languages use [Large-v3 ▾] · Auto picks Parakeet only when it's clearly English` (`parakeet_fallback_model`,
  Large-v3 default, Turbo). Footer: `Parakeet v2 is English only: Arabic, and anything Auto doesn't hear as English,
  uses the model you pick here. Live uses Parakeet only when you set the language to English.` LFM3 is not a default
  (no timestamps).
- **Image:** 57d.

### 57e · Compare: B picker

- **Problem:** Compare flips Turbo ↔ Large-v3 (`otherModel`); with three or four models it needs a choice.
- **Proposal:** `Compare with [model ▾]` above the existing sentence; lists installed models except A. Disabled with
  the reason: Parakeet / LFM3 on a non-English job (`English only — this recording is Arabic`), LFM3 always
  (`no timestamps — can't be lined up by time`). Default pick: Parakeet for an English job if installed, else the
  other Whisper. Button `Run <model>`; the grid header, legend and Keep/Use buttons take the picked label.
- **Images:** 57e (English), 57e2 (Arabic).

### 57f · Live with an English-only engine

- **Proposal:** the Live model segment gains `Parakeet v2`. Auto/Arabic: disabled, tooltip and hint
  `Parakeet v2: set the language to English to use it live`. English: enabled; hint `Parakeet v2: English only,
  shortest delay`; switching the language away puts Live back on Turbo (`… puts Live on Turbo`). LFM3 not offered live.
- **Images:** 57f (Auto), 57f2 (English).

### 57g · Dictionary note

- **Proposal:** three quiet lines, no new card:
  - Dictionary card footer: `Whisper models use these words, and LFM3-Audio gets them as spelling hints. Parakeet v2 can't take a word list.`
  - Job page of a Parakeet job: `Dictionary not used — Parakeet v2 can't take a word list.` (from `vocab_skipped`).
  - Options with Parakeet + English: names field read-only, placeholder `Names & terms — Parakeet v2 doesn't use
    them`, note `Dictionary not used — … Pick a Whisper model if names matter.`
- **Images:** 57g, 57g2, 57g3.

### 57h · Error / empty states

| State | Where | Copy | Way out |
|---|---|---|---|
| Mac add-on missing | Parakeet row | `Needs the Parakeet add-on — run make setup-parakeet` | `Copy command` (no Download) |
| Worker doesn't offer it | Parakeet row | `Not available on gpu-laptop — update the worker` | — |
| Not enough VRAM (GPU) | Parakeet row (`.mvram`) | `Not enough VRAM to load Parakeet v2 on the GPU. It needs about 3 GB; 1.2 GB is free on gpu-laptop.` | `Run it on the CPU` |
| LM Studio not running | LFM3 row | `LM Studio not running` + `Start LM Studio (host.docker.internal:1234) to use LFM3-Audio. Jobs that ask for it use Large-v3 meanwhile.` | — |
| LFM3 not loaded | LFM3 row | `not loaded` + `Loads with a 20K context (about 3.3 GB VRAM) and unloads after 10 min idle — unless you loaded it yourself.` | `Load` |
| LFM3 not in LM Studio | — | row hidden | — |
| Picker | Options | `Parakeet v2 · not downloaded · System → Workers & models`, `LFM3-Audio · LM Studio isn't running` (greyed) | — |

- **Images:** 57h (Mac), 57h2 (laptop), 57h3 (picker).

### 57i · History

- Model column: `Parakeet v2`, `LFM3-Audio`, and `Large-v3` + small `fallback from Parakeet v2`. Model filter:
  `Any model · Turbo · Large-v3 · Parakeet v2 · LFM3-Audio` + `Fell back to Whisper`.
- **Image:** 57i.

### 57j · Phone (390)

- Rows reflow with the shipped `.mrow` breakpoint (status line under the facts); `Runs on` seg keeps 36 px buttons and
  sits on its own line; the Options sheet shows the note under the selects; menus wrap inside the viewport.
- **Images:** every `-phone-` PNG; best: 57a2-phone, 57c-phone.

### 57k · API page (text only)

- The model ids table gains `parakeet-tdt-0.6b-v2 · English only · no prompt` (and `lfm3-audio` only if Q4/P10 S8 says yes).

## Recommended order

57a → 57c → 57b → 57d → 57g → 57h → 57f → 57e → 57i → 57j → 57k.

## Open questions

1. Laptop "Runs on": one worker-wide choice on the row (drawn) that HA listeners can override (56d), or per listener only?
2. LFM3 licence text for the row (`LFM licence` placeholder): confirm the exact licence name from the model card.
3. LFM3 size shown: memory at 20K (`3.3 GB`, drawn) or file size on disk?
4. Offer LFM3-Audio for console jobs (Transcribe picker, History) at all, or keep it to HA / dictation (P10 S8)? It has no timestamps, so a job becomes one block of text.
5. Live default radio with Parakeet: allow it (drawn, Auto then uses Turbo) or only per recording?
6. Note icon: neutral strip with the alert icon (drawn) or no icon?
