/**
 * #68 Arabic dialect model — shared helpers for the review captures. READ-ONLY against the live app (default :8010):
 *  - p52-lib's guard aborts every non-GET request and stubs /api/providers/{id}/models and /test (no key is ever used).
 *  - GET /api/wyoming is fetched live ONCE, then every listener's addresses, ids, counters and Last requests are
 *    replaced with labelled [sample] values and the result is served frozen (the owner's real commands never load).
 *  - GET /api/wyoming/network is served as a fixed [sample]; every IPv4 left on the page is masked to 192.168.1.x.
 */
const { chromium, fs, path, ROOT, VP, wait, guard } = require("./p52-lib.cjs");

const APP = process.env.APP_URL || "http://host.docker.internal:8010";
const now = Date.now();
const ago = (s) => new Date(now - s * 1000).toISOString();

/** Sample Last requests (never the owner's). `heard` is drawn sample text. */
const REC_AR = [
  { at: ago(95), peer: "192.168.1.20", audio_sec: 2.4, language: "ar", engine: "whisper", model: "large-v3", worker: "GPU worker (this machine)", fallback_from: null, latency_ms: 880, outcome: "ok", chars: 22, heard: "ولّع نور الصالة [sample]", gpu: null },
  { at: ago(600), peer: "192.168.1.20", audio_sec: 3.1, language: "ar", engine: "whisper", model: "large-v3", worker: "GPU worker (this machine)", fallback_from: null, latency_ms: 940, outcome: "ok", chars: 27, heard: "كم درجة الحرارة برّه؟ [sample]", gpu: null },
];
const REC_EN = [
  { at: ago(240), peer: "192.168.1.20", audio_sec: 1.8, language: "en", engine: "whisper", model: "large-v3", worker: "GPU worker (this machine)", fallback_from: null, latency_ms: 610, outcome: "ok", chars: 28, heard: "Turn off the kitchen lights [sample]", gpu: null },
];

function sanitize(ov) {
  const s = JSON.parse(JSON.stringify(ov));
  s.listeners = (s.listeners || []).map((l, i) => ({
    ...l,
    id: `sample-listener-${i + 1}`,
    allow: ["192.168.1.20"],
    allow_any: false,
    denied: 0,
    last_denied: null,
    connections: 0,
    refused_cap: 0,
    closed_lifetime: 0,
    created_at: ago(86400 * 9),
    updated_at: ago(86400 * 2),
    recent: l.type === "stt" ? (l.language === "ar" ? REC_AR : REC_EN) : [],
  }));
  s.warnings = (s.warnings || []).filter((w) => !/lan_open/.test(w));
  return s;
}
let NET = null;
const scrubIps = (txt) => txt.replace(/\b(?:10|172|192)\.\d{1,3}\.\d{1,3}\.\d{1,3}\b/g, (m) => (m === "192.168.1.20" ? m : "192.168.1.50"));

let FROZEN = null;
async function freeze(b) {
  if (FROZEN) return FROZEN;
  const ctx = await b.newContext();
  const r = await ctx.request.get(APP + "/api/wyoming");
  FROZEN = sanitize(await r.json());
  const n = await (await ctx.request.get(APP + "/api/wyoming/network")).text();
  NET = JSON.parse(scrubIps(n));
  NET.action = null;
  NET.jobs_running = 0;
  await ctx.close();
  return FROZEN;
}

/** The overview with a mutation for one state (the CURRENT side always gets the plain frozen copy). */
async function stubWyoming(ctx, mutate) {
  const ov = JSON.parse(JSON.stringify(FROZEN));
  if (mutate) mutate(ov);
  // The first GET is answered; later polls are held open (never answered), so nothing re-renders under the prototype.
  let n = 0;
  await ctx.route(/\/api\/wyoming(\?.*)?$/, (r) => {
    if (r.request().method() !== "GET") return r.abort();
    if (n++ < 1) return r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(ov) });
  });
  await ctx.route(/\/api\/wyoming\/network(\?.*)?$/, (r) => (r.request().method() === "GET" ? r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(NET) }) : r.abort()));
}

async function maskIps(p) {
  await p.evaluate(() => {
    const re = /\b(?:10|172|192)\.\d{1,3}\.\d{1,3}\.\d{1,3}\b/g;
    const keep = new Set(["192.168.1.20", "192.168.1.50", "192.168.1.0"]);
    const fix = (v) => v.replace(re, (m) => (keep.has(m) ? m : "192.168.1.50"));
    const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let n; (n = w.nextNode());) { const v = fix(n.nodeValue); if (v !== n.nodeValue) n.nodeValue = v; }
    document.querySelectorAll("input").forEach((i) => { const v = fix(i.value); if (v !== i.value) i.value = v; });
  });
}

async function openPage(b, theme, vp, hash, mutate) {
  const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, colorScheme: theme });
  await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch {} }, theme);
  await guard(ctx);
  await stubWyoming(ctx, mutate);
  const p = await ctx.newPage();
  for (let i = 0; i < 4; i++) {
    try { await p.goto(APP + "/" + hash, { waitUntil: "load", timeout: 30000 }); break; }
    catch (e) { if (i === 3) throw e; await wait(p, 3000); }
  }
  await wait(p, 2800);
  await maskIps(p);
  return { ctx, p };
}

module.exports = { chromium, fs, path, ROOT, VP, wait, APP, freeze, openPage, maskIps };
