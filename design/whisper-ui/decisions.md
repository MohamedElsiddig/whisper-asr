# Whisper ASR console: design decisions

Owner decisions override `spec.md`. Build agents read this file first.

## Context (2026-10-21)
- Runtime: **hybrid** (UI/API/DB in Docker, native MLX worker on the Metal GPU). Owner choice.
- Reference images are the **design target** (`reference/reference.png`, `reference/direction.png`, "Direction AC").
- Viewports: desktop 2560×1440, phone 390×844 (from direction.png). Review images rendered at 2× ("HD", owner request).
- Real values replace gpu-laptop/RTX 4070/CUDA: this Mac · M5 Max · metal · mlx · `http://localhost:9000/v1`.

## Owner answers (2026-10-21)
- Access: **localhost only.**
- Audio retention: **configurable, default 7 days**, then the audio is deleted (transcripts kept).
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

## Proposed 2026-10-23 — P3.8 · S1: fifth System tab **Wording** + Vocabulary card (#33a–#33b) — **approved (owner, 23 Oct)**

Design only; nothing built. Sheet `mockups/p38-vocabulary.html`, spec `mockups/p38-vocabulary.md`,
prototype `changes/33-text-tab-vocabulary.js` injected into the real console, captures
`review-out/p38-vocabulary/` (2560×1440 and 390×844, 2×, light + dark). S1 of `docs/P38-PLAN.md`;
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
