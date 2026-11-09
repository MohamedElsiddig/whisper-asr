/**
 * #71 System overhaul — CURRENT vs NEW captures (spec mockups/p71-system.md). READ-ONLY against the live app (:9000):
 * p52-lib's guard aborts every non-GET and stubs /api/providers/{id}/models and /test, so no key is ever used and
 * nothing is written. NEW = changes/71-system.js injected into the same real page. Paths and private addresses
 * are masked on both sides (/Users/you, 192.168.1.50).
 *   tools/run.sh p71-review.cjs              → every change: 2560×1440 and 390×844, 2×, light + dark
 *   ONLY=1,3   (prefix match on ids)  ·  THEME=dark (one theme)
 */
const { chromium, fs, path, APP, ROOT, VP, wait, guard } = require("./p52-lib.cjs");
const OUT = path.join(ROOT, "review-out/p71");
fs.mkdirSync(OUT, { recursive: true });
const JS = fs.readFileSync(path.join(ROOT, "changes/71-system.js"), "utf8");
const ONLY = (process.env.ONLY || "").split(",").filter(Boolean);
const THEMES = process.env.THEME ? [process.env.THEME] : ["light", "dark"];
const want = (id) => !ONLY.length || ONLY.some((o) => id === o || id.startsWith(o + "-"));
const CUR = { label: "CURRENT · real app", on: [] };
const N = (n, extra = "") => ({ label: `NEW · change ${n}${extra} injected on the real page`, on: [n] });

// id, slug, tab, sides, crop (selectors, "viewport" = the first screen, or {clip}), vps, title, note
const CH = [
  { id: "1-machine", slug: "ia-machines-first-screen", tab: "machine", sides: [CUR, { label: "A (recommended) · same tabs, cards regrouped", on: [1], opt: "A" }, { label: "B · settings sidebar", on: [1], opt: "B" }, { label: "C · today's cards + a jump row", on: [1], opt: "C" }], crop: "viewport", grid: 2, scale: 2.4, t: "1 · Regroup the cards — Machines & models, the first screen" },
  { id: "1-storage", slug: "ia-storage", tab: "storage", sides: [CUR, { label: "A · behaviour rows moved to Machines & models → Transcription", on: [1], opt: "A" }], crop: ["#stpanel-storage"], t: "1 · Regroup — Storage & access after the move" },
  { id: "1-connections", slug: "ia-connections", tab: "connections", sides: [CUR, { label: "A · Dictation joins Connections", on: [1], opt: "A" }], crop: ["#stpanel-connections"], t: "1 · Regroup — Connections gains Dictation" },
  { id: "1-transcription", slug: "ia-models-transcription", tab: "machine", sides: [{ label: "CURRENT · real Worker card (Models inside) — behaviours are on Storage & access", on: [] }, { label: "A · new section Models & transcription (with change 5 cards)", on: [1, 5], opt: "A" }], crop: ["[data-p71=worker]", "#sec-models", "#p71-stsec-models"], t: "1 · Regroup — the new Models & transcription section" },
  { id: "2", slug: "crumb", tab: "storage", sides: [CUR, N(2)], crop: { clip: { x: 232, y: 0, width: 760, height: 60 } }, vps: ["desktop"], t: "2 · Crumb names the open tab (shared chrome: top bar text only)" },
  { id: "3", slug: "status-chip", tab: "machine", sides: [CUR, N(3)], crop: [".hmcard", "#workers", "[data-p71=worker] > .ch", "#dict-card .dperm"], maxW: 1300, t: "3 · One status chip, one worker truth" },
  { id: "4", slug: "containers-into-this-machine", tab: "machine", sides: [CUR, N(4)], crop: [".hmcard", "[data-p71=containers]"], maxW: 1400, t: "4 · This machine absorbs Containers" },
  { id: "5", slug: "worker-models-voices", tab: "machine", sides: [CUR, N(5)], crop: [], union: ["[data-p71=worker]", "#p71-models", "#p71-voices"], t: "5 · Worker card split into Worker · Models · Voices" },
  { id: "6", slug: "workers-grid", tab: "machine", sides: [CUR, N(6)], crop: ["#workers"], t: "6 · Workers list on an aligned grid" },
  { id: "7", slug: "one-switch", tab: "storage", sides: [CUR, N(7)], crop: ["[data-p71=settings]"], t: "7 · One on/off control (switch everywhere)" },
  { id: "8", slug: "storage-cards", tab: "storage", sides: [CUR, N(8)], crop: ["#stpanel-storage"], t: "8 · Storage & access: one box, one button" },
  { id: "9", slug: "text-documents", tab: "text", sides: [CUR, N(9)], crop: ["#stpanel-text"], t: "9 · Text & documents tidy-up" },
  { id: "10", slug: "phone-section-picker", tab: "machine", sides: [CUR, N(10)], crop: "viewport", vps: ["phone"], t: "10 · Phone section picker (phone only)" },
  { id: "11", slug: "empty-pattern", tab: "machine", sides: [CUR, N(11)], crop: ["#workers"], t: "11 · One empty pattern — Workers with only This Mac" },
];

async function mask(p) {
  await p.evaluate(() => {
    const scrub = (v) => v.replace(/\/Users\/[^/\s"'<]+/g, "/Users/you").replace(/\/home\/[^/\s"'<]+/g, "/home/you")
      .replace(/\b(192\.168|10)\.\d{1,3}\.\d{1,3}(\.\d{1,3})?\b/g, (m) => (m.split(".").length === 4 ? "192.168.1.50" : m)).replace(/\b[\w-]+\.local\b/g, "app.local");
    const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let n; (n = w.nextNode());) { const v = scrub(n.nodeValue); if (v !== n.nodeValue) n.nodeValue = v; }
    document.querySelectorAll("*").forEach((e) => { for (const a of ["title", "aria-label", "href", "value", "placeholder"]) { const v = e.getAttribute(a); if (v) { const s = scrub(v); if (s !== v) e.setAttribute(a, s); } } });
    document.querySelectorAll("input").forEach((i) => { if (i.value) i.value = scrub(i.value); });
    // tag the cards the crops name (attributes survive the prototype's moves)
    const byTitle = (t) => [...document.querySelectorAll("section.card")].find((s) => s.querySelector(":scope > .ch h2, :scope > form > .ch h2")?.textContent.trim() === t);
    for (const [k, t] of [["worker", "Worker"], ["containers", "Containers"], ["settings", "Settings"], ["cleanup", "Clean up"]]) { const s = byTitle(t); if (s) s.dataset.p71 = k; }
  });
}

async function state(b, theme, vp, c, side) {
  const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, colorScheme: theme });
  await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch {} }, theme);
  await guard(ctx);
  const p = await ctx.newPage();
  const hash = c.tab === "machine" ? "#/system" : `#/system?tab=${c.tab}`;
  for (let i = 0; i < 4; i++) {
    try { await p.goto(APP + "/" + hash, { waitUntil: "load", timeout: 30000 }); break; }
    catch (e) { if (i === 3) throw e; await wait(p, 3000); }
  }
  await wait(p, 3200);
  await mask(p);
  if (side.on.length) {
    await p.evaluate((s) => { window.__S52 = s; window.__S52_APPLIED = false; }, { on: side.on, opt: side.opt || "A", tab: c.tab });
    await p.addScriptTag({ content: JS });
    await p.waitForFunction(() => window.__S52_APPLIED === true, null, { timeout: 10000 }).catch(() => console.log("!! inject", c.id));
  }
  await wait(p, 500);
  return { ctx, p };
}

async function grow(p, vp) {
  const full = await p.evaluate(() => { let mx = document.documentElement.scrollHeight; document.querySelectorAll("*").forEach((e) => { if (e.clientHeight > innerHeight * 0.6 && e.scrollHeight > e.clientHeight + 4 && /auto|scroll/.test(getComputedStyle(e).overflowY)) mx = Math.max(mx, e.scrollHeight + e.getBoundingClientRect().top); }); return Math.ceil(mx); });
  await p.setViewportSize({ width: VP[vp].width, height: Math.min(full + 40, 7800) });
  await wait(p, 500);
}

async function shoot(p, c, vp) {
  const meta = await p.evaluate(() => {
    const w = [...document.querySelectorAll("section.card")].find((s) => s.dataset.p71 === "worker");
    return { workerY: w ? Math.round(w.getBoundingClientRect().top) : null, sw: document.documentElement.scrollWidth - innerWidth };
  });
  if (c.crop === "viewport") return { imgs: [(await p.screenshot()).toString("base64")], meta };
  if (c.crop.clip) return { imgs: [(await p.screenshot({ clip: c.crop.clip })).toString("base64")], meta };
  await grow(p, vp);
  await p.evaluate(() => { window.scrollTo(0, 0); document.querySelectorAll("*").forEach((e) => { if (e.scrollTop) e.scrollTop = 0; }); });
  const maxW = (vp === "desktop" && c.maxW) || 1e9;
  const rects = await p.evaluate((sels) => sels.map((s) => { const e = document.querySelector(s); if (!e) return null; const r = e.getBoundingClientRect(); return r.width > 2 && r.height > 2 ? { x: r.x, y: r.y, w: r.width, h: r.height } : null; }).filter(Boolean), c.union || c.crop);
  const clips = c.union && rects.length ? [rects.reduce((a, r) => ({ x: Math.min(a.x, r.x), y: Math.min(a.y, r.y), x2: Math.max(a.x2, r.x + r.w), y2: Math.max(a.y2, r.y + r.h) }), { x: 1e9, y: 1e9, x2: 0, y2: 0 })].map((u) => ({ x: u.x, y: u.y, w: u.x2 - u.x, h: u.y2 - u.y })) : rects;
  const imgs = [];
  for (const r of clips) imgs.push((await p.screenshot({ clip: { x: Math.max(0, r.x - 4), y: Math.max(0, r.y - 4), width: Math.min(r.w + 8, maxW), height: r.h + 8 } })).toString("base64"));
  return { imgs, meta };
}

async function compose(b, out, cols, { title, note, theme, vp, grid, scl }) {
  const p = await b.newPage({ viewport: { width: 1200, height: 800 }, deviceScaleFactor: 1 });
  const bg = theme === "dark" ? "#05080d" : "#0f172a";
  // desktop crops at 2× are shown at 1/1.6 of their pixels (keeps text sharp, keeps the sheet a sane size)
  const scale = scl || (vp === "desktop" ? 1.6 : 1);
  const html = cols.map(([lab, imgs], i) => `<div style="flex:none"><div style="margin-bottom:10px;${i ? "color:#93c5fd" : ""}">${lab}</div>${imgs.map((s) => `<img data-s="${scale}" style="display:block;margin-bottom:14px;border-radius:8px;border:1px solid #334155" src="data:image/png;base64,${s}">`).join("")}</div>`).join("");
  await p.setContent(`<body style="margin:0;background:${bg};font:600 24px system-ui;color:#fff;padding:24px;width:max-content">
    <div style="font-size:30px;margin-bottom:6px">${title}</div><div style="font:400 19px system-ui;color:#cbd5e1;margin-bottom:18px;max-width:2400px">${note}</div>
    <div style="${grid ? `display:grid;grid-template-columns:repeat(${grid},max-content);gap:30px 36px` : "display:flex;gap:36px;align-items:flex-start"}">${html}</div></body>`);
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
  for (const c of CH) {
    if (!want(c.id)) continue;
    for (const theme of THEMES) for (const vp of c.vps || ["desktop", "phone"]) {
      const cols = [];
      for (const side of c.sides) {
        const x = await state(b, theme, vp, c, side);
        const r = await shoot(x.p, c, vp);
        meta.push({ id: c.id, side: side.label.slice(0, 40), vp, theme, ...r.meta });
        cols.push([side.label, r.imgs]);
        await x.ctx.close();
      }
      const tag = vp === "desktop" ? "2560×1440 · 2×" : "390×844 · 2×";
      const note = `${theme} · ${tag} · real app at :9000, read-only (non-GET aborted) · paths and addresses masked · NEW is the proposal injected into the same page (changes/71-system.js) · no sample data`;
      await compose(b, `p71-${c.id}-${c.slug}-${vp}-${theme}.png`, cols, { title: `#71 · ${c.t} · ${tag} · ${theme}`, note, theme, vp, grid: vp === "desktop" ? c.grid : 0, scl: vp === "desktop" ? c.scale : 0 });
    }
  }
  fs.writeFileSync(path.join(OUT, `measure${ONLY.length ? "-" + ONLY.join("_") : ""}.json`), JSON.stringify(meta, null, 1));
  console.log("overflow > 0:", JSON.stringify(meta.filter((m) => m.sw > 0)));
  await b.close();
})();
