/**
 * #78 P4 S3 post-build check — CURRENT (main, before S3) vs NEW (the built S3 web) in two VITE_MOCK previews, for
 * comparison with the approved review-out/p78/ images. [sample] data only (web/mock/server.ts "P4 Speakers" block:
 * invented names, no voices). Every non-GET is aborted except the ones a shot needs to reach the mock (it holds no
 * real data); provider /models and /test are stubbed.
 *   APP_URL="http://<current ip>:5174|http://<new ip>:5174" tools/run.sh p78-built.cjs      ONLY=transcript,people · THEME=light · VP=phone
 * Writes review-out/p78/built/<shot>-<vp>-<theme>.png (CURRENT top / NEW bottom, 2×; zoom = the card) + measure.json.
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");
// run.sh passes APP_URL only: "<current>|<new>"
const [CUR, NEW] = (process.env.APP_URL || "").split("|");
const OUT = path.resolve(__dirname, "../review-out/p78/built");
fs.mkdirSync(OUT, { recursive: true });
const VP = { desktop: { width: 2560, height: 1440 }, phone: { width: 390, height: 844 } };
const ONLY = (process.env.ONLY || "").split(",").filter(Boolean);
const THEMES = process.env.THEME ? [process.env.THEME] : ["light", "dark"];
const VPS = process.env.VP ? [process.env.VP] : ["desktop", "phone"];
const wait = (p, ms) => p.waitForTimeout(ms);
const CONV = "01JMOCKCONV";

const SHOTS = [
  { id: "transcript", title: "78-1 C bubbles + A87 suggestion (Speaker 3: Nadia? Use · Dismiss)", hash: `#/job/${CONV}`, zoom: "section.card.job", maxH: 1500 },
  { id: "name", title: "78-2 Name a speaker (popover; phone: sheet)", hash: `#/job/${CONV}`, zoom: "section.card.job", maxH: 1500, act: async (p) => { await p.locator("ol.segs .bname", { hasText: "Speaker 3" }).first().click({ timeout: 3000 }); await wait(p, 700); await p.locator("#sp-name").fill("Nadia"); await wait(p, 300); }, full: true },
  { id: "line", title: "78-4 one line's speaker (menu)", hash: `#/job/${CONV}`, zoom: "section.card.job", maxH: 1500, act: async (p) => { const b = p.locator("ol.segs .lv").nth(1); await b.focus({ timeout: 3000 }); await b.click(); await wait(p, 600); }, full: true },
  { id: "call", title: "78-7 A a call: You (right) + the other side split into Omar / Speaker 2", hash: "#/job/01JMOCKCALL", zoom: "section.card.job", maxH: 1500 },
  { id: "tab", title: "78-5 Speakers tab after Transcript (count, 86% match)", hash: `#/job/${CONV}?tab=speakers`, zoom: "section.card.job", maxH: 1200 },
  { id: "noengine", title: "78-6 / 409 no_engine: Re-run ▾ → Find speakers on a < 1 min recording", hash: "#/job/01JMOCKCLIP20", zoom: "section.card.job .jh", maxH: 600, allow: /\/speakers\/run$/, act: async (p) => { await p.click('button[aria-label="More re-run languages"]'); await wait(p, 400); const f = p.getByRole("menuitem", { name: /Find speakers/ }); if (await f.count()) { await f.click(); await wait(p, 900); } }, full: true },
  { id: "failed", title: "78-6 failed strip (Try again)", hash: "FAILED", zoom: "section.card.job", maxH: 900 },
  { id: "people", title: "78-11 C People page + 78-12T nav", hash: "#/people", zoom: "main.page", maxH: 1400 },
  { id: "person", title: "78-12 a person opened (voices, Rename, Delete person…) ", hash: "#/people", zoom: "main.page", maxH: 1400, act: async (p) => { const b = p.getByRole("button", { name: "Details for Sara" }); if (await b.count()) { await b.click(); await wait(p, 400); } } },
  { id: "history", title: "78-14 History: name chip on each hit + Who spoke filter", hash: "#/history?q=API", zoom: "main.page .card", maxH: 1400 },
];

async function guard(ctx, sh) {
  await ctx.route("**/*", async (r) => {
    const req = r.request();
    const u = new URL(req.url());
    const json = (b, s = 200) => r.fulfill({ status: s, contentType: "application/json", body: JSON.stringify(b) });
    if (/\/api\/providers\/[^/]+\/(models|test)/.test(u.pathname)) return json({ models: [], fetched_at: new Date().toISOString(), source: "cache" });
    const ok = u.pathname === "/api/search" || (sh.allow && sh.allow.test(u.pathname));
    if (!["GET", "HEAD", "OPTIONS"].includes(req.method()) && !ok) return r.abort();
    return r.fallback();
  });
}

async function shoot(b, app, sh, vp, theme) {
  const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, colorScheme: theme });
  await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch {} }, theme);
  await ctx.request.get(`${app}/__mock/reset?freeze=1`);
  await guard(ctx, sh);
  const p = await ctx.newPage();
  p.on("pageerror", (e) => console.log("  pageerror:", String(e.message).slice(0, 200)));
  let hash = sh.hash;
  if (hash === "FAILED") {
    const jobs = await (await ctx.request.get(`${app}/api/jobs?limit=50`)).json();
    hash = `#/job/${jobs.items.find((j) => j.filename === "meeting-notes.ogg").id}`;
  }
  await p.goto(`${app}/${hash}`, { waitUntil: "load", timeout: 60000 });
  await wait(p, 2500);
  if (sh.act) await sh.act(p).catch((e) => console.log("  act:", sh.id, String(e.message).slice(0, 120)));
  await p.addStyleTag({ content: ".spin{animation:none!important}" });
  const overflow = await p.evaluate(() => document.documentElement.scrollWidth - innerWidth);
  const view = await p.screenshot({ type: "png" });
  let zoom = null;
  if (!sh.full || vp === "desktop") {
    const rect = await p.evaluate(([q]) => { const e = [...document.querySelectorAll(q)].find((x) => x.offsetParent); if (!e) return null; const r = e.getBoundingClientRect(); return { x: r.x + scrollX, y: r.y + scrollY, w: r.width, h: r.height }; }, [sh.zoom]);
    if (rect) {
      const full = await p.evaluate(() => document.documentElement.scrollHeight);
      if (full > VP[vp].height) await p.setViewportSize({ width: VP[vp].width, height: Math.min(full + 10, 6000) });
      await wait(p, 300);
      zoom = await p.screenshot({ type: "png", clip: { x: Math.max(0, rect.x - 6), y: Math.max(0, rect.y - 6), width: Math.min(rect.w + 12, VP[vp].width), height: Math.min(rect.h + 12, sh.maxH) } });
    }
  }
  await ctx.close();
  return { view, zoom, overflow };
}

async function sheet(b, file, title, a, bb, vp, theme, side) {
  const p = await b.newPage({ viewport: { width: 1200, height: 800 }, deviceScaleFactor: 1 });
  const img = (buf) => `data:image/png;base64,${buf.toString("base64")}`;
  const dir = side ? "row" : "column";
  await p.setContent(`<html><body style="margin:0;background:#0f172a;color:#fff;font:600 28px system-ui;padding:16px">
    <div style="font-size:34px;margin-bottom:6px">#78 P4 S3 built · ${title}</div>
    <div style="font:400 20px system-ui;color:#cbd5e1;margin-bottom:12px">${vp} ${VP[vp].width}×${VP[vp].height} · 2× · ${theme} · VITE_MOCK [sample] data · CURRENT = main before S3 · NEW = branch</div>
    <div style="display:flex;flex-direction:${dir};gap:16px;align-items:flex-start">
      <div><div style="margin:4px 0 8px">CURRENT</div><img src="${img(a)}" style="display:block;max-width:none"></div>
      <div><div style="margin:4px 0 8px;color:#93c5fd">NEW</div><img src="${img(bb)}" style="display:block;max-width:none"></div>
    </div></body></html>`);
  await wait(p, 200);
  await p.screenshot({ path: file, fullPage: true });
  await p.close();
}

(async () => {
  const b = await chromium.launch({ args: ["--disable-dev-shm-usage"] });
  const meta = [];
  for (const theme of THEMES) for (const vp of VPS) for (const sh of SHOTS) {
    if (ONLY.length && !ONLY.includes(sh.id)) continue;
    const c = await shoot(b, CUR, sh, vp, theme);
    const n = await shoot(b, NEW, sh, vp, theme);
    const base = `${sh.id}-${vp}-${theme}`;
    await sheet(b, path.join(OUT, `${base}.png`), sh.title, c.view, n.view, vp, theme, vp === "phone");
    if (c.zoom && n.zoom) await sheet(b, path.join(OUT, `${base}-zoom.png`), `${sh.title} — zoom`, c.zoom, n.zoom, vp, theme, vp === "phone");
    meta.push({ shot: base, overflow_current: c.overflow, overflow_new: n.overflow });
    console.log(base, "overflow", c.overflow, n.overflow);
  }
  fs.writeFileSync(path.join(OUT, "measure.json"), JSON.stringify(meta, null, 1));
  await b.close();
})();
