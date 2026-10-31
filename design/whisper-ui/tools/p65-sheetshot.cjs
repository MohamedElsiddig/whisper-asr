// Screenshot the #65 sheet (light + dark) to check it renders: tools/run.sh p65-sheetshot.cjs
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const path = require("path");
const ROOT = path.resolve(__dirname, "..");
(async () => {
  const b = await chromium.launch();
  const p = await b.newPage({ viewport: { width: 1760, height: 1000 } });
  await p.goto("file://" + path.join(ROOT, "mockups/p65-tts-engine-choice.html"));
  await p.waitForTimeout(2500);
  await p.screenshot({ path: path.join(ROOT, "review-out/p65-tts-engine-choice/65-sheet-light.png"), fullPage: true });
  await p.click("#tg"); await p.waitForTimeout(800);
  await p.screenshot({ path: path.join(ROOT, "review-out/p65-tts-engine-choice/65-sheet-dark.png"), fullPage: true });
  await b.close();
})();
