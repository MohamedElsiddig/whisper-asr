// Live capture of the Wording card after stage A — READ-ONLY: it never clicks a control that saves
// (the source segmented control PUTs the setting), it only opens the Wording tab and screenshots.
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");
const OUT = path.join(__dirname, "..", "review-out", "stage-54");
const APP = process.env.APP_URL || "http://host.docker.internal:8010";
const sizes = [{ name: "2560", w: 1280, h: 720 }, { name: "390", w: 390, h: 844 }];
(async () => {
  fs.mkdirSync(OUT, { recursive: true });
  const browser = await chromium.launch();
  const errors = [];
  for (const theme of ["light", "dark"]) {
    for (const s of sizes) {
      const ctx = await browser.newContext({ viewport: { width: s.w, height: s.h }, deviceScaleFactor: 2 });
      await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch (e) {} }, theme);
      const page = await ctx.newPage();
      page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
      await page.goto(APP + "/#/system?tab=text", { waitUntil: "networkidle" });
      await page.waitForSelector("#tmcard", { timeout: 20000 });
      await page.waitForTimeout(900);
      const card = await page.$("#tmcard");
      await (card || page).screenshot({ path: path.join(OUT, `wording-card-${s.name}-${theme}.png`), animations: "disabled" });
      await page.screenshot({ path: path.join(OUT, `wording-page-${s.name}-${theme}.png`), fullPage: false, animations: "disabled" });
      const dims = await page.evaluate(() => ({ h: document.documentElement.scrollHeight, w: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth }));
      console.log(`${theme} ${s.name}: ${JSON.stringify(dims)}`);
      await ctx.close();
    }
  }
  await browser.close();
  if (errors.length) console.log("console errors:", errors.slice(0, 5));
  console.log("done");
})().catch((e) => { console.error(e); process.exit(1); });
