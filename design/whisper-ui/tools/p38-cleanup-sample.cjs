/**
 * P3.8 · S5 (#37 Text model, #38 Clean up) — SAMPLE DATA + API mocks for the review captures.
 *
 * The app has one real job (the owner's recording) whose transcript is private, so the job view is
 * rendered by the REAL app from these sample API responses: the shell, cards, toolbar and tokens are
 * the real ones; every filename, name, number and sentence below is invented for the review.
 *
 * Nothing is written to the app: every route is fulfilled in the browser only.
 */
const T0 = "2026-10-23T09:12:00.000Z";

/* ---------------------------------------------------------------- transcript (English sample) */
/* [start, end, original, cleaned] — cleaned changes names, terms, capitalisation and punctuation
   only (docs/plans/P38-PLAN.md: clean-up fixes names/terms/punctuation, never rewrites meaning). */
const LINES = [
  [0.0, 5.2, "Okay, so, um — this is the Q3 planning session for the Kimam platform.", "Okay, so, um — this is the Q3 planning session for the Qimam Platform."],
  [5.6, 11.4, "Nawaf is going to walk us through the budget for the new dashboard migration.", "Nawaf Al-Harbi is going to walk us through the budget for the new dashboard migration."],
  [11.8, 17.2, "The Saudi data authority, S D A I A, needs the report before the twenty sixth.", "The Saudi Data & AI Authority (SDAIA) needs the report before the twenty sixth."],
  [17.6, 23.1, "We're talking about three point two million for the first phase, right?", "We're talking about three point two million for the first phase, right?"],
  [23.5, 29.4, "Maram said the Alinma Bank integration is blocked on the API keys.", "Maram Al-Otaibi said the Alinma Bank integration is blocked on the API keys."],
  [29.8, 35.2, "The, uh, the deadline is the twenty ninth of October, not November.", "The, uh, the deadline is the twenty ninth of October, not November."],
  [35.6, 41.0, "Abdulrahman will send the revised scope to NEOM on Sunday.", "Abdulrahman Al-Mutairi will send the revised scope to NEOM on Sunday."],
  [41.4, 47.6, "So basically the plan is we ship the beta to the Rageh bank first.", "So basically the plan is we ship the beta to Al-Rajhi Bank first."],
  [48.0, 53.8, "Qimam Platform has to stay in the same cluster until the audit closes.", "Qimam Platform has to stay in the same cluster until the audit closes."],
  [54.2, 60.0, "Let's keep the Hijri calendar integration out of this release.", "Let's keep the Hijri Calendar integration out of this release."],
  [60.4, 66.2, "I'll send the notes to the Tanfeeth program team tonight.", "I'll send the notes to the Tanfeeth Program team tonight."],
  [66.6, 72.4, "Can we get the SDAIA report reviewed by legal before Thursday?", "Can we get the SDAIA report reviewed by legal before Thursday?"],
  [72.8, 78.6, "Yes, and Absher stays on the old endpoint for now.", "Yes, and Absher stays on the old endpoint for now."],
  [78.9, 84.0, "Good. Let's close here and pick it up next Tuesday.", "Good. Let's close here and pick it up next Tuesday."],
];

const segs = (which) =>
  LINES.map(([start, end, o, c], idx) => ({
    idx,
    start,
    end,
    text: which === "cleaned" ? c : o,
    speaker: null,
    filtered: false,
    filter_reason: null,
  }));

const JOB_ID = "01P38S5CLEANUP0000000000A"; // invented, so live SSE events for the real job can't collide

/** The clean-up summary the backend would return (P38-PLAN data model: `cleanups`). */
const CLEANUP = {
  provider: "lmstudio",
  model: "qwen2.5-7b-instruct",
  batches: 7,
  failed_batches: 0,
  lines_changed: 8,
  words_changed: 14,
  created_at: "2026-10-23T09:20:41.000Z",
  sec: 11.4,
};

function job(extra = {}) {
  return {
    id: JOB_ID,
    filename: "planning sync.m4a",
    source: "upload",
    size_bytes: 18_442_240,
    audio_sec: 84.0,
    language_req: "auto",
    language: "en",
    language_source: "detected",
    prompt: "",
    status: "done",
    progress: 1,
    eta_sec: null,
    chunks_done: 1,
    chunks_total: 1,
    queue_position: null,
    error: null,
    created_at: T0,
    started_at: T0,
    finished_at: "2026-10-23T09:14:38.000Z",
    processing_sec: 84.0,
    speed_x: 1.0,
    segment_count: LINES.length,
    audio_available: true,
    documents: { status: "none", files: [], error: null },
    worker_id: null,
    worker_label: "GPU worker (this machine)",
    channels: 1,
    marks: [],
    model: "large-v3",
    mic_note: null,
    hidden_count: null,
    ...extra,
  };
}

/* ---------------------------------------------------------------- vocabulary (sample) */
const VOCAB = [
  ["Nawaf Al-Harbi", "person", "en", true],
  ["نواف بن سعد الحربي", "person", "ar", true],
  ["Abdulrahman Al-Mutairi", "person", "en", true],
  ["Maram Al-Otaibi", "person", "en", true],
  ["Qimam Platform", "product", "en", true],
  ["Tanfeeth Program", "product", "en", true],
  ["Al-Rajhi Bank", "org", "en", true],
  ["مصرف الراجحي", "org", "ar", true],
  ["SDAIA", "org", "en", true],
  ["الهيئة السعودية للبيانات والذكاء الاصطناعي", "org", "ar", true],
  ["Hijri Calendar", "product", "en", true],
  ["NEOM", "place", "en", true],
  ["Absher", "product", "en", true],
  ["Alinma Bank", "org", "en", true],
].map(([term, kind, lang, enabled], i) => ({
  id: `v${i + 1}`,
  term,
  kind,
  lang,
  enabled,
  source: "manual",
  weight: 1,
  created_at: T0,
}));

const vocabBody = () => {
  const on = VOCAB.filter((t) => t.enabled);
  const chars = on.map((t) => t.term).join(", ").length;
  return { terms: VOCAB, chars_used: chars, budget: 550, chars_max: 550, omitted: 0, not_sent_ids: [], on: true };
};

/* ---------------------------------------------------------------- a silent WAV so the player renders */
function silentWav(sec = 84) {
  const rate = 8000;
  const n = rate * sec;
  const b = Buffer.alloc(44 + n);
  b.write("RIFF", 0);
  b.writeUInt32LE(36 + n, 4);
  b.write("WAVEfmt ", 8);
  b.writeUInt32LE(16, 16);
  b.writeUInt16LE(1, 20);
  b.writeUInt16LE(1, 22);
  b.writeUInt32LE(rate, 24);
  b.writeUInt32LE(rate, 28);
  b.writeUInt16LE(1, 32);
  b.writeUInt16LE(8, 34);
  b.write("data", 36);
  b.writeUInt32LE(n, 40);
  b.fill(128, 44);
  return b;
}

const JSONH = { "content-type": "application/json" };

/**
 * Serve the sample data to the real app. `opts`:
 *   which: "original" | "cleaned" (transcript the API returns)
 *   cleanup: null | object   (job.cleanup — what the UI shows in the toolbar)
 *   vocab: true (sample terms) | false (the app's real, empty list)
 *   jobs: true (also mock the History list so the sidebar/counts look alive)
 */
async function mock(page, opts = {}) {
  const o = Object.assign({ which: "original", cleanup: null, vocab: true }, opts);
  await page.route("**/api/jobs**", async (route) => {
    const url = new URL(route.request().url());
    const p = url.pathname;
    if (p === "/api/jobs") {
      const items = [job({ cleanup: o.cleanup ?? undefined })];
      return route.fulfill({ status: 200, headers: JSONH, body: JSON.stringify({ items, next_cursor: null }) });
    }
    if (p === `/api/jobs/${JOB_ID}`) {
      return route.fulfill({
        status: 200,
        headers: JSONH,
        body: JSON.stringify({ ...job({ cleanup: o.cleanup ?? undefined }), segments: segs(o.which), cleanup: o.cleanup ?? undefined }),
      });
    }
    if (p === `/api/jobs/${JOB_ID}/audio`) {
      return route.fulfill({ status: 200, headers: { "content-type": "audio/wav", "accept-ranges": "none" }, body: silentWav(84) });
    }
    if (p === `/api/jobs/${JOB_ID}/variants`) return route.fulfill({ status: 200, headers: JSONH, body: '{"variants":[]}' });
    if (p.endsWith("/export.txt") || p.includes("/export.")) return route.fulfill({ status: 200, headers: { "content-type": "text/plain" }, body: "sample export\n" });
    return route.fulfill({ status: 404, headers: JSONH, body: '{"detail":"not mocked"}' });
  });
  if (o.vocab) {
    await page.route("**/api/vocabulary**", async (route) => {
      const p = new URL(route.request().url()).pathname;
      if (p === "/api/vocabulary") return route.fulfill({ status: 200, headers: JSONH, body: JSON.stringify(vocabBody()) });
      return route.fulfill({ status: 200, headers: JSONH, body: '{"ok":true}' });
    });
  }
}

module.exports = { JOB_ID, LINES, CLEANUP, VOCAB, job, segs, mock, silentWav };
