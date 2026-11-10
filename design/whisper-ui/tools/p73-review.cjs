/**
 * #73 Tone per app — CURRENT vs NEW captures (73-1 A, 73-1 B, 73-2 + its states, 73-3, 73-4). 73-5 (Mac) is p73-mac.cjs.
 * Runs against the VITE_MOCK preview of the current web source (#71 + #72 built and live) in Docker — sample data only,
 * nothing of the owner's is read. Read-only: every non-GET is aborted, /api/providers/{id}/models and /test are stubbed.
 *   docker run -d --name p73-mockvite … (see mockups/p73-tone-per-app.md §10), then
 *   APP_URL=http://<preview container IP>:5174 tools/run.sh p73-review.cjs      ONLY=1A,1B,2,2S,3,4 · THEME=light · VP=desktop
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");
const { DICTATE } = require("./p72-sample.cjs");
const APP = process.env.APP_URL || "http://host.docker.internal:5174";
const ROOT = path.resolve(__dirname, "..");
const OUT = path.join(ROOT, "review-out/p73");
fs.mkdirSync(OUT, { recursive: true });
const JS = fs.readFileSync(path.join(ROOT, "changes/73-tone-per-app.js"), "utf8");
const VP = { desktop: { width: 2560, height: 1440 }, phone: { width: 390, height: 844 } };
const ONLY = (process.env.ONLY || "").split(",").filter(Boolean);
const THEMES = process.env.THEME ? [process.env.THEME] : ["light", "dark"];
const VPS = process.env.VP ? [process.env.VP] : ["desktop", "phone"];
const wait = (p, ms) => p.waitForTimeout(ms);
const NOW = Date.now();

// ---------------------------------------------------------------- [sample] answers the mock doesn't give
const SRC = [{ id: "lmstudio", label: "LM Studio", available: true, reason: null }, { id: "ollama", label: "Ollama", available: true, reason: null },
  { id: "builtin", label: "Built-in", available: true, reason: null }, { id: "cloud", label: "Cloud", available: true, reason: null }];
const TM = { source: "lmstudio", base_url: "http://host.docker.internal:1234/v1", model: "sample-7b-instruct", provider_id: null, cloud_allowed: false, cleanup_auto: false, ready: true, reason: null, sources: SRC };
const PROBE = (src, running) => ({ source: src, available: true, running, models: running ? [{ id: "sample-7b-instruct", name: "Sample 7B", context_tokens: 32768, loaded: true }] : [], detail: null, cached: false, fetched_at: new Date().toISOString(), source_kind: "local", base_url: `http://host.docker.internal:${src === "lmstudio" ? 1234 : 11434}/v1` });

const SHARE = { policy: "smart", may_unload: ["*"], rule: "idle", protected: [], worker: "auto", worker_options: [{ id: "local", name: "This Mac", default: true, same_machine: true }],
  margin_mb: 600, min_resident_sec: 10, source: "lmstudio", applies: true,
  domain: { worker_id: "local", worker_name: "This Mac", lm_base_url: "http://host.docker.internal:1234/v1", lm_host: "host.docker.internal:1234", shared: true, why: "same machine" },
  memory: { kind: "unified", total_mb: 36864, free_mb: 20480 }, footprints: [], events: [] };
/** 73-4: eight [sample] takes in the contract's shape; the clean-up/translate steps carry the resolved style (+ the new `tone`). */
function takes() {
  const at = (m) => new Date(NOW - m * 60000).toISOString();
  const D = (o) => {
    const created = at(o.mins);
    const steps = {};
    for (const [k, v] of Object.entries(o.steps)) steps[k] = { at: created, ...v };
    const text = { spoken: o.spoken ?? null, translated: o.translated ?? null, cleaned: o.cleaned ?? null, delivered: o.delivered ?? "spoken", truncated: false };
    text.copy = text.cleaned ?? text.translated ?? text.spoken;
    const s = steps;
    const status = text.spoken == null && text.translated == null ? "failed"
      : (s.translate?.status === "failed" || ["failed", "client-timeout"].includes(s.cleanup?.status) || ["denied", "failed"].includes(s.paste?.status)) ? "partial" : "ok";
    return { id: o.id, job_id: `01JMOCKDICT${o.id.slice(-2).toUpperCase()}`, created_at: created, updated_at: created, client: o.client ?? "mac", client_version: "0.1.0",
      mode: o.mode ?? "dictate", target: o.target ?? null, app: o.app ?? null, status, language: o.language ?? "en", audio_sec: o.audio_sec ?? 4, audio_available: o.audio_available ?? true,
      model: "large-v3-turbo", worker_label: "This Mac", text, steps, attempts: 1 };
  };
  const ok = { status: "ok", sec: 1.0, model: "turbo" };
  return [
    D({ id: "p73-d1", mins: 3, app: { id: "com.apple.mail", name: "Mail" }, audio_sec: 6.2, spoken: "um hi Sara thanks for the notes I'll send the revised budget by Thursday", cleaned: "Hi Sara, thank you for the notes. I will send the revised budget by Thursday.", delivered: "cleaned",
      steps: { transcribe: ok, cleanup: { status: "ok", style: "formal", sec: 2.4, tone: { source: "category", match: "email" } }, paste: { status: "pasted", via: "cmd-v" } } }),
    D({ id: "p73-d2", mins: 9, app: { id: "com.google.Chrome", name: "Google Chrome", site: "slack" }, audio_sec: 4.8, spoken: "can we move the stand-up to ten thirty tomorrow the client call runs over", cleaned: "can we move the stand-up to 10:30 tomorrow? the client call runs over", delivered: "cleaned",
      steps: { transcribe: ok, cleanup: { status: "ok", style: "casual", sec: 1.9, tone: { source: "site", match: "site:slack" } }, paste: { status: "pasted", via: "cmd-v" } } }),
    D({ id: "p73-d3", mins: 17, app: { id: "com.apple.Terminal", name: "Terminal" }, audio_sec: 3.2, spoken: "um docker compose logs app app --follow", cleaned: "docker compose logs app --follow", delivered: "cleaned",
      steps: { transcribe: ok, cleanup: { status: "ok", style: "plain", sec: 0.01, engine: "rules", tone: { source: "category", match: "code" } }, paste: { status: "pasted", via: "cmd-v" } } }),
    D({ id: "p73-d4", mins: 31, mode: "translate", target: "en", app: { id: "com.apple.Notes", name: "Notes" }, language: "ar", audio_sec: 5.5, spoken: "ذكّرني أتصل بالبنك بخصوص التحويل يوم الأحد", translated: "Remind me to call the bank about the transfer on Sunday.", delivered: "translated",
      steps: { transcribe: { ...ok, model: "large-v3" }, translate: { status: "ok", path: "text_model", sec: 1.2, style: "standard", tone: { source: "rule", match: "com.apple.Notes" } }, paste: { status: "pasted", via: "cmd-v" } } }),
    D({ id: "p73-d5", mins: 52, app: { id: "com.1password.1password", name: "1Password" }, audio_sec: 2.6, spoken: "shared vault for the studio team", delivered: "spoken",
      steps: { transcribe: ok, cleanup: { status: "skipped", style: "off", reason: "tone:off", tone: { source: "rule", match: "com.1password.1password" } }, paste: { status: "pasted", via: "cmd-v" } } }),
    D({ id: "p73-d6", mins: 60 * 19, mode: "translate", target: "ar", app: { id: "com.apple.MobileSMS", name: "Messages" }, audio_sec: 3.9, spoken: "I'll be ten minutes late, start without me", translated: "رح أتأخر عشر دقايق، ابدؤوا بدوني", delivered: "translated",
      steps: { transcribe: ok, translate: { status: "ok", sec: 1.9, style: "casual", tone: { source: "category", match: "chat" } }, paste: { status: "pasted", via: "cmd-v" } } }),
    D({ id: "p73-d7", mins: 60 * 21, app: { id: "com.apple.iWork.Pages", name: "Pages" }, audio_sec: 7.1, spoken: "the second quarter numbers are uh better than we expected", cleaned: "The second-quarter numbers are better than we expected.", delivered: "cleaned",
      steps: { transcribe: ok, cleanup: { status: "ok", style: "light", sec: 2.0, tone: { source: "default", match: null } }, paste: { status: "pasted", via: "cmd-v" } } }),
    D({ id: "p73-d8", mins: 60 * 24 * 9, app: { id: "com.apple.Notes", name: "Notes" }, audio_sec: 7.4, audio_available: false, spoken: "groceries oat milk eggs coffee beans and the good bread", cleaned: "Groceries: oat milk, eggs, coffee beans and the good bread.", delivered: "cleaned",
      steps: { transcribe: ok, cleanup: { status: "ok", style: "light", sec: 2.1 }, paste: { status: "pasted", via: "cmd-v" } } }),
  ];
}
/** What NEW writes on each take's clean-up / translate step (text start → words). The older take (d8) has no `tone`: it keeps "light". */
const TONES = {
  "Hi Sara": { tone: "Formal", where: "Mail", src: "built-in: Email", extra: "2.4 s" },
  "can we move": { tone: "Casual", where: "Slack (site)", src: "built-in site in Google Chrome: Chat", extra: "1.9 s" },
  "docker compose": { tone: "Plain", where: "Terminal", src: "built-in: Code & terminals", extra: "rules, no text model" },
  "Remind me": { tone: "Standard", where: "Notes", src: "your rule", extra: "1.2 s", translate: true },
  "shared vault": { tone: "Off", where: "1Password", src: "your rule — pasted as spoken", off: true },
  "رح أتأخر": { tone: "Casual", where: "Messages", src: "built-in: Chat", extra: "1.9 s", translate: true },
  "The second-quarter": { tone: "Light", where: "default", src: "no rule or category for Pages", extra: "2.0 s" },
  "Groceries": { tone: "Light", where: "", src: "before Tone per app: the style the app sent", extra: "2.1 s" },
};

const SC = [
  { id: "1A", slug: "placement-A-wording-tile", hash: "#/system?tab=text", chg: "A", zoom: [{ sel: "#stpanel-text .sysd", maxH: 1400 }],
    t: "73-1 · Option A (recommended) — a “Tone per app” tile in System → Text & documents, next to Text model",
    cur: "CURRENT · Text & documents today (Wording = Text model only)", nw: "NEW · A — Tone per app tile + section (fresh setup: no rules yet)" },
  { id: "1B", slug: "placement-B-dictation-row", hash: "#/system?sec=dictation", chg: "B", zoom: [{ sel: "#dict-card", maxH: 2000 }],
    t: "73-1 · Option B — a “Tone per app” row in System → Dictation that opens the editor inside the card",
    cur: "CURRENT · the Dictation card today", nw: "NEW · B — Tone per app row after Clean up, Edit… open (same editor as A)" },
  { id: "2", slug: "rules-editor", hash: "#/system?tab=text", base: "A", chg: "rules", zoom: [{ sel: "#p73-card", maxH: 1600 }],
    t: "73-2 · The editor in use — built-ins with Change, your rules, recent apps with one-click + Rule, Try an app",
    cur: "CURRENT · 73-1 A as proposed (fresh: no rules)", nw: "NEW · 3 rules, Chat being changed (unsaved), Recent apps, Try → Formal" },
  { id: "3", slug: "cleanup-row-per-app", hash: "#/system?sec=dictation", chg: "cleanrow", style: "auto", zoom: [{ sel: "#dict-card", maxH: 760 }],
    t: "73-3 · Dictation card: the Clean up row for Style = Per app",
    cur: "CURRENT · today's row (the Mac app's Style = Light)", nw: "NEW · Style = Per app: “On · Per app” · 3 rules · others Light · link to Tone per app" },
  { id: "4", slug: "dictation-entry-tone", hash: "#/dictation", chg: "entries", expand: "docker compose", zoom: [{ sel: "#p-dictation section.card, main section.card", maxH: 2000 }],
    t: "73-4 · Dictation page: the tone each take got, on its clean-up / translate step",
    cur: "CURRENT · the same [sample] takes as today's page shows them", nw: "NEW · “Formal · Mail”, “Casual · Slack (site)”, “Plain · Terminal”; the opened take says why" },
];
const STATES = ["loading", "error", "saving", "saved", "dup", "norecent", "elsewhere"];
const STATE_LAB = { loading: "Loading (fixed-height rows; tile shows a skeleton)", error: "Couldn't load (tile: Couldn't load)", saving: "Saving…", saved: "Saved", dup: "Add rule: duplicate app", norecent: "Recent apps: none yet", elsewhere: "Changed elsewhere (#69) — edits kept" };
const CAP = "[sample] data: the takes, apps, counts and rules are invented for this review; the text model (“sample-7b-instruct”) and everything else is the VITE_MOCK preview's own sample data. Read-only, non-GET aborted.";

async function guard(ctx, sc) {
  const dict = { ...DICTATE, cleanup: { ...DICTATE.cleanup, style: sc.styleSide || "light" } };
  const DATA = takes();
  await ctx.route("**/*", async (r) => {
    const req = r.request();
    if (!["GET", "HEAD", "OPTIONS"].includes(req.method())) return r.abort();
    const u = new URL(req.url());
    const json = (b) => r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(b) });
    if (/\/api\/providers\/[^/]+\/(models|test)/.test(u.pathname)) return json({ models: [], fetched_at: new Date().toISOString(), source: "cache" });
    if (u.pathname === "/api/dictate") return json(dict);
    if (u.pathname === "/api/textmodel") return json(TM);
    if (u.pathname === "/api/gpu-share") return json(SHARE);
    if (u.pathname === "/api/gpu-share/lmstudio") return json([]);
    if (u.pathname === "/api/textmodel/models") return json(PROBE(u.searchParams.get("source") || "lmstudio", u.searchParams.get("source") !== "ollama"));
    if (sc.id === "4" && u.pathname === "/api/dictations") return json({ items: DATA, next_cursor: null, keep_history: true, total: DATA.length });
    return r.fallback();
  });
}

async function open(b, theme, vp, sc, side, extra = {}) {
  const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, colorScheme: theme });
  await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch {} }, theme);
  await guard(ctx, { ...sc, styleSide: side === "new" ? sc.style : undefined });
  const p = await ctx.newPage();
  p.on("pageerror", (e) => console.log("  pageerror:", String(e.message).slice(0, 200)));
  p.on("console", (m) => { if (/p73/.test(m.text())) console.log("  console:", m.text()); });
  await p.goto(APP + "/" + sc.hash, { waitUntil: "load", timeout: 30000 });
  await wait(p, 3000);
  if (sc.expand) { await p.locator(".dk-txt", { hasText: sc.expand }).first().click(); await wait(p, 500); }
  const inject = async (cfg) => {
    await p.evaluate((s) => { window.__S73 = s; window.__S73_APPLIED = false; }, cfg);
    await p.addScriptTag({ content: JS });
    await p.waitForFunction(() => window.__S73_APPLIED === true, null, { timeout: 8000 }).catch(() => console.log("!! inject", sc.id));
  };
  if (sc.base) await inject({ chg: sc.base });
  if (side === "new") await inject({ chg: sc.chg, tones: TONES, ...extra });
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
      const note = `${theme} · ${tag} · base = the current build (#71 System layout d + #72 Dictation page, live on the Mac) in the VITE_MOCK preview · NEW adds only this change · ${CAP}`;
      await compose(b, `p73-${sc.id}-${sc.slug}-${vp}-${theme}.png`, [[sc.cur, [mains.cur]], [sc.nw, [mains.new]]], { title: `#73 · ${sc.t}`, note, theme, w: vp === "desktop" ? "1600" : "2x" });
      await compose(b, `p73-${sc.id}-${sc.slug}-zoom-${vp}-${theme}.png`, [[sc.cur, zooms.cur], [sc.nw, zooms.new]], { title: `#73 · ${sc.t} — zoom on what changes`, note, theme, w: vp === "desktop" ? "1.6x" : "1.4x", stack: vp === "desktop" });
    }
    if (!ONLY.length || ONLY.includes("2S")) {
      const sc = SC.find((s) => s.id === "2");
      const shots = [];
      for (const st of STATES) {
        const { ctx, p } = await open(b, theme, vp, { ...sc, base: null }, "new", { chg: "state", state: st });
        // desktop: the section is narrowed to 1320 px on this sheet only, so its header (Save · Saved) and Try again fit the crop
        if (vp === "desktop") { await p.addStyleTag({ content: "#p73-card{max-width:1320px}" }); await wait(p, 200); }
        if (vp === "phone") await grow(p, vp);
        const card = await rectOf(p, "#p73-card");
        const nav = await rectOf(p, "#stpanel-text .sysd-nav");
        // the tile and the section together, so the tile's state is visible next to the section's
        const x = Math.min(card.x, nav.x) - 6, y = Math.min(card.y, nav.y) - 6;
        const right = card.x + card.w;
        const h = Math.min(Math.max(card.y + card.h, nav.y + nav.h) - y + 12, vp === "phone" ? 1500 : st === "loading" || st === "error" ? 420 : st === "dup" || st === "norecent" ? 1000 : 640);
        shots.push([st, await b64(p, { clip: { x, y, width: right - x + 12, height: h } })]);
        await ctx.close();
      }
      const p = await b.newPage({ viewport: { width: 1200, height: 800 } });
      const bg = theme === "dark" ? "#05080d" : "#0f172a";
      const cols = vp === "desktop" ? 2 : 4;
      await p.setContent(`<body style="margin:0;background:${bg};font:600 22px system-ui;color:#fff;padding:24px;width:max-content">
        <div style="font-size:34px;margin-bottom:6px">#73-2 · Tone per app (on A) — states (NEW only; today there is no such section)</div>
        <div style="font:400 18px system-ui;color:#cbd5e1;margin-bottom:18px;max-width:2400px">${theme} · ${tag} · #71-11 pattern; desktop crops narrow the section to 1320 px so its header fits (skeleton rows, red strip + Try again, tile mirrors the state) · ${CAP}</div>
        <div style="display:grid;grid-template-columns:repeat(${cols},max-content);gap:26px">${shots.map(([s, i]) => `<div><div style="margin-bottom:8px;color:#93c5fd">${STATE_LAB[s]}</div><img data-s="${vp === "desktop" ? 1.6 : 2}" style="display:block;border-radius:8px;border:1px solid #334155" src="data:image/png;base64,${i}"></div>`).join("")}</div></body>`);
      await p.evaluate(() => Promise.all([...document.images].map((i) => i.decode().then(() => { i.style.width = Math.round(i.naturalWidth / Number(i.dataset.s)) + "px"; }))));
      const sw = await p.evaluate(() => document.body.scrollWidth);
      await p.setViewportSize({ width: sw, height: 800 });
      await p.screenshot({ path: path.join(OUT, `p73-2S-states-${vp}-${theme}.png`), fullPage: true });
      await p.close();
      console.log("wrote", `p73-2S-states-${vp}-${theme}.png`);
    }
  }
  fs.writeFileSync(path.join(OUT, "measure.json"), JSON.stringify(meta, null, 1));
  console.log("overflow > 0:", JSON.stringify(meta.filter((m) => m.overflow > 0)));
  await b.close();
})();
