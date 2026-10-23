/**
 * #34 Quiet speech boost — CURRENT vs NEW captures on the real console.
 *
 *   APP_PORT=8010 design/whisper-ui/tools/run.sh quiet-review.cjs
 *   APP_PORT=8010 ONLY=settings design/whisper-ui/tools/run.sh quiet-review.cjs
 *
 * CURRENT = the real page (no quiet-boost UI anywhere).
 * NEW     = the same page with design/whisper-ui/changes/34-quiet-boost.js injected.
 * Nothing is written to the app. The job card is SAMPLE DATA: this app has no jobs, and the
 * markup is the shipped JobCard markup.
 *
 * 2x device pixels, 2560x1440 and 390x844, light + dark. Sheets are composed at 5120 (desktop)
 * and 1600 (phone) — never downscaled to 2400.
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");

const APP = process.env.APP_URL || `http://host.docker.internal:${process.env.APP_PORT || 8010}`;
const ROOT = path.resolve(__dirname, "..");
const OUT = path.join(ROOT, "review-out/p38-quiet");
const INJECT = fs.readFileSync(path.join(ROOT, "changes/34-quiet-boost.js"), "utf8");
fs.mkdirSync(OUT, { recursive: true });

const VP = { desktop: { width: 2560, height: 1440 }, phone: { width: 390, height: 844 } };
const ONLY = process.env.ONLY || "";
const want = (g) => !ONLY || ONLY.split(",").includes(g);
const wait = (p, ms) => p.waitForTimeout(ms);
const measure = {};

let b;

async function open(theme, vp, hash) {
  const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, colorScheme: theme });
  await ctx.addInitScript((t) => {
    try { localStorage.setItem("theme", t); localStorage.removeItem("system.tab"); } catch (e) {}
  }, theme);
  const p = await ctx.newPage();
  p.on("pageerror", (e) => console.log("   !! pageerror", e.message));
  for (let i = 0; i < 3; i++) {
    try { await p.goto(APP + hash, { waitUntil: "load", timeout: 30000 }); break; }
    catch (e) { if (i === 2) throw e; await wait(p, 1500); }
  }
  await wait(p, 2300);
  return { ctx, p };
}

async function inject(p, opts) {
  await p.evaluate((o) => { window.__Q = o; window.__Q34_APPLIED = false; }, opts);
  await p.addScriptTag({ content: INJECT });
  await p.waitForFunction(() => window.__Q34_APPLIED === true, null, { timeout: 15000 })
    .catch(() => console.log("!! injection did not finish", JSON.stringify(opts)));
  await wait(p, 350);
}

/** Union clip of the boxes of `sels`, padded. */
async function clipOf(p, sels, pad = 0) {
  const boxes = [];
  for (const s of sels) {
    const el = p.locator(s).first();
    if (!(await el.count())) { console.log("   !! no", s); continue; }
    await el.scrollIntoViewIfNeeded().catch(() => {});
    const bb = await el.boundingBox();
    if (bb) boxes.push(bb);
  }
  if (!boxes.length) return null;
  const x = Math.min(...boxes.map((b2) => b2.x));
  const y = Math.min(...boxes.map((b2) => b2.y));
  const r = Math.max(...boxes.map((b2) => b2.x + b2.width));
  const bo = Math.max(...boxes.map((b2) => b2.y + b2.height));
  return { x: Math.max(0, Math.round(x - pad)), y: Math.max(0, Math.round(y - pad)), width: Math.round(r - x + pad * 2), height: Math.round(bo - y + pad * 2) };
}

const b64 = (buf) => buf.toString("base64");

/** Two images side by side, composed at `width` device pixels. */
async function compose(file, left, right, ll, rl, width) {
  const c = await b.newPage();
  await c.setViewportSize({ width, height: 700 });
  await c.setContent(`<body style="margin:0;background:#0f172a;font:600 22px Inter,system-ui;color:#fff;display:flex;gap:28px;padding:22px;align-items:flex-start">
    <div style="flex:1;min-width:0"><div style="margin-bottom:10px">${ll}</div><img style="width:100%;border-radius:8px;display:block" src="data:image/png;base64,${left}"></div>
    <div style="flex:1;min-width:0"><div style="margin-bottom:10px;color:#93c5fd">${rl}</div><img style="width:100%;border-radius:8px;display:block" src="data:image/png;base64,${right}"></div></body>`);
  await wait(c, 150);
  await c.screenshot({ path: file, fullPage: true });
  await c.close();
  console.log(path.basename(file));
}

/** One image, labelled (a crop, or a column of crops). */
async function labelled(file, blocks, caption, sub, width, pad = 22) {
  const c = await b.newPage();
  await c.setViewportSize({ width, height: 400 });
  await c.setContent(`<body style="margin:0;background:#0f172a;padding:${pad}px">
    <div style="color:#93c5fd;font:600 20px Inter,system-ui">${caption}</div>
    ${sub ? `<div style="color:#c7d2fe;font:500 15px Inter,system-ui;margin:5px 0 12px">${sub}</div>` : '<div style="height:10px"></div>'}
    ${blocks.map((b2) => `<div style="margin:0 0 14px"><div style="color:#e2e8f0;font:600 14px Inter,system-ui;margin-bottom:6px">${b2.label || ""}</div><img style="border-radius:8px;display:block;max-width:100%" src="data:image/png;base64,${b2.img}"></div>`).join("")}</body>`);
  await wait(c, 120);
  await c.screenshot({ path: file, fullPage: true });
  await c.close();
  console.log(path.basename(file));
}

/** Device-pixel width of the composed sheet: 2x the CSS width. */
const W = { desktop: 5120, phone: 1600 };

// ---------------------------------------------------------------- groups

async function groupSettings() {
  const ROW = ["#set-quiet-l", "#set-quiet-l + dd"];
  for (const theme of ["light", "dark"]) {
    for (const vp of ["desktop", "phone"]) {
      // CURRENT: the real Storage & access page, nothing injected.
      let { ctx, p } = await open(theme, vp, "/#/system?tab=storage");
      const curFull = (await p.screenshot(vp === "desktop" ? undefined : { fullPage: true })).toString("base64");
      await ctx.close();

      // NEW: Auto (the default).
      ({ ctx, p } = await open(theme, vp, "/#/system?tab=storage"));
      await inject(p, { settings: { mode: "auto" } });
      const newFull = (await p.screenshot(vp === "desktop" ? undefined : { fullPage: true })).toString("base64");
      const clip = await clipOf(p, ROW, 13);
      const row = clip ? (await p.screenshot({ clip })).toString("base64") : "";
      const box = await p.evaluate(() => {
        const dt = document.querySelector("#set-quiet-l");
        const dd = dt && dt.nextElementSibling;
        const card = dt && dt.closest(".card");
        const cs = dd && getComputedStyle(dd);
        return dt && dd ? {
          rowH: Math.round(dd.getBoundingClientRect().height),
          cardW: card ? Math.round(card.getBoundingClientRect().width) : null,
          hintColor: cs.color,
          ddBg: getComputedStyle(dd).backgroundColor,
          cardBg: getComputedStyle(card).backgroundColor,
          scrollW: document.documentElement.scrollWidth,
          segW: Math.round(dd.querySelector(".seg").getBoundingClientRect().width),
          segBtnH: Math.round(dd.querySelector(".seg button").getBoundingClientRect().height),
        } : null;
      });
      if (box) measure[`settings-${vp}-${theme}`] = box;
      // The disclosure open.
      await p.locator("#set-quiet-l + dd .qwhy").click();
      await wait(p, 300);
      const docClip = await clipOf(p, ROW.concat([".qdoc"]), 13);
      const doc = docClip ? (await p.screenshot({ clip: docClip })).toString("base64") : "";
      const docH = await p.evaluate(() => {
        const d = document.querySelector(".qdoc");
        return d ? Math.round(d.getBoundingClientRect().height) : null;
      });
      measure[`settings-doc-${vp}-${theme}`] = { docH };
      await ctx.close();

      await compose(path.join(OUT, `34a-settings-${vp}-${theme}.png`), curFull, newFull,
        "CURRENT — real System → Storage & access", "NEW — Quiet speech row (Auto)", W[vp]);
      if (row) await labelled(path.join(OUT, `34b-row-${vp}-${theme}.png`), [
        { label: "NEW · row, Auto", img: row },
        { label: "NEW · “How this works” open", img: doc },
      ], `Quiet speech — settings row (${vp}, ${theme})`, `row ${box ? box.rowH : "?"} px · hint ${box ? Math.round(box.segW) : "?"} px segmented`, vp === "desktop" ? 2600 : 1000);
    }
  }
}

async function groupJob() {
  for (const theme of ["light", "dark"]) {
    for (const vp of ["desktop", "phone"]) {
      const base = { sampleJob: { chip: null } };
      let { ctx, p } = await open(theme, vp, "/#/");
      await inject(p, base);
      const clipCur = await clipOf(p, [".card.job.done .ch.jh", ".card.job.done .stats"], 13);
      const cur = clipCur ? (await p.screenshot({ clip: clipCur })).toString("base64") : "";
      const pageCur = (await p.screenshot(vp === "desktop" ? undefined : { fullPage: true })).toString("base64");
      await ctx.close();

      ({ ctx, p } = await open(theme, vp, "/#/"));
      await inject(p, { sampleJob: { chip: "boost", placement: "line" } });
      const clipNew = await clipOf(p, [".card.job.done .ch.jh", ".card.job.done .stats"], 13);
      const nw = clipNew ? (await p.screenshot({ clip: clipNew })).toString("base64") : "";
      const pageNew = (await p.screenshot(vp === "desktop" ? undefined : { fullPage: true })).toString("base64");
      const m = await p.evaluate(() => {
        const head = document.querySelector(".card.job.done .ch.jh");
        const small = head.querySelector("small");
        const chip = head.querySelector(".qchip");
        const line = head.querySelector(".qline");
        const cs = chip && getComputedStyle(chip);
        return {
          headerH: Math.round(head.getBoundingClientRect().height),
          metaClipped: small.scrollWidth > small.clientWidth + 1,
          metaText: small.textContent.trim(),
          chipW: chip ? Math.round(chip.getBoundingClientRect().width) : null,
          chipH: chip ? Math.round(chip.getBoundingClientRect().height) : null,
          lineH: line ? Math.round(line.getBoundingClientRect().height) : null,
          chipColor: cs && cs.color, chipBg: cs && cs.backgroundColor,
          cardBg: getComputedStyle(head.closest(".card")).backgroundColor,
        };
      });
      measure[`job-${vp}-${theme}`] = m;
      await ctx.close();

      await compose(path.join(OUT, `34c-job-${vp}-${theme}.png`), cur, nw,
        "CURRENT — finished job, no chip", "NEW — chip on its own line under the meta line", W[vp]);
      await compose(path.join(OUT, `34c-page-${vp}-${theme}.png`), pageCur, pageNew,
        "CURRENT — Transcribe (sample job)", "NEW — Transcribe (sample job + chip)", W[vp]);
    }
  }
}

async function groupPlacements() {
  for (const vp of ["desktop", "phone"]) {
    const shots = [];
    for (const [label, placement] of [["A · inline, end of the meta line", "inline"], ["B · own line under the meta (recommended)", "line"], ["C · a “Quiet boost” stat cell", "stats"]]) {
      const { ctx, p } = await open("light", vp, "/#/");
      await inject(p, { sampleJob: { chip: "boost", placement } });
      const clip = await clipOf(p, [".card.job.done .ch.jh", ".card.job.done .stats"], 13);
      const img = clip ? (await p.screenshot({ clip })).toString("base64") : "";
      const meta = await p.evaluate(() => {
        const s = document.querySelector(".card.job.done .ch.jh small");
        return { clipped: s.scrollWidth > s.clientWidth + 1, visible: s.clientWidth };
      });
      shots.push({ label: `${label}${meta.clipped ? " — meta line truncated" : ""}`, img });
      await ctx.close();
    }
    await labelled(path.join(OUT, `34d-placements-${vp}.png`), shots,
      `Chip placement — ${vp}`, "same job, same data; only the chip's position changes", vp === "desktop" ? 2600 : 1000);
  }
}

async function groupStates() {
  for (const vp of ["desktop", "phone"]) {
    for (const theme of ["light", "dark"]) {
      const shots = [];
      for (const [label, chip] of [["Auto · boosted", "boost"], ["Auto · loud enough", "none"], ["Auto · quiet but noisy (refused)", "noisy"], ["Off", "off"], ["Always · boosted despite noise", "always"]]) {
        const { ctx, p } = await open(theme, vp, "/#/");
        await inject(p, { sampleJob: { chip, placement: "line" } });
        const clip = await clipOf(p, [".card.job.done .ch.jh"], 13);
        const img = clip ? (await p.screenshot({ clip })).toString("base64") : "";
        const cs = await p.evaluate(() => {
          const c = document.querySelector(".qchip");
          if (!c) return null;
          const s = getComputedStyle(c);
          return { color: s.color, bg: s.backgroundColor, w: Math.round(c.getBoundingClientRect().width), h: Math.round(c.getBoundingClientRect().height) };
        });
        measure[`chip-${chip}-${vp}-${theme}`] = cs;
        shots.push({ label: label + (cs ? ` · ${cs.w}×${cs.h} px` : ""), img });
        await ctx.close();
      }
      await labelled(path.join(OUT, `34e-states-${vp}-${theme}.png`), shots,
        `Job chip — every state (${vp}, ${theme})`, "sample job; one chip per finished job", vp === "desktop" ? 2600 : 1000);
    }
  }
}

async function groupHint() {
  for (const theme of ["light", "dark"]) {
    for (const vp of ["desktop", "phone"]) {
      const sel = ["#p-transcribe .card", ".qhint"];
      let { ctx, p } = await open(theme, vp, "/#/");
      await inject(p, {});
      const cur = await clipOf(p, [sel[0]], 13);
      const curImg = cur ? (await p.screenshot({ clip: cur })).toString("base64") : "";
      await ctx.close();

      const imgs = [];
      for (const [label, hint] of [["boost on (Auto)", "on"], ["boost off", "off"]]) {
        ({ ctx, p } = await open(theme, vp, "/#/"));
        await inject(p, { hint });
        const clip = await clipOf(p, sel, 13);
        imgs.push({ label, img: clip ? (await p.screenshot({ clip })).toString("base64") : "" });
        if (hint === "on") {
          const m = await p.evaluate(() => {
            const h = document.querySelector(".qhint");
            const r = h.getBoundingClientRect();
            return { h: Math.round(r.height), lines: Math.round(r.height / 18), color: getComputedStyle(h).color, bg: getComputedStyle(h.closest(".col") || document.body).backgroundColor };
          });
          measure[`hint-${vp}-${theme}`] = m;
        }
        await ctx.close();
      }
      await labelled(path.join(OUT, `34f-hint-${vp}-${theme}.png`), [{ label: "CURRENT — nothing under the recorder", img: curImg }].concat(imgs),
        `Recorder hint — ${vp}, ${theme}`, "one line, no banner, dismissible", vp === "desktop" ? 2600 : 1000);
    }
  }
}

(async () => {
  b = await chromium.launch();
  if (want("settings")) await groupSettings();
  if (want("job")) await groupJob();
  if (want("placements")) await groupPlacements();
  if (want("states")) await groupStates();
  if (want("hint")) await groupHint();
  fs.writeFileSync(path.join(OUT, "measure.json"), JSON.stringify(measure, null, 2));
  await b.close();
})();
