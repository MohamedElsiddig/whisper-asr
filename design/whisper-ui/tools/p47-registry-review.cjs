/**
 * #47 — Built-in model registry rows. CURRENT vs NEW on the real app + state sheets.
 *
 *   APP_PORT=8010 design/whisper-ui/tools/run.sh p47-registry-review.cjs
 *   APP_PORT=8010 ONLY=states design/whisper-ui/tools/run.sh p47-registry-review.cjs
 *
 * CURRENT = the real System → Wording card (two rows: 3B / 7B).
 * NEW     = the same page with changes/47-registry.js injected (five rows, groups, tier chip).
 * 2x device pixels, light + dark; pairs and grids composed at the native pixel width (never downscaled).
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");

const APP = process.env.APP_URL || `http://host.docker.internal:${process.env.APP_PORT || 8010}`;
const ROOT = path.resolve(__dirname, "..");
const OUT = path.join(ROOT, "review-out/p47-registry");
const C47 = fs.readFileSync(path.join(ROOT, "changes/47-registry.js"), "utf8");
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
      await p.goto(APP + "/#/system?tab=text", { waitUntil: "load", timeout: 30000 });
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
  const sel = await p.evaluate(() => {
    const btn = document.querySelector("#tmcard .seg button:nth-child(3)");
    return btn ? btn.getAttribute("aria-pressed") : null;
  });
  if (sel !== "true") {
    console.log("   · Built-in not selected, clicking it");
    await p.click("#tmcard .seg button:nth-child(3)");
    await wait(p, 1500);
  }
  return { ctx, p };
}

async function inject(p, state) {
  await p.evaluate((s) => {
    // The prototype is a plain script: re-injection needs a clean row, so reload between states.
    // 47g: the Context states drive the row themselves; the old "pin to 16K" helper must stay out.
    window.__D47 = { state: s, ctx: !String(s).startsWith("ctx") };
  }, state);
  await p.addScriptTag({ content: C47 });
  await wait(p, 380);
}

/** Put the card's top edge near the top of the viewport — repeated, because the page settles after load. */
async function scrollCardTop(p) {
  for (let i = 0; i < 4; i++) {
    const top = await p.evaluate(() => {
      const card = document.querySelector("#tmcard");
      if (!card) return null;
      const t = card.getBoundingClientRect().top;
      const off = 128; // clear the sticky topbar (60) + tab bar (57)
      if (Math.abs(t - off) < 3) return null;
      window.scrollTo(0, Math.max(0, t + window.scrollY - off));
      return Math.round(t);
    });
    await wait(p, 350);
    if (top === null) break;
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

/** Grid of element shots, each labelled. */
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

/** Element shot. The phone's sticky top bar / tab strip overlap an element scrolled to y=0, so the bars are
 *  un-stuck for the capture only — the card is what the sheet is about. */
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

const DESKTOP = [
  ["47a · five rows, no Legacy group", "pick5", "Suggested on 3.5-2B; the two 9B rows are blocked"],
  ["47a · the 4B is listed, with its cost", "fourb", "not Suggested; ~4.2 GB at 16K, ~5.8 GB at 32K"],
  ["47a · nothing downloaded yet", "new", "Suggested 2B, Download in the one action slot"],
  ["47a · downloading the suggested model", "dl", "Cancel replaces Download, progress under the row"],
  ["47a · installed and loaded", "suggloaded", "chip + status + Remove on one row"],
  ["47c · two 9B rows are too big for this card", "pick5", "one merged sentence, the two 9B names, `at least 12 GB`"],
  ["47c · a 12 GB card takes both 9B rows", "twelve", "nothing is blocked; the tick is off + why"],
  ["47e · the worker's llama.cpp is too old", "old", "all five rows listed, greyed, one rebuild sentence"],
  ["47f · installed, idle", "rmidle", "the action sits at the row's right end"],
  ["47f · confirm", "rmconfirm", "the row asks once; Cancel / Remove"],
  ["47f-A · loaded (recommended): Unload in the slot", "rmunload", "one click unblocks Remove"],
  ["47f · removed", "rmdone", "Not downloaded + `Removed — 2.0 GB freed.` + Download"],
];
// Owner decision 2026-10-26 (Qwen2.5 gone): the community distills and the migration off 2.5.
const MIGRATE = [
  ["3.8 rows blocked — no thinking suppression yet", "distill", "one sentence for the cause, the rows stay listed"],
  ["post-strip: the same rows are available", "distill-ok", "`experimental` tag + what it may do"],
  ["a 3.8 model saved", "distill-saved", "`Community distill · English only` under the facts"],
  ["migration · the old model is kept", "migrate", "`…is kept until this one is ready.` + Remove once safe"],
  ["migration · downloading the new model", "migrate-dl", "clean-ups still use the old model"],
  ["migration · the old model removed", "migrate-done", "`Removed the old model — 2.0 GB freed.`"],
];
const CTX_DESKTOP = [
  ["47g · the Context row, with `Custom…`", "ctx", "the presets stay; a fourth option opens the panel"],
  ["47g · Custom… open — 40K fits", "ctxpanel", "estimate from the model's own slope, Apply on"],
  ["47g · Custom… 64K — does not fit", "ctxbig", "+8.4 GB estimated, needs 10.0 GB of 8.0 → Apply off"],
  ["47g · past the model's maximum", "ctxrange", "300K on a 256K model — never clamped, Apply off"],
  ["47g · applied and measured", "ctxmeasured", "no (estimated) once this card has run it"],
  ["47g · the worker refused the reload (507)", "ctx507", "the old context stays; two ways out"],
];
const CTX_PHONE = [
  ["47g · Custom… open", "ctxpanel", "input 40 px, estimate wraps, buttons split"],
  ["47g · does not fit", "ctxbig", "the reason is a sentence, Apply off"],
  ["47g · applied (custom)", "ctxmeasured", "the option label says (custom)"],
];
const PHONE = [
  ["47a · five rows, Suggested 2B", "pick5", "chip under the 40 px select, Download right"],
  ["47a · the 4B, listed not suggested", "fourb", "its cost line wraps under the facts"],
  ["47a · nothing downloaded", "new", "facts wrap, no sideways scroll"],
  ["47e · runtime too old", "old", "the rebuild line wraps to two lines"],
  ["3.8 rows blocked", "distill", "the reasoning sentence wraps under the facts"],
  ["migration · the old model kept", "migrate", "the keep line + Remove under the facts"],
  ["47f · Remove from disk + confirm", "rmconfirm", "the confirm spans the row"],
];

(async () => {
  b = await chromium.launch();
  const BIG = { width: 2560, height: 1440 };
  const PH = { width: 390, height: 844 };

  for (const theme of ["light", "dark"]) {
    // ---------------------------------------------------------------- desktop: full viewport pair
    if (want("desk")) {
      const { ctx, p } = await open(theme, BIG);
      const cur = path.join(OUT, `tmp-d-${theme}.png`);
      await p.screenshot({ path: cur });
      const curCard = await el(p, "#tmcard", path.join(OUT, `tmp-dc-${theme}.png`));
      await inject(p, "legacy");
      const shotNew = path.join(OUT, `tmp-dn-${theme}.png`);
      await p.screenshot({ path: shotNew });
      await pair(
        path.join(OUT, `47-rows-2560-${theme}.png`),
        cur,
        shotNew,
        "CURRENT — two models, no groups, no tier",
        "NEW — five registry rows, Current / Legacy, tier chip",
        BIG.width * 4 + 52,
        "Same page (System → Wording), same viewport 2560×1440, same card, same worker. LEFT: today's app — 3B / 7B only. RIGHT: change #47 with the worker's registry (Qwen3.5 rows are sample data; the Qwen2.5 rows, card, GPU and 8.0 GB are real). The NEW side is pinned to the 16K default so its five rows compare; the live card is on 32K. Nothing else on the page changes.",
      );
      const newCard = await el(p, "#tmcard", path.join(OUT, `tmp-dcn-${theme}.png`));
      if (curCard && newCard) {
        await pair(
          path.join(OUT, `47-card-2560-${theme}.png`),
          curCard,
          newCard,
          "CURRENT — Text model card",
          "NEW — Text model card",
          1135 * 4 + 52,
          "The card alone, 2× pixels. The Built-in panel is the only part that changes. The NEW side quotes the loaded figures at the built-in model's 16K default so the five rows are comparable; the live card (CURRENT) is on 32K, which is why its 3B row reads 4.3 GB.",
        );
      }
      const m = await p.evaluate(() => {
        const r = (sel) => {
          const e = document.querySelector(sel);
          if (!e) return null;
          const b = e.getBoundingClientRect();
          return { w: Math.round(b.width), h: Math.round(b.height) };
        };
        const kv = document.querySelector("#tmcard dl.kv.tm");
        return {
          card: r("#tmcard"),
          modelRow: kv ? Math.round(kv.children[3].getBoundingClientRect().height) : null,
          select: r("#tm-bi-model"),
          chip: r(".p47chip"),
          facts: r(".tmodel .kv dd .tmsub"),
          slot: r(".tmodel .kv dd > .btn, .tmodel .kv dd > .tmst"),
          scroll: { sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth },
        };
      });
      console.log(`   measured ${theme} 2560:`, JSON.stringify(m));
      await ctx.close();
    }

    // ---------------------------------------------------------------- phone pair
    if (want("phone")) {
      const { ctx, p } = await open(theme, PH);
      // Full page from the top: un-stick the bars so no sticky copy is drawn mid-page, and no card is cut.
      await p.addStyleTag({ content: ".top, .mtabs, .stbar { position: static !important; }" }).catch(() => {});
      await scrollCardTop(p);
      const cur = path.join(OUT, `tmp-p-${theme}.png`);
      const curH = await p.evaluate(() => Math.round(document.querySelector("#tmcard").getBoundingClientRect().height));
      await p.evaluate(() => window.scrollTo(0, 0));
      await wait(p, 200);
      await p.screenshot({ path: cur, fullPage: true });
      await inject(p, "legacy");
      await wait(p, 350);
      await scrollCardTop(p);
      const nw = path.join(OUT, `tmp-pn-${theme}.png`);
      await p.evaluate(() => window.scrollTo(0, 0));
      await wait(p, 200);
      await p.screenshot({ path: nw, fullPage: true });
      await pair(
        path.join(OUT, `47-rows-390-${theme}.png`),
        cur,
        nw,
        "CURRENT — 390 px",
        "NEW — 390 px",
        390 * 4 + 52,
        "390×844, 2×, both sides scrolled so the card sits at the top. No horizontal scroll on either side (scrollWidth = clientWidth = 390).",
      );
      const m = await p.evaluate(() => {
        const r = (sel) => {
          const e = document.querySelector(sel);
          if (!e) return null;
          const b = e.getBoundingClientRect();
          return { w: Math.round(b.width), h: Math.round(b.height) };
        };
        const kv = document.querySelector("#tmcard dl.kv.tm");
        return {
          card: r("#tmcard"),
          modelRow: kv ? Math.round(kv.children[3].getBoundingClientRect().height) : null,
          select: r("#tm-bi-model"),
          chip: r(".p47chip"),
          slot: r(".tmodel .kv dd > .btn, .tmodel .kv dd > .tmst"),
          scroll: { sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth },
        };
      });
      console.log(`   measured ${theme} 390: current card ${curH}px,`, JSON.stringify(m));
      await ctx.close();
    }

    // ---------------------------------------------------------------- state sheets
    if (want("states")) {
      const { ctx, p } = await open(theme, BIG);
      const shots = [];
      for (const [label, state, note] of DESKTOP) {
        if (shots.length) {
          await p.reload({ waitUntil: "load" });
          await wait(p, 1800);
          await p.evaluate((t) => {
            document.documentElement.dataset.theme = t;
          }, theme);
          const sel = await p.evaluate(() => document.querySelector("#tmcard .seg button:nth-child(3)")?.getAttribute("aria-pressed"));
          if (sel !== "true") {
            await p.click("#tmcard .seg button:nth-child(3)");
            await wait(p, 1200);
          }
        }
        await inject(p, state);
        const f = await el(p, "#tmcard", path.join(OUT, `tmp-s-${state}-${shots.length}-${theme}.png`));
        if (f) shots.push([label, f, note]);
      }
      await grid(
        path.join(OUT, `47-states-2560-${theme}.png`),
        2270 * 2 + 60,
        2,
        shots,
        "The card is the real one (real GPU, 8.0 GB, real Whisper figures, the app's own classes). Every Qwen3.5 row is SAMPLE DATA — sizes and loaded figures from the #47 proposal at the 16K default context; the two Qwen2.5 rows are the real registry. Cell 3 is a simulated 12 GB card (the merge quotes its own figure); the rest are this 8 GB machine.",
      );
      await ctx.close();
    }

    if (want("migrate")) {
      const { ctx, p } = await open(theme, BIG);
      const shots = [];
      for (const [label, state, note] of MIGRATE) {
        if (shots.length) {
          await p.reload({ waitUntil: "load" });
          await wait(p, 1800);
          await p.evaluate((t) => {
            document.documentElement.dataset.theme = t;
          }, theme);
          const sel = await p.evaluate(() => document.querySelector("#tmcard .seg button:nth-child(3)")?.getAttribute("aria-pressed"));
          if (sel !== "true") {
            await p.click("#tmcard .seg button:nth-child(3)");
            await wait(p, 1200);
          }
        }
        await inject(p, state);
        const f = await el(p, "#tmcard", path.join(OUT, `tmp-m-${state}-${theme}.png`));
        if (f) shots.push([label, f, note]);
      }
      await grid(
        path.join(OUT, `47-migrate-2560-${theme}.png`),
        2270 * 2 + 60,
        2,
        shots,
        "Owner decision 2026-10-26: Qwen2.5 is gone from the registry. The three 3.8 rows are community distills (English only); while thinking suppression is not shipped they are blocked with one sentence, and after it ships they are usable with an `experimental` tag. The migration cells show the old 2.5 file being kept until the new model is ready, then removed. Sizes and loaded figures are SAMPLE DATA at the 16K default; the card, GPU and 8.0 GB are the real machine.",
      );
      await ctx.close();
    }

    if (want("statesphone")) {
      const { ctx, p } = await open(theme, PH);
      // Full page from the top: un-stick the bars so no sticky copy is drawn mid-page, and no card is cut.
      await p.addStyleTag({ content: ".top, .mtabs, .stbar { position: static !important; }" }).catch(() => {});
      const shots = [];
      for (const [label, state, note] of PHONE) {
        if (shots.length) {
          await p.reload({ waitUntil: "load" });
          await wait(p, 1800);
          await p.evaluate((t) => {
            document.documentElement.dataset.theme = t;
          }, theme);
          const sel = await p.evaluate(() => document.querySelector("#tmcard .seg button:nth-child(3)")?.getAttribute("aria-pressed"));
          if (sel !== "true") {
            await p.click("#tmcard .seg button:nth-child(3)");
            await wait(p, 1200);
          }
        }
        await inject(p, state);
        const f = await el(p, "#tmcard", path.join(OUT, `tmp-sp-${state}-${shots.length}-${theme}.png`));
        if (f) shots.push([label, f, note]);
      }
      await grid(
        path.join(OUT, `47-states-390-${theme}.png`),
        716 * 2 + 60,
        2,
        shots,
        "390 px, 2×, the real card. scrollWidth = clientWidth = 390 in every cell.",
      );
      await ctx.close();
    }
  }
  for (const theme of ["light", "dark"]) {
    if (want("ctx")) {
      const { ctx, p } = await open(theme, BIG);
      const shots = [];
      for (const [label, state, note] of CTX_DESKTOP) {
        if (shots.length) {
          await p.reload({ waitUntil: "load" });
          await wait(p, 1800);
          await p.evaluate((t) => {
            document.documentElement.dataset.theme = t;
          }, theme);
          const sel = await p.evaluate(() => document.querySelector("#tmcard .seg button:nth-child(3)")?.getAttribute("aria-pressed"));
          if (sel !== "true") {
            await p.click("#tmcard .seg button:nth-child(3)");
            await wait(p, 1200);
          }
        }
        await inject(p, state);
        const f = await el(p, "#tmcard", path.join(OUT, `tmp-c-${state}-${theme}.png`));
        if (f) shots.push([label, f, note]);
      }
      await grid(
        path.join(OUT, `47-ctx-2560-${theme}.png`),
        2270 * 2 + 60,
        2,
        shots,
        "47g · Context: presets + Custom (native max), owner 2026-10-26 — supersedes the fixed 44f 8K/16K/32K list. The saved model in these cells is qwen3.5-4b (256K native, sample data), which is why the preset costs are higher than the 3B's in the other sheets. The slope, the cap and the free-VRAM figure are the worker's; the card only formats them.",
      );
      await ctx.close();
    }
    if (want("ctxphone")) {
      const { ctx, p } = await open(theme, PH);
      await p.addStyleTag({ content: ".top, .mtabs, .stbar { position: static !important; }" }).catch(() => {});
      const shots = [];
      for (const [label, state, note] of CTX_PHONE) {
        if (shots.length) {
          await p.reload({ waitUntil: "load" });
          await wait(p, 1800);
          await p.evaluate((t) => {
            document.documentElement.dataset.theme = t;
          }, theme);
          const sel = await p.evaluate(() => document.querySelector("#tmcard .seg button:nth-child(3)")?.getAttribute("aria-pressed"));
          if (sel !== "true") {
            await p.click("#tmcard .seg button:nth-child(3)");
            await wait(p, 1200);
          }
        }
        await inject(p, state);
        const f = await el(p, "#tmcard", path.join(OUT, `tmp-cp-${state}-${theme}.png`));
        if (f) shots.push([label, f, note]);
      }
      await grid(
        path.join(OUT, `47-ctx-390-${theme}.png`),
        716 * 2 + 60,
        2,
        shots,
        "47g at 390 px: the select is 40 px, the panel is full width, the input is 40 px with its K suffix, the estimate wraps to two lines and the buttons split the width. scrollWidth = clientWidth = 390.",
      );
      await ctx.close();
    }
  }
  await b.close();

  if (!process.env.KEEP) for (const f of fs.readdirSync(OUT)) if (f.startsWith("tmp-")) fs.unlinkSync(path.join(OUT, f));
})();
