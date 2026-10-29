// Screenshot the #56 HTML sheet (file://, no network) in both themes for the record.
const { chromium, path, ROOT, wait } = require("./p52-lib.cjs");
(async () => {
  const b = await chromium.launch();
  for (const t of ["light", "dark"]) {
    const p = await b.newPage({ viewport: { width: 1800, height: 1200 }, deviceScaleFactor: 1 });
    await p.goto("file://" + path.join(ROOT, "mockups/p56-home-assistant.html") + "?theme=" + t);
    await p.evaluate(() => document.fonts.ready); await wait(p, 500);
    await p.screenshot({ path: path.join(ROOT, `review-out/p56-home-assistant/sheet-${t}.png`), fullPage: true });
    await p.locator("#s56f").screenshot({ path: path.join(ROOT, `review-out/p56-home-assistant/raw/sheet-56f-${t}.png`) });
    await p.close();
  }
  await b.close();
})();
