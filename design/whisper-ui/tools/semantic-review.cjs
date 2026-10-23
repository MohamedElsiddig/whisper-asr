/**
 * #41 Search by meaning (P3.8 · S7) — CURRENT vs NEW captures on the real console.
 *
 *   APP_PORT=8010 design/whisper-ui/tools/run.sh semantic-review.cjs
 *   APP_PORT=8010 ONLY=states design/whisper-ui/tools/run.sh semantic-review.cjs
 *
 * Both sides run the approved #35 search page (changes/35-search.js) — it is approved but not built
 * yet, so it is the baseline. CURRENT = #35 word search for the same query and data; NEW = #41 on top.
 * Nothing is written to the app. Every result and every index number is SAMPLE DATA.
 * 2x device pixels, 2560x1440 and 390x844, light + dark; sheets composed at 5120 / 1600.
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");

const APP = process.env.APP_URL || `http://host.docker.internal:${process.env.APP_PORT || 8010}`;
const ROOT = path.resolve(__dirname, "..");
const OUT = path.join(ROOT, "review-out/p38-semantic");
const INJ35 = fs.readFileSync(path.join(ROOT, "changes/35-search.js"), "utf8");
const INJ41 = fs.readFileSync(path.join(ROOT, "changes/41-semantic.js"), "utf8");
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

async function s35(p, opts) {
  await p.evaluate((o) => { window.__S = o; window.__S35_APPLIED = false; }, opts);
  await p.addScriptTag({ content: INJ35 });
  await p.waitForFunction(() => window.__S35_APPLIED === true, null, { timeout: 15000 })
    .catch(() => console.log("!! 35 injection did not finish"));
  await wait(p, 900);
}

async function s41(p, opts) {
  await p.evaluate((o) => { window.__M = o; window.__M41_APPLIED = false; }, opts);
  await p.addScriptTag({ content: INJ41 });
  await p.waitForFunction(() => window.__M41_APPLIED === true, null, { timeout: 15000 })
    .catch(() => console.log("!! 41 injection did not finish", JSON.stringify(opts)));
  await wait(p, 500);
}

const Q = "when will we start hiring";

/** CURRENT: #35 word search, same query and data (bare = no meaning layer). */
async function cur(p) {
  await s35(p, { entry: "nav", state: "results", q: Q });
  await s41(p, { bare: true, data: "wordonly", index: "ready" });
}
/** NEW: #41 on top of #35. */
async function nw(p, o) {
  await s35(p, { entry: "nav", state: "results", q: o.q || Q });
  await s41(p, Object.assign({ on: true, index: "ready", data: "mixed" }, o));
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

async function cardClip(p, maxH) {
  const c = await clipOf(p, ["#p-search .card"], 0);
  if (!c) return null;
  return { x: c.x, y: c.y, width: Math.min(c.width, 1180), height: Math.min(c.height, maxH) };
}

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

const W = { desktop: 5120, phone: 1600 };

function contrastInPage() {
  const parse = (c) => c.match(/(\d+(?:\.\d+)?)/g).map(Number);
  const lum = (rgb) => {
    const [r, g, bb] = rgb.map((v) => { const s = v / 255; return s <= 0.03928 ? s / 12.92 : Math.pow((s + 0.055) / 1.055, 2.4); });
    return 0.2126 * r + 0.7152 * g + 0.0722 * bb;
  };
  const ratio = (a, bb) => {
    const [l1, l2] = [lum(parse(a)), lum(parse(bb))].sort((x, y) => y - x);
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
  for (const [k, sel] of [["mkWord", ".mk.word"], ["mkSem", ".mk.sem"], ["idx", "#p-search .idx"], ["snote", "#p-search .snote"], ["needP", "#p-search .sneed p"], ["panelRow", "#p-search .idxpanel .row span"]]) {
    const el = document.querySelector(sel);
    if (el) out[k] = { fg: getComputedStyle(el).color, bg: bgOf(el), ratio: ratio(getComputedStyle(el).color, bgOf(el)) };
  }
  return out;
}

function geometryInPage() {
  const g = (s) => {
    const e = document.querySelector(s);
    if (!e) return null;
    const r = e.getBoundingClientRect();
    return { w: Math.round(r.width), h: Math.round(r.height) };
  };
  const snip = document.querySelector("#p-search .snip");
  return {
    sbar: g("#p-search .sbar"),
    mean: g("#p-search .sbar .mean"),
    note: g("#p-search .snote"),
    filt: g("#p-search .sfilt"),
    idx: g("#p-search .idx"),
    smeta: g("#p-search .smeta"),
    snip: g("#p-search .snip"),
    mk: g("#p-search .mk"),
    card: g("#p-search .card"),
    need: g("#p-search .sneed"),
    scrollW: document.documentElement.scrollWidth,
    snipCols: snip ? getComputedStyle(snip).gridTemplateColumns : null,
  };
}

// ---------------------------------------------------------------- 41a — the switch (off state, nothing else changes)
async function groupSwitch() {
  for (const theme of ["light", "dark"]) {
    for (const vp of ["desktop", "phone"]) {
      let { ctx, p } = await open(theme, vp, "/#/history");
      await cur(p);
      const curFull = (await p.screenshot(vp === "desktop" ? undefined : { fullPage: true })).toString("base64");
      const cBox = await clipOf(p, ["#p-search .sbar", "#p-search .smeta"], 0);
      const curTop = (await p.screenshot({ clip: { x: cBox.x, y: cBox.y, width: cBox.width, height: Math.min(cBox.height, vp === "desktop" ? 200 : 260) } })).toString("base64");
      await ctx.close();

      ({ ctx, p } = await open(theme, vp, "/#/history"));
      await nw(p, { on: false, data: "wordonly" });
      const newFull = (await p.screenshot(vp === "desktop" ? undefined : { fullPage: true })).toString("base64");
      const nBox = await clipOf(p, ["#p-search .sbar", "#p-search .smeta"], 0);
      const newTop = (await p.screenshot({ clip: { x: nBox.x, y: nBox.y, width: nBox.width, height: Math.min(nBox.height, vp === "desktop" ? 200 : 260) } })).toString("base64");
      measure[`switch-${vp}-${theme}`] = await p.evaluate(geometryInPage);
      await ctx.close();

      await compose(path.join(OUT, `41a-page-${vp}-${theme}.png`), curFull, newFull,
        "CURRENT — Search (#35), no meaning switch", "NEW — “Search by meaning”, off by default: nothing else changes", W[vp]);
      await labelled(path.join(OUT, `41a-crop-${vp}-${theme}.png`), [
        { label: "CURRENT · the field row", img: curTop },
        { label: "NEW · the switch sits right of the word field; the page is otherwise identical", img: newTop },
      ], `#41a · the switch — ${vp}, ${theme}`, "SAMPLE results; the shell, page, tokens and classes are the real ones",
      vp === "desktop" ? Math.round(VP[vp].width * 2) + 44 : Math.round(nBox.width * 2) + 44);
    }
  }
}

// ---------------------------------------------------------------- 41b — mixed results, why each line is there
async function groupResults() {
  for (const theme of ["light", "dark"]) {
    for (const vp of ["desktop", "phone"]) {
      let { ctx, p } = await open(theme, vp, "/#/history");
      await cur(p);
      const clipCur = await cardClip(p, vp === "desktop" ? 760 : 900);
      const curImg = clipCur ? (await p.screenshot({ clip: clipCur })).toString("base64") : "";
      await ctx.close();

      ({ ctx, p } = await open(theme, vp, "/#/history"));
      await nw(p, {});
      const clipNew = await cardClip(p, vp === "desktop" ? 760 : 900);
      const nwImg = clipNew ? (await p.screenshot({ clip: clipNew })).toString("base64") : "";
      measure[`results-${vp}-${theme}`] = await p.evaluate(geometryInPage);
      measure[`contrast-${vp}-${theme}`] = await p.evaluate(contrastInPage);
      await ctx.close();

      await compose(path.join(OUT, `41b-results-${vp}-${theme}.png`), curImg, nwImg,
        `CURRENT — word search for “${Q}”: 2 lines, no meaning`,
        "NEW — meaning on: 9 lines, 5 of them with no words in common", clipCur ? Math.round(clipCur.width * 2 * 2 + 60) : W[vp]);
    }
  }
}

// ---------------------------------------------------------------- 41c — the Local index strip + drawer
async function groupIndex() {
  const STATES = [
    ["Ready · one status line", { index: "ready" }],
    ["Details open · Rebuild / Delete, last built, model, privacy line", { index: "ready", drawer: true }],
    ["Building · 41% · 120 of 300 recordings", { index: "building" }],
    ["Error · Retry", { index: "error" }],
  ];
  for (const theme of ["light", "dark"]) {
    for (const vp of ["desktop", "phone"]) {
      let { ctx, p } = await open(theme, vp, "/#/history");
      await cur(p);
      const c0 = await clipOf(p, ["#p-search .sbar", "#p-search .smeta"], 0);
      const curImg = c0 ? (await p.screenshot({ clip: { x: c0.x, y: c0.y, width: c0.width, height: Math.min(c0.height, 200) } })).toString("base64") : "";
      await ctx.close();

      const shots = [{ label: "CURRENT · no index anywhere: filters, then the count line", img: curImg }];
      for (const [label, o] of STATES) {
        ({ ctx, p } = await open(theme, vp, "/#/history"));
        await nw(p, o);
        const c = await clipOf(p, ["#p-search .sbar", "#p-search .smeta"], 0);
        const cap = o.drawer ? (vp === "desktop" ? 520 : 620) : (vp === "desktop" ? 300 : 420);
        const clip = c ? { x: c.x, y: c.y, width: c.width, height: Math.min(c.height, cap) } : null;
        if (label.startsWith("Ready · one")) measure[`index-${vp}-${theme}`] = await p.evaluate(geometryInPage);
        shots.push({ label: `NEW · ${label}`, img: clip ? (await p.screenshot({ clip })).toString("base64") : "" });
        await ctx.close();
      }
      await labelled(path.join(OUT, `41c-index-${vp}-${theme}.png`), shots,
        `#41c · Local index — ${vp}, ${theme}`, "SAMPLE numbers (300 recordings, 14 MB): the index does not exist yet",
        vp === "desktop" ? 2200 : 824);
    }
  }
}

// ---------------------------------------------------------------- 41d — every state of the page
async function groupStates() {
  const STATES = [
    ["Off (default) · the page is #35", { on: false }],
    ["On · index ready · mixed results", {}],
    ["On · index ready · details open", { drawer: true }],
    ["On · building · 41% · word matches only for now", { index: "building" }],
    ["On · no index yet · Build index", { index: "none" }],
    ["On · index error · Retry", { index: "error" }],
    ["On · no word and no meaning matches", { data: "none" }],
    ["On · ready · no meaning matches", { data: "wordonly" }],
  ];
  for (const theme of ["light", "dark"]) {
    for (const vp of ["desktop", "phone"]) {
      const shots = [];
      for (const [label, o] of STATES) {
        const { ctx, p } = await open(theme, vp, "/#/history");
        await nw(p, o);
        const clip = await cardClip(p, vp === "desktop" ? 470 : 660);
        shots.push({ label: label + (clip ? ` · ${Math.round(clip.width)}×${Math.round(clip.height)} px` : ""), img: clip ? (await p.screenshot({ clip })).toString("base64") : "" });
        await ctx.close();
      }
      await labelled(path.join(OUT, `41d-states-${vp}-${theme}.png`), shots,
        `Search by meaning — every state (${vp}, ${theme})`, "SAMPLE data; one card, no new page chrome", vp === "desktop" ? 2200 : 800);
    }
  }
}

// ---------------------------------------------------------------- 41e — where the index lives: A vs B
async function groupOptions() {
  for (const theme of ["light", "dark"]) {
    const shots = [];
    let { ctx, p } = await open(theme, "desktop", "/#/history");
    await nw(p, { drawer: true });
    let clip = await cardClip(p, 470);
    shots.push({ label: "A · on the Search page, under the filters — recommended (the mode and its index live together)", img: clip ? (await p.screenshot({ clip })).toString("base64") : "" });
    await ctx.close();

    ({ ctx, p } = await open(theme, "desktop", "/#/system?tab=text"));
    await p.evaluate(() => {
      const panel = document.getElementById("stpanel-text");
      if (!panel) return;
      const card = document.createElement("section");
      card.className = "card";
      card.id = "c41b";
      card.innerHTML = `<div class="ch"><h2>Local index</h2><span class="note">Search by meaning</span></div>
        <div style="padding:11px 13px 13px">
          <label style="display:flex;align-items:center;justify-content:space-between;gap:10px;font-size:12px;font-weight:600;color:var(--text-2)">
            Search by meaning <span class="sw2"><i></i></span></label>
          <p style="margin:7px 0 10px;font-size:11.5px;line-height:1.5;color:var(--faint)">300 recordings · 14 MB · built 2 h ago. Nothing leaves this machine.</p>
          <div style="display:flex;gap:8px"><button class="btn sm">Rebuild index</button><button class="btn sm" style="color:var(--red)">Delete index</button></div>
        </div>`;
      panel.appendChild(card);
    });
    await wait(p, 400);
    const panel = await p.locator("#stpanel-text").first().boundingBox();
    clip = panel ? { x: Math.round(panel.x), y: Math.round(panel.y), width: Math.min(Math.round(panel.width), 2300), height: Math.min(Math.round(panel.height), 700) } : null;
    shots.push({ label: "B · a card in System → Wording: two screens for one feature, and Wording is about how words are written", img: clip ? (await p.screenshot({ clip })).toString("base64") : "" });
    await ctx.close();

    await labelled(path.join(OUT, `41e-options-${theme}.png`), shots,
      `Where the index lives — desktop, ${theme}`, "SAMPLE index numbers on both sides; the System page is the real one (Wording tab, shipped in cb0b394)",
      2400);
  }
}

(async () => {
  b = await chromium.launch();
  if (want("switch")) await groupSwitch();
  if (want("results")) await groupResults();
  if (want("index")) await groupIndex();
  if (want("states")) await groupStates();
  if (want("options")) await groupOptions();
  fs.writeFileSync(path.join(OUT, "measure.json"), JSON.stringify(measure, null, 2));
  await b.close();
})();
