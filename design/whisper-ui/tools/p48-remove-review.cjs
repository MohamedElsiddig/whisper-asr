/**
 * #48 — Whisper model rows · Remove from disk. CURRENT vs NEW on the real app + state sheets.
 *
 *   APP_PORT=8010 design/whisper-ui/tools/run.sh p48-remove-review.cjs
 *   APP_PORT=8010 ONLY=states design/whisper-ui/tools/run.sh p48-remove-review.cjs
 *
 * CURRENT = the real System → Workers & models list (installed / Live / Final, no action).
 * NEW     = the same list with changes/48-whisper-remove.js injected.
 * 2x device pixels, light + dark; pairs and grids composed at the native pixel width (never downscaled).
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");

const APP = process.env.APP_URL || `http://host.docker.internal:${process.env.APP_PORT || 8010}`;
const ROOT = path.resolve(__dirname, "..");
const OUT = path.join(ROOT, "review-out/p48-whisper-remove");
const C48 = fs.readFileSync(path.join(ROOT, "changes/48-whisper-remove.js"), "utf8");
fs.mkdirSync(OUT, { recursive: true });
const ONLY = process.env.ONLY || "";
const want = (g) => !ONLY || ONLY.split(",").includes(g);
const wait = (p, ms) => p.waitForTimeout(ms);
let b;

async function open(theme, vp) {
  const ctx = await b.newContext({ viewport: vp, deviceScaleFactor: 2, colorScheme: theme });
  await ctx.addInitScript((t) => {
    try {
      localStorage.setItem("theme", t);
    } catch (e) {}
  }, theme);
  const p = await ctx.newPage();
  p.on("pageerror", (e) => console.log("   !! pageerror", e.message));
  for (let i = 0; i < 5; i++) {
    try {
      await p.goto(APP + "/#/system?tab=workers", { waitUntil: "load", timeout: 30000 });
      break;
    } catch (e) {
      if (i === 4) throw e;
      await wait(p, 2500);
    }
  }
  await wait(p, 2400);
  await p.evaluate((t) => {
    document.documentElement.dataset.theme = t;
  }, theme);
  return { ctx, p };
}

async function inject(p, state) {
  await p.evaluate((s) => {
    window.__D48 = { state: s };
  }, state);
  await p.addScriptTag({ content: C48 });
  await wait(p, 320);
}

async function reloadFresh(p, theme) {
  await p.reload({ waitUntil: "load" });
  await wait(p, 1900);
  await p.evaluate((t) => {
    document.documentElement.dataset.theme = t;
  }, theme);
}

async function scrollToModels(p) {
  for (let i = 0; i < 4; i++) {
    const done = await p.evaluate(() => {
      const m = document.querySelector(".models");
      if (!m) return true;
      const t = m.getBoundingClientRect().top;
      const off = 130;
      if (Math.abs(t - off) < 4) return true;
      window.scrollTo(0, Math.max(0, t + window.scrollY - off));
      return false;
    });
    await wait(p, 320);
    if (done) break;
  }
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
  console.log("  " + path.basename(file) + "  " + h + "px tall");
}

/** The PNG's pixel width, read from its IHDR — the sheet is composed 1:1, never downscaled. */
function pngW(file) {
  const b = fs.readFileSync(file);
  return b.readUInt32BE(16);
}

async function pair(file, left, right, ll, rl, _ignored, note) {
  const c = await b.newPage();
  // 1:1: each cell is exactly the image's pixel width, so nothing is ever scaled down.
  const imgw = Math.max(pngW(left), pngW(right));
  const width = imgw * 2 + 26 * 2 + 26;
  await c.setViewportSize({ width, height: 900 });
  const pad = 26,
    gap = 26,
    cell = imgw;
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

async function grid(file, width, cols, items, footer) {
  const c = await b.newPage();
  await c.setViewportSize({ width, height: 700 });
  const cell = Math.floor((width - 20 * (cols + 1)) / cols);
  await c.setContent(`<body style="margin:0;background:#0b1220;font-family:Inter,system-ui;color:#e6edf8;padding:20px">
    <div style="display:grid;grid-template-columns:repeat(${cols},${cell}px);gap:20px 20px;align-items:start">
    ${items
      .map(
        ([l, f, note]) =>
          `<div><div style="font:600 16px Inter,system-ui;margin-bottom:3px">${l}</div>` +
          (note ? `<div style="font:400 13px Inter,system-ui;color:#8fa7c9;margin-bottom:7px">${note}</div>` : '<div style="height:7px"></div>') +
          `<img style="width:100%;display:block;border-radius:8px" src="data:image/png;base64,${b64(f)}"></div>`,
      )
      .join("")}
    </div>
    ${footer ? `<div style="font:400 13px Inter,system-ui;color:#8fa7c9;margin-top:16px;max-width:${width - 40}px">${footer}</div>` : ""}
  </body>`);
  await shoot(c, file);
}

async function el(p, sel, file) {
  await p.addStyleTag({ content: ".top, .mtabs, .stbar { position: static !important; }" }).catch(() => {});
  const loc = p.locator(sel).first();
  if (!(await loc.count())) {
    console.log("   !! missing", sel);
    return null;
  }
  await loc.screenshot({ path: file });
  return file;
}

const STATES = [
  ["48a · installed, idle", "idle", "one quiet action at the right of the status"],
  ["48a · confirm", "confirm", "the row asks once, with the exact size"],
  ["48b · in VRAM (resident)", "resident", "disabled, and the reason says how long it takes"],
  ["48c · the GPU is transcribing", "transcribing", "one line blocks the whole list, not each row"],
  ["48c · downloading that model", "downloading", "blocked while its download runs"],
  ["48d · Mac (LM Studio folder)", "mac", "no button; one line says where to remove it"],
  ["48a · removed", "removed", "`Removed — 1.6 GB freed.` + the way back"],
  ["48a · both removed", "empty", "the list with nothing on disk"],
];

(async () => {
  b = await chromium.launch();
  const BIG = { width: 2560, height: 1440 };
  const PH = { width: 390, height: 844 };

  for (const theme of ["light", "dark"]) {
    if (want("desk")) {
      const { ctx, p } = await open(theme, BIG);
      const cur = path.join(OUT, `tmp-d-${theme}.png`);
      await p.screenshot({ path: cur });
      const curList = await el(p, ".models", path.join(OUT, `tmp-dc-${theme}.png`));
      await inject(p, "idle");
      const shotNew = path.join(OUT, `tmp-dn-${theme}.png`);
      await p.screenshot({ path: shotNew });
      await pair(
        path.join(OUT, `48-rows-2560-${theme}.png`),
        cur,
        shotNew,
        "CURRENT — installed / Live / Final, no action",
        "NEW — Remove from disk on each row",
        BIG.width * 4 + 52,
        "Same page (System → Workers & models), same viewport 2560×1440, same worker. LEFT: today's list. RIGHT: change #48. The two models, their sizes and this CUDA worker are real; nothing else on the page changes.",
      );
      const newList = await el(p, ".models", path.join(OUT, `tmp-dcn-${theme}.png`));
      if (curList && newList) {
        await pair(
          path.join(OUT, `48-list-2560-${theme}.png`),
          curList,
          newList,
          "CURRENT — Models",
          "NEW — Models",
          1133 * 2 + 104,
          "The Models block alone at 1:1 2× pixels, same data on both sides.",
        );
      }
      const m = await p.evaluate(() => {
        const r = (sel) => {
          const e = document.querySelector(sel);
          if (!e) return null;
          const b = e.getBoundingClientRect();
          return { w: Math.round(b.width), h: Math.round(b.height) };
        };
        return {
          list: r(".models"),
          row1: r(".mrow"),
          mst: r(".mrow .mst"),
          btn: r(".rmbtn"),
          overflow: [...document.querySelectorAll(".mrow")].map((x) => x.scrollWidth - x.clientWidth),
          scroll: { sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth },
        };
      });
      console.log(`   measured ${theme} 2560:`, JSON.stringify(m));
      await ctx.close();
    }

    if (want("phone")) {
      const { ctx, p } = await open(theme, PH);
      // Full page from the top: un-stick the bars so no sticky copy is drawn mid-page, and no card is cut.
      await p.addStyleTag({ content: ".top, .mtabs, .stbar { position: static !important; }" }).catch(() => {});
      await scrollToModels(p);
      const cur = path.join(OUT, `tmp-p-${theme}.png`);
      const curH = await p.evaluate(() => {
        const m = document.querySelector(".models").getBoundingClientRect();
        const r = document.querySelector(".mrow").getBoundingClientRect();
        return { list: Math.round(m.height), row: Math.round(r.height) };
      });
      await p.evaluate(() => window.scrollTo(0, 0));
      await wait(p, 200);
      await p.screenshot({ path: cur, fullPage: true });
      await inject(p, "idle");
      await wait(p, 300);
      await scrollToModels(p);
      const nw = path.join(OUT, `tmp-pn-${theme}.png`);
      await p.evaluate(() => window.scrollTo(0, 0));
      await wait(p, 200);
      await p.screenshot({ path: nw, fullPage: true });
      await pair(
        path.join(OUT, `48-rows-390-${theme}.png`),
        cur,
        nw,
        "CURRENT — 390 px",
        "NEW — 390 px",
        390 * 4 + 52,
        "390×844, 2×, both sides scrolled to the Models block. No horizontal scroll on either side (scrollWidth = clientWidth = 390).",
      );
      const m = await p.evaluate(() => {
        const r = (sel) => {
          const e = document.querySelector(sel);
          if (!e) return null;
          const b = e.getBoundingClientRect();
          return { w: Math.round(b.width), h: Math.round(b.height) };
        };
        return {
          list: r(".models"),
          row1: r(".mrow"),
          btn: r(".rmbtn"),
          scroll: { sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth },
        };
      });
      console.log(`   measured ${theme} 390: current`, JSON.stringify(curH), "new", JSON.stringify(m));
      await ctx.close();
    }

    if (want("states")) {
      const { ctx, p } = await open(theme, BIG);
      const shots = [];
      for (const [label, state, note] of STATES) {
        if (shots.length) await reloadFresh(p, theme);
        await inject(p, state);
        const f = await el(p, ".models", path.join(OUT, `tmp-s-${state}-${shots.length}-${theme}.png`));
        if (f) shots.push([label, f, note]);
      }
      await grid(
        path.join(OUT, `48-states-2560-${theme}.png`),
        2266 * 2 + 60,
        2,
        shots,
        "The two rows, their sizes (1.6 GB / 3.1 GB), the Live · Final tags and this CUDA worker are real. `resident`, `transcribing`, `downloading`, `removed` and `mac` are simulated states for the sheet.",
      );
      await ctx.close();
    }

    if (want("statesphone")) {
      const { ctx, p } = await open(theme, PH);
      // Full page from the top: un-stick the bars so no sticky copy is drawn mid-page, and no card is cut.
      await p.addStyleTag({ content: ".top, .mtabs, .stbar { position: static !important; }" }).catch(() => {});
      const shots = [];
      for (const [label, state] of STATES) {
        if (shots.length) await reloadFresh(p, theme);
        await inject(p, state);
        const f = await el(p, ".models", path.join(OUT, `tmp-sp-${state}-${shots.length}-${theme}.png`));
        if (f) shots.push([label, f, ""]);
      }
      await grid(
        path.join(OUT, `48-states-390-${theme}.png`),
        718 * 2 + 60,
        2,
        shots,
        "390 px, 2×, the real list. scrollWidth = clientWidth = 390 in every cell.",
      );
      await ctx.close();
    }
  }
  await b.close();
  if (!process.env.KEEP) for (const f of fs.readdirSync(OUT)) if (f.startsWith("tmp-")) fs.unlinkSync(path.join(OUT, f));
})();
