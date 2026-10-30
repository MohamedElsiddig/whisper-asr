/**
 * #64 A built review (LM Studio conversation proxy card, approved 2026-10-30). Runs against the Vite dev server with
 * VITE_MOCK=1 (no backend at all) — the live app at :9000 is never called. Every /api/lm-proxy and /api/wyoming answer
 * is route-stubbed here with [sample] data (laptop 192.168.1.50, HA 192.168.1.60); POSTs/PATCHes are fulfilled by the
 * stubs and never leave the browser. p52-lib's guard aborts any other write and stubs the provider routes.
 *
 *   APPROVED = changes/56-home-assistant.js + changes/64-proxy-parakeet-idle.js (steps abcdefgh) injected on the page
 *   NEW      = this build (web/src/components/LmProxy.tsx)
 *   tools/run.sh p58-built.cjs http://<preview container IP>:5174
 */
const { chromium, fs, path, ROOT, VP, wait, guard } = require("./p52-lib.cjs");

const NEW = process.argv[2] || process.env.NEW_URL;
const OUT = path.join(ROOT, "review-out/p58-built");
fs.mkdirSync(path.join(OUT, "raw"), { recursive: true });
const J = (f) => fs.readFileSync(path.join(ROOT, "changes", f), "utf8");
const HASH = "#/system?tab=connections";
const KEY = "lmp_Q7dK2xV9pLm4Rt8Nc1Wz5Hs0Jy3Ab6UeFgTi4Ro3f9a"; // [sample]

// ---------------------------------------------------------------- [sample] API answers
const LIMITS = { max_concurrent: 4, max_body_mb: 8, first_byte_sec: 120, idle_sec: 60, max_sec: 600, write_stall_sec: 30, body_sec: 30 };
const ago = (s) => new Date(Date.now() - s * 1000).toISOString();
const RQ = [
  { at: ago(20), route: "chat", model: "qwen3.8-4b", first_byte_ms: 310, duration_ms: 1100, outcome: "ok", stream: true },
  { at: ago(50), route: "chat", model: "qwen3.8-4b", first_byte_ms: 420, duration_ms: 1900, outcome: "ok", stream: true, mcp_removed: 1 },
  { at: ago(52), route: "models", method: "GET", model: null, first_byte_ms: 12, duration_ms: 14, outcome: "ok", stream: false },
  { at: ago(240), route: "chat", model: "qwen3.8-4b", first_byte_ms: null, duration_ms: 60200, outcome: "timeout", stream: true },
  { at: ago(600), route: "chat", model: "qwen3.8-4b", first_byte_ms: null, duration_ms: 2, outcome: "busy", status: 429 },
  { at: ago(1320), route: "load", model: null, first_byte_ms: null, duration_ms: 1, outcome: "load_disabled", status: 404 },
].map((r) => ({ peer: "192.168.1.60", method: "POST", model_from: "request", status: 200, bytes_in: 900, bytes_out: 4000, mcp_removed: 0, stream: false, ...r }));
const ZERO = { requests: 0, denied: 0, unauthorized: 0, blocked: 0, busy: 0, mcp_removed: 0, upstream_errors: 0 };
const PX = (o = {}) => ({
  enabled: true, state: "listening", reason: null, port: 10320, bind: "192.168.1.50", published: true, url_hint: "http://192.168.1.50:10320/v1",
  upstream: { base_url: "host.docker.internal:1234", token_set: true, token_applies: true }, allow_mcp: false, allow_load: false,
  model_mode: "passthrough", model: null, allow: ["192.168.1.60"], allow_any: false,
  key: { set: true, hint: "3f9a", created_at: "2026-10-30T14:02:00" }, routes: { always: [], switch_load: [], blocked: [] },
  limits: LIMITS, counters: ZERO, warnings: [], recent: RQ, ...o,
});
const MODELS = ["qwen3.8-4b", "nvidia-nemotron-3.5-bolt-e4b", "gemma-4-e4b", "llama-4-scout-8b", "phi-5-mini", "mistral-small-4"];
const T = (o = {}) => ({ listening: true, upstream_ok: true, models: MODELS, auth: null, latency_ms: 84, error: null, ...o });
const DOWN = "LM Studio at host.docker.internal:1234 is not answering — is it running and serving on the network?";
const WY = {
  bind: "192.168.1.50", ports: { from: 10310, to: 10319 }, published: true, peer_visible: true, platform: "linux", warnings: [], limits: { max_listeners: 8 },
  reserved_ports: [1234, 9000, 9001, 10200, 10201, 10320, 10400], presets: [],
  listeners: [{ id: "l1", type: "stt", name: "Assist EN", enabled: true, port: 10310, language: "en", engine: "whisper", model: "turbo", worker_id: null, fallback_model: null, voice: null, allow: ["192.168.1.60"], allow_any: false, keep_in_history: false, vocabulary: true, state: "listening", reason: null, recent: [], engine_state: null, denied: 0, last_denied: null }],
  engines: { tts: {} },
};
const NET = {
  state: "lan", bind: "192.168.1.50", ports: { from: 10310, to: 10319 }, published: true, platform: "linux", peer_visible: true, helper: { online: true },
  addresses: [{ address: "192.168.1.50", iface: "wlan0", kind: "wifi", usable: true, reason: null, recommended: true }],
  default_ports: { from: 10310, to: 10319 }, reserved_ports: [], warnings: [], jobs_running: 0, action: null, pending: null, last_applied: null, fallback: null,
};
const LOOP = { bind: "127.0.0.1", url_hint: "http://127.0.0.1:10320/v1" };

// [id, caption, approved state, GET state, extra stubs, action]
const STATES = [
  ["on", "64a + 64e · on, port fixed, Recent requests", "on", PX(), {}, null],
  ["keynew", "64c · first switch-on: key shown once (lmp_…)", "keynew", PX({ enabled: false, state: "off", key: { set: false, hint: null, created_at: null }, recent: [] }), { "PATCH /api/lm-proxy": { json: { ...PX({ recent: [] }), key: KEY }, next: PX({ recent: [] }) } }, "switch"],
  ["rotate", "64c · Rotate key asks first", "rotate", PX(), {}, "rotate"],
  ["test-ok", "64d · Test passed", "test-ok", PX(), { "POST /api/lm-proxy/test": { json: T() } }, "test"],
  ["test-down", "64d · Test: LM Studio not answering", "test-down", PX(), { "POST /api/lm-proxy/test": { json: T({ upstream_ok: false, models: [], error: DOWN }) } }, "test"],
  ["test-token", "64d · Test: token refused", "test-token", PX(), { "POST /api/lm-proxy/test": { json: T({ upstream_ok: false, models: [], auth: "refused", error: "LM Studio refused the token — check it in LM Studio → Developer → Server Settings." }) } }, "test"],
  ["test-model", "64d · Test: Always-use model missing", "test-model", PX({ model_mode: "fixed", model: "qwen3.8-4b" }), { "POST /api/lm-proxy/test": { json: T({ models: MODELS.slice(1) }) } }, "test"],
  ["err-port_in_use", "64b · port in use → Try again", "err-port_in_use", PX({ state: "error", reason: "port_in_use" }), {}, null],
  ["err-needs_allowlist", "64b · LAN with no allowlist → Add HA / Allow any", "err-needs_allowlist", PX({ state: "error", reason: "needs_allowlist", allow: [], warnings: ["needs_allowlist"] }), {}, null],
  ["err-no_key", "64b · no key → Create key", "err-no_key", PX({ state: "error", reason: "no_key", key: { set: false, hint: null, created_at: null } }), {}, null],
  ["err-port_is_lmstudio", "64b · LM Studio's own port → Open Wording", "err-port_is_lmstudio", PX({ state: "error", reason: "port_is_lmstudio" }), {}, null],
  ["refused", "64f · refused callers as counts", "refused", PX({ counters: { ...ZERO, requests: 12, unauthorized: 3, denied: 2, busy: 1 } }), {}, null],
  ["warn", "64f + 64g · counts + Wording source, credentials, token host", "warn", PX({ counters: { ...ZERO, requests: 12, unauthorized: 3, denied: 2, busy: 1 }, upstream: { base_url: "host.docker.internal:1234", token_set: true, token_applies: false }, warnings: ["upstream_not_lmstudio", "upstream_has_credentials", "token_not_for_this_host"] }), {}, null],
  ["fixed-err", "64h · Always use without a model → Pick the model to always use.", "fixed-err", PX(), { "PATCH /api/lm-proxy": { status: 422, json: { error: "pick the model to always use", detail: "pick the model to always use", code: "model_required", field: "model" } }, "POST /api/lm-proxy/test": { json: T() } }, "fixed"],
  ["loopback", "64g + 64h · Network access off → Turn on Network access first", "loopback", PX({ ...LOOP, warnings: [] }), {}, null],
  // #64 review fixes (W1–W6, B1–B5, S2–S5, #64q 5). LEFT is the closest approved #64 state.
  ["fix-keydone", "review W1 · after “Done — I've copied it”: the key is masked", "on", PX({ enabled: false, state: "off", key: { set: false, hint: null, created_at: null }, recent: [] }), { "PATCH /api/lm-proxy": { json: { ...PX({ recent: [] }), key: KEY }, next: PX({ recent: [] }) } }, "keydone"],
  ["fix-anyconfirm", "review W5 / B3 · strip “Allow any address…” confirm — only on a network you trust", "err-needs_allowlist", PX({ state: "error", reason: "needs_allowlist", allow: [], warnings: ["needs_allowlist"] }), {}, "anyconfirm"],
  ["fix-limit", "review W4 · “Limit to Home Assistant” opens the editor limited (any off, HA added)", "on", PX({ allow: [], allow_any: true, warnings: ["lan_open"] }), {}, "limit"],
  ["fix-editany", "review W5 / B1 · the editor's Allow any asks first", "on", PX(), {}, "editany"],
  ["fix-starting", "review S2 · neutral “Starting…” while the switch-on is saved", "off", PX({ enabled: false, state: "off", recent: [] }), { "PATCH /api/lm-proxy": { json: PX(), delay: 20000 } }, "starting"],
  ["fix-wyfail", "review W6 · /api/wyoming fails — the proxy card still shows", "on", PX(), { "GET /api/wyoming": { status: 500, json: { error: "Couldn't reach the app", detail: "Couldn't reach the app" } } }, null],
  ["fix-bindall", "review S5 · bind_failed on every address (never 0.0.0.0)", "err-port_in_use", PX({ state: "error", reason: "bind_failed", bind: "0.0.0.0", url_hint: "http://0.0.0.0:10320/v1" }), {}, null],
  ["fix-netwhy", "review S4 · Network button disabled and says why (host helper off)", "loopback", PX({ ...LOOP, warnings: [] }), { "GET /api/wyoming/network": { json: { ...NET, state: "local", bind: "127.0.0.1", helper: { online: false } } } }, null],
];

async function openNew(b, theme, vp, px, extra) {
  const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, colorScheme: theme });
  await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch {} }, theme);
  await guard(ctx);
  const loop = px.bind === "127.0.0.1";
  const routes = {
    "GET /api/lm-proxy": { json: px }, // a PATCH stub with `next` changes what the next GET answers
    "GET /api/wyoming": { json: loop ? { ...WY, bind: "127.0.0.1" } : WY },
    "GET /api/wyoming/network": { json: loop ? { ...NET, state: "local", bind: "127.0.0.1" } : NET },
    "GET /api/tts/models": { json: { models: [], sample: { en: "Hello", ar: "x" } } },
    ...extra,
  };
  await ctx.route("**/api/**", async (r) => {
    const u = new URL(r.request().url());
    const k = `${r.request().method()} ${u.pathname}`;
    const h = routes[k];
    if (!h) return r.fallback();
    if (h.next) routes["GET /api/lm-proxy"] = { json: h.next };
    if (h.delay) await new Promise((res) => setTimeout(res, h.delay));
    return r.fulfill({ status: h.status || 200, contentType: "application/json", body: JSON.stringify(h.json) });
  });
  const p = await ctx.newPage();
  await p.goto(NEW + "/" + HASH, { waitUntil: "load", timeout: 60000 });
  await p.waitForSelector("#ha-proxy .ch", { timeout: 30000 });
  await wait(p, 900);
  return { ctx, p };
}
async function openApproved(b, theme, vp, state) {
  const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, colorScheme: theme });
  await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch {} }, theme);
  await guard(ctx);
  const p = await ctx.newPage();
  await p.goto(NEW + "/" + HASH, { waitUntil: "load", timeout: 60000 });
  await wait(p, 1500);
  await p.evaluate(() => { window.__P56_SHEET = true; window.__P64_SHEET = true; });
  await p.addScriptTag({ content: J("56-home-assistant.js") });
  await p.addScriptTag({ content: J("64-proxy-parakeet-idle.js") });
  await p.evaluate((s) => window.P64.apply({ part: "A", steps: "abcdefgh", state: s }), state);
  await wait(p, 400);
  return { ctx, p };
}

const unstick = (p) => p.evaluate(() => {
  for (const el of document.querySelectorAll("body *")) {
    const pos = getComputedStyle(el).position;
    if (pos === "sticky" || pos === "fixed") el.style.position = "static";
  }
});
async function shot(p, sel, pad = 12) {
  await unstick(p);
  const clip = await p.evaluate(([s, pd]) => {
    const el = document.querySelector(s); if (!el) return null;
    window.scrollTo(0, 0);
    const r = el.getBoundingClientRect();
    const x = Math.max(0, r.x - pd);
    return { x, y: r.y + window.scrollY - pd, width: Math.min(r.width + pd * 2, window.innerWidth - x), height: r.height + pd * 2 };
  }, [sel, pad]);
  await wait(p, 150);
  if (!clip) { console.log("!! no element", sel); return (await p.screenshot()).toString("base64"); }
  return (await p.screenshot({ fullPage: true, clip })).toString("base64");
}
async function pair(b, out, left, right, { title, note, ll, rl, w, theme, stack }) {
  const p = await b.newPage({ viewport: { width: w, height: 800 }, deviceScaleFactor: 1 });
  const bg = theme === "dark" ? "#05080d" : "#0f172a";
  await p.setContent(`<body style="margin:0;background:${bg};font:600 24px system-ui;color:#fff;padding:24px">
    <div style="font-size:30px;margin-bottom:6px">${title}</div>
    <div style="font:400 19px system-ui;color:#cbd5e1;margin-bottom:18px">${note}</div>
    <div style="display:flex;gap:36px;align-items:flex-start;${stack ? "flex-direction:column" : ""}">
    <div style="flex:1;min-width:0;width:100%"><div style="margin-bottom:10px">${ll}</div><img style="width:100%;border-radius:8px;border:1px solid #334155" src="data:image/png;base64,${left}"></div>
    <div style="flex:1;min-width:0;width:100%"><div style="margin-bottom:10px;color:#93c5fd">${rl}</div><img style="width:100%;border-radius:8px;border:1px solid #334155" src="data:image/png;base64,${right}"></div></div></body>`);
  await wait(p, 300);
  await p.screenshot({ path: path.join(OUT, out), fullPage: true });
  await p.close();
  console.log("wrote", out);
}

async function act(p, what) {
  const card = p.locator("#ha-proxy");
  if (what === "switch") { await card.getByRole("checkbox", { name: "Conversation proxy on" }).evaluate((el) => el.click()); await p.waitForSelector("#ha-proxy .lmp-key"); }
  if (what === "rotate") { await card.getByRole("button", { name: "Rotate key" }).click(); }
  if (what === "test") { await card.getByRole("button", { name: "Test", exact: true }).click(); await p.waitForSelector("#ha-proxy .wtest.lmp-t"); }
  if (what === "keydone") { await act(p, "switch"); await card.getByRole("button", { name: "Done — I've copied it" }).click(); }
  if (what === "anyconfirm") { await card.getByRole("button", { name: "Allow any address…" }).click(); }
  if (what === "limit") { await card.getByRole("button", { name: "Limit to Home Assistant" }).click(); }
  if (what === "editany") { await card.getByRole("button", { name: "Edit", exact: true }).click(); await card.getByRole("checkbox", { name: "Allow any address on my network" }).evaluate((el) => el.click()); }
  if (what === "starting") { await card.getByRole("checkbox", { name: "Conversation proxy on" }).evaluate((el) => el.click()); await p.waitForSelector("#ha-proxy .pill.neutral"); }
  if (what === "fixed") { await card.getByRole("radio", { name: "Always use:" }).evaluate((el) => el.click()); await p.waitForSelector("#ha-proxy .lmp-ferr"); }
  await wait(p, 400);
}

const NOTE = "System → Connections → Conversation proxy. LEFT = the approved #64 renderer (changes/64-proxy-parakeet-idle.js, steps a–h) injected on the page; RIGHT = the built card (LmProxy.tsx). "
  + "Both on the Vite mock preview, no backend; every /api/lm-proxy answer is a route stub. [sample]: HA 192.168.1.60, laptop 192.168.1.50, key, models, requests.";

(async () => {
  if (!NEW) throw new Error("pass the preview URL: tools/run.sh p58-built.cjs http://<ip>:5174");
  const b = await chromium.launch();
  const log = [];
  const only = process.env.ONLY ? process.env.ONLY.split(",") : null;
  for (const theme of ["light", "dark"]) for (const vp of ["desktop", "phone"]) {
    const tag = vp === "desktop" ? "2560×1440" : "390×844";
    for (const [id, cap, appr, px, extra, action] of STATES) {
      if (only && !only.includes(id)) continue;
      const a = await openApproved(b, theme, vp, appr);
      const L = await shot(a.p, "#p64-proxy");
      await a.ctx.close();
      const n = await openNew(b, theme, vp, px, extra);
      if (action) await act(n.p, action);
      const ov = await n.p.evaluate(() => ({ sw: document.documentElement.scrollWidth, iw: window.innerWidth }));
      const R = await shot(n.p, "#ha-proxy");
      log.push({ id, theme, vp, overflow: ov.sw - ov.iw });
      await n.ctx.close();
      await pair(b, `${id}-${vp}-${theme}.png`, L, R, { title: `${cap} · ${tag} · 2× · ${theme}`, note: NOTE, ll: "APPROVED · #64 mockup renderer", rl: "NEW · built", theme, w: vp === "desktop" ? 1700 : 1000, stack: vp === "desktop" });
    }
    // the whole Connections page (built), for context
    if (!only || only.includes("page")) {
      const n = await openNew(b, theme, vp, PX(), {});
      await unstick(n.p);
      const full = (await n.p.screenshot({ fullPage: vp === "phone" })).toString("base64");
      await n.p.evaluate(() => document.getElementById("ha-proxy").scrollIntoView({ block: "start" }));
      await wait(n.p, 200);
      const at = (await n.p.screenshot({ fullPage: false })).toString("base64");
      await n.ctx.close();
      await pair(b, `page-${vp}-${theme}.png`, full, at, { title: `Connections page (built) · ${tag} · ${theme}`, note: "LEFT = the top of the Connections tab, RIGHT = scrolled to the proxy card. [sample] stubs, mock preview.", ll: vp === "phone" ? "NEW · whole page" : "NEW · top", rl: "NEW · proxy card in view", theme, w: vp === "desktop" ? 2400 : 1100, stack: vp === "desktop" });
    }
  }
  fs.writeFileSync(path.join(OUT, "raw/overflow.json"), JSON.stringify(log, null, 1));
  console.log("overflow > 0:", JSON.stringify(log.filter((x) => x.overflow > 0)));
  await b.close();
})();
