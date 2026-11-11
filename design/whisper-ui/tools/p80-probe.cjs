/** #80 probe: current pages in the VITE_MOCK preview (read-only). APP_URL=http://<ip>:5174 tools/run.sh p80-probe.cjs */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const path = require("path");
const APP = process.env.APP_URL;
const OUT = path.resolve(__dirname, "../review-out/p80/probe");
const PAGES = (process.env.PAGES || "history,#/history;call,#/job/01JMOCKCALL;conv,#/job/01JMOCKCONV;conn,#/system?tab=connections;dict,#/system?sec=dictation;new,#/").split(";").map((s) => s.split(","));
(async () => {
  const b = await chromium.launch();
  for (const vp of (process.env.VP || "desktop,phone").split(",")) {
    const ctx = await b.newContext({ viewport: vp === "desktop" ? { width: 2560, height: 1440 } : { width: 390, height: 844 }, deviceScaleFactor: 1, colorScheme: "light" });
    await ctx.route("**/*", (r) => (["GET", "HEAD", "OPTIONS"].includes(r.request().method()) ? (/\/api\/providers\/[^/]+\/(models|test)/.test(r.request().url()) ? r.fulfill({ status: 200, contentType: "application/json", body: '{"models":[]}' }) : r.fallback()) : r.abort()));
    const p = await ctx.newPage();
    for (const [n, h] of PAGES) {
      await p.goto(APP + "/" + h); await p.waitForTimeout(2500);
      await p.screenshot({ path: path.join(OUT, `${n}-${vp}.png`), fullPage: vp === "phone" });
      if (process.env.DUMP) console.log(n, vp, (await p.evaluate(() => document.body.innerText)).slice(0, 1500).replace(/\n+/g, " | "));
    }
    await ctx.close();
  }
  await b.close();
})();
