/**
 * Render the design sheets (#47, #48) to PNG for the review pane. No app, no backend: the sheets are
 * self-contained HTML. 2× pixels, light + dark (the sheet follows prefers-color-scheme).
 *
 *   design/whisper-ui/tools/run.sh sheet-shot.cjs p47-registry p48-whisper-remove
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");

const ROOT = path.resolve(__dirname, "..");
const OUT = path.join(ROOT, "review-out");

(async () => {
  const names = process.argv.slice(2);
  if (!names.length) {
    console.log("usage: sheet-shot.cjs <sheet-name> [more…]");
    process.exit(1);
  }
  const b = await chromium.launch();
  for (const name of names) {
    const file = path.join(ROOT, "mockups", `${name}.html`);
    if (!fs.existsSync(file)) {
      console.log("!! missing", file);
      continue;
    }
    for (const theme of ["light", "dark"]) {
      const ctx = await b.newContext({ viewport: { width: 1400, height: 1000 }, deviceScaleFactor: 2, colorScheme: theme });
      const p = await ctx.newPage();
      await p.goto("file://" + file, { waitUntil: "load" });
      await p.waitForTimeout(350);
      const out = path.join(OUT, name.replace(/^p(\d+)-/, "p$1-"), `sheet-${theme}.png`);
      fs.mkdirSync(path.dirname(out), { recursive: true });
      await p.screenshot({ path: out, fullPage: true });
      console.log("  " + path.basename(out));
      await ctx.close();
    }
  }
  await b.close();
})();
