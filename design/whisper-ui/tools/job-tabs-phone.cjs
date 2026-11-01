/**
 * Job page phone pass (2 Nov) — CURRENT vs NEW: the tab strip overflowing its rounded track, plus the owner's
 * consistency defects on the finished job card (split buttons, Copy/Download, provider picker, meta line,
 * stats footnote, "No speech" job).
 * CURRENT = the live app (APP_PORT, read-only: p52-lib's guard aborts every non-GET and stubs provider /models
 * + /test). NEW = the uncommitted web/ bundle (review-out/job-tabs-phone/_dist), served on the same origin.
 * [sample] jobs on BOTH sides (`jt-sample` Norwegian Nynorsk, `jt-nospeech` 0 segments); /api/events is cut.
 *   APP_PORT=8010 tools/run.sh job-tabs-phone.cjs      ONLY=job,nospeech   SIDE=new (skip CURRENT)
 */
const { chromium, fs, path, APP, ROOT, wait, guard } = require("./p52-lib.cjs");
const OUT = path.join(ROOT, "review-out/job-tabs-phone");
const DIST = path.join(OUT, "_dist");
const ONLY = (process.env.ONLY || "").split(",").filter(Boolean);
const NOW = Date.now();
const iso = (ms) => new Date(NOW - ms).toISOString();
const VPS = { "390": { width: 390, height: 844 }, "320": { width: 320, height: 700 }, desktop: { width: 2560, height: 1440 } };

const SEGS = [
  [0, 4.2, "[sample] God morgon, vi byrjar med planen for utgjevinga."],
  [4.2, 9.8, "[sample] Bygget er grønt, og installasjonen er klar for testing."],
  [9.8, 15.1, "[sample] Neste veke ser vi på snarvegane."],
].map(([start, end, text], idx) => ({ idx, start, end, text, speaker: null }));
const base = {
  source: "record", size_bytes: 3_400_000, audio_sec: 2878, language_req: "auto", language_source: "detected",
  prompt: "", status: "done", progress: 1, eta_sec: null, queue_position: null, error: null, created_at: iso(3600_000),
  started_at: iso(3500_000), finished_at: iso(3000_000), processing_sec: 300, speed_x: 9.6, audio_available: true,
  documents: { status: "none", error: null, files: [] }, model: "large-v3", channels: 1, worker_label: "GPU worker", marks: [],
};
const JOBS = {
  "jt-sample": { ...base, id: "jt-sample", filename: "[sample] Weekly sync recording.webm", language: "nn", segment_count: SEGS.length, segments: SEGS },
  "jt-nospeech": { ...base, id: "jt-nospeech", filename: "[sample] Silent memo.webm", audio_sec: 12, processing_sec: 0.4, language: "nn", segment_count: 0, segments: [] },
};
const j = (r, body, status = 200) => r.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
async function stub(ctx) {
  await ctx.route(/\/api\/events(\?.*)?$/, (r) => r.abort());
  await ctx.route(/\/api\/jobs(\?.*)?$/, (r) => (r.request().method() === "GET" ? j(r, { items: Object.values(JOBS), next_cursor: null }) : r.abort()));
  await ctx.route(/\/api\/jobs\/jt-[a-z]+(\?.*)?$/, (r) => {
    const id = new URL(r.request().url()).pathname.split("/").pop();
    return r.request().method() === "GET" ? j(r, JOBS[id]) : r.abort();
  });
  await ctx.route(/\/api\/jobs\/jt-[a-z]+\/.+/, (r) => (r.request().method() === "GET" ? j(r, { error: "sample job" }, 404) : r.abort()));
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
const scrub = (p) => p.evaluate(() => {
  const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let n; (n = w.nextNode());) {
    const v = n.nodeValue.replace(/\/(home|Users)\/[^/\s"']+/g, "/Users/you").replace(/\b(10|172|192)\.\d{1,3}\.\d{1,3}\.\d{1,3}\b/g, "192.168.1.50");
    if (v !== n.nodeValue) n.nodeValue = v;
  }
});
async function side(b, theme, vp, sc, built) {
  const ctx = await b.newContext({ viewport: VPS[vp], deviceScaleFactor: 2, colorScheme: theme });
  await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch {} }, theme);
  await guard(ctx);
  await stub(ctx);
  if (built) await serveBuilt(ctx);
  const p = await ctx.newPage();
  for (let i = 0; i < 4; i++) {
    try { await p.goto(APP + "/" + sc.hash, { waitUntil: "load", timeout: 30000 }); break; }
    catch (e) { if (i === 3) throw e; await wait(p, 3000); }
  }
  await p.waitForSelector(sc.ready, { timeout: 30000 }).catch(() => console.log("!! not ready", sc.ready));
  await wait(p, 2500);
  if (sc.act) await sc.act(p);
  await scrub(p);
  const m = await p.evaluate(() => {
    const st = document.querySelector(".jtabs .sttabs");
    const tabs = [...document.querySelectorAll(".jtabs [role=tab]")].map((t) => { const r = t.getBoundingClientRect(); return [t.textContent.trim(), Math.round(r.left), Math.round(r.right), Math.round(r.height)]; });
    const sr = st && st.getBoundingClientRect();
    return { sw: document.documentElement.scrollWidth, iw: window.innerWidth, track: sr && [Math.round(sr.left), Math.round(sr.right)], tabs };
  });
  const el = await p.$(sc.sel);
  const s = el ? (await el.screenshot()).toString("base64") : (await p.screenshot({ fullPage: true })).toString("base64");
  await ctx.close();
  return { s, m };
}
async function pair(b, out, left, right, { title, note, theme, w, stack }) {
  const p = await b.newPage({ viewport: { width: w, height: 800 }, deviceScaleFactor: 1 });
  const bg = theme === "dark" ? "#05080d" : "#0f172a";
  const col = (lab, c, img) => `<div style="flex:1;min-width:0;width:100%"><div style="margin-bottom:10px;color:${c}">${lab}</div>${img ? `<img style="max-width:100%;border-radius:8px;border:1px solid #334155" src="data:image/png;base64,${img}">` : "<i>skipped</i>"}</div>`;
  await p.setContent(`<body style="margin:0;background:${bg};font:600 24px system-ui;color:#fff;padding:24px">
    <div style="font-size:30px;margin-bottom:6px">${title}</div><div style="font:400 19px system-ui;color:#cbd5e1;margin-bottom:18px">${note}</div>
    <div style="display:flex;gap:36px;align-items:flex-start;${stack ? "flex-direction:column" : ""}">
    ${col("CURRENT · live app (read-only)", "#fff", left)}${col("NEW · built web/ bundle (uncommitted) · [sample] data", "#93c5fd", right)}</div></body>`);
  await wait(p, 300);
  await p.screenshot({ path: path.join(OUT, out), fullPage: true });
  await p.close();
  console.log("wrote", out);
}
const tab = (name) => async (p) => { const t = p.getByRole("tab", { name: new RegExp("^" + name) }); if (await t.count()) { await t.first().click(); await wait(p, 900); } };
const SC = [
  ["job", "Finished job · Transcript tab (meta line, stats footnote, tab strip, Copy/Download, export + re-run splits)", { hash: "#/job/jt-sample", ready: ".card.job", sel: "main" }],
  ["summary", "Finished job · Summary tab open (active tab in view, Generate split)", { hash: "#/job/jt-sample", ready: ".card.job", sel: "main", act: tab("Summary") }],
  ["cleanup", "Finished job · Clean up tab (text-model picker)", { hash: "#/job/jt-sample", ready: ".card.job", sel: "main", act: tab("Clean up") }],
  ["nospeech", "Finished job with no speech (0 segments)", { hash: "#/job/jt-nospeech", ready: ".card.job", sel: "main" }],
  ["system", "System page tabs (same pattern)", { hash: "#/system", ready: ".sttabs", sel: ".stbar" }],
];
const NOTE = "LEFT = live :8010 as deployed (read-only, every non-GET aborted). RIGHT = the uncommitted web/ bundle on the same origin. Jobs are [sample] data on both sides; live events are cut. Nothing is written.";
(async () => {
  const b = await chromium.launch({ args: ["--disable-features=BlockInsecurePrivateNetworkRequests,PrivateNetworkAccessSendPreflights,PrivateNetworkAccessRespectPreflightResults,LocalNetworkAccessChecks"] });
  const log = [];
  // run.sh only forwards a fixed env list, so `JOB=390,320` picks the viewports too.
  const vps = (process.env.VPS || process.env.JOB || "390,320,desktop").split(",");
  for (const theme of ["dark", "light"]) for (const vp of vps) for (const [id, cap, sc] of SC) {
    if (ONLY.length && !ONLY.includes(id)) continue;
    if (vp === "desktop" && !["job", "summary"].includes(id)) continue;
    const L = process.env.SIDE === "new" ? null : await side(b, theme, vp, sc, false);
    const R = process.env.SIDE === "current" || !fs.existsSync(DIST) ? null : await side(b, theme, vp, sc, true);
    log.push({ id, theme, vp, current: L && L.m, new: R && R.m });
    const tag = vp === "desktop" ? "2560×1440" : vp === "390" ? "390×844" : "320×700";
    await pair(b, `${id}-${vp}-${theme}.png`, L && L.s, R && R.s, { title: `${cap} · ${tag} · 2× · ${theme}`, note: NOTE, theme, w: vp === "desktop" ? 5168 : vp === "390" ? 1660 : 1380, stack: vp === "desktop" });
  }
  fs.writeFileSync(path.join(OUT, "measure.json"), JSON.stringify(log, null, 1));
  await b.close();
})();
