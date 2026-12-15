/**
 * #96 Live translation subtitles — CURRENT vs NEW captures on the Transcribe page while recording with Live on.
 * VITE_MOCK preview of the current web source (container whisper-ui-preview); read-only: non-GET aborted except the
 * mock's own /api/live/* (in-memory preview), provider /models and /test stubbed. The Live list is fed fixed [sample]
 * lines here (audio replies routed), recording = Chromium's fake mic. NEW = changes/96-live-subtitles.js injected.
 *   APP_URL=http://<preview container IP>:5173 tools/run.sh p96-review.cjs        THEME=light · VP=phone · ONLY=96-2
 * Writes review-out/p96-live-subtitles/*.png (2560×1440 + 390×844, 2×), checks.json,
 * and mockups/p96-live-subtitles.html (self-contained: the app's CSS + the injected card per state, light/dark toggle).
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");
const APP = process.env.APP_URL || "http://host.docker.internal:5174";
if (/:(9000|8010)\b/.test(APP)) throw new Error("never the live app");
const ROOT = path.resolve(__dirname, "..");
const OUT = path.join(ROOT, "review-out/p96-live-subtitles");
fs.mkdirSync(OUT, { recursive: true });
const JS = fs.readFileSync(path.join(ROOT, "changes/96-live-subtitles.js"), "utf8");
const VP = { desktop: { width: 2560, height: 1440 }, phone: { width: 390, height: 844 } };
const THEMES = process.env.THEME ? [process.env.THEME] : ["light", "dark"];
const VPS = process.env.VP ? [process.env.VP] : ["desktop", "phone"];
const ONLY = (process.env.ONLY || "").split(",").filter(Boolean);
const wait = (p, ms) => p.waitForTimeout(ms);
const CAP = "VITE_MOCK preview of the current web source · Live lines and their English are [sample] (written for this review, no model ran) · fake mic, Mic only · read-only";

const AR = ["طيب، خلينا نبدأ بمراجعة الجدول.", "أول نقطة هي صفحة التسجيل الجديدة.", "لازم يكون عندنا قائمة تحقق واضحة قبل الإطلاق.", "خلينا نحط موعد مراجعة يوم الأحد."];
const EN = ["Okay, let's start with the agenda.", "First item: the new sign-up page.", "We need a clear checklist before launch.", "Sunday works for the review."];
const segs = (lang) => {
  const t = lang === "en" ? EN : AR;
  return [...t.map((text, i) => ({ start: i * 3, end: i * 3 + 2.6, text, speaker: null, final: true })),
    { start: 12, end: 13.5, text: lang === "en" ? "Great, I'll send the" : "تمام، أنا راح أرسل", speaker: null, final: false }];
};

// [id, slug, title, crop, [label, opts] per side]
const CH = [
  ["96-1", "switch-options", "Options · “English subtitles” row under Live model (only while Live is on)", "opts",
    [["CURRENT · Options, Live on", { opts: true }], ["NEW · one more row: English subtitles · On", { opts: true, subs: true }]]],
  ["96-1R", "switch-recorder", "Recorder top row · the same switch after Live speed, while recording", ".dz.rec",
    [["CURRENT · recording, Live on", { rec: true }], ["NEW · English subtitles · On after Live speed", { rec: true, subs: true }]]],
  ["96-2", "subtitle-line", "Live panel · a muted English line under each finished Arabic line", "section.livep",
    [["CURRENT · Live lines (Arabic)", { rec: true }], ["NEW · English under each finished line; none under “… listening”", { rec: true, subs: true, state: "on" }]]],
  ["96-3", "paused", "Live panel · subtitles paused (LM Studio off) + Retry; Live and recording carry on", "section.livep",
    [["CURRENT · Live lines", { rec: true }], ["NEW · paused strip, the existing Live-paused style", { rec: true, subs: true, state: "p-lm" }]]],
];
const STATES = [
  ["Loading · first line", { state: "loading" }],
  ["Paused · no text model", { state: "p-model" }],
  ["Paused · GPU memory", { state: "p-gpu" }],
  ["Behind · merged + given up", { state: "behind" }],
  ["English speech · nothing to translate", { state: "english", lang: "en" }],
];
const want = (id) => !ONLY.length || ONLY.includes(id);

async function open(b, theme, vp, o) {
  const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, colorScheme: theme, timezoneId: "UTC", permissions: ["microphone"] });
  await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); localStorage.setItem("liveOn", "on"); } catch {} }, theme);
  await ctx.route("**/*", (r) => {
    const req = r.request();
    const u = new URL(req.url());
    if (/^\/api\/live\/sessions\/[^/]+\/audio/.test(u.pathname))
      return r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ segments: segs(o.lang), language: o.lang || "ar" }) });
    if (/\/api\/providers\/[^/]+\/(models|test)/.test(u.pathname)) return r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ models: [], source: "cache" }) });
    if (u.pathname.startsWith("/api/calendar")) return r.fulfill({ status: 200, contentType: "application/json", body: '{"items":[]}' });
    if (!["GET", "HEAD", "OPTIONS"].includes(req.method()) && !u.pathname.startsWith("/api/live/") && !u.pathname.startsWith("/api/consent")) return r.abort();
    return r.fallback();
  });
  const p = await ctx.newPage();
  p.on("pageerror", (e) => console.log("  pageerror:", String(e.message).slice(0, 200)));
  await p.goto(APP + "/#/", { waitUntil: "load", timeout: 30000 });
  await wait(p, 2500);
  if (o.rec) {
    await p.locator("button.recbtn:visible").first().click();
    await wait(p, 500);
    const ok = p.getByRole("button", { name: /I understand/ }); // the one-time recording-consent reminder
    if (await ok.count()) await ok.first().click();
    await p.waitForSelector(".livep li.lline", { timeout: 20000 }).catch(() => console.log("!! no live lines"));
    await wait(p, 800);
  }
  if (o.opts) {
    await p.locator("button.optbtn:visible").first().click();
    await wait(p, 600);
  }
  if (o.subs || o.state) {
    await p.evaluate((s) => { window.__S96 = s; window.__S96_APPLIED = false; }, { subs: !!o.subs, state: o.state || "" });
    await p.addScriptTag({ content: JS });
    await p.waitForFunction(() => window.__S96_APPLIED === true, null, { timeout: 8000 }).catch(() => console.log("!! inject", o.state));
  }
  await wait(p, 300);
  return { ctx, p };
}

async function crop(p, sel, vp) {
  if (sel === "opts") sel = vp === "phone" ? ".optsheet" : ".optdrw";
  await p.evaluate(() => document.querySelectorAll("body *").forEach((h) => { if (getComputedStyle(h).position === "sticky") h.style.position = "static"; }));
  const full = await p.evaluate(() => document.documentElement.scrollHeight);
  if (full > VP[vp].height) { await p.setViewportSize({ width: VP[vp].width, height: Math.min(full, 4000) }); await wait(p, 300); }
  const r = await p.evaluate((q) => { const e = [...document.querySelectorAll(q)].find((x) => x.getClientRects().length); if (!e) return null; const b = e.getBoundingClientRect(); return { x: b.x, y: b.y + scrollY, w: b.width, h: b.height }; }, sel);
  if (!r) { console.log("!! no crop", sel); return (await p.screenshot()).toString("base64"); }
  return (await p.screenshot({ clip: { x: Math.max(0, r.x - 8), y: Math.max(0, r.y - 8), width: Math.min(r.w + 16, VP[vp].width), height: r.h + 16 } })).toString("base64");
}

/** WCAG contrast of the new text against its painted background + Retry / switch heights + page overflow. */
async function checks(p) {
  return p.evaluate(() => {
    const rgb = (s) => (s.match(/[\d.]+/g) || []).map(Number);
    const lum = ([r, g, b]) => { const f = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; }; return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b); };
    const bg = (e) => { for (; e; e = e.parentElement) { const c = rgb(getComputedStyle(e).backgroundColor); if (c.length === 3 || (c.length === 4 && c[3] > 0.5)) return c.slice(0, 3); } return [255, 255, 255]; };
    const cr = (e) => { const a = lum(rgb(getComputedStyle(e).color)), b = lum(bg(e)); return +((Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05)).toFixed(2); };
    const out = {};
    const vis = (s) => [...document.querySelectorAll(s)].find((x) => x.getClientRects().length);
    for (const s of [".p96-sub:not(.pend)", ".p96-sub.pend", "[data-p96=pause] span", "[data-p96=en]", "[data-p96=opt] .ohint", "[data-p96=opt] .olab", "[data-p96=rec] .olab", "[data-p96] .lstate"]) { const e = vis(s); if (e) out[s] = cr(e); }
    for (const s of ["[data-p96=pause] .btn", "[data-p96=opt] .lswitch", "[data-p96=rec] .lswitch"]) { const e = vis(s); if (e) out[s + " h"] = Math.round(e.getBoundingClientRect().height); }
    out.overflow = document.documentElement.scrollWidth - innerWidth;
    return out;
  });
}

async function compose(b, out, panels, { title, theme, desktop, cols }) {
  const p = await b.newPage({ viewport: { width: desktop ? 2560 : 400 * cols, height: 800 }, deviceScaleFactor: 2 });
  const bg = theme === "dark" ? "#05080d" : "#0f172a";
  const cells = panels.map(([lab, img], i) => `<div style="min-width:0"><div style="margin-bottom:8px;${i ? "color:#93c5fd" : ""}">${lab}</div><img style="width:100%;border-radius:6px;border:1px solid #334155;display:block" src="data:image/png;base64,${img}"></div>`).join("");
  await p.setContent(`<body style="margin:0;background:${bg};font:600 ${desktop ? 20 : 12}px system-ui;color:#fff;padding:${desktop ? 20 : 12}px">
    <div style="font-size:${desktop ? 26 : 14}px;margin-bottom:4px">${title}</div>
    <div style="font:400 ${desktop ? 15 : 10.5}px system-ui;color:#cbd5e1;margin-bottom:12px">${theme} · ${CAP}</div>
    <div style="display:grid;grid-template-columns:repeat(${cols},minmax(0,1fr));gap:${desktop ? 26 : 12}px;align-items:start">${cells}</div></body>`);
  await wait(p, 300);
  await p.screenshot({ path: path.join(OUT, out), fullPage: true });
  await p.close();
  console.log("wrote", out);
}

/** For the self-contained HTML mockup: the app's CSS, icon sprite and the New transcription card. */
async function grab(p, label) {
  return p.evaluate((label) => ({
    label,
    // the raw <style> text (Vite dev): cssRules' cssText drops shorthands that use var(), e.g. body's font
    css: [...document.querySelectorAll("style")].map((s) => s.textContent).join("\n"),
    sprite: [...document.querySelectorAll("svg")].find((s) => s.querySelector("symbol"))?.outerHTML || "",
    card: document.querySelector("section.newcard")?.outerHTML || "",
  }), label);
}
function writeHtml(snaps) {
  const css = snaps[0].css.replace(/url\((?!["']?data:)[^)]*\)/g, "none"); // shortcut: app font files dropped (system fallback), fine for a mockup
  const tabs = snaps.map((s, i) => `<button type="button" aria-pressed="${i === 0}" data-i="${i}">${s.label}</button>`).join("");
  const cards = snaps.map((s, i) => `<div class="m96" data-i="${i}"${i ? " hidden" : ""}>${s.card}</div>`).join("");
  const html = `<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>#96 Live translation subtitles — mockup</title><style>${css}
.m96bar{display:flex;flex-wrap:wrap;gap:8px;align-items:center;padding:12px 16px;border-bottom:1px solid var(--border);background:var(--surface);color:var(--text);position:sticky;top:0;z-index:5}
.m96wrap{max-width:980px;margin:16px auto;padding:0 12px}
</style></head><body>${snaps[0].sprite}
<div class="m96bar" role="toolbar" aria-label="Mockup states"><b>#96 · lines and English are [sample]</b>
<div class="seg sm" role="group" aria-label="State">${tabs}</div><button type="button" class="btn sm" id="m96t">Light / dark</button></div>
<div class="m96wrap" id="p-transcribe">${cards}</div>
<script>
document.querySelectorAll('.m96bar .seg button').forEach(b=>b.onclick=()=>{document.querySelectorAll('.m96bar .seg button').forEach(x=>x.setAttribute('aria-pressed',x===b));document.querySelectorAll('.m96').forEach(m=>m.hidden=m.dataset.i!==b.dataset.i);});
document.getElementById('m96t').onclick=()=>{const h=document.documentElement;h.dataset.theme=h.dataset.theme==='dark'?'light':'dark';};
</script></body></html>`;
  const f = path.join(ROOT, "mockups/p96-live-subtitles.html");
  fs.writeFileSync(f, html);
  console.log("wrote", f, Math.round(html.length / 1024) + " KB");
}

(async () => {
  const b = await chromium.launch({ channel: "chromium", args: ["--disable-dev-shm-usage", "--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream", `--unsafely-treat-insecure-origin-as-secure=${APP}`] });
  const meta = [];
  const snaps = [];
  const shot = async (theme, vp, o, sel, keep) => {
    const { ctx, p } = await open(b, theme, vp, o);
    if (o.subs || o.state) meta.push({ ...o, vp, theme, ...(await checks(p)) });
    if (keep) snaps.push(await grab(p, keep));
    const img = await crop(p, sel, vp);
    await ctx.close();
    return img;
  };
  for (const theme of THEMES) for (const vp of VPS) {
    const tag = vp === "desktop" ? "2560×1440, 2×" : "390×844, 2×";
    const html = theme === "light" && vp === "desktop";
    for (const [id, slug, t, sel, sides] of CH) {
      if (!want(id)) continue;
      const imgs = [];
      for (const [lab, o] of sides) imgs.push([lab, await shot(theme, vp, o, sel, html && o.rec && o.subs ? `${id}${o.state ? " " + o.state : ""}` : null)]);
      await compose(b, `${id}-${slug}-${vp}-${theme}.png`, imgs, { title: `#${id} · ${t} · ${tag}`, theme, desktop: vp === "desktop", cols: vp === "desktop" ? 1 : 2 });
    }
    if (want("96-3S")) {
      const imgs = [];
      for (const [lab, o] of STATES) imgs.push([`NEW · ${lab}`, await shot(theme, vp, { rec: true, subs: true, ...o }, "section.livep", html ? `96-3 ${o.state}` : null)]);
      await compose(b, `96-3S-states-${vp}-${theme}.png`, imgs, { title: `#96-3 · the other subtitle states (NEW only) · ${tag}`, theme, desktop: vp === "desktop", cols: vp === "desktop" ? 1 : 3 });
    }
  }
  if (snaps.length) writeHtml(snaps);
  fs.writeFileSync(path.join(OUT, "checks.json"), JSON.stringify(meta, null, 1));
  console.log(JSON.stringify(meta));
  await b.close();
})();
