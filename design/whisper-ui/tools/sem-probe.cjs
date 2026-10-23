// Probe #41: geometry + contrast for the spec (no screenshots). Docker only.
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");
const APP = process.env.APP_URL || `http://host.docker.internal:${process.env.APP_PORT || 8010}`;
const ROOT = path.resolve(__dirname, "..");
const I35 = fs.readFileSync(path.join(ROOT, "changes/35-search.js"), "utf8");
const I41 = fs.readFileSync(path.join(ROOT, "changes/41-semantic.js"), "utf8");
const VP = { desktop: { width: 2560, height: 1440 }, phone: { width: 390, height: 844 } };

function contrast() {
  const parse = (c) => c.match(/(\d+(?:\.\d+)?)/g).map(Number);
  const lum = (rgb) => {
    const [r, g, b] = rgb.map((v) => { const s = v / 255; return s <= 0.03928 ? s / 12.92 : Math.pow((s + 0.055) / 1.055, 2.4); });
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  };
  const ratio = (a, b) => { const [l1, l2] = [lum(parse(a)), lum(parse(b))].sort((x, y) => y - x); return Math.round(((l1 + 0.05) / (l2 + 0.05)) * 100) / 100; };
  const bgOf = (el) => { let n = el; while (n && n !== document.documentElement) { const c = getComputedStyle(n).backgroundColor; if (c && !/rgba?\(0, 0, 0, 0\)/.test(c)) return c; n = n.parentElement; } return getComputedStyle(document.body).backgroundColor; };
  const out = {};
  for (const [k, sel] of [["mkWord", ".mk.word"], ["mkSem", ".mk.sem"], ["idx", "#p-search .idx"], ["snote", "#p-search .snote"], ["smeta", "#p-search .smeta"], ["sneedP", "#p-search .sneed p"], ["rowSpan", "#p-search .idxpanel .row span"], ["rowB", "#p-search .idxpanel .row b"]]) {
    const el = document.querySelector(sel);
    if (el) out[k] = { fg: getComputedStyle(el).color, bg: bgOf(el), ratio: ratio(getComputedStyle(el).color, bgOf(el)) };
  }
  return out;
}

(async () => {
  const b = await chromium.launch();
  const res = {};
  for (const theme of ["light", "dark"]) {
    for (const vp of ["desktop", "phone"]) {
      const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 1 });
      await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch (e) {} }, theme);
      const p = await ctx.newPage();
      await p.goto(APP + "/#/history", { waitUntil: "load" });
      await p.waitForTimeout(2200);
      await p.evaluate((o) => { window.__S = o; window.__S35_APPLIED = false; }, { entry: "nav", state: "results", q: "when will we start hiring" });
      await p.addScriptTag({ content: I35 });
      await p.waitForFunction(() => window.__S35_APPLIED === true, null, { timeout: 15000 });
      await p.waitForTimeout(900);
      await p.evaluate((o) => { window.__M = o; window.__M41_APPLIED = false; }, { on: true, index: "ready", data: "mixed" });
      await p.addScriptTag({ content: I41 });
      await p.waitForFunction(() => window.__M41_APPLIED === true, null, { timeout: 15000 });
      await p.waitForTimeout(500);
      res[`${vp}-${theme}`] = await p.evaluate(() => {
        const g = (s) => { const e = document.querySelector(s); if (!e) return null; const r = e.getBoundingClientRect(); return { w: Math.round(r.width), h: Math.round(r.height) }; };
        const snip = document.querySelector("#p-search .snip");
        return {
          mean: g("#p-search .sbar .mean"), note: g("#p-search .snote"), idx: g("#p-search .idx"),
          snip: g("#p-search .snip"), mk: g("#p-search .mk"), card: g("#p-search .card"), need: g("#p-search .sneed"),
          cols: snip ? getComputedStyle(snip).gridTemplateColumns : null,
          scrollW: document.documentElement.scrollWidth,
          pageW: Math.round(document.querySelector("#p-search").getBoundingClientRect().width),
        };
      });
      res[`${vp}-${theme}`].contrast = await p.evaluate(contrast);
      await ctx.close();
    }
  }
  fs.writeFileSync(path.join(ROOT, "review-out/p38-semantic/probe.json"), JSON.stringify(res, null, 2));
  console.log(JSON.stringify(res, null, 1));
  await b.close();
})();
