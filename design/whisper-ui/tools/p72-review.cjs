/**
 * #72 Dictation history — CURRENT vs NEW captures for placement options A / B / C, the history switch (D) and B's states.
 * Runs against the VITE_MOCK preview of the current web source (#71 built) in Docker — sample data only, nothing of the
 * owner's is read. Read-only anyway: every non-GET is aborted, /api/providers/{id}/models and /test are stubbed.
 * Both sides get the same [sample] dictation takes: CURRENT shows them as today's anonymous take.wav / rec.wav API jobs,
 * NEW injects changes/72-dictation-history.js for the option.
 *   docker run … p72-mockvite (see the #72 spec) then:  APP_URL=http://host.docker.internal:5174 tools/run.sh p72-review.cjs
 *   ONLY=B,C · THEME=light · VP=desktop
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");
const { sample, todaysJobs, jobDetail, DICTATE } = require("./p72-sample.cjs");
const APP = process.env.APP_URL || "http://host.docker.internal:5174";
const ROOT = path.resolve(__dirname, "..");
const OUT = path.join(ROOT, "review-out/p72");
fs.mkdirSync(OUT, { recursive: true });
const JS = fs.readFileSync(path.join(ROOT, "changes/72-dictation-history.js"), "utf8");
const VP = { desktop: { width: 2560, height: 1440 }, phone: { width: 390, height: 844 } };
const ONLY = (process.env.ONLY || "").split(",").filter(Boolean);
const THEMES = process.env.THEME ? [process.env.THEME] : ["light", "dark"];
const VPS = process.env.VP ? [process.env.VP] : ["desktop", "phone"];
const wait = (p, ms) => p.waitForTimeout(ms);
const NOW = Date.now();
const DATA = sample(NOW);
const CAP = "[sample] data: the 8 dictation takes (texts, apps, times) are invented for this review; every other row and card is the VITE_MOCK preview's own sample data. Read-only, non-GET aborted.";

const SC = [
  { id: "A1", slug: "history-source-dictation", hash: "#/history", opt: "A-hist", zoom: [{ sel: "#p-history section.card.srch", maxH: 760 }],
    t: "Option A · History: Source filter “Dictation”", cur: "CURRENT · History today — the same takes are anonymous take.wav / rec.wav “API” rows", nw: "NEW · A — Source: Dictation (text, app, step status, Copy in the row)" },
  { id: "A2", slug: "job-dictation-panel", hash: "#/job/01JSAMPLEDICT0002", opt: "A-job", zoom: [{ sel: "#p-job .p72-jp|#p-job section.card.job", maxH: 1300 }],
    t: "Option A · job page: a Dictation panel above the transcript", cur: "CURRENT · today's job page for the take (take.wav)", nw: "NEW · A — Dictation panel: texts, steps, Copy, Re-transcribe, Re-run clean-up" },
  { id: "B", slug: "own-dictation-page", hash: "#/history", opt: "B", x: { expand: "smp-d2" }, zoom: [{ sel: ".side .nav, .mtabs", maxH: 400 }, { sel: "#p-history section.card:not([style*='none'])", maxH: 1000 }],
    t: "Option B · its own Dictation page in the sidebar (recommended)", cur: "CURRENT · where the takes are today (History, as “API” rows)", nw: "NEW · B — Dictation page, one take opened (Slack, clean-up timed out)" },
  { id: "C", slug: "system-recent-dictations", hash: "#/system?sec=dictation", opt: "C", zoom: [{ sel: ".sysd-main", maxH: 1500 }],
    t: "Option C · System → Machines & models → Dictation: “Recent dictations”", cur: "CURRENT · System → Dictation today", nw: "NEW · C — Recent dictations under the Dictation card (last 20)" },
  { id: "D", slug: "keep-history-switch", hash: "#/system?sec=dictation", opt: "D", zoom: [{ sel: "#dict-card", maxH: 1200 }],
    t: "With any option · “Keep dictation history” switch in System → Dictation", cur: "CURRENT · Dictation card today", nw: "NEW · Dictation history row: Keep dictation history (on by default)" },
];

async function guard(ctx) {
  await ctx.route("**/*", async (r) => {
    const req = r.request();
    const m = req.method();
    if (!["GET", "HEAD", "OPTIONS"].includes(m)) return r.abort(); // read-only
    const u = new URL(req.url());
    const json = (b) => r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(b) });
    if (/\/api\/providers\/[^/]+\/(models|test)/.test(u.pathname)) return json({ models: [], fetched_at: new Date().toISOString(), source: "cache" });
    if (u.pathname === "/api/dictate") return json(DICTATE);
    const jm = u.pathname.match(/^\/api\/jobs\/(01JSAMPLEDICT\d+)$/);
    if (jm) { const e = DATA.find((d) => d.job === jm[1]); return e ? json(jobDetail(e)) : r.fulfill({ status: 404, body: "{}" }); }
    if (u.pathname === "/api/jobs" && !u.searchParams.get("cursor")) {
      const res = await r.fetch();
      const body = await res.json();
      const items = [...todaysJobs(DATA), ...body.items].sort((a, b) => b.created_at.localeCompare(a.created_at));
      return json({ ...body, items });
    }
    return r.fallback();
  });
}

async function open(b, theme, vp, sc, side, x = {}) {
  const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, colorScheme: theme });
  await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch {} }, theme);
  await guard(ctx);
  const p = await ctx.newPage();
  p.on("pageerror", (e) => console.log("  pageerror:", String(e.message).slice(0, 200)));
  await p.goto(APP + "/" + sc.hash, { waitUntil: "load", timeout: 30000 });
  await wait(p, 3000);
  if (side === "new") {
    await p.evaluate((s) => { window.__S72 = s; window.__S72_APPLIED = false; }, { opt: sc.opt, data: DATA, ...(sc.x || {}), ...x });
    await p.addScriptTag({ content: JS });
    await p.waitForFunction(() => window.__S72_APPLIED === true, null, { timeout: 8000 }).catch(() => console.log("!! inject", sc.id));
    await wait(p, 400);
  }
  return { ctx, p };
}

async function grow(p, vp) {
  const full = await p.evaluate(() => { let mx = document.documentElement.scrollHeight; document.querySelectorAll("*").forEach((e) => { if (e.clientHeight > innerHeight * 0.6 && e.scrollHeight > e.clientHeight + 4 && /auto|scroll/.test(getComputedStyle(e).overflowY)) mx = Math.max(mx, e.scrollHeight + e.getBoundingClientRect().top); }); return Math.ceil(mx); });
  if (full > VP[vp].height) { await p.setViewportSize({ width: VP[vp].width, height: Math.min(full + 10, 9000) }); await wait(p, 400); }
}
const rectOf = (p, sel) => p.evaluate((qs) => {
  const rs = qs.split("|").map((q) => [...document.querySelectorAll(q)].find((x) => x.offsetParent && getComputedStyle(x).display !== "none")).filter(Boolean).map((e) => e.getBoundingClientRect());
  if (!rs.length) return null;
  const x = Math.min(...rs.map((r) => r.x)), y = Math.min(...rs.map((r) => r.y));
  return { x, y, w: Math.max(...rs.map((r) => r.right)) - x, h: Math.max(...rs.map((r) => r.bottom)) - y };
}, sel);
const b64 = async (p, o) => (await p.screenshot(o || {})).toString("base64");

async function compose(b, file, cols, { title, note, theme, w, stack }) {
  const p = await b.newPage({ viewport: { width: 1200, height: 800 }, deviceScaleFactor: 1 });
  const bg = theme === "dark" ? "#05080d" : "#0f172a";
  const html = cols.map(([lab, imgs], i) => `<div style="flex:none"><div style="margin:0 0 10px;font-size:26px;${i ? "color:#93c5fd" : ""}">${lab}</div>${imgs.map((s) => `<img data-w="${w}" style="display:block;margin:0 0 14px;border-radius:8px;border:1px solid #334155" src="data:image/png;base64,${s}">`).join("")}</div>`).join("");
  await p.setContent(`<body style="margin:0;background:${bg};font:600 24px system-ui;color:#fff;padding:24px;width:max-content">
    <div style="font-size:36px;margin-bottom:6px">${title}</div><div style="font:400 19px system-ui;color:#cbd5e1;margin-bottom:18px;max-width:2400px">${note}</div>
    <div style="display:flex;gap:36px;align-items:flex-start;${stack ? "flex-direction:column" : ""}">${html}</div></body>`);
  await p.evaluate(() => Promise.all([...document.images].map((i) => i.decode().then(() => { const w = i.dataset.w; i.style.width = (w.endsWith("x") ? Math.round(i.naturalWidth / Number(w.slice(0, -1))) : Number(w)) + "px"; }))));
  const sw = await p.evaluate(() => document.body.scrollWidth);
  await p.setViewportSize({ width: Math.max(1100, sw), height: 800 });
  await wait(p, 200);
  await p.screenshot({ path: path.join(OUT, file), fullPage: true });
  await p.close();
  console.log("wrote", file);
}

const STATES = ["menu", "retx", "copied", "confirm", "empty", "off", "error", "loading"];

(async () => {
  const b = await chromium.launch({ args: ["--disable-dev-shm-usage"] });
  const meta = [];
  for (const theme of THEMES) for (const vp of VPS) {
    const tag = vp === "desktop" ? "2560×1440 · 2×" : "390×844 · 2×";
    for (const sc of SC) {
      if (ONLY.length && !ONLY.includes(sc.id)) continue;
      const mains = {}, zooms = { cur: [], new: [] };
      for (const side of ["cur", "new"]) {
        const { ctx, p } = await open(b, theme, vp, sc, side);
        meta.push({ id: sc.id, side, vp, theme, overflow: await p.evaluate(() => document.documentElement.scrollWidth - innerWidth) });
        if (vp === "phone") await grow(p, vp);
        mains[side] = await b64(p);
        if (vp === "desktop") await grow(p, vp);
        for (const z of sc.zoom) {
          const r = await rectOf(p, z.sel);
          if (r) zooms[side].push(await b64(p, { clip: { x: Math.max(0, r.x - 6), y: Math.max(0, r.y - 6), width: r.w + 12, height: Math.min(r.h + 12, vp === "phone" ? z.maxH * 2 : z.maxH) } }));
        }
        await ctx.close();
      }
      const note = `${theme} · ${tag} · base = the current build (#71 System layout d, live on the Mac) in the VITE_MOCK preview · NEW adds only this change · ${CAP}`;
      await compose(b, `p72-${sc.id}-${sc.slug}-${vp}-${theme}.png`, [[sc.cur, [mains.cur]], [sc.nw, [mains.new]]], { title: `#72 · ${sc.t}`, note, theme, w: vp === "desktop" ? "1600" : "2x" });
      await compose(b, `p72-${sc.id}-${sc.slug}-zoom-${vp}-${theme}.png`, [[sc.cur, zooms.cur], [sc.nw, zooms.new]], { title: `#72 · ${sc.t} — zoom on what changes`, note, theme, w: vp === "desktop" ? "1.6x" : "1.4x", stack: vp === "desktop" });
    }
    if (!ONLY.length || ONLY.includes("BS")) {
      // B's states, NEW only (each next to the list it replaces): one crop of the card per state
      const shots = [];
      for (const st of STATES) {
        const sc = SC.find((s) => s.id === "B");
        const { ctx, p } = await open(b, theme, vp, sc, "new", { state: st, expand: st === "retx" ? "smp-d2" : null, on: "smp-d1" });
        if (vp === "phone") await grow(p, vp);
        const r = await rectOf(p, "#p-history section.card:not([style*='none'])");
        shots.push([st, await b64(p, { clip: { x: r.x - 6, y: r.y - 6, width: r.w + 12, height: Math.min(r.h + 12, vp === "phone" ? 1500 : st === "retx" ? 700 : 520) } })]);
        await ctx.close();
      }
      const LAB = { menu: "⋯ menu", retx: "Re-transcribe… (model choice)", copied: "Copy → Copied (2 s)", confirm: "Clear dictation history… → confirm", empty: "Empty", off: "History switched off", error: "Couldn't load", loading: "Loading (fixed-height rows)" };
      const p = await b.newPage({ viewport: { width: 1200, height: 800 } });
      const bg = theme === "dark" ? "#05080d" : "#0f172a";
      const cols = vp === "desktop" ? 1 : 4;
      await p.setContent(`<body style="margin:0;background:${bg};font:600 22px system-ui;color:#fff;padding:24px;width:max-content">
        <div style="font-size:34px;margin-bottom:6px">#72 · Option B — states of the Dictation page (NEW only)</div>
        <div style="font:400 18px system-ui;color:#cbd5e1;margin-bottom:18px;max-width:2400px">${theme} · ${tag} · ${CAP}</div>
        <div style="display:grid;grid-template-columns:repeat(${cols},max-content);gap:26px">${shots.map(([s, i]) => `<div><div style="margin-bottom:8px;color:#93c5fd">${LAB[s]}</div><img data-s="${vp === "desktop" ? 1.6 : 2}" style="display:block;border-radius:8px;border:1px solid #334155" src="data:image/png;base64,${i}"></div>`).join("")}</div></body>`);
      await p.evaluate(() => Promise.all([...document.images].map((i) => i.decode().then(() => { i.style.width = Math.round(i.naturalWidth / Number(i.dataset.s)) + "px"; }))));
      const sw = await p.evaluate(() => document.body.scrollWidth);
      await p.setViewportSize({ width: sw, height: 800 });
      await p.screenshot({ path: path.join(OUT, `p72-B-states-${vp}-${theme}.png`), fullPage: true });
      await p.close();
      console.log("wrote", `p72-B-states-${vp}-${theme}.png`);
    }
  }
  fs.writeFileSync(path.join(OUT, "measure.json"), JSON.stringify(meta, null, 1));
  console.log("overflow > 0:", JSON.stringify(meta.filter((m) => m.overflow > 0)));
  await b.close();
})();
