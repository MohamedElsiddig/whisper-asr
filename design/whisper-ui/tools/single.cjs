// node single.cjs <outName> <query> [--phone]  -> one 2x (HD) full-page capture of the mockup
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const path = require("path");
const [name, q, ph] = process.argv.slice(2);
const vp = ph === "--phone" ? { width: 390, height: 844 } : { width: 2560, height: 1440 };
(async () => {
  const b = await chromium.launch();
  const p = await (await b.newContext({ viewport: vp, deviceScaleFactor: 2 })).newPage();
  await p.goto("file://" + path.resolve(__dirname, "../mockups/console.html") + "?" + q, { waitUntil: "load" });
  await p.waitForTimeout(600);
  const out = path.resolve(__dirname, `../review-out/${name}.png`);
  await p.screenshot({ path: out, fullPage: true });
  console.log(out);
  await b.close();
})();
