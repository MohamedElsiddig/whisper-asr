# p12d — P12 MVP 1 native console: short spec (proposal, pending owner)

Plan: `docs/plans/P12-DESKTOP-PLAN.md` §3–§5 (G0–G4). Owner answers Q1–Q15 in `decisions.md` are final. Mockup
`p12d-mvp1.html` (self-contained, `?theme=light|dark`, one `.frame` per item), captures `tools/p12d-shot.cjs`
→ `review-out/p12d/`. All data is **[sample]**. Wording is the web console's (`web/src`) unless marked **NEW**.

## Who and what
The owner on the Mac (and, for Linux L1, the laptop). Daily use: open a recording, read/play the transcript, see
the meeting (event, attendees, action items), sign in to Microsoft/Google calendars. At a glance: server health,
recordings, status of each calendar account.

## Look
Whisper Dictate's Settings window + standard macOS: `NavigationSplitView` (232 pt sidebar with the Dictate
coloured tiles: Transcribe red, History blue, Notes amber, Dictation purple, People indigo, System grey), unified
toolbar (title + subtitle = the web crumb, trailing actions, one status capsule), grouped white cards (10 pt
radius), `Table`, `.searchable`, segmented pickers, pop-up buttons, sheets, context menus. Colours =
`Theme.swift` light/dark pairs (AA in both). Linux = GTK 4 + libadwaita (`Adw.NavigationSplitView`,
`AdwPreferencesGroup`, boxed rows, pill buttons), approved P8.2 look.

## Items (each independently approvable; later images carry earlier items)
| # | Screen | What changes vs the web console |
|---|---|---|
| 01 | Window + sidebar | Native window; sidebar Transcribe · History · Notes · Dictation · People · System (no API: API docs open in the browser from the Help menu); brand + Endpoint card → sidebar footer `● app.local · Connected · large-v3-turbo`; the three header pills → one capsule `● Healthy · large-v3-turbo · mlx`; theme button gone (follows macOS). A section not native yet shows **Notes opens in the web console** + **Open in the web console ↗** (NEW copy). |
| 02 | Connecting states | a · sheet *Console password for app.local* — *Asked once. It is kept in this Mac's Keychain.* Cancel / **Sign In** · b · pin stop: *Certificate changed* (Mac wording) + Review Certificate… · c · *Can't reach app.local · Is it awake and on this network?* banner + Try Again; last list stays, dimmed · d · *Server is newer — update the app* + Open in the web console ↗. |
| 03 | History | `Table` with the web columns (Date, File, Duration, Language, Model, Source, Speed, Status); search moves to the toolbar (`.searchable`, same placeholder); Export CSV in the toolbar; filters as one bar (segmented All/Arabic/English + 4 pop-ups + 2 switches); per-row Open / .txt / ⋯ buttons → double-click / Return opens, context menu (Open, Download .txt, Copy text, Retry…, Delete… ⌘⌫). Meeting rows keep the #80-14 title + sub-line. |
| 04 | Transcript (job page) | Pushed page (back chevron, title, “History”); the dashboard KPI strip is not repeated here (only on Transcribe); Copy ▾ / Download ▾ / ⋯ in the toolbar; header card = title + the web meta line; tabs = segmented picker, tabs not native yet carry ↗ and open the web console; Timestamps / Full text; 78-1 C bubbles; player pinned to the bottom (AVPlayer, marks on the scrubber, speed). |
| 05 | Meeting on the job page | #80-10 B Meeting box (Event, When, Platform, Attendees + *Add someone who was there*, Change event / Unlink) gains a **From Teams** row (Meet for Google): *Attendance* · *Import transcript* · *Import recording…* — on request only (Q8), organiser only; #80-11 names strip; *Action items 4* tab after Transcript. |
| 06 | System → Calendars (Mac) | System list: only Calendars is native, the rest ↗. Calendars card as #80-8 plus: Microsoft / Google rows with a **where-held chip** `On this Mac` / `On the server`; personal accounts say *calendar only*; Sign in group with **Keep the sign-in: On this Mac ▾** + Sign in with Microsoft / Google; footer adds *Accounts kept on this Mac sync only while Whisper Dictate runs.* |
| 06s | Calendar states | a · choose where (radio cards, On this Mac recommended) → Continue in Browser · b · *Finish signing in in your browser…* + Open Again / Cancel, then Syncing · c · *Waiting for <device>* — the app is closed or asleep (seen elsewhere) · d · *Sign in again* (reauth) · e · Disconnect confirm + “to move it, disconnect then sign in again” (plan §5.1, no token move) · f · Sync failed. |
| 07 | Calendars on Linux (L1) | Same content as 06 in libadwaita: `On this computer` instead of `On this Mac`, Secret Service instead of Keychain, Sign In / Sign In Again pill buttons, ⋮ row menu. |
| 08 | Transcribe | Same card, wording and options line; Record is a split button (▾ Mic only / Mic + call audio); Upload File… / From a Link… open native panels; KPI strip kept; Processing speed chart dropped (Request log stays). |
| 08s | Transcribe states | a · Options popover (Language, Model, Worker, Names and terms, Microphone, Source, Live transcript) · b · Recording: timer, You / Others levels, ⚑ Mark (M), Stop, live words · c · Uploading % → Transcribing % → Done, each with Open. |

## States (all screens)
Loading = skeleton rows (as web); error = the card's red line + Try again; change feed lost → capsule reads
*Not updating* (grey) until it reconnects; empty History = *No recordings yet* + Transcribe link; long titles
truncate with tooltip; long tables scroll inside the card.

## Interactions / keyboard
⌘1–⌘6 sections; ⌘F search; Return opens the selected row; ⌘⌫ delete (confirm sheet); Space play/pause on the job
page; M adds a mark while recording; Esc closes sheets/popovers; deep links from the menu bar open a job.

## Accessibility
Every status = dot **and** word; declined = strike-through **and** the word; buttons ≥ 28 pt (macOS large) with
≥ 32 pt hit area; VoiceOver labels on icon-only buttons (⋯, back, play); focus ring on all controls; contrast from
`Theme.swift` (≥ 4.5:1 text, both appearances).

## Build checklist (frontend, after approval)
1. `DictateConsole` module: `ConsoleWindow` (NavigationSplitView), `SidebarSection` enum, `StatusCapsule`,
   `WebFallbackView(section)` (opens `<server>/#/<route>`).
2. Reuse `HTTP.swift`, `TLS.swift` (pin stop view = `CertificateWindow` content), `Credentials.swift` (password),
   `Theme.swift` tokens, `Components.swift` rows/chips, `RecentDictations` formatting.
3. History `Table` + `.searchable`, filters → `jobsQueryString` (vectors in `dictate/testdata/console/`).
4. Job page: header, segmented tabs (non-native → `WebFallback`), lines list, `AVPlayer` bar.
5. Meeting box + From Teams row (device mode = Graph/Meet calls in the app, existing routes).
6. Calendars page + sign-in (PKCE loopback), Keychain item per account, sync loop in the menu-bar process.
7. Linux L1: `dictate_gtk4/console/calendars.py` with the same vectors.
Tests: vectors for row titles, durations, status words, filter → query string, held chip, *Waiting for* after
45 min, reauth on `invalid_grant`.
