/**
 * #52 — measure + screenshot every page of the REAL console (read-only).
 *   design/whisper-ui/tools/run.sh p52-probe.cjs
 * Writes review-out/p52-structure/raw/<page>-<vp>-<theme>.png and measure.json.
 */
const { chromium, fs, path, OUT, open, wait } = require("./p52-lib.cjs");
const JOB = process.env.JOB || "";
const PAGES = [["transcribe", "#/"], ["job", `#/job/${JOB}`], ["history", "#/history"], ["search", "#/search"], ["system", "#/system?tab=machine"], ["api", "#/api-docs"], ["compare", `#/compare/${JOB}`], ["cleanup", `#/cleanup/${JOB}`]];
(async () => {
  const b = await chromium.launch();
  const res = {};
  for (const vp of ["desktop", "phone"]) for (const theme of (process.env.THEME ? [process.env.THEME] : ["light"])) for (const [name, hash] of PAGES) {
    const { ctx, p } = await open(b, theme, vp, hash);
    const m = await p.evaluate(() => {
      const r = (el) => { const b = el.getBoundingClientRect(); return [Math.round(b.x), Math.round(b.y), Math.round(b.width), Math.round(b.height)]; };
      const vis = (el) => { const b = el.getBoundingClientRect(); const s = getComputedStyle(el); return b.width > 0 && b.height > 0 && s.visibility !== "hidden"; };
      const q = (s) => [...document.querySelectorAll(s)].filter(vis);
      const btnH = {}; q("button, a.btn, [role=tab], select, input:not([type=hidden])").forEach((e) => { const h = Math.round(e.getBoundingClientRect().height); btnH[h] = (btnH[h] || 0) + 1; });
      const small = q("button, a, [role=tab], select, input[type=checkbox], input:not([type=hidden])").filter((e) => { const b = e.getBoundingClientRect(); return b.height < 32 || b.width < 24; }).slice(0, 40).map((e) => [e.tagName, (e.innerText || e.getAttribute("aria-label") || e.className || "").toString().trim().slice(0, 40), r(e)]);
      const cards = q(".card").map((c) => { const h = c.querySelector(".ch h2, .ch h3, h2, h3"); const s = getComputedStyle(c); return [(h?.innerText || c.className).slice(0, 40), r(c), s.borderRadius, c.querySelector(".ch") ? getComputedStyle(c.querySelector(".ch")).minHeight : "-"]; });
      const heads = q("h1,h2,h3").map((h) => [h.tagName, h.innerText.slice(0, 40), getComputedStyle(h).fontSize, getComputedStyle(h).fontWeight]);
      const primaries = q(".btn.primary").map((e) => [e.innerText.trim().slice(0, 30), r(e)]);
      const empties = q(".empty, .emptycard, [class*=empty]").map((e) => [e.className.toString().slice(0, 40), (e.innerText || "").replace(/\s+/g, " ").slice(0, 90), r(e)]);
      const over = q("body *").filter((e) => e.getBoundingClientRect().right > innerWidth + 1).slice(0, 15).map((e) => [e.tagName, e.className.toString().slice(0, 30), (e.innerText || "").slice(0, 30), r(e)]);
      return { scrollW: document.documentElement.scrollWidth, clientW: document.documentElement.clientWidth, docH: document.documentElement.scrollHeight, nav: q(".nav a, .mtabs a").map((a) => [a.innerText, r(a)]), mtabs: q(".mtabs").map(r), btnH, small, smallCount: small.length, cards, heads, primaries, empties, over };
    });
    res[`${name}-${vp}-${theme}`] = m;
    await p.screenshot({ path: path.join(OUT, "raw", `${name}-${vp}-${theme}.png`), fullPage: vp === "phone" });
    if (vp === "desktop") await p.screenshot({ path: path.join(OUT, "raw", `${name}-${vp}-${theme}-full.png`), fullPage: true });
    await ctx.close();
    console.log(name, vp, theme, "scrollW", m.scrollW, "small", m.smallCount);
  }
  fs.writeFileSync(path.join(OUT, "measure.json"), JSON.stringify(res, null, 1));
  await b.close();
})();
