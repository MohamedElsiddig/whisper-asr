/**
 * #65 QA against a THROWAWAY app container (never :9000): APP_PORT=9065 tools/run.sh qa65-real.cjs
 * Writes go to the real backend. Only GET /api/wyoming, /api/tts/models and /api/workers are decorated so this Mac
 * looks like a host whose GPU worker has LFM3-Audio (mode "gpu"/"absent"); mode "mac" uses the server as is.
 * Provider routes are stubbed (no keys used). Prints a PASS/FAIL line per check and every write with its status.
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const APP = `http://host.docker.internal:${process.env.APP_PORT || 9065}`;
if (/:9000$/.test(APP)) throw new Error("never run against the live app");
const NOW = "2026-10-30T10:00:00+00:00";
let fails = 0;
const ok = (c, m, extra = "") => { if (!c) fails++; console.log(`${c ? "PASS" : "FAIL"} ${m}${extra ? " :: " + extra : ""}`); };
const writes = [];

async function stub(ctx, mode, empty) {
  await ctx.route("**/api/providers/**", (r) => r.fulfill({ status: 200, contentType: "application/json", body: '{"models":[]}' }));
  const json = async (r) => (await r.fetch()).json();
  await ctx.route(/\/api\/wyoming(\?.*)?$/, async (r) => {
    if (r.request().method() !== "GET") return r.fallback();
    const j = await json(r);
    if (empty) j.listeners = [];
    if (mode !== "mac") j.engines.tts.lfm3 = { available: true, worker_id: "gpu-laptop", model_present: mode === "gpu", loaded: false, vram_mb: 3300, reason: null };
    r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(j) });
  });
  if (mode === "mac") return;
  await ctx.route(/\/api\/tts\/models(\?.*)?$/, async (r) => {
    if (r.request().method() !== "GET") return r.fallback();
    const j = await json(r);
    const m = j.models.find((x) => x.engine === "lfm3");
    Object.assign(m, { host: "gpu-laptop", size_bytes: 2417083104, state: mode === "gpu" ? "present" : "absent", reason: null, download: null,
      engine_state: { ready: mode === "gpu", reason: mode === "gpu" ? null : "model_missing" } });
    r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(j) });
  });
  await ctx.route(/\/api\/workers(\?.*)?$/, async (r) => {
    if (r.request().method() !== "GET") return r.fallback();
    const j = await json(r);
    j.workers.push({ id: "gpu-laptop", name: "gpu-laptop", kind: "openai", url: "http://192.168.1.50:9000", has_token: false, token_hint: null, model: null, is_default: false, enabled: true, builtin: false, status: "ready", device: "[sample]", model_line: "[sample]", latency_ms: 12, last_seen_at: NOW, error: null, models_capable: true, models: [] });
    r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(j) });
  });
}

async function open(b, mode, vp = { width: 2560, height: 1440 }, empty = false) {
  const ctx = await b.newContext({ viewport: vp });
  await stub(ctx, mode, empty);
  ctx.on("requestfinished", async (req) => {
    const m = req.method();
    if (m === "GET" || m === "HEAD" || m === "OPTIONS") return;
    const res = await req.response();
    writes.push({ mode, m, url: req.url().replace(APP, ""), status: res?.status(), body: req.postData(), resp: res && res.status() >= 400 ? await res.text().catch(() => "") : "" });
  });
  const p = await ctx.newPage();
  p.on("pageerror", (e) => { fails++; console.log("FAIL pageerror", e.message); });
  await p.goto(APP + "/#/system?tab=connections", { waitUntil: "load" });
  await p.locator("#ha-card").waitFor({ timeout: 20000 }); await p.waitForTimeout(1500);
  return { ctx, p };
}
const lastWrite = () => writes[writes.length - 1];
const form = (p) => p.locator("form.ha-form");
const engineGroup = (p) => form(p).getByRole("radiogroup", { name: "Engine" });
const voiceNames = async (p) => form(p).locator(".tts-voices label").evaluateAll((ls) => ls.map((l) => l.textContent));
const checkedVoice = async (p) => form(p).locator(".tts-voices label").evaluateAll((ls) => ls.filter((l) => l.querySelector("input").checked).map((l) => l.querySelector("b").textContent)[0]);
const checkedEngine = async (p) => (await engineGroup(p).count()) ? engineGroup(p).locator("label").evaluateAll((ls) => ls.filter((l) => l.querySelector("input").checked).map((l) => l.querySelector("b").textContent)[0]) : "(read-only)";
async function save(p, label) {
  const n = writes.length;
  await form(p).getByRole("button", { name: /^(Save|Add listener)$/ }).click();
  await p.waitForTimeout(1200);
  const w = writes.slice(n);
  const err = await form(p).count() ? await form(p).locator(".err, [role=alert]").allTextContents() : [];
  ok(w.every((x) => x.status < 400) && (await form(p).count()) === 0, `${label} saved`, JSON.stringify(w.map((x) => [x.m, x.status, x.body, x.resp])) + (err.length ? " formErr=" + err.join("|") : ""));
  return w;
}
const server = async (p, name) => (await (await p.request.get(APP + "/api/wyoming")).json()).listeners.find((l) => l.name === name);
const edit = async (p, name) => { await p.getByRole("button", { name: new RegExp(`Edit ${name.replace(/[()]/g, "\\$&")}`) }).first().click(); await form(p).waitFor(); await p.waitForTimeout(300); };
const lang = (p, l) => form(p).getByRole("button", { name: l, exact: true }).click();
const pickEngine = (p, e) => engineGroup(p).getByRole("radio", { name: new RegExp(e) }).check();
const addAllow = (p) => form(p).getByLabel("Add an address").fill("192.168.1.60");

(async () => {
  const b = await chromium.launch();
  // ---------- GPU host with LFM3 present ----------
  let { ctx, p } = await open(b, "gpu");
  const pres = await p.locator(".ha-pre button").allTextContents();
  ok(pres.some((t) => /LFM3-Audio \(Female\) :10315/.test(t)), "65d: Speak EN (LFM3) preset listed", pres.join(" | "));
  ok(pres.findIndex((t) => /:10315/.test(t)) === pres.findIndex((t) => /:10314/.test(t)) + 1, "65d: preset order 10314 → 10315");

  await p.getByRole("button", { name: /LFM3-Audio \(Female\) :10315/ }).click();
  await form(p).waitFor();
  ok((await checkedEngine(p)) === "LFM3-Audio", "preset EN LFM3: engine LFM3", await checkedEngine(p));
  const vn = await voiceNames(p);
  ok(vn.length === 2 && vn.every((t) => /en_/.test(t)), "preset EN LFM3: 2 English voices", vn.join(" | "));
  ok(/Female/.test(await checkedVoice(p)), "preset EN LFM3: Female chosen");
  await addAllow(p);
  let w = await save(p, "create Speak EN (LFM3)");
  let s = await server(p, "Speak EN (LFM3)");
  ok(s && s.engine === "lfm3" && s.language === "en" && s.voice === "en_female", "server row EN LFM3", JSON.stringify(s && [s.engine, s.language, s.voice, s.model]));

  // presets show only while there are no listeners: Speak AR via Add listener → STT Arabic → Text-to-speech
  await p.locator("#ha-card").getByRole("button", { name: "Add listener", exact: true }).first().click();
  await form(p).waitFor();
  await lang(p, "Arabic");
  await form(p).getByRole("button", { name: "Text-to-speech" }).click();
  await form(p).locator("input").first().fill("Speak AR");
  await form(p).locator("input.mono").first().fill("10316");
  ok((await checkedEngine(p)) === "(read-only)", "preset AR: one engine, read-only line");
  const av = await voiceNames(p);
  ok(av.length === 2 && av.every((t) => /ar_/.test(t)), "preset AR: 2 Arabic voices", av.join(" | "));
  const line = await form(p).locator(".tts-eng").textContent();
  ok(!/2417/.test(line) && /3\.3 GB/.test(line), "AR line shows GPU GB not disk MB", line);
  await addAllow(p);
  await save(p, "create Speak AR");

  // Arabic LFM3 → English (Paradee) → save
  await edit(p, "Speak AR");
  await lang(p, "English");
  ok(/^Paradee/.test(await checkedEngine(p)), "edit AR→EN: engine back to Paradee", await checkedEngine(p));
  ok((await voiceNames(p)).length === 4 && /Heart/.test(await checkedVoice(p)), "edit AR→EN: 4 Paradee voices, Heart", (await voiceNames(p)).join("|"));
  await save(p, "PATCH AR→EN Paradee");
  s = await server(p, "Speak AR");
  ok(s.engine === "paradee" && s.language === "en" && s.voice === "af_heart", "server: AR row now EN Paradee", JSON.stringify([s.engine, s.language, s.voice, s.model]));
  // and back to Arabic
  await edit(p, "Speak AR");
  await lang(p, "Arabic");
  ok((await voiceNames(p)).every((t) => /ar_/.test(t)), "edit EN→AR: Arabic voices only");
  await save(p, "PATCH EN→AR");
  s = await server(p, "Speak AR");
  ok(s.engine === "lfm3" && s.language === "ar" && s.voice === "ar_female", "server: back to AR LFM3", JSON.stringify([s.engine, s.language, s.voice, s.model]));
  // Arabic → English, then LFM3, pick Male
  await edit(p, "Speak AR");
  await lang(p, "English");
  await pickEngine(p, "LFM3-Audio");
  ok((await voiceNames(p)).every((t) => /en_/.test(t)), "AR→EN→LFM3: English LFM3 voices");
  await form(p).locator(".tts-voices label", { hasText: "en_male" }).locator("input").check();
  await save(p, "PATCH AR→EN LFM3 male");
  s = await server(p, "Speak AR");
  ok(s.engine === "lfm3" && s.language === "en" && s.voice === "en_male", "server: AR row now EN LFM3 en_male", JSON.stringify([s.engine, s.language, s.voice]));
  // en LFM3 male → Arabic (language-only change on the same engine)
  await edit(p, "Speak AR");
  ok((await checkedEngine(p)) === "LFM3-Audio" && /Male/.test(await checkedVoice(p)), "re-open: LFM3 + Male", `${await checkedEngine(p)} ${await checkedVoice(p)}`);
  await lang(p, "Arabic");
  await save(p, "PATCH EN LFM3 → AR (same engine)");
  s = await server(p, "Speak AR");
  ok(s.engine === "lfm3" && s.language === "ar" && /^ar_/.test(s.voice), "server: AR again", JSON.stringify([s.engine, s.language, s.voice]));

  // Paradee ↔ LFM3 while editing Speak EN (LFM3)
  await edit(p, "Speak EN (LFM3)");
  await pickEngine(p, "Paradee");
  await pickEngine(p, "LFM3-Audio");
  await pickEngine(p, "Paradee");
  await form(p).locator(".tts-voices label", { hasText: "bm_fable" }).locator("input").check();
  await save(p, "PATCH LFM3→Paradee(Fable)");
  s = await server(p, "Speak EN (LFM3)");
  ok(s.engine === "paradee" && s.voice === "bm_fable" && s.model === "paradee-8m-v1.2", "server: Paradee Fable", JSON.stringify([s.engine, s.voice, s.model]));
  await edit(p, "Speak EN (LFM3)");
  await pickEngine(p, "LFM3-Audio");
  ok(/Female/.test(await checkedVoice(p)), "Paradee→LFM3: voice reset to Female");
  await save(p, "PATCH Paradee→LFM3");
  s = await server(p, "Speak EN (LFM3)");
  ok(s.engine === "lfm3" && s.voice === "en_female" && s.model === "lfm3-audio-2b-q8", "server: LFM3 en_female", JSON.stringify([s.engine, s.voice, s.model]));
  // switch engine away and back without saving the middle: an unchanged save
  await edit(p, "Speak EN (LFM3)");
  await form(p).locator(".tts-voices label", { hasText: "en_male" }).locator("input").check();
  await pickEngine(p, "Paradee");
  await pickEngine(p, "LFM3-Audio");
  w = await save(p, "PATCH LFM3 male→Paradee→LFM3");
  s = await server(p, "Speak EN (LFM3)");
  ok(s.engine === "lfm3" && s.voice === "en_female", "server after round trip: en_female (reset)", JSON.stringify([s.engine, s.voice]));
  // untouched save sends nothing
  const n0 = writes.length;
  await edit(p, "Speak EN (LFM3)");
  await form(p).getByRole("button", { name: "Save" }).click();
  await p.waitForTimeout(800);
  ok(writes.length === n0, "untouched edit sends no PATCH", JSON.stringify(writes.slice(n0)));
  // phone width
  await ctx.close();
  ({ ctx, p } = await open(b, "gpu", { width: 390, height: 844 }, true));
  await p.getByRole("button", { name: /LFM3-Audio \(Female\) :10315/ }).click();
  await form(p).waitFor();
  const sw = await p.evaluate(() => document.documentElement.scrollWidth);
  ok(sw === 390, "390 px: scrollWidth 390 with EN LFM3 form", String(sw));
  await ctx.close();

  // ---------- GPU host, LFM3 not downloaded ----------
  ({ ctx, p } = await open(b, "absent", undefined, true));
  await p.getByRole("button", { name: /LFM3-Audio \(Female\) :10315/ }).click();
  await form(p).waitFor();
  const amb = await engineGroup(p).locator(".amb").allTextContents();
  ok(amb.includes("Not downloaded yet"), "absent: amber Not downloaded yet", amb.join("|"));
  const n1 = writes.length;
  const dl = [];
  p.on("request", (r) => { if (/download/i.test(r.url())) dl.push(r.method() + " " + r.url()); });
  await form(p).getByRole("button", { name: "Download in Voices" }).click();
  await p.waitForTimeout(1500);
  ok(dl.filter((x) => !x.startsWith("GET")).length === 0 && writes.length === n1, "Download in Voices starts no download", JSON.stringify(dl.concat(writes.slice(n1).map((x) => x.m + " " + x.url))));
  ok(/models|voices/i.test(p.url()) || (await p.getByText(/Voices/).count()) > 0, "Download in Voices navigates to models", p.url());
  await ctx.close();

  // ---------- this Mac as is (LFM3 unavailable) ----------
  ({ ctx, p } = await open(b, "mac", undefined, true));
  const mp = await p.locator(".ha-pre button").allTextContents();
  ok(!mp.some((t) => /LFM3/.test(t)), "Mac: LFM3 presets hidden", mp.join(" | "));
  await p.getByRole("button", { name: /Speak · English · Paradee/ }).click();
  await form(p).waitFor();
  const lfm = engineGroup(p).getByRole("radio", { name: /LFM3-Audio/ });
  ok(await lfm.isDisabled(), "Mac: LFM3 card disabled");
  ok((await engineGroup(p).textContent()).includes("Runs on the Linux GPU worker — not available here"), "Mac: reason shown");
  await form(p).getByRole("button", { name: "Cancel" }).click().catch(() => {});
  await p.waitForTimeout(300);
  await ctx.close();
  ({ ctx, p } = await open(b, "mac"));
  // edit the stored English LFM3 listener on the Mac
  await edit(p, "Speak EN (LFM3)");
  ok((await checkedEngine(p)) === "LFM3-Audio", "Mac: editing EN LFM3 row keeps LFM3 shown", await checkedEngine(p));
  ok((await voiceNames(p)).every((t) => /en_/.test(t)), "Mac: EN LFM3 row lists English voices", (await voiceNames(p)).join("|"));
  await pickEngine(p, "Paradee");
  await save(p, "Mac PATCH EN LFM3 → Paradee");
  s = await server(p, "Speak EN (LFM3)");
  ok(s.engine === "paradee" && s.voice === "af_heart", "server: Mac switched to Paradee", JSON.stringify([s.engine, s.voice]));
  await ctx.close();
  await b.close();

  console.log("\nWRITES:");
  for (const x of writes) console.log(x.mode, x.m, x.url, x.status, x.body, x.resp);
  console.log(`\n${fails} failure(s), 422s: ${writes.filter((x) => x.status === 422).length}`);
  process.exit(fails ? 1 : 0);
})().catch((e) => { console.log("CRASH", e.stack); process.exit(2); });
