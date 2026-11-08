/**
 * #70 end-to-end UI check against the THROWAWAY app (APP_URL, e.g. http://qa70-ui:9000 on docker network qa70-net),
 * real data: the Last requests table of a listener after a quiet, a normal and a noise-only clip.
 * Asserts the LevelTag texts, then captures 390 px and 1440 px in light and dark. Never the live app.
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs"), path = require("path");
const APP = process.env.APP_URL || "http://qa70-ui:9000";
const NAME = process.env.LISTENER || "qa-en";
const OUT = path.resolve(__dirname, "../review-out/p70-e2e");
fs.mkdirSync(OUT, { recursive: true });
const EXPECT = (process.env.EXPECT || "quiet input,level ok,too quiet to hear").split(",");
const NONE = process.env.EXPECT_NONE === "1";   // after the switch is off: no level tag at all
(async () => {
  const b = await chromium.launch();
  let fail = 0;
  for (const [vp, size] of [["phone", { width: 390, height: 844 }], ["desktop", { width: 1440, height: 1000 }]]) {
    for (const theme of ["light", "dark"]) {
      const ctx = await b.newContext({ viewport: size, deviceScaleFactor: 2, colorScheme: theme });
      await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch {} }, theme);
      const p = await ctx.newPage();
      await p.goto(`${APP}/#/system?tab=connections`, { waitUntil: "load" });
      await p.waitForTimeout(2500);
      await p.click(`button[aria-label="Details for ${NAME}"]`);
      await p.waitForTimeout(800);
      const tags = await p.$$eval(".ha-lv", (els) => els.map((e) => ({ text: e.firstChild.textContent, title: e.getAttribute("title"), w: e.getBoundingClientRect().width, right: e.getBoundingClientRect().right })));
      const over = await p.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 1);
      const rows = await p.$$eval(".ha table tbody tr", (r) => r.length);
      console.log(vp, theme, JSON.stringify({ rows, tags, pageOverflowsX: over, vw: size.width }));
      if (!NONE) for (const e of EXPECT) if (!tags.some((t) => t.text.startsWith(e))) { console.log("  MISSING tag:", e); fail++; }
      if (NONE && tags.length) { console.log("  UNEXPECTED tags after switch off"); fail++; }
      if (!NONE && tags.some((t) => !t.title)) { console.log("  tag without tooltip"); fail++; }
      if (over) { console.log("  horizontal page overflow"); fail++; }
      const tbl = await p.$(".ha table");
      await (tbl || p).screenshot({ path: path.join(OUT, `${process.env.TAG || "after"}-${vp}-${theme}.png`) });
      await p.screenshot({ path: path.join(OUT, `${process.env.TAG || "after"}-${vp}-${theme}-page.png`), fullPage: false });
      await ctx.close();
    }
  }
  await b.close();
  console.log(fail ? `FAIL (${fail})` : "PASS");
  process.exit(fail ? 1 : 0);
})();
