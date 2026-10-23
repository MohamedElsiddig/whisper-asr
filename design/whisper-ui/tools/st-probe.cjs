// Quick probe: CURRENT System page, desktop + phone, light + dark. Not a deliverable.
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");
const APP = process.env.APP_URL || `http://host.docker.internal:${process.env.APP_PORT || 8010}`;
const OUT = path.resolve(__dirname, "../review-out/system-tabs");
fs.mkdirSync(OUT, { recursive: true });
const VP = { desktop: { width: 2560, height: 1440 }, phone: { width: 390, height: 844 } };
(async () => {
  const b = await chromium.launch();
  for (const theme of ["light", "dark"]) {
    for (const vp of ["desktop", "phone"]) {
      const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, colorScheme: theme });
      await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch {} }, theme);
      const p = await ctx.newPage();
      await p.goto(APP + "/#/system", { waitUntil: "load" });
      await p.waitForTimeout(2600);
      const info = await p.evaluate(() => {
        const g = document.querySelector(".sysgrid");
        return {
          order: [...(g?.children || [])].map((c) => ({ id: c.id || c.querySelector("h2")?.id, cls: c.className, w: Math.round(c.getBoundingClientRect().width), y: Math.round(c.getBoundingClientRect().top + window.scrollY), h: Math.round(c.getBoundingClientRect().height) })),
          docH: document.documentElement.scrollHeight,
          pageH: document.querySelector(".main")?.scrollHeight,
          body: document.body.getAttribute("class"),
          theme: document.documentElement.dataset.theme,
        };
      });
      console.log(vp, theme, JSON.stringify(info, null, 1));
      await p.screenshot({ path: `${OUT}/probe-${vp}-${theme}.png`, fullPage: true });
      await ctx.close();
    }
  }
  await b.close();
})();
