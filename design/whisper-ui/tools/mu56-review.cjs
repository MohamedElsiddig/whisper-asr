/**
 * MU56 built-UI review: #56 Home Assistant (Wyoming) + #56m tabs + #60 text-to-speech, as built in web/.
 * READ-ONLY against the live app: p52-lib's guard aborts every non-GET request and stubs the provider /models and
 * /test routes, so nothing is written and the owner's provider keys are never used. The only non-GET answers are
 * the Test stubs below, fulfilled in the browser — they never reach the app.
 *
 *   CURRENT  = the live app (APP_URL, default host.docker.internal:9000).
 *   NEW      = the new web build in a Vite dev container (argv[2], its bridge IP) proxying /api to the live app.
 *   APPROVED = the approved prototypes (changes/56-home-assistant.js + 60-tts.js + 56m-system-tabs.js) injected on
 *              the live page, for the card comparisons (CURRENT has no Connections tab: see 00-tabs).
 *
 *   tools/run.sh mu56-review.cjs http://172.17.0.2:5173 [state,state…]
 * Listener / network data on the NEW side is [sample] (route-stubbed GETs): HA 192.168.1.60, host 192.168.1.50.
 */
const { chromium, fs, path, ROOT, VP, wait, guard } = require("./p52-lib.cjs");

const CUR = process.env.APP_URL || "http://host.docker.internal:9000";
const NEW = process.argv[2] || "http://172.17.0.2:5173";
const ONLY = (process.argv[3] || process.env.ONLY || "").split(",").filter(Boolean);
const OUT = path.join(ROOT, "review-out/mu56-built");
fs.mkdirSync(OUT, { recursive: true });
const J = (f) => fs.readFileSync(path.join(ROOT, "changes", f), "utf8");

const mask = (p) => p.evaluate(() => {
  const re = /\/Users\/[^/\s"']+/g;
  const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let n; (n = w.nextNode());) if (re.test(n.nodeValue)) n.nodeValue = n.nodeValue.replace(re, "/Users/<name>");
});

// ---------- [sample] data (docs/API-CONTRACT.md shapes) ----------
const HA = "192.168.1.60";
const ago = (s) => new Date(Date.now() - s * 1000).toISOString();
const PRESETS = [
  { key: "assist_en", type: "stt", name: "Assist EN", port: 10310, language: "en", engine: "whisper", model: "turbo", voice: null, available: true },
  { key: "assist_ar", type: "stt", name: "Assist AR", port: 10312, language: "ar", engine: "whisper", model: "large-v3", voice: null, available: true },
  { key: "speak_en", type: "tts", name: "Speak EN", port: 10314, language: "en", engine: "paradee", model: "paradee-8m-v1.2", voice: "af_heart", available: true },
  { key: "speak_ar", type: "tts", name: "Speak AR", port: 10316, language: "ar", engine: "lfm3", model: "lfm3-audio-2b-q8", voice: "ar_female", available: true },
];
const L = (o) => ({ id: "l1", type: "stt", name: "Assist EN", enabled: true, port: 10310, language: "en", engine: "whisper", model: "turbo", worker_id: null, fallback_model: null, voice: null, allow: [HA], allow_any: false, keep_in_history: false, vocabulary: true, state: "listening", reason: null, recent: [], engine_state: null, denied: 0, last_denied: null, ...o });
const EN = L({ recent: [
  { at: ago(120), peer: HA, audio_sec: 2.1, language: "en", engine: "whisper", model: "turbo", worker: null, fallback_from: null, latency_ms: 380, outcome: "ok", chars: 25, heard: "turn on the kitchen light", gpu: null },
  { at: ago(150), peer: HA, audio_sec: 3.4, language: "en", engine: "whisper", model: "turbo", worker: null, fallback_from: null, latency_ms: 640, outcome: "ok", chars: 27, heard: "set a timer for ten minutes", gpu: null },
  { at: ago(400), peer: HA, audio_sec: 1.6, language: "en", engine: "whisper", model: "turbo", worker: null, fallback_from: null, latency_ms: null, outcome: "busy", chars: 0, heard: null, gpu: null },
], denied: 1, last_denied: { at: ago(600), peer: "192.168.1.70" } });
const AR = L({ id: "l2", name: "Assist AR", port: 10312, language: "ar", model: "large-v3", recent: [{ at: ago(840), peer: HA, audio_sec: 2.8, language: "ar", engine: "whisper", model: "large-v3", worker: null, fallback_from: null, latency_ms: 640, outcome: "ok", chars: 20, heard: "شغّل ضوء المطبخ", gpu: null }] });
const SP = L({ id: "t1", type: "tts", name: "Speak EN", port: 10314, engine: "paradee", model: "paradee-8m-v1.2", voice: "af_heart", vocabulary: false, engine_state: { ready: true, reason: null }, recent: [
  { at: ago(60), peer: HA, chars: 38, voice: "af_heart", voice_source: "default", parts: 1, audio_sec: 2.4, gen_ms: 160, first_audio_ms: 120, engine: "paradee", outcome: "ok" },
  { at: ago(90), peer: HA, chars: 1240, voice: "af_heart", voice_source: "default", parts: 9, audio_sec: 74, gen_ms: 5100, first_audio_ms: 150, engine: "paradee", outcome: "ok" },
  { at: ago(500), peer: HA, chars: 64, voice: "bm_fable", voice_source: "ha", parts: 1, audio_sec: 3.9, gen_ms: 270, first_audio_ms: 130, engine: "paradee", outcome: "ok" },
] });
const ENG = { tts: { paradee: { available: true, model_present: true, companion_up: true, loaded: true }, lfm3: { available: true, worker_id: "w", model_present: true, loaded: false, vram_mb: 3300, reason: null } } };
const OV = (o) => ({ bind: "192.168.1.50", ports: { from: 10310, to: 10319 }, published: true, peer_visible: true, platform: "linux", warnings: [], limits: { max_listeners: 8 }, reserved_ports: [1234, 9000, 9001, 10200, 10201, 10320, 10400], presets: PRESETS, listeners: [EN, AR, SP], engines: ENG, ...o });
const ADDR = [
  { address: "192.168.1.50", iface: "wlan0", kind: "wifi", usable: true, reason: null, recommended: true },
  { address: "192.168.1.70", iface: "enp3s0", kind: "ethernet", usable: true, reason: null, recommended: false },
  { address: "172.17.0.1", iface: "docker0", kind: "docker", usable: false, reason: "docker", recommended: false },
  { address: "100.64.0.10", iface: "tun0", kind: "vpn", usable: false, reason: "vpn", recommended: false },
];
const NET = (o) => ({ state: "lan", bind: "192.168.1.50", ports: { from: 10310, to: 10319 }, published: true, platform: "linux", peer_visible: true, helper: { online: true }, addresses: ADDR, default_ports: { from: 10310, to: 10319 }, reserved_ports: [], warnings: [], jobs_running: 0, action: null, pending: null, last_applied: { id: "a0", bind: "192.168.1.50", ports: { from: 10310, to: 10319 }, at: ago(3600) }, ...o });
const PARADEE = { id: "paradee-8m-v1.2", engine: "paradee", label: "Paradee", languages: ["en"], runs_on: "cpu", host: "app", size_bytes: 8463946, vram_mb: 0, licence: "Apache-2.0", licence_url: null, repo: "sahilmahendrakar/Paradee-8M-v1.2", revision: "ed2934d4df8a4fd891e29584c5e1104649409765",
  voices: [["af_heart", "American English — female", true], ["am_puck", "American English — male", false], ["bm_fable", "British English — male", false], ["bf_isabella", "British English — female", false]].map(([name, label, d]) => ({ name, label, description: label, languages: ["en"], default: d })),
  state: "present", reason: null, download: null, used_by: [{ id: "t1", name: "Speak EN", enabled: true }], engine_state: { ready: true, reason: null } };
const TTSM = { models: [PARADEE], sample: { en: "Hello, I'm your Home Assistant voice. The kitchen light is on.", ar: "" } };

// ---------- states ----------
// stubs: url glob → body (GET only); post: url glob → body (fulfilled in the browser, never sent)
const STATES = {
  empty: { note: "live data from :9000 (no listeners; network API not deployed yet → disabled with its reason)", stubs: {}, ap: ["empty"] },
  panel: { note: "[sample] helper addresses; MW3 stubbed", stubs: { "**/api/wyoming": OV({ bind: "127.0.0.1", listeners: [] }), "**/api/wyoming/network": NET({ state: "local", bind: "127.0.0.1" }) }, click: ["Let Home Assistant reach this machine…"], ap: ["net-panel"] },
  progress: { note: "[sample] apply in progress (restart step)", stubs: { "**/api/wyoming": OV({ bind: "127.0.0.1", listeners: [] }), "**/api/wyoming/network": NET({ state: "applying", bind: "127.0.0.1", action: { id: "a1", action: "wyoming_network", status: "running", steps: [{ key: "save", label: "Saving settings", status: "done" }, { key: "restart", label: "Restarting the app", status: "running" }, { key: "check", label: "Checking the ports", status: "pending" }], error: null, code: null, params: { mode: "lan", bind: "192.168.1.50", ports: { from: 10310, to: 10319 } } } }) }, ap: ["net-progress"] },
  list: { note: "[sample] three listeners on 192.168.1.50 + the proxy card (coming soon)", stubs: { "**/api/wyoming": OV({}), "**/api/wyoming/network": NET({}), "**/api/tts/models": TTSM }, ap: ["list", "list"] },
  "form-stt": { note: "[sample] Add listener → speech-to-text", stubs: { "**/api/wyoming": OV({}), "**/api/wyoming/network": NET({}), "**/api/tts/models": TTSM }, click: ["Add listener"], ap: ["form"] },
  "form-tts": { note: "[sample] Speak preset → text-to-speech, voice cards (60c option A)", stubs: { "**/api/wyoming": OV({ listeners: [] }), "**/api/wyoming/network": NET({}), "**/api/tts/models": TTSM }, click: ["Speak · English · Paradee (Heart) :10314"], ap: ["list", "voices"] },
  errors: { note: "[sample] refused (no allowlist) · port in use · voice missing · any address", stubs: { "**/api/wyoming": OV({ warnings: ["needs_allowlist:l1", "lan_open:l2"], listeners: [L({ state: "error", reason: "needs_allowlist", allow: [], last_denied: { at: ago(300), peer: HA } }), { ...AR, allow: [], allow_any: true }, L({ id: "l3", name: "Office", port: 10316, state: "error", reason: "port_in_use" }), { ...SP, engine_state: { ready: false, reason: "model_missing" } }] }), "**/api/wyoming/network": NET({}), "**/api/tts/models": TTSM }, ap: ["errors", "errors"] },
  details: { note: "[sample] Details open on Assist EN and Speak EN", stubs: { "**/api/wyoming": OV({}), "**/api/wyoming/network": NET({}), "**/api/tts/models": TTSM }, click: ["Details for Assist EN", "Details for Speak EN"], ap: ["requests", "requests"] },
  test: { note: "[sample] Test on both rows (answers stubbed in the browser)", stubs: { "**/api/wyoming": OV({}), "**/api/wyoming/network": NET({}), "**/api/tts/models": TTSM },
    post: { "**/api/wyoming/listeners/l1/test": { info_ok: true, languages: ["en"], transcript_ok: true, latency_ms: 412, error: null }, "**/api/wyoming/listeners/t1/test": { kind: "tts", info_ok: true, program: "Speak EN", voices: [], voice: "af_heart", parts: 1, audio_sec: 3.4, gen_ms: 210, first_audio_ms: 120, ok: true, error: null, audio_url: "/api/wyoming/listeners/t1/test.wav" } },
    clickAll: "Test", ap: ["test", "test"] },
  mac: { note: "[sample] Mac app with network access on (56k)", stubs: { "**/api/wyoming": OV({ platform: "darwin", peer_visible: false, warnings: ["mac_peer_hidden"] }), "**/api/wyoming/network": NET({ platform: "darwin", peer_visible: false, warnings: ["mac_peer_hidden"] }), "**/api/tts/models": TTSM }, ap: ["mac"] },
};

async function open(b, base, theme, vp, hash, st = {}) {
  const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, colorScheme: theme });
  await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch {} }, theme);
  await guard(ctx);
  for (const [pattern, body] of Object.entries(st.stubs || {})) {
    await ctx.route(pattern, (r) => (r.request().method() === "GET" ? r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(body) }) : r.abort()));
  }
  for (const [pattern, body] of Object.entries(st.post || {})) {
    await ctx.route(pattern, (r) => r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(body) }));
  }
  const p = await ctx.newPage();
  for (let i = 0; i < 3; i++) {
    try { await p.goto(base + "/" + hash, { waitUntil: "load", timeout: 30000 }); break; }
    catch (e) { if (i === 2) throw e; await wait(p, 1500); }
  }
  await wait(p, 2600);
  return { ctx, p };
}
async function injectAll(p, files, o) {
  for (const f of files) {
    await p.evaluate((x) => { window.__S52 = x; window.__S52_APPLIED = false; }, o);
    await p.addScriptTag({ content: J(f) });
    await p.waitForFunction(() => window.__S52_APPLIED === true, null, { timeout: 15000 }).catch(() => console.log("!! inject", f));
  }
  await wait(p, 500);
}
const shotEl = async (p, sel) => {
  const el = await p.$(sel);
  if (!el) { console.log("!! no", sel); return (await p.screenshot()).toString("base64"); }
  return (await el.screenshot()).toString("base64");
};
const top = (p) => p.evaluate(() => { document.querySelectorAll(".main, main").forEach((m) => (m.scrollTop = 0)); window.scrollTo(0, 0); });
const measure = (p) => p.evaluate(() => ({ scrollW: document.documentElement.scrollWidth, innerW: window.innerWidth }));

async function pair(b, out, left, right, { title, note, ll, rl, theme, w = 2400 }) {
  const p = await b.newPage({ viewport: { width: w, height: 800 }, deviceScaleFactor: 1 });
  const bg = theme === "dark" ? "#05080d" : "#0f172a";
  await p.setContent(`<body style="margin:0;background:${bg};font:600 24px system-ui;color:#fff;padding:24px">
    <div style="font-size:30px;margin-bottom:6px">${title}</div><div style="font:400 19px system-ui;color:#cbd5e1;margin-bottom:18px">${note}</div>
    <div style="display:flex;gap:36px;align-items:flex-start">
    <div style="flex:1;min-width:0"><div style="margin-bottom:10px">${ll}</div><img style="width:100%;border-radius:8px;border:1px solid #334155" src="data:image/png;base64,${left}"></div>
    <div style="flex:1;min-width:0"><div style="margin-bottom:10px;color:#93c5fd">${rl}</div><img style="width:100%;border-radius:8px;border:1px solid #334155" src="data:image/png;base64,${right}"></div></div></body>`);
  await wait(p, 300);
  await p.screenshot({ path: path.join(OUT, out), fullPage: true });
  await p.close();
  console.log("wrote", out);
}

(async () => {
  const b = await chromium.launch();
  const M = {};
  const want = (k) => !ONLY.length || ONLY.includes(k);
  for (const theme of ["light", "dark"]) {
    for (const vp of ["desktop", "phone"]) {
      const size = vp === "desktop" ? "2560×1440" : "390×844";
      // 00 · tabs (56m option A + 56a): CURRENT live System landing vs NEW
      if (want("tabs")) {
        const c = await open(b, CUR, theme, vp, "#/system");
        await mask(c.p);
        const L1 = (await c.p.screenshot()).toString("base64");
        await c.ctx.close();
        const n = await open(b, NEW, theme, vp, "#/system");
        await mask(n.p);
        const R1 = (await n.p.screenshot()).toString("base64");
        M[`tabs-${vp}-${theme}`] = await measure(n.p);
        await n.ctx.close();
        await pair(b, `00-tabs-${vp}-${theme}.png`, L1, R1, { title: `56m option A + 56a · System landing · ${size} · ${theme}`, note: "CURRENT: 6 tabs, no Connections. NEW: Machines & models (This machine + Workers & models, with section headings) · Dictionary · Text & documents · Storage & access · Connections. Live data, read-only.", ll: "CURRENT · live :9000", rl: "NEW · built (web/)", theme });
      }
      // 60b · Voices group in Workers & models (live data on both sides)
      if (want("voices")) {
        const c = await open(b, CUR, theme, vp, "#/system?tab=workers");
        await mask(c.p);
        const L1 = await shotEl(c.p, ".models");
        await c.ctx.close();
        const a = await open(b, CUR, theme, vp, "#/system?tab=workers");
        await injectAll(a.p, ["60-tts.js"], { state: "models-dl" });
        await mask(a.p);
        const A1 = await shotEl(a.p, ".models");
        await a.ctx.close();
        const n = await open(b, NEW, theme, vp, "#/system?tab=workers");
        await mask(n.p);
        const R1 = await shotEl(n.p, ".models");
        M[`voices-${vp}-${theme}`] = await measure(n.p);
        await n.ctx.close();
        await pair(b, `60b-voices-${vp}-${theme}.png`, L1, R1, { title: `60b · Workers & models → Models → Voices · ${size} · ${theme}`, note: "Live data from :9000 on both sides (Paradee not downloaded yet; LFM3-Audio needs the Linux GPU worker on this Mac). Read-only.", ll: "CURRENT · live :9000", rl: "NEW · built (web/)", theme });
        await pair(b, `60b-voices-approved-${vp}-${theme}.png`, A1, R1, { title: `60b · APPROVED vs NEW · ${size} · ${theme}`, note: "APPROVED = changes/60-tts.js 'models-dl' on the live page ([sample]); NEW = built, live data.", ll: "APPROVED · prototype", rl: "NEW · built (web/)", theme });
      }
      for (const [k, st] of Object.entries(STATES)) {
        if (!want(k)) continue;
        // APPROVED: the prototypes injected on the live System page
        const a = await open(b, CUR, theme, vp, "#/system");
        await injectAll(a.p, ["56-home-assistant.js"], { state: st.ap[0], mac: k === "mac" });
        if (st.ap[1]) await injectAll(a.p, ["60-tts.js"], { state: st.ap[1] });
        await top(a.p);
        await mask(a.p);
        const A1 = await shotEl(a.p, "#stpanel-connections");
        await a.ctx.close();
        // NEW: the built card, stubbed GETs
        const n = await open(b, NEW, theme, vp, "#/system?tab=connections", st);
        await n.p.waitForSelector("#ha-card", { timeout: 15000 }).catch(() => console.log("!! no #ha-card", k));
        for (const name of st.click || []) {
          const btn = n.p.getByRole("button", { name, exact: true }).first();
          await btn.click({ timeout: 5000 }).catch((e) => console.log("!! click", name, e.message.split("\n")[0]));
          await wait(n.p, 500);
        }
        if (st.clickAll) {
          const all = await n.p.getByRole("button", { name: st.clickAll, exact: true }).all();
          for (const x of all) await x.click().catch(() => {});
          await wait(n.p, 900);
        }
        await wait(n.p, 600);
        await top(n.p);
        await mask(n.p);
        const R1 = await shotEl(n.p, "#stpanel-connections");
        M[`${k}-${vp}-${theme}`] = await measure(n.p);
        await n.ctx.close();
        await pair(b, `56-${k}-${vp}-${theme}.png`, A1, R1, { title: `#56/#60 · Connections · ${k} · ${size} · ${theme}`, note: `${st.note}. CURRENT has no Connections tab (see 00-tabs). Read-only: provider routes stubbed, non-GET aborted.`, ll: "APPROVED · prototype on the live page", rl: "NEW · built (web/)", theme });
      }
    }
  }
  fs.writeFileSync(path.join(OUT, "measure.json"), JSON.stringify(M, null, 1));
  const wide = Object.entries(M).filter(([, m]) => m.scrollW > m.innerW);
  console.log("sideways scroll:", wide.length ? wide : "none");
  await b.close();
})();
