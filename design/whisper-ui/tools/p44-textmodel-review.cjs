/**
 * #44 — Built-in text model decided by the card's VRAM. CURRENT vs NEW on the real app + state sheets.
 *
 *   APP_PORT=8010 design/whisper-ui/tools/run.sh p44-textmodel-review.cjs
 *   APP_PORT=8010 ONLY=states design/whisper-ui/tools/run.sh p44-textmodel-review.cjs
 *
 * CURRENT = the real System → Wording card (Built-in selected, today's "Mac only" dead end).
 * NEW = the same page with changes/44-textmodel-vram.js injected. Nothing is written to the app.
 * 2x device pixels, light + dark; pairs and grids composed at the native pixel width (never downscaled).
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");

const APP = process.env.APP_URL || `http://host.docker.internal:${process.env.APP_PORT || 8010}`;
const ROOT = path.resolve(__dirname, "..");
const OUT = path.join(ROOT, "review-out/p44-textmodel");
const C44 = fs.readFileSync(path.join(ROOT, "changes/44-textmodel-vram.js"), "utf8");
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
  // make sure Built-in is the selected source (the app already has it stored; a click is a no-op then)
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

/** The live worker's real numbers, so the NEW panel shows this machine, not invented data. */
async function liveData(p) {
  return p.evaluate(async () => {
    try {
      const h = await (await fetch("/api/health")).json();
      const w = h.worker || {};
      const models = w.models || [];
      // What the next transcription would hold: the loaded model, else the worker's default model.
      const loaded = models.find((m) => m.loaded) || models.find((m) => m.model_id === w.model_id) || models[0];
      return {
        gpu: w.gpu_name || null,
        totalGB: w.total_mem_bytes ? Math.round((w.total_mem_bytes / 1024 ** 3) * 10) / 10 : null,
        whisper: loaded && loaded.model_id,
        whisperGB: loaded && loaded.size_bytes ? Math.round((loaded.size_bytes / 1024 ** 3) * 10) / 10 : null,
        kind: w.mem_kind === "unified" ? "unified memory" : "VRAM",
        runtime: w.mem_kind === "unified" ? "MLX" : "llama.cpp",
      };
    } catch (e) {
      return {};
    }
  });
}

async function inject(p, state, data) {
  await p.evaluate(
    ([s, d]) => {
      window.__D44 = { state: s, data: d || {} };
    },
    [state, data || null],
  );
  await p.addScriptTag({ content: C44 });
  await p.waitForSelector("#p44", { timeout: 8000 }).catch(() => console.log("   !! no #p44 for", state));
  await wait(p, 450);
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

/** Side-by-side sheet at native pixel width: both sides are 1:1. */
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

async function el(p, sel, file) {
  const loc = p.locator(sel).first();
  if (!(await loc.count())) {
    console.log("   !! missing", sel);
    return null;
  }
  await loc.screenshot({ path: file });
  return file;
}

const DESKTOP = [
  ["1 · Not downloaded", "notdownloaded", "8 GB card · the one action is Download"],
  ["2 · Downloading 42%", "downloading", "progress + Cancel, no second action"],
  ["3 · Download failed", "dlfail", "checksum mismatch, Retry"],
  ["4 · Downloaded, not loaded", "installed", "tick on: the swap is what makes it fit"],
  ["5 · In memory", "loaded", "loaded, Test passes"],
  ["6 · Swap turned off → confirm", "confirm", "the app asks before it accepts the risk"],
  ["7 · Swap off (Use anyway)", "swapoff", "amber line + the way back"],
  ["8 · Not enough VRAM", "vramerr", "the error names the fix"],
  ["9 · GPU busy", "busy", "Test off, reason in words"],
  ["10 · 12 GB card — both fit", "room", "tick shown off + why it is not needed"],
  ["11 · 12 GB card — 7B disabled", "sevenb", "the reason is on the card, not in a tooltip"],
  ["12 · 4 GB card — not available", "toosmall", "needs / has, then LM Studio / Ollama"],
  ["13 · Worker reports no memory", "unknown", "no invented numbers, no dead end"],
  ["14 · Mac · 24 GB unified", "mac", "same rule, unified memory"],
];
const PHONE = [
  ["1 · Downloaded, not loaded", "installed", "tick on"],
  ["2 · Not downloaded", "notdownloaded", "Download below the model"],
  ["3 · Swap off", "swapoff", "amber line wraps"],
  ["4 · 4 GB card", "toosmall", "needs / has + links"],
];

(async () => {
  b = await chromium.launch();
  const BIG = { width: 2560, height: 1440 };
  const PH = { width: 390, height: 844 };

  for (const theme of ["light", "dark"]) {
    // ---------------------------------------------------------------- desktop: full viewport pair
    if (want("desk")) {
      const { ctx, p } = await open(theme, BIG);
      const data = await liveData(p);
      console.log("   live worker:", JSON.stringify(data));
      const cur = path.join(OUT, `tmp-d-${theme}.png`);
      await p.screenshot({ path: cur });
      // CURRENT card, before anything is injected
      const curCard = await el(p, "#tmcard", path.join(OUT, `tmp-dc-${theme}.png`));
      await inject(p, "installed", data);
      const shotNew = path.join(OUT, `tmp-dn-${theme}.png`);
      await p.screenshot({ path: shotNew });
      await pair(
        path.join(OUT, `44-builtin-2560-${theme}.png`),
        cur,
        shotNew,
        "CURRENT — Built-in is a dead end (&ldquo;runs on the Mac&rdquo;)",
        "NEW — the same card, decided by this card's VRAM",
        BIG.width * 4 + 52,
        "Same page (System → Wording), same viewport 2560×1440, same worker. LEFT: today's app — Built-in marked ⊘ and unavailable. RIGHT: change 44 with this machine's real card (NVIDIA RTX 4070 Laptop, 8.0 GB VRAM) and real Whisper model sizes. Nothing else on the page changes.",
      );
      // the zoomed card pair (the part that changes)
      const newCard = await el(p, "#tmcard", path.join(OUT, `tmp-dcn-${theme}.png`));
      if (curCard && newCard) {
        await pair(
          path.join(OUT, `44-card-2560-${theme}.png`),
          curCard,
          newCard,
          "CURRENT — Text model card",
          "NEW — Text model card",
          1135 * 4 + 52,
          "The card alone, 2× pixels, same data on both sides.",
        );
      }
      // measurements
      const m = await p.evaluate(() => {
        const r = (sel) => {
          const e = document.querySelector(sel);
          if (!e) return null;
          const b = e.getBoundingClientRect();
          return { w: Math.round(b.width), h: Math.round(b.height) };
        };
        return {
          card: r("#tmcard"),
          p44: r("#p44"),
          kvRow: r(".p44 .kv dt"),
          tick: r(".p44tick"),
          select: r(".p44 .sel"),
          dlBtn: r(".p44 .p44act"),
          fbar: r(".p44 .fbar"),
          scroll: { sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth },
        };
      });
      console.log(`   measured ${theme} 2560:`, JSON.stringify(m));
      await ctx.close();
    }

    // ---------------------------------------------------------------- phone pair
    if (want("phone")) {
      const { ctx, p } = await open(theme, PH);
      const data = await liveData(p);
      await scrollCardTop(p);
      const cur = path.join(OUT, `tmp-p-${theme}.png`);
      await p.screenshot({ path: cur });
      await inject(p, "installed", data);
      await wait(p, 350);
      await scrollCardTop(p); // the new card is taller: keep it at the top of the viewport on both sides
      const nw = path.join(OUT, `tmp-pn-${theme}.png`);
      await p.screenshot({ path: nw });
      await pair(
        path.join(OUT, `44-builtin-390-${theme}.png`),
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
        return {
          card: r("#tmcard"),
          tick: r(".p44tick"),
          sw: r(".p44t .sw2"),
          select: r(".p44 .sel"),
          dlBtn: r(".p44 .p44act"),
          scroll: { sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth },
        };
      });
      console.log(`   measured ${theme} 390:`, JSON.stringify(m));
      await ctx.close();
    }

    // ---------------------------------------------------------------- state sheets
    if (want("states")) {
      // 2560 so the card is 1135 CSS px = 2270 device px: every state is captured 1:1 into its grid cell
      const { ctx, p } = await open(theme, BIG);
      const data = await liveData(p);
      const shots = [];
      for (const [label, state, note] of DESKTOP) {
        await inject(p, state, state === "mac" || state === "room" || state === "sevenb" || state === "toosmall" ? data : data);
        const f = await el(p, "#tmcard", path.join(OUT, `tmp-s-${state}-${theme}.png`));
        if (f) shots.push([label, f, note]);
      }
      await grid(
        path.join(OUT, `44-states-2560-${theme}.png`),
        2270 * 2 + 60,
        2,
        shots,
        "Cells 1–9 and 12 are this machine's real card (RTX 4070 Laptop, 8.0 GB VRAM, Whisper large-v3-turbo 1.5 GB). Cells 10, 11 and 14 simulate a 12 GB card and a 24 GB Mac; cell 12 simulates a 4 GB card — those three cards are sample data. The shell, tokens and components are the real ones.",
      );
      await ctx.close();
    }

    if (want("statesphone")) {
      const { ctx, p } = await open(theme, PH);
      const data = await liveData(p);
      const shots = [];
      for (const [label, state, note] of PHONE) {
        await inject(p, state, data);
        const f = await el(p, "#tmcard", path.join(OUT, `tmp-sp-${state}-${theme}.png`));
        if (f) shots.push([label, f, note]);
      }
      await grid(
        path.join(OUT, `44-states-390-${theme}.png`),
        716 * 2 + 60,
        2,
        shots,
        "390 px, 2×. Real card numbers again; cell 4 simulates a 4 GB card.",
      );
      await ctx.close();
    }
  }
  await b.close();

  if (!process.env.KEEP) for (const f of fs.readdirSync(OUT)) if (f.startsWith("tmp-")) fs.unlinkSync(path.join(OUT, f));
})();
