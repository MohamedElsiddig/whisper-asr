// #51 sheet -> review-out/p51-system-tabs/sheet-<theme>.png (2x, full page)
//   design/whisper-ui/tools/run.sh p51-sheet.cjs
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const path = require("path");
const OUT = path.resolve(__dirname, "../review-out/p51-system-tabs");
(async () => {
  const b = await chromium.launch();
  for (const theme of ["light", "dark"]) {
    const ctx = await b.newContext({ viewport: { width: 1380, height: 1200 }, deviceScaleFactor: 2 });
    const p = await ctx.newPage();
    await p.goto("file://" + path.resolve(__dirname, "../mockups/p51-system-tabs.html") + "?theme=" + theme, { waitUntil: "load" });
    await p.waitForTimeout(700);
    await p.screenshot({ path: `${OUT}/sheet-${theme}.png`, fullPage: true });
    console.log(`${OUT}/sheet-${theme}.png`);
    await ctx.close();
  }
  await b.close();
})();
