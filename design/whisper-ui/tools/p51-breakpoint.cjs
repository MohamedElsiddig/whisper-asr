/**
 * #51 desktop-width breakpoint: at which window widths does the six-tab strip wrap where the five-tab one did not?
 *   APP_PORT=8010 design/whisper-ui/tools/run.sh p51-breakpoint.cjs
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");
const APP = process.env.APP_URL || `http://host.docker.internal:${process.env.APP_PORT || 8010}`;
const ROOT = path.resolve(__dirname, "..");
const OUT = path.join(ROOT, "review-out/p51-system-tabs");
const INJECT = fs.readFileSync(path.join(ROOT, "changes/51-system-tabs.js"), "utf8");
const wait = (p, ms) => p.waitForTimeout(ms);

const rows = (p) => p.evaluate(() => {
  const list = document.querySelector(".sttabs");
  const tabs = [...list.querySelectorAll("[role=tab]")];
  const tops = [...new Set(tabs.map((t) => Math.round(t.getBoundingClientRect().top)))];
  return { rows: tops.length, strip: Math.round(list.getBoundingClientRect().height), stripW: Math.round(list.getBoundingClientRect().width), doc: document.documentElement.scrollWidth };
});

(async () => {
  const b = await chromium.launch();
  const out = {};
  for (const w of [900, 980, 1000, 1024, 1060, 1088, 1100, 1200, 1440]) {
    const ctx = await b.newContext({ viewport: { width: w, height: 900 }, deviceScaleFactor: 1, colorScheme: "light" });
    await ctx.addInitScript(() => { try { localStorage.setItem("theme", "light"); } catch {} });
    const p = await ctx.newPage();
    await p.goto(APP + "/#/system?tab=text", { waitUntil: "load", timeout: 30000 });
    await wait(p, 1800);
    const cur = await rows(p);
    await p.evaluate(() => { window.__S51 = { tab: "dictionary" }; window.__S51_APPLIED = false; });
    await p.addScriptTag({ content: INJECT });
    await p.waitForFunction(() => window.__S51_APPLIED === true, null, { timeout: 15000 }).catch(() => {});
    await wait(p, 250);
    const now = await rows(p);
    out[w] = { current: cur, six: now };
    console.log(`${String(w).padStart(5)} px  current ${cur.rows} row(s) / ${cur.stripW}px   six ${now.rows} row(s) / ${now.stripW}px   doc ${now.doc}`);
    await ctx.close();
  }
  fs.writeFileSync(path.join(OUT, "breakpoint.json"), JSON.stringify(out, null, 1));
  await b.close();
})();
