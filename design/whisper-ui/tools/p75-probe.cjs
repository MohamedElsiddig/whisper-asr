const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs"); const path = require("path");
const { DICTATE } = require("./p72-sample.cjs");
const { takes } = require("./p75-sample.cjs");
const APP = process.env.APP_URL; const OUT = path.resolve(__dirname, "../review-out/p75/probe"); fs.mkdirSync(OUT, { recursive: true });
const D = { ...DICTATE, shortcuts: { ...DICTATE.shortcuts, edit: "Ctrl+Alt+E" }, chords: { ...DICTATE.chords, edit: "Ctrl+Alt+E" } };
(async () => {
  const b = await chromium.launch(); const ctx = await b.newContext({ viewport: { width: 1600, height: 1000 } });
  await ctx.route("**/*", (r) => { const u = new URL(r.request().url()); if (!["GET","HEAD"].includes(r.request().method())) return r.abort();
    const j = (x) => r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(x) });
    if (/\/api\/providers\/[^/]+\/(models|test)/.test(u.pathname)) return j({ models: [] });
    if (u.pathname === "/api/dictate") return j(D);
    if (u.pathname === "/api/dictations") { const d = takes(); return j({ items: d, next_cursor: null, keep_history: true, total: d.length }); }
    return r.fallback(); });
  const p = await ctx.newPage(); p.on("pageerror", (e) => console.log("pageerror", e.message));
  for (const [n, h] of [["dict", "#/dictation"], ["card", "#/system?sec=dictation"], ["sys", "#/system"], ["text", "#/system?tab=text"]]) {
    await p.goto(APP + "/" + h); await p.waitForTimeout(2500);
    await p.screenshot({ path: `${OUT}/${n}.png`, fullPage: true });
  }
  await p.goto(APP + "/#/system?sec=dictation"); await p.waitForTimeout(2500);
  console.log(await p.evaluate(() => [...document.querySelectorAll("#dict-card dl.kv > dt")].map((d) => d.textContent + " | " + d.nextElementSibling?.textContent?.slice(0, 90)).join("\n")));
  console.log(await p.evaluate(() => [...document.querySelectorAll(".sysd-t")].map((t) => t.closest("[id^=stpanel]")?.id + ": " + t.textContent).join("\n")));
  console.log(await p.evaluate(() => document.querySelector("#dict-card")?.outerHTML.slice(0, 2500)));
  await b.close();
})();
