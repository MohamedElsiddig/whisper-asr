/**
 * #51 quick look at the other System tabs, to see what a lone card looks like today
 * (so the Dictionary / Wording panels reuse an existing layout instead of inventing one).
 *   APP_PORT=8010 design/whisper-ui/tools/run.sh p51-look.cjs
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");
const APP = process.env.APP_URL || `http://host.docker.internal:${process.env.APP_PORT || 8010}`;
const OUT = path.resolve(__dirname, "../review-out/p51-system-tabs");
fs.mkdirSync(OUT, { recursive: true });
const wait = (p, ms) => p.waitForTimeout(ms);
(async () => {
  const b = await chromium.launch();
  const ctx = await b.newContext({ viewport: { width: 2560, height: 1440 }, deviceScaleFactor: 2, colorScheme: "light" });
  await ctx.addInitScript(() => { try { localStorage.setItem("theme", "light"); } catch {} });
  const p = await ctx.newPage();
  await p.goto(APP + "/#/system?tab=storage", { waitUntil: "load", timeout: 30000 });
  await wait(p, 2500);
  const info = await p.evaluate(() => {
    const r = (el) => { const b = el.getBoundingClientRect(); return { x: Math.round(b.x), w: Math.round(b.width), h: Math.round(b.height) }; };
    return {
      grid: (() => { const g = document.querySelector(".stpanel:not([hidden])"); const cs = getComputedStyle(g); return { cols: cs.gridTemplateColumns, w: r(g).w }; })(),
      cards: [...document.querySelectorAll(".stpanel:not([hidden]) > *")].map((c) => ({ tag: c.className, ...r(c) })),
    };
  });
  console.log("storage", JSON.stringify(info, null, 1));
  await p.screenshot({ path: path.join(OUT, "probe-storage-desktop-light.png") });
  for (const tab of ["docs", "workers", "machine"]) {
    await p.click(`#sttab-${tab}`);
    await wait(p, 600);
    const i2 = await p.evaluate(() => [...document.querySelectorAll(".stpanel:not([hidden]) > *")].map((c) => { const b = c.getBoundingClientRect(); return { cls: String(c.className).slice(0, 40), x: Math.round(b.x), w: Math.round(b.width) }; }));
    console.log(tab, JSON.stringify(i2));
    await p.screenshot({ path: path.join(OUT, `probe-${tab}-desktop-light.png`) });
  }
  await b.close();
})();
