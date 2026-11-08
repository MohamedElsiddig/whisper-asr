/**
 * #69 Live screen updates — shared helpers for the review captures. FAKE DATA ONLY:
 *  - Only the built web bundle (HTML/JS/CSS) is loaded from APP_URL (default host.docker.internal:8010).
 *  - EVERY /api/* and /v1/* request is answered here from labelled [sample] fixtures (or a 404); nothing reaches the
 *    live app's API, so none of the owner's settings, workers, jobs or keys are read, and nothing is written.
 *  - /api/providers/*\/models and /test are stubbed (no key is ever used); every non-GET is aborted.
 *  - /api/events is held open (never answered) so the app's own stream never re-renders under the prototype.
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");
const APP = process.env.APP_URL || "http://host.docker.internal:8010";
const ROOT = path.resolve(__dirname, "..");
const VP = { desktop: { width: 2560, height: 1440 }, phone: { width: 390, height: 844 } };
const wait = (p, ms) => p.waitForTimeout(ms);
const now = Date.now();
const ago = (s) => new Date(now - s * 1000).toISOString();
const GB = 1024 ** 3;

const MODELS = [
  { id: "large-v3", name: "Whisper Large-v3", present: true, loaded: true, size_bytes: 3.1 * GB, default: true, downloadable: true },
  { id: "turbo", name: "Whisper Turbo", present: true, loaded: false, size_bytes: 1.6 * GB, default: false, downloadable: true },
];
const HEALTH = {
  status: "healthy", error: null,
  worker: {
    online: true, backend: "cuda", model_present: true, model_id: "large-v3", busy: false, error: null, setup: "ready",
    model_loaded: true, device: "cuda", runtime: "faster-whisper", model: "large-v3", loaded_model: "large-v3",
    model_path: "/models/large-v3", dtype: "float16", active_mem_bytes: 3.4 * GB, peak_mem_bytes: 3.9 * GB,
    total_mem_bytes: 8 * GB, mem_kind: "vram", gpu_name: "NVIDIA GeForce RTX 4070 Laptop GPU [sample]",
    idle_unload_min: 15, last_used_at: ago(900), uptime_sec: 86000, models: MODELS, download: null,
  },
  app: { uptime_sec: 90000, version: "sample" },
  queue: { waiting: 0, running: 0 },
  limits: { max_upload_mb: 2048 },
  decoding: "beam 5",
  workers_ready: 1,
  features: { builtin_text_model: true, cloud_text_model: true, text_model_source: "lmstudio" },
};
const SETTINGS = {
  audio_retention_days: 7, transcript_retention_days: null, document_retention_days: 90, model_idle_unload_min: 15,
  default_language: "auto", filler_filter: true, live_default: false, live_latency: "balanced", final_model: "large-v3",
  live_model: "turbo", quiet_boost: "auto", quiet_target_rms: 0.1, quiet_max_gain_db: 18, quiet_min_snr_db: 12,
  access_password_set: false, import_enabled: true, import_max_minutes: 180, import_max_mb: 1024,
  text_model_source: "lmstudio", text_model_base_url: "http://192.168.1.50:1234/v1", text_model_name: "sample-model",
  cleanup_auto: false, search_semantic: false, job_default_worker: null,
};
const WORKERS = {
  workers: [
    {
      id: "sample-gpu", name: "GPU worker (this machine)", kind: "native", url: "http://127.0.0.1:9001", has_token: true,
      token_hint: "…a1b2", model: null, is_default: true, enabled: true, builtin: false, status: "ready", device: "cuda",
      model_line: "large-v3 · float16", latency_ms: 4, last_seen_at: ago(2), models_capable: true, models: MODELS, download: null, available: true,
    },
    {
      id: "sample-studio", name: "Studio PC [sample]", kind: "native", url: "http://192.168.1.50:9001", has_token: true,
      token_hint: "…9f3c", model: null, is_default: false, enabled: true, builtin: false, status: "ready", device: "cuda",
      model_line: "turbo · float16", latency_ms: 11, last_seen_at: ago(3), models_capable: true, models: MODELS.map((m) => ({ ...m, loaded: m.id === "turbo" })), download: null, available: true,
    },
  ],
  routing: { fallback: "wait" },
};
const HOST = {
  helper: { online: true, last_seen: ago(5) }, os: "Linux [sample]", chip: null, memory_bytes: 32 * GB, platform: "linux",
  lmstudio: { found: false, path: null }, models: [], existing_env: null,
  gpu: { vendor: "nvidia", name: "RTX 4070 Laptop GPU [sample]", docker_gpu: true }, mode: "full",
  worker: { state: "running", detail: null, worker_id: "sample-gpu" }, action: null,
};
const FIX = {
  "/api/health": HEALTH,
  "/api/stats": { today: { audio_sec: 1820, jobs: 4, failed: 0 }, throughput: { median_speed_x: 24.1, window_jobs: 12 }, speed_series: [] },
  "/api/settings": SETTINGS,
  "/api/jobs": { items: [], next_cursor: null },
  "/api/workers": WORKERS,
  "/api/host": HOST,
  "/api/providers": [],
  "/api/prompts": [],
  "/api/vocabulary": { terms: [], budget: { used: 0, max: 550 }, omitted: [] },
  "/api/vocabulary/candidates": { candidates: [] },
  "/api/history/summary": { recordings: 0, transcripts: 0, documents: 0, bytes: 0 },
  "/api/index/status": { enabled: false, building: false, jobs: 0, chunks: 0, size_bytes: 0 },
};

async function guard(ctx, extra) {
  const seen = new Set();
  await ctx.route(/\/(api|v1|openai)\//, (r) => {
    const req = r.request();
    const u = new URL(req.url());
    const m = req.method();
    if (m !== "GET" && m !== "HEAD") return r.abort(); // read-only
    if (u.pathname === "/api/events") return; // held open, never answered
    if (/\/api\/providers\/[^/]+\/(models|test)/.test(u.pathname)) return r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ models: [], fetched_at: new Date().toISOString(), source: "cache" }) });
    const body = (extra && extra[u.pathname]) || FIX[u.pathname];
    if (body !== undefined) return r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(body) });
    if (!seen.has(u.pathname)) { seen.add(u.pathname); if (process.env.ONLY === "v") console.log("  404 (fake)", u.pathname); }
    return r.fulfill({ status: 404, contentType: "application/json", body: JSON.stringify({ detail: "not in the #69 fixtures" }) });
  });
}

async function openPage(b, theme, vp, hash, extra) {
  const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, colorScheme: theme });
  await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch {} }, theme);
  await guard(ctx, extra);
  const p = await ctx.newPage();
  p.on("pageerror", (e) => console.log("  pageerror:", String(e.message).slice(0, 300)));
  for (let i = 0; i < 4; i++) {
    try { await p.goto(APP + "/" + hash, { waitUntil: "load", timeout: 30000 }); break; }
    catch (e) { if (i === 3) throw e; await wait(p, 3000); }
  }
  await wait(p, 2200);
  return { ctx, p };
}

module.exports = { chromium, fs, path, ROOT, VP, wait, APP, openPage, HEALTH };
