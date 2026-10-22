// Before/after on the live preview: node live.cjs <name> <css> <path> [clipSelector]
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs"), path = require("path");
const [name, css, route, sel] = process.argv.slice(2);
const APP = process.env.APP_URL || `http://${process.env.APP_HOST || "127.0.0.1"}:5174`;
const OUT = path.resolve(__dirname, "../review-out");
(async () => {
  const b = await chromium.launch();
  const ctx = await b.newContext({ viewport: { width: 2560, height: 1440 }, deviceScaleFactor: 2, colorScheme: process.env.DARK ? "dark" : "light" });
  const p = await ctx.newPage();
  await p.route("**/api/providers/*/models*", (r) => r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ models: [], fetched_at: new Date().toISOString(), source: "cache" }) })); await p.route("**/api/providers/*/test*", (r) => r.abort());
  await p.goto(APP + route, { waitUntil: "load" }); await p.waitForTimeout(2500);
  if (process.env.PRE) await p.evaluate(process.env.PRE);
  await p.waitForTimeout(400);
  const box = async () => { if (!sel) return undefined; const r = await p.locator(sel).first().boundingBox(); return r && { x: Math.max(0, r.x - 20), y: Math.max(0, r.y - 20), width: Math.min(1400, r.width + 40), height: r.height + 40 }; };
  const clip = await box();
  const before = (await p.screenshot(clip ? { clip } : {})).toString("base64");
  await p.addStyleTag({ content: fs.readFileSync(css, "utf8") }); await p.waitForTimeout(300);
  const clip2 = await box();
  const after = (await p.screenshot(clip2 ? { clip: clip2 } : {})).toString("base64");
  const c = await ctx.newPage(); await c.setViewportSize({ width: 1300, height: 400 });
  await c.setContent(`<body style="margin:0;background:#0f172a;font:600 22px system-ui;color:#fff;display:flex;flex-direction:column;gap:24px;padding:24px">
  <div><div style="margin-bottom:10px">CURRENT</div><img style="max-width:100%;border-radius:8px" src="data:image/png;base64,${before}"></div>
  <div><div style="margin-bottom:10px;color:#93c5fd">NEW</div><img style="max-width:100%;border-radius:8px" src="data:image/png;base64,${after}"></div></body>`);
  await c.screenshot({ path: `${OUT}/${name}.png`, fullPage: true }); console.log(`${OUT}/${name}.png`);
  await b.close();
})();
