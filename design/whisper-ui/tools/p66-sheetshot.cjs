/** #66: render the self-contained mockup (file://, no network) desktop + 375 px, check errors and overflow. */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const path = require("path");
(async () => {
  const b = await chromium.launch();
  const url = "file://" + path.resolve(__dirname, "../mockups/p66-proxy-serve-lmstudio.html");
  for (const [w, sel] of [[1500, null], [375, "phone"]]) {
    const p = await b.newPage({ viewport: { width: w, height: 900 }, deviceScaleFactor: 2 });
    const errs = []; p.on("pageerror", (e) => errs.push(e.message));
    await p.goto(url);
    if (sel) await p.click('button[data-k="w"][data-v="phone"]');
    await p.click('button[data-k="open"][data-v="1"]');
    await p.click('button[data-k="theme"][data-v="dark"]');
    await p.waitForTimeout(300);
    const r = await p.evaluate(() => ({ sw: document.documentElement.scrollWidth, card: document.querySelector("#ha-proxy").scrollWidth, cw: document.querySelector("#ha-proxy").clientWidth, h2: document.querySelector("#ha-proxy h2").textContent, n: document.querySelector(".p66-det summary").textContent }));
    console.log(w, JSON.stringify(r), errs);
    await p.screenshot({ path: path.resolve(__dirname, `../review-out/p66-proxy-serve-lmstudio/raw/mockup-${w}-dark.png`), fullPage: true });
    await p.close();
  }
  await b.close();
})();
