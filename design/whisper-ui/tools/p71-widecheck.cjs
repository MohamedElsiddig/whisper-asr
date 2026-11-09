/** #71 — open each tab's widest section on d (+ all approved changes) and report pane width + any clipped content. Read-only. */
const { chromium, fs, path, APP, ROOT, VP, wait, guard } = require("./p52-lib.cjs");
const SYS = fs.readFileSync(path.join(ROOT, "changes/71-system.js"), "utf8");
const D = fs.readFileSync(path.join(ROOT, "changes/71b-page-layout.js"), "utf8");
const CASES = [["machine", "Workers"], ["text", "Document generation"], ["storage", "API keys"], ["connections", "Home Assistant (Wyoming)"], ["connections", "LM Studio proxy"]];
async function run(p, js, s) { await p.evaluate((x) => { window.__S52 = x; window.__S52_APPLIED = false; window.__p71p = undefined; }, s); await p.addScriptTag({ content: js }); await p.waitForFunction(() => window.__S52_APPLIED === true, null, { timeout: 12000 }).catch(() => {}); }
(async () => {
  const b = await chromium.launch();
  for (const vp of ["desktop", "phone"]) for (const [tab, sel] of CASES) {
    const ctx = await b.newContext({ viewport: VP[vp], ignoreHTTPSErrors: true }); await guard(ctx); const p = await ctx.newPage();
    await p.goto(APP + "/" + (tab === "machine" ? "#/system" : `#/system?tab=${tab}`), { waitUntil: "load" }); await wait(p, 3200);
    await run(p, SYS, { on: [2, 3, 4, 5, 6, 7, 8, 9, 10, 11], opt: "C", tab }); await run(p, D, { v: "d", sel: [sel], tab }); await wait(p, 500);
    const r = await p.evaluate(() => {
      const m = document.querySelector(".p71d-main"); if (!m) return { err: "no pane" };
      const sec = m.querySelector(":scope > section"); const mr = m.getBoundingClientRect();
      const clipped = [...sec.querySelectorAll("*")].filter((e) => { if (!e.offsetParent) return false; const q = e.getBoundingClientRect(); let a = e.parentElement, inScroll = false; while (a && a !== sec) { if (/auto|scroll/.test(getComputedStyle(a).overflowX)) { inScroll = true; break; } a = a.parentElement; } return !inScroll && q.width > 0 && q.right > mr.right + 1; }).length;
      const scrollers = [...sec.querySelectorAll("*")].filter((e) => /auto|scroll/.test(getComputedStyle(e).overflowX) && e.scrollWidth > e.clientWidth + 1).length;
      return { pane: Math.round(mr.width), title: sec.querySelector(".ch h2")?.textContent.trim(), clipped, scrollers, sw: document.documentElement.scrollWidth - innerWidth };
    });
    console.log(vp, tab, JSON.stringify(r));
    await ctx.close();
  }
  await b.close();
})();
