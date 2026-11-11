// P12 exploration · illustrative. Captures mockups/p12-toolkit-compare.html at 2560x1440, 2x (HD), light + dark:
// overview (both desktops), one image per desktop, and a zoom of every cell. No network, no app needed.
// design/whisper-ui/tools/run.sh p12-shot.cjs
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const path = require("path");
const fs = require("fs");
const html = "file://" + path.resolve(__dirname, "../mockups/p12-toolkit-compare.html");
const out = path.resolve(__dirname, "../review-out/p12");
fs.mkdirSync(out, { recursive: true });
(async () => {
  const b = await chromium.launch();
  for (const scheme of ["light", "dark"]) {
    const ctx = await b.newContext({ viewport: { width: 2560, height: 1440 }, deviceScaleFactor: 2, colorScheme: scheme });
    await ctx.route(/^https?:/, (r) => r.abort());            // self-contained: nothing remote
    const p = await ctx.newPage();
    const dk = scheme === "dark" ? "&dark" : "";
    for (const desk of ["all", "kde", "gnome"]) {
      await p.goto(`${html}?desk=${desk}${dk}`, { waitUntil: "load" });
      await p.evaluate(() => document.fonts.ready);
      await p.waitForTimeout(300);
      const name = desk === "all" ? `p12-toolkit-compare-${scheme}.png` : `p12-toolkit-compare-${desk}-${scheme}.png`;
      await p.screenshot({ path: path.join(out, name), fullPage: true });
      console.log(name);
      if (desk === "all") {
        for (const id of ["kde-gtk3", "kde-adw", "kde-kiri", "gnome-gtk3", "gnome-adw", "gnome-kiri"]) {
          const n = `p12-zoom-${id}-${scheme}.png`;
          await p.locator(`#cell-${id}`).screenshot({ path: path.join(out, n) });
          console.log(n);
        }
      }
    }
    await ctx.close();
  }
  await b.close();
})();
