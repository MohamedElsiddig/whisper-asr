/** #79 probe: plain screenshots of the base pages (no change injected) to place the prototype. Read-only. */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");
const APP = process.env.APP_URL || "http://host.docker.internal:5179";
const OUT = path.resolve(__dirname, "../review-out/p79/probe");
fs.mkdirSync(OUT, { recursive: true });
const PAGES = (process.env.PAGES || "history:#/history:2560,job:#/job/01JMOCK00MWBSBWOG0002:2560,summary:#/job/01JMOCK00MWBSBWOG0002?tab=summary:2560,dict:#/dictation:2560,transcribe:#/transcribe:2560,storage:#/system?tab=storage:2560,job-phone:#/job/01JMOCK00MWBSBWOG0002:390,history-phone:#/history:390").split(",").map((s) => s.split(":#").map((x, i) => i ? "#" + x : x)).map(([n, rest]) => { const [h, w] = rest.split(":"); return [n, h, Number(w)]; });
(async () => {
  const b = await chromium.launch({ args: ["--disable-dev-shm-usage"] });
  for (const [name, hash, vp] of PAGES) {
    const ctx = await b.newContext({ viewport: { width: vp, height: vp > 1000 ? 1440 : 844 }, deviceScaleFactor: 1 });
    await ctx.route("**/*", async (r) => {
      const u = new URL(r.request().url());
      if (!["GET", "HEAD", "OPTIONS"].includes(r.request().method())) return r.abort();
      if (/\/api\/providers\/[^/]+\/(models|test)/.test(u.pathname)) return r.fulfill({ status: 200, contentType: "application/json", body: '{"models":[]}' });
      return r.fallback();
    });
    const p = await ctx.newPage();
    await p.goto(APP + "/" + hash, { waitUntil: "load" });
    await p.waitForTimeout(3000);
    if (process.env.CLICK) { await p.click(process.env.CLICK).catch((e) => console.log("click", e.message)); await p.waitForTimeout(600); }
    await p.screenshot({ path: path.join(OUT, name + ".png"), fullPage: true });
    fs.writeFileSync(path.join(OUT, name + ".html"), await p.evaluate(() => document.querySelector("main")?.outerHTML || document.body.outerHTML));
    await ctx.close();
    console.log("ok", name);
  }
  await b.close();
})();
