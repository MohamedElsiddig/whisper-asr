// screenshot the 56n3/56n4 sections of the p56 mockup (sanity check): run.sh p56n3-sheet.cjs
const { chromium } = require(process.env.PLAYWRIGHT || "playwright"); const path = require("path");
const ROOT = path.resolve(__dirname, ".."); const OUT = path.join(ROOT, "review-out/p56-home-assistant/56n3/raw");
(async () => { const b = await chromium.launch();
  for (const t of ["light", "dark"]) { const p = await b.newPage({ viewport: { width: 1600, height: 900 } });
    await p.goto("file://" + path.join(ROOT, "mockups/p56-home-assistant.html") + "?theme=" + t); await p.waitForTimeout(800);
    for (const id of ["s56n3", "s56n3b", "s56n4", "s56n4b"]) { const e = await p.$("#" + id); await e.screenshot({ path: path.join(OUT, `sheet-${id}-${t}.png`) }); }
    await p.close(); }
  await b.close(); console.log("ok"); })();
