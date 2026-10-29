# #60 Text-to-speech (Paradee): spec, proposed

Design only, 2026-10-29/30. Nothing is built, committed or written to the live app. Owner decisions: `decisions.md` → "#60 TTS"
(Paradee for English, Wyoming TTS listener in the same Connections card + an API route, Arabic voice after L1c) and the 30 Oct
confirmation: **TTS reuses the #56 settings**. That means one card, the same Network access, the same ports 10310–10319, the same allowlist,
the same HA copy block and the same Last requests. There is no separate TTS page and no second network or allowlist section.

- **Sheet:** `mockups/p60-tts.html`. It is self-contained (real `styles.css`, Inter and JetBrains Mono embedded, the approved #56
  renderer, the #60 patcher, and the approved #57 Workers & models fragment). It has a light/dark toggle and desktop + 375 px frames.
- **Prototype:** `changes/60-tts.js`. It patches the approved #56 card and the #57 rows (`window.__S52 = {state}`).
- **Captures:** `review-out/p60-tts/`, made with `tools/p60-review.cjs`. Each side is the real System page at :9000 with the approved
  #56 card + 56m option A tabs (or the #57 rows) injected first, so only the #60 change differs. Read-only: non-GET requests are aborted and
  provider `/models` + `/test` are stubbed. The sheet is built with `tools/p60-sheet.py` and `tools/p60-sheetshot.cjs`.
- **Images:** `60x-<slug>-zoom-{light,dark}.png` is a 2560×1440 capture as a 2× crop (CURRENT/BEFORE on top, NEW below).
  `-desktop-` is the full 2560×1440 frame. `-phone-` is 390×844 at 2×. `scrollWidth = 390` in every phone state (`raw/measure.json`).
- **Facts used:** these come from the Paradee model card (HF `sahilmahendrakar/Paradee-8M-v1.2`) and the owner's homelab `wyoming-paradee` notes.
  - `onnx/paradee_int8.onnx`, 8.45 MB, Apache-2.0, 24 kHz mono, English only, ≤ 512 tokens per call (so long text is split by sentence).
  - Voices: `af_heart` American English, female, UTMOS 4.40 (the default) · `am_puck` American English, male, 4.32 · `bm_fable` British English, male, 4.18 ·
    `bf_isabella` British English, female, 4.06.
  - Speed: about 14–15× realtime on a Pi 5 CPU (about 150 ms for a short reply).
  - The Wyoming `Describe` must list all four voices with name, attribution, installed, description and version, or HA finds no voices.
- **[sample]:** HA 192.168.1.60, host 192.168.1.50, port 10314, the revision hash `4c1e7a2`, requests, timings and the download state.

**Rules followed:**
- Shipped/approved classes only. New CSS is prefixed `p60-`.
- One primary per view: `Add listener`, which is disabled while the form is open.
- The "Text-to-speech" tag has an icon and a word, so colour is never the only signal.
- The text Home Assistant sends is never shown, saved or logged.
- Phone targets are 40 px and nothing scrolls sideways.
- KPI cards are untouched (the System page has none).

## Changes

| # | Change | Effort | Impact |
|---|---|---|---|
| 60a | Connections: TTS listener row, preset, Add form (Kind), HA copy block | M | high |
| 60b | Workers & models: Voices group (Paradee row + Arabic slot) | S | high |
| 60c | Voice picker + Play sample (form), Test + Play (row) | S | medium |
| 60d | Last requests for TTS (length only) | S | medium |

Recommended order: 60b (the engine must exist) → 60a → 60c → 60d.

### 60a · Text-to-speech listener in the #56 card

- **Row:** it is another row in the approved listeners table, with the same 10 columns.
  - Name: `Speak EN`, then the tag `🔈 Text-to-speech`, then *Home Assistant shows "Speak EN"*.
  - Port `10314`. Language `English en`.
  - Engine: `Paradee`, with the sub-line `voice: Heart · CPU`.
  - Allowed: the same allowlist chips.
  - GPU sharing: `No GPU needed`, with the sub-line `CPU only`.
  - Status, Last request and the on/off switch work as in 56c.
  - Actions: `Test`, `Edit`, `Details`.
  - The header pill counts every listener (`3 listening`).
  - The card note becomes *speech-to-text and text-to-speech for Assist*.
  - The STT rows are unchanged: no tag. The tag marks the exception.
- **Empty card:** a third preset, `Speak · English · Paradee (Heart) :10314`. The copy reads *A listener is a port Home Assistant connects to: one
  to hear Assist, one to speak its answers.* and *… Speak gives Assist a voice.* Its port is the range start + 4.
- **Add form:** the first field is `Kind` with `Speech-to-text | Text-to-speech` and the hint *Assist speaks its answers with this voice.*
  With Text-to-speech selected:
  - Name and Port are the same fields with the same rules.
  - Language `English | Arabic`. Arabic is disabled, with the hint *Arabic voice: not chosen yet.*
  - Engine is a read-only line, because there is only one engine: `Paradee v1.2 · English · this machine's CPU · 8.45 MB · installed` + `Open Workers & models`.
  - Default voice (60c; a plain select in 60a).
  - The same allowlist and `Allow any address`.
  - A lock line: *The text Home Assistant sends is never saved or logged. Last requests keep only its length.*
  - GPU sharing, Dictionary and Keep in History are not shown, because none of them apply.
- **Add it in Home Assistant:** the same three steps and Copy buttons. Step 3 reads `Voice assistants → English → Text-to-speech: Speak EN · Voice: Heart`.
  Hint: *Each port is its own Wyoming entry: add this one next to your speech-to-text listener. Home Assistant lists all four voices; the one
  picked there wins.*
- **Errors** (56j pattern, sheet `s60a5`): red `Engine missing` + *Paradee isn't downloaded on this machine…* + `Open Workers & models`.
  Port in use and blocked work exactly as for STT.
- **Images:** 60a (row), 60a2 (preset), 60a3 (form), 60a4 (HA steps).

### 60b · Workers & models: Voices group

- A second group in the same `.models` block, below the Final/Live defaults, so the transcription radios stay about transcription. Header
  `VOICES · TEXT-TO-SPEECH` · *Run inside the app on this machine's CPU*.
- **Paradee row:**
  - `paradee-8m-v1.2` · `Paradee` · `English only` · `8.45 MB` · `CPU · ~14× realtime (Pi 5) · no GPU memory`.
  - Licence line `Paradee-8M v1.2 · Apache-2.0 · rev <pinned>`.
  - Status `installed` + tag `used by Speak EN` + `Remove`.
  - Sub-line: `Voices: Heart (default), Puck · American English · Fable, Isabella · British English`.
- **States:** `not downloaded` + `Download · 8.45 MB` · downloading (shared `.mdl` progress, `5.2 of 8.45 MB`, Cancel) · hash mismatch:
  `not used` + *The download didn't match the pinned file, so it was deleted and isn't used.* + `Retry download`.
- **Arabic slot:** a dashed row with `Arabic voice` · `Arabic` · `–` · **Not chosen yet** · *Decided after the laptop test: LFM3-Audio or Piper
  Arabic*. It has no actions.
- Footer: *Checked against the pinned file after every download. Used by Speak listeners (System → Connections) and the API.*
- **Images:** 60b, 60b2 (not downloaded), 60b3 (hash failed). Downloading is drawn in the sheet only.

### 60c · Voice picker + Play sample

- **Option A (recommended):** four radio cards in the 56e engine-card style (2 columns on a phone).
  - Each card shows the name (+ `default` on Heart), *American English · female* and, subtle and faint, `af_heart · UTMOS 4.40`.
  - Each card has a `▶ Play` button. Play is a sibling of the label, not nested in it.
  - Playing: `■ Stop` + progress + `0:02 / 0:04` on that card. Only one sample plays at a time.
  - Under the cards: *Plays: "Hello, I'm your Home Assistant voice. The kitchen light is on." · made on this machine, nothing is sent out.*
  - Why A: you can compare voices in one click each, and it matches 56e's cards.
- **Option B:** a select (`Heart · American English · female (default)`) + one `▶ Play sample` button.
- **Row Test:** the request goes through the listener's own Wyoming port (it proves the port works). The result line reads `✓ Test passed · spoke the sample with Heart ·
  3.4 s of audio, generated in 210 ms · ▶ Play`.
- **Images:** 60c (A), 60c2 (playing), 60c3 (A vs B), 60c4 (row Test).

### 60d · Last requests for TTS

- The same Details panel and the same "last 20, memory only" rule as 56i, with different columns:
  Time · From · Characters · Voice · Audio · Generation · Result.
- When Home Assistant picks another voice, the Voice cell shows the small line `asked by Home Assistant`.
- Long text: `Spoken · in 9 parts` (split by sentence).
- Blocked: `Blocked · not in allowlist`.
- Phone: the units come after the numbers (`38 characters · 2.4 s audio · 160 ms to generate`), and empty cells are hidden.
- Hint: *Only the length is kept, never the text. Last 20, in memory only, cleared when the app restarts.*
- **Image:** 60d.

## Build notes (for the frontend/backend engineers, after approval)

- Listener model: add `kind: "stt" | "tts"` and `voice` (default `af_heart`). A TTS listener has no engine choice, fallback, GPU sharing,
  dictionary or history fields. Port validation is shared.
- Wyoming TTS server: `Describe` lists all four voices with every `TtsProgram`/`TtsVoice` field filled (omitting any makes HA find none). Set
  `supports_synthesize_streaming=False` unless the audio is really chunked. Use 24 kHz mono 16-bit PCM.
- Split the input by sentence to stay under 512 tokens. Last requests store `chars`, `voice`, `voice_source` (default / HA), `audio_s`,
  `gen_ms`, `parts` and `result`, never the text.
- Model: fetch `onnx/paradee_int8.onnx` at a pinned revision, verify its SHA-256, and delete it on a mismatch. Remove is refused, or confirmed,
  while a Speak listener uses it.
- Phone: the 56l block layout already applies to the new row.
- Tests: tag present on TTS rows only; Arabic disabled with its reason; no `.p56-gpu` field in the TTS form; request rows never contain text;
  `scrollWidth = 390` with the form open.
