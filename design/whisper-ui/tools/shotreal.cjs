// node shotreal.cjs <route> <out> <w> <h> <light|dark>
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const [route, out, w, h, scheme] = process.argv.slice(2);
(async () => { const b = await chromium.launch(); const ctx = await b.newContext({ viewport: { width: +w, height: +h }, deviceScaleFactor: 2, colorScheme: scheme });
  const p = await ctx.newPage();
  await p.route("**/api/providers/*/models*", (r) => r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ models: [], fetched_at: new Date().toISOString(), source: "cache" }) })); await p.route("**/api/providers/*/test*", (r) => r.abort());
const errs = []; p.on("pageerror", e => errs.push(e.message)); p.on("console", m => m.type() === "error" && errs.push(m.text()));
  await p.goto(`http://${process.env.APP_HOST || "127.0.0.1"}:9000/` + "" + route, { waitUntil: "load" }); await p.waitForTimeout(3000);
  const ov = await p.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  await p.screenshot({ path: out }); console.log(out.split("/").pop(), "hscroll:", ov, "errors:", errs.length ? errs.slice(0,3).join(" | ") : 0); await b.close(); })();
