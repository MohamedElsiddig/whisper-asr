// Screenshot the #67 sheets (light + dark) to check they render: tools/run.sh p67-sheetshot.cjs
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs"), path = require("path");
const ROOT = path.resolve(__dirname, "..");
(async () => {
  const b = await chromium.launch();
  for (const f of fs.readdirSync(path.join(ROOT, "mockups")).filter((x) => /^p67-cloud-.*\.html$/.test(x))) {
    const p = await b.newPage({ viewport: { width: 1760, height: 1000 } });
    await p.goto("file://" + path.join(ROOT, "mockups", f));
    await p.waitForTimeout(2500);
    const n = f.replace(/\.html$/, "");
    await p.screenshot({ path: path.join(ROOT, `review-out/p67-cloud/sheet-${n}-light.png`), fullPage: true });
    await p.click("#tg"); await p.waitForTimeout(800);
    await p.screenshot({ path: path.join(ROOT, `review-out/p67-cloud/sheet-${n}-dark.png`), fullPage: true });
    await p.close();
    console.log("sheet", n);
  }
  await b.close();
})();
