// #60 probe (read-only): dump the Workers & models card markup and the System tab strip.
const { chromium, fs, path, ROOT, open } = require("./p52-lib.cjs");
(async () => {
  const b = await chromium.launch();
  const { ctx, p } = await open(b, "light", "desktop", "#/system?tab=workers");
  const out = await p.evaluate(() => {
    const m = document.querySelector(".models");
    const tabs = [...document.querySelectorAll(".sttabs [role=tab]")].map((t) => t.id + ":" + t.textContent);
    return { tabs, models: m ? m.outerHTML.replace(/\/Users\/[^/\s"']+/g, "/Users/<name>").slice(0, 9000) : "none", card: m ? m.closest(".card")?.className : "" };
  });
  fs.mkdirSync(path.join(ROOT, "review-out/p60-tts/raw"), { recursive: true });
  fs.writeFileSync(path.join(ROOT, "review-out/p60-tts/raw/probe.json"), JSON.stringify(out, null, 1));
  console.log(JSON.stringify(out.tabs), out.card);
  await ctx.close(); await b.close();
})();
