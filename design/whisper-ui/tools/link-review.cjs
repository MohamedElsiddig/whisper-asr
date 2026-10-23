/**
 * #36 Transcribe from a link (P3.8 · S4) — CURRENT vs NEW on the real console.
 *
 *   APP_PORT=8010 design/whisper-ui/tools/run.sh link-review.cjs
 *   APP_PORT=8010 ONLY=entry,job design/whisper-ui/tools/run.sh link-review.cjs
 *
 * CURRENT = the real page. NEW = the same page with changes/36-import.js injected.
 * Nothing is written to the app. Every title, size, duration and error is SAMPLE DATA: no link
 * was fetched (no network call is made by this script).
 *
 * 2× device pixels. Desktop comparisons are stacked vertically at their native 2× size (3860 px
 * for the New transcription card) so nothing is downscaled; phone pairs are side by side at
 * 1600 px. Full-page desktop shots are 2560×1440 @2× = 5120×2880.
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");

const APP = process.env.APP_URL || `http://host.docker.internal:${process.env.APP_PORT || 8010}`;
const ROOT = path.resolve(__dirname, "..");
const OUT = path.join(ROOT, "review-out/p38-import");
const INJECT = fs.readFileSync(path.join(ROOT, "changes/36-import.js"), "utf8");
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
  await p.evaluate((o) => { window.__S = o; window.__S36_APPLIED = false; }, opts);
  await p.addScriptTag({ content: INJECT });
  await p.waitForFunction(() => window.__S36_APPLIED === true, null, { timeout: 15000 })
    .catch(() => console.log("!! injection did not finish", JSON.stringify(opts)));
  await wait(p, 1200); /* React re-renders on store ticks; the injection re-applies every 600 ms */
}

/** PNG pixel size straight from the IHDR chunk (no image library needed). */
function pngSize(buf) {
  return { w: buf.readUInt32BE(16), h: buf.readUInt32BE(20) };
}

const el = (p, sel) => p.locator(sel).first();
async function shot(p, sel, label) {
  const l = el(p, sel);
  if (!(await l.count())) { console.log("   !! no", sel); return null; }
  /* sticky chrome (topbar, phone tabs) would be painted over the top of a tall element crop */
  await p.evaluate(() => {
    document.querySelectorAll(".top, .mtabs, .stbar, .recbar").forEach((e) => { e.dataset.liPos = e.style.position; e.style.position = "static"; });
  });
  await wait(p, 60);
  const buf = await l.screenshot();
  await p.evaluate(() => {
    document.querySelectorAll(".top, .mtabs, .stbar, .recbar").forEach((e) => { e.style.position = e.dataset.liPos || ""; delete e.dataset.liPos; });
  });
  if (label) console.log(`   ${label}: ${sel} -> ${buf.length} bytes`);
  return buf;
}

/** Union clip of several elements at 2x: scrolls the first into view, clamps to the viewport. */
async function clipShot(p, sels, pad = 0) {
  await p.evaluate((s) => {
    document.querySelectorAll(".top, .mtabs, .stbar, .recbar").forEach((e) => { e.style.position = "static"; });
    document.querySelector(s)?.scrollIntoView({ block: "start" });
  }, sels[0]);
  await wait(p, 250);
  const boxes = [];
  for (const s of sels) {
    const l = el(p, s);
    if (!(await l.count())) { console.log("   !! no", s); continue; }
    const bb = await l.boundingBox();
    if (bb) boxes.push(bb);
  }
  if (!boxes.length) return null;
  const vp = p.viewportSize();
  const x = Math.max(0, Math.min(...boxes.map((v) => v.x)) - pad);
  const y = Math.max(0, Math.min(...boxes.map((v) => v.y)) - pad);
  const r = Math.min(vp.width, Math.max(...boxes.map((v) => v.x + v.width)) + pad);
  const bo = Math.min(vp.height, Math.max(...boxes.map((v) => v.y + v.height)) + pad);
  const clip = { x: Math.round(x), y: Math.round(y), width: Math.round(r - x), height: Math.round(bo - y) };
  if (clip.height < 8 || clip.width < 8) { console.log("   !! empty clip", JSON.stringify(clip)); return null; }
  const buf = await p.screenshot({ clip });
  await p.evaluate(() => { document.querySelectorAll(".top, .mtabs, .stbar, .recbar").forEach((e) => { e.style.position = ""; }); });
  return buf;
}

/** The owner's meeting transcript stays out of the repo: blur it before a page-level capture. */
async function blurTranscript(p) {
  await p.evaluate(() => {
    document.querySelectorAll("#p-transcribe .segs, #p-transcribe .ftext, #p-transcribe .ptext, #p-transcribe .ldraft, #p-transcribe .tbox.segs-empty")
      .forEach((e) => { e.style.filter = "blur(12px)"; });
  });
  await wait(p, 80);
}

/** Sheet of stacked images, each drawn at half its pixel size = 1:1 with the 2× capture. */
async function stack(file, _w, imgs, caption, sub) {
  const W = Math.max(...imgs.map((i) => pngSize(i.b64).w)) / 2;
  const cssW = W + 40;
  const c = await b.newPage({ viewport: { width: cssW, height: 600 }, deviceScaleFactor: 2 });
  await c.setContent(`<body style="margin:0;background:#0f172a;padding:20px;font:600 15px Inter,system-ui">
    ${caption ? `<div style="color:#93c5fd;font-size:17px;margin:0 0 3px">${caption}</div>` : ""}
    ${sub ? `<div style="color:#c7d2fe;font-size:12.5px;font-weight:500;margin:0 0 14px">${sub}</div>` : ""}
    ${imgs.map((x) => `<div style="margin:0 0 16px">
      <div style="color:${x.tone === "new" ? "#93c5fd" : "#e2e8f0"};font-size:12.5px;margin:0 0 6px">${x.label}</div>
      <img style="display:block;border-radius:8px;width:${pngSize(x.b64).w / 2}px" src="data:image/png;base64,${x.b64.toString("base64")}">
    </div>`).join("")}</body>`);
  await wait(c, 120);
  const h = await c.evaluate(() => Math.ceil(document.body.getBoundingClientRect().height + 8));
  await c.setViewportSize({ width: cssW, height: h });
  await wait(c, 80);
  await c.screenshot({ path: file });
  await c.close();
  console.log("  ", path.basename(file));
}

/** Side-by-side, each image at half its pixel size (1:1 with the 2× capture). */
async function pair(file, _w, a, bb, la, lb, caption, sub) {
  const W = Math.max(pngSize(a).w, pngSize(bb).w) / 2;
  const cssW = 2 * W + 46;
  const c = await b.newPage({ viewport: { width: cssW, height: 600 }, deviceScaleFactor: 2 });
  await c.setContent(`<body style="margin:0;background:#0f172a;padding:16px;font:600 14px Inter,system-ui">
    ${caption ? `<div style="color:#93c5fd;font-size:16px;margin:0 0 3px">${caption}</div>` : ""}
    ${sub ? `<div style="color:#c7d2fe;font-size:12px;font-weight:500;margin:0 0 12px">${sub}</div>` : ""}
    <div style="display:flex;gap:14px;align-items:flex-start">
      <div style="width:${W}px;flex:none"><div style="color:#e2e8f0;font-size:12px;margin:0 0 5px">${la}</div>
        <img style="width:${pngSize(a).w / 2}px;display:block;border-radius:7px" src="data:image/png;base64,${a.toString("base64")}"></div>
      <div style="width:${W}px;flex:none"><div style="color:#93c5fd;font-size:12px;margin:0 0 5px">${lb}</div>
        <img style="width:${pngSize(bb).w / 2}px;display:block;border-radius:7px" src="data:image/png;base64,${bb.toString("base64")}"></div>
    </div></body>`);
  await wait(c, 120);
  const h = await c.evaluate(() => Math.ceil(document.body.getBoundingClientRect().height + 8));
  await c.setViewportSize({ width: cssW, height: h });
  await wait(c, 80);
  await c.screenshot({ path: file });
  await c.close();
  console.log("  ", path.basename(file));
}

/** Grid of images at half their pixel size (1:1 with the 2× captures). */
async function grid(file, _w, imgs, caption, sub, cols = 2) {
  const W = Math.max(...imgs.map((i) => pngSize(i.b64).w)) / 2;
  const cssW = cols * W + (cols - 1) * 12 + 36;
  const c = await b.newPage({ viewport: { width: cssW, height: 600 }, deviceScaleFactor: 2 });
  await c.setContent(`<body style="margin:0;background:#0f172a;padding:18px;font:600 14px Inter,system-ui">
    ${caption ? `<div style="color:#93c5fd;font-size:16px;margin:0 0 3px">${caption}</div>` : ""}
    ${sub ? `<div style="color:#c7d2fe;font-size:12px;font-weight:500;margin:0 0 12px">${sub}</div>` : ""}
    <div style="display:grid;grid-template-columns:repeat(${cols},${W}px);gap:12px;align-items:start">
    ${imgs.map((x) => `<div><div style="color:#c7d2fe;font-size:11.5px;margin:0 0 5px">${x.label}</div>
      <img style="width:${pngSize(x.b64).w / 2}px;display:block;border-radius:7px" src="data:image/png;base64,${x.b64.toString("base64")}"></div>`).join("")}
    </div></body>`);
  await wait(c, 120);
  const h = await c.evaluate(() => Math.ceil(document.body.getBoundingClientRect().height + 8));
  await c.setViewportSize({ width: cssW, height: h });
  await wait(c, 80);
  await c.screenshot({ path: file });
  await c.close();
  console.log("  ", path.basename(file));
}

/* contrast helper, evaluated in the page */
const CONTRAST = () => {
  const parse = (c) => c.match(/(\d+(?:\.\d+)?)/g).map(Number).slice(0, 3);
  const lum = (rgb) => {
    const [r, g, bb] = rgb.map((v) => { const s = v / 255; return s <= 0.03928 ? s / 12.92 : Math.pow((s + 0.055) / 1.055, 2.4); });
    return 0.2126 * r + 0.7152 * g + 0.0722 * bb;
  };
  const ratio = (a, bb) => { const [l1, l2] = [lum(parse(a)), lum(parse(bb))].sort((x, y) => y - x); return Math.round(((l1 + 0.05) / (l2 + 0.05)) * 100) / 100; };
  const bgOf = (e) => { let n = e; while (n && n !== document.documentElement) { const c = getComputedStyle(n).backgroundColor; if (c && !/rgba?\(0, 0, 0, 0\)/.test(c)) return c; n = n.parentElement; } return getComputedStyle(document.body).backgroundColor; };
  const out = {};
  for (const [k, sel] of Object.entries({
    site: ".li-site", meta: ".li-meta", help: ".li-help", legal: ".li-legal", ver: ".li-ver", err: ".li-err", skline: ".li-sk-line", offhint: ".li-offhint",
  })) {
    const e = document.querySelector(sel);
    if (e) out[k] = { fg: getComputedStyle(e).color, bg: bgOf(e), ratio: ratio(getComputedStyle(e).color, bgOf(e)) };
  }
  return out;
};

const GEO = () => {
  const g = (s) => { const e = document.querySelector(s); if (!e) return null; const r = e.getBoundingClientRect(); return { w: Math.round(r.width), h: Math.round(r.height), x: Math.round(r.x), y: Math.round(r.y) }; };
  const row = document.querySelector("#p-transcribe .newcard .acts-r");
  return {
    acts: g("#p-transcribe .newcard .acts-r"),
    actsKids: row ? [...row.children].map((e) => ({ t: e.textContent.trim(), w: Math.round(e.getBoundingClientRect().width), h: Math.round(e.getBoundingClientRect().height) })) : [],
    actsWrap: row ? Math.round(row.getBoundingClientRect().height) : null,
    dz: g("#p-transcribe .newcard .dz"),
    card: g("#p-transcribe .newcard"),
    dlg: g(".li-dlg"),
    fld: g(".li-fld"),
    prev: g(".li-prev"),
    legal: g(".li-legal"),
    foot: g(".li-dlg .lf"),
    job: g("[data-li-job]"),
    scrollW: document.documentElement.scrollWidth,
  };
};

/* ---------------------------------------------------------------- 36a — entry point */
async function groupEntry() {
  for (const theme of ["light", "dark"]) {
    for (const vp of ["desktop", "phone"]) {
      let { ctx, p } = await open(theme, vp, "/#/");
      const cur = await shot(p, "#p-transcribe .newcard");
      await inject(p, { entry: "btn" });
      const neu = await shot(p, "#p-transcribe .newcard");
      measure[`entry-${vp}-${theme}`] = await p.evaluate(GEO);
      if (vp === "desktop") {
        await stack(path.join(OUT, `36a-entry-desktop-${theme}.png`), 1960, [
          { b64: cur, label: "CURRENT — Choose file · Record" },
          { b64: neu, label: "NEW — a third action: From a link", tone: "new" },
        ], "36a · Entry point — New transcription card", "Real console, real card, 2560×1440 viewport, 2×. Desktop sheet stacked at native 2× (3860 px per card), nothing downscaled.");
      } else {
        await pair(path.join(OUT, `36a-entry-phone-${theme}.png`), 1600, cur, neu, "CURRENT", "NEW", "36a · Entry point — phone (390×844, 2×)", "NEW: From a link takes a second row, full width, 44 px tall — Choose file and Record never shrink.");
      }
      await ctx.close();
    }
  }
}

/* ---------------------------------------------------------------- 36b — entry option B on a phone */
async function groupOptions() {
  const { ctx, p } = await open("light", "phone", "/#/");
  await inject(p, { entry: "btn" });
  const a = await shot(p, "#p-transcribe .newcard .dz");
  await p.evaluate(() => { document.querySelector("#li-dlgwrap")?.remove(); });
  await inject(p, { entry: "link" });
  const bb = await shot(p, "#p-transcribe .newcard .dz");
  measure["options-phone"] = await p.evaluate(GEO);
  await pair(path.join(OUT, "36b-options-phone-light.png"), 1600, a, bb, "A · third button (recommended)", "B · text link under the actions", "36b · Entry point on a phone — two options", "Same drop zone, 390×844, 2×. A adds 54 px to the card; B adds 44 px and no button.");
  await ctx.close();
}

/* ---------------------------------------------------------------- 36c — the dialog */
async function groupDialog() {
  const states = ["empty", "resolving", "preview", "preview-direct"];
  const errors = ["invalid", "err-unsupported", "err-removed", "err-signin", "err-bot", "err-long", "err-large", "err-noaudio", "err-network"];
  for (const theme of ["light", "dark"]) {
    /* full page with the dialog open (context) */
    {
      const { ctx, p } = await open(theme, "desktop", "/#/");
      await inject(p, { entry: "btn", dialog: "preview" });
      await blurTranscript(p);
      measure[`dialog-preview-${theme}`] = await p.evaluate(GEO);
      measure[`contrast-dialog-${theme}`] = await p.evaluate(CONTRAST);
      await p.screenshot({ path: path.join(OUT, `36c-dialog-preview-desktop-${theme}.png`) });
      console.log("   36c-dialog-preview-desktop-" + theme + ".png");
      await ctx.close();
    }
    /* states grid */
    {
      const imgs = [];
      for (const st of states) {
        const { ctx, p } = await open(theme, "desktop", "/#/");
        await inject(p, { entry: "btn", dialog: st });
        imgs.push({ b64: await shot(p, ".li-dlg"), label: st });
        await ctx.close();
      }
      await grid(path.join(OUT, `36c-dialog-states-${theme}.png`), 1120, imgs, "36c · Dialog states — empty · resolving · preview · direct audio link", "Real console, dialog injected, native 2× (1040 px per dialog), nothing downscaled. Sample data: no link was fetched.", 2);
    }
    /* error grid */
    {
      const imgs = [];
      for (const st of errors) {
        const { ctx, p } = await open(theme, "desktop", "/#/");
        await inject(p, { entry: "btn", dialog: st });
        imgs.push({ b64: await shot(p, ".li-dlg"), label: st.replace("err-", "") });
        await ctx.close();
      }
      await grid(path.join(OUT, `36c-dialog-errors-${theme}.png`), 1120, imgs, "36c · Dialog errors — every failure in one place", "Real console, dialog injected, native 2×. Sample data. Retry is only offered where trying again can work (bot check, network).", 2);
    }
  }
  /* phone: preview + sign-in error, full page */
  for (const theme of ["light", "dark"]) {
    const shots = [];
    for (const st of ["preview", "err-signin"]) {
      const { ctx, p } = await open(theme, "phone", "/#/");
      await inject(p, { entry: "btn", dialog: st });
      if (st === "preview") {
        measure[`dialog-phone-${theme}`] = await p.evaluate(GEO);
        measure[`contrast-phone-${theme}`] = await p.evaluate(CONTRAST);
      }
      shots.push(await p.screenshot());
      await ctx.close();
    }
    await pair(path.join(OUT, `36d-dialog-phone-${theme}.png`), 1600, shots[0], shots[1], "Preview ready", "Needs sign-in", "36d · Dialog on a phone — bottom sheet (390×844, 2×)", "Grabber, 48 px field, 46 px buttons, safe-area padding. Sample data.");
  }
}

/* ---------------------------------------------------------------- 36e — the job card */
async function groupJob() {
  for (const theme of ["light", "dark"]) {
    for (const vp of ["desktop", "phone"]) {
      const { ctx, p } = await open(theme, vp, "/#/");
      /* CURRENT: the shipped job header row (the transcript below it is not part of the change and stays out of the repo) */
      const cur = await clipShot(p, ["#p-transcribe .col .card.job .ch"], 0);
      await inject(p, { entry: "btn", job: "fetching" });
      const head = await clipShot(p, ["[data-li-job] .ch"], 0);
      const body = await clipShot(p, ["[data-li-job] .li-prog"], 0);
      measure[`job-${vp}-${theme}`] = await p.evaluate(GEO);
      if (vp === "desktop") {
        await stack(path.join(OUT, `36e-job-desktop-${theme}.png`), 0, [
          { b64: cur, label: "CURRENT — the job header row (finished job)" },
          { b64: head, label: "NEW — the same header row, fetching", tone: "new" },
          { b64: body, label: "NEW — the only new part: download progress in the card body", tone: "new" },
        ], "36e · Job card — fetching", "Real console, the shipped .card.job markup, 2560×1440, 2×, native stack. Sample data. The transcript under a finished card is left out of the crop.");
      } else {
        await stack(path.join(OUT, `36e-job-phone-${theme}.png`), 0, [
          { b64: cur, label: "CURRENT — header row on a phone" },
          { b64: head, label: "NEW — header row, fetching", tone: "new" },
          { b64: body, label: "NEW — download progress", tone: "new" },
        ], "36e · Job card on a phone (390×844, 2×)", "Cancel stays in the header; the progress line wraps under it. Sample data.");
      }
      await ctx.close();
    }
    /* the three states, desktop (all injected markup, no real job involved) */
    const imgs = [];
    for (const st of ["fetching", "queued", "cancelled"]) {
      const { ctx, p } = await open(theme, "desktop", "/#/");
      await inject(p, { job: st });
      imgs.push({ b64: await clipShot(p, ["[data-li-job]"], 0), label: st });
      await ctx.close();
    }
    await stack(path.join(OUT, `36e-job-states-desktop-${theme}.png`), 0, imgs, "36e · After Transcribe — fetching → queued → cancelled", "The queued and cancelled cards are the shipped ones (no change); they are here to show the handoff. Native 2×. Sample data.");
  }
}

/* ---------------------------------------------------------------- 36f — History */
async function groupHist() {
  for (const theme of ["light", "dark"]) {
    {
      const { ctx, p } = await open(theme, "desktop", "/#/history");
      const cur = await clipShot(p, ["#p-history thead", "#p-history tbody tr"], 0);
      await inject(p, { hist: true });
      const neu = await clipShot(p, ["#p-history thead", "#p-history tbody tr"], 0);
      await stack(path.join(OUT, `36f-history-desktop-${theme}.png`), 2360, [
        { b64: cur, label: "CURRENT — a finished row" },
        { b64: neu, label: "NEW — a row while its audio is being fetched", tone: "new" },
      ], "36f · History — the fetching state", "Real History table, real row markup, 2560×1440, 2×. Row crops stacked at native 2×. Sample data.");
      await ctx.close();
    }
    {
      const { ctx, p } = await open(theme, "phone", "/#/history");
      const cur = await shot(p, "#p-history .card");
      await inject(p, { hist: true });
      const neu = await shot(p, "#p-history .card");
      await pair(path.join(OUT, `36f-history-phone-${theme}.png`), 1600, cur, neu, "CURRENT", "NEW", "36f · History on a phone (390×844, 2×)", "The same badge wording on the phone list. Sample data.");
      await ctx.close();
    }
  }
}

/* ---------------------------------------------------------------- 36g — Settings */
async function groupSettings() {
  for (const theme of ["light", "dark"]) {
    {
      const { ctx, p } = await open(theme, "desktop", "/#/system?tab=storage");
      const sel = '#stpanel-storage dl.kv:has(dt:has-text("Quiet speech"))';
      const cur = await shot(p, sel);
      await inject(p, { settings: true });
      const neu = await shot(p, sel);
      await stack(path.join(OUT, `36g-settings-desktop-${theme}.png`), 1960, [
        { b64: cur, label: "CURRENT — Settings rows" },
        { b64: neu, label: "NEW — Link import, under Quiet speech", tone: "new" },
      ], "36g · System → Storage & access → Settings", "Real card, 2560×1440, 2×, native stack. The row saves with the card's Save button like every other setting.");
      await ctx.close();
    }
    {
      const { ctx, p } = await open(theme, "phone", "/#/");
      const on = (await inject(p, { entry: "btn" }), await shot(p, "#p-transcribe .newcard .dz"));
      await inject(p, { entry: "btn", off: true });
      const offHidden = await shot(p, "#p-transcribe .newcard .dz");
      await p.evaluate(() => document.querySelectorAll("#li-offhint, #li-entry").forEach((n) => n.remove()));
      await inject(p, { entry: "btn", off: true, hintOff: true });
      const offHint = await shot(p, "#p-transcribe .newcard .dz");
      await stack(path.join(OUT, `36g-off-phone-${theme}.png`), 800, [
        { b64: on, label: "Link import on — the entry is there" },
        { b64: offHidden, label: "Off — entry hidden (recommended)", tone: "new" },
        { b64: offHint, label: "Off — entry kept, disabled, with a hint (alternative)" },
      ], "36g · Link import off — what the card looks like", "390×844, 2×. The Settings row says “Off hides From a link”, so the hidden state is never a mystery.");
      await ctx.close();
    }
  }
}

(async () => {
  b = await chromium.launch();
  if (want("entry")) await groupEntry();
  if (want("options")) await groupOptions();
  if (want("dialog")) await groupDialog();
  if (want("job")) await groupJob();
  if (want("hist")) await groupHist();
  if (want("settings")) await groupSettings();
  fs.writeFileSync(path.join(OUT, "measure.json"), JSON.stringify(measure, null, 1));
  console.log("\n--- measure.json");
  console.log(JSON.stringify(measure, null, 1));
  await b.close();
})();
