// Read-only probe: which elements stick out past a 320 px viewport on the System page tabs (live :8010).
const { chromium, APP, wait, guard } = require("./p52-lib.cjs");
(async () => {
  const b = await chromium.launch();
  for (const t of ["models", "dictionary", "text", "storage", "connections"]) {
    const ctx = await b.newContext({ viewport: { width: 320, height: 700 } });
    await guard(ctx);
    await ctx.route(/\/api\/events/, (r) => r.abort());
    const p = await ctx.newPage();
    await p.goto(APP + "/#/system?tab=" + t, { waitUntil: "load" });
    await wait(p, 3000);
    const r = await p.evaluate(() => {
      const out = [];
      for (const e of document.querySelectorAll("body *")) {
        const x = e.getBoundingClientRect();
        if (x.width && x.right > 321) {
          let anc = e.parentElement, clipped = false;
          while (anc) { const o = getComputedStyle(anc).overflowX; if (o !== "visible" && anc.getBoundingClientRect().right <= 321) { clipped = true; break; } anc = anc.parentElement; }
          if (!clipped) out.push(`${e.tagName.toLowerCase()}.${[...e.classList].join(".")} r=${Math.round(x.right)} "${(e.textContent || "").trim().slice(0, 40)}"`);
        }
      }
      return { sw: document.documentElement.scrollWidth, out: out.slice(0, 12) };
    });
    console.log(t, JSON.stringify(r, null, 1));
    await ctx.close();
  }
  await b.close();
})();
