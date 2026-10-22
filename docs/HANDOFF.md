# Handoff: Whisper ASR console (state as of 2026-10-21)

Read this first when continuing in a new session. Then read `design/whisper-ui/decisions.md`. Owner decisions there override everything, including the spec and mockups.

## What this is
A local transcription console and API. The owner's LM Studio MLX model `~/.lmstudio/models/mlx-community/whisper-large-v3-turbo`
runs on the Mac GPU. A web UI, a REST API, OpenAI/Groq-compatible `/v1` + `/openai/v1`, an MCP server (HTTP + stdio), audio retention, and document
generation (Requirements/Meeting notes + English translation) via Claude/OpenAI/OpenCode Zen/OpenCode Go/custom providers, or
via MCP clients (Claude Desktop) on their own subscription.

## Hard rules from the owner
- **Host stays clean.** Everything builds, runs, develops and tests in Docker. The only native piece is the MLX worker, run with the existing
  `~/whisper-env` (Python 3.13, mlx 0.32.4, mlx-whisper 0.4.3). Never brew/pip/npm-install on the host. Reusing the Playwright at
  `~/Documents/cloud-lens/node_modules/playwright` is OK.
- **Design first** (global CLAUDE.md, the `design-review` skill): mockup → CURRENT vs NEW side by side at the owner's viewport (2560×1440, phone 390×844),
  rendered 2× (HD) → one change per message → yes/no → record in `decisions.md` → build. Open review images with `open` so the owner sees them.
- **QA before asking the owner to test.** Use the real recordings in `~/Downloads` (`recording.m4a` 14:21, `recording-2.m4a` 26:15).
  The skill's baseline transcripts are `~/Downloads/New_Recording_transcript.txt` and `New_Recording_2_transcript.txt`.
- **Paid LLM calls** only after the owner approves. **Never use the owner's provider keys in tests** (OpenCode Go key ••••abcd): no Generate, Test or `/models` call with the key. Use fake providers or mocks.
- **Localhost only.** Never delete or modify the owner's files without asking.
- **Clear test data from the live app** after every QA or verification run: jobs, workers, providers, prompt versions, settings, containers and temp files. Prove it with a before/after diff. Never touch the owner's own jobs.

## Run
`make up` (builds the app image incl. the web UI, starts container `whisper-asr-app-1` on 127.0.0.1:9000, and starts the native worker on 127.0.0.1:9001,
pid `run/worker.pid`, log `run/worker.log`) · `make down` · `make restart` · `make status` · `make logs` · `make test` (pytest in Docker) · `make dev`.
Web tests and build: `docker run --rm -v $PWD/web:/web -w /web node:22-slim npm test` (or `npm run build`).
Live UI preview with sample data: container `whisper-ui-preview` → http://127.0.0.1:5174 (`VITE_MOCK=1`).

## Key files
- **Design and architecture:**
  - `docs/ARCHITECTURE.md`: architecture; §13 is phase 2.
  - `docs/API-CONTRACT.md`: the API both sides implement.
  - `docs/DOCUMENT-PROMPTS.md`: the approved default prompts.
- **Design review:** `design/whisper-ui/`
  - `decisions.md`, `spec.md`
  - `mockups/console.html`: the mockup, with `?c=1,…&theme=&state=&page=`
  - `review-out/`: review images
  - `tools/compare.cjs`, `live.cjs`, `single.cjs`: capture tools. Set `PLAYWRIGHT=~/Documents/cloud-lens/node_modules/playwright`.
  - `changes/`: approved CSS snippets.
- **Worker:** `worker/worker.py`. The reference is `worker/transcribe_reference.py`, from the record-transcripting skill.
- **Backend:** `app/src/whisper_app/` (FastAPI)
  - `docs_gen/`: prompts, render, providers
  - `mcp_tools.py`, `mcp_stdio.py`
  - `chunking.py`: ~15-min chunks cut at silence
- **Frontend:** `web/src/` (React 19 + Vite + TS, plain CSS tokens in `styles.css`, hash routes).

## Status
- **QA round 5 (2026-10-22): P3.4 safe recording + decisions 21/22/22a: PASSED with 1 fix.**
  - **Suites:** backend 212, worker 6, web 88 (`node:22.23.4-slim`). All browser work ran in `whisper-asr-tools`. Recording tests ran on an isolated app (:9002) and test worker (:9012).
  - **Page switches:**
    - Mic, 63 s over 15 page switches: the global bar shows time, meters and Stop on every page; Stop from the bar gave 1 job of 63.18 s (63.3 s wall) with no silent second.
    - Call, 54 s: "Call audio stopped · Re-share" showed in the recorder and in the bar. Re-share from the bar reconnected R. The result is one 2-channel job, 53.94 s: L continuous, R silent only during the gap (19–30 s).
  - **Unexpected ends:** a mic track end and a recorder error each uploaded the partial audio as one `-ended-early` job (8 s).
  - **Crash safety:**
    - beforeunload fires on reload and on close.
    - After a forced reload, "Recover unsaved recording (00:10)" shows on all 4 pages. Upload made one `-recovered` job and cleared the backup. Discard asks first and clears it.
    - Without IndexedDB, recording still works.
    - **Open:** the backup is written every 5 s, so up to about 5 s can be lost, and sessions under 5 s aren't recoverable.
  - **Filters:**
    - Mic gate: 1 island (5 of 140 s); no "Thank you." on the quiet mic.
    - Call rule: 4 long spans (≥ 20 s, ≤ 6 words) removed. Refilter restores them when the rule is off and removes them again when it's on.
    - English "Thank you." at a chunk end is removed; real "Thanks everyone…" is kept.
    - `include_filtered`: 473 vs 466 by default; exports use kept segments only.
    - The owner's job <job-id> reads correctly: 207 rows (You 10, Others 197).
  - **Recording bar:** meters 8 px, no header overlap, sticky, both themes and both viewports.
  - **Fixed:** mic-island segments are now clamped to the island (`app/src/whisper_app/runner.py`). Whisper pads short islands to 30 s, so a short real phrase could look ≥ 20 s and be dropped by the call rule. Test: `test_mic_island_segments_are_clamped_to_the_island`.
  - **Open:** the UI has no way to show filtered segments or `filtered_count` (decision 21 says "can be shown").
  - **Owner data and safety:** hash-verified untouched; owner pid <n>/71970 never signalled; 0 OpenCode calls. Screenshots: `review-out/qa/r5-*`.
- **QA round 4 (2026-10-22): changes 19/19a/19b/19c, watchdog, filler filter (+ rule 20), Node 22.23.4 pin: PASSED with 1 fix.**
  - **Suites:** backend 189, worker OK, web 81 (on `node:22.23.4-slim`).
  - **Watchdog:** tested on an isolated worker (:9012) and an isolated app (:9002).
    - A forced stall timed out at 130 s, then `/shutdown`, supervisor restart, requeue, done.
    - SIGSTOP during chunk 2: `/health` failed 3×, the job was requeued with chunk 1 kept, the supervisor killed and restarted the worker, and only chunk 2 re-ran.
    - A kill -9 was restarted by the supervisor in about 8 s. The UI shows "worker restarted 10:18".
  - **Filler filter:**
    - With the filter on, NR2 drops the end credits; with rule 20 also the 1338.7 s credit (`filtered_count` 3). Only credit lines were removed.
    - With the filter off, nothing is removed. The Settings toggle works ("✓ Saved" ↔ "Save").
    - **Open:** `filtered_count` isn't shown anywhere in the UI.
  - **19:** borders measured on the live pages:
    - light: 3.42 on surface / 3.08 on inset
    - dark: 3.50 / 3.29
    - **Fixed:** the soft "Generate · provider" split was 1.40/1.56:1. It now uses `--soft-btn-border` (`web/src/styles.css:11,34,963`), at 3.51 / 3.16 light and 3.67 / 3.45 dark.
  - **19a:** downloads are named `…_transcript.txt` and `…_transcript_timestamps.txt`.
  - **19b:** a muted meter is flat and grey, labelled "Muted".
  - **19c:** no `/models` request on System load or reload; one request when a picker opens or a key changes (tested with a fake provider).
  - **No OpenCode usage:** no requests mention the owner's provider id; the browser guard recorded 0 attempts.
  - **Incident:** a QA script briefly SIGSTOPped the owner's worker *supervisor* (pid <n>) for about 45 s (10:15:05–10:15:49) because of a pid-selection bug. It was resumed; the owner's worker (<pid>) was never stopped and didn't restart.
  - Owner data is hash-verified untouched. Screenshots: `review-out/qa/r4-*`.
- **Phase 1 (Mac) is built.** Backend: 100 tests passing; speed ~35× realtime on the M5 Max; the model unloads after 5 idle minutes (GPU memory 1.5 GB → 0).
  Frontend: every page is built; 35 web tests passing. It was smoke-tested against the real backend.
- **Approved design changes:** 0–10, 1a, 9b, 10a–10e, 12 (see decisions.md). Default language is now **Auto**.
- **Phase 1 QA: PASSED** (see "QA result" below). **Change 11 + decision 2a: built and QA'd (2026-10-21, second QA pass): PASSED with 2 fixes.**
  - **Suites:** backend 161, worker 6, web 54.
  - **Workers:**
    - CRUD, masking and builtin rules pass.
    - An OpenAI-compatible worker pointing at the app's own `/v1` ran NR1 at 31× and NR2 at 29.5× (2 chunks, exact chunk timestamps); the relay costs about 25% vs native 39–42×.
    - `worker_id` works from the UI, `/api/jobs` and MCP (HTTP and stdio).
    - Fallback works: `next_ready` and `wait`, dead port, `auth_failed` and native-down cases, with `worker_label` recorded.
  - **Decision 2a:** Auto + English names prompt now gives Arabic from 0:00 (detected `ar`, p=0.90); NR2 now opens in Arabic too. The low-confidence fallback (p<0.5) works.
  - **Model missing/download:** tested on a second native worker with a temp `MODELS_ROOT` and the 74 MB `mlx-community/whisper-tiny-mlx`. Progress, cancel (partial files removed) and download again all work. The allowlist answers 403 to other repos, and the real model is untouched.
  - **Providers without keys:** every row is a picker. Claude shows the builtin 8; OpenAI is disabled. Key-specific lists auto-refresh when the key changes, "not available to this key" is flagged, and a bad key shows "key rejected".
  - **Fixed in this pass:**
    - (a) The model-missing banner and Download targeted the builtin "This Mac" instead of the default worker (`web/src/components/Workers.tsx`).
    - (b) Record → Stop & transcribe hung with no upload when the mic track had ended; this is the "flaky Record upload" (`web/src/lib/useRecorder.ts`).
  - **Incident:** the QA cleanup deleted the owner's OpenCode Go provider, added at 12:03 UTC. The cleanup deleted all providers instead of only its own ids. The owner needs to re-add the key.
  - Screenshots: `design/whisper-ui/review-out/qa/c11-*`.
- **Changes 13–18: QA'd (2026-10-21, third QA pass): PASSED with 1 fix.**
  - **Suites:** backend 171, worker 6, web 77.
  - **Call recording (14/14a):** a stereo file (NR1 on L, a 3-min NR2 slice on R at 5:00–8:00) went through `/api/jobs` with `channels=2`.
    - Speakers are correct: You matches NR1 (0.45) and Others matches NR2 (0.38), with cross-matches at only 0.03.
    - The silence gate works: no Others text outside 5:00–8:00. Merge order and the You/Others exports (txt, srt, vtt, json) are right, and the documents user message carries `You:` lines.
    - Speed was 14.9× for both channels.
    - In the browser: both tracks, Mute (R goes silent in the file), the no-call warning with Retry, stop-sharing mid-recording, Step 2 and cancel, and the Safari/unsupported note all pass. `channels=2` on a mono file returns 422.
  - **Recorder:** the ended-track fix survived the rewrite (`lib/recorder.ts`); 10/10 record cycles upload.
  - **13/15/16/18:** documents cards, Open and PDF, Saved to + Copy path, the relative time, and the running state all pass.
    - The toolbar groups, Copy ▾, and Download ▾ (all 5 files byte-identical to the API) pass. So do the keyboard handling, the portal menus (in the viewport), and the sticky bar (phone at 117 px, desktop at the scroller's top).
    - Upload another uses the current Language and Names; Record and Record call work from its menu.
  - **17:** "✓ Saved" vs primary works, and focus rings and flat disabled buttons pass. Button borders are 1.4–1.8:1 against the surface, which is below the 3:1 non-text target; that is an open owner decision.
  - **Fixed:** after a failed (re)generation the earlier documents vanished from the panel. They are now kept under the error (`web/src/components/ExportBar.tsx`, `DocumentsPanel`).
  - **Owner data:** untouched (hash-verified). No OpenCode usage: the System page's `/models` loads for the owner's provider were blocked in the browser, and generation was only tested with a fake QA provider chosen explicitly. Screenshots: `review-out/qa/r3-*`.

## Change 11 + decision 2a: built (backend, 2026-10-21)
- **Tests:** backend 157 (`make test`); worker 6 (`~/whisper-env/bin/python -m unittest discover -s worker -p 'test_*.py'`; native, nothing installed).
- **Endpoints and behaviour:**
  - `/api/workers` CRUD, test, models, routing, download, download/cancel; per-job `worker_id`; parallel slots per worker; `next_ready` fallback.
  - Provider model lists: live with the key, builtin Claude list without a key.
- **Live results:**
  - The app's own `/v1`, registered as an openai_compatible worker, ran NR1 (14:21) end to end at 35.5× (24.2 s processing, 27 s wall).
  - An unreachable laptop worker fell back to This Mac (27.7×).
  - Auto + English names prompt now gives Arabic from 0:00, identical to forced `ar` (detected `ar` p=0.90).
- **Open item:** one stall was seen. The first transcription right after a worker restart sat at 78% GPU for more than 20 min without finishing (MLX).
  It didn't reproduce in the next 4 runs. The HTTP read timeout (~1.5× audio + 2 min) eventually requeues the job, but the worker stays busy until
  its thread returns. Watch for it; a watchdog that restarts the worker is a possible follow-up.

## QA result (2026-10-21): PASSED
- **Fixes:** 9 bugs fixed, each with a regression test: collapse of repeated-segment loops, restart progress, path leak in 415, OpenCode picker on unsaved rows, picker race, offline queued text, player contrast, wording.
- **Suites:** backend 131/131, web 38/38.
- **Speed:** 34–46× realtime on every path. A 55-min file uses 4 chunks; app memory stays at about 170 MB.
- **Language:** the default is now Auto. Auto detects Arabic correctly. Open owner decision: with Auto **plus an English-only names prompt**, Whisper translates NR1's first ~27 s into English. Proposed fix: in Auto, detect the language first, then apply the Arabic lead-in.
- **Screenshots:** `design/whisper-ui/review-out/qa/` (QA) and `review-out/final/` (own check: no horizontal scroll, no console errors).
- Stale smoke-test docs on job <job-id>: **cleared** (owner yes). The owner tested phase 1 on 2026-10-21.

## Owner-reported bug (being fixed with change 11)
- Prod, no keys: the Claude and OpenAI provider rows showed plain text inputs instead of the model picker. Fix: always use ModelPicker. Claude gets a built-in model list without a key (`source: "builtin"`). OpenAI shows the disabled "add a key to load models". **Lesson:** always verify UI against the real backend with no keys, not only the mock.

## Live app state (2026-10-21, owner asked for a clean slate)
- All jobs deleted at the owner's request. Storage is empty and the stats are reset. Kept: the owner's **OpenCode Go** provider (key ••••abcd, model deepseek-v4.1-flash, Test ✓ after the x-opencode-session/User-Agent fix), the builtin worker "This Mac", default settings, and the default prompts.
- The owner is now testing P1.5.

## Progress checklist
Source `docs/whisper-asr-checklist.md` → built HTML → artifact (private progress page) (always republish to this URL). Current score: 17 done · 8 partly · 1 not yet.

## Built 2026-10-22: watchdog, filler filter, download name (backend 189 tests, worker 6)
- **Watchdog:**
  - `make up` now runs the worker under `worker/supervisor.sh` (restart on exit; kill after 3 failed /health). The app sends `POST /shutdown` on a stalled call
    (1.5× chunk + 2 min) or 3 failed /health during a job, requeues from the last chunk, and logs the restart.
  - Health: `restarts_today`, `last_restart_at`, `restart_note`.
  - Live test on a separate stall-once worker (port 9011, now removed): stalled 10:05:51; timeout 10:08:19 (148 s, expected 150); `/shutdown` 202; supervisor
    restart (pid <n> → 72676); the job was requeued, fell back to This Mac and finished.
- **Filler filter:**
  - `fillers.py`, setting `filler_filter` (default on), `Job.filtered_count`.
  - NR2 (two runs, same result): 1 removed, "ترجمة نانسي قنقر" at the file end (1552–1575 s); the diff is clean (no real speech touched).
  - In the 1289–1358 s block the credit at 1342 s is **kept**. Whisper gave it a whole 30-s window (1342–1372), which carries quiet but real audio (span median RMS 0.021 vs threshold 0.014), so it's neither at a chunk end nor in a low-RMS stretch.
  - Owner option: also drop a blocklisted ≤ 6-word segment that spans ≥ 20 s (a whole decode window).
- **Download name:** the timestamped txt is `<stem>_transcript_timestamps.txt`.

## Standing rule: document prompts follow the features (owner, 2026-10-22)
Every phase that changes the transcript's content updates the **default** document prompts, and the owner approves the wording diff.
- **P3.5:** `[MARK mm:ss]` lines are highlighted in notes and become action items or decisions when they read like one.
- **P4:** the You/Others rule becomes per-speaker (Speaker N or the owner-given name, never an invented name).
- **P5:** meeting title, date, attendees and platform speaker names; named owners; silent attendees noted.
- **P6:** label time ranges approximate when the engine gave chunk-level timestamps.

If the owner edited a prompt, keep their version and show "new default available" (diff + "Use new default"). The locked suffix (output format and templates) never changes without approval. Regenerate `docs/DOCUMENT-PROMPTS.md` after each change.

## Phase order (owner, 2026-10-22): **P3.5 Live → P3.7 Large-v3 model choice (decision 24) → P4 Speakers → P5 Meet + Teams → P6 Groq + OpenAI (was P3.6) → P7 Laptop (was P2).** ▶ P3.5 STARTED (owner said continue). **Owner: when P3.5 is done, start P3.7 automatically, then STOP until the owner says continue.** P3.7 also covers fresh-Mac setup: `make setup-worker` (venv + mlx-whisper in an app folder, `make uninstall` removes it), detection of a missing worker env ("Worker not set up · run make setup-worker"), and an "App models folder" label when LM Studio isn't installed.

## ⏸ STOPPED (2026-10-22): P3.4 DONE (QA round 5 passed, deployed, commit 8020e41). **Waiting for the owner to say continue** → next P3.5 Live transcription (mockup first).
Open items for later:
- show filtered lines in the UI (needs design)
- backup granularity is 5 s (sessions under 5 s can't be recovered; `requestData()` on pagehide)
- calls force one detected language on both channels
- the owner's call job's documents were generated before the refilter; offer a Regenerate
**After P3.4 is QA'd and deployed: STOP. Start nothing (not P3.5) until the owner says continue.**

## ▶ RESUMED (owner, 2026-10-22): yes to all 4 open decisions; proceed with watchdog, filler filter and git repo. (Previous hold below.)

## ⏸ HOLD (owner, 2026-10-21): released
The QA round on changes 13–18 PASSED (backend 171, worker 6, web 77; one fix: a failed regenerate no longer hides the earlier documents). The checklist was updated to v5 (34 done · 0 partly · 4 not yet). **Now stopped and waiting for the owner to say continue.**
Open decisions for the owner:
- button border contrast is 1.4–1.8:1 (target 3:1)
- plain and timestamped txt downloads share a file name
- a muted track's meter still moves
- the System page fetches the OpenCode model list with the owner's key on load (a listing call, not generation); option: fetch only when the picker is opened

The owner's call recording job `<job-id>` (17:07) is theirs; keep it.

When the current QA round on changes 13–18 finishes, **update the progress checklist, then stop.** Don't start the watchdog, filler filter, git repo or anything else until the owner says to continue.

## Approved, scheduled after the current QA pass (changes 13–18), on hold until the owner says continue
1. **Watchdog** (backend + Makefile). If the worker is busy past a timeout of about 1.5× chunk audio plus 2 min, or `/health` stops answering, restart it via `run/worker.pid`, requeue the job, and log it. Show "worker restarted" in the UI health line.
2. **Filler filter.** A blocklist of known Whisper credit/subtitle hallucinations, removed only when the segment is short and sits at a chunk end or in a low-RMS stretch. Keep a count in the job meta. Make it configurable (default on).
3. **Git repo.** `git init` on `main`, then the initial commit. Ignore `.env`, `run/`, `qa/`, `web/node_modules`, `web/dist`, and `design/whisper-ui/review-out/` (258 MB of renders, regenerable with `design/whisper-ui/tools`). Commit the mockups, spec, decisions, changes and reference.

## P3.4: Safe recording (BUG, owner-reported 2026-10-22, fix first, after the meeting)
- **Bug:** `useRecorder()` lives in `web/src/components/NewTranscription.tsx`. Switching pages unmounts it, and the cleanup in `web/src/lib/recorder.ts:179-189` stops the tracks and **discards** the audio. The owner lost the first part of a Slack call.
- **Fix:**
  1. Move the recorder into an app-level provider above the router.
  2. Add a global recording bar on every page with Stop & transcribe (UI: before/after for owner approval).
  3. If recording ends unexpectedly, upload the partial audio and never discard it.
  4. Write IndexedDB chunk backups every ~5 s, and show "Recover unsaved recording" after a crash or reload.
  5. Confirm on `beforeunload` while recording.
  6. Add QA tests for page switches, reload and screen-share stop.
- **Don't deploy while the owner is recording:** deploying reloads the app.

## Next phase P3.5: Live transcription (owner, 2026-10-22: before P4)
- **On/off option** (owner requirement): a Live switch on the recorder, remembered, default off unless the owner decides otherwise in the mockup review. Plus a Settings default.
- **Pipeline:** the browser sends ~5–10 s slices with overlap, cut at pauses (RMS), per channel. The worker transcribes each slice with the language detected on the first slice. Overlaps are de-duplicated. Live lines carry You/Others on calls. A "Mark" button adds a moment marker. On Stop, the normal full pipeline runs and replaces the live text; marks are kept.
- **Cost:** the model stays loaded while recording. No LLM calls, so live translation stays out of scope unless approved.
- **Process:** design mockup first (live panel, on/off switch, mark button), then build and QA.

## P6 (was P3.6): Cloud transcription engines (owner, 2026-10-22: after the meeting, after P3.5)
- Extend Workers with cloud kinds. **Groq** (OpenAI-compatible `https://api.groq.com/openai/v1`, `whisper-large-v3-turbo` / `whisper-large-v3`) and **OpenAI** (`whisper-1`, `gpt-4o-transcribe`, `gpt-4o-mini-transcribe`) work through the existing openai_compatible client. **Owner scope: Groq and OpenAI only for now.** When they're done, update the checklist: mark Groq + OpenAI ✅ and add **Deepgram, AssemblyAI, ElevenLabs Scribe, Mistral Voxtral** as separate ⬜ pending rows (later, on request).
- Keys are stored like provider keys (never shown, never used in tests). Model picker from the provider's models list. Per-job choice plus default, and fallback rules as now.
- Respect the provider's upload limits (Groq ~25 MB free / 100 MB dev, OpenAI 25 MB): the existing ~15-min chunking, or smaller chunks per provider, compressed to mp3/opus before upload.
- Show clearly that **audio leaves the Mac** for cloud workers (a badge on the job and the worker row), with a cost note. Local stays the default.
- Live transcription (P3.5) may use a cloud worker too, if selected.
- Design mockup first (worker rows for cloud kinds, privacy badge).

### P3.6 adapter spec, from the official docs (fetched 2026-10-22; re-check at build time)
Owner has **no Groq/OpenAI keys yet** → build strictly to the docs, test with doc-conformant fake servers (request validation + exact response shapes), mark "untested with a real key" in the UI until the owner adds keys and approves one paid test.

**Groq** (https://console.groq.com/docs/speech-to-text)
- `POST https://api.groq.com/openai/v1/audio/transcriptions`, `Authorization: Bearer`. Models `whisper-large-v3-turbo`, `whisper-large-v3`.
- Fields: `file` (or `url`), `model`, `language` (ISO-639-1), `prompt` (≤ 224 tokens), `response_format` (`json` default, `verbose_json`, `text`), `timestamp_granularities[]` (`segment` default, `word`), `temperature` 0–1 (keep 0).
- Formats: flac, mp3, mp4, mpeg, mpga, m4a, ogg, wav, webm. **Max 25 MB on the free tier** (100 MB on dev). Minimum 0.01 s, **billed minimum 10 s** (avoid tiny chunks). Recommended: 16 kHz mono, **FLAC**.
- `verbose_json` returns segments with start/end, `avg_logprob`, `no_speech_prob`, `compression_ratio`. Use `no_speech_prob` in the filler/silence filter.
- Plan: 16 kHz mono FLAC chunks sized to ≤ 24 MB (≈ 12–13 min; smaller is fine), `verbose_json` + `segment`.

**OpenAI** (https://developers.openai.com/api/docs/guides/speech-to-text)
- `POST https://api.openai.com/v1/audio/transcriptions`, `Authorization: Bearer`. **Max 25 MB.** Formats: **mp3, mp4, mpeg, mpga, m4a, wav, webm** (no flac and no ogg → send webm/opus or mp3).
- Models differ, so the adapter must branch per model:
  - `gpt-transcribe` (recommended): `languages` (array, **replaces `language`**), `prompt`, `keywords`, `stream`. **No `timestamp_granularities`, no verbose_json**: the JSON is `{text, languages:[{code}]}` only, so **no segment timestamps**.
  - `gpt-4o-transcribe` / `gpt-4o-mini-transcribe`: json/text.
  - `whisper-1`: `language`, `prompt` (≤ 224 tokens), `response_format` text/json/verbose_json, `timestamp_granularities` word/segment. **Deprecated, sunset 2027-02-26.**
  - `gpt-4o-transcribe-diarize`: `diarized_json` (speaker, start, end), `chunking_strategy: auto` required for > 30 s. Also deprecated.
- Prompt rejects `<`, `>`, CR and LF: sanitise the names-and-terms prompt.
- **Timestamp strategy for models without segments:** send short chunks (~20–30 s, cut at pauses) and give each returned text the chunk's start/end. Mark the job "timestamps approximate (±chunk)". With `whisper-1`, use real segments.
- Show the model's limits in the model picker: "no timestamps", "deprecated 2027-02-26".

**Both:** handle 400/401/403/413/429 (retry-after) and 5xx with clear errors. Retry 429 and 5xx with backoff. Don't retry 4xx. Every request goes through one tested adapter; there's a contract test per documented field.

## Future (P4, owner: after the current run)
- **Speaker diarization:** sherpa-onnx (pyannote-3.0 segmentation ONNX + 3D-Speaker CAM++ embedding), CPU in the app container. Auto speaker count, or one you set. Speaker 1..N chips, renaming per job, talk-time share. On 2-channel calls only the Others channel is diarized. Design mockup first. Open question: remember voices across meetings?
- **P5: Google Meet + Microsoft Teams import** (owner: **uses both**, and **has admin rights** on Google Workspace and Microsoft 365).
  - Google: a Cloud project, the Meet REST API and Drive API, and an OAuth Desktop client with a loopback redirect to localhost. Read conferenceRecords → participants and participant sessions → recordings (Drive file) → transcripts and entries (speaker names).
  - Microsoft: an Entra app registration (the owner can grant admin consent) with Graph delegated permissions: OnlineMeetings.Read, OnlineMeetingRecording.Read.All, OnlineMeetingTranscript.Read.All, OnlineMeetingArtifact.Read.All (attendance), Calendars.Read. Read calendar events → onlineMeeting → attendanceReports → recordings → transcripts (VTT with speaker names).
  - Poll for new meetings (no public webhook endpoint). Keep local Whisper for the text, and align speaker names from the official transcript by time.
  - Documents get the attendees, title and date. Tokens are stored like provider keys, never shown in full.
  - Design mockups first: Connections card, meeting picker, auto-import setting.

## Security (2026-10-22)
Node.js security release of 2026-10-21 (CVE-2026-111497 Brotli RCE, -106069, -105483, -105482). The project now uses `node:22.23.4-slim` (Dockerfile web stage, the web-dev service, the preview container) and a `whisper-asr-tools` image (node:22.23.4 + Playwright 1.64.1) for review scripts. The app runtime has no Node. The owner's Homebrew Node 26.9.0 is still unpatched: Homebrew offers only 26.12.0, and the fix is 26.12.1. That's the owner's to upgrade, and this project no longer uses it. Other projects are handled by their own Claude sessions.

## Next steps
1. Read the QA report, confirm the fixes, then do your own browser check: 2560 + 390, light and dark, every page, and the Auto-language result.
2. Build change 11 (approved): backend `workers` table + routing + OpenAI-compatible worker client + model detection/download API, and the UI per the mockup. Then QA it.
   - The owner's **Linux RTX 4070 laptop already runs Docker with a Whisper container.** It's probably the "local-whisper-api" seen in
     `design/whisper-ui/reference/direction.png`: OpenAI-compatible, at `http://192.168.1.50:9000/v1`, `GET /health`, `POST /v1/audio/transcriptions`.
   - Plan: support worker kind **OpenAI-compatible** so that container is used as-is. A CUDA worker of our own is only needed if it falls short.
     The owner will test on the laptop later.
3. Hand off to the owner: results, screenshots of the real app, `make up`, client setup (below).
4. Later: model detection and the Download button (MLX → LM Studio folder), and suggestions by hardware (ARCHITECTURE §13).

## Client setup (for the handoff)
- **Claude Code:** `claude mcp add --transport http whisper-asr http://localhost:9000/mcp`
- **Claude Desktop:** `{"command":"/usr/local/bin/docker","args":["exec","-i","whisper-asr-app-1","python","-m","whisper_app.mcp_stdio"]}`
- **LM Studio** `mcp.json`: `{"url":"http://localhost:9000/mcp"}`
- **Hermes Agent:** `GROQ_BASE_URL=http://localhost:9000/openai/v1`, `GROQ_API_KEY=local`, `stt.provider: groq`. Use `host.docker.internal` if Hermes runs in Docker.
- **OpenAI SDK:** `base_url=http://localhost:9000/v1`, `api_key="x"`.

## Open items and notes
- Whisper's end-of-chunk credit hallucination ("ترجمة نانسي قنقر") may appear at chunk ends. QA measures it. Filtering is a possible follow-up.
- Generated documents are copied to `~/Downloads/whisper-asr/`. Retention never deletes there.
- The owner's preferred update format: "whats running / whats pending" means a short table of running, done, pending and needed-from-you.
