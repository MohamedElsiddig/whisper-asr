// node inject2.cjs <name> <change.js> <route> [w h] [scrollY] : full-viewport before/after side by side (2x)
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs"), path = require("path");
const [name, js, route, w = 2560, h = 1440, sy = 0] = process.argv.slice(2);
const OUT = path.resolve(__dirname, "../review-out");
(async () => {
  const b = await chromium.launch();
  const ctx = await b.newContext({ viewport: { width: +w, height: +h }, deviceScaleFactor: 2, colorScheme: process.env.DARK ? "dark" : "light" });
  const p = await ctx.newPage();
  await p.route("**/api/providers/*/models*", (r) => r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ models: [], fetched_at: new Date().toISOString(), source: "cache" }) })); await p.route("**/api/providers/*/test*", (r) => r.abort());
  await p.goto(`http://${process.env.APP_HOST || "127.0.0.1"}:9000/` + "" + route, { waitUntil: "load" }); await p.waitForTimeout(3000);
  const go = async () => { await p.evaluate((y) => { const m = document.querySelector("main") || document.scrollingElement; window.scrollTo(0, +y); document.querySelectorAll("*").forEach(e => { if (e.scrollHeight > e.clientHeight + 50 && getComputedStyle(e).overflowY === "auto" && e.clientHeight > 600) e.scrollTop = +y; }); }, sy); await p.waitForTimeout(400); return (await p.screenshot()).toString("base64"); };
  const before = await go();
  console.log("inject:", await p.evaluate(fs.readFileSync(js, "utf8")));
  const after = await go();
  const c = await ctx.newPage(); await c.setViewportSize({ width: +w > 1000 ? 2600 : 1000, height: 500 });
  await c.setContent(`<body style="margin:0;background:#0f172a;font:600 26px system-ui;color:#fff;display:flex;gap:30px;padding:24px;align-items:flex-start">
   <div style="flex:1;min-width:0"><div style="margin-bottom:10px">CURRENT</div><img style="width:100%;border-radius:8px" src="data:image/png;base64,${before}"></div>
   <div style="flex:1;min-width:0"><div style="margin-bottom:10px;color:#93c5fd">NEW</div><img style="width:100%;border-radius:8px" src="data:image/png;base64,${after}"></div></body>`);
  await c.screenshot({ path: `${OUT}/${name}.png`, fullPage: true }); console.log(`${OUT}/${name}.png`); await b.close();
})();
