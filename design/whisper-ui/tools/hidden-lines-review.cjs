/**
 * Hidden lines on every transcript (owner, 2 Nov — mockup waived; extends change 27b). Captures of the BUILT
 * web/ bundle (uncommitted) with the toggle OFF and ON, at 2560×1440 and 390×844, 2×, light and dark.
 *
 * Fully offline: the page runs on a fake origin (http://app.local) and EVERY request is fulfilled here — the
 * bundle from review-out/hidden-lines/_dist, the API from [sample] data below. Nothing reaches the live app,
 * no recording or meeting text is captured, no provider key is used (/api/providers is an empty list).
 *   cp -r <vite build> design/whisper-ui/review-out/hidden-lines/_dist && tools/run.sh hidden-lines-review.cjs
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");
const ROOT = path.resolve(__dirname, "..");
const OUT = path.join(ROOT, "review-out/hidden-lines");
const DIST = path.join(OUT, "_dist");
const ORIGIN = "http://app.local";
const VP = { desktop: { width: 2560, height: 1440 }, phone: { width: 390, height: 844 } };
const wait = (p, ms) => p.waitForTimeout(ms);
const T0 = "2026-11-02T09:12:00.000Z";
const JOB_ID = "01HIDDENLINESSAMPLE00000A";

// [start, end, speaker, text, filter_reason | null] — invented sample call
const LINES = [
  [0.0, 1.4, "others", "Thank you.", "filler"],
  [1.8, 6.2, "others", "[sample] Morning — can you hear me all right?", null],
  [6.6, 9.8, "you", "[sample] Yes, loud and clear. Let's start with the release.", null],
  [10.2, 15.9, "others", "[sample] The beta goes to the first customer on Thursday.", null],
  [16.0, 38.5, "you", "Okay.", "call_long_span"],
  [38.8, 44.1, "others", "[sample] Legal still has to sign off on the data report.", null],
  [44.5, 49.0, "you", "[sample] I'll send them the draft tonight.", null],
  [49.2, 50.0, "you", "...", "silent"],
  [50.4, 55.6, "others", "[sample] Good. Then we pick it up next Tuesday.", null],
  [56.0, 57.1, "others", "Bye.", "filler"],
];
const all = LINES.map(([start, end, speaker, text, reason], idx) => ({ idx, start, end, speaker, text, filtered: !!reason, filter_reason: reason }));
const kept = all.filter((s) => !s.filtered).map(({ filtered, filter_reason, ...s }) => s);

const JOB = {
  id: JOB_ID, filename: "[sample] Release call.webm", source: "record", size_bytes: 2_400_000, audio_sec: 58, language_req: "auto",
  language: "en", language_source: "detected", prompt: "", status: "done", progress: 1, eta_sec: null, chunks_done: 1, chunks_total: 1,
  queue_position: null, error: null, created_at: T0, started_at: T0, finished_at: "2026-11-02T09:13:10.000Z", processing_sec: 6,
  speed_x: 9.7, segment_count: kept.length, filtered_count: all.length - kept.length, audio_available: true,
  documents: { status: "none", files: [], error: null }, worker_id: null, worker_label: "GPU worker", channels: 2, marks: [],
  model: "large-v3", mic_note: null, hidden_count: { you: 2, others: 2 }, cleanup: null, vocab_used: [], segments: kept,
};
const HEALTH = {
  status: "healthy", error: null,
  worker: { online: true, backend: "cuda", device: "cuda", runtime: "faster-whisper", model: "large-v3", loaded_model: "large-v3", model_loaded: true,
    model_path: "", dtype: "float16", active_mem_bytes: 0, peak_mem_bytes: 0, total_mem_bytes: 0, idle_unload_min: 5 },
  app: { uptime_sec: 3600 }, queue: { waiting: 0 }, limits: { max_upload_mb: 5000 },
};

function silentWav(sec) {
  const rate = 8000, n = rate * sec, b = Buffer.alloc(44 + n * 2);
  b.write("RIFF", 0); b.writeUInt32LE(36 + n * 2, 4); b.write("WAVE", 8); b.write("fmt ", 12); b.writeUInt32LE(16, 16);
  b.writeUInt16LE(1, 20); b.writeUInt16LE(1, 22); b.writeUInt32LE(rate, 24); b.writeUInt32LE(rate * 2, 28); b.writeUInt16LE(2, 32);
  b.writeUInt16LE(16, 34); b.write("data", 36); b.writeUInt32LE(n * 2, 40);
  return b;
}
const WAV = silentWav(58);
const MIME = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml", ".png": "image/png", ".woff2": "font/woff2", ".woff": "font/woff", ".json": "application/json", ".ico": "image/x-icon", ".webmanifest": "application/manifest+json" };

async function routes(ctx) {
  await ctx.route("**/*", (r) => {
    const u = new URL(r.request().url());
    const m = r.request().method();
    const j = (body, status = 200) => r.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
    if (u.origin !== ORIGIN) return r.abort(); // nothing leaves the page
    if (m !== "GET" && m !== "HEAD") return r.abort(); // read-only
    const p = u.pathname;
    if (!p.startsWith("/api") && !p.startsWith("/v1")) {
      let f = path.join(DIST, decodeURIComponent(p));
      if (!f.startsWith(DIST) || !fs.existsSync(f) || fs.statSync(f).isDirectory()) f = path.join(DIST, "index.html");
      return r.fulfill({ status: 200, contentType: MIME[path.extname(f)] || "application/octet-stream", body: fs.readFileSync(f) });
    }
    if (p === "/api/events") return r.abort();
    if (p === "/api/health") return j(HEALTH);
    if (p === "/api/settings") return j({ final_model: "large-v3", import_enabled: true, audio_retention_days: 30 });
    if (p === "/api/providers") return j([]);
    if (p === "/api/jobs") return j({ items: [{ ...JOB, segments: undefined }], next_cursor: null });
    if (p === `/api/jobs/${JOB_ID}`) return j(u.searchParams.get("include_filtered") ? { ...JOB, segments: all } : JOB);
    if (p === `/api/jobs/${JOB_ID}/audio`) return r.fulfill({ status: 200, headers: { "content-type": "audio/wav" }, body: WAV });
    if (p === `/api/jobs/${JOB_ID}/variants`) return j({ variants: [] });
    return j({ detail: "not in the sample" }, 404);
  });
}

async function capture(b, theme, vp, on) {
  const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, colorScheme: theme });
  await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch {} }, theme);
  await routes(ctx);
  const p = await ctx.newPage();
  await p.goto(`${ORIGIN}/#/job/${JOB_ID}`, { waitUntil: "load" });
  await p.waitForSelector(".segs li", { timeout: 30000 });
  await wait(p, 800);
  const btn = p.getByRole("group", { name: "Hidden lines" }).getByRole("button");
  if (on) {
    await btn.click();
    await p.waitForSelector(".segs li.hid", { timeout: 10000 });
    await wait(p, 400);
  }
  // keyboard focus ring on the toggle, so the capture shows it is reachable
  await btn.focus();
  await p.keyboard.press("Shift+Tab");
  await p.keyboard.press("Tab");
  const expanded = await btn.getAttribute("aria-expanded");
  const ovf = await p.evaluate(() => ({ sw: document.documentElement.scrollWidth, iw: window.innerWidth }));
  const name = `hidden-${on ? "on" : "off"}-${vp}-${theme}.png`;
  // the job card from its top to the end of the transcript (a phone is a full-page capture)
  if (vp === "desktop") await p.screenshot({ path: path.join(OUT, name) });
  else await p.screenshot({ path: path.join(OUT, name), fullPage: true });
  console.log("wrote", name, "aria-expanded=" + expanded, "overflow", ovf.sw > ovf.iw ? `YES ${ovf.sw}>${ovf.iw}` : "no");
  await ctx.close();
}

(async () => {
  if (!fs.existsSync(path.join(DIST, "index.html"))) throw new Error(`no bundle at ${DIST}`);
  const b = await chromium.launch();
  for (const theme of ["light", "dark"]) for (const vp of ["desktop", "phone"]) for (const on of [false, true]) await capture(b, theme, vp, on);
  await b.close();
})().catch((e) => { console.error(e); process.exit(1); });
