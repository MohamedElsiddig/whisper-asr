/** #78: dump outerHTML of selectors on a page of the p78 preview (design helper, read-only). */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const APP = process.env.APP_URL;
const [hash, ...sels] = process.argv.slice(2);
(async () => {
  const b = await chromium.launch();
  const ctx = await b.newContext({ viewport: { width: 1600, height: 1000 } });
  await ctx.route("**/*", (r) => (["GET", "HEAD", "OPTIONS"].includes(r.request().method()) ? r.fallback() : r.abort()));
  const p = await ctx.newPage();
  await p.goto(APP + "/" + hash, { waitUntil: "load" });
  await p.waitForTimeout(2500);
  for (const s of sels) {
    if (s.startsWith("click:")) { await p.click(s.slice(6)); await p.waitForTimeout(500); continue; }
    const h = await p.evaluate((s) => [...document.querySelectorAll(s)].slice(0, 2).map((e) => e.outerHTML).join("\n---\n"), s);
    console.log("=== " + s + "\n" + h.slice(0, 3500));
  }
  await b.close();
})();
