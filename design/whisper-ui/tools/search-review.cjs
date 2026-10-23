/**
 * #35 Search across transcripts — CURRENT vs NEW captures on the real console.
 *
 *   APP_PORT=8010 design/whisper-ui/tools/run.sh search-review.cjs
 *   APP_PORT=8010 ONLY=states design/whisper-ui/tools/run.sh search-review.cjs
 *
 * CURRENT = the real page (no search UI anywhere).
 * NEW     = the same page with design/whisper-ui/changes/35-search.js injected.
 * Nothing is written to the app. Every result is SAMPLE DATA: the app has no jobs and no real
 * recording was transcribed for this review (meeting content stays out of the repo).
 *
 * 2x device pixels, 2560x1440 and 390x844, light + dark. Sheets are composed at 5120 (desktop) and
 * 1600 (phone); detail crops keep their native 2x size and are never downscaled.
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");

const APP = process.env.APP_URL || `http://host.docker.internal:${process.env.APP_PORT || 8010}`;
const ROOT = path.resolve(__dirname, "..");
const OUT = path.join(ROOT, "review-out/p38-search");
const INJECT = fs.readFileSync(path.join(ROOT, "changes/35-search.js"), "utf8");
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
  await wait(p, 2200);
  return { ctx, p };
}

async function inject(p, opts) {
  await p.evaluate((o) => { window.__S = o; window.__S35_APPLIED = false; }, opts);
  await p.addScriptTag({ content: INJECT });
  await p.waitForFunction(() => window.__S35_APPLIED === true, null, { timeout: 15000 })
    .catch(() => console.log("!! injection did not finish", JSON.stringify(opts)));
  await wait(p, 1100); /* React re-renders the header on store ticks; the injection re-applies every 600 ms */
}

const b64 = (buf) => buf.toString("base64");

async function clipOf(p, sels, pad = 0) {
  const boxes = [];
  for (const s of sels) {
    const el = p.locator(s).first();
    if (!(await el.count())) { console.log("   !! no", s); continue; }
    const bb = await el.boundingBox();
    if (bb) boxes.push(bb);
  }
  if (!boxes.length) return null;
  const x = Math.min(...boxes.map((v) => v.x));
  const y = Math.min(...boxes.map((v) => v.y));
  const r = Math.max(...boxes.map((v) => v.x + v.width));
  const bo = Math.max(...boxes.map((v) => v.y + v.height));
  return { x: Math.max(0, Math.round(x - pad)), y: Math.max(0, Math.round(y - pad)), width: Math.round(r - x + pad * 2), height: Math.round(bo - y + pad * 2) };
}

/** Crop of the search card, capped so a state is readable without the empty page below it. */
async function cardClip(p, maxH) {
  const c = await clipOf(p, ["#p-search .card"], 0);
  if (!c) return null;
  const width = Math.min(c.width, 1180);
  const height = Math.min(c.height, maxH);
  return { x: c.x, y: c.y, width, height };
}

/** Size the sheet to its content, then screenshot (no dead space, no downscaling). */
async function shoot(c, file) {
  await wait(c, 150);
  const h = await c.evaluate(() => {
    const b2 = document.body;
    const kids = [...b2.children].map((e) => e.getBoundingClientRect().bottom);
    return Math.ceil(Math.max(0, ...kids) + parseFloat(getComputedStyle(b2).paddingBottom) + 4);
  });
  await c.setViewportSize({ width: c.viewportSize().width, height: h });
  await wait(c, 80);
  await c.screenshot({ path: file });
  await c.close();
  console.log(path.basename(file));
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
    ${blocks.map((x) => `<div style="margin:0 0 14px"><div style="color:#e2e8f0;font:600 14px Inter,system-ui;margin-bottom:6px">${x.label || ""}</div><img style="border-radius:8px;display:block;max-width:100%" src="data:image/png;base64,${x.img}"></div>`).join("")}</body>`);
  await shoot(c, file);
}

/** Device-pixel width of the composed sheet: 2x the CSS width. */
const W = { desktop: 5120, phone: 1600 };
const nat = (clip, pad = 60) => Math.round(clip.width * 2 * 2 + pad);

/** Contrast of two computed colours, for the AA check of the highlight + count chips. */
function contrastInPage() {
  const parse = (c) => {
    const m = c.match(/(\d+(?:\.\d+)?)/g).map(Number);
    return [m[0], m[1], m[2]];
  };
  const lum = (rgb) => {
    const [r, g, b] = rgb.map((v) => {
      const s = v / 255;
      return s <= 0.03928 ? s / 12.92 : Math.pow((s + 0.055) / 1.055, 2.4);
    });
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  };
  const ratio = (a, b2) => {
    const [l1, l2] = [lum(parse(a)), lum(parse(b2))].sort((x, y) => y - x);
    return Math.round(((l1 + 0.05) / (l2 + 0.05)) * 100) / 100;
  };
  const bgOf = (el) => {
    let n = el;
    while (n && n !== document.documentElement) {
      const c = getComputedStyle(n).backgroundColor;
      if (c && !/rgba?\(0, 0, 0, 0\)/.test(c)) return c;
      n = n.parentElement;
    }
    return getComputedStyle(document.body).backgroundColor;
  };
  const out = {};
  const mark = document.querySelector("#p-search mark");
  if (mark) out.mark = { fg: getComputedStyle(mark).color, bg: bgOf(mark), ratio: ratio(getComputedStyle(mark).color, bgOf(mark)) };
  const chip = document.querySelector("#p-search .sg-n");
  if (chip) out.matchesChip = { fg: getComputedStyle(chip).color, bg: bgOf(chip), ratio: ratio(getComputedStyle(chip).color, bgOf(chip)) };
  const tc = document.querySelector("#p-search .tchip");
  if (tc) out.tchip = { fg: getComputedStyle(tc).color, bg: bgOf(tc), ratio: ratio(getComputedStyle(tc).color, bgOf(tc)) };
  const meta = document.querySelector("#p-search .smeta");
  if (meta) out.smeta = { fg: getComputedStyle(meta).color, bg: bgOf(meta), ratio: ratio(getComputedStyle(meta).color, bgOf(meta)) };
  const gmeta = document.querySelector("#p-search .sg-m");
  if (gmeta) out.sgMeta = { fg: getComputedStyle(gmeta).color, bg: bgOf(gmeta), ratio: ratio(getComputedStyle(gmeta).color, bgOf(gmeta)) };
  const more = document.querySelector("#p-search .sg-more");
  if (more) out.sgMore = { fg: getComputedStyle(more).color, bg: bgOf(more), ratio: ratio(getComputedStyle(more).color, bgOf(more)) };
  return out;
}

function geometryInPage() {
  const g = (s) => {
    const e = document.querySelector(s);
    if (!e) return null;
    const r = e.getBoundingClientRect();
    return { w: Math.round(r.width), h: Math.round(r.height) };
  };
  const nav = [...document.querySelectorAll(".side .nav a")].map((a) => a.textContent.trim());
  const tabs = [...document.querySelectorAll(".mtabs a")].map((a) => a.textContent.trim());
  return {
    nav, tabs,
    field: g("#p-search .sfield"),
    bar: g("#p-search .sbar"),
    filt: g("#p-search .sfilt"),
    seg: g("#p-search .sfilt .seg"),
    sel: g("#p-search .sfilt .sel"),
    sw: g("#p-search .sfilt .sw2"),
    meta: g("#p-search .smeta"),
    card: g("#p-search .card"),
    sres: g("#p-search .sres"),
    sg: g("#p-search .sg"),
    snip: g("#p-search .snip"),
    tchip: g("#p-search .tchip"),
    groupH: g("#p-search .sg"),
    scrollW: document.documentElement.scrollWidth,
    navH: g(".side .nav"),
    mtabsH: g(".mtabs"),
    mtabsOverflow: (() => { const m = document.querySelector(".mtabs"); return m ? m.scrollWidth - m.clientWidth : null; })(),
    pageW: Math.round(document.querySelector("#p-search").getBoundingClientRect().width),
    cardW: Math.round(document.querySelector("#p-search .card").getBoundingClientRect().width),
  };
}

// ---------------------------------------------------------------- 35a — the Search page + nav
async function groupPage() {
  for (const theme of ["light", "dark"]) {
    for (const vp of ["desktop", "phone"]) {
      let { ctx, p } = await open(theme, vp, "/#/history");
      const curFull = (await p.screenshot(vp === "desktop" ? undefined : { fullPage: true })).toString("base64");
      await ctx.close();

      ({ ctx, p } = await open(theme, vp, "/#/history"));
      await inject(p, { state: "results", more: true });
      const newFull = (await p.screenshot(vp === "desktop" ? undefined : { fullPage: true })).toString("base64");
      const clip = await cardClip(p, vp === "desktop" ? 760 : 900);
      const crop = clip ? (await p.screenshot({ clip })).toString("base64") : "";
      measure[`page-${vp}-${theme}`] = await p.evaluate(geometryInPage);
      measure[`contrast-${vp}-${theme}`] = await p.evaluate(contrastInPage);
      await ctx.close();

      await compose(path.join(OUT, `35a-page-${vp}-${theme}.png`), curFull, newFull,
        "CURRENT — History: the only way to find a recording (file names)", "NEW — Search: every spoken line, grouped by recording", W[vp]);
      const navClip = vp === "desktop" ? { x: 0, y: 0, width: 232, height: 340 } : { x: 0, y: 52, width: 390, height: 74 };
      const blocks = [{ label: "NEW · Search page, native 2×", img: crop }];
      if (vp === "desktop") {
        const { ctx: c2, p: p2 } = await open(theme, vp, "/#/history");
        await inject(p2, { state: "results" });
        blocks.push({ label: "NEW · sidebar (Search sits between History and System)", img: (await p2.screenshot({ clip: navClip })).toString("base64") });
        await c2.close();
      }
      if (crop) await labelled(path.join(OUT, `35a-crop-${vp}-${theme}.png`), blocks,
        `Search page — ${vp}, ${theme}`, "SAMPLE results (the app has no jobs); real shell, tokens and components", Math.round(clip.width * 2) + 44);
    }
  }
}

// ---------------------------------------------------------------- 35b — states + result anatomy
async function groupStates() {
  const STATES = [
    ["Before typing", { state: "empty", q: "" }],
    ["Typing · loading (debounced 250 ms)", { state: "loading", q: "bud" }],
    ["Results · best 3 per recording · Show more", { state: "results", q: "budget", more: true }],
    ["No results · the query is echoed", { state: "none", q: "the budget for the new dashboard migration" }],
    ["Error + Retry", { state: "error", q: "budget" }],
    ["Include filtered lines on", { state: "results", q: "budget", filtered: true }],
    ["Arabic query (RTL snippets)", { state: "results", q: "الميزانية", data: "arabic" }],
  ];
  for (const theme of ["light", "dark"]) {
    for (const vp of ["desktop", "phone"]) {
      const shots = [];
      for (const [label, opts] of STATES) {
        const { ctx, p } = await open(theme, vp, "/#/history");
        await inject(p, opts);
        const clip = await cardClip(p, vp === "desktop" ? 470 : 640);
        const img = clip ? (await p.screenshot({ clip })).toString("base64") : "";
        if (label.startsWith("Results · best")) measure[`state-${vp}-${theme}`] = await p.evaluate(geometryInPage);
        shots.push({ label: label + (clip ? ` · ${Math.round(clip.width)}×${Math.round(clip.height)} px` : ""), img });
        await ctx.close();
      }
      await labelled(path.join(OUT, `35b-states-${vp}-${theme}.png`), shots,
        `Search page — every state (${vp}, ${theme})`, "SAMPLE data; one card, no new page chrome", Math.min(vp === "desktop" ? 2200 : 800, 2200));
    }
  }
}

// ---------------------------------------------------------------- 35c — History entry
async function groupEntry() {
  for (const theme of ["light", "dark"]) {
    for (const vp of ["desktop", "phone"]) {
      let { ctx, p } = await open(theme, vp, "/#/history");
      /* desktop: the header's left part (title, note, the new link). Export CSV keeps its place at
         the right edge, untouched. phone: the tab strip is the entry (4 → 5 tabs). */
      const headerClip = async (pp) => {
        if (vp === "phone") {
          const m = await pp.locator(".mtabs").first().boundingBox();
          return { x: 0, y: Math.round(m.y - 4), width: 390, height: Math.round(m.height + 8) };
        }
        const bb = await pp.locator("#p-history .ch").first().boundingBox();
        return { x: Math.round(bb.x - 12), y: Math.round(bb.y - 8), width: 820, height: Math.round(bb.height + 16) };
      };
      const curClip = await headerClip(p);
      const cur = (await p.screenshot({ clip: curClip })).toString("base64");
      const curHeader = await p.evaluate(() => {
        const ch = document.querySelector("#p-history .ch");
        const r = ch.getBoundingClientRect();
        return { h: Math.round(r.height), note: ch.querySelector(".note")?.textContent.trim() };
      });
      await ctx.close();

      ({ ctx, p } = await open(theme, vp, "/#/history"));
      await inject(p, vp === "phone" ? { entry: "navonly" } : { entry: "link", link: true });
      const nw = (await p.screenshot({ clip: await headerClip(p) })).toString("base64");
      const newHeader = await p.evaluate(() => {
        const ch = document.querySelector("#p-history .ch");
        const r = ch.getBoundingClientRect();
        const l = ch.querySelector(".srchlink");
        return { h: Math.round(r.height), note: ch.querySelector(".note")?.textContent.trim(), linkW: l ? Math.round(l.getBoundingClientRect().width) : null, linkH: l ? Math.round(l.getBoundingClientRect().height) : null };
      });
      measure[`entry-${vp}-${theme}`] = { current: curHeader, next: newHeader };
      await ctx.close();

      await compose(path.join(OUT, `35c-entry-${vp}-${theme}.png`), cur, nw,
        vp === "desktop" ? "CURRENT — History header: no way into the transcript text" : "CURRENT — History, four tabs, file names only",
        vp === "desktop" ? "NEW — “Search transcripts” next to the title (Export CSV keeps its place)" : "NEW — the Search tab is the phone entry (no extra link row)", vp === "desktop" ? 3200 : 1600);
    }
  }
}

// ---------------------------------------------------------------- 35d — jump state on a job
async function groupJump() {
  for (const theme of ["light", "dark"]) {
    for (const vp of ["desktop", "phone"]) {
      let { ctx, p } = await open(theme, vp, "/#/");
      await inject(p, { jump: true, jumpOn: false });
      const clipCur = await clipOf(p, ["#p-jump .card"], 0);
      const cur = clipCur ? (await p.screenshot({ clip: clipCur })).toString("base64") : "";
      await ctx.close();

      ({ ctx, p } = await open(theme, vp, "/#/"));
      await inject(p, { jump: true });
      const clipNew = await clipOf(p, ["#p-jump .card"], 0);
      const nw = clipNew ? (await p.screenshot({ clip: clipNew })).toString("base64") : "";
      const m = await p.evaluate(() => {
        const li = document.querySelector("#p-jump .segs li.jump");
        const note = document.querySelector("#p-jump .jumpnote");
        return {
          segH: li ? Math.round(li.getBoundingClientRect().height) : null,
          noteH: note ? Math.round(note.getBoundingClientRect().height) : null,
          anim: li ? getComputedStyle(li).animationName : null,
          shadow: li ? getComputedStyle(li).boxShadow : null,
        };
      });
      measure[`jump-${vp}-${theme}`] = m;
      await ctx.close();

      await compose(path.join(OUT, `35d-jump-${vp}-${theme}.png`), cur, nw,
        "CURRENT — a job opened at the top", "NEW — opened at ?t=812.4: segment highlighted, player seeked", clipCur ? nat(clipCur, 90) : W[vp]);
    }
  }
}

// ---------------------------------------------------------------- 35e — entry-point options A vs B
async function groupOptions() {
  for (const vp of ["desktop", "phone"]) {
    const shots = [];
    let { ctx, p } = await open("light", vp, "/#/history");
    await inject(p, { entry: "history", state: "results", more: true, q: "budget" });
    let clip = await clipOf(p, ["#p-history .card"], 0);
    if (clip) clip = { ...clip, width: Math.min(clip.width, 1180), height: Math.min(clip.height, vp === "desktop" ? 620 : 900) };
    shots.push({ label: "B · inside History: a “Files | Words” switch (nav stays 4 items)", img: clip ? (await p.screenshot({ clip })).toString("base64") : "" });
    await ctx.close();

    ({ ctx, p } = await open("light", vp, "/#/history"));
    await inject(p, { entry: "nav", state: "results", more: true, q: "budget" });
    clip = await cardClip(p, vp === "desktop" ? 620 : 900);
    shots.push({ label: "A · its own page + nav item (recommended)", img: clip ? (await p.screenshot({ clip })).toString("base64") : "" });
    await ctx.close();

    await labelled(path.join(OUT, `35e-options-${vp}.png`), shots,
      `Where search lives — ${vp}`, "SAMPLE results on both sides; C (a field in the top bar) is described in the spec, not drawn", vp === "desktop" ? 2200 : 800);
  }
}

(async () => {
  b = await chromium.launch();
  if (want("page")) await groupPage();
  if (want("states")) await groupStates();
  if (want("entry")) await groupEntry();
  if (want("jump")) await groupJump();
  if (want("options")) await groupOptions();
  fs.writeFileSync(path.join(OUT, "measure.json"), JSON.stringify(measure, null, 2));
  await b.close();
})();
