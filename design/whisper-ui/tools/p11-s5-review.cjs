/**
 * P11 S5 CURRENT vs NEW captures — Parakeet v2 in a Home Assistant listener (#64i–m, approved 2026-10-30;
 * owner 1 Nov: an English Parakeet listener runs Parakeet directly, no language check, Turbo only when it is too slow
 * or unavailable).
 * READ-ONLY against the live app (APP_PORT=8010): p52-lib's guard aborts every non-GET request.
 *   CURRENT = the deployed bundle; NEW = the uncommitted web/ bundle (review-out/p11-s5/_dist).
 *   Both sides get the SAME stubbed /api/wyoming ([sample] listeners, the P11 S3 API shape: a Parakeet "Assist EN"
 *   with fallback_model, engine_state and Recent entries with model / model_requested / fallback_reason), so the
 *   difference is only the UI. Other GETs pass through sanitised (private IPv4 → 192.168.1.60, /home/<user> → /home/you).
 *   APP_PORT=8010 tools/run.sh p11-s5-review.cjs
 */
const { chromium, fs, path, APP, ROOT, VP, wait, guard } = require("./p52-lib.cjs");
const OUT = path.join(ROOT, "review-out/p11-s5");
const DIST = path.join(OUT, "_dist");
fs.mkdirSync(path.join(OUT, "raw"), { recursive: true });

const PRIV = /\b(?:10\.\d{1,3}|192\.168|172\.(?:1[6-9]|2\d|3[01]))\.\d{1,3}\.\d{1,3}\b/g;
const clean = (s) => s.replace(PRIV, "192.168.1.60").replace(/\/home\/[^/\s"']+/g, "/home/you").replace(/\/Users\/[^/\s"']+/g, "/Users/you");

const ago = (s) => new Date(Date.now() - s * 1000).toISOString();
const HA = "192.168.1.60";
const rec = (o) => ({ at: ago(120), peer: HA, audio_sec: 2.1, language: "en", engine: "parakeet", model: "parakeet-v2", worker: null, fallback_from: null,
  latency_ms: 480, outcome: "ok", chars: 25, heard: "turn on the kitchen light", gpu: null, model_requested: "parakeet-v2", fallback_reason: null, language_probability: null, ...o });
const base = (o) => ({ type: "stt", enabled: true, worker_id: null, voice: null, allow: [HA], allow_any: false, keep_in_history: false, vocabulary: true,
  state: "listening", reason: null, info_languages: ["en"], connections: 0, denied: 0, last_denied: null, refused_cap: 0, closed_lifetime: 0, recent: [], ...o });
function overview(state) {
  const es = state === "amber" ? { ready: false, reason: "model_missing", fallback_ready: true } : { ready: true, reason: null, fallback_ready: true };
  const en = base({ id: "s-en", name: "Assist EN", port: 10310, language: "en", engine: "parakeet", model: "parakeet-v2", fallback_model: "turbo", engine_state: es,
    recent: state === "amber"
      ? [rec({ at: ago(60), model: "turbo", latency_ms: 610, fallback_reason: "unavailable", heard: "lights off" })]
      : [
          rec({ at: ago(95), model: "turbo", latency_ms: 6900, fallback_reason: "timeout", heard: "set a timer for ten minutes", audio_sec: 4.2 }),
          rec({ at: ago(180), latency_ms: 470 }),
          rec({ at: ago(840), model: "turbo", latency_ms: 520, fallback_reason: "unavailable", heard: "lights off", audio_sec: 1.6 }),
          rec({ at: ago(1500), latency_ms: 430, heard: "what's the weather tomorrow", audio_sec: 2.6 }),
        ] });
  const ar = base({ id: "s-ar", name: "Assist AR", port: 10312, language: "ar", engine: "whisper", model: "large-v3", fallback_model: null, engine_state: null, info_languages: ["ar"],
    recent: [{ ...rec({ at: ago(840), engine: "whisper", model: "large-v3", model_requested: "large-v3", latency_ms: 640, heard: "شغّل المروحة", language: "ar" }) }] });
  return {
    bind: "127.0.0.1", ports: { from: 10310, to: 10319 }, published: true, peer_visible: true, platform: "linux", warnings: [],
    limits: { max_listeners: 8 }, reserved_ports: [1234, 9000, 9001, 10320, 10400],
    presets: [
      { key: "assist_en", type: "stt", name: "Assist EN", port: 10310, language: "en", engine: "parakeet", model: "parakeet-v2", fallback_model: "turbo", voice: null, available: true, reason: null },
      { key: "assist_ar", type: "stt", name: "Assist AR", port: 10312, language: "ar", engine: "whisper", model: "large-v3", voice: null, available: true, reason: null },
    ],
    listeners: [en, ar],
  };
}

async function stub(ctx, state) {
  await ctx.route(/\/api\/wyoming(\?.*)?$/, (r) => {
    if (r.request().method() !== "GET") return r.abort();
    r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(overview(state)) });
  });
  await ctx.route(/\/api\/(?!wyoming(\?|$)|providers|search|events)[^?]*(\?.*)?$/, async (r) => {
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

async function openPage(b, theme, vp, isNew, view) {
  const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, colorScheme: theme });
  await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch {} }, theme);
  await guard(ctx);
  await stub(ctx, view.state);
  if (isNew) await serveBuilt(ctx);
  const p = await ctx.newPage();
  for (let i = 0; i < 4; i++) {
    try { await p.goto(APP + "/" + view.hash, { waitUntil: "load", timeout: 30000 }); break; }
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
  const c = await p.evaluate(([s, pd]) => {
    const el = document.querySelector(s); if (!el) return null;
    el.scrollIntoView({ block: "start" });
    window.scrollBy(0, -170); // keep the sticky header/tab bar off the clipped element
    const r = el.getBoundingClientRect();
    const x = Math.max(0, r.x - pd);
    return { x, y: Math.max(0, r.y + window.scrollY - pd), width: Math.min(r.width + pd * 2, window.innerWidth - x), height: r.height + pd * 2 };
  }, [sel, pad]);
  return c;
}

async function side(b, theme, vp, isNew, view) {
  const { ctx, p } = await openPage(b, theme, vp, isNew, view);
  await view.prep(p, isNew);
  await scrub(p);
  await wait(p, 300);
  const sw = await p.evaluate(() => document.documentElement.scrollWidth);
  const clip = await clipOf(p, view.sel);
  if (!clip) console.log("!! no element", view.sel, isNew ? "NEW" : "CURRENT", vp, theme);
  const png = clip ? await p.screenshot({ fullPage: true, clip }) : await p.screenshot();
  fs.writeFileSync(path.join(OUT, "raw", `${view.id}-${isNew ? "new" : "current"}-${vp}-${theme}.png`), png);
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
    <div style="flex:1;min-width:0;width:100%"><div style="margin-bottom:10px">CURRENT · deployed bundle, same [sample] data (read-only)</div><img style="width:100%;border-radius:8px;border:1px solid #334155" src="data:image/png;base64,${left}"></div>
    <div style="flex:1;min-width:0;width:100%"><div style="margin-bottom:10px;color:#93c5fd">NEW · web/ bundle (P11 S5), same [sample] data</div><img style="width:100%;border-radius:8px;border:1px solid #334155" src="data:image/png;base64,${right}"></div></div></body>`);
  await wait(p, 300);
  await p.screenshot({ path: path.join(OUT, out), fullPage: true });
  await p.close();
  console.log("wrote", out);
}

const HASH = "#/system?tab=connections";
const VIEWS = [
  {
    id: "ha-form-parakeet",
    title: "Home Assistant → Edit Assist EN (English, Parakeet v2)",
    hash: HASH, state: "ok", sel: "form.ha-form",
    prep: async (p) => {
      const btn = p.getByRole("button", { name: "Edit Assist EN" }).first();
      if (!(await btn.count())) return console.log("!! no Edit Assist EN");
      await btn.click();
      await wait(p, 900);
      const how = p.getByRole("button", { name: "How this works" });
      if (await how.count()) { await how.first().click(); await wait(p, 400); }
    },
  },
  {
    id: "ha-row-fallback",
    title: "Home Assistant → listener row + Last requests (Parakeet v2, two fallbacks)",
    hash: HASH, state: "ok", sel: "#ha-card",
    prep: async (p) => {
      const d = p.getByRole("button", { name: "Details for Assist EN" }).first();
      if (await d.count()) { await d.click(); await wait(p, 600); }
    },
  },
  {
    id: "ha-row-onfallback",
    title: "Home Assistant → Parakeet v2 not downloaded, Turbo answering (amber)",
    hash: HASH, state: "amber", sel: "#ha-card .tw",
    prep: async (p) => { await wait(p, 300); },
  },
];
const NOTE = "P11 S5 (#64i–m approved; owner 1 Nov: Parakeet answers English directly, no language check; Turbo answers only when Parakeet is too slow or unavailable). Both sides get the same stubbed /api/wyoming in the P11 S3 shape — [sample] listeners, address 192.168.1.60, requests and latencies.";

(async () => {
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
