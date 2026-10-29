// #55c Settings directions (macOS + GTK) — renders mockups/p55-settings-variants.html. Design only, no app access.
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const path = require("path");
const ROOT = path.resolve(__dirname, "..");
const OUT = path.join(ROOT, "review-out/p55-mac-dictate");
const URL = "file://" + path.join(ROOT, "mockups/p55-settings-variants.html");
(async () => {
  const b = await chromium.launch();
  for (const theme of ["light", "dark"]) {
    for (const [dsf, shots] of [
      [2, [["#mac", "55c-settings-variants"], ["#gtk", "55c-gtk-settings-variants"], ["#gtkround", "55c-gtk-l1-rounded"]]],
      [4, [["#cur-mac-crop", "55c-crop-current"], ["#d1-crop", "55c-crop-d1-status"], ["#d2-crop", "55c-crop-d2-popover"], ["#d3-crop", "55c-crop-d3-tryit"],
           ["#cur-gtk-crop", "55c-gtk-crop-current"], ["#l1-crop", "55c-gtk-crop-l1-status"], ["#l2-crop", "55c-gtk-crop-l2-panel"], ["#l3-crop", "55c-gtk-crop-l3-tryit"], ["#l1r-crop", "55c-gtk-crop-l1-rounded-group"]]],
    ]) {
      const ctx = await b.newContext({ viewport: { width: 2360, height: 1200 }, deviceScaleFactor: dsf, colorScheme: theme });
      const p = await ctx.newPage();
      await p.goto(URL + "?theme=" + theme, { waitUntil: "load" });
      await p.evaluate(() => document.fonts.ready);
      await p.waitForTimeout(500);
      const h = await p.evaluate(() => document.documentElement.scrollHeight);
      await p.setViewportSize({ width: 2360, height: h });
      await p.waitForTimeout(400);
      for (const [sel, name] of shots) {
        await p.locator(sel).first().screenshot({ path: path.join(OUT, `${name}-${theme}.png`) });
        console.log("wrote", `${name}-${theme}.png`);
      }
      await ctx.close();
    }
  }
  await b.close();
})();
