# P5 plan — Meet and Teams, calendars, "Record this call?", action items

> **Purpose:** Plan for Meet and Teams recording, calendars and action items. · **Audience:** developers · **Status:** historical (design record)

Kept as design history; current behaviour is documented in [API-CONTRACT.md](../API-CONTRACT.md) and [OPERATIONS.md](../OPERATIONS.md).

> **Owner answers (10 Nov):** approved 1–5, 7, 10, 11, 12 as recommended, with changes: **6 = cloud allowed** — meeting recordings follow normal job routing incl. a cloud worker as the default for new transcriptions (owner may have subscriptions), with the existing cloud privacy note on the prompt/job; **8 = both public and home-network ICS links** (home-network fetch only for links the owner adds in the console; see the safety note in §4); **13 = Live transcription during a mini-app call recording is IN P5** (reuse the Live engine; preview yields to Home Assistant; plan a stage for it). **9 = yes**: attendee emails stored locally, for matching only (owner, after explanation). **10** clarified: attendees come automatically from the matched calendar event (any meeting with an invite); the "you organised it" limit applies only to importing the platform's own attendance/transcript/recording; names on speakers come from P4 voiceprints + the attendee list (+ the platform transcript when available).

> Architect, 10 Nov 2026. **Plan only — nothing is built, no mockup exists, no UI decision is made here.**
> Order (owner): P8.1 → clean-up batch → P4 Speakers → P9 Notes → **P5**. P5 consumes P4 speaker labels and P9 notes
> (meeting note, action-item extraction) **when present** and degrades cleanly when they are not.
> Split (owner, 9 Nov, same as P8.1): the **Mac** builds the app/API, the web screens and the Swift mini app;
> **LAPTOP-B** builds only the Linux GTK part afterwards, from `docs/API-CONTRACT.md`, when the owner says go.
> Every stage follows the mandatory pipeline: architect → ui-ux-designer (mockup + owner yes) → backend-dev /
> frontend-dev → qa-engineer → code-reviewer → commit → redeploy → tracker.
> Placeholders only in this file: `owner@example.com`, `https://calendar.example.com/…`, `<job-id>`, `gpu-laptop`.

**Tracker rows covered:** A48 (Google Meet import, names, attendance) · A49 (Teams import, names, attendance) ·
A50 (real speaker names from the meeting's own transcript) · A51 (documents list attendees, title, date, action-item
owners) · A78 (calendar link + calendars for title and attendees) · A79 ("Record this call?" with a consent notice;
the mini app detects the call). Plus the 27 Oct scope "Assign action items" (assignee from attendees, open/done,
local only).

**Hard rules for the whole phase:** no bot ever joins a meeting; nothing is posted into a meeting or its chat;
capture is local; meeting audio, transcripts, attendee names/emails and tokens stay in the app DB; no outbound call
except to the calendar/meeting providers the owner connected, read-only; no paid LLM calls in tests (fake providers);
no real names, emails, meeting titles or transcripts in the repo or test fixtures.

---

## 1. What exists today (read from the code, 10 Nov)

| Area | What is there | File(s) |
|---|---|---|
| Two-channel call jobs (P1.6, change 14/14a) | `POST /api/jobs` with `channels=2`, `source=record`: a **stereo** file, **L = mic "You", R = system audio "Others"**. The app splits L/R with ffmpeg, transcribes each channel, merges by start time, RMS-gates silent stretches, call filler rule, `mic_note` (decision 30). `Segment.speaker = "you" \| "others" \| null`, exports and documents use `You:` / `Others:` | `app/src/whisper_app/channels.py`, `runner.py`, `services.ingest_upload`, `db.py` (`jobs.channels`) |
| Upload entry point | `create_job` accepts `source` only `upload \| record` (422 otherwise), fields `language, prompt, worker_id, channels, marks, model, task`; streamed to disk, 5 GB cap (`max_upload_mb`), ≤ 50 fields, ≤ 64 KB per field | `app/src/whisper_app/api.py:201`, `uploads.py`, `config.py` |
| Source list | `SOURCES = ("upload","record","api","mcp","link","homeassistant","dictation")`; `CLOUD_SOURCES` / `AUTO_RESTRICTED_SOURCES` decide cloud routing | `api.py:25`, `services.py:74`, `runner.py:59` |
| Web call recorder | `getDisplayMedia({audio, systemAudio:"include"})` + mic → `ChannelMerger(2)`; Live tap; Marks; IndexedDB crash backup (P3.4); You/Others level meters; quiet-mic warning | `web/src/lib/recorder.ts`, `recBackup.ts`, `liveTap.ts`, `components/Recorder.tsx`, `RecordingBar.tsx` |
| Documents | Meeting Notes prompt already has "Action items as a table: #, action, owner (if said), due, time ref"; `[MARK]` lines become action items; the `You/Others` rule | `app/src/whisper_app/docs_gen/prompts.py` |
| Mac mini app (Whisper Dictate) | swiftc-only build, macOS 27 minimum, hardened runtime, entitlement `com.apple.security.device.audio-input`, `NSMicrophoneUsageDescription`, `LSUIElement`; `AVAudioEngine` mic tap → 16 kHz mono s16 (`Recorder.swift`); TCC probes that never prompt (`Permissions.swift`); `Authorization: Bearer <PASSWORD>` to `APP_URL` (`AppClient.swift`); frontmost app via `NSWorkspace` (P8.1). **No** CoreAudio process listing, **no** system-audio capture, **no** EventKit | `dictate/mac/build.sh`, `Sources/DictateDevices/*`, `Sources/DictateCore/AppClient.swift` |
| Linux mini app | `pw-record` for the mic (`MIC_DEVICE` = PipeWire `node.name`), GTK tray, KDE portal paste | `dictate/linux/dictate_core.py` |
| Shared vectors | Mac and Linux read the same JSON test vectors | `dictate/testdata/*.json` |
| Provider secrets | Stored in SQLite, returned as `has_key` + `key_hint` only, never in full | `providers.py` |
| URL guard | Public-address-only check with DNS-rebinding defence for link import | `imports.py:68–152` |
| Connections tab | System → Connections already holds Home Assistant, LM proxy, voice models (#52a/#71): the home for calendar cards | `web/src/components/HomeAssistant.tsx`, `LmProxy.tsx` |
| Fake servers in tests | `fake_lmstudio_server.py`, `cloud_fakes.py`, `FakeWorker` in `conftest.py` | `app/tests/` |
| P4 / P9 | **Not built; plans drafted in parallel (10 Nov).** P4 = `job_speakers` (key, label, person_id), `people`, `PATCH /api/jobs/{id}/speakers/{key}`, echo removal A59. P9 = notes with `attendees` (P5 fills) and `origin: 'calendar'`, auto-created Meetings note, `GET/POST /api/consent`. P5 reuses these contracts and does not redefine them | `docs/plans/P4-SPEAKERS-PLAN.md`, `docs/plans/P9-NOTES-PLAN.md` (drafts) |

Not present anywhere: meetings, attendees, action-item rows, calendar accounts, OAuth flows, meeting detection.

---

## 2. Meeting detection in the mini app

### 2.1 Signals

| # | Signal | Mac source | Linux source (contract only) | Permission |
|---|---|---|---|---|
| D1 | **Another app is using the microphone** (which app) | CoreAudio process objects: `kAudioHardwarePropertyProcessObjectList`, then per process `kAudioProcessPropertyIsRunningInput` + `kAudioProcessPropertyBundleID` + `kAudioProcessPropertyPID`; property listeners, 2 s poll as a fallback | PipeWire **source-outputs**: `pactl -f json list source-outputs` (or `pw-dump`) → `application.name`, `application.process.binary`, `application.process.id`; `pactl subscribe` for changes | **none** |
| D1′ | Mic busy, app unknown (fallback) | `kAudioDevicePropertyDeviceIsRunningSomewhere` on the default input device | any source-output on the default source | none |
| D2 | **A calendar event is happening now** (± 5 min), ideally with a conference link | `GET /api/calendar/now` (server calendars, §4) and, if the owner turns it on, EventKit (Apple Calendar) | `GET /api/calendar/now` only | none for the server path; **Calendars (Full Access)** for EventKit |
| D3 | The detected app is a known meeting app | bundle-id allowlist (below) | binary/app-name allowlist | none |

Rejected signals: window titles / tab URLs (need Screen Recording or Accessibility + AppleScript per browser — too
invasive for detection); camera-in-use (adds nothing for audio calls); network inspection.

### 2.2 Which apps (default allowlist, editable in Settings; shared key in `dictate.conf`)

- Native: Zoom `us.zoom.xos`, Teams `com.microsoft.teams2` (and legacy `com.microsoft.teams`), Webex
  `com.cisco.webexmeetingsapp` / `Cisco-Systems.Spark`, FaceTime `com.apple.FaceTime`, Slack `com.tinyspeck.slackmacgap`,
  Discord `com.hnc.Discord`, WhatsApp `net.whatsapp.WhatsApp`.
- Browsers (Google Meet, Teams web): Chrome `com.google.Chrome*`, Edge `com.microsoft.edgemac*`, Safari
  `com.apple.Safari` / `com.apple.WebKit.GPU`, Firefox `org.mozilla.firefox`, Arc `company.thebrowser.Browser`, Brave.
  Browser audio runs in helper processes: match by **bundle-id prefix** and map the helper to its parent app.
- Linux: `zoom`, `teams-for-linux`, `chrome`/`chromium`/`firefox`/`brave` binaries (from `application.process.binary`).
- Never: Whisper Dictate itself (its own PID/bundle id), and on the Mac the system dictation/Siri processes.

### 2.3 Prompt rule and false positives

Proposed rule (owner question 1):
1. D1 from an allowlisted app, **held ≥ 8 s** (debounce: drops a quick voice note, a browser permission check, Siri);
2. **not** while a dictation take is running or a call recording is already running;
3. not when the owner said "Not this call" for this app's current mic session (suppressed until it releases the mic
   for ≥ 60 s) or "Never for <app>";
4. D2 does **not** prompt alone by default; when D2 is present it **enriches** the prompt (event title) and raises
   confidence for browsers (a browser using the mic with no event is labelled "Chrome is using the microphone", not
   "Meeting");
5. at most one prompt per mic session; the prompt times out after 30 s ("Not now").

Known false positives: a browser using the mic for something else (voice search, another dictation site); Slack/Discord
voice messages; a second recording app (Voice Memos, OBS). Mitigation: the 8 s debounce, per-app "Never", the
event-enriched wording, and the fact that the prompt never records by itself.

### 2.4 Privacy

- Detection runs only on the device. It reads **which** process uses the mic (bundle id / binary), never audio, window
  titles or URLs. Nothing is sent to the app until the owner accepts the prompt.
- `GET /api/calendar/now` is a read on the owner's own app (the mini app already authenticates with the password /
  key). EventKit data leaves the Mac **only** attached to an accepted recording (title, start/end, attendee names and
  emails) — owner question 9.
- Default: detection **on** (the owner's 9 Nov wording makes it the entry point), with a one-click off in the menu
  and Settings (owner question 1).

### 2.5 Permissions (Mac)

| Feature | macOS permission | Plist / entitlement to add in `build.sh` | Probe without prompting |
|---|---|---|---|
| Detection (D1, D1′) | **none** | none | n/a |
| Mic channel | Microphone (already granted for dictation) | already there | `AVCaptureDevice.authorizationStatus` |
| Call audio, **Core Audio process tap** (recommended) | **System Audio Recording Only** (Privacy & Security → Screen & System Audio Recording, lower list) | `NSAudioCaptureUsageDescription` | **no public preflight**; a denied tap delivers silence → detect by "Others silent ≥ 20 s while the meeting app is running output" and show the fix |
| Call audio, ScreenCaptureKit (rejected) | **Screen & System Audio Recording** (full) + periodic re-confirmation | `NSScreenCaptureUsageDescription` | `CGPreflightScreenCaptureAccess` |
| Apple Calendar (opt-in) | Calendars, **Full Access** (`EKEventStore.requestFullAccessToEvents`) | `NSCalendarsFullAccessUsageDescription` + hardened-runtime entitlement `com.apple.security.personal-information.calendars` | `EKEventStore.authorizationStatus(for: .event)` |
| Prompt as a system notification (option B in §8) | Notifications | none | `UNUserNotificationCenter.getNotificationSettings` |

Why taps over ScreenCaptureKit: audio-only permission, no screen-recording indicator or monthly re-approval, per-process
targeting, and an aggregate device gives sample-synchronous mic + call audio. The signing identity stays the same
("Whisper Dictate Local"), so existing Microphone/Accessibility grants carry over; `permissions.json` gains
`system_audio: unknown|ok|silent` and `calendars: granted|denied|not_determined|off` for the console's Dictation card.

---

## 3. "Record this call?" and recording into a job

### 3.1 Flow (mini app; same state machine on Mac and Linux, parity rule)

```
idle ──D1(+D2)──▶ prompt("Record this call?" · app · event title · consent line)
   prompt ─Record──▶ [consent sheet once, if not acknowledged] ─▶ recording(You+Others, timer, Mark, Stop)
   prompt ─Not now / timeout──▶ idle (suppressed for this mic session)
   prompt ─Never for <app>──▶ idle (app removed from the allowlist)
   recording ─Stop / app released the mic ≥ 30 s → "Call ended — stop?" (auto-stop after 2 min)──▶ uploading
   uploading ─201──▶ done (notification "Transcribing <title>" + Open in console) ; local files deleted
   uploading ─error──▶ kept (files stay on disk, Retry from the menu, survives a restart)
```
Start can also be manual: a menu item "Record a call" (no detection needed), which shows the same consent rule.

### 3.2 Consent

- **One-time acknowledgement** — P9's consent notice, not a second one: `GET /api/consent` /
  `POST /api/consent {acknowledged: true, client: "mac"|"linux"}` (contract fixed in `docs/plans/P9-NOTES-PLAN.md`), so
  acknowledging on the Mac, Linux or the web counts everywhere. Until acknowledged, Record opens the notice first; nothing records before "I understand".
- Every prompt also carries a one-line reminder ("Let everyone know you're recording."). The app never announces
  anything into the call (no bot). Wording is the designer's; the legal responsibility statement is owner question 5.

### 3.3 Capture (Mac, `DictateDevices/CallRecorder.swift`, new)

- **Aggregate device** (private, not shown to the user) = the selected mic sub-device + a **process tap**
  (`CATapDescription`, `AudioHardwareCreateProcessTap`) with drift compensation, one IOProc → sample-aligned frames.
- Tap target (owner question 3): **the detected meeting app's processes** (bundle-id prefix, so browser helpers are
  included); fallback = all system audio except Whisper Dictate (`stereoGlobalTapButExcludeProcesses`).
- Output: **stereo 16 kHz s16 WAV parts**, L = mic (You), R = tap downmixed to mono (Others), 10-minute parts in
  `~/Library/Application Support/Whisper ASR/dictate/calls/<call-id>/part-NNN.wav` + `call.json`
  (`{call_id, started_at, app, event, marks}`), all 0600. ≈ 230 MB/h; crash-safe (a part is at most 10 min of loss,
  headers rewritten every 5 s). On Stop: concatenate (header rewrite, no re-encode) and upload.
- Levels for the recording UI (You / Others), the quiet-mic and silent-Others warnings reuse the web's thresholds
  (`mics.ts`: You below about −50 dBFS while Others has audio).
- Marks: a menu/pill action records `{t, note:""}` (same contract as P3.5 Marks).
- Echo: on speakers, the mic hears the Others side. P4's echo removal (A59) handles it when present; until then the
  existing `mic_note` / RMS gate and a "use headphones for best results" hint (designer).

### 3.4 Upload into a normal job

`POST /api/jobs` (multipart, streamed from the file with `URLSession.upload(fromFile:)`):
`file` (stereo WAV) · `channels=2` · **`source=meeting`** (new value) · `marks` (JSON) · `language` / `model` from the
mini app's settings · **`meeting`** (JSON, new, ≤ 64 KB — §7.2) · **`recorded_at`** (ISO start, new). The job is then
an ordinary two-channel job: queue, worker routing, filters, exports, documents, Live off. Meeting jobs are **never
routed to a cloud worker** unless the owner allows it (owner question 6) — add `meeting` to the restricted sets in
`services.py` / `runner.py` the same way `dictation` was.

Linux records two mono streams with two `pw-record` processes (mic source + the meeting app's output node, or the
default sink's monitor), so the contract also accepts **`file_others`** (mono) next to a mono `file` when
`channels=2`; the app merges them with ffmpeg (`amerge`) in the container before the existing split. Drift between
two clocks over an hour (≤ ~1 s) is harmless here: each channel is transcribed on its own and merged by start time.
No ffmpeg on the laptop host (host stays clean).

The web recorder keeps working as today; P5 adds only "link to a calendar event" there (§8).

---

## 4. Calendars

### 4.1 Order and scope (owner: primary calendar only)

| Step | Kind | Where it runs | Auth | Notes |
|---|---|---|---|---|
| C1 | **ICS URL** (secret address of any calendar) | app container | none (the URL is the secret) | First. Works for Google, Outlook/365, iCloud, Fastmail. Treated like a key: stored, shown as a hint only (`…/basic.ics` with the token masked) |
| C2 | **Apple Calendar** | Mac mini app (EventKit) | Calendars Full Access | "Primary" = one calendar chosen in Mac Settings, default = `defaultCalendarForNewEvents`. Events are **not** synced to the server; only the matched event rides an accepted recording (§3.4) |
| C3 | **Microsoft 365 / Outlook** | app container | OAuth **device-code flow** (works from any browser, no redirect URI, ideal for a LAN/Docker app); Entra app registration by the owner; delegated `Calendars.Read`, `User.Read`, `offline_access` | Primary = `/me/calendar`. Same app registration later gets the Teams scopes (§5) |
| C4 | **Google Calendar** | app container | OAuth **Desktop client + PKCE + loopback redirect** (`http://127.0.0.1:<port>/api/calendars/google/callback`). Google's device flow **does not allow Calendar scopes** (allowed list: email/openid/profile/drive.file/drive.appdata/youtube), so no device-code option. When the console is opened from another machine the redirect cannot land: fallback **"paste the address you were sent to"** (the page fails to load; the owner copies the URL with `code` + `state` into the console) | Scope `calendar.readonly` (or `calendar.events.readonly`); consent screen **Internal** in the owner's Workspace avoids Google verification. Primary = `calendars/primary` |

Recommended build order (owner question 7): C1 + C2 with the mini-app stages, then C3 (Microsoft also unlocks Teams),
then C4 (Google also unlocks Meet).

### 4.2 Sync and storage

- Poll every **15 min** per account (no webhooks: they need a public endpoint) plus a "Sync now" action; window
  **now − 1 day … now + 2 days**; recurring events expanded (`icalendar` + `recurring-ical-events` in the app image for
  ICS; Graph `calendarView`; Google `singleEvents=true`).
- Cached rows only (§6.1 `calendar_events`), pruned when they leave the window; rows linked to a meeting are copied
  into the meeting (title, times, attendees) at link time, so pruning never loses a meeting's data.
- Tokens: refresh token + access token + expiry in `calendar_accounts`, same rule as provider keys (never returned,
  `has_token` + hint). Refresh failure → account `status: "reauth"` with the named fix; no retries storm (back-off
  to the next poll).
- ICS fetch goes through the link-import URL guard (public addresses only, DNS-rebinding safe, 5 MB cap, 20 s
  timeout). A LAN-hosted ICS (CalDAV on the home network) would be refused — owner question 8.

### 4.3 Matching a recording to an event

Run at upload (when `meeting.event` is absent) and on demand from the console:
1. If the client sent `meeting.event.ical_uid` (+ start), link that event directly (EventKit's
   `calendarItemExternalIdentifier` usually equals the ICS/Graph/Google `iCalUID`).
2. Else candidates = events overlapping `[recorded_at, recorded_at + duration]` on any connected primary calendar.
3. Score: overlap share of the recording (≥ 50 % required) · conference link platform equals the detected app
   (`meet.google.com` ↔ browser + Meet, `teams.microsoft.com` ↔ Teams, `zoom.us` ↔ Zoom) · started within −10/+30 min
   of the event start · more than one attendee · not all-day, not declined.
4. One clear winner (score margin) → linked automatically, marked `match: "auto"`; several → `match: "suggested"`
   with the candidates for the owner to pick; none → no meeting link (title stays the file name).
Title and attendees from the event; attendees can be edited/added by hand afterwards. When P9 is built, linking
fills the auto-created Meetings note's `attendees` and title (P9 `notes.attendees`, `origin: 'calendar'`), so the note
and the meeting header agree; P5 stays the source of truth for attendees.

---

## 5. Meet and Teams import — options without bots

| Option | What it gives | Needs | Limits | Verdict |
|---|---|---|---|---|
| **M0. Manual transcript file** | Speaker names + times from a Teams `.vtt` / `.docx` or a Meet transcript (Google Doc exported as `.txt` / `.docx`), attached to a recorded job | nothing (upload) | owner downloads it by hand; Meet's Doc has coarse timestamps | **Build first** — no OAuth, no admin, covers A50 for both platforms |
| **M1. Microsoft Graph (Teams)** | Online meeting by `joinWebUrl` from the calendar event → `attendanceReports` (who attended, join/leave, duration) → `transcripts` (`/content?$format=text/vtt`, `<v Name>` speaker tags) → `recordings` (mp4, import as a job when there is no local recording) | Same Entra app as C3, delegated `OnlineMeetings.Read`, `OnlineMeetingArtifact.Read.All` (attendance), `OnlineMeetingTranscript.Read.All`, `OnlineMeetingRecording.Read.All` — **admin consent** (owner has admin rights) | Delegated reads work for **meetings the owner organised**; transcription/recording must have been on in that meeting; artefacts appear minutes after the meeting ends → poll | Build after C3 |
| **M2. Google Meet REST API + Drive** | `conferenceRecords` (filter by `space.meeting_code` from the event's Meet link) → `participants` + `participantSessions` (attendance) → `transcripts` → `entries` (participant name, start/end, text) → `recordings` (Drive file → import as a job) | Google Cloud project, Meet REST API + Drive API enabled, Desktop OAuth client (C4), scopes `meetings.space.readonly` + `drive.readonly` (or `drive.meet.readonly`) | Workspace edition with transcripts/recordings; owner is organiser or co-host; transcript only if it was turned on | Build after C4 |
| M3. Bot / meeting SDK joins the call | everything | — | **owner: no bots** | Rejected |
| M4. Graph / Workspace change notifications (webhooks) | instant import | a public HTTPS endpoint | exposes the app | Rejected (poll instead) |

**Import modes** (owner question 10): (a) **attach to a local recording** — attendance + named transcript for A50,
our Whisper text stays the transcript; (b) **import the platform recording as a new job** (`source: "meeting"`, the
mp4 through the existing ingest path) when nothing was recorded locally; (c) auto-import setting (poll finished
meetings and attach automatically) — later, off by default.

---

## 6. Data model, action items, real speaker names

### 6.1 Tables (`app/src/whisper_app/meetings.py`, `calendars.py`; idempotent `CREATE TABLE IF NOT EXISTS`, like `dictations.py`)

```sql
meetings(id TEXT PK, job_id TEXT UNIQUE REFERENCES jobs(id) ON DELETE CASCADE,
  title TEXT, starts_at TEXT, ends_at TEXT, platform TEXT,           -- meet|teams|zoom|webex|facetime|other|null
  detected_app TEXT, event_account_id TEXT, event_uid TEXT, match TEXT, -- manual|client|auto|suggested
  remote_id TEXT, imported JSON,                                      -- {attendance:at, transcript:at, recording:at}
  created_at TEXT, updated_at TEXT)
meeting_attendees(id TEXT PK, meeting_id TEXT REFERENCES meetings(id) ON DELETE CASCADE,
  name TEXT NOT NULL, email TEXT, is_self INTEGER, is_organizer INTEGER,
  invited INTEGER, response TEXT, attended INTEGER, joined_sec REAL, attended_sec REAL,
  source TEXT,                                                        -- calendar|apple|platform|manual
  speaker_key TEXT,                                                   -- P4 job_speakers.key / 'you' / null
  person_id TEXT,                                                     -- P4 people.id when linked (same person across meetings)
  talk_sec REAL)                                                      -- null until mapped; 0 = silent attendee
meeting_transcript_entries(meeting_id, idx, name TEXT, start_sec REAL, end_sec REAL, text TEXT)  -- from M0/M1/M2
action_items(id TEXT PK, job_id TEXT REFERENCES jobs(id) ON DELETE CASCADE, meeting_id TEXT,
  text TEXT NOT NULL, assignee_id TEXT REFERENCES meeting_attendees(id) ON DELETE SET NULL,
  status TEXT NOT NULL DEFAULT 'open',                               -- open|done
  due TEXT, t_sec REAL, origin TEXT,                                 -- manual|document|notes
  position INTEGER, created_at TEXT, updated_at TEXT, done_at TEXT)
calendar_accounts(id TEXT PK, kind TEXT, label TEXT, secret TEXT,    -- ics url | refresh token
  access_token TEXT, expires_at TEXT, calendar_id TEXT, account_hint TEXT,
  status TEXT, last_sync TEXT, last_error TEXT, created_at TEXT)
calendar_events(account_id, uid, starts_at, ends_at, title, organizer JSON, attendees JSON,
  conference_url TEXT, platform TEXT, online_meeting_id TEXT, status TEXT, PRIMARY KEY(account_id, uid, starts_at))
```
`jobs` gains `recorded_at` (nullable). `source = 'meeting'` added to `SOURCES`. Retention: the meeting rows live and
die with the job (CASCADE); Clear all history clears them; calendar cache is not history. Change feed (`_notify`)
covers `meetings`, `meeting_attendees`, `action_items`, so the web updates live.

### 6.2 Action items

- An item has text, an **assignee picked from the meeting's attendees** (or "Me" = the `is_self` attendee, or
  unassigned), status open/done, optional due date and time reference (click jumps the player).
- Sources: manual add; **"Get action items from the document"** — when a Meeting Notes document exists, parse its
  Action items table (`#, action, owner, due, time ref`) and match `owner` to an attendee by name (exact, then
  first-name, then none = unassigned with the said name kept in the text); when **P9** exists, its "extract action
  items" action produces structured JSON instead of table parsing (same endpoint, `origin: "notes"`). Re-running
  never duplicates (match on normalised text) and never overwrites an edited item.
- Local only: no export to Planner/Tasks/Jira, nothing sent out. Exports (txt/md/json) and documents include them.
- Across meetings: `GET /api/action-items?status=open&assignee=…` feeds a list view (placement = designer; P9 Notes is
  the natural home).
- If an assignee attendee is deleted, the item keeps its text and becomes unassigned.

### 6.3 Real speaker names (A50) mapped onto P4 speakers

Input: named entries (M0 file, M1 VTT, M2 entries) with times; our segments with P4 speaker keys (`spk_1…`) and the
`you` channel.
1. **Time offset.** Meet entries carry absolute times; Teams VTT is relative to the transcript start
   (`createdDateTime` / meeting start). Offset = entry clock − `recorded_at`; refine by aligning word sequences
   (best offset in ±120 s by matching normalised word trigrams), because the local recording may start late.
2. **Vote.** For each P4 speaker: overlap seconds with each named entry → name with ≥ 60 % of the speaker's mapped time
   and a clear margin → `suggested` (high confidence) else `unsure`. `you` = the `is_self` attendee.
3. **Owner confirms** ("Apply names" / per speaker), then names are written through **P4's rename**
   `PATCH /api/jobs/{id}/speakers/{key} {label, person_id?}` (P4 owns speaker names and the `people` table; P5 only
   proposes). An attendee becomes a P4 person only when the owner picks or creates one — no person rows are made
   silently from calendar data.
4. `talk_sec` per attendee; attendees who attended but have no mapped speech are listed as **silent attendees**
   (documents rule, HANDOFF "P5").
**Without P4:** fallback per segment — each `others` segment gets the name of the entry it overlaps most (shown as
suggestions on lines, not speaker chips). Stage P5-S7 waits for P4 for the chip mapping.

### 6.4 Documents (A51)

Default prompt changes (standing rule: owner approves the wording diff; regenerate `docs/DOCUMENT-PROMPTS.md`): the
user message gains a header block `Meeting: <title> · <date, time> · Attendees: <names> (silent: <names>)`; lines use
real speaker names when applied; the Action items section takes owners from the attendee list and the stored action
items are passed in so the document and the list agree. Edited prompts keep the owner's version with "new default
available".

---

## 7. API contract draft (to paste into `docs/API-CONTRACT.md` as "P5 — Meetings, calendars, action items")

### 7.1 Types

```ts
type Platform = "meet" | "teams" | "zoom" | "webex" | "facetime" | "other";
interface Attendee { id: string; name: string; email: string | null; is_self: boolean; is_organizer: boolean;
  invited: boolean; response: "accepted"|"tentative"|"declined"|"none"|null; attended: boolean | null;
  attended_sec: number | null; source: "calendar"|"apple"|"platform"|"manual";
  speaker_key: string | null; talk_sec: number | null; }
interface Meeting { id: string; job_id: string; title: string | null; starts_at: string | null; ends_at: string | null;
  platform: Platform | null; detected_app: string | null; match: "manual"|"client"|"auto"|"suggested"|null;
  event: { account_id: string; uid: string } | null; attendees: Attendee[];
  imported: { attendance?: string; transcript?: string; recording?: string };
  candidates?: CalendarEvent[]; }                     // only when match = "suggested"
interface ActionItem { id: string; job_id: string; text: string; assignee_id: string | null; assignee_name: string | null;
  status: "open" | "done"; due: string | null; t_sec: number | null; origin: "manual"|"document"|"notes";
  created_at: string; updated_at: string; done_at: string | null; }
interface CalendarAccount { id: string; kind: "ics"|"google"|"microsoft"; label: string; account_hint: string;
  status: "ok"|"syncing"|"reauth"|"error"; last_sync: string | null; last_error: string | null; scopes: string[]; }
interface CalendarEvent { account_id: string; uid: string; starts_at: string; ends_at: string; title: string;
  platform: Platform | null; has_conference: boolean; attendees: { name: string; email: string | null }[]; }
// Job (additive)
source: … | "meeting";  recorded_at: string | null;  meeting: { id; title; platform } | null;  // summary on list rows
```

### 7.2 Upload (`POST /api/jobs`, additive)

| Field | Value | Rule |
|---|---|---|
| `source` | `meeting` (new) | requires `channels=2` or a single-channel imported recording |
| `recorded_at` | ISO 8601 with offset | optional; 422 if unparsable |
| `meeting` | JSON `{title?, platform?, detected_app?, event?: {ical_uid?, starts_at?, ends_at?, title?, organizer?, attendees?: [{name, email?, response?, is_self?}]}}` | ≤ 64 KB, ≤ 300 attendees, strings trimmed and control chars stripped; invalid → 422; absent → server-side matching (§4.3) |
| `file_others` | mono audio | only with `channels=2` and a mono `file`; merged in the container |

201 = the Job (with `meeting` summary). Cloud refusal for `source: meeting` follows owner question 6.

### 7.3 Meetings, attendees, names

- `GET /api/jobs/{id}/meeting` → `Meeting` (404 when the job has none).
- `PUT /api/jobs/{id}/meeting` `{title?, platform?, event?: {account_id, uid, starts_at}}` → link/edit (copies the
  event's attendees, keeps manual ones); `DELETE` → unlink (attendees and action items' assignees cleared).
- `POST /api/jobs/{id}/meeting/attendees` `{name, email?}` · `PATCH …/attendees/{aid}` · `DELETE …/attendees/{aid}`.
- `POST /api/jobs/{id}/meeting/transcript-file` (multipart `.vtt`/`.docx`/`.txt`, ≤ 10 MB) → `{entries, names,
  offset_sec, mapping: [{speaker_key, name, confidence: "high"|"unsure", share}]}`; 422 when no speaker names found.
- `GET /api/jobs/{id}/meeting/names` → the current proposal; `POST /api/jobs/{id}/meeting/names/apply`
  `{mapping: [{speaker_key, attendee_id | name}]}` → calls P4's `PATCH /api/jobs/{id}/speakers/{key}` per row
  (409 `speakers_missing` when the job has no P4 speakers; the per-line fallback is used instead).

### 7.4 Action items

- `GET /api/jobs/{id}/action-items` → `{items: ActionItem[]}` · `POST` `{text, assignee_id?, due?, t_sec?}` → 201.
- `PATCH /api/action-items/{id}` `{text?, assignee_id?, status?, due?, t_sec?, position?}` · `DELETE` → 204.
- `POST /api/jobs/{id}/action-items/extract` `{from: "document" | "notes"}` → `{added, kept, items}`; 409 when there
  is no Meeting Notes document (or no P9 note).
- `GET /api/action-items?status=open|done&assignee=<attendee name>&limit=50&cursor=` → cross-meeting list with the
  meeting title/date per item.

### 7.5 Calendars and OAuth (all behind the access password; writes refuse cross-site, `check_origin` 403)

- `GET /api/calendars` → `{accounts: CalendarAccount[]}` · `DELETE /api/calendars/{id}` (removes tokens + cache) ·
  `POST /api/calendars/{id}/sync` → 202.
- `POST /api/calendars` `{kind: "ics", label?, url}` → 201 (URL guard; first fetch validates it; 422 `not_ics`,
  `private_address`, `unreachable`).
- Microsoft: `POST /api/calendars/microsoft/start` → `{flow_id, user_code, verification_uri, expires_in, interval}`;
  `GET /api/calendars/flows/{flow_id}` → `{status: "pending"|"done"|"expired"|"denied"|"error", account?}` (the app
  polls the token endpoint server-side).
- Google: `POST /api/calendars/google/start` `{redirect_base}` → `{flow_id, auth_url}` (PKCE + state; loopback only);
  `GET /api/calendars/google/callback?code&state` → 302 to the console; `POST /api/calendars/google/paste`
  `{flow_id, url}` for the copy-the-address fallback.
- Client ids: from `.env` (`GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` — a Desktop client secret is not secret but stays
  out of git — `MS_CLIENT_ID`, `MS_TENANT` = the owner's tenant id or `organizations`). Test-only overrides
  `OAUTH_GOOGLE_BASE`, `OAUTH_MS_BASE`, `GRAPH_BASE`, `MEET_BASE` point at the fakes.
- `GET /api/calendar/events?from&to` → `{items: CalendarEvent[]}`.
- `GET /api/calendar/now?margin_min=5` → `{items: CalendarEvent[]}` (events in progress or starting within the
  margin; used by both mini apps and the web recorder).

### 7.6 Remote meetings (M1/M2)

- `GET /api/meetings/remote?account_id&from&to` → `{items: [{remote_id, title, starts_at, platform, has_attendance,
  has_transcript, has_recording, linked_job_id}]}`.
- `POST /api/jobs/{id}/meeting/import` `{account_id, remote_id, what: ["attendance","transcript"]}` → 202, progress on
  the change feed; 403 `consent_missing` with the named admin-consent fix; 404 `not_organizer`.
- `POST /api/meetings/import-recording` `{account_id, remote_id}` → 201 Job (`source: "meeting"`, downloads through
  the ingest path, 5 GB cap).

### 7.7 Settings

Consent = P9's `GET/POST /api/consent` (no P5 setting) · `meeting_cloud_allowed: false` · `calendar_poll_min: 15`. The mini apps'
own keys live in `dictate.conf` (shared Mac/Linux): `MEETING_DETECT=on`, `MEETING_APPS=<comma list>`,
`MEETING_NEVER=<comma list>`, `MEETING_TAP=app|all`, `APPLE_CALENDAR=off|<calendar id>`.

### 7.8 Mac task (this machine — `dictate/mac/`)

1. `DictateDevices/MeetingWatcher.swift`: CoreAudio process list + `IsRunningInput` listeners, 2 s poll fallback,
   allowlist/prefix match, 8 s debounce, own-process exclusion, emits `MeetingSignal{app, bundleID, pid, since}`;
   protocol-backed so `DeviceFakes.swift` can drive it.
2. `DictateCore/Meeting.swift`: the prompt state machine (§3.1), suppression rules, event enrichment from
   `GET /api/calendar/now` (+ EventKit when on), consent check via `GET /api/consent` (P9); pure, unit-tested.
3. `DictateDevices/CallRecorder.swift`: aggregate device (mic + process tap), stereo 16 kHz WAV parts, levels, marks,
   silent-Others detection (denied permission), crash recovery on launch (`calls/<id>/call.json`).
4. `DictateDevices/AppleCalendar.swift`: EventKit read of the chosen calendar, event → `meeting.event` JSON (attendee
   `name`, `url` → email, `participantStatus`, `isCurrentUser`, conference URL from `url`/`location`/`notes`).
5. `AppClient.swift`: streamed multipart upload from file with the new fields; Retry keeps the same `call_id`.
6. `build.sh`: `NSAudioCaptureUsageDescription`, `NSCalendarsFullAccessUsageDescription`, entitlement
   `com.apple.security.personal-information.calendars`; `Permissions.swift` + `permissions.json` new keys.
7. UI per the approved mockups (prompt, consent, recording indicator, menu items, Settings → Meetings).
8. Spike first (S4a): confirm `CATapDescription` / `AudioHardwareCreateProcessTap` and the aggregate device build with
   the Command Line Tools' swiftc on macOS 27 and that TCC attributes the tap to the signed app.
9. Shared vectors in `dictate/testdata/meeting.json` (signals → prompt decisions, upload fields, conf keys).

### 7.9 Linux task (LAPTOP-B, after the owner's go — `dictate/linux/`)

1. Detection: `pactl -f json list source-outputs` + `pactl subscribe` (or `pw-dump --monitor`), allowlist by
   `application.process.binary`, same debounce/suppression rules from `meeting.json` vectors.
2. Recording: two `pw-record` processes — mic (`MIC_DEVICE`) and the meeting app's output stream node (fallback: the
   default sink's `.monitor`), 16 kHz mono s16 WAV each, parts under `~/.local/state/whisper-asr/calls/<id>/` (0600).
3. Upload with `file` + `file_others`, `channels=2`, `source=meeting`, `meeting` from `GET /api/calendar/now`
   (no EventKit on Linux; calendars come from the server).
4. Prompt: GTK window or a freedesktop notification with actions (KDE Plasma shows actions) — per the approved GTK
   mockup (parity rule). No new host packages beyond what P8 already needs (`pactl` ships with pipewire-pulse).

---

## 8. UI options for the ui-ux-designer (no decisions here)

**Mini app (Mac + GTK parity; design-review skill with the #55 mini-app capture pattern, light + dark):**
- Prompt surface: (A) a floating panel under the menu-bar icon in the pill style (no new permission); (B) a macOS /
  freedesktop notification with Record / Not now actions (needs Notifications permission on the Mac; KDE shows
  actions); (C) icon badge + a top menu item only (quietest). Content: app name, event title if matched, consent line,
  Record · Not now · ⋯ (Never for this app, Settings).
- Consent notice: one-time sheet vs inline expandable text inside the prompt; where "acknowledged" is shown later.
- Recording indicator: pill with timer + You/Others meters + Mark + Stop vs menu-bar icon state + menu only; the
  "Call ended — stop?" moment; silent-Others warning (permission fix) and quiet-mic warning.
- Settings → Meetings section: detect on/off, app list with per-app toggles, tap scope, Apple Calendar picker,
  permissions rows (System Audio Recording, Calendars).
- Recent: "Recent calls ›" vs reusing "Recent dictations ›".

**Console (web):**
- Transcript page header for a meeting: title, date/time, platform, attendee chips (attended / silent / invited),
  "Linked to calendar" + Change event; suggested-match chooser.
- `Action items` tab (#52c reserved it): checklist rows vs table; assignee picker (attendees + Me + Unassigned);
  due date; time ref; "Get action items from the document"; done items collapsed.
- Names: a review step "Apply names from the meeting transcript" (speaker → name with confidence, accept all /
  per speaker), placed in P4's Speakers tab vs the meeting header.
- History: `Meeting` source filter (#52a); meeting title instead of file name on rows.
- Cross-meeting action items view: History filter vs a P9 Notes section vs System.
- System → Connections: Calendars group (ICS, Apple (status from the Mac), Microsoft 365, Google), each card with
  state, account hint, last sync, Sync now, Disconnect; the device-code dialog; the Google loopback/paste dialog;
  Meet/Teams import cards (scopes, admin-consent fix) and the remote-meetings picker.
- Web recorder: "Link to a calendar event" when an event is happening now.
- Phone (390×844) layouts for the header, Action items tab and Connections cards.

---

## 9. Stages, agents, tests, risks, effort

Effort: S ≈ 1 agent-day, M ≈ 2–3, L ≈ 4–6.

| Stage | What | Agents | Where | Effort | Rows |
|---|---|---|---|---|---|
| S0 | Owner answers; contract text pasted into `API-CONTRACT.md` | architect, owner | Mac | S | — |
| S1 | Mockups: mini-app prompt/consent/recording/settings (Mac + GTK), console meeting header, Action items tab, Connections calendar cards, names review | ui-ux-designer → owner yes | Mac | M | A79, A51, A78 |
| S2 | Backend core: `source=meeting`, `recorded_at`, `meeting` + `file_others` on upload, tables, meetings/attendees/action-items routes, consent setting, cloud refusal, change feed, exports | backend-dev → qa-engineer → code-reviewer | Mac | M | A51, action items |
| S3 | ICS accounts, poll, `/api/calendar/now`, `/events`, matching (§4.3) | backend-dev → qa → review | Mac | M | A78 |
| S4a | Mac spike: process tap + aggregate device + detection under the real signed app | backend-dev (Swift) | Mac | S | A79 |
| S4b | Mac detection + prompt + consent + recording + upload + recovery | backend-dev (Swift) / frontend-dev (Swift UI) → qa → review; reinstall the Mac app | Mac | L | A79 |
| S4c | Mac Apple Calendar (EventKit) | backend-dev (Swift) → qa → review | Mac | S | A78 |
| S5 | Web: meeting header, Action items tab, History filter, Connections ICS card, web recorder event link | frontend-dev → qa → review | Mac | M | A51, A78 |
| S6 | Document prompt wording (title/date/attendees/silent/owners) — owner approves the diff | backend-dev → owner | Mac | S | A51 |
| S7 | Transcript-file import (M0) + name mapping; chip mapping **needs P4** | backend-dev + frontend-dev → qa → review | Mac | M | A50 |
| S8 | Microsoft 365: device code, calendar, Teams attendance/transcript/recording (M1) | backend-dev + frontend-dev → qa → review; **owner registers the Entra app + admin consent** | Mac | L | A49, A50, A78 |
| S9 | Google: loopback/paste OAuth, Calendar, Meet REST + Drive (M2) | backend-dev + frontend-dev → qa → review; **owner creates the Cloud project + Internal consent screen** | Mac | L | A48, A50, A78 |
| S10 | Linux detection + recording + prompt (GTK) | LAPTOP-B, after the owner's go — **LAPTOP REQUIRED** (PipeWire, KDE, real Teams/Meet call on Linux) | laptop | M | A79 |
| S11 | End-to-end QA with real calls (owner test batch), README + tracker + HANDOFF | qa-engineer, tech-lead | Mac + **LAPTOP REQUIRED** for Linux | S | all |

Use **tech-lead** to run S2–S9 as one phase. Each stage: commit → `make redeploy-app` → `make verify-live`; Mac app
reinstalled after verified `dictate/mac` changes.

### Tests

- **Unit (app, Docker `make test`):** `meeting` JSON validation (limits, control chars), `file_others` merge, matching
  scores (overlap, platform, margin, ties), ICS parsing incl. recurrence/time zones/all-day/cancelled, VTT/DOCX/TXT
  transcript parsers, offset estimation + speaker vote (synthetic segments), action-item table parser and attendee
  name match, dedupe on re-extract, token never in any response (`key_hint` rule), cloud refusal for `source=meeting`.
- **Integration (Docker):** fake servers next to `fake_lmstudio_server.py` — `fake_ics_server.py` (serves fixtures,
  304/ETag, 404, oversized, non-ICS), `fake_oauth.py` (Google auth/token with PKCE+state checks; Microsoft
  devicecode/token with `authorization_pending` → success, `expired_token`, `access_denied`, refresh rotation and
  `invalid_grant` → `reauth`), `fake_graph.py` (calendarView, onlineMeetings by joinWebUrl, attendanceReports,
  transcripts VTT, recordings), `fake_meet.py` (conferenceRecords, participants, transcripts/entries, Drive file).
  All bound to the test network via the `*_BASE` overrides; **no real provider is ever called** and no owner key is
  used. Upload → job → meeting → matching → action items → documents with the **fake** text provider.
- **Fixtures:** invented names (`Alex Example`, `Sam Sample`), `example.com` emails, synthetic or license-free audio;
  a two-channel fixture built from the existing test audio. No real meeting content.
- **Mac (`dictate/mac/test.sh`):** `Meeting.swift` state machine from `dictate/testdata/meeting.json`; fake
  `MeetingWatcher` / `CallRecorder` in `DeviceFakes.swift`; `FakeApp.swift` asserts upload fields, Retry with the
  same `call_id`, recovery after restart, consent gating. Device check (`SelfTest.swift`): tap opens, both channels
  have signal with a local test tone, permission states reported.
- **Linux (LAPTOP-B):** the same vectors in `test_shared_vectors.py`; parsing of recorded `pactl` JSON samples.
- **Web (vitest + Playwright in `whisper-asr-tools`):** header, Action items tab interactions, assignee picker,
  Connections flows against stubbed routes; captures at 2560×1440 and 390×844.
- **E2E / owner batch:** a real Teams call and a real Meet call on the Mac with headphones and on speakers; Linux the
  same (LAPTOP REQUIRED); one ICS, one Microsoft, one Google account connected by the owner on his machine (real ids
  entered there, never committed).

### Risks and trade-offs

1. **Process-tap API with the swiftc-only build** on macOS 27 is unproven here → S4a spike before any UI work;
   fallback ScreenCaptureKit (heavier permission) only if the spike fails.
2. **No preflight for System Audio Recording**: a denial looks like silence → silent-Others detection + named fix;
   risk of a whole call recorded without the far side if the owner ignores it.
3. **Echo on speakers** duplicates Others into You until P4's echo removal (A59).
4. **Browser false positives** → debounce, per-app Never, event-enriched wording; never auto-record.
5. **Consent and law** vary by place; the app shows the notice but cannot enforce it (owner question 5).
6. **Google OAuth from a LAN/Docker app**: loopback redirect works only on the app's machine; the paste fallback is
   clunky; device flow is not allowed for Calendar.
7. **Graph/Meet limits**: artefacts only for organised meetings with transcription on; admin consent; scopes may be
   restricted by tenant policy → M0 manual import is the always-available path.
8. **Tokens and emails in SQLite in clear**, like provider keys today; the DB volume is the boundary. Encrypting at
   rest is a separate, cross-cutting item (rejected for P5 to stay consistent).
9. **Dependence on P4/P9**: interfaces defined here; S7 chip mapping and the `notes` extract path wait for them.
10. **Disk use** ≈ 230 MB/h of WAV parts until upload (rejected AAC: not crash-safe while writing; rejected FLAC-in-CAF
    for now: more code for a temporary file).
11. **Sanitisation**: real calendar data will exist on the owner's machines; tests and captures use sample data only;
    capture scripts must not read `/api/calendar/*` from the live app.
Rejected alternatives: bots/meeting SDKs (owner); webhooks (public endpoint); a separate macOS helper app (owner, 9 Nov:
the dictation mini app is the entry point); syncing Apple Calendar to the server (unneeded data leaving the Mac).

---

## 10. Owner questions (recommendations in brackets)

1. Prompt trigger: mic in use by a meeting app (≥ 8 s), with the calendar only enriching it; detection on by default
   with an off switch? **[Yes to both; calendar alone never prompts.]**
2. App list: Zoom, Teams, Webex, FaceTime, Slack, Discord, WhatsApp and the browsers (for Meet/Teams web)? **[Yes, with
   "Never for this app" on each prompt.]**
3. Call audio: only the meeting app's sound, or everything the Mac plays except Whisper Dictate? **[The meeting app's
   sound; everything as the fallback.]**
4. When the call ends: ask "Stop recording?" after 30 s and stop on its own after 2 min? **[Yes.]**
5. Consent: one-time "I understand" (shared with P9) plus a short reminder on every prompt; nothing announced in the
   call? **[Yes.]**
6. May meeting recordings ever go to a cloud worker (P6)? **[No, local only; a per-run override can come later.]**
7. Build order: ICS + Apple Calendar + "Record this call?" first, then Microsoft 365/Teams, then Google/Meet? **[Yes.]**
8. ICS on a home-network server (not public internet): allow, or public addresses only like link import? **[Public
   only for now.]**
9. Store attendee emails (local only, used for matching; documents show names only)? **[Yes.]**
10. Meet/Teams: attach attendance + named transcript to your own recording, and import the platform recording only
    when you ask (no auto-import yet)? Accept that this works only for meetings you organised with transcription on?
    **[Yes; manual file import covers the rest.]**
11. Action items: assignee = an attendee, Me or Unassigned (add a missing person as an attendee), optional due date?
    **[Yes.]**
12. Recording file on the Mac: uncompressed parts (~230 MB per hour, crash-safe), deleted after upload? **[Yes.]**
13. Live transcription while a mini-app call recording runs? **[Not in P5; later item.]**

**Needs you before S8/S9:** register the Entra app (device-code public client, the delegated scopes in §5, admin
consent) and create the Google Cloud project (Calendar, Meet REST, Drive APIs; Internal consent screen; Desktop OAuth
client). Enter the ids on each machine's `.env`; never commit them.
