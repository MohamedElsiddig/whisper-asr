/**
 * #56m fewer System tabs — CURRENT vs options A/B/C on the real System page (READ-ONLY, p52-lib guard).
 *   tools/run.sh p56m-review.cjs
 * Writes review-out/p56-home-assistant/56m-*.png and raw/56m-measure.json (phone strip rows/heights, page heights).
 */
const { chromium, fs, path, ROOT, wait, open } = require("./p52-lib.cjs");
const OUT = path.join(ROOT, "review-out/p56-home-assistant");
const J56 = fs.readFileSync(path.join(ROOT, "changes/56-home-assistant.js"), "utf8");
const J56M = fs.readFileSync(path.join(ROOT, "changes/56m-system-tabs.js"), "utf8");
const NAMES = { A: "A · 5 tabs", B: "B · 4 tabs", C: "C · 3 tabs" };

const mask = (p) => p.evaluate(() => {
  const re = /\/Users\/[^/\s"']+/g;
  const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let n; (n = w.nextNode());) if (re.test(n.nodeValue)) n.nodeValue = n.nodeValue.replace(re, "/Users/<name>");
});
async function run(p, js, o) {
  await p.evaluate((x) => { window.__S52 = x; window.__S52_APPLIED = false; }, o);
  await p.addScriptTag({ content: js });
  await p.waitForFunction(() => window.__S52_APPLIED === true, null, { timeout: 10000 });
}
async function prep(p, opt, openId) {
  if (!opt) return;
  if (opt === "7") { await run(p, J56, { state: "tab" }); return; }
  await run(p, J56, { state: "list" });
  await run(p, J56M, { opt, open: openId });
  await p.evaluate(() => { document.querySelectorAll("main, .main").forEach((m) => (m.scrollTop = 0)); window.scrollTo(0, 0); });
  await mask(p);
  await wait(p, 350);
}
const measure = (p) => p.evaluate(() => {
  const tabs = [...document.querySelectorAll(".sttabs [role=tab]")].filter((t) => t.offsetParent && getComputedStyle(t).display !== "none");
  const rows = new Set(tabs.map((t) => Math.round(t.getBoundingClientRect().top))).size;
  const strip = document.querySelector(".sttabs").getBoundingClientRect();
  const sc = document.querySelector("main.page") || document.scrollingElement;
  return { tabs: tabs.length, rows, stripW: Math.round(strip.width), stripH: Math.round(strip.height), pageH: Math.max(document.scrollingElement.scrollHeight, sc.scrollHeight), scrollW: document.documentElement.scrollWidth };
});

async function pair(b, out, left, right, { title, note, ll, rl, w = 2400, theme, stack = false, dsf = 1 }) {
  const p = await b.newPage({ viewport: { width: w, height: 800 }, deviceScaleFactor: dsf });
  const bg = theme === "dark" ? "#05080d" : "#0f172a";
  await p.setContent(`<body style="margin:0;background:${bg};font:600 24px system-ui;color:#fff;padding:24px">
    <div style="font-size:30px;margin-bottom:6px">${title}</div><div style="font:400 19px system-ui;color:#cbd5e1;margin-bottom:18px">${note}</div>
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
  const M = {};
  for (const theme of ["light", "dark"]) {
    const NOTE = `${theme} · real System page at :9000, read-only; cards are the shipped ones, only the tab strip and panel grouping change. Connections card = #56 [sample].`;
    // phone strip comparison: CURRENT 6 · +Connections 7 · A · B · C
    const strips = [];
    for (const [label, opt] of [["CURRENT · 6 tabs", null], ["#56 only · 7 tabs", "7"], [NAMES.A, "A"], [NAMES.B, "B"], [NAMES.C, "C"]]) {
      const { ctx, p } = await open(b, theme, "phone", "#/system");
      await mask(p); await prep(p, opt);
      const m = await measure(p); M[`phone-${opt || "current"}`] = m;
      const r = await p.evaluate(() => document.querySelector(".stbar").getBoundingClientRect().toJSON());
      strips.push([`${label} · ${m.rows} rows · ${m.stripH} px`, (await p.screenshot({ clip: { x: 0, y: 0, width: 390, height: Math.ceil(r.bottom + 8) } })).toString("base64")]);
      await ctx.close();
    }
    const c = await b.newPage({ viewport: { width: 2200, height: 600 }, deviceScaleFactor: 1 });
    await c.setContent(`<body style="margin:0;background:${theme === "dark" ? "#05080d" : "#0f172a"};color:#fff;font:600 20px system-ui;padding:24px">
      <div style="font-size:28px;margin-bottom:6px">56m · System tab strip at 390×844 (2×) · ${theme}</div><div style="font:400 17px system-ui;color:#cbd5e1;margin-bottom:16px">${NOTE}</div>
      <div style="display:flex;gap:24px;align-items:flex-start">${strips.map(([l, s], i) => `<div style="width:400px"><div style="margin-bottom:8px;${i > 1 ? "color:#93c5fd" : ""}">${l}</div><img style="width:400px;border-radius:8px;border:1px solid #334155" src="data:image/png;base64,${s}"></div>`).join("")}</div></body>`);
    await c.screenshot({ path: path.join(OUT, `56m-phone-strips-${theme}.png`), fullPage: true }); await c.close();
    console.log("wrote", `56m-phone-strips-${theme}.png`);

    for (const opt of ["A", "B", "C"]) {
      for (const vp of ["desktop", "phone"]) {
        const cur = await open(b, theme, vp, "#/system"); await mask(cur.p);
        const L = (await cur.p.screenshot()).toString("base64"); await cur.ctx.close();
        const n = await open(b, theme, vp, "#/system"); await mask(n.p); await prep(n.p, opt);
        M[`${vp}-${opt}-landing`] = await measure(n.p);
        const R = (await n.p.screenshot()).toString("base64"); await n.ctx.close();
        const tag = vp === "desktop" ? "2560×1440" : "390×844";
        await pair(b, `56m-${opt}-landing-${vp}-${theme}.png`, L, R, {
          title: `56m · Option ${NAMES[opt]} · landing (System nav) · ${tag} · ${theme}`, note: NOTE, theme,
          ll: "CURRENT · real app (This machine)", rl: `NEW · ${NAMES[opt]}, first group open`, w: vp === "desktop" ? 2400 : 1000, dsf: vp === "desktop" ? 1 : 2,
        });
      }
    }
    // A: a merged panel with a section heading (Text & documents), desktop
    const cur = await open(b, theme, "desktop", "#/system?tab=text"); await mask(cur.p);
    const L = (await cur.p.screenshot()).toString("base64"); await cur.ctx.close();
    const n = await open(b, theme, "desktop", "#/system?tab=text"); await mask(n.p); await prep(n.p, "A", "text");
    const h = await n.p.evaluate(() => { const s = document.getElementById("sec-docs"); return s ? s.getBoundingClientRect().top : 0; });
    M[`desktop-A-text-secdocs-top`] = Math.round(h);
    const R = (await n.p.screenshot()).toString("base64"); await n.ctx.close();
    await pair(b, `56m-A-text-documents-desktop-${theme}.png`, L, R, { title: `56m · Option A · Text & documents (?tab=text) · 2560×1440 · ${theme}`, note: NOTE + " ?tab=docs opens the same tab at the DOCUMENTS heading.", theme, ll: "CURRENT · real app (Wording)", rl: "NEW · Wording + Documents in one tab" });
  }
  fs.writeFileSync(path.join(OUT, "raw/56m-measure.json"), JSON.stringify(M, null, 1));
  await b.close();
})();
