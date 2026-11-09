/**
 * #71 pending changes on top of everything approved so far: BASE (both sides) = 71-1b d + 71-5 (one Workers tile,
 * This Mac's details inside its row). CURRENT = d + 5 without the change, NEW = d + 5 + the change.
 * READ-ONLY against the live app (:9000): p52-lib's guard aborts every non-GET and stubs /api/providers/{id}/models and /test.
 * Two images per change, viewport and theme: the full section view and a "zoom" (CURRENT stacked over NEW, the part that changes).
 *   tools/run.sh p71e-review.cjs            → 2560×1440 and 390×844, light then dark
 *   ONLY=3,4 · THEME=light
 */
const { chromium, fs, path, APP, ROOT, VP, wait, guard } = require("./p52-lib.cjs");
const OUT = path.join(ROOT, "review-out/p71");
fs.mkdirSync(OUT, { recursive: true });
const SYS = fs.readFileSync(path.join(ROOT, "changes/71-system.js"), "utf8");
const D = fs.readFileSync(path.join(ROOT, "changes/71b-page-layout.js"), "utf8");
const ONLY = (process.env.ONLY || "").split(",").filter(Boolean);
const THEMES = process.env.THEME ? [process.env.THEME] : ["light", "dark"];
const want = (id) => !ONLY.length || ONLY.includes(id);
// approved so far (owner): 71-1b d (always on) + these change ids
const APPROVED = [5, 3, 4, 8, 9, 2, 7, 6, 11];
const BASE_TXT = "d + " + APPROVED.join(" + ");
const TAG = "d" + APPROVED.join("");
const CUR = (sel, x) => ({ label: `CURRENT · ${BASE_TXT} (approved) without the change`, on: APPROVED, sel, x });
const NEW = (n, sel, x, extra = "") => ({ label: `NEW · ${BASE_TXT} + change ${n}${extra}`, on: [...APPROVED, n], sel, x });
const PANE = ".p71d";

// sels: the sections opened, stacked in each column; zoom: per opened section, the elements cropped for the zoom sheet
const CH = [
  { id: "2", slug: "crumb", tab: "machine", sides: [CUR(["Workers"]), NEW(2, ["Workers"])], main: { clip: { x: 232, y: 0, width: 900, height: 60 } }, zoom: { clip: { x: 232, y: 0, width: 900, height: 60 } }, vps: ["desktop"], t: "Crumb names the open tab and section" },
  { id: "3", slug: "status-chip", tab: "machine", sides: [CUR(["Workers", "This machine", "Dictation"], { expand: true }), NEW(3, ["Workers", "This machine", "Dictation"], { expand: true })], main: PANE,
    zoom: { Workers: [".p71d-nav", "#workers .wlist > li:first-child"], "This machine": [".hmcard .hmb"], Dictation: ["#dict-card > .ch", "#dict-card .dperm"] }, t: "One status chip, one worker truth — Workers tile, This Mac row, This machine, Dictation" },
  { id: "4", slug: "containers-into-this-machine", tab: "machine", sides: [CUR(["This machine"]), NEW(4, ["This machine"], null, " · one tile fewer")], main: PANE, zoom: { "*": [".p71d-nav", ".p71d-main > section"] }, t: "This machine absorbs Containers" },
  { id: "6", slug: "workers-grid", tab: "machine", sides: [CUR(["Workers"]), NEW(6, ["Workers"])], main: PANE, zoom: { "*": ["#workers .wlist"] }, t: "Workers list on an aligned grid" },
  { id: "7", slug: "one-switch", tab: "storage", sides: [CUR(["Transcription defaults", "Retention"]), NEW(7, ["Transcription defaults", "Retention"])], main: PANE, zoom: { "*": [".p71d-main > section"] }, t: "One on/off control (switch everywhere)" },
  { id: "8", slug: "storage-tiles", tab: "storage", sides: [CUR(["Settings"]), NEW(8, ["Retention"], null, " · Retention open"), NEW(8, ["Access password"], null, " · Access password open")], main: PANE, zoom: { "*": [".p71d-nav", ".p71d-main > section"] }, t: "Storage & access as tiles: Retention · Transcription defaults · Access password · API keys" },
  { id: "9", slug: "text-tiles", tab: "text", sides: [CUR(["Document prompts"]), NEW(9, ["Document prompts"], null, " · Prompts open"), NEW(9, ["Text model"], null, " · Text model open")], main: PANE, zoom: { "*": [".p71d-nav", ".p71d-main > section"] }, t: "Text & documents: Clean up folds into Text model · prompts as summary rows" },
  { id: "10", slug: "phone-section-picker", tab: "machine", sides: [CUR(["This machine"]), NEW(10, ["This machine"])], main: "viewport", zoom: { clip: { x: 0, y: 0, width: 390, height: 470 } }, vps: ["phone"], t: "Phone section picker above d's tiles" },
  { id: "11", slug: "empty-pattern", tab: "machine", sides: [CUR(["Workers"]), NEW(11, ["Workers"])], main: PANE, zoom: { "*": ["#workers"] }, t: "One empty pattern — Workers with only This Mac" },
];

async function mask(p) {
  await p.evaluate(() => {
    const scrub = (v) => v.replace(/\/Users\/[^/\s"'<]+/g, "/Users/you").replace(/\b(192\.168|10)\.\d{1,3}\.\d{1,3}\.\d{1,3}\b/g, "192.168.1.50").replace(/\b[\w-]+\.local\b/g, "app.local");
    const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let n; (n = w.nextNode());) { const v = scrub(n.nodeValue); if (v !== n.nodeValue) n.nodeValue = v; }
    document.querySelectorAll("[title]").forEach((e) => e.setAttribute("title", scrub(e.getAttribute("title"))));
    document.querySelectorAll("input").forEach((i) => { if (i.value) i.value = scrub(i.value); });
  });
}
async function run(p, js, s) {
  await p.evaluate((x) => { window.__S52 = x; window.__S52_APPLIED = false; window.__p71p = undefined; }, s);
  await p.addScriptTag({ content: js });
  await p.waitForFunction(() => window.__S52_APPLIED === true, null, { timeout: 12000 }).catch(() => console.log("!! inject", JSON.stringify(s)));
}
async function open(b, theme, vp, c, side, sel) {
  const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, colorScheme: theme });
  await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch {} }, theme);
  await guard(ctx);
  const p = await ctx.newPage();
  const hash = c.tab === "machine" ? "#/system" : `#/system?tab=${c.tab}`;
  for (let i = 0; i < 4; i++) { try { await p.goto(APP + "/" + hash, { waitUntil: "load", timeout: 30000 }); break; } catch (e) { if (i === 3) throw e; await wait(p, 3000); } }
  await wait(p, 3200);
  await mask(p);
  await run(p, SYS, { ...(side.x || {}), on: side.on, opt: "C", tab: c.tab });
  await run(p, D, { v: "d", sel: [sel], tab: c.tab, crumb: side.on.includes(2) });
  await wait(p, 500);
  return { ctx, p };
}
async function grow(p, vp) {
  const full = await p.evaluate(() => { let mx = document.documentElement.scrollHeight; document.querySelectorAll("*").forEach((e) => { if (e.clientHeight > innerHeight * 0.6 && e.scrollHeight > e.clientHeight + 4 && /auto|scroll/.test(getComputedStyle(e).overflowY)) mx = Math.max(mx, e.scrollHeight + e.getBoundingClientRect().top); }); return Math.ceil(mx); });
  await p.setViewportSize({ width: VP[vp].width, height: Math.min(full + 10, 9000) });
  await wait(p, 500);
}
const rectOf = (p, s) => p.evaluate((q) => { const e = document.querySelector(q); if (!e || !e.offsetParent) return null; const r = e.getBoundingClientRect(); return r.width > 2 && r.height > 2 ? { x: r.x, y: r.y, w: r.width, h: r.height } : null; }, s);
const clipShot = async (p, r, maxW = 1e9) => (await p.screenshot({ clip: { x: Math.max(0, r.x - 6), y: Math.max(0, r.y - 6), width: Math.min(r.w + 12, maxW), height: r.h + 12 } })).toString("base64");

async function shoot(p, c, vp, sel) {
  const out = { main: null, zoom: [] };
  if (c.main === "viewport") out.main = (await p.screenshot()).toString("base64");
  else if (c.main.clip) out.main = (await p.screenshot({ clip: c.main.clip })).toString("base64");
  if (c.zoom.clip) out.zoom.push((await p.screenshot({ clip: c.zoom.clip })).toString("base64"));
  if (!out.main) {
    await grow(p, vp);
    const r = await rectOf(p, c.main);
    out.main = r ? await clipShot(p, r) : (await p.screenshot()).toString("base64");
  } else if (!c.zoom.clip) await grow(p, vp);
  if (!c.zoom.clip) for (const s of c.zoom[sel] || c.zoom["*"] || []) { const r = await rectOf(p, s); if (r) out.zoom.push(await clipShot(p, r)); }
  return out;
}

async function compose(b, out, cols, { title, note, theme, scale, stack }) {
  const p = await b.newPage({ viewport: { width: 1200, height: 800 }, deviceScaleFactor: 1 });
  const bg = theme === "dark" ? "#05080d" : "#0f172a";
  const html = cols.map(([lab, imgs], i) => `<div style="flex:none"><div style="margin:0 0 10px;font-size:${stack ? 30 : 24}px;${i ? "color:#93c5fd" : ""}">${lab}</div>${imgs.map((s) => `<img data-s="${scale}" style="display:block;margin:0 0 14px;border-radius:8px;border:1px solid #334155" src="data:image/png;base64,${s}">`).join("")}</div>`).join("");
  await p.setContent(`<body style="margin:0;background:${bg};font:600 24px system-ui;color:#fff;padding:24px;width:max-content">
    <div style="font-size:36px;margin-bottom:6px">${title}</div><div style="font:400 19px system-ui;color:#cbd5e1;margin-bottom:18px;max-width:2600px">${note}</div>
    <div style="display:flex;gap:${stack ? 26 : 36}px;align-items:flex-start;${stack ? "flex-direction:column" : ""}">${html}</div></body>`);
  await p.evaluate(() => Promise.all([...document.images].map((i) => i.decode().then(() => { i.style.width = Math.round(i.naturalWidth / Number(i.dataset.s)) + "px"; }))));
  const w = await p.evaluate(() => document.body.scrollWidth);
  await p.setViewportSize({ width: Math.max(1100, w), height: 800 });
  await wait(p, 200);
  await p.screenshot({ path: path.join(OUT, out), fullPage: true });
  await p.close();
  console.log("wrote", out);
}

(async () => {
  const b = await chromium.launch();
  const meta = [];
  for (const theme of THEMES) for (const vp of ["desktop", "phone"]) for (const c of CH) {
    if (!want(c.id) || (c.vps && !c.vps.includes(vp))) continue;
    const cols = [], zcols = [];
    for (const side of c.sides) {
      const mains = [], zooms = [];
      for (const sel of side.sel) {
        const x = await open(b, theme, vp, c, side, sel);
        const r = await shoot(x.p, c, vp, sel);
        meta.push({ id: c.id, side: side.label, sel, vp, theme, sw: await x.p.evaluate(() => document.documentElement.scrollWidth - innerWidth), tiles: await x.p.evaluate(() => [...document.querySelectorAll(".p71d-t b")].map((t) => t.childNodes[0].textContent.trim())), worker: await x.p.evaluate(() => [...document.querySelectorAll("section.card")].some((s) => s.offsetParent && /^Worker$/.test(s.querySelector(".ch h2")?.textContent.trim() || ""))) });
        mains.push(r.main); zooms.push(...r.zoom);
        await x.ctx.close();
      }
      cols.push([side.label, mains]); zcols.push([side.label, zooms]);
    }
    const tag = vp === "desktop" ? "2560×1440 · 2×" : "390×844 · 2×";
    const note = `${theme} · ${tag} · real app at :9000, read-only (non-GET aborted) · paths masked · BASE on both sides = approved ${BASE_TXT} · NEW adds only change ${c.id} · no sample data`;
    await compose(b, `p71-${c.id}-${c.slug}-on-${TAG}-${vp}-${theme}.png`, cols, { title: `#71 · ${c.id} · ${c.t} (on ${BASE_TXT})`, note, theme, scale: vp === "desktop" ? (c.main.clip ? 1 : c.sides.length > 2 ? 2 : 1.6) : 1 });
    await compose(b, `p71-${c.id}-${c.slug}-zoom-on-${TAG}-${vp}-${theme}.png`, zcols.slice(0, 2), { title: `#71 · ${c.id} · ${c.t} — zoom (on ${BASE_TXT})`, note, theme, scale: vp === "desktop" ? (c.zoom.clip ? 1 : 1.25) : 1, stack: true });
  }
  fs.writeFileSync(path.join(OUT, `measure-on-${TAG}${ONLY.length ? "-" + ONLY.join("_") : ""}-${THEMES.join("_")}.json`), JSON.stringify(meta, null, 1));
  console.log("overflow > 0:", JSON.stringify(meta.filter((m) => m.sw > 0)));
  console.log("Worker card visible anywhere:", JSON.stringify(meta.filter((m) => m.worker)));
  console.log("tile sets:", JSON.stringify([...new Set(meta.map((m) => m.vp + " " + m.id + ": " + m.tiles.join(" · ")))]));
  await b.close();
})();
