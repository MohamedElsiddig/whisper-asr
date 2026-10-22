// node clipurl.cjs <url> <out.png> <w> <h> <x,y,cw,ch> [light|dark] : 2x clip of a region
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const [url, out, w, h, c, scheme = "light"] = process.argv.slice(2);
const [x, y, cw, ch] = c.split(",").map(Number);
(async () => { const b = await chromium.launch(); const p = await (await b.newContext({ viewport: { width: +w, height: +h }, deviceScaleFactor: 2, colorScheme: scheme })).newPage();
  await p.route("**/api/providers/*/models*", (r) => r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ models: [], fetched_at: new Date().toISOString(), source: "cache" }) })); await p.route("**/api/providers/*/test*", (r) => r.abort());
  await p.goto(url, { waitUntil: "load" }); await p.waitForTimeout(2500); await p.screenshot({ path: out, clip: { x, y, width: cw, height: ch } }); await b.close(); console.log(out); })();
