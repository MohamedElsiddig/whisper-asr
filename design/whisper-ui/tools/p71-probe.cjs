/**
 * #71 System overhaul — probe (READ-ONLY against the live app). p52-lib's guard aborts every non-GET and stubs
 * /api/providers/{id}/models and /test. Full-page shots of each System tab + measurements for the audit.
 *   tools/run.sh p71-probe.cjs    (THEME=dark for dark)
 */
const { chromium, fs, path, ROOT, VP, wait, open } = require("./p52-lib.cjs");
const OUT = path.join(ROOT, "review-out/p71/probe");
fs.mkdirSync(OUT, { recursive: true });
const TABS = ["machine", "dictionary", "text", "storage", "connections"];
const theme = process.env.THEME || "light";
(async () => {
  const b = await chromium.launch();
  const meta = {};
  for (const vp of (process.env.ONLY ? [process.env.ONLY] : ["desktop", "phone"])) for (const t of TABS) {
    const { ctx, p } = await open(b, theme, vp, `#/system?tab=${t}`);
    await wait(p, 1200);
    const m = await p.evaluate(() => {
      const panel = [...document.querySelectorAll(".stpanel")].find((x) => !x.hidden);
      const cards = panel ? [...panel.querySelectorAll("section.card, .card")].filter((c) => !c.parentElement.closest(".card")) : [];
      const btns = panel ? [...panel.querySelectorAll("button, a.btn, select, input:not([type=hidden])")].filter((e) => e.offsetParent) : [];
      const small = btns.filter((e) => { const r = e.getBoundingClientRect(); return r.height > 0 && r.height < (innerWidth < 700 ? 40 : 30); });
      const subs = panel ? panel.querySelectorAll(".sub, .hint, .note").length : 0;
      return {
        pageH: document.documentElement.scrollHeight, sw: document.documentElement.scrollWidth,
        tabsH: document.querySelector(".sttabs")?.getBoundingClientRect().height,
        cards: cards.map((c) => { const r = c.getBoundingClientRect(); return { h2: c.querySelector("h2,h3")?.textContent.trim().slice(0, 50), w: Math.round(r.width), h: Math.round(r.height), btns: c.querySelectorAll("button").length, primary: c.querySelectorAll(".btn.primary").length }; }),
        controls: btns.length, small: small.length,
        smallEx: small.slice(0, 8).map((e) => `${e.tagName}.${e.className}:${Math.round(e.getBoundingClientRect().height)}:${(e.textContent || e.getAttribute("aria-label") || "").trim().slice(0, 24)}`),
        hints: subs,
        pills: panel ? [...new Set([...panel.querySelectorAll(".pill, .status, .badge, .chip, .tag")].map((e) => e.className))].slice(0, 30) : [],
        btnClasses: panel ? [...new Set([...panel.querySelectorAll("button")].map((e) => e.className))].slice(0, 40) : [],
      };
    });
    meta[`${vp}-${t}`] = m;
    const full = await p.evaluate(() => { let mx = document.documentElement.scrollHeight; document.querySelectorAll("*").forEach((e) => { if (e.clientHeight > innerHeight * 0.6 && e.scrollHeight > e.clientHeight + 4 && /auto|scroll/.test(getComputedStyle(e).overflowY)) mx = Math.max(mx, e.scrollHeight + e.getBoundingClientRect().top); }); return Math.ceil(mx); });
    m.fullH = full;
    await p.setViewportSize({ width: VP[vp].width, height: Math.min(full + 20, 9000) });
    await wait(p, 600);
    await p.screenshot({ path: path.join(OUT, `${vp}-${t}-${theme}.png`), fullPage: true, scale: "css" });
    console.log(vp, t, m.pageH, m.cards.length, "small", m.small);
    await ctx.close();
  }
  fs.writeFileSync(path.join(OUT, `measure-${theme}.json`), JSON.stringify(meta, null, 1));
  await b.close();
})();
