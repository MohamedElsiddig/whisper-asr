// Capture the self-contained sheet at 2560 and 390, light and dark.
// node edit-sheet.cjs -> review-out/p38-editing/sheet-<vp>-<theme>.png
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");
const OUT = path.resolve(__dirname, "../review-out/p38-editing");
const SHEET = "file://" + path.resolve(__dirname, "../mockups/p38-editing.html");
fs.mkdirSync(OUT, { recursive: true });
const VP = { desktop: { width: 1300, height: 1200 }, phone: { width: 390, height: 844 } };
const ONLY = process.env.ONLY || "";

(async () => {
  const b = await chromium.launch();
  for (const [vp, size] of Object.entries(VP)) {
    if (ONLY && !ONLY.split(",").includes(vp)) continue;
    for (const theme of ["light", "dark"]) {
      const ctx = await b.newContext({ viewport: size, deviceScaleFactor: 2 });
      const p = await ctx.newPage();
      p.on("pageerror", (e) => console.log("!!", e.message));
      await p.goto(SHEET + "?theme=" + theme, { waitUntil: "load" });
      await p.waitForTimeout(1800);
      const h = await p.evaluate(() => Math.ceil(document.documentElement.scrollHeight));
      console.log(vp, theme, "page height", h);
      await p.screenshot({ path: `${OUT}/sheet-${vp === "desktop" ? "" : vp + "-"}${theme}.png`, fullPage: true });
      console.log(`${OUT}/sheet-${vp === "desktop" ? "" : vp + "-"}${theme}.png`);
      await p.close();
      await ctx.close();
    }
  }
  await b.close();
})();
