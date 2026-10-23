/**
 * #31 (Linux/CUDA parity) review captures: CURRENT = the real console, NEW = the same page after
 * design/whisper-ui/changes/31-linux-models.js is injected. 2x (HD), 2560x1440 and 390x844, light + dark.
 *
 *   APP_PORT=8010 design/whisper-ui/tools/run.sh lm-review.cjs            # everything
 *   APP_PORT=8010 ONLY=31a design/whisper-ui/tools/run.sh lm-review.cjs   # one change
 *
 * Nothing is written to the app: the injection lives only in the page.
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");

const APP = process.env.APP_URL || `http://host.docker.internal:${process.env.APP_PORT || 8010}`;
const ROOT = path.resolve(__dirname, "..");
const OUT = path.join(ROOT, "review-out/linux-models");
const INJECT = fs.readFileSync(path.join(ROOT, "changes/31-linux-models.js"), "utf8");
fs.mkdirSync(OUT, { recursive: true });

const VP = { desktop: { width: 2560, height: 1440 }, phone: { width: 390, height: 844 } };
const ONLY = process.env.ONLY || "";
const wait = (p, ms) => p.waitForTimeout(ms);

const CHANGES = [
  { id: "31a", page: "/#/system", opts: { a: 1 }, sel: ".models", state: "installed", context: true,
    title: "System → Models (worker-managed models)" },
  { id: "31a", page: "/#/system", opts: { a: 1, state: "downloading" }, sel: ".models", state: "downloading",
    title: "System → Models: downloading (SAMPLE)" },
  { id: "31a", page: "/#/system", opts: { a: 1, state: "vram" }, sel: ".models", state: "vram",
    title: "System → Models: not enough VRAM (SAMPLE)" },
  { id: "31a", page: "/#/system", opts: { a: 1, state: "failed" }, sel: ".models", state: "failed",
    title: "System → Models: download failed (SAMPLE)" },
  { id: "31b", page: "/#/", opts: { b: 1, state: "installed" }, sel: ".orow:has(#opt-lmodel)", state: "installed",
    title: "Recorder → Live model hint", live: true },
  { id: "31b", page: "/#/", opts: { b: 1, state: "installed" }, sel: ".orow:has(#opt-lmodel)", state: "measured", live: true,
    measured: { turbo: 4, large: 7 }, note: "SAMPLE delays" },
  { id: "31c", page: "/#/", opts: { c: 1, state: "installed" }, sel: ".newcard .ch", state: "installed", title: "Transcribe header → Model", context: true },
  { id: "31d", page: "/#/", opts: { d: 1, state: "missing" }, sel: ".mbanner", state: "missing", title: "Missing-model banner (Transcribe), SAMPLE", context: true },
  { id: "31d", page: "/#/", opts: { d: 1, state: "downloading" }, sel: ".mbanner", state: "downloading", title: "Banner downloading (SAMPLE)" },
  { id: "31d", page: "/#/", opts: { d: 1, state: "failed" }, sel: ".mbanner", state: "failed", title: "Banner failed (SAMPLE)" },
];

async function page(theme, vp) {
  const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, colorScheme: theme });
  await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch {} }, theme);
  const p = await ctx.newPage();
  return { ctx, p };
}

async function liveOn(p) {
  const sw = p.getByRole("switch").first();
  if (!(await sw.count())) return;
  if ((await sw.getAttribute("aria-checked")) !== "true") { await sw.click(); await wait(p, 350); }
}

async function clipOf(p, sel, vp) {
  const loc = p.locator(sel).first();
  if (!(await loc.count())) return undefined;
  const r = await loc.boundingBox();
  if (!r) return undefined;
  // boundingBox is viewport-relative; the full-page crop is page-absolute
  const sc = await p.evaluate(() => ({ x: window.scrollX, y: window.scrollY }));
  const pad = 14;
  const x = Math.max(0, r.x + sc.x - pad), y = Math.max(0, r.y + sc.y - pad);
  const width = Math.min(VP[vp].width - x, r.width + pad * 2);
  const height = r.height + pad * 2;
  return { x, y, width, height };
}

/** Crop a 2x full-page screenshot (base64) to a CSS-px box; same scale, same origin. */
async function cropImg(b64, box, pageWidth) {
  const c = await b.newPage();
  await c.setViewportSize({ width: Math.ceil(box.width), height: Math.ceil(box.height) });
  await c.setContent(`<body style="margin:0;overflow:hidden"><img src="data:image/png;base64,${b64}" style="position:absolute;left:${-box.x}px;top:${-box.y}px;width:${pageWidth}px"></body>`);
  await wait(c, 120);
  const out = (await c.screenshot()).toString("base64");
  await c.close();
  return out;
}

async function compose(file, left, right, ll, rl, width) {
  const c = await b.newPage();
  await c.setViewportSize({ width, height: 600 });
  await c.setContent(`<body style="margin:0;background:#0f172a;font:600 22px Inter,system-ui;color:#fff;display:flex;gap:32px;padding:22px;align-items:flex-start">
    <div style="flex:1;min-width:0"><div style="margin-bottom:10px">${ll}</div><img style="width:100%;border-radius:8px;display:block" src="data:image/png;base64,${left}"></div>
    <div style="flex:1;min-width:0"><div style="margin-bottom:10px;color:#93c5fd">${rl}</div><img style="width:100%;border-radius:8px;display:block" src="data:image/png;base64,${right}"></div></body>`);
  await wait(c, 150);
  await c.screenshot({ path: file, fullPage: true });
  await c.close();
  console.log(file);
}

let b;
(async () => {
  b = await chromium.launch();
  for (const ch of CHANGES) {
    if (ONLY && !ch.id.startsWith(ONLY)) continue;
    for (const theme of ["light", "dark"]) {
      for (const vp of ["desktop", "phone"]) {
        const { ctx, p } = await page(theme, vp);
        for (let i = 0; i < 3; i++) {
          try { await p.goto(APP + ch.page, { waitUntil: "load", timeout: 30000 }); break; }
          catch (e) { if (i === 2) throw e; await wait(p, 1500); }
        }
        await p.waitForSelector(ch.sel.split(",")[0], { timeout: 20000 }).catch(() => {});
        await wait(p, 2200);
        if (ch.live) await liveOn(p);
        const clip = await clipOf(p, ch.sel, vp);
        const beforeFull = (await p.screenshot({ fullPage: true })).toString("base64");
        await p.evaluate((o) => { window.__LM = o; window.__LM_APPLIED = false; }, { ...ch.opts, measured: ch.measured || null });
        await p.addScriptTag({ content: INJECT });
        // the injection reads /api/health first, which can take a moment on the real app
        await p.waitForFunction(() => window.__LM_APPLIED === true, null, { timeout: 15000 }).catch(() => console.log("!! injection did not finish", ch.id, ch.state));
        await wait(p, 250);
        const afterFull = (await p.screenshot({ fullPage: true })).toString("base64");
        const clip2 = await clipOf(p, ch.sel, vp);
        console.log("  ", ch.id, ch.state, vp, theme, "clip", JSON.stringify(clip), JSON.stringify(clip2));
        // same crop box on both sides: the union, so only the change differs
        let box = clip || clip2;
        if (clip && clip2) {
          const x = Math.min(clip.x, clip2.x), y = Math.min(clip.y, clip2.y);
          box = { x, y, width: Math.max(clip.x + clip.width, clip2.x + clip2.width) - x, height: Math.max(clip.y + clip.height, clip2.y + clip2.height) - y };
        }
        const wantFull = ch.context && vp === "desktop" && theme === "light";
        let before, after;
        if (box) {
          before = await cropImg(beforeFull, box, VP[vp].width);
          after = await cropImg(afterFull, box, VP[vp].width);
        } else { before = beforeFull; after = afterFull; }
        const tag = `${ch.id}-${ch.state}-${vp}-${theme}`;
        await compose(path.join(OUT, `${tag}.png`), before, after,
          `CURRENT · real app`, `NEW · #${ch.id}${ch.note ? ` · ${ch.note}` : ""}`, vp === "phone" ? 900 : 2400);
        // full-page context for the main state, desktop light only
        if (wantFull) {
          await compose(path.join(OUT, `${ch.id}-context-desktop-light.png`), beforeFull, afterFull,
            "CURRENT · real app", `NEW · #${ch.id}`, 2600);
        }
        await ctx.close();
      }
    }
  }
  await b.close();
  console.log("done");
})();
