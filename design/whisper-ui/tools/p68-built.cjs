/**
 * #68 S5 — the BUILT screens (68a1, 68a2, 68b1, 68b2, 68b3 A, 68b4 A, 68b5, 68c) against the approved mockup.
 *
 * Fully offline: the page runs on a fake origin (http://app.local) and EVERY request is answered here: the bundle from
 * review-out/p68-built/_dist-current (HEAD) or _dist-new (working tree), the API from [sample] data below. Nothing
 * reaches the live app (:8010); non-GET requests are aborted; /api/providers is an empty list and
 * /api/providers/{id}/models and /test are stubbed, so no provider key is ever used.
 *
 *   CURRENT = HEAD's bundle (Assist AR still on Large-v3, as before the switch). MOCKUP = changes/68-arabic-dialect.js
 *   injected on HEAD's bundle with the same data (the approved options: 68b3 A, 68b4 A). NEW = the built screens with
 *   the #68 backend's data. 2560×1440 and 390×844, deviceScaleFactor 2, light + dark. Also: page scrollWidth at 390 px
 *   for every NEW scene, and the platform-dynamic check (a Mac worker: no "Arabic dialects" text anywhere).
 *
 *   (vite build → review-out/p68-built/_dist-current and _dist-new)  tools/run.sh p68-built.cjs   [ONLY=68a1,68b3]
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");
const ROOT = path.resolve(__dirname, "..");
const OUT = path.join(ROOT, "review-out/p68-built");
const DIST = { current: path.join(OUT, "_dist-current"), new: path.join(OUT, "_dist-new") };
const PROTO = fs.readFileSync(path.join(ROOT, "changes/68-arabic-dialect.js"), "utf8");
const ORIGIN = "http://app.local";
const VP = { desktop: { width: 2560, height: 1440 }, phone: { width: 390, height: 844 } };
const wait = (p, ms) => p.waitForTimeout(ms);
const ONLY = (process.env.ONLY || "").split(",").filter(Boolean);
const want = (id) => !ONLY.length || ONLY.some((o) => id === o || id.startsWith(o));
const clone = (x) => JSON.parse(JSON.stringify(x));

// ---------------------------------------------------------------- [sample] data (placeholders only)
const now = Date.now();
const ago = (s) => new Date(now - s * 1000).toISOString();
const AR_ID = "large-v3-turbo-ar";
const WROWS = [
  { id: "large-v3-turbo", name: "large-v3-turbo", present: true, loaded: false, size_bytes: 1613977880, default: true, downloadable: true, engine: "whisper", disk_mb: 1543, can_remove: true },
  { id: "large-v3", name: "large-v3", present: true, loaded: false, size_bytes: 3083522487, default: false, downloadable: true, engine: "whisper", disk_mb: 2950, can_remove: true },
  { id: "parakeet-tdt-0.6b-v2", name: "parakeet-tdt-0.6b-v2", present: true, loaded: false, size_bytes: 3.17e9, default: false, downloadable: true, engine: "parakeet", languages: ["en"], licence: "cc-by-4.0", provider: "auto", cpu_max_audio_s: 30, disk_mb: 3027, can_remove: true },
];
const arRow = (o = {}) => ({ id: AR_ID, name: "Whisper Turbo · Arabic dialects", present: false, loaded: false, size_bytes: 3235581408, default: false, downloadable: true,
  engine: "whisper", languages: ["ar"], licence: "apache-2.0", promptable: false, converted: true, convertible: false, disk_mb: null, can_remove: true, ...o });
const CUDA = (row, download = null) => ({
  id: "wk_gpu", name: "GPU worker (this machine)", kind: "openai_compatible", url: "http://worker:9000/v1", has_token: false, token_hint: null, model: null,
  is_default: true, enabled: true, builtin: false, status: "ready", device: "cuda", model_line: "cuda · large-v3-turbo · OpenAI-compatible", latency_ms: 9,
  last_seen_at: ago(4), models_capable: true, available: true, reason: null, provider: null, models: [...WROWS, ...(row ? [row] : [])], download,
});
const MAC = { id: "wk_mac", name: "This Mac", kind: "native", url: "http://127.0.0.1:9001", has_token: true, token_hint: null, model: null, is_default: true, enabled: true,
  builtin: true, status: "ready", device: "Apple M5 Max", model_line: "Apple M5 Max · large-v3-turbo · MLX", latency_ms: 12, last_seen_at: ago(3), models_capable: true, available: true,
  models: [{ id: "mlx-community/whisper-large-v3-turbo", name: "whisper-large-v3-turbo", present: true, loaded: false, size_bytes: 1613977880, default: true }], download: null };
const HMODELS = [
  { key: "turbo", model_id: "large-v3-turbo", name: "large-v3-turbo", size_bytes: 1613977880, installed: true, loaded: true, download: null, live_delay_sec: null, disk_mb: 1543, can_remove: true },
  { key: "large-v3", model_id: "large-v3", name: "large-v3", size_bytes: 3083522487, installed: true, loaded: false, download: null, live_delay_sec: null, disk_mb: 2950, can_remove: true },
];
const HEALTH = (download = null, mac = false) => ({ status: "healthy", error: null,
  worker: { online: true, backend: mac ? "mlx" : "cuda", device: mac ? "Apple M5 Max" : "cuda", runtime: mac ? "mlx" : "faster-whisper", model: "large-v3-turbo", loaded_model: "large-v3-turbo",
    model_loaded: true, model_present: true, model_path: "", dtype: "float16", active_mem_bytes: 1.7e9, peak_mem_bytes: 2.1e9, total_mem_bytes: 8.6e9, mem_kind: mac ? "unified" : "vram",
    gpu_name: mac ? null : "[sample] GPU", idle_unload_min: 5, last_used_at: null, uptime_sec: 3600, models: HMODELS, models_dir: mac ? "~/.lmstudio/models/mlx-community/" : "/models", lmstudio: mac, download },
  app: { uptime_sec: 3600, version: "sample" }, queue: { waiting: 0, running: 0 }, limits: { max_upload_mb: 5000 }, decoding: "greedy" });
const HOST = (platform) => ({ helper: { online: true, last_seen: ago(2) }, os: platform === "linux" ? "Linux" : "macOS", chip: "[sample]", memory_bytes: 32e9, platform,
  lmstudio: { found: false, path: null }, models: [], existing_env: null, gpu: { vendor: "nvidia", name: "[sample] GPU", docker_gpu: true }, mode: "full",
  worker: { state: "running", detail: "", worker_id: "wk_gpu" }, action: null });
const SETTINGS = { audio_retention_days: 30, transcript_retention_days: null, document_retention_days: null, model_idle_unload_min: 5, default_language: "auto",
  final_model: "large-v3", live_model: "turbo", parakeet_fallback_model: "large-v3", import_enabled: true };

const REC = (o = {}) => [
  { at: ago(95), peer: "192.168.1.20", audio_sec: 2.4, language: "ar", engine: "whisper", model: "large-v3", worker: "GPU worker (this machine)", fallback_from: null, latency_ms: 880, outcome: "ok", chars: 22, heard: "ولّع نور الصالة [sample]", gpu: null, ...o.first },
  { at: ago(600), peer: "192.168.1.20", audio_sec: 3.1, language: "ar", engine: "whisper", model: "large-v3", worker: "GPU worker (this machine)", fallback_from: null, latency_ms: 940, outcome: "ok", chars: 27, heard: "كم درجة الحرارة برّه؟ [sample]", gpu: null, ...o.rest },
];
const REC_EN = [{ at: ago(420), peer: "192.168.1.20", audio_sec: 1.8, language: "en", engine: "whisper", model: "large-v3", worker: "GPU worker (this machine)", fallback_from: null, latency_ms: 610, outcome: "ok", chars: 28, heard: "Turn off the kitchen lights [sample]", gpu: null }];
const L = (o) => ({ type: "stt", enabled: true, engine: "whisper", model: "large-v3", worker_id: null, fallback_model: null, voice: null, allow: ["192.168.1.20"], allow_any: false,
  keep_in_history: false, vocabulary: true, state: "listening", reason: null, recent: [], engine_state: null, denied: 0, last_denied: null, created_at: ago(86400 * 9), updated_at: ago(86400 * 2), ...o });
const LISTENERS = (ar = {}) => [
  L({ id: "l-sen", type: "tts", name: "Speak EN", port: 10200, language: "en", engine: "paradee", model: null, voice: "af_heart", vocabulary: false, engine_state: { ready: true, reason: null } }),
  L({ id: "l-sar", type: "tts", name: "Speak AR", port: 10201, language: "ar", engine: "supertonic", model: null, voice: "ar_female", vocabulary: false, engine_state: { ready: true, reason: null } }),
  L({ id: "l-en", name: "Assist EN", port: 10300, language: "en", recent: REC_EN }),
  L({ id: "l-ar", name: "Assist AR", port: 10302, language: "ar", recent: REC(), ...ar }),
];
const PRESETS = [
  { key: "assist_en", type: "stt", name: "Assist EN", port: 10310, language: "en", engine: "parakeet", model: "parakeet-v2", fallback_model: "turbo", voice: null, available: true },
  { key: "assist_ar", type: "stt", name: "Assist AR", port: 10312, language: "ar", engine: "whisper", model: "turbo-ar", voice: null, available: true },
];
const WYOMING = (ar, ar_switch = null) => ({ bind: "0.0.0.0", ports: { from: 10200, to: 10319 }, published: true, peer_visible: true, platform: "linux", warnings: [],
  limits: { max_listeners: 8 }, reserved_ports: [1234, 9000, 9001, 10320, 10400], presets: PRESETS, listeners: LISTENERS(ar), ar_switch,
  engines: { tts: { paradee: { available: true, model_present: true, companion_up: true, loaded: true }, supertonic: { available: true, model_present: true, companion_up: true, supported: true, loaded: false } } } });
const NETWORK = { state: "lan", bind: "0.0.0.0", bind_all: true, ports: { from: 10200, to: 10319 }, published: true, platform: "linux", peer_visible: true, helper: { online: true },
  addresses: [{ address: "192.168.1.50", iface: "wlan0", kind: "wifi", usable: true, reason: null, recommended: true }],
  default_ports: { from: 10310, to: 10319 }, reserved_ports: [], warnings: [], jobs_running: 0, action: null, pending: null, last_applied: null, fallback: null };
const VOICES = { models: [], sample: { en: "[sample]", ar: "[sample]" } };
const SW = { at: "2026-11-07T10:00:00Z", listener_ids: ["l-ar"], worker_id: "wk_gpu", seen: false };
const DLR = (o) => ({ status: "running", bytes: 0, total: 3235581408, error: null, model_id: AR_ID, phase: "downloading", code: null, elapsed_s: null, ...o });

/** NEW-side worlds, one per scene/state. CURRENT and MOCKUP use `before`: HEAD's data (Assist AR on Large-v3). */
const before = { workers: [CUDA(arRow())], wyoming: WYOMING({}, null), health: HEALTH() };
const W = {
  absent: { workers: [CUDA(arRow())], health: HEALTH() },
  dl: { workers: [CUDA(arRow(), DLR({ bytes: 1.33e9 }))], health: HEALTH(DLR({ bytes: 1.33e9 })) },
  conv: { workers: [CUDA(arRow(), DLR({ phase: "converting", bytes: 3235581408, elapsed_s: 24 }))], health: HEALTH(DLR({ phase: "converting", bytes: 3235581408, elapsed_s: 24 })) },
  ready: { workers: [CUDA(arRow({ present: true, size_bytes: 1617884929, disk_mb: 1543 }))], health: HEALTH() },
  loaded: { workers: [CUDA(arRow({ present: true, loaded: true, size_bytes: 1617884929, disk_mb: 1543 }))], health: HEALTH() },
  fail: { workers: [CUDA(arRow(), DLR({ status: "failed", code: "download_failed", error: "connection reset by huggingface.co after 1.3 GB [sample]" }))], health: HEALTH() },
  convfail: { workers: [CUDA(arRow({ convertible: true }), DLR({ status: "failed", phase: "converting", code: "conversion_failed", error: "conversion failed: out of memory at 11.8 GB [sample]" }))], health: HEALTH() },
  sha: { workers: [CUDA(arRow(), DLR({ status: "failed", phase: "verifying", code: "checksum_mismatch", error: "sha256 mismatch, bad files removed: model.safetensors" }))], health: HEALTH() },
};
const ready = { ready: true, reason: null, fallback_ready: true };
const miss = { ready: false, reason: "not_downloaded", fallback_ready: true };
const arL = (o) => ({ model: "turbo-ar", engine_state: ready, recent: REC({ first: { model: "turbo-ar", model_requested: "turbo-ar" }, rest: { model: "turbo-ar", model_requested: "turbo-ar" } }), ...o });
const WY = {
  form: WYOMING(arL(), { ...SW, seen: true }),
  formMiss: WYOMING(arL({ engine_state: miss }), { ...SW, seen: true }),
  note: WYOMING(arL(), SW),
  miss: WYOMING(arL({ engine_state: miss, recent: REC({ first: { model: "large-v3", model_requested: "turbo-ar", fallback_reason: "not_downloaded" }, rest: { model: "large-v3", model_requested: "turbo-ar", fallback_reason: "not_downloaded" } }) }), SW),
  hint: WYOMING(arL({ recent: REC({ first: { model: "turbo-ar", model_requested: "turbo-ar", language_hint: "en", language_mismatch: true }, rest: { model: "turbo-ar", model_requested: "turbo-ar", language_hint: "ar", language_mismatch: false } }) }), { ...SW, seen: true }),
};

const M = "#/system?tab=workers", C = "#/system?tab=connections";
const SCENES = [
  { id: "68a1", slug: "models-row", hash: M, crop: "models", mock: "a-absent", nw: { ...W.absent, wyoming: WY.form }, t: "System → Models · the Turbo · Arabic dialects row (not downloaded)" },
  { id: "68b1", slug: "form-assist-ar", hash: C, pre: "edit:Assist AR", crop: "form", mock: "b-form", nw: { ...W.ready, wyoming: WY.form }, t: "Edit listener · Assist AR · the fourth engine card, Dictionary off" },
  { id: "68b2", slug: "form-assist-en", hash: C, pre: "edit:Assist EN", crop: "form", mock: "b-form-en", nw: { ...W.ready, wyoming: WY.form }, t: "Edit listener · an English listener: the card disabled, “Arabic only”" },
  { id: "68b3", slug: "switched-note", hash: C, crop: "table", mock: "b-note-A", nw: { ...W.ready, wyoming: WY.note }, t: "Listeners · Assist AR switched automatically · the one-time note (A)" },
  { id: "68b4", slug: "not-downloaded", hash: C, crop: "table", mock: "b-miss-A", nw: { ...W.absent, wyoming: WY.miss }, t: "Listeners · not downloaded yet: Large-v3 answers (A)" },
  { id: "68b5", slug: "form-not-downloaded", hash: C, pre: "edit:Assist AR", crop: "form", mock: "b-form-dl", nw: { ...W.absent, wyoming: WY.formMiss }, t: "Edit listener · picked but not downloaded: amber text + Download in Models" },
  { id: "68c", slug: "recent-hint", hash: C, pre: "details:Assist AR", crop: "table", mock: "c-hint", nw: { ...W.ready, wyoming: WY.hint }, t: "Details → Last requests · Home Assistant's language hint differed" },
];
const STATES = [["dl", "Downloading [sample]"], ["conv", "Converting [sample]"], ["ready", "Ready · not loaded"], ["loaded", "Ready · in VRAM"], ["fail", "Download failed [sample error]"], ["convfail", "Conversion failed [sample error]"], ["sha", "Checksum mismatch [sample]"]];

const MIME = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml", ".png": "image/png", ".woff2": "font/woff2", ".woff": "font/woff", ".json": "application/json", ".ico": "image/x-icon", ".webmanifest": "application/manifest+json" };
const unmatched = new Set();

async function routes(ctx, dist, world) {
  let wyGets = 0;
  await ctx.route("**/*", (r) => {
    const u = new URL(r.request().url());
    const m = r.request().method();
    const j = (body, status = 200) => r.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
    if (u.origin !== ORIGIN) return r.abort(); // nothing leaves the page
    if (m !== "GET" && m !== "HEAD") return r.abort(); // read-only
    const p = u.pathname;
    if (!p.startsWith("/api") && !p.startsWith("/v1")) {
      let f = path.join(dist, decodeURIComponent(p));
      if (!f.startsWith(dist) || !fs.existsSync(f) || fs.statSync(f).isDirectory()) f = path.join(dist, "index.html");
      return r.fulfill({ status: 200, contentType: MIME[path.extname(f)] || "application/octet-stream", body: fs.readFileSync(f) });
    }
    if (p === "/api/events") return r.abort();
    if (/^\/api\/providers\/[^/]+\/(models|test)$/.test(p)) return j({ models: [], ok: false, error: "stubbed for review" });
    if (p === "/api/providers") return j([]);
    if (p === "/api/health") return j(world.health);
    if (p === "/api/host") return j(world.host);
    if (p === "/api/settings") return j(SETTINGS);
    if (p === "/api/workers") return j({ workers: world.workers, routing: { fallback: "wait" } });
    // the first two reads are answered (mount + the Models row's uses), later polls are held: nothing re-renders under the prototype
    if (p === "/api/wyoming") return wyGets++ < 2 ? j(world.wyoming) : undefined;
    if (p === "/api/wyoming/network") return j(NETWORK);
    if (p === "/api/tts/models") return j(VOICES);
    if (p === "/api/jobs") return j({ items: [], next_cursor: null });
    if (p === "/api/stats") return j({ today: { audio_sec: 0, jobs: 0, failed: 0 }, throughput: { median_speed_x: null, window_jobs: 0 }, speed_series: [] });
    unmatched.add(p);
    return j({ detail: "not in the sample" }, 404);
  });
}

async function open(b, theme, vp, which, sc, world) {
  const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, colorScheme: theme });
  await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch {} }, theme);
  await routes(ctx, which === "new" ? DIST.new : DIST.current, { host: HOST("linux"), ...world });
  const p = await ctx.newPage();
  await p.goto(`${ORIGIN}/${sc.hash}`, { waitUntil: "load" });
  await p.waitForSelector(sc.hash === M ? ".models .mlist .mrow" : "#ha-card tr.ha-main", { timeout: 30000 });
  await wait(p, 1200);
  if (sc.pre?.startsWith("edit:")) { await p.click(`button[aria-label="Edit ${sc.pre.slice(5)}"]`); await wait(p, 700); }
  if (sc.pre?.startsWith("details:")) { await p.click(`button[aria-label="Details for ${sc.pre.slice(8)}"]`); await wait(p, 600); }
  if (which === "mockup") {
    await p.evaluate((s) => { window.__S52 = { state: s }; window.__S52_APPLIED = false; }, sc.mock);
    await p.addScriptTag({ content: PROTO });
    await p.waitForFunction(() => window.__S52_APPLIED === true, null, { timeout: 10000 });
    await wait(p, 300);
  }
  return { ctx, p };
}

async function shot(p, kind) {
  const c = await p.evaluate((kind) => {
    document.querySelectorAll("body *").forEach((h) => { const ps = getComputedStyle(h).position; if (ps === "sticky" || ps === "fixed") h.style.position = "static"; });
    let top, bot;
    if (kind === "models") { top = document.querySelector(".models"); bot = document.querySelector(".models > p.cl-mnote") || [...document.querySelectorAll(".models > p.mnote")].pop(); }
    else if (kind === "row") { top = document.querySelector(".mrow.p68-row"); bot = top; }
    else if (kind === "form") { top = document.querySelector(".ha-form"); bot = top && top.querySelector(".ha-checks"); }
    else { top = document.querySelector("#ha-card .tw"); bot = top; }
    if (!top) return null;
    top.scrollIntoView({ block: "start" });
    const r = top.getBoundingClientRect(), q = (bot || top).getBoundingClientRect(), pd = 8;
    return { x: Math.max(0, r.x - pd), y: Math.max(0, r.y + scrollY - pd), width: Math.min(r.width + pd * 2, document.documentElement.clientWidth - Math.max(0, r.x - pd)), height: q.bottom - r.y + pd * 2 };
  }, kind);
  if (!c) { console.log("!! no crop", kind); return (await p.screenshot()).toString("base64"); }
  return (await p.screenshot({ clip: c, fullPage: true })).toString("base64");
}

async function sheet(b, out, panels, { title, note, vp, theme }) {
  const desk = vp === "desktop";
  const cols = desk ? 1 : panels.length;
  const p = await b.newPage({ viewport: { width: desk ? 2560 : (cols === 3 ? 1200 : 800), height: 800 }, deviceScaleFactor: 2 });
  const bg = theme === "dark" ? "#05080d" : "#0f172a";
  const cell = (x) => `<div style="flex:1;min-width:0;width:100%"><div style="margin-bottom:8px;color:${x.c || "#fff"}">${x.label}</div>${x.imgs.map((i) => `${i.cap ? `<div style="font:600 ${desk ? 18 : 12}px system-ui;color:#94a3b8;margin:10px 0 4px;text-transform:uppercase;letter-spacing:.04em">${i.cap}</div>` : ""}<img style="width:100%;border-radius:8px;border:1px solid #334155;display:block" src="data:image/png;base64,${i.b}">`).join("")}</div>`;
  await p.setContent(`<body style="margin:0;background:${bg};font:600 ${desk ? 26 : 15}px system-ui;color:#fff;padding:${desk ? 28 : 14}px">
    <div style="font-size:${desk ? 32 : 17}px;margin-bottom:6px">${title}</div>
    <div style="font:400 ${desk ? 20 : 11.5}px/1.4 system-ui;color:#cbd5e1;margin-bottom:${desk ? 18 : 10}px">${note}</div>
    <div style="display:flex;gap:${desk ? 30 : 12}px;align-items:flex-start;${desk ? "flex-direction:column" : ""}">${panels.map(cell).join("")}</div></body>`);
  await wait(p, 300);
  await p.screenshot({ path: path.join(OUT, out), fullPage: true });
  await p.close();
  console.log("wrote", out);
}

const NOTE = "Offline: fake origin, every request answered from [sample] data (listener addresses, Last requests, download figures and errors are [sample]); "
  + "non-GET aborted, provider routes stubbed; never the live app. CURRENT = HEAD bundle · MOCKUP = changes/68-arabic-dialect.js on HEAD · NEW = the built working tree.";

/** NEW-side measurements: no horizontal page scroll at 390 px. */
async function overflow(p) {
  return p.evaluate(() => ({ scrollWidth: document.documentElement.scrollWidth, innerWidth: innerWidth }));
}

/** Platform-dynamic: the NEW bundle against a native Mac worker shows nothing about the dialect model. */
async function macCheck(b) {
  const res = [];
  for (const hash of [M, C]) {
    const ctx = await b.newContext({ viewport: VP.desktop, deviceScaleFactor: 1 });
    await routes(ctx, DIST.new, { host: HOST("darwin"), workers: [MAC], health: HEALTH(null, true), wyoming: { ...WYOMING({}, null), platform: "darwin", presets: [PRESETS[0], { ...PRESETS[1], model: "large-v3" }] } });
    const p = await ctx.newPage();
    await p.goto(`${ORIGIN}/${hash}`, { waitUntil: "load" });
    await p.waitForSelector(hash === M ? ".models .mlist .mrow" : "#ha-card tr.ha-main", { timeout: 30000 });
    await wait(p, 1000);
    if (hash === C) {
      await p.click('button[aria-label="Edit Assist AR"]');
      await wait(p, 500);
    }
    const n = await p.evaluate(() => (document.body.innerText.match(/Arabic dialects|turbo-ar/g) || []).length);
    res.push({ mac: true, page: hash, arabicDialectMentions: n });
    await ctx.close();
  }
  return res;
}

(async () => {
  for (const d of Object.values(DIST)) if (!fs.existsSync(path.join(d, "index.html"))) throw new Error(`no bundle at ${d}`);
  fs.mkdirSync(path.join(OUT, "raw"), { recursive: true });
  const b = await chromium.launch();
  const log = [];
  for (const theme of ["light", "dark"]) {
    for (const vp of ["desktop", "phone"]) {
      const tag = `${vp === "desktop" ? "2560×1440" : "390×844"} · 2× · ${theme}`;
      for (const sc of SCENES.filter((s) => want(s.id))) {
        const img = {};
        for (const which of ["current", "mockup", "new"]) {
          const world = which === "new" ? sc.nw : { ...before };
          const { ctx, p } = await open(b, theme, vp, which, sc, world);
          img[which] = await shot(p, sc.crop);
          if (which === "new" && vp === "phone") log.push({ scene: sc.id, theme, ...(await overflow(p)) });
          await ctx.close();
        }
        for (const [k, v] of Object.entries(img)) fs.writeFileSync(path.join(OUT, "raw", `${sc.id}-${k}-${vp}-${theme}.png`), Buffer.from(v, "base64"));
        await sheet(b, `${sc.id}-${sc.slug}-${vp}-${theme}.png`, [
          { label: "CURRENT · HEAD", imgs: [{ b: img.current }] },
          { label: "MOCKUP · approved", c: "#fcd34d", imgs: [{ b: img.mockup }] },
          { label: "NEW · built", c: "#93c5fd", imgs: [{ b: img.new }] },
        ], { title: `${sc.id} · ${sc.t} · ${tag}`, note: NOTE, vp, theme });
      }
      if (want("68a2")) {
        // 68a2: the mockup's stacked states vs the built row in each state (one page per state, same data otherwise)
        const sc = { id: "68a2", hash: M, crop: "models", mock: "a-states" };
        const { ctx, p } = await open(b, theme, vp, "mockup", sc, { ...before });
        const mock = await shot(p, "models");
        await ctx.close();
        const rows = [];
        for (const [k, cap] of STATES) {
          const x = await open(b, theme, vp, "new", sc, { ...W[k], wyoming: WY.form });
          rows.push({ cap, b: await shot(x.p, "row") });
          if (vp === "phone") log.push({ scene: `68a2-${k}`, theme, ...(await overflow(x.p)) });
          await x.ctx.close();
        }
        rows.forEach((r, i) => fs.writeFileSync(path.join(OUT, "raw", `68a2-new-${STATES[i][0]}-${vp}-${theme}.png`), Buffer.from(r.b, "base64")));
        await sheet(b, `68a2-models-states-${vp}-${theme}.png`, [
          { label: "MOCKUP · approved (stacked states)", c: "#fcd34d", imgs: [{ b: mock }] },
          { label: "NEW · built, one page per state", c: "#93c5fd", imgs: rows },
        ], { title: `68a2 · System → Models · the row's states · ${tag}`, note: NOTE, vp, theme });
      }
    }
  }
  log.push(...(await macCheck(b)));
  fs.writeFileSync(path.join(OUT, "raw/checks.json"), JSON.stringify(log, null, 1));
  for (const r of log) console.log(JSON.stringify(r));
  if (unmatched.size) console.log("404 (not in the sample):", [...unmatched].join(" "));
  await b.close();
})().catch((e) => { console.error(e); process.exit(1); });
