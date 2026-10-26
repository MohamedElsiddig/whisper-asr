/**
 * #46 probe — read the real job page (toolbar Text group, transcript, note bar) and capture it.
 *   APP_PORT=8010 ONLY=light design/whisper-ui/tools/run.sh p46-probe.cjs
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");
const APP = process.env.APP_URL || `http://host.docker.internal:${process.env.APP_PORT || 8010}`;
const JOB = process.env.JOB || "<job-id>";
const OUT = path.resolve(__dirname, "..", "review-out/p46-cleanup-pair/_probe");
fs.mkdirSync(OUT, { recursive: true });
const wait = (p, ms) => p.waitForTimeout(ms);

(async () => {
  const b = await chromium.launch();
  for (const [theme, vp] of [
    ["light", { width: 2560, height: 1440 }],
    ["dark", { width: 2560, height: 1440 }],
    ["light", { width: 390, height: 844 }],
  ]) {
    const tag = `${theme}-${vp.width}`;
    const ctx = await b.newContext({ viewport: vp, deviceScaleFactor: 2, colorScheme: theme });
    await ctx.addInitScript((t) => {
      try {
        localStorage.setItem("theme", t);
      } catch (e) {}
    }, theme);
    const p = await ctx.newPage();
    p.on("pageerror", (e) => console.log("   !! pageerror", e.message));
    await p.goto(APP + "/#/job/" + JOB, { waitUntil: "load", timeout: 30000 });
    await wait(p, 3000);
    await p.evaluate((t) => {
      document.documentElement.dataset.theme = t;
    }, theme);
    await wait(p, 400);
    const info = await p.evaluate(() => {
      const r = (el) => (el ? [Math.round(el.getBoundingClientRect().width), Math.round(el.getBoundingClientRect().height)] : null);
      const bar = document.querySelector(".acts.tb");
      return {
        toolbar: r(bar),
        toolbarScroll: bar ? [bar.scrollWidth, bar.clientWidth] : null,
        groups: [...document.querySelectorAll(".acts.tb .tgrp")].map((g) => ({ label: g.getAttribute("aria-label"), box: r(g), text: g.innerText.replace(/\n+/g, " | ") })),
        note: (() => {
          const n = document.querySelector(".cunote");
          return n ? { cls: n.className, text: n.innerText, box: r(n) } : null;
        })(),
        card: r(document.querySelector("#p-transcribe .card.job")),
        rows: document.querySelectorAll(".tr .trow, .trow").length,
        ids: [...document.querySelectorAll("[id]")].map((e) => e.id).filter((x) => /^p-|job|cl/.test(x)).slice(0, 30),
        page: { sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth },
      };
    });
    console.log(tag, JSON.stringify(info, null, 1));
    await p.screenshot({ path: path.join(OUT, `job-${tag}.png`), fullPage: false });
    await p.screenshot({ path: path.join(OUT, `job-${tag}-full.png`), fullPage: true });
    await ctx.close();
  }
  await b.close();
})();
