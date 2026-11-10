// #72 Mac menu facsimile → PNG (2×, light + dark). Static file only, no app.
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const path = require("path");
const ROOT = path.resolve(__dirname, "..");
(async () => {
  const b = await chromium.launch();
  for (const t of ["light", "dark"]) {
    const p = await b.newPage({ viewport: { width: 1960, height: 900 }, deviceScaleFactor: 2 });
    await p.goto("file://" + path.join(ROOT, "mockups/p72-mac-menu.html") + "?theme=" + t);
    await p.waitForTimeout(300);
    await p.screenshot({ path: path.join(ROOT, `review-out/p72/p72-E-mac-recent-dictations-${t}.png`), fullPage: true });
    console.log("wrote", t);
  }
  await b.close();
})();
