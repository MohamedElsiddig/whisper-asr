/** #57: screenshot the self-contained sheet (light + dark) to check it renders. Local file only. */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const path = require("path");
(async () => {
  const b = await chromium.launch();
  for (const t of ["light", "dark"]) {
    const p = await b.newPage({ viewport: { width: 1600, height: 1000 } });
    await p.goto("file://" + path.resolve(__dirname, "../mockups/p57-english-engines.html") + "?theme=" + t);
    await p.waitForTimeout(1500);
    await p.evaluate((t) => document.querySelectorAll("iframe.ph").forEach((f) => { f.contentDocument.documentElement.dataset.theme = t; f.style.height = f.contentDocument.body.scrollHeight + 24 + "px"; }), t);
    await p.waitForTimeout(300);
    await p.screenshot({ path: path.resolve(__dirname, `../review-out/p57-english-engines/raw/sheet-${t}.png`), fullPage: true });
    await p.close();
  }
  await b.close();
})();
