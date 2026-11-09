/** #71 — screenshot the self-contained mockup (file://, no network). node p71-mockshot.cjs <out-prefix> <query>... (vp from &vp=phone) */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const path = require("path"), fs = require("fs");
const ROOT = path.resolve(__dirname, "..");
const OUT = path.join(ROOT, "review-out/p71/mock"); fs.mkdirSync(OUT, { recursive: true });
let file = "p71-system.html";
(async () => {
  const b = await chromium.launch();
  for (let q of process.argv.slice(2)) {
    if (q.startsWith("file=")) { const [f, ...r] = q.slice(5).split("&"); file = f; q = r.join("&") || "x=1"; }
    const phone = /vp=phone/.test(q);
    const p = await b.newPage({ viewport: phone ? { width: 390, height: 844 } : { width: 2560, height: 1440 }, deviceScaleFactor: Number(process.env.DSF || 1) });
    await p.route(/^https?:/, (r) => r.abort());
    await p.goto("file://" + path.join(ROOT, "mockups", file) + "?rv=0&" + q.replace("vp=phone", ""));
    await p.waitForTimeout(300);
    const name = q.replace(/[^a-z0-9=,]+/gi, "_");
    await p.screenshot({ path: path.join(OUT, name + ".png"), fullPage: true });
    console.log(name, await p.evaluate(() => document.documentElement.scrollWidth));
    await p.close();
  }
  await b.close();
})();
