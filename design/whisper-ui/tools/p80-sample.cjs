/**
 * #80 P5 Meet and Teams — [sample] data for the console captures. Everything here is invented for the review: the
 * meeting titles, the attendees (Alex Example, Sam Sample, Riley Test, Jordan Demo, Morgan Mock), the example.com
 * emails, the transcript lines, action items, calendar accounts and addresses (calendar.example.com, 192.168.1.50).
 * Nothing comes from the owner's machines or calendars. CURRENT and NEW get the same job: today's build simply shows
 * it as a two-channel "Call" recording.
 */
const MIN = 60_000;

const MEETING_JOB_ID = "01JMOCKCALL";
const LINES = [
  [0, 6, "others", "Okay, I think everyone's here. Let's start with the launch checklist."],
  [6, 14, "you", "Sure. I went through it last night, most of it is green now."],
  [14, 25, "others", "Great. What's still open on the venue for the customer preview?"],
  [25, 37, "you", "Nothing booked yet. I'll book the venue for the customer preview this week."],
  [37, 52, "others", "Perfect. Sam, can you check the pricing page copy with legal before Friday?"],
  [52, 60, "others", "Yes, I'll take that one."],
  [60, 74, "others", "And Alex, you were going to send the revised checklist to the whole team."],
  [74, 85, "others", "Right, I'll send the revised launch checklist on Friday."],
  [85, 99, "you", "Do we have the beta numbers? Morgan had them last week."],
  [99, 110, "others", "Not yet. Someone should ask Morgan about the beta numbers."],
  [110, 123, "you", "Riley, can you hear us? You're on mute, I think."],
  [123, 131, "others", "Let's move on, we can catch up with Riley later."],
  [131, 146, "you", "Last thing: I'll share this recording with Riley after the call."],
  [146, 158, "others", "Sounds good. Thanks everyone, same time next week."],
];
const scale = 2318 / 158;

function meetingJob(now = Date.now()) {
  const created = Date.parse("2026-11-10T10:02:04Z"); // fixed: the event is Tue 10 Nov 10:00–10:45 (captures run in UTC)
  const iso = (t) => new Date(t).toISOString();
  return {
    id: MEETING_JOB_ID, filename: "call-2026-11-10-100204.wav", source: "record", size_bytes: 74_176_000, audio_sec: 2318.4,
    language_req: "en", language: "en", language_source: "chosen", prompt: "", status: "done", progress: 1, eta_sec: null,
    chunks_done: 3, chunks_total: 3, queue_position: null, error: null,
    created_at: iso(created), started_at: iso(created + 2000), finished_at: iso(created + 2000 + 98_000), processing_sec: 98.2, speed_x: 23.6,
    segment_count: LINES.length, audio_available: true,
    documents: { status: "none", error: null, files: [], provider_label: null, model: null },
    segments: LINES.map(([s, e, sp, t], idx) => ({ idx, start: +(s * scale).toFixed(1), end: +(e * scale).toFixed(1), text: t, speaker: sp })),
    worker_id: "wk_mac", worker_label: "This Mac", channels: 2, model: "turbo",
  };
}
const secondMeeting = (now = Date.now()) => ({
  ...meetingJob(now), id: "01JMOCKMEET2", filename: "call-2026-11-09-150011.wav", audio_sec: 1874.2, segment_count: 211,
  created_at: "2026-11-09T15:00:11Z", segments: undefined, speed_x: 24.1,
});

/** The proposed Meeting object (P5 plan §7.1) for the sample job. */
const ATT = [
  { id: "at1", name: "Alex Example", email: "alex@example.com", is_self: false, is_organizer: true, response: "accepted", attended: true, talk_sec: 552, speaker: "Speaker 1" },
  { id: "at2", name: "Sam Sample", email: "sam@example.com", is_self: false, is_organizer: false, response: "accepted", attended: true, talk_sec: 400, speaker: "Speaker 2" },
  { id: "at0", name: "You", email: "owner@example.com", is_self: true, is_organizer: false, response: "accepted", attended: true, talk_sec: 725, speaker: "You" },
  { id: "at3", name: "Riley Test", email: "riley@example.com", is_self: false, is_organizer: false, response: "accepted", attended: true, talk_sec: 0, speaker: null },
  { id: "at4", name: "Jordan Demo", email: "jordan@example.com", is_self: false, is_organizer: false, response: "declined", attended: false, talk_sec: null, speaker: null },
];
const MEETING = { title: "Q4 launch sync", when: "Tue 10 Nov · 10:00–10:45", platform: "Microsoft Teams", account: "Work (Microsoft 365)", match: "auto" };
const CANDIDATES = [
  { title: "Q4 launch sync", when: "10:00–10:45", platform: "Teams", people: 5, overlap: "94 %", best: true },
  { title: "Design review", when: "10:30–11:00", platform: "Google Meet", people: 3, overlap: "38 %" },
];
const ITEMS = [
  { text: "Send the revised launch checklist to the team", who: "Alex Example", due: "Fri 13 Nov", t: "18:05", done: false, origin: "document" },
  { text: "Book the venue for the customer preview", who: "Me", due: "Tue 17 Nov", t: "6:06", done: false, origin: "document" },
  { text: "Check the pricing page copy with legal", who: "Sam Sample", due: "Fri 13 Nov", t: "9:02", done: false, origin: "document" },
  { text: "Ask Morgan about the beta numbers", who: null, said: "Morgan", due: null, t: "24:12", done: false, origin: "document" },
  { text: "Share the recording with Riley", who: "Me", due: null, t: "32:01", done: true, origin: "manual" },
];
const ACCOUNTS = [
  { kind: "microsoft", label: "Work", hint: "owner@example.com", status: "ok", sync: "4 min ago", events: 18, teams: "attendance + transcripts" },
  { kind: "ics", label: "Personal", hint: "https://calendar.example.com/…/basic.ics", status: "ok", sync: "12 min ago", events: 6, net: "public" },
  { kind: "ics", label: "Family (home server)", hint: "http://192.168.1.50:5232/…/family.ics", status: "ok", sync: "12 min ago", events: 3, net: "home" },
];
const DEVICE_CODE = { code: "F7KQ-2M9X", url: "https://microsoft.com/devicelogin" };

module.exports = { MIN, MEETING_JOB_ID, meetingJob, secondMeeting, ATT, MEETING, CANDIDATES, ITEMS, ACCOUNTS, DEVICE_CODE };
