# Whisper ASR console: design decisions

Owner decisions override `spec.md`. Build agents read this file first.

## Context (2026-10-21)
- Runtime: **hybrid** (UI/API/DB in Docker, native MLX worker on the Metal GPU). Owner choice.
- Reference images are the **design target** (`reference/reference.png`, `reference/direction.png`, "Direction AC").
- Viewports: desktop 2560×1440, phone 390×844 (from direction.png). Review images rendered at 2× ("HD", owner request).
- Real values replace gpu-laptop/RTX 4070/CUDA: this Mac · M5 Max · metal · mlx · `http://localhost:9000/v1`.

## Owner answers (2026-10-21)
- Access: **localhost only.**
- Audio retention: **configurable, default 7 days**, then the audio is deleted (transcripts kept). **Owner, 18 Nov:** transcripts are also deleted after 7 days on purpose (`transcript_retention_days = 7`; documents 7 too). Keep it; don't restore what retention removed.
- Resources: **no GPU/memory use when nothing is being transcribed.** The model loads on demand and unloads when idle.
- Also generate the record-transcripting **SRS + English translation documents**. LLM: **Claude API** (owner choice; the transcript is sent to Anthropic for this step only).
- Idle mode: **(b) a tiny always-on worker process** with the model unloaded when idle. No launchd plist.

- **MCP doc tools** (owner yes): `get_document_instructions` + `save_document` so Claude Desktop writes docs on its subscription; Claude Desktop connects via `docker exec -i … mcp_stdio` (no host installs).
- **MCP server** (owner request): callable from Claude (Code/Desktop) and LM Studio. Connection snippets go on the API page (change 9).
- MCP file access: `~/Downloads`, `~/Desktop`, `~/Documents` read-only (owner confirmed); outputs to `~/Downloads/whisper-asr/`.
- Light mode: darken the uppercase micro-labels to ≥4.5:1 contrast (owner yes).

- **Document generation providers are dynamic** (owner): add Claude, OpenAI, OpenCode Zen and OpenCode Go keys from the UI at runtime, plus a custom OpenAI-compatible endpoint. The owner will add keys later. UI = change 10.

- **Phase 2 (after Mac QA):** Workers list (pick default machine, per-job override, failover; owner yes) + multi-host workers (Mac MLX native · Linux RTX 4070 CUDA in Docker · CPU fallback), host + model detection, suggested model per hardware, Download button. On the Mac the download goes to the LM Studio folder. The 4070 laptop runs **Linux**. UI = change 11 (to be mocked).

- **Max upload 5 GB** (owner, for full meetings incl. video). UI copy "5 GB max", upload progress bar for large files.

- **Owner yes (2026-10-21):** (1) worker **watchdog**: auto-restart the native worker if a job stalls; (2) **filler filter**: drop Whisper's credit/subtitle hallucination lines (e.g. "ترجمة نانسي قنقر", "Subtitles by…", "Amara.org") at chunk ends and in silent stretches; (3) **git repository** for the project. Scheduled after the current QA pass.

## Changes
| # | Change | Decision | Owner's note |
|---|---|---|---|
| 0 | Baseline: reference rebuilt with real machine values | approved | Build adds Noto Sans Arabic at reference size |
| 1 | Transcript as timed segments + audio player | approved | |
| 2 | Language & prompt controls | approved | Default **Auto** (owner changed from Arabic, 2026-10-21) |
| 3 | Running state with progress + queue | approved | Runtime line "queue N waiting" must show the live count (mockup says 0 while 2 are queued) |
| 4 | Request log columns fixed (no clipping/overlap) | approved | |
| 5 | Recording mode | approved | |
| 6 | Export bar: + .json, copy with timestamps | approved (modified) | Add a "Generate documents" button: SRS + English translation, PDF + HTML via Claude API, then links to the files |
| 7 | Empty state with API hint | approved | |
| 8 | Dark-mode polish | approved | |
| 9 | History / System / API pages (+ MCP card) | approved (modified) | (1) System shows only `app` container + native worker, no `db` container (SQLite in volume). (2) System adds audio retention setting (default 7 days, editable), idle unload (5 min), and "model unloaded / idle" state in memory tile. (3) generate_documents output path is `~/Downloads/whisper-asr/` |
| 10 | Document-generation providers (keys, model, default, test) + split Generate button | approved | Card on System page; split button secondary, New stays primary; menu lists other keyed providers + "Manage providers…" |
| 1a | Transcript card toggle **Timestamps \| Full text** | approved (owner picked from preview) | Segmented toggle in the card header, default Timestamps, remembered per browser. Full text = one flowing RTL block (`dir=auto`), sentences still clickable to seek, active sentence highlighted while playing. Copy text / Copy with timestamps follow the export bar, unchanged. |
| 10a | Searchable model picker in provider rows | approved | As mockup `page=system&c=10&picker=…`: search, highlighted matches, recommended badge, ✓ selected, meta (ctx/price when known), footer count + refresh, custom-id fallback, loading/error, keyboard, phone bottom sheet; OpenCode lists load without key; OpenAI disabled until key |
| 9b | Retention for audio, transcripts and documents, each with a Never option | approved (owner: "do both") | System → Settings: three rows (Audio: default 7 days; Transcripts: default Never; Documents: default Never), each a number field (days) + "Never" checkbox; Audio also explains 0 = delete right after transcription. Lowering a window shows a confirm with the dry-run counts ("This will delete 12 transcripts now"). Retention never deletes files in ~/Downloads/whisper-asr. |
| 10b | Document prompts: generic dialect, machine label per job, long translations in parts, prompt editable in UI | approved | Dialect line → "Arabic (any dialect) mixed with English". Machine/worker label moves to the per-job user message. Translation of transcripts > ~60 min audio is written in parts (~60 min each, split at section-friendly gaps) and joined; SRS stays one call. System page gets a "Document prompts" card: tabs SRS / Translation, editor for the task instructions only (output-format + template stay locked and are shown read-only below), Save, Reset to default, "modified" badge, last 5 versions restorable; MCP get_document_instructions returns the edited text. |
| 10c | Document A adapts to the meeting type | approved (owner request) | The model first classifies the transcript: **software** (features, system, requirements) → System Requirements Specification; **general** (status, planning, business, personal-free discussion) → Meeting Notes (summary, discussion points, decisions, action items with owner + due date when said, open questions, next steps); **mixed** → Meeting Notes with a "Software requirements" section (FR/NFR tables) for the software part. Type is emitted as `<!-- type: srs\|notes\|mixed -->`, stored as `documents.doc_type`, shown in the UI ("Meeting notes" / "System requirements"), and drives the file name. Translation (Document B) is unchanged. |
| 10d | Any source language; documents always in English | approved (owner request) | Source may be Arabic (any dialect), English or any other language, often mixed. Both documents are written in English. Document B = English translation when the source isn't English, and a cleaned, organised English record when it already is (callout says so). Hallucination guidance generalised beyond Arabic. Final default prompts to be reviewed with the owner. |
| 12 | Noticeable switches & tabs everywhere | approved (owner: "like this… do it all of them", Gatekeeper reference) | Grey track (#e9ecf1 light / #1b2230 dark, 1px border, radius 10, padding 4), items 30px (.seg) / 34px (.tabs) 600 weight, active = solid primary with on-primary text + small shadow, hover tint, focus ring. Applies to every .seg and .tabs (language, Timestamps/Full text, History filters, prompts tabs, API curl/python, response formats, MCP connect). Exact CSS: `changes/12-solid-switches.css`. Dark active text must use --on-primary (bug caught in review). |
| 10e | Final default document prompts (docs/DOCUMENT-PROMPTS.md) | approved (owner) | As exported 2026-10-21 from prompts.py. |
| 11 | Workers list + per-job worker + model-missing/download | approved | As mockup `c=…,11` (`page=system`, `add=`, `model=missing|downloading`): kinds native MLX + OpenAI-compatible (owner laptop container used as-is), default radio, Test/Edit/Remove, add form with model picker from /v1/models, fallback "next ready worker" default, per-job Worker select on Transcribe, job meta "on <worker>", model-missing banner + Download to LM Studio folder with progress. Language default stays Auto. Build after QA. |
| 2a | Auto language: detect first, then apply language rules | approved (owner yes) | In Auto, detect the language once per job on the first ~30 s of speech, with no prompt. Then run every chunk with that language fixed; if it's `ar` and the names prompt is Latin-only, add the Arabic lead-in. Fixes Whisper translating the opening into English with an English names prompt, and keeps chunks consistent. Job shows the detected language. |
| 13 | Documents panel: one card per document | approved | As `changes/13-documents-panel.js` (2× shots `review-out/13-docs-panel*`): one card per document (type label + real document title from its title comment), Open (HTML, new tab, primary) + ↓ PDF, blue doc icon vs purple translation icon, status "Documents ready · <relative time> · via <provider · model>", ↻ Regenerate (provider menu), "Saved to ~/…" one line, full path on hover + Copy path; phone: stacked cards, 40px full-width buttons, no overflow. |
| 15 | Transcript actions on top (sticky) | approved | As `changes/15-actions-on-top.js`: actions bar directly under the job header, sticky below the page header while scrolling; Documents panel right under it; player + transcript below; phone = one horizontally scrollable row under the app header (no overlap). |
| 14a | Call recording uses **two channels** (You = mic, Others = system audio) with speaker labels | approved (owner) | Each channel transcribed separately and merged by time; about 2× processing time accepted. UI mockup (change 14) is still pending review. |
| 14 | Record mic + call audio (system audio), two tracks, speaker chips | approved | As mockup `c=…,14` with `src=call`, `rec=picker\|nocall\|unsupported`, `view=text`: Mic only \| Mic + call audio switch (remembered) + Chrome hint, Step-2 card, two labelled tracks with level/dB/Mute, no-call-audio warning with Retry (mic keeps recording), Safari unsupported note, You/Others chips in Timestamps and Full text. Build uses Auto default and change-15 actions-on-top. |
| 16 | "New" button becomes **Upload another** | approved (owner chose option a) | Primary button at the right of the actions bar: opens the file picker directly; ▾ menu has Record (mic only) and Record call (mic + call audio). Uses the current Language/Worker/Names settings. |
| 17 | Visible buttons everywhere (outline, ghost, danger, disabled, add) | approved | Exact CSS `changes/17-visible-buttons.css` (+ `.js` for Saved/primary Save and add-buttons): stronger --btn-border + shadow; .ghost gets the secondary look; danger = red text + red-tinted outline; disabled = flat grey, no opacity fade; Settings Save shows "✓ Saved" when clean and primary when dirty; "+ Add worker/custom" = dashed add-button; focus ring. Light + dark. |
| 18 | Job header + toolbar regrouped (View · Transcript · Documents) | approved | As `changes/18-job-toolbar.js`: header = file + "✓ Done · meta" (badge removed) + Upload another ▾ on the right; toolbar groups with small uppercase labels: VIEW (Timestamps/Full text moved here) · TRANSCRIPT (Copy ▾: text / with timestamps; Download ▾: .txt plain, .txt timestamps, .srt, .vtt, .json with descriptions) · DOCUMENTS (Generate/Regenerate · provider ▾, soft-primary). Regenerate removed from the Documents panel. Phone: labels hidden, sticky row. |
| 19a | Separate download name for timestamped txt (`…_transcript_timestamps.txt`) | approved (owner) | |
| 19b | Muted track meter goes flat + "Muted" | approved (owner) | |
| 19c | Load a keyed provider's model list only when its picker opens (or its key changes), never on page load | approved (owner) | Protects the owner's OpenCode usage |
| 19 | Button borders at ≥ 3:1 contrast | approved | Proposed --btn-border #838b9b light (3.4:1 surface, 3.1:1 inset) / #646e83 dark (3.5:1 / 3.3:1) |
| 20 | Filler filter: 20-second rule | approved (owner) | Also drop a blocklisted segment of ≤ 6 words when its duration is ≥ 20 s, wherever it sits. Expected on NR2: the 22:22 (1342–1372 s) credit is removed too. |
| 21 | Filler filter for calls: English fillers + stronger rule on 2-channel jobs | approved (owner) | Add English Whisper fillers ("Thank you.", "Thank you guys", "Thanks for watching", "Bye.", …) to the blocklist. On 2-channel jobs, also drop ANY segment of ≤ 6 words spanning ≥ 20 s (blocklist not required). Stricter silence gate on the mic channel. Non-destructive: the original segments are kept; filtered ones are hidden and can be shown. Re-filter the owner's call job <job-id> with a before/after. Owner wore headphones, so mic-channel lines with others' words are not speaker echo. |
| 22 | P3.4 Safe recording | approved (owner: start now) | Recorder at app level (survives page switches), partial audio always uploaded, IndexedDB backup + "Recover unsaved recording", beforeunload confirm, QA tests. The global recording bar UI needs a before/after approval before deploy. |
| 22a | Global recording bar (+ thicker You/Others meters on desktop, ~6 px with labels) | approved (owner) | As `review-out/22-recbar*.png`, `build/recbar-*`. Screen-share stop: **keep recording the mic** + red "Call audio stopped · Re-share" warning (owner chose keep). Still one job; nothing discarded. |
| 23 | Live transcription (P3.5) | approved | As mockup `c=23` (`live=on/off`, `state=recording[&src=call]&live=on`, `jump=1`, bar on other pages, `state=finalizing`, marks on done job + `menu=marks`, System settings, `liveu=busy\|offline`). **Defaults (owner took the recommendation): Live OFF by default; latency Balanced (~5 s).** Mark button + M key + optional note; marks kept after Stop and passed to document prompts as `[MARK mm:ss] note`. |
| 23a | Live latency switcher in the recorder: Faster / Balanced / Accurate | approved (owner request) | A change-12 segmented control next to the Live switch (shown when Live is on), also changeable **during** recording (takes effect on the next slice), remembered; the Settings value stays the default. Also in the global bar as a compact ▾ menu. |
| 24 | Local model choice: Turbo (fast) and Large-v3 full (more accurate) | approved (owner) | Add `mlx-community/whisper-large-v3-mlx` (3.1 GB) to the download allowlist (into the LM Studio folder). Model choice per worker (System) and per job (next to Language/Worker). **Live always uses Turbo**; final transcripts use the chosen default (decided after an A/B on the owner's recordings: NR1, NR2, the Slack call). Mockup first. Scheduled right after P3.5 as P3.7. |
| 25 | Recorder options regrouped (Source · Live transcript · Live speed) | approved | As `changes/25-recorder-options.js` + `review-out/25-recorder-opts-*.png`: actions row (Choose file, ● Record / ● Record call), options panel with labelled rows + hints; Live speed only when Live is on; switch text On/Off. |
| 23b | Document prompt wording for Marks | approved (owner) | Exactly the drafted diff (scratchpad/draft/prompts-marks.diff, copied to design/whisper-ui/changes/23b-prompts-marks.diff). Ships in a second deploy after the default_changed baseline is recorded. |
| 26 | P3.7 UI: Models section, Model select, A/B compare, setup-missing | approved (modified) | As mockup `c=23,26` (`page=system`, `dl=running`, `nolms=1`, `lv3=installed`, `page=compare`, `only=diff`, `setup=missing`). **Owner modification: the Live model is selectable too** (Live: Turbo / Large-v3, default Turbo) in the Models section and next to the Live speed control, replacing the fixed "Live always uses Turbo" note; show the measured live delay per model. The recorder uses the change 25 layout. Download works on this Mac into ~/.lmstudio/models/mlx-community/whisper-large-v3-mlx. |
| 27 | `make up` setup choices | approved (owner) | `make up` asks when no local worker env is found: **[1] App + local GPU worker** (offers `make setup-worker`, Y/n), **[2] App only** (no local worker; use a remote worker such as the laptop or a cloud engine, add it under System → Workers). Remembered in `.env` (`SETUP_MODE=full|app-only`); `make setup-worker` can be run later to switch. Non-interactive: `make up MODE=app-only`. |
| 28 | CPU worker | rejected for now (owner) | Not planned. |
| 29 | Host helper + "This machine" card (detect, set up, start/stop worker from the app) | **approved** (owner, change 27a mockup, 22 Oct) | A tiny shell + curl helper started by `make up` (both modes), stopped by `make down`, accepting only an allowlist (detect, setup-worker, start, stop, uninstall-worker) via `run/` from the localhost app. System → Workers gets a "This machine" card: detected OS/chip/memory, LM Studio and models, worker state, **Set up this Mac as a worker** (progress → registered as This Mac, default if none). On Linux + NVIDIA (P7) it offers "Start GPU worker". Part of P3.7. |
| 30 | Mic picker + quiet-mic warning + "no speech on your mic" | **approved** (owner, change 27b mockup, 22 Oct; built with the host helper in P3.7) | Microphone ▾ in the recorder (remembered, matches the system input by default, device name next to You). Warning when You stays near zero for ~20 s while Others has audio. A job with no real speech on the mic says so instead of showing invented lines. |

## Approved 2026-10-23 — Linux / CUDA parity for models (#31a–#31d)

Design only; every row is **approved (owner, 23 Oct)**. Mockup `mockups/linux-models.html`,
spec `mockups/linux-models.md`, CURRENT vs NEW images `review-out/linux-models/` (2560×1440 and
390×844, 2×, light + dark), injection `changes/31-linux-models.js`.

| # | Change | Decision | Owner's note |
|---|---|---|---|
| 31a | System → Models on Linux: list Turbo + Large-v3 (Mac display names `whisper-large-v3-turbo` / `whisper-large-v3`, sizes **1.6 / 3.1 GB**), keep the **`in VRAM`** chip, Final + Live radios, `Download`/`Cancel`/`Retry download`, `Worker cache: worker/cuda/models → /models`, one-model-in-VRAM note, VRAM-short message naming the program holding the GPU | **approved (owner, 23 Oct)** | Replaces the "nothing to download here" paragraph, which is false: the CUDA worker serves `/download`. |
| 31b | Recorder → Live model: Large-v3 selectable once installed, hint shows the measured delay (`Turbo ~4 s behind · Large-v3 ~7 s behind (measured)`), Linux wording when not installed | **approved (owner, 23 Oct)** | Change 25 layout unchanged; figures come from `saveLiveDelay` per model (SAMPLE numbers in the review). |
| 31c | Transcribe header → Model select on Linux (any worker that manages models): `Default · Large-v3` / `Turbo (fast)` / `Large-v3 (more accurate)`, ` · not downloaded` when absent | **approved (owner, 23 Oct)** | Today `showModel = !linux`; the worker already accepts a per-request `model`. |
| 31d | Missing-model banner on Transcribe and inline in System → Workers: `Large-v3 isn't downloaded on this machine · Download`, progress + Cancel, failed → `Retry download` | **approved (owner, 23 Oct)** | Mac banner language with the Linux noun; needs the download target to accept the CUDA (non-native) worker. |

Not approved by this document. Answers are recorded one change at a time.

## Proposed 2026-10-23 — P3.8 · S2: **Quiet speech boost** (#34) — **proposed, awaiting owner**

Design only; nothing built (`web/`, `app/`, `worker/` untouched; containers not restarted). Sheet
`mockups/p38-quiet.html`, spec `mockups/p38-quiet.md`, prototype `changes/34-quiet-boost.js` injected into the real
console, captures `review-out/p38-quiet/` (2560×1440 and 390×844, 2×, light + dark; sheets composed at 5120 desktop
/ native 2× for crops, never downscaled). S2 of `docs/plans/P38-PLAN.md`. **The finished job is sample data** — the app has
no jobs and no real recording was transcribed (meeting content stays out of the repo); the markup is the shipped
`JobCard` markup on the real page.

| # | Change | Decision | Owner's note |
|---|---|---|---|
| 34a | **Settings row `Quiet speech`** in `System → Storage & access → Settings`, directly under *Filter Whisper filler lines*: segmented `.seg.sm` **Auto · Off · Always** (default Auto) + one hint line that changes with the mode (Auto `Measures each recording and boosts quiet speech only when the background is clean.` · Off `No boost — audio is transcribed exactly as recorded.` · Always `Boosts quiet speech even when the background is noisy (the noise gets louder too).`) + text button **How this works** that opens a full-width `--inset` panel with four read-only numbers (`Boost up to +18 dB` · `Target level −20 dBFS` · `Quiet below −38 dBFS` · `Background 12 dB quieter`) and one sentence. Row **52 px** at 2560 (filler row above: 55) and **139 px** at 390; segmented 169 / 330 px. Saves through the existing form (`dirty` + `SaveButton`), not on click. | **approved** | owner 15 Dec |
| 34b | **Job chip on a finished job**: its own line under the meta line — `.qline` as a sibling of `.fname`, `flex:0 0 100%; order:10`, header gets `q2` (`flex-wrap`), 34 px indent so it aligns with the filename. Header 50 → **69 px** (2560), 56 → **85 px** (390). Five states: `Quiet speech boosted +12 dB` (green) · `Loud enough · no boost` (neutral) · `Noisy background · not boosted` (amber) · `Quiet speech · boost off` (neutral) · `Quiet speech boosted +9 dB · noisy background` (green) · peak-limited `… +6 dB · peak limit`. `title` + `sr` detail carries the numbers. Rejected: inline at the end of the meta line (that line is `nowrap+ellipsis` and already truncates at 390 — evidence `34d-placements-phone.png`) and a 6th stats cell (cannot say *why*, forces 6 columns). | **approved** | owner 15 Dec |
| 34c | **Recorder hint** in the **New transcription** card footer after a quiet stop: one line, no background/border, amber icon, `That recording was quiet — it will be boosted before transcription.`; in Off mode `That recording was quiet — quiet speech boost is off, so it is transcribed as recorded.` + `Turn it on`; dismiss `×` for the session. **Live** gets `.recq` in `.rec-bot` once the gain is locked: `Quiet boost +12 dB` / `Quiet boost skipped · noisy`; nothing when the level is fine or boost is off. | **approved** | owner 15 Dec |
| 34d | **Token fix found while drawing 34b:** `--green` (#12855b) on `--green-soft` is **4.18:1** in light — an 11 px chip needs 4.5. Add `--green-ink` (light `#0b7a53` = 4.83:1, dark `#34d399` = 8.28:1) and use it for the chip; the neutral chip uses `--faint` (4.86 / 5.58) because `--muted` on `--inset` is 4.48 and also fails. Two lines of tokens, same class of defect as #33b. | **proposed** | |

Not approved by this document. Answers are recorded one change at a time.

Open questions for the owner (recommendations in the spec §11): (1) show `Loud enough · no boost` on every normal job
(drawn) or only when something happened; (2) placement A inline / **B own line (recommended)** / C stats cell;
(3) confirm the numbers −38 / −20 / +18 dB / 12 dB SNR / −1 dBFS peak; (4) chip tooltip enough or click to expand;
(5) recorder hint dismissed for the session or remembered per browser; (6) `Quiet speech · boost off` or plain
`Boost off`.

## Proposed 2026-10-23 — P3.8 · S1: fifth System tab **Wording** + Vocabulary card (#33a–#33b) — **approved (owner, 23 Oct)**

Design only; nothing built. Sheet `mockups/p38-vocabulary.html`, spec `mockups/p38-vocabulary.md`,
prototype `changes/33-text-tab-vocabulary.js` injected into the real console, captures
`review-out/p38-vocabulary/` (2560×1440 and 390×844, 2×, light + dark). S1 of `docs/plans/P38-PLAN.md`;
design change numbers 34–41 follow in later stages. **Every term shown is sample data** — the
vocabulary backend does not exist yet.

| # | Change | Decision | Owner's note |
|---|---|---|---|
| 33a | **Fifth System tab `Wording`, appended last** (`This machine · Workers & models · Documents · Storage & access · Wording`), count chip = **saved** terms (hidden at 0), `#/system?tab=text`, panel `#stpanel-text` with the **Vocabulary** card; two dashed *Next stage* cards for Text model (37) and Clean up (38) keep the tab's shape. Vocabulary card: header (`Filter` · `Import` · `Export ▾`), one add row (input + **Add**, the only primary), **prompt-budget meter** (`412 / 550 characters used for the Whisper prompt`, amber over the cap with `2 terms won't fit` and per-row `not sent` chips — dropped terms stay saved, never silently), scrollable term list (term, optional `kind · lang`, switch, delete + `Undo`), footnote stating every final transcript + the next Live session while `/v1` keeps its own prompt (D5). States: empty, filtered, no match, import panel (paste `term` or `term,kind,lang`), export `.txt`/`.json`, loading, error. Strip 587 → **675 px** at 2560 (one row, 46 px); at 390 px **2 → 3 rows (94 → 138 px)**, alternative B shortens two labels on a phone only to stay at 94 px. | **approved (owner, 23 Oct)** | |
| 33b | **Count-chip contrast fix (pre-existing #32 bug):** inside the active pill the chip is 80 % of `--on-primary` = **3.89:1** light at 10.5 px (needs 4.5). Set `color: var(--on-primary)` → 5.17:1 light / 7.84:1 dark. Also fixes “Workers & models 1”. One line of CSS. | **approved (owner, 23 Oct)** | |

Not proposed here: learned suggestions (40), text model (37), Clean up (38). No suggestions panel is
drawn anywhere in #33.

Open questions for the owner (recommendations in the spec): (1) tab last or before Storage & access;
(2) phone 3 rows or shortened labels (2 rows); (3) chip = saved or enabled terms; (4) characters only
or also “about 220 tokens”; (5) keep the two *Next stage* placeholders until 37/38 land.

## Approved 2026-10-23 — System page tabs (#32a–#32b) — shipped in `aa91ed1`

Shipped 23 Oct (`aa91ed1`), so the fourth tab is the live baseline that #33 extends.
Mockup sheet `mockups/system-tabs.html`, spec `mockups/system-tabs.md`,
CURRENT vs NEW `review-out/system-tabs/` (2560×1440 + 390×844, 2×, light + dark),
injection `changes/32-system-tabs.js`. The owner asked for tabs so each group of settings is its own
tab. Two taxonomies were proposed; **A** was chosen (4 tabs, no card splits).
Owner answers, 23 Oct: A; Containers stays on This machine; count chips kept; “Download … first” opens
the workers/models tab; no card redesign.

| # | Change | Decision |
|---|---|---|
| 32a | **Tab taxonomy + behaviour.** Recommended **A**: `This machine` (This machine · Containers) · `Workers & models` (Workers + routing · Worker + Models) · `Documents` (Document generation · Document prompts) · `Storage & access` (Settings: retention, idle unload, filler, live defaults, Access). Page-level tab bar reuses the change-12 solid switch one step larger (36 px / 14 px desktop, 40 px / 13.5 px phone, 2×2 grid on phone, count chip on Workers only), sticky on desktop, static on phone. Deep link `#/system?tab=<id>`, legacy `?providers` → Documents, last tab remembered in `localStorage["system.tab"]`, roving tabindex + ←/→/Home/End, scroll-to-top on change, banners stay above the bar, no new max-width, no new copy. Alternative **B** (one tab per card: This machine · Workers · Models · Storage · Security · Documents) needs two card splits and a three-row phone strip. Measured: page 2321 px → no scroll at 2560×1440; 5221 px → 821 px at 390 on the default tab. | **approved (owner, 23 Oct)** |
| 32b | **Per-tab layout.** Where the lone half-width card sits: Containers on `This machine` (as 32a, right column of `Workers & models` empty) vs Containers beside the Worker card (fills the most-used tab). No card widths change either way; the alternative is shown in `32a-alt-containers-beside-worker.png`. | **approved (owner, 23 Oct)** |

Open questions for the owner: (1) Containers on This machine or beside Worker (32b); (2) keep the count chips; (3) should `#/system` from a "Download … first" link open the workers/models tab directly.

Not approved by this document. Answers are recorded one change at a time.

## Proposed 2026-10-23 — P3.8 · S3: **Search across transcripts** (#35a–#35e) — **proposed, awaiting owner**

Design only; nothing built (`web/`, `app/`, `worker/` untouched; containers not restarted). Sheet
`mockups/p38-search.html`, spec `mockups/p38-search.md`, prototype `changes/35-search.js` injected into the real
console, captures `review-out/p38-search/` (2560×1440 and 390×844, 2×, light + dark; detail crops keep their native
2×, sheets composed at 5120 desktop / 1600 phone, never downscaled). S3 of `docs/plans/P38-PLAN.md`.
**Every result in every image is sample data** — the app has no jobs and no real recording was transcribed
(meeting content stays out of the repo); the shell, page, tokens and classes are the real ones.

| # | Change | Decision | Owner's note |
|---|---|---|---|
| 35a | **New page `#/search` + nav item `Search`** between History and System (existing `i-search` icon; title `Search`, crumb `/ all transcripts`). One card, no page header: field row (640 × 38) · filter row (`All·Arabic·English` seg 202 × 40, `Any time ▾` 116 × 38, `Include filtered lines` switch 44 × 30) · count line `22 results in 4 recordings` · results · footer pagination `Showing 22 of 48 results` + `Show more results`. **1120 px centred reading column** (card 1076) so a snippet never sits 2,300 px from its timestamp; only `.sres` scrolls (`max-height: calc(100vh − 300px)`), the bar and filters stay. States: before typing, loading skeleton (250 ms debounce), results, no results (query echoed), error + Retry, many results. Semantic search not drawn (S7). | **proposed** | |
| 35b | **Result group + snippet anatomy**: file icon + filename link · `12 matches` chip · meta `26 Oct · 14:02 · whisper-large-v3 · Arabic · 26:14`; best 3 snippets, each **one link** `#/job/{id}?t=…` with a 49 × 22 mono timestamp chip and 2-line text (`dir=auto`, `lang=ar` for Arabic, Noto Sans Arabic), `<mark>` from the index's ranges (4.68:1 light / 6.57:1 dark), `Show 9 more in this recording ⌄` expands in place. **Token fix found while drawing:** the `N matches` chip was `--muted` on `--inset` = **4.48:1** at 11 px → `--faint` (4.86 / 5.58). Same class of defect as 33b/34d. | **proposed** | |
| 35c | **History entry**: `⌕ Search transcripts` text link in the `All jobs` header, after `newest first`, before `Export CSV` (which keeps its `margin-left:auto` place). The field keeps `Search file names`; the difference is stated in the spec (§6): History = recordings by **file name** (job filters, CSV), Search = **spoken lines** with timestamps. **Desktop only** — on a phone the Search tab is one tap away and a third header row would push the table down. | **proposed** | |
| 35d | **Jump state** `#/job/{id}?t=812.4`: opens in **Timestamps** view, target segment scrolls to the middle and takes focus, flashes once (1.4 s, `prefers-reduced-motion` → highlight only) and keeps a 3 px `--primary` inset bar + primary timestamp; player **seeks paused** (no autoplay); note under the header `⌕ Opened at 13:32 · “budget”` + `×`, dismissing clears `?t=` via `replaceState`. Audio deleted → player's existing no-audio state, highlight and note stay. `t` outside the transcript → nearest segment. | **proposed** | |
| 35e | **Phone layout**: 5 tabs at 390 with `.mtabs` padding 14 → **11 px** and gap 3 px (measured **24 px overflow** with today's values, 0 after — this touches every page, 4-tab pages just get slightly tighter tabs); field 44 px / 16 px text; language seg full width (34 px buttons), date select + switch on the next row; snippets 2 lines, meta under the filename; `.sres` capped at `min(58vh, 560px)` so the bar and the footer stay visible; page scroll width 390. | **proposed** | |

Not approved by this document. Answers are recorded one change at a time.

Open questions for the owner (recommendations in the spec §11): (1) nav label `Search` / Find / Transcripts;
(2) entry A page + nav (**recommended**) / B inside History as `Files | Words` (drawn) / C top-bar field (described);
(3) 1120 px reading column (**recommended**) or full width like History; (4) default range `Any time`
(**recommended**) or Last 7 days; (5) `Include filtered lines` in v1 (**recommended**, default off);
(6) 3 snippets + `Show N more` (**recommended**) or all matches inline; (7) jump seeks paused (**recommended**) or
plays; (8) History link desktop only (**recommended**) or also an icon button on the phone header.

## Proposed 2026-10-23 — P3.8 · S4: **Transcribe from a link** (#36a–#36f) — **proposed, awaiting owner**

Design only; nothing built (`web/`, `app/`, `worker/` untouched; containers not restarted). Sheet
`mockups/p38-import.html`, spec `mockups/p38-import.md`, prototype `changes/36-import.js` injected into the real
console, captures `review-out/p38-import/` (2560×1440 and 390×844, 2×, light + dark; desktop comparisons stacked at
their native 2× width — 3860 px for the card, 2360 px for a History row — never downscaled; full-page desktop shots
are 5120×2880). S4 of `docs/plans/P38-PLAN.md`. **Every title, duration, size and error is sample data** — no link was
fetched (the capture script makes no network call), and the owner's real transcript is blurred or cropped out of every
image.

| # | Change | Decision | Owner's note |
|---|---|---|---|
| 36a | **Entry point: a third action `From a link`** in the New transcription drop zone, next to `Choose file` / `Record` (ghost `.btn`, new `i-link` chain icon, 14 px). Desktop: row 199 → **325 px**, height 31 unchanged, drop zone 369 unchanged. Phone (390): the third button takes a **full-width second row** (44 px) — row 214 → 298 × 94, card 879 → **933 px**. Alternative **B** drawn (`36b-options-phone-light.png`): a `From a link` text link under the buttons, card +44 px, no button. | **proposed** | |
| 36b | **Dialog `Transcribe from a link`**: centred modal **520 × 340** on desktop (→ ~430 resolving/preview), the app's existing **bottom-sheet** pattern on a phone (**390 × 393**: grabber, 48 px field with 16 px text, 46 px buttons, safe-area padding). Field 486 × 44 with one **`Paste`/`Clear`** text button inside it; a constant helper line (`YouTube, Vimeo, SoundCloud, or a direct audio file.`); preview card (site label · title 2-line clamp · `48:12 · ~44 MB`); **`Transcribe`** primary (disabled until resolved, `Try again` only for bot check / network) + `Cancel`; **legal line** `Only download content you have the right to use. The audio is fetched on this machine and never uploaded.`; **`yt-dlp 2026.10.10`** mono 11 px in the footer (hidden on a phone). Esc closes, Enter resolves, focus trap + focus return. No favicon, no thumbnail. | **proposed** | |
| 36c | **States**: empty · resolving (skeleton + `Looking up the link…`) · preview · invalid URL · unsupported site · private/removed · needs sign-in (no cookies) · bot check · too long (3 h) · too large (1 GB) · no audio track · network. Every error is **inline** in the dialog with the URL kept in the field, `role="alert"`; `Transcribe` disabled where retrying cannot work. | **proposed** | |
| 36d | **Fetching job card**: `status="fetching"` on the shipped `.card.job` — header word **`● Fetching`** amber (same colour as Running, never colour alone) + `· youtube.com · 48:12`, filename = resolved title, `Cancel` in the header; body = the upload card's `.prog` markup (`Downloading… 43%` · `19 MB / 44 MB · ~12 s left` · `.pbar`, `role="progressbar"`), then `Then it joins the queue like any other recording.` Cancelled keeps the job: `The download was cancelled. Nothing was saved, and no transcript was made.` + `Delete` / `Upload another`. Then the shipped `Queued · #2` / `● Running` states — no change. | **proposed** | |
| 36e | **History row**: `fetching · 43%` in amber with the dot (the same vocabulary as `running · 43%`), Language `Auto` until detected, actions `Cancel` + `Open` + `⋯`. One badge wording across the console and History. | **proposed** | |
| 36f | **Settings row `Link import`** in `System → Storage & access → Settings`, under *Quiet speech*, above *Live transcript by default*: `On/Off` checkbox (the app's `.chk`) + hint `Fetch the audio from a link on this machine with yt-dlp · up to 3 h / 1 GB. Off hides “From a link”.` Default **On**; saves with the card's `SaveButton`, not on click. Off → the entry button is **not drawn**; the alternative (button kept, disabled, `Link import is off — turn it on in Settings`) is drawn in `36g-off-phone-*.png`. | **proposed** | |

Not approved by this document. Answers are recorded one change at a time.

Open questions for the owner (recommendations in the spec §11): (1) entry **A third button** (recommended) / B text link
on a phone; (2) caps **3 h / 1 GB** (recommended) / match the 5 GB upload limit; (3) Settings off **hides** the button
(recommended) / disabled + hint; (4) `yt-dlp` version in the **dialog footer** (recommended) / Settings / nowhere;
(5) playlist links **first item only** (recommended) / refuse with its own message; (6) a failed fetch **stays in
History with Retry** (recommended) / discarded; (7) legal line **always visible** (recommended) / behind a disclosure;
(8) link jobs use the card's **Language** switch (recommended).

# P3.8 · S5 decisions — #37 Text model · #38 Clean up transcript

Separate file on purpose: `../decisions.md` is being written by another designer for other stages.
Nothing here is approved. Answers are recorded one change at a time, with the owner's exact wording.

Spec: `p38-cleanup.md`. Sheet: `p38-cleanup.html`. Prototypes: `../changes/37-text-model.js`,
`../changes/38-cleanup.js`. Captures: `../review-out/p38-cleanup/` (2560×1440 and 390×844, 2×, light +
dark; sheets composed at 5120 / 1600). **Every job, name, model, latency and size in the images is
sample data** — the app's one real job is the owner's private recording.

## Proposed 2026-10-23 — P3.8 · S5: #37 Text model · #38 Clean up transcript — **approved, awaiting owner**

| # | Change | Decision | Owner's note |
|---|---|---|---|
| 37a | **Text model card** replaces the dashed `Text model · Next stage` placeholder in `System → Wording` (right column; the `Clean up` placeholder below it is untouched). Header `Text model` · note `cleans up and translates a transcript` · one status pill (`Ready` · `Needs a model` · `Not set up` · `Not available here` · `Not downloaded` · `Off` · `Ready · cloud` · `Test failed`); source seg **LM Studio · Ollama · Built-in · Cloud** with a per-source dot (● detected · ○ not running · ⊘ not available); `.kv` rows for the selected source; footer `Test` + `Refresh` with the result (`✓ Works · 0.8 s` / `✗ No answer from localhost:1234 — is the local server on?`); one footnote on what is sent. Saves on change (no Save button, like the Vocabulary card next to it). Measured **1135 × 314 px** at 2560 (was an 83 px dashed placeholder), **358 × 505 px** at 390 (seg becomes a 2 × 2 grid, fields full width). | **approved** | |
| 37b | **Local sources + model list.** LM Studio (`http://localhost:1234/v1`) and Ollama (`http://localhost:11434/v1`) are auto-detected; `Running` / `Not running` with a start hint + `Refresh`; detected-but-empty = `Needs a model` · `No model loaded` · `Load an instruct model in LM Studio, then Refresh.`; nothing detected = `Not set up` + `Nothing is running on this machine — start LM Studio or Ollama`. The model list **reuses the shipped provider picker** (`.pkf` field + `.pkpop` search popover with rows, `Loaded` badge and a `4 models · read from LM Studio` footer); on a phone it is already the bottom sheet. `Test` is the only call and is never automatic. | **approved** | |
| 37c | **Built-in = Mac only (D1 = A).** On the Linux/CUDA app the source is still listed but marked ⊘ and its panel says why in one sentence: `Built-in runs on the Mac` · `This machine transcribes on the GPU worker, and Whisper already uses its 8 GB of VRAM — a text model there would push Whisper out.` with `Use LM Studio` / `Use Ollama` as the way out. On the Mac: `installed · 2.1 GB · MLX` + `this Mac · Apple M4 · loaded when needed` + Test; before that, `Not downloaded` + `One-time download · 2.1 GB` + `Download`. Hint: loaded on demand, unloaded after 5 min idle. | **approved** | |
| 37d | **Cloud = opt-in (D3).** Selecting Cloud shows an amber block `The transcript text leaves this machine` · `Lines are sent to the provider below. Audio stays here, and the original transcript is kept.` + a `Allow cloud clean-up` switch (off) + `You'll be asked before every clean-up.`; provider and model stay disabled until it is on. When on: `Ready · cloud`, `Provider` + `Model` + Test, `key saved · tested 2 h ago`, `128k context · about $0.001 per clean-up`. No call is made by opening the tab. | **approved** | |
| 38a | **`Clean up transcript` in the job toolbar** (finished jobs only): a new **`Text`** group between **View** and **Transcript** with one button. Manual only (D8). Running: the button becomes `⟳ Cleaning up 3/7` (disabled) and a 2 px progress line runs along the bottom edge of the sticky bar, so no extra row is added; the Original transcript stays readable meanwhile. Failed: the state line explains and offers `Try again`. No text model: the button stays and explains itself — `No text model yet. Set one up in Wording to clean up a transcript.` + `Set up a text model` (no dead disabled button). Measured: the group is **391 × 40 px** at 2560 (seg 161, `⋯` 40) and the bar's content still fits (`.acts.tb` scrollWidth = clientWidth = 1928). | **approved** | |
| 38b | **`Original \| Cleaned` switch + `Show changes`.** The switch appears only once a clean-up exists, and **the view stays on Original when it finishes** (D8) — a `✓ Cleaned text is ready · 8 lines changed` + `View cleaned` line offers the flip. In Cleaned, `Show changes` (switch in the Text group) marks changed **words** (dotted underline + `was: Kimam` on hover) and changed **lines** (2 px left rule) — shape, not colour alone; off = plain cleaned text, no marks. `⋯` holds `Clean up again` / `Remove clean-up`. | **approved** | |
| 38c | **State line under the toolbar** (one row, inside the card, colour + icon + text): done (green, dismissible), cleaned (`ⓘ Exports and documents use the cleaned text — files are saved as …_cleaned.txt.`, **not** dismissible), failed (`Clean up failed — the original transcript is unchanged.` + `Try again`), remove confirm (`Remove the cleaned text? The original transcript stays, and exports go back to the original.` + `Cancel` / `Remove`, inline `.confirm`, no modal), cloud confirm (`Send 14 lines (905 characters) to OpenAI · gpt-4o-mini? The text leaves this machine.` + `Cancel` / `Send and clean up`). | **approved** | |
| 38d | **Exports and documents follow the switch (D9).** While Cleaned is active: the Download menu gets a `Cleaned text / Saved as …_cleaned.txt` header and every item carries `cleaned` at the right; the Copy menu says `Copy cleaned text`; the Documents group label reads `Documents · cleaned`. Nothing changes while Original is active. | **approved** | |
| 38e | **Placement of the switch** — A: its own `Text` group between View and Transcript (**recommended**; one home for the button, the switch, the diff and the menu; the group labels keep the toolbar readable) or B: inside the View group right after `Timestamps \| Full text` (no new label, but a second seg next to the first reads as one 4-way control and pushes `Compare models` behind the clean-up controls). Both drawn side by side on the same job. | **approved** | |
| 38f | **Phone: the toolbar wraps instead of scrolling sideways.** Today at 390 px `.acts.tb` is a horizontal scroller, so `Copy`, `Download` and `Generate` are off-screen; at 1280 px it is not scrollable at all and those three are **clipped outside the card** (measured: 1068 px of content in a 648 px bar). With the new Text group this gets worse, so: `flex-wrap: wrap` + hide the spacer + Documents full width below 1180 px, and (measured) the View seg + `Compare models` do not fit one 328 px padded row either — the toolbar seg buttons drop to 12.5 px / 9 px padding at ≤700 px. Wrapped: phone toolbar `scrollWidth = clientWidth = 356` (861 before), 4 rows, bar 356 × 201. Everything becomes one tap away; the bar stays sticky — hence open question 5. | **approved** | |

Not approved by this document. Answers are recorded one change at a time.

Open questions for the owner (recommendations in the spec §6): (1) placement A (**recommended**) or B;
(2) `Show changes` as a toolbar switch (**recommended**) or a `⋯` menu item; (3) `⋯` = `Clean up again` +
`Remove clean-up` (**recommended**) or a visible re-run button; (4) phone wrap (**recommended**) or keep the
scroller; (5) sticky toolbar at 390 or let it scroll away; (6) keep the Wording tab's `Clean up` placeholder
for #39/#40 (**recommended**) or replace it with a summary card; (7) Built-in shown unavailable on Linux
(**recommended**) or hidden off-Mac; (8) progress as `3/7` (**recommended**) or a percentage; (9) cloud =
allow switch + confirm per action (**recommended**, D3) or confirm only; (10) `Clean up transcript` /
`Cleaned` / `Clean up` labels or one wording throughout.

# P3.8 · S6 — edit a line (#39) + vocabulary suggestions from edits (#40) — **approved, awaiting owner**

Design only; nothing built. Sheet `mockups/p38-editing.html`, spec `mockups/p38-editing.md`,
prototypes `changes/39-edit-line.js` and `changes/40-suggestions.js` injected into the real console,
captures `review-out/p38-editing/` (2560×1440 and 390×844, 2×, light + dark; sheets composed at
5120 / 1600, never downscaled). S6 of `docs/plans/P38-PLAN.md`; change numbers continue after #38.
**Every transcript line and every term in every image is sample data** — the real recording's text stays
out of the repo (`tools/pre-edit-sample.js` swaps in sample lines with the real classes).

| # | Change | Decision | Owner's note |
|---|---|---|---|
| 39a | **Pencil + inline editor on a Timestamps line.** A 26 px column is reserved at the **inline end of every row** (30 px on a phone) so nothing shifts; the pencil is `opacity 0` and appears on **row hover / `focus-within`**, and is **always visible at 0.55 on a phone** (no hover there). It is a real button (`Edit this line`), so Tab reaches it and `:focus-visible` shows the ring. Editing replaces the `<p>` with a field in the same grid area — same 16 px/1.75 font (`17 px` phone), `--surface`, 1 px `--primary`, radius 8, `dir` inherited (`rtl` + `--arabic` for Arabic) — growing to **32 % of the window height** then scrolling, with `Enter to save · Esc to cancel` at the inline start and `Cancel` + `Save` at the inline end (`direction:ltr`, so the button order never flips). The timestamp stays and still seeks; the player, marks and the list are untouched, and the list stops auto-scrolling while a row is open. States: **read** · **hover** · **editing** · **saving** (`Saving…`, field `aria-busy`) · **saved** (`✓ Line saved` + `Undo`, 8 s, under the line) · **save failed** (draft kept, `Couldn't save this line. Try again.`, `role=alert`) · **empty** (`Save` disabled, `A line can't be empty.`) · **long line** (grows, caps, scrolls) · **RTL**. Measured 2560: row 1902 × 42, text 1774, pencil 26 × 26; editing row 92 px, field 1810 × 42, `Save` 50 × 28. 390: row 340 × 76, pencil 30 × 30, editing row 138, `Save` 64 × 40. **Rejected:** an inline pencil right after the text (it moves with every line length and reflows on hover) and a floating action on the row (nothing to anchor it to). | **approved** | |
| 39b | **Full text: a pencil after each sentence, shown per hovered paragraph.** Sentences are inline, so a pencil at the end of one sentence **reflows the paragraph under the pointer**; showing them for the whole hovered paragraph means one reflow, stable while the pointer moves inside it. Two ways to open the editor: **A (recommended)** the pencil switches to **Timestamps**, scrolls that line to the middle and opens the editor there — one editor, one set of states, no new mode; **B** the editor opens **in place** in the paragraph (it breaks at that sentence and rejoins on save) — nicer, but a second editor implementation and a second set of states. On a phone Full text keeps **tap = seek** (no hover); editing happens in Timestamps, one tap away via the view toggle. Evidence: `39c-fulltext-{desktop,phone}.png`. | **approved** | |
| 39c | **Original/Cleaned and variants: edits always go to the original.** The Cleaned view (change 38) is **read-only** — no pencils, one hint above the text `Editing applies to the original. Cleaned lines follow it.` If the original changed after the last clean-up, the Cleaned view's state line says `3 lines edited since the clean-up` and `⋯ → Clean up again` refreshes it (#38 keeps that action in the menu); stale cleaned text is never shown as current, and exports that follow Cleaned are stale until it is re-cleaned (open question 8). **A/B variant** transcripts have **no pencils** and their text never feeds the vocabulary. Marks are time-based and do not move; a revealed filtered line can be edited and keeps its `hidden · filler` tag; exports, `Copy` and documents read the stored text, and an already generated document is only refreshed by its own Regenerate. | **approved** | |
| 40a | **Suggestions panel under the Vocabulary list** (inside the Vocabulary card, between the term list and the footnote). Header `Suggested from your edits` + count chip (hidden at 0) + the explanation `Only from your own edits — nothing is added until you press Add. A/B compare runs are ignored.` + `Add all 3` at the inline end. Each row: the corrected term (`dir=auto`, `--arabic` for Arabic) · `from “nawaf al harbi”` · a one-line quoted context · `recording-2.m4a · 12:48` as a link to `#/job/{id}?t=…` · `3 edits`; `Add` and `Dismiss` outline at the end (the card's only primary stays the Add-term field). Newest first, **cap 20**, 212 px scroll. After Add the row leaves and the card footer says `Added “SABIC”` + `Undo` (8 s, the card's existing `fbar`); `Add all` → `Added 3 terms` + `Undo`. Over the 550-character budget the meter turns amber exactly as in #33 — suggestions are never silently dropped. Panel 213 px, card 541 → **754** at 2560; 390: panel 477, card 1 146, the **page** scrolls (no inner scroll). **Rejected:** a separate card in the right column — a pending suggestion is pending vocabulary and belongs in that list's flow. | **approved** | |
| 40b | **Suggestions states and limits.** `none` — header (no chip) + `Nothing yet.` `Correct a line in a transcript and the fix shows up here.` · `few` (1–3) · `many` — `20` chip, `Add all 20`, one line `Only the newest 20 are kept — older suggestions are dropped.` · `all dismissed` — `All caught up.` `You dismissed 3 suggestions.` + `Undo` · `add failed` — the row keeps its text, `Couldn't add “SABIC”. Try again.` (`role=alert`), the button becomes `Retry` · `duplicate` — `Already in your vocabulary`, only `Dismiss` stays. Phone: rows stack term → context → buttons (40 px), the explanation moves to its own line under the title, and the list does not scroll inside the card. Rules: a candidate needs a **saved line edit on a finished job** (never clean-up, a variant, an import or a `/v1` job); a substitution of 1–4 words with similarity ≥ 0.5 and a name-like new token; **nothing is added automatically**; a term added here reaches the **next** Live session. | **approved** | |

Not approved by this document. Answers are recorded one change at a time.

Open questions for the owner (recommendations in the spec §10): (1) Full text **A** (pencil → Timestamps,
recommended) or **B** (edit in place); (2) phone: pencil on every line (drawn) or only on the line you last
tapped; (3) `✓ Line saved` + `Undo` inside the row (drawn) or in a card footer bar; (4) `from “nawaf al harbi”`
(drawn) or the literal `nawaf al harbi → Nawaf Al-Harbi`; (5) a signal outside the Wording tab (dot) or the panel
alone; (6) show the evidence (`3 edits`, drawn) or not; (7) editing during a running Live session — currently no; (8) after an edit, mark the clean-up stale (recommended) or flip exports back to Original.

## What the images are

- `39a-*` — the whole Transcribe page, CURRENT (no edit affordance) vs NEW (pencil on the hovered line),
  2560×1440 and 390×844, light + dark. The phone pair is the job card itself (the page is ~2 900 px tall).
- `39a2-*` — the same lines zoomed, native 2×, so the pencil and the reserved column are visible.
- `39b-*` — the line in all seven states, desktop and phone, light + dark, native 2×.
- `39c-*` — Full text A vs B, desktop and phone.
- `40a-*` — the Wording tab, CURRENT (Vocabulary only) vs NEW (the panel), 2560×1440 and 390×844, light + dark.
- `40b-*` — the panel in every state, native 2×.
- `sheet-*.png` — the sheet at 1300 and 390, light + dark.

# #41 Search by meaning — decisions (approved)

> This file records **only** change #41 (P3.8 · S7). It is a *proposal*; nothing here is approved yet.
> Approved decisions stay in `../decisions.md`, which this file does not edit.

## Proposed 2026-10-23 — P3.8 · S7: **Search by meaning** (#41a–#41e) — **approved, awaiting owner**

Design only; nothing built (`web/`, `app/`, `worker/` untouched; containers not restarted; no index built, no model
downloaded). Sheet `mockups/p38-semantic.html`, spec `mockups/p38-semantic.md`, prototype
`changes/41-semantic.js` injected **on top of the approved `35-search.js`**, captures
`review-out/p38-semantic/` (2560×1440 and 390×844, 2×, light + dark; sheets composed at 5120 desktop / 1600 phone,
never downscaled). S7 of `docs/plans/P38-PLAN.md`.

**Baseline:** the approved-but-unbuilt #35 search page. CURRENT = #35 word search for the same query and sample
data; NEW = #41 on top, so only the meaning layer differs. **Every result and every index number is sample data**
(300 recordings, 14 MB, “Weekly sync.m4a” and friends): the index does not exist and no real recording was
transcribed for this review.

| # | Change | Decision | Owner's note |
|---|---|---|---|
| 41a | **`Search by meaning` switch** in the field row, right of the word field (163 × 30 desktop, 14 px gap), **off by default**, remembered per browser + mirrored in the URL (`#/search?q=…&by=meaning`). While on, one line under the field row: `Finds the same meaning, not just the same words — runs on this machine.` (27 px desktop, 2 lines / 44 px at 390). Phone: own row, label left / switch right, 328 × 32. **Off state is #35 plus the switch — no explanation, no strip, no badges, count line still `newest first`.** Rejected: a second switch in the filter row next to `Include filtered lines` (a mode is not a filter; two identical switches read as the same control). | **approved** | |
| 41b | **Mixed results — why each line is in the list.** When both kinds are present every snippet gets a **badge**: `word` (primary, 4.68:1 light / 6.57:1 dark) or `meaning` (violet, 5.09 / 6.06) — a 66 px badge column before the timestamp on desktop (row 34 px), and at 390 the badge moves **beside the timestamp** so the snippet keeps the full 260 px (a 3-column grid left ~150 px of text, evidence `41b-results-phone-*.png`). Badges appear **only when the list is mixed** — with one kind the `<mark>` already says why. Badged on **both** kinds, not only meaning, because the 2-line clamp can hide the `<mark>`. **Ordering: one ranked list, `best match first`** (word hits rank high, meaning hits by closeness; no second rule, no divider) and the count line reads `9 results in 3 recordings · 5 by meaning`. Jump-to-time, grouping by recording, `dir=auto`/`lang=ar` unchanged. New scoped pair `--sem-soft` / `--sem-border` (light `#f4f0ff` / `#ded2fb`, dark `#221a38` / `#3a2c5e`); `--violet` already ships. | **approved** | |
| 41c | **Local index strip + drawer on the Search page**, between the filters and the count line, only while the mode is on. Ready: `● Local index · 300 recordings · 14 MB` + `built 2 h ago` + `Details ⌄` (37 px). Building: `● Building index · 41% · 120 of 300 recordings` + `about 2 min left` + `Stop`, 2 px bar at 41 %; results are word hits only and the count line says `word matches only for now`. Error: red `Couldn't build the index — the database is out of space.` + `Retry`, word hits only. Drawer (`--inset`, 5 rows): `Built 26 Oct 12:04 · 2 h ago` · `Indexed 300 recordings · 1,284 paragraphs` · `Size 14 MB` · `Model local multilingual · 118 MB on disk` · `Nothing leaves this machine — the text is embedded here and the vectors stay in the local database.` + `Rebuild index` (secondary) and `Delete index` (danger, optional — open question 6). At 390 the strip is one line (`built …` hidden, `Details`/`Stop`/`Retry` stay). | **approved** | |
| 41d | **“No index yet” callout** so the page never dead-ends: `Search by meaning needs a local index` · `It reads your transcripts once and stores a small vector for each paragraph — 300 recordings, about 4 minutes, 14 MB.` · primary `Build index`, secondary `Turn off` · `Nothing leaves this machine.` Turning the switch on **does not** start a 4-minute CPU job by itself. Word hits stay below the callout (`word matches only`). At 390 the buttons stack full width with `Build index` at the bottom. | **approved** | |
| 41e | **Option B, not recommended — the index as a card in System → Wording** (`41e-options-*.png`, right): `Local index` card with the same switch, one status line and `Rebuild` / `Delete`, landing in a half-width grid column next to the two dashed *Next stage* cards. Rejected because the mode and its index belong together (turning the switch on with no index must be recoverable in one click) and Wording is “how words are written”. Drawn so the owner can choose. | **approved (alternative)** | |

Not approved here: a semantic index on the worker/GPU (S7 runs on the **CPU in the app container**, per
`docs/plans/P38-PLAN.md`); semantic search on the API (`/v1` stays word-free, like vocabulary, D5); re-ranking controls;
a similarity percentage on a hit.

### Measured (real console, 2×)

| | 2560×1440 | 390×844 |
|---|---|---|
| Switch | 163 × 30, field row 58 px | 328 × 32, own row; field row 108 px |
| Explanation line | 1074 × 27 | 356 × 44 (2 lines) |
| Index strip | 1074 × 37 | 356 × 39 |
| Snippet with badges | 34 px, columns `66px 54px …` | 93 px, columns `50px 260px` (badge in row 1) |
| Card height (mixed results) | 641 px | 817 px |
| Scroll width | 2560 | **390** (no horizontal scroll in any state) |
| Contrast | word 4.68 · meaning 5.09 · strip 5.40 · note 5.40 · count 4.97 | dark: 6.57 · 6.06 · 5.94 · 5.94 · 7.93 |

### Open questions for the owner (recommendations in **bold**)

1. Badge labels **`word` / `meaning`** / `words` / `by meaning`?
2. Ordering **one ranked list, `best match first`** / word hits always pinned first / two sections?
3. Where the index lives **A · Search page strip + drawer** / B · Wording tab card (both drawn)?
4. Mode remembered **per browser + in the URL** / a server setting shared by every device?
5. `Rebuild index` behind **`Details ⌄`** / always visible in the strip?
6. `Stop` while building and `Delete index` — **in v1** / later?
7. Keep the count suffix **`· 5 by meaning`** / drop it?
8. Badges **only when the list is mixed** / always on every row?
9. The embedding model is downloaded once (~118 MB): say so in the callout (**recommended**) — and where does it
   come from (the app image, or a first-run fetch)?

Answers are recorded here, one change at a time, and the approved ones move to `../decisions.md`.

## P8 · Linux dictation — #42, #42i, #43 — approved 2026-10-24

Detail and measured evidence: `mockups/p42-dictate-decisions.md` (42a–42h) and
`mockups/p42i-p43-decisions.md` (42i-a–f, 43-a–c).

| # | Change | Decision | Owner's note |
|---|---|---|---|
| 42 | **Whisper Dictate** Linux app: 300×56 floating pill bottom-centre (8 states: listening, translate, transcribing, done, nothing heard, app unreachable, record failed, first run), tray icon + menu (AyatanaAppIndicator3), GTK3 settings window writing the existing `0600` config, one instance via `$XDG_RUNTIME_DIR/whisper-asr/dictate.sock`, KDE shortcuts `--toggle` / `--translate`, documented X11 keep-above fallback to tray/notification. | **approved** | |
| 42i | Setup card in **System → This machine**: one-click `Enable dictation` installs app + menu entry + two shortcuts + start (step-by-step failure with exact path + Retry); shortcut recorders (defaults `Meta+Alt+D` / `Meta+Alt+T`, written as `X-KDE-Shortcuts` + `kbuildsycoca6`); manual `Copy command` / `Open Keyboard Settings`; autostart on by default; `Turn off` stops and removes autostart/shortcuts but keeps it installed; **`Remove dictation…`** uninstalls app/entry/shortcuts/autostart, keeps config unless `Also delete my settings` is ticked (default off). | **approved** | keep config + checkbox |
| 43 | **Clear all history** at the end of Storage & access → Settings: deletes all jobs, audio, transcripts, documents and both indexes; keeps workers, settings, vocabulary, providers; confirm dialog, progress + counts, green result, partial-failure report; disabled while jobs run; worker SQLite out of scope; add `.btn.ghost.danger:disabled`. | **approved** | |

Owner rule also applied: card/window actions never sit flush on the bottom edge — actions top-right, real
bottom padding.

## #44 — Built-in text model decided by the card's VRAM — approved 2026-10-24

Detail: `mockups/p44-textmodel-decisions.md` (44a–e + owner answers). Owner explicitly requires the runtime
to **run in Docker** (inside the CUDA worker image), never as scattered host installs; weights in
`worker/cuda/models/text/` (volume).

| # | Change | Decision | Owner's note |
|---|---|---|---|
| 44a | Built-in availability is worker-owned, by VRAM: **off < 6.0 GB**, **swap 6.0–11.5 GB** (fits only by unloading Whisper), **room ≥ 11.5 GB**, **7B ≥ 16 GB**, plus `total − Whisper < 4.5 GB → off`. Real numbers + `Use LM Studio` / `Use Ollama` when too small; Mac uses the same rule on unified memory. | **approved** | |
| 44b | Model row: 3B default (1.9 GB on disk / 2.8 GB loaded), 7B listed but disabled below 16 GB with the reason; Download/Cancel/Retry at the Model row’s right, checksum and progress named. | **approved** | |
| 44c | **“Unload Whisper while cleaning up”** switch: on by default on swap cards with the ~4 s reload cost; shown off+disabled (`Not needed`) on room cards; turning it off asks first and leaves an amber `Turn it back on`. | **approved** | |
| 44d | Errors name the fix: `Not enough VRAM` + who holds what + `Turn on Unload Whisper`; GPU-busy disables Test with the reason; download/checksum/no-memory lines. | **approved** | |
| 44e | Phone layout: stacked rows, 40 px select, 44 px switch row, split footer, no horizontal scroll. `Test`/`Refresh` move to the card header top-right. | **approved** | |

## #46 — Cleaned vs Original · pair page + per-run model — approved 2026-10-26

Detail, states and measured evidence: `mockups/p46-cleanup-pair-decisions.md` + `mockups/p46-cleanup-pair.md`
(46a–46i). **Every recommendation approved as drawn, and the 8 follow-up items answered 2026-10-26 (A1–A8)**;
design record only — at approval time nothing was built (the per-run override was not in the API then). The
architect's API-level recommendations are folded into these cells (route → 46a, override → 46c, one copy + run
log → 46d, cancel → 46e, per-side export → 46b).

| # | Change | Decision | Owner's note |
|---|---|---|---|
| 46a | Dedicated **`#/cleanup/{id}`** route (sibling of `#/compare/{id}`, Compare's card/grid): original left, cleaned right, rows paired by **`idx`**; no third `Both` state, no repeat of the `Original / Cleaned` switch. | **approved** | A8 — reached from the job page |
| 46b | The pair itself: `TIME │ Original (large-v3) │ Cleaned (<model>)` with the word diff, `All lines` / `Only differences (n)` (remembered per browser), legend, and **per-side** `Copy` / `Download` (`?cleaned=0` or `=1`, no combined file). | **approved** | A7 |
| 46c | **Per-run text model** in the card header via the shared picker (460 px popover / 390 × 562 sheet), always starting from the **saved** Text model; one run only, never writes the global setting, `Make it my default` off by default; cloud confirmed on **every** run; trigger names the run's model while running. | **approved** | A7 |
| 46d | **Attribution strip** (`Cleaned by <source> · <model> · <sec> · <at>`, `n of N lines changed · m words`, `no line dropped`, plus `· 2 parts kept as heard` on a partial failure) frozen at run time + **three stale reasons** (edits / hidden lines shown / transcript swapped) + **`3 runs on this transcript`** run log (newest 10 of all retained runs). | **approved** | A3, A4, A5 |
| 46e | **Watch and stop without losing the copy:** progress + `3 of 7 batches` + `Stop`, new non-destructive **`POST …/cleanup/cancel`**, re-run keeps the previous copy on screen, `Clean up again` always confirms. | **approved** | |
| 46f | **A failed re-run never claims the previous copy:** the error names the failed run **and** the model that made the copy below; copy, strip and mode stay. Fixes the current misattribution defect. | **approved** | |
| 46g | **A swapped transcript → banner, not a misaligned grid:** copy marked stale with reason `transcript`; `Clean up again` as the only action. Fixes the current silent-invalidation defect. | **approved** | |
| 46h | **Phone:** stacked pairs (time · `Original` · text · `Cleaned` · text), full-width trigger, primary + `⋯` row, two side-action rows, page scrolls, 390 px wide in every state; side actions 40 px, confirms 44 px. | **approved** | A6 |
| 46i | **Phone picker** as a full-bleed bottom sheet (390 × 562), searchable, same groups and `Make it my default`. | **approved** | |

**The 8 follow-up items were answered 2026-10-26, all as recommended** — nothing in #46 is open:
**A1** `⋯` = `Delete the cleaned copy` · `Copy the run log` · `Open the job` (46a/46d); **A2** `/v1`,
OpenAI-compatible and MCP read the **original only**, always; **A3** keep every run for the life of the job
(cascade-deleted with it), popover shows the newest 10 + total (46d); **A4** partial failure adds
`· 2 parts kept as heard` (46d); **A5** counter is `3 runs on this transcript`, current run included (46d);
**A6** phone 40 px side actions/segmented control + 44 px confirms (46h/46i); **A7** `Only differences` per browser
and the picker starts from the saved Text model (46b/46c); **A8** job page gets `Open side by side ↗` on the
`Cleaned` side + `Clean up again` in its `⋯` menu, both to `#/cleanup/{id}`.

## #47 — Text model · built-in registry rows — approved 2026-10-26

Detail, alternatives and measured evidence: `mockups/p47-registry-decisions.md` (47a–47g, Q1–Q5).
**Every recommendation approved as drawn** (Q1–Q5 all option **A**); design only, nothing built.
Extends #44 — 44a–44e stay exactly as approved. Not covered by this approval: the registry **contents**
(Qwen3.5 model list, llama.cpp bump), still its own open proposal.

| # | Change | Decision | Owner's note |
|---|---|---|---|
| 47a | Rows come from the worker registry (`key · short · group · status · suggested · supported · disk_mb`); the card renders the worker's order and never sorts, disables or hides a row itself; `Model` grows 2 → 5 rows. | **approved** | |
| 47b | Tier without a second chooser: 22 px chip (`Suggested` / `Legacy`) for the **selected** row, `<optgroup>` `Current` / `Legacy` with the suggested row first, chip never a button. | **approved** | Q1 **A** — chip on the card |
| 47c | Blocked rows stay listed and greyed, with **one sentence per cause** (card VRAM / too-old llama.cpp), never one line per row. | **approved** | Q4 **A** — short names |
| 47d | **No nag** when a Legacy model is saved: chip + `Still works — kept for older installs.` only; the one-time “switch?” line (variant B) was rejected. | **approved (A)** | Q2 **A** — no prompt |
| 47e | Phone: label above value, full-width 40 px select, chip on its own line, action 36 px at the right of the status line, reasons wrap, confirm spans the row, no horizontal scroll. | **approved** | |
| 47i | **`Suggested` moves to `qwen3.5-2b`** (owner, 2026-10-26) — the 4B cannot meet the 32K VRAM bar on this card, so the chip and the select's first row go to the **2B**; the **4B stays listed and selectable**, not Suggested, with `~4.2 GB at 16K · ~5.8 GB at 32K — too big to keep Whisper resident.`; the migration target is the 2B. | **approved** | 2B is what fits; the 4B keeps its place with its cost. |
| 47h | **Registry refresh: Qwen2.5 dropped** (owner, 2026-10-26) — no `Legacy` group, no 2.5 row; one list `qwen3.5-4b` (**Suggested**) · `qwen3.5-2b` · `qwen3.5-9b` · `qwen3.8-4b` · `qwen3.8-9b`. Distills carry `· English only` / `Community distill · English only`, never `Suggested`; blocked while the strip is missing (`A reasoning model — it writes a thinking block before every line, so it is not usable for clean-up yet.`), usable with an `experimental` tag after it. Merged 9B line: `Not on this card: 3.5-9B and 3.8-9B need at least 12 GB VRAM — this card has 8.0 GB.` 2.5 → migrated, old file kept until the new one is ready. | **approved** | owner decision; 2.5 rows removed |
| 47g | **Context: presets + `Custom…` (native max)** — owner addition, 2026-10-26; **supersedes the fixed 44f 8K/16K/32K list**. The `Context` select keeps the three presets and gains `Custom…`, which opens an inline panel (the app's `.num-in` + `K`, the model's own maximum, an estimate from the **measured per-token slope**, `Cancel` / `Apply`). Over the card → `64K · +8.4 GB (estimated) · needs 10.0 GB — this card has 8.0 GB`, `Apply` off; out of range → `This model's maximum is 256K.`; a worker 507 keeps the old context and offers `Turn on Unload Whisper` / `Use a smaller context`. **It never clamps.** Measured replaces `(estimated)` after the first real load. | **approved** | owner request |
| 47f | **`Remove from disk`** on the built-in row: quiet destructive action, inline confirm quoting the worker's `disk_mb` (`Frees 2.0 GB. Your settings and the choice stay.`), result `Removed — 2.0 GB freed.`; loaded → slot becomes **`Unload`** (existing route), downloading → `Wait for the download to finish.` | **approved (variant A)** | Q3 **A** + Q5 **A** (keep `.btn.sm`) |

**Owner answers 2026-10-26 (registry follow-up):** **Q1** `3.5-2b` is the `Suggested` row (the 4B cannot
meet the 32K bar on this card; it stays listed/selectable with its real cost, never Suggested here);
**Q2 = A** an explicitly picked un-gated model is selectable **with a warning**, not greyed out (auto-run
still refuses an un-gated target, and a migrated choice can never be un-gated); **Q3 = `3.5-2b`** is
`DEFAULT_ID` and the migration target for a saved 2.5 key; **Q4 = yes**, `suggested` stays computed, so
`3.5-4b` can become Suggested on a bigger card. D1 (hard 507 on `peak_mb`, warn on `need_mb`), D3 (65 536
cap), D4 (snap to 256 with a message) and D6 (5 rows) stand.

## #48 — Whisper model rows · Remove from disk — approved 2026-10-26

Detail: `mockups/p48-whisper-remove-decisions.md` (48a–48d, Q1–Q4). **Every recommendation approved as drawn**
(Q1–Q4 all option **A**); design only, nothing built; #44 / #45 untouched. Same pattern as #47f on the other
screen. Still open (not part of this approval): the CUDA worker's Whisper **delete route** itself.

| # | Change | Decision | Owner's note |
|---|---|---|---|
| 48a | `Remove from disk` at the right end of each installed row (quiet at rest, red on hover/focus); inline confirm quotes the row's own size — `Frees 1.6 GB. Recordings and transcripts are not touched.` — `Cancel` / `Remove`; after success the row is `not downloaded` + `Download` and keeps `Removed — 1.6 GB freed.` | **approved** | Q4 **A** — removing the `Live` / `Final` model is allowed, the setting stays |
| 48b | Blocked states say the real way out: in memory → action greyed + `In use — it unloads after 5 minutes idle.`; downloading → `Wait for the download to finish.`; a transcribing job → **one** line under the list (`The GPU is transcribing — models can't be removed until the job finishes.`) with both actions greyed. | **approved** | Q1 **A**; Q2 **A** — one line for the list |
| 48c | **Mac**: no buttons; one muted line in the Models header, `Managed by LM Studio — remove it there.` — driven by backend `can_remove: false` + reason, not a platform check. | **approved** | |
| 48d | Phone: action joins the status line (36 px, right), reason wraps to two lines, confirm spans the row with `Cancel` / `Remove` splitting the width; no horizontal scroll. | **approved** | Q3 **A** — keep `.btn.sm` |

## #49 — Custom clean-up model sources — approved 2026-10-26

Detail, alternatives and the drawn states: `mockups/p49-custom-models-decisions.md` (49a–49g, Q1–Q8).
**Every recommendation approved** (49a–49g as drawn, Q1–Q8 each option **A**); design only, nothing built — no
route, no `custom.json`, ModelScope does not exist. Layers on the approved **#47** rows; extends the shipped #44
panel. #46 / #48 untouched. ModelScope — and every Qwen3.5/Qwen3.8 file, size and repo in the mockups — is
**illustrative**; the card, GPU, 8.0 GB verdict and Qwen2.5 rows are the real machine.

| # | Change | Decision | Owner's note |
|---|---|---|---|
| 49a | **Hugging Face in v1.** Step 1 is two radio cards; `ModelScope` is listed, disabled, with a `Coming soon` chip and one line saying what it is. | **approved** | Q7 **A** — visible + disabled |
| 49b | **The field takes `owner/name`, never a file URL.** A pasted `…/resolve/main/x.gguf` gets the worker's sentence `That isn't a repository id. Use owner/name, like unsloth/Qwen3.5-4B-GGUF.` | **approved** | no direct URL, in v1 or later |
| 49c | **Licence tick required** (`I'll use this model under its licence.`), a repo with no named licence is refused, `other` + name is allowed through the tick; the loaded peak stays `(estimated)` until the first real load. | **approved** | |
| 49d | **Caps in one place:** 12 GiB per file · 24 GiB total · 5 models, env-overridable; the row shows `<n> GB of 24 GB used`, step 4 shows `3.9 GB of 24 GB used after this model`, each blocked row names its cap. | **approved** | Q1 **A** — both budget lines |
| 49e | **Two removals, two meanings:** `Remove from disk` keeps the entry (row offers `Download`), `Remove from list` only when nothing is on disk; both quiet, both refused while loaded/downloading. | **approved** | Q4 **A** — side by side, not in a menu |
| 49f | **Revision pinned at add time:** the dialog resolves `main` → commit sha, the download and the entry use it, id `custom-<slug>-<sha256[:8]>`. Step 4 shows `Pinned to commit <sha8> — a later repo update won't change this model.` | **approved** | Q2 **A** — show the pinned commit |
| 49g | **`Add model…` is a quiet link at the right end of the Model row's facts line**, with `· 1.3 GB of 24 GB used`; 44 px on a phone. Not a third card button. | **approved** | Q5 **A** — kept when the band is `off` |
| — | After Add the row downloads **named** (`Qwen3.5-4B-Q4_K_M ▮▮▯ 42% · 1.1 / 2.6 GB` + `Cancel`), then `Added — … is ready to use.`; the model is selectable but **not selected**. | **approved** | Q3 **A** — adding never switches |
| — | Failures: `Retry download` + `Remove from list`, no third action; the 520 px dialog width stays the app's modal width. | **approved** | Q6 **A** · Q8 **A** |

## #50 — Remote worker setup — approved 2026-10-26

Detail and the invented-vs-given copy: `mockups/p50-remote-worker-decisions.md` (50a–50h, five answers).
**Approved as recommended**; design only, nothing built. Additive: the shipped worker form stays reachable, and
the only change in the card is what `Add worker` opens. #46–#49 untouched.

| # | Change | Decision | Owner's note |
|---|---|---|---|
| 50a | **`Add worker` becomes a chooser**: `Set up automatically` (`~10 min · PC GPU` / `~3 min · Mac`) · `I already run a worker` · link `Set up this machine`. | **approved** | |
| 50b | **Automatic setup prints one command and one expiring code** (`Copy`, `Expires in 29:41`, `Waiting for that machine…`), and says plainly that it is plain HTTP on the LAN. | **approved** | **Q1 = C** — printed command, worker calls back, no SSH in v1 |
| 50c | **Six steps** (`Checking the machine` … `Testing the connection`) with `step n of 6`, a four-line log tail (`aria-hidden`) and `Cancel`. | **approved** | |
| 50d | **Done proposes, never imposes**: the new worker row + `Make it the default`; adding a worker never changes the default. | **approved** | |
| 50e | **The manual path is unchanged** (`I already run a worker`) inside the same dialog, plus one sentence about the token in plain HTTP. | **approved** | |
| 50f | **`Set up this machine`** — Docker image + model, one `Start`; on a GPU-less Mac it states `about 1× realtime` instead of hiding the option. | **approved** | |
| 50g | **Auth and bind visible**: app-issued token (never printed), `WHISPER_BIND` + access token for a LAN callback, and a named refusal when the app is loopback-only. | **approved** | **Q3/Q4** — worker token auth is a prerequisite; `WHISPER_BIND` + token |
| 50i | **Live progress (mandatory)** — the setup card polls `GET /api/workers/setup/{id}` **every 1 s** and patches in place: steps advance by themselves, the current step shows a live detail, the log tail appends and auto-scrolls, elapsed ticks, `● Live` pill; on a dropped poll `Reconnecting…` (amber) keeps the card and retries at 2 s; `done` / `Cancel` / close stop the interval. Captured at two moments of one run + the reconnecting state. | **approved (mandatory)** | polling, not SSE |
| 50h | **Phone**: the bottom sheet, the command wraps with `Copy` under it, 40 px buttons, no horizontal scroll. | **approved** | |
| — | Installer is **print-only** by default (`--allow-packages` off); SSH automation is **v2** with strict rules. | **approved** | **Q2 / Q5** |

**Owner, 2026-10-26:** **#50i approved as mandatory** — the setup card polls every 1 s and patches in place
(live steps, detail, log, elapsed, `● Live`, `Reconnecting…`); a **static/refresh-only progress card is
rejected**. Implementation must be live, not frames.

## #51 — System: split **Wording** into **Dictionary** + **Wording** — **approved 2026-10-26**

Design only, 2026-10-26: no `web/`, `app/`, `worker/` or `docs/` change; nothing built, nothing committed. Six tabs:
`This machine · Workers & models (n) · Documents · Storage & access · Dictionary (terms) · Wording`.
Spec `mockups/p51-system-tabs.md`, sheet `mockups/p51-system-tabs.html`, prototype `changes/51-system-tabs.js`,
captures `review-out/p51-system-tabs/` (2×, 2560×1440 + 390×844, light + dark) and `measure.json` — every number below is
measured on the real console at `:8010`. Terms and suggestions on screen are **sample data** (the owner's list is empty).

| # | Change | Decision | Owner's note |
|---|---|---|---|
| 51a | **Phone 390 px layout = the shipped wrap (A), no CSS.** Measured: five tabs **already** take 3 rows / 138 px (Wording alone on row 3, 348 px wide), so six tabs are **also 3 rows / 138 px** — 2 + 2 + 2 at 172 px, **0 px of extra height**. Rejected with numbers: **B** 3 per row at 12.5 px → still 3 rows/138 px, ragged 2 + 3 + 1 (*Workers & models 1* needs ~130 px of a ~112 px third); **C** one scrolling row → 50 px tall but 707 px of tabs in a 356 px window, **351 px hidden**, Dictionary and Wording both off-screen. Pills 40 px, pitch 44, no horizontal page scroll (390 = 390); chip in the active pill **5.17:1** light / **7.84:1** dark (#33b holds), idle chip 4.56 / 5.28. | **proposed** | |
| 51b | **Desktop 2560 px: six tabs in one row.** Bar 2328 px; strip **705 → 812 px** (+107, 35 % of the bar), still one row 46 px, page height unchanged. Pills 125 · 178 · 111 · 151 · **126 (*Dictionary 12*)** · 91; both chips stay inside their pill, 7 px after the label, mono 10.5 px. *Dictionary* inherits the chip slot *Wording* had. **Narrow desktop band (measured, `51-strip-1024-light.png`):** at a ≈950–1085 px window the strip needs a second row where five tabs fitted on one — 1024 px is 46 px/1 row today, **86 px/2 rows** after (+40), one row again from 1088 px; clipping or sideways scroll: none. Recommendation: accept, no CSS (a smaller pill padding would only move the band). | **proposed** | |
| 51c | **The two panels.** **Dictionary** = the approved Vocabulary card as-is (list, add row, filter/import/export, budget meter, *Suggested from your edits*, footnote) at **half width**, as it renders today — a lone half-width card is the shipped Storage & access pattern, and a full-width row (2328 px) would strand each switch far from its term. **Wording** = Text model + Clean up **side by side** (1135 × 478 and 1135 × 83) instead of stacked in the right column with the left empty; stacked below 1181 px (709 then 124 at 390). Alternative for the empty right half: promote the card footnote into a short *Where terms are used* card (new content — needs its own yes). | **proposed** | |
| 51d | **Copy.** Visible change = the tab label (`Wording 12` → `Dictionary 12`) plus the card heading: **B — heading becomes `Dictionary`** (recommended; tab and box agree, which is already how *This machine* reads), vs **A — keep `Vocabulary`** (as approved in #33, zero string change, two words for one box) vs **C — `Terms`**. The note *names and words Whisper gets wrong* stays either way; dropping the heading is not offered (every card has one, it is the panel's accessible name, the Filter/Import/Export row lives there). Nothing else the owner reads names the tab for vocabulary. Stays **Wording**: `CleanupPage` “download it in System → Wording” / “Open System → Wording”, `Cleanup` “Set one up in Wording…”, `app/cleanup.py` (cloud switch, base_url), `app/translate.py` (text model — says *Settings*, could become *System*), API-CONTRACT. Changes to comments/tests/docs only (`api/types.ts`, `store.ts`, `Vocabulary.tsx`, `styles.css` §33, vocabulary test, HANDOFF/P38-PLAN/checklist/README). | **proposed** | |
| 51e | **Ids and deep links.** New id `dictionary` **before** `text`; **`text` is kept for Wording**, so `#/system?tab=text` and every in-app `systemTab("text")` link keep landing on the text model, and a remembered `system.tab="text"` needs no migration. `?tab=dictionary` → Dictionary; unknown → This machine as today; `?providers` → Documents; **no URL rewrite** in the UI. | **proposed** | |

Not approved by this document. Answers recorded one change at a time.

Open questions: (1) 51a A/B/C — A recommended and free; (2) the Dictionary card half or full width, or the *Where terms are used*
card (51c); (3) heading `Dictionary` / `Vocabulary` / `Terms` (51d); (4) tab order Dictionary → Wording (drawn, follows the old card
order) or the reverse; (5) phone targets stay 40 px (shipped) or move to 44 px for the whole strip.

## #52 — Structure pass — approved 2026-10-27 (52f-f2 rejected)

Design only, 2026-10-27: no `web/`, `app/`, `worker/` or `docs/` change; nothing built, nothing committed, nothing written to the
live app (captures abort every non-GET request). Spec `mockups/p52-structure.md`, sheet `mockups/p52-structure.html`, prototypes
`changes/52a-…`–`52f-….js`, captures `review-out/p52-structure/` (2×, 2560×1440 + 390×844, light + dark) with `measure.json` and
`contrast.json` — every number is measured on the real console at `:9000`. Transcript lines, document titles and paths in the
images are **[sample]** text (privacy); History snippets and the Summary tab are **sample**. **52b revisits #35a/#35c/#35e, 52c
revisits #46a (and the #26 compare page) — both keep the old URLs working.**

| # | Change | Effort · impact | Decision | Owner's note |
|---|---|---|---|---|
| 52a | **Navigation map**: sidebar `Transcribe · History · Notes (P9)` + `Settings`: `System · API`; a transcript highlights History (today Compare/Clean up light no item); phone tabs 5 → 4; future homes: transcript tabs (P4/P5/P9), History Source filter (P8 Dictation, P5 Meeting), System `Connections` tab (calendars, connectors). | S · medium | **approved 2026-10-27** | Owner: yes. Also OK to retire the Search page and the 5th phone tab (#35a/#35e superseded). |
| 52b | **Search folds into History**: one field `Search file names and what was said` + `Search by meaning`; filters Language · Date (`Any time`) · Model · Source · Status; Model + Source columns; a query shows matching rows with `n matches` and up to 3 snippet links (#35b/#41b anatomy). `#/search` redirects. | M · medium | **approved 2026-10-27** | Owner: yes. Worker column dropped (recommended; shown on the transcript page). |
| 52c | **Transcript page is the hub**: `#/job/{id}` shows one recording, tabs `Transcript · Compare models · Clean up · Summary` (+ `Speakers` P4, `Action items` P5 when built) in the shipped `.sttabs`; toolbar loses the two buttons; top bar `History / <file>`; `#/compare/{id}` and `#/cleanup/{id}` redirect to `?tab=`. Phone transcript moves from y = 1,353 to the first screen. | M · high | **approved 2026-10-27** | Owner: yes. Phone tab strip scrolls in one row (recommended). Future tabs appear only when their phase ships. **Modified: the KPI dashboard cards (Status · Throughput · Model memory · Audio processed) + runtime line stay at the top of the transcript page too, owner: do not remove them.** |
| 52d | **Simpler Transcribe (Option A)**: one filled `● Record ▾` · `Upload file` · `From a link`, one summary line, everything else behind `Options ⌄` (card top-right). Card 438 → 247 px (2560) and 933 → 373 px (390); 13 → 5 controls. Option B (mode seg + one button) not recommended. | M · high | **approved 2026-10-27** | Owner: yes (Option A). Record is the main button (recommended). KPI cards + runtime line stay on Transcribe (desktop); top-bar model pill + Unload unchanged on every page. |
| 52e | **Consistency**: e1 toolbar controls all 32 px (30/40/30 today) · e2 Clean up page failure uses the job card's strip · e3 one empty-state pattern (`.sempty`) · e4 one filled primary per view · e6 light `Others` speaker chip 4.48 → 4.86:1 (`--faint`); dark passes (≥ 5.58:1). | S · medium | **approved 2026-10-27** | Owner: yes (all of e1–e6). |
| 52f | **Phone 390**: f1 History 2-line rows (table is 740 px in a 356 px card today, Status/Open off-screen) · f2 KPI cards → one status line + `Details` · f3 30/26 px targets on the job page → 40 px. No page scrolls sideways today — keep. | S · high on phone | **approved 2026-10-27 (modified)** | Owner: yes to f1, f3, f4. **f2 rejected: the KPI dashboard cards are never removed or collapsed, on any page or width.** |

Not approved by this document. Answers recorded one change at a time. Recommended order: 52e → 52f → 52d → 52c → 52b → 52a.

Open questions: (1) retire the Search page and the 5th phone tab (#35a/#35e)? (2) 52d primary = Record or Upload? (3) P4 voice
fingerprints in Dictionary or a `People` tab? (4) 52c phone tab strip scrolls (drawn) or wraps? (5) phone line targets 40 or 44 px?

## #54 — LM Studio residency — **chosen 2026-10-28 (wording delegated by the owner)**

Design only, 2026-10-28: **copy and state, nothing else** — no `web/`, `app/`, `worker/` or `docs/` change, no new geometry, no
icon, no CSS class, no screenshots, nothing built. Spec `mockups/p54-lmstudio-residency.md` (state matrix, placement, handoff).
Extends the shipped **#37 / #44 / #47** Wording card; the built-in sentence is **not touched**. Behaviour, fixed by the owner:
LM Studio is loaded **only if it is not already loaded** when a clean-up starts, unloaded **when the whole run finishes** and
only **if we loaded it**; `ttl` stays on the chat requests purely as a safety net and is never shown; Whisper is released on the
worker **before** the LM Studio call and reloads on the next transcription. **The owner delegated the wording on 2026-10-28 —
these strings are chosen, not proposed, and need no answer.**

### Built copy (chosen under the owner's 2026-10-28 delegation)

1. **54a · LM Studio footer** — `Loaded for a clean-up and unloaded when the run ends — unless you loaded it yourself. Only the transcript lines go to that machine.`
2. **S1-old** (server older than 0.4.0) — `Only the transcript lines go to that machine.`
3. **54b · note** — `This LM Studio is older than 0.4.0, so the app can't load or unload the model through its API — clean-ups still work as before. Update LM Studio, or keep the model loaded yourself.` · title `LM Studio 0.4.0 or later is needed`
4. **54d-1 · Whisper sub-line** — `Whisper gives back 1.5 GB on the worker while the clean-up runs; the next transcription reloads it (about 4 s).`

**The built-in line is unchanged**, words and `5 minutes` included:
`Loaded when a clean-up starts and unloaded after 5 minutes idle. Nothing leaves this machine.`

| # | Change | Decision | Why / placement |
|---|---|---|---|
| 54a | **LM Studio footer**, source-aware, the built-in's clause order (when it loads → when it goes → what leaves): `Loaded for a clean-up and unloaded when the run ends — unless you loaded it yourself. Only the transcript lines go to that machine.` (131). No `5 minutes` — that window is the **built-in's** sentence and is not true here, and `ttl` is never presented as a timer. `that machine` = the Base URL box directly above; `over your network` rejected because the Base URL is often `host.docker.internal:1234`. When the server is older than 0.4.0 the footer becomes **S1-old** (45) and 54b carries the reason. | **chosen** | `footnote()` lmstudio branch, `.hint.top`, last block, unchanged position. ≈3 wrapped lines at 390 vs ≈2 today (estimate) — the extra words are the ownership caveat. |
| 54b | **LM Studio older than 0.4.0** (`/api/v1/*` answers 404), visible without opening anything, in a `.tmnote` right under the `kv` block: the string in the deck above, title `LM Studio 0.4.0 or later is needed`. State → consequence → both ways out, the order the shipped *"No cloud provider…"* note uses; "clean-ups still work as before" is the important half. The Whisper switch is hidden in this state (the load/unload dance does not run). | **chosen** | New `Note` after `</dl>`, same slot as the existing `No models found at …` note. |
| 54c | **Unreachable LM Studio (refused / timeout): reuse verbatim, add no sentence.** The card already says `● Not running` next to Base URL and `No text model found.` in the footer (the footnote is already suppressed with `!probeNow.running`), plus the existing `Nothing is running on this machine` note when both servers are down. A clean-up started while it is down fails with the backend's own message — the run's error, not the card's. | **chosen (reuse, no new string)** | No code beyond the 54a branch; the existing `footMessage`/`StatusLine` stay as they are. |
| 54d | **`Unload Whisper while cleaning up` under LM Studio.** Label **reuse verbatim** (one global setting, one switch). Sub-copy **chosen**: `Whisper gives back 1.5 GB on the worker while the clean-up runs; the next transcription reloads it (about 4 s).` — the shipped built-in sentence with **`on the worker`** inserted, so it says the memory is freed *during the run*, on the machine that holds it, and what the reload costs. Already-unloaded and no-figure states **reuse verbatim** (`Whisper is not loaded right now; it gives back up to 1.5 GB while the clean-up runs.`). Worker offline → switch **hidden**; LM Studio < 0.4.0 → switch **hidden**. Turning it off under LM Studio gets **no confirm dialog and no `"Not enough VRAM"` warning** — the card cannot predict a remote model's memory, and the Built-in panel keeps both. | **chosen** | New `.p44tick` + `.p44why` block after the 54b note; add an `on the worker` variant to `whisperLine()` rather than a second helper. |
| 54e | **From the last batch to the unload: silence.** Between the last batch and our unload the card shows nothing — no `Unloading…`, no toast; the run the owner watched finish is the event, and this is a settings card. After a successful unload the facts line loses `loaded` on the next read. If our unload **fails**, still nothing: `ttl` finishes it minutes later and the owner cannot act, so a failure line would be noise. A model the owner loaded stays loaded and nothing is said — that is the promised behaviour. | **chosen** | No copy, no spinner, no polling beyond the existing `onResidency` beat, which must re-probe the local source so the facts word cannot go stale. |
| 54f | **"Loaded by you" is folded into 54a**, not a row and not a per-row `loaded by you` in the Model facts: ownership is not reliably knowable across an app restart, so a row claim would sometimes be wrong; the caveat is true in every state and costs 33 characters instead of a line. | **chosen (folded)** | — |
| 54g | **Placement, all shipped slots:** footnote `hint.top` (54a) · `.tmnote` after `</dl>` (54b) · `.p44tick` + `.p44why` after the note (54d) · Model facts line unchanged. Touches `web/src/components/TextModel.tsx` only: the `footnote()` lmstudio branch, a `Note` for 54b, a tick block for LM Studio, and one `on the worker` variant of the Whisper line. **No built-in string or settings change** (the LM Studio card never prints an idle window). Tests: `textmodel.test.tsx:111` asserts the **old LM Studio** generic footnote and **must change**; `:472` and `textmodel-builtin.test.tsx:195` keep passing (built-in untouched); `textmodel-builtin.test.tsx:155`'s checkbox name is unchanged, so LM Studio must not add a second same-named checkbox in one render; `history-search.test.tsx` asserts another card and is untouched. | **chosen** | — |

**One implementation ambiguity, no copy question:** ownership across an app restart. The app remembers the instance id it
loaded; after a restart it cannot know that the loaded instance was ours, so it must **not** unload it (the safe direction) and
the `ttl` safety net frees it later. 54a's *"unless you loaded it yourself"* stays true either way.

## #55 — Whisper Dictate for macOS (+ Linux Settings 55c-gtk) — approved 2026-10-29

Design only, 2026-10-29. Spec `mockups/p55-mac-dictate.md`, sheet `mockups/p55-mac-dictate.html`, console
prototype `changes/55e-mac-dictation-card.js`, captures `review-out/p55-mac-dictate/` (script
`tools/p55-review.cjs`). Mirrors the approved Linux #42 / #42i / #45 / #48 C2 in macOS idiom; sample data labelled.

| # | Change | Effort | Decision | Owner's note |
|---|---|---|---|---|
| 55a | **Menu-bar extra**: six template icons (idle, recording, transcribing, translating, error, no app connection — the four Linux shapes + arrow and ⊘ badges); menu `Whisper Dictate · <state>` · `Start Dictation ⌃⌥D` · `Translate into English ⌃⌥T` · last transcript + `Copy Last Transcript` · `Shortcut Mode ›` · `Open Whisper ASR` · `Settings… ⌘,` · `Quit Whisper Dictate ⌘Q`; recording adds `Cancel esc`, offline shows `Can't reach the app` + `Try Again`. | M | **approved 2026-10-29: icon = direction 1 · Voice bars (mic rejected); menu approved** with the recommended choices: Translate is its own item with ⌃⌥T, a separate ⊘ icon for no app connection, Title Case | Owner: "I don't like the mic icon — design a new one, suggest a better icon". Five non-mic directions in `review-out/p55-mac-dictate/55a-icon-variants-{light,dark}.png`, sources `mockups/p55-icons/`; designer's pick: 1 · Voice bars (brand mark). **Owner, 29 Oct: approved, and apply the same icon to the Linux tray too** (laptop session: replace `dictate/linux/icons/whisper-dictate-*-symbolic.svg` with the bars set, see HANDOFF). |
| 55b | **Pill + bubble**: non-activating HUD panel, 300 × 56 / 56 × 56 as #45, bottom-centre above the Dock (B: under the caret, option); Linux copy with ⌘V; new `Translating…`, `Microphone is off`, and hover `×` / `esc` cancel during a take. | M | **approved 2026-10-29** | Owner: approved. Placement A (bottom-centre above the Dock, recommended). Cancel × on hover + esc while recording. The resting mic bubble uses the Voice bars icon (55a), not the mic. |
| 55c | **Settings window**: toolbar tabs General · Shortcuts · Language & Model · Recording · Paste; Linux fields and lists plus Launch at login, Microphone picker, Restore clipboard; password in the Keychain; changes apply at once (no Save). | M | **approved 2026-10-29: direction D1 (sidebar + status header)** — replaces the toolbar-tab proposal; password + settings in `~/.config/whisper-asr/dictate.conf` (0600), not the Keychain | Owner: "suggest a better design for it". Three directions in `review-out/p55-mac-dictate/55c-settings-variants-{light,dark}.png` (+ `55c-crop-*`), sheet `mockups/p55-settings-variants.html`: D1 sidebar + status header (designer's pick), D2 menu-bar popover + All Settings, D3 one page + Try it. Fixes in all: password 0600 in `~/.config/whisper-asr/dictate.conf` (not the Keychain), the same file/keys as Linux, Voice bars mark. |
| 55d | **First-run permissions**: one window, Microphone (required) · Accessibility (paste; else `Copied`) · Input Monitoring (`Not needed` for ⌃⌥D hold); why + live status (polled 1 s) + `Allow Microphone…` / `Open System Settings`; `Later` / `Done`. | S–M | **approved 2026-10-29** | Owner: approved. The window icon uses the Voice bars mark (55a), not the mic. |
| 55e | **Console Dictation card on macOS** (System → This machine): today renders nothing; the #42i card with ⌃⌥D / ⌃⌥T, Shortcut mode, Permissions (✓ / ! / –), Launch at login, uninstall keeping settings unless ticked; footer `Open Privacy & Security`. | M | **approved 2026-10-29** | Owner: approved (Mac rows: shortcuts + Change, shortcut mode, permissions, launch at login, uninstall). |
| 55c-gtk | **Linux GTK Settings, same three directions** (owner: "also create one for the GTK app"): L1 GtkStackSidebar + status header (pick, = D1), L2 tray quick panel + All Settings (needs our own SNI; popup is medium-reliability on Plasma Wayland; radio items in the tray menu as the fallback), L3 one page + Try it. Keeps every Linux-only field (portal grant + Revoke, When to paste, KDE-owned Meta+Ctrl+D / Meta+Alt+T), the shared `dictate.conf`, Voice bars. `review-out/p55-mac-dictate/55c-gtk-settings-variants-{light,dark}.png` (+ `55c-gtk-crop-*`). | M | **approved 2026-10-29** | **Owner, 29 Oct: approved — L1 revised with rounded grouped boxes** (`review-out/p55-mac-dictate/55c-gtk-l1-rounded-*.png`, CSS `mockups/p55-gtk-rounded.css`); on/off rows use `Gtk.Switch` like the Mac (recommended); Close/Apply; built by the laptop session. |

## Owner override, 2026-10-29 — System nav and scroll
- **#32a superseded (remembered tab):** clicking **System** in the sidebar or phone bar always opens **This machine**;
  the remembered `localStorage["system.tab"]` is no longer read or written. Explicit `?tab=` deep links and in-app
  "Open System → …" links still open their own tab. Owner: "clicking on System should always land me on This machine page".
- **Scroll to top:** every page selector (sidebar / phone nav links, the brand link, System tabs, transcript-hub tabs)
  jumps the page to the top, including a click on the tab that is already open. Owner: "clicking on each page selector
  should auto scroll to the top of the page".
- **Transcript-hub tabs (#52c), owner 2026-10-29 — option A:** a tab click on the transcript page jumps to the
  **very top, dashboard cards on top** like every other page selector (owner: "A, keep the dashboard on top").
  Option B (tab strip at the top) was considered and rejected.

## #56 — Home Assistant (Wyoming) — approved 2026-10-29

Design only, 2026-10-29: no `web/`, `app/`, `worker/`, `dictate/` or `docs/` change; nothing built or committed; captures are read-only.
Spec `mockups/p56-home-assistant.md`, sheet `mockups/p56-home-assistant.html`, prototype `changes/56-home-assistant.js`, captures
`review-out/p56-home-assistant/` (`tools/p56-review.cjs`). Card in a new System tab **Connections** (#52a). Engines per PARAKEET-PLAN §10:
Parakeet v2 · Whisper Turbo · Whisper Large-v3 · LFM3-Audio (English only on Parakeet and LFM3). All HA data **[sample]**
(HA 192.168.1.60, laptop 192.168.1.50 / gpu-laptop, migration range 10310–10319).

| # | Change | Effort | Decision | Owner's note |
|---|---|---|---|---|
| 56a | **Connections tab**: 7th System tab appended last, `#/system?tab=connections`, no count chip; phone strip 3 → 4 rows (Connections alone, full width). | S | **covered by 56m A (2026-10-29)** | Connections is the 5th of the 5 merged tabs; no count chip on it. |
| 56b | **Card empty / off + network access from the UI** (owner: "all settings from the UI"; no .env / docker compose anywhere): `Network access · Only this machine` + `Let Home Assistant reach this machine…` → inline panel `Which address should Home Assistant use?` (host-helper addresses; Docker/VPN greyed with a reason), ports `10310–10319` (+ `Proxy 10320` while 56n is on), one warning, `Apply — restarts the app (about 10 s)` / Cancel → #50i live steps (Saving settings · Restarting the app · Checking the ports, `Reconnecting…`) → `Home Assistant can reach 192.168.1.50:10310–10319` + `Change…` / `Turn off`; refused while a job runs (`Wait and apply automatically`). `No listeners yet` with presets `English · Parakeet v2 :10310` / `Arabic · Whisper Large-v3 :10312`. | M | **approved 2026-10-29** | Owner: approved the UI-only network access (56b card, 56b2 address panel, 56b3 live progress, 56b4 busy + wait-and-apply, 56b5 done + Turn off); no `.env` in the UI. |
| 56c | **Listeners table**: name · port · language · engine (+ fallback) · allowlist chips · **GPU sharing** (`Smart · may unload qwen3.8-4b`; Parakeet `No GPU needed · fallback: Smart`) · status pill · last request · on/off · `Test` `Edit` `Details`. | M | **approved 2026-10-29** | Owner: "approved for all". |
| 56d | **Add / edit form** (inline `.wform`): name, port in range (not 9000/9001/10200/10201, unique), language English/Arabic, fallback + worker, allowlist chips, Allow any, Dictionary (on), Keep in History (off), **Share the GPU with LM Studio** `Off · Smart (default) · Always swap` with one-line hints + optional `Models we may unload` chips (Parakeet: `No GPU needed — nothing to share`, the seg applies to its Turbo fallback); inline validation errors. | M | **approved 2026-10-29 (modified)** | Owner: approved, with edits: (1) "Models we may unload" becomes a **dropdown of LM Studio's models** (read from LM Studio, no typing ids), plus a **"Loaded in LM Studio now"** line listing the currently loaded models with **Unload** and **Force unload** buttons (Force = even while it is answering, with a confirm). (2) Parakeet v2 gets a **"Runs on: CPU / GPU"** choice (default from the laptop S0-L result); GPU means it uses VRAM and the GPU-sharing setting applies to Parakeet too. |
| 56e | **Engine picker + English-only guard**: four radio cards; Arabic disables Parakeet v2 and LFM3-Audio ("English only: pick Whisper for Arabic") and selects Large-v3. | S | **approved 2026-10-29 (modified)** | Owner: approved; the engine card for Parakeet v2 shows the chosen device ("laptop CPU" / "GPU") from the new Runs-on choice instead of a fixed "laptop CPU". **Edits drawn (56d3 Runs on CPU · GPU, 56d4 LM Studio dropdown + Loaded now + Force unload confirm) and approved by the owner 29 Oct.** |
| 56f | **Security warnings**: amber Network access row (LAN); red `Any address` chip + strip; red refused listener with `Add 192.168.1.60` / `Allow any address…`. | M | **approved 2026-10-29** | Owner: "approved for all". |
| 56g | **Test**: `.wtest` line under the row: passed (language, heard text, latency) or failed (reason). | S | **approved 2026-10-29** | Owner: "approved for all". |
| 56h | **Add it in Home Assistant**: Details → three steps with Host (the address chosen in Network access, filled automatically) / Port Copy buttons; "no auto-discovery" footnote. | S | **approved 2026-10-29** | Owner: "approved for all". |
| 56i | **Last requests**: time · from · length · engine · latency · result · **GPU** (`freed qwen3.8-4b · 3.4 GB · 0.6 s`, `kept: LM Studio was answering`) · heard; fallback / blocked / busy in words; memory only, last 20. | S | **approved 2026-10-29** | Owner: "approved for all". |
| 56j | **Error states**: engine missing, port in use, LM Studio down (fallback answers), worker busy, not enough VRAM; each a pill + one strip with the way out. | M | **approved 2026-10-29** | Owner: "approved for all". |
| 56k | **Mac host note** (kept under the Network access row): amber "This Mac can't see who is connecting… serve Home Assistant from the laptop"; allowlist chips marked "not checked on a Mac". | S | **approved 2026-10-29** | Owner: "approved for all". |
| 56l | **Phone layout**: rows become blocks below a 760 px card, 40 px targets, two-line requests, one-column form; no sideways scroll. | S | **approved 2026-10-29** | Owner: "approved for all". |
| 56m | **Fewer System tabs**. A (recommended, 5): `Machines & models` (This machine + Workers & models) · `Dictionary` · `Text & documents` (Wording + Documents) · `Storage & access` · `Connections`, phone 3 rows / 138 px (today 6 tabs = 3 rows; #56 alone = 4 rows / 182 px). B (4): A + `Access & connections` (Storage & access + Connections), 2 rows / 94 px. C (3): `Transcription` (+ Dictionary) · `Text & documents` · `Access & connections`, 2 rows / 94 px, undoes #51's tab. Group ids reuse `machine`/`text`/`storage`; `?tab=workers`/`docs` (and C `dictionary`, B/C `connections`) land on a section heading; plain `#/system` opens the first group at the top. `review-out/p56-home-assistant/56m-*`. | M | **approved 2026-10-29: option A** | Owner: "Do A". 5 tabs: Machines & models · Dictionary · Text & documents · Storage & access · Connections. Section headings inside merged tabs kept and the Workers count chip moves to Machines & models (recommended, as drawn). |
| 56n | **Conversation proxy (LM Studio)**: a small card under Home Assistant. On/off (off by default), port `10320` (refuses `1234`, the Wording base-URL port, 9000/9001/10200/10201 and listener ports: "That's LM Studio's own port — pick another one (e.g. 10320)."), same allowlist rules + warnings, API key shown once then masked + `Rotate key`, "Uses your LM Studio settings from System → Wording" + read-only base URL, Model `Use the model Home Assistant asks for` / `Always use:` + picker, one GPU line (follows Smart), passed-through list + "Download, delete and settings are never passed through.", switch `Let Home Assistant load and unload models` (off), HA copy block (URL + key), last turns; errors LM Studio down · model not found · 401 count. | M | **approved 2026-10-29** | Owner: "approved for all". |
| 56n3 | **Proxy card updated (LM Studio API review)**, on top of 56n: passed-through list names OpenAI 'Conversations' · OpenAI 'Responses' · Anthropic 'Messages' + model list, and "neither is LM Studio's own chat (`/api/v1/chat`)"; switch `Let Home Assistant use MCP servers` (off) + hint; read-only `Token: from System → Wording (set)` + "Home Assistant's key is never sent to LM Studio."; `MCP tool removed` tag in Last turns; "In Home Assistant choose: OpenAI Compatible 'Conversations' API"; 401 → red line + `Open Wording`. | S | **approved 2026-10-29** | Owner: "approved for the mockups". `/v1/completions` + read-only model info stay on the "Plus …" line (approved 56n routes). Build fixes: HA copy-block `Copy` overflows at 390 px; one radio group name per card. |
| 56n4 | **Wording: optional `LM Studio token`** (LM Studio source only, between Base URL and Model): masked field, Save / Clear, "Optional · only needed if LM Studio requires authentication."; 401 → red field + "LM Studio refused the token — check it in LM Studio → Developer → Server Settings."; one token shared by Wording, Clean up and the proxy (replaces a proxy-only token field). | S | **approved 2026-10-29** | Owner: "approved for the mockups". On a 401 the card's "Ready" badge also turns red (recommended; not answered separately). |

Recommended order: 56m (decides where 56a lands) → 56a → 56b → 56c → 56d → 56e → 56f → 56h → 56g → 56i → 56j → 56k → 56l → 56n.

## #57 — English fast engines (Parakeet v2 + LFM3-Audio) — approved 2026-10-29

Design only, 2026-10-29: nothing built, committed or written to the live app (captures abort every non-GET request). Spec
`mockups/p57-english-engines.md`, sheet `mockups/p57-english-engines.html`, prototype `changes/57-english-engines.js`, captures
`review-out/p57-english-engines/` (2560×1440 + 390×844, 2×, light + dark). Parakeet / LFM3 rows, states and model values are
**[sample]**; transcript lines masked; laptop rows drawn on the Mac page. Behaviour is fixed by `docs/plans/PARAKEET-PLAN.md` §10 and
`docs/plans/WYOMING-PLAN.md` §12; the HA engine picker is **56e** (approved) and is only referenced.

| # | Change | Effort | Decision | Owner's note |
|---|---|---|---|---|
| 57a | **Model rows**: `Parakeet v2` (`English only` chip, `2.5 GB` / laptop CPU `0.7 GB`, `fastest · English recordings`, `NVIDIA Parakeet TDT 0.6B v2 · CC-BY-4.0`, Download / Unload / Remove as the other rows) and `LFM3-Audio` (`English only` + `LM Studio` chips, `3.3 GB` at 20K, `fast · English · no timestamps`, not loaded / loaded in LM Studio + `Unload` (ours only, #54), no Download/Remove, shown only when LM Studio has it). Laptop: `Runs on [CPU · GPU]` sub-line with the VRAM consequence. | M | **approved 2026-10-29** | Owner: "approved" (as drawn). |
| 57b | **Job page fallback note**: one neutral strip under the header — `Asked for Parakeet v2 · Arabic detected · transcribed with Large-v3` / `Asked for LFM3-Audio · LM Studio wasn't running · transcribed with Large-v3`; the meta line keeps the model that ran. | S | **approved 2026-10-29** | Owner: "approved" (as drawn). |
| 57c | **Transcribe → Options picker + English guard**: Model select grouped `Any language` / `English only` (`Parakeet v2 (English only)`, `LFM3-Audio (English only)` (the 220 px select cuts longer labels)); note by language — Auto `English → Parakeet v2 · anything else → Large-v3. Change`, Arabic `Arabic uses Large-v3 — Parakeet v2 is English only.`, English none; summary line follows. | S | **approved 2026-10-29** | Owner: "approved" (as drawn). |
| 57d | **Default radios + fallback picker**: `Parakeet v2 (English)` in Final and Live; with Parakeet as Final, `Other languages use [Large-v3 ▾]` (`parakeet_fallback_model`); LFM3 not a default. | S | **approved 2026-10-29** | Owner: "approved" (as drawn). |
| 57e | **Compare B picker**: `Compare with [model ▾]` (installed models except A); Parakeet/LFM3 disabled on a non-English job (`English only — this recording is Arabic`), LFM3 always (`no timestamps — can't be lined up by time`); `Run <model>`. | M | **approved 2026-10-29** | Owner: "approved" (as drawn). |
| 57f | **Live**: segment gains `Parakeet v2`; disabled unless the language is English (`Parakeet v2: set the language to English to use it live`); leaving English puts Live on Turbo. LFM3 not offered live. | S | **approved 2026-10-29** | Owner: "approved" (as drawn). |
| 57g | **Dictionary note**: card footer `Whisper models use these words, and LFM3-Audio gets them as spelling hints. Parakeet v2 can't take a word list.`; Parakeet job `Dictionary not used — Parakeet v2 can't take a word list.`; Options names field read-only with the reason. | S | **approved 2026-10-29** | Owner: "approved" (as drawn). |
| 57h | **Error / empty states**: add-on missing (`make setup-parakeet` + Copy command), not on the worker (`update the worker`), not enough VRAM on GPU (`Run it on the CPU`), LM Studio not running, LFM3 not loaded (`Load`), LFM3 absent (row hidden), picker options greyed with the reason. | S | **approved 2026-10-29** | Owner: "approved" (as drawn). |
| 57i | **History**: Model column shows `Parakeet v2`, `LFM3-Audio`, `Large-v3` + `fallback from Parakeet v2`; filter adds both + `Fell back to Whisper`. | S | **approved 2026-10-29** | Owner: "approved" (as drawn). |
| 57j | **Phone 390**: rows reflow (chips wrap under the id), `Runs on` on its own line, notes inside the Options sheet, menus kept inside the viewport; `scrollWidth = 390` in every state. | S | **approved 2026-10-29** | Owner: "approved" (as drawn). |
| 57k | **API page** (text only): model ids table gains `parakeet-tdt-0.6b-v2 · English only · no prompt`. | S | **approved 2026-10-29** | Owner: "approved" (as drawn). |

Recommended order: 57a → 57c → 57b → 57d → 57g → 57h → 57f → 57e → 57i → 57j → 57k.


**Owner, 29 Oct — #57 approved as drawn.** Open questions settled with the drawn option: (1) "Runs on CPU / GPU" is one
choice on the model row, which a Home Assistant listener may override (56d3); (2) the LFM3 licence line uses the exact
licence name from Liquid AI's model card — verified at build time, never a placeholder; (3) LFM3 size shown as memory at
20K context (3.3 GB, owner figure, re-measured in L1b); (4) LFM3 placement as drawn; (5) Parakeet may be the default Live
model, non-English falls back to Turbo; (6) note strips keep the icon.

**Owner, 29 Oct — Retry after a failed take (Mac Whisper Dictate, 55b):** option **B**. Retry re-sends the kept audio
(or re-translates / re-pastes the kept text) using the **current** APP_URL and PASSWORD from dictate.conf, so "fix the
password in Settings → Retry" works without re-recording; the take's language, mode and translate target stay frozen.

## #58 — Dictation clean-up + GPU sharing control — approved 2026-10-29

Design only, 2026-10-29: nothing built or committed; captures are read-only (non-GET aborted). Spec
`mockups/p58-dictation-cleanup.md`, sheet `mockups/p58-dictation-cleanup.html`, icons `mockups/p58-icons/`, prototypes
`changes/58e-gpu-sharing.js` + `changes/58f-dictation-cleanup-line.js`, captures `review-out/p58-dictation-cleanup/`
(`tools/p58-review.cjs`). Behaviour, keys and defaults follow `docs/plans/GPU-SHARING-PLAN.md` §3–§4 (CLEANUP default off,
CLEANUP_STYLE light, CLEANUP_TIMEOUT_SEC 15). Sizes, memory, swaps, transcripts and laptop rows are **[sample]**.

| # | Change | Effort | Decision | Owner's note |
|---|---|---|---|---|
| 58a | **Mac Settings D1 "Clean up" page**: Clean up Off · On · Only the translate key; Style Light · Standard · Formal (hint + example); `Paste the text as spoken after [15] s`; read-only text model + `Open Wording ↗`; GPU sharing Off · Smart · Always swap ("same setting as System → Wording"); Dictionary note; header chip `Clean up · Light`; no-model and cloud-refused states. | M | **approved 2026-10-29** | Owner: approved the mockups and "all recommended" for the open questions. |
| 58b | **Mac pill clean-up states**: `Cleaning up…` + `As spoken`; `Done · cleaned up`; `Pasted as spoken — <reason>` + `Retry` (copies); `Cleaned text copied`; no text model + `Set Up`; dictionary echo `Didn't paste`; optional GPU sub-line; menu-bar `cleaning` icon (transcribing tile + sparkle). | M | **approved 2026-10-29** | Owner: approved the mockups and "all recommended" for the open questions. |
| 58c | **GTK Settings L1 rounded — the same Clean up page** (Breeze light/dark). | M | **approved 2026-10-29** | Owner: approved the mockups and "all recommended" for the open questions. |
| 58d | **GTK pill — the same nine states** + tray `whisper-dictate-cleaning-symbolic.svg`. | S | **approved 2026-10-29** | Owner: approved the mockups and "all recommended" for the open questions. |
| 58e | **Console Wording card: GPU sharing** Off · Smart · Always swap replaces `Unload Whisper while cleaning up` (migrated value shown), domain line, `Models we may unload` (empty = only ours), `Loaded in LM Studio now` + Unload / Force unload (56d4), Recent GPU swaps, 8 GB 2B-model tip. | M | **approved 2026-10-29** | Owner: approved the mockups and "all recommended" for the open questions. |
| 58f | **Console Dictation card: `Clean up` row** (On · Light / Off / No text model / Cloud not used), read-only. | S | **approved 2026-10-29** | Owner: approved the mockups and "all recommended" for the open questions. |

Recommended order: 58e → 58a → 58b → 58c → 58d → 58f.


**Owner, 29 Oct — #58 open questions: all recommended.** (1) Clean-up fails/times out → paste as spoken, pill "Pasted as spoken —
<reason>", Retry copies the cleaned text; (2) GPU sharing editable in the dictation Settings too ("same setting as System → Wording");
(3) defaults CLEANUP off, Light, 15 s; (4) label "Only the translate key"; (5) new sparkle-badge icon while cleaning up;
(6) console label "GPU sharing"; (7) an empty "Models we may unload" list = only models this app loaded (56d hint reworded).

**Owner, 29 Oct — clean-up length guard:** option A — the "clean-up much shorter than the input" guard applies only to dictations of
**8 words or more**, so short filler-heavy takes ("Um, uh, yes." → "Yes.") clean normally.

**Owner, 29 Oct — shortcuts.json writer:** option A — the Mac app itself may write `~/.local/state/whisper-asr/shortcuts.json`
(Settings shortcut recorders and the menu's Shortcut Mode), same shape (`hold_available`, 0600, atomic), applied at once;
a chord held by another app is rolled back. The G2-S1 installer must accept the app as a writer (merge, don't clobber).

**Owner, 29 Oct — Retry after a wrong password / wrong address (QA B2): both.** (A) After Settings saves a changed
APP_URL or PASSWORD while the last take failed with its audio kept, the pill reappears: "Settings changed — Retry the
last take?" with **Retry** (option B semantics: current URL/password, take's language/mode/target frozen). (B) The
menu-bar menu shows **"Retry Last Take"** while a failed take with kept audio exists (gone once retried, cancelled or
replaced by a new take).

**Owner, 29 Oct — conversation proxy (`MP`, :10320) supports both HA Local LLMs OpenAI backends.** 'Conversations'
(`/v1/chat/completions`, measured in L3) **and** 'Responses' (`/v1/responses`, incl. streaming, tool calls and
`previous_response_id`), "just to be on the safe side". Recommended HA setting stays 'Conversations'. Both are
must-pass tests in `MP` (fake LM Studio) and L7 (laptop's LM Studio).

**Owner, 29 Oct — proxy after the LM Studio API review: yes to all three.** (1) Support HA's **Anthropic 'Messages'**
backend too (`/v1/messages`). (2) **Strip outside MCP tools** (`type: "mcp"` on `/v1/responses`) by default; a switch
"Let Home Assistant use MCP servers" (off) allows them. (3) **Block `POST /api/v1/chat`**. Plus the proxy holds its own
optional LM Studio token; HA's key never goes upstream. The proxy card (56n) gains the MCP switch and an optional
"LM Studio token" field — mockup update needed before `MU56` builds it.

**Owner, 29 Oct — Tailscale in the 56b address list: no.** Tailscale was only used for the Mac peer-IP test from the office; at home HA and the machines share one subnet. VPN addresses stay greyed in 56b as approved.

**Owner, 29 Oct — translate uses Large-v3 (A).** Whisper large-v3-turbo was trained on transcription only, so the translate task with Turbo returned the original-language text (seen on Mac and Linux). The server now runs every Whisper translate (`/v1/audio/translations`, task=translate, the dictation translate key into English) on **Large-v3** when the chosen/final model is Turbo, with a note on the result; other targets keep transcribe → text model. Rejected: B (Turbo + LM Studio translation).

**Owner, 29 Oct — LFM3-Audio: revisit on llama.cpp (L1c spike).** Use the model already in the laptop's LM Studio folder, full precision only (no Q4); if that file can't load on llama.cpp, download the new official full-precision (F16/BF16) GGUF + mmproj instead. Goal: decide whether to use it as a Wyoming engine, a local voice assistant (speech → HA action) or local TTS for HA. Supersedes "LFM3 note only" for this spike.

**Owner, 29 Oct — translate into English: text model first, Large-v3 as backup** (owner tested Whisper translation: "not accurate"). `/v1/audio/translations` (the dictation translate key, Mac and Linux, unchanged clients): Whisper transcribes in the spoken language (final model; Turbo is fine for transcription) → if the detected language is English, return it as is → else the System → Wording text model translates to English (same path as other targets, GPU sharing as for clean-up) → if the text model is off, unreachable, refused or slow (timeout), Whisper **Large-v3** translates the audio (the earlier fix, now the backup); never paste the wrong language. The result notes which path served it.

**Owner, 29 Oct — #59 single-key dictation shortcut: go with the recommendation.** Single-key choices: **Right ⌘ (recommended)**, **Fn / 🌐** (needs "Press 🌐 key to: Do Nothing"; the app says so), **Right ⌥**. Held alone = Hold to talk; tapped alone = Press to start and stop; inside a combo it never triggers. Mockup (#59) in progress; build after approval. Linux: the laptop builds the same feature (L12) with lone Right Ctrl/Alt/Super and Fn only if the kernel sees it; step 1 (key probe) starts now.

**Owner, 29 Oct — dictation translate follows D3: never a cloud text model.** If System → Wording is set to a cloud source, the dictation translate key (`/v1/audio/translations`) skips the text model and uses Whisper Large-v3 locally. `/v1/text/translate` (other targets, console) keeps its current behaviour.

**Owner, 29 Oct — follow-up stage after L1c: the CUDA worker's built-in text model moves to the official llama.cpp server binary** (pinned build ≥ b11960) — **approach B: copied into the worker image and run as a worker-supervised child process** (laptop's recommendation, accepted), not a separate container — instead of the vendored, compiled-in llama.cpp, so new families (LFM3, LFM3-Audio, newer Qwen/Gemma) load and the worker image shrinks. Same console/API contract; the worker keeps load/unload control so Whisper and the text model never contend for the 8 GB. Mac writes the worker changes + fake tests; laptop builds/verifies on the GPU.

## #59 — Single-key dictation shortcut (Mac Whisper Dictate) — proposed 2026-10-29

Design only, 2026-10-29: nothing built, committed or launched (no TCC prompt). Owner: "why can't I set one key … like Fn … or like
the other command button". Spec `mockups/p59-single-key.md`, mockup `mockups/p59-single-key.html`, captures
`review-out/p59-single-key/` (`tools/p59-review.cjs`): CURRENT = real built Settings render (`review-out/p58-built`), NEW = mockup,
840×620 default and 840×480 minimum, 2×, light + dark; overflow check clean. Data **[sample]**.

| # | Change | Effort | Decision | Owner's note |
|---|---|---|---|---|
| 59a | **Pick a single key in the Dictate row.** A (recommended): ▾ button next to the field → `Record a Shortcut…` · `Single key`: `Right Command ⌘` · `Fn / Globe 🌐` · `Right Option ⌥` · `Use Default ⌃⌥D`; field reads `Right ⌘`. B: the recorder also accepts a lone tap (left ⌘ alone refused). Works in both Shortcut modes (Hold: key down alone → up stops; Press: tap / tap); any other key while it is down = no take. `59a-default-*`, `59a-min-*`, `59a-variants-*`. | M | **approved 2026-10-29** | Owner: "approved" — variant **A** (▾ menu); Input Monitoring for a single key accepted. |
| 59b | **Hints**: Dictate `Counts only on its own — Right ⌘ + C still copies.`; mode `Hold Right ⌘ and speak — let go to stop.` / `Tap Right ⌘ to start, tap again to stop.`; footer `Single key: pressed with another key it never starts a take.` `59b-hold-*`. | S | **approved 2026-10-29** | Owner: "yes". |
| 59c | **Fn caveat**: if macOS "Press 🌐 key to" ≠ Do Nothing, amber row `macOS opens Emoji & Symbols on 🌐` + `Open Keyboard Settings`, header chip amber; when Do Nothing, one green-tick line. `59c-fn-*`. | S | **approved 2026-10-29** | Owner: "approve for the design" (whole #59). |
| 59d | **Input Monitoring for a single key** (a lone modifier needs a listen-only event tap; chords stay permission-free): amber row `Input Monitoring is off` + `Allow Input Monitoring…`, header chip `⚠ Right ⌘ · needs Input Monitoring`, Permissions row `Not needed` → `Not allowed` / `Allowed`. `59d-*`. | M | **approved 2026-10-29** | Owner: "approved". |
| 59e | **Translate**: keeps ⌃⌥T or takes a different single key; its menu greys the Dictate key (`Dictate · ⌘`); same key → red `Right ⌘ is already the Dictate key — pick another.`, ⌃⌥T kept. `59e-*`. | S | **approved 2026-10-29** | Owner: "approve for the design" (whole #59). |
| 59f | **Header chip + menu**: chip `Right ⌘ · Hold to talk`; menu `Start Dictation   Right ⌘` (text in the key column), `Shortcut Mode   Hold to Talk ›`, submenu footer `Dictation key: Right ⌘`. `59f-menu-*`. | S | **approved 2026-10-29** | Owner: "approve for the design" (whole #59). |

Recommended order: 59a → 59d → 59b → 59c → 59e → 59f. Linux parity (Right Meta / Right Alt via the evdev listener in both modes; Fn is Mac-only) is a separate follow-up, not part of #59.

**Owner, 29 Oct — #60 TTS: add text-to-speech, Paradee for English.** Use **Paradee** (sahilmahendrakar/Paradee-8M, v1.2, Apache-2.0, ~8.5 MB **ONNX int8** — there is no GGUF; ONNX runs on CPU via onnxruntime, no VRAM) as the English voice. The app downloads the official ONNX file at a pinned revision, verifies its hash and shows it as present in System → Workers & models. Serve it to Home Assistant as a **Wyoming TTS listener** (same Connections card as the STT listeners) and as an API route. Arabic voice: decided after L1c (LFM3-Audio TTS samples) — Piper Arabic as the fallback option. Design (console rows, model row, voice picker) before build.

**Owner, 29 Oct — #60: Paradee runs in our system on the CPU (no GPU) and becomes HA's English voice; the Pi copy will be retired later.** The app's Wyoming TTS listener is the long-term English TTS for Home Assistant (Pi 5 host); the console/API also use it. The Arabic voice (after L1c) may use the GPU.

**Owner, 30 Oct — every model the system uses must be downloadable by the system itself; never rely on a file that happens to exist.** Using LM Studio's LFM3 file is only for the L1c spike. When LFM3-Audio (or any model) becomes a product feature — a Wyoming engine, TTS voice, L13 worker text model, Paradee — a new or rebuilt Linux/Mac worker or host must be able to fetch it from System → Workers & models: official source, pinned revision, hash check, progress, "present" state, remove. Reusing an existing local copy (e.g. LM Studio's) is an optional shortcut, never a requirement.

**Owner, 30 Oct — standing rule: feature parity between the Mac app (Swift) and the Linux app (GTK).** Everything added to one dictation app is added to the other (clean-up, Retry, guards, single key, model picker, Settings behaviour, pill/menu states …), except what a platform can't do (e.g. Fn on most PC laptops). Tracked in `docs/plans/DICTATION-PARITY.md`; shared logic tested through `dictate/testdata/` vectors; GTK UI changes get their own mockups (designed on the Mac, owner-approved) before the laptop builds them.

**Owner, 30 Oct — #60 TTS reuses the #56 Home Assistant settings:** one Connections card, the same Network access switch/address,
the same port range (10310–10319), the same allowlist, the same HA copy block and Last requests. The TTS listener is another row type
in that card; no separate TTS page and no second network/allowlist section.

## #60 — Text-to-speech (Paradee) — proposed 2026-10-30

Design only: nothing built or committed; captures are read-only (non-GET aborted, provider routes stubbed). Spec `mockups/p60-tts.md`,
sheet `mockups/p60-tts.html`, prototype `changes/60-tts.js`, captures `review-out/p60-tts/` (`tools/p60-review.cjs`; every side has the
approved #56 card + 56m A tabs or the #57 rows injected first). Paradee facts from its model card + the owner's wyoming-paradee notes
(8.45 MB, Apache-2.0, 24 kHz, four voices with UTMOS, ~14× realtime on a Pi 5); addresses, requests, timings and the revision hash **[sample]**.

| # | Change | Effort | Decision | Owner's note |
|---|---|---|---|---|
| 60a | **TTS listener in the #56 card**: row `Speak EN` + tag `Text-to-speech` · `:10314` · English · `Paradee` / `voice: Heart · CPU` · `No GPU needed` / `CPU only`, same columns, Test/Edit/Details; card note "speech-to-text and text-to-speech for Assist"; third preset `Speak · English · Paradee (Heart) :10314`; Add form `Kind: Speech-to-text \| Text-to-speech` → engine read-only, Arabic disabled "Arabic voice: not chosen yet.", no GPU/Dictionary/History, lock line "never saved or logged"; HA steps → "Text-to-speech: Speak EN · Voice: Heart". `60a-*`, `60a2-*`, `60a3-*`, `60a4-*`. | M | proposed | |
| 60b | **Workers & models · Voices group** under the Final/Live defaults: `paradee-8m-v1.2` · Paradee · English only · 8.45 MB · `CPU · ~14× realtime (Pi 5) · no GPU memory` · `Paradee-8M v1.2 · Apache-2.0 · rev <pinned>` · installed + `used by Speak EN` + Remove; voices line; states not downloaded (`Download · 8.45 MB`) / downloading / hash mismatch (deleted, `Retry download`); dashed `Arabic voice · Not chosen yet · Decided after the laptop test: LFM3-Audio or Piper Arabic`. `60b-*`, `60b2-*`, `60b3-*`. | S | proposed | |
| 60c | **Voice picker + Play sample**: A (recommended) four cards — name, `American English · female`, faint `af_heart · UTMOS 4.40`, ▶ Play each (Stop + progress while playing), default Heart; B select + one `Play sample`. Fixed sentence "Hello, I'm your Home Assistant voice. The kitchen light is on." Row Test → `Test passed · spoke the sample with Heart · 3.4 s of audio, generated in 210 ms · Play`. `60c-*`, `60c2-*`, `60c3-*` (A vs B), `60c4-*`. | S | proposed | |
| 60d | **Last requests for TTS** (same Details panel, last 20, memory only): Time · From · Characters · Voice (+ "asked by Home Assistant") · Audio · Generation · Result (`Spoken`, `in 9 parts`, `Blocked · not in allowlist`); never the text; phone shows units after the numbers. `60d-*`. | S | proposed | |

Recommended order: 60b → 60a → 60c → 60d.

**Owner, 30 Oct — Linux parity: yes to both.** (1) Linux refuses the same risky shortcuts as the Mac — Shift+letter/digit/Space/Tab, Ctrl+V, Shift+Insert (its own paste chords) and Super/Ctrl + common editing letters — so a dictation key never clashes with typing or paste; shared refusal vectors in `dictate/testdata/chords.json`, same messages where possible. (2) Linux restores the previous clipboard after pasting, like the Mac (only if nothing else changed the clipboard meanwhile).

**Owner, 30 Oct — #60 approved; open questions answered with the recommendations** (owner may change any): voice picker **option A** (four voice cards, each with Play); listener **Speak EN** on **:10314**; voice shown as short name + accent · gender, ID as a faint hint; removing Paradee while a listener uses it **asks first** ("This will stop Speak EN"); sample sentence "Hello, I'm your Home Assistant voice. The kitchen light is on."; the HA copy block mentions replacing the Pi's Paradee entry. Follow-up: the #57 `lfm3-audio-2b` row ("Managed by LM Studio — listed because LM Studio has it") must change to a system-downloadable model row (owner rule, 30 Oct: every model is downloadable by the system).

## #61 — Choose the text model in Settings → Clean up (Mac + GTK) — proposed 2026-10-30

Owner, 30 Oct: "is it possible to choose the model from here right away". Design only: nothing built or committed. Spec
`mockups/p61-textmodel-picker.md`, sheets `mockups/p61-textmodel-picker.html` (Mac) + `mockups/p61-textmodel-picker-gtk.html`
(GTK, #58c L1-rounded skin), captures `review-out/p61-textmodel-picker/` (`tools/p61-review.cjs`, file:// only). CURRENT Mac =
built render `review-out/p58-built/58a-full-cleanup-*`; CURRENT GTK = approved 58c mockup (not built yet). Model names, sizes
and timings **[sample]**.

| # | Change | Effort | Decision | Owner's note |
|---|---|---|---|---|
| 61a | **Mac Text model row → pop-up**: hint `App-wide: console clean-up and translate use it too.`; pop-up lists LM Studio (`● loaded · size · context`), Ollama (only when running), Built-in (`downloaded` / disabled `not downloaded`), Cloud disabled `not used for dictation` (D3), `Refresh List`, `More Options in Wording…`; one status line + `Open Wording ↗`; saves at once via `PUT /api/textmodel` (same as the console); states loading, LM Studio not running, saving, saved, not loaded, being loaded, refused (401 / no answer / 409 busy), cloud, no model, offline, long id. `61a-mac-{620,480}-{ready,menu}-*`, `61a-mac-states-{1,2}-*`. | M | proposed | |
| 61b | **GTK parity** (L1 rounded, Breeze): `Gtk.ComboBox` with the same sections, words and states + `Gtk.LinkButton`; applies on Apply (`PEND` state: `Changes when you press Apply`). `61b-gtk-{620,480}-{ready,menu}-*`, `61b-gtk-states-*`. | M | proposed | |
| 61c | **Backend**: forward LM Studio's `size_bytes` in `GET /api/textmodel/models` so the menu can show sizes (today: id, context, loaded only). | S | proposed | |

Recommended order: 61c → 61a → 61b.

**Owner, 30 Oct — #61 approved with the recommendations:** menu grouped by source (A); picking a local model while Wording is on Cloud switches the app off Cloud straight away (the hint says app-wide); GTK saves on Apply; model sizes shown (61c backend). Build order: 61c + 61a after the #59 Mac round; 61b with the laptop's GTK work (L10).

## #62 — Linux GTK dictation parity screens — proposed 2026-10-30

Design only: nothing built or committed. Spec `mockups/p62-gtk-parity.md`, mockup `mockups/p62-gtk-parity.html`, captures
`review-out/p62-gtk-parity/` (`tools/p62-review.cjs`; overflow check clean). CURRENT = the built `dictate/linux/whisper-dictate`
redrawn from code (no screenshot of the built GTK app exists on the Mac); both sides carry the approved 58c Clean up entry.
GTK window default 692 × 768, Breeze light + dark, 2×. Data **[sample]**.

| # | Change | Effort | Decision | Owner's note |
|---|---|---|---|---|
| 62a | **Tray menu parity** (Mac order, Title Case): header `Whisper Dictate · <state>` or offline `Can't reach the app` / `<host> — is Whisper ASR running?` / `Try Again`; `Start Dictation` (`Stop and Transcribe` while listening), `Cancel  Esc` (listening), `Paste as Spoken` (cleaning up), `Translate into <target>` as an action (replaces today's check item); `Last transcript` + quote + `Retry Last Take` (failed take kept) + `Copy Last Transcript`; `Shortcut Mode ▸` radio Press / Hold (+ `Dictation key: Right Ctrl`), synced with Settings; `Open Whisper ASR`; `Settings…`; `Quit Whisper Dictate`. Key column via dbusmenu `shortcut` if Plasma draws it, else `Cancel (Esc)` and no chords. `62a-tray-*`, `62a-states-*`. | M | proposed | |
| 62b | **Pill**: B2 `Settings changed` / `Retry the last take?` + Retry + × after Apply changes URL/password while a failed take is kept; hover during a take swaps the level bars for a × (`Cancel · Esc`). `62b-pill-*`. | S | proposed | |
| 62c | **Shortcuts single key**: ▾ next to each chord → `Change Key Combination…` · Single key `Right Ctrl` / `Right Alt` / `Right Super` / `Fn` (only if the L12 probe saw it) · `Use Default`; #59 hints; needs the input group in both modes (amber row + `Grant Keyboard Access…`, chord keeps working until sign-out); Right Super launcher caveat; Translate greys the Dictate key; **refused chords** with the Mac's wording (`Shift+D is how you type — add Ctrl, Alt or Super.`, `Ctrl+V is how Whisper Dictate pastes — pick another.`, `Ctrl+C is a standard shortcut — add Alt.`) + `<old> is kept.` `62c-single-key-*`, `62c-access-*`, `62c-caveats-*`, `62c-refusals-*`. | M | proposed | |
| 62d | **Recording → Microphone** picker (System default (name) first, PipeWire sources, profile suffix dropped), missing-mic hint + pill `Using …` for 4 s. `62d-microphone-*`. | S | proposed | |
| 62e | **Connection → Startup → Launch at login** `Gtk.Switch` via the installer's `set_autostart`; greyed when not installed from the console. `62e-launch-*`. | S | proposed | |
| 62f | **Paste → Restore clipboard** `Gtk.Switch`, `Puts back what you had copied, 0.4 s after pasting.` (owner, 30 Oct: Linux restores the clipboard). `62f-clipboard-*`. | S | proposed | |

Recommended order: 62f → 62e → 62d → 62b → 62a → 62c (small switches first; 62c waits for the L12 key probe).

**Owner, 30 Oct — #62 approved with the recommendations:** Linux default single key **Right Ctrl** (Right Alt = AltGr on many layouts; Right Super opens Plasma's launcher); add **Right Ctrl / Right ⌃ to the shared single-key list for the Mac too**; **Fn on Linux only if the laptop's L12 probe sees it** (otherwise refused gracefully); keep Esc while listening (caveat: it also reaches the focused app); no middle-click-to-dictate; Launch at login in a Startup group on the Connection page; new ▾ buttons 32 px; the laptop captures real CURRENT GTK screenshots before building; 61b is built as a MenuButton + Popover (combo popups close on first click on the owner's Plasma).

**Owner, 30 Oct — Arabic TTS = LFM3-Audio (L1c samples approved); built together with Paradee in the same TTS stage (MT).** LFM3-Audio-2B **Q8_0** + F16 mmproj (the system downloads the official pinned files itself; LM Studio's copy only an optional shortcut), served by the CUDA worker via the official llama.cpp binary (L13 approach B, now required). A second TTS listener **"Speak AR"** exposes **all LFM3 voices to Home Assistant** like Paradee's (Arabic — female, Arabic — male; languages ["ar"]) so the owner picks the voice in HA's pipeline. #60b's "Arabic voice · Not chosen yet" slot becomes the LFM3 voice row (GPU, ~3.2 GB VRAM, GPU sharing applies).

**Owner, 30 Oct — #59: Right ⌘ = Hold to talk; mic starts after 0.25 s held alone** (option A — Right ⌘ shortcuts never open the mic or switch AirPods; chords stay instant). Picking a single key while in Press mode switches to Hold to talk (the user can change it back). **Translate (text model first) owner-verified on the Mac.**

**#62 OFF-track deviation — owner OK, 2 Nov:** the GTK switch OFF track uses a solid `#6e7681` (light) instead of the mockup's 22 % wash, which measured 1.6–1.9:1 against the card (below the 3:1 control minimum). Owner: "Yes". The design file `mockups/p55-gtk-rounded.css` now carries the #62 block and is the source of truth for `SETTINGS_CSS`.

## #63 — Explain "Share memory with" in GPU sharing — proposed 2026-10-30

Design only: nothing is built or committed. The spec is `mockups/p63-gpu-help.md`, the states sheet is `mockups/p63-gpu-help.html`, and the
live injection is `changes/63-gpu-help.js`. Captures are in `review-out/p63-gpu-help/` (`tools/p63-review.cjs`: read-only, non-GET
aborted, provider routes stubbed, "Change" pressed). CURRENT is the real app on the owner's Mac (Automatic, This Mac, same machine). The
sheet's other workers are **[sample]**. Owner, 30 Oct: "Can you add information in the UI for this so I can understand?"

| # | Change | Effort | Decision | Owner's note |
|---|---|---|---|---|
| 63a | **Hint + ⓘ under `Share memory with`**: `The worker on the same machine as LM Studio. Its Whisper is unloaded for a moment so the text model fits.` The ⓘ opens an inline `How this works` panel: why, a Same machine / Another machine example, and what Automatic and None do. `63a-zoom-*`, `63a-open-zoom-*`. | S | **approved 2026-10-30** | Owner: "yes" (all three). |
| 63b | **Short option labels + detected line**: `Automatic (detect same machine)` · `<worker> (same machine)` · `None (never unload Whisper)`. Under the select: `Detected: This Mac — same machine as LM Studio.` (or another machine / You chose / never). Fits at 2560 and 390, where today's Automatic label is cut off. `63b-zoom-*`. | S | **approved 2026-10-30** | Owner: "yes" (all three). |
| 63c | *(optional)* Intro under the GPU sharing heading: `When a clean-up needs LM Studio, the app can unload Whisper for a moment to make room on the graphics card.` Hint under `Models we may unload`: `Other LM Studio models the app may also unload to make room. Never one that is answering.` Off/Smart/Always swap, `Loaded in LM Studio now` and the footer stay as they are. `63c-zoom-*`. | S | **approved 2026-10-30** | Owner: "yes" (all three). |

Recommended order: 63b → 63a → 63c. All three together: `63-all-zoom-*`, `63-all-page-*`, `63-states-*`.

## #64 — Proxy card vs the built API · Parakeet in Home Assistant · Unload when idle — proposed 2026-10-30

Design only: nothing is built or committed. The spec is `mockups/p58-proxy-parakeet-ha.md` (#58 is already taken, so the ids are #64), and the
sheet is `mockups/p58-proxy-parakeet-ha.html`. The prototype is `changes/64-proxy-parakeet-idle.js`. Captures are in
`review-out/p58-proxy-parakeet-ha/` (`tools/p58pp-review.cjs`: read-only, non-GET aborted, provider routes stubbed). :9000 has no
Connections tab yet:

- A is drawn on top of the approved 56n/56n3 renderer.
- B is drawn on top of the built MU56 form, redrawn.
- C is drawn on the real Worker card.

Data **[sample]** (HA 192.168.1.60, laptop 192.168.1.50).

| # | Change | Effort | Decision | Owner's note |
|---|---|---|---|---|
| 64a | **Proxy port fixed** (`LM_PROXY_PORT`, not in PATCH): `10320 · fixed`, no Edit / inline port validation. `64a-zoom-*` | S | **approved 2026-10-30** | Owner: "yes" — port stays fixed (Q1). |
| 64b | **Not-listening strip per reason** with a way out: port_in_use / bind_failed `Try again`, port_is_lmstudio `Open Wording`, port_reserved `Change…`, needs_allowlist (56f strip), no_key `Create key`. `64b-*`, `64b2-*` | M | **approved 2026-10-30** | Owner: "yes". |
| 64c | **Key**: created on the first switch-on and shown once, `lmp_…` (not `wsk_`), masked `lmp_••••3f9a · created …`; `Rotate key` confirms ("old key stops at once"). `64c-*`, `64c2-*` | S | **approved 2026-10-30** | Owner: "yes". |
| 64d | **Test** in the header + result line (passed / not answering / token refused / token needed / Always-use model missing / not listening). It replaces 56n2's LM Studio-down and model-not-found strips. `64d-*`, `64d2-*` | M | **approved 2026-10-30** | Owner: "yes". |
| 64e | **Recent requests** replace Last turns: Time · From · Request · Model (+always use) · First word · Total · Result in words (+MCP tag); no Heard and no GPU column (the API keeps neither). `64e-*` | S | **approved 2026-10-30** | Owner: "yes" — no request text kept (Q2 answered: no). |
| 64f | **Refused callers as counts** (401 / not allowed / busy, since the app started); no "last from …". `64f-*` | S | **approved 2026-10-30** | Owner: "yes". |
| 64g | **New warnings**: Wording on another source, credentials in the Base URL, token saved for another address, Network access off. `64g-*`, `64h2-*` | S | **approved 2026-10-30** | Owner: "yes". |
| 64h | **Field fixes**: LM Studio shown as host:port, Always-use list from LM Studio, `Pick the model to always use.` (422), HA URL from `url_hint` or `Turn on Network access first`. `64h-*` | S | **approved 2026-10-30** | Owner: "yes". |
| 64i | **Parakeet v2 selectable** for English in the HA form; preset `English · Parakeet v2 :10310` + "English falls back to Whisper Turbo." `64i-*`, `64i2-*` | S | **approved 2026-10-30** | Owner: "yes". |
| 64j | **Fallback select** (approved 56d) `If Parakeet v2 can't answer [Whisper Turbo ▾]`, hint "Speech that isn't clearly English, or no answer in 6 s, goes here." + How this works (80 % bar, 6 s, HA lists Parakeet v2 (English)); Runs on = worker select; the CPU/GPU choice is deferred (not shown). `64j-*` | S | **approved 2026-10-30** | Owner: "yes" — Turbo default, no "No fallback" option (Q3). |
| 64k | **Dictionary note**: "Parakeet v2 can't take a word list — only the Whisper fallback uses it." `64k-*` | S | **approved 2026-10-30** | Owner: "yes". |
| 64l | **Row + Last requests**: `Parakeet v2 / gpu-laptop · → Turbo if not English or over 6 s`; fallback tag with reason (not English / over 6 s / Parakeet missing); Details step "HA lists Parakeet v2 (English)"; Test names the engine. Needs `fallback_reason` from MR. `64l-*` | S | **approved 2026-10-30** | Owner: "yes". |
| 64m | **Errors**: add-on missing (`make setup-parakeet` + Copy), not on the worker, not downloaded; amber `Listening · on fallback` vs red `Engine missing` without a fallback; the form card shows the reason. `64m-*`, `64m2-*`, `64m3-*` | M | **approved 2026-10-30** | Owner: "yes". |
| 64n | **Unload when idle per kind per worker** (option A, recommended): Whisper · Text model · Voice model selects (1 min … 24 h, Never), defaults 5 / 5 / **LFM3 30 min** (owner, 30 Oct), status `loaded now · unloads in about N min`, Never → amber VRAM held. Option B (a select per model row) is drawn. Needs worker `/config` for text + tts and a "Never" value (0 means immediately today). `64n-*`, `64n-B-*` | M | **approved 2026-10-30** | Owner: "yes" — option A (per kind), 1 min … 24 h + Never (Q4). |
| 64o | **Plain-words sharing line** (owner, 30 Oct: Smart sharing must free an idle LFM3): "…an idle LFM3-Audio voice is unloaded first, even before its 30 min are up — never in the middle of a sentence. Speaking can free an idle text model, never Whisper." `64o-*` | S | **approved 2026-10-30 (modified)** | Owner: "yes" with the wording "when Whisper, the text model **or LM Studio** needs space…" (LM Studio also frees an idle LFM3). |
| 64p | **Settings global idle row → pointer** to the per-worker setting. `64p-*` | S | **approved 2026-10-30** | Owner: "yes" — global row becomes a pointer (Q5). |

Recommended order: 64c → 64b → 64d → 64e → 64f → 64a → 64h → 64g · 64i → 64j → 64l → 64m → 64k · 64n → 64o → 64p.
| 56x | **Two amber strips reusing the existing strip pattern** (MU56 build): slow network change → "Still running — check `make status`…" (give-up after 7 min); 409 `helper_busy` → "The host helper is busy with another task." + Wait and apply automatically. | S | **approved 2026-10-30** | Owner: "they are fine" (wording only, no capture). |

## #65 — Text-to-speech engine choice (DR-1 console follow-up) — proposed 2026-10-30

Design only: nothing built or committed. Spec `mockups/p65-tts-engine-choice.md`, sheet `mockups/p65-tts-engine-choice.html`,
prototype `changes/65-tts-engine-choice.js`, captures `review-out/p65-tts-engine-choice/` (`tools/p65-review.cjs`, read-only;
CURRENT = the deployed built form/rows; the LFM3 row, DR-1 preset and listeners are **[sample]**, gpu-laptop 192.168.1.50, HA 192.168.1.60).

| # | Change | Effort | Decision | Owner's note |
|---|---|---|---|---|
| 65a | **English TTS engine choice**: two 56e-style cards `Paradee` (default) `About 15× faster · uses no GPU memory` · `LFM3-Audio` `Uses about 3.3 GB of gpu-laptop's GPU, shared with Whisper`; one status line + `Open Workers & models`; Arabic keeps the read-only line (`… gpu-laptop's GPU · about 3.3 GB`); this Mac: LFM3 greyed `Runs on the Linux GPU worker — not available here`; engine from row/preset (fixes 422 bad_voice). `65a-*`, `65a2-*`, `65a3-*` | S | **approved 2026-10-30** | Owner: "yes" — LFM3 card greyed where unavailable (Q1); switching to English returns to Paradee (Q2). |
| 65b | **Voices filtered by engine + language**: English LFM3 `Female` (default) · `Male`, Arabic `Female` (default) · `Male`, Paradee four; default = the language's default. `65b-*`, `65b2-*` | S | **approved 2026-10-30** | Owner: "yes". |
| 65c | **LFM3 not downloaded / downloading**: still selectable, amber `Not downloaded yet` / `Downloading · N %`, button `Download in Voices` (opens Voices, never downloads), hint `Nothing downloads by itself. You can save now; it speaks once LFM3-Audio is downloaded.` `65c-*`, `65c2-*` | S | **approved 2026-10-30** | Owner: "yes". |
| 65d | **Presets strip**: `Speak · English · LFM3-Audio (Female) :10315` between Speak EN (Paradee) and Speak AR, from the API order; no UI change; hidden where LFM3 isn't available. `65d-*` | — | **approved 2026-10-30** | Owner: "approved for the rest". |
| 65e | *(optional)* **Row**: LFM3 rows name the GPU worker `voice: Female · GPU · gpu-laptop`. `65e-*` | S | **approved 2026-10-30** | Owner: "approved for the rest". |

Recommended order: 65a → 65b → 65c → 65e (65d confirm only). Open: (1) greyed vs hidden LFM3 card on the Mac; (2) Arabic → English returns to Paradee; (3) 65e yes/no.

**#65f — Supertonic as the Arabic engine fits #65/#60b (owner Q3 A, 31 Oct).** Supertonic stage S3 (`docs/plans/ARABIC-TTS-EVAL.md` §7) is wording and data inside the approved #65/#60b forms, no new mockup; before/after captures are the stage report's `review-out/supertonic-s3/` (`tools/supertonic-s3-review.cjs`, read-only against :8010, NEW = the web/ bundle with the §7 API stubbed). Arabic has exactly one engine, **Supertonic 3** (CPU, inside the Paradee companion), **Female only** (`ar_female`): the read-only Arabic line reads `Supertonic 3 · this machine's processor · 401 MB` (was `LFM3-Audio · Arabic · <worker>'s GPU · about 3.3 GB`), the #65c not-downloaded hint names Supertonic 3, and one voice shows `Default voice · the only voice for now`. Arabic is **no longer greyed on the Mac** (the "runs on the Linux GPU worker" branch is gone). **LFM3-Audio is English-only** (its Arabic voices are gone from every picker and its Voices row; tag `English only`); its #65a English card is unchanged until it is retired in S5. Rows: `voice: Female · CPU`; Voices row `supertonic-3 · Supertonic 3 · Arabic only · 401 MB · this machine's processor · about 1 s a sentence · no GPU memory`; the group's sub-line `Paradee (English) and Supertonic 3 (Arabic) run inside the app on this machine's processor`.
| 64q | **Proxy card build deviations** (owner, 30 Oct, "as recommended"): (1) Edit on the Allowed row — yes, Allow any via the confirm; (2) LM Studio's model list loads on Test, not on open — yes; (3) choosing Always use runs a local Test — yes; (4) red "any address" strip + Limit to Home Assistant (must really limit) — yes; (5) Mac note under Allowed — **dropped** (duplicate of Network access); (6) source warning without the provider name — yes for now. | S | **approved 2026-10-30** | Owner: "as recommended". |

## #66 — The LM Studio proxy serves as LM Studio (native API, embeddings, stored responses) — **approved 2026-10-31** (owner: "yes approved for the design"; 66d = A, 66e = A, the recommendations)

Design only: nothing is built or committed. Owner, 31 Oct: "expose /api/v1/chat and all other LM Studio endpoints so it can serve as LM Studio". The backend plan is in `docs/HANDOFF.md` ("make the proxy serve **as** LM Studio").

- Spec: `mockups/p66-proxy-serve-lmstudio.md`
- Sheet: `mockups/p66-proxy-serve-lmstudio.html`
- Prototype: `changes/66-proxy-serves-lmstudio.js`
- Captures: `review-out/p66-proxy-serve-lmstudio/`, from `tools/p66-review.cjs`. It is read-only against :8010: GET /api/lm-proxy is frozen once, with addresses replaced by placeholders 192.168.1.50 / .6x, and the sample requests are marked **[sample]**.

| # | Change | Effort | Decision | Owner's note |
|---|---|---|---|---|
| 66a | **Header**: `LM Studio proxy` · `serves as LM Studio for Home Assistant and other apps` (was `Conversation proxy (LM Studio)` · `for Home Assistant's Local LLMs`). `66a-*` | S | **yes** (31 Oct) | |
| 66b | **`Serves` row replaces `Passed through`**: ✓ Forwarded `Everything LM Studio answers — OpenAI-compatible (/v1/…), Anthropic Messages and LM Studio's own API (/api/v1/chat, /api/v0/…), including any read.` · ⬭ With Manage models `Loading, unloading and downloading models — only while Manage models is on.` · ✕ Never `Deleting anything, stored responses too, and changing LM Studio's settings.` · closed disclosure `Show every route (19)` with a grouped table (Chat and text · Stored responses · Looking things up · Managing models · Never). `66b-*`, `66b-open-*` | M | **yes** (31 Oct) | |
| 66c | **The switch covers download**: `Manage models` · `Let callers load, unload and download models` · `Off: these are refused. A download uses disk space on LM Studio's machine. Nothing is unloaded mid-answer.` Same `allow_load`; no new switch. `66c-*` | S | **yes** (31 Oct) | |
| 66d | **Owner choice — stored responses**: **A (recommended, chosen)** read + stop forwarded, delete blocked · **B** delete forwarded too. `66d-*` (A left, B right) | — | **yes** (31 Oct) | |
| 66e | **Owner choice — LM Studio reads**: **A (recommended, chosen)** every GET under /api/v0/ and /api/v1/ (includes reads LM Studio adds later) · **B** a fixed list only (models, details, download progress; others "not found"). `66e-*` (A left, B right) | — | **yes** (31 Oct) | |
| 66f | **Footer + request names**: `Other apps  http://<host>:10320  Copy` + `Point any LM Studio or OpenAI client here (OpenAI clients add /v1). Same API key.`; Recent requests name the new routes (LM Studio chat, Embeddings, Download model, Model info… instead of `Other`); `Refused · Manage models is off`. `66f-*` | S | **yes** (31 Oct) | |

Recommended order: 66b → 66c → 66a → 66f. Answer 66d and 66e first, because they set the words in 66b. The overview is in `66-all-*`.

**#66 build questions — owner, 2 Nov (all recommendations):** Q1 = **MCP only**: with "Allow MCP" off, `/api/v1/chat`'s `integrations[]` loses the caller's `ephemeral_mcp` servers and LM Studio's `mcp/…` plugins; other plugins pass. Q2 = **leave embeddings alone**: "Always use this model" applies to chat only; embedding requests keep the caller's model. Q3 = **free speech first**: a caller-issued `/api/v1/models/load` (Manage models on) runs the same GPU handover as chat (backend only, stage S4b).

**Show hidden lines on every transcript — owner, 2 Nov:** "Skip the design and go for implementation for this one." Extends change 27b (today only on calls whose mic had no speech) to every finished transcript: a quiet `Hidden lines: N (show)` / `(hide)` control in the transcript toolbar when the job has hidden lines; shown lines are mixed back in by time, dimmed and tagged with why they were hidden (filler, echo, …); off by default and per job. No mockup (owner waived it for this item only).

## #67 — P6 Cloud transcription (Groq + OpenAI): plan decisions — **owner, 6 Nov: "go with all recommended"**
Plan: `docs/plans/CLOUD-PLAN.md`. Mockups (67a–e, the §6 list) still need the owner's yes/no before any web build.
1A new worker kind `cloud` + `provider` (a worker is a row in the list: no new container) · 2A a cloud worker can only be
"default for new transcriptions" (upload/record/link); This Mac stays the system default for Live, dictation, HA, MCP,
`/v1` · 3A own key per cloud worker + optional one-click "use my saved OpenAI key" copied server-side · 4A on failure
the job fails clearly with Retry + Run on This Mac (no silent fallback) · 5A no Live on cloud in P6 · 6A no translate on
cloud in P6 · 7A Compare of a cloud job runs on This Mac · 8A one real ≤ 30 s non-meeting clip per provider at the end ·
9A models: Groq whisper-large-v3-turbo + whisper-large-v3; OpenAI whisper-1 (deprecated chip) + gpt-4o-transcribe +
gpt-4o-mini-transcribe (approximate timestamps).

### #67 UI (P6-4) — mockups 6 Nov, owner decisions one at a time
Spec `mockups/p67-cloud.md`, sheets `mockups/p67-cloud-{a-cloud-form,b-workers-row,c-new-transcription,d-job,e-models}.html`,
prototype `changes/67-cloud.js`, captures `review-out/p67-cloud/` (read-only; cloud rows, keys, prices, costs and the
failed/queued states are [sample]).

| # | Change | Effort | Decision | Owner's note |
|---|---|---|---|---|
| 67b1 | Workers row: ☁ cloud badge, host · model, key hint, status, ~$/hour; no Default radio, Dashboard, VRAM, idle, download; Test·Edit·Remove; privacy line + `Default for new transcriptions` switch; fallback legend "· never a cloud service". | M | **yes** (6 Nov) | |
| 67a1 | Add worker chooser: third card `Use a cloud service` (Groq · OpenAI, pay per use, "Audio leaves this machine"). | S | **yes** (6 Nov) | |
| 67a2 | Cloud form: Service [Groq│OpenAI] · API key · Model cards with chips (line timestamps / approximate ±30 s / ~$ per hour / deprecated) · Name · privacy note · How this works · Test · Back / Add Groq. No URL field. | M | **yes** (6 Nov, "approved for all") | |
| 67a3 | OpenAI: `Use my saved OpenAI key` (copied server-side, never shown); gpt-4o-mini / gpt-4o / whisper-1 (deprecated · ends 26 Feb 2027). | S | **yes** (6 Nov) | |
| 67a4 | Test results: key works (free, no audio) / key rejected (401) + where to fix / can't reach / not tested yet; save allowed untested. | S | **yes** (6 Nov) | |
| 67b2 | Switch on → "New transcriptions: Groq (cloud) · Live, dictation, Home Assistant, MCP and the API: This Mac". One cloud row at a time. | S | **yes** (6 Nov) | |
| 67b3 | Status words: ready / untested / rate limited until 14:05 / key rejected / no key; switch disabled without a working key. | S | **yes** (6 Nov) | |
| 67c1 | Worker select grouped Local / Cloud (native optgroups); rejected/no-key rows disabled with the reason. | S | **yes** (6 Nov) | |
| 67c2 | Cloud picked: Model shown read-only, privacy note + ~$/hour, Live hint "Live stays on This Mac — only the final transcript goes to Groq", summary line. | S | **yes** (6 Nov) | |
| 67c3 | Cloud is the job default: `Default · Groq (cloud)` + note with Change → Workers. | S | **yes** (6 Nov) | |
| 67d1 | Job header: "on Groq · whisper-large-v3-turbo" + chips `☁ Cloud · Groq` · `≈ $0.05 · estimate` (same on the transcript hub). | S | **yes** (6 Nov) | |
| 67d2 | gpt-4o jobs: amber chip `timestamps approximate (±30 s)`. | S | **yes** (6 Nov) | |
| 67d3 | Failed on the cloud: bold sentence per error code + "Nothing was transcribed and nothing was billed…"; Retry · Run on This Mac · Open Workers; never switches by itself. | S | **yes** (6 Nov) | |
| 67d4 | Rate limited: "Waiting · Groq rate limit", resumes ~14:05, parts kept, Run on This Mac · Cancel, "≈ $0.02 so far". | S | **yes** (6 Nov) | |
| 67e | System → Models: **A** — cloud left out + one line pointing at Workers (B, a Cloud group, not chosen). | S | **yes, A** (6 Nov) | recommendation taken |

**Owner, 6 Nov: "approved for all"** (after 67b1 and 67a1 one by one). The designer's open questions take the
recommendations: 67e = **A**; prices shown **per hour of audio**; 67d3 **keeps the `Open Workers` link** on key and
credit errors; the default name is the **service only** (`Groq`, `OpenAI`), with the model shown under it. The owner
can change any of these when testing.

## #68 — Arabic dialect Whisper model + a fixed language per listener — owner decisions 7 Nov
Owner, 7 Nov: *"I want this for Arabic"* (`oddadmix/whisper-large-v3-turbo-arabic-dialectal-v2`, Apache-2.0, Turbo fine-tune on 13 dialects incl. Sudanese, ≤30 s clips, no timestamps) and *"whisper large in Arabic should be expecting Arabic only"*. Architect plan (read-only): the fixed language per STT listener is already built (the listener's en/ar always wins over Home Assistant's hint); remaining work hardens it (no `auto` on STT listeners, an Arabic-only backstop on the worker, the hint logged). Owner answers:
- **Where used:** Home Assistant first, then compare — Assist AR gets it now; console jobs / Live / dictation only after the owner compares it with Large-v3 on real recordings (Compare models).
- **Existing Assist AR (10302): switch it automatically** to the new model (owner chose this over the recommended manual switch).
- **Original 3.2 GB fp32 download: delete** after a successful CTranslate2 float16 conversion.
- **S1 test download: yes** — QA downloads it into a scratch volume, converts in Docker, compares with Large-v3 and Turbo on short Arabic clips from ~/Downloads (incl. the Sudanese call); owner says go/no-go before S2.
- Still open: stored `auto` listener (recommend map to its model's language and log; expected none); Dictionary prompt on/off for this model (after S1). Mockup #68 (Models row states, listener engine card) needed before S5.
- **S1 spike result (QA, 7 Nov): GO by the owner.** On 8 × 30 s clips from a real Sudanese/Levantine recording the dialect model kept dialect words and produced full text on every clip; Large-v3 dropped words or normalised to MSA, Turbo looped. ~2.4 GB VRAM (Turbo-sized), ~1.1–1.3 s per 30 s clip, model.bin 1.62 GB (sha256 4aca0f89…efd08). Conversion needs a `dtype`→`torch_dtype` shim (ctranslate2 4.8.2 vs transformers 4.52.4) and a tokenizer_config patch (5.x `extra_special_tokens` list, `backend`), plus preprocessor_config.json written from processor_config.json (128 mels).
- **Dictionary prompt for this model: off** (owner, 7 Nov). Large-v3 / Turbo keep using the vocabulary as today.

### #68 UI — mockups 7 Nov — **owner approved all, 7 Nov**
Spec `mockups/p68-arabic-dialect.md`, prototype `changes/68-arabic-dialect.js`, captures `review-out/p68-arabic-dialect/`
(`tools/run.sh p68-review.cjs`; read-only on :8010, listener addresses, Last requests, download figures and errors are [sample]).

| # | Change | Effort | Decision | Owner's note |
|---|---|---|---|---|
| 68a1 | System → Models: a row `whisper-large-v3-turbo-ar` · Turbo · Arabic dialects · `Arabic only` chip, 1.6 GB, "spoken dialects · ~25× realtime" + "3.2 GB download · 1.6 GB on disk", About line (13 dialects incl. Sudanese · no word list · Apache-2.0), Download; after Large-v3; not in Final/Live radios + one note "Home Assistant's Arabic listeners only for now". | S | **yes** (7 Nov) | |
| 68a2 | Row states: downloading "1 of 2"; **converting "2 of 2" (processor, about a minute, striped bar, Cancel keeps the download)**; ready + `Assist AR` tag + Remove from disk; in VRAM + Unload; download failed + Retry download; conversion failed + **Retry conversion** (download kept); checksum mismatch (deleted, nothing installed) + Retry download. | M | **yes** (7 Nov) | |
| 68b1 | Listener form: 4th engine card `Whisper Turbo · Arabic dialects [Arabic only]` "spoken dialects incl. Sudanese · GPU · no word list"; Large-v3 reworded "most accurate · any language · GPU"; Dictionary box disabled with the reason (stored value untouched). | S | **yes** (7 Nov) | |
| 68b2 | English listener: the card disabled "Arabic only: set the language to Arabic" (mirror of Parakeet). | S | **yes** (7 Nov) | |
| 68b3 | Assist AR switched automatically (**A chosen**) — **A** one-time blue note "Assist AR now uses … To go back, Edit → Whisper Large-v3" · Got it (recommended) / B quiet "switched from Large-v3 on 7 Nov" line. | S | **yes** (7 Nov) | |
| 68b4 | Model not downloaded (**A chosen**) — **A** switched now, Large-v3 answers until it's downloaded, amber strip + Download (recommended) / B stays on Large-v3, switches by itself after the download. | S | **yes** (7 Nov) | |
| 68b5 | Form, card picked but not downloaded: amber card text, "Nothing downloads by itself. You can save now…" + Download in Models; savable. | S | **yes** (7 Nov) | |
| 68c | (optional) Last requests: "Home Assistant asked for English · answered in Arabic" under Answered, only when the hint differs; neutral. | S | **yes** (7 Nov) | |

**Owner, 7 Nov — the rest, all recommendations:** nothing downloads by itself (Download only on a click); picking Arabic on a new listener selects Turbo · Arabic dialects; Cancel during converting keeps the 3.2 GB download (a retry only converts); the 68c hint line shows only when Home Assistant's language differs; the Dictionary box is shown disabled with its reason (no word list on this model). 68b4 = A supersedes the earlier "switch once the model is present" build: Assist AR switches now and Large-v3 answers (tagged `fallback · not downloaded`) until the download finishes.

## #69 — Live screen updates (the console updates without a refresh) — owner decisions 8 Nov
Architect plan (8 Nov, read-only): one `change` event per topic (version only, no data) on the existing `/api/events` SSE, emitted from a central DB write hook plus runtime sources (worker probe diff, voice/text downloads, listeners, index, GPU sharing); each card refetches its topic; forms never overwritten. Owner answers:
- **Edit clash: keep your edits + a "Changed elsewhere · Reload" note** (recommended).
- **Connection indicator: an always-visible live/offline dot** (owner chose this over the recommended "Reconnecting…" chip after 5 s).
- **Worker-side changes within 2 s** (owner chose this over the recommended 10 s; more probe traffic while a console tab is open — the plan must keep it to an open, visible console).
- **The rest, all recommendations:** slow 5–15 s per-card polls become events (1 s progress polls stay); a password set on another device signs other open consoles out at once; no highlight on new rows.
- Mockup #69 needed for 69a (the note) and 69b (the dot) before S5.

### #69 UI — mockups 8 Nov — **proposed, awaiting the owner**
Spec `mockups/p69-live-updates.md`, prototype `changes/69-live-updates.js`, captures `review-out/p69-live-updates/`
(`tools/run.sh p69-review.cjs`; fake data only: every `/api/*` answer is a [sample] fixture, the live app's data is never read).

| # | Change | Effort | Decision | Owner's note |
|---|---|---|---|---|
| 69a | Dirty form + same data changed elsewhere: a quiet inline note under the card header (or first row of an inline edit form) — info icon, **Changed elsewhere** · "<fields> have new values. Your edits are kept." · `Reload` (secondary; Save stays primary). Overlap: "Save keeps your <field>; Reload shows theirs" + an `Elsewhere: 30 days` chip on the row. Removed elsewhere: amber, Save disabled, `Close`. After Reload: `Reloaded · new values shown`. Clean forms update silently. role=status, Reload a real button. | M | **yes** (8 Nov) | |
| 69b | Live/offline chip in the **top bar, left of Healthy** (option **A**, recommended; B sidebar Endpoint box, C joined to the Healthy pill): `● Live` · `Reconnecting…` (amber ring, after a 3 s grace) · `Offline` (after ~30 s) · `Signed out`; always a word; click/tap opens details + `Retry now` / `Reload`. While not live, Healthy turns grey `· last known` (desktop) or gives way to the chip (phone). | S | **yes** (8 Nov, A) | |

**#69 mockups — owner approved, 8 Nov:** 69a "Changed elsewhere · Reload" note: **yes**. 69b live dot: **top bar next to Healthy** (A); **Reconnecting… after a 3 s grace, Offline after ~30 s** (A). The rest, all recommendations: Healthy turns grey "· last known" while not live on desktop and is hidden on the phone; the note names the changed fields ("5 settings" when 4 or more); an item removed elsewhere turns Save off and offers Close. Spec `mockups/p69-live-updates.md`, prototype `changes/69-live-updates.js`, captures `review-out/p69-live-updates/`.

## #70 — Far-field boost for Home Assistant speech-to-text — owner, 8 Nov
Owner: voice satellites don't hear him well from a distance (the phone is fine; both use the same Assist listener and model). Decisions: enhance Home Assistant STT audio **by default for every speech-to-text listener — no per-listener setting**; **no mockup** (owner waived it), including the small "how loud the audio arrived" figure in each listener's Recent requests. Architect plan requested; built after BUG-11 and #69.
**#70 owner, 8 Nov (later):** evaluation passed (EN degraded exact 66→93%, AR CER 46→22%, silent answers ~30%→0, clean not regressed, noise-only 0/20, ~2 ms). Ship **on for both Home Assistant STT listeners**, **no per-listener switch, no new screen** (hidden live switch stays), denoise off; add a switch later only if a device needs it. Owner: "Approved, no need for mockups, proceed with dev."

## Owner, 8 Nov (late) — next items
- **Arabic dialect model for transcription jobs too** (extends #68 beyond Home Assistant): offer "Whisper Turbo · Arabic dialects" as a model for console jobs (and Compare), Arabic only; Large-v3 stays the default unless the owner says otherwise.
- **Small items list += an optional visible on/off switch for the far-field boost** (#70) — not built now.
- **Build now, no mockups (owner waived): API keys per client** (each app its own revocable key), then the **Home Assistant end-to-end test script** (L11).
- **API keys per client — owner answers (8 Nov):** 2 scopes (`v1` covers transcription incl. dictation and TTS/translate; `mcp`); an explicit **"Require a key on /v1" switch** on the card (owner chose it over "once a key exists"); the LM Studio proxy key stays separate, listed read-only with a link; dictation apps unchanged (a key pasted into the password field works). No mockup. Keys: `wak_<id>_<secret>`, sha256-hashed, shown once, rotate/revoke, last used + counts; legacy `API_KEY` seeded as a row; card in System → Storage & access.
- **Arabic dialect model for jobs — owner answers (8 Nov):** Auto language + this model = treated as Arabic, with a hint; if its timestamps are rough, approximate them from punctuation and add a note to the job. Translate is refused with the reason. No mockup.
- **Owner, 8 Nov (later): the LM Studio proxy gets multiple keys per client too** (supersedes "proxy key stays separate"): a third scope `lm_proxy` in the same API keys service and card; the existing proxy key is seeded as a legacy row so Home Assistant keeps working.
- **API keys — owner accepted the no-password model (9 Nov):** review C1 found that with NO console password, anyone on the LAN can open the console and create a key or switch "require a key" off. Owner chose **accept as is** (the console without a password is already open to the network). The card and README must say plainly that keys only protect the API when a console password is set. Loopback trust when API_KEY and a password are both set (review W3) is intended.

## #71 System overhaul — 9 Nov — **all decided by the owner (1 = C modified → 1b d; 2–11 approved); ready to build**

- **71-1b width fix (owner OK, 9 Nov: "yes perfect"):** on the laptop's real Connections tab (4 listeners, proxy on) d's detail pane was capped ~650 px and clipped the listeners table. Fixed in `changes/71b-page-layout.js`: d spans both panel columns, the detail pane takes all the width next to the tile list (no cap), moved sections keep their container name (stacked phone tables still work), wide tables scroll in their own box. `tools/p71-widecheck.cjs`: 0 clipped in the widest section of every tab at 2560 and 390. Owner reviewed Connections today vs d on the laptop's real data and approved.

Owner: "start the overhaul design and mockups mainly for the system tab, the history and transcript are fine". System tab only; History and the
transcript/job pages are not touched. Design only: no `web/`, `app/` or `worker/` change; nothing built or committed; captures are read-only (non-GET aborted,
provider `/models` and `/test` stubbed). Audit `mockups/p71-system-audit.md`, spec `mockups/p71-system.md`, mockups `mockups/p71-system.html` (`?opt=A|B|C&tab=&theme=&phone=1&state=`)
and `mockups/p71-states.html`, prototype `changes/71-system.js`, captures `review-out/p71/` (`tools/p71-review.cjs`; CURRENT = the real app at :9000 on the synced build,
NEW = the prototype injected into the same page; 2560×1440 and 390×844, 2×, light and dark; paths and addresses masked; no sample data in the captures).
Kept from earlier decisions: the 5 tabs and ids (#56m A), the Workers count chip, *System → first tab* and scroll-to-top (owner, 29 Oct), no remembered tab,
#51a B/C phone strips stay rejected, #67 cloud rows, #56/#66 cards, the API keys copy (owner, 8–9 Nov), no UI for #70; KPI cards are not on System and are not touched.

Recommended order (first draft, before d): 1 → 3 → 2 → 5 → 4 → 7 → 8 → 9 → 6 → 11 → 10. **Superseded by the order on d below the 71-1b row.**

| # | Change | Effort · impact | Decision | Owner's note |
|---|---|---|---|---|
| 71-1 | **Regroup the cards across the 5 tabs.** A (recommended): Machines & models = *Status* (This machine, Worker) · *Workers* · *Models & transcription* (Models, Voices, a new **Transcription** card with Live by default, Live latency, Quiet speech, Filter filler lines, Link import, moved from Storage & access); **Dictation → Connections**; Storage & access keeps retention, access, history, API keys. B: same groups in a 220 px settings sidebar (phone falls back to the strip). C: today's cards + an "On this tab" jump row. Worker header y 1311 → 341 (2560) and 2222 → 612 (390) with A. | M · high | **decided 2026-11-09: C, modified** | Owner (relayed by the coordinator, 9 Nov): "mainly C but i want the page itself to be redesigned, i have to scroll a lot to reach each section". So: **1 = C** (keep today's card grouping + the "On this tab:" jump row), **modified**: also redesign the page so each section is reachable without long scrolling → follow-up **71-1b** (page-layout variants on top of C, below). A and B not chosen. |
| 71-1b | **Page layout so every section is reachable without long scrolling** (on top of C; owner also asked for "another thing" → d). a · two columns + sticky jump row that marks the section in view · b · collapsible one-line sections, first open · c · compact rows, long text behind ⓘ · ac · a + c · **d (recommended) · fresh layout, overview + detail**: a section list of tiles (state + key value) per tab, only the selected section shown beside it (phone: 2-column tiles above it). Machines & models page height 2489 → 1860 / 1440 / 2132 / 1579 / **1440** (2560) and 4368 → 4462 / 1032 / 3956 / 3956 / **844** (390); Worker header y 1312 → … / **476 tile, 1 click** (2560) and 2223 → … / **417 tile, 1 click** (390). Full table in `mockups/p71-system.md` → 1b; captures `review-out/p71/1b/`. | L (d) · high | **approved 2026-11-09: d** | Owner: "approved" (variant d, overview + detail). Owner asked whether the "Worker" tile is about models / should be renamed → naming question raised with change 5 (the tile is This Mac's worker detail: host, memory, loaded model, idle unload, plus the Models and Voices lists today). |

**Re-based on d (9 Nov, owner: changes 2–11 were drawn on the old long page).** Each change re-checked against the approved d and re-captured with d as the BASE on
both sides (`tools/p71d-review.cjs` → `review-out/p71/p71-<n>-…-on-d-*.png`; the old non-d captures moved to `review-out/p71/old/`). None of 2–11 is obsolete
under d; 5, 8, 9 and 10 change shape (below). Also one "today vs d + every change" image per tab (`p71-all-<tab>-…`).
Recommended order on d: **3 → 5 → 4 → 8 → 9 → 2 → 7 → 6 → 11 → 10** (3 sets the words the tiles show; 5/4/8/9 decide each tab's tile set; then the in-section polish; 10 last and optional).
**Re-captured on d + 5 (9 Nov, after 71-5 was approved; owner: every change must be shown on top of the approved ones).** BASE on both sides = d + 5 (one
Workers tile); CURRENT = d + 5 without the change, NEW = d + 5 + that change only. `tools/p71e-review.cjs` → `review-out/p71/p71-<n>-…-on-d5-*.png` plus a
zoom per change (`p71-<n>-…-zoom-on-d5-*.png`, CURRENT stacked over NEW). Every image opened and checked; the earlier on-d images moved to `review-out/p71/old/`.
Remaining order: **3 → 4 → 8 → 9 → 2 → 7 → 6 → 11 → 10**.

| # | Change (on d) | Effort · impact | Decision | Owner's note |
|---|---|---|---|---|
| 71-2 | **Crumb names the open tab and section** (`System / Machines & models · Workers`; today the stale `/ worker & containers`). Shared chrome: the top-bar crumb text only. *On d: applies, now also names the open section.* | S · low | **approved 2026-11-09** | Owner: "yes" (zoom p71-2-crumb-zoom-on-d53489). |
| 71-3 | **One status chip, one worker truth**: one dot + word chip (Ready · Busy · Not set up · Offline · Off/Idle) on every System card; the Workers tile, the This Mac row in the Workers list, the This machine card and Dictation use the same word (ready-but-unloaded reads `Ready` with "model unloaded" under it on the This Mac row, not a grey idle pill). Top-bar pill unchanged. *On d + 5: there is no worker card any more, so the worker's state and "model unloaded" sit on the This Mac row; it is the vocabulary the tiles use, so a tile and its open section always say the same word.* | M · high | **approved 2026-11-09** | Owner: "yes" (zoom p71-3-status-chip-zoom-on-d5). |
| 71-4 | **This machine absorbs Containers** (one *App* line: version · Running · uptime · role · data volume); the one-row Containers card goes. *On d: applies; one tile fewer (Containers tile gone).* | S · medium | **approved 2026-11-09** | Owner: "yes" (zoom p71-4-…-zoom-on-d53). |
| 71-5 | **One Workers tile; This Mac's details open inside its row; Models and Voices get their own tiles.** No separate Worker tile or card any more. Machines & models tiles: This machine · Dictation · Workers · Models · Voices (Containers folds into This machine with 71-4). The Workers section is the list; the default local worker's row (This Mac) has a `Details ▾` button that expands its details inline under the row: Model, Memory, Queue, Unload when idle, Uptime, Host + `More details ▾` (runtime, decoding, limits, model path). The same pattern applies to any other worker that reports these details; remote and cloud rows keep what they show today. Models (Whisper rows + Final / Live pick, one footnote + "How this works") and Voices (TTS models) are their own tiles and sections. *On d: changes shape (today's Worker section alone is 2 617 px on a phone).* Supersedes the first on-d draft (three tiles with a renamed "This Mac's worker"; images in `review-out/p71/old/`). | M · high | **approved 2026-11-09** | Owner, 9 Nov (via the coordinator): "Workers" + "Worker" side by side "is confusing" (looks like a duplicate) → one Workers tile, details inside the row. Owner: "yes approved" (one Workers tile, merged image p71-5-one-workers-tile-on-d). |
| 71-6 | **Workers list on an aligned grid** (name + URL + token · state · model/device · Default · Test, Edit, ⋯), max 1 400 px; the disabled `Dashboard` button and its reason line move into ⋯. *On d: applies inside the Workers section (detail pane ≈ 1 960 px wide).* | M · medium | **approved 2026-11-09** | Owner: "approved" (zoom p71-6-workers-grid-zoom-on-d5348927). |
| 71-7 | **One on/off control**: the shipped switch for Filter filler lines, Link import, Live by default (was On/Off pair), Launch at login, Never; disabled labels `--faint` instead of 55 % opacity (dark 3.3:1 → 5.9:1, light 2.2:1 → 5.4:1). *On d: applies as is.* | S · medium | **approved 2026-11-09** | Owner: "yes" (zoom p71-7-one-switch-zoom-on-d534892). |
| 71-8 | **Storage & access as four tiles, one job and one button each: Retention** (3 rows + Clear all history as a red danger row) · **Transcription defaults** (Live by default, Live latency, Quiet speech, Filter filler lines, Link import; own Save — under C these stay on this tab) · **Access password** (status chip + Set password in the header) · **API keys** (copy unchanged; the two Require switches in one row). *On d: changes shape — was one "Settings" section with three save models.* | M · medium | **approved 2026-11-09** | Owner: "yes" (zoom p71-8-…-zoom-on-d534). |
| 71-9 | **Text & documents as three tiles: Text model · Documents · Prompts.** The one-sentence Clean up section becomes the Text model footer line (Clean up tile gone); Prompts opens as two summary rows (state · length · Edit), the editor only on Edit. *On d: changes shape.* | M · medium | **approved 2026-11-09** | Owner: "yes" (zoom p71-9-…-zoom-on-d5348). |
| 71-10 | **Phone section picker**: the 3-row, 138 px tab strip becomes one 44 px button (`Machines & models 1 ▾`) listing the 5 tabs; d's 2-column tiles stay under it. Not the rejected #51a B/C. *On d: changes shape and value drops — d already cuts the phone page (4 368 → 844 px); the picker only moves the tiles and the open section up ≈ 86 px. Optional, lowest priority; dropping it is fine.* | M · low (phone) | **approved 2026-11-09** | Owner: "yes approved" (p71-10-…-on-d5348927611-phone). |
| 71-11 | **One empty / error / loading pattern** (`.sempty`, one red error strip with Try again, fixed-height skeleton rows); drawn on the real Workers section (only This Mac → "Add another machine or a cloud service"), the rest in `p71-states.html`. *On d: applies, and the tile shows the same state (e.g. `API keys · ○ No keys`, `Text model · ○ Not set up`, `Models · ● None installed` in amber because transcription needs one, `Voices · ○ None installed`) so an empty section is visible without opening it; a section that fails to load shows the error strip in the detail pane and `Couldn't load` on its tile.* | S · medium | **approved 2026-11-09** | Owner: "yes" (zoom p71-11-empty-pattern-zoom-on-d53489276). |

Open questions (after d): (1) ~~IA option~~ answered: C, modified → 1b = d (approved). (2) ~~Transcription card in Machines & models~~ moot (A not chosen); under d the
behaviour rows are the *Transcription defaults* tile on Storage & access (71-8) — OK there? (3) ~~Dictation to Connections~~ moot (C keeps it on Machines & models).
(4) 44 px phone targets for all of System? (5) Phone picker (71-10) or keep the 3-row strip above d's tiles? (6) ~~Tile name "This Mac's worker"~~ moot: one Workers tile, details inside the row (71-5).
Bug seen during the audit (not a design change): Worker → Host reads `this Mac · · 0 GB unified` while the worker is offline (`System.tsx` L64).

## #72 — Dictation history (P8.1 item 1) — 9 Nov — **all approved by the owner (72-1 = B, 72-2, 72-3, 72-4); ready to build**
Plan `docs/plans/P8.1-PLAN.md` → Item 1 (owner answers 9 Nov: history on by default + *Keep dictation history* switch; existing
retention; no cap; hidden from MCP; Mac *Recent dictations ›* last 5, click copies; old `api` jobs untouched; web placement = this
review). Spec `mockups/p72-dictation-history.md`, prototype `changes/72-dictation-history.js`, Mac facsimile `mockups/p72-mac-menu.html`,
captures `review-out/p72/` (`tools/p72-review.cjs`, `tools/p72-mac-shot.cjs`, sample `tools/p72-sample.cjs`). Base = the current web
source (#71 built) in a `VITE_MOCK=1` Vite in Docker; read-only; the 8 dictation takes are **[sample]**. Design only: nothing built or committed.

| # | Change | Effort · impact | Decision | Owner's note |
|---|---|---|---|---|
| 72-1 | **Web placement (pick one).** A · History Source filter `Dictation` (text, app, status in the row, Copy) + a **Dictation** panel on the job page · **B (recommended)** · its own **Dictation** page in the sidebar under History (`#/dictation`, phone tab 3 of 5): search + Mac/Linux + status + mode filters, rows text-first with step strip, Copy + ⋯, the row opens in place (texts with Copy, steps, Re-transcribe… with model choice, Re-run clean-up, Delete), *Clear dictation history…* with confirm; History hides dictation rows by default · C · *Recent dictations* (last 20, Copy, ⋯) under the Dictation card in System → Dictation, *See all in History ›*. | M · high | awaiting | **approved B** (owner, 9 Nov: "looks fine proceed") |
| 72-2 | **Keep dictation history** switch: a `Dictation history` row in the Dictation card after *Launch at login* (#71-7 switch, on by default; "every take, even when clean-up or paste fails · audio 7 days (Retention)"; off keeps what is already stored). With any option. | S · medium | awaiting | **approved** (owner, 9 Nov: "yes") |
| 72-3 | **Entry anatomy + states** (with any option): one status word (Pasted · Copied · Pasted as spoken · Not pasted · Failed · Re-transcribing) + reason; step strip with icons; Copy → Copied 2 s; empty / history off / error / loading per #71-11; delete and clear confirms. | M · high | awaiting | **approved** (owner, 9 Nov: "yes"; Re-transcribe defaults to Large-v3, clean-up ticked, switching off keeps stored takes; empty state shows the real key e.g. Right ⌥, not "RightAlt") |
| 72-4 | **Mac menu**: *Last transcript* + quote replaced by **Recent Dictations ›** (after *Copy Last Transcript*, which stays): 5 rows (time · one line · app), failed row disabled with a red `Failed`, `Open Dictation History…`; click copies (never pastes), pill `Copied · Mail 13:21`; loading / empty / off / unreachable states. | S · medium | awaiting | **approved** (owner, 9 Nov: "yes approved") |

## #73 — Tone per app (P8.1 item 2) — 10 Nov — **all approved by the owner 10 Nov (73-1 = A, 73-2..73-5; one Save; "Has a rule" kept; Tone per app link replaces Wording on the Clean up row; Mac pop-up)**
Plan `docs/plans/P8.1-PLAN.md` → Item 2 (owner, 10 Nov: "approve for all"; console placement decided here). Spec `mockups/p73-tone-per-app.md`,
prototype `changes/73-tone-per-app.js`, captures `review-out/p73/` (`tools/p73-review.cjs`, `tools/p73-mac.cjs`). Base = the current web
source (#71 layout d + #72 Dictation page, built and live) in a `VITE_MOCK=1` Vite in Docker; read-only; takes, apps, counts and rules are
**[sample]**. Mac CURRENT = the installed app's own render (`--render-p58`), NEW = that render with only the Style row and header chip redrawn.
Design only: nothing built or committed. Recommended order: 73-1 → 73-2 → 73-3 → 73-4 → 73-5.

| # | Change | Effort · impact | Decision | Owner's note |
|---|---|---|---|---|
| 73-1 | **Where the rules live (pick one).** **A (recommended)** · a *Tone per app* tile + section in System → Text & documents, Wording group, after Text model (`#/system?tab=text&sec=tone-per-app`; tile `● 3 rules` · `email Formal · chat Casual · code Plain · others Light`) · B · a *Tone per app* row after Clean up in System → Dictation (`email Formal · chat Casual · code Plain · others Light · no rules [Edit…]`), the same editor opening inside the card. A: visible on its tile, reachable on every host, one primary per view; B: next to Clean up but hidden when the Dictation section is, two primaries in one card, card ≈ 3× longer while editing. Images `p73-1A-*`, `p73-1B-*`. | S (A) / M (B) · high | awaiting | **approved A** (owner, 10 Nov: "yes") |
| 73-2 | **The editor** (drawn on A; same content in B): Default tone select (no Off) · Built-in table Email Formal / Chat Casual / Code & terminals Plain / Browsers Default (Light), read-only tag + *Change* (→ select + Reset, "was Casual · not saved yet") · Your rules (app or `site:` id, tone select, ✕; add row with duplicate check; empty box) · Recent apps from the last 90 days (takes, the tone it gets now and why, one-click **+ Rule** preselected) · *Try an app* → `[Formal] Email (built-in site Gmail)` · footer "Applies when Whisper Dictate's Style is Per app… A rule never turns clean-up on." + *How tones work*. One **Save** top-right (dirty count + Cancel). States: loading, couldn't load (+ tile), saving, saved, duplicate, no recent apps, changed elsewhere (#69). Images `p73-2-*`, `p73-2S-states-*`. | M · high | awaiting | **approved** (owner, 10 Nov: "yes"; one Save for the section, recent apps with a rule stay listed as "Has a rule") |
| 73-3 | **Dictation card → Clean up row for Style = Per app**: `✦ On · Per app` · `sample-7b-instruct · 3 rules · others Light · as spoken after 15 s` · link **Tone per app** (instead of *Wording*). Images `p73-3-*`. | S · medium | awaiting | **approved** (owner, 10 Nov: "yes approved") |
| 73-4 | **Dictation page shows the applied tone** on the clean-up / translate step: `Cleaned up Formal · Mail`, `Casual · Slack (site)`, `Plain · Terminal`, `Translated → English Standard · Notes`, `– Not cleaned Off · 1Password` (neutral, status stays Pasted), `Light · default`; the opened take adds why (`built-in: Email`, `your rule`, `rules, no text model`); older takes show only the style. Phone: the tone word joins the meta line. Images `p73-4-*`. | S · medium | awaiting | **approved** (owner, 10 Nov: "approve for the all") |
| 73-5 | **Mac Settings → Clean up → Style** becomes a pop-up `✓ Per app (rules in the console) · Light (today's style) · Standard · Formal · Casual · Plain (no text model)`; Per app hint (email Formal · chat Casual · code and terminals Plain · others Light; rules live in the console) + **Edit Tone per app ↗**; header chip `Clean up · Per app`. GTK parity later on the laptop. Images `p73-5-mac-settings-style-*`. | S · medium | awaiting | **approved** (owner, 10 Nov: "approve for the all"; pop-up replaces the segmented Style control — six choices) |

Open questions: (1) 73-1 A or B? (2) Save model: one explicit Save for the card (proposed) or save each change at once like the Dictionary? (3) *Recent apps* list: show apps that already have a rule (proposed, marked *Has a rule*) or hide them? (4) Dictation card link: *Tone per app* replaces *Wording* on the Clean up row (proposed) or both links? (5) Mac: is a pop-up OK in place of the segmented Style control (six choices don't fit)?

## #74 — Edit by voice (P8.1 item 3) — 10 Nov — **all approved by the owner 10 Nov (74-1 = A, 74-2..74-4; open questions as proposed: compact Original/Result buttons in the 300 pt pill, timeout + ⌘C fallback in dictate.conf only, Mode filter "All modes", edit colour = text-model purple)**
Plan `docs/plans/P8.1-PLAN.md` → Item 3 (owner, 10 Nov: "all recommend"; web placement = this review). Spec `mockups/p74-edit-by-voice.md`,
prototype `changes/74-edit-by-voice.js`, captures `review-out/p74/` (`tools/p74-review.cjs`, `tools/p74-mac.cjs`, sample `tools/p74-sample.cjs`).
Base = the current web source (#71 layout d + #72 Dictation page + #73 Tone per app, built and live) in a `VITE_MOCK=1` Vite in Docker; read-only;
the 9 takes (6 edits), apps and texts are **[sample]**. CURRENT on the Dictation page = today's build given the same takes (an edit falls back to a
plain Dictate row). Mac CURRENT = the installed app's own renders (`--render-ui`, `--render-p58`); NEW = those renders with only the named part redrawn.
Design only: nothing built or committed. Recommended order: 74-1 → 74-2 → 74-3 → 74-4.

| # | Change | Effort · impact | Decision | Owner's note |
|---|---|---|---|---|
| 74-1 | **Dictation page: edit entries (pick one) + Mode filter.** **A (recommended)** · text-first: the result is the headline, meta starts with ✎ “instruction”, `Edit · Formal`, status Replaced / Copied / Not changed / Failed / Editing + reason; opened: Instruction (+ op tag), Original + Copy, Result + `replaced` + Copy, Steps, Take; Re-run edit… (inline, editable instruction, never pastes), Re-transcribe instruction…, Open recording, Delete · B · instruction-first headline + one-line original → result · C · A with a word diff (strike/insert) when opened. Filter: `All modes · Dictate · Translate · Edit` (select kept). States sheet on A. Images `p74-1A-*`, `p74-1B-*`, `p74-1C-*`, `p74-1F-*`, `p74-1S-*`. | M · high | awaiting | **approved A** (owner, 10 Nov: "yes") |
| 74-2 | **Dictation card: third shortcut row** `Edit selection [⌃⌥E] Change` + hint "Select text, press, say how to change it" after Translate (recorder, apply, conflict and three-key clash lines as the other rows); Uninstall sentence "three shortcuts". Images `p74-2-*`. | S · medium | awaiting | **approved** (owner, 10 Nov: "approve all") |
| 74-3 | **Mac pill states for an edit take** (purple = text model; new pencil glyph): listening `00:03 · Edit · “first words…”` · Select some text first · Editing… (budget bar, × cancels) · **Replaced · ⌘Z to undo [Original] [Result]** (8 s) · Edited text copied (terminal / selection changed) [Copy] · That isn't an edit · Not changed [Result] · Edit took too long [Retry] · Can't edit a password field. Images `p74-3-mac-pill-states-*`. | M · high | awaiting | **approved** (owner, 10 Nov: "approve all") |
| 74-4 | **Mac Settings → Shortcuts** third row *Edit selection ⌃⌥E* + header chip; **menu** *Edit Selection by Voice ⌃⌥E* (disabled + "Needs Accessibility" without it) and *Copy Last Edit Original* (after an edit). Images `p74-4-mac-settings-menu-*`, `p74-4-mac-menu-zoom-*`. | S · medium | awaiting | **approved** (owner, 10 Nov: "approve all") |

Open questions: (1) 74-1 A, B or C? (2) Pill done state: two compact buttons *Original* / *Result* in today's 300 pt pill (proposed), or a wider
pill for edits only? (3) Edit timeout (default 30 s) and the ⌘C fallback switch: dictate.conf only (proposed) or rows in Mac Settings (Clean up / Paste)?
(4) Mode filter label *All modes* (proposed) instead of today's *Dictate and translate*? (5) Edit colour = the text-model purple (proposed) or its own colour?
Bug seen while capturing (not a design change): the Dictation page's filter **Clear** button is unstyled (`styles.css` scopes `.sfilt .clr` to `#p-history`).

## #75 — Assistant key (P8.1 item 4) — 10 Nov — **all approved by the owner 10 Nov (75-1 A, 75-2, 75-3 A, 75-4 A, 75-5; open questions as the designer proposed)**
Plan `docs/plans/P8.1-PLAN.md` → Item 4 (owner, 10 Nov: all recommended except **A2 = the assistant uses the configured Text model incl. Cloud**, with the
existing cloud privacy note; layout = this review, A10). Spec `mockups/p75-assistant.md`, prototype `changes/75-assistant.js`, captures `review-out/p75/`
(`tools/p75-review.cjs`, `tools/p75-mac.cjs`, `tools/p75-maclib.cjs`, sample `tools/p75-sample.cjs`). Base = the current web source (#71 d + #72 + #73
live; #74 edit rows + Edit selection card row from the working tree) in a `VITE_MOCK=1` Vite in Docker; read-only; the 7 assistant entries, answers,
recording titles and the text models are **[sample]**. Mac CURRENT = the installed app's renders (`--render-ui`, `--render-p58`) with the approved #74
Settings/menu drawn in; NEW = only the named part redrawn. Assistant colour = teal (distinct from translate blue and edit purple). Design only: nothing
built or committed. Recommended order: 75-4 → 75-1 → 75-3 → 75-2 → 75-5.

| # | Change | Effort · impact | Decision | Owner's note |
|---|---|---|---|---|
| 75-1 | **Dictation page: assistant entries (pick one) + Mode filter.** **A (recommended)** · answer-first: the answer is the headline (what Copy copies), meta starts with ? “question”, `Assistant · Summarise`, `☁ cloud` when a cloud Text model answered; status Answered / Declined / Refused / Not answered / Failed / Asking / Waiting for you + reason; opened: You asked (+ intent tag), Understood, Answer + Copy (+ the cloud note), Sources (links with the time), Steps, Take; Ask again… (inline, editable, never pastes; documents confirm in the console naming the provider), Re-transcribe question…, Open target, Delete · B · question-first headline + → one-line answer · C · chat pair (question bubble, answer bubble). Filter `All modes · Dictate · Translate · Edit · Assistant`. Images `p75-1A-*`, `p75-1B-*`, `p75-1C-*`, `p75-1F-*`, `p75-1S-states-*`. | M · high | awaiting | **approved A** (owner, 10 Nov: "approve for first change") |
| 75-2 | **Dictation card: fourth shortcut row** `Ask assistant [⌃⌥A] Change` + "Press, ask about your recordings" after Edit selection (recorder, conflict and four-key clash as the other rows); Uninstall "four shortcuts"; hidden when the assistant is off. Images `p75-2-*`. | S · medium | awaiting | **approved** (owner, 10 Nov: "yes") |
| 75-3 | **Assistant settings (pick a place).** **A (recommended)** · own tile *Assistant* in Machines & models after Dictation (`● On · ⌃⌥A · sample-7b-instruct`) · B · an Assistant row + panel inside the Dictation card · C · a tile in Text & documents after Tone per app. Card (any place): Assistant switch · Model (read-only, the Text model; **Cloud → the Text model's own note "The transcript text leaves this machine"**) · Read answers aloud (disabled: "No voice installed — download one in Voices") · Long summaries "Ask first above [30] minutes" · Documents by voice Ask first / Off · What you can ask (10 commands EN + AR) · one Save. Images `p75-3A-*`, `p75-3B-*`, `p75-3C-*`, `p75-3S-states-*`. | M · medium | awaiting | **approved A** (own Assistant tile in Machines & models; owner, 10 Nov: "mark them all approved") |
| 75-4 | **Mac: the answer (pick one) + states.** **A (recommended)** · the pill grows into a 360 pt card (understood line, answer max 8 lines, sources, Read aloud (disabled + tooltip) · Open recording · **Copy ↩**; Esc / click away / next key; 30 s after the last hover) · B · pill + a separate panel · C · gist in the pill + Show all. States on A: listening (teal), thinking (understood line), running (part 2 of 4, × cancels), answer (EN, AR RTL, cloud note), confirm documents (names Claude · Anthropic, paid cloud), confirm long summary, choose (1–3), refused "I can't do that", no match, needs a text model, took too long, documents running → ready, reading aloud, expired. Images `p75-4-mac-answer-options-*`, `p75-4-mac-pill-states-*` (+ `-zoom`). | L · high | awaiting | **approved A** (pill grows into a 360 pt answer card; owner, 10 Nov: "mark them all approved") |
| 75-5 | **Mac Settings → Shortcuts** fourth row *Ask assistant ⌃⌥A* + header chip; **menu** *Ask Assistant ⌃⌥A* after Edit Selection by Voice, *Last Answer…* after Copy Last Transcript (after an answer only). Images `p75-5-mac-settings-menu-*` (+ `-zoom`). | S · medium | awaiting | **approved** (owner, 10 Nov: "mark them all approved") |

Open questions: (1) 75-1 A, B or C? (2) 75-3 A, B or C? (3) 75-4 A, B or C? (4) With a **cloud** Text model, is the note on each answer + in the
settings enough (proposed), or should every cloud summary/question ask first like documents? (5) Answer card dismiss: 30 s after the last hover (proposed)
or only Esc / click away? (6) Label *Ask assistant* (proposed, a verb like the other rows) or *Assistant*? (7) Keep the two additive history fields the
opened entry needs (`steps.assistant.understood`, the client's report) — backend to confirm.

## #76 — Streaming dictation preview (P8.1 item 5) — 10 Nov — **all approved by the owner 10 Nov (76-1 A two-line pill, 76-2, 76-3; open questions as proposed: words stay dimmed while the final pass runs, switch in Settings only (no menu checkmark), Dictation page shows the preview only as a Steps line)**
Plan `docs/plans/P8.1-PLAN.md` → Item 5 (owner Option A + all recommended, 10 Nov; pill style = this review, S10). Spec `mockups/p76-streaming.md`, prototype
`changes/76-streaming.js` (76-3), captures `review-out/p76/` (`tools/p76-review.cjs`, `tools/p76-mac.cjs`). Same base and rules as #75; drawn on today's
base (not on the undecided #75), so each image shows only its own change. Preview words are **[sample]**. Recommended order: 76-1 → 76-2 → 76-3.

| # | Change | Effort · impact | Decision | Owner's note |
|---|---|---|---|---|
| 76-1 | **Mac pill live preview (pick one) + states.** **A (recommended)** · the pill grows upward to two 13 pt lines (300 × 94 pt; today's row, bars and stop unchanged; the tail kept with “…”) · B · one scrolling line in today's 300 × 56 pt (the timer drops to line 2) · C · a caption bubble above today's pill. Settled words normal, still-changing words dimmed; Arabic RTL (tail on the left); Arabic + English terms; translate key shows what you say + `Translate → English · on release`; edit key shows the instruction under #74's line; busy > 5 s → words dim + `preview paused`; unavailable → `· no preview`; before the first words (and in Auto until the language check) today's pill; at release the words stay dimmed under `Transcribing…`. Images `p76-1-mac-preview-options-*`, `p76-1-mac-preview-states-*` (+ `-zoom`). | M · high | awaiting | **approved A** (owner, 10 Nov: "yes") |
| 76-2 | **Mac Settings → Recording**: last row **Show words while speaking** ("Words appear in the pill as you talk; the pasted text is still checked first."), on; disabled with "Turned off in the console — System → Dictation → Live preview." when the master switch is off. Images `p76-2-mac-settings-preview-*` (+ `-zoom`). | S · medium | awaiting | **approved** (owner, 10 Nov: "yes") |
| 76-3 | **Console Dictation card**: **Live preview** row after Clean up — #71-7 switch (on), one line "words appear in the pill while you speak · Mac: on" + *How this works*; states off / Mac off / cloud worker *Not available* / older app. Saves on toggle. No "streamed" mark on Dictation entries (Steps only). Images `p76-3-*`, `p76-3S-states-*`. | S · medium | awaiting | **approved** (owner, 10 Nov: "yes") |

Open questions: (1) 76-1 A, B or C? (2) At release, keep the words dimmed while the final pass runs (proposed) or go straight to today's Transcribing pill?
(3) Mac menu checkmark "Show Words While Speaking" too, or Settings only (proposed)? (4) Dictation entries: Steps line only (proposed) or a small
"streamed" mark on the row?

## Clean-up batch (after P8.1) — 10 Nov — **approved by the owner without mockups**
Owner, 10 Nov: "these consider them approved". The small UI changes of the clean-up batch need no CURRENT vs NEW review; build them following the existing patterns (#71 tiles/switches/states, #72–#76 rows): (1) Add-worker note wording — Apple Silicon "runs on this Mac's GPU" / Intel "not supported" (no "1× realtime"); (2) thinking level per task setting; (3) keys checked as you type (inline ✓/✗ in key fields); (4) far-field boost switch on Home Assistant listeners (default on); (5) laptop worker Restart / Stop buttons + a warning when the app is open on the network without an access password. The frontend agent still self-checks screenshots (light/dark, 2560 + 390) before the owner tests.

## #77 — Whisper Dictate against a remote server (P8.1 item 6) — 10 Nov — **all 13 approved by the owner 11 Nov** (77-1 A as "Pair Whisper Dictate" — works for the Linux app too; 77-2 chip "Paired", no Rotate; 77-3 B; 77-4 A; 77-5; 77-6 A Server page after General; 77-7 B; 77-8; 77-9 B; 77-10; 77-11 with "runs on this Mac" as a link; 77-12; 77-13). Open questions resolved: hide Rotate on paired rows; the two additive backend fields (ApiKey.paired, TlsInfo) are fine; "devices" wording instead of "Macs".
Plan `docs/plans/P8.1-PLAN.md` → "Item 6 — plan" (owner answers 10 Nov: all recommended; UI options W1–W5 / M1–M6 = this review). Spec + build checklist
`mockups/p77-remote-server.md`, prototype `changes/77-remote-server.js` (console 77-1..77-5), captures `review-out/p77/` (`tools/p77-review.cjs` console,
`tools/p77-mac.cjs` Mac, sample `tools/p77-sample.cjs`). Console base = the current web source (#71 d + #72–#76) in a `VITE_MOCK=1` Vite in Docker, read-only,
2560×1440 + 390×844, 2×, light + dark (0 px overflow). Mac CURRENT = the installed app's renders (`--render-ui` 55a/55b/55d, `--render-p58` 58a General / Clean up);
NEW = only the named part drawn. Keys, device names, takes, the fingerprint, `gpu-laptop.local` / `192.168.1.50` are **[sample]**. Design only: nothing built or committed.
Recommended order: 77-6 → 77-7 → 77-1 → 77-9 → 77-8 → 77-12 → 77-11 → 77-10 → 77-2 → 77-3 → 77-4 → 77-5 → 77-13.

| # | Change | Effort · impact | Decision | Owner's note |
|---|---|---|---|---|
| 77-1 | **Pair a Mac (pick a place).** **A (recommended)** · `Pair a Mac` next to Create key in the API keys header → inline code card: `KXPT-7M3Q` (30 px mono), `Expires in 9:41`, Server address + Copy, Certificate fingerprint (8 × 4 hex) "the Mac shows the same — compare before you trust it", live "Waiting for the Mac…" (1 s poll, #50i) · B · a "For Whisper Dictate on another Mac" tab inside New key · C · an "Other Macs" row in the Dictation card (not on the Linux laptop server). States: waiting, paired, plain http (amber, no fingerprint), expired / cancelled (New code), opened as localhost (409), 20 keys (409). Images `p77-1-*`, `p77-1S-states-*`. | M · high | awaiting | **approved A** (owner, 11 Nov: "yes" + "what if the app is not a Mac app?") — label becomes **"Pair Whisper Dictate"** (not "Pair a Mac"): the same code works for the Linux Whisper Dictate (item 6 Linux stage); card text says "on another computer"; other apps (Home Assistant, scripts, Hermes) keep using Create key |
| 77-2 | **Paired key rows**: Mac glyph + `Paired Mac` chip + `· Whisper Dictate 0.2.0` on the usage line; **no Rotate** (the Mac can't receive a rotated key — pair again instead); Revoke text names the Mac. Needs additive `ApiKey.paired`. Images `p77-2-*`. | S · medium | awaiting | **approved** (owner, 11 Nov: "yes"; chip reads "Paired" (not "Paired Mac"), no Rotate on paired rows) |
| 77-3 | **Dictation card when this Mac's app sends elsewhere (pick one).** A · a one-line note + the server-side rows dimmed · **B (recommended)** · collapse to one row "Sends to gpu-laptop.local ● Connected · paired" + `Open gpu-laptop.local ↗`; Uninstall + footer stay; tile `Sends to gpu-laptop.local`; unreachable chip. Images `p77-3-*`, `p77-3S-states-*`. | S · medium | awaiting | **approved B** (owner, 11 Nov: "yes") |
| 77-4 | **Device on Dictation entries (pick one).** **A (recommended)** · `🖥 Studio Mac` replaces `Mac` in the meta line for key-made takes · B · a device chip at the end of the meta line. Images `p77-4-*`. | S · medium | awaiting | **approved A** (owner, 11 Nov: "yes") |
| 77-5 | **Access password card: `HTTPS` row** — `● On · https://gpu-laptop.local:8443 · 🔒 fingerprint · Copy fingerprint` + one line on `make tls FORCE=1` / `ROTATE_KEY=1`; Off: "run `make tls` …". Images `p77-5-*`, `p77-5S-states-*`. | S · medium | awaiting | **approved** (owner, 11 Nov: "yes"; text says "paired devices", not "Macs") |
| 77-6 | **Mac Settings: where the server lives (pick one).** **A (recommended)** · a new **Server** page after General (Server URL · Sign-in · Certificate · Test); General keeps Startup; header chip `Connected · gpu-laptop.local · 42 ms` · B · the Connection group in General rebuilt (900 pt page). Images `p77-6-mac-server-page-*`. | M · high | awaiting | **approved A** (owner, 11 Nov: "yes"; Server page after General) |
| 77-7 | **Sign-in (pick one).** A · segmented Pair · Key · Password · **B (recommended)** · `Pair with a Code…` primary + "Use a key or password instead". States on B: not signed in, typing the code, pairing…, paired (`Studio Mac wak_k3x9… Unpair`), wrong/expired code, key, password. Images `p77-7-mac-signin-options-*`, `p77-7-mac-signin-states-*`. | M · high | awaiting | **approved B** (owner, 11 Nov: "yes") |
| 77-8 | **Test: one line per check** (reach → secure link → sign-in → server → features), first failure ends it, later checks grey `–`; 8 states incl. certificate changed, key refused (polling stops), worker offline (amber), plain http, older server fallback. Images `p77-8-mac-test-*`. | S · high | awaiting | **approved** (owner, 11 Nov: "yes") |
| 77-9 | **Certificate prompt (pick a form) + changed stop.** A · a sheet on Settings · **B (recommended)** · its own alert window (works when a take triggered it): first contact (Trust This Server default) · changed (red badge, pinned vs now, **Keep Blocked** default, Trust the New Certificate… → second confirm) · Certificate row: not trusted yet / pinned + Forget / changed / CA. Images `p77-9-mac-cert-prompt-options-*`, `p77-9-mac-cert-states-*`. | M · high | awaiting | **approved B** (owner, 11 Nov: "yes approved") |
| 77-10 | **Plain http**: amber line for IP / .local / bare names; red refusal for real domains; password over http stops Test with **Pair Instead** / Send Anyway (once per server) and the pill `Password not sent [Open]` on a take. Images `p77-10-mac-plain-http-*`. | S · medium | awaiting | **approved** (owner, 11 Nov: "yes") |
| 77-11 | **First run: Connect step** (Step 1 of 2, #55d layout): Server + Pairing code + Pair · "Use a key or password instead" · "Whisper ASR runs on this Mac" · Later / Continue; states fresh, pairing…, certificate prompt, paired, plain http; then today's permissions as Step 2. Images `p77-11-mac-first-run-*`. | M · high | awaiting | **approved** (owner, 11 Nov: "yes"; "Whisper ASR runs on this Mac" stays a link) |
| 77-12 | **Menu + pill**: idle header adds `🔒 gpu-laptop.local · 42 ms`, `Open Whisper ASR on gpu-laptop.local`; states remote offline (Retry kept), sign-in refused (Pair Again…), certificate changed (⊘, Review Certificate…, Start disabled), approve the certificate; 4 pills. Images `p77-12-mac-menu-states-*`, `p77-12-mac-pill-states-*`. | S · high | awaiting | **approved** (owner, 11 Nov: "yes") |
| 77-13 | **Clean up read-only with a key**: Text model + GPU sharing as plain values, `🔒 Set in the console`, "Read-only: this Mac signs in with a key." + `Open console ↗`. Images `p77-13-mac-cleanup-readonly-*`. | S · medium | awaiting | **approved** (owner, 11 Nov: "yes") |

Open questions: (1) 77-1 A, B or C? (2) 77-3 A or B? (3) 77-4 A or B? (4) 77-6 A or B — and Server **after** General (proposed; General stays the overview) or as the first page (the plan's wording)?
(5) 77-7 A or B? (6) 77-9 A or B? (7) Hide **Rotate** on paired key rows (proposed) or keep it (the new key then has to be pasted on the Mac by hand)?
(8) Backend: add `ApiKey.paired {device, client}` to `GET /api/keys` (needed for 77-2's chip and version) and `TlsInfo` for 77-5 — OK as additive fields?
(9) First run: offer "Whisper ASR runs on this Mac" as a link (proposed) or a second big choice?

## #80 — P5 Meet and Teams (calls, calendars, attendees, action items) — 11 Nov — **all 15 approved by the owner 11 Nov** (80-10 B Meeting box; 80-15 button names the real host; others as recommended)
Plan `docs/plans/P5-MEETINGS-PLAN.md` (owner answers 10 Nov: 1–5, 7, 10–12 as recommended; 6 = cloud allowed with the cloud note; 8 = public **and**
home-network ICS links, home-network only for links the owner adds; 9 = attendee emails kept locally; 13 = Live transcription during a mini-app
call recording is in P5). Consent = P9's one-time notice (#79; its wording wins). Spec + build checklist `mockups/p80-meetings.md`, prototype
`changes/80-meetings.js` (console 80-7..80-15), captures `review-out/p80/` (`tools/p80-review.cjs` console, `tools/p80-mac.cjs` Mac, sample
`tools/p80-sample.cjs`). Console base = the current web source (#71 d + #72–#76 built; #77's console parts are not on these pages) in a `VITE_MOCK=1`
Vite in Docker (`p80-mockvite`, port 5180), read-only, 2560×1440 + 390×844, 2×, light + dark. Mac CURRENT = the installed app's renders
(`--render-p58`, `--render-p75`, `--render-ui`, `--render-p76`) with the approved #77 sidebar (Server after General) drawn on both sides; NEW = only the
named part drawn. The meeting, attendees, emails, calendars, addresses, transcript lines and action items are **[sample]**. Design only: nothing built
or committed. Recommended order: 80-1 → 80-2 → 80-3 → 80-4 → 80-5 → 80-6 → 80-10 → 80-13 → 80-8 → 80-9 → 80-11 → 80-12 → 80-14 → 80-7 → 80-15.
**Re-captured 11 Nov after the owner chose 80-10 B and 78-1 C:** every image that shows the job page (80-11, 80-12, 80-13, 80-15 and their states sheets) now has the
80-10 B Meeting box and the 78-1 C chat bubbles (You right; drawn with `changes/78-speakers.js`) on **both** sides, so only the named change differs. 80-11's NEW
side shows P4 speakers as "Speaker 1–3" (78-7 A, still undecided) in the 78 palette. The other images (Mac, Connections, Dictation card, History) show no job page and stay as they were.

| # | Change | Effort · impact | Decision | Owner's note |
|---|---|---|---|---|
| 80-1 | **Mac “Record this call?” (pick one).** **A (recommended)** · a 340 pt panel under the menu-bar icon in the pill's style: app glyph, *Record this call?*, `Microsoft Teams · Q4 launch sync · 10:00–10:45`, ⓘ *Let everyone know you're recording.*, `⋯` (Not This Call · Never for <app> · Calls Settings…) · `Not now` · **● Record**, 30 s drain = Not now · B · a macOS notification with Record / Not now / Never (needs Notifications) · C · a red dot on the icon + a top menu item. States on A: Teams + event, Meet in a browser + event, browser with no event (*Google Chrome is using the microphone*), ⋯ open, cloud default worker (amber cloud line), first time (*Record…* → 80-2), manual *Record a call*. Images `p80-1-mac-prompt-options-*`, `p80-1S-mac-prompt-states-*`. | M · high | awaiting | **approved A** (owner, 11 Nov) |
| 80-2 | **One-time recording notice (pick one)** — P9 #79's notice, shared Mac / Linux / console. **A (recommended)** · the prompt grows into *Before you record other people* + **● I understand · Record** (one click records) · B · a separate alert, then Record again. After it: the reminder line on every prompt. Images `p80-2-mac-consent-*`. | S · high | awaiting | **approved A** (owner, 11 Nov) |
| 80-3 | **Recording in progress (pick one).** **A (recommended)** · the 300 pt pill stays up: two-level glyph (You / Others), `12:04 · Call`, `Q4 launch sync · Teams`, ⚑ Mark, Stop; live words in #76-1 A's two-line pill with `Others` / `You` · B · only a red timer in the menu bar + the menu. States on A: live off / on / paused for Home Assistant, Mark added, mic quiet, **Others are silent → Fix**, **Call ended? Keep / Stop** (auto-stop after 2 min), uploading, transcribing → Open, upload failed (kept, Retry). Images `p80-3-mac-recording-options-*`, `p80-3S-mac-recording-states-*`. | M · high | awaiting | **approved A** (owner, 11 Nov) |
| 80-4 | **Mac menu**: `Record a Call` + `✓ Ask to Record Calls` after Ask Assistant; recording: `● Recording call · 12:04` + event, Add Mark, ✓ Show Live Words, Stop Recording Call, dictation items disabled; `Calls Not Uploaded (1) ›` → Retry Upload · Show in Finder · Delete Recording…. No Recent Calls list. Images `p80-4-mac-menu-*`. | S · medium | awaiting | **approved** (owner, 11 Nov; no Recent calls list on the Mac) |
| 80-5 | **Mac Permissions: “For calls” group** — System Audio Recording (— Asked at your first call / ✓ Allowed / ⚠ Others were silent + Open System Settings) and Calendars (— Off / ✓ Allowed / ⚠ Not allowed + Open System Settings). Images `p80-5-mac-permissions-*`, `p80-5S-mac-permission-states-*`. | S · high | awaiting | **approved** (owner, 11 Nov) |
| 80-6 | **Mac Settings for calls (pick one).** **A (recommended)** · its own **Calls** page after Recording: Record calls (Ask to record calls, Call audio *Only the meeting app* / *Everything this Mac plays*, Live words, When the call ends), Meeting apps (per-app switch; off = never), Calendar (Apple Calendar picker, Console calendars ↗) · B · a Calls group at the end of Recording. Images `p80-6-mac-settings-calls-*`. | M · medium | awaiting | **approved A** (owner, 11 Nov; page named "Calls"; call audio default "Only the meeting app", other choice "Everything this Mac plays") |
| 80-7 | **Console Dictation card: `Calls` row** after Live preview (`On` / `Off` / `Others silent` / `Not in this version` + one line + How this works) and a `System Audio Recording` line under Permissions. Images `p80-7-*`, `p80-7S-states-*`. | S · medium | awaiting | **approved** (owner, 11 Nov) |
| 80-8 | **Connections → Calendars** tile (`● 4 connected`) + card: Add calendar link (one primary); Connected (Microsoft 365 *Work* + Teams line, ICS *Personal* `Internet`, ICS *Family* `Home network`, Apple Calendar *On the Mac*), Sign in (Google); add-link form incl. the home-network line + **Add home-network link**, the not-a-calendar error, empty state. Images `p80-8-*`, `p80-8S-states-*`. | M · high | awaiting | **approved** (owner, 11 Nov) |
| 80-9 | **Calendar sign-in flows** inside the card: Microsoft device code (code, steps, waiting), signed in (+ Teams needs admin OK), Teams admin-approval steps, Google waiting, Google paste-the-address fallback, Sign in again. Images `p80-9-*`, `p80-9S-states-*`. | M · medium | awaiting | **approved** (owner, 11 Nov) |
| 80-10 | **A meeting on the job page (pick one).** **A (recommended)** · event title as the heading (file name as tooltip), `📅 Tue 10 Nov 10:00–10:45 · Teams` in the meta line, an Attendees strip (initials, name, talk time / silent / declined, + Add) + `Work calendar · matched automatically · Change event` · B · a separate Meeting box (Event, When, Platform, Attendees). States on A: matched, two events overlap → pick one, no event → Link to an event…, + Add someone. Images `p80-10-*`, `p80-10S-states-*`. | M · high | awaiting | **approved B** (owner, 11 Nov: "do B" — a separate Meeting box under the header, with Change event / Unlink; overrides the A recommendation) |
| 80-11 | **Attendee names → speakers (pick a place).** **A (recommended)** · a review panel at the top of Transcript (You → You; Speaker 1 → Alex Example *Sure* 78 %; Speaker 2 → Sam Sample; Speaker 3 *Not sure* → Choose…; silent Riley Test), **Apply 2 names**, Applied + Undo; without P4 a *likely Alex Example* hint on Others lines · B · inside P4's Speakers tab (#78). Writes through P4's rename. Images `p80-11-*`, `p80-11S-states-*`. | M · high | awaiting | **approved A** (owner, 11 Nov) |
| 80-12 | **Import the meeting's transcript**: an entry strip above the lines; dialog (.vtt / .docx / .txt ≤ 10 MB, “only adds names and times”); found 4 names, lined up +38 s → Review names; file without names; later straight from Teams (organiser only: Attendance / Transcript / Recording). Images `p80-12-*`, `p80-12S-states-*`. | M · medium | awaiting | **approved** (owner, 11 Nov) |
| 80-13 | **Action items tab (pick one)** right after Transcript, with a count. **A (recommended)** · checklist: text, assignee pill, due chip / + Due date, ▶ time ref, ⋯; *Get from Meeting notes* + **Add item**; `▸ 1 done` · B · a table (#, Action, Owner, Due, Time, Done). States on A: list, assignee picker (Me, attendees, Unassigned · said “Morgan”, + Add Morgan as an attendee…), empty with / without Meeting notes. Images `p80-13-*`, `p80-13S-states-*`. | M · high | awaiting | **approved A** (owner, 11 Nov; tab right after Transcript) |
| 80-14 | **History**: the meeting title on the row (`Teams · 5 attendees · 4 open action items · <file>` under it), Source `Meeting` + filter option. Images `p80-14-*`. | S · medium | awaiting | **approved** (owner, 11 Nov) |
| 80-15 | **Cloud note on a meeting job**: *Transcribed by Groq (cloud). The call audio left this machine. Attendee names, emails and the calendar stayed here.* + Run on This Mac. Images `p80-15-*`. | S · medium | awaiting | **approved** (owner, 11 Nov) — **owner change: the "Run on This Mac" button text is not fixed: it names the local default worker / host it will actually run on (e.g. "Run on This Mac" on the Mac, "Run on GPU worker (this machine)" or the worker's name on the laptop, "Run locally" if ambiguous); applies everywhere the P6 "Run on This Mac" action appears (cloud job cards, failed/rate-limited cards)** |

Open questions: (1) 80-1 A, B or C? (2) 80-2 A or B? (3) 80-3 A or B? (4) 80-6 A or B — and the page name *Calls* (proposed) or *Meetings*?
(5) 80-10 A or B? (6) 80-11 A or B? (7) 80-13 A or B — and the tab right after Transcript (proposed) or after Summary? (8) Call audio default
*Only the meeting app* (plan Q3) — keep *Everything this Mac plays* as the only other choice? (9) No “Recent calls” list on the Mac (the console has
them; failed uploads get their own item) — OK? (10) Cross-meeting “open action items” view: wait for P9 Notes (proposed) or a History filter now?

## #78 — P4 Speakers — 11 Nov — **all 15 approved by the owner 11 Nov** (78-1 C bubbles; 78-7 A; 78-11 C own People page; others as drawn)
Plan `docs/plans/P4-SPEAKERS-PLAN.md` (owner answers 10 Nov: all 12 recommendations; People & voices placement = this review, all three drawn).
Spec + build checklist `mockups/p78-speakers.md`, prototype `changes/78-speakers.js`, captures `review-out/p78/` (`tools/p78-review.cjs`,
sample `tools/p78-sample.cjs`). Base = the current web source (#71 d + #72–#77 built) in a `VITE_MOCK=1` Vite in Docker (`p78-mockvite`, :5178),
read-only; 2560×1440 + 390×844, 2×, light + dark. Names, lines, scores, voices and Home Assistant requests are **[sample]** (an invented
garden-committee meeting and supplier call). **After the owner chose 78-1 = C (11 Nov), every image that shows transcript lines (78-2, 78-3, 78-4, 78-5, 78-6, 78-7, 78-9, 78-13) was re-captured with 78-1 C on BOTH sides**, so only the named change differs; 78-12 is drawn on the People page (78-11 C) with Notes (#79) in the nav; 78-8, 78-10, 78-11, 78-14, 78-15 show no transcript lines and stay on today's base.
Design only: nothing built or committed. Recommended order: 78-1 → 78-2 → 78-3 → 78-4 → 78-5 → 78-6 → 78-7 → 78-8 → 78-9 → 78-10 → 78-11 → 78-12 → 78-13 → 78-14 → 78-15.

| # | Change | Effort · impact | Decision | Owner's note |
|---|---|---|---|---|
| 78-1 | **Speaker labels + colours (pick one).** **A (recommended)** · a name chip where the speaker changes, a 3 px colour bar on their next lines · B · a name column (no pills) · C · chat bubbles (You right). 8-slot palette, You keeps primary blue; text 5.6–13.6:1. Images `p78-1-*`. | M · high | awaiting | **approved C** (owner, 11 Nov: "option C" — chat bubbles, You on the right; overrides the A recommendation) |
| 78-2 | **Name a speaker** (on C): click the name on top of a bubble group → popover (phone: sheet) — Name + people list (`+ New person`), This is me, Remember this voice, Merge with…, one Save; renames every line at once. Images `p78-2-*`. | M · high | awaiting | **approved** (owner, 11 Nov; a typed new name creates a person in People without a voice) |
| 78-3 | **Remember this voice — consent**: modal with what a voiceprint is, three ✓ lines, required "<name> agreed" tick, Remember voice; states short form, This is me, too short, remembered toast (+ older recordings matched). Images `p78-3-*`, `p78-3S-*`. | S · high | awaiting | **approved** (owner, 11 Nov) |
| 78-4 | **Change one line's speaker** (on C): a small ▾ on the bubble (hover / focus) → "This line" radio menu + New speaker + Rename…; moved lines tagged `moved`. Images `p78-4-*`. | S · medium | awaiting | **approved** (owner, 11 Nov) |
| 78-5 | **Speakers tab** after Transcript (count chip): speaker, recognised %/named by you, talk-time bar, lines, Remember voice, Play, Rename, ⋯ Merge; Re-run speakers ▾ (how many people, renames kept); states running, failed, audio deleted, < 1 min, one voice. Images `p78-5-*`, `p78-5S-*`. | M · high | awaiting | **approved** (owner, 11 Nov; tab right after Transcript; "86% match" shown; under 1 min → "Find speakers" in Re-run ▾) |
| 78-6 | **While finding speakers**: job is Done at once; a quiet "Finding speakers…" strip under the toolbar + dot on the Speakers tab; queued, failed (Try again), done, skipped. Images `p78-6-*`, `p78-6S-*`. | S · medium | awaiting | **approved** (owner, 11 Nov) |
| 78-7 | **Calls: Others split into people (pick one).** **A (recommended)** · You · Speaker 1 · Speaker 2 · B · You · Others 1 · Others 2. Images `p78-7-*`. | S · high | awaiting | **approved A** (owner, 11 Nov; "Speaker 1, 2") |
| 78-8 | **"Several people at this mic"**: Options → Source Mic + call audio → a "Your side" tick; the same tick in the call's Re-run popover. Images `p78-8-*`, `p78-8S-*`. | S · medium | awaiting | **approved** (owner, 11 Nov; per recording, not a remembered default) |
| 78-9 | **Call echo hidden**: echo lines leave the list, one dashed note "3 lines hidden as call echo … Show them", `Hidden lines: 3 (show)`; shown = dimmed `hidden · echo`; switched-off note. Images `p78-9-*`, `p78-9S-*`. | S · high | awaiting | **approved** (owner, 11 Nov) |
| 78-10 | **Transcription defaults**: switch rows **Find speakers** (on; > 1 min; not API/dictation/HA) and **Hide call echo** (on); tile "· speakers on". Images `p78-10-*`. | S · medium | awaiting | **approved** (owner, 11 Nov) |
| 78-11 | **People & voices placement (pick one).** A · Storage & access, fifth tile · **B (recommended)** · Dictionary tab, second tile · C · own sidebar page "People" (+ 6th phone tab). Section: Add person, rows with Recordings / Home Assistant switches + Details ▾, Forget all voices danger row, local-only footer. Images `p78-11-*`. | S · high | awaiting | **approved C** (owner, 11 Nov: "C" — its own "People" page in the sidebar; overrides B. Phone: 6 tabs — use the scrolling tab row (as 79 proposed) or put People under a More tab; decide in build within #71 patterns) |
| 78-12 | **A person** (re-captured 11 Nov on 78-11 C: the People page, sidebar People selected, Notes (#79) in the nav on both sides): voices (source, date, length, Play, Remove), Record a voice sample…, Find in past recordings, Rename, Delete person…, consent date; states record dialog, found, Forget all confirm with counts, after forgetting, empty. Images `p78-12-*`, `p78-12S-*`. | M · high | awaiting | **approved** (owner, 11 Nov; on the 78-11 C People page; phone tab bar becomes a scrolling row with Notes + People) |
| 78-12T | **Navigation with Notes + People** (follows 79-1 and 78-11 C, both approved): sidebar `Transcribe · History · Notes · Dictation · People` + `System · API`; the phone tab bar keeps one row of 7 tabs that **scrolls sideways** (as #79 proposed), edges fade, the open tab is scrolled into view. Images `p78-12T-nav-notes-people-*`, `p78-12TS-states-*` (row at its start). | S · medium | awaiting | |
| 78-13 | **Names in exports**: Copy text (names at each change) · Copy with timestamps and speakers (uploads too); txt/srt/vtt/json and documents carry names. Images `p78-13-*`, `p78-13S-*`. | S · medium | awaiting | **approved** (owner, 11 Nov) |
| 78-14 | **History**: speaker chip on each search hit + an "Anyone" person filter. Images `p78-14-*`. | S · low | awaiting | **approved** (owner, 11 Nov) |
| 78-15 | **Home Assistant Last requests**: `Speaker (a guess)` column (name + match %, "not sure", –) + one hint line (never a lock; HA doesn't receive it). Images `p78-15-*`. | S · low | awaiting | **approved** (owner, 11 Nov) |

Open questions: (1) ~~78-1~~ answered: C. (2) 78-7 "Speaker 1" or "Others 1"? (3) A typed new name creates a person without a voice (proposed) or stays a
label for that recording only? (4) 78-11 A, B or C — with B, a one-click "Add to Dictionary" for a person's name (proposed, not automatic)?
(5) Speakers tab right after Transcript (proposed) or before Summary? (6) Recordings under 1 minute: `Find speakers` in the job's Re-run ▾ menu
(proposed) or always show the Speakers tab? (7) "Several people at this mic" per recording only (proposed) or a remembered default?
(8) Show the match as "86% match" (proposed) or only "Recognised"?

## #79 — P9 Notes & Collaboration — 11 Nov — **all approved by the owner 11 Nov** (79-1M A+B mix; 79-2 A; 79-3 A; 79-5 A; 79-6 A; 79-8 A; 79-13 A; 79-16 chat added)
Plan `docs/plans/P9-NOTES-PLAN.md` (owner, 10 Nov: "agreed on all" — auto note per finished console recording, notes without audio, note page = transcript page + two tabs (both shown), 20 versions, cloud note enough, summary in the recording's language + English switch, Share = export, email Copy / mail app / Gmail, one Inbox note from the Mac, consent wording approved here). Spec + build checklist `mockups/p79-notes.md`, prototype `changes/79-notes.js` (console 79-1..79-12), captures `review-out/p79/` (`tools/p79-review.cjs` console, `tools/p79-mac.cjs` Mac, `tools/p79-probe.cjs`). Console base = the current web source (#71 d + #72–#77 built) in a `VITE_MOCK=1` Vite in Docker (`p79-mockvite`, :5179), read-only, 2560×1440 + 390×844, 2×, light + dark (0 px page overflow). Mac CURRENT = the installed app's `--render-p75` renders + a `StatusMenu.swift` facsimile; NEW = only the named part drawn. Every note, name, text, summary, question, email and Arabic line is **[sample]**. 79-3/5/6/7 are drawn on 79-2 A, 79-9 and 79-16b on 79-1M (labelled BASE on both sides); transcript lines (79-1Mb, 79-2, 79-3, 79-7, 79-16a) on 78-1 C bubbles on both sides; 79-4 in today's Summary tab. Design only: nothing built or committed.
Recommended order: 79-2 → 79-1 → 79-4 → 79-3 → 79-5 → 79-8 → 79-10 → 79-12 → 79-6 → 79-7 → 79-9 → 79-11 → 79-13 → 79-15 → 79-14.

| # | Change | Effort · impact | Decision | Owner's note |
|---|---|---|---|---|
| 79-1 | **Notes sidebar item + workspace (pick one).** Sidebar `Transcribe · History · Notes · Dictation`; phone tabs 6, one scrolling row. A · three panes (folders · list · preview) · **B (recommended)** · folders column + list, a note opens its page (phone: `All notes · 10 ▾` + list) · C · one list + folder chips. Rows: pin, title, date, preview, chips (folder · ♫ duration / Text only · Summary / Out of date / Writing · source). States: empty, folder ⋯ (Rename, Delete folder → move notes), Trash (30 days, Restore), loading. Images `p79-1-*`, `p79-1S-*`. | M · high | awaiting | **approved A** (owner, 11 Nov: "do A" — three panes: folders · list · preview of the open note, with Open note; overrides the B recommendation) → **superseded by 79-1M (A+B mix), approved 11 Nov** |
| 79-1M | **Owner's mix of A and B (asked 11 Nov, after "do A")**: ≥ 1600 px window = A's three panes (folders · list · read-only preview of the selected note: purpose, next steps with owner chips, outcomes, your text) + **Open note** (or double-click the row) → the full note page (79-2 A); below 1600 px (e.g. a 1280 px window) = B's two panes, a click opens the note page; phone = list → note page. The note bar gets **← Notes** (phone: "←" only), returning to the same folder, scroll position and selection; the note page opens on the tab used last (default Your notes). Note page drawn on 78-1 C bubbles. Images `p79-1M-notes-mix-{desktop,laptop,phone}-*` (+ `-zoom-`), `p79-1MS-states-*`, `p79-1Mb-notes-mix-note-page-*`. | M · high | awaiting | **approved** (owner, 11 Nov: "yes approve" — replaces the plain A on 79-1) |
| 79-2 | **Note page (pick one).** **A (recommended)** · the transcript page + a note bar (folder ▾ · title · pin · Share · ⋯) + tabs `Transcript · Your notes · AI Summary · Compare models · Clean up`; from Notes it opens on Your notes and lights Notes; KPI cards kept; no-audio note = `Your notes · AI Summary` only; recording deleted = note kept · B · its own page (Your notes \| AI summary, the recording below, Compare/Clean up via a link). Images `p79-2-*`, `p79-2S-*`. | M · high | awaiting | **approved A** (owner, 11 Nov) |
| 79-3 | **Your notes editor (pick one).** **A (recommended)** · light rich editor (H, B, I, list, checklist, link; stored as Markdown), `● Saved 14:02`, Versions · 12, Marks from the recording below · B · Markdown + Write/Preview. States: saving, changed in another tab (Show theirs / Keep mine), couldn't save (kept, retries), versions list + Restore, empty. Images `p79-3-*`, `p79-3S-*`. | M · high | awaiting | **approved A** (owner, 11 Nov) |
| 79-4 | **AI Summary** replaces the disabled placeholder: meta (model · local/cloud · time · inputs), Copy ▾, Regenerate; Purpose · Key subjects · Major outcomes / decisions · Immediate next steps (owner chips) · Discussion, `[MM:SS]` chips seek the player; footer "check it against the transcript" + flags. States: not written, writing (part 2 of 4, Cancel), out of date, failed (old kept), flags, cloud (+ "leaves this machine" note before the first run), Arabic + `العربية \| English` switch, no text model. Images `p79-4-*`, `p79-4S-*`. | M · high | awaiting | **approved** (owner, 11 Nov) |
| 79-5 | **Ask your note (pick one).** **A (recommended)** · 420 px card beside the summary: question, answer with cites, cited lines (`Your notes` / `[00:03]`), "Not in this note", earlier questions · B · Ask button in the note bar → drawer. States: empty, answering, no text model. Images `p79-5-*`, `p79-5S-*`. | M · medium | awaiting | **approved A** (owner, 11 Nov: "yes" to the recommendation — a column beside the summary) |
| 79-6 | **Follow-up email (pick one).** **A (recommended)** · dialog: Tone Formal/Casual, To (never filled by the app), Subject, Body, "Nothing is sent by this app", Rewrite · Open in mail app · Open in Gmail ↗ · **Copy** · B · panel above the summary. States: casual, writing, too long for a link. Images `p79-6-*`, `p79-6S-*`. | S · medium | awaiting | **approved A** (owner, 11 Nov) |
| 79-7 | **Share → Export** dialog: PDF / HTML / Markdown · Your notes · AI summary · Transcript (+ timestamps) · Audio disabled ("never in an export") · keep a copy in ~/Downloads/whisper-asr/ · "nothing is uploaded; links later, off by default". States: making, downloaded, PDF failed, Markdown. Images `p79-7-*`, `p79-7S-*`. | S · medium | awaiting | **approved** (owner, 11 Nov) |
| 79-8 | **Consent notice (pick one) + wording.** **A (recommended)** · one-time dialog on the first console Record of call audio or Live · B · the text inside the Record ▾ menu, call audio waits for "I understand". EN "Recording other people? Tell everyone on the call or in the room that you're recording, and get their OK before you start. Recording laws differ by country and state — in some places everyone has to agree. A reminder, not legal advice. Shown once; dictation never asks. [I understand — start recording]" + Arabic. After: one line under Record; Transcription defaults → Recording notice · Show it again. Images `p79-8-*`, `p79-8S-*`. | S · high | awaiting | **approved A** (owner, 11 Nov: "yes" to the recommendation — one-time dialog; shown for call audio and Live only, never dictation; wording as drawn (EN + AR); reused by 80-2) |
| 79-9 | **Notes search**: your text by words + what was said in each note's recording, grouped per note with kind labels (Your notes · Transcript [MM:SS] · Summary · Title). Images `p79-9-*`. | S · medium | awaiting | **approved** (owner, 11 Nov) |
| 79-10 | **History ↔ Notes**: `▤ Note · <title>` under the file name; a recording without a note → Your notes tab "Not in Notes yet · Add to notes [Meetings ▾]". Images `p79-10-*`, `p79-10S-*`. | S · medium | awaiting | **approved** (owner, 11 Nov) |
| 79-11 | **Clear all history**: an unticked "Also delete notes" box; description says notes are kept. Images `p79-11-*`. | S · medium | awaiting | **approved** (owner, 11 Nov) |
| 79-12 | **Notes tile** in Storage & access: Note for each recording (switch, on), Trash 30 days, Open Notes. States: off. Images `p79-12-*`, `p79-12S-*`. | S · medium | awaiting | **approved** (owner, 11 Nov) |
| 79-13 | **Mac: send a dictation to Notes (pick one).** **A (recommended)** · "Add Last Dictation to Notes" after Copy Last Transcript → pill "Added to Notes · Inbox · Personal [Open]" · B · hold ⌥ in Recent Dictations. Images `p79-13-mac-add-to-notes-*`. | S · medium | awaiting | **approved A** (owner, 11 Nov) |
| 79-14 | **Mac: Open Notes** under Open Whisper ASR. Images `p79-14-mac-open-notes-*`. | S · low | awaiting | **approved** (owner, 11 Nov) |
| 79-15 | **Mac assistant "add to my notes"** on the #75 answer card: added (Undo · Open Note · Done), model-picked asks first (Cancel · Add), Arabic, older server (Try Again · Copy). Today: "I can't do that". Images `p79-15-mac-assistant-add-to-notes-*`. | S · medium | awaiting | **approved** (owner, 11 Nov) |
| 79-16 | **Chat with your notes** (owner addition 11 Nov): on the note page the Ask panel keeps a conversation (follow-ups, saved thread); on the Notes page a Chat box over all notes / the selected folder with citations to note + [MM:SS]; "I couldn't find that" state; cloud note. Images `p79-16a-chat-this-note-*`, `p79-16aS-states-*` (note page: thread, follow-ups with context, saved chats ▾, + New chat; states could not find, answering, saved chats, cloud), `p79-16b-chat-all-notes-*`, `p79-16bS-states-*` (Notes page: Chat button; ≥ 1600 px the right pane switches Preview | Chat, narrower/phone a side sheet; scope All notes ▾ / folder; cites note + [MM:SS]; states could not find, folder scope, cloud). | M · high | awaiting | **approved** (owner, 11 Nov; across-notes chats saved too) |

Open questions: (1) 79-1 A, B or C? (2) 79-2 A or B? (3) 79-3 A or B? (4) 79-5 A or B? (5) 79-6 A or B? (6) 79-8 A or B — and approve the EN/AR wording, or edit it. (7) Consent trigger: only call audio and Live (plan), or also the first mic-only Record (a meeting in a room records others too)? Proposed: call audio + Live. (8) 79-13 A or B? (9) Phone: six tabs in one scrolling row (proposed) or move API under System on phones? (10) No-audio notes keep the KPI cards at the top (proposed, as the transcript page) — OK?

**Designer, 11 Nov (after 78-11 = C):** 78-12 re-captured on the People page; new 78-12T for the 7-item nav (phone row scrolls). Placement-dependent wording updated to "the People page": 78-3's consent notice and too-short state (re-captured) and 78-15's hint line (re-captured). 78-14 (History filter) does not depend on placement.

## P12 — Linux mini app toolkit (exploration, 11 Nov)

| # | Change | Decision |
|---|---|---|
| P12-1 | Linux mini app toolkit: GTK 3 (today) vs GTK 4 + libadwaita vs Qt 6 + Kirigami (grid `p12-toolkit-compare-*`, old-vs-new `mini-gtk4-*`) | **GTK 4 + libadwaita** (owner, 11 Nov: "this looks way better than gtk3"). Build after P8.1. |
| P12-2 | GTK 4 mini app design, 8 surfaces (`p12-gtk4-mini-app.html`, `mini-gtk4-*`) | **approved as drawn** (owner, 11 Nov): settings apply at once (no Apply), History in the mini app, libadwaita look on Plasma OK. **GNOME support dropped for now** (owner, 11 Nov, later): KDE Plasma 6 only; the GNOME pill panel in `mini-gtk4-pill-*` is not built. Built by LAPTOP-B after it tests the Mac's pushes. |

**Item 6 build, owner 11 Nov:** 77-9 window 4 — the certificate window opened after a take keeps "Trust This Server" disabled for 1 s (stray-Return safety; from Settings it is as approved): **approved**. 77-12 pill-5 "Certificate changed · nothing recorded · review it" and pill-6 "Password not sent · nothing recorded · not encrypted": awaiting.

**Linux P8.1 (owner, 11 Nov):** (1) per-site tone on Linux reads the browser window title (browsers only, never logged, only the site key sent) — **keep**. (2) Linux tray "Recent dictations" rows stay **without the dictated words** (W5: the tray menu is readable by every process in the session); the full text lives in History (console, and the GTK 4 app's History page in P12).
**P12 GTK 4 part 1 (owner, 11 Nov):** when the GTK 3 app is retired, the GTK 4 app takes over its app id, launcher name and autostart entry (until then it runs beside it as `com.whisperasr.Dictate.Gtk4`). Built deviations shown to the owner, not separately answered: Clean Up → Style is a drop-down (six tone styles), Text model read-only with a console link.

**Renamed (owner, 11 Nov):** the Linux mini app GTK 4 work (P12-1, P12-2 and "P12 GTK 4 part 1" above, file names `p12-*`) is phase **P8.2**. P12 is again only the parked console desktop app; if it is built, its Linux side uses GTK 4 + libadwaita.
**P8.2 part 2 (owner, 11 Nov):** the done pill reads **"Pasted · cleaned up"** (as the approved mockup) when the text was pasted; "Replaced · Ctrl+Z to undo" must not be cut off.
**Revoke must cut a device off (owner, 11 Nov evening, "do both"):** (A) a revoked/unknown `wak_` key is refused (401 "Sign-in refused — pair again") even on an open server; requests with no key still work there. (B) the laptop turns on **Require a key for /v1** (setting, done on the laptop console). Clients without a key (e.g. Chapper TTS) then need their own API key.

**A87 Names from introductions (owner, 12 Nov: "yes add it"):** P4 stage S4b — the text model suggests a speaker's name from a self-introduction; shown on the speaker chip as a suggestion with Use / Dismiss (uses the approved #78 chip and rename; a quick CURRENT vs NEW only if the chip needs a new state).

**P4 build decisions (owner, 12 Nov: "approved"):** (1) S3 adds a quiet strip on recordings skipped for no speaker engine — "Speakers not looked for · the speaker engine isn't installed on this server yet. The transcript is fine." — **kept**. (2) 78-9: with "Hide call echo" off, the "Call echo isn't hidden" note shows **only on calls where echo was actually found** (not on every call).
**A87 real-model run (owner, 13 Nov: "yes"):** one run of names-from-introductions on the owner's local text model (free, local) on LUP-692, after the P4 engine + S4b are live.
**A87 cloud (owner, 13 Nov):** names from introductions may use the owner's cloud text model automatically after every speaker run, **only while the existing "cloud allowed" setting is on** (one small paid request per recording; transcript excerpt goes to that provider). Local models are used as before; never cloud when cloud is not allowed.

## #81 — System → Text & documents vs Storage & access — approved 13 Nov (option A, built and live e7a7d96)
Owner, 13 Nov: "I did not even know which is which" (Text model vs Documents); "check the Storage & access tab". Spec `mockups/p81-text-and-access-spec.md`, change `changes/81-text-docs.js`, images `review-out/p81/p81-{nav,keys,storage,nokey}-*`.

| # | Change | Effort · impact | Status | Owner |
|---|---|---|---|---|
| 81-1 | **Where the provider keys live (pick one).** **A (recommended)** · stay on Text & documents in their own group: Wording (Text model, Tone per app) · Cloud (Cloud AI) · Documents (Prompts); Storage & access unchanged; no route changes. **B** · move to Storage & access after API keys (5 tiles); `?tab=text&sec=documents`, `?tab=docs`, `?providers` and the assistant's action path redirect to `storage/documents`. | S (A) / M (B) · high | proposed | |
| 81-2 | **Rename the keys card.** Tile "Documents" → **Cloud AI** (chip "2 keyed" → "2 keys"); card "Document generation" → **Cloud AI providers**, note "API keys for Claude, OpenAI and others · used by the Text model (Cloud) and Generate documents"; radio "Default" → **For docs**; footer says text also goes out when the Text model is on Cloud. "API keys" (per-client) keeps its name. | S · high | proposed | |
| 81-3 | **Text model note** "cleans up and translates a transcript" → "clean-up · translation · edit by voice · assistant · summaries · speaker names". | S · medium | proposed | |
| 81-4 | **Hints name real places.** "System → Wording" → "System → Text model", "System → Providers" → "System → Cloud AI", "Open Wording" → "Open Text model", "Open Providers" → "Open Cloud AI" (web + server messages; full list in the spec). | S · medium | proposed | |

**#81 owner decisions (13 Nov, "agreed, do as you recommend"):** 81-1 **A** (keys stay on Text & documents in their own "Cloud" group; Storage & access unchanged) · 81-2 **approved** ("Cloud AI" tile / "Cloud AI providers" card; radio "For docs") · 81-3 **approved** · 81-4 **approved**, including the Mac/Linux dictation messages ("pick one in Settings → Wording" → "System → Text model"; Mac tests + testdata updated, app reinstalled). Developer docstrings: only user-visible text changes.

**P9 build questions (owner, 13 Nov; docs/plans/P9-BUILD-PLAN.md "Open questions"):** Q1 **keep both** summaries (recording language + English, one run each, switching back is free) · Q2 `#/note/{id}` for a note without a recording (same page, no job header) **approved** · Q3 **A61 resume recording IN this build** (owner chose this over "later") → needs a #82 mockup + owner yes before its stage is built; the other stages don't wait for it · Q4 50 chats per note and 50 for the workspace, oldest dropped **approved** · Q5 "Write summary" on a recording without a note creates the note in Meetings first **approved** · Q6 **one real local-model run** (LM Studio, free, no cloud) of summary + chat before the owner test **approved** · Q7 Mac "Add Last Dictation to Notes" always enabled, a 404 shows the "older server" pill **approved**.

## #82 — Resume a recording into the same note (A61, P9 stage S8) — approved 13 Nov (all nine; builds in P9 S8)
Owner, 13 Nov (P9 build Q3): A61 is in the P9 build and needs a design first. Spec + build checklist `mockups/p82-resume-recording-spec.md`, prototype `changes/82-resume.js` (injected after `changes/79-notes.js`), mockup `mockups/p82-resume-recording.html`, captures `review-out/p82/` (`tools/p82-review.cjs`). P9 is not built: CURRENT = the approved #79 note page drawn on the VITE_MOCK preview (78-1 C bubbles); 2560×1440 + 390×844, 2×, light + dark. All note data **[sample]**. Left out: Mac/Linux mini app (P5), a note picker on Transcribe, merging speakers across parts, reordering parts, per-part summaries. Recommended order: 82-3 → 82-1 → 82-2 → 82-4 → 82-5 → 82-8 → 82-6 → 82-7 → 82-9.

| # | Change | Effort · impact | Status | Owner |
|---|---|---|---|---|
| 82-1 | **Record more** on the note bar (left of Share, also in ⋯) → Transcribe set to this note. Images `p82-1-record-more-*`. | S · high | **approved** (owner 13 Nov) | |
| 82-2 | **Transcribe target chip** "Goes into note **Thursday standup** as part 2 · the next recording, upload or link only · ✕ Don't add" above Record / Upload / From a link; `#/transcribe?note=<id>`; job create gets `note_id`. Images `p82-2-transcribe-target-*`. | S · high | **approved** incl. upload + link (owner 13 Nov) | |
| 82-3 | **A note with several parts (pick one).** **A (recommended)** · a Parts row under the note bar (≥ 2 parts): `PARTS 2 · 24:16 [1 date len ⋯] [2 …]`, the selected part is the page's recording (header, player, Compare, Clean up unchanged) · **B** · one merged Transcript with part dividers and one player. States: part 2 selected, recording, transcribing. Images `p82-3-parts-*`, `p82-3S-states-*`. | M (A) / L (B) · high | **approved A** (owner 13 Nov, "yes") | |
| 82-4 | **One AI summary for the whole note**: meta "… and 2 parts (24 min)", links `P1 00:09` / `P2 00:15` (also chat cites, search hits), a part added/removed → Out of date with the reason + Regenerate (never automatic). Images `p82-4-summary-across-parts-*`, `p82-4S-states-*`. | S · high | **approved**; mixed languages → summary in part 1's language (owner 13 Nov) | |
| 82-5 | **Part ⋯ menu + edges**: Open part · Show in History · Remove from this note… (recording stays in History, no note) · Delete recording…; states remove confirm, audio deleted (retention), a part's recording deleted (others renumber), last part gone → 79-2 "recording deleted". Images `p82-5-part-menu-edges-*`, `p82-5S-states-*`. | S · medium | **approved**; a removed part stays in History without a note (owner 13 Nov) | |
| 82-6 | **Notes list / preview / History show parts**: `24:16 · 2 parts`, History `Note · Thursday standup · part 1 of 2`. Images `p82-6-notes-list-parts-*`, `p82-6S-states-*`. | S · medium | **approved** (owner 13 Nov, "approve the rest") | |
| 82-7 | **Speakers across parts**: found per part (P4), remembered voices named in every part, one info line on parts ≥ 2; unnamed shown as "Speaker 3 (part 2)" in summary/chat. Images `p82-7-speakers-across-parts-*`. | S · medium | **approved** (owner 13 Nov, "approve the rest") | |
| 82-8 | **Consent when continuing**: no new dialog (79-8 once ever); with the 82-2 chip set the line reads "Recording others again? Tell everyone, including anyone who joined since." (+ AR). Images `p82-8-consent-resume-*`. | S · medium | **approved** (owner 13 Nov, "approve the rest") | |
| 82-9 | **Your notes: marks per part** (grouped, `P1 00:16`). Images `p82-9-marks-per-part-*`. | S · low | **approved** (owner 13 Nov, "approve the rest") | |

Open questions: (1) 82-3 A or B? (2) 82-2: next upload / link also into the note (proposed) or Record only? (3) 82-5: a removed part stays without a note (proposed) or gets its own note? (4) Mixed-language notes: summary language = the first part's (proposed)? (5) Mini app / Mac "record into a note" left out of P9 (P5) — OK?

**#82 owner decisions (13 Nov):** all nine approved — 82-3 **A** (Parts row) · 82-2 includes upload + link · 82-4 mixed-language note → summary in part 1's language · 82-5 a removed part stays in History without a note · 82-1, 82-6, 82-7, 82-8, 82-9 approved ("approve the rest as well", which also accepts the designer's recommendation to leave "record into a note" in the Mac/Linux mini app to P5, reusing 82-2's `note_id`). Builds as P9 stage S8 (A61); `POST /api/jobs` and `/api/live/sessions` gain optional `note_id` (contract first).

**79-13 modified (owner, 13 Nov, during M1):** the Mac pill after "Add Last Dictation to Notes" keeps an **[Undo]** button next to [Open] ("Added to Notes · Inbox · Personal [Undo] [Open]", 8 s; removes the entry if the note wasn't edited), like the 79-15 assistant card.

## #84 Auto-drafted My notes from the owner's own voice (owner, 16 Nov) — plan docs/plans/P9-AUTO-NOTES-PLAN.md
- Scope: owner chose **all three** — a "Draft from what I said" button on an empty My notes, an automatic draft after each recording, and the owner's to-dos as checkboxes.
- 84-Q1 Automatic draft: **on by default** (switch in Settings → Notes). Local model; cloud only while Cloud allowed is on.
- 84-Q2 My notes already has the owner's text (or part 2): **append "My to-dos" / "مهامي" at the end** (forced version, Undo works); the "What I said" section only goes into an empty note. Never rewrite the owner's text.
- 84-Q3 Owner voice = **only a real match (65%+)** or a manual "This is me"; "Maybe" 50–65% does not count (#83 still open separately).
- 84-1/84-2/84-3 mockups (button + states, drafted note with badge/Undo EN+AR, Notes tile switch): pending design-review.

### #84 UI — mockups 16 Nov — **approved 16 Nov (84-1, 84-2, 84-3)**
Spec + build checklist `mockups/p84-auto-draft-spec.md`, prototype `changes/84-auto-draft.js` (injected into the live console), captures `review-out/p84/` (`tools/p84-review.cjs`; 2560×1440 + 390×844, 2×, light + dark, read-only: non-GET aborted). CURRENT = the live app (the two empty notes are real); drafted/owner text, speaker numbers and % are **[sample]**; model name = the live text-model setting.

| # | Change | Effort · impact | Status | Owner |
|---|---|---|---|---|
| 84-1 | **Draft from what I said** strip above an empty Your notes editor (editor width): who you are + model/cloud line + primary button; states drafting (spinner, no cancel), failed (red, one line, Try again), not found × 4 each with its fix (no This is me → Open Speakers · no speakers → Find speakers · no 65 %+ match → Open Speakers · too little speech → no action). Images `p84-1-*`, `p84-1S-*`. | S · high | **approved** (owner, 16 Nov: "approve for the new design") | |
| 84-2 | **Drafted note**: violet-tinted strip "Drafted from what you said · not used by the AI summary until you edit it" + Undo; body `## What I said` + `## My to-dos` checkboxes (AR `ما قلته` / `مهامي`, RTL); append case "3 to-dos added at the end from what you said · model" + Undo (restores the version before). Images `p84-2-*`. | S · high | **approved** (owner, 16 Nov) | |
| 84-3 | **Notes tile**: row "Draft my notes automatically" (switch, on), one sub line; tile summary "a note per recording · drafts on · Trash 30 d". Images `p84-3-*`. | S · medium | **approved** (owner, 16 Nov: "consider approved for all") | |
| 84-4 | **Notes tile: Past recordings row** (under 84-3; one-time backfill + its status, owner 16 Nov: old recordings get drafts too, also when a note is added to an old recording or "This is me" changes). Idle `5 recordings where you speak have no draft yet` + `Draft notes for past recordings` (secondary, inline; full-width 44 px at 390) · running spinner `Drafting 2 of 5…` + `you can leave this page` (no button) · done ✓ `5 drafted · 3 skipped` + `Why 3 skipped?` disclosure (N you don't speak · N no speakers found → Re-run ▾ → Find speakers · N already had your writing → My to-dos only) · nothing to do ✓ `All past recordings are drafted` · no text model / cloud model with cloud off: one line + `Open Text model`. Prototype `changes/84-4-past.js`, captures `review-out/p84-4/` (`tools/p84-4-review.cjs`), counts **[sample]**. | S · medium | **approved** (owner, 16 Nov; stays usable as a manual one-time run while "Draft my notes automatically" is off) | |
- #84 small defaults (proposed with 84-1, owner "consider approved for all", 16 Nov): the "too little speech" strip is hidden (no-match strip still shows); no manual "Add my to-dos" button on written notes for now; `[MM:SS]` in a drafted note stays plain text. The "nobody is marked This is me" strip in the captures is sample — the owner's This is me is set.

## #83 "Maybe <name>? NN%" voice suggestion — **REJECTED** (owner, 16 Nov: "no lets not added since it will be low match"; first said yes, then changed his mind). Never reintroduce. Speakers under 65 % stay unnamed; name them by hand.
- When a saved person's voice scores 50–65 % against a speaker (under the 65 % auto-name bar), the speaker shows a hint `Maybe <name>? NN%` with **Yes** / **No**. Yes names the speaker (and strengthens that person's saved voice); No dismisses it for that speaker. Nothing is named without the click. A "Maybe" never counts as the owner's voice for #84 drafting (84-Q3). Mockup next (design-review), then build.
- **82 "Recording deleted" wording (owner, 16 Nov):** keep "Recording deleted" as is after removing the last part of a note. Closed.
- **#84 for old recordings (owner, 16 Nov: "the whole point … either for old recording or uploading new one or recording new one" → yes to all three):** (1) "Add to notes" on an old recording auto-drafts like a new one; (2) a one-time "Draft notes for past recordings" backfill in Settings → Notes (creates missing notes, re-matches the owner by stored speaker centroids — no audio needed — and drafts); (3) saving a voice / "This is me" later re-matches past speakers and drafts newly matched ones. Same rules: never overwrite, written notes get only the to-dos block, Undo. UI row 84-4 mockup pending.

## P5 build decisions (owner, 16 Nov: "approve to them all")
- **S6 meeting-notes prompt wording:** approved as proposed (Meeting line + <action_items> block for meeting jobs; owners written as attendee names, never emails; recorded items first, unchanged; non-meeting jobs byte-identical). Merge `p5-s6-proposal`, then check one real Document A output.
- **Phone pills/⋯/+ Add at 44 px** (spec §5) instead of the 24 px drawn in the approved #80 phone images: approved.
- **80-16 Web recorder: link to the calendar event happening now — option A (recommended)** approved: a strip above Record in the "Goes into note" style (event title, time, platform · calendar · invited, **Link**; linked → *Linked to …* + ✕ Unlink; overlapping events → *2 events now* · Link ▾; starts within 5 min → *starts in 4 min*; also under the timer while recording; no event → nothing). Never links on its own; a recovered recording does not keep a link it never confirmed (proposal defaults). Images `p80-16-*`, `p80-16R-*`, `p80-16S-*` (branch `p80-16-design`).
- Accepted deviations from the #80 images (QA + review): native speaker select, "(not in the file)", no "Remove the file", no action count in the empty state, "+ Add <name>" adds directly, Calendars card shows ICS rows only until S8/S9.

## #92 UI — P9.2 Connectors + note templates — mockups 16 Nov — **approved 17 Nov (92-1, 92-2, 92-3) on the review board, no notes or pins** (plan docs/plans/P9.2-CONNECTORS-PLAN.md)
Owner direction 16 Nov (recommended answers, may change later): Slack incoming webhook first, then GitHub issues, Linear built the same way; built-in templates 1:1 · Standup · Interview · Meeting, editable in Settings → Notes; the #84 auto-draft wins, a template is only applied when clicked on an empty note. Spec + build checklist `mockups/p92-connectors-spec.md`, prototype `changes/92-connectors.js`, captures `review-out/p92/` (`tools/p92-review.cjs`, `NOTE=<note-id>` optional; 2560×1440 + 390×844, 2×, light + dark; read-only). CURRENT = the live app; note text, connector names, repos, hints, results and issue numbers are **[sample]**, URLs are fakes. The approved #84-1 strip and #84-3 row are drawn on both sides where the live app can't show them (no recording / not deployed). Recommended order: 92-3 → 92-1 → 92-2 (templates need no backend).

| # | Change | Effort · impact | Status | Owner |
|---|---|---|---|---|
| 92-1 | **Connectors** tile + card in System → Connections (after LM Studio proxy), Cloud AI providers row layout: Slack webhook / GitHub / Linear rows with masked hint `••••x7Qa`, target, On switch, Test (`✓ ok · nothing posted`, `✓ 2 repos found`, `✗ key rejected`, testing), Edit, Remove; `+ Add connector ▾`; states empty, add Slack (masked, hint), not-a-webhook URL (Save off), edit GitHub (token kept, repo allowlist chips, label), remove confirm. Images `p92-1-*`, `p92-1S-*`. | M · high | **approved** (owner, 17 Nov) | |
| 92-2 | **Send** (↗) after Share on the note bar → dialog: To (+ Repo), What/From seg, exact preview (Slack message textarea with count; issue list with a checkbox + editable title per item), amber "leaves this machine … transcript and audio stay here" line, Send to Slack / Create N issues; states sending, posted (webhook: no link), issues created with links, partial 1 of 2 + Try the 1 left, failed (nothing posted) + Open Connectors, no connector yet; **Sent** log under Your notes. Images `p92-2-*`, `p92-2S-*`. | M · high | **approved** (owner, 17 Nov) | |
| 92-3 | **Templates**: chip row "Start from a template" (with #84: "Or start from a template") `1:1 Standup Interview Meeting` + Edit templates, between the #84 strip and an empty editor, hidden while a draft runs; click fills once (Arabic note → Arabic headings, RTL) + "1:1 template added" Undo strip; Notes tile **Templates** row (list, Built-in, Edit inline with Markdown + Reset to built-in, + New template). Images `p92-3-*`, `p92-3E-*`. | S · medium | **approved** (owner, 17 Nov) | |

## #93 — Cohere Transcribe 2 (CUDA worker, recordings only) — mockups 9 Dec — **approved by owner 11 Dec**
**Owner, 11 Dec:** "Yes the design is fine" (reviewed on the #93 page, 93-1 to 93-5). Also "Fine" to the choices made for them: Auto language voted on Turbo, translate → Large-v3, under 4 s → Turbo, dictionary ignored, call apps use the Final model, and a short mixed en/ar file goes whole to Cohere as Arabic (one language per 900 s chunk).
Owner, 9 Dec: add Cohere Transcribe 2 to the Linux CUDA worker for recordings only (uploads, meeting jobs), picked per job; Live, dictation and translation stay on Whisper; no word list, no translation, weak under 4 s; UI kept to the minimum ("a new row in the existing model list"). Prototype `changes/93-cohere.js` (injected into the live console), captures `review-out/p93-cohere/` (`tools/run.sh p93-review.cjs`; 2560×1440 + 390×844, 2×, light + dark; read-only, non-GET aborted). CURRENT = the live app; download figures are **[sample]**; the Model list is drawn open (a native list can't be captured). New text contrast (measured): name 4.97 / 7.93, licence 5.40 / 5.94, status 4.63–4.97 / 7.93–9.33, note 15.49 / 12.13 (light / dark) — all AA.

| # | Change | Effort · impact | Status | Owner |
|---|---|---|---|---|
| 93-1 | **System → Models**: row `cohere-transcribe-2` · `Cohere Transcribe 2`, 2.3 GB, `recordings · ~60× realtime` + licence `Cohere · Apache-2.0`, existing ModelRow states (not downloaded + Download · downloading + Cancel · installed + Remove from disk · in VRAM + Unload); after Parakeet v2; only when the worker lists it; no chip; never in the Final / Live radios. Images `93-1-*`, `93-1S-*`. | S · medium | **approved** | owner 11 Dec |
| 93-1b | Phone fix found while drawing 93-1: at 390 px the id truncated (`cohere-transcribe…`) and the name broke after "Transcribe". In the existing `@media (max-width: 760px)` block, `.mrow .mid:has(.ktag)` → `.mrow .mid` (wrap every row) + `.mrow .mnm { white-space: nowrap; }`. Other rows look the same (they fit on one line). | S · low | **approved** | owner 11 Dec |
| 93-2 | **Transcribe → Options → Model**: new optgroup `Recordings only` (last) with `Cohere Transcribe 2 (recordings)`; disabled `… · not downloaded` when not installed (same pattern as Parakeet). Only when the worker lists it. Images `93-2-*`. | S · medium | **approved** | owner 11 Dec |
| 93-3 | **Picked**: the existing "Dictionary not used" note: **Dictionary not used** — Cohere Transcribe 2 can't take a word list. Pick a Whisper model if names matter. Job page (copy only, no capture: the live jobs hold real content): `vocab_skipped = cohere_no_prompt` → existing strip **Dictionary not used** — Cohere Transcribe 2 can't take a word list.; the backend's `model_note` shown as one neutral `p57-strip` line, verbatim: `Too short for Cohere Transcribe 2 — transcribed with Turbo` / `Cohere Transcribe 2 can't translate — translated with Large-v3`. | S · medium | **approved** | owner 11 Dec |
| 93-6 | **Live radio + recorder Live segment offer Cohere like Turbo** (owner 11 Dec: "select it for live transcription same for turbo"; no mockup needed per owner). Same pattern as Final: shown only when the worker lists Cohere, disabled until downloaded (the Live segment says `Download Cohere Transcribe 2 first (System → Models)`); a stored Live pick survives a reload. With Live = Cohere, one neutral `p57-fb` note under the Live radios: `Live on Cohere: the language check and windows under 4 s use Turbo (needs Turbo downloaded); names & terms aren't used.` Supersedes 93-1's "never in the Final / Live radios". Images `93-6-*` (`tools/run.sh p93-final-ha.cjs` on the mock preview; captures light only, for the record (owner: no mockup needed for this addition)). | S · low | **approved** | owner 11 Dec |
| 93-7 | **HA listener engine card copy for Cohere**: "slower and weaker on short commands" → "recommended · fewest made-up words · about 0.75 s" (owner 12 Dec: Cohere "hallucinates way less than the others" on HA commands, "so far the best one"; "Yes please"). Copy only; new listeners are not auto-switched, existing listeners unchanged. | S · medium | **approved** | owner 12 Dec |
| 93-8 | **New English HA listeners start on Cohere**: the `assist_en` preset and a blank English listener pick Cohere Transcribe 2 when the default worker lists it (else Large-v3 / Turbo as before). Existing listeners unchanged. Owner 13 Dec: "cohere in homeassistant is superior make it the default for english". | S · high | **approved** | owner 13 Dec |

**Owner, 12 Dec:** confirmed the four Cohere-Live choices made overnight ("Confirmed all 4, go with them"): one fixed note under the Live choice; a worker without Cohere refuses Live (409, no swap); Turbo text until ar/en is known; one CLI call per window (no resident server).

## #94 — Translate with — 13 Dec — **owner waived design review; built with tech-lead defaults**
Owner, 13 Dec: "I want translation to be configurable in the Settings page so I can choose whatever I want without being locked to one thing." No mockups (owner waived review 13 Dec). Defaults below are **tech-lead default, owner waived review 13 Dec**:
- System → Wording → Text model card: **Translate with** = Text model (transcribe with the normal model, then translate the text) | Whisper Large-v3 (speech translate; disabled "not installed" when the default worker lacks it). Default **Text model** (Large-v3 is gone from the laptop).
- **Text model for translation** = "Same as Text model" (default) or its own source LM Studio / Ollama / Cloud (Cloud only when cloud is allowed) + model.
- The chosen engine that can't run returns a clear error (OpenAI-style on `/v1/audio/translations`); never a silent swap to the other engine (the old Large-v3 backup is removed).
- Console, `/v1/audio/translations` and the Linux/Mac dictation translate key all follow the setting; the dictation apps need no change.

## #96 — Live translation subtitles — mockups 15 Dec — **approved 15 Dec (owner: "approve for both"); open points = tech-lead defaults, owner approved 15 Dec**
Numbered #96 because #95 (iPhone share) is taken by a parallel session. Under each finished non-English Live line, a muted English line (`lang="en" dir="ltr"`) is translated by the **Translate with** text model (#94; LM Studio by default). It is a preview only, not saved with the job (plan; owner Q1). Spec + build checklist: `mockups/p96-live-subtitles-spec.md`. Prototype: `changes/96-live-subtitles.js`. Self-contained mockup: `mockups/p96-live-subtitles.html`. Captures: `review-out/p96-live-subtitles/` (`tools/run.sh p96-review.cjs`, VITE_MOCK preview, fake mic, read-only; 2560×1440 + 390×844, 2×, light + dark). CURRENT = the preview of the current web source. The Live lines and their English are **[sample]** (no model ran). Recommended order: 96-2 → 96-1 → 96-3.

| # | Change | Effort · impact | Status | Owner |
|---|---|---|---|---|
| 96-1 | **"English subtitles" switch** (On/Off, `LiveSwitch` look), only while Live is on: an `orow sub` after *Live model* in Options (hint `An English line under each finished line · by LM Studio · not saved`) and a compact switch after *Live speed* in the recorder top row; remembered like `liveOn`, default Off. Images `96-1-*`, `96-1R-*`. | S · high | **approved** | owner 15 Dec |
| 96-2 | **Subtitle line**: muted 13 px (phone 14 px, full row) English under each **finished** line, on the same edge as the line (right in RTL); none under `… listening` or under lines already in English. Images `96-2-*`. | S · high | **approved** | owner 15 Dec |
| 96-3 | **States**: `Loading translator…` under the first line; paused strip (existing `.lreason`) `Subtitles paused — LM Studio isn't running.` / `no text model chosen (System → Text & documents).` / `not enough GPU memory for the text model.` + **Retry**; behind = merged group, English under its last line, >6 waiting → oldest `not translated (behind)`; English speech → header `· English speech, no subtitles needed`. Images `96-3-*`, `96-3S-*`. | S · medium | **approved** | owner 15 Dec |

Decisions (tech-lead default, owner approved 15 Dec): (1) preview only, not saved with the job; (2) English on the same edge as the line (as drawn); (3) no merge marker (as drawn); (4) switch in both places (as drawn). Model: the existing *Translate with* model, no separate Live setting. Target: English only.

## #95 — iPhone share (share sheet → transcription job) — mockups 15 Dec — **approved by the owner 15 Dec** (Q1 B: plain http on the LAN for now, the certificate step stays out of the UI until `tls.sh` makes a root cert, the amber http line shows as drawn · Q2 A: "Sent: <name>" right away · Q3 A: one upload-only key per phone, code shown once)
Owner, 15 Dec: share a Voice Memo / video / Files item from the iPhone share sheet straight into the app. Route (architect): an iCloud Shortcut "Send to Whisper" posting to `POST /api/jobs` with a new upload-only key (scope `upload`). Spec `spec.md` → "#95 iPhone share"; prototype `changes/95-iphone-share.js`; phone sheet `mockups/95-iphone-share-flow.html`; captures `review-out/p95-iphone-share/` (`tools/p95-review.cjs`; 2560×1440 + 390×844, 2×, light + dark; read-only); board `review-out/95-iphone-share-board.html`. CURRENT = the **UI preview with sample data** (not the owner's app); key, address, usage and file name are **[sample]**; iOS frames are an illustration.

| # | Change | Effort · impact | Status | Owner |
|---|---|---|---|---|
| 95-1 | **API keys**: header button **iPhone share** (between Pair Whisper Dictate and Create key) → inline panel "Send from iPhone", 4 steps with their button on the right: 1 Download certificate (HTTPS only; plain http = amber "No certificate — plain http" line), 2 **Copy setup code** (creates upload-only key "iPhone share", shown once, then "Copy again"), 3 Add the shortcut ↗, 4 Share a file. Set up = a key row with phone glyph, chip **Upload only**, Edit + Revoke, no Rotate; Revoke confirm "The shortcut stops sending at once; set it up again to undo." Images `95-1-*`, `95-1S-*`. Step 1 (certificate) not built for now (Q1 B). | M · high | **approved** | owner 15 Dec |
| 95-2 | **On the iPhone**: one import question "Setup code", share action **Send to Whisper**, notification "Sent: <file>" / "Not sent: …" with the reason (no answer · key revoked); the job is a normal upload in History named after the file. Images `95-2-*`, `95-2H-*`. | S · high | **approved** | owner 15 Dec |
| 95-3 | "From iPhone" in History — **dropped by the designer**: jobs don't record which key made them, so it needs a new backend field. | — | dropped | |

Open questions: (1) No "Show code again" (keys are shown once; set up again makes a fresh key) — OK? (2) Each phone gets its own key ("iPhone share 2"…) rather than sharing one — OK?

## P12 desktop app — owner answers (decision page, 18 Nov)
| # | Question | Owner decision |
|---|---|---|
| Q1 | Shape | **Full native rebuild of the console screens** (not the recommended console-in-a-window) |
| Q2 | Where sign-ins live / who syncs | **Both, local first**: tokens in the Mac Keychain / Linux Secret Service and the desktop app syncs; the server can hold them too (owner note: "should be both options but local first") |
| Q3 | Microsoft sign-in | Browser sign-in with automatic return (code + PKCE) |
| Q4 | Sign-in from a browser tab | Desktop app only |
| Q5 | Remote server console access | Ask the console password once, keep it in Keychain / Secret Service |
| Q6 | Linux | Yes, after the Mac |
| Q7 | Client ids | Each machine's `.env` — owner note: check how OpenWhispr handles secrets in its desktop app |
| Q8 | Teams/Meet recordings | Import only when asked |
| Q9 | Google account | Workspace — owner note: personal accounts as well |
| Q10 | Machines | **The Mac and the laptop** (each signs in separately) |

## P12 follow-ups — owner answers (decision page 2, 18 Nov; all recommended, no notes)
| # | Question | Owner decision |
|---|---|---|
| Q11 | Mac: inside Whisper Dictate or separate | Inside Whisper Dictate (menu-bar app keeps syncing with the window closed) |
| Q12 | New features after P12 | Web first; Mac and Linux catch up in batches |
| Q13 | Rare admin screens | Built natively last (S12); open in the web console until then |
| Q14 | Google personal accounts | One External project, in production without verification; Workspace admin marks it Trusted |
| Q15 | Microsoft personal accounts | Yes, calendar only (Teams imports stay work-only) |

## P12 MVP 1 design (p12d) — 18 Nov — **all approved (owner, review board (private progress page), no notes or pins)**
Spec `mockups/p12d-mvp1-spec.md`, mockup `mockups/p12d-mvp1.html`, captures `tools/p12d-shot.cjs` → `review-out/p12d/`
(`p12d-<nn>-<screen>-<current|new|compare>-<wide|small>-<light|dark>.png`; wide = 2560×1440, small = 1280×800, both 2×).
CURRENT = the live web console (read-only GETs; transcript text, titles and names blurred). NEW = Mac SwiftUI mockup
(07 = GTK 4 + libadwaita). All NEW data is [sample]. Each NEW image carries the items before it (same shell).

| # | Change | Effort · impact | Decision | Owner's note |
|---|---|---|---|---|
| p12d-01 | Native window + sidebar (Transcribe, History, Notes, Dictation, People, System; Dictate tiles), one status capsule, server in the sidebar footer, non-native sections show "Open in the web console ↗" | M · high | **approved** (owner, 18 Nov) | |
| p12d-02 | Connecting states: console password sheet (once, Keychain), Certificate changed pin stop, Can't reach banner (list stays), "Server is newer — update the app" | S · high | **approved** (owner, 18 Nov) | |
| p12d-03 | History as a native Table: search in the toolbar, one filter bar, double-click/context menu instead of per-row buttons | M · high | **approved** (owner, 18 Nov) | |
| p12d-04 | Transcript page: toolbar Copy/Download/⋯, segmented tabs (non-native ↗), bubbles, player pinned at the bottom; no KPI strip on the job page | M · high | **approved** (owner, 18 Nov) | |
| p12d-05 | Meeting on the job page: #80-10 B box + "From Teams" (Attendance / Import transcript / Import recording…, on request) + names strip + Action items tab | M · high | **approved** (owner, 18 Nov) | |
| p12d-06 | System → Calendars (Mac): Microsoft/Google rows, where-held chip "On this Mac" / "On the server", "Keep the sign-in" choice, personal = calendar only | M · high | **approved** (owner, 18 Nov) | |
| p12d-06s | Calendar states: choose where, waiting for browser, Waiting for <device>, Sign in again, Disconnect (+ how to move), Sync failed | S · high | **approved** (owner, 18 Nov) | |
| p12d-07 | Calendars on Linux L1 (libadwaita): same rows, "On this computer", Secret Service | S · medium | **approved** (owner, 18 Nov) | |
| p12d-08 | Transcribe: same card and options line, Record split button, native file/link panels; speed chart dropped, Request log kept | M · medium | **approved** (owner, 18 Nov) | |
| p12d-08s | Transcribe states: Options popover, recording (levels, Mark, Stop, live words), uploading → transcribing → done | S · medium | **approved** (owner, 18 Nov) | |

**Open points settled by approval (drawn versions kept):** true macOS text sizes; no server stats strip on the job page; "Keep the sign-in" choice in the Sign in group; device name = the Mac's computer name; Linux says "On this computer"; the Linux Calendars page sits in the future Linux console window; Processing speed chart dropped from Transcribe. New wording approved: "Notes opens in the web console", "Asked once. It is kept in this Mac's Keychain.", "Keep the sign-in", "From Teams… only when you ask · meetings you organise", "Accounts kept on this Mac sync only while Whisper Dictate runs."

**Owner, 19 Nov — Arabic dialect model on the Mac (#68):** offer Turbo · Arabic dialects on Mac workers too. Option B: pressing Download on a Mac fetches the public HF checkpoint (no HF account) and converts it to MLX on that Mac automatically; no converted copy is published. Architect planning.
**Owner, 19 Nov ("do recommend"):** (1) Mac Arabic listeners switch to Turbo · Arabic dialects automatically once it is downloaded (same as the laptop; Large-v3 answers until then). (2) Keep estimated line timings for turbo-ar everywhere; no per-worker word times. (3) P12 Q16 = the web console inside Whisper Dictate + the GTK app now (2b), Tauri later; Q17 the app auto-starts the local server; Q18 offline cache now; Q19 Linux sign-in only.
**Owner, 19 Nov (P12, "do recommend"):** auto-start starts only the app container (not Kiri, not the native worker); offline cache = History + the last 50 opened transcripts (no audio), desktop window only, cleared when the server changes.

## P12 web-view screens (p12w) — owner approved all 6, 19 Nov (review board)

| # | Change | Decision |
|---|---|---|
| 1 | Settings → Calendars: Microsoft/Google rows; sign-in only in the desktop window; plain browser shows a note (Open Console… → System → Calendars) and Disconnect only for Mac-kept accounts | Approved as drawn |
| 2 | Meeting box: From Teams / From Meet (Attendance · Import transcript · Import recording…); plain browser with a Mac-kept sign-in says open in Whisper Dictate | Approved |
| 3 | Offline banner + saved copies (History + last 50); write actions **disabled** offline (overrides the plan shortcut) | Approved as drawn |
| 4 | Call audio in the desktop window: disabled with "Calls are recorded by Whisper Dictate — Record a Call in its menu bar" | Approved |
| 5 | Mac "Starting the server…" + three endings (not set up · Kiri not running · no answer after 2 min) | Approved |
| 6 | Linux: Calendars page in the GTK sidebar right after Connection (6a) | Approved 6a |

Spec: mockups/p12w-spec.md · mockups/p12w.html.

**Owner, 20 Nov — P12 direction changed: full native console.** Overrides Q16 = 2b (19 Nov). The Mac console is built fully native (SwiftUI), as the owner's Q16 note said ("native thing first, then the Tauri app"); Tauri comes after. The web view in Whisper Dictate (live since 19 Nov, 0d0a963) stays only until the native console replaces it. The old native History is restorable from 120cf38; the approved p12d designs apply. The p12w Calendars rows and Teams/Meet row stay in the web console; the offline banner and call-audio note only show inside the window and go at the switch. Plan: docs/plans/P12-DESKTOP-PLAN.md (native, ≈127 agent-days). Owner test A retired.
**Owner, 20 Nov (native plan Q20–Q25, "do recommend"):** switch to native at N3 after the MVP (window, History, transcript page, saved copies, ≈17 days); not-yet-native screens show the p12d-01 placeholder opening the browser; native saved copies in the MVP; delete the window-only web code at the switch; go all the way incl. admin System (≈127 days); Linux = L1 sign-in page only, Tauri gives Linux a console later.
**Owner, 8 Dec — desktop app postponed.** P12 is on hold: no N4+ native stages, no Tauri work (plan docs/plans/TAURI-PLAN.md and its questions page stay unanswered). What is live stays live (native console MVP, Whisper Dictate 0.3.0). Test A′ optional until P12 resumes. Next: Cohere Transcribe 2 trial.

## Retire Large-v3 + Parakeet in the console (S2) — owner, 28 Dec (removal only, no mockup)
Owner decisions 28 Dec (docs/plans/RETIRE-LARGE-V3-PLAN.md): the console lists Turbo, Cohere Transcribe 2 and Turbo · Arabic dialects only. Final/Live radios: Turbo / Cohere. Removed: the Large-v3 and Parakeet rows, the Parakeet fallback setting and English-only greying, the Large-v3 missing banner and "Download Large-v3", "Translate with" (Whisper) select, the Home Assistant ar-switch note and Parakeet engine. Compare: Turbo / Cohere / Turbo-AR, default Cohere when installed (else Turbo); a worker with no second model says "This worker has no other model to compare with." Dictation Re-transcribe defaults to Cohere (installed, take ≥ 4 s), else Turbo. Groq's cloud `whisper-large-v3` stays (D1). Old rows of a retired model show the stored name (`large-v3`). CURRENT vs NEW: retire-large-v3/ (Models, New transcription, Compare; 2560×1440 + 390×844, 2×, light + dark; mock = a Mac, so NEW shows Turbo only).
