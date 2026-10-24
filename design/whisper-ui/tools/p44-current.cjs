const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const APP = process.env.APP_URL || `http://host.docker.internal:${process.env.APP_PORT || 8010}`;
const C44 = fs.readFileSync("/work/changes/44-textmodel-vram.js", "utf8");
const wait = (p, ms) => p.waitForTimeout(ms);
(async () => {
  const b = await chromium.launch();
  for (const [k, vp] of [["2560", { width: 2560, height: 1440 }], ["390", { width: 390, height: 844 }]]) {
    const ctx = await b.newContext({ viewport: vp, deviceScaleFactor: 2 });
    const p = await ctx.newPage();
    await p.goto(APP + "/#/system?tab=text", { waitUntil: "load" });
    await wait(p, 2400);
    const r = (e) => { if (!e) return null; const b = e.getBoundingClientRect(); return [Math.round(b.width), Math.round(b.height)]; };
    const cur = await p.evaluate((rr) => {
      const f = new Function("return " + rr)();
      const card = document.querySelector("#tmcard");
      const note = card.querySelector(".tmnote");
      return { card: f(card), note: note ? f(note) : null, ch: f(card.querySelector(".ch")), seg: f(card.querySelector(".tmseg")) };
    }, r.toString());
    const out = { current: cur };
    for (const st of ["installed", "downloading", "room", "toosmall", "vramerr"]) {
      await p.evaluate((s) => { window.__D44 = { state: s, data: {} }; }, st);
      await p.addScriptTag({ content: C44 });
      await wait(p, 350);
      out[st] = await p.evaluate((rr) => {
        const f = new Function("return " + rr)();
        const card = document.querySelector("#tmcard");
        return { card: f(card), tick: f(card.querySelector(".p44tick")), fbar: f(card.querySelector(".p44 .fbar") || card.querySelector(".fbar")) };
      }, r.toString());
    }
    console.log(k, JSON.stringify(out));
    await ctx.close();
  }
  await b.close();
})();
