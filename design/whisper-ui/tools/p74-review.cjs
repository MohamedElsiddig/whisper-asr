/**
 * #74 Edit by voice — CURRENT vs NEW captures for the console (74-1 A/B/C, 74-1F filter, 74-1S states, 74-2 card row).
 * 74-3 / 74-4 (Mac) are p74-mac.cjs. Runs against the VITE_MOCK preview of the current web source (#71 + #72 + #73 built
 * and live) in Docker — [sample] data only, nothing of the owner's is read. Read-only: every non-GET is aborted,
 * /api/providers/{id}/models and /test are stubbed.
 *   APP_URL=http://<preview container IP>:5174 tools/run.sh p74-review.cjs      ONLY=1A,1B,1C,1F,1S,2 · THEME=light · VP=desktop
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");
const { DICTATE } = require("./p72-sample.cjs");
const { takes } = require("./p74-sample.cjs");
const APP = process.env.APP_URL || "http://host.docker.internal:5174";
const ROOT = path.resolve(__dirname, "..");
const OUT = path.join(ROOT, "review-out/p74");
fs.mkdirSync(OUT, { recursive: true });
const JS = fs.readFileSync(path.join(ROOT, "changes/74-edit-by-voice.js"), "utf8");
const VP = { desktop: { width: 2560, height: 1440 }, phone: { width: 390, height: 844 } };
const ONLY = (process.env.ONLY || "").split(",").filter(Boolean);
const THEMES = process.env.THEME ? [process.env.THEME] : ["light", "dark"];
const VPS = process.env.VP ? [process.env.VP] : ["desktop", "phone"];
const wait = (p, ms) => p.waitForTimeout(ms);
const NOW = Date.now();

const SRC = [{ id: "lmstudio", label: "LM Studio", available: true, reason: null }, { id: "builtin", label: "Built-in", available: true, reason: null }];
const TM = { source: "lmstudio", base_url: "http://host.docker.internal:1234/v1", model: "sample-7b-instruct", provider_id: null, cloud_allowed: false, cleanup_auto: false, ready: true, reason: null, sources: SRC };

const LIST = "#p-dictation section.card";
const SC = [
  { id: "1A", slug: "edit-entry-A-text-first", hash: "#/dictation", chg: "A", expand: "Could you please", open: "smp-e1", zoom: [{ sel: LIST, maxH: 2100 }],
    t: "74-1 · Option A (recommended) — an edit entry, text-first: the result is the headline, the instruction a chip",
    cur: "CURRENT · today's build given the same [sample] takes (an edit falls back to a plain Dictate row: no instruction, no original)",
    nw: "NEW · A — result headline · ✎ “instruction” chip · Edit · op · Replaced; opened: Instruction, Original + Copy, Result + Copy, Re-run edit…" },
  { id: "1B", slug: "edit-entry-B-instruction-first", hash: "#/dictation", chg: "B", expand: "Could you please", open: "smp-e1", zoom: [{ sel: LIST, maxH: 2100 }],
    t: "74-1 · Option B — an edit entry, instruction-first: “make it formal” is the headline, then original → result",
    cur: "CURRENT · today's build given the same [sample] takes", nw: "NEW · B — instruction headline + one-line original → result preview; opened as A" },
  { id: "1C", slug: "edit-entry-C-word-diff", hash: "#/dictation", chg: "C", expand: "Could you please", open: "smp-e1", zoom: [{ sel: LIST, maxH: 2100 }],
    t: "74-1 · Option C — rows as A; the opened entry shows a word diff (removed / added) instead of two blocks",
    cur: "CURRENT · today's build given the same [sample] takes", nw: "NEW · C — rows as A; opened: one Change block with strike/insert + Copy original · Copy result" },
  { id: "1F", slug: "mode-filter-edit", hash: "#/dictation", chg: "filter", zoom: [{ sel: LIST, maxH: 1300 }],
    t: "74-1 · Mode filter gains Edit (drawn on A): All modes · Dictate · Translate · Edit",
    cur: "CURRENT · Mode: “Dictate and translate” · Dictate · Translate", nw: "NEW · Mode = Edit picked (list drawn open): only edit entries, Clear" },
  { id: "2", slug: "card-edit-shortcut-row", hash: "#/system?sec=dictation", chg: "row", zoom: [{ sel: "#dict-card", maxH: 1500 }],
    t: "74-2 · Dictation card: a third shortcut row “Edit selection ⌃⌥E” after Translate (same pill + Change + recorder + conflict line)",
    cur: "CURRENT · two shortcut rows (Dictate, Translate)", nw: "NEW · Edit selection ⌃⌥E · Change · “Select text, press, say how to change it”" },
];
const STATES = [
  { k: "rerun", lab: "Re-run edit… open (instruction editable; nothing is pasted)", open: "smp-e1", rerun: true },
  { k: "running", lab: "Re-running (Editing on the status; buttons wait)", open: "smp-e1", patch: { "smp-e1": (d) => ({ ...d, status: "running", steps: { ...d.steps, edit: { ...d.steps.edit, status: "running" } } }) } },
  { k: "copied", lab: "Copied instead — Terminal is copy-only", open: "smp-e3" },
  { k: "guard", lab: "Not changed — a guard (the rewrite wasn't shorter)", open: "smp-e5" },
  { k: "notedit", lab: "Not changed — not an edit (a question)", open: "smp-e4" },
  { k: "nomodel", lab: "Not changed — no text model (link to Wording)", open: "smp-e6", patch: { "smp-e6": (d) => ({ ...d, steps: { ...d.steps, edit: { status: "failed", op: "free", code: "no_text_model", model: null, engine: "local" } } }) } },
  { k: "noedits", lab: "Mode = Edit, no edits yet (empty, real key)" },
];
const CAP = "[sample] data: every take, app, instruction and text is invented for this review; the text model (“sample-7b-instruct”) is a stub; the rest is the VITE_MOCK preview's own sample data. Read-only, non-GET aborted.";

async function guard(ctx, data) {
  await ctx.route("**/*", async (r) => {
    const req = r.request();
    if (!["GET", "HEAD", "OPTIONS"].includes(req.method())) return r.abort();
    const u = new URL(req.url());
    const json = (b) => r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(b) });
    if (/\/api\/providers\/[^/]+\/(models|test)/.test(u.pathname)) return json({ models: [], fetched_at: new Date().toISOString(), source: "cache" });
    if (u.pathname === "/api/dictate") return json(DICTATE);
    if (u.pathname === "/api/textmodel") return json(TM);
    if (u.pathname === "/api/dictations") return json({ items: data, next_cursor: null, keep_history: true, total: data.length });
    return r.fallback();
  });
}

async function open(b, theme, vp, sc, side, extra = {}) {
  const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, colorScheme: theme });
  await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch {} }, theme);
  const data = takes(NOW, extra.patch || {});
  await guard(ctx, data);
  const p = await ctx.newPage();
  p.on("pageerror", (e) => console.log("  pageerror:", String(e.message).slice(0, 200)));
  p.on("console", (m) => { if (/p74/.test(m.text())) console.log("  console:", m.text()); });
  await p.goto(APP + "/" + sc.hash, { waitUntil: "load", timeout: 30000 });
  await wait(p, 3000);
  if (sc.expand) { await p.locator(".dk-txt", { hasText: sc.expand }).first().click(); await wait(p, 500); }
  if (side === "new") {
    await p.evaluate((s) => { window.__S74 = s; window.__S74_APPLIED = false; }, { chg: sc.chg, data, open: sc.open, ...extra, patch: undefined });
    await p.addScriptTag({ content: JS });
    await p.waitForFunction(() => window.__S74_APPLIED === true, null, { timeout: 8000 }).catch(() => console.log("!! inject", sc.id));
  }
  await wait(p, 400);
  return { ctx, p };
}

async function grow(p, vp) {
  const full = await p.evaluate(() => { let mx = document.documentElement.scrollHeight; document.querySelectorAll("*").forEach((e) => { if (e.clientHeight > innerHeight * 0.6 && e.scrollHeight > e.clientHeight + 4 && /auto|scroll/.test(getComputedStyle(e).overflowY)) mx = Math.max(mx, e.scrollHeight + e.getBoundingClientRect().top); }); return Math.ceil(mx); });
  if (full > VP[vp].height) { await p.setViewportSize({ width: VP[vp].width, height: Math.min(full + 10, 9000) }); await wait(p, 400); }
}
const rectOf = (p, sel) => p.evaluate((q) => {
  const e = [...document.querySelectorAll(q)].find((x) => x.offsetParent && getComputedStyle(x).display !== "none");
  if (!e) return null;
  const r = e.getBoundingClientRect();
  return { x: r.x, y: r.y + scrollY, w: r.width, h: r.height };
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
          if (r) zooms[side].push(await b64(p, { clip: { x: Math.max(0, r.x - 6), y: Math.max(0, r.y - 6), width: r.w + 12, height: Math.min(r.h + 12, z.maxH) } }));
          else console.log("!! no zoom target", sc.id, side, z.sel);
        }
        await ctx.close();
      }
      const note = `${theme} · ${tag} · base = the current build (#71 System layout d + #72 Dictation page + #73 Tone per app, live on the Mac) in the VITE_MOCK preview · NEW adds only this change · ${CAP}`;
      await compose(b, `p74-${sc.id}-${sc.slug}-${vp}-${theme}.png`, [[sc.cur, [mains.cur]], [sc.nw, [mains.new]]], { title: `#74 · ${sc.t}`, note, theme, w: vp === "desktop" ? "1600" : "2x" });
      await compose(b, `p74-${sc.id}-${sc.slug}-zoom-${vp}-${theme}.png`, [[sc.cur, zooms.cur], [sc.nw, zooms.new]], { title: `#74 · ${sc.t} — zoom on what changes`, note, theme, w: vp === "desktop" ? "1.6x" : "1.4x", stack: vp === "desktop" });
    }
    if (!ONLY.length || ONLY.includes("1S")) {
      const sc = SC.find((s) => s.id === "1A");
      const shots = [];
      for (const s of STATES) {
        const { ctx, p } = await open(b, theme, vp, { ...sc, chg: "state", expand: null, open: s.open }, "new", { state: s.k, rerun: !!s.rerun, open: s.open, patch: s.patch });
        if (vp === "phone") await grow(p, vp);
        else await grow(p, vp);
        const sel = s.k === "noedits" ? LIST : `.dk-it[data-p74="${s.open}"]`;
        const r = await rectOf(p, sel);
        if (!r) { console.log("!! state target", s.k); await ctx.close(); continue; }
        shots.push([s.lab, await b64(p, { clip: { x: Math.max(0, r.x - 6), y: Math.max(0, r.y - 6), width: r.w + 12, height: Math.min(r.h + 12, s.k === "noedits" ? 700 : 1400) } })]);
        await ctx.close();
      }
      const p = await b.newPage({ viewport: { width: 1200, height: 800 } });
      const bg = theme === "dark" ? "#05080d" : "#0f172a";
      const cols = vp === "desktop" ? 1 : 4;
      await p.setContent(`<body style="margin:0;background:${bg};font:600 22px system-ui;color:#fff;padding:24px;width:max-content">
        <div style="font-size:34px;margin-bottom:6px">#74-1 · Edit entries (on A) — states (NEW only; today there are no edit entries)</div>
        <div style="font:400 18px system-ui;color:#cbd5e1;margin-bottom:18px;max-width:2400px">${theme} · ${tag} · #71-11 / #72-3 patterns: one status word + reason, the document is never changed except by a good paste · ${CAP}</div>
        <div style="display:grid;grid-template-columns:repeat(${cols},max-content);gap:26px">${shots.map(([l, i]) => `<div><div style="margin-bottom:8px;color:#93c5fd">${l}</div><img data-s="${vp === "desktop" ? 1.6 : 2}" style="display:block;border-radius:8px;border:1px solid #334155" src="data:image/png;base64,${i}"></div>`).join("")}</div></body>`);
      await p.evaluate(() => Promise.all([...document.images].map((i) => i.decode().then(() => { i.style.width = Math.round(i.naturalWidth / Number(i.dataset.s)) + "px"; }))));
      const sw = await p.evaluate(() => document.body.scrollWidth);
      await p.setViewportSize({ width: sw, height: 800 });
      await p.screenshot({ path: path.join(OUT, `p74-1S-states-${vp}-${theme}.png`), fullPage: true });
      await p.close();
      console.log("wrote", `p74-1S-states-${vp}-${theme}.png`);
    }
  }
  fs.writeFileSync(path.join(OUT, "measure.json"), JSON.stringify(meta, null, 1));
  console.log("overflow > 0:", JSON.stringify(meta.filter((m) => m.overflow > 0)));
  await b.close();
})();
