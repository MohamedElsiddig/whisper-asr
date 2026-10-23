/**
 * #34 quiet speech boost — probe: capture the CURRENT real pages so the proposal is built on
 * what actually ships. Nothing is injected, nothing is written.
 *
 *   APP_PORT=8010 design/whisper-ui/tools/run.sh quiet-probe.cjs
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");

const APP = process.env.APP_URL || `http://host.docker.internal:${process.env.APP_PORT || 8010}`;
const ROOT = path.resolve(__dirname, "..");
const OUT = path.join(ROOT, "review-out/p38-quiet/probe");
fs.mkdirSync(OUT, { recursive: true });

const VP = { desktop: { width: 2560, height: 1440 }, phone: { width: 390, height: 844 } };
const wait = (p, ms) => p.waitForTimeout(ms);

(async () => {
  const b = await chromium.launch();
  for (const theme of ["light", "dark"]) {
    for (const vp of ["desktop", "phone"]) {
      const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, colorScheme: theme });
      await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch (e) {} }, theme);
      const p = await ctx.newPage();
      p.on("pageerror", (e) => console.log("   !! pageerror", e.message));
      for (const [name, hash] of [["system", "/#/system?tab=storage"], ["transcribe", "/#/"]]) {
        await p.goto(APP + hash, { waitUntil: "load", timeout: 30000 });
        await wait(p, 2500);
        const file = path.join(OUT, `cur-${name}-${vp}-${theme}.png`);
        await p.screenshot({ path: file });
        const h = await p.evaluate(() => ({ sw: document.documentElement.scrollWidth, body: document.body.getBoundingClientRect().width }));
        console.log(path.basename(file), JSON.stringify(h));
      }
      await ctx.close();
    }
  }
  await b.close();
})();
