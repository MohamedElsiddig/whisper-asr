// #64 probe (read-only): what does the real Connections tab show today?
const { chromium, fs, path, ROOT, wait, open } = require("./p52-lib.cjs");
const OUT = path.join(ROOT, "review-out/p58-proxy-parakeet-ha/raw");
(async () => {
  const b = await chromium.launch();
  for (const vp of ["desktop", "phone"]) {
    const { ctx, p } = await open(b, "light", vp, "#/system?tab=connections");
    const info = await p.evaluate(() => ({
      tabs: [...document.querySelectorAll("[role=tab]")].map((t) => t.textContent.trim()),
      cards: [...document.querySelectorAll("section.card")].map((s) => s.id + " | " + (s.querySelector("h2")?.textContent || "")),
      sw: document.documentElement.scrollWidth,
      proxy: document.getElementById("ha-proxy")?.outerHTML.slice(0, 400) || null,
    }));
    console.log(vp, JSON.stringify(info, null, 1));
    await p.screenshot({ path: path.join(OUT, `probe-${vp}.png`), fullPage: true });
    await ctx.close();
  }
  await b.close();
})();
