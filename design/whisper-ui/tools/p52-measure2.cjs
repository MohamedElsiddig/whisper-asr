// #52d/52c numbers: New transcription card height before/after, per viewport (read-only)
const { chromium, open, inject } = require("./p52-lib.cjs");
(async () => { const b = await chromium.launch();
  for (const vp of ["desktop", "phone"]) { const { ctx, p } = await open(b, "light", vp, "#/");
    const h = () => p.evaluate(() => { const c = document.querySelector(".newcard"); return [Math.round(c.getBoundingClientRect().height), [...c.querySelectorAll("button, select, input")].filter((e) => e.offsetWidth).length]; });
    const a = await h(); await inject(p, "52d-simple-transcribe.js", { open: false }); const n = await h();
    console.log(vp, "newcard before [h, controls]", a, "after", n); await ctx.close(); }
  await b.close(); })();
