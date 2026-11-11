/** #78 probe: plain screenshots of today's surfaces in the p78 VITE_MOCK preview (read-only, non-GET aborted). */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs"), path = require("path");
const APP = process.env.APP_URL || "http://host.docker.internal:5178";
const OUT = path.resolve(__dirname, "../review-out/p78/probe");
fs.mkdirSync(OUT, { recursive: true });
const pages = (process.argv[2] || "#/job/01JMOCKCONV,#/job/01JMOCKCALL,#/history,#/system?tab=dictionary,#/system?tab=storage,#/system?sec=home-assistant").split(",");
const vp = process.argv[3] === "phone" ? { width: 390, height: 844 } : { width: 1600, height: 1000 };
(async () => {
  const b = await chromium.launch();
  const ctx = await b.newContext({ viewport: vp, deviceScaleFactor: 1, colorScheme: process.env.THEME || "light" });
  await ctx.route("**/*", (r) => (["GET", "HEAD", "OPTIONS"].includes(r.request().method()) ? r.fallback() : r.abort()));
  const p = await ctx.newPage();
  let i = 0;
  for (const h of pages) {
    await p.goto(APP + "/" + h, { waitUntil: "load" });
    await p.waitForTimeout(2500);
    if (process.env.CLICK) { await p.click(process.env.CLICK).catch(() => console.log("no click")); await p.waitForTimeout(600); }
    const f = path.join(OUT, `probe-${process.argv[3] || "d"}-${++i}.png`);
    await p.screenshot({ path: f, fullPage: process.argv[3] === "phone" });
    console.log(f, h);
  }
  await b.close();
})();
