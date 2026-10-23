// Capture the self-contained sheet: node sys-tabs-sheet.cjs -> review-out/system-tabs/sheet-<theme>.png
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const path = require("path");
const OUT = path.resolve(__dirname, "../review-out/system-tabs");
(async () => {
  const b = await chromium.launch();
  for (const theme of ["light", "dark"]) {
    const p = await (await b.newContext({ viewport: { width: 1300, height: 1200 }, deviceScaleFactor: 2 })).newPage();
    await p.goto("file://" + path.resolve(__dirname, "../mockups/system-tabs.html") + "?theme=" + theme, { waitUntil: "load" });
    await p.waitForTimeout(1200);
    await p.screenshot({ path: `${OUT}/sheet-${theme}.png`, fullPage: true });
    console.log(`${OUT}/sheet-${theme}.png`);
    await p.close();
  }
  await b.close();
})();
