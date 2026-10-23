// Capture the self-contained sheet: node link-sheet.cjs -> review-out/p38-import/sheet-<theme>.png
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");
const OUT = path.resolve(__dirname, "../review-out/p38-import");
fs.mkdirSync(OUT, { recursive: true });
(async () => {
  const b = await chromium.launch();
  for (const theme of ["light", "dark"]) {
    const ctx = await b.newContext({ viewport: { width: 1300, height: 1200 }, deviceScaleFactor: 2 });
    const p = await ctx.newPage();
    await p.goto("file://" + path.resolve(__dirname, "../mockups/p38-import.html") + "?theme=" + theme, { waitUntil: "load" });
    await p.waitForTimeout(1600);
    await p.screenshot({ path: `${OUT}/sheet-${theme}.png`, fullPage: true });
    console.log(`${OUT}/sheet-${theme}.png`);
    await p.close();
    await ctx.close();
  }
  await b.close();
})();
