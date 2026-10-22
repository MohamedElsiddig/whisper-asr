// node shoturl.cjs <url> <out.png> [w h]  -> 2x full-page capture of any URL
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const [url, out, w = 2560, h = 1440] = process.argv.slice(2);
(async () => { const b = await chromium.launch(); const p = await (await b.newContext({ viewport: { width: +w, height: +h }, deviceScaleFactor: 2 })).newPage();
  await p.route("**/api/providers/*/models*", (r) => r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ models: [], fetched_at: new Date().toISOString(), source: "cache" }) })); await p.route("**/api/providers/*/test*", (r) => r.abort());
  await p.goto(url, { waitUntil: "load" }); await p.waitForTimeout(2500); await p.screenshot({ path: out, fullPage: true }); await b.close(); console.log(out); })();
