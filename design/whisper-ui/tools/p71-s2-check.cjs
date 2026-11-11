/** #71 S2 (temporary QA): layout d on the BUILT page (mock backend). Every tab × tile at 2560 and 390: overflow,
 *  clipped content, one open section, crumb. Screenshots per tab. Read-only (non-GET aborted). */
const { chromium, fs, path, ROOT, VP, wait, guard } = require("./p52-lib.cjs");

/** #71-10: at ≤700 px the tab strip is hidden; pick the tab through the phone section picker instead. */
const pickTab = async (p, tab) => {
  const t = p.locator(`#sttab-${tab}`);
  if (await t.isVisible()) return t.click();
  await p.click(".syspick-b");
  await p.click(`.syspick-o:has-text(${JSON.stringify({ machine: "Machines & models", dictionary: "Dictionary", text: "Text & documents", storage: "Storage & access", connections: "Connections" }[tab])})`);
};
const APP = process.env.APP_URL;
const OUT = path.join(ROOT, "review-out/p71/s2-check");
fs.mkdirSync(OUT, { recursive: true });
const TABS = ["machine", "dictionary", "text", "storage", "connections"];
(async () => {
  const b = await chromium.launch();
  for (const theme of ["light", "dark"]) for (const vp of ["desktop", "phone"]) {
    const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 1, colorScheme: theme });
    await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch {} }, theme);
    await guard(ctx);
    const p = await ctx.newPage();
    const errs = [];
    p.on("pageerror", (e) => errs.push(e.message));
    await p.goto(APP + "/#/system", { waitUntil: "load" }); await wait(p, 2500);
    for (const tab of TABS) {
      await pickTab(p, tab); await wait(p, 600);
      const n = await p.locator(`#stpanel-${tab} .sysd-t`).count();
      for (let i = 0; i < n; i++) {
        await p.locator(`#stpanel-${tab} .sysd-t`).nth(i).click(); await wait(p, 700);
        const r = await p.evaluate((tab) => {
          const panel = document.getElementById("stpanel-" + tab);
          const main = panel.querySelector(".sysd-main"); const mr = main.getBoundingClientRect();
          const open = [...panel.querySelectorAll(".sysd-sec")].filter((s) => !s.hidden);
          const sec = open[0];
          const clipped = [...sec.querySelectorAll("*")].filter((e) => { if (!e.offsetParent) return false; const q = e.getBoundingClientRect(); let a = e.parentElement, inScroll = false; while (a && a !== sec) { if (/auto|scroll|hidden/.test(getComputedStyle(a).overflowX)) { inScroll = true; break; } a = a.parentElement; } return !inScroll && q.width > 0 && q.right > mr.right + 1; }).map((e) => e.className || e.tagName).slice(0, 4);
          return { sec: sec.id, open: open.length, tile: panel.querySelector(".sysd-t[aria-current=true] .sysd-tn")?.textContent, crumb: document.querySelector(".top .crumb")?.textContent, url: location.hash, pane: Math.round(mr.width), clipped, sw: document.documentElement.scrollWidth - innerWidth, mainSw: (document.querySelector(".main")?.scrollWidth ?? 0) - (document.querySelector(".main")?.clientWidth ?? 0) };
        }, tab);
        console.log(theme, vp, tab, JSON.stringify(r));
      }
      await pickTab(p, tab); await wait(p, 500);
      await p.screenshot({ path: path.join(OUT, `s2-${tab}-${vp}-${theme}.png`), fullPage: vp === "phone" });
    }
    if (errs.length) console.log("PAGE ERRORS", errs);
    await ctx.close();
  }
  await b.close();
})();
