/**
 * #71 changes 2–11 re-based on the approved 71-1b = d (overview + detail). READ-ONLY against the live app (:9000):
 * p52-lib's guard aborts every non-GET and stubs /api/providers/{id}/models and /test.
 * BASE on both sides = changes/71b-page-layout.js (v:"d"); NEW also injects changes/71-system.js with that one change
 * (run first, so d builds its tiles from the changed cards). "all-<tab>": today (no d) vs d + every pending change.
 *   tools/run.sh p71d-review.cjs                 → all, 2560×1440 then 390×844, light then dark
 *   ONLY=3,all  · THEME=light
 */
const { chromium, fs, path, APP, ROOT, VP, wait, guard } = require("./p52-lib.cjs");
const OUT = path.join(ROOT, "review-out/p71");
fs.mkdirSync(OUT, { recursive: true });
const SYS = fs.readFileSync(path.join(ROOT, "changes/71-system.js"), "utf8");
const D = fs.readFileSync(path.join(ROOT, "changes/71b-page-layout.js"), "utf8");
const ONLY = (process.env.ONLY || "").split(",").filter(Boolean);
const THEMES = process.env.THEME ? [process.env.THEME] : ["light", "dark"];
const want = (id) => !ONLY.length || ONLY.some((o) => id === o || id.startsWith(o + "-"));
const ALL = [2, 3, 4, 5, 6, 7, 8, 9, 10, 11];
const base = (sel, label = "CURRENT · d (approved) without the change") => ({ label, on: [], sel });
const neu = (n, sel, extra = "") => ({ label: `NEW · d + change ${n}${extra}`, on: [n], sel });

const CH = [
  { id: "2", slug: "crumb", tab: "machine", sides: [base(["Workers"]), neu(2, ["Workers"])], crop: { clip: { x: 232, y: 0, width: 900, height: 60 } }, vps: ["desktop"], t: "Crumb names the open tab and section" },
  { id: "3", slug: "status-chip", tab: "machine", sides: [base(["Worker"]), neu(3, ["Worker"])], crop: ".p71d", t: "One status chip, one worker truth — tiles and cards say the same word" },
  { id: "4", slug: "containers-into-this-machine", tab: "machine", sides: [base(["This machine"]), neu(4, ["This machine"], " · one tile fewer")], crop: ".p71d", t: "This machine absorbs Containers" },
  { id: "5", slug: "one-workers-tile", tab: "machine", sides: [base(["Worker"], "CURRENT · d today (Workers + Worker tiles)"), { ...neu(5, ["Workers"], " · one Workers tile, list shown"), x: { expand: false } }, { ...neu(5, ["Workers"], " · This Mac row expanded"), x: { expand: true } }], crop: ".p71d", t: "One Workers tile — This Mac's details open inside its row" },
  { id: "6", slug: "workers-grid", tab: "machine", sides: [base(["Workers"]), neu(6, ["Workers"])], crop: ".p71d", t: "Workers list on an aligned grid" },
  { id: "7", slug: "one-switch", tab: "storage", sides: [base(["Settings"]), neu(7, ["Settings"])], crop: ".p71d", t: "One on/off control (switch everywhere)" },
  { id: "8", slug: "storage-tiles", tab: "storage", sides: [base(["Settings"]), neu(8, ["Retention"], " · Retention open"), neu(8, ["Access password"], " · Access password open")], crop: ".p71d", t: "Storage & access as tiles: Retention · Transcription defaults · Access password · API keys" },
  { id: "9", slug: "text-tiles", tab: "text", sides: [base(["Document prompts"]), neu(9, ["Document prompts"], " · Prompts open"), neu(9, ["Text model"], " · Text model open")], crop: ".p71d", t: "Text & documents: Clean up folds into Text model · prompts as summary rows" },
  { id: "10", slug: "phone-section-picker", tab: "machine", sides: [base(["This machine"]), neu(10, ["This machine"])], crop: "viewport", vps: ["phone"], t: "Phone section picker above d's tiles" },
  { id: "11", slug: "empty-pattern", tab: "machine", sides: [base(["Workers"]), neu(11, ["Workers"])], crop: ".p71d", t: "One empty pattern — Workers with only This Mac" },
  // Readable zooms of the widest Connections sections: TODAY's card vs d's opened section (detail pane at full width).
  { id: "zoom-ha", slug: "home-assistant-section", tab: "connections", vps: ["desktop"], crop: ".p71d-main > section",
    sides: [{ label: "TODAY · real app · Home Assistant card", today: true, crop: "#ha-card" }, { label: "NEW · d + every approved change · Home Assistant open (full-width detail pane)", on: ALL, sel: ["Home Assistant (Wyoming)"] }],
    t: "Home Assistant section — today vs d, zoom" },
  { id: "zoom-proxy", slug: "lm-studio-proxy-section", tab: "connections", vps: ["desktop"], crop: ".p71d-main > section",
    sides: [{ label: "TODAY · real app · LM Studio proxy card", today: true, crop: "#ha-proxy" }, { label: "NEW · d + every approved change · LM Studio proxy open (full-width detail pane)", on: ALL, sel: ["LM Studio proxy"] }],
    t: "LM Studio proxy section — today vs d, zoom" },
  ...["machine", "dictionary", "text", "storage", "connections"].map((tab) => ({
    id: `all-${tab}`, slug: "today-vs-d-all-changes", tab, full: true,
    sides: [{ label: "TODAY · real app", today: true }, { label: "NEW · d + every approved change (2–11)", on: ALL, sel: [] }],
    t: `Today vs d with every approved change — ${{ machine: "Machines & models", dictionary: "Dictionary", text: "Text & documents", storage: "Storage & access", connections: "Connections" }[tab]}`,
  })),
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
async function state(b, theme, vp, c, side) {
  const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, colorScheme: theme, ignoreHTTPSErrors: !!process.env.APP_URL });
  await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch {} }, theme);
  await guard(ctx);
  const p = await ctx.newPage();
  const hash = c.tab === "machine" ? "#/system" : `#/system?tab=${c.tab}`;
  for (let i = 0; i < 4; i++) { try { await p.goto(APP + "/" + hash, { waitUntil: "load", timeout: 30000 }); break; } catch (e) { if (i === 3) throw e; await wait(p, 3000); } }
  await wait(p, 3200);
  await mask(p);
  if (!side.today) {
    if (side.on.length) await run(p, SYS, { ...(side.x || {}), on: side.on, opt: "C", tab: c.tab });
    await run(p, D, { v: "d", sel: side.sel, tab: c.tab, crumb: side.on.includes(2) });
  }
  await wait(p, 500);
  return { ctx, p };
}
async function grow(p, vp) {
  const full = await p.evaluate(() => { let mx = document.documentElement.scrollHeight; document.querySelectorAll("*").forEach((e) => { if (e.clientHeight > innerHeight * 0.6 && e.scrollHeight > e.clientHeight + 4 && /auto|scroll/.test(getComputedStyle(e).overflowY)) mx = Math.max(mx, e.scrollHeight + e.getBoundingClientRect().top); }); return Math.ceil(mx); });
  await p.setViewportSize({ width: VP[vp].width, height: Math.min(full + 10, 9000) });
  await wait(p, 500);
  return full;
}
async function shoot(p, c, vp) {
  if (c.crop === "viewport") return { img: (await p.screenshot()).toString("base64") };
  if (c.crop && c.crop.clip) return { img: (await p.screenshot({ clip: c.crop.clip })).toString("base64") };
  const H = await grow(p, vp);
  if (c.full) return { img: (await p.screenshot()).toString("base64"), H };
  const r = await p.evaluate((s) => { const e = document.querySelector(s); if (!e) return null; const q = e.getBoundingClientRect(); return { x: q.x, y: q.y, w: q.width, h: q.height }; }, c.crop);
  if (!r) { console.log("!! no crop", c.id); return { img: (await p.screenshot()).toString("base64"), H }; }
  return { img: (await p.screenshot({ clip: { x: Math.max(0, r.x - 6), y: Math.max(0, r.y - 6), width: r.w + 12, height: r.h + 12 } })).toString("base64"), H };
}
async function compose(b, out, cols, { title, note, theme, scale, stack }) {
  const p = await b.newPage({ viewport: { width: 1200, height: 800 }, deviceScaleFactor: 1 });
  const bg = theme === "dark" ? "#05080d" : "#0f172a";
  const html = cols.map(([lab, s], i) => `<div style="flex:none"><div style="margin-bottom:10px;${i ? "color:#93c5fd" : ""}">${lab}</div><img data-s="${scale}" style="display:block;border-radius:8px;border:1px solid #334155" src="data:image/png;base64,${s}"></div>`).join("");
  await p.setContent(`<body style="margin:0;background:${bg};font:600 24px system-ui;color:#fff;padding:24px;width:max-content">
    <div style="font-size:34px;margin-bottom:6px">${title}</div><div style="font:400 19px system-ui;color:#cbd5e1;margin-bottom:18px;max-width:2600px">${note}</div>
    <div style="display:flex;gap:36px;align-items:flex-start;${stack ? "flex-direction:column" : ""}">${html}</div></body>`);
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
    const cols = [];
    for (const side of c.sides) {
      const x = await state(b, theme, vp, c, side);
      const r = await shoot(x.p, side.crop ? { ...c, crop: side.crop } : c, vp);
      const sw = await x.p.evaluate(() => document.documentElement.scrollWidth - innerWidth);
      meta.push({ id: c.id, side: side.label, vp, theme, H: r.H, sw });
      cols.push([`${side.label}${c.full && r.H ? ` · page ${r.H} px` : ""}`, r.img]);
      await x.ctx.close();
    }
    const tag = vp === "desktop" ? "2560×1440 · 2×" : "390×844 · 2×";
    const scale = vp === "desktop" ? (c.full ? 2.4 : c.id.startsWith("zoom") ? 1.25 : c.sides.length > 2 ? 2 : 1.6) : c.full ? 1.6 : 1;
    await compose(b, `p71-${c.id}-${c.slug}-on-d-${vp}-${theme}.png`, cols, {
      title: c.id.startsWith("zoom") ? `#71 · 1b · ${c.t} (on d)` : c.id.startsWith("all") ? `#71 · ${c.t} (on d)` : `#71 · ${c.id} · ${c.t} (on d)`,
      note: `${theme} · ${tag} · real app at ${process.env.APP_LABEL || ":9000"}, read-only (non-GET aborted) · paths and addresses masked · BASE on both sides = the approved 71-1b d (changes/71b-page-layout.js)${c.full ? " except TODAY, which is the real page as shipped" : ""} · NEW adds changes/71-system.js · no sample data`,
      theme, scale, stack: c.id.startsWith("zoom"),
    });
  }
  fs.writeFileSync(path.join(OUT, `measure-on-d${ONLY.length ? "-" + ONLY.join("_") : ""}.json`), JSON.stringify(meta, null, 1));
  console.log("overflow > 0:", JSON.stringify(meta.filter((m) => m.sw > 0)));
  await b.close();
})();
