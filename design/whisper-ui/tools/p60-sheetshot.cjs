// Screenshot the #60 HTML sheet (file://, no network) in both themes; also checks phone frames for overflow.
const { chromium, path, ROOT, wait } = require("./p52-lib.cjs");
(async () => {
  const b = await chromium.launch();
  for (const t of ["light", "dark"]) {
    const p = await b.newPage({ viewport: { width: 2560, height: 1440 }, deviceScaleFactor: 1 });
    await p.goto("file://" + path.join(ROOT, "mockups/p60-tts.html") + "?theme=" + t);
    await p.evaluate(() => document.fonts.ready); await wait(p, 500);
    const over = await p.evaluate(() => [...document.querySelectorAll(".fr.p .stpanel")].map((e) => e.scrollWidth - e.clientWidth).filter((x) => x > 1).length);
    console.log(t, "phone frames overflowing:", over);
    await p.screenshot({ path: path.join(ROOT, `review-out/p60-tts/sheet-${t}.png`), fullPage: true });
    await p.close();
  }
  await b.close();
})();
