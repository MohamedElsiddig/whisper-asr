# #80 — P5 Meet and Teams (calls, calendars, attendees, action items) — spec + build checklist

Design only: no `web/`, `app/` or `dictate/` change; nothing built or committed. Plan: `docs/plans/P5-MEETINGS-PLAN.md` (owner
answers 10 Nov: 1–5, 7, 10–12 as recommended; **6 cloud allowed** with the cloud note; **8 public and home-network ICS
links** (home-network only for links the owner adds); **9 attendee emails kept locally**; **10** attendees from the matched
event; **11** assignee = attendee / Me / Unassigned + optional due; **13 Live transcription during a mini-app call recording
is in P5**). Consent = P9's one-time notice (#79) — wording there wins.

Prototype `changes/80-meetings.js` (console 80-7..80-15), captures `review-out/p80/` (`tools/p80-review.cjs` console,
`tools/p80-mac.cjs` Mac, sample `tools/p80-sample.cjs`, probes `tools/p80-probe.cjs`, `tools/p80-dom.cjs`).
Console base = the current web source (#71 d + #72–#76 built; #77's console parts are not on these pages) in a
`VITE_MOCK=1` Vite in Docker (`p80-mockvite`, host port 5180), read-only, 2560×1440 + 390×844, 2×, light + dark.
The meeting job is the mock's two-channel call job given an English [sample] meeting (14 lines, 38:38).
Mac CURRENT = the installed app's renders (`--render-p58` Permissions / Recording, `--render-p75` menu, `--render-ui` 55b
pill + 55d icon, `--render-p76` live pill) in `review-out/p80/src/`; the approved #77 sidebar (Server after General) is
drawn on both sides of every Settings image. NEW = only the named part drawn (Inter for SF Pro, colours from the renders).
Every title, person, email, address, app sound and timing is **[sample]** (`Q4 launch sync`, Alex Example, Sam Sample,
Riley Test, Jordan Demo, Morgan Mock, `@example.com`, `calendar.example.com`, `192.168.1.50`). Each image shows only its
own change on today's base.
**Owner, 11 Nov: 80-10 = B and 78-1 = C** — the job-page images (80-11, 80-12, 80-13, 80-15) were re-captured with the Meeting box and the chat bubbles on
both sides (`p80-review.cjs` `base80` + `p78`; the bubbles come from `changes/78-speakers.js`). Build 80-10 as B, not A.

## 1. Who and what

The owner is on a Teams / Meet / Zoom call on the Mac mini. At a glance he must see: **is this call being recorded** (and
that nothing records unless he said so) · **are both sides being heard** (You / Others) · **what happens when the call
ends**. Afterwards, in the console: **which meeting this was, who was there, who said what, who does what by when**.
Secondary: calendar set-up, permissions, imports, cloud routing details.

## 2. Changes (one image set each) — recommended review order

| # | Change | Where | Options (rec.) | Effort · impact |
|---|---|---|---|---|
| 80-1 | **“Record this call?”** prompt + 7 states (Teams+event, Meet in a browser, browser with no event, ⋯ Not this call / Never for <app> / Settings, cloud note, first time → notice, manual Record a Call) | Mac | **A** panel under the menu-bar icon · B notification · C red dot + menu item | M · high |
| 80-2 | **One-time recording notice** (P9 #79 text) + reminder line on every prompt | Mac | **A** the prompt turns into the notice · B separate alert | S · high |
| 80-3 | **Recording in progress**: timer, You/Others meters, Mark, Stop, live words (#76 two-line pill) + 10 states (paused for Home Assistant, mark, quiet mic, Others silent → Fix, Call ended? → auto-stop 2 min, uploading, transcribing, upload failed) | Mac pill | **A** the pill · B menu-bar timer + menu only | M · high |
| 80-4 | **Menu**: Record a Call, ✓ Ask to Record Calls, recording state, Calls Not Uploaded (n) › Retry / Show in Finder / Delete | Mac menu | — | S · medium |
| 80-5 | **Permissions**: “For calls” group — System Audio Recording (not asked / allowed / Others were silent → Open System Settings) + Calendars (Off / allowed / not allowed) | Mac Settings | — | S · high |
| 80-6 | **Settings → Calls**: Ask to record calls, Call audio (Only the meeting app / Everything this Mac plays), Live words, When the call ends, Meeting apps list with per-app switch (Never = off), Apple Calendar, Console calendars ↗ | Mac Settings | **A** own Calls page after Recording · B a Calls group in Recording | M · medium |
| 80-7 | **Dictation card “Calls” row** + System Audio Recording under Permissions (on / off / Others silent / older app) | console · Dictation | — | S · medium |
| 80-8 | **Connections → Calendars** tile + section: Microsoft 365, ICS links (Internet / Home network chip), Apple Calendar (from the Mac), Google; add-link form with the home-network line and the not-a-calendar error; empty state | console · Connections | — | M · high |
| 80-9 | **Sign-in flows**: Microsoft device code, signed in (+ Teams needs admin OK), Teams admin-approval steps, Google waiting, Google paste-the-address fallback, Sign in again | console · Connections | — | M · medium |
| 80-10 | **Meeting on the job page**: event title as the heading, time + platform in the meta line, attendee strip (talk time, silent, declined, + Add), “Work calendar · matched automatically · Change event”; states suggested (pick one of 2), none (Link to an event…), add attendee | console · job | **A** title + strip in the header · B a Meeting box | M · high |
| 80-11 | **Attendee names → speakers** (with P4): review panel (You, Speaker 1 → Alex Example *Sure 78 %*, Speaker 2 → Sam Sample, Speaker 3 *Not sure* → Choose…), Apply 2 names, Applied + Undo; without P4 a “likely Alex Example” hint on Others lines | console · job | **A** panel at the top of Transcript · B in P4's Speakers tab | M · high |
| 80-12 | **Import the meeting's transcript**: entry strip, file dialog (.vtt / .docx / .txt, 10 MB), found 4 names lined up +38 s → Review names, no names, later: straight from Teams (organiser only) | console · job | — | M · medium |
| 80-13 | **Action items tab** (count badge): Get from Meeting notes, Add item, rows with assignee pill, due, ▶ time ref, ⋯; 1 done collapsed; assignee picker (Me, attendees, Unassigned · said “Morgan”, + Add Morgan as an attendee…); empty with / without Meeting notes | console · job | **A** checklist · B table | M · high |
| 80-14 | **History**: meeting title on the row (file name under it), “Teams · 5 attendees · 4 open action items”, Source **Meeting** (+ filter option) | console · History | — | S · medium |
| 80-15 | **Cloud note on a meeting job**: “Transcribed by Groq (cloud). The call audio left this machine. Attendee names, emails and the calendar stayed here.” + Run on This Mac | console · job | — | S · medium |

Order: 80-1 → 80-2 → 80-3 → 80-4 → 80-5 → 80-6 → 80-10 → 80-13 → 80-8 → 80-9 → 80-11 → 80-12 → 80-14 → 80-7 → 80-15
(the moment of recording first, then what the owner sees afterwards, then set-up, then the small edges).

## 3. Mac

### 80-1 “Record this call?” (A recommended)

| | **A · panel under the icon** | B · notification | C · dot + menu item |
|---|---|---|---|
| New permission | none | Notifications | none |
| Seen while in a call | yes, top-right, 340 pt | yes, but Focus modes hide it | only if you look at the menu bar |
| Fits the consent step (80-2 A) | yes, it grows in place | no, needs a second window | no |
| Same look as the pill | yes | no | — |

Panel: 340 pt wide, 18 pt radius, the pill's background and rim. App glyph 34 pt (generic coloured icon, never a vendor
logo) · **Record this call?** 14 pt semibold · line 2 `Microsoft Teams · Q4 launch sync · 10:00–10:45` 11.5 pt · ⓘ
`Let everyone know you're recording.` · buttons `⋯` `Not now` **`● Record`** (default, Return) · a 2 pt drain line for
the 30 s before it closes (= Not now). ⋯ menu: Not This Call · Never for <app> · Calls Settings…. Esc = Not now.
Rules (plan §2.3): mic held ≥ 8 s by an enabled app; never while dictating or recording; one prompt per mic session;
a browser without an event says `Google Chrome is using the microphone`; the event only enriches. With a cloud default
worker: the amber `Groq (cloud) transcribes it — the call audio leaves this Mac.` line (owner 6). First time ever the
button reads `Record…` and opens 80-2. VoiceOver: the panel is an alert-like window with its title as the label; focus
lands on Record.

### 80-2 notice (A recommended)
The panel grows (same window) into **Before you record other people** + two short paragraphs (P9 #79 text) + `Cancel` /
**`● I understand · Record`**. `POST /api/consent {acknowledged: true, client: "mac"}`; from then on only the reminder line.
B = a separate 400 pt alert (77-9 style) then the prompt again: one more click and one more window.

### 80-3 recording (A recommended)
The 300 pt pill (55b metrics) stays up: glyph = two level meters (dark You / blue Others), `12:04 · Call`,
`Q4 launch sync · Teams`, a 30 pt ⚑ Mark button, the red Stop. Live words on → #76-1 A's two-line pill with `Others` /
`You` labels (settled words normal, changing words dim). States in `p80-3S-*`. `Call ended?` appears when the meeting app
released the mic for 30 s: `Keep` / **`Stop`**, the drain shows the 2 min until auto-stop. `Others are silent` after
≥ 20 s of silence on R while the app plays audio: **Fix** opens Privacy & Security → Screen & System Audio Recording.
B (menu-bar timer only) is quieter but hides the silent-Others and call-ended moments.

### 80-4 menu · 80-5 permissions · 80-6 settings
As the table. Menu: `Record a Call` + `✓ Ask to Record Calls` after Ask Assistant; while recording the header
`● Recording call · 12:04` + event line, `Add Mark`, `✓ Show Live Words`, `Stop Recording Call`, dictation items disabled;
`Calls Not Uploaded (1) ›` only when a call is waiting. No “Recent calls” list (the console has them). Permissions: a
“For calls” group after the existing one. Calls page (A): four groups; WhatsApp shown off = “never — from a prompt”.

## 4. Console

- **80-7** Dictation card: `Calls` row after Live preview, read-only pill (`On` / `Off` / `Others silent` / `Not in this
  version`) + one line + How this works; a fourth `System Audio Recording` line under Permissions (from
  `permissions.json system_audio`).
- **80-8 / 80-9** Connections gets a third tile **Calendars** (`● 4 connected` · `Work · Personal · Family · Apple`).
  Card header: `Calendars` + note + **Add calendar link** (one primary). Groups Connected / Sign in / On the Mac. Each
  account row: logo square, name + status chip, one line (kind · account hint · masked URL · `Internet` / `Home network`
  chip · last sync), Sync now / Disconnect. Home-network link: the form shows “Home-network address. This machine will
  fetch it on your network — only this link, because you added it. Other private addresses stay blocked.” and the button
  reads **Add home-network link**. Sign-in boxes open inside the card above the groups.
- **80-10 A**: the header's `h2` = event title (file name in `title`), meta line gains `📅 Tue 10 Nov 10:00–10:45 · Teams`,
  a full-width strip (the `.qline` pattern) `ATTENDEES` + chips (avatar initials, name, talk time / silent / declined) +
  `+ Add` and, right, `Work calendar · matched automatically · Change event`. Suggested = an amber box under the header
  with radio cards and **Link this event** / Not a meeting.
- **80-11 A**: a blue strip under the toolbar; rows `chip → picker · confidence`; **Apply N names** writes through P4's
  `PATCH …/speakers/{key}`; Undo after. Without P4 the per-line hint `likely Alex Example`.
- **80-12**: the entry strip sits in the same place (only one strip at a time; names review wins once a file is in).
- **80-13 A**: tab `Action items 4` right after Transcript; header Get from Meeting notes / **Add item**; row = checkbox,
  text, assignee pill, due chip (or `+ Due date`), `▶ 12:40` jumps the player, ⋯ (Edit, Delete). Done collapse `▸ 1 done`.
- **80-14**: title in the File column, `Teams · 5 attendees · 4 open action items · call-….wav` under it, Source `Meeting`.
- **80-15**: an amber strip under the header (the `.p57-strip` place) when a meeting job ran on a cloud worker.

States: loading = today's skeletons; errors = the card's `.hint` red line + Try again (#71-11); live updates through the
change feed (`meetings`, `meeting_attendees`, `action_items`, `calendar_accounts` topics, #69).

## 5. Accessibility

Contrast: chips use `--text` on `--inset`, statuses `--green-ink` / `--amber` on their soft fills (≥ 4.5:1, 34d rule);
avatars carry initials, never colour alone; declined = strike-through **and** the word; confidence = the word *Sure* /
*Not sure* and a percent. Every button ≥ 32 px desktop, 44 px at ≤ 700 px. Radio cards are `role=radio` in a
`radiogroup`; the assignee picker is a listbox with arrow keys; the device code has an `aria-label` spelling it. Mac: all
controls reachable by keyboard; the prompt's Record is the default button; Esc = Not now; VoiceOver reads the event line.

## 6. Build checklist

**Console (frontend-dev):**
1. `lib/systemSections.ts`: `calendars` section in Connections (after LM Studio proxy). `components/Calendars.tsx`:
   accounts list, add-ICS form (private address → home-network confirmation, `POST /api/calendars {kind:"ics", url,
   allow_private: true}`), Microsoft device-code box (poll `GET /api/calendars/flows/{id}` 5 s), Google start + paste
   fallback, Sync now / Disconnect (confirm), reauth state, Teams admin-consent box.
2. `components/MeetingHeader.tsx` in `JobHeader`: title, meta, attendee strip, Change event (event picker from
   `GET /api/calendar/events`), suggested box, add/edit attendee popover (`POST/PATCH/DELETE …/meeting/attendees`).
3. `JOB_TABS` += `actions` after `transcript`; `components/ActionItems.tsx` (A): list, add, edit, done collapse,
   assignee listbox, due date input, time ref → player seek, Get from Meeting notes (`POST …/action-items/extract`).
4. Names review strip (80-11 A) + per-line hints without P4; Import transcript strip + dialog (80-12).
5. History: title + sub line, `source=meeting` label and filter; Dictation card Calls row + permission line; cloud note.
6. Tests (vitest in `node:22.23.4`): each state from mocked routes; 390 px no overflow; no email in any rendered text
   except the account hint; tokens never in DOM.

**Mac (backend-dev Swift):** `MeetingWatcher`, `Meeting` state machine, `CallRecorder`, `AppleCalendar` as plan §7.8;
`PromptPanel` (80-1 A + 80-2 A), call pill states (80-3 A), menu items (80-4), Permissions group (80-5), Calls page (80-6
A); `--render-p80` mode rendering every state above (light/dark, 2×) for the post-build check.

**Linux (LAPTOP-B, later):** the same prompt / pill / Calls page in GTK from these images (parity rule).

## 7. Re-running the captures

```sh
docker run -d --name p80-mockvite -p 127.0.0.1:5180:5174 -v "$PWD/web:/web:ro" -v p80-web-nm:/web/node_modules -w /web node:22.23.4 \
  sh -c "cp -r /web /tmp/w; cd /tmp/w && rm -rf node_modules && npm ci --no-audit --no-fund && VITE_MOCK=1 npx vite --host 0.0.0.0 --port 5174 --strictPort"
IP=$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' p80-mockvite)
APP_URL=http://$IP:5174 design/whisper-ui/tools/run.sh p80-review.cjs            # ONLY=10,13 · THEME=light
A="$HOME/Applications/Whisper Dictate.app/Contents/MacOS/WhisperDictate"
"$A" --render-ui <d>; "$A" --render-p58 <d>; "$A" --render-p75 <d>; "$A" --render-p76 <d>   # copy the files listed in review-out/p80/src/
APP_URL=http://$IP:5174 design/whisper-ui/tools/run.sh p80-mac.cjs               # ONLY=1,3 · THEME=dark
docker rm -f p80-mockvite && docker volume rm p80-web-nm
```
