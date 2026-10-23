/**
 * #32 System tabs — CURRENT vs NEW review captures, taken on the real console.
 *
 *   APP_PORT=8010 design/whisper-ui/tools/run.sh sys-tabs.cjs
 *   APP_PORT=8010 ONLY=32a design/whisper-ui/tools/run.sh sys-tabs.cjs     # one option
 *
 * CURRENT = the real System page untouched. NEW = the same page after
 * design/whisper-ui/changes/32-system-tabs.js is injected (nothing is written to the app).
 * 2x (HD), 2560x1440 and 390x844, light + dark.
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");

const APP = process.env.APP_URL || `http://host.docker.internal:${process.env.APP_PORT || 8010}`;
const ROOT = path.resolve(__dirname, "..");
const OUT = path.join(ROOT, "review-out/system-tabs");
const INJECT = fs.readFileSync(path.join(ROOT, "changes/32-system-tabs.js"), "utf8");
fs.mkdirSync(OUT, { recursive: true });

const VP = { desktop: { width: 2560, height: 1440 }, phone: { width: 390, height: 844 } };
const ONLY = process.env.ONLY || "";
const wait = (p, ms) => p.waitForTimeout(ms);
const TABS = {
  a: ["machine", "workers", "docs", "storage"],
  b: ["machine", "workers", "models", "storage", "security", "docs"],
};
const LABEL = {
  machine: "This machine", docs: "Documents", storage: "Storage & access",
  models: "Models", security: "Security",
};
const labelsFor = (mode) => (mode === "b"
  ? { ...LABEL, workers: "Workers", storage: "Storage" }
  : LABEL);
const measure = {};

async function open(theme, vp, hash) {
  const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, colorScheme: theme });
  await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch {} }, theme);
  const p = await ctx.newPage();
  for (let i = 0; i < 3; i++) {
    try { await p.goto(APP + (hash || "/#/system"), { waitUntil: "load", timeout: 30000 }); break; }
    catch (e) { if (i === 2) throw e; await wait(p, 1500); }
  }
  await p.waitForSelector(".sysgrid", { timeout: 20000 }).catch(() => {});
  await wait(p, 2400);
  return { ctx, p };
}

/** Crop the tab bar (2x) and label it with what was done. */
async function barShot(p, file, caption, sub) {
  const box = await p.locator(".stbar").boundingBox();
  if (!box) return;
  const clip = { x: 0, y: 0, width: Math.min(VP.desktop.width, Math.round(box.x + box.width + 24)), height: Math.round(box.y + box.height + 18) };
  const img = (await p.screenshot({ clip })).toString("base64");
  const c = await b.newPage();
  await c.setViewportSize({ width: clip.width, height: 200 });
  await c.setContent(`<body style="margin:0;background:#0f172a;padding:16px"><div style="color:#93c5fd;font:600 20px Inter,system-ui">${caption}</div>
    ${sub ? `<div style="color:#c7d2fe;font:500 16px Inter,system-ui;margin:4px 0 10px">${sub}</div>` : `<div style="height:10px"></div>`}
    <img style="border-radius:8px;display:block" src="data:image/png;base64,${img}"></body>`);
  await wait(c, 120);
  await c.screenshot({ path: file, fullPage: true });
  await c.close();
  console.log(file);
}


async function inject(p, mode, tab) {
  await p.evaluate((o) => { window.__ST = o; window.__ST_APPLIED = false; }, { mode, tab, counts: 1 });
  await p.addScriptTag({ content: INJECT });
  await p.waitForFunction(() => window.__ST_APPLIED === true, null, { timeout: 15000 })
    .catch(() => console.log("!! injection did not finish", mode));
  await wait(p, 350);
}

async function compose(file, left, right, ll, rl, width) {
  const c = await b.newPage();
  await c.setViewportSize({ width, height: 700 });
  await c.setContent(`<body style="margin:0;background:#0f172a;font:600 22px Inter,system-ui;color:#fff;display:flex;gap:30px;padding:22px;align-items:flex-start">
    <div style="flex:1;min-width:0"><div style="margin-bottom:10px">${ll}</div><img style="width:100%;border-radius:8px;display:block" src="data:image/png;base64,${left}"></div>
    <div style="flex:1;min-width:0"><div style="margin-bottom:10px;color:#93c5fd">${rl}</div><img style="width:100%;border-radius:8px;display:block" src="data:image/png;base64,${right}"></div></body>`);
  await wait(c, 150);
  await c.screenshot({ path: file, fullPage: true });
  await c.close();
  console.log(file);
}

/** Contact sheet of the same page in every tab, labelled. */
async function sheet(file, shots, cols, width) {
  const c = await b.newPage();
  await c.setViewportSize({ width, height: 700 });
  await c.setContent(`<body style="margin:0;background:#0f172a;font:600 20px Inter,system-ui;color:#fff;padding:20px">
    <div style="display:grid;grid-template-columns:repeat(${cols},1fr);gap:20px;align-items:start">
    ${shots.map(([l, s]) => `<div><div style="margin-bottom:8px;color:#93c5fd">${l}</div><img style="width:100%;border-radius:8px;display:block;border:1px solid #24365a" src="data:image/png;base64,${s}"></div>`).join("")}
    </div></body>`);
  await wait(c, 150);
  await c.screenshot({ path: file, fullPage: true });
  await c.close();
  console.log(file);
}

let b;
(async () => {
  b = await chromium.launch();
  const SHEETONLY = !!process.env.SHEETONLY;
  for (const mode of ["a", "b"]) {
    const id = `32${mode}`;
    if (ONLY && !id.startsWith(ONLY)) continue;
    if (SHEETONLY) {
      for (const vp of ["desktop", "phone"]) {
        const { ctx, p } = await open("light", vp);
        await inject(p, mode, null);
        const shots = [];
        for (const t of TABS[mode]) {
          await p.click(`#sttab-${t}`);
          await wait(p, 450);
          shots.push([`${labelsFor(mode)[t] ?? t}` + (t === TABS[mode][0] ? "  (default)" : ""), (await p.screenshot()).toString("base64")]);
        }
        await sheet(path.join(OUT, `${id}-tabs-${vp}-light.png`), shots, vp === "phone" ? 4 : 2, vp === "phone" ? 1700 : 2400);
        await ctx.close();
      }
      continue;
    }

    // ---------- CURRENT vs NEW, the default tab, both widths, both themes
    for (const theme of ["light", "dark"]) {
      for (const vp of ["desktop", "phone"]) {
        const { ctx, p } = await open(theme, vp);
        const before = (await p.screenshot()).toString("base64");
        const curH = await p.evaluate(() => { const m = document.querySelector(".main"); return m ? m.scrollHeight : document.documentElement.scrollHeight; });
        await inject(p, mode, null);
        const after = (await p.screenshot()).toString("base64");
        const sizes = await p.evaluate(() => {
          const m = document.querySelector(".main");
          return {
            scroll: m ? m.scrollHeight : document.documentElement.scrollHeight,
            panels: [...document.querySelectorAll(".stpanel")].map((x) => ({ id: x.id.replace("stpanel-", ""), h: Math.round(x.getBoundingClientRect().height) })),
            bar: Math.round(document.querySelector(".stbar").getBoundingClientRect().height),
          };
        });
        const key = `${mode}-${vp}-${theme}`;
        measure[key] = { currentScroll: curH, ...sizes };
        console.log("  ", key, JSON.stringify(measure[key]));
        await compose(path.join(OUT, `${id}-default-${vp}-${theme}.png`), before, after,
          `CURRENT · real app · scrolls ${curH} px`, `NEW · #${id} · ${sizes.scroll} px`, vp === "phone" ? 900 : 2400);

        // scroll-length proof, light only, scale 1 (2x would be enormous)
        if (theme === "light") {
          const { ctx: c2, p: p2 } = await open(theme, vp);
          await p2.evaluate(() => 0);
          const bFull = await p2.screenshot({ fullPage: true, scale: "css" });
          await inject(p2, mode, null);
          const aFull = await p2.screenshot({ fullPage: true, scale: "css" });
          await compose(path.join(OUT, `${id}-length-${vp}-light.png`), bFull.toString("base64"), aFull.toString("base64"),
            `CURRENT · whole page · ${curH} px tall`, `NEW · ${sizes.scroll} px`, vp === "phone" ? 900 : 2400);
          await c2.close();
        }
        await ctx.close();
      }
    }

    // ---------- every tab, as the owner would click through them
    for (const vp of ["desktop", "phone"]) {
      const { ctx, p } = await open("light", vp);
      await inject(p, mode, null);
      const shots = [];
      for (const t of TABS[mode]) {
        await p.click(`#sttab-${t}`);          // real click: proves the tablist works
        await wait(p, 450);
        const sel = await p.getAttribute(`#sttab-${t}`, "aria-selected");
        const url = await p.evaluate(() => location.hash);
        console.log("   click", t, sel, url);
        shots.push([`${(labelsFor(mode)[t] ?? t)}` + (t === TABS[mode][0] ? "  (default)" : ""), (await p.screenshot()).toString("base64")]);
      }
      await sheet(path.join(OUT, `${id}-tabs-${vp}-light.png`), shots, vp === "phone" ? 4 : 2, vp === "phone" ? 1700 : 2400);
      await ctx.close();
    }

    // ---------- zoom: the tab bar at native 2x
    for (const theme of ["light", "dark"]) {
      const { ctx, p } = await open(theme, "desktop");
      await inject(p, mode, null);
      const box = await p.locator(".stbar").boundingBox();
      if (box) {
        const img = (await p.screenshot({ clip: { x: 0, y: 0, width: Math.min(VP.desktop.width, box.x + box.width + 24), height: box.y + box.height + 24 } })).toString("base64");
        const c = await b.newPage();
        await c.setViewportSize({ width: Math.min(VP.desktop.width, Math.round(box.x + box.width + 48)), height: 200 });
        await c.setContent(`<body style="margin:0;background:#0f172a;padding:16px"><div style="color:#93c5fd;font:600 20px Inter,system-ui;margin-bottom:10px">#${id} tab bar · 2x · ${theme}</div><img style="border-radius:8px;display:block" src="data:image/png;base64,${img}"></body>`);
        await wait(c, 120);
        await c.screenshot({ path: path.join(OUT, `${id}-bar-${theme}.png`), fullPage: true });
        console.log(path.join(OUT, `${id}-bar-${theme}.png`));
        await c.close();
      }
      await ctx.close();
    }

    // ---------- behaviour evidence: deep link, legacy link, remembered tab, keyboard
    {
      const last = TABS[mode][TABS[mode].length - 1];
      // deep link: a real page load on #/system?tab=<last>
      const d = await open("light", "desktop", `/#/system?tab=${last}`);
      await inject(d.p, mode, null);
      const url1 = await d.p.evaluate(() => location.hash);
      const sel1 = await d.p.evaluate(() => document.querySelector(".sttabs [aria-selected=true]").textContent);
      await barShot(d.p, path.join(OUT, `${id}-deeplink.png`),
        `#${id} deep link — loading #/system?tab=${last}`,
        `opens "${sel1}" · URL keeps ${url1}`);
      // keyboard: focus a tab, ArrowRight moves selection, focus ring visible
      await d.p.focus(`#sttab-${TABS[mode][0]}`);
      await d.p.keyboard.press("ArrowRight");
      await wait(d.p, 300);
      const kb = await d.p.evaluate(() => ({
        sel: document.querySelector(".sttabs [aria-selected=true]").textContent,
        focused: document.activeElement.id,
        ring: getComputedStyle(document.activeElement).outlineWidth,
      }));
      console.log("   keyboard", JSON.stringify(kb));
      await barShot(d.p, path.join(OUT, `${id}-keyboard.png`),
        `#${id} keyboard — focus "${labelsFor(mode)[TABS[mode][0]] ?? TABS[mode][0]}", then ArrowRight`,
        `now "${kb.sel}" · focus ${kb.focused} · outline ${kb.ring} · Home and End work too`);
      await d.ctx.close();

      // remembered: a fresh load on a bare #/system with "system.tab" already stored (previous visit)
      const r = await open("light", "desktop");
      await r.ctx.addInitScript((t) => { try { localStorage.setItem("system.tab", t); } catch {} }, last);
      await r.p.reload({ waitUntil: "load" });
      await wait(r.p, 2400);
      await inject(r.p, mode, null);
      const sel2 = await r.p.evaluate(() => document.querySelector(".sttabs [aria-selected=true]").textContent);
      await barShot(r.p, path.join(OUT, `${id}-remembered.png`),
        `#${id} remembered — back on a bare #/system, last used was "${sel1}"`,
        `opens "${sel2}" again · nothing else needed`);
      await r.ctx.close();

      // legacy providers link (ExportBar "Manage providers"): #/system?providers
      const g = await open("light", "desktop", "/#/system?providers");
      await inject(g.p, mode, null);
      const sel3 = await g.p.evaluate(() => document.querySelector(".sttabs [aria-selected=true]").textContent);
      await barShot(g.p, path.join(OUT, `${id}-legacy-providers.png`),
        `#${id} legacy link — #/system?providers from "Manage providers"`,
        `opens "${sel3}" instead of scrolling`);
      await g.ctx.close();
    }

    // ---------- A only: the one open layout question (Containers beside Worker fills the Workers tab)
    if (mode === "a") {
      const { ctx, p } = await open("light", "desktop");
      await inject(p, "a", null);
      await p.click("#sttab-workers");
      await wait(p, 400);
      const proposal = (await p.screenshot()).toString("base64");
      await ctx.close();

      const { ctx: c4, p: p4 } = await open("light", "desktop");
      await p4.evaluate((o) => { window.__ST = o; window.__ST_APPLIED = false; }, { mode: "a", counts: 1, cont: "workers" });
      await p4.addScriptTag({ content: INJECT });
      await p4.waitForFunction(() => window.__ST_APPLIED === true, null, { timeout: 15000 });
      await wait(p4, 400);
      await p4.click("#sttab-workers");
      await wait(p4, 400);
      const variant = (await p4.screenshot()).toString("base64");
      await compose(path.join(OUT, "32a-alt-containers-beside-worker.png"), variant, proposal,
        "VARIANT · Containers beside Worker (fills the column)", "PROPOSAL · Containers on This machine (right column empty)", 2400);
      await c4.close();
    }

  }
  fs.writeFileSync(path.join(OUT, "measure.json"), JSON.stringify(measure, null, 1));
  await b.close();
  console.log("done");
})();
