/** #71 batch A (temporary QA): Machines & models (71-3/4/5), Workers grid (71-6) and Connections tiles on the BUILT
 *  page against the VITE_MOCK backend (never the live app). 2560×1440 and 390×844, 2×, light and dark. Read-only
 *  (non-GET aborted by `guard`). Prints overflow / clipped checks; screenshots under review-out/p71/batch-a/. */
const { chromium, fs, path, ROOT, VP, wait, guard } = require("./p52-lib.cjs");

/** #71-10: at ≤700 px the tab strip is hidden; pick the tab through the phone section picker instead. */
const pickTab = async (p, tab) => {
  const t = p.locator(`#sttab-${tab}`);
  if (await t.isVisible()) return t.click();
  await p.click(".syspick-b");
  await p.click(`.syspick-o:has-text(${JSON.stringify({ machine: "Machines & models", dictionary: "Dictionary", text: "Text & documents", storage: "Storage & access", connections: "Connections" }[tab])})`);
};
const APP = process.env.APP_URL;
const OUT = path.join(ROOT, "review-out/p71/batch-a");
fs.mkdirSync(OUT, { recursive: true });

const probe = (sel) => {
  const sec = document.querySelector(sel);
  const main = sec.closest(".sysd-main"); const mr = main.getBoundingClientRect();
  const clipped = [...sec.querySelectorAll("*")].filter((e) => {
    if (!e.offsetParent) return false;
    const q = e.getBoundingClientRect(); let a = e.parentElement, inScroll = false;
    while (a && a !== sec) { if (/auto|scroll|hidden/.test(getComputedStyle(a).overflowX)) { inScroll = true; break; } a = a.parentElement; }
    return !inScroll && q.width > 0 && q.right > mr.right + 1;
  }).map((e) => e.className || e.tagName).slice(0, 4);
  const tiles = [...document.querySelectorAll(".stpanel:not([hidden]) .sysd-t")].map((t) => t.innerText.replace(/\s+/g, " ").trim());
  return { tiles, clipped, sw: document.documentElement.scrollWidth - innerWidth, crumb: document.querySelector(".top .crumb")?.textContent };
};

(async () => {
  const b = await chromium.launch();
  for (const theme of ["light", "dark"]) for (const vp of ["desktop", "phone"]) {
    const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, colorScheme: theme });
    await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch {} }, theme);
    await guard(ctx);
    const p = await ctx.newPage();
    const errs = [];
    p.on("pageerror", (e) => errs.push(e.message));
    const shot = async (name, full = vp === "phone") => p.screenshot({ path: path.join(OUT, `a-${name}-${vp}-${theme}.png`), fullPage: full });
    await p.goto(APP + "/#/system", { waitUntil: "load" }); await wait(p, 2500);
    console.log(theme, vp, "this-machine", JSON.stringify(await p.evaluate(probe, "#sysd-this-machine")));
    await shot("this-machine");
    for (const sec of ["workers", "models", "voices"]) {
      const t = p.locator(`#stpanel-machine .sysd-t[aria-controls="sysd-${sec}"]`);
      if (!(await t.count())) { console.log(theme, vp, sec, "NO TILE"); continue; }
      await t.click(); await wait(p, 700);
      console.log(theme, vp, sec, JSON.stringify(await p.evaluate(probe, `#sysd-${sec}`)));
      await shot(sec);
      if (sec === "workers") {
        const d = p.locator("#workers .wexp").first();
        if (await d.count()) {
          await d.click(); await wait(p, 900);
          const more = p.locator("#workers .wdet .sysdisc").first();
          if (await more.count()) { await more.click(); await wait(p, 400); }
          console.log(theme, vp, "workers+details", JSON.stringify(await p.evaluate(probe, "#sysd-workers")));
          await shot("workers-details", true);
          await d.click(); await wait(p, 300);
        } else console.log(theme, vp, "NO DETAILS BUTTON");
        const more = p.locator('#workers button[aria-label^="More actions for"]').first();
        if (await more.count()) { await more.click(); await wait(p, 400); await shot("workers-menu"); await p.keyboard.press("Escape"); await wait(p, 200); }
      }
    }
    await pickTab(p, "connections"); await wait(p, 1200);
    console.log(theme, vp, "home-assistant", JSON.stringify(await p.evaluate(probe, "#sysd-home-assistant")));
    await shot("home-assistant");
    const lp = p.locator('#stpanel-connections .sysd-t[aria-controls="sysd-lm-proxy"]');
    if (await lp.count()) {
      await lp.click(); await wait(p, 800);
      console.log(theme, vp, "lm-proxy", JSON.stringify(await p.evaluate(probe, "#sysd-lm-proxy")));
      await shot("lm-proxy");
    }
    if (errs.length) console.log("PAGE ERRORS", errs);
    await ctx.close();
  }
  await b.close();
})();
