/**
 * #60 Text-to-speech (Paradee) — review captures (design only, READ-ONLY against the live app at :9000).
 *   tools/run.sh p60-review.cjs        ONLY=60a,60c to limit (prefix match)
 * Guard from p52-lib: non-GET aborted, provider /models + /test stubbed (owner keys never used).
 * Every side is the real System page with the APPROVED changes injected first (#56 card + 56m option A tabs, or the #57
 * model rows), so the only difference between LEFT and RIGHT is the #60 change. Outputs: review-out/p60-tts/.
 * Also dumps the approved .models fragment to raw/models-57.html for the sheet (paths masked).
 */
const { chromium, fs, path, ROOT, wait, open } = require("./p52-lib.cjs");
const OUT = path.join(ROOT, "review-out/p60-tts");
fs.mkdirSync(path.join(OUT, "raw"), { recursive: true });
const rd = (f) => fs.readFileSync(path.join(ROOT, "changes", f), "utf8");
const J = { j56: rd("56-home-assistant.js"), j56m: rd("56m-system-tabs.js"), j57: rd("57-english-engines.js"), j60: rd("60-tts.js") };
const ONLY = (process.env.ONLY || "").split(",").filter(Boolean);
const want = (id) => !ONLY.length || ONLY.some((o) => id.startsWith(o));

const mask = (p) => p.evaluate(() => {
  const re = /\/Users\/[^/\s"']+/g;
  const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let n; (n = w.nextNode());) if (re.test(n.nodeValue)) n.nodeValue = n.nodeValue.replace(re, "/Users/<name>");
});
async function run(p, js, o) {
  await p.evaluate((x) => { window.__S52 = x; window.__S52_APPLIED = false; }, o);
  await p.addScriptTag({ content: J[js] });
  await p.waitForFunction(() => window.__S52_APPLIED === true, null, { timeout: 10000 }).catch(() => console.log("!! inject", js, JSON.stringify(o)));
}
// approved base, then the #60 state (null = approved base only)
async function prep(p, c, st) {
  if (c.base === "ha") {
    await run(p, "j56", { state: c.b56 || "list" });
    await run(p, "j56m", { opt: "A", open: "connections" });
  } else {
    await run(p, "j57", { state: "rows" });
    await run(p, "j56", { state: "tab" });
    await run(p, "j56m", { opt: "A", open: "machine" });
  }
  if (st) await run(p, "j60", { state: st });
  await p.evaluate(() => { document.querySelectorAll("main, .main").forEach((m) => (m.scrollTop = 0)); window.scrollTo(0, 0); });
  await mask(p);
  await wait(p, 400);
}

const NOTE_HA = "Approved #56 card (56m option A tabs) injected on the real System page; all HA data [sample]: HA 192.168.1.60, host 192.168.1.50, ports 10310–10319, requests and timings. Real app at :9000, read-only.";
const NOTE_M = "Real Workers & models card with the approved #57 rows injected; Paradee size/licence/voices from its model card, revision hash and states [sample]. Real app at :9000, read-only.";
const HA = { base: "ha", hash: "#/system", sel: "#p56-card", note: NOTE_HA };
const MD = { base: "models", hash: "#/system?tab=workers", sel: ".models", note: NOTE_M };
const CH = [
  { ...HA, id: "60a", slug: "tts-row", L: null, R: "list", t: "Connections · a Text-to-speech listener row", ll: "CURRENT · approved #56 (two speech-to-text listeners)", rl: "NEW · Speak EN :10314 · Paradee (Heart) · CPU, same columns" },
  { ...HA, id: "60a2", slug: "tts-preset", b56: "empty", L: null, R: "empty", t: "Connections · empty card · presets", ll: "CURRENT · approved 56b empty state", rl: "NEW · third preset “Speak · English · Paradee (Heart) :10314”" },
  { ...HA, id: "60a3", slug: "tts-form", L: "list", R: "form", t: "Connections · Add listener → Text-to-speech", ll: "BEFORE · 60a row", rl: "NEW · Kind seg; engine read-only; Arabic disabled “not chosen yet”; no GPU, Dictionary or History" },
  { ...HA, id: "60a4", slug: "tts-howto", L: "list", R: "howto", t: "Connections · Details → Add it in Home Assistant (Text-to-speech)", ll: "BEFORE · 60a row", rl: "NEW · same three steps; step 3 picks Text-to-speech + voice" },
  { ...MD, id: "60b", slug: "paradee-row", L: null, R: "models", t: "Workers & models · Voices group: Paradee + Arabic slot", ll: "CURRENT · real card + approved #57 rows", rl: "NEW · Paradee 8.45 MB · CPU · pinned v1.2 · Remove; “Arabic voice · Not chosen yet”" },
  { ...MD, id: "60b2", slug: "paradee-download", L: "models", R: "models-dl", t: "Workers & models · Paradee not downloaded", ll: "BEFORE · 60b installed", rl: "NEW · not downloaded · Download · 8.45 MB" },
  { ...MD, id: "60b3", slug: "paradee-hash", L: "models", R: "models-err", t: "Workers & models · download didn't match the pinned file", ll: "BEFORE · 60b installed", rl: "NEW · not used + Retry download" },
  { ...HA, id: "60c", slug: "voice-picker", L: "form", R: "voices", t: "Text-to-speech form · voice picker with Play", ll: "BEFORE · 60a3 form (plain select)", rl: "NEW (option A) · four voice cards (accent · gender, UTMOS hint), each with Play" },
  { ...HA, id: "60c2", slug: "voice-playing", L: "voices", R: "voices-playing", t: "Text-to-speech form · a sample playing", ll: "BEFORE · 60c", rl: "NEW · Stop + progress + time on the playing card" },
  { ...HA, id: "60c3", slug: "voice-options", L: "voices", R: "voices-b", t: "Voice picker · option A vs option B", ll: "OPTION A (recommended) · cards + Play each", rl: "OPTION B · select + one Play sample" },
  { ...HA, id: "60c4", slug: "tts-test", L: "list", R: "test", t: "Text-to-speech row · Test", ll: "BEFORE · 60a row", rl: "NEW · Test passed · voice · audio seconds · generation ms · Play" },
  { ...HA, id: "60d", slug: "tts-requests", L: "howto", R: "requests", t: "Text-to-speech row · Last requests", ll: "BEFORE · 60a4 (no requests yet)", rl: "NEW · characters, voice, audio seconds, generation time, result — never the text" },
];

async function shot(b, theme, vp, c, st) {
  const { ctx, p } = await open(b, theme, vp, c.hash);
  await prep(p, c, st);
  const H = vp === "desktop" ? 1440 : 844, vw = vp === "desktop" ? 2560 : 390;
  let full = null;
  if (vp === "desktop") {
    await p.evaluate((s) => { const e = document.querySelector(s); if (!e) return; const r = e.getBoundingClientRect(); if (r.bottom > innerHeight) e.scrollIntoView({ block: r.height > innerHeight - 100 ? "start" : "end" }); }, c.sel);
    await wait(p, 250);
    full = (await p.screenshot()).toString("base64");
    await p.evaluate(() => { window.scrollTo(0, 0); document.querySelectorAll("main, .main").forEach((m) => (m.scrollTop = 0)); });
  }
  const bottom = await p.evaluate((s) => { const e = document.querySelector(s); if (!e) return 0; const r = e.getBoundingClientRect(); return r.y + r.height + window.scrollY; }, c.sel);
  if (bottom + 40 > H) { await p.setViewportSize({ width: vw, height: Math.ceil(bottom + 40) }); await wait(p, 400); }
  const el = await p.$(c.sel);
  if (!el) { console.log("!! no", c.sel, c.id, st); await ctx.close(); return { crop: (await p.screenshot()).toString("base64"), full, meta: {} }; }
  const box = await el.boundingBox();
  const pad = 12;
  const crop = (await p.screenshot({ clip: { x: Math.max(0, box.x - pad), y: Math.max(0, box.y - pad), width: Math.min(vw - Math.max(0, box.x - pad), box.width + 2 * pad), height: box.height + 2 * pad } })).toString("base64");
  const meta = await p.evaluate(() => ({ scrollW: document.documentElement.scrollWidth, clientW: document.documentElement.clientWidth }));
  if (c.base === "models" && st === "models" && vp === "desktop" && theme === "light") {
    const frag = await p.evaluate(() => document.querySelector(".models").outerHTML);
    fs.writeFileSync(path.join(OUT, "raw/models-57.html"), frag.replace(/<div class="p60-g">[\s\S]*$/, "</div>"));
  }
  await ctx.close();
  return { crop, full, meta };
}

async function pair(b, out, left, right, { title, note, ll, rl, w = 2400, theme, stack = false, dsf = 1 }) {
  const p = await b.newPage({ viewport: { width: w, height: 800 }, deviceScaleFactor: dsf });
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

(async () => {
  const b = await chromium.launch();
  const meta = fs.existsSync(path.join(OUT, "raw/measure.json")) ? JSON.parse(fs.readFileSync(path.join(OUT, "raw/measure.json"))) : {};
  for (const c of CH) {
    if (!want(c.id)) continue;
    for (const theme of ["light", "dark"]) {
      const note = `${theme} · ${c.note}`;
      const l = await shot(b, theme, "desktop", c, c.L), r = await shot(b, theme, "desktop", c, c.R);
      await pair(b, `${c.id}-${c.slug}-zoom-${theme}.png`, l.crop, r.crop, { title: `${c.id} · ${c.t} · 2560×1440, 2× crop · ${theme}`, note, ll: c.ll, rl: c.rl, theme, stack: true, dsf: 2, w: 2372 });
      await pair(b, `${c.id}-${c.slug}-desktop-${theme}.png`, l.full, r.full, { title: `${c.id} · ${c.t} · 2560×1440 · ${theme}`, note, ll: c.ll, rl: c.rl, theme });
      const lp = await shot(b, theme, "phone", c, c.L), rp = await shot(b, theme, "phone", c, c.R);
      meta[`${c.id}-${theme}`] = rp.meta;
      await pair(b, `${c.id}-${c.slug}-phone-${theme}.png`, lp.crop, rp.crop, { title: `${c.id} · ${c.t} · 390×844 · ${theme}`, note, ll: c.ll, rl: c.rl, theme, w: 1100, dsf: 2 });
    }
  }
  fs.writeFileSync(path.join(OUT, "raw/measure.json"), JSON.stringify(meta, null, 1));
  await b.close();
})();
