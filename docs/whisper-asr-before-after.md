# Whisper ASR tracker
<!-- eyebrow: For the owner · status 28 Dec 2026 -->

Since 21 Oct the console has grown from a Mac-only transcription page into one app that runs on the Mac and the RTX 4070 laptop. It covers transcription, Live, Compare, clean-up, vocabulary, search, documents, dictation on both machines, Home Assistant voice, and an LM Studio proxy. This page replaces the old checklist, which is kept as an archive. It has your requests, the phase plan, and every change with its before, after and status.

References: P1…P12 = phases (P8.2 = the Linux mini app in GTK 4) · S1, S2 … = stages inside a phase · #NN = design decisions in `design/whisper-ui/decisions.md` · BUG-NN = bug entries in `docs/HANDOFF.md` · R1–R4 / A1–A87 = your requests (original / added during the build) · "tested" = you tested it and the result is recorded.

## Now
- **Built 28 Dec (laptop):** Whisper Large-v3 and Parakeet retired everywhere (your call). Models are now Turbo, Cohere Transcribe 2 and Turbo · Arabic dialects. Apps that ask for `large-v3` or `parakeet` get Cohere (clips under 4 s or a language Cohere can't read → Turbo, with a note). Re-transcribe defaults to Cohere. Translation always uses the text model. Parakeet's 3 GB freed; worker image 5.79 → 4.9 GB. The Mac runs Turbo only (Mac dictation changes unchecked until a Mac resumes). Live (002468a, 0da954c, 64c3b79, 14ba25b); awaiting your test.
- **Built 12 Dec (laptop, overnight):** Cohere can be your **Live** model, picked like Turbo (Turbo checks the language and reads windows under 4 s; about 0.9 s per window vs Turbo 0.35 s, always under the step). Home Assistant's Cohere card now says "recommended · fewest made-up words" (your verdict). Live (64af078, d150111); also the Mac's last sync is now live on the laptop.
- **Built 16 Dec (laptop), 3:** search app fixes: embeddings in the base64 form the OpenAI SDK asks for (was giving empty results), and the old model is unloaded before another loads (no "unable to allocate"). Live (350f3cd); you confirmed fixed in Vane 16 Dec.
- **Built 16 Dec (laptop), 2:** chat and embeddings on different models (your search app) no longer kill each other in LM Studio: the proxy runs one model at a time, loads a cold model with one request first, retries LM Studio load errors once. Live (5e13c29); real LM Studio test: 62 mixed requests all OK.
- **Built 16 Dec (laptop):** LM Studio proxy no longer answers "busy" while a model reloads: extra requests wait in line (up to 2 min) and the model isn't reloaded between back-to-back calls. Live (91f27ba). Tested on real LM Studio 16 Dec: 5 at once all served in turn, cold reloads never "busy"; only a full queue (17+) says busy.
- **Built 15 Dec (laptop):** Send from iPhone (share a memo/video → History; needs your Shortcut, steps in docs/IPHONE-SHARE.md), Live English subtitles, fewer repeated words when Live switches Turbo↔Cohere. Live (05c0989); awaiting your test.
- **Built 13 Dec (laptop):** Translate with: pick Text model (Cohere transcript, then your LM Studio / Ollama / cloud model translates) or Whisper Large-v3, in System → Text & documents. Set to Text model for you. Live (04d7fcb).
- **Built 11 Dec (laptop):** Cohere for the Arabic pipeline: Settings → "Other languages use" can be Cohere (English on Parakeet, Arabic and others on Cohere; language checks on Turbo). Cohere and Turbo-AR are now on `/v1` by name (no silent swap). Live (7047c89).
- **Built 9 Dec (laptop), later:** Cohere can be your default model and a Home Assistant listener model (your request). Live (c90ece0). You made Cohere your default on 11 Dec and tested it: a 48-min recording in 53 s (fix 000e40e: a .webm upload was wrongly sent to Turbo as "too short").
- **Built 9 Dec (laptop):** Cohere Transcribe 2 on the laptop GPU worker, for recordings only (upload, record, link, meeting): your 80-min Arabic/English file in 79 s, English terms kept in English, word times. Pick it per job; Live, dictation, Home Assistant and translate stay on Whisper. Live (42d0b8c); 8 choices made on your behalf to confirm.
- **Built 8 Dec (laptop):** Linux call recording (P5 S10): the Linux dictation app spots a call app using the mic, asks "Record this call?", records You and Others separately and uploads the call as a meeting. Same design as the Mac (#80). You tested it 11 Dec: a Google Meet in Brave was offered, recorded and transcribed.
- **8 Dec:** desktop app (P12) postponed (you). The native console that's live stays as it is.
- **20 Nov (later):** the native console's first slice is live (dc532ae): Whisper Dictate 0.3.0 → Open Console… is now a native Mac window with History, the transcript page with a player, and saved copies offline. Test A′: (private progress page). Tauri app being planned by the architect.
- **20 Nov:** you chose a fully native Mac console (Tauri after). New plan ≈127 agent-days; first native slice (window, History, transcript page, saved copies) ≈17, then the window switches to native. Your answers: all recommended. Test A retired. Starting: restore the native History.
- **19 Nov:** desktop app step 1 is live (0d0a963): Whisper Dictate → Open Console… shows your web console in a Mac window, starts the server when it's down, and keeps saved copies for offline. Your test A is next.
- **19 Nov:** Turbo · Arabic dialects now runs on the Mac too (3307b4e, live): downloaded + converted on this Mac, QA on your Arabic recordings passed. Fixed: Whisper Dictate crashed when recording a call (4b4b622) — you confirmed Slack calls record normally (19 Nov).
- **Just finished:** P4 Speakers, live on the Mac (13 Nov, e7a7d96) with the fixes: "✓ Remembered" after Remember voice, clearer reasons when a voice can't be remembered, names from introductions read the whole transcript. #81 Cloud AI wording is live too.
- **Done:** P4 Speakers is complete (owner, 13 Nov): you tested it (8/9; a later recording named its speakers from your saved voices). Follow-ups, not blocking: two people talking in one line, a real call without headphones (echo). The laptop CPU run is done (14 Nov): 80 min in 5 min 12 s, 1.6 GB, app stayed responsive.
- **Decided 16 Nov:** #83 "Maybe <name>?" for voices scoring 50–65% dropped (you: too low a match); speakers under 65% stay unnamed. P4 + P9 pushed to GitHub.
- **Live 18 Nov (6a8aa79):** #92 Connectors (Slack, GitHub, Linear), Send from a note and note templates. Test page: (private progress page).
- **Live 17 Nov (c9f72fe):** P5 Integrations (all but Linux; Microsoft/Google sign-in moved to the desktop app, owner 18 Nov) + old recordings get auto-drafted notes (Past recordings row). You tested #84 on 17 Nov: 13/13 pass.
- **Live 16 Nov (335d557):** #84 auto-drafted My notes + notes polish (restore conflict check, clearer email/summary failures). Your history was cleared by mistake at 16:33 and restored from the 12:48 backup (134 recordings; audio files could not come back).
- **Earlier:** P9 Notes, live on the Mac (16 Nov, a62f073). You tested it 16 Nov: 13/13 pass. Fixed after your test: the English hint in an empty Arabic note now sits on the left.
- **Now (16 Nov):** finishing everything except P5 first (your order: P5 is last before the desktop app). Overlapping-speech split and P9.2 connectors being planned; auto-drafted My notes from your own voice (you chose all three: a "Draft from what I said" button, an automatic draft after each recording, and your to-dos), being planned. Then P5 Meet and Teams (setup guide written, 4 questions for you).

## Status legend

| Status | Meaning | Rows |
|---|---|---|
| Done & tested | Live, and your test is recorded | 84 |
| Done (live) | Live and checked by QA, no owner test recorded | 26 |
| Built – awaiting owner test | Built and deployed, your test still owed | 4 |
| In progress | Being built, designed or investigated now | 2 |
| Designed – not built | Mockup approved, no code yet | 0 |
| Planned | In the plan, nothing built | 0 |
| Dropped | Dropped or parked by your decision | 12 |
| **Total** |  | **128** |

## Phase plan

✅ tested · 🟡 built, awaiting test (live, but no owner test recorded) · 🔵 in progress · ⬜ planned · ✖ dropped

| Phase | What it delivers | Dates | Phase status |
|---|---|---|---|
| P1 Mac console | Transcription on the Mac GPU, web console, history, exports, retention, `/v1` API, MCP, document setup | 21 Oct; you tested 21 Oct | ✅ |
| P1.5 Workers and model detection | Choose the machine, laptop Whisper as a worker, model-missing banner, Auto detect-first, key-based model lists | QA passed 21 Oct; you tested (confirmed 6 Nov) | ✅ |
| P1.6 Calls and polish | Mic + call audio (You / Others), documents panel, actions on top, Upload another, visible buttons, watchdog, filler filter, git repo | QA passed 22 Oct; you tested (confirmed 6 Nov) | ✅ |
| P3 Real documents | Your own provider key generates both documents | You tested 21 Oct (OpenCode Go) | ✅ |
| P3.4 Safe recording | Recording survives page switches, partial audio saved, crash recovery, no fake "Thank you" on calls | QA passed 22 Oct; you tested (confirmed 6 Nov) | ✅ |
| P3.5 Live transcription | Live text while recording, latency switch, Mark moments | QA passed 22 Oct; you tested (confirmed 6 Nov) | ✅ |
| P3.7 More accurate model | Large-v3 + Turbo per worker and per job, Compare, This machine card, mic picker | QA passed 22 Oct (Compare tested in P7, 23 Oct); you tested (confirmed 6 Nov) | ✅ |
| P3.8 Vocabulary, search, clean-up | Vocabulary, quiet speech, search by words and meaning, link import, Clean up, line editing | Built 23–24 Oct; you tested (confirmed 6 Nov) | ✅ |
| P4 Speakers | Speaker labels, voice fingerprints, echo removal, names from introductions (A87) | Live on the Mac 13 Nov (e7a7d96); you tested 13 Nov (8/9 pass) and declared P4 complete. Follow-ups: overlapping speech in one line, echo call. Laptop CPU run done: 80 min → 5 min 12 s (~15× realtime), 1.6 GB, app responsive | ✅ |
| P5 Integrations (Meet, Teams, calendars) | Meeting import with real names, calendars, "Record this call?", action items; started from the dictation mini app (Whisper Dictate, Mac and Linux), which detects a meeting and offers to record it (owner, 9 Nov) | Built and live on the Mac 17 Nov (c9f72fe): calendar link (ICS), meetings + attendees + action items, Meeting notes with attendees/owners, History filter, transcript-file import + names, web recorder event link, Mac "Record this call?" + Apple Calendar (Whisper Dictate reinstalled). Owner test skipped (owner, 17 Nov). Linux call detection + recording built 8 Dec, you tested it 11 Dec (Meet in Brave). Microsoft 365/Teams (S8) and Google/Meet (S9) moved to P12, the desktop app (owner, 18 Nov; P12 on hold since 8 Dec) | 🟡 |
| P6 Cloud transcription | Groq + OpenAI as workers, chosen per job or as default for new transcriptions | Plan approved 6 Nov (#67); built, QA-passed and live on the Mac 6 Nov | ✅ |
| P7 Laptop and merge | Laptop app + CUDA worker from this repo, Turbo/Large-v3, VRAM, password, stats-only dashboard | 23 Oct; you tested 23 Oct | ✅ |
| P8 Dictation anywhere | Whisper Dictate on the Mac and Linux: hotkey, hold-to-talk, translate, clean-up | Mac you tested 1 Nov; Linux you tested 2 Nov | ✅ |
| P8.1 Dictation extras | Dictation history, tone per app, edit by voice, assistant key, streaming; item 6 mini app on a remote server | Mac items 1–5 you tested 9–11 Nov; Linux items 1–5 you tested on KDE 11 Nov (GTK 4 app); item 6 pairing, revoke and unpair you tested 11 Nov (certificate rotation not tested) | ✅ |
| P9 Notes & Collaboration | Notes workspace, AI Summary, ask your note, follow-up email, Share, consent notice, resume a recording into the same note (A61) | Built 13–16 Nov, live on the Mac (a62f073); you tested 16 Nov (13/13 pass). Share links dropped (export only, your Q8); templates and connectors moved to P9.2. Next: auto-drafted My notes from your voice | ✅ |
| P10 Home Assistant | Wyoming speech-to-text and text-to-speech, LM Studio proxy, GPU hand-over | 29 Oct–1 Nov; you tested 1 Nov | ✅ |
| P11 Parakeet (laptop) | Parakeet v2 for English on the laptop, in jobs and Home Assistant (retired 28 Dec) | 29 Oct–1 Nov; you tested 1 Nov | ✅ |
| P11 Parakeet (Mac, S1b) | Parakeet v2 in the Mac MLX worker (retired 28 Dec) | Built and live on the Mac 6 Nov; you tested 9 Nov | ✅ |
| P8.2 Linux mini app in GTK 4 | Whisper Dictate on Linux rebuilt in GTK 4 + libadwaita, KDE Plasma only: Settings, History, Welcome/pairing, tray, layer-shell pill, KDE shortcuts with hold to talk, text model picker | You tested on KDE 11 Nov (dictate, edit, assistant, text model picker, quick tap, Settings + History) — "everything is working fine"; the laptop runs it as Whisper Dictate. The console's Enable dictation installs it (laptop, 11 Nov; Mac review: committable, 3 small installer fixes for the laptop) | ✅ |
| P12 Desktop app | The console as an app inside Whisper Dictate, plus Microsoft 365/Teams and Google/Meet sign-in (owner, 18 Nov) | Fully native Mac console (owner, 20 Nov), Tauri after (being planned). First native slice live 20 Nov (dc532ae, Whisper Dictate 0.3.0): native window, History, transcript page with player, saved copies when the server is down, server auto-start; the web view is gone. On hold since 8 Dec (you): what's live stays; test A′ optional. When resumed: meetings, Calendars + Microsoft/Google sign-in, Teams/Meet import, Transcribe (≈127 agent-days in all) | 🟡 |

## 1. Transcription & jobs

| Area | Before | After (now) | Requirement / decision ref | Status |
|---|---|---|---|---|
| Local transcription app | Run by hand with the record-transcripting skill, no app | Web console on the Mac GPU (MLX), about 35–45× realtime, history, queue | P1, R1 | Done & tested |
| Default language | Arabic | Auto | #2 | Done & tested |
| Auto language detection | Whisper could translate an English-named opening | Detects first, then fixes the language for every chunk | #2a | Done & tested |
| Wrong language on a recorded Arabic call | A Sudanese Arabic call came out as Indonesian | Auto picks Arabic or English by voting across windows and both lanes; when unsure it uses your default; **Re-run as Arabic / English** on a finished job | BUG-10 | Done & tested |
| Upload size | — | Up to 5 GB, so whole meetings and videos work | owner 21 Oct | Done & tested |
| Call recording | Mic only | Mic + call audio on two channels, labelled You / Others; a muted track shows a flat meter | P1.6, #14, #14a, #19b | Done & tested |
| Safe recording | Switching pages lost the recording | Recording keeps going and a bar shows on every page; partial audio is saved; crash recovery; confirm before closing the tab | P3.4, #22, #22a | Done & tested |
| Fake filler lines | "Thank you." and subtitle credits appeared in transcripts | Filler filter, English fillers on calls, 20-second rule; `Hidden lines: N (show)` on every transcript brings them back | #20, #21, change 27b | Done (live) |
| Live transcription | Text only after Stop | Optional live text a few seconds behind; Faster / Balanced / Accurate; ⚑ Mark moments | P3.5, #23, #23a | Done & tested |
| Model choice | Turbo only | Turbo, Cohere Transcribe 2 or Turbo · Arabic dialects, per job and as the default; Turbo for Live by default (Large-v3 retired 28 Dec) | P3.7, #24, #26, owner 28 Dec | Built – awaiting owner test |
| Cohere Transcribe 2 (laptop) | Whisper only (Turbo-AR wrote English terms in Arabic script; Turbo dropped about 20% of a long file) | Cohere can be the default (Final) model, the Live model (12 Dec) and a Home Assistant listener model (recommended there: fewest made-up words, your verdict 12 Dec; new English listeners start on it, 13 Dec; Arabic commands tested by you 15 Dec: about half worked, more testing later) (en/ar; about 0.76 s per command vs Turbo 0.27 s). Pick it per job for recordings: 80 min in 79 s, no dropped passages, word times; auto language voted on Turbo; translate → the text model; clips under 4 s → Turbo; dictionary not used; is on `/v1` as `cohere-transcribe-2` (Turbo-AR as `large-v3-turbo-ar`), 11 Dec; you tested it 11 Dec on a 48-min Arabic recording (53 s, "super great") | #93, owner 9 Dec | Done & tested |
| Compare models | — | Compare a job on Turbo, Cohere or Turbo · Arabic dialects and keep the transcript you want (Large-v3 retired 28 Dec) | #26, P7, owner 28 Dec | Built – awaiting owner test |
| Mic picker and quiet-mic warning | Quiet-mic problem on the 22 Oct call | Mic picker, quiet-mic warning, "No speech detected on your mic" | #30 | Done & tested |
| Transcribe from a link | — | Paste a YouTube or audio link, preview, then queue (with safety checks) | P3.8 S4 | Done & tested |
| Quiet or whispered speech | — | Boost: auto / off / always, shown on the job | P3.8 S2 | Done & tested |
| Full card no longer fails a job | Same call failed 3× with "not enough GPU memory" | Frees idle models, then waits and retries for up to about 5 min | BUG-11 (bug batch, 1 Nov) | Done (live) |

## 2. Transcript editing, vocabulary, search, clean-up

| Area | Before | After (now) | Requirement / decision ref | Status |
|---|---|---|---|---|
| Timestamps / Full text | Timed lines only | Toggle on the transcript card | #1a | Done & tested |
| Personal vocabulary | — | Saved names and terms used on every job and in Live; import / export; its own System → Dictionary tab | P3.8 S1, #33, #51 | Done & tested |
| Edit lines, learn from fixes | — | Pencil on any line; your fixes suggest new terms, never added automatically | P3.8 S6, #39, #40 | Done & tested |
| Search all transcripts | — | By words, or by meaning (switch is off by default); jump to the moment | P3.8 S3/S7, #35, #41 | Done & tested |
| Search inside History | Separate Search page | One search field inside History | #52b | Done & tested |
| Clean up transcript | — | Local text model fixes names, terms and punctuation; you can switch between Original and Cleaned | P3.8 S5, #38 | Done & tested |
| Cleaned vs original | One view at a time | Side by side, with each run's model and log, and Show changes | #46 | Done (live) |
| Speakers in a transcript | One unlabelled transcript | Find speakers runs on the Mac (in its own process); Speakers tab, chat bubbles per speaker, rename; People page with voice samples and Play; Remember voice shows ✓ Remembered; you tested 13 Nov on the podcast (4 speakers named) and a second Arabic recording (speakers split) | P4, A47, A77, 78-1 | Done & tested |
| Names from introductions | — | "I'm … / my name is … / أنا … / اسمي …" names the speaker who introduced themselves (suggested on the chip, you confirm); reads the whole transcript; you tested 13 Nov (optional step, passed) | P4 S4b, A87 | Done & tested |
| Why a voice can't be remembered | Remember voice silently did nothing | Says why: too little speech, audio deleted, or "Find speakers again to remember" (opens Re-run speakers); ✓ Remembered clears after a People change | P4 QA fixes (e7a7d96) | Done (live) |

## 3. Documents & exports

| Area | Before | After (now) | Requirement / decision ref | Status |
|---|---|---|---|---|
| Requirements document + English translation | Made outside the app by the skill | Generated from any transcript, as HTML + PDF; any dialect; machine name per document; long translations in parts; prompts editable in the UI | P1, P3, #10b | Done & tested |
| Document provider | Claude API only | Claude, OpenAI, OpenCode Zen / Go (with its session header) or custom; keys added in the UI; searchable model picker that loads only when opened | #10, #10a, #19c | Done & tested |
| Meeting type | One document type | Picks a software spec or general meeting notes; documents always in English | #10c, #10d | Done & tested |
| Documents panel | — | One card per document with Open and PDF; .txt / .srt / .json downloads (separate name for the timestamped .txt) | #13, #6, #19a | Done & tested |
| Retention | — | Audio 7 days by default; transcripts and documents Never by default; confirm before deleting | #9b | Done (live) |
| Documents folder on the Mac | — | Every document is copied to `~/Downloads/whisper-asr/<recording>/`; retention never deletes there | owner 21 Oct | Done (live) |
| Documents folder on Linux | Silently not saved on the laptop | Same folder, owned by the logged-in user (never root); a failed copy is shown in the Documents panel with the reason; `make fix-output-owner` repairs a root-owned folder | BUG-13 (2 Nov; live 8 Nov; you tested 8 Nov) | Done & tested |

## 4. Workers & machines

| Area | Before | After (now) | Requirement / decision ref | Status |
|---|---|---|---|---|
| Choose the machine | One Mac worker | Workers list; pick the default and override per job; a missing model shows a banner with a download | P1.5, #11 | Done & tested |
| Watchdog | — | The worker restarts by itself | owner 21 Oct | Done & tested |
| This machine card | — | Detects the OS, chip, memory and LM Studio; sets up and starts the worker from the app | #29 | Done & tested |
| Laptop CUDA worker | A separate homelab project | Built from this repo; Turbo, Cohere and Turbo · Arabic dialects; real VRAM; same screens as the Mac | P7 | Done & tested |
| App on the laptop | Mac only | Same app on the laptop and the LAN | P7 | Done & tested |
| Laptop worker dashboard | Full dashboard | Statistics only, worker token required, live speed chart | #53 | Done (live) |
| Remote worker setup | Add a worker by hand | One command plus a pairing code; wizard with live progress. You tested it 10 Nov: this Mac's app set up the GPU laptop end to end (Ready, 4 models). The reverse (laptop app → a Mac as worker) is fixed and live — see "Mac as a remote worker" | #50 | Done & tested |
| GPU sharing | Nothing was freed (the list was empty) | Any idle model may be unloaded, except the ones you protect (a compact dropdown with checkboxes); the card explains itself | BUG-11 batch, #63 | Done & tested |
| Unload when idle | One idle unload | Its own timer for Whisper, the text model and the voice model; countdown on the Worker card; Unload or Remove from disk on demand | MI, #64n–p, #48 | Done & tested |
| Unload when idle, Mac worker | Whisper only | The Mac MLX worker follows the same per-model timers | MI Mac half (owner-tested 2 Nov) | Done & tested |
| "This Mac" on Linux | Linux offered "This Mac (same machine)" | Hidden on Linux; Linux says "This machine" | BUG-12 | Done & tested |
| VRAM kept by llama-server | A text-model process could keep its GPU memory after an unload | A stray text-model process is found, shown in the worker's health and stopped before a load needs the room; Home Assistant commands, jobs and Live free one idle model and retry once when short of GPU memory (never a protected one) | BUG-11 (fix approved 7 Nov; live 8 Nov) | Done (live) |
| Laptop Restart/Stop button | Shows "Set up" when the worker already runs | Restart / Stop, plus a warning when the app is open on the network | Clean-up batch (A76) — you tested Stop/Restart on the laptop 11 Nov; Mac Restart tested 11 Nov | Done & tested |
| Mac as a remote worker | Setup from another app fails on a Mac ("no checkout"; wrong "CPU" message; port bugs) | Pair this Mac's existing worker with its own token on port 9002 (local app untouched); a Mac with no worker downloads the worker from the app (no repo), runs at login; correct Apple Silicon / Intel messages | #50 fix (merged 1857cc7, 11 Nov; QA + review); your test from the laptop's console still owed | Done (live) |

## 5. Text & voice models

| Area | Before | After (now) | Requirement / decision ref | Status |
|---|---|---|---|---|
| Text model source | — | LM Studio, Ollama, built-in or cloud, with a test; used for clean-up and translate | #37 | Done & tested |
| Cloud AI keys, clearer names | Keys under a "Documents" tile / "Document generation" card; hints said "System → Wording" / "System → Providers" | Own "Cloud" group with a **Cloud AI** tile and card; the Text model note lists everything it does; every hint says "System → Text model" or "System → Cloud AI"; Mac/Linux pills; you tested the wording 13 Nov | #81 (option A, 13 Nov) | Done & tested |
| Built-in model list | Qwen2.5 rows | Worker-computed list: Qwen3.5 2B suggested, 4B/9B, Qwen3.8 distills | #47, #47h | Done (live) |
| Custom Hugging Face models | — | Add a GGUF by repo id or URL: pinned and verified, with Remove | #49 | Done (live) |
| LM Studio during clean-up | — | Frees Whisper, loads only if needed, unloads what it loaded | #54 | Done (live) |
| Built-in model engine | Inside the worker; 7.25 GB image | Separate llama-server child; 5.49 GB image; restart after a crash | L13 | Done (live) |
| English voice for Home Assistant | Paradee on a separate Pi | Paradee inside this system, on the CPU | #60 | Done & tested |
| Arabic voice | LFM3-Audio (not good enough); digits read badly | Supertonic 3 on the CPU, chosen in your blind test; numbers, times, money and dates read as words | ARABIC-TTS-EVAL, #65f, Supertonic S1 | Done & tested |

## 6. Dictation (Mac + Linux)

| Area | Before | After (now) | Requirement / decision ref | Status |
|---|---|---|---|---|
| Mac dictation app | — | Whisper Dictate in the menu bar: types at your cursor, keeps the clipboard, permissions survive updates | P8, #55 | Done & tested |
| Linux dictation app | — | GTK bubble + pill, Voice-bars tray icon in six states, six-page Settings, one-click install | P8, #42, #55a, #55c | Done & tested |
| Typing on KDE Wayland | `wtype` blocked by KWin | Pastes through the KDE portal, consent remembered | P8 Linux | Done & tested |
| Shortcut mode | Press to start and stop only | Choice of Hold to talk / Press to start and stop | P8, 29 Oct | Done & tested |
| Single-key shortcut | Two-key chords (⌃⌥D, Meta+Ctrl+D) | Right ⌥ on the Mac, Right Ctrl on Linux | #59, L12 | Done & tested |
| Translate key | — | Second key translates into 26 languages; English uses the text model (the Large-v3 backup was retired 28 Dec) | P8, D3, owner 28 Dec | Built – awaiting owner test |
| Dictation clean-up | Raw text pasted | Cleaned by the text model, with guards (never pastes a word list; says when no model is available) | P8 GS-5/GS-6, #58 | Done & tested |
| Mac/Linux parity | Linux behind the Mac | Same core on both: clean-up, Retry, refused shortcuts, clipboard restore | GS-6, L10 | Done & tested |
| Linux call recording | Only the Mac could record calls | The Linux app spots a call app using the mic (8 s), asks "Record this call?" (one-time notice first), records You + Others, uploads as a meeting; kept with Retry if the upload fails; you tested it 11 Dec (Google Meet in Brave: offered, recorded, uploaded, transcribed) | P5 S10, A79, #80 | Done & tested |

## 7. Home Assistant & LM Studio proxy

| Area | Before | After (now) | Requirement / decision ref | Status |
|---|---|---|---|---|
| Home Assistant speech-to-text | — | Wyoming listeners: Assist EN on Cohere, Assist AR on Turbo · Arabic dialects; each listener has a fixed language; Connections tab with listeners, network access and setup help | P10, #56 | Done & tested |
| Home Assistant text-to-speech | — | Speak EN (Paradee) and Speak AR (Supertonic) | P10, #60, #65 | Done & tested |
| LM Studio conversation proxy | — | Proxy on :10320 hands the GPU between speech and chat | P10 MP, #64 | Done & tested |
| "Busy" during a model reload | A request over the limit (4 at once) got "busy" at once, e.g. while LM Studio reloaded a model | Extra requests wait in line, first come first served (up to 2 min, 16 waiting), then run; no unload/reload between back-to-back calls (real LM Studio test 16 Dec: pass) | owner 16 Dec | Done & tested |
| Chat + embeddings together | A chat and an embedding request on different models at once made LM Studio unload the running model; both failed | The proxy runs one model at a time (the other waits in line), loads a cold model with one request first, retries LM Studio load errors once | owner 16 Dec | Done & tested |
| Embeddings for OpenAI SDK apps | The SDK asks for base64; LM Studio sent plain numbers, the app read them wrong and search found nothing | The proxy converts to base64 when asked; a model switch unloads the previous model first, so loading another no longer runs out of GPU memory | owner 16 Dec | Done & tested |
| "Model is unloaded." error | Home Assistant's follow-up call failed | Chat model kept 5 s after an answer, plus one retry | BUG-8 | Done & tested |
| One GPU for the whole voice loop | LM Studio's model was never freed for a transcription | Speech, chat and voice models free the card for each other | DR-3, BUG-7 | Done & tested |
| Proxy serves as LM Studio | OpenAI-style chat only | LM Studio's own chat, embeddings, stored responses (read + stop; delete blocked) and every read; MCP stripped unless allowed; downloads only with Manage models; the screen lists every route and names each request | #66 (66a–66f, Q1–Q3); you tested 7 Nov | Done & tested |
| API keys per client | One shared API_KEY and one proxy key | A named key per app (shown once, rotate, revoke, last used), for the transcription API, MCP and the LM Studio proxy (several proxy keys); "Require a key" switches; card in System → Storage & access | owner 8–9 Nov; you tested 9 Nov | Done & tested |
| Arabic dialect model for Assist AR | Assist AR on Whisper Large-v3 (dialect words dropped or turned into standard Arabic) | Whisper Turbo · Arabic dialects (13 dialects incl. Sudanese): one Download on the Models card (3.2 GB, converted to 1.6 GB, original deleted); Assist AR switched automatically with a one-time note, Large-v3 answers until it's downloaded; Arabic only, no word list; each listener has a fixed language | #68 (owner 7 Nov; you tested 8 Nov) | Done & tested |
| Hearing you from across the room | Quiet far-away commands were thrown away as silence (about 30% in testing) | Every Home Assistant command is cleaned and boosted before transcription; noise, knocks and TV are not turned into words; each request shows its level ("quiet input · +N dB", "level ok"…) | #70 (owner 8 Nov); you tested 9 Nov ("better", still monitoring) | Done & tested |
| Home Assistant voice test | Tested by hand | `make ha-test`: one command checks English and Arabic commands (clear, quiet, far away), noise, both voices, refusals, speed and the proxy on a throwaway copy (42 checks, ~30 s); `--live` for a read-only check from an allowed device | L11 (built 9 Nov) | Done (live) |
| Arabic dialect model for recordings | Dialect model only for Home Assistant | Pick "Turbo · Arabic dialects" per transcription and in Compare (Arabic only, about 3× faster than Large-v3); line timings estimated from punctuation, with a note; Large-v3 stays the default | #68, owner 8 Nov; you tested 9 Nov | Done & tested |
| Arabic dialect model on the Mac | Turbo · Arabic dialects only on the laptop GPU worker; hidden on the Mac | The Mac worker offers it too: Download on the Models card fetches the public model and converts it on that Mac (~1 min incl. download, 1.6 GB); jobs, Compare and Arabic listeners use it (listeners switch once downloaded); ~55× realtime on the Mac, about 3× faster than Large-v3; line timings estimated as on the laptop | #68 Mac, owner 19 Nov (option B); live 19 Nov (3307b4e) | Done (live) |

## 8. Console UI & settings

| Area | Before | After (now) | Requirement / decision ref | Status |
|---|---|---|---|---|
| Design approval before building | — | Every screen change shown current vs new (2× images for your 2560×1440 screen) and approved in decisions.md before it was built | R2, R4 | Done (live) |
| Buttons and switches | Faint and hard to see | Visible buttons, contrast at least 3:1, clear switches and tabs | #12, #17, #19 | Done & tested |
| Job page layout | Actions at the bottom; "New" button | Actions on top and sticky; Upload another; View · Transcript · Documents | #15, #16, #18 | Done & tested |
| System page | One long page | Six tabs; always opens on This machine; every page opens at the top | #32, #51, 29 Oct | Done & tested |
| System tab overhaul | One long page per tab, grown card by card; Worker vs Workers confusing; on/off shown three ways | Design approved (9 Nov): each tab is a list of tiles with one section open beside it (no long scrolling), one Workers tile with This Mac's details inside its row, Models and Voices tiles, one status chip, one switch, Storage and Text as tiles, phone picker. Built and live on the Mac (8c80ca6); QA 60 views + Linux/offline variants; you tested it on the Mac (9 Nov: "perfect"); pushed for the laptop | #71 (1b d, 2–11), 9 Nov | Done & tested |
| One page per recording | Separate pages | Tabs: Transcript · Compare · Clean up · Summary; one Transcribe button | #52 | Done & tested |
| Phone and tablet layout | History table wider than the phone screen; clipped cards on tablets | Two-line rows, 44 px targets, tab bar that fits, "No speech" state; proper 768–1180 px tablet layout | #52f, 28 Oct, 2 Nov fixes | Done (live) |
| History ⋯ menu on the phone | Retry buttons drew over the menu | Menu sits above every row | phone menu fix, 1 Nov | Done & tested |
| Live screen updates | Some pages needed a refresh (e.g. a new voice); a change on another device never showed | Every screen updates by itself within about a second (GPU worker changes within 2 s); a form you're editing keeps your edits with a "Changed elsewhere · Reload" note; a Live / Reconnecting / Offline / Signed out chip in the top bar | owner 1 Nov, #69 (69a, 69b); you tested live listener changes 8 Nov | Done & tested |

## 9. Cloud transcription (P6)

| Area | Before | After (now) | Requirement / decision ref | Status |
|---|---|---|---|---|
| Cloud module (Groq + OpenAI) | Local only | Separate module for Groq and OpenAI; keys never logged; audio split under 25 MB; a resume is never billed twice; you tested 9 Nov (10.5 min on Groq Turbo in 2.6 s, ≈ $0.01 estimate; Run on This Mac not exercised — it only shows on a waiting/failed cloud job) | P6, #67 1A/3A/9A | Done & tested |
| Cloud worker type | — | Groq / OpenAI as a worker type with a free key Test; never the system default or a fallback; you added Groq, Test passed, removed it (9 Nov) | P6, #67 1A/2A | Done & tested |
| Cloud job routing | — | Only "default for new transcriptions"; never used by Live, dictation, MCP or /v1 (Home Assistant using cloud: requested 9 Nov, parked — revisit if HA moves off the GPU laptop); estimated cost per job; clear failure with Run on This Mac; you tested 9 Nov (10.5 min on Groq Turbo in 2.6 s, ≈ $0.01 estimate; Run on This Mac not exercised — it only shows on a waiting/failed cloud job) | P6, #67 2A/4A–7A | Done & tested |
| Cloud screens | — | All 15 approved (6 Nov): cloud row in Workers, Add worker → cloud service, grouped worker picker with the privacy note, job cost and failure states (Add/Test/Remove and job cost checked by you 9 Nov; Run on This Mac optional); you tested 9 Nov (10.5 min on Groq Turbo in 2.6 s, ≈ $0.01 estimate; Run on This Mac not exercised — it only shows on a waiting/failed cloud job) | P6, #67 (67a1–67e, 67e = A) | Done & tested |

## 10. Security & setup

| Area | Before | After (now) | Requirement / decision ref | Status |
|---|---|---|---|---|
| Host stays clean | — | Everything in Docker except the small Mac GPU worker | R3 | Done & tested |
| Localhost only | — | Binds to 127.0.0.1 by default; LAN only when you choose (the 23 Oct LAN incident is fixed) | owner 21 Oct, 23 Oct | Done (live) |
| Access password | — | Optional password for LAN use; `make reset-password` if you lose it | P7 | Done (live) |
| HTTPS for phones | Mic blocked over plain LAN HTTP | Optional self-signed HTTPS (`make tls`) | README | Done (live) |
| Worker token | — | Token required on the worker and its dashboard | #50 S0, #53 | Done (live) |
| `make up` setup choice | — | App + local worker, or app only | #27 | Done (live) |
| API for other tools | — | OpenAI/Groq-compatible `/v1` (used by Hermes) and MCP for Claude and LM Studio; Claude Desktop can write the documents through MCP with no API key | P1 | Done & tested |
| Node security patch | Unpatched Node image | Pinned to the patched 22.23.4 | owner 21 Oct | Done (live) |
| Git repo, tests and public copy | — | Project in git; public copy sanitized and scanned before every push; tests use fakes, never your keys | owner 21 + 27 Oct | Done (live) |
| Handoff note | — | `docs/HANDOFF.md` lets another session (Mac or laptop) continue | owner 21 Oct | Done (live) |

## Requirements coverage

Score: 81 done · 3 partly · 7 not yet (91 requests)

| Ref | What was asked | Covered by | Coverage |
|---|---|---|---|
| R1 | An app using my local Whisper model (the record-transcripting one) | 1 › Local transcription app | ✅ |
| R2 | Architect it, then show design mockups before building | 8 › Design approval before building | ✅ |
| R3 | Build everything in Docker; keep the OS clean | 10 › Host stays clean | ✅ |
| R4 | HD images | 8 › Design approval before building | ✅ |
| A1 | Localhost only | 10 › Localhost only | ✅ |
| A2 | Audio retention from the UI, default 1 week | 3 › Retention | ✅ |
| A3 | Retention for transcripts and documents, with Never and a confirm | 3 › Retention | ✅ |
| A4 | No GPU or memory used when nothing is transcribing | 4 › Unload when idle | ✅ |
| A5 | Max upload 5 GB | 1 › Upload size | ✅ |
| A6 | Requirements document + English translation from a transcript | 3 › Requirements document + English translation | ✅ |
| A7 | Provider Claude, OpenAI, OpenCode Zen / Go or custom, keys in the UI | 3 › Document provider | ✅ |
| A8 | Searchable model picker listing the models my key can use | 3 › Document provider | ✅ |
| A9 | Document A detects a software vs a general meeting | 3 › Meeting type | ✅ |
| A10 | Transcripts in any language, documents always in English | 3 › Meeting type | ✅ |
| A11 | Generic dialect wording, machine name, long translations in parts, editable prompt | 3 › Requirements document + English translation | ✅ |
| A12 | MCP server for Claude and LM Studio | 10 › API for other tools | ✅ |
| A13 | Claude Desktop writes the documents through MCP, no API key | 10 › API for other tools | ✅ |
| A14 | Groq-compatible, so Hermes can use it for speech-to-text | 10 › API for other tools | ✅ |
| A15 | Timestamps / Full text switch | 2 › Timestamps / Full text | ✅ |
| A16 | More noticeable switches and tabs everywhere | 8 › Buttons and switches | ✅ |
| A17 | Default language Auto | 1 › Default language | ✅ |
| A18 | Auto detects the language first | 1 › Auto language detection | ✅ |
| A19 | Pick which machine the model runs on | 4 › Choose the machine | ✅ |
| A20 | Detect a missing model and suggest a download | 4 › Choose the machine | ✅ |
| A21 | Record my mic and the other people in a call | 1 › Call recording | ✅ |
| A22 | Show who spoke: You vs Others | 1 › Call recording | ✅ |
| A23 | Clearer documents panel: one card per document | 3 › Documents panel | ✅ |
| A24 | Transcript actions at the top, always reachable | 8 › Job page layout | ✅ |
| A25 | "New" becomes "Upload another" | 8 › Job page layout | ✅ |
| A26 | Buttons clearly visible everywhere | 8 › Buttons and switches | ✅ |
| A27 | Clearer header and toolbar | 8 › Job page layout | ✅ |
| A28 | Restart the worker if a job stalls (watchdog) | 4 › Watchdog | ✅ |
| A29 | Remove Whisper's fake filler lines | 1 › Fake filler lines | ✅ |
| A30 | Put the project in a git repository | 10 › Git repo, tests and public copy | ✅ |
| A31 | Patch Node.js for the 21 Oct security release | 10 › Node security patch | ✅ |
| A32 | Don't use my provider credit in tests | 10 › Git repo, tests and public copy | ✅ |
| A33 | Button outlines at 3:1 contrast | 8 › Buttons and switches | ✅ |
| A34 | Separate file name for the timestamped .txt | 3 › Documents panel | ✅ |
| A35 | A muted call track shows a flat meter | 1 › Call recording | ✅ |
| A36 | System page doesn't call OpenCode until I open a picker | 3 › Document provider | ✅ |
| A37 | Use the same app on my RTX 4070 laptop | 4 › App on the laptop | ✅ |
| A38 | Recording must not stop when I switch pages | 1 › Safe recording | ✅ |
| A39 | Remove fake "Thank you." lines on my side of calls | 1 › Fake filler lines | ✅ |
| A40 | Show the hidden (filtered) lines when I want | 1 › Fake filler lines | ✅ |
| A41 | Live transcript while recording, on/off | 1 › Live transcription | ✅ |
| A42 | Mark important moments during a meeting | 1 › Live transcription | ✅ |
| A43 | Transcribe with Groq or OpenAI instead of the Mac | 9 › Cloud worker type; 9 › Cloud job routing | ✅ |
| A44 | Warn when my mic is too quiet; pick the microphone | 1 › Mic picker and quiet-mic warning | ✅ |
| A45 | Detect this machine and set it up as a worker | 4 › This machine card | ✅ |
| A46 | Use Whisper large-v3 (Live stays on Turbo) | 1 › Model choice; later retired: Dropped by decision › Whisper Large-v3 (owner 28 Dec) | ✅ |
| A47 | Detect how many people spoke (diarization) | 2 › Speakers in a transcript (you tested 13 Nov) | ✅ |
| A48 | Connect Google Meet: import with names and attendance | Transcript-file import with names is live (P5). Google sign-in moves to the desktop app (P12, owner 18 Nov) | ⬜ |
| A49 | Connect Microsoft Teams: import with names and attendance | Transcript-file import with names is live (P5). Microsoft sign-in moves to the desktop app (P12, owner 18 Nov) | ⬜ |
| A50 | Name the real speakers from the meeting's own transcript | not yet: P5 | ⬜ |
| A51 | Documents list attendees, title, date, action-item owners | not yet: P5 | ⬜ |
| A52 | A handoff note so another session can continue | 10 › Handoff note | ✅ |
| A53 | Voice assistant key | P8.1 item 4 — you tested 11 Nov | ✅ |
| A54 | Edit selected text by voice | P8.1 item 3 — you tested 10 Nov | ✅ |
| A55 | Clean up in the right tone for each app | P8.1 item 2 — you tested 10 Nov | ✅ |
| A56 | Streaming dictation | P8.1 item 5 — you tested 11 Nov | ✅ |
| A57 | Dictation history | P8.1 item 1 — you tested 10 Nov | ✅ |
| A58 | Clean up never pastes a dictionary list; says when no text model | 6 › Dictation clean-up | ✅ |
| A59 | Echo detection on calls without headphones | P4 S5 — live on the Mac. To finish: one real call of yours without headphones (Mac speakers, 3–5 min, Mic + call audio), then we tune it | 🟡 |
| A60 | "This is me" and several people around one mic | 2 › Speakers in a transcript — "This is me" is built; you saved your own voice 13 Nov and it matched your speaker at 82% in a new recording. Several people around one mic are split into speakers, and when two talk at once the line is now split where the voice changes (live on the Mac 16 Nov, word times; 9/10 cuts right) — your check on a real recording is still open | 🟡 |
| A61 | Resume recording into the same transcript after a break | P9 Record more → part 2 — you tested 16 Nov | ✅ |
| A62 | Connectors: Slack, Linear/GitHub issues, after my approval | not yet: P9.2 | ⬜ |
| A63 | API keys per client, revocable one by one | 7 › API keys per client | ✅ |
| A64 | A "thinking" level per task | Clean-up batch — you tested 11 Nov | ✅ |
| A65 | Provider keys checked as I type | Clean-up batch — you tested 11 Nov | ✅ |
| A66 | Personal vocabulary, learning from my corrections | 2 › Personal vocabulary | ✅ |
| A67 | Boost quiet or whispered speech | 1 › Quiet or whispered speech | ✅ |
| A68 | Dictate into any app with a hotkey (Whisper Dictate) | 6 › Mac dictation app; 6 › Linux dictation app | ✅ |
| A69 | Same dictation on the Linux laptop (Wayland) | 6 › Typing on KDE Wayland | ✅ |
| A70 | One dictation key with auto language; a second key translates | 6 › Translate key | ✅ |
| A71 | Polish (Clean up) for dictation | 6 › Dictation clean-up | ✅ |
| A72 | Search all transcripts, by words or meaning | 2 › Search all transcripts | ✅ |
| A73 | Transcribe from a YouTube or audio link | 1 › Transcribe from a link | ✅ |
| A74 | Auto-correct with my local model, keeping the original | 2 › Clean up transcript | ✅ |
| A75 | Choose the clean-up / translate model: LM Studio, Ollama, built-in, cloud | 5 › Text model source | ✅ |
| A76 | Laptop: Restart/Stop instead of "Set up"; warn when open on the network | Clean-up batch — Mac Restart tested by you 11 Nov; laptop Stop/Restart tested 11 Nov (pass after a helper restart; HA 42/42 after) | ✅ |
| A77 | Remember people's voices; a rename sticks | 2 › Speakers in a transcript — Remember voice and rename you tested 13 Nov; a new recording you uploaded afterwards named its speakers automatically from the saved voices (you confirmed 13 Nov). Voices scoring under 65% stay unnamed (#83 suggestion dropped by you, 16 Nov) | ✅ |
| A78 | Calendar link + calendars for title and attendees | not yet: P5 | ⬜ |
| A79 | Offer "Record this call?" when a call starts, with a consent notice | 6 › Linux call recording (8 Dec, you tested it 11 Dec) + the Mac app (17 Nov) | ✅ |
| A80 | OpenCode Go works from this app | 3 › Document provider | ✅ |
| A81 | Simpler layout (#52) | 8 › One page per recording | ✅ |
| A82 | System page opens on This machine; pages jump to the top | 8 › System page | ✅ |
| A83 | Mac dictation (first working version) | 6 › Mac dictation app | ✅ |
| A84 | Home Assistant voice through Wyoming | 7 › Home Assistant speech-to-text | ✅ |
| A85 | Parakeet v2 for fast English on both machines | Built and tested (P11); later retired: Dropped by decision › Parakeet v2 (owner 28 Dec) | ✅ |
| A86 | Arabic dialect model (oddadmix Turbo) for Arabic; each listener expects its own language only | 7 › Arabic dialect model for Assist AR | ✅ |
| A87 | Name speakers from their self-introductions ("I'm Jon…") | 2 › Names from introductions (you tested 13 Nov) | ✅ |

## Not yet / planned

| Item | Before | After (planned) | Ref | Status |
|---|---|---|---|---|
| Dictation history, re-transcribe | Each dictation was an anonymous "API" job; clean-up text, paste result and failed takes were lost | Every dictation kept even when a step fails: own Dictation page (copy, re-transcribe, re-run clean-up, delete, clear), Keep dictation history switch, Mac menu Recent Dictations (click copies), failed take kept as Retry Last Take; you tested 10 Nov (Arabic take in Slack, pasted) | P8.1, #72 (72-1 B, 72-2–72-4), 9 Nov | Done & tested |
| Tone per app | One clean-up style for every app | Style "Per app": email Formal, chat Casual, code & terminals Plain (no AI), browsers by site (Gmail, Slack…); your own rules incl. Off; code-safety check; tone shown on each take; Tone per app section in Text & documents; you tested 10 Nov ("working fine") | P8.1, #73 (73-1 A, 73-2–73-5), 10 Nov | Done & tested |
| Edit by voice | — | Select text, press ⌃⌥E, say "make it formal" / "shorter" / "translate to Arabic": the selection is rewritten (local text model, safety checks, ⌘Z undo, Copy original); edits in Dictation history with Re-run edit; new apps auto-detected by their declared type; you tested 10 Nov ("all good") | P8.1 item 3, #74 (74-1 A, 74-2–74-4), 10 Nov | Done & tested |
| Assistant key | — | Press ⌃⌥A and ask: "summarise my last recording", "what did we say about the budget", translate/copy the last transcript, generate documents (asks first), open; answer card with Copy/Open; uses your Text model (local or cloud); own Assistant settings tile; answers in Dictation history with Ask again ; built and live 11 Nov (2eb4674); you tested 11 Nov | P8.1 item 4, #75 approved 10 Nov | Done & tested |
| Streaming preview | — | words appear in the pill while you speak (~1.35 s to first words with a set language, ~2.3–2.7 s on auto); the document changes once at release; Live preview switch in the console, "Show words while speaking" on the Mac | P8.1 item 5, #76 approved 10 Nov; built and live 11 Nov; you tested 11 Nov | Done & tested |
| Mini app on a remote server | APP_URL in a config file only; password only; self-signed https rejected | Settings → Server: pair with a code (or key/password) + Test; certificate pinned on first use, a changed certificate stops recording; console Pair panel, "Paired" keys, device name on entries; `make dictate-zip` installer (QA 19/19, reviewed; pushed 11 Nov; laptop certificate trust and pairing Mac → laptop tested by you 11 Nov (pair direct to the laptop, not via Caddy); Revoke, "Already removed", pair again and Unpair tested by you 11 Nov after the Mac's fixes; certificate change not tested) | P8.1 item 6 (#77) | Done & tested |
| Speakers, what's left | — | Lines where two people talk at once: a line is now split where the voice changes, using word times (live on the Mac 16 Nov, fe03414; 9/10 cuts right on a real check). The laptop worker update is pending. Echo tuning waits for one real call of yours without headphones | P4 follow-ups | In progress |
| Notes & Collaboration | No notes; the AI only wrote the two documents | Notes workspace (folders, pin, Trash, versions, search), AI Summary with time links, ask a note or all notes, follow-up email draft (never sent by the app), PDF/Markdown export, consent notice, Record more into the same note, Mac "Add Last Dictation to Notes"; you tested 16 Nov (13/13) | P9, #79, #82 | Done & tested |
| Auto-drafted My notes | My notes were typed by hand only | Draft My notes from what you said (your saved voice): a button, an automatic draft after each recording (local model), and your to-dos as checkboxes. Designs approved 16 Nov (#84); built, QA'd (all checks pass after 3 fixes), reviewed, live on the Mac 16 Nov (335d557); old recordings too (17 Nov, c9f72fe). You tested it 17 Nov: 13/13 pass. | Owner, 16 Nov, #84 | Done & tested |
| Connectors | — | Slack, Linear/GitHub issues, after your approval; note templates. Backend built (16 Nov); you approved all 3 screens on the review board 17 Nov (connectors setup, Send from a note, templates); built, QA'd (230/230 browser checks), reviewed twice, live on the Mac 18 Nov (6a8aa79). Your test: (private progress page) | P9.2 | Built – awaiting owner test |
| Integrations (P5) | Meetings were plain recordings; no calendar, attendees or action items | Calendar link (ICS, internet or home network), Meeting box with title/time/attendees, Action items tab (assign, due, done, from Meeting notes), Meeting notes list attendees and action-item owners, History "Meeting" filter, Teams/Meet transcript-file import with names on speakers, web recorder links a take to the event happening now, Mac "Record this call?" (mic + call audio, consent, Apple Calendar). Live 17 Nov (c9f72fe), QA + review passed; owner test skipped (owner, 17 Nov). Linux detection still to come; Microsoft/Google sign-in moves to the desktop app (P12) | P5, #80 | Done (live) |
| Small items | — | "thinking" level per task (refusals remembered only after a retry works), keys checked as you type (format at once, then a free live check; link-local/metadata blocked), a visible far-field boost switch, laptop Restart/Stop (QA + 2 reviews; merged 318eb8a; you tested on the Mac 11 Nov; laptop Stop/Restart tested 11 Nov) | OpenWhispr sweep, #70, A64/A65/A76 | Done & tested |
| Linux mini app in GTK 4 | Linux mini app in GTK 3 (Breeze-GTK look, hand-built pickers, last take only) | GTK 4 + libadwaita: settings pages that save at once, History, Welcome/pairing with the certificate check, own tray; dark pill on layer-shell and KDE shortcuts with hold to talk (part 2); KDE Plasma only, GNOME dropped for now (owner, 11 Nov) | P8.2 — you tested on KDE 11 Nov | Done & tested |
| Desktop app | Console in a browser tab | Console in its own window on the Mac and Linux, plus Microsoft 365/Teams and Google/Meet sign-in (owner, 18 Nov) | P12 | In progress |

## Dropped by decision

| Item | Before | Decision | Ref | Status |
|---|---|---|---|---|
| "Maybe <name>? 61%" voice suggestion | Speakers under 65% stay unnamed | Dropped: too low a match to suggest (owner, 16 Nov) | #83 | Dropped |
| LFM3-Audio voices (Arabic and English) | Speak AR on LFM3; optional Speak EN on LFM3 | Removed as not good enough; Supertonic 3 for Arabic, Paradee stays for English | owner 31 Oct–1 Nov, Supertonic S5 | Dropped |
| LFM3-Audio for speech-to-text and as a voice assistant | Planned engine | Parked: Arabic recognition failed, and it invented tool calls | L1c, 30 Oct | Dropped |
| P11 stage 6 comparison report | Planned | Dropped by you; P11 closed on the laptop | 1 Nov | Dropped |
| Language check before Parakeet in Home Assistant | Turbo checked first (0.92 s) | English listener runs Parakeet directly | owner 1 Nov | Dropped |
| CPU-only worker | Considered | Not planned | #28 | Dropped |
| OmniVoice / Chatterbox Arabic voices | Shortlisted | OmniVoice parked (too costly); Chatterbox lost the blind test | ARABIC-TTS-EVAL | Dropped |
| Qwen2.5 built-in models | Legacy rows | Removed from the list | #47h | Dropped |
| Status-line summary in place of the dashboard cards on the phone | Proposed | Rejected; the cards stay | #52f-f2 | Dropped |
| "Run it on the CPU" switch for Parakeet | Proposed | Read-only line instead | P11 Q3 A | Dropped |
| Whisper Large-v3 | Default final model on both machines; Translate with backup | Retired everywhere, Mac included; Cohere answers its names | owner 28 Dec | Dropped |
| Parakeet v2 | English → Parakeet on the laptop and the Mac (you tested 1 and 9 Nov) | Retired everywhere; Cohere answers its names; 3 GB freed | owner 28 Dec | Dropped |

## Open items

**For you (the owner):**
1. P6: done — you added Groq, tested it and ran a real job (9 Nov, confirmed again 13 Nov). Optional only: Run on This Mac (shows only on a failed/waiting cloud job), one OpenAI call.
2. Were any of the remaining "Done (live)" features already tested by you? (P1.5, P1.6 and P3.4–P3.8 confirmed tested 6 Nov.)


**Waiting on others:**
- Nothing (the Arabic dialect model, #68, was done and tested 8 Nov; its stale items were removed 11 Dec).
