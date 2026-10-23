/**
 * #35 Search — probe of the real console (no injection). Layout + tokens reference only.
 *   APP_PORT=8010 design/whisper-ui/tools/run.sh search-probe.cjs
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");

const APP = process.env.APP_URL || `http://host.docker.internal:${process.env.APP_PORT || 8010}`;
const ROOT = path.resolve(__dirname, "..");
const OUT = path.join(ROOT, "review-out/p38-search/probe");
fs.mkdirSync(OUT, { recursive: true });
const VP = { desktop: { width: 2560, height: 1440 }, phone: { width: 390, height: 844 } };

(async () => {
  const b = await chromium.launch();
  for (const theme of ["light", "dark"]) {
    for (const vp of ["desktop", "phone"]) {
      for (const [name, hash] of [["transcribe", "/#/"], ["history", "/#/history"], ["system", "/#/system"]]) {
        const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, colorScheme: theme });
        await ctx.addInitScript((t) => {
          try { localStorage.setItem("theme", t); localStorage.removeItem("system.tab"); } catch (e) {}
        }, theme);
        const p = await ctx.newPage();
        await p.goto(APP + hash, { waitUntil: "load", timeout: 30000 });
        await p.waitForTimeout(2000);
        const file = path.join(OUT, `${name}-${vp}-${theme}.png`);
        await p.screenshot({ path: file, fullPage: vp === "phone" });
        console.log(path.basename(file), (await p.evaluate(() => document.documentElement.scrollWidth)));
        await ctx.close();
      }
    }
  }
  await b.close();
})();
