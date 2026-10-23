// Diagnostics for #32 injection: grid columns, card widths, chip metrics, sticky behaviour.
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");
const APP = process.env.APP_URL || `http://host.docker.internal:${process.env.APP_PORT || 8010}`;
const ROOT = path.resolve(__dirname, "..");
const INJECT = fs.readFileSync(path.join(ROOT, "changes/32-system-tabs.js"), "utf8");
const VP = { desktop: { width: 2560, height: 1440 }, phone: { width: 390, height: 844 } };
(async () => {
  const b = await chromium.launch();
  for (const mode of ["a", "b"]) {
    const ctx = await b.newContext({ viewport: VP.desktop, deviceScaleFactor: 1 });
    const p = await ctx.newPage();
    await p.goto(APP + "/#/system", { waitUntil: "load" });
    await p.waitForTimeout(2400);
    await p.evaluate((o) => { window.__ST = o; window.__ST_APPLIED = false; }, { mode, counts: 1 });
    await p.addScriptTag({ content: INJECT });
    await p.waitForFunction(() => window.__ST_APPLIED === true, null, { timeout: 15000 });
    await p.waitForTimeout(400);
    for (const t of mode === "a" ? ["machine", "workers", "docs", "storage"] : ["machine", "workers", "models", "storage", "security", "docs"]) {
      await p.click(`#sttab-${t}`);
      await p.waitForTimeout(350);
      const info = await p.evaluate((tt) => {
        const panel = document.querySelector(`#stpanel-${tt}`);
        const cs = getComputedStyle(panel);
        const kids = [...panel.children].map((c) => ({
          t: c.querySelector("h2")?.textContent, w: Math.round(c.getBoundingClientRect().width),
          cols: getComputedStyle(c).gridColumn, h: Math.round(c.getBoundingClientRect().height),
        }));
        const m = document.querySelector(".main");
        return {
          cols: cs.gridTemplateColumns, rows: cs.gridTemplateRows, kids,
          scroll: m.scrollHeight, client: m.clientHeight,
          docScroll: document.documentElement.scrollHeight,
          overflowX: document.documentElement.scrollWidth > window.innerWidth,
        };
      }, t);
      console.log(mode, t, JSON.stringify(info));
    }
    const chips = await p.evaluate(() => [...document.querySelectorAll(".sttabs [role=tab]")].map((b) => {
      const c = b.querySelector(".stcnt");
      return { t: b.textContent, sel: b.getAttribute("aria-selected"), chip: c ? Math.round(c.getBoundingClientRect().width) : null };
    }));
    console.log(mode, "chips", JSON.stringify(chips));
    await ctx.close();
  }
  // phone check
  const ctx2 = await b.newContext({ viewport: VP.phone, deviceScaleFactor: 1 });
  const p2 = await ctx2.newPage();
  await p2.goto(APP + "/#/system", { waitUntil: "load" });
  await p2.waitForTimeout(2400);
  await p2.evaluate((o) => { window.__ST = o; window.__ST_APPLIED = false; }, { mode: "a", counts: 1 });
  await p2.addScriptTag({ content: INJECT });
  await p2.waitForFunction(() => window.__ST_APPLIED === true, null, { timeout: 15000 });
  await p2.waitForTimeout(400);
  console.log("phone", JSON.stringify(await p2.evaluate(() => {
    const bar = document.querySelector(".stbar").getBoundingClientRect();
    const t = [...document.querySelectorAll(".sttabs [role=tab]")].map((b) => ({ t: b.textContent, w: Math.round(b.getBoundingClientRect().width), h: Math.round(b.getBoundingClientRect().height), y: Math.round(b.getBoundingClientRect().top) }));
    return { bar: { h: Math.round(bar.height), y: Math.round(bar.top) }, tabs: t, overflowX: document.documentElement.scrollWidth > window.innerWidth, scrollW: document.documentElement.scrollWidth };
  })));
  await ctx2.close();
  await b.close();
})();
