/** #44 quick measurements on the injected card: header row overflow, pill rect, phone targets. */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");
const APP = process.env.APP_URL || `http://host.docker.internal:${process.env.APP_PORT || 8010}`;
const ROOT = path.resolve(__dirname, "..");
const C44 = fs.readFileSync(path.join(ROOT, "changes/44-textmodel-vram.js"), "utf8");
const wait = (p, ms) => p.waitForTimeout(ms);

(async () => {
  const b = await chromium.launch();
  for (const [key, vp] of [["2560", { width: 2560, height: 1440 }], ["390", { width: 390, height: 844 }]]) {
    const ctx = await b.newContext({ viewport: vp, deviceScaleFactor: 2 });
    const p = await ctx.newPage();
    await p.goto(APP + "/#/system?tab=text", { waitUntil: "load" });
    await wait(p, 2400);
    if ((await p.getAttribute("#tmcard .seg button:nth-child(3)", "aria-pressed")) !== "true") {
      await p.click("#tmcard .seg button:nth-child(3)");
      await wait(p, 1200);
    }
    const before = await p.evaluate(() => {
      const ch = document.querySelector("#tmcard .ch");
      const pill = document.querySelector("#tmcard .ch .end .pill");
      const r = (e) => (e ? Math.round(e.getBoundingClientRect().right) : null);
      return { ch: { sw: ch.scrollWidth, cw: ch.clientWidth }, pillRight: r(pill), cardRight: r(document.querySelector("#tmcard")) };
    });
    await p.evaluate(() => {
      window.__D44 = { state: "installed", data: {} };
    });
    await p.addScriptTag({ content: C44 });
    await wait(p, 400);
    const after = await p.evaluate(() => {
      const ch = document.querySelector("#tmcard .ch");
      const pill = document.getElementById("p44pill");
      const card = document.querySelector("#tmcard");
      const r = (e) => (e ? { l: Math.round(e.getBoundingClientRect().left), r: Math.round(e.getBoundingClientRect().right), w: Math.round(e.getBoundingClientRect().width) } : null);
      const kids = [...ch.children].map((e) => ({ cls: e.className, ...r(e) }));
      return { ch: { sw: ch.scrollWidth, cw: ch.clientWidth }, card: r(card), pill: r(pill), kids, hiddenPills: [...document.querySelectorAll("#tmcard .ch .end .pill")].map((e) => [e.id, getComputedStyle(e).display]) };
    });
    console.log(key, "BEFORE", JSON.stringify(before));
    console.log(key, "AFTER ", JSON.stringify(after, null, 1));
    await ctx.close();
  }
  await b.close();
})();
