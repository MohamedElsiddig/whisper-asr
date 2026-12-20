# P12 plan — a native Mac console (SwiftUI) inside Whisper Dictate + Microsoft / Google sign-in

> **Purpose:** Plan for the native macOS console and Microsoft/Google calendar sign-in. · **Audience:** developers · **Status:** historical (design record)

Kept as design history; current behaviour is documented in [API-CONTRACT.md](../API-CONTRACT.md) and [OPERATIONS.md](../OPERATIONS.md).

> Architect, **re-planned 20 Nov 2026** for the owner's new direction (`design/whisper-ui/decisions.md`, the last line
> of "P12 web-view screens (p12w)"): **the Mac console is built fully native (SwiftUI) inside Whisper Dictate, Tauri
> after.** This overrides Q16 = 2b (19 Nov). The web view in the window (live since 2f80f88 + 0d0a963) stays only until
> the native console replaces it; the old native History is restored from **120cf38**; the approved **p12d** designs
> apply; the **p12w** approvals stay valid for the web console in a browser. Owner test A is on hold.
> Answers that still hold: Q2 tokens on the device first, server-held as a per-account choice · Q3 browser sign-in +
> PKCE · Q4 sign-in only from the desktop app · Q5 console password asked once, kept in Keychain / Secret Service ·
> Q7 client ids in each machine's `.env` · Q8 recordings only on request · Q9/Q14 Workspace + personal Google · Q10/Q15
> the Mac and the laptop, Microsoft personal = calendar only · Q11 inside Whisper Dictate · **Q12 web first, the Mac
> catches up in batches · Q13 rare admin screens native last, browser until then** (both live again) · Q17 auto-start
> = the app container only · Q18 offline copies (History + last 50, no audio) · **Q19 Linux = L1 sign-in only** (not
> changed on 20 Nov; a Linux console comes with Tauri, question 6).
> Costing basis: the 18 Nov native plan (git `86baf9c:docs/plans/P12-DESKTOP-PLAN.md`) and `docs/plans/P12-TAURI-VS-NATIVE.md` §4.1
> (≈ 187 remaining, of which the Linux console ≈ 77). Placeholders only: `192.168.1.50`, `gpu-laptop`, `app.local`,
> `/Users/you`, `owner@example.com`.

## 1. Summary

Whisper Dictate's console window goes back to native SwiftUI screens (the approved p12d look), screen by screen,
reusing the History, change feed and sidebar code reviewed and merged at 120cf38 and kept in git. The window keeps
today's connect gate (password once, pin stop, version check) and the S8 local-server auto-start. The web view
stays the window's default until native **History + transcript + saved copies** are in (the MVP). After that, the
native console is the default and screens not built yet show the approved "Open in the web console ↗" link. Then
Meetings/Calendars with device sign-in and Teams/Meet import, Transcribe, MVP 2 (Notes, Dictation, People, System
basics) and last the job tabs and admin System screens. Linux gets L1 (sign-in + sync page) only.

## 2. Inventory: web console screens → native order

The web console (`web/src/pages`, `lib/router.ts`, `lib/systemSections.ts`) has these screens. Group ids (G0…G8b)
are the 18 Nov plan's, also used in `docs/API-CONTRACT.md` → P12 → "What each native screen reads".

| Order | Group | Web screen / feature | Web source (≈ lines) | Native design | Until native |
|---|---|---|---|---|---|
| **MVP** | G0 | Window, sidebar (Transcribe · History · Notes · Dictation · People · System), status capsule, server footer, connect states, change feed (SSE), menu-bar deep links | `Shell`, `api/*`, `router.ts` | p12d-01, p12d-02, p12w-5 (Starting the server…) | — |
| **MVP** | G1 | History: list, search (words; meaning mode), filters (lang/range/model/source/status), CSV, open / .txt / retry / delete, Clear all | `History.tsx` 950, `HistoryBlock`, `JobCard`, `search.ts` | p12d-03 | Meaning search, Clear all → ↗ |
| **MVP** | G2a | Transcript (job page, Transcript tab): header, meta line, Timestamps / Full text, bubbles, player (marks, speed, seek), Copy ▾, Download ▾ (.txt/.srt/.vtt/.json) | `Job.tsx`, `Transcript`, `Player`, `ExportBar` | p12d-04 | Other tabs, line edit, hidden lines, export dialog, email, Add to notes → ↗ |
| **MVP** | — | Saved copies when the server is down (History + last 50 transcripts, read-only, no audio) | today: `SavedModeTracker` + `web/src/lib/offlineCache.ts` | p12d-02c banner + p12w-3 wording | — |
| MVP 1 | G3 | Meeting box on the job page (event, attendees, names strip, Change event / Unlink), Action items tab, transcript-file import | `Meeting.tsx`, `MeetingNames`, `ActionItems`, `EventLink` | p12d-05 | ↗ |
| MVP 1 | G3 + S10 | System → Calendars: ICS / Apple rows, Microsoft / Google rows (where-held chip), Sign in (device / server), states | `Calendars.tsx` | p12d-06, p12d-06s | Browser rows (read-only device rows + note), live today |
| MVP 1 | S12 | From Teams / From Meet on the Meeting box (Attendance · Import transcript · Import recording…) | `Meeting.tsx` row (UI only today) | p12d-05 | — |
| MVP 1 | G4 | Transcribe: upload (file / drag-drop), From a link, options (language, model, worker, names and terms, mic, source, live), Record split button (Mic / Mic + call audio, native `Recorder` / `CallRecorder`), Mark, live words, progress, KPI strip, Request log | `Transcribe`, `NewTranscription`, `Recorder`, `RecordingBar`, `Live*`, `LinkDialog`, `Kpis`, `RequestLog` | p12d-08, p12d-08s | ↗ (and Whisper Dictate's own menu-bar recording, live) |
| MVP 2 | G5 | Notes: list + folders, note page, editor, parts, chat, summary, Send, templates, drafted notes | `Notes.tsx` 613, `Note*`, `SendDialog` | **new** | ↗ |
| MVP 2 | G7 | Dictation page (filters, entries) + People (voices, This is me) | `Dictation.tsx` 488, `Dictation*`, `People.tsx` 381 | **new** | ↗ |
| MVP 2 | G8a | System basics: This machine, Retention, Transcription defaults, Notes tile, Access password, Connectors | `ThisMachine`, `StorageCards`, `ConnectorsCard` | **new** | ↗ |
| Full | G6 | Job tabs: Speakers, Compare, Clean up, Summary / documents; transcript line edit, hidden lines, export dialog, email dialog, Add to notes | `Compare`, `CleanupPage` 687, `Speakers`, `LineEdit`, `HiddenLines`, `ExportDialog`, `EmailDialog` | **new** | ↗ |
| Full | G8b | Admin System: Dictation, Assistant, Workers (+ cloud worker), Models (+ add, Turbo-AR), Voices, GPU sharing, Dictionary, Text model, Tone per app, Cloud AI, Prompts, API keys, Network access, Home Assistant / Wyoming, LM Studio proxy | `System.tsx` + ~14k lines of cards | **new** | ↗ (Q13) |
| never | — | API docs page | `ApiDocs.tsx` | p12d-01: Help menu → browser | browser |

↗ = the p12d-01 placeholder *"<Section> opens in the web console"* + **Open in the web console ↗**, which opens
`<appURL>/#/<route>` in the default browser (120cf38's `WebFallback`; the job tabs open `#/job/<id>?tab=<tab>`).

**MVP slice (recommended): G0 + G1 + G2a + saved copies.** That is the owner's daily use (find a recording, read
it, play it, copy/download it), works with the server down, and is ≈ 60 % already written (120cf38). It lets the
window switch to native (cutover, §4) without losing anything the web view gives today except screens that become
one click to the browser. Calendars sign-in and Teams/Meet (the owner's test target) follow as MVP 1.

## 3. What happens to the built work

### 3.1 Restore from 120cf38 (reviewed + tested, deleted on 19 Nov)

Restore with `git show 120cf38:<path>`, then merge into today's files where they changed since (S7/S8 edits).

| Path at 120cf38 | Restore how |
|---|---|
| `dictate/mac/Sources/DictateConsole/ConsoleSections.swift` (sidebar enum + web routes, `HistoryFilters` → `JobsQuery`, `HistoryCSV`, `ConsoleTone`, `HistoryFiles`) | As is |
| `dictate/mac/Sources/DictateCore/ConsoleRows.swift` (row titles, durations, date labels) | As is |
| `dictate/mac/Sources/DictateCore/SSEStream.swift` (SSE parser + pinned stream with retry) | As is |
| `dictate/mac/Sources/DictateCore/ConsoleAPI.swift`: `ConsoleSettings`, `ConsoleJob`, `JobPage`, `JobsQuery`, `jobs`/`retry`/`delete`/`exportText`, `ConsoleEvent` | Merge into today's file (keeps `url`/`send`/`health`) |
| `ConsoleModel.swift` History, filters and feed parts | Merge into today's model (keeps connect, password, pin, version, the S8 `starting`/`notSetUp`/`cannotStart`/`startFailed`/`noAnswer` states) |
| `WhisperDictate/ConsoleWindow.swift`: `ConsoleSidebar`, `ConsoleDetail`, `HistoryList`, `Banner`, `WebFallback`, `consoleWords`, `toneColor` | Merge into today's file (keeps `ConsoleRoot` notices, `CertificateStop`, `ConsolePasswordSheet`, the controller with `startServerAtLaunch`) |
| `WhisperDictate/RenderP12d.swift` | Restore + add the p12w-5 Starting renders |
| `dictate/testdata/console/history.json`, `Tests/DictateConsoleTests/ConsoleSectionsTests.swift`, History/feed cases of `ConsoleModelTests.swift` + `Tests/DictateCoreTests/ConsoleAPITests.swift`, `FakeApp` `exportText` | Restore; run against the merged code |

Nothing from 120cf38 is rewritten; the merge with S7/S8 is the work (≈ 3 days incl. tests).

### 3.2 Today's work (19 Nov)

| Item | Fate |
|---|---|
| **S8 `DictateCore/LocalServer.swift`** + tests, auto-start at launch / Open Console… / Try Again, p12w-5 states | **Kept** as is |
| **Connect gate**: `ConsoleModel.connect`, Basic password (Keychain `<origin>/#console`, asked once), **`TrustStore` pinning** (`TLS.swift`, `HTTP.swift`), plain-http block, `app.api` version check, `CertificateWindow` | **Kept**; native calls (`ConsoleAPI`, `SSEStream`) already use the same session, pin and password |
| `ConsoleWebView.swift`, `DictateConsole/ConsoleWeb.swift`, `SavedModeTracker.swift` + their tests, `ConsoleModel.web*` / `markSavedCopy` / `hasSavedCopy`, `-framework WebKit` in `build.sh` | **Kept as the default window until cutover (N3), then deleted** |
| Bridge (`whisper` message handler, `window.whisperDesktop`, `web/src/lib/desktop.ts`), ops answer `not_ready` | **Left dormant** until cutover, **then deleted** with the web view. Never filled in: sign-in, sync and import are called from native screens (N5, N6). Tauri can take it back from git (2f80f88) if it needs it |
| Offline (Q18) | **Native cache** (§5.3) replaces WebKit's saved copies at cutover; `web/src/lib/offlineCache.ts` and the store fallback are deleted with it (question 3, 4) |
| Web p12w-1 Calendars rows + browser note ("Open Console… → System → Calendars"), p12w-2 From Teams / From Meet row + browser note | **Kept** (true in a browser; the note's path stays right when Calendars is native). Device-only branches (sign-in buttons via the bridge) go at cutover |
| Web p12w-3 offline banner + saved copies, p12w-4 "Calls are recorded by Whisper Dictate" | **Deleted at cutover**: both only ever show inside the desktop window (`inDesktopWindow()`), never in a browser (question 4) |
| S3 server (`held`/`device`, `oauth/*`, `PUT …/events`, server sync, fakes, `app.api`) | **Kept**, unchanged |
| S0 contract, S1/S5 spikes | Kept; contract updated in N0 |

## 4. When the web view goes (cutover)

1. **N1–N2 (building):** *Open Console…* still shows the web view. The native window is reached only with a hidden
   switch, `defaults write <Whisper Dictate bundle id> ConsoleNative -bool YES` (read once in `ConsoleWindowController.show`).
   shortcut: a defaults flag, no UI, removed at cutover. So every stage merges, installs and is live per the
   commit/redeploy rules while the owner keeps the full web console.
2. **N3 (cutover, end of MVP):** native History + transcript + saved copies pass QA → the native window becomes
   the only one, the switch and all web-view code are deleted (§3.2), Whisper Dictate **0.3.0**. Sections not native
   yet show ↗ (browser). *Open Whisper ASR* (browser) stays in the menu.
3. What the owner loses at cutover until later stages: mic recording and Calendars inside the window (one click to
   the browser instead, and Whisper Dictate's own menu-bar recording is unchanged). Owner test A′ checks this is fine.

Rejected: keeping the web view as a pane for non-native sections (needs a web "embedded" mode to hide the web
shell's own sidebar, keeps WebKit + the bridge as a second trust boundary forever, and differs from the approved
p12d-01 — question 2); building native on a long-lived branch until the MVP (breaks commit + redeploy per stage).

## 5. Design

### 5.1 Window

`ConsoleWindowController.show()` → `ConsoleModel.connect()` (unchanged gate and auto-start) → `.connected` /
`.serverNewer` shows `NavigationSplitView` (`ConsoleSidebar` + `ConsoleDetail`, 120cf38). One `SSEStream` per
window on `GET /api/events` drives reloads by event (`job`, `job_deleted`, `change` topics such as `meetings`,
`calendars`); the status
capsule reads *Not updating* while it reconnects (p12d states). `@Observable` + `@Bindable`, no `@State`; CLT
`swiftc` only. Menu-bar deep link: *Open recording* from a notification → `#job` route in the window.

### 5.2 Transcript (G2a)

`ConsoleAPI.job(id)` (`GET /api/jobs/{id}`, `JobDetail` + segments + meeting per the contract table), exports via
`GET /api/jobs/{id}/export.<fmt>` saved to `~/Downloads` (120cf38's `HistoryFiles` unique-name rule) and revealed.
**Player (gap P12-G2):** `GET /api/jobs/{id}/audio` needs Basic + the pin, which `AVPlayer` does not use. N2 starts
with a half-day spike; the simplest that works wins: (a) download the audio to a temp file over the pinned session,
then `AVPlayer(url: file)` (shortcut: whole file before play, upgrade to a resource loader if long meetings feel slow);
(b) `AVAssetResourceLoaderDelegate` on a custom scheme forwarding Range requests through `HTTP.swift`. The temp file
is deleted when the job page closes.

### 5.3 Saved copies (Q18, native)

| Item | Choice |
|---|---|
| Where | New `DictateConsole/ConsoleCache.swift`: raw JSON answers in `~/Library/Application Support/Whisper Dictate/console-cache/<sha256(origin)>/` (`jobs.json`, `job-<id>.json`), written with the existing `AtomicFile`, files `0600` |
| What | The first page of `GET /api/jobs` and the details of the **50** most recently opened jobs (LRU by file date). No audio. |
| Read path | `ConsoleError.unreachable` (not 401/pin/HTTP status) on *Show Saved Copies* (today's button in the p12w-5 notices) → History + cached jobs read-only; others say *Not saved*; write actions disabled (p12w-3 rule) |
| UI | p12d-02c banner (*Can't reach app.local …* + Try Again) with the p12w-3 words *Offline — showing saved copies* |
| Purge | `job_deleted` event and a 404 remove the entry; older than `transcript_retention_days` dropped on each write; the folder goes on Forget server / server change (the 19 Nov HANDOFF requirement) |

### 5.4 Microsoft / Google sign-in (S10 → N5) and Teams / Meet import (S12 → N6)

Unchanged decisions; only the caller changes: the native Calendars page and the native Meeting box call
`SignIn` / `CalendarSync` / the import code directly (no bridge).

| | **On this device** (default) | **On the server** (choice) |
|---|---|---|
| Who signs in | Whisper Dictate: system browser + loopback (127.0.0.1, random port) + PKCE S256; 5 min timeout | Whisper Dictate relays `oauth/start` → browser → loopback → `oauth/finish` |
| Tokens | Keychain (service `local.whisper-asr.dictate.calendar`, account `provider:email`, `kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly`); Linux Secret Service, never a token file | Server DB, never returned |
| Sync | Menu-bar app (login item) every 15 min + on wake + *Sync now* → `PUT /api/calendars/{id}/events`; `invalid_grant` → `reauth`; back-off 15 → 30 → 60 min | Server `Calendars.run_forever` (built) |
| Import (on request) | App reads Graph / Meet, sends `POST /api/jobs/{id}/meeting/transcript-file`, the P12-G3 attendance route, `POST /api/jobs` (`source=meeting`) | P5 §7.6 routes (new in N6) |

Provider details as in the contract "P12": ids from `.env` via `GET /api/calendars/oauth/config`; Microsoft
`common`, `User.Read Calendars.Read offline_access`, Teams scopes by incremental consent (work accounts only);
Google Desktop client, `calendar.events.readonly` + Meet scopes on request; mappers held equal by
`dictate/testdata/calendar_graph.json` + `calendar_google.json`. Switching mode = Disconnect, then sign in again.

### 5.5 Linux L1 (Q19, unchanged)

One **Calendars** page in the GTK 4 window, right after Connection (p12w-6a), drawn as p12d-07: `signin.py`,
`calendar_sync.py`, `keyring_store.py`, `server_state.py` / `tls.py`. No console, no auto-start, no cache on Linux.

## 6. Files

| File | Change |
|---|---|
| `docs/API-CONTRACT.md` P12 | "What each native screen reads" current again; "The desktop window" marked retired at N3; P12-G2 decided in N2; P12-G3 route (N6) |
| `dictate/mac/Sources/DictateConsole/ConsoleSections.swift`, `DictateCore/ConsoleRows.swift`, `DictateCore/SSEStream.swift`, `WhisperDictate/RenderP12d.swift` | Restored from 120cf38 (N1) |
| `dictate/mac/Sources/DictateCore/ConsoleAPI.swift` | 120cf38 History calls merged (N1); `job(id)`, `audio`, export (N2); meeting / action items (N4); calendars (N5) |
| `dictate/mac/Sources/DictateConsole/ConsoleModel.swift` | 120cf38 History + feed merged (N1); `web*` + saved-copy flag removed (N3) |
| `dictate/mac/Sources/WhisperDictate/ConsoleWindow.swift` | Sidebar, detail, History merged (N1); hidden switch (N1, gone N3); job page (N2); saved-copies mode (N3) |
| `dictate/mac/Sources/WhisperDictate/ConsoleJob.swift` (new) | Job page + player (N2), Meeting box + Action items (N4), From Teams row (N6) |
| `dictate/mac/Sources/DictateConsole/ConsoleCache.swift` (new) | Saved copies (N3) |
| `dictate/mac/Sources/WhisperDictate/ConsoleWebView.swift`, `DictateConsole/ConsoleWeb.swift`, `DictateConsole/SavedModeTracker.swift` + tests | Deleted (N3) |
| `dictate/mac/build.sh` | `-framework WebKit` dropped, `VERSION="0.3.0"` (N3) |
| `dictate/mac/Sources/DictateCore/SignIn.swift`, `CalendarSync.swift` (new); `WhisperDictate/ConsoleCalendars.swift` (new); `AppDelegate.swift` | Sign-in, sync, Calendars page; sync at launch + wake (N5) |
| `dictate/mac/Sources/WhisperDictate/ConsoleTranscribe.swift` (new) | Transcribe page on the existing `Recorder` / `CallRecorder` (N7) |
| `dictate/mac/Tests/*`, `dictate/testdata/console/*.json` | Restored History tests (N1); vectors per new screen |
| `web/src/lib/desktop.ts`, `web/src/lib/offlineCache.ts` + tests; desktop branches in `api/store.ts`, `Shell.tsx`, `NewTranscription.tsx`, `lib/recorder.ts`, `ExportBar.tsx`, `History.tsx`, `Job.tsx`, `Meeting.tsx`, `Calendars.tsx` | Deleted at N3 (browser branches kept) |
| `app/src/whisper_app/meeting_import.py` (new), `meetings_api.py`, `calendars.py`; `app/tests/fake_graph.py`, `fake_google.py` (new) | P5 §7.6 server import + P12-G3 attendance route (N6) |
| `dictate/linux/gtk4/dictate_gtk4/signin.py`, `calendar_sync.py`, `ui/calendars_page.py` (new), `ui/window.py`, `tests/` | L1 |
| `README.md`, `docs/HANDOFF.md`, tracker `docs/whisper-asr-before-after.md` | Per stage |

## 7. Design work

| Screen | Status |
|---|---|
| Window + sidebar + ↗ placeholder (p12d-01), connect states (p12d-02), History (p12d-03), Transcript (p12d-04), Meeting + From Teams (p12d-05), Calendars + states (p12d-06/06s), Linux Calendars (p12d-07), Transcribe + states (p12d-08/08s) | **Approved 18 Nov** — build to them, no new board |
| Starting the server… + endings (p12w-5, native), Linux Calendars placement (p12w-6a) | **Approved 19 Nov** |
| Saved copies (native) | Drawn by p12d-02c + p12w-3 wording; **no new board** — ui-ux-designer checks the N3 build captures against both |
| MVP 2: Notes (list, note page, editor, chat, summary, Send, templates), Dictation page, People, System basics (This machine, Retention, Transcription defaults, Notes, Access password, Connectors) | **New mockups** — ui-ux-designer, design-review skill (CURRENT web vs NEW native, 2560×1440 + 1280×800 as p12d, 2×, light + dark), review board (N9) |
| Full: job tabs (Speakers, Compare, Clean up, Summary), line edit, hidden lines, export + email dialogs, admin System (G8b) | **New mockups**, review board (N11) |

## 8. Stages

Every build stage: implementer → **qa-engineer** → **code-reviewer** → fixes → commit → reinstall Whisper Dictate
(`make dictate-install`, same certificate) / `make redeploy-app` + `make verify-live` for server or web → tracker.
**tech-lead** runs the phase. Mac build: CLT `swiftc`, `@Observable` + `@Bindable`. Web + server tests in Docker.

| Stage | What | Agents | Design | Owner test | Agent-days |
|---|---|---|---|---|---|
| **N0** | Contract update (§6 row 1) | architect | — | — | 1 |
| **N1** | Restore G0 + G1 from 120cf38, merged on today's gate + auto-start; Starting renders; hidden switch (§4) | frontend-dev (SwiftUI) + backend-dev (API/feed merge) | p12d-01/02/03, p12w-5 | — | 3 |
| **N2** | P12-G2 spike, then G2a transcript page: header, lines, bubbles, player, Copy / Download; other tabs ↗ | frontend-dev + backend-dev | p12d-04 | — | 5 |
| **N3** | Saved copies (§5.3) + **cutover** (§4): native default, web view + bridge + desktop-only web code deleted, 0.3.0 | backend-dev (cache) + frontend-dev (web deletions) | p12d-02c, p12w-3 | **A′** (§9) | 4 |
| **N4** | G3 Meeting box, names strip, Action items tab, transcript-file import | frontend-dev + backend-dev | p12d-05 | — | 4 |
| **N5** | Calendars page + Mac sign-in (device + server mode) + device sync + push, reconcile, vectors (was S10) | backend-dev + frontend-dev | p12d-06/06s | — | 7 |
| **N6** | Teams / Meet import: server P5 §7.6 routes + P12-G3 + fakes; Mac device import; From Teams / Meet row (was S12) | backend-dev (server + Swift) + frontend-dev | p12d-05 | — | 7 |
| **N7** | G4 Transcribe: upload / link panels, options popover, Record split button on the native recorders, Mark, live words, progress | frontend-dev + backend-dev | p12d-08/08s | — | 6 |
| **N8** | Owner setup (Entra, Google project, ids in `.env`, `docs/plans/P5-OWNER-SETUP.md`) → QA with fakes → **owner test B** (real Microsoft + Google, both modes, one Teams + one Meet import) | qa-engineer → owner | — | **B** | 1 + owner |
| **L1** | Linux sign-in + sync page (§5.5), GTK 4 Docker tests → **LAPTOP-B tests (LAPTOP REQUIRED)** | backend-dev (Python GTK) → laptop | p12d-07, p12w-6a | **C** (laptop) | 5 |
| **N9** | Design gate MVP 2 (§7) | ui-ux-designer → owner board | **Yes** | Board | 4 |
| **N10** | Build MVP 2: G5 Notes, G7 Dictation + People, G8a System basics | frontend-dev + backend-dev | N9 | **D** | 17 |
| **N11** | Design gate full (§7) | ui-ux-designer → owner board | **Yes** | Board | 6 |
| **N12** | Build full: G6 job tabs + transcript editing/dialogs, G8b admin System | frontend-dev + backend-dev | N11 | **E** | 27 |
| **N13** | README, HANDOFF, contract "as built", tracker; Tauri stays "after" | tech-lead | — | — | 1 |

Order: N0 → N1 → N2 → N3 (MVP, cutover) → N4 → (N5 ∥ N7) → N6 → N8; L1 after N5 (shares the vectors), in
parallel with N6–N8; N9 can run during N5–N8; N10 → N11 → N12 → N13. Q12: web features keep shipping; each native
batch catches up at N10 / N12.

### Effort

| | Build | QA + review + fixes (~35 %) | Gates / contract / tests / docs | **Agent-days** |
|---|---|---|---|---|
| MVP (N0–N3) | 12 | 4 | 1 | **≈ 17** |
| MVP 1 — meetings + Transcribe (N4–N8) | 24 | 8 | 1 | **≈ 33** (cum. 50) |
| Linux L1 | 5 | 2 | — | **≈ 7** (cum. 57) |
| MVP 2 (N9–N10) | 17 | 6 | 4 | **≈ 27** (cum. 84) |
| Full (N11–N13) | 27 | 9 | 7 | **≈ 43** (cum. 127) |
| **Total** | 85 | 29 | 13 | **≈ 127 (± 30 %)** |

Calendar (3–4 agents, effective ≈ 2.5, owner waits excluded): MVP ≈ 1.5–2 weeks; MVP 1 ≈ 4–5 weeks; Mac full ≈ 10–11
weeks. Against the 18 Nov costing: its Mac + L1 remainder for the same screens was ≈ 110 (187 − 77 Linux console);
this plan adds ≈ 10 for re-merging 120cf38, native saved copies and the cutover deletions (with their QA) and ≈ 7
for re-sized stages (sign-in 7 vs 6, transcript editing moved into N12, N0 / N8). The 19 Nov web-view work that
goes at cutover (≈ 7 days of S7/S9/S11) is sunk and not in 127. A stop after MVP 2 + L1 ≈ 84 (question 5).
**Each future web feature** then costs ≈ 1.9 W (web W + Mac ≈ 0.9 W), arriving in batches (Q12).

## 9. Owner test A (on hold) → what still applies

`docs/plans/p12/p12-test-a-checklist.html`, 14 steps, written for the web-view window.

| Steps | Verdict |
|---|---|
| s1 (window shows the web console) · s5 (outside links → browser) · s7 (call audio disabled in the window) · s8 (Calendars sign-in buttons say *not available yet*) · s12–s14 (WebKit saved copies, web offline banner) | **Void** — they test the web view, which goes at N3 |
| s9 (browser Calendars: no sign-in buttons, a note to use Whisper Dictate) | **Still applies** — can run now on the live build, and stays true after cutover |
| s10–s11 (`docker stop whisper-asr-app-1` → *Open Console…* → *Starting the server…* → console) | **Still applies** (S8 is kept unchanged) — can run now; s10's "open 2–3 recordings so they get saved" part is void |
| s2 (play + seek), s3 (live updates), s4 (Download .txt → Downloads + Finder) | **Carry over** to the native window: re-run in **A′** after N3 |
| s6 (mic recording in the window) | **Moves** to the Transcribe stage N7 (native recorder); sign-in steps are owner test **B** (N8) |

**A′ (after N3, replaces A):** Open Console… shows the native window; History search / filter / CSV; open a recording,
play + seek, Copy, Download .txt; a new recording appears by itself; a non-native section's ↗ opens the browser;
auto-start (A s10–s11); stop the server + quit Kiri → Show Saved Copies → History + opened transcripts read-only →
Try Again goes back online. Recommended: retire test A now; optionally run s9–s11 on today's build.

## 10. Testing strategy

| Level | What |
|---|---|
| Mac (`make dictate-test`, CLT swiftc) | Restored S4 suites (filters → query, CSV, rows, SSE parser, feed reload, delete/retry) on the merged code; gate + auto-start tests unchanged; job page: detail decode vs `dictate/testdata/console/*.json`, export file naming, audio temp-file cleanup; `ConsoleCache`: write/read/LRU 50/purge on `job_deleted`, 404, retention, server change, only on `unreachable` (not 401/pin/500), file mode 0600; `SignIn` (one redirect, wrong state refused, timeout frees the port), `CalendarSync` (`TempKeychain`, back-off, `reauth`, reconcile, shared vectors); `--render-p12d` per screen |
| Server (`make test`, Docker) | N6 only: §7.6 routes + P12-G3 against `fake_graph.py` / `fake_google.py` / `fake_oauth.py`; tokens never in responses or logs; device rows refused by server import |
| Web (`make web-test`) | N3: browser branches of Calendars / Meeting unchanged; no reference left to `desktop.ts` / `offlineCache.ts`; tsc clean |
| Linux (`make dictate-linux-gtk4-test`, Docker) | Same vectors, Secret Service on a private bus, Calendars page render; LAPTOP-B on KDE |
| Visual | Native renders vs the approved p12d images (CURRENT vs NEW where a stage changes the look); review board for N9 / N11 |
| E2E | QA with the real recordings in `~/Downloads` through the native window (open, play, export, saved copies with the server stopped) before A′; real accounts only by the owner (B, C) |

## 11. Risks and trade-offs

| # | Risk | Mitigation |
|---|---|---|
| 1 | Three UIs again (web + Mac now, Tauri later); every feature ≈ 1.9 W; native lags the web | Q12 batches; ↗ for anything not native; Q13 admin last; stop point after MVP 2 (question 5) |
| 2 | `AVPlayer` cannot use the pin + Basic (P12-G2) | Half-day spike opens N2; download-to-temp fallback always works |
| 3 | 120cf38 code predates S7/S8 changes to `ConsoleModel`, `ConsoleAPI`, `FakeApp` | Merge, not copy; restored tests + the S8 tests both green before N1 merges |
| 4 | Cutover removes mic recording and Calendars from the window until N5/N7 | One click to the browser; menu-bar recording unchanged; owner confirms in A′ (question 1) |
| 5 | Saved copies = meeting text on disk | App Support, 0600, 50 jobs, retention, cleared on server change; same scope the owner approved on 19 Nov |
| 6 | Hidden switch left behind | Deleted in N3; code-reviewer checks |
| 7 | Device sync stops while the Mac sleeps / app closed | Login item, sync on wake, *Waiting for <device>* (built), server mode per account |
| 8 | Google unverified app / restricted Meet scope; personal accounts have no Meet artefacts | Owner setup first; Workspace admin "Trusted"; personal = calendar only |
| 9 | Size (≈ 127 days, months of calendar time) | MVP in ≈ 2 weeks delivers daily use; each MVP is a usable stop |

Rejected: rewriting History from scratch (120cf38 is reviewed and tested); web view as a pane for unbuilt sections
(question 2); keeping the bridge for Tauri ("for later" code, it is in git); WebKit-based offline in a native window;
a Linux native console now (Q19 stands, Tauri after — question 6). Out of scope: Tauri, Linux meeting detection (P5
S10), notarisation, auto-update, Windows.

## 12. Owner answers (20 Nov, "do recommend", page (private progress page))

Q20 switch to native at N3 (after the MVP) · Q21 screens not native yet show the p12d-01 placeholder that opens the browser · Q22 native saved copies in the MVP · Q23 delete the window-only web code at the switch · Q24 go all the way (≈127 agent-days) · Q25 Linux gets L1 only; Tauri gives Linux a console later. No open questions left.
