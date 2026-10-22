// node crop.cjs <route> <selector> <out> [light|dark] : 2x crop of one element on the real app
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const [route, sel, out, scheme = "light"] = process.argv.slice(2);
(async () => { const b = await chromium.launch(); const p = await (await b.newContext({ viewport: { width: 2560, height: 1440 }, deviceScaleFactor: 2, colorScheme: scheme })).newPage();
  await p.route("**/api/providers/*/models*", (r) => r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ models: [], fetched_at: new Date().toISOString(), source: "cache" }) })); await p.route("**/api/providers/*/test*", (r) => r.abort());
  await p.goto(`http://${process.env.APP_HOST || "127.0.0.1"}:9000/` + "" + route, { waitUntil: "load" }); await p.waitForTimeout(3000);
  const el = p.locator(sel).first(); await el.scrollIntoViewIfNeeded(); await el.screenshot({ path: out }); console.log(out); await b.close(); })();
