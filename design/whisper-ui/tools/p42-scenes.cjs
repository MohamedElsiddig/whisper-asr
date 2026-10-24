/**
 * #42 desktop context — CURRENT (shortcut + toast) vs NEW (the pill), 1280x800 and 2560x1440.
 *
 *   design/whisper-ui/tools/run.sh p42-scenes.cjs
 *   ONLY=1280 design/whisper-ui/tools/run.sh p42-scenes.cjs
 *
 * One scene per page (mockups/p42-dictate-scenes.html?s=<id>&theme=<t>), rendered at the real
 * screen size with deviceScaleFactor 2, so 1280x800 -> 2560x1600 px and 2560x1440 -> 5120x2880 px.
 * Pairs are composed at the native pixel width of both sides (5164 / 10384); nothing is downscaled.
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");

const ROOT = path.resolve(__dirname, "..");
const OUT = path.join(ROOT, "review-out/p42-dictate");
const SRC = "file://" + path.join(ROOT, "mockups/p42-dictate-scenes.html");
fs.mkdirSync(OUT, { recursive: true });

const ONLY = process.env.ONLY || "";
const SIZES = [
  { key: "1280", w: 1280, h: 800, cur: "1280-current", nw: "1280-new", pw: 1280, ph: 800 },
  { key: "2560", w: 2560, h: 1440, cur: "2560-current", nw: "2560-new", pw: 2560, ph: 1440 },
];
const want = (k) => !ONLY || ONLY.split(",").includes(k);

let b;
const b64 = (f) => fs.readFileSync(f).toString("base64");

async function shot(theme, size, id) {
  const ctx = await b.newContext({ viewport: { width: size.w, height: size.h }, deviceScaleFactor: 2 });
  const p = await ctx.newPage();
  p.on("pageerror", (e) => console.log("  !! pageerror", e.message));
  await p.goto(`${SRC}?s=${id}&theme=${theme}`, { waitUntil: "load" });
  await p.evaluate(() => (document.fonts && document.fonts.ready) || null);
  await p.waitForTimeout(900);
  const f = path.join(OUT, `scene-${id}-${theme}.png`);
  await p.screenshot({ path: f });
  await ctx.close();
  return f;
}

/** A 2x crop of the bottom-centre band, where the pill appears. */
async function crop(theme, size, id) {
  const ctx = await b.newContext({ viewport: { width: size.w, height: size.h }, deviceScaleFactor: 2 });
  const p = await ctx.newPage();
  await p.goto(`${SRC}?s=${id}&theme=${theme}`, { waitUntil: "load" });
  await p.evaluate(() => (document.fonts && document.fonts.ready) || null);
  await p.waitForTimeout(700);
  const w = 700, h = 170;
  const clip = { x: Math.round(size.w / 2 - w / 2), y: size.h - 40 - 72 - 56 - 42, width: w, height: h };
  const f = path.join(OUT, `crop-${id}-${theme}.png`);
  await p.screenshot({ path: f, clip });
  await ctx.close();
  return f;
}

/** Compose left|right at native pixel width; sheet height fits the content exactly. */
async function pair(file, left, right, ll, rl, width) {
  const c = await b.newPage();
  const pad = 26, gap = 26, cell = Math.floor((width - pad * 2 - gap) / 2);
  await c.setViewportSize({ width, height: 900 });
  await c.setContent(`<body style="margin:0;background:#0b1220;font-family:Inter,system-ui;color:#e6edf8;padding:${pad}px">
    <div style="display:flex;gap:${gap}px;align-items:flex-start">
      <div style="width:${cell}px"><div style="font:600 22px Inter,system-ui;margin-bottom:9px">${ll}</div>
        <img style="width:100%;display:block;border-radius:9px" src="data:image/png;base64,${b64(left)}"></div>
      <div style="width:${cell}px"><div style="font:600 22px Inter,system-ui;margin-bottom:9px;color:#93c5fd">${rl}</div>
        <img style="width:100%;display:block;border-radius:9px" src="data:image/png;base64,${b64(right)}"></div>
    </div>
    <div style="font:400 14px Inter,system-ui;color:#8fa7c9;margin-top:14px">Same desktop, same file, same moment (12:04, 00:12 into a take). Sample data: the notes, names and Arabic sentence are invented.</div>
  </body>`);
  await c.waitForTimeout(300);
  const h = await c.evaluate(() => {
    const kids = [...document.body.children].map((e) => e.getBoundingClientRect().bottom);
    return Math.ceil(Math.max(...kids) + 26);
  });
  await c.setViewportSize({ width, height: h });
  await c.waitForTimeout(150);
  await c.screenshot({ path: file });
  await c.close();
  console.log("  " + path.basename(file) + `  ${width}x${h}`);
}

(async () => {
  b = await chromium.launch();
  for (const theme of ["light", "dark"]) {
    for (const s of SIZES) {
      if (!want(s.key)) continue;
      const l = await shot(theme, s, s.cur);
      const r = await shot(theme, s, s.nw);
      await pair(
        path.join(OUT, `42-desktop-${s.key}-${theme}.png`),
        l,
        r,
        "CURRENT — a shortcut and a toast (no window at all)",
        "NEW — #42 the floating pill",
        s.pw === 1280 ? 5164 : 10384,
      );
      if (s.key === "1280") {
        const cl = await crop(theme, s, s.cur);
        const cr = await crop(theme, s, s.nw);
        await pair(path.join(OUT, `42-pill-zoom-${theme}.png`), cl, cr, "CURRENT — the bottom of the screen", "NEW — the pill, 2×", 2724);
      }
    }
  }
  await b.close();
})();
