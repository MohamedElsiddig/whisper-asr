// node inject.cjs <name> <change.js> <route> <clipSelector> [w h] : before/after with JS injected into the live app (2x)
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs"), path = require("path");
const [name, js, route, sel, w = 2560, h = 1440] = process.argv.slice(2);
const OUT = path.resolve(__dirname, "../review-out");
(async () => {
  const b = await chromium.launch();
  const ctx = await b.newContext({ viewport: { width: +w, height: +h }, deviceScaleFactor: 2, colorScheme: process.env.DARK ? "dark" : "light" });
  const p = await ctx.newPage();
  // in Docker, open localhost (secure context, dev-server host check) and forward to the host
  if (process.env.APP_HOST && process.env.APP_HOST !== "127.0.0.1") await p.route(/^http:\/\/localhost:\d+\//, async (r) => { const u = r.request().url().replace("localhost", process.env.APP_HOST); const res = await r.fetch({ url: u, headers: { ...r.request().headers(), host: new URL(r.request().url()).host } }); await r.fulfill({ response: res }); });
  // never let the owner's provider keys be used: stub every model-list call
  await p.route("**/api/providers/*/models*", (r) => r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ models: [], fetched_at: new Date().toISOString(), source: "cache" }) }));
  await p.route("**/api/providers/*/test*", (r) => r.abort());
  await p.route("**/api/jobs/*/documents", (r) => r.request().method() === "GET" ? r.continue() : r.abort());
  await p.goto(`http://localhost:${process.env.APP_PORT || 9000}/` + route, { waitUntil: "load" }); await p.waitForTimeout(3000);
  const shot = async () => { const el = p.locator(sel).first(); await el.scrollIntoViewIfNeeded(); const r = await el.boundingBox();
    return (await p.screenshot({ clip: { x: Math.max(0, r.x - 16), y: Math.max(0, r.y - 16), width: Math.min(+w, r.width + 32), height: Math.min(r.height + 32, +(process.env.CLIPH || 99999)) } })).toString("base64"); };
  if (process.env.PRE) { await p.evaluate(fs.readFileSync(process.env.PRE, "utf8")); await p.waitForTimeout(600); }
  const before = await shot();
  console.log("inject:", await p.evaluate(fs.readFileSync(js, "utf8"))); await p.waitForTimeout(300);
  const after = await shot();
  const c = await ctx.newPage(); await c.setViewportSize({ width: 1300, height: 400 });
  await c.setContent(`<body style="margin:0;background:#0f172a;font:600 22px system-ui;color:#fff;padding:24px;display:flex;flex-direction:column;gap:24px">
   <div><div style="margin-bottom:10px">CURRENT</div><img style="max-width:100%;border-radius:8px" src="data:image/png;base64,${before}"></div>
   <div><div style="margin-bottom:10px;color:#93c5fd">NEW</div><img style="max-width:100%;border-radius:8px" src="data:image/png;base64,${after}"></div></body>`);
  await c.screenshot({ path: `${OUT}/${name}.png`, fullPage: true }); console.log(`${OUT}/${name}.png`); await p.unrouteAll({ behavior: "ignoreErrors" }).catch(() => {}); await b.close();
})();
