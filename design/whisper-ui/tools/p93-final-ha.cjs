/**
 * #93 follow-up — Final = Cohere (Models radios + warning), the HA listener's Cohere card, and (#93-6) Live = Cohere (radios + note, light only), NEW code only.
 * Runs against the Vite mock preview (VITE_MOCK=1, APP_URL), with [sample] worker/settings/listener fixtures routed in.
 * p52-lib's guard stubs /api/providers/* and aborts non-GET writes.  tools/run.sh p93-final-ha.cjs
 */
const { chromium, fs, path, ROOT, VP, wait, guard } = require("./p52-lib.cjs");
const APP = process.env.APP_URL || "http://host.docker.internal:5180";
const OUT = path.join(ROOT, "review-out/p93-cohere");
const row = (id, o = {}) => ({ id, name: id, present: true, loaded: false, size_bytes: 1.6e9, default: id === "large-v3-turbo", engine: "whisper", ...o });
const worker = {
  id: "w1", name: "gpu-laptop", kind: "openai_compatible", url: "http://192.168.1.50:9000/v1", has_token: false, token_hint: null, model: null,
  is_default: true, enabled: true, builtin: false, status: "ready", device: "cuda", model_line: "cuda · large-v3-turbo", latency_ms: 8,
  last_seen_at: null, models_capable: true, available: true, download: null,
  models: [row("large-v3-turbo"), row("large-v3", { size_bytes: 3.09e9 }), row("cohere-transcribe-2", { size_bytes: 2.3e9, downloadable: true })],
};
const wyo = { bind: "127.0.0.1", ports: { from: 10310, to: 10319 }, published: true, peer_visible: true, platform: "linux", warnings: [], limits: { max_listeners: 8 }, reserved_ports: [9000], presets: [], listeners: [], ar_switch: null };
const json = (b) => ({ status: 200, contentType: "application/json", body: JSON.stringify(b) });

async function shot(b, theme, vp, hash, sel, act, out, set = { final_model: "cohere" }) {
  const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, colorScheme: theme });
  await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch {} }, theme);
  await guard(ctx);
  await ctx.route("**/api/workers", (r) => r.fulfill(json({ workers: [worker], routing: { fallback: "next_ready" } })));
  await ctx.route("**/api/settings", async (r) => { const res = await r.fetch(); r.fulfill(json({ ...(await res.json()), ...set })); });
  await ctx.route("**/api/wyoming", (r) => r.fulfill(json(wyo)));
  await ctx.route("**/api/tts/models", (r) => r.fulfill(json({ models: [], sample: { en: "", ar: "" } })));
  const p = await ctx.newPage();
  await p.goto(APP + "/" + hash, { waitUntil: "load", timeout: 30000 });
  await wait(p, 2500);
  if (act) await act(p);
  const el = p.locator(sel).first();
  await el.scrollIntoViewIfNeeded();
  const over = await p.evaluate(() => document.documentElement.scrollWidth - innerWidth);
  await el.screenshot({ path: path.join(OUT, out) });
  console.log("wrote", out, "overflow", over);
  await ctx.close();
}

(async () => {
  await fetch(APP + "/__mock/reset?hm=linux");
  const b = await chromium.launch();
  for (const theme of ["light", "dark"]) for (const vp of ["desktop", "phone"]) {
    await shot(b, theme, vp, "#/system?tab=machine&sec=models", ".models", null, `93-4-final-cohere-${vp}-${theme}.png`);
    await shot(b, theme, vp, "#/system?tab=connections", "internal:role=form[name=/listener/]", async (p) => {
      await p.getByRole("button", { name: "Add listener" }).first().click();
      await wait(p, 600);
      await p.getByRole("radio", { name: /Cohere Transcribe 2/ }).check().catch(() => console.log("!! no Cohere card"));
      await wait(p, 300);
    }, `93-5-ha-cohere-${vp}-${theme}.png`);
  }
  for (const vp of ["desktop", "phone"]) await shot(b, "light", vp, "#/system?tab=machine&sec=models", ".models", null, `93-6-live-cohere-${vp}-light.png`, { live_model: "cohere" });
  await b.close();
})();
