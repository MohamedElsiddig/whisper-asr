/** Numbers for the spec: the vocabulary card with and without the suggestions panel, and the pencil hit area. */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");
const APP = process.env.APP_URL || `http://host.docker.internal:${process.env.APP_PORT || 8010}`;
const JOB = process.env.JOB || "<job-id>";
const C39 = fs.readFileSync(path.resolve(__dirname, "../changes/39-edit-line.js"), "utf8");
const C40 = fs.readFileSync(path.resolve(__dirname, "../changes/40-suggestions.js"), "utf8");
const PRE = fs.readFileSync(path.join(__dirname, "pre-edit-sample.js"), "utf8");
const wait = (p, ms) => p.waitForTimeout(ms);
const box = (el) => (el ? { w: Math.round(el.getBoundingClientRect().width), h: Math.round(el.getBoundingClientRect().height) } : null);

(async () => {
  const b = await chromium.launch();
  const out = {};
  for (const [vp, size] of [["desktop", { width: 2560, height: 1440 }], ["phone", { width: 390, height: 844 }]]) {
    // Wording tab
    let ctx = await b.newContext({ viewport: size, deviceScaleFactor: 1 });
    let p = await ctx.newPage();
    await p.goto(`${APP}/#/system?tab=text`, { waitUntil: "load" });
    await wait(p, 2400);
    out[`voc-${vp}-before`] = await p.evaluate((fn) => {
      const c = document.querySelector("section.card.voc");
      const f = new Function("return " + fn)();
      return f(c);
    }, `(c)=>({w:Math.round(c.getBoundingClientRect().width),h:Math.round(c.getBoundingClientRect().height)})`);
    await p.evaluate(() => { window.__G = { state: "few", n: 3 }; });
    await p.addScriptTag({ content: C40 });
    await wait(p, 900);
    out[`voc-${vp}-after`] = await p.evaluate(() => {
      const c = document.querySelector("section.card.voc");
      const s = c.querySelector(".sug");
      const rows = [...c.querySelectorAll(".sug-row")].map((r) => Math.round(r.getBoundingClientRect().height));
      return { w: Math.round(c.getBoundingClientRect().width), h: Math.round(c.getBoundingClientRect().height), panel: s && Math.round(s.getBoundingClientRect().height), rows, scrollW: document.documentElement.scrollWidth };
    });
    await ctx.close();

    // job page: pencil + editor
    ctx = await b.newContext({ viewport: size, deviceScaleFactor: 1 });
    p = await ctx.newPage();
    await p.goto(`${APP}/#/job/${JOB}`, { waitUntil: "load" });
    await wait(p, 2600);
    await p.evaluate(PRE);
    await wait(p, 500);
    await p.evaluate(() => { window.__E = { state: "hover", row: 2 }; });
    await p.addScriptTag({ content: C39 });
    await wait(p, 800);
    out[`line-${vp}-hover`] = await p.evaluate(() => {
      const li = [...document.querySelectorAll(".segs.sample li")].find((x) => x.dataset.e);
      const ed = li.querySelector(".ed");
      const p2 = li.querySelector("p");
      return {
        row: { w: Math.round(li.getBoundingClientRect().width), h: Math.round(li.getBoundingClientRect().height) },
        pencil: { w: Math.round(ed.getBoundingClientRect().width), h: Math.round(ed.getBoundingClientRect().height), opacity: getComputedStyle(ed).opacity },
        cols: getComputedStyle(li).gridTemplateColumns,
        text: { w: Math.round(p2.getBoundingClientRect().width), size: getComputedStyle(p2).fontSize, lh: getComputedStyle(p2).lineHeight },
        scrollW: document.documentElement.scrollWidth,
      };
    });
    await p.goto(`${APP}/#/job/${JOB}`, { waitUntil: "load" });
    await wait(p, 2600);
    await p.evaluate(PRE);
    await wait(p, 500);
    await p.evaluate(() => { window.__E = { state: "editing", row: 2 }; });
    await p.addScriptTag({ content: C39 });
    await wait(p, 900);
    out[`line-${vp}-editing`] = await p.evaluate(() => {
      const ta = document.querySelector(".segs.sample .edf");
      const foot = document.querySelector(".segs.sample .edfoot");
      const btn = document.querySelector(".segs.sample .edfoot .btn.primary");
      return {
        field: { w: Math.round(ta.getBoundingClientRect().width), h: Math.round(ta.getBoundingClientRect().height), size: getComputedStyle(ta).fontSize },
        foot: { h: Math.round(foot.getBoundingClientRect().height) },
        save: { w: Math.round(btn.getBoundingClientRect().width), h: Math.round(btn.getBoundingClientRect().height) },
        row: Math.round(ta.closest("li").getBoundingClientRect().height),
      };
    });
    await ctx.close();
  }
  console.log(JSON.stringify(out, null, 1));
  await b.close();
})();
