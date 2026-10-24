/**
 * #42i (Dictation setup card) + #43 (Clear all history) — CURRENT vs NEW on the real app,
 * plus the state sheets.
 *
 *   APP_PORT=8010 design/whisper-ui/tools/run.sh p42i-p43-review.cjs
 *   APP_PORT=8010 ONLY=states42 design/whisper-ui/tools/run.sh p42i-p43-review.cjs
 *
 * CURRENT = the real System tabs untouched. NEW = the same page with changes/42i-dictation-setup.js
 * or changes/43-clear-history.js injected. Nothing is written to the app.
 * 2x device pixels, light + dark; pairs composed at the native pixel width of both sides.
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");

const APP = process.env.APP_URL || `http://host.docker.internal:${process.env.APP_PORT || 8010}`;
const ROOT = path.resolve(__dirname, "..");
const OUT = path.join(ROOT, "review-out/p42i-p43");
const C42 = fs.readFileSync(path.join(ROOT, "changes/42i-dictation-setup.js"), "utf8");
const C43 = fs.readFileSync(path.join(ROOT, "changes/43-clear-history.js"), "utf8");
fs.mkdirSync(OUT, { recursive: true });

const ONLY = process.env.ONLY || "";
const want = (g) => !ONLY || ONLY.split(",").includes(g);
const wait = (p, ms) => p.waitForTimeout(ms);
const url = (hash) => APP + "/" + hash;
let b;

async function open(theme, vp, hash) {
  const ctx = await b.newContext({ viewport: vp, deviceScaleFactor: 2, colorScheme: theme });
  await ctx.addInitScript((t) => {
    try {
      localStorage.setItem("theme", t);
    } catch (e) {}
  }, theme);
  const p = await ctx.newPage();
  p.on("pageerror", (e) => console.log("   !! pageerror", e.message));
  for (let i = 0; i < 6; i++) {
    try {
      await p.goto(url(hash), { waitUntil: "load", timeout: 30000 });
      break;
    } catch (e) {
      if (i === 5) throw e;
      await wait(p, 3000);
    }
  }
  await wait(p, 2200);
  await p.evaluate((t) => {
    document.documentElement.dataset.theme = t;
  }, theme);
  return { ctx, p };
}

async function inject42(p, state, where) {
  await p.evaluate(
    ([s, w]) => {
      window.__D42I = s;
      window.__D42I_WHERE = w;
    },
    [state, where || "machine"],
  );
  await p.addScriptTag({ content: C42 });
  await p.waitForSelector("#dict-card", { timeout: 8000 }).catch(() => console.log("   !! no #dict-card"));
  await wait(p, 500);
}

async function inject43(p, state) {
  await p.evaluate((s) => {
    window.__D43 = s;
  }, state);
  await p.addScriptTag({ content: C43 });
  await p.waitForSelector("#hist-block", { timeout: 8000 }).catch(() => console.log("   !! no #hist-block"));
  await wait(p, 500);
}

/** Scroll so the element's bottom sits 24 px above the viewport bottom (same on both sides). */
async function scrollToBottomOf(p, sel) {
  await p.evaluate((s) => {
    const el = document.querySelector(s);
    if (!el) return;
    el.scrollIntoView({ block: "end", inline: "nearest", behavior: "instant" });
  }, sel);
  await wait(p, 300);
  await p.evaluate(() => {
    // any scrollable ancestor (the app scrolls an inner container, not always window)
    const scrollers = [];
    for (let n = document.scrollingElement; n && n !== document.body; ) {
      if (n.scrollHeight > n.clientHeight) scrollers.push(n);
      n = n.firstElementChild;
    }
    const se = document.scrollingElement || document.documentElement;
    if (se.scrollTop > 0) se.scrollTop = se.scrollTop + 24;
  });
  await wait(p, 450);
}

/** Scroll every scrollable ancestor to its end (the app scrolls an inner container). */
async function scrollPageBottom(p) {
  await p.evaluate(() => {
    let n = document.getElementById("p-system");
    while (n) {
      if (n.scrollHeight > n.clientHeight + 2) n.scrollTop = n.scrollHeight;
      n = n.parentElement;
    }
    const se = document.scrollingElement || document.documentElement;
    if (se.scrollHeight > se.clientHeight + 2) se.scrollTop = se.scrollHeight;
  });
  await wait(p, 500);
}

const b64 = (f) => fs.readFileSync(f).toString("base64");

async function shoot(c, file) {
  await wait(c, 150);
  const h = await c.evaluate(() => {
    const kids = [...document.body.children].map((e) => e.getBoundingClientRect().bottom);
    return Math.ceil(Math.max(0, ...kids) + parseFloat(getComputedStyle(document.body).paddingBottom) + 4);
  });
  await c.setViewportSize({ width: c.viewportSize().width, height: h });
  await wait(c, 120);
  await c.screenshot({ path: file });
  await c.close();
  console.log("  " + path.basename(file));
}

async function pair(file, left, right, ll, rl, width, note) {
  const c = await b.newPage();
  await c.setViewportSize({ width, height: 900 });
  const pad = 26,
    gap = 26,
    cell = Math.floor((width - pad * 2 - gap) / 2);
  await c.setContent(`<body style="margin:0;background:#0b1220;font-family:Inter,system-ui;color:#e6edf8;padding:${pad}px">
    <div style="display:flex;gap:${gap}px;align-items:flex-start">
      <div style="width:${cell}px"><div style="font:600 21px Inter,system-ui;margin-bottom:9px">${ll}</div>
        <img style="width:100%;display:block;border-radius:9px" src="data:image/png;base64,${b64(left)}"></div>
      <div style="width:${cell}px"><div style="font:600 21px Inter,system-ui;margin-bottom:9px;color:#93c5fd">${rl}</div>
        <img style="width:100%;display:block;border-radius:9px" src="data:image/png;base64,${b64(right)}"></div>
    </div>
    ${note ? `<div style="font:400 14px Inter,system-ui;color:#8fa7c9;margin-top:13px">${note}</div>` : ""}
  </body>`);
  await shoot(c, file);
}

/** Grid of element shots, one column, each labelled. widths are CSS px. */
async function grid(file, width, cols, items) {
  const c = await b.newPage();
  await c.setViewportSize({ width, height: 700 });
  const cell = Math.floor((width - 20 * (cols + 1)) / cols);
  await c.setContent(`<body style="margin:0;background:#0b1220;font-family:Inter,system-ui;color:#e6edf8;padding:20px">
    <div style="display:grid;grid-template-columns:repeat(${cols},${cell}px);gap:18px 20px;align-items:start">
    ${items
      .map(
        ([l, f, note]) =>
          `<div><div style="font:600 16px Inter,system-ui;margin-bottom:3px">${l}</div>` +
          (note ? `<div style="font:400 13px Inter,system-ui;color:#8fa7c9;margin-bottom:7px">${note}</div>` : '<div style="height:7px"></div>') +
          `<img style="width:100%;display:block;border-radius:8px" src="data:image/png;base64,${b64(f)}"></div>`,
      )
      .join("")}
    </div></body>`);
  await shoot(c, file);
}

/** Screenshot one element (2x) into a file. */
async function el(p, sel, file) {
  const loc = p.locator(sel).first();
  if (!(await loc.count())) {
    console.log("   !! missing", sel);
    return null;
  }
  await loc.screenshot({ path: file });
  return file;
}

(async () => {
  b = await chromium.launch();
  const VP = { big: { width: 2560, height: 1440 }, std: { width: 1280, height: 800 } };

  for (const theme of ["light", "dark"]) {
    // ---------------------------------------------------------- 42i · This machine
    for (const [key, vp] of [["2560", VP.big], ["1280", VP.std]]) {
      if (!want("machine" + key)) continue;
      {
        const { ctx, p } = await open(theme, vp, "#/system");
        const cur = path.join(OUT, `tmp-42i-${key}-current-${theme}.png`);
        await p.screenshot({ path: cur });
        await inject42(p, "notset", "machine");
        const nw = path.join(OUT, `tmp-42i-${key}-new-${theme}.png`);
        await p.screenshot({ path: nw });
        await pair(
          path.join(OUT, `42i-machine-${key}-${theme}.png`),
          cur,
          nw,
          "CURRENT — no Dictation card anywhere",
          "NEW — #42i Dictation, one click, action top-right",
          vp.width * 4 + 52,
          "Same machine, same page. Sample data elsewhere on screen is the app's own.",
        );
        await ctx.close();
      }
    }

    // ---------------------------------------------------------- 42i · Wording (alternative)
    if (want("wording")) {
      const { ctx, p } = await open(theme, VP.std, "#/system?tab=text");
      const cur = path.join(OUT, `tmp-42i-wording-current-${theme}.png`);
      await p.screenshot({ path: cur });
      await inject42(p, "ready", "text");
      const nw = path.join(OUT, `tmp-42i-wording-new-${theme}.png`);
      await p.screenshot({ path: nw });
      await pair(
        path.join(OUT, `42i-wording-1280-${theme}.png`),
        cur,
        nw,
        "CURRENT — Wording: Vocabulary · Text model · Clean up",
        "OPTION B — the same card first in Wording",
          5172,
        "Option B only, so the placement can be chosen. In Wording the card has to live in a 495 px column — the footer wraps and the shortcut rows squeeze, which is the second reason to prefer This machine.",
      );
      await ctx.close();
    }

    // ---------------------------------------------------------- 43 · Storage & access
    {
      if (want("storage2560")) {
        const vp = VP.big;
        const { ctx, p } = await open(theme, vp, "#/system?tab=storage");
        const cur = path.join(OUT, `tmp-43-2560-current-${theme}.png`);
        await p.screenshot({ path: cur });
        await inject43(p, "idle");
        await wait(p, 400);
        const nw = path.join(OUT, `tmp-43-2560-new-${theme}.png`);
        await p.screenshot({ path: nw });
        await pair(
          path.join(OUT, `43-storage-2560-${theme}.png`),
          cur,
          nw,
          "CURRENT — Settings ends at Access",
          "NEW — #43 History block under Access",
          vp.width * 4 + 52,
          "Same page, same card, full 2560×1440 viewport. Sample counts (1,284 / 412 / 96 / 3.2 GB) are invented.",
        );
        await ctx.close();
      }
      if (want("storage1280")) {
        const vp = VP.std;
        const { ctx, p } = await open(theme, vp, "#/system?tab=storage");
        await scrollPageBottom(p);
        const cur = path.join(OUT, `tmp-43-1280-current-${theme}.png`);
        await p.screenshot({ path: cur });
        await inject43(p, "idle");
        await wait(p, 400);
        await scrollPageBottom(p);
        const nw = path.join(OUT, `tmp-43-1280-new-${theme}.png`);
        await p.screenshot({ path: nw });
        await pair(
          path.join(OUT, `43-storage-1280-${theme}.png`),
          cur,
          nw,
          "CURRENT — the page ends at Access",
          "NEW — #43 History block under Access",
          vp.width * 4 + 52,
          "Both sides scrolled to the bottom of the same page. Sample counts (1,284 / 412 / 96 / 3.2 GB) are invented.",
        );
        await ctx.close();
      }
    }

    // ---------------------------------------------------------- state sheets
    if (want("states42")) {
      const { ctx, p } = await open(theme, VP.std, "#/system");
      const shots = [];
      for (const [label, state, note] of [
        ["Not set up", "notset", "one primary action, top-right"],
        ["Not set up · what gets installed", "notset-open", "the four steps, no terminal"],
        ["Installing…", "installing", "four steps, no cancel"],
        ["Ready", "ready", "two reminders + autostart"],
        ["Recording a shortcut", "recording", "press the keys, Cancel"],
        ["New keys recorded", "apply", "Apply / Cancel before it is saved"],
        ["Conflict", "conflict", "taken by KWin — try another"],
        ["Error", "error", "names the folder, keeps the fallback"],
      ]) {
        await inject42(p, state, "machine");
        const f = path.join(OUT, `tmp-42i-state-${state}-${theme}.png`);
        await el(p, "#dict-card", f);
        shots.push([label, f, note]);
      }
      await grid(path.join(OUT, `42i-states-${theme}.png`), 1980, 1, shots);
      await ctx.close();
    }

    if (want("states43")) {
      const { ctx, p } = await open(theme, VP.std, "#/system?tab=storage");
      await scrollToBottomOf(p, "#stpanel-storage > .card");
      const shots = [];
      for (const [label, state, note] of [
        ["The row", "idle", "under Access, action right"],
        ["Confirm", "confirm", "the app's existing .confirm shape"],
        ["Deleting", "progress", "counts + bar, button disabled"],
        ["Done", "done", "what was deleted and freed"],
        ["Stopped", "error", "no silent partial delete"],
        ["Jobs running", "busy", "off until they finish"],
      ]) {
        await inject43(p, state);
        const f = path.join(OUT, `tmp-43-state-${state}-${theme}.png`);
        await el(p, "#hist-block", f);
        shots.push([label, f, note]);
      }
      await grid(path.join(OUT, `43-states-${theme}.png`), 2100, 2, shots);
      await ctx.close();
    }
  }
  await b.close();

  // drop the intermediate viewport shots, keep the composed sheets
  for (const f of fs.readdirSync(OUT)) if (f.startsWith("tmp-")) fs.unlinkSync(path.join(OUT, f));
})();
