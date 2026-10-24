/**
 * #42 Whisper Dictate — sheet captures (pill, tray, settings, coexist, options).
 *
 *   design/whisper-ui/tools/run.sh p42-pill.cjs
 *   ONLY=pill,tray design/whisper-ui/tools/run.sh p42-pill.cjs
 *
 * Static mockup: design/whisper-ui/mockups/p42-dictate.html, opened from file://.
 * 2x device pixels, light + dark. Sections are captured at their own size (element
 * screenshot, so nothing is cropped and nothing is downscaled).
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");

const ROOT = path.resolve(__dirname, "..");
const OUT = path.join(ROOT, "review-out/p42-dictate");
const SRC = path.join(ROOT, "mockups/p42-dictate.html");
fs.mkdirSync(OUT, { recursive: true });

const ONLY = process.env.ONLY || "";
const want = (g) => !ONLY || ONLY.split(",").includes(g);
const GROUPS = [
  ["pill", "#pill-states", "42a-pill-states"],
  ["tray", "#tray", "42b-tray"],
  ["settings", "#settings", "42c-settings"],
  ["coexist", "#coexist", "42d-coexist"],
  ["options", "#options", "42e-options"],
];

(async () => {
  const b = await chromium.launch();
  for (const theme of ["light", "dark"]) {
    const ctx = await b.newContext({ viewport: { width: 1320, height: 1000 }, deviceScaleFactor: 2 });
    const p = await ctx.newPage();
    p.on("pageerror", (e) => console.log("  !! pageerror", e.message));
    await p.goto("file://" + SRC + "?theme=" + theme, { waitUntil: "load" });
    await p.evaluate((t) => document.fonts.ready && document.fonts.ready, theme);
    await p.waitForTimeout(1400);

    for (const [g, sel, name] of GROUPS) {
      if (!want(g)) continue;
      const el = p.locator(sel).first();
      if (!(await el.count())) {
        console.log("  !! missing", sel);
        continue;
      }
      const f = path.join(OUT, `${name}-${theme}.png`);
      await el.screenshot({ path: f });
      const bb = await el.boundingBox();
      console.log(`  ${path.basename(f)}  css ${Math.round(bb.width)}x${Math.round(bb.height)}`);
    }

    if (want("sheet")) {
      const f = path.join(OUT, `sheet-${theme}.png`);
      const h = await p.evaluate(() => {
        const kids = [...document.body.children].map((e) => e.getBoundingClientRect().bottom);
        return Math.ceil(Math.max(...kids, 0) + 24);
      });
      await p.setViewportSize({ width: 1320, height: h });
      await p.waitForTimeout(200);
      await p.screenshot({ path: f, fullPage: true });
      console.log("  " + path.basename(f));
    }
    await ctx.close();
  }
  await b.close();
})();
