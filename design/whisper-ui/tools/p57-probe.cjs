/** #57 probe: real-page shots + DOM outlines of the screens #57 touches (READ-ONLY; p52-lib guard). */
const { chromium, fs, path, ROOT, wait, open } = require("./p52-lib.cjs");
const OUT = path.join(ROOT, "review-out/p57-english-engines/raw");
const EN = process.env.JOB || "01M5VKS1XKE4A8ZDHPE4VTYSZH";
const pages = [
  ["workers", "#/system?tab=workers", ".models"],
  ["dict", "#/system?tab=dictionary", "main"],
  ["transcribe", "#/", ".newcard", "opts"],
  ["job", `#/job/${EN}`, "main"],
  ["compare", `#/job/${EN}?tab=compare`, "main"],
  ["history", "#/history", "main"],
];
(async () => {
  const b = await chromium.launch();
  const info = {};
  for (const [n, h, sel, act] of pages) {
    const { ctx, p } = await open(b, "light", "desktop", h);
    if (act === "opts") { await p.click(".optbtn"); await wait(p, 500); }
    await p.screenshot({ path: path.join(OUT, `probe-${n}.png`) });
    info[n] = await p.evaluate((s) => {
      const e = document.querySelector(s); if (!e) return null;
      const r = e.getBoundingClientRect();
      return { box: [r.x, r.y, r.width, r.height], html: e.outerHTML.slice(0, 6000) };
    }, sel);
    await ctx.close();
  }
  fs.writeFileSync(path.join(OUT, "probe.json"), JSON.stringify(info, null, 1));
  await b.close();
})();
