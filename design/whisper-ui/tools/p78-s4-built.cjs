/**
 * #78 P4 S4 post-build check — the BUILT 78-12 buttons S3 left out (Record a voice sample…, Find in past recordings,
 * voice Play) and the How this works link (78-5 / 78-11 footer): CURRENT (HEAD before S4) vs NEW (the branch), each in
 * its own VITE_MOCK preview, for comparison with review-out/p78/p78-12-*, p78-12S-*, p78-5-*. [sample] data only
 * (web/mock/server.ts "P4 Speakers"); every non-GET is aborted except the ones a shot needs to reach the mock (it holds
 * no real data; the speaker engine is off, so a sample answers no_engine); provider /models and /test are stubbed.
 *   APP_URL="http://<current ip>:5174|http://<new ip>:5174" tools/run.sh p78-s4-built.cjs      ONLY=person,find · THEME=light
 * Writes review-out/p78/built/s4-<shot>-<vp>-<theme>.png (CURRENT / NEW, 2×; zoom = the card) + measure-s4.json.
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

const details = (name) => async (p) => { await p.getByRole("button", { name: `Details for ${name}` }).click({ timeout: 3000 }); await wait(p, 400); };
const SHOTS = [
  { id: "person", title: "78-12 Sara opened: voice Play, Record a voice sample…, Find in past recordings", hash: "#/people", zoom: "main.page", maxH: 1400, act: details("Sara") },
  { id: "find", title: "78-12 Find in past recordings → suggestions (score, Play, This is Sara; nothing applied)", hash: "#/people", zoom: "main.page", maxH: 1600, allow: /\/match$/,
    act: async (p) => { await details("Sara")(p); const f = p.getByRole("button", { name: "Find in past recordings" }); if (await f.count()) { await f.click(); await wait(p, 900); } } },
  { id: "record", title: "78-12 Record a voice sample (agreed tick first)", hash: "#/people", zoom: "main.page", maxH: 1400, full: true,
    act: async (p) => { await details("Lina")(p); const r = p.getByRole("button", { name: "Record a voice sample…" }); if (await r.count()) { await r.click(); await wait(p, 400); await p.getByRole("checkbox", { name: /Lina agreed/ }).check(); await wait(p, 200); } } },
  { id: "record-noengine", title: "78-12 a sample on a server without the speaker engine (409 no_engine)", hash: "#/people", zoom: "main.page", maxH: 1400, full: true, allow: /\/api\/people\/[^/]+(\/voiceprints\/sample)?$/,
    act: async (p) => { await details("Lina")(p); const r = p.getByRole("button", { name: "Record a voice sample…" }); if (await r.count()) { await r.click(); await wait(p, 400); await p.getByRole("checkbox", { name: /Lina agreed/ }).check(); await p.locator(".li-dlg input[type=file]").setInputFiles({ name: "sample.webm", mimeType: "audio/webm", buffer: Buffer.alloc(64) }); await wait(p, 900); } } },
  { id: "tab-how", title: "78-5 Speakers tab: Play (speaker clip) + How this works opened", hash: "#/job/01JMOCKCONV?tab=speakers", zoom: "section.card.job", maxH: 1400,
    act: async (p) => { const h = p.locator("summary", { hasText: "How this works" }); if (await h.count()) { await h.click(); await wait(p, 300); } } },
  { id: "people-how", title: "78-11 People footer: How this works opened", hash: "#/people", zoom: "main.page", maxH: 1400,
    act: async (p) => { const h = p.locator("summary", { hasText: "How this works" }); if (await h.count()) { await h.click(); await wait(p, 300); } } },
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
    <div style="font-size:34px;margin-bottom:6px">#78 P4 S4 built · ${title}</div>
    <div style="font:400 20px system-ui;color:#cbd5e1;margin-bottom:12px">${vp} ${VP[vp].width}×${VP[vp].height} · 2× · ${theme} · VITE_MOCK [sample] data · CURRENT = HEAD before S4 · NEW = branch</div>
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
    const base = `s4-${sh.id}-${vp}-${theme}`;
    await sheet(b, path.join(OUT, `${base}.png`), sh.title, c.view, n.view, vp, theme, vp === "phone");
    if (c.zoom && n.zoom) await sheet(b, path.join(OUT, `${base}-zoom.png`), `${sh.title} — zoom`, c.zoom, n.zoom, vp, theme, vp === "phone");
    meta.push({ shot: base, overflow_current: c.overflow, overflow_new: n.overflow });
    console.log(base, "overflow", c.overflow, n.overflow);
  }
  fs.writeFileSync(path.join(OUT, "measure-s4.json"), JSON.stringify(meta, null, 1));
  await b.close();
})();
