/**
 * P11 S4 — the console screens for Parakeet v2 (#57a–k, approved; owner Q2 A, Q3 A) — CURRENT vs NEW captures.
 * CURRENT = the live app as deployed (APP_PORT, read-only: p52-lib's guard aborts every non-GET and stubs provider
 * /models + /test). NEW = the uncommitted web/ bundle (review-out/p11-s4/_dist), served on the same origin.
 * [sample] data on BOTH sides: /api/workers (a CUDA worker that lists Parakeet), /api/settings (model keys only
 * overridden), /api/jobs (list + details + variants), /api/vocabulary; /api/events is cut. Nothing is written.
 *   APP_PORT=8010 tools/run.sh p11-s4-review.cjs        ONLY=models,opts → some scenes
 */
const { chromium, fs, path, APP, ROOT, VP, wait, guard } = require("./p52-lib.cjs");
const OUT = path.join(ROOT, "review-out/p11-s4");
const DIST = path.join(OUT, "_dist");
const ONLY = (process.env.ONLY || "").split(",").filter(Boolean);
const NOW = Date.now();
const iso = (ms) => new Date(NOW - ms).toISOString();

// ------------------------------------------------------------------ [sample] data
const row = (id, o = {}) => ({ id, name: id, present: true, loaded: false, size_bytes: 1.6e9, default: false, downloadable: true, disk_mb: 1547, can_remove: true, remove_reason: null, remove_blocked_reason: null, engine: "whisper", ...o });
const PK = row("parakeet-tdt-0.6b-v2", { size_bytes: 3174174906, disk_mb: 3027, engine: "parakeet", languages: ["en"], licence: "cc-by-4.0", provider: "auto", cpu_max_audio_s: 30, need_mb: 3800, need_mb_long: 5450, long_audio_s: 120 });
const ROWS = [row("large-v3-turbo", { default: true }), row("large-v3", { size_bytes: 3090839313, disk_mb: 2948 }), PK];
const worker = (rows) => ({
  id: "wk_gpu", name: "GPU worker (this machine)", kind: "openai_compatible", url: "http://host.docker.internal:9000/v1", has_token: false, token_hint: null,
  model: null, is_default: true, enabled: true, builtin: false, status: "ready", device: "cuda", model_line: "[sample] GPU · large-v3-turbo",
  latency_ms: 8, last_seen_at: iso(5000), error: null, models_capable: true, models: rows, status_note: null, available: true, reason: null,
});
const MAC = { id: "wk_mac", name: "This Mac", kind: "native", url: "http://host.docker.internal:9001", has_token: false, token_hint: null, model: null, is_default: false, enabled: false, builtin: true, status: "offline", device: null, model_line: null, latency_ms: null, last_seen_at: null, error: null, models_capable: false, models: null, available: false, reason: "not_this_platform" };

const job = (id, filename, o = {}) => ({
  id, filename, source: "record", size_bytes: 3_400_000, audio_sec: 1800, language_req: "auto", language: "en", language_source: "detected", task: "transcribe",
  prompt: "", status: "done", progress: 1, eta_sec: null, chunks_done: 3, chunks_total: 3, queue_position: null, error: null, created_at: iso(3600_000), started_at: iso(3500_000),
  finished_at: iso(3000_000), processing_sec: 60, speed_x: 30, segment_count: 3, audio_available: true, filtered_count: 0,
  documents: { status: "none", error: null, files: [], provider_label: null, model: null, doc_type: null, generated_at: null },
  model: "large-v3", model_requested: null, model_note: null, fallback_reason: null, vocab_skipped: null, model_parts: null, channels: 1, worker_label: "GPU worker", marks: [], vocab_used: [], ...o,
});
const MIXED = { model: "parakeet-v2", model_requested: "parakeet-v2", fallback_reason: "not_english", vocab_skipped: "parakeet_no_prompt",
  model_parts: [{ model: "parakeet-v2", audio_sec: 1200, chunks: 2 }, { model: "large-v3", audio_sec: 600, chunks: 1 }] };
const ARFB = { model: "large-v3", model_requested: "parakeet-v2", fallback_reason: "not_english", language: "ar",
  model_parts: [{ model: "large-v3", audio_sec: 1500, chunks: 2 }], model_note: "parakeet-tdt-0.6b-v2 is English only — transcribed with large-v3" };
const JOBS = [
  job("s1", "[sample] Weekly sync.webm", MIXED),
  job("s2", "[sample] Lecture part 2.mp3", { ...ARFB, created_at: iso(7200_000) }),
  job("s3", "[sample] Standup.webm", { model: "parakeet-v2", model_requested: "parakeet-v2", model_parts: [{ model: "parakeet-v2", audio_sec: 600, chunks: 1 }], created_at: iso(9000_000), speed_x: 120 }),
  job("s4", "[sample] Interview notes.m4a", { model: "turbo", created_at: iso(10800_000) }),
  job("s5", "[sample] Voice memo.webm", { model: "large-v3", language: "ar", created_at: iso(14400_000) }),
];
const segs = (n) => Array.from({ length: n }, (_, i) => ({ idx: i, start: i * 6, end: i * 6 + 5, text: `[sample] transcript line ${i + 1}` }));
const VOCAB = { terms: ["[sample] Omar", "[sample] Hermes", "[sample] Parakeet"].map((t, i) => ({ id: `v${i}`, term: t, enabled: true, created_at: iso(86400_000) })), on: true };

const j = (r, body, status = 200) => r.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
async function stubData(ctx, sc, built) {
  await ctx.route(/\/api\/events(\?.*)?$/, (r) => r.abort());
  await ctx.route(/\/api\/workers(\?.*)?$/, (r) => j(r, { workers: [MAC, worker(sc.noPk ? ROWS.slice(0, 2) : ROWS)], routing: { mode: "default" } }));
  await ctx.route(/\/api\/settings(\?.*)?$/, async (r) => {
    if (r.request().method() !== "GET") return r.abort();
    const res = await r.fetch();
    const s = await res.json();
    // the shipped bundle only knows turbo / large-v3: CURRENT keeps a Whisper default, NEW asks for Parakeet
    Object.assign(s, built ? { final_model: sc.final || "parakeet-v2", live_model: "turbo", parakeet_fallback_model: "large-v3" } : { final_model: "large-v3", live_model: "turbo" });
    j(r, s);
  });
  await ctx.route(/\/api\/jobs(\?.*)?$/, (r) => (r.request().method() === "GET" ? j(r, { items: JOBS, next_cursor: null }) : r.abort()));
  await ctx.route(/\/api\/jobs\/[^/?]+(\?.*)?$/, (r) => {
    const id = new URL(r.request().url()).pathname.split("/").pop();
    const jb = JOBS.find((x) => x.id === id);
    return jb ? j(r, { ...jb, segments: segs(3) }) : j(r, { error: "not found", detail: "not found" }, 404);
  });
  await ctx.route(/\/api\/jobs\/[^/]+\/variants(\?.*)?$/, (r) => (r.request().method() === "GET" ? j(r, { variants: [] }) : r.abort()));
  await ctx.route(/\/api\/vocabulary(\?.*)?$/, (r) => (r.request().method() === "GET" ? j(r, VOCAB) : r.abort()));
  await ctx.route(/\/api\/vocabulary\/suggestions(\?.*)?$/, (r) => j(r, { suggestions: [] }));
}

const MIME = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml", ".png": "image/png", ".woff2": "font/woff2", ".woff": "font/woff", ".json": "application/json", ".ico": "image/x-icon", ".webmanifest": "application/manifest+json" };
async function serveBuilt(ctx) {
  await ctx.route((u) => u.origin === new URL(APP).origin && !u.pathname.startsWith("/api") && !u.pathname.startsWith("/v1"), (r) => {
    const u = new URL(r.request().url());
    let f = path.join(DIST, decodeURIComponent(u.pathname));
    if (!f.startsWith(DIST) || !fs.existsSync(f) || fs.statSync(f).isDirectory()) f = path.join(DIST, "index.html");
    r.fulfill({ status: 200, contentType: MIME[path.extname(f)] || "application/octet-stream", body: fs.readFileSync(f) });
  });
}

async function openPage(b, theme, vp, sc, built) {
  const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, colorScheme: theme });
  await ctx.addInitScript(([t, live]) => { try { localStorage.setItem("theme", t); localStorage.setItem("liveOn", live ? "on" : "off"); } catch {} }, [theme, !!sc.live]);
  await guard(ctx);
  await stubData(ctx, sc, built);
  if (built) await serveBuilt(ctx);
  const p = await ctx.newPage();
  for (let i = 0; i < 4; i++) {
    try { await p.goto(APP + "/" + sc.hash, { waitUntil: "load", timeout: 30000 }); break; }
    catch (e) { if (i === 3) throw e; await wait(p, 3000); }
  }
  await wait(p, 2500);
  if (sc.ready) await p.waitForSelector(sc.ready, { timeout: 30000 }).catch(() => console.log("!! not ready", sc.ready));
  await p.addStyleTag({ content: ".sttabs, .stbar, .mtabs, .top, header { position: static !important; }" });
  await wait(p, 1200);
  return { ctx, p };
}
const scrub = (p) => p.evaluate(() => {
  const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let n; (n = w.nextNode());) {
    let v = n.nodeValue;
    v = v.replace(/\/(home|Users)\/[^/\s"']+/g, "/Users/you").replace(/\b(10|172|192)\.\d{1,3}\.\d{1,3}\.\d{1,3}\b/g, "192.168.1.50");
    if (v !== n.nodeValue) n.nodeValue = v;
  }
});
const overflow = (p) => p.evaluate(() => ({ sw: document.documentElement.scrollWidth, iw: window.innerWidth }));
async function shot(p, sels, pad = 12) {
  const clip = await p.evaluate(([ss, pd]) => {
    const els = ss.flatMap((s) => [...document.querySelectorAll(s)]).filter((e) => e.getBoundingClientRect().height > 0);
    if (!els.length) return null;
    els[0].scrollIntoView({ block: "start" });
    window.scrollTo(0, Math.max(0, window.scrollY - 20));
    const rs = els.map((e) => e.getBoundingClientRect());
    const x0 = Math.max(0, Math.min(...rs.map((r) => r.left)) - pd);
    const y0 = Math.max(0, Math.min(...rs.map((r) => r.top)) + window.scrollY - pd);
    const x1 = Math.min(window.innerWidth, Math.max(...rs.map((r) => r.right)) + pd);
    const y1 = Math.max(...rs.map((r) => r.bottom)) + window.scrollY + pd;
    return { x: x0, y: y0, width: x1 - x0, height: y1 - y0 };
  }, [sels, pad]);
  await wait(p, 150);
  if (!clip) { console.log("!! no element", sels.join(", ")); return (await p.screenshot({ fullPage: false })).toString("base64"); }
  return (await p.screenshot({ fullPage: true, clip })).toString("base64");
}
async function pair(b, out, left, right, { title, note, theme, w, stack }) {
  const p = await b.newPage({ viewport: { width: w, height: 800 }, deviceScaleFactor: 1 });
  const bg = theme === "dark" ? "#05080d" : "#0f172a";
  await p.setContent(`<body style="margin:0;background:${bg};font:600 24px system-ui;color:#fff;padding:24px">
    <div style="font-size:30px;margin-bottom:6px">${title}</div>
    <div style="font:400 19px system-ui;color:#cbd5e1;margin-bottom:18px">${note}</div>
    <div style="display:flex;gap:36px;align-items:flex-start;${stack ? "flex-direction:column" : ""}">
    <div style="flex:1;min-width:0;width:100%"><div style="margin-bottom:10px">CURRENT · live app (read-only)</div><img style="max-width:100%;border-radius:8px;border:1px solid #334155" src="data:image/png;base64,${left}"></div>
    <div style="flex:1;min-width:0;width:100%"><div style="margin-bottom:10px;color:#93c5fd">NEW · built web/ bundle (uncommitted) · [sample] data</div><img style="max-width:100%;border-radius:8px;border:1px solid #334155" src="data:image/png;base64,${right}"></div></div></body>`);
  await wait(p, 300);
  await p.screenshot({ path: path.join(OUT, out), fullPage: true });
  await p.close();
  console.log("wrote", out);
}

// ------------------------------------------------------------------ scenes
const openOpts = async (p) => {
  const b = p.getByRole("button", { name: /^Options/ });
  if (await b.count()) { await b.first().click(); await wait(p, 600); }
};
const lang = (name) => async (p) => {
  await openOpts(p);
  const b = p.locator(".seg[aria-labelledby=lang-lab] button", { hasText: name });
  if (await b.count()) { await b.first().click(); await wait(p, 500); }
};
const OPTS = [".optdrw", ".optsheet"];
const SC = [
  ["57a-models", "57a/57d · Workers & models — Parakeet row (English only, CC-BY credit, read-only Runs on), radios + fallback picker", { hash: "#/system?tab=workers", ready: ".models .mlist", sel: [".models"] }],
  ["57h-not-on-worker", "57h · A worker that doesn't list Parakeet — Not available on … — update the worker", { hash: "#/system?tab=workers", ready: ".models .mlist", sel: [".models .mlist"], noPk: true, final: "turbo" }],
  ["57c-opts-auto", "57c · Options with Parakeet (default) and Auto — the routing note + summary", { hash: "#/", ready: ".newcard", sel: [...OPTS, ".newcard .sum"] }, openOpts],
  ["57c-opts-ar", "57c · Options with Parakeet and Arabic — Arabic uses Large-v3", { hash: "#/", ready: ".newcard", sel: [...OPTS, ".newcard .sum"] }, lang("Arabic")],
  ["57g-opts-en", "57g · Options with Parakeet and English — names field read-only, Dictionary not used", { hash: "#/", ready: ".newcard", sel: [...OPTS, ".newcard .sum"] }, lang("English")],
  ["57f-live-auto", "57f · Live model with Auto — Parakeet v2 disabled with the reason", { hash: "#/", ready: ".newcard", sel: OPTS, live: true }, openOpts],
  ["57f-live-en", "57f · Live model with English — Parakeet v2 enabled", { hash: "#/", ready: ".newcard", sel: OPTS, live: true }, lang("English")],
  ["57b-job-mixed", "57b/57g · Job page, mixed job — 2 of 3 parts English strip + Dictionary not used (owner Q2 wording)", { hash: "#/job/s1", ready: "section.card.job", sel: ["section.card.job .ch.jh", ".p57-strip", "section.card.job .jtabs"] }],
  ["57b-job-ar", "57b · Job page, Arabic fallback — Asked for Parakeet v2 · Arabic detected · transcribed with Large-v3", { hash: "#/job/s2", ready: "section.card.job", sel: ["section.card.job .ch.jh", ".p57-strip", "section.card.job .jtabs"] }],
  ["57e-compare-en", "57e · Compare, English job — Compare with [Parakeet v2]", { hash: "#/job/s1?tab=compare", ready: ".card.cmp", sel: [".card.cmp"] }],
  ["57e-compare-ar", "57e · Compare, Arabic job — Parakeet greyed: English only — this recording is Arabic", { hash: "#/job/s2?tab=compare", ready: ".card.cmp", sel: [".card.cmp"] }],
  ["57i-history", "57i · History — Parakeet v2 · Parakeet v2 + Large-v3 · Large-v3 + fallback from Parakeet v2; filter gains Fell back to Whisper", { hash: "#/history", ready: "#p-history table tbody tr", sel: ["#p-history .card"] }],
  ["57g-dictionary", "57g · Dictionary card footer — Parakeet v2 can't take a word list", { hash: "#/system?tab=dictionary", ready: ".voc-foot", sel: [".voc-foot"] }],
  ["57k-api", "57k · API page — model ids with parakeet-tdt-0.6b-v2 · English only · no prompt", { hash: "#/api-docs", ready: "#h-post", sel: ["section[aria-labelledby=h-post] .params"] }],
];
const NOTE = "LEFT = the live app as deployed (read-only). RIGHT = the uncommitted web/ bundle on the same origin. Workers, model rows, jobs, transcripts and dictionary terms are [sample] data on both sides (CURRENT keeps a Whisper default because the shipped bundle has no Parakeet key); live events are cut. No request was sent that changes state.";

(async () => {
  const b = await chromium.launch({ args: ["--disable-features=BlockInsecurePrivateNetworkRequests,PrivateNetworkAccessSendPreflights,PrivateNetworkAccessRespectPreflightResults,LocalNetworkAccessChecks"] });
  const log = [];
  for (const theme of ["light", "dark"]) for (const vp of ["desktop", "phone"]) {
    const tag = vp === "desktop" ? "2560×1440" : "390×844";
    for (const [id, cap, sc, act] of SC) {
      if (ONLY.length && !ONLY.some((o) => id.includes(o))) continue;
      const side = async (built) => {
        const { ctx, p } = await openPage(b, theme, vp, sc, built);
        if (act) await act(p);
        await scrub(p);
        const s = await shot(p, sc.sel);
        const o = await overflow(p);
        await ctx.close();
        return { s, o };
      };
      const L = await side(false);
      const R = await side(true);
      log.push({ id, theme, vp, current: L.o, new: R.o });
      if (vp === "phone" && R.o.sw !== 390) console.log("!! overflow", id, theme, R.o);
      await pair(b, `${id}-${vp}-${theme}.png`, L.s, R.s, { title: `${cap} · ${tag} · 2× · ${theme}`, note: NOTE, theme, w: vp === "desktop" ? 5168 : 1660, stack: vp === "desktop" });
    }
  }
  fs.writeFileSync(path.join(OUT, "overflow.json"), JSON.stringify(log, null, 1));
  await b.close();
})();
