/**
 * #51 evidence for the narrow-desktop wrap: 1024 x 900, CURRENT one row vs NEW two rows.
 *   APP_PORT=8010 design/whisper-ui/tools/run.sh p51-bp-shot.cjs
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");
const APP = process.env.APP_URL || `http://host.docker.internal:${process.env.APP_PORT || 8010}`;
const ROOT = path.resolve(__dirname, "..");
const OUT = path.join(ROOT, "review-out/p51-system-tabs");
const INJECT = fs.readFileSync(path.join(ROOT, "changes/51-system-tabs.js"), "utf8");
const wait = (p, ms) => p.waitForTimeout(ms);

(async () => {
  const b = await chromium.launch();
  const shots = [];
  for (const theme of ["light"]) {
    const ctx = await b.newContext({ viewport: { width: 1024, height: 900 }, deviceScaleFactor: 2, colorScheme: theme });
    await ctx.addInitScript(() => { try { localStorage.setItem("theme", "light"); } catch {} });
    const p = await ctx.newPage();
    await p.goto(APP + "/#/system?tab=text", { waitUntil: "load", timeout: 30000 });
    await wait(p, 2200);
    const g = async () => p.evaluate(() => {
      const bar = document.querySelector(".stbar");
      const list = document.querySelector(".sttabs");
      const tops = [...new Set([...list.querySelectorAll("[role=tab]")].map((t) => Math.round(t.getBoundingClientRect().top)))];
      return { rows: tops.length, h: Math.round(list.getBoundingClientRect().height), bottom: Math.round(bar.getBoundingClientRect().bottom) };
    });
    const a = await g();
    shots.push([`CURRENT · 1024 px window · ${a.rows} row · strip ${a.h} px`, (await p.screenshot({ clip: { x: 0, y: 0, width: 1024, height: a.bottom + 16 } })).toString("base64")]);
    await p.evaluate(() => { window.__S51 = { tab: "dictionary" }; window.__S51_APPLIED = false; });
    await p.addScriptTag({ content: INJECT });
    await p.waitForFunction(() => window.__S51_APPLIED === true, null, { timeout: 15000 }).catch(() => {});
    await wait(p, 400);
    const n = await g();
    shots.push([`NEW · 1024 px window · ${n.rows} rows · strip ${n.h} px (+${n.h - a.h})`, (await p.screenshot({ clip: { x: 0, y: 0, width: 1024, height: n.bottom + 16 } })).toString("base64")]);
    console.log("current", JSON.stringify(a), "six", JSON.stringify(n));
    await ctx.close();
  }
  const c = await b.newPage();
  await c.setViewportSize({ width: 2140, height: 200 });
  await c.setContent(`<body style="margin:0;background:#0f172a;font:600 18px Inter,system-ui;color:#fff;padding:18px">
    ${shots.map(([l, s]) => `<div style="margin-bottom:12px"><div style="margin-bottom:6px;color:#93c5fd">${l}</div><img style="display:block;border-radius:8px" src="data:image/png;base64,${s}"></div>`).join("")}</body>`);
  await wait(c, 200);
  await c.screenshot({ path: path.join(OUT, "51-strip-1024-light.png"), fullPage: true });
  console.log(path.join(OUT, "51-strip-1024-light.png"));
  await b.close();
})();
