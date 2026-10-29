/** #57: dump the injected NEW fragments (light, desktop) for the self-contained sheet. READ-ONLY (p52-lib guard). */
const { chromium, fs, path, ROOT, wait, open } = require("./p52-lib.cjs");
const OUT = path.join(ROOT, "review-out/p57-english-engines/raw");
const JS = fs.readFileSync(path.join(ROOT, "changes/57-english-engines.js"), "utf8");
const EN = process.env.EN_JOB || "<job-id>", AR = process.env.AR_JOB || "<job-id>";
const W = "#/system?tab=workers", T = "#/";
const L = [
  ["rows", W, ".models", ""], ["rows-lx", W, ".models", ""], ["rows-lx-gpu", W, ".models", ""],
  ["fb-ar", `#/job/${AR}`, "section.card.job", ""], ["fb-lms", `#/job/${EN}`, "section.card.job", ""],
  ["opts-menu", T, ".newcard", "opts"], ["opts-auto", T, ".newcard", "opts"], ["opts-ar", T, ".newcard", "opts"],
  ["radios", W, ".models", ""], ["cmp-en", `#/job/${EN}?tab=compare`, "section.card.job", ""], ["cmp-ar", `#/job/${AR}?tab=compare`, "section.card.job", ""],
  ["live-auto", T, ".newcard", "live"], ["live-en", T, ".newcard", "live"],
  ["dict", "#/system?tab=dictionary", ".stpanel:not([hidden]) .card", ""], ["job-pk", `#/job/${EN}`, "section.card.job", ""], ["opts-names", T, ".newcard", "opts"],
  ["err-mac", W, ".models", ""], ["err-lx", W, ".models", ""], ["opts-missing", T, ".newcard", "opts"], ["hist", "#/history", "main .card", ""],
];
(async () => {
  const b = await chromium.launch();
  const out = {};
  for (const [st, hash, sel, pre] of L) {
    const { ctx, p } = await open(b, "light", "desktop", hash);
    if (pre) { await p.click(".optbtn").catch(() => {}); await wait(p, 400); if (pre === "live") { await p.click("#nt-opts .lswitch").catch(() => {}); await wait(p, 500); } }
    await p.evaluate((s) => { window.__S52 = { state: s }; window.__S52_APPLIED = false; }, st);
    await p.addScriptTag({ content: JS });
    await p.waitForFunction(() => window.__S52_APPLIED === true, null, { timeout: 10000 }).catch(() => {});
    await wait(p, 300);
    out[st] = await p.evaluate((s) => {
      const e = document.querySelector(s);
      if (!e) return "";
      const c = e.cloneNode(true);
      c.querySelectorAll("select").forEach((x, i) => { const o = e.querySelectorAll("select")[i]; x.querySelectorAll("option").forEach((op) => op.removeAttribute("selected")); const so = x.options[o.selectedIndex]; if (so) so.setAttribute("selected", ""); });
      c.querySelectorAll("input[type=radio]").forEach((x, i) => { if (e.querySelectorAll("input[type=radio]")[i].checked) x.setAttribute("checked", ""); else x.removeAttribute("checked"); });
      // strip the real file names / ids from headings
      c.querySelectorAll("[id^=h-job-]").forEach((h) => h.removeAttribute("id"));
      return c.outerHTML;
    }, sel);
    if (!out.__sprite) out.__sprite = await p.evaluate(() => { const s = document.querySelector("svg symbol"); return s ? s.closest("svg").outerHTML : ""; });
    await ctx.close();
    console.log("dumped", st, (out[st] || "").length);
  }
  fs.writeFileSync(path.join(OUT, "fragments.json"), JSON.stringify(out));
  await b.close();
})();
