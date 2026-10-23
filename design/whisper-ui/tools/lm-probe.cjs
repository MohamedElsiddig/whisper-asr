// Probe the REAL running app for the Linux/CUDA models review (#31a–d).
// node lm-probe.cjs            -> dumps DOM + writes review-out/linux-models/current-*.png
// Env: APP_PORT (default 8010), DARK=1 for dark theme.
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");

const APP = process.env.APP_URL || `http://host.docker.internal:${process.env.APP_PORT || 8010}`;
const OUT = path.resolve(__dirname, "../review-out/linux-models");
fs.mkdirSync(OUT, { recursive: true });
const dark = !!process.env.DARK;
const theme = dark ? "dark" : "light";
const wait = (p, ms) => p.waitForTimeout(ms);

async function open(b, vp) {
  const ctx = await b.newContext({ viewport: vp, deviceScaleFactor: 2, colorScheme: theme });
  const p = await ctx.newPage();
  p.on("console", (m) => m.type() === "error" && console.log("[console]", m.text().slice(0, 200)));
  return { ctx, p };
}

(async () => {
  const b = await chromium.launch();
  // ---------- System page ----------
  {
    const { ctx, p } = await open(b, { width: 2560, height: 1440 });
    await p.goto(APP + "/#/system", { waitUntil: "load" });
    await wait(p, 3500);
    await p.screenshot({ path: `${OUT}/current-system-${theme}-desktop.png` });
    const dump = await p.evaluate(() => {
      const q = (s) => document.querySelector(s);
      const models = q(".models");
      const workerCard = models?.closest("section.card");
      return {
        theme: document.documentElement.dataset.theme || document.documentElement.className,
        modelsHTML: models ? models.outerHTML.slice(0, 4000) : null,
        workerCardHTML: workerCard ? workerCard.outerHTML.slice(0, 9000) : null,
        banner: q(".mbanner")?.outerHTML.slice(0, 2000) ?? null,
        cards: [...document.querySelectorAll("section.card > .ch h2")].map((h) => h.textContent),
      };
    });
    fs.writeFileSync(`${OUT}/probe-system.json`, JSON.stringify(dump, null, 2));
    // Worker card only (zoom source), at 2x
    const box = await p.locator(".models").first().boundingBox();
    if (box) console.log("models box", box);
    await ctx.close();
  }
  // ---------- Transcribe page, Live on ----------
  {
    const { ctx, p } = await open(b, { width: 2560, height: 1440 });
    await p.goto(APP + "/#/", { waitUntil: "load" });
    await wait(p, 2500);
    // Turn Live on (change 25 row) so the Live model row renders
    const sw = p.getByRole("switch").first();
    if (await sw.count()) {
      const pressed = await sw.getAttribute("aria-checked");
      if (pressed !== "true") await sw.click();
      await wait(p, 400);
    }
    await p.screenshot({ path: `${OUT}/current-transcribe-${theme}-desktop.png` });
    const dump = await p.evaluate(() => {
      const q = (s) => document.querySelector(s);
      return {
        header: q(".newcard .ch")?.outerHTML.slice(0, 3000) ?? null,
        options: q(".ropts")?.outerHTML.slice(0, 5000) ?? null,
        banner: q(".mbanner")?.outerHTML.slice(0, 1500) ?? null,
        workerSelect: q(".wsel")?.outerHTML.slice(0, 1200) ?? null,
        jobMeta: q(".jobmeta, .meta")?.textContent?.slice(0, 200) ?? null,
      };
    });
    fs.writeFileSync(`${OUT}/probe-transcribe.json`, JSON.stringify(dump, null, 2));
    await ctx.close();
  }
  await b.close();
  console.log("done");
})();
