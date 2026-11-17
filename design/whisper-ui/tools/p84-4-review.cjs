/**
 * #84-4 review (from p84-review.cjs) — CURRENT (live console, 84-3 live) vs NEW (changes/84-4-past.js injected):
 * System → Storage & access → Notes, "Past recordings" row. Read-only: every non-GET is aborted, /api/events is cut,
 * provider /models and /test are stubbed. Counts are [sample].
 *   tools/run.sh p84-4-review.cjs        THEME=light|dark · VP=desktop|phone · ONLY=4,4S
 * Writes review-out/p84-4/p84-<id>-<vp>-<theme>.png (2×).
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");
const APP = process.env.APP_URL || "http://host.docker.internal:9000";
const OUT = path.resolve(__dirname, "../review-out/p84-4");
const CHG = fs.readFileSync(path.resolve(__dirname, "../changes/84-4-past.js"), "utf8");
fs.mkdirSync(OUT, { recursive: true });
const VP = { desktop: { width: 2560, height: 1440 }, phone: { width: 390, height: 844 } };
const THEMES = process.env.THEME ? [process.env.THEME] : ["light", "dark"];
const VPS = process.env.VP ? [process.env.VP] : ["desktop", "phone"];


async function shoot(b, o, vp, theme) {
  const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, colorScheme: theme });
  await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch {} }, theme);
  await ctx.route("**/*", async (r) => {
    const req = r.request(), u = new URL(req.url());
    const json = (x) => r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(x) });
    if (/\/api\/providers\/[^/]+\/(models|test)/.test(u.pathname)) return json({ models: [], fetched_at: new Date().toISOString(), source: "cache" });
    if (u.pathname === "/api/events") return r.fulfill({ status: 200, contentType: "text/event-stream", body: ": review\n\n" });
    if (!["GET", "HEAD", "OPTIONS"].includes(req.method())) return r.abort();
        return r.fallback();
  });
  const p = await ctx.newPage();
  p.on("pageerror", (e) => console.log("  pageerror:", String(e.message).slice(0, 200)));
  await p.goto(`${APP}/${o.hash}`, { waitUntil: "domcontentloaded", timeout: 60000 });
  await p.waitForTimeout(3500);
  if (o.s84) {
    await p.evaluate((s) => (window.__S844 = s), o.s84);
    await p.evaluate(CHG);
  }
  await p.waitForTimeout(400);
  const overflow = await p.evaluate(() => document.documentElement.scrollWidth - innerWidth);
  const r = await p.evaluate((sel) => {
    const [a, z] = sel.map((q) => document.querySelector(q).getBoundingClientRect());
    return { x: a.left + scrollX, y: a.top + scrollY, r: z.right + scrollX, b: z.bottom + scrollY };
  }, o.sel);
  const ph = vp === "phone";
  const x = ph ? 0 : r.x - 8, w = ph ? 390 : Math.min(o.w || 1330, 2560 - x);
  const h = Math.min(r.b - r.y + 16, ph ? 1500 : o.maxH || 760);
  const buf = await p.screenshot({ fullPage: true, clip: { x, y: Math.max(0, r.y - 8 - (o.above || 0)), width: w, height: h + (o.above || 0) }, timeout: 120000 });
  await ctx.close();
  return { buf, overflow };
}

const img = (buf, w) => `<img style="display:block;border:1px solid #334155;border-radius:6px;width:${w}px" src="data:image/png;base64,${buf.toString("base64")}">`;
async function sheet(b, file, title, rows, ph, wide) {
  const W = ph ? 1000 : 2760, iw = ph ? 390 : wide ? 2300 : 1330;
  const cols = ph ? 2 : 2;
  const html = rows.map((row) => `<div style="display:grid;grid-template-columns:repeat(${Math.min(cols, row.length)},${iw}px);gap:${ph ? 40 : 50}px;margin:0 0 26px;align-items:start">${row
    .map((c) => `<div><div style="margin:0 0 8px;color:${c.lab.startsWith("NEW") ? "#93c5fd" : "#e2e8f0"}">${c.lab}${c.ov ? ` · overflow ${c.ov}px` : ""}</div>${img(c.buf, iw)}</div>`).join("")}</div>`).join("");
  const ctx = await b.newContext({ viewport: { width: W, height: 800 }, deviceScaleFactor: 2 });
  const p = await ctx.newPage();
  await p.setContent(`<body style="margin:0;padding:20px;background:#0f172a;color:#fff;font:600 ${ph ? 15 : 22}px system-ui"><h1 style="font-size:${ph ? 18 : 28}px;margin:0 0 16px">${title}</h1>${html}</body>`);
  await p.screenshot({ path: path.join(OUT, file), fullPage: true, timeout: 240000 });
  await ctx.close();
  console.log("wrote", file);
}

const H = "#/system?tab=storage&sec=notes";
const T = (lab, state, tabs = true) => ({ lab, o: { hash: H, sel: tabs ? [".sttabs", ".sysnotes"] : [".sysnotes", ".sysnotes"], w: 2300, s84: state && { state } } });
const SHEETS = [
  { id: "4", title: "84-4 Notes tile: Past recordings (count 5 is [sample])", rows: [[T("CURRENT · live (84-3 live)"), T("NEW · Past recordings row, idle", "idle")]] },
  { id: "4S", title: "84-4 states — NEW only (CURRENT has no row); counts are [sample]", rows: [
    [T("NEW · running (can leave the page)", "running", false), T("NEW · done, Why? closed", "done", false)],
    [T("NEW · done, Why? open", "done_open", false), T("NEW · nothing to do", "none", false)],
    [T("NEW · no text model", "no_model", false), T("NEW · cloud text model, cloud off", "cloud_off", false)],
  ] },
];

(async () => {
  const b = await chromium.launch({ args: ["--disable-dev-shm-usage"] });
  for (const theme of THEMES) for (const vp of VPS) {
    for (const sh of SHEETS.filter((s) => !process.env.ONLY || process.env.ONLY.split(",").includes(s.id))) {
      const rows = [];
      for (const row of sh.rows) {
        const out = [];
        for (const c of row) {
          const o = { ...c.o };
          if (vp === "phone") o.sel = [".sysnotes", ".sysnotes"];
          const s = await shoot(b, o, vp, theme);
          out.push({ lab: c.lab, buf: s.buf, ov: s.overflow });
        }
        rows.push(out);
      }
      const wide = vp === "desktop";
      await sheet(b, `p84-${sh.id}-${vp}-${theme}.png`, `${sh.title} · ${vp} ${vp === "phone" ? "390×844" : "2560×1440"} · ${theme}`, wide ? rows.flat().map((c) => [c]) : rows, vp === "phone", wide); // the tile is wide: CURRENT above NEW
    }
  }
  await b.close();
})();
