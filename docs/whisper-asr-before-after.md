# Whisper ASR before and after
<!-- eyebrow: For the owner · status 6 Nov 2026 -->

Since 21 Oct the console has grown from a Mac-only transcription page into one app that runs on the Mac and the RTX 4070 laptop. It covers transcription, Live, Compare, clean-up, vocabulary, search, documents, dictation on both machines, Home Assistant voice, and an LM Studio proxy. P1–P3.8, P7, P8, P10 and P11 on the laptop are done. Most of them you have tested. Today the Mac is building **P6 cloud transcription** (Groq + OpenAI) and **Parakeet on the Mac**. The laptop has the **#66 proxy screen** in QA and is investigating **BUG-11**. **BUG-13** (Linux documents folder) is next on the laptop. After that the order is P8.1 → live screen updates → P4 → P9 → P5.

References: P1…P12 = phases in the checklist · S1, S2 … = stages inside a phase · #NN = design decisions in `design/whisper-ui/decisions.md` · BUG-NN = bug entries in `docs/HANDOFF.md` · "tested" = you tested it and the result is recorded in the checklist or HANDOFF.

## Status legend

| Status | Meaning | Rows |
|---|---|---|
| Done & tested | Live, and your test is recorded | 40 |
| Done (live) | Live and checked by QA, no owner test recorded | 34 |
| Built – awaiting test | Built and deployed, your test still owed | 1 |
| In progress | Being built, designed or investigated now | 6 |
| Designed – not built | Mockup approved, no code yet | 0 |
| Planned | In the plan, nothing built | 11 |
| Dropped | Dropped or parked by your decision | 9 |
| **Total** |  | **101** |

## 1. Transcription & jobs

| Area | Before | After (now) | Requirement / decision ref | Status |
|---|---|---|---|---|
| Local transcription app | Run by hand with the record-transcripting skill, no app | Web console on the Mac GPU (MLX), about 35–45× realtime, history, queue | P1, request 1 | Done & tested |
| Default language | Arabic | Auto | #2 | Done & tested |
| Auto language detection | Whisper could translate an English-named opening | Detects first, then fixes the language for every chunk | #2a | Done & tested |
| Wrong language on a recorded Arabic call | A Sudanese Arabic call came out as Indonesian | Auto picks Arabic or English by voting across windows and both lanes; when unsure it uses your default; **Re-run as Arabic / English** on a finished job | BUG-10 | Done & tested |
| Upload size | — | Up to 5 GB, so whole meetings and videos work | owner 21 Oct | Done & tested |
| Call recording | Mic only | Mic + call audio on two channels, labelled You / Others | P1.6, #14, #14a | Done (live) |
| Safe recording | Switching pages lost the recording | Recording keeps going and a bar shows on every page; partial audio is saved; crash recovery; confirm before closing the tab | P3.4, #22, #22a | Done (live) |
| Fake filler lines | "Thank you." and subtitle credits appeared in transcripts | Filler filter, English fillers on calls, 20-second rule; `Hidden lines: N (show)` on every transcript brings them back | #20, #21, change 27b | Done (live) |
| Live transcription | Text only after Stop | Optional live text a few seconds behind; Faster / Balanced / Accurate; ⚑ Mark moments | P3.5, #23, #23a | Done (live) |
| Model choice | Turbo only | Large-v3 is the default for final transcripts; Turbo for Live; choose per job | P3.7, #24, #26 | Done (live) |
| Compare models | — | Compare a job on Turbo vs Large-v3 and keep the transcript you want | #26, P7 | Done & tested |
| Mic picker and quiet-mic warning | Quiet-mic problem on the 22 Oct call | Mic picker, quiet-mic warning, "No speech detected on your mic" | #30 | Done (live) |
| Transcribe from a link | — | Paste a YouTube or audio link, preview, then queue (with safety checks) | P3.8 S4 | Done (live) |
| Quiet or whispered speech | — | Boost: auto / off / always, shown on the job | P3.8 S2 | Done (live) |
| Parakeet v2 on the laptop | English ran on Whisper | English → Parakeet (Home Assistant commands about 0.3 s on the processor); other languages → Large-v3, chunk by chunk | P11 S1a–S5 | Done & tested |
| Parakeet on the Mac | Parakeet on the laptop only | MLX Parakeet engine in the Mac worker (`make setup-parakeet`), engine being built | P11 S1b | In progress |
| Full card no longer fails a job | Same call failed 3× with "not enough GPU memory" | Frees idle models, then waits and retries for up to about 5 min | BUG-11 (bug batch, 1 Nov) | Done (live) |

## 2. Transcript editing, vocabulary, search, clean-up

| Area | Before | After (now) | Requirement / decision ref | Status |
|---|---|---|---|---|
| Timestamps / Full text | Timed lines only | Toggle on the transcript card | #1a | Done & tested |
| Personal vocabulary | — | Saved names and terms used on every job and in Live; import / export; its own System → Dictionary tab | P3.8 S1, #33, #51 | Done (live) |
| Edit lines, learn from fixes | — | Pencil on any line; your fixes suggest new terms, never added automatically | P3.8 S6, #39, #40 | Done (live) |
| Search all transcripts | — | By words, or by meaning (switch is off by default); jump to the moment | P3.8 S3/S7, #35, #41 | Done (live) |
| Search inside History | Separate Search page | One search field inside History | #52b | Done & tested |
| Clean up transcript | — | Local text model fixes names, terms and punctuation; you can switch between Original and Cleaned | P3.8 S5, #38 | Done (live) |
| Cleaned vs original | One view at a time | Side by side, with each run's model and log, and Show changes | #46 | Done (live) |

## 3. Documents & exports

| Area | Before | After (now) | Requirement / decision ref | Status |
|---|---|---|---|---|
| Requirements document + English translation | Made outside the app by the skill | Generated from any transcript, as HTML + PDF | P1, P3 | Done & tested |
| Document provider | Claude API only | Claude, OpenAI, OpenCode Zen / Go or custom; keys added in the UI; searchable model picker that loads only when opened | #10, #10a, #19c | Done & tested |
| Meeting type | One document type | Picks a software spec or general meeting notes; documents always in English | #10c, #10d | Done & tested |
| Documents panel | — | One card per document with Open and PDF; .txt / .srt / .json downloads (separate name for the timestamped .txt) | #13, #6, #19a | Done (live) |
| Retention | — | Audio 7 days by default; transcripts and documents Never by default; confirm before deleting | #9b | Done (live) |
| Documents folder on the Mac | — | Every document is copied to `~/Downloads/whisper-asr/<recording>/`; retention never deletes there | owner 21 Oct | Done (live) |
| Documents folder on Linux | Silently not saved on the laptop | Same folder, owned by the logged-in user (never root); a failed copy is shown to you | BUG-13 (2 Nov) | Planned |

## 4. Workers & machines

| Area | Before | After (now) | Requirement / decision ref | Status |
|---|---|---|---|---|
| Choose the machine | One Mac worker | Workers list; pick the default and override per job; a missing model shows a banner with a download | P1.5, #11 | Done & tested |
| Watchdog | — | The worker restarts by itself | owner 21 Oct | Done (live) |
| This machine card | — | Detects the OS, chip, memory and LM Studio; sets up and starts the worker from the app | #29 | Done (live) |
| Laptop CUDA worker | A separate homelab project | Built from this repo; Turbo + Large-v3; real VRAM; same screens as the Mac | P7 | Done & tested |
| App on the laptop | Mac only | Same app on the laptop and the LAN | P7 | Done & tested |
| Laptop worker dashboard | Full dashboard | Statistics only, worker token required, live speed chart | #53 | Done (live) |
| Remote worker setup | Add a worker by hand | One command plus a pairing code; wizard with live progress | #50 | Built – awaiting test |
| GPU sharing | Nothing was freed (the list was empty) | Any idle model may be unloaded, except the ones you protect (a compact dropdown with checkboxes); the card explains itself | BUG-11 batch, #63 | Done & tested |
| Unload when idle | One idle unload | Its own timer for Whisper, the text model and the voice model; countdown on the Worker card; Unload or Remove from disk on demand | MI, #64n–p, #48 | Done & tested |
| Unload when idle, Mac worker | Whisper only | The Mac MLX worker follows the same per-model timers | MI Mac half (owner-tested 2 Nov) | Done & tested |
| "This Mac" on Linux | Linux offered "This Mac (same machine)" | Hidden on Linux; Linux says "This machine" | BUG-12 | Done & tested |
| VRAM kept by llama-server | A text-model process could keep its GPU memory after an unload | Laptop is measuring which process holds it; fix proposal next | BUG-11 (open part) | In progress |

## 5. Text & voice models

| Area | Before | After (now) | Requirement / decision ref | Status |
|---|---|---|---|---|
| Text model source | — | LM Studio, Ollama, built-in or cloud, with a test | #37 | Done (live) |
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
| Translate key | — | Second key translates into 26 languages; English uses the text model first, Large-v3 as backup | P8, D3 | Done & tested |
| Dictation clean-up | Raw text pasted | Cleaned by the text model, with guards (never pastes a word list; says when no model is available) | P8 GS-5/GS-6, #58 | Done & tested |
| Mac/Linux parity | Linux behind the Mac | Same core on both: clean-up, Retry, refused shortcuts, clipboard restore | GS-6, L10 | Done & tested |

## 7. Home Assistant & LM Studio proxy

| Area | Before | After (now) | Requirement / decision ref | Status |
|---|---|---|---|---|
| Home Assistant speech-to-text | — | Wyoming listeners: Assist EN (Parakeet) and Assist AR (Whisper); Connections tab with listeners, network access and setup help | P10, #56 | Done & tested |
| Home Assistant text-to-speech | — | Speak EN (Paradee) and Speak AR (Supertonic) | P10, #60, #65 | Done & tested |
| LM Studio conversation proxy | — | Proxy on :10320 hands the GPU between speech and chat | P10 MP, #64 | Done & tested |
| "Model is unloaded." error | Home Assistant's follow-up call failed | Chat model kept 5 s after an answer, plus one retry | BUG-8 | Done & tested |
| One GPU for the whole voice loop | LM Studio's model was never freed for a transcription | Speech, chat and voice models free the card for each other | DR-3, BUG-7 | Done & tested |
| Proxy serves as LM Studio | OpenAI-style chat only | LM Studio's own API, embeddings, stored responses; backend done, screen in QA | #66 | In progress |

## 8. Console UI & settings

| Area | Before | After (now) | Requirement / decision ref | Status |
|---|---|---|---|---|
| Buttons and switches | Faint and hard to see | Visible buttons, contrast at least 3:1, clear switches and tabs | #12, #17, #19 | Done & tested |
| Job page layout | Actions at the bottom; "New" button | Actions on top and sticky; Upload another; View · Transcript · Documents | #15, #16, #18 | Done (live) |
| System page | One long page | Six tabs; always opens on This machine; every page opens at the top | #32, #51, 29 Oct | Done & tested |
| One page per recording | Separate pages | Tabs: Transcript · Compare · Clean up · Summary; one Transcribe button | #52 | Done & tested |
| Phone and tablet layout | History table wider than the phone screen; clipped cards on tablets | Two-line rows, 44 px targets, tab bar that fits, "No speech" state; proper 768–1180 px tablet layout | #52f, 28 Oct, 2 Nov fixes | Done (live) |
| History ⋯ menu on the phone | Retry buttons drew over the menu | Menu sits above every row | phone menu fix, 1 Nov | Done & tested |

## 9. Cloud transcription (P6)

| Area | Before | After (now) | Requirement / decision ref | Status |
|---|---|---|---|---|
| Cloud module (Groq + OpenAI) | Local only | Separate module for Groq and OpenAI; keys never logged; module built, in QA and review | P6, #67 1A/3A/9A | In progress |
| Cloud worker type + job routing | — | Cloud worker type; only "default for new transcriptions"; never used by Live, dictation, Home Assistant, MCP or /v1; clear failure with Run on This Mac | P6, #67 2A/4A–7A | In progress |
| Cloud screens | — | Mockups being made (workers, New transcription, "Audio leaves this machine" notice, cost); nothing approved yet | P6, #67 (67a–e) | In progress |

## 10. Security & setup

| Area | Before | After (now) | Requirement / decision ref | Status |
|---|---|---|---|---|
| Host stays clean | — | Everything in Docker except the small Mac GPU worker | request 3 | Done & tested |
| Localhost only | — | Binds to 127.0.0.1 by default; LAN only when you choose (the 23 Oct LAN incident is fixed) | owner 21 Oct, 23 Oct | Done (live) |
| Access password | — | Optional password for LAN use; `make reset-password` if you lose it | P7 | Done (live) |
| HTTPS for phones | Mic blocked over plain LAN HTTP | Optional self-signed HTTPS (`make tls`) | README | Done (live) |
| Worker token | — | Token required on the worker and its dashboard | #50 S0, #53 | Done (live) |
| `make up` setup choice | — | App + local worker, or app only | #27 | Done (live) |
| API for other tools | — | OpenAI/Groq-compatible `/v1` (used by Hermes) and MCP for Claude and LM Studio | P1 | Done & tested |
| Node security patch | Unpatched Node image | Pinned to the patched 22.23.4 | owner 21 Oct | Done (live) |
| Public repo | — | Sanitized copy only; scanned before every push; tests use fakes, never your keys | owner 21 + 27 Oct | Done (live) |

## Not yet / planned

| Item | Before | After (planned) | Ref | Status |
|---|---|---|---|---|
| Dictation history, re-transcribe | — | Every dictation kept, even if a later step fails | P8.1 | Planned |
| Tone per app, edit by voice, assistant key, streaming | — | Formal for email, casual for chat; "make it formal" rewrites the selection; spoken commands; text appears while you speak | P8.1 | Planned |
| Live screen updates | Some pages needed a refresh (e.g. a new voice) | The console updates everywhere without a refresh | owner 1 Nov | Planned |
| Speakers | — | Count and name speakers, remember voices, echo removal, "this is me" | P4 | Planned |
| Notes & Collaboration | — | Notes workspace, AI Summary tab, ask your note, follow-up email draft, Share link, consent notice | P9 | Planned |
| Meet and Teams | — | Import meetings with real names; calendars; "Record this call?"; action items with owners | P5 | Planned |
| Small items | — | Revocable API keys per client, "thinking" level per task, keys checked as you type | OpenWhispr sweep | Planned |
| Laptop Restart/Stop button | Shows "Set up" when the worker already runs | Restart / Stop, plus a warning when the app is open on the network | small follow-up | Planned |
| Repeatable Home Assistant test script | Tested by hand | One script that checks speed, Arabic and English, and refusals | L11 (parked) | Planned |
| Desktop app | Console in a browser tab | Native window on the Mac and Linux | P12 (parked) | Planned |

## Dropped by decision

| Item | Before | Decision | Ref | Status |
|---|---|---|---|---|
| LFM3-Audio voices (Arabic and English) | Speak AR on LFM3; optional Speak EN on LFM3 | Removed as not good enough; Supertonic 3 for Arabic, Paradee stays for English | owner 31 Oct–1 Nov, Supertonic S5 | Dropped |
| LFM3-Audio for speech-to-text and as a voice assistant | Planned engine | Parked: Arabic recognition failed, and it invented tool calls | L1c, 30 Oct | Dropped |
| P11 stage 6 comparison report | Planned | Dropped by you; P11 closed | 1 Nov | Dropped |
| Language check before Parakeet in Home Assistant | Turbo checked first (0.92 s) | English listener runs Parakeet directly | owner 1 Nov | Dropped |
| CPU-only worker | Considered | Not planned | #28 | Dropped |
| OmniVoice / Chatterbox Arabic voices | Shortlisted | OmniVoice parked (too costly); Chatterbox lost the blind test | ARABIC-TTS-EVAL | Dropped |
| Qwen2.5 built-in models | Legacy rows | Removed from the list | #47h | Dropped |
| Status-line summary in place of the dashboard cards on the phone | Proposed | Rejected; the cards stay | #52f-f2 | Dropped |
| "Run it on the CPU" switch for Parakeet | Proposed | Read-only line instead | P11 Q3 A | Dropped |
