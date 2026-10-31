/**
 * #65 review captures (spec mockups/p65-tts-engine-choice.md). READ-ONLY against the live app (:9000):
 * p52-lib's guard aborts every non-GET request and stubs the provider routes. GET /api/wyoming, /api/tts/models and
 * /api/workers are fetched from the live app and then given [sample] data (DR-1 preset, an LFM3-Audio row as the
 * gpu-laptop worker reports it, sample listeners), because :9000 is a Mac without LFM3 and has no listeners.
 * CURRENT = the BUILT form/rows (WyomingForm.tsx / HomeAssistant.tsx, deployed) rendering that data.
 *   tools/run.sh p65-review.cjs           → every pair (2560×1440 + 390×844, 2×, light + dark)
 *   ONLY=65a,65b                          → some pairs;  KEEP=1 → also dump NEW snapshots for the sheet
 */
const { chromium, fs, path, APP, ROOT, VP, wait, guard } = require("./p52-lib.cjs");
const OUT = path.join(ROOT, "review-out/p65-tts-engine-choice");
fs.mkdirSync(path.join(OUT, "raw"), { recursive: true });
const ONLY = (process.env.ONLY || "").split(",").filter(Boolean);
const JS = fs.readFileSync(path.join(ROOT, "changes/65-tts-engine-choice.js"), "utf8");

const NOW = "2026-10-30T10:00:00+00:00";
const LFM3_VOICES = [
  { name: "ar_female", label: "Arabic — female", description: "Arabic — female", languages: ["ar"], default: true },
  { name: "ar_male", label: "Arabic — male", description: "Arabic — male", languages: ["ar"], default: false },
  { name: "en_female", label: "English — female", description: "English — female", languages: ["en"], default: false },
  { name: "en_male", label: "English — male", description: "English — male", languages: ["en"], default: false },
];
const PRESET_EN_LFM3 = { key: "speak_en_lfm3", type: "tts", name: "Speak EN (LFM3)", port: 10315, language: "en", engine: "lfm3", model: "lfm3-audio-2b-q8", voice: "en_female", available: true };
function L(id, type, name, port, language, engine, model, voice) {
  return { id, type, name, enabled: true, port, language, engine, model, worker_id: null, fallback_model: null, voice, allow: ["192.168.1.60"], allow_any: false, keep_in_history: false, vocabulary: type === "stt", created_at: NOW, updated_at: NOW, state: "listening", reason: null, info_languages: [language], connections: 0, denied: 0, last_denied: null, refused_cap: 0, closed_lifetime: 0, recent: [], engine_state: type === "tts" ? { ready: true, reason: null } : null };
}
const LISTENERS = [
  L("01SAMPLE0000000000000000A1", "stt", "Assist EN", 10310, "en", "whisper", "turbo", null),
  L("01SAMPLE0000000000000000S1", "tts", "Speak EN", 10314, "en", "paradee", "paradee-8m-v1.2", "af_heart"),
  L("01SAMPLE0000000000000000S2", "tts", "Speak EN (LFM3)", 10315, "en", "lfm3", "lfm3-audio-2b-q8", "en_female"),
  L("01SAMPLE0000000000000000S3", "tts", "Speak AR", 10316, "ar", "lfm3", "lfm3-audio-2b-q8", "ar_female"),
];

/** d = { api: "dr1"|"old", lfm3: "present"|"absent"|"downloading"|"unavailable", listeners: bool } */
async function stub(ctx, d) {
  const json = async (r) => { const res = await r.fetch(); return res.json(); };
  await ctx.route(/\/api\/wyoming(\?.*)?$/, async (r) => {
    if (r.request().method() !== "GET") return r.abort();
    const j = await json(r);
    if (d.api === "dr1" && !j.presets.some((p) => p.key === "speak_en_lfm3")) j.presets.splice(j.presets.findIndex((p) => p.key === "speak_ar"), 0, PRESET_EN_LFM3);
    if (d.lfm3 !== "unavailable") j.engines.tts.lfm3 = { available: true, worker_id: "gpu-laptop", model_present: d.lfm3 === "present", loaded: false, vram_mb: 3300, reason: null };
    j.listeners = d.listeners ? LISTENERS : [];
    r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(j) });
  });
  await ctx.route(/\/api\/tts\/models(\?.*)?$/, async (r) => {
    if (r.request().method() !== "GET") return r.abort();
    const j = await json(r);
    const m = j.models.find((x) => x.engine === "lfm3");
    if (m && d.lfm3 !== "unavailable") {
      Object.assign(m, {
        languages: d.api === "dr1" ? ["ar", "en"] : ["ar"], host: "gpu-laptop", size_bytes: 2417083104,
        voices: d.api === "dr1" ? LFM3_VOICES : LFM3_VOICES.slice(0, 2), state: d.lfm3, reason: null,
        download: d.lfm3 === "downloading" ? { status: "running", bytes: 991000000, total: 2417083104, error: null, started_at: NOW, finished_at: null } : null,
        engine_state: { ready: d.lfm3 === "present", reason: d.lfm3 === "present" ? null : "model_missing" },
      });
    }
    r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(j) });
  });
  await ctx.route(/\/api\/workers(\?.*)?$/, async (r) => {
    if (r.request().method() !== "GET") return r.abort();
    const j = await json(r);
    j.workers.push({ id: "gpu-laptop", name: "gpu-laptop", kind: "openai", url: "http://192.168.1.50:9000", has_token: true, token_hint: "••••0000", model: null, is_default: false, enabled: true, builtin: false, status: "ready", device: "NVIDIA RTX (8 GB) [sample]", model_line: "[sample]", latency_ms: 12, last_seen_at: NOW, error: null, models_capable: true, models: [] });
    r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(j) });
  });
}

async function openPage(b, theme, vp, d) {
  const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, colorScheme: theme });
  await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch {} }, theme);
  await guard(ctx);
  await stub(ctx, d);
  const p = await ctx.newPage();
  for (let i = 0; i < 6; i++) {
    try { await p.goto(APP + "/#/system?tab=connections", { waitUntil: "load", timeout: 30000 }); break; }
    catch (e) { if (i === 5) throw e; await wait(p, 5000); }
  }
  await wait(p, 2600);
  await p.evaluate(() => {
    const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let n; (n = w.nextNode());) if (/\/Users\/[^/\s"']+/.test(n.nodeValue)) n.nodeValue = n.nodeValue.replace(/\/Users\/[^/\s"']+/g, "/Users/you");
  });
  return { ctx, p };
}
async function preset(p, text) {
  const btn = p.locator(".ha-pre button", { hasText: text }).first();
  if (!(await btn.count())) { console.log("!! no preset", text); return; }
  await btn.click();
  await wait(p, 1500);
}
const inj = async (p, o) => { await p.addScriptTag({ content: JS }); await p.evaluate(async (x) => { x.voices = await (await fetch("/api/tts/models")).json(); window.P65.apply(x); }, o); await wait(p, 350); };
const overflow = (p) => p.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
async function shot(p, sel, pad = 12) {
  const clip = await p.evaluate(([s, pd]) => {
    const el = document.querySelector(s); if (!el) return null;
    window.scrollTo(0, 0); document.querySelector("main.page")?.scrollTo?.(0, 0);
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

const DR1 = (lfm3) => ({ api: "dr1", lfm3 });
const EN_LFM3 = { lang: "en", eng: "lfm3", voice: "en_female" };
const EN_PAR = { lang: "en", eng: "paradee", voice: "af_heart" };
const AR_LFM3 = { lang: "ar", eng: "lfm3", voice: "ar_female" };
// [id, caption, data, preset text, base opts (null = built), new opts, selector, note]
const CH = [
  ["65a", "65a · Engine choice: preset Speak EN (LFM3)", DR1("present"), "English · LFM3", null, { steps: "a", ...EN_LFM3, state: "present" }, "form.ha-form",
    "Built form: an English listener is always Paradee, so the LFM3 preset shows Paradee voices with none selected and Save would send engine paradee + voice en_female (422 bad_voice)."],
  ["65a2", "65a · Engine choice: preset Speak EN (Paradee, the default)", DR1("present"), "English · Paradee", null, { steps: "a", ...EN_PAR, state: "present" }, "form.ha-form", "Paradee stays the English default."],
  ["65a3", "65a · This Mac: LFM3-Audio not available here", { api: "dr1", lfm3: "unavailable" }, "English · Paradee", null, { steps: "a", ...EN_PAR, state: "unavailable" }, "form.ha-form", "Real Mac data (no LFM3 on this machine): the LFM3 card is shown greyed with the reason, like Arabic today."],
  ["65b", "65b · Voices filtered by engine + language (English LFM3)", DR1("present"), "English · LFM3", { steps: "a", ...EN_LFM3, state: "present" }, { steps: "ab", ...EN_LFM3, state: "present" }, "form.ha-form", "LEFT is 65a alone: the LFM3 row lists all four voices."],
  ["65b2", "65b · Voices filtered by language (Speak AR)", DR1("present"), "Arabic · LFM3", { steps: "a", ...AR_LFM3, state: "present" }, { steps: "ab", ...AR_LFM3, state: "present" }, "form.ha-form", "Since DR-1 the built Arabic form shows all four LFM3 voices, two of them English (LEFT = built + 65a, which only renames the Arabic engine line)."],
  ["65c", "65c · LFM3-Audio not downloaded (English)", DR1("absent"), "English · LFM3", { steps: "ab", ...EN_LFM3, state: "absent" }, { steps: "abc", ...EN_LFM3, state: "absent" }, "form.ha-form", "Still selectable; the button opens Voices, nothing downloads by itself."],
  ["65c2", "65c · LFM3-Audio downloading (Arabic)", DR1("downloading"), "Arabic · LFM3", { steps: "ab", ...AR_LFM3, state: "downloading" }, { steps: "abc", ...AR_LFM3, state: "downloading" }, "form.ha-form", ""],
  ["65d", "65d · Presets: Speak EN (LFM3) between Speak EN and Speak AR", null, null, null, null, ".ha .sempty", "LEFT: the API as deployed today (4 presets). RIGHT: the DR-1 API (5 presets), same built strip, no UI change."],
  ["65e", "65e · Listener row: LFM3-Audio names its GPU worker", { api: "dr1", lfm3: "present", listeners: true }, null, null, { steps: "e", worker: "gpu-laptop" }, "table.ha-lt", "Sample listeners."],
];
const BASE_NOTE = "System → Connections → Home Assistant on the live app (:9000), built form. [sample]: the LFM3-Audio row and DR-1 preset as gpu-laptop (192.168.1.50) reports them, listeners, HA 192.168.1.60. Read-only.";

async function side(b, theme, vp, ch, which) {
  const [id, , data, pre, base, nw, sel] = ch;
  if (id === "65d") {
    const { ctx, p } = await openPage(b, theme, vp, { api: which === "L" ? "old" : "dr1", lfm3: "present" });
    const s = await shot(p, sel); const ov = await overflow(p); await ctx.close(); return { s, ov };
  }
  const { ctx, p } = await openPage(b, theme, vp, data);
  if (pre) await preset(p, pre);
  const o = which === "L" ? base : nw;
  if (o) await inj(p, o);
  const s = await shot(p, sel);
  const ov = await overflow(p);
  if (process.env.KEEP && which === "R") {
    const html = await p.evaluate((sl) => document.querySelector(sl)?.closest(".ha")?.outerHTML || "", sel);
    fs.writeFileSync(path.join(OUT, `raw/${id}-${vp}-${theme}.html`), html);
  }
  await ctx.close();
  return { s, ov };
}

(async () => {
  const b = await chromium.launch(process.env.CHROME ? { executablePath: process.env.CHROME } : {});
  const log = [];
  for (const theme of ["light", "dark"]) for (const vp of ["desktop", "phone"]) {
    const tag = vp === "desktop" ? "2560×1440" : "390×844";
    for (const ch of CH) {
      if (ONLY.length && !ONLY.includes(ch[0])) continue;
      const Ls = await side(b, theme, vp, ch, "L");
      const Rs = await side(b, theme, vp, ch, "R");
      log.push({ id: ch[0], theme, vp, overflowNew: Rs.ov });
      const ll = ch[4] ? `BASE · built form + ${ch[4].steps.split("").map((x) => "65" + x).join(" + ")}` : "CURRENT · built app";
      await pair(b, `${ch[0]}-zoom-${vp}-${theme}.png`, Ls.s, Rs.s, { title: `${ch[1]} · ${tag} · 2× · ${theme}`, note: `${BASE_NOTE} ${ch[7]}`, ll, rl: ch[0] === "65d" ? "NEW · DR-1 API, same built strip" : "NEW · injected on the real page", theme, w: vp === "desktop" ? 1900 : 1000, stack: vp === "desktop" });
    }
  }
  fs.writeFileSync(path.join(OUT, "raw/overflow.json"), JSON.stringify(log, null, 1));
  console.log("overflow > 0:", JSON.stringify(log.filter((x) => x.overflowNew > 0)));
  await b.close();
})();
