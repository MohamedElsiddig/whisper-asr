// node c27probe.cjs <hash> [query]  -> elements sticking out past a 390 px viewport (mock preview)
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const [hash, q = "scenario=done"] = process.argv.slice(2);
(async () => {
  const b = await chromium.launch();
  const p = await (await b.newContext({ viewport: { width: 390, height: 844 } })).newPage();
  await p.request.get(`http://localhost:5174/__mock/reset?${q}`);
  await p.goto(`http://localhost:5174/${hash}`); await p.waitForTimeout(1500);
  const r = await p.evaluate(() => { const out = []; document.querySelectorAll("body *").forEach((e) => { const b = e.getBoundingClientRect(); if (b.right > 391 && b.width > 0) out.push(`${e.tagName.toLowerCase()}.${[...e.classList].join(".")} r=${Math.round(b.right)} w=${Math.round(b.width)}`); }); return [document.documentElement.scrollWidth, ...out.slice(0, 25)]; });
  console.log(r.join("\n")); await b.close();
})();
