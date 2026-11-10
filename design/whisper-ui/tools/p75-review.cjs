/**
 * #75 Assistant key — CURRENT vs NEW captures for the console (75-1 A/B/C, 75-1F filter, 75-1S states, 75-2 card row,
 * 75-3 A/B/C settings placement, 75-3S settings states). 75-4 / 75-5 (Mac) are p75-mac.cjs. Runs against the VITE_MOCK
 * preview of the current web source (#71 + #72 + #73 built and live, #74 edit rows in the working tree) in Docker —
 * [sample] data only, nothing of the owner's is read. Read-only: every non-GET is aborted, /api/providers/{id}/models and
 * /test are stubbed.
 *   APP_URL=http://<preview container IP>:5174 tools/run.sh p75-review.cjs      ONLY=1A,1B,1C,1F,1S,2,3A,3B,3C,3S · THEME=light · VP=desktop
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");
const { DICTATE } = require("./p72-sample.cjs");
const { takes } = require("./p75-sample.cjs");
const APP = process.env.APP_URL || "http://host.docker.internal:5174";
const ROOT = path.resolve(__dirname, "..");
const OUT = path.join(ROOT, "review-out/p75");
fs.mkdirSync(OUT, { recursive: true });
const JS = fs.readFileSync(path.join(ROOT, "changes/75-assistant.js"), "utf8");
const VP = { desktop: { width: 2560, height: 1440 }, phone: { width: 390, height: 844 } };
const ONLY = (process.env.ONLY || "").split(",").filter(Boolean);
const THEMES = process.env.THEME ? [process.env.THEME] : ["light", "dark"];
const VPS = process.env.VP ? [process.env.VP] : ["desktop", "phone"];
const wait = (p, ms) => p.waitForTimeout(ms);
const NOW = Date.now();
const D = { ...DICTATE, shortcuts: { ...DICTATE.shortcuts, edit: "Ctrl+Alt+E" }, chords: { ...DICTATE.chords, edit: "Ctrl+Alt+E" } };

const SRC = [{ id: "lmstudio", label: "LM Studio", available: true, reason: null }, { id: "builtin", label: "Built-in", available: true, reason: null }];
const TM = { source: "lmstudio", base_url: "http://host.docker.internal:1234/v1", model: "sample-7b-instruct", provider_id: null, cloud_allowed: false, cleanup_auto: false, ready: true, reason: null, sources: SRC };

const LIST = "#p-dictation section.card";
const EXP = "Weekly sync: the launch";
const SC = [
  { id: "1A", slug: "assistant-entry-A-answer-first", hash: "#/dictation", chg: "A", expand: EXP, open: "smp-a1", zoom: [{ sel: LIST, maxH: 2300 }],
    t: "75-1 · Option A (recommended) — an assistant entry, answer-first: the answer is the headline, the question a chip",
    cur: "CURRENT · today's build given the same [sample] takes (an assistant entry falls back to a plain Dictate row)",
    nw: "NEW · A — answer headline · ? “question” chip · Assistant · intent · Answered; opened: You asked, Understood, Answer + Copy, Sources, Ask again…" },
  { id: "1B", slug: "assistant-entry-B-question-first", hash: "#/dictation", chg: "B", expand: EXP, open: "smp-a1", zoom: [{ sel: LIST, maxH: 2300 }],
    t: "75-1 · Option B — an assistant entry, question-first: “summarise my last recording” is the headline, a one-line answer under it",
    cur: "CURRENT · today's build given the same [sample] takes", nw: "NEW · B — question headline + → one-line answer preview; opened as A" },
  { id: "1C", slug: "assistant-entry-C-chat-pair", hash: "#/dictation", chg: "C", expand: EXP, open: "smp-a1", zoom: [{ sel: LIST, maxH: 2300 }],
    t: "75-1 · Option C — an assistant entry as a chat pair: the question bubble, then the answer bubble",
    cur: "CURRENT · today's build given the same [sample] takes", nw: "NEW · C — question bubble (right) + answer bubble (left, 3 lines); opened as A" },
  { id: "1F", slug: "mode-filter-assistant", hash: "#/dictation", chg: "filter", zoom: [{ sel: LIST, maxH: 1500 }],
    t: "75-1 · Mode filter gains Assistant (drawn on A): All modes · Dictate · Translate · Edit · Assistant",
    cur: "CURRENT · Mode: All modes · Dictate · Translate · Edit", nw: "NEW · Mode = Assistant picked (list drawn open): only questions, Clear" },
  { id: "2", slug: "card-assistant-shortcut-row", hash: "#/system?sec=dictation", chg: "row", zoom: [{ sel: "#dict-card", maxH: 1500 }],
    t: "75-2 · Dictation card: a fourth shortcut row “Ask assistant ⌃⌥A” after Edit selection (same pill + Change + recorder + conflict line)",
    cur: "CURRENT · three shortcut rows (Dictate, Translate, Edit selection)", nw: "NEW · Ask assistant ⌃⌥A · Change · “Press, ask about your recordings” · Uninstall: four shortcuts" },
  { id: "3A", slug: "settings-A-own-tile", hash: "#/system?sec=dictation", chg: "setA", zoom: [{ sel: "#stpanel-machine .sysd", maxH: 1700 }],
    t: "75-3 · Option A (recommended) — Assistant settings as their own tile + section in Machines & models, right after Dictation",
    cur: "CURRENT · Machines & models, Dictation open (no assistant)", nw: "NEW · A — tile “Assistant ● On · ⌃⌥A · sample-7b-instruct”, its section open: one card, one Save" },
  { id: "3B", slug: "settings-B-dictation-card", hash: "#/system?sec=dictation", chg: "setB", zoom: [{ sel: "#dict-card", maxH: 2600 }],
    t: "75-3 · Option B — an Assistant row in the Dictation card, its settings opening inside the card",
    cur: "CURRENT · the Dictation card", nw: "NEW · B — Assistant row after Clean up + Settings… panel inside the card" },
  { id: "3C", slug: "settings-C-text-tab", hash: "#/system?tab=text", chg: "setC", zoom: [{ sel: "#stpanel-text .sysd", maxH: 1700 }],
    t: "75-3 · Option C — Assistant settings as a tile in Text & documents, after Tone per app (next to the model it uses)",
    cur: "CURRENT · Text & documents", nw: "NEW · C — tile “Assistant” after Tone per app, its section open (same card as A)" },
];
const noAns = (d) => ({ ...d, status: "running", text: { ...d.text, answer: null, copy: d.text.command, delivered: "none" } });
const STATES = [
  { k: "again", lab: "Ask again… open (question editable; nothing is pasted)", open: "smp-a1", again: true },
  { k: "running", lab: "Asking (a long summary running; Stop; the progress live via events)", open: "smp-a1", patch: { "smp-a1": (d) => ({ ...noAns(d), steps: { ...d.steps, assistant: { ...d.steps.assistant, status: "running" } } }) } },
  { k: "confirm", lab: "Ask again on Documents → the console asks first, naming the provider", open: "smp-a3", confirm: true },
  { k: "cloud", lab: "Answered with a cloud Text model (A2) — the cloud note", open: "smp-a2" },
  { k: "refused", lab: "Refused — not something the assistant does", open: "smp-a5" },
  { k: "nochoice", lab: "Not answered — 3 recordings matched, none picked", open: "smp-a6" },
  { k: "nomodel", lab: "Failed — needs a text model (link to Text model)", open: "smp-a6", patch: { "smp-a6": (d) => ({ ...d, steps: { ...d.steps, assistant: { ...d.steps.assistant, status: "failed", code: "no_text_model", understood: "Summarise “Design review” (6 Nov, 35 min)" } } }) } },
  { k: "empty", lab: "Mode = Assistant, no questions yet (empty, real key)" },
];
const SETSTATES = [
  { k: "dirty", lab: "Changed, not saved (one Save top-right)" },
  { k: "cloud", lab: "Text model is Cloud (A2) — the existing cloud note" },
  { k: "nomodel", lab: "No text model — what still works" },
  { k: "voice", lab: "A voice downloaded — Read answers aloud can be switched on" },
  { k: "off", lab: "Assistant off — the key is hidden on the clients" },
];
const CAP = "[sample] data: every take, question, answer, recording title and app is invented for this review; the text models (“sample-7b-instruct”, “sample-cloud-model”) are stubs; the rest is the VITE_MOCK preview's own sample data. Read-only, non-GET aborted.";

async function guard(ctx, data) {
  await ctx.route("**/*", async (r) => {
    const req = r.request();
    if (!["GET", "HEAD", "OPTIONS"].includes(req.method())) return r.abort();
    const u = new URL(req.url());
    const json = (b) => r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(b) });
    if (/\/api\/providers\/[^/]+\/(models|test)/.test(u.pathname)) return json({ models: [], fetched_at: new Date().toISOString(), source: "cache" });
    if (u.pathname === "/api/dictate") return json(D);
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
  p.on("console", (m) => { if (/p75/.test(m.text())) console.log("  console:", m.text()); });
  await p.goto(APP + "/" + sc.hash, { waitUntil: "load", timeout: 30000 });
  await wait(p, 3000);
  if (sc.expand) { await p.locator(".dk-txt", { hasText: sc.expand }).first().click(); await wait(p, 500); }
  if (side === "new") {
    await p.evaluate((s) => { window.__S75 = s; window.__S75_APPLIED = false; }, { chg: sc.chg, data, open: sc.open, ...extra, patch: undefined });
    await p.addScriptTag({ content: JS });
    await p.waitForFunction(() => window.__S75_APPLIED === true, null, { timeout: 8000 }).catch(() => console.log("!! inject", sc.id));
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
      const note = `${theme} · ${tag} · base = the current build (#71 System layout d + #72 Dictation page + #73 Tone per app live; #74 edit rows + Edit selection row from the working tree) in the VITE_MOCK preview · NEW adds only this change · ${CAP}`;
      await compose(b, `p75-${sc.id}-${sc.slug}-${vp}-${theme}.png`, [[sc.cur, [mains.cur]], [sc.nw, [mains.new]]], { title: `#75 · ${sc.t}`, note, theme, w: vp === "desktop" ? "1600" : "2x" });
      await compose(b, `p75-${sc.id}-${sc.slug}-zoom-${vp}-${theme}.png`, [[sc.cur, zooms.cur], [sc.nw, zooms.new]], { title: `#75 · ${sc.t} — zoom on what changes`, note, theme, w: vp === "desktop" ? "1.6x" : "1.4x", stack: vp === "desktop" });
    }
    const sheetOf = async (id, list, scId, chg, selOf, maxH, title, sub) => {
      if (ONLY.length && !ONLY.includes(id)) return;
      const sc = SC.find((s) => s.id === scId);
      const shots = [];
      for (const s of list) {
        const { ctx, p } = await open(b, theme, vp, { ...sc, chg, expand: null, open: s.open }, "new", { state: s.k, again: !!s.again, confirm: !!s.confirm, open: s.open, patch: s.patch });
        meta.push({ id: `${id}-${s.k}`, side: "new", vp, theme, overflow: await p.evaluate(() => document.documentElement.scrollWidth - innerWidth) });
        await grow(p, vp);
        const r = await rectOf(p, selOf(s));
        if (!r) { console.log("!! state target", s.k); await ctx.close(); continue; }
        shots.push([s.lab, await b64(p, { clip: { x: Math.max(0, r.x - 6), y: Math.max(0, r.y - 6), width: r.w + 12, height: Math.min(r.h + 12, maxH(s)) } })]);
        await ctx.close();
      }
      const p = await b.newPage({ viewport: { width: 1200, height: 800 } });
      const bg = theme === "dark" ? "#05080d" : "#0f172a";
      const cols = vp === "desktop" ? (id === "3S" ? 2 : 1) : 4;
      await p.setContent(`<body style="margin:0;background:${bg};font:600 22px system-ui;color:#fff;padding:24px;width:max-content">
        <div style="font-size:34px;margin-bottom:6px">${title}</div>
        <div style="font:400 18px system-ui;color:#cbd5e1;margin-bottom:18px;max-width:2400px">${theme} · ${tag} · ${sub} · ${CAP}</div>
        <div style="display:grid;grid-template-columns:repeat(${cols},max-content);gap:26px">${shots.map(([l, i]) => `<div><div style="margin-bottom:8px;color:#93c5fd">${l}</div><img data-s="${vp === "desktop" ? 1.6 : 2}" style="display:block;border-radius:8px;border:1px solid #334155" src="data:image/png;base64,${i}"></div>`).join("")}</div></body>`);
      await p.evaluate(() => Promise.all([...document.images].map((i) => i.decode().then(() => { i.style.width = Math.round(i.naturalWidth / Number(i.dataset.s)) + "px"; }))));
      const sw = await p.evaluate(() => document.body.scrollWidth);
      await p.setViewportSize({ width: sw, height: 800 });
      const file = `p75-${id}-states-${vp}-${theme}.png`;
      await p.screenshot({ path: path.join(OUT, file), fullPage: true });
      await p.close();
      console.log("wrote", file);
    };
    await sheetOf("1S", STATES, "1A", "state", (s) => (s.k === "empty" ? LIST : `.dk-it[data-p75="${s.open}"]`), (s) => (s.k === "empty" ? 700 : 1500),
      "#75-1 · Assistant entries (on A) — states (NEW only; today there are no assistant entries)", "#71-11 / #72-3 patterns: one status word + reason; an answer is never pasted");
    await sheetOf("3S", SETSTATES, "3A", "set", () => "#p75-card", () => 1400,
      "#75-3 · Assistant settings (on A) — states (NEW only)", "one card, one Save top-right (#73); the cloud note is the Text model's own (“The transcript text leaves this machine”)");
  }
  fs.writeFileSync(path.join(OUT, "measure.json"), JSON.stringify(meta, null, 1));
  console.log("overflow > 0:", JSON.stringify(meta.filter((m) => m.overflow > 0)));
  await b.close();
})();
