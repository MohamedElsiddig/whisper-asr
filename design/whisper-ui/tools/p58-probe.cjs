// #58 probe (design only, read-only): dumps what System → Wording and This machine render on the live app.
const { chromium, path, ROOT, open } = require("./p52-lib.cjs");
const OUT = path.join(ROOT, "review-out/p58-dictation-cleanup/raw");
(async () => {
  const b = await chromium.launch();
  for (const hash of ["#/system?tab=text", "#/system"]) {
    const { ctx, p } = await open(b, "light", "desktop", hash);
    const info = await p.evaluate(() => {
      const panel = document.querySelector(".stpanel:not([hidden])");
      const cards = [...panel.querySelectorAll("section.card")].map((c) => {
        const r = c.getBoundingClientRect();
        return { cls: c.className, id: c.id, h2: c.querySelector("h2")?.textContent, y: Math.round(r.y), h: Math.round(r.height), x: Math.round(r.x), w: Math.round(r.width) };
      });
      const tick = document.querySelector(".p44tick");
      const tm = document.querySelector(".tmodel");
      return { cards, tick: tick ? { html: tick.outerHTML.slice(0, 600), y: tick.getBoundingClientRect().y } : null, tmodelText: tm ? tm.innerText.slice(0, 1500) : null, tabs: [...document.querySelectorAll("[role=tab]")].map((t) => t.textContent) };
    });
    console.log(hash, JSON.stringify(info, null, 1));
    await p.screenshot({ path: path.join(OUT, "probe-" + (hash.includes("text") ? "text" : "machine") + ".png") });
    await ctx.close();
  }
  await b.close();
})();
