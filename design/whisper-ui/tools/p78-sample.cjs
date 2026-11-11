/**
 * #78 Speakers — [sample] data for the console captures. Everything here is invented for the review: the names
 * (Sara, Nadia, Omar, Lina), the lines (a community-garden committee meeting and a short supplier call), the
 * scores, talk times, voiceprints and Home Assistant requests. Nothing comes from the owner's recordings,
 * machines or meetings. Placeholders only (192.168.1.x).
 *
 * The two mock jobs the VITE_MOCK preview already serves are reused (ids 01JMOCKCONV, 01JMOCKCALL); the capture
 * script swaps their segments for these lines, so every other field (worker, model, dates) stays the preview's.
 */

/** Mono upload, 5:12, three people. `k` is the diarized speaker key (proposed `segments.speaker_key`). */
const MEETING_LINES = [
  ["s1", "Okay, let's start. The main thing today is the spring planting schedule."],
  ["s1", "We have six weekends before the end of April, so we need to decide the order."],
  ["s2", "I've drafted a plan for the north beds. Tomatoes first, then the beans in mid-April."],
  ["s2", "The herbs can go in any time, they don't need the warmer soil."],
  ["s1", "Good. Do we have enough volunteers for the first weekend?"],
  ["s3", "I can bring four people on Saturday, but Sunday is harder for us."],
  ["s3", "Most of them have family plans on Sundays."],
  ["s2", "Then let's do the heavy digging on Saturday and keep Sunday for watering."],
  ["s1", "Agreed. Who is ordering the compost?"],
  ["s3", "I'll order it this week. The supplier needs three days for delivery."],
  ["s1", "Please send me the invoice, I'll pay it from the club account."],
  ["s2", "One more thing — the water tap near the gate is still leaking."],
  ["s1", "Again? I thought it was fixed last month."],
  ["s3", "It was, but the washer went again. I'll call the plumber tomorrow morning."],
  ["s2", "Can you ask him to look at the shed door too? It doesn't close properly."],
  ["s3", "Sure, I'll add it to the list."],
  ["s1", "Next item: the open day. We said the second Saturday of May."],
  ["s2", "I can make the posters if someone prints them."],
  ["s3", "The library prints for free for community groups, I'll ask them."],
  ["s1", "Perfect. Let's put the posters up two weeks before."],
  ["s2", "I'll have a draft ready by Friday."],
  ["s1", "Great. Let's meet again next Thursday at six. Thanks, everyone."],
];
const MEETING_SEC = 312.4;

function meetingSegments() {
  const step = (MEETING_SEC - 2) / MEETING_LINES.length;
  return MEETING_LINES.map(([k, text], i) => {
    const start = +(i * step).toFixed(2);
    return { idx: i, start, end: +(start + step - 0.6).toFixed(2), text, speaker: null, k };
  });
}

/**
 * Two-channel call, 1:36. `speaker` is today's channel (you/others); `k` is the proposed diarized key on the
 * Others lane (o1, o2); `echo: true` marks a mic-lane line that is the call's own sound coming back (A59).
 */
const CALL_LINES = [
  [0.0, 4.6, "others", "o1", "Hi, can you hear me? I'm in the car, so it may be a bit noisy."],
  [5.1, 8.4, "you", "you", "Yes, loud and clear. Is Lina joining too?"],
  [9.0, 11.2, "others", "o2", "I'm here, sorry — I was on mute."],
  [10.4, 12.0, "you", "you", "I'm here, sorry, I was on mute.", true],
  [14.0, 18.2, "others", "o1", "Good. Let's go through the delivery dates for the new chairs."],
  [15.2, 17.6, "you", "you", "the delivery dates for the new chairs", true],
  [19.0, 23.4, "you", "you", "The supplier said the twenty-fourth at the earliest."],
  [24.0, 28.5, "others", "o2", "Then we should move the opening to the first of December."],
  [25.1, 27.9, "you", "you", "move the opening to the first of December.", true],
  [30.0, 35.2, "others", "o1", "I'd rather keep the date and borrow chairs for the first week."],
  [36.0, 41.1, "you", "you", "That could work. I'll ask the school if they can lend us forty."],
  [42.0, 46.0, "others", "o2", "Send me their contact, I'll arrange the van."],
  [47.0, 50.4, "you", "you", "Will do. Anything else before we hang up?"],
  [51.0, 54.0, "others", "o1", "No, that's all. Thanks both."],
];
const CALL_SEC = 96.0;
function callSegments() {
  return CALL_LINES.map(([start, end, speaker, k, text, echo], idx) => ({ idx, start, end, text, speaker, k, echo: !!echo }));
}

/** Speakers in the meeting, as the proposed `JobSpeaker` (slot = colour slot = ordinal). */
const MEETING_SPEAKERS = {
  // the "names known" state used by most NEW columns
  named: [
    { key: "s1", ordinal: 1, name: "Sara", person: "Sara", match: "auto", score: 0.86, me: false },
    { key: "s2", ordinal: 2, name: "You", person: "You", match: "auto", score: 0.91, me: true },
    { key: "s3", ordinal: 3, name: "Speaker 3", person: null, match: null, score: null, me: false },
  ],
  // nothing recognised (no voices remembered yet)
  plain: [
    { key: "s1", ordinal: 1, name: "Speaker 1", person: null, match: null, score: null, me: false },
    { key: "s2", ordinal: 2, name: "Speaker 2", person: null, match: null, score: null, me: false },
    { key: "s3", ordinal: 3, name: "Speaker 3", person: null, match: null, score: null, me: false },
  ],
};

/** Calls: You stays fixed; Others is split. Two naming options for unnamed people (plan §6 open question). */
const CALL_SPEAKERS = {
  speakerN: [
    { key: "you", ordinal: 0, name: "You", me: true },
    { key: "o1", ordinal: 1, name: "Speaker 1" },
    { key: "o2", ordinal: 2, name: "Speaker 2" },
  ],
  othersN: [
    { key: "you", ordinal: 0, name: "You", me: true },
    { key: "o1", ordinal: 1, name: "Others 1" },
    { key: "o2", ordinal: 2, name: "Others 2" },
  ],
  named: [
    { key: "you", ordinal: 0, name: "You", me: true },
    { key: "o1", ordinal: 1, name: "Omar", person: "Omar", match: "auto", score: 0.83 },
    { key: "o2", ordinal: 2, name: "Lina", person: "Lina", match: "manual" },
  ],
};

/** People & voices (proposed `Person`). Counts are what the list and "Forget all voices" show. */
const PEOPLE = [
  { id: "p-me", name: "You", me: true, recognise: true, ha: true, consent: "2 Nov", recordings: 14,
    prints: [{ src: "Voice sample · recorded here", date: "2 Nov", sec: 31 }, { src: "conversation.m4a", date: "4 Nov", sec: 96 }] },
  { id: "p-sara", name: "Sara", recognise: true, ha: true, consent: "4 Nov", recordings: 6,
    prints: [{ src: "conversation.m4a", date: "4 Nov", sec: 142 }] },
  { id: "p-omar", name: "Omar", recognise: true, ha: false, consent: "6 Nov", recordings: 3,
    prints: [{ src: "call-2026-11-06.webm", date: "6 Nov", sec: 58 }] },
  { id: "p-lina", name: "Lina", recognise: false, ha: false, consent: null, recordings: 2, prints: [] },
];
const VOICE_COUNTS = { voiceprints: 4, recordings: 23 };

/** Dictionary terms for the Dictionary tab (today's GET /api/vocabulary shape). */
const VOCAB = {
  on: true,
  budget: 600,
  terms: [
    { id: "v1", term: "Whisper ASR", kind: null, lang: null, enabled: true, source: "manual" },
    { id: "v2", term: "community garden", kind: null, lang: "en", enabled: true, source: "manual" },
    { id: "v3", term: "Sara", kind: "person", lang: null, enabled: true, source: "manual" },
    { id: "v4", term: "Omar", kind: "person", lang: null, enabled: true, source: "manual" },
    { id: "v5", term: "compost", kind: null, lang: "en", enabled: true, source: "manual" },
  ],
};

/** POST /api/search answer for `#/history?q=Saturday` (today's SearchResponse shape): three lines, three speakers. */
function search(conv) {
  const m = meetingSegments();
  const hit = (seg) => ({ job_id: conv.id, filename: conv.filename, created_at: conv.created_at, language: "en", model: "turbo", audio_sec: MEETING_SEC, start: seg.start, idx: seg.idx,
    speaker: null, snippet: seg.text.replace(/Saturday/g, "<mark>Saturday</mark>"), score: -3.1, matched: 3 });
  return { hits: [hit(m[5]), hit(m[7]), hit(m[16])], total: 3, recordings: 1, by_meaning: 0, semantic: null, took_ms: 12, next_cursor: null };
}
/** Who said each of those hits (proposed `SearchHit.speaker_name`), same order. */
const SEARCH_SPEAKERS = [["Speaker 3", 3], ["You", 0], ["Sara", 1]];

/** Home Assistant (today's GET /api/wyoming shape, from tools/p68-built.cjs) with English [sample] requests. */
const ago = (s) => new Date(Date.now() - s * 1000).toISOString();
function wyoming() {
  const R = (o) => ({ peer: "192.168.1.20", language: "en", engine: "whisper", model: "turbo", worker: "This Mac", fallback_from: null, outcome: "ok", gpu: null, ...o });
  const recent = [
    R({ at: ago(40), audio_sec: 2.1, latency_ms: 640, chars: 26, heard: "Turn off the kitchen lights [sample]" }),
    R({ at: ago(300), peer: "192.168.1.21", audio_sec: 2.6, latency_ms: 710, chars: 32, heard: "What's the weather tomorrow? [sample]" }),
    R({ at: ago(1500), audio_sec: 3.4, latency_ms: 820, chars: 38, heard: "Play some music in the living room [sample]" }),
    R({ at: ago(3600), peer: "192.168.1.22", audio_sec: 1.4, latency_ms: 590, chars: 25, heard: "Set a timer for ten minutes [sample]" }),
  ];
  const L = (o) => ({ type: "stt", enabled: true, engine: "whisper", model: "turbo", worker_id: null, fallback_model: null, voice: null, allow: ["192.168.1.20", "192.168.1.21", "192.168.1.22"], allow_any: false,
    keep_in_history: false, vocabulary: true, state: "listening", reason: null, recent: [], engine_state: null, denied: 0, last_denied: null, created_at: ago(86400 * 9), updated_at: ago(86400 * 2), ...o });
  return {
    bind: "0.0.0.0", ports: { from: 10200, to: 10319 }, published: true, peer_visible: true, platform: "linux", warnings: [], limits: { max_listeners: 8 },
    reserved_ports: [1234, 9000, 9001, 10320, 10400], presets: [], ar_switch: null,
    listeners: [
      L({ id: "l-en", name: "Assist EN", port: 10300, language: "en", recent }),
      L({ id: "l-ar", name: "Assist AR", port: 10302, language: "ar", model: "large-v3", recent: [] }),
    ],
    engines: { tts: { paradee: { available: true, model_present: true, companion_up: true, loaded: true }, supertonic: { available: true, model_present: true, companion_up: true, supported: true, loaded: false } } },
  };
}
const WY_NETWORK = { state: "lan", bind: "0.0.0.0", bind_all: true, ports: { from: 10200, to: 10319 }, published: true, platform: "linux", peer_visible: true, helper: { online: true },
  addresses: [{ address: "192.168.1.50", iface: "wlan0", kind: "wifi", usable: true, reason: null, recommended: true }],
  default_ports: { from: 10310, to: 10319 }, reserved_ports: [], warnings: [], jobs_running: 0, action: null, pending: null, last_applied: null, fallback: null };
/** Who-is-speaking guesses for those four requests (proposed `WyRecentStt.speaker`), same order. */
const HA_SPEAKERS = [{ name: "Sara", score: 0.81 }, { name: "You", score: 0.88 }, { unsure: true }, null];

module.exports = { SEARCH_SPEAKERS, MEETING_SEC, meetingSegments, CALL_SEC, callSegments, MEETING_SPEAKERS, CALL_SPEAKERS, PEOPLE, VOICE_COUNTS, VOCAB, search, wyoming, WY_NETWORK, HA_SPEAKERS };
