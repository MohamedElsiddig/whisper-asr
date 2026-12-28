/**
 * Retire Large-v3 + Parakeet (owner, 28 Dec) — removal-only CURRENT / NEW captures of System → Models,
 * New transcription (Options open) and Compare, on the VITE_MOCK preview. Provider /models and /test stubbed.
 *   APP_URL=http://<preview container IP>:5173 PRE=current tools/run.sh retire-large-v3.cjs   (PRE=new after the change)
 * Writes retire-large-v3/<PRE>-<screen>-<desktop|phone>-<theme>.png (2560×1440 / 390×844, 2×).
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");
const APP = process.env.APP_URL || "http://host.docker.internal:5174";
if (/:(9000|8010)\b/.test(APP)) throw new Error("never the live app");
const PRE = process.env.PRE || "current";
const OUT = path.resolve(__dirname, "../retire-large-v3");
fs.mkdirSync(OUT, { recursive: true });
const VP = { desktop: { width: 2560, height: 1440 }, phone: { width: 390, height: 844 } };
const SCREENS = [
  ["models", "/#/system?tab=models", null],
  ["new-transcription", "/#/", async (p) => { await p.click('button[aria-controls="nt-opts"]'); }],
  ["compare", "/#/job/01JMOCKCONV?tab=compare", null],
];

(async () => {
  const b = await chromium.launch();
  for (const theme of ["light", "dark"]) for (const [vp, size] of Object.entries(VP)) {
    const ctx = await b.newContext({ viewport: size, deviceScaleFactor: 2, colorScheme: theme, timezoneId: "UTC" });
    await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch {} }, theme);
    await ctx.route("**/api/providers/*/models*", (r) => r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ models: [], fetched_at: new Date().toISOString(), source: "cache" }) }));
    await ctx.route("**/api/providers/*/test*", (r) => r.abort());
    const p = await ctx.newPage();
    await p.goto(`${APP}/__mock/reset?scenario=done`);
    for (const [name, url, act] of SCREENS) {
      await p.goto(APP + url, { waitUntil: "load" });
      await p.waitForTimeout(2000);
      if (act) { await act(p); await p.waitForTimeout(800); }
      const file = path.join(OUT, `${PRE}-${name}-${vp}-${theme}.png`);
      await p.screenshot({ path: file, fullPage: true });
      console.log(file);
    }
    await ctx.close();
  }
  await b.close();
})();
