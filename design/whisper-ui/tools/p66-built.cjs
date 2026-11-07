/**
 * #66 S5 — the BUILT LM Studio proxy card (66b → 66c → 66a → 66f) against the approved mockup.
 *
 * Fully offline: the page runs on a fake origin (http://app.local) and EVERY request is fulfilled here — the bundle
 * from review-out/p66-built/_dist-current (HEAD) or _dist-new (working tree), the API from [sample] data below. Nothing
 * reaches the live app (:8010) or the live proxy (:10320); non-GET requests are aborted; /api/providers is an empty
 * list and /api/providers/{id}/models and /test are stubbed, so no provider key is ever used.
 *
 *   CURRENT = HEAD's bundle. MOCKUP = changes/66-proxy-serves-lmstudio.js (steps abcf, choices A + A) injected on
 *   HEAD's bundle with the same data. NEW = the built card. 2560×1440 and 390×844, deviceScaleFactor 2, light + dark.
 *   Also: real Enter / Space on the "Show every route" summary in Chromium, and scrollWidth at 390 px.
 *
 *   (vite build → review-out/p66-built/_dist-current and _dist-new)  tools/run.sh p66-built.cjs
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");
const ROOT = path.resolve(__dirname, "..");
const OUT = path.join(ROOT, "review-out/p66-built");
const DIST = { current: path.join(OUT, "_dist-current"), new: path.join(OUT, "_dist-new") };
const PROTO = fs.readFileSync(path.join(ROOT, "changes/66-proxy-serves-lmstudio.js"), "utf8");
const ORIGIN = "http://app.local";
const VP = { desktop: { width: 2560, height: 1440 }, phone: { width: 390, height: 844 } };
const wait = (p, ms) => p.waitForTimeout(ms);
const SEL = "#ha-proxy";

// ---------------------------------------------------------------- [sample] data (placeholders only)
const T = (group, key, what, method, p, status) => ({ group, key, what, method, path: p, status });
const C = "Chat and text";
const TABLE = [ // GET /api/lm-proxy routes.table as app/src/whisper_app/lm_proxy.py route_table() answers it (66d = A, 66e = A)
  T(C, "chat", "Conversations", "POST", "/v1/chat/completions", "forwarded"),
  T(C, "completions", "Completions", "POST", "/v1/completions", "forwarded"),
  T(C, "responses", "Responses", "POST", "/v1/responses", "forwarded"),
  T(C, "messages", "Messages (Anthropic)", "POST", "/v1/messages", "forwarded"),
  T(C, "native_chat", "LM Studio chat", "POST", "/api/v1/chat", "forwarded"),
  T(C, "v0_chat", "Chat, older API (v0)", "POST", "/api/v0/chat/completions", "forwarded"),
  T(C, "v0_completions", "Completions, older API (v0)", "POST", "/api/v0/completions", "forwarded"),
  T(C, "embeddings", "Embeddings", "POST", "/v1/embeddings", "forwarded"),
  T(C, "v0_embeddings", "Embeddings, older API (v0)", "POST", "/api/v0/embeddings", "forwarded"),
  T("Stored responses", "response_get", "Read a stored response", "GET", "/v1/responses/{id}", "forwarded"),
  T("Stored responses", "response_cancel", "Stop a running response", "POST", "/v1/responses/{id}/cancel", "forwarded"),
  T("Stored responses", "response_delete", "Delete a stored response", "DELETE", "/v1/responses/{id}", "never"),
  T("Looking things up", "models", "Model list", "GET", "/v1/models · /v1/models/{id}", "forwarded"),
  T("Looking things up", "native_read", "Anything LM Studio lets you look at", "GET", "/api/v0/… · /api/v1/…", "forwarded"),
  T("Managing models", "load", "Load a model", "POST", "/api/v1/models/load", "switch"),
  T("Managing models", "unload", "Unload a model", "POST", "/api/v1/models/unload", "switch"),
  T("Managing models", "download", "Download a model", "POST", "/api/v1/models/download", "switch"),
  T("Never", null, "Any delete", "DELETE", "every route", "never"),
  T("Never", null, "LM Studio settings and any other change", "OTHER", "any write not listed above", "never"),
];
const at = (m, s) => new Date(Date.UTC(2026, 10, 2, 9, m, s)).toISOString();
const R = (route, method, model, outcome, fb, d, extra = {}) => ({ at: at(12, 0), peer: "192.168.1.60", route, method, model, model_from: "request", stream: true, status: 200, outcome, first_byte_ms: fb, duration_ms: d, bytes_in: 900, bytes_out: 4200, mcp_removed: 0, ...extra });
// the ring records a refused download as route `blocked`, outcome `load_disabled` (docs/API-CONTRACT.md, #66)
const RECENT = [
  R("native_chat", "POST", "qwen3-4b", "ok", 410, 2310, { at: at(14, 3), peer: "192.168.1.62" }),
  R("embeddings", "POST", "nomic-embed-text-v1.5", "ok", 95, 120, { at: at(13, 41), peer: "192.168.1.62", stream: false }),
  R("chat", "POST", "qwen3-4b", "ok", 380, 1940, { at: at(12, 9) }),
  R("blocked", "POST", null, "load_disabled", null, 3, { at: at(11, 50), peer: "192.168.1.62", stream: false, status: 404 }),
  R("native_read", "GET", null, "ok", 22, 24, { at: at(11, 49), peer: "192.168.1.62", stream: false }),
];
// what the mockup's step f maps onto the rows (it drew the refused download as "download")
const RECENT_KEYS_MOCKUP = ["native_chat", "embeddings", "chat", "download", "native_read"];
const LIMITS = { max_concurrent: 4, max_body_mb: 8, first_byte_sec: 120, idle_sec: 60, max_sec: 600, write_stall_sec: 30, body_sec: 30 };
const PROXY = {
  enabled: true, state: "listening", reason: null, port: 10320, bind: "0.0.0.0", published: true, url_hint: "http://192.168.1.50:10320/v1",
  upstream: { base_url: "192.168.1.50:1234", token_set: true, token_applies: true }, allow_mcp: false, allow_load: false,
  model_mode: "passthrough", model: null, allow: ["192.168.1.60", "192.168.1.62"], allow_any: false,
  key: { set: true, hint: "3f9a", created_at: "2026-10-30T14:02:00" },
  routes: { always: ["POST /v1/chat/completions"], switch_load: ["POST /api/v1/models/load"], blocked: ["DELETE *"], table: TABLE },
  limits: LIMITS, counters: { requests: 41, denied: 0, unauthorized: 0, blocked: 1, busy: 0, mcp_removed: 0, upstream_errors: 0 },
  warnings: [], recent: RECENT,
};
const PRESETS = [
  { key: "assist_en", type: "stt", name: "Assist EN", port: 10310, language: "en", engine: "whisper", model: "turbo", voice: null, available: true },
  { key: "speak_en", type: "tts", name: "Speak EN", port: 10314, language: "en", engine: "paradee", model: "paradee-8m-v1.2", voice: "af_heart", available: true },
];
const LISTENER = { id: "l1", type: "stt", name: "Assist EN", enabled: true, port: 10310, language: "en", engine: "whisper", model: "turbo",
  worker_id: null, fallback_model: null, voice: null, allow: ["192.168.1.60", "192.168.1.62"], allow_any: false, keep_in_history: false,
  vocabulary: true, state: "listening", reason: null, recent: [], engine_state: null, denied: 0, last_denied: null };
const WYOMING = { bind: "0.0.0.0", ports: { from: 10310, to: 10319 }, published: true, peer_visible: true, platform: "linux", warnings: [],
  limits: { max_listeners: 8 }, reserved_ports: [1234, 9000, 9001, 10320, 10400], presets: PRESETS, listeners: [LISTENER],
  engines: { tts: { paradee: { available: true, model_present: true, companion_up: true, loaded: true }, supertonic: { available: true, model_present: true, companion_up: true, supported: true, loaded: false } } } };
const NETWORK = { state: "lan", bind: "0.0.0.0", ports: { from: 10310, to: 10319 }, published: true, platform: "linux", peer_visible: true,
  helper: { online: true },
  addresses: [{ address: "192.168.1.50", iface: "wlan0", kind: "wifi", usable: true, reason: null, recommended: true }],
  default_ports: { from: 10310, to: 10319 }, reserved_ports: [], warnings: [], jobs_running: 0, action: null, pending: null, last_applied: null, fallback: null };
const HEALTH = { status: "healthy", error: null,
  worker: { online: true, backend: "cuda", device: "cuda", runtime: "faster-whisper", model: "large-v3", loaded_model: "large-v3", model_loaded: true,
    model_path: "", dtype: "float16", active_mem_bytes: 0, peak_mem_bytes: 0, total_mem_bytes: 0, idle_unload_min: 5 },
  app: { uptime_sec: 3600 }, queue: { waiting: 0 }, limits: { max_upload_mb: 5000 } };
const MIME = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml", ".png": "image/png", ".woff2": "font/woff2", ".woff": "font/woff", ".json": "application/json", ".ico": "image/x-icon", ".webmanifest": "application/manifest+json" };

const unmatched = new Set();
async function routes(ctx, dist) {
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
    if (p === "/api/health") return j(HEALTH);
    if (p === "/api/settings") return j({ final_model: "large-v3", import_enabled: true, audio_retention_days: 30 });
    if (p === "/api/lm-proxy") return j(PROXY);
    if (p === "/api/wyoming") return j(WYOMING);
    if (p === "/api/wyoming/network") return j(NETWORK);
    if (p === "/api/voice-models") return j([]);
    if (p === "/api/jobs") return j({ items: [], next_cursor: null });
    unmatched.add(p);
    return j({ detail: "not in the sample" }, 404);
  });
}

async function open(b, theme, vp, which) {
  const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, colorScheme: theme });
  await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch {} }, theme);
  await routes(ctx, which === "new" ? DIST.new : DIST.current);
  const p = await ctx.newPage();
  await p.goto(`${ORIGIN}/#/system?tab=connections`, { waitUntil: "load" });
  await p.waitForSelector(`${SEL} .kv`, { timeout: 30000 });
  await wait(p, 900);
  await p.evaluate(() => { for (const el of document.querySelectorAll("body *")) { const ps = getComputedStyle(el).position; if (ps === "sticky" || ps === "fixed") el.style.position = "static"; } });
  if (which === "mockup") {
    await p.addScriptTag({ content: PROTO });
    await p.evaluate((x) => window.P66.apply(x), { steps: "abcf", stored: "A", read: "A", open: false, recent: RECENT_KEYS_MOCKUP });
    // the mockup's review-only violet "new" marker is not built: hide it so the comparison is like for like
    await p.addStyleTag({ content: "#ha-proxy .p66-rt .new{display:none!important}" });
    await wait(p, 300);
  }
  return { ctx, p };
}

async function setOpen(p, which, on) {
  const s = which === "mockup" ? `${SEL} .p66-det` : `${SEL} .lmp-det`;
  await p.evaluate(([sel, v]) => { const d = document.querySelector(sel); if (d) d.open = v; }, [s, on]);
  await wait(p, 250);
}

async function shot(p) {
  const need = await p.evaluate((s) => { const r = document.querySelector(s).getBoundingClientRect(); return Math.ceil(r.top + window.scrollY + r.height + 48); }, SEL);
  const vs = p.viewportSize();
  if (need > vs.height) { await p.setViewportSize({ width: vs.width, height: need }); await wait(p, 250); }
  const c = await p.evaluate((s) => {
    const el = document.querySelector(s);
    el.scrollIntoView({ block: "start" });
    const r = el.getBoundingClientRect();
    const pd = 16;
    return { x: Math.max(0, r.x - pd), y: Math.max(0, r.y + window.scrollY - pd), width: Math.min(r.width + pd * 2, document.documentElement.clientWidth - Math.max(0, r.x - pd)), height: r.height + pd * 2 };
  }, SEL);
  return (await p.screenshot({ clip: c, fullPage: true })).toString("base64");
}

/** Real keys in Chromium: Tab reaches the summary; Enter opens, Space closes; then page and table overflow. */
async function checks(p, vp, theme) {
  const sum = p.locator(`${SEL} .lmp-det > summary`);
  await p.locator(`${SEL} .lmp-pkv`).getByRole("button", { name: "Edit" }).focus();
  let hops = 0;
  while (!(await sum.evaluate((e) => e === document.activeElement)) && hops++ < 25) await p.keyboard.press("Tab");
  const reached = await sum.evaluate((e) => e === document.activeElement);
  const isOpen = () => p.evaluate((s) => document.querySelector(s).open, `${SEL} .lmp-det`);
  const before = await isOpen();
  await p.keyboard.press("Enter"); await wait(p, 150);
  const afterEnter = await isOpen();
  const focusRing = await sum.evaluate((e) => { const cs = getComputedStyle(e); return `${cs.outlineStyle} ${cs.outlineWidth}`; });
  const m = await p.evaluate((s) => {
    const d = document.documentElement, tw = document.querySelector(`${s} .lmp-tw`), sm = document.querySelector(`${s} .lmp-det > summary`).getBoundingClientRect();
    return { scrollWidth: d.scrollWidth, innerWidth: window.innerWidth, tableOverflow: tw.scrollWidth > tw.clientWidth + 1, summary: [Math.round(sm.width), Math.round(sm.height)] };
  }, SEL);
  await p.keyboard.press(" "); await wait(p, 150);
  const afterSpace = await isOpen();
  const closedSW = await p.evaluate(() => document.documentElement.scrollWidth);
  return { vp, theme, tabReachesSummary: reached, openBefore: before, openAfterEnter: afterEnter, openAfterSpace: afterSpace, focusRing, ...m, closedScrollWidth: closedSW };
}

async function sheet(b, out, left, right, { title, note, ll, rl, vp, theme }) {
  const desk = vp === "desktop";
  const p = await b.newPage({ viewport: { width: desk ? 2560 : 880, height: 800 }, deviceScaleFactor: 2 });
  const bg = theme === "dark" ? "#05080d" : "#0f172a";
  await p.setContent(`<body style="margin:0;background:${bg};font:600 ${desk ? 26 : 17}px system-ui;color:#fff;padding:${desk ? 28 : 16}px">
    <div style="font-size:${desk ? 32 : 19}px;margin-bottom:6px">${title}</div>
    <div style="font:400 ${desk ? 20 : 13}px/1.4 system-ui;color:#cbd5e1;margin-bottom:${desk ? 18 : 12}px">${note}</div>
    <div style="display:flex;gap:${desk ? 30 : 14}px;align-items:flex-start;${desk ? "flex-direction:column" : ""}">
    <div style="flex:1;min-width:0;width:100%"><div style="margin-bottom:8px">${ll}</div><img style="width:100%;border-radius:8px;border:1px solid #334155" src="data:image/png;base64,${left}"></div>
    <div style="flex:1;min-width:0;width:100%"><div style="margin-bottom:8px;color:#93c5fd">${rl}</div><img style="width:100%;border-radius:8px;border:1px solid #334155" src="data:image/png;base64,${right}"></div></div></body>`);
  await wait(p, 300);
  await p.screenshot({ path: path.join(OUT, out), fullPage: true });
  await p.close();
  console.log("wrote", out);
}

const NOTE = "System → Connections → LM Studio proxy card. Offline: fake origin, every request answered from [sample] data "
  + "(LM Studio 192.168.1.50, callers 192.168.1.6x), non-GET aborted, provider routes stubbed; never the live app. "
  + "Recent requests are [sample] rows as the #66 backend records them (a refused download is route “blocked”, outcome “load_disabled”).";

(async () => {
  for (const d of Object.values(DIST)) if (!fs.existsSync(path.join(d, "index.html"))) throw new Error(`no bundle at ${d}`);
  fs.mkdirSync(path.join(OUT, "raw"), { recursive: true });
  const b = await chromium.launch();
  const log = [];
  for (const theme of ["light", "dark"]) {
    for (const vp of (process.env.ONLY ? process.env.ONLY.split(",") : ["desktop", "phone"])) {
      const tag = `${vp === "desktop" ? "2560×1440" : "390×844"} · 2× · ${theme}`;
      const img = {};
      for (const which of ["current", "mockup", "new"]) {
        const { ctx, p } = await open(b, theme, vp, which);
        img[which] = await shot(p);
        if (which !== "current") {
          await setOpen(p, which, true);
          img[`${which}-open`] = await shot(p);
          await setOpen(p, which, false);
        }
        if (which === "new") log.push(await checks(p, vp, theme));
        await ctx.close();
      }
      for (const [k, v] of Object.entries(img)) fs.writeFileSync(path.join(OUT, "raw", `${k}-${vp}-${theme}.png`), Buffer.from(v, "base64"));
      await sheet(b, `current-vs-new-${vp}-${theme}.png`, img.current, img.new, { title: `#66 S5 · CURRENT (HEAD) vs NEW (built) · ${tag}`, note: NOTE, ll: "CURRENT · HEAD", rl: "NEW · built 66b + 66c + 66a + 66f (disclosure closed)", vp, theme });
      await sheet(b, `current-vs-new-open-${vp}-${theme}.png`, img.current, img["new-open"], { title: `#66 S5 · CURRENT (HEAD) vs NEW, “Show every route” open · ${tag}`, note: NOTE, ll: "CURRENT · HEAD", rl: "NEW · built, disclosure open", vp, theme });
      await sheet(b, `mockup-vs-new-${vp}-${theme}.png`, img.mockup, img.new, { title: `#66 S5 · approved MOCKUP vs NEW (built) · ${tag}`, note: NOTE + " MOCKUP = changes/66-proxy-serves-lmstudio.js (abcf, A + A) on HEAD with the same data; its review-only violet “new” marker is hidden (not built).", ll: "MOCKUP · approved prototype", rl: "NEW · built", vp, theme });
      await sheet(b, `mockup-vs-new-open-${vp}-${theme}.png`, img["mockup-open"], img["new-open"], { title: `#66 S5 · approved MOCKUP vs NEW, disclosure open · ${tag}`, note: NOTE + " MOCKUP's review-only “new” marker hidden.", ll: "MOCKUP · approved prototype, open", rl: "NEW · built, open", vp, theme });
    }
  }
  fs.writeFileSync(path.join(OUT, "raw/checks.json"), JSON.stringify(log, null, 1));
  for (const r of log) console.log(JSON.stringify(r));
  if (unmatched.size) console.log("404 (not in the sample):", [...unmatched].join(" "));
  await b.close();
})().catch((e) => { console.error(e); process.exit(1); });
