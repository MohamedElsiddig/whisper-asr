// Capture the self-contained sheet: node vocab-sheet.cjs -> review-out/p38-vocabulary/sheet-<theme>.png
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");
const OUT = path.resolve(__dirname, "../review-out/p38-vocabulary");
fs.mkdirSync(OUT, { recursive: true });
(async () => {
  const b = await chromium.launch();
  for (const theme of ["light", "dark"]) {
    const p = await (await b.newContext({ viewport: { width: 1300, height: 1200 }, deviceScaleFactor: 2 })).newPage();
    await p.goto("file://" + path.resolve(__dirname, "../mockups/p38-vocabulary.html") + "?theme=" + theme, { waitUntil: "load" });
    await p.waitForTimeout(1400);
    await p.screenshot({ path: `${OUT}/sheet-${theme}.png`, fullPage: true });
    console.log(`${OUT}/sheet-${theme}.png`);
    await p.close();
  }
  await b.close();
})();
