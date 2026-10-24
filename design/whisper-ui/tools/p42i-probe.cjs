// Quick look at the real System tabs (no injection): node p42i-probe.cjs
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");
const APP = process.env.APP_URL || `http://host.docker.internal:${process.env.APP_PORT || 8010}`;
const OUT = path.resolve(__dirname, "../review-out/p42i-p43");
fs.mkdirSync(OUT, { recursive: true });
const TABS = [
  ["machine", "#/system"],
  ["text", "#/system?tab=text"],
  ["storage", "#/system?tab=storage"],
];
(async () => {
  const b = await chromium.launch();
  const ctx = await b.newContext({ viewport: { width: 1280, height: 800 }, deviceScaleFactor: 2 });
  await ctx.addInitScript(() => { try { localStorage.setItem("theme", "light"); } catch (e) {} });
  const p = await ctx.newPage();
  p.on("pageerror", (e) => console.log("pageerror", e.message));
  for (const [name, hash] of TABS) {
    await p.goto(APP + "/" + hash, { waitUntil: "load", timeout: 30000 }).catch((e) => console.log("goto", e.message));
    await p.waitForTimeout(2200);
    await p.screenshot({ path: path.join(OUT, `probe-${name}.png`) });
    const info = await p.evaluate((n) => {
      const panel = document.querySelector(`#stpanel-${n}`);
      const cards = [...(panel?.querySelectorAll(".card") || [])].map((c) => ({
        id: c.id || c.getAttribute("aria-labelledby"),
        w: Math.round(c.getBoundingClientRect().width),
        h: Math.round(c.getBoundingClientRect().height),
        head: (c.querySelector(".ch h2")?.textContent || "").slice(0, 40),
        btns: [...c.querySelectorAll("button")].map((b) => b.textContent.trim()).filter(Boolean).slice(0, 8),
      }));
      const grid = panel ? getComputedStyle(panel).gridTemplateColumns : "";
      return { grid, cards };
    }, name);
    console.log(name, JSON.stringify(info, null, 1));
  }
  await b.close();
})();
