/**
 * #80-16 P5 — the web recorder's "Link to a calendar event": CURRENT vs NEW captures on the Transcribe page.
 * VITE_MOCK preview of the current web source in Docker (container p8016-mockvite, :5186); read-only (non-GET aborted;
 * provider /models and /test stubbed; /api/calendar* answered here with [sample] events, never from a live app).
 *   APP_URL=http://<preview container IP>:5174 tools/run.sh p80-16-review.cjs      THEME=light · VP=phone
 * Writes review-out/p80/p80-16-*.png: idle page (CURRENT | A), idle zoom (CURRENT | A | B), recording zoom (CURRENT | A),
 * states sheet (A only). Recording uses Chromium's fake mic (mic-only mode; call mode needs a real share dialog).
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");
const APP = process.env.APP_URL || "http://host.docker.internal:5186";
if (/:9000\b/.test(APP)) throw new Error("never the live app");
const ROOT = path.resolve(__dirname, "..");
const OUT = path.join(ROOT, "review-out/p80");
fs.mkdirSync(OUT, { recursive: true });
const JS = fs.readFileSync(path.join(ROOT, "changes/80-16-recorder-event.js"), "utf8");
const VP = { desktop: { width: 2560, height: 1440 }, phone: { width: 390, height: 844 } };
const THEMES = process.env.THEME ? [process.env.THEME] : ["light", "dark"];
const VPS = process.env.VP ? [process.env.VP] : ["desktop", "phone"];
const ZOOM = "#p-transcribe section.newcard";
const wait = (p, ms) => p.waitForTimeout(ms);
const CAP = "[sample] data: the events “Q4 launch sync” (Work calendar, Teams, 5 invited) and “Design review” (Personal calendar, Meet) are invented; the rest is the VITE_MOCK preview's own sample data. Recording = Chromium's fake mic, Mic only. Read-only, non-GET aborted.";

async function open(b, theme, vp, { chg, state, rec, opts }) {
  const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, colorScheme: theme, timezoneId: "UTC", permissions: ["microphone"] });
  await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch {} }, theme);
  await ctx.route("**/*", (r) => {
    const req = r.request();
    const u = new URL(req.url());
    if (!["GET", "HEAD", "OPTIONS"].includes(req.method())) return r.abort();
    if (/\/api\/providers\/[^/]+\/(models|test)/.test(u.pathname)) return r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ models: [], source: "cache" }) });
    if (u.pathname.startsWith("/api/calendar")) return r.fulfill({ status: 200, contentType: "application/json", body: '{"items":[]}' });
    return r.fallback();
  });
  const p = await ctx.newPage();
  p.on("pageerror", (e) => console.log("  pageerror:", String(e.message).slice(0, 200)));
  await p.goto(APP + "/#/", { waitUntil: "load", timeout: 30000 });
  await wait(p, 2500);
  if (rec) {
    await p.locator("button.recbtn:visible").first().click();
    await wait(p, 2500);
  }
  if (opts) {
    await p.locator("button.optbtn:visible").first().click();
    await wait(p, 500);
  }
  if (chg) {
    await p.evaluate((s) => { window.__S8016 = s; }, { chg, state });
    await p.addScriptTag({ content: JS });
    await p.waitForFunction(() => window.__S8016_APPLIED === true, null, { timeout: 8000 }).catch(() => console.log("!! inject", chg, state));
  }
  await wait(p, 400);
  return { ctx, p };
}

const b64 = async (p, o) => (await p.screenshot(o || {})).toString("base64");
async function zoomShot(p, sel) {
  const full = await p.evaluate(() => document.documentElement.scrollHeight);
  const vs = p.viewportSize();
  if (full > vs.height) { await p.setViewportSize({ width: vs.width, height: Math.min(full, 6000) }); await wait(p, 300); }
  // rect after the resize: the phone Options sheet is position: fixed to the viewport bottom
  const r = await p.evaluate((q) => { const e = [...document.querySelectorAll(q)].find((x) => x.getClientRects().length); if (!e) return null; const b = e.getBoundingClientRect(); return { x: b.x, y: b.y + scrollY, w: b.width, h: b.height }; }, sel);
  if (!r) return null;
  return b64(p, { clip: { x: Math.max(0, r.x - 6), y: Math.max(0, r.y - 6), width: r.w + 12, height: Math.min(r.h + 12, 1400) } });
}

async function sheet(b, file, cols, { title, note, theme, scale, grid }) {
  const p = await b.newPage({ viewport: { width: 1200, height: 800 }, deviceScaleFactor: 1 });
  const bg = theme === "dark" ? "#05080d" : "#0f172a";
  const cells = cols.map(([lab, img], i) => `<div><div style="margin:0 0 8px;font-size:22px;max-width:1500px;${i ? "color:#93c5fd" : ""}">${lab}</div>${img ? `<img data-s="${scale}" style="display:block;border-radius:8px;border:1px solid #334155" src="data:image/png;base64,${img}">` : ""}</div>`).join("");
  await p.setContent(`<body style="margin:0;background:${bg};font:600 22px system-ui;color:#fff;padding:24px;width:max-content">
    <div style="font-size:34px;margin-bottom:6px">${title}</div><div style="font:400 18px system-ui;color:#cbd5e1;margin-bottom:18px;max-width:2400px">${note}</div>
    <div style="display:grid;grid-template-columns:repeat(${grid},max-content);gap:28px;align-items:start">${cells}</div></body>`);
  await p.evaluate(() => Promise.all([...document.images].map((i) => i.decode().then(() => { i.style.width = Math.round(i.naturalWidth / Number(i.dataset.s)) + "px"; }))));
  const sw = await p.evaluate(() => document.body.scrollWidth);
  await p.setViewportSize({ width: Math.max(1100, sw), height: 800 });
  await p.screenshot({ path: path.join(OUT, file), fullPage: true });
  await p.close();
  console.log("wrote", file);
}

(async () => {
  const b = await chromium.launch({ channel: "chromium", args: ["--disable-dev-shm-usage", "--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream", `--unsafely-treat-insecure-origin-as-secure=${APP}`] });
  const meta = [];
  const shot = async (theme, vp, o, whole) => {
    const { ctx, p } = await open(b, theme, vp, o);
    meta.push({ ...o, vp, theme, overflow: await p.evaluate(() => document.documentElement.scrollWidth - innerWidth) });
    const w = whole ? await b64(p) : null;
    const z = await zoomShot(p, o.opts && vp === "phone" ? ".optsheet" : ZOOM); // phone Options = the bottom sheet
    await ctx.close();
    return { w, z };
  };
  for (const theme of THEMES) for (const vp of VPS) {
    const tag = vp === "desktop" ? "2560×1440 · 2×" : "390×844 · 2×";
    const note = `${theme} · ${tag} · base = the current web source in the VITE_MOCK preview (port 5186) · NEW adds only this change · ${CAP}`;
    const T = "#80-16 · Web recorder: link the recording to the calendar event happening now";
    const cur = await shot(theme, vp, {}, true);
    const a = await shot(theme, vp, { chg: "A", state: "one" }, true);
    const bo = await shot(theme, vp, { chg: "B", opts: true });
    const co = await shot(theme, vp, { opts: true });
    const zs = vp === "desktop" ? 2 : 2;
    await sheet(b, `p80-16-recorder-event-${vp}-${theme}.png`, [["CURRENT · no word about the meeting", cur.w], ["A (recommended) · “Q4 launch sync · now · Teams  [Link]” above Record", a.w]], { title: T, note, theme, scale: vp === "desktop" ? 1.6 : 1, grid: 2 });
    await sheet(b, `p80-16-recorder-event-zoom-${vp}-${theme}.png`, [["CURRENT", cur.z], ["A (recommended) · a strip above Record (same style as “Goes into note”)", a.z], ["CURRENT · Options open", co.z], ["B · a “Calendar event” picker in Options + the summary line", bo.z]], { title: T + " — zoom, both options next to CURRENT", note, theme, scale: zs, grid: 2 });
    const rc = await shot(theme, vp, { rec: true });
    const ra = await shot(theme, vp, { chg: "A", state: "one", rec: true });
    await sheet(b, `p80-16R-recording-zoom-${vp}-${theme}.png`, [["CURRENT · recording", rc.z], ["A · the same strip under the timer while recording (link until you stop)", ra.z]], { title: "#80-16 · …while recording", note, theme, scale: zs, grid: 2 });
    const ST = [["one", "One event now → Link"], ["soon", "Starts within 5 min"], ["two", "Two events overlap"], ["twomenu", "Two events → Link ▾ picks one"], ["linked", "Linked → Unlink"], ["none", "No event now: nothing shown (= today)"], ["one+rec", "Recording, not linked yet"], ["linked+rec", "Recording, linked"]];
    const cells = [];
    for (const [k, lab] of ST) {
      const [state, r] = k.split("+");
      cells.push([lab, (await shot(theme, vp, { chg: "A", state, rec: !!r })).z]);
    }
    await sheet(b, `p80-16S-states-${vp}-${theme}.png`, cells, { title: "#80-16 · states (NEW only, option A)", note, theme, scale: zs, grid: vp === "desktop" ? 2 : 4 });
  }
  console.log("overflow > 0:", JSON.stringify(meta.filter((m) => m.overflow > 0)));
  await b.close();
})();
