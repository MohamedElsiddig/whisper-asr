/**
 * #68 Mac S3 — System → Models on the Mac: CURRENT (the live app, read-only GET) vs NEW (the branch bundle in
 * review-out/p68mac/_dist-new, served against the same live GETs, with the Mac worker's list given the [sample]
 * Turbo · Arabic dialects row in three states). Non-GET aborted, provider routes stubbed (p52-lib guard), /api/events
 * dropped on NEW; /Users/<user> paths and private IPs are masked on the page. 2560×1440 + 390×844, 2×, light + dark.
 *
 *   (vite build → review-out/p68mac/_dist-new)  tools/run.sh p68mac-shot.cjs
 */
const { chromium, fs, path, ROOT, VP, wait, guard } = require("./p52-lib.cjs");

const APP = process.env.APP_URL || "http://host.docker.internal:9000";
const OUT = path.join(ROOT, "review-out/p68mac");
const DIST = path.join(OUT, "_dist-new");
const HASH = "#/system?tab=models";
const AR_ID = "large-v3-turbo-ar";
const arRow = (o = {}) => ({ id: AR_ID, name: "Whisper Turbo · Arabic dialects", present: false, loaded: false, size_bytes: 3235581408, default: false, downloadable: true,
  engine: "whisper", languages: ["ar"], licence: "apache-2.0", promptable: false, converted: true, convertible: false, ...o });
const DL = (o) => ({ status: "running", bytes: 3235581408, total: 3235581408, error: null, model_id: AR_ID, phase: "converting", code: null, elapsed_s: 24, ...o });
const STATES = [
  ["absent", "Not downloaded [sample row]", arRow(), null],
  ["conv", "Converting on this Mac [sample]", arRow(), DL()],
  ["ready", "Installed [sample] · no Unload / Remove on the Mac", arRow({ present: true, size_bytes: 1617884929 }), null],
];
const MIME = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml", ".png": "image/png", ".woff2": "font/woff2", ".json": "application/json", ".webmanifest": "application/manifest+json" };

async function serveNew(ctx, row, dl) {
  await ctx.route("**/*", async (r) => {
    const u = new URL(r.request().url());
    if (r.request().method() !== "GET") return r.abort();
    if (!u.pathname.startsWith("/api")) {
      let f = path.join(DIST, decodeURIComponent(u.pathname));
      if (!f.startsWith(DIST) || !fs.existsSync(f) || fs.statSync(f).isDirectory()) f = path.join(DIST, "index.html");
      return r.fulfill({ status: 200, contentType: MIME[path.extname(f)] || "application/octet-stream", body: fs.readFileSync(f) });
    }
    if (u.pathname === "/api/events") return r.abort();
    if (u.pathname !== "/api/workers" && u.pathname !== "/api/health") return r.fallback();
    const res = await r.fetch();
    const j = await res.json();
    if (u.pathname === "/api/workers") for (const w of j.workers) if (w.kind === "native") Object.assign(w, { models: [...(w.models || []), row], download: dl });
    if (u.pathname === "/api/health" && j.worker) j.worker.download = dl;
    return r.fulfill({ response: res, json: j });
  });
}

async function open(b, theme, vp, state) {
  const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, colorScheme: theme });
  await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch {} }, theme);
  await guard(ctx);
  if (state) await serveNew(ctx, state[2], state[3]); // registered last = matched first
  const p = await ctx.newPage();
  await p.goto(APP + "/" + HASH, { waitUntil: "load", timeout: 30000 });
  await p.waitForSelector(".models .mlist .mrow", { timeout: 30000 });
  await wait(p, 1800);
  await p.evaluate(() => {
    const fix = (v) => v.replace(/\/Users\/[^/\s]+/g, "/Users/you").replace(/\b(?:10|172|192)\.\d{1,3}\.\d{1,3}\.\d{1,3}\b/g, "192.168.1.50");
    const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let n; (n = w.nextNode());) { const v = fix(n.nodeValue); if (v !== n.nodeValue) n.nodeValue = v; }
    document.querySelectorAll("body *").forEach((h) => { const ps = getComputedStyle(h).position; if (ps === "sticky" || ps === "fixed") h.style.position = "static"; });
  });
  const c = await p.evaluate(() => {
    const top = document.querySelector(".models");
    top.scrollIntoView({ block: "start" });
    const r = top.getBoundingClientRect(), pd = 8;
    return { x: Math.max(0, r.x - pd), y: Math.max(0, r.y + scrollY - pd), width: Math.min(r.width + pd * 2, document.documentElement.clientWidth - Math.max(0, r.x - pd)), height: r.height + pd * 2 };
  });
  const img = (await p.screenshot({ clip: c, fullPage: true })).toString("base64");
  const sw = await p.evaluate(() => document.documentElement.scrollWidth);
  await ctx.close();
  return { img, sw };
}

async function sheet(b, out, panels, title, vp, theme) {
  const desk = vp === "desktop";
  const p = await b.newPage({ viewport: { width: desk ? 2560 : 400 * panels.length, height: 800 }, deviceScaleFactor: 2 });
  const cell = (x) => `<div style="flex:1;min-width:0"><div style="margin-bottom:8px;color:${x.c}">${x.label}</div><img style="width:100%;border-radius:8px;border:1px solid #334155;display:block" src="data:image/png;base64,${x.b}"></div>`;
  await p.setContent(`<body style="margin:0;background:${theme === "dark" ? "#05080d" : "#0f172a"};font:600 ${desk ? 24 : 13}px system-ui;color:#fff;padding:${desk ? 28 : 12}px">
    <div style="font-size:${desk ? 30 : 15}px;margin-bottom:6px">${title}</div>
    <div style="font:400 ${desk ? 19 : 11}px/1.4 system-ui;color:#cbd5e1;margin-bottom:12px">CURRENT = live app (read-only GET). NEW = branch p68mac bundle on the same live GETs, the Mac worker given the [sample] Turbo · Arabic dialects row. Paths and IPs masked.</div>
    <div style="display:flex;gap:${desk ? 24 : 10}px;align-items:flex-start;${desk ? "flex-direction:column" : ""}">${panels.map(cell).join("")}</div></body>`);
  await wait(p, 300);
  await p.screenshot({ path: path.join(OUT, out), fullPage: true });
  await p.close();
  console.log("wrote", out);
}

(async () => {
  if (!fs.existsSync(path.join(DIST, "index.html"))) throw new Error(`no bundle at ${DIST}`);
  const b = await chromium.launch();
  for (const theme of ["light", "dark"]) for (const vp of ["desktop", "phone"]) {
    const cur = await open(b, theme, vp, null);
    const panels = [{ label: "CURRENT · live app", c: "#fff", b: cur.img }];
    for (const s of STATES) {
      const n = await open(b, theme, vp, s);
      panels.push({ label: `NEW · ${s[1]}`, c: "#93c5fd", b: n.img });
      if (vp === "phone") console.log(JSON.stringify({ theme, state: s[0], scrollWidth: n.sw }));
    }
    await sheet(b, `p68mac-models-${vp}-${theme}.png`, panels, `#68 Mac · System → Models · ${vp === "desktop" ? "2560×1440" : "390×844"} · 2× · ${theme}`, vp, theme);
  }
  await b.close();
})().catch((e) => { console.error(e); process.exit(1); });
