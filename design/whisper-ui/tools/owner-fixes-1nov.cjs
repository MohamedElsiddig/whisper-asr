/**
 * Owner fixes (1 Nov) — CURRENT vs NEW captures:
 *  1. GPU sharing's "Protected (keep loaded)" as a compact dropdown with checkboxes (owner described it; built directly).
 *  2. BUG-13: History's ⋯ menu drawn under the failed rows' Retry buttons on a phone (now portalled above every row).
 * CURRENT = the live app (APP_PORT, read-only: p52-lib's guard aborts every non-GET and stubs provider /models + /test).
 * NEW = the uncommitted web/ bundle (review-out/owner-fixes-1nov/_dist), served by Playwright on the same origin.
 * [sample] data on BOTH sides — /api/gpu-share, /api/gpu-share/lmstudio, /api/jobs (list + recent) and /api/events
 * (aborted) — so no real model list, recording or meeting text is ever captured, and nothing is written.
 *   APP_PORT=8010 tools/run.sh owner-fixes-1nov.cjs        ONLY=gpu,hist → some scenes
 */
const { chromium, fs, path, APP, ROOT, VP, wait, guard } = require("./p52-lib.cjs");
const OUT = path.join(ROOT, "review-out/owner-fixes-1nov");
const DIST = path.join(OUT, "_dist");
const ONLY = (process.env.ONLY || "").split(",").filter(Boolean);
const NOW = Date.now();
const iso = (ms) => new Date(NOW - ms).toISOString();

// ------------------------------------------------------------------ [sample] data
const OPTS = [{ id: "gpu", name: "GPU worker (this machine)", default: true, same_machine: true }];
const SHARE = {
  policy: "always", may_unload: ["*"], rule: "idle", protected: ["qwen3.8-4b"], worker: "auto", worker_options: OPTS,
  margin_mb: 600, min_resident_sec: 10, source: "lmstudio", applies: true,
  domain: { worker_id: "gpu", worker_name: "GPU worker (this machine)", lm_base_url: "http://192.168.1.50:1234/v1", lm_host: "192.168.1.50:1234", shared: true, why: "same machine (this host's own address)" },
  memory: { kind: "vram", total_mb: 8188, free_mb: 7688 }, footprints: [],
  events: [{ at: iso(120_000), task: "transcription", policy: "always", outcome: "freed", line: "freed lfm3-1.7b · 1.9 GB · 0.3 s" }],
};
const mdl = (key, gb, loaded = false, ours = false) => ({ key, display_name: null, type: "llm", size_bytes: gb * 1024 ** 3, loaded: loaded ? [{ instance_id: key, ours, in_flight: 0, claimed: false, loaded_sec: 40 }] : [] });
const LM = [
  mdl("lfm3-1.7b", 1.9, true, true), mdl("qwen3.8-4b", 2.7), mdl("gemma-4-e4b", 3.1), mdl("qwen3.5-2b", 1.4),
  mdl("mistral-small-4-24b", 14.2), mdl("llama-4-scout-17b", 10.1), mdl("phi-5-mini", 2.4), mdl("granite-4-8b", 4.9),
  mdl("deepseek-r2-distill-8b", 5.0), mdl("nvidia-nemotron-3.5-4b", 2.8),
  { key: "text-embedding-nomic", display_name: null, type: "embedding", size_bytes: 1e8, loaded: [] },
];

const job = (id, filename, o = {}) => ({
  id, filename, source: "record", size_bytes: 3_400_000, audio_sec: 1800, language_req: "auto", language: "en", language_source: "detected",
  prompt: "", status: "done", progress: 1, eta_sec: null, queue_position: null, error: null, created_at: iso(3600_000), started_at: iso(3500_000),
  finished_at: iso(3000_000), processing_sec: 200, speed_x: 9.6, segment_count: 40, audio_available: true,
  documents: { status: "none", error: null, files: [] }, model: "large-v3", channels: 1, worker_label: "GPU worker", marks: [], ...o,
});
const FAIL = { status: "failed", progress: 0.2, error: "[sample] the GPU worker was busy", finished_at: null, speed_x: null, processing_sec: null };
const JOBS = [
  job("s1", "[sample] Weekly sync.webm"),
  job("s2", "[sample] Call with team.webm", { ...FAIL, created_at: iso(7200_000) }),
  job("s3", "[sample] Interview notes.m4a", { ...FAIL, created_at: iso(9000_000) }),
  job("s4", "[sample] Standup.webm", { ...FAIL, created_at: iso(10800_000) }),
  job("s5", "[sample] Lecture part 2.mp3", { created_at: iso(14400_000), language: "ar" }),
  job("s6", "[sample] Voice memo.webm", { ...FAIL, created_at: iso(18000_000) }),
];

const j = (r, body, status = 200) => r.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
async function stubData(ctx) {
  await ctx.route(/\/api\/events(\?.*)?$/, (r) => r.abort());
  await ctx.route(/\/api\/jobs(\?.*)?$/, (r) => (r.request().method() === "GET" ? j(r, { items: JOBS, next_cursor: null }) : r.abort()));
  await ctx.route(/\/api\/gpu-share(\?.*)?$/, (r) => (r.request().method() === "GET" ? j(r, SHARE) : r.abort()));
  await ctx.route(/\/api\/gpu-share\/lmstudio(\?.*)?$/, (r) => (r.request().method() === "GET" ? j(r, LM) : r.abort()));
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
  await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch {} }, theme);
  await guard(ctx);
  await stubData(ctx);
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
/** Sanitise what the capture shows: home paths and LAN addresses. */
const scrub = (p) => p.evaluate(() => {
  const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let n; (n = w.nextNode());) {
    let v = n.nodeValue;
    v = v.replace(/\/(home|Users)\/[^/\s"']+/g, "/Users/you").replace(/\b(10|172|192)\.\d{1,3}\.\d{1,3}\.\d{1,3}\b/g, "192.168.1.50");
    if (v !== n.nodeValue) n.nodeValue = v;
  }
  document.querySelectorAll("input, option").forEach((i) => {
    const re = /\b(10|172|192)\.\d+\.\d+\.\d+/g;
    if (i.value && re.test(i.value)) i.value = i.value.replace(re, "192.168.1.50");
  });
});
const overflow = (p) => p.evaluate(() => ({ sw: document.documentElement.scrollWidth, iw: window.innerWidth }));
/** One clip around the union of the selectors' boxes (the portal menu lives outside the card). */
async function shot(p, sels, pad = 12) {
  const clip = await p.evaluate(([ss, pd]) => {
    const els = ss.map((s) => document.querySelector(s)).filter(Boolean);
    if (!els.length) return null;
    if (!document.querySelector(".pmenu-host")) { els[0].scrollIntoView({ block: "start" }); window.scrollTo(0, 0); }
    const rs = els.map((e) => e.getBoundingClientRect());
    const x0 = Math.max(0, Math.min(...rs.map((r) => r.left)) - pd);
    const y0 = Math.max(0, Math.min(...rs.map((r) => r.top)) + window.scrollY - pd);
    const x1 = Math.min(window.innerWidth, Math.max(...rs.map((r) => r.right)) + pd);
    const y1 = Math.max(...rs.map((r) => r.bottom)) + window.scrollY + pd;
    return { x: x0, y: y0, width: x1 - x0, height: y1 - y0 };
  }, [sels, pad]);
  await wait(p, 150);
  if (!clip) { console.log("!! no element", sels.join(", ")); return (await p.screenshot({ fullPage: true })).toString("base64"); }
  // A full-page shot resizes the viewport, which closes an open portal menu: stay in the viewport when it fits.
  const vh = await p.evaluate(() => window.innerHeight);
  const fits = clip.y - (await p.evaluate(() => window.scrollY)) + clip.height <= vh;
  if (fits) clip.y -= await p.evaluate(() => window.scrollY);
  return (await p.screenshot({ fullPage: !fits, clip })).toString("base64");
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


async function openProt(p) {
  const t = p.getByRole("button", { name: /^Protected \(keep loaded\)/ });
  if (!(await t.count())) return console.log("   (no Protected dropdown — CURRENT inline list)");
  await t.first().scrollIntoViewIfNeeded();
  await t.first().click();
  await wait(p, 600);
}
/** The ⋯ of the first (done) row, with the failed rows' Retry buttons right below it. */
async function openRowMenu(p) {
  const t = p.getByRole("button", { name: "More actions for [sample] Weekly sync.webm" });
  if (!(await t.count())) return console.log("!! no row menu");
  await t.first().click();
  await wait(p, 600);
}

const GPU = ["#gpu-sharing .p58rule", ".pmenu-host"];
const HIST = ["#p-history .tw", ".pmenu-host"];
// [id, caption, scene, act]
const SC = [
  ["gpu", "GPU sharing · Protected (keep loaded), closed — one compact control with a summary", { hash: "#/system?tab=text", ready: "#gpu-sharing .p58rule", sel: GPU }],
  ["gpu-open", "GPU sharing · Protected (keep loaded), opened — a checkbox per LM Studio model, filter box (> 6 models), the notes, the 50 limit", { hash: "#/system?tab=text", ready: "#gpu-sharing .p58rule", sel: GPU }, openProt],
  ["hist-menu", "History · ⋯ menu open over failed rows (BUG-13: Retry must not draw over the menu)", { hash: "#/history", ready: "#p-history .dt tbody tr", sel: HIST }, openRowMenu],
];
const NOTE = "LEFT = the live app as deployed (read-only). RIGHT = the uncommitted web/ bundle on the same origin. GPU sharing, LM Studio's model list and the History rows are [sample] data on both sides; live events are cut. No request was sent that changes state.";

(async () => {
  const b = await chromium.launch({ args: ["--disable-features=BlockInsecurePrivateNetworkRequests,PrivateNetworkAccessSendPreflights,PrivateNetworkAccessRespectPreflightResults,LocalNetworkAccessChecks"] });
  const log = [];
  for (const theme of ["light", "dark"]) for (const vp of ["desktop", "phone"]) {
    const tag = vp === "desktop" ? "2560×1440" : "390×844";
    for (const [id, cap, sc, act] of SC) {
      if (ONLY.length && !ONLY.some((o) => id === o || id.startsWith(o + "-"))) continue;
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
      await pair(b, `${id}-${vp}-${theme}.png`, L.s, R.s, { title: `${cap} · ${tag} · 2× · ${theme}`, note: NOTE, theme, w: vp === "desktop" ? 5168 : 1660, stack: vp === "desktop" });
    }
  }
  fs.writeFileSync(path.join(OUT, "overflow.json"), JSON.stringify(log, null, 1));
  await b.close();
})();
