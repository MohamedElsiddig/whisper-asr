/**
 * Supertonic S3 (#65f) CURRENT vs NEW captures — wording/data inside #65/#60b (owner Q3 = A, no new mockup).
 * READ-ONLY against the live app (APP_PORT=8010): p52-lib's guard aborts every non-GET request.
 *   CURRENT = the deployed app with its own live data (LFM3-Audio speaks Arabic on the GPU).
 *   NEW     = the uncommitted web/ bundle (review-out/supertonic-s3/_dist) with the live GETs reshaped to the S3 API
 *             (§7 of docs/plans/ARABIC-TTS-EVAL.md): `supertonic-3` row (ar, CPU, 401 MB, ar_female only), LFM3-Audio
 *             English-only, `engines.tts.supertonic`, Speak AR migrated to supertonic.
 * Both sides: private IPv4s in the JSON become 192.168.1.60 (sanitised), /home/<user> becomes /home/you.
 *   APP_PORT=8010 tools/run.sh supertonic-s3-review.cjs
 */
const { chromium, fs, path, APP, ROOT, VP, wait, guard } = require("./p52-lib.cjs");
const OUT = path.join(ROOT, "review-out/supertonic-s3");
const DIST = path.join(OUT, "_dist");
fs.mkdirSync(OUT, { recursive: true });

const PRIV = /\b(?:10\.\d{1,3}|192\.168|172\.(?:1[6-9]|2\d|3[01]))\.\d{1,3}\.\d{1,3}\b/g;
const clean = (s) => s.replace(PRIV, "192.168.1.60").replace(/\/home\/[^/\s"']+/g, "/home/you").replace(/\/Users\/[^/\s"']+/g, "/Users/you");

const ST_ROW = {
  id: "supertonic-3", engine: "supertonic", label: "Supertonic 3", languages: ["ar"], runs_on: "cpu", host: "app",
  size_bytes: 401215488, vram_mb: 0, licence: "OpenRAIL-M", licence_url: null, repo: "Supertone/supertonic-3",
  revision: "724fb5ab", voices: [{ name: "ar_female", label: "Arabic — female", description: "Arabic — female", languages: ["ar"], default: true }],
  state: "absent", reason: null, download: null, used_by: [], engine_state: { ready: false, reason: "model_missing" }, loaded: false,
};

/** NEW: reshape the live GETs into the S3 API. CURRENT: only sanitised. */
async function stub(ctx, isNew) {
  const pass = (re, fn) => ctx.route(re, async (r) => {
    if (r.request().method() !== "GET") return r.abort();
    const res = await r.fetch();
    let j = JSON.parse(clean(await res.text()));
    if (isNew && fn) j = fn(j) ?? j;
    r.fulfill({ status: res.status(), contentType: "application/json", body: JSON.stringify(j) });
  });
  await pass(/\/api\/wyoming(\?.*)?$/, (j) => {
    j.presets = j.presets.map((p) => (p.key === "speak_ar" ? { ...p, engine: "supertonic", model: "supertonic-3", voice: "ar_female" } : p));
    j.engines.tts.supertonic = { available: true, model_present: false, companion_up: true, loaded: false, reason: null };
    j.listeners = j.listeners.map((l) => (l.type === "tts" && l.language === "ar" ? { ...l, engine: "supertonic", model: "supertonic-3", worker_id: null, voice: "ar_female", enabled: false, state: "off" } : l));
  });
  await pass(/\/api\/tts\/models(\?.*)?$/, (j) => {
    j.models = j.models.map((m) => (m.engine === "lfm3" ? { ...m, languages: ["en"], voices: m.voices.filter((v) => (v.languages || []).includes("en")) } : m));
    j.models.push(ST_ROW);
    for (const m of j.models) m.used_by = (m.used_by || []).filter((u) => !(m.engine === "lfm3" && /AR/.test(u.name)));
    ST_ROW.used_by = [];
  });
  await ctx.route(/\/api\/(?!wyoming|tts\/models|providers|search|events)[^?]*(\?.*)?$/, async (r) => {
    if (r.request().method() !== "GET") return r.abort();
    const res = await r.fetch();
    const ct = res.headers()["content-type"] || "";
    if (!ct.includes("json")) return r.fulfill({ response: res });
    r.fulfill({ status: res.status(), contentType: ct, body: clean(await res.text()) });
  });
}

const MIME = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml", ".png": "image/png", ".woff2": "font/woff2", ".json": "application/json", ".ico": "image/x-icon", ".webmanifest": "application/manifest+json" };
async function serveBuilt(ctx) {
  await ctx.route((u) => u.origin === new URL(APP).origin && !u.pathname.startsWith("/api") && !u.pathname.startsWith("/v1"), (r) => {
    const u = new URL(r.request().url());
    let f = path.join(DIST, decodeURIComponent(u.pathname));
    if (!f.startsWith(DIST) || !fs.existsSync(f) || fs.statSync(f).isDirectory()) f = path.join(DIST, "index.html");
    r.fulfill({ status: 200, contentType: MIME[path.extname(f)] || "application/octet-stream", body: fs.readFileSync(f) });
  });
}

async function openPage(b, theme, vp, isNew, hash) {
  const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, colorScheme: theme });
  await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch {} }, theme);
  await guard(ctx);
  await stub(ctx, isNew);
  if (isNew) await serveBuilt(ctx);
  const p = await ctx.newPage();
  for (let i = 0; i < 4; i++) {
    try { await p.goto(APP + "/" + hash, { waitUntil: "load", timeout: 30000 }); break; }
    catch (e) { if (i === 3) throw e; await wait(p, 3000); }
  }
  await wait(p, 2600);
  return { ctx, p };
}

async function scrub(p) {
  await p.evaluate((src) => {
    const re = new RegExp(src, "g");
    const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let n; (n = w.nextNode());) if (re.test(n.nodeValue)) n.nodeValue = n.nodeValue.replace(re, "192.168.1.60");
    for (const i of document.querySelectorAll("input")) if (re.test(i.value)) i.value = i.value.replace(re, "192.168.1.60");
  }, PRIV.source);
}

async function clipOf(p, sel, pad = 12) {
  return p.evaluate(([s, pd]) => {
    const el = document.querySelector(s); if (!el) return null;
    el.scrollIntoView({ block: "start" });
    const r = el.getBoundingClientRect();
    const x = Math.max(0, r.x - pd);
    return { x, y: Math.max(0, r.y + window.scrollY - pd), width: Math.min(r.width + pd * 2, window.innerWidth - x), height: r.height + pd * 2 };
  }, [sel, pad]);
}

/** One side: returns the PNG (base64) and the page's scrollWidth. */
async function side(b, theme, vp, isNew, view) {
  const { ctx, p } = await openPage(b, theme, vp, isNew, view.hash);
  await view.prep(p);
  await scrub(p);
  await wait(p, 300);
  const sw = await p.evaluate(() => document.documentElement.scrollWidth);
  const clip = await clipOf(p, view.sel);
  if (!clip) console.log("!! no element", view.sel, isNew ? "NEW" : "CURRENT", vp, theme);
  const png = clip ? await p.screenshot({ fullPage: true, clip }) : await p.screenshot();
  if (isNew) fs.writeFileSync(path.join(OUT, "raw", `${view.id}-new-${vp}-${theme}.png`), png);
  else fs.writeFileSync(path.join(OUT, "raw", `${view.id}-current-${vp}-${theme}.png`), png);
  await ctx.close();
  return { s: png.toString("base64"), sw };
}

async function pair(b, out, left, right, { title, note, theme, w, stack }) {
  const p = await b.newPage({ viewport: { width: w, height: 800 }, deviceScaleFactor: 2 });
  const bg = theme === "dark" ? "#05080d" : "#0f172a";
  await p.setContent(`<body style="margin:0;background:${bg};font:600 24px system-ui;color:#fff;padding:24px">
    <div style="font-size:30px;margin-bottom:6px">${title}</div>
    <div style="font:400 19px system-ui;color:#cbd5e1;margin-bottom:18px">${note}</div>
    <div style="display:flex;gap:36px;align-items:flex-start;${stack ? "flex-direction:column" : ""}">
    <div style="flex:1;min-width:0;width:100%"><div style="margin-bottom:10px">CURRENT · live :8010 (read-only)</div><img style="width:100%;border-radius:8px;border:1px solid #334155" src="data:image/png;base64,${left}"></div>
    <div style="flex:1;min-width:0;width:100%"><div style="margin-bottom:10px;color:#93c5fd">NEW · web/ bundle, S3 API stubbed</div><img style="width:100%;border-radius:8px;border:1px solid #334155" src="data:image/png;base64,${right}"></div></div></body>`);
  await wait(p, 300);
  await p.screenshot({ path: path.join(OUT, out), fullPage: true });
  await p.close();
  console.log("wrote", out);
}

const VIEWS = [
  {
    id: "ha-form-ar",
    title: "Home Assistant → Edit Speak AR (Arabic text-to-speech)",
    hash: "#/system?tab=connections",
    sel: "form.ha-form",
    prep: async (p) => {
      const btn = p.getByRole("button", { name: /Edit Speak AR/ }).first();
      if (!(await btn.count())) return console.log("!! no Edit Speak AR");
      await btn.click();
      await wait(p, 1500);
    },
  },
  {
    id: "voices-row",
    title: "System → Machines & models → Voices · text-to-speech",
    hash: "#/system?tab=workers",
    sel: ".tts-g",
    prep: async (p) => {
      await wait(p, 1200);
      if (!(await p.locator(".tts-g").count())) {
        const m = p.getByRole("button", { name: /Models/ }).first();
        if (await m.count()) { await m.click(); await wait(p, 1500); }
      }
    },
  },
];
const NOTE = "Supertonic S3 (#65f, owner Q3 = A: wording and data inside #65/#60b). NEW data = the live GETs reshaped to the §7 API (supertonic-3: Arabic, CPU, 401 MB, Female only, not downloaded yet; LFM3-Audio English-only; Speak AR migrated, kept off). Addresses sanitised.";

(async () => {
  fs.mkdirSync(path.join(OUT, "raw"), { recursive: true });
  const b = await chromium.launch(process.env.CHROME ? { executablePath: process.env.CHROME } : {});
  const log = [];
  const ONLY = (process.env.ONLY || "").split(",").filter(Boolean);
  for (const theme of ["light", "dark"]) for (const vp of ["desktop", "phone"]) {
    const tag = vp === "desktop" ? "2560×1440" : "390×844";
    for (const v of VIEWS) {
      if (ONLY.length && !ONLY.includes(v.id)) continue;
      const L = await side(b, theme, vp, false, v);
      const R = await side(b, theme, vp, true, v);
      log.push({ id: v.id, theme, vp, scrollWidthCurrent: L.sw, scrollWidthNew: R.sw });
      await pair(b, `${v.id}-${vp}-${theme}.png`, L.s, R.s, { title: `${v.title} · ${tag} · 2× · ${theme}`, note: NOTE, theme, w: vp === "desktop" ? 2560 : 800, stack: vp === "desktop" });
    }
  }
  fs.writeFileSync(path.join(OUT, "scrollwidth.json"), JSON.stringify(log, null, 1));
  console.log(JSON.stringify(log));
  await b.close();
})();
