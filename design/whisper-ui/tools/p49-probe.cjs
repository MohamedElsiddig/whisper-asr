/**
 * #49 probe — the live Text model card (CURRENT) and the DOM #47/#49 build on.
 *   APP_PORT=8010 design/whisper-ui/tools/run.sh p49-probe.cjs
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");
const APP = process.env.APP_URL || `http://host.docker.internal:${process.env.APP_PORT || 8010}`;
const OUT = path.resolve(__dirname, "..", "review-out/p49-custom-models/_probe");
fs.mkdirSync(OUT, { recursive: true });
const wait = (p, ms) => p.waitForTimeout(ms);
(async () => {
  const b = await chromium.launch();
  for (const [theme, vp] of [["light", { width: 2560, height: 1440 }], ["light", { width: 390, height: 844 }]]) {
    const tag = `${theme}-${vp.width}`;
    const ctx = await b.newContext({ viewport: vp, deviceScaleFactor: 2, colorScheme: theme });
    await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch (e) {} }, theme);
    const p = await ctx.newPage();
    await p.goto(APP + "/#/system?tab=text", { waitUntil: "load", timeout: 30000 });
    await wait(p, 2600);
    await p.evaluate((t) => { document.documentElement.dataset.theme = t; }, theme);
    await p.click("#tmcard .seg button:nth-child(3)").catch(() => {});
    await wait(p, 1200);
    const info = await p.evaluate(() => {
      const r = (e) => (e ? [Math.round(e.getBoundingClientRect().width), Math.round(e.getBoundingClientRect().height)] : null);
      const card = document.querySelector("#tmcard");
      const kv = card && card.querySelector("dl.kv.tm");
      const dd = kv && kv.children[3];
      return {
        card: r(card),
        rows: kv ? kv.children.length : 0,
        ddHTML: dd ? dd.innerHTML.slice(0, 1600) : null,
        ddText: dd ? dd.innerText.replace(/\n+/g, " | ") : null,
        kvText: kv ? kv.innerText.replace(/\n+/g, " | ").slice(0, 600) : null,
        options: [...(card.querySelectorAll("#tm-bi-model option") || [])].map((o) => o.textContent + (o.disabled ? " [off]" : "")),
        page: { sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth },
      };
    });
    console.log(tag, JSON.stringify(info, null, 1));
    const el = await p.$("#tmcard");
    await el.screenshot({ path: path.join(OUT, `card-${tag}.png`) });
    await ctx.close();
  }
  await b.close();
})();
