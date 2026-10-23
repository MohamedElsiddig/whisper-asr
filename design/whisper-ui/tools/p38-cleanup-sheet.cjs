/**
 * #37/#38 proposal sheet → PNG (light + dark, desktop + phone), for the record next to the captures.
 *   design/whisper-ui/tools/run.sh p38-cleanup-sheet.cjs
 * The sheet is self-contained (inline CSS, no relative images); fonts come from Google Fonts and fall
 * back to system-ui offline.
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");

const ROOT = path.resolve(__dirname, "..");
const OUT = path.join(ROOT, "review-out/p38-cleanup");
const FILE = "file://" + path.join(ROOT, "mockups/p38-cleanup.html");
fs.mkdirSync(OUT, { recursive: true });

(async () => {
  const b = await chromium.launch();
  for (const theme of ["light", "dark"]) {
    for (const [vp, w, h, dsf] of [["desktop", 1440, 900, 2], ["phone", 390, 844, 2]]) {
      const ctx = await b.newContext({ viewport: { width: w, height: h }, deviceScaleFactor: dsf, colorScheme: theme });
      const p = await ctx.newPage();
      await p.goto(`${FILE}?theme=${theme}`, { waitUntil: "load" });
      await p.waitForTimeout(1200);
      const file = path.join(OUT, `sheet-${vp}-${theme}.png`);
      await p.screenshot({ path: file, fullPage: true });
      const { width, height } = await p.evaluate(() => ({ width: document.documentElement.scrollWidth, height: document.documentElement.scrollHeight }));
      console.log(`${path.basename(file)}  ${width}×${height} css → ${width * dsf}×${height * dsf} px`);
      await ctx.close();
    }
  }
  await b.close();
})();
