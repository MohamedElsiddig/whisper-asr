# Whisper ASR: owner's requests checklist

Sources: the owner's requests in the build session of 21 Oct 2026, in order, and the design decisions in `design/whisper-ui/decisions.md`. Where a later request changed an earlier one, the later one wins: the default language moved from Arabic to Auto, and document generation moved from "Claude API" to any provider.
✅ done (live and verified) · 🟡 partly (built, verification or your keys still pending) · ⬜ not yet (phase in brackets)

## The plan: phases (P1, P2 …)

| Phase | Name | What it delivers | Status |
|---|---|---|---|
| P1 | Mac console | Transcription on the Mac GPU with your LM Studio model, web console, history, exports, retention, OpenAI/Groq-compatible API, MCP for Claude and LM Studio, document generation setup | ✅ Done (QA passed, you tested it 21 Oct) |
| P1.5 | Workers and model detection | Choose which machine transcribes, use the laptop's existing Whisper as-is, model-missing banner with download, Auto detect-first, key-based model lists | ✅ Done (QA passed 21 Oct) |
| P1.6 | Calls and polish | Record mic + call audio with You / Others labels, documents panel, actions on top, Upload another, visible buttons, regrouped toolbar, button contrast, watchdog, filler filter, git repo | ✅ Done (final QA passed 22 Oct); your test next |
| P3.4 | Safe recording (bug) + call filler fix | Recording keeps going when you switch pages; a recording bar on every page; partial audio is saved, never discarded; crash recovery; confirm before closing the tab; remove fake "Thank you" lines on calls | ✅ Done (QA passed 22 Oct) |
| P3.5 | Live transcription | Optional live transcript while recording (on/off switch); text appears a few seconds behind the speakers, labelled You/Others on calls, Mark moments; the full-quality pass replaces it on Stop | ✅ Done (QA passed 22 Oct; a live-language accuracy fix ships with the next deploy) |
| P3.7 | More accurate local model | Download Whisper large-v3 (full, 3.1 GB) into LM Studio; choose Turbo or Large-v3 per worker and per job; Live always uses Turbo; A/B test on your recordings to pick the default | ✅ Done (QA passed 22 Oct): Large-v3 default for final transcripts, Turbo for live; This machine card; mic picker and quiet-mic warning; no speech on your mic |
| P3.8 | Vocabulary, quiet speech, search, import | A saved list of names and terms used on every job and live session (learns from your fixes); quiet or whispered speech boosted before transcribing; search across all transcripts; transcribe from a YouTube or audio link; optional Clean up transcript (local LM Studio model fixes names, terms and punctuation; original kept, switch Original / Cleaned) | ✅ Done (24 Oct) — S1 vocabulary, S2 quiet speech, S3 search, S4 link import, S5 clean up + text model, S6 line editing/learning, S7 meaning search; built and verified, your test next |
| P4 | Speakers | Speaker diarization: count speakers and label Speaker 1/2/3, rename them, combine with You/Others on calls; voice fingerprints remember people across meetings | ⬜ Planned (after P8) |
| P5 | Meet and Teams | Import recorded or transcribed Google Meet and Microsoft Teams meetings with real participant names, attendance, title and calendar; keep local Whisper for the text and use the official transcript for who-spoke-when; first a calendar link (ICS, no admin setup) for meeting title and attendees; offer "Record this call?" when a call starts. **Calendar integrations (from the OpenWhispr screenshot): Google Calendar, Microsoft 365/Outlook and Apple Calendar** fill in the meeting title and attendees automatically (sync the primary calendar only, no bot joins — the call is captured locally). Docker reality: Google/Microsoft OAuth and ICS run in the app container (loopback redirect / the Caddy URL); Apple Calendar and system-audio/call detection need the future native macOS helper (EventKit / ScreenCaptureKit / Accessibility), and on Linux the calendar path is ICS + the native app | ⬜ Planned (after P4) |
| P6 | Cloud transcription | Optional cloud transcription engines as workers: **Groq and OpenAI** (others later if wanted), chosen per job or as default, with keys in the UI; local stays the default | ⬜ Planned (after P5) |
| P7 | Laptop and merge | Use the RTX 4070 laptop's existing Docker Whisper as a worker, run the app itself on Linux, and fold that project into this one (one frontend, one model cache) | ✅ **Done (you tested 23 Oct):** app on the laptop at :8010 and on the LAN, worker built and started from this repo, dual-model (Turbo/Large-v3) with the same Models/Live/Model/Compare UI as the Mac, real VRAM, host-aware screens, optional access password, and the model-switch health fix |
| P8 | Dictation anywhere | Our own small app: a hotkey in any app, speak, text typed at your cursor using your local Whisper; a second hotkey translates into a language you choose (English via Whisper, others via the text model); uses your saved vocabulary; optional Clean up with your LM Studio model; on/off from This machine. **Linux (laptop):** `dictate/linux/whisper-dictate` — GTK mic bubble + pill, hold-to-talk and auto-stop, tray and settings, one-click install (installs the system packages it is missing) with two shortcuts. **Mac (Swift menu bar):** still to come | 🟡 Partly (26 Oct) — Linux app, one-click setup, translate target, clear history, the **#45** mic-bubble/pill pass and the helper-after-reboot fix are built and verified headless; the KDE portal paste spike (**S0**) is built and waits for your run; the Mac Swift half is not built, and your real shortcut/mic/hold/paste test is still owed |
| P3 | Real documents | Your own provider key generates both documents for real | ✅ Done (you tested it with OpenCode Go, 21 Oct) |

Order (owner, 23 Oct): P3.8 Vocabulary, quiet speech, search, import, Clean up (S1–S7, **S7 semantic search stays**) → **P8 Dictation** → P4 Speakers → P5 Meet and Teams → P6 Groq + OpenAI. P7 is done; next phase starts when you say continue.

**P7 progress (23 Oct):** the app runs on the laptop at `http://127.0.0.1:8010` (and on the LAN since `APP_BIND=0.0.0.0`), with the CUDA worker built and started **from `worker/cuda/`**, not the homelab repo. The app registers it as the default automatically; a 20-second Arabic clip transcribed in 1.2 s. The worker now holds **one model at a time** and unloads it when idle; **Turbo and Large-v3 are both installed** (3.1 GB downloaded), final jobs ask for Large-v3 and Live asks for Turbo, and the console shows real **GPU VRAM** (2.2 / 8.6 GB with Turbo loaded). Every screen now reads the host it runs on ("this machine" here, "this Mac" on the Mac). The same **Models card, Live/per-job model pickers and Compare models** now work on the Linux console, and Settings has an optional **access password** (HTTP Basic; open on the LAN when unset). The worker also keeps answering `/health` while it switches models (the "no worker" flicker is fixed). You tested it on 23 Oct (dual-model Compare and keeping the transcript you wanted), so P7 is done. Full evidence: `docs/HANDOFF.md` → "P7 built".

## Original request: 21 Oct 2026

| # | Owner asked for | Status | Where we are |
|---|---|---|---|
| 1 | An app using the local Whisper model I downloaded (the record-transcripting one) | ✅ | Uses the large-v3-turbo model from LM Studio on the Mac GPU, at about 35–45× realtime. A 26-minute meeting takes about 40 seconds. |
| 2 | Architect it, then show design mockups (design-review) before building | ✅ | The architecture is written. Every screen change was shown current vs new, and you said yes or no to each one before anything was built. |
| 3 | Build and develop everything in Docker; keep the OS as clean as possible | ✅ | The app, building and testing all run in Docker. The only piece outside is the small GPU worker, which reuses your existing Python setup. QA confirmed nothing new was installed on the Mac. |
| 4 | HD images | ✅ | Every review image is rendered at double resolution for your 2560×1440 screen. |

## Added during the build

| Item | Status |
|---|---|
| Localhost only | ✅ |
| Audio retention, configurable from the UI, default 1 week | ✅ |
| Retention for transcripts and documents too, each with a "Never" option and a confirm before deleting | ✅ |
| No GPU or memory used when nothing is being transcribed (model unloads when idle) | ✅ |
| Max upload 5 GB, so whole meetings and video recordings work | ✅ |
| Generate the requirements document and English translation from a transcript | ✅ |
| Document provider can be Claude, OpenAI, OpenCode Zen, OpenCode Go or custom, with keys added in the UI | ✅ |
| Searchable model picker that lists the models my key can use, automatically | ✅ |
| Document A detects whether a meeting is about software or is a general meeting, and lists the points | ✅ |
| Transcripts in any language, documents always in English | ✅ |
| Generic dialect wording, machine name per document, long translations in parts, prompt editable from the UI | ✅ |
| MCP server so Claude and LM Studio can call it | ✅ |
| Use Claude Desktop through MCP to write the documents with no API key | ✅ |
| Groq-compatible, so Hermes Agent can use it for speech-to-text | ✅ |
| Timestamps / Full text switch on the transcript | ✅ |
| More noticeable switches and tabs everywhere | ✅ |
| Default language Auto | ✅ |
| Auto detects the language first, so English names don't make Whisper translate the opening | ✅ |
| Pick which machine (host) the model runs on | ✅ |
| Detect a missing model and suggest a download for the machine | ✅ |
| Record both my mic and the other people in a call (e.g. a Slack huddle) | ✅ |
| Show who spoke: You vs Others, using two channels | ✅ |
| Clearer documents panel: one card per document, Open and PDF | ✅ |
| Transcript actions at the top and always reachable | ✅ |
| "New" becomes "Upload another" | ✅ |
| Buttons clearly visible everywhere, including Test, Edit and Save | ✅ |
| Clearer header and toolbar (View · Transcript · Documents) | ✅ |
| Restart the worker automatically if a job stalls (watchdog) | ✅ |
| Remove Whisper's fake filler lines | ✅ |
| Put the project in a git repository | ✅ |
| Patch Node.js for the 21 Oct security release (this project) | ✅ |
| Don't use my provider credit in tests | ✅ |
| Button outlines at accessibility contrast (3:1) | ✅ |
| Separate file name for the timestamped .txt download | ✅ |
| A muted call track shows a flat meter | ✅ |
| The System page doesn't call OpenCode with my key until I open a model picker | ✅ |
| Use the same app on my RTX 4070 laptop | ✅ P7 done (you tested 23 Oct) — app on :8010/LAN, worker from `worker/cuda`, Turbo + Large-v3, Live/final/Compare parity, VRAM, password, model-switch fix |
| Recording must not stop or be lost when I switch to another page (bug found 22 Oct) | ✅ |
| Remove fake "Thank you." lines on my side of call recordings | ✅ |
| Show the hidden (filtered) lines in the app when I want to see them | ⬜ Later (needs a small design) |
| See the transcript live while recording, with an option to switch live transcription on or off | ✅ |
| Mark important moments during a meeting (Mark button or M key) and see them in the transcript and documents | ✅ |
| Option to transcribe with Groq or OpenAI instead of the Mac | ⬜ P6 |
| Warn me when my mic is too quiet, and let me pick the microphone (quiet-mic issue, 22 Oct call) | ✅ |
| Detect this machine and set it up as a worker from the app (host helper) | ✅ |
| Use the more accurate Whisper large-v3 model (download it, choose per job; Live stays on Turbo) | ✅ |
| Detect how many people spoke and tell them apart (speaker diarization) | ⬜ P4 |
| Connect Google Meet: import recorded meetings with participant names and attendance (calendar events fill the title and attendees) | ⬜ P5 |
| Connect Microsoft Teams: import recorded meetings with participant names and attendance (Outlook/Microsoft 365 calendar events fill the title and attendees) | ⬜ P5 |
| Name the real speakers on transcripts using the meeting's own transcript, while keeping local Whisper quality | ⬜ P5 |
| Documents list the actual attendees, meeting title and date, with action items owned by named people | ⬜ P5 |
| A handoff note so another session can continue | ✅ |
| Personal vocabulary: names and terms remembered for every job, learning from my corrections (from Wispr Flow) | ✅ P3.8 — saved list sent to final jobs + Live, **Dictionary** tab (System → Dictionary since #51), budget, import/export, learning from edits (suggestions, never auto-added) |
| Boost quiet or whispered speech before transcribing (from Wispr Flow) | ✅ P3.8 — auto/off/always, per-lane gain, Live lock, job chip, recorder hint |
| Dictate into any app with a hotkey, using the local model (our own Whisper Dictate app) | 🟡 P8 — Linux app built (`dictate/linux/whisper-dictate`: mic bubble + pill, hold-to-talk, auto-stop, tray, settings, one-click install; plus the #45 bubble/pill pass, the helper's Start-after-a-reboot fix and clear history); Mac menu-bar app still to come |
| Same dictation on the Linux laptop (Wayland): keyboard shortcut, auto-type at the cursor | 🟡 P8 (laptop) — app, one-click install, shortcuts (`Meta+Ctrl+D` / `Meta+Alt+T`) and hold-to-talk/auto-stop built; **auto-type on KDE Wayland is the remaining piece**: `wtype` is blocked by KWin, so the app pastes the clipboard. The KDE **Remote Desktop portal** (no install) is the planned fix and the **S0 spike is built** — you run `dictate/linux/whisper-dictate --portal-test`, then `--restore`; the portal paste itself (**S1–S4**) is not built and waits on that answer, with `ydotool` as the fallback. Real shortcut/mic and the hold/release on the real session still owed |
| One dictation key with automatic language detection; a second key translates into a language I choose (English via Whisper; others via my local LM Studio model) | ✅ P8 — built in the Linux app: 26 target languages in all (English via Whisper's translate task, the rest via the text model — LM Studio, Ollama, the built-in model or a cloud provider; `TRANSLATE_TARGET` in Settings); Mac half still to come |
| Polish (Clean up) for dictation; snippets later if wanted | ⬜ P8 |
| Search across all my transcripts, by words or meaning (from OpenWhispr) | ✅ P3.8 — Search page (words + opt-in meaning), filters, jump to time |
| Transcribe from a YouTube or audio link (from OpenWhispr) | ✅ P3.8 — paste → preview → fetching progress → queue; caps, cancel, SSRF-guarded |
| Auto-correct: Clean up transcript with my local model and vocabulary, keeping the original | ✅ P3.8 — Original/Cleaned, Show changes, exports/docs follow, 4 text-model sources |
| Choose the model for Clean up and translation: LM Studio, Ollama, a built-in model the app downloads and runs itself, or a cloud provider | ✅ P3.8 — Text model card (LM Studio/Ollama/Built-in/Cloud), test, per-source base URLs; the built-in also runs **in the CUDA worker** now (#44 stage 4: the 3B model downloaded and verified there, Arabic clean-up and Arabic→English translation checked) |
| Laptop: Restart/Stop instead of "Set up" when the GPU worker is already running; warn when the app is open on the network | ⬜ Small follow-up |
| Remember people's voices across meetings; a speaker rename sticks (from OpenWhispr) | ⬜ P4 |
| Calendar link + calendars for meeting title and attendees, no admin setup (from OpenWhispr): **ICS first**, then **Google Calendar** and **Microsoft 365/Outlook** (OAuth in the app container, primary calendar only) and **Apple Calendar** via the future native macOS helper; no bot joins, the call is captured locally | ⬜ P5 |
| Offer "Record this call?" when a Teams, Meet or Slack call starts (from OpenWhispr) | ⬜ P5 |
| OpenCode Go works from this app (it needs a session header and its own app name) | ✅ |

**Score:** 57 done · 2 partly · 12 not yet (71 items)
