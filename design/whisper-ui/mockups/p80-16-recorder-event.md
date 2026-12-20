# #80-16 — Web recorder: "Link to a calendar event" (P5)

Plan `docs/plans/P5-MEETINGS-PLAN.md` §8 Console ("Web recorder: 'Link to a calendar event' when an event is happening now").
Backend built: `GET /api/calendar/now?margin_min=5` → `{items: CalendarEvent[]}`; upload `POST /api/jobs` with
`source=meeting` + `meeting={event:{…}}`. Prototype `changes/80-16-recorder-event.js`, captures
`tools/p80-16-review.cjs` → `review-out/p80/p80-16*`. Data is **[sample]**. **Option A approved (owner, 16 Nov)** and built (`web/src/components/EventLink.tsx`); a recovered take does not keep the link (open question 2: rely on 80-10 B).

## Purpose
You start a recording on the Transcribe page while a meeting is on. One click attaches the meeting's title and
invitees, so the job opens with the Meeting box (80-10 B) already filled. No event now = nothing changes.

## Options
- **A (recommended): a strip above Record**, same look as the existing `.ntgt` "Goes into note" strip (#82-2):
  calendar icon · **Q4 launch sync** · now, 10:00–10:45 / `Teams · Work calendar · 5 invited` · `[Link]`.
  It stays visible while recording, under the timer, so you can link until you press Stop.
  Why: it shows at the moment it matters, one click, it reuses a pattern the console already has, and nothing appears when there's no event.
- **B: a "Calendar event" picker in Options** (first row) + `Event: Q4 launch sync` at the end of the summary line.
  It's quiet, but it's hidden behind Options (closed by default), so most people would never see it. It also adds another row to a long drawer.

## States (A)
| State | Shows |
|---|---|
| No event now / calendars not set up / request fails | nothing (= today) |
| One event in progress | title · now, start–end / platform · calendar · N invited · **Link** |
| Starts within 5 min | title · starts in 4 min / … · **Link** |
| Two or more overlap | **2 events now** / titles · **Link ▾** → menu (title / time · platform · calendar), pick one |
| Linked | strip outlined in primary, `Linked to **title**` / time · platform · its title and N invitees go with this recording · **✕ Unlink** |
| Recording | the same strip under the timer row, all states as above |
After Stop the strip is gone. The link is per take; a new take starts unlinked. Changing it later = the job page Meeting box (80-10 B: Change event / Unlink).

## Behaviour
- Fetch `GET /api/calendar/now?margin_min=5` when the Transcribe card mounts and when a recording starts; refresh every 60 s while the page is visible (shortcut: polling, no SSE topic for the event cache).
- Upload: linked → `source=meeting`, `meeting={event:{account_id, uid, starts_at, ends_at, title, attendees}}` (the fields `/now` returned). Not linked → the same as today (`source=record`).
- Upload failure keeps the link with the recovered take (the backup meta stores the event) — or drop it and rely on 80-10 B "Link to an event…" (see open question 2).
- Never auto-links (the owner clicks Link).

## Layout
- Desktop: strip `width: min(560px, 100%)`, centred in the drop zone above the Record row; the drop zone grows (`height: auto`) when the strip is there. In the recorder: full width under `.rec-top`.
- Phone (≤ 700 px): the button wraps under the text, indented to the text, 44 px tall; the Link ▾ menu is full strip width.

## Copy
`Link` · `Link ▾` · `Unlink` · `now, 10:00–10:45` · `starts in 4 min` · `2 events now` · `Linked to <title>` · `its title and 5 invitees go with this recording`.

## Accessibility
Strip `role="status"` (announced once when it appears); Link is a real button; Unlink has `aria-label="Unlink <title>"`;
Link ▾ `aria-haspopup="menu"` + the existing `.menu` keyboard behaviour (arrows, Esc returns focus); linked state isn't shown by colour alone (the text says "Linked to"); tokens `--primary-soft` / `--primary` pass AA in both themes (same as `.ntgt`).

## Build checklist (frontend-dev, after approval)
1. `api/client.ts`: `calendarNow()` → `/api/calendar/now?margin_min=5`; type `CalendarEvent` in `api/types.ts`.
2. A small `EventLink` component in `NewTranscription.tsx` (or its own file) rendered in the idle `.dz` before `.row.acts-r` and in `RecorderPanel` after `.rec-top`; reuse `.ntgt`, `.btn sm`, `.menu`. Add `.ntgt.on` and `.dz:has(.ntgt)` height rule to `styles.css`.
3. Linked event lives in the recorder context (survives page changes during a recording, like the note target); `startUpload` passes `source: "meeting"` + `meeting` JSON when set; `lib/upload` adds the form fields.
4. Tests: none → nothing rendered; one → Link sets it, Unlink clears it; two → menu picks one; upload sends `source=meeting` + event only when linked; `/now` 4xx/5xx → nothing shown; a new take starts unlinked.
5. Mock: `web/mock/server.ts` answers `/api/calendar/now` (empty by default, `&cal=one|two` review hook).
