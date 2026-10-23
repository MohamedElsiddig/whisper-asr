/**
 * P3.8 · S5 (#37 Text model, #38 Clean up) — CURRENT vs NEW captures on the real console.
 *
 *   APP_PORT=8010 design/whisper-ui/tools/run.sh p38-cleanup-review.cjs
 *   APP_PORT=8010 ONLY=a,b design/whisper-ui/tools/run.sh p38-cleanup-review.cjs
 *
 * CURRENT = the real pages (System → Wording with its dashed "Text model" placeholder; a job view
 *           with no clean-up at all).
 * NEW     = the same pages with changes/37-text-model.js / changes/38-cleanup.js injected.
 * Nothing is written to the app. The job and the vocabulary are SAMPLE DATA served to the real app
 * (the owner's recording is private): the shell, cards, toolbar, tokens and components are the real
 * ones. Every name, latency, size and sentence in the sample is invented.
 *
 * 2× device pixels, 2560×1440 and 390×844, light + dark. Sheets are composed at 5120 (desktop) and
 * 1600 (phone) and never downscaled.
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");
const S = require("./p38-cleanup-sample.cjs");

const APP = process.env.APP_URL || `http://host.docker.internal:${process.env.APP_PORT || 8010}`;
const ROOT = path.resolve(__dirname, "..");
const OUT = path.join(ROOT, "review-out/p38-cleanup");
const T37 = fs.readFileSync(path.join(ROOT, "changes/37-text-model.js"), "utf8");
const C38 = fs.readFileSync(path.join(ROOT, "changes/38-cleanup.js"), "utf8");
fs.mkdirSync(OUT, { recursive: true });

const VP = { desktop: { width: 2560, height: 1440 }, phone: { width: 390, height: 844 } };
const W = { desktop: 5120, phone: 1600 };
const ONLY = process.env.ONLY || "";
const want = (g) => !ONLY || ONLY.split(",").includes(g);
const wait = (p, ms) => p.waitForTimeout(ms);
const measure = {};
let b;

async function open(theme, vp, hash, opts = {}) {
  const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, colorScheme: theme });
  await ctx.addInitScript((t) => {
    try {
      localStorage.setItem("theme", t);
      localStorage.setItem("system.tab", "text");
    } catch (e) {}
  }, theme);
  const p = await ctx.newPage();
  p.on("pageerror", (e) => console.log("   !! pageerror", e.message));
  if (opts.mock !== false) await S.mock(p, opts.mockOpts || {});
  for (let i = 0; i < 8; i++) {
    try {
      await p.goto(APP + hash, { waitUntil: "load", timeout: 30000 });
      break;
    } catch (e) {
      if (i === 7) throw e;
      console.log("   .. retry", hash, e.message.split("\n")[0]);
      await wait(p, 4000);
    }
  }
  await wait(p, 2000);
  return { ctx, p };
}

async function inject37(p, opts) {
  await p.evaluate((o) => {
    window.__T = o;
  }, opts);
  await p.addScriptTag({ content: T37 });
  await p.waitForSelector("#tmcard", { timeout: 10000 }).catch(() => console.log("   !! no #tmcard", JSON.stringify(opts)));
  await wait(p, 600);
}

async function inject38(p, opts, tries = 2) {
  for (let i = 0; i < tries; i++) {
    /* a restart mid-run leaves the app on Transcribe with no job card: reload once */
    if (!(await p.locator(".card.job").count())) {
      await p.goto(APP + "/#/job/" + S.JOB_ID, { waitUntil: "load" }).catch(() => {});
      await wait(p, 2500);
    }
    await p.evaluate((o) => {
      window.__C = o;
      window.__C38_LINES = o.lines;
    }, { ...opts, lines: S.LINES });
    await p.addScriptTag({ content: C38 });
    const ok = await p.waitForSelector(".tgrp-text", { timeout: 8000 }).then(() => true).catch(() => false);
    if (ok) {
      await wait(p, 800);
      return;
    }
    console.log("   !! no .tgrp-text", JSON.stringify(opts), "try", i + 1);
    await wait(p, 2000);
  }
}

const b64 = (buf) => buf.toString("base64");

/** Size the sheet to its content, then screenshot (no dead space, no downscaling). */
async function shoot(c, file) {
  await wait(c, 150);
  const h = await c.evaluate(() => {
    const kids = [...document.body.children].map((e) => e.getBoundingClientRect().bottom);
    return Math.ceil(Math.max(0, ...kids) + parseFloat(getComputedStyle(document.body).paddingBottom) + 4);
  });
  await c.setViewportSize({ width: c.viewportSize().width, height: h });
  await wait(c, 80);
  await c.screenshot({ path: file });
  await c.close();
  console.log("  " + path.basename(file));
}

async function compose(file, left, right, ll, rl, width) {
  const c = await b.newPage();
  await c.setViewportSize({ width, height: 700 });
  await c.setContent(`<body style="margin:0;background:#0f172a;font:600 22px Inter,system-ui;color:#fff;display:flex;gap:28px;padding:22px;align-items:flex-start">
    <div style="flex:1;min-width:0"><div style="margin-bottom:10px">${ll}</div><img style="width:100%;border-radius:8px;display:block" src="data:image/png;base64,${left}"></div>
    <div style="flex:1;min-width:0"><div style="margin-bottom:10px;color:#93c5fd">${rl}</div><img style="width:100%;border-radius:8px;display:block" src="data:image/png;base64,${right}"></div></body>`);
  await shoot(c, file);
}

async function labelled(file, blocks, caption, sub, width, pad = 22) {
  const c = await b.newPage();
  await c.setViewportSize({ width, height: 400 });
  await c.setContent(`<body style="margin:0;background:#0f172a;padding:${pad}px">
    <div style="color:#93c5fd;font:600 20px Inter,system-ui">${caption}</div>
    ${sub ? `<div style="color:#c7d2fe;font:500 15px Inter,system-ui;margin:5px 0 12px">${sub}</div>` : '<div style="height:10px"></div>'}
    ${blocks
      .map(
        (x) =>
          `<div style="margin:0 0 16px"><div style="color:#e2e8f0;font:600 14px Inter,system-ui;margin-bottom:6px">${x.label || ""}</div>` +
          `<img style="border-radius:8px;display:block;max-width:100%" src="data:image/png;base64,${x.img}"></div>`,
      )
      .join("")}</body>`);
  await shoot(c, file);
}

async function grid(file, cols, width, shots) {
  const c = await b.newPage();
  await c.setViewportSize({ width, height: 700 });
  await c.setContent(`<body style="margin:0;background:#0f172a;font:600 19px Inter,system-ui;color:#fff;padding:20px">
    <div style="display:grid;grid-template-columns:repeat(${cols},1fr);gap:20px;align-items:start">
    ${shots
      .map(
        ([l, s, note]) =>
          `<div><div style="margin-bottom:3px;color:#93c5fd">${l}</div>` +
          `${note ? `<div style="margin-bottom:8px;color:#8fa7c9;font:400 13px Inter,system-ui">${note}</div>` : '<div style="height:6px"></div>'}` +
          `<img style="width:100%;border-radius:8px;display:block;border:1px solid #24365a" src="data:image/png;base64,${s}"></div>`,
      )
      .join("")}
    </div></body>`);
  await shoot(c, file);
}

async function clipOf(p, sel, pad = 0, cap = {}) {
  const el = p.locator(sel).first();
  if (!(await el.count())) {
    console.log("   !! no", sel);
    return null;
  }
  const bb = await el.boundingBox();
  if (!bb) return null;
  /* page coordinates: every screenshot here uses fullPage + clip, and a hover can scroll the page */
  const off = await p.evaluate(() => ({ x: window.scrollX, y: window.scrollY }));
  const width = Math.min(bb.width, cap.w ?? 1e9);
  const height = Math.min(bb.height, cap.h ?? 1e9);
  return {
    x: Math.max(0, Math.round(bb.x + off.x - pad)),
    y: Math.max(0, Math.round(bb.y + off.y - pad)),
    width: Math.round(width + pad * 2),
    height: Math.round(height + pad * 2),
  };
}

/** The job card's top band: header + toolbar + state line + player (what #38 changes). */
async function bandClip(p, extra = 0) {
  const jh = await clipOf(p, ".card.job .jh", 0);
  const pl = await clipOf(p, ".card.job .player", 0);
  const note = await p.evaluate(() => {
    const n = document.querySelector(".cunote");
    return n ? Math.round(n.getBoundingClientRect().height) : 0;
  });
  if (!jh) return null;
  const bottom = (pl ? pl.y + pl.height : jh.y + jh.height + 60) + (extra ? 0 : 26);
  return { x: jh.x, y: jh.y, width: jh.width, height: Math.round(bottom - jh.y + 10 + extra) };
}

/* ---------------------------------------------------------------- #37 a: the card, current vs new */
const T37_STATES = [
  ["lm", "LM Studio detected · model chosen · Test ok (loaded)"],
  ["models", "Model picker open (search + rows)"],
  ["nomodel", "LM Studio running, no instruct model"],
  ["none", "Nothing detected on this machine"],
  ["cuda", "Built-in on the Linux/CUDA machine — not available (VRAM)"],
  ["mac", "Built-in on the Mac — installed"],
  ["macdl", "Built-in on the Mac — not downloaded (~2 GB)"],
  ["cloud", "Cloud — not allowed yet (text leaves the machine)"],
  ["cloudon", "Cloud — allowed, provider + model, Test ok"],
  ["fail", "Test failed"],
];

async function groupA() {
  for (const theme of ["light", "dark"]) {
    for (const vp of ["desktop", "phone"]) {
      let { ctx, p } = await open(theme, vp, "/#/system?tab=text");
      const clipCur = await clipOf(p, ".voc-side", 0);
      const curFull = (await p.screenshot(vp === "desktop" ? undefined : { fullPage: true })).toString("base64");
      await ctx.close();

      ({ ctx, p } = await open(theme, vp, "/#/system?tab=text"));
      await inject37(p, { state: "lm" });
      const clipNew = await clipOf(p, ".voc-side", 0);
      /* one box for both sides, tall enough for the new card */
      const clip = clipCur && clipNew
        ? { x: clipNew.x, y: Math.min(clipCur.y, clipNew.y), width: clipNew.width, height: Math.max(clipCur.height, clipNew.height) }
        : clipNew;
      const nw = (await p.screenshot({ clip, fullPage: true })).toString("base64");
      const nwFull = (await p.screenshot(vp === "desktop" ? undefined : { fullPage: true })).toString("base64");
      measure[`a-${vp}-${theme}`] = await p.evaluate(() => {
        const g = (s) => {
          const e = document.querySelector(s);
          if (!e) return null;
          const r = e.getBoundingClientRect();
          return { w: Math.round(r.width), h: Math.round(r.height) };
        };
        return {
          card: g("#tmcard"),
          seg: g("#tmcard .seg"),
          segBtn: g("#tmcard .seg button"),
          kvRow: g("#tmcard .kv dd"),
          field: g("#tmcard .field"),
          picker: g("#tmcard .pkf"),
          fbar: g("#tmcard .fbar"),
          btn: g("#tmcard .fbar .btn"),
          deck: g(".deck"),
          side: g(".voc-side"),
          page: g("#p-system"),
        };
      });
      await ctx.close();

      const { ctx: c3, p: p3 } = await open(theme, vp, "/#/system?tab=text");
      const curShot = (await p3.screenshot({ clip, fullPage: true })).toString("base64");
      await c3.close();
      await compose(path.join(OUT, `37a-card-${vp}-${theme}.png`), curShot, nw,
        "CURRENT — Wording tab: a dashed “Text model · Next stage” placeholder",
        "NEW — the Text model card in its place (Clean up placeholder below is untouched)", W[vp]);
      if (vp === "desktop") {
        await compose(path.join(OUT, `37a-page-${vp}-${theme}.png`), curFull, nwFull,
          "CURRENT — System → Wording", "NEW — System → Wording with the Text model card", W[vp]);
      }
    }
  }
}

/* ---------------------------------------------------------------- #37 b: every state */
async function groupB() {
  for (const theme of ["light", "dark"]) {
    for (const vp of ["desktop", "phone"]) {
      const shots = [];
      for (const [st, label] of T37_STATES) {
        const { ctx, p } = await open(theme, vp, "/#/system?tab=text");
        await inject37(p, { state: st });
        const clip = await clipOf(p, ".voc-side", 0, vp === "desktop" ? { h: 700 } : { h: 1200 });
        const img = clip ? (await p.screenshot({ clip, fullPage: true })).toString("base64") : "";
        shots.push([`${st} — ${label}`, img]);
        await ctx.close();
      }
      await grid(path.join(OUT, `37b-states-${vp}-${theme}.png`), vp === "desktop" ? 2 : 1, vp === "desktop" ? 4720 : 840, shots);
    }
  }
}

/* ---------------------------------------------------------------- #38 c: toolbar band, current vs new */
const TBG = () => {
  const g = (s) => {
    const e = document.querySelector(s);
    if (!e) return null;
    const r = e.getBoundingClientRect();
    return { x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height) };
  };
  return { view: g('.acts.tb [aria-label="View"]'), docs: g('.acts.tb [aria-label="Documents"]'), tb: g(".acts.tb"), bar: g(".actsbar"), note: g(".cunote") };
};

async function groupC() {
  for (const theme of ["light", "dark"]) {
    for (const vp of ["desktop", "phone"]) {
      const wrap = vp === "phone";
      let { ctx, p } = await open(theme, vp, "/#/job/" + S.JOB_ID, { mockOpts: { cleanup: null } });
      const clipCur = await bandClip(p);
      const tbCur = await p.evaluate(TBG);
      const curFull = (await p.screenshot(vp === "desktop" ? undefined : { fullPage: true })).toString("base64");
      await ctx.close();

      ({ ctx, p } = await open(theme, vp, "/#/job/" + S.JOB_ID, { mockOpts: { cleanup: S.CLEANUP, which: "cleaned" } }));
      await inject38(p, { state: "cleaned", wrap });
      const clipNew = await bandClip(p);
      const tbNew = await p.evaluate(TBG);
      const clip = clipCur && clipNew
        ? { x: clipNew.x, y: Math.min(clipCur.y, clipNew.y), width: clipNew.width, height: Math.max(clipCur.height, clipNew.height) }
        : clipNew;
      const nw = (await p.screenshot({ clip, fullPage: true })).toString("base64");
      const nwFull = (await p.screenshot(vp === "desktop" ? undefined : { fullPage: true })).toString("base64");
      measure[`c-${vp}-${theme}`] = await p.evaluate(() => {
        const g = (s) => {
          const e = document.querySelector(s);
          if (!e) return null;
          const r = e.getBoundingClientRect();
          return { x: Math.round(r.x), w: Math.round(r.width), h: Math.round(r.height) };
        };
        const tb = document.querySelector(".acts.tb");
        return {
          bar: g(".actsbar"), tb: g(".acts.tb"), tbScroll: tb ? [tb.scrollWidth, tb.clientWidth] : null,
          textGroup: g(".tgrp-text"), seg: g(".cl-seg"), btn: g(".tgrp-text .btn"), note: g(".cunote"),
          groups: tb ? [...tb.children].map((e) => [e.getAttribute("aria-label") || e.className, Math.round(e.getBoundingClientRect().width)]) : null,
          docW: document.documentElement.scrollWidth,
        };
      });
      await ctx.close();

      /* one box for both sides */
      const { ctx: c3, p: p3 } = await open(theme, vp, "/#/job/" + S.JOB_ID, { mockOpts: { cleanup: null } });
      const curShot = (await p3.screenshot({ clip, fullPage: true })).toString("base64");
      /* detail: from the View group to just before Documents, native 2× */
      const wide = vp === "phone";
      const x0 = wide ? Math.min(tbCur.bar.x, tbNew.bar.x) - 6 : Math.min(tbCur.view.x, tbNew.view.x) - 10;
      const x1 = wide ? Math.max(tbCur.bar.x + tbCur.bar.w, tbNew.bar.x + tbNew.bar.w) + 6 : Math.min(tbCur.docs.x, tbNew.docs.x) + 6;
      const y0 = Math.min(tbCur.tb.y, tbNew.tb.y) - 8;
      const width = Math.round(x1 - x0);
      const detCur = (await p3.screenshot({ clip: { x: x0, y: y0, width, height: Math.round(tbCur.bar.y + tbCur.bar.h + 8 - y0) }, fullPage: true })).toString("base64");
      await c3.close();
      const { ctx: c4, p: p4 } = await open(theme, vp, "/#/job/" + S.JOB_ID, { mockOpts: { cleanup: S.CLEANUP, which: "cleaned" } });
      await inject38(p4, { state: "cleaned", wrap });
      const detNew = (await p4.screenshot({ clip: { x: x0, y: y0, width, height: Math.round((tbNew.note ? tbNew.note.y + tbNew.note.h : tbNew.bar.y + tbNew.bar.h) + 8 - y0) }, fullPage: true })).toString("base64");
      await c4.close();
      const detail = { width };

      await compose(path.join(OUT, `38c-band-${vp}-${theme}.png`), curShot, nw,
        "CURRENT — a finished job: no clean-up anywhere",
        "NEW — Text group: Original | Cleaned, Show changes, the D9 export line", W[vp]);
      await labelled(path.join(OUT, `38c-detail-${vp}-${theme}.png`),
        [{ label: "CURRENT — View · Transcript · Documents", img: detCur }, { label: "NEW — Text sits between View and Transcript", img: detNew }],
        `The toolbar, native 2× — ${vp}, ${theme}`, "Same job and data on both sides; only the Text group and the line under the bar are new", Math.round(detail.width * 2) + 44);
      if (vp === "desktop") {
        await compose(path.join(OUT, `38c-page-${vp}-${theme}.png`), curFull, nwFull,
          "CURRENT — job view", "NEW — job view showing the cleaned text", W[vp]);
      }
    }
  }
}

/* ---------------------------------------------------------------- #38 d: every state */
const C38_STATES = [
  ["idle", "No clean-up yet — one button", {}],
  ["nomodel", "No text model configured", {}],
  ["running", "Cleaning up · 3 of 7 batches", { cleanup: { ...S.CLEANUP, status: "running", progress: 0.43 } }],
  ["done", "Finished — the view stays on Original (D8)", { cleanup: S.CLEANUP }],
  ["cleaned", "Showing the cleaned text", { cleanup: S.CLEANUP, which: "cleaned" }],
  ["diff", "Show changes on — changed words marked", { cleanup: S.CLEANUP, which: "cleaned" }],
  ["failed", "Failed — the original is kept", { cleanup: { ...S.CLEANUP, status: "failed", error: "The model stopped answering." } }],
  ["menu", "Clean-up menu open", { cleanup: S.CLEANUP }],
  ["remove", "Remove clean-up — confirm", { cleanup: S.CLEANUP }],
  ["cloud", "Cloud — confirm before the text leaves (D3)", {}],
  ["download", "Cleaned + Download menu — files follow the switch (D9)", { cleanup: S.CLEANUP, which: "cleaned" }],
];

async function groupD() {
  for (const theme of ["light", "dark"]) {
    for (const vp of ["desktop", "phone"]) {
      const shots = [];
      for (const [st, label, mockOpts] of C38_STATES) {
        const { ctx, p } = await open(theme, vp, "/#/job/" + S.JOB_ID, { mockOpts });
        await inject38(p, { state: st, wrap: vp === "phone" });
        if (st === "menu") await p.evaluate(() => window.__C38_cleanmenu());
        if (st === "download") {
          await p.getByRole("button", { name: /^Download/ }).first().click();
          await wait(p, 250);
          await p.evaluate(() => window.__C38_download());
        }
        if (st === "diff") {
          await p.evaluate(() => window.scrollTo(0, 0));
          await p.evaluate(() => window.__C38_tip && window.__C38_tip());
          await wait(p, 250);
        }
        const clip = await bandClip(p, st === "download" ? 240 : 0);
        const img = clip ? (await p.screenshot({ clip, fullPage: true })).toString("base64") : "";
        shots.push([`${st} — ${label}`, img]);
        await ctx.close();
      }
      await grid(path.join(OUT, `38d-states-${vp}-${theme}.png`), 1, vp === "desktop" ? 3980 : 840, shots);
    }
  }
}

/* ---------------------------------------------------------------- #38 e: where the Text group goes */
async function groupE() {
  for (const theme of ["light"]) {
    for (const vp of ["desktop", "phone"]) {
      const shots = [];
      /* A — own group after View (recommended) */
      let { ctx, p } = await open(theme, vp, "/#/job/" + S.JOB_ID, { mockOpts: { cleanup: S.CLEANUP, which: "cleaned" } });
      await inject38(p, { state: "cleaned", wrap: vp === "phone" });
      let clip = await bandClip(p);
      const aBuf = clip ? await p.screenshot({ clip, fullPage: true }) : null;
      shots.push({ label: "A · own “Text” group after View (recommended)", img: aBuf ? aBuf.toString("base64") : "" });
      await ctx.close();

      /* B — inside the View group, next to Timestamps | Full text, no group label */
      ({ ctx, p } = await open(theme, vp, "/#/job/" + S.JOB_ID, { mockOpts: { cleanup: S.CLEANUP, which: "cleaned" } }));
      await inject38(p, { state: "cleaned", wrap: vp === "phone", inline: true });
      clip = await bandClip(p);
      const bBuf = clip ? await p.screenshot({ clip, fullPage: true }) : null;
      shots.push({ label: "B · inside View, right after Timestamps | Full text", img: bBuf ? bBuf.toString("base64") : "" });
      await ctx.close();

      await labelled(path.join(OUT, `38e-placement-${vp}-${theme}.png`), shots,
        `Where the Original | Cleaned switch sits — ${vp}`, "Same job, same data; only the group placement differs", vp === "desktop" ? 3980 : 840);
    }
  }
}

/* ---------------------------------------------------------------- #38 f: the phone toolbar today */
async function groupF() {
  for (const theme of ["light"]) {
    let { ctx, p } = await open(theme, "phone", "/#/job/" + S.JOB_ID, { mockOpts: { cleanup: S.CLEANUP, which: "cleaned" } });
    const clipCur = await clipOf(p, ".actsbar", 0);
    const cur = clipCur ? (await p.screenshot({ clip: clipCur, fullPage: true })).toString("base64") : "";
    const curM = await p.evaluate(() => {
      const tb = document.querySelector(".acts.tb");
      return { scroll: [tb.scrollWidth, tb.clientWidth], gen: (() => { const g = [...document.querySelectorAll(".acts.tb .btn")].find((x) => /Generate/.test(x.textContent)); const r = g.getBoundingClientRect(); return { x: Math.round(r.x), right: Math.round(r.right) }; })() };
    });
    await ctx.close();

    ({ ctx, p } = await open(theme, "phone", "/#/job/" + S.JOB_ID, { mockOpts: { cleanup: S.CLEANUP, which: "cleaned" } }));
    await inject38(p, { state: "cleaned", wrap: true });
    const nw = (await p.screenshot({ clip: await clipOf(p, ".actsbar", 0), fullPage: true })).toString("base64");
    const nwM = await p.evaluate(() => {
      const tb = document.querySelector(".acts.tb");
      const g = (s) => { const e = document.querySelector(s); const r = e.getBoundingClientRect(); return Math.round(r.height); };
      return { bar: g(".actsbar"), scroll: [tb.scrollWidth, tb.clientWidth] };
    });
    measure.f = { current: curM, next: nwM };
    await ctx.close();

    await compose(path.join(OUT, "38f-phone-wrap.png"), cur, nw,
      "CURRENT — 390 px: the toolbar is a sideways scroller (Copy, Download, Generate off-screen)",
      "NEW — 38f: the toolbar wraps, so every action is one tap away", 1600);
  }
}

(async () => {
  b = await chromium.launch();
  if (want("a")) await groupA();
  if (want("b")) await groupB();
  if (want("c")) await groupC();
  if (want("d")) await groupD();
  if (want("e")) await groupE();
  if (want("f")) await groupF();
  fs.writeFileSync(path.join(OUT, "measure.json"), JSON.stringify(measure, null, 2));
  await b.close();
})();
