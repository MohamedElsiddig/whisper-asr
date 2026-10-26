/**
 * #48 probe — read System → Worker → Models (the Whisper rows) so the prototype can extend them.
 *   APP_PORT=8010 design/whisper-ui/tools/run.sh p48-probe.cjs
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const APP = process.env.APP_URL || `http://host.docker.internal:${process.env.APP_PORT || 8010}`;

(async () => {
  const b = await chromium.launch();
  const ctx = await b.newContext({ viewport: { width: 2560, height: 1440 }, deviceScaleFactor: 2, colorScheme: "light" });
  const p = await ctx.newPage();
  await p.goto(APP + "/#/system?tab=workers", { waitUntil: "load", timeout: 30000 });
  await p.waitForTimeout(2500);
  const info = await p.evaluate(() => {
    const sec = document.querySelector(".models");
    const rows = [...document.querySelectorAll(".models .mrow")];
    const r = (el) => {
      if (!el) return null;
      const x = el.getBoundingClientRect();
      return { w: Math.round(x.width), h: Math.round(x.height), top: Math.round(x.top) };
    };
    return {
      hash: location.hash,
      hasModels: !!sec,
      models: r(sec),
      rows: rows.map((el) => ({
        text: el.innerText.replace(/\n+/g, " | "),
        box: r(el),
        grid: getComputedStyle(el).gridTemplateColumns,
        html: el.innerHTML.slice(0, 700),
      })),
      scroll: { sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth },
    };
  });
  console.log(JSON.stringify(info, null, 2).slice(0, 6000));
  await p.screenshot({ path: "/work/review-out/p48-whisper-remove/probe-worker.png" });
  await b.close();
})();
