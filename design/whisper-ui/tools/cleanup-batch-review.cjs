/**
 * Clean-up batch (approved without mockups, 10 Nov) — self-check captures of the BUILT web source, not a design review:
 * Restart/Stop + network warning (A76), far-field switch (#70), keys checked as you type (A65), thinking level (A64).
 * VITE_MOCK preview of the current web source in Docker; [sample] data only (placeholders 192.168.1.50 / gpu-laptop); read-only:
 * every non-GET is answered here, provider /models, /check and /test are stubbed so no key or paid call is ever used.
 *   APP_URL=http://host.docker.internal:5191 tools/run.sh cleanup-batch-review.cjs     ONLY=4a,4b · THEME=light · VP=desktop
 * Output: review-out/cleanup-batch/<id>-<vp>-<theme>.png (the card, 2x) + an overflow line per capture.
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");
const APP = process.env.APP_URL || "http://host.docker.internal:5191";
const OUT = path.resolve(__dirname, "../review-out/cleanup-batch");
fs.mkdirSync(OUT, { recursive: true });
const VP = { desktop: { width: 2560, height: 1440 }, phone: { width: 390, height: 844 } };
const ONLY = (process.env.ONLY || "").split(",").filter(Boolean);
const THEMES = process.env.THEME ? [process.env.THEME] : ["light", "dark"];
const VPS = process.env.VP ? [process.env.VP] : ["desktop", "phone"];
const wait = (p, ms) => p.waitForTimeout(ms);
const json = (route, body, status = 200) => route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
const NOW = new Date().toISOString();

// ---- sample data
const linuxHost = (worker, extra = {}) => ({
  helper: { online: true, last_seen: NOW }, os: "Ubuntu 24.04.1 LTS", chip: null, memory_bytes: 32 * 1024 ** 3, platform: "linux",
  lmstudio: { found: false, path: null }, models: [], existing_env: null,
  gpu: { vendor: "nvidia", name: "NVIDIA GeForce RTX 4070 Laptop GPU", docker_gpu: true }, mode: "full", worker, action: null, ...extra,
});
const macHost = (worker) => ({
  helper: { online: true, last_seen: NOW }, os: "macOS 27.2", chip: "Apple M5 Max", memory_bytes: 36 * 1024 ** 3, platform: "darwin",
  lmstudio: { found: true, path: "/Users/you/.lmstudio/models" }, models: [], existing_env: null, gpu: null, mode: "full", worker, action: null,
});
const listener = (o) => ({
  id: "l1", type: "stt", name: "Assist EN", enabled: true, port: 10310, language: "en", engine: "whisper", model: "turbo", worker_id: null, fallback_model: null,
  voice: null, allow: ["192.168.1.60"], allow_any: false, keep_in_history: false, vocabulary: true, state: "listening", reason: null, recent: [],
  engine_state: null, denied: 0, last_denied: null, ...o,
});
const base = { text: "turn on the kitchen light", at: NOW, ms: 420, lang: "en", ok: true };
const level = (reason, o = {}) => ({ in_dbfs: -41, peak_dbfs: -18, noise_dbfs: -55, snr_db: 14, gain_db: 14, denoise_db: 0, reason, limited: false, ...o });
const overview = (enhance, rows) => ({
  bind: "127.0.0.1", ports: { from: 10310, to: 10319 }, published: true, peer_visible: true, platform: "linux", warnings: [], limits: { max_listeners: 8 },
  reserved_ports: [9000, 9001], presets: [], listeners: [listener({ recent: rows }), listener({ id: "t1", type: "tts", name: "Speak EN", port: 10314, engine: "paradee", model: "paradee-8m-v1.2", voice: "af_heart", vocabulary: false })],
  engines: {}, farfield: { enhance, from: enhance ? "default" : "saved" },
});
const AUTO = { cleanup: "auto", translate: "auto", edit: "auto", assistant: "auto", summaries: "auto", documents: "auto" };
const QWEN = { id: "qwen3.5-2b", name: "Qwen3.5 2B", context_tokens: 32768, loaded: true };
const textState = (o = {}) => ({
  source: "lmstudio", base_url: "http://host.docker.internal:1234/v1", model: QWEN.id, provider_id: null, cloud_allowed: false, cleanup_auto: false, ready: true, reason: null,
  unload_whisper: false, lmstudio_token_set: false, thinking: { ...AUTO }, thinking_support: "unknown",
  sources: [
    { id: "lmstudio", label: "LM Studio", available: true, reason: null }, { id: "ollama", label: "Ollama", available: true, reason: null },
    { id: "builtin", label: "Built-in", available: false, reason: "Not available here." }, { id: "cloud", label: "Cloud", available: false, reason: "No cloud provider." },
  ], builtin: null, ...o,
});
const probe = (src) => ({ source: src, available: true, running: true, models: src === "lmstudio" ? [QWEN] : [], detail: null, cached: false, fetched_at: NOW, source_kind: "local" });

/** Stubs shared by every capture. `S` = per-capture overrides. */
async function stubs(p, S) {
  await p.route("**/api/**", async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    const m = req.method();
    const u = url.pathname;
    if (u === "/api/events") return route.continue();
    if (u === "/api/host" && m === "GET" && S.host) return json(route, await S.host(p));
    if (u === "/api/settings" && m === "GET" && S.settings) {
      const r = await route.fetch();
      return json(route, { ...(await r.json()), ...S.settings });
    }
    if (u === "/api/wyoming" && m === "GET" && S.wyoming) return json(route, S.wyoming);
    if (u === "/api/wyoming/network") return json(route, { error: "n/a" }, 404);
    if (u === "/api/tts/models") return json(route, { models: [], sample: { en: "", ar: "" } });
    if (u === "/api/textmodel" && m === "GET" && S.text) return json(route, S.text);
    if (u === "/api/gpu-share" && m === "GET") return json(route, { policy: "off", may_unload: [], events: [], lmstudio: [], worker: null });
    if (u === "/api/textmodel/models") return json(route, probe(url.searchParams.get("source") || "lmstudio"));
    if (u === "/api/providers/check") {
      const k = JSON.parse(req.postData() || "{}").api_key || "";
      if (S.checkSlow) await new Promise((r) => setTimeout(r, 4000));
      if (p.isClosed()) return;
      return json(route, /bad/.test(k) ? { ok: false, code: "key_rejected", message: "key rejected" } : { ok: true, models: 42 });
    }
    if (u === "/api/textmodel/lmstudio-token/check") return json(route, { ok: true, code: "accepted", message: "ok" });
    if (u === "/api/host/actions" && m === "POST") return json(route, { error: "a job is running on this worker", code: "jobs_running" }, 409);
    if (m !== "GET" && !/\/(models|test)$/.test(u)) return json(route, {}, 200);
    return route.continue();
  });
}

const SC = [
  { id: "4a-linux-ready", hash: "#/system?tab=machine&sec=this-machine", sel: ".hmcard", S: { host: async (p) => linuxHost({ state: "ready", detail: "ready · default", worker_id: await workerId(p) }) } },
  { id: "4b-linux-stopped", hash: "#/system?tab=machine&sec=this-machine", sel: ".hmcard", S: { host: async () => linuxHost({ state: "stopped", detail: "worker not running", worker_id: null }) } },
  { id: "4c-linux-stop-confirm", hash: "#/system?tab=machine&sec=this-machine", sel: ".hmcard", S: { host: async (p) => linuxHost({ state: "ready", detail: "ready · default", worker_id: await workerId(p) }) }, act: async (p) => { await p.getByRole("button", { name: "Stop GPU worker" }).click(); } },
  { id: "4d-linux-job-running", hash: "#/system?tab=machine&sec=this-machine", sel: ".hmcard", S: { host: async (p) => linuxHost({ state: "ready", detail: "ready · default", worker_id: await workerId(p) }) }, act: async (p) => { await p.getByRole("button", { name: "Restart GPU worker" }).click(); await p.getByRole("button", { name: "Restart", exact: true }).click(); await wait(p, 500); } },
  { id: "4e-mac-ready", hash: "#/system?tab=machine&sec=this-machine", sel: ".hmcard", S: { host: async () => macHost({ state: "ready", detail: "ready · default", worker_id: "wk_mac" }) } },
  { id: "4f-network-banner", hash: "#/system?tab=storage&sec=access", sel: "section.sysaccess", full: true, S: { settings: { app_published: "network", access_password_set: false } } },
  { id: "4g-header-pill", hash: "#/transcribe", sel: "header.top", S: { settings: { app_published: "network", access_password_set: false }, host: async () => macHost({ state: "ready", detail: "ready · default", worker_id: "wk_mac" }) } },
  { id: "4h-setup-note-apple", hash: "#/system?tab=machine&sec=workers", sel: ".w50", S: { host: async () => macHost({ state: "not_set_up", detail: null, worker_id: null }) }, act: async (p) => { await p.getByRole("button", { name: /Add worker|Set up this machine/ }).first().click(); await wait(p, 300); const b = p.getByRole("button", { name: /Set up this machine/ }); if (await b.count()) await b.first().click(); } },
  { id: "3a-farfield-on", hash: "#/system?tab=connections&sec=home-assistant", sel: "#ha-card", S: { wyoming: overview(true, [{ ...base, level: level("boost") }]) }, act: async (p) => { await p.getByRole("button", { name: "Details for Assist EN" }).click(); } },
  { id: "3b-farfield-off", hash: "#/system?tab=connections&sec=home-assistant", sel: "#ha-card", S: { wyoming: overview(false, [{ ...base, level: level("off") }]) }, act: async (p) => { await p.getByRole("button", { name: "Details for Assist EN" }).click(); } },
  { id: "2a-key-works", hash: "#/system?tab=text&sec=documents", sel: "#providers", S: {}, act: async (p) => { await p.getByRole("button", { name: "Edit", exact: true }).first().click(); await p.getByLabel("Claude API key").fill("sk-ant-api03-0123456789abcdefghij"); await wait(p, 1500); } },
  { id: "2b-key-rejected", hash: "#/system?tab=text&sec=documents", sel: "#providers", S: {}, act: async (p) => { await p.getByRole("button", { name: "Add key" }).first().click(); await p.getByLabel("OpenAI API key").fill("sk-proj-bad0123456789abcdef"); await wait(p, 1500); } },
  { id: "2c-key-warn-checking", hash: "#/system?tab=text&sec=documents", sel: "#providers", S: { checkSlow: true }, act: async (p) => { await p.getByRole("button", { name: "Add key" }).first().click(); await p.getByLabel("OpenAI API key").fill("sk-ant-api03-0123456789abcdefghij"); await wait(p, 1300); } },
  { id: "2d-key-bad-format", hash: "#/system?tab=text&sec=documents", sel: "#providers", S: {}, act: async (p) => { await p.getByRole("button", { name: "Edit", exact: true }).first().click(); await p.getByLabel("Claude API key").fill("Bearer sk-ant-0123456789abcdef"); await wait(p, 300); } },
  { id: "2e-key-opencode", hash: "#/system?tab=text&sec=documents", sel: "#providers", S: {}, act: async (p) => { await p.getByRole("button", { name: "Edit", exact: true }).nth(1).click(); await p.getByLabel("OpenCode Zen API key").fill("oc-0123456789abcdefghij"); await wait(p, 1200); } },
  { id: "1a-thinking", hash: "#/system?tab=text&sec=text-model", sel: "#tmcard", S: { text: textState({ thinking: { ...AUTO, cleanup: "off", documents: "high" } }) } },
  { id: "1b-thinking-builtin", hash: "#/system?tab=text&sec=text-model", sel: "#tmcard", S: { text: textState({ thinking_support: "no", thinking: { ...AUTO } }) } },
];

let wid = null;
async function workerId(p) {
  if (wid) return wid;
  const r = await p.request.get(APP + "/api/workers");
  wid = (await r.json()).workers.find((w) => !w.builtin)?.id ?? "wk_4070";
  return wid;
}

(async () => {
  const b = await chromium.launch();
  const lines = [];
  for (const theme of THEMES) for (const vp of VPS) for (const sc of SC) {
    if (ONLY.length && !ONLY.includes(sc.id.split("-")[0]) && !ONLY.includes(sc.id)) continue;
    const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, colorScheme: theme });
    await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch {} }, theme);
    const p = await ctx.newPage();
    await stubs(p, sc.S);
    await p.goto(APP + "/" + sc.hash);
    await wait(p, 1800);
    try { await sc.act?.(p); } catch (e) { lines.push(`${sc.id} ${vp} ${theme} ACT FAILED: ${String(e.message).split("\n")[0]}`); }
    await wait(p, 600);
    const over = await p.evaluate(() => document.documentElement.scrollWidth - innerWidth);
    const el = p.locator(sc.sel).first();
    const file = path.join(OUT, `${sc.id}-${vp}-${theme}.png`);
    if (await el.count()) await el.screenshot({ path: file });
    else { await p.screenshot({ path: file }); lines.push(`${sc.id} ${vp} ${theme} selector ${sc.sel} not found, full screenshot`); }
    lines.push(`${sc.id} ${vp} ${theme} overflow ${over}px`);
    await ctx.close();
  }
  await b.close();
  console.log(lines.join("\n"));
})();
