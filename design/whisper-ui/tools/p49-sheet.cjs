/** #49 — render the review sheet itself at 2× (light + dark) into review-out/p49-custom-models/. */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
(async () => {
  const b = await chromium.launch();
  for (const theme of ["light", "dark"]) {
    const ctx = await b.newContext({ viewport: { width: 1200, height: 900 }, deviceScaleFactor: 2 });
    const p = await ctx.newPage();
    p.on("pageerror", (e) => console.log("!! pageerror", e.message));
    await p.goto("file:///work/mockups/p49-custom-models.html?theme=" + theme, { waitUntil: "load" });
    await p.waitForTimeout(500);
    console.log(theme, await p.evaluate(() => document.documentElement.scrollHeight));
    await p.screenshot({ path: `/work/review-out/p49-custom-models/49-sheet-${theme}.png`, fullPage: true });
    await ctx.close();
  }
  await b.close();
})();
