/**
 * #69 Live screen updates — the BUILT 69a/69b against the approved mockup (design-review: CURRENT vs NEW).
 * FAKE DATA ONLY (p69-lib `guard`): every /api/* answer is a [sample] fixture, every non-GET is aborted,
 * /api/providers/* is stubbed. Nothing of the live app's data is read and nothing is written.
 *   CURRENT = the live app's built bundle at APP_URL (pre-#69), events held open as before.
 *   NEW     = web/dist (this build), served from a tiny server inside this container (DIST, default /dist), which also
 *             streams /api/events so the real store gets real `hello` / `change` events and real drops.
 * Run (web/dist mounted read-only):
 *   docker run --rm --add-host=host.docker.internal:host-gateway -v design/whisper-ui:/work -v web/dist:/dist:ro \
 *     -w /work/tools -e PLAYWRIGHT=/tools/node_modules/playwright -e NODE_PATH=/tools/node_modules whisper-asr-tools \
 *     node p69-built-review.cjs            (ONLY=69a1,69b2 for some)
 * Output: review-out/p69-built/<id>-<slug>-<desktop|phone>-<light|dark>.png (true 2×; desktop sheets 5120 px wide).
 */
const http = require("http");
const { chromium, fs, path, ROOT, VP, wait, APP, HEALTH } = require("./p69-lib.cjs");
const OUT = path.join(ROOT, "review-out/p69-built");
fs.mkdirSync(OUT, { recursive: true });
const DIST = process.env.DIST || "/dist";
const ONLY = (process.env.ONLY || "").split(",").filter(Boolean);
const SAMPLE = "[sample] data only — every API answer is a fixture (the live app's data is never read), nothing is saved.";
const NEW_PORT = 7699;
const NEW = `http://127.0.0.1:${NEW_PORT}`;

// ---------------------------------------------------------------- fixtures (the same [sample] set as the mockup)
const GB = 1024 ** 3;
const SETTINGS = { audio_retention_days: 7, transcript_retention_days: null, document_retention_days: 90, model_idle_unload_min: 15, default_language: "auto", filler_filter: true, live_default: false, live_latency: "balanced", final_model: "large-v3", live_model: "turbo", quiet_boost: "auto", quiet_target_rms: 0.1, quiet_max_gain_db: 18, quiet_min_snr_db: 12, access_password_set: false, import_enabled: true, import_max_minutes: 180, import_max_mb: 1024, text_model_source: "lmstudio", text_model_base_url: "http://192.168.1.50:1234/v1", text_model_name: "sample-model", cleanup_auto: false, search_semantic: false, job_default_worker: null };
const MODELS = HEALTH.worker.models;
const ago = (s) => new Date(Date.now() - s * 1000).toISOString();
const GPU = { id: "sample-gpu", name: "GPU worker (this machine)", kind: "native", url: "http://127.0.0.1:9001", has_token: true, token_hint: "…a1b2", model: null, is_default: true, enabled: true, builtin: false, status: "ready", device: "cuda", model_line: "large-v3 · float16", latency_ms: 4, last_seen_at: ago(2), models_capable: true, models: MODELS, download: null, available: true };
const STUDIO = { id: "sample-studio", name: "Studio PC [sample]", kind: "native", url: "http://192.168.1.50:9001", has_token: true, token_hint: "…9f3c", model: null, is_default: false, enabled: true, builtin: false, status: "ready", device: "cuda", model_line: "turbo · float16", latency_ms: 11, last_seen_at: ago(3), models_capable: true, models: MODELS.map((m) => ({ ...m, loaded: m.id === "turbo" })), download: null, available: true };
const workersOf = (list) => ({ workers: list, routing: { fallback: "wait" } });
const OFFLINE_HEALTH = { ...HEALTH, status: "worker_offline", error: "worker_offline", worker: { ...HEALTH.worker, online: false, loaded_model: null } };

// ---------------------------------------------------------------- the NEW origin: static web/dist + a controllable SSE stream
const sse = { clients: new Set(), mode: "open", boot: "sample-boot" };
const send = (res, ev, data) => res.write(`event: ${ev}\ndata: ${JSON.stringify(data)}\n\n`);
const server = http.createServer((req, res) => {
  const u = new URL(req.url, NEW);
  if (u.pathname === "/api/events") {
    if (sse.mode === "down") { res.writeHead(503); return res.end(); }
    if (sse.mode === "auth") { res.writeHead(401); return res.end(); }
    res.writeHead(200, { "Content-Type": "text/event-stream", "Cache-Control": "no-store", Connection: "keep-alive" });
    send(res, "hello", { boot: sse.boot, versions: {} });
    sse.clients.add(res);
    req.on("close", () => sse.clients.delete(res));
    return;
  }
  let f = path.join(DIST, u.pathname === "/" ? "index.html" : u.pathname);
  if (!f.startsWith(DIST) || !fs.existsSync(f) || fs.statSync(f).isDirectory()) f = path.join(DIST, "index.html");
  const ext = path.extname(f);
  const type = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".woff2": "font/woff2", ".woff": "font/woff", ".svg": "image/svg+xml", ".png": "image/png" }[ext] || "application/octet-stream";
  res.writeHead(200, { "Content-Type": type });
  fs.createReadStream(f).pipe(res);
});
let ver = 1;
const push = (topic, origin = null) => sse.clients.forEach((r) => send(r, "change", { topic, v: ++ver, boot: sse.boot, keys: [], origin }));
const drop = () => { sse.mode = "down"; sse.clients.forEach((r) => r.destroy()); sse.clients.clear(); };

// ---------------------------------------------------------------- one page: fake API (mutable per state)
async function openPage(b, theme, vp, hash, origin, api) {
  const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, colorScheme: theme });
  await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch {} }, theme);
  await ctx.route(/\/(api|v1|openai)\//, (r) => {
    const req = r.request();
    const u = new URL(req.url());
    if (req.method() !== "GET" && req.method() !== "HEAD") return r.abort();
    if (u.pathname === "/api/events") return origin === NEW ? r.continue() : undefined; // NEW: our stream; CURRENT: held open
    if (api.auth) return r.fulfill({ status: 401, contentType: "application/json", body: JSON.stringify({ error: "authentication required" }) });
    if (/\/api\/providers\/[^/]+\/(models|test)/.test(u.pathname)) return r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ models: [], fetched_at: new Date().toISOString(), source: "cache" }) });
    const body = u.pathname in api.fix ? api.fix[u.pathname] : undefined;
    if (body !== undefined) return r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(body) });
    return r.fulfill({ status: 404, contentType: "application/json", body: JSON.stringify({ detail: "not in the #69 fixtures" }) });
  });
  const p = await ctx.newPage();
  p.on("pageerror", (e) => console.log("  pageerror:", String(e.message).slice(0, 300)));
  await p.goto(origin + "/" + hash, { waitUntil: "load", timeout: 30000 });
  await wait(p, 2200);
  return { ctx, p };
}

const baseFix = () => {
  // p69-lib's [sample] set; each state mutates its own copy (Settings / Workers / Health).
  return {
    "/api/health": HEALTH, "/api/settings": { ...SETTINGS }, "/api/workers": workersOf([GPU, STUDIO]),
    "/api/stats": { today: { audio_sec: 1820, jobs: 4, failed: 0 }, throughput: { median_speed_x: 24.1, window_jobs: 12 }, speed_series: [] },
    "/api/jobs": { items: [], next_cursor: null },
    "/api/host": { helper: { online: true, last_seen: ago(5) }, os: "Linux [sample]", chip: null, memory_bytes: 32 * GB, platform: "linux", lmstudio: { found: false, path: null }, models: [], existing_env: null, gpu: { vendor: "nvidia", name: "RTX 4070 Laptop GPU [sample]", docker_gpu: true }, mode: "full", worker: { state: "running", detail: null, worker_id: "sample-gpu" }, action: null },
    "/api/providers": [], "/api/prompts": [], "/api/vocabulary": { terms: [], budget: { used: 0, max: 550 }, omitted: [] },
    "/api/vocabulary/candidates": { candidates: [] }, "/api/history/summary": { recordings: 0, transcripts: 0, documents: 0, bytes: 0 },
    "/api/index/status": { enabled: false, building: false, jobs: 0, chunks: 0, size_bytes: 0 },
  };
};

const S = "#/system?tab=storage", W = "#/system?tab=machine";
async function dirtySettings(p) {
  await p.fill("#set-audio_retention_days", "14");
  await p.locator("button", { hasText: /^Accurate/ }).click();
}
async function dirtyWorker(p) {
  await p.locator("li", { hasText: "Studio PC [sample]" }).locator("button", { hasText: /^Edit$/ }).first().click();
  await wait(p, 600);
  await p.fill("form.wform input[type=url]", "http://192.168.1.51:9001");
  await p.evaluate(() => document.activeElement?.blur());
}

/** Each state: where, which origin, and what happens before the capture (real app behaviour, fake data). */
const ST = {
  "cur-settings": { hash: S, cur: true, crop: "settings", go: dirtySettings },
  "new-settings": { hash: S, crop: "settings", go: async (p, api) => {
    await dirtySettings(p);
    api.fix["/api/settings"] = { ...api.fix["/api/settings"], document_retention_days: 30, quiet_boost: "off" };
    push("settings");
  } },
  "new-settings-clash": { hash: S, crop: "settings", go: async (p, api) => {
    await dirtySettings(p);
    api.fix["/api/settings"] = { ...api.fix["/api/settings"], audio_retention_days: 30, document_retention_days: 30, quiet_boost: "off" };
    push("settings");
  } },
  "new-settings-done": { hash: S, crop: "settings", go: async (p, api) => {
    await dirtySettings(p);
    api.fix["/api/settings"] = { ...api.fix["/api/settings"], document_retention_days: 30, quiet_boost: "off" };
    push("settings");
    await wait(p, 900);
    await p.locator("button", { hasText: /^Reload$/ }).first().click();
  } },
  "new-settings-many": { hash: S, crop: "settings", go: async (p, api) => {
    await dirtySettings(p);
    api.fix["/api/settings"] = { ...api.fix["/api/settings"], transcript_retention_days: 365, document_retention_days: 30, quiet_boost: "off", import_enabled: false, filler_filter: false };
    push("settings");
  } },
  "cur-worker": { hash: W, cur: true, crop: "worker", go: dirtyWorker },
  "new-worker": { hash: W, crop: "worker", go: async (p, api) => {
    await dirtyWorker(p);
    api.fix["/api/workers"] = workersOf([GPU, { ...STUDIO, name: "Studio PC 2 [sample]" }]);
    push("workers");
  } },
  "new-worker-clash": { hash: W, crop: "worker", go: async (p, api) => {
    await dirtyWorker(p);
    api.fix["/api/workers"] = workersOf([GPU, { ...STUDIO, url: "http://192.168.1.52:9001" }]);
    push("workers");
  } },
  "new-worker-removed": { hash: W, crop: "worker", go: async (p, api) => {
    await dirtyWorker(p);
    api.fix["/api/workers"] = workersOf([GPU]);
    push("workers");
  } },
  "cur-top": { hash: S, cur: true, crop: "top" },
  "new-live": { hash: S, crop: "top" },
  "new-rec": { hash: S, crop: "top", go: async (p) => { drop(); await wait(p, 4200); } },
  "new-off": { hash: S, crop: "top", go: async (p) => { drop(); await wait(p, 31500); } },
  "new-pop": { hash: S, crop: "top", tall: true, go: async (p) => { drop(); await wait(p, 31500); await p.locator("button.livec").click(); } },
  // The real flow: live, then a password is set on another device → `auth`, the app closes the stream, the
  // reconnect and the next request get a 401.
  "new-auth": { hash: S, crop: "top", authBanner: true, go: async (p, api) => {
    api.auth = true;
    push("auth");
    sse.mode = "auth";
    sse.clients.forEach((r) => r.destroy());
    sse.clients.clear();
    await wait(p, 2500);
  } },
  "new-long": { hash: S, crop: "top", offline: true, go: async (p) => { drop(); await wait(p, 4200); } },
};

async function state(b, theme, vp, id) {
  const s = ST[id];
  sse.mode = "open";
  sse.clients.forEach((r) => r.destroy());
  sse.clients.clear();
  const api = { fix: baseFix(), auth: false };
  if (s.offline) api.fix["/api/health"] = OFFLINE_HEALTH;
  const x = await openPage(b, theme, vp, s.hash, s.cur ? APP : NEW, api);
  if (s.go) await s.go(x.p, api);
  await wait(x.p, 1200);
  return { ...x, s };
}

// ---------------------------------------------------------------- crops + sheets (as p69-review)
async function rectOf(p, kind) {
  return p.evaluate((kind) => {
    document.querySelectorAll("body *").forEach((h) => { const cs = getComputedStyle(h); if (cs.position === "sticky") h.style.position = "static"; });
    let a, z;
    if (kind === "settings") { a = document.querySelector("#h-set").closest("section"); z = [...a.querySelectorAll("dd")].find((d) => /stays loaded/.test(d.textContent)) || a; }
    else { a = document.querySelector("li.editing") || document.querySelector("form.wform")?.closest("li") || document.querySelector("form.wform"); z = a; }
    a.scrollIntoView({ block: "start" });
    window.scrollBy(0, -10);
    const r = a.getBoundingClientRect(), q = z.getBoundingClientRect();
    return { x: Math.max(0, r.x - 8), y: Math.max(0, r.y - 8), w: r.width + 16, h: q.bottom - r.y + 16 };
  }, kind);
}
async function shot(p, clip) { return (await p.screenshot({ clip })).toString("base64"); }
async function crops(p, s, vp) {
  const Wd = VP[vp].width;
  if (s.crop === "top") {
    if (vp === "phone") return [await shot(p, { x: 0, y: 0, width: Wd, height: s.tall ? 330 : s.authBanner ? 220 : 130 })];
    return [await shot(p, { x: Wd - 980, y: 0, width: 980, height: s.tall ? 240 : s.authBanner ? 150 : 60 })];
  }
  let r = await rectOf(p, s.crop);
  if (r.y + r.h > VP[vp].height) { await p.setViewportSize({ width: Wd, height: Math.ceil(r.y + r.h + 80) }); await wait(p, 300); r = await rectOf(p, s.crop); }
  return [await shot(p, { x: r.x, y: r.y, width: Math.min(r.w, Wd - r.x), height: r.h })];
}
async function compose(b, out, panels, { title, note, theme, desktop, w }) {
  const p = await b.newPage({ viewport: { width: w, height: 800 }, deviceScaleFactor: 2 });
  const bg = theme === "dark" ? "#05080d" : "#0f172a";
  const cols = panels.map(([lab, imgs], i) => `<div style="min-width:0"><div style="margin-bottom:8px;${/^NEW|^BUILT/.test(lab) ? "color:#93c5fd" : ""}">${lab}</div>
    <div style="display:flex;gap:16px;align-items:flex-start">${imgs.map((im) => `<img style="${desktop ? "" : "width:100%;"}border-radius:6px;border:1px solid #334155;display:block" ${desktop ? `onload="this.style.width=this.naturalWidth/2+'px'"` : ""} src="data:image/png;base64,${im}">`).join("")}</div></div>`).join("");
  const grid = desktop ? "display:flex;flex-direction:column;gap:26px" : `display:grid;grid-template-columns:repeat(${Math.min(3, panels.length)},minmax(0,1fr));gap:14px;align-items:start`;
  await p.setContent(`<body style="margin:0;background:${bg};font:600 ${desktop ? 20 : 13}px system-ui;color:#fff;padding:${desktop ? 20 : 12}px">
    <div style="font-size:${desktop ? 24 : 15}px;margin-bottom:4px">${title}</div>
    <div style="font:400 ${desktop ? 15 : 11}px system-ui;color:#cbd5e1;margin-bottom:12px">${note}</div>
    <div style="${grid}">${cols}</div></body>`);
  await wait(p, 400);
  await p.screenshot({ path: path.join(OUT, out), fullPage: true });
  await p.close();
  console.log("wrote", out);
}

const CH = [
  { id: "69a1", slug: "settings-note", t: "Settings: edited here, changed elsewhere", P: [["cur-settings", "CURRENT · live app (pre-#69): your edits (Audio 14, Accurate), nothing says the data changed"], ["new-settings", "BUILT · a real settings change event: the note, your edits kept"]] },
  { id: "69a2", slug: "worker-note", t: "Workers → Edit: the worker changed elsewhere while its form is open", P: [["cur-worker", "CURRENT · live app: your URL edit"], ["new-worker", "BUILT · the name changed elsewhere: the note inside the form"], ["new-worker-clash", "BUILT · the URL changed elsewhere too: Save keeps yours"]] },
  { id: "69a3", slug: "note-states", t: "69a · the other states, built", P: [["new-settings-clash", "BUILT · overlap: Audio changed on both sides + Elsewhere: 30 days"], ["new-settings-done", "BUILT · after Reload"], ["new-settings-many", "BUILT · 4+ fields: “5 settings”"], ["new-worker-removed", "BUILT · removed elsewhere: Save off, Close"]] },
  { id: "69b1", slug: "chip-placement", t: "69b · the chip in the top bar, left of Healthy (option A)", P: [["cur-top", "CURRENT · live app: no indicator"], ["new-live", "BUILT · ● Live"]] },
  { id: "69b2", slug: "chip-states", t: "69b · the built chip's states (a real stream, really dropped)", P: [["new-live", "BUILT · Live"], ["new-rec", "BUILT · Reconnecting… (after the 3 s grace); Healthy grey · last known / hidden on a phone"], ["new-off", "BUILT · Offline (after ~30 s)"], ["new-auth", "BUILT · Signed out (a 401; the Reload banner too)"], ["new-pop", "BUILT · Offline · tapped: the details + Retry now"], ["new-long", "BUILT · longest: Worker offline + Reconnecting…"]] },
];
const want = (id) => !ONLY.length || ONLY.some((o) => id.startsWith(o));

(async () => {
  await new Promise((r) => server.listen(NEW_PORT, "127.0.0.1", r));
  const b = await chromium.launch();
  const meta = [];
  for (const c of CH) {
    if (!want(c.id)) continue;
    for (const theme of ["light", "dark"]) for (const vp of ["desktop", "phone"]) {
      const panels = [];
      for (const [id, lab] of c.P) {
        const x = await state(b, theme, vp, id);
        meta.push({ id: c.id, s: id, vp, theme, overflow: await x.p.evaluate(() => document.documentElement.scrollWidth - innerWidth), topFits: await x.p.evaluate(() => { const t = document.querySelector(".top"); return t ? t.scrollWidth <= t.clientWidth : true; }), chip: await x.p.evaluate(() => { const c = document.querySelector("button.livec"); if (!c) return null; const r = c.getBoundingClientRect(); return { s: c.dataset.s, h: Math.round(r.height), text: c.textContent }; }) });
        panels.push([lab, await crops(x.p, x.s, vp)]);
        await x.ctx.close();
      }
      const w = vp === "desktop" ? 2560 : panels.length > 2 ? 1200 : 800;
      const tag = vp === "desktop" ? "2560×1440, 2×" : "390×844, 2×";
      await compose(b, `${c.id}-${c.slug}-${vp}-${theme}.png`, panels, { title: `${c.id} · ${c.t} · ${tag} · ${theme}`, note: `${theme} · CURRENT = live app bundle (pre-#69) · BUILT = web/dist with a real event stream · ${SAMPLE}`, theme, desktop: vp === "desktop", w });
    }
  }
  fs.writeFileSync(path.join(OUT, "checks.json"), JSON.stringify(meta, null, 1));
  console.log("problems:", JSON.stringify(meta.filter((m) => m.overflow > 0 || !m.topFits)));
  await b.close();
  server.close();
  process.exit(0);
})();
