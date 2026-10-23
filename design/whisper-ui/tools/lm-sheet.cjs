// Capture the self-contained sheet: node lm-sheet.cjs  -> review-out/linux-models/sheet-<theme>-<vp>.png
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const path = require("path");
const OUT = path.resolve(__dirname, "../review-out/linux-models");
(async () => {
  const b = await chromium.launch();
  for (const theme of ["light", "dark"]) {
    for (const vp of [{ width: 1280, height: 1400, n: "desktop" }, { width: 390, height: 844, n: "phone" }]) {
      const p = await (await b.newContext({ viewport: { width: vp.width, height: vp.height }, deviceScaleFactor: 2 })).newPage();
      await p.goto("file://" + path.resolve(__dirname, "../mockups/linux-models.html") + "?theme=" + theme, { waitUntil: "load" });
      await p.waitForTimeout(900);
      await p.screenshot({ path: `${OUT}/sheet-${vp.n}-${theme}.png`, fullPage: true });
      console.log(`${OUT}/sheet-${vp.n}-${theme}.png`);
      await p.close();
    }
  }
  await b.close();
})();
