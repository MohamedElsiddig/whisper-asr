// Capture the self-contained sheet: node semantic-sheet.cjs -> review-out/p38-semantic/sheet-<theme>.png
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");
const OUT = path.resolve(__dirname, "../review-out/p38-semantic");
fs.mkdirSync(OUT, { recursive: true });
(async () => {
  const b = await chromium.launch();
  for (const theme of ["light", "dark"]) {
    const ctx = await b.newContext({ viewport: { width: 1300, height: 1200 }, deviceScaleFactor: 2 });
    const p = await ctx.newPage();
    await p.goto("file://" + path.resolve(__dirname, "../mockups/p38-semantic.html") + "?theme=" + theme, { waitUntil: "load" });
    await p.waitForTimeout(1600);
    await p.screenshot({ path: `${OUT}/sheet-${theme}.png`, fullPage: true });
    console.log(`${OUT}/sheet-${theme}.png`);
    await p.close();
    await ctx.close();
  }
  await b.close();
})();
