/**
 * #47 probe — read the live Built-in panel's DOM so the prototype can replace exactly its Model row.
 *   APP_PORT=8010 design/whisper-ui/tools/run.sh p47-probe.cjs
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const APP = process.env.APP_URL || `http://host.docker.internal:${process.env.APP_PORT || 8010}`;

(async () => {
  const b = await chromium.launch();
  const ctx = await b.newContext({ viewport: { width: 2560, height: 1440 }, deviceScaleFactor: 2, colorScheme: "light" });
  const p = await ctx.newPage();
  await p.goto(APP + "/#/system?tab=text", { waitUntil: "load", timeout: 30000 });
  await p.waitForTimeout(2500);
  const info = await p.evaluate(() => {
    const card = document.querySelector("#tmcard");
    if (!card) return { error: "no #tmcard" };
    const kv = card.querySelector("dl.kv.tm");
    const rows = kv ? [...kv.children].map((el) => el.tagName + ":" + el.textContent.trim().slice(0, 70)) : [];
    const dd = kv ? kv.querySelectorAll("dd") : [];
    const modelDd = dd[1] ? dd[1].outerHTML : null;
    const modelDt = kv ? kv.querySelector("dt:nth-of-type(2)") : null;
    const r = (el) => {
      if (!el) return null;
      const x = el.getBoundingClientRect();
      return { w: Math.round(x.width), h: Math.round(x.height) };
    };
    return {
      rows,
      selected: card.querySelector("#tm-bi-model")?.value,
      options: [...(card.querySelector("#tm-bi-model")?.options || [])].map((o) => o.textContent + (o.disabled ? " [disabled]" : "")),
      modelDd,
      modelDt: modelDt ? modelDt.outerHTML : null,
      card: r(card),
      dd: r(dd[1]),
      sel: r(card.querySelector("#tm-bi-model")),
      ctxSel: card.querySelector("#tm-bi-ctx")?.value,
      ctxNote: card.querySelector("#tm-bi-ctx-note")?.textContent,
      footer: card.querySelector(".fbar")?.innerText,
      pill: card.querySelector(".ch .pill")?.textContent,
      scroll: { sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth },
    };
  });
  console.log(JSON.stringify(info, null, 2));
  await b.close();
})();
