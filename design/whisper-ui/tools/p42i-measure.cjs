// Measure the injected card/block so the spec carries real numbers. node p42i-measure.cjs
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");
const APP = process.env.APP_URL || `http://host.docker.internal:${process.env.APP_PORT || 8010}`;
const ROOT = path.resolve(__dirname, "..");
const C42 = fs.readFileSync(path.join(ROOT, "changes/42i-dictation-setup.js"), "utf8");
const C43 = fs.readFileSync(path.join(ROOT, "changes/43-clear-history.js"), "utf8");

(async () => {
  const b = await chromium.launch();
  for (const vp of [{ width: 1280, height: 800 }, { width: 2560, height: 1440 }]) {
    const ctx = await b.newContext({ viewport: vp, deviceScaleFactor: 1 });
    const p = await ctx.newPage();
    await p.goto(APP + "/#/system", { waitUntil: "load" });
    await p.waitForTimeout(2000);
    await p.evaluate(() => { window.__D42I = "notset"; window.__D42I_WHERE = "machine"; });
    await p.addScriptTag({ content: C42 });
    await p.waitForTimeout(400);
    const m1 = await p.evaluate(() => {
      const c = document.getElementById("dict-card");
      const r = c.getBoundingClientRect();
      const btn = c.querySelector(".end .btn.primary").getBoundingClientRect();
      const ch = c.querySelector(".ch").getBoundingClientRect();
      const last = [...c.children].pop().getBoundingClientRect();
      return {
        card: [Math.round(r.width), Math.round(r.height)],
        headerH: Math.round(ch.height),
        primary: [Math.round(btn.width), Math.round(btn.height)],
        primaryTopRight: [Math.round(btn.right - r.right), Math.round(btn.top - r.top)],
        bottomGap: Math.round(r.bottom - last.bottom),
      };
    });
    await p.goto(APP + "/#/system?tab=storage", { waitUntil: "load" });
    await p.waitForTimeout(1800);
    await p.evaluate(() => { window.__D43 = "idle"; });
    await p.addScriptTag({ content: C43 });
    await p.waitForTimeout(400);
    const m2 = await p.evaluate(() => {
      const h = document.getElementById("hist-block");
      const r = h.getBoundingClientRect();
      const btn = h.querySelector(".btn").getBoundingClientRect();
      const card = h.closest(".card").getBoundingClientRect();
      return {
        block: [Math.round(r.width), Math.round(r.height)],
        button: [Math.round(btn.width), Math.round(btn.height)],
        buttonRight: Math.round(r.right - btn.right),
        cardBottomGap: Math.round(card.bottom - r.bottom),
      };
    });
    console.log(vp.width, JSON.stringify({ dict: m1, hist: m2 }));
    await ctx.close();
  }
  await b.close();
})();
