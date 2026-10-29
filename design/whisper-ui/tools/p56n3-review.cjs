/**
 * #56n3 / #56n4 — review captures (design only, READ-ONLY against the live app at :9000).
 *   tools/run.sh p56n3-review.cjs     ONLY=56n3,56n4 to limit
 * Guard from p52-lib: non-GET aborted, provider /models + /test stubbed (owner keys never used).
 * 56n3: LEFT = approved 56n injected on the real Connections page, RIGHT = 56n3 (only the 29 Oct changes differ).
 * 56n4: LEFT = the REAL Wording card, RIGHT = the same card + the LM Studio token row injected.
 * Outputs: review-out/p56-home-assistant/56n3/. Element crops at 2560×1440 (2×) and 390×844 (2×), plus full 2560×1440 frames.
 */
const { chromium, fs, path, ROOT, wait, open } = require("./p52-lib.cjs");
const OUT = path.join(ROOT, "review-out/p56-home-assistant/56n3");
fs.mkdirSync(OUT, { recursive: true });
const JS = { ha: fs.readFileSync(path.join(ROOT, "changes/56-home-assistant.js"), "utf8"), w: fs.readFileSync(path.join(ROOT, "changes/56n4-wording-token.js"), "utf8") };
const ONLY = (process.env.ONLY || "").split(",").filter(Boolean);

const mask = (p) => p.evaluate(() => {
  const re = /\/Users\/[^/\s"']+/g;
  const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let n; (n = w.nextNode());) if (re.test(n.nodeValue)) n.nodeValue = n.nodeValue.replace(re, "/Users/<name>");
});

async function apply(p, js, state) {
  if (state == null) return;
  await p.evaluate((o) => { window.__S52 = o; window.__S52_APPLIED = false; }, { state });
  await p.addScriptTag({ content: JS[js] });
  await p.waitForFunction(() => window.__S52_APPLIED === true, null, { timeout: 10000 });
  await wait(p, 350);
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

const S_HA = "Proxy data is [sample]: HA 192.168.1.60, laptop 192.168.1.50 / gpu-laptop, port 10320, sample key and turns. Real app at :9000, read-only.";
const S_W = "LEFT is the real Wording card (app at :9000, read-only); the token row on the right is injected, token value is [sample].";
const CH = [
  { id: "56n3", slug: "proxy-updated", js: "ha", hash: "#/system", sel: "#p56-proxy", L: "proxy", R: "proxy3", note: S_HA,
    t: "Conversation proxy · updated after the LM Studio API review", ll: "CURRENT · approved 56n", rl: "NEW · 56n3 (5 changes, see table)" },
  { id: "56n3b", slug: "proxy-token-refused", js: "ha", hash: "#/system", sel: "#p56-proxy", L: "proxy3", R: "proxy3-err", note: S_HA,
    t: "Conversation proxy · LM Studio refused the token (401)", ll: "CURRENT · 56n3", rl: "NEW · red line + Open Wording; token line says refused" },
  { id: "56n4", slug: "wording-token", js: "w", hash: "#/system?tab=text", sel: "#tmcard", L: null, R: "set", note: S_W,
    t: "Wording · optional LM Studio token (shared by Clean up and the proxy)", ll: "CURRENT · real app", rl: "NEW · LM Studio token row (masked, Save / Clear) [sample]" },
  { id: "56n4b", slug: "wording-token-refused", js: "w", hash: "#/system?tab=text", sel: "#tmcard", L: "set", R: "err", note: S_W,
    t: "Wording · LM Studio refused the token (401)", ll: "CURRENT · 56n4 token saved", rl: "NEW · field red + one line where to check it" },
  { id: "56n4c", slug: "wording-token-unset", js: "w", hash: "#/system?tab=text", sel: "#tmcard", L: null, R: "unset", note: S_W,
    t: "Wording · LM Studio token not set (default)", ll: "CURRENT · real app", rl: "NEW · empty field “Not set”, Save disabled, no Clear" },
];

async function shot(b, theme, vp, c, state) {
  const { ctx, p } = await open(b, theme, vp, c.hash);
  await mask(p);
  await apply(p, c.js, state);
  await mask(p);
  const bottom = await p.evaluate((s) => { const e = document.querySelector(s); if (!e) return 0; const r = e.getBoundingClientRect(); return r.y + r.height + (document.querySelector("main, .main")?.scrollTop || 0); }, c.sel);
  const H = vp === "desktop" ? 1440 : 844;
  let full = null;
  if (vp === "desktop") {
    // full 2560×1440 frame with the card scrolled into view
    await p.evaluate((s) => document.querySelector(s)?.scrollIntoView({ block: "end" }), c.sel); await wait(p, 250);
    full = (await p.screenshot()).toString("base64");
    await p.evaluate(() => { window.scrollTo(0, 0); document.querySelectorAll("main, .main").forEach((m) => (m.scrollTop = 0)); });
  }
  if (bottom + 40 > H) { await p.setViewportSize({ width: vp === "desktop" ? 2560 : 390, height: Math.ceil(bottom + 40) }); await wait(p, 400); }
  const el = await p.$(c.sel);
  const box = await el.boundingBox();
  const pad = 12;
  const vw = vp === "desktop" ? 2560 : 390;
  const crop = (await p.screenshot({ clip: { x: Math.max(0, box.x - pad), y: Math.max(0, box.y - pad), width: Math.min(vw, box.width + 2 * pad), height: box.height + 2 * pad } })).toString("base64");
  const meta = await p.evaluate(() => ({ scrollW: document.documentElement.scrollWidth, clientW: document.documentElement.clientWidth }));
  await ctx.close();
  return { crop, full, meta };
}

(async () => {
  const b = await chromium.launch();
  const meta = {};
  for (const c of CH) {
    if (ONLY.length && !ONLY.includes(c.id)) continue;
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
  fs.writeFileSync(path.join(OUT, "measure.json"), JSON.stringify(meta, null, 1));
  await b.close();
})();
