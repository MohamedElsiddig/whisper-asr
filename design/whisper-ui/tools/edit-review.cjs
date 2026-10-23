/**
 * #39 Edit a line + #40 Vocabulary suggestions — CURRENT vs NEW captures on the real console.
 *
 *   APP_PORT=8010 design/whisper-ui/tools/run.sh edit-review.cjs
 *   APP_PORT=8010 ONLY=rows design/whisper-ui/tools/run.sh edit-review.cjs
 *
 * CURRENT = the real job page / Wording tab with a sample transcript (tools/pre-edit-sample.js).
 * NEW     = the same page after design/whisper-ui/changes/39-edit-line.js (or 40-suggestions.js).
 * Nothing is written to the app. Every transcript line and every suggestion is SAMPLE DATA:
 * the real recording's text stays out of the repo.
 *
 * 2x device pixels, 2560x1440 and 390x844, light + dark. Sheets are composed at 5120 (desktop) and
 * 1600 (phone); detail crops keep their native 2x size and are never downscaled.
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");

const APP = process.env.APP_URL || `http://host.docker.internal:${process.env.APP_PORT || 8010}`;
const JOB = process.env.JOB || "<job-id>";
const ROOT = path.resolve(__dirname, "..");
const OUT = path.join(ROOT, "review-out/p38-editing");
const PRE = fs.readFileSync(path.join(__dirname, "pre-edit-sample.js"), "utf8");
const C39 = fs.readFileSync(path.join(ROOT, "changes/39-edit-line.js"), "utf8");
const C40 = fs.readFileSync(path.join(ROOT, "changes/40-suggestions.js"), "utf8");
fs.mkdirSync(OUT, { recursive: true });

const VP = { desktop: { width: 2560, height: 1440 }, phone: { width: 390, height: 844 } };
const ONLY = process.env.ONLY || "";
const want = (g) => !ONLY || ONLY.split(",").includes(g);
const wait = (p, ms) => p.waitForTimeout(ms);
const measure = {};
let b;

async function open(theme, vp, hash, view) {
  const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, colorScheme: theme });
  await ctx.addInitScript(({ t, v }) => {
    try { localStorage.setItem("theme", t); if (v) localStorage.setItem("transcriptView", v); } catch (e) {}
  }, { t: theme, v: view || "" });
  const p = await ctx.newPage();
  p.on("pageerror", (e) => console.log("   !! pageerror", e.message));
  for (let i = 0; i < 3; i++) {
    try { await p.goto(APP + hash, { waitUntil: "load", timeout: 30000 }); break; }
    catch (e) { if (i === 2) throw e; await wait(p, 1500); }
  }
  await wait(p, 2600);
  return { ctx, p };
}

async function pre(p, opts = {}) {
  await p.evaluate((o) => { window.__PRE = o; }, opts);
  await p.evaluate(PRE);
  await wait(p, 500);
}

async function inject(p, src, opts, flag) {
  await p.evaluate(({ o, f }) => { window[f.key] = o; window[f.done] = false; }, { o: opts, f: flag });
  await p.addScriptTag({ content: src });
  await p.waitForFunction((f) => window[f] === true, flag.done, { timeout: 15000 })
    .catch(() => console.log("   !! injection did not finish", JSON.stringify(opts)));
  await wait(p, 600);
}

const b64 = (buf) => buf.toString("base64");

async function shoot(c, file) {
  await wait(c, 160);
  const h = await c.evaluate(() => {
    const kids = [...document.body.children].map((e) => e.getBoundingClientRect().bottom);
    return Math.ceil(Math.max(0, ...kids) + parseFloat(getComputedStyle(document.body).paddingBottom) + 4);
  });
  await c.setViewportSize({ width: c.viewportSize().width, height: h });
  await c.screenshot({ path: file, fullPage: true });
  await c.close();
  console.log(path.basename(file));
}

async function compose(file, left, right, ll, rl, width, sub) {
  const c = await b.newPage();
  await c.setViewportSize({ width, height: 700 });
  await c.setContent(`<body style="margin:0;background:#0f172a;font:600 22px Inter,system-ui;color:#fff;padding:22px">
    ${sub ? `<div style="color:#8fa7c9;font:500 15px Inter,system-ui;margin:0 0 12px">${sub}</div>` : ""}
    <div style="display:flex;gap:28px;align-items:flex-start">
      <div style="flex:1;min-width:0"><div style="margin-bottom:10px">${ll}</div><img style="width:100%;border-radius:8px;display:block" src="data:image/png;base64,${left}"></div>
      <div style="flex:1;min-width:0"><div style="margin-bottom:10px;color:#93c5fd">${rl}</div><img style="width:100%;border-radius:8px;display:block" src="data:image/png;base64,${right}"></div>
    </div></body>`);
  await shoot(c, file);
}

async function grid(file, cols, width, shots, sub) {
  const c = await b.newPage();
  await c.setViewportSize({ width, height: 700 });
  await c.setContent(`<body style="margin:0;background:#0f172a;font:600 20px Inter,system-ui;color:#fff;padding:20px">
    ${sub ? `<div style="color:#8fa7c9;font:500 15px Inter,system-ui;margin:0 0 14px">${sub}</div>` : ""}
    <div style="display:grid;grid-template-columns:repeat(${cols},1fr);gap:20px;align-items:start">
    ${shots.map(([l, s, note]) => `<div><div style="margin-bottom:4px;color:#93c5fd">${l}</div>
      ${note ? `<div style="margin-bottom:8px;color:#8fa7c9;font:400 14px Inter,system-ui">${note}</div>` : '<div style="height:5px"></div>'}
      <img style="width:100%;border-radius:8px;display:block;border:1px solid #24365a" src="data:image/png;base64,${s}"></div>`).join("")}
    </div></body>`);
  await shoot(c, file);
}

/** Hide the sticky top bar + phone tab strip so an element shot of a tall card has no chrome baked in. */
async function hideChrome(p) {
  await p.evaluate(() => {
    document.querySelectorAll(".top, .mtabs, .actsbar").forEach((e) => { e.style.display = "none"; });
  });
  await wait(p, 120);
}

/** Element screenshot with its height capped, so no page chrome and no dead space. */
async function elShot(p, sel, h) {
  await p.evaluate(({ sel, h }) => {
    const el = document.querySelector(sel);
    if (!el) return;
    el.style.maxHeight = h + "px";
    el.style.overflow = "hidden";
    el.scrollTop = 0;
  }, { sel, h });
  await wait(p, 260);
  return (await p.locator(sel).first().screenshot()).toString("base64");
}

/** Bounding box of the first matching element after centring it, clamped to the viewport, in CSS px. */
async function box(p, sel, pad = 0, maxH = 9999) {
  const el = p.locator(sel).first();
  if (!(await el.count())) { console.log("   !! no", sel); return null; }
  await el.evaluate((e) => e.scrollIntoView({ block: "center", inline: "nearest" })).catch(() => {});
  await wait(p, 350);
  const bb = await el.boundingBox();
  if (!bb) return null;
  const vp = p.viewportSize();
  const x = Math.max(0, Math.round(bb.x - pad));
  const y = Math.max(0, Math.round(bb.y - pad));
  return {
    x, y,
    width: Math.round(Math.min(bb.width + pad * 2, vp.width - x)),
    height: Math.round(Math.min(bb.height + pad * 2, maxH, vp.height - y)),
  };
}

(async () => {
  b = await chromium.launch();
  const HASH = `/#/job/${JOB}`;

  /* ---------------------------------------------------------------- 39a/39b: page, both viewports */
  if (want("main")) {
    for (const vp of ["desktop", "phone"]) {
      for (const theme of ["light", "dark"]) {
        const { ctx, p } = await open(theme, vp, HASH);
        await pre(p);
        const shot = async () => vp === "phone"
          ? (await hideChrome(p), (await p.locator(".card.job.done").first().screenshot()).toString("base64"))
          : (await p.screenshot({ fullPage: true })).toString("base64");
        const cur = await shot();
        await inject(p, C39, { state: "hover", row: 2 }, { key: "__E", done: "__E39_APPLIED" });
        await wait(p, 400);
        const nw = await shot();
        await compose(`${OUT}/39a-job-${vp}-${theme}.png`, cur, nw, "CURRENT · no edit affordance", "NEW · pencil on the hovered line",
          vp === "desktop" ? 5120 : 1600, `#39 · job view, ${vp === "desktop" ? "2560×1440" : "390×844"} · ${theme} · 2× · sample transcript lines`);
        await ctx.close();
      }
    }
  }

  /* ---------------------------------------------------------------- 39b: the line, every state (2x crops) */
  if (want("rows")) {
    const FIXED = "نواف الحربي قال إن الفريق يحتاج موافقة قبل يوم الخميس.";
    const states = [
      ["read", "read"], ["hover", "hover · pencil"], ["editing", "editing"], ["saving", "saving"],
      ["saved", "saved · undo", { text: FIXED }], ["error", "save failed"], ["long", "long line"],
    ];
    for (const vp of ["desktop", "phone"]) {
      for (const theme of vp === "phone" ? ["light", "dark"] : ["light", "dark"]) {
        const shots = [];
        for (const [st, label, extra] of states) {
          const { ctx, p } = await open(theme, vp, HASH);
          await pre(p, { long: st === "long" });
          await inject(p, C39, Object.assign({ state: st, row: 2 }, extra || {}), { key: "__E", done: "__E39_APPLIED" });
          const img = await elShot(p, ".segs.sample", vp === "phone" ? 620 : 432);
          shots.push([label, img]);
          if (st === "hover" && vp === "desktop") {
            const m = await p.evaluate(() => {
              const li = [...document.querySelectorAll(".segs.sample li")].find((x) => x.querySelector(".ed") && x.dataset.e);
              const edb = li?.querySelector(".ed")?.getBoundingClientRect();
              const r = li?.getBoundingClientRect();
              return { row: r && { w: Math.round(r.width), h: Math.round(r.height) }, pencil: edb && { w: Math.round(edb.width), h: Math.round(edb.height) } };
            });
            measure[`row-${vp}-${theme}`] = m;
          }
          await ctx.close();
        }
        await grid(`${OUT}/39b-states-${vp}-${theme}.png`, vp === "phone" ? 3 : 2, vp === "phone" ? 1600 : 5120, shots,
          `#39 · the line in every state · ${vp === "desktop" ? "2560×1440" : "390×844"} · ${theme} · native 2× · sample data`);
      }
    }
  }

  /* ---------------------------------------------------------------- 39a2: the lines, zoomed */
  if (want("lines")) {
    for (const vp of ["desktop", "phone"]) {
      for (const theme of ["light", "dark"]) {
        const { ctx, p } = await open(theme, vp, HASH);
        await pre(p);
        const cap = vp === "phone" ? 420 : 300;
        const cur = await elShot(p, ".segs.sample", cap);
        await inject(p, C39, { state: "hover", row: 2 }, { key: "__E", done: "__E39_APPLIED" });
        const nw = await elShot(p, ".segs.sample", cap);
        await compose(`${OUT}/39a2-line-${vp}-${theme}.png`, cur, nw, "CURRENT · no edit affordance", "NEW · pencil on the hovered line",
          vp === "desktop" ? 5120 : 1600, `#39 · the same lines, ${vp === "desktop" ? "2560×1440" : "390×844"} · ${theme} · native 2× · sample data`);
        await ctx.close();
      }
    }
  }

  /* ---------------------------------------------------------------- 39c: Full text A vs B */
  if (want("full")) {
    for (const vp of ["desktop"]) {
      const { ctx, p } = await open("light", vp, HASH, "full");
      await pre(p);
      await inject(p, C39, { state: "hover", full: "a" }, { key: "__E", done: "__E39_APPLIED" });
      const clip = await box(p, ".ftext.sample", 10, 620);
      const a = (await p.screenshot({ clip })).toString("base64");
      await ctx.close();
      const { ctx: c2, p: p2 } = await open("light", vp, HASH, "full");
      await pre(p2);
      await inject(p2, C39, { state: "editing", full: "b" }, { key: "__E", done: "__E39_APPLIED" });
      const clip2 = await box(p2, ".ftext.sample", 10, 620);
      const b2 = (await p2.screenshot({ clip: clip2 })).toString("base64");
      await c2.close();
      await compose(`${OUT}/39c-fulltext-${vp}.png`, a, b2, "A · pencil → opens the line in Timestamps (recommended)", "B · edit in place, in the paragraph", vp === "desktop" ? 5120 : 1600,
        `#39 · Full text · ${vp === "desktop" ? "2560×1440" : "390×844"} · light · native 2× · sample data`);
    }
  }

  /* ---------------------------------------------------------------- 40a: Wording tab */
  if (want("sug")) {
    for (const vp of ["desktop", "phone"]) {
      for (const theme of ["light", "dark"]) {
        const { ctx, p } = await open(theme, vp, "/#/system?tab=text");
        const shot = async () => vp === "phone"
          ? (await hideChrome(p), (await p.locator(".card.voc").first().screenshot()).toString("base64"))
          : (await p.screenshot({ fullPage: true })).toString("base64");
        const cur = await shot();
        await inject(p, C40, { state: "few", n: 3 }, { key: "__G", done: "__G40_APPLIED" });
        await wait(p, 400);
        const nw = await shot();
        await compose(`${OUT}/40a-wording-${vp}-${theme}.png`, cur, nw, "CURRENT · Vocabulary only", "NEW · Suggested from your edits",
          vp === "desktop" ? 5120 : 1600, `#40 · Wording tab, ${vp === "desktop" ? "2560×1440" : "390×844"} · ${theme} · 2× · sample terms and suggestions`);
        await ctx.close();
      }
    }
  }

  /* ---------------------------------------------------------------- 40b: suggestion states */
  if (want("sugstates")) {
    const states = [["none", "none yet"], ["few", "3 suggestions"], ["many", "20 (cap)"], ["dismissed", "all dismissed"], ["error", "add failed"]];
    for (const vp of ["desktop", "phone"]) {
      for (const theme of ["light", "dark"]) {
        const shots = [];
        for (const [st, label] of states) {
          const { ctx, p } = await open(theme, vp, "/#/system?tab=text");
          await inject(p, C40, { state: st, n: st === "many" ? 20 : st === "none" ? 0 : 3 }, { key: "__G", done: "__G40_APPLIED" });
          shots.push([label, await elShot(p, ".sug", vp === "phone" ? 900 : 420)]);
          await ctx.close();
        }
        await grid(`${OUT}/40b-states-${vp}-${theme}.png`, vp === "phone" ? 3 : 2, vp === "phone" ? 1600 : 5120, shots,
          `#40 · suggestions in every state · ${vp === "desktop" ? "2560×1440" : "390×844"} · ${theme} · native 2× · sample data`);
      }
    }
  }

  fs.writeFileSync(path.join(OUT, "measure.json"), JSON.stringify(measure, null, 2));
  await b.close();
})();

