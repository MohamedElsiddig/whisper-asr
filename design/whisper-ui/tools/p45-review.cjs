/**
 * #45 mic bubble + pill states — review captures.
 *
 *   design/whisper-ui/tools/run.sh p45-review.cjs
 *   ONLY=c45a,c45b design/whisper-ui/tools/run.sh p45-review.cjs
 *
 * Source sheet: mockups/p45-mic-bubble.html (sections at 1128 CSS px, captured at deviceScaleFactor 2
 * => 2256 px wide, nothing downscaled). Scenes: mockups/p45-mic-bubble-scenes.html rendered at the real
 * screen size 2560x1440 / 390x844 at 2x (5120x2880 / 780x1688), then composed at native pixel width
 * in a 1x pair page, so every source pixel survives.
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");

const ROOT = path.resolve(__dirname, "..");
const OUT = path.join(ROOT, "review-out/p45-mic-bubble");
const SHEET = "file://" + path.join(ROOT, "mockups/p45-mic-bubble.html");
const SCENES = "file://" + path.join(ROOT, "mockups/p45-mic-bubble-scenes.html");
fs.mkdirSync(OUT, { recursive: true });

const ONLY = process.env.ONLY || "";
const want = (k) => !ONLY || ONLY.split(",").includes(k);

const GROUPS = [
  ["c45a", "45a-shadow"],
  ["c45b", "45b-slot"],
  ["c45c", "45c-drain"],
  ["c45d", "45d-autostop"],
  ["c45e", "45e-pasted"],
  ["c45f", "45f-permission"],
  ["c45g", "45g-copied"],
  ["c45h", "45h-settings"],
  ["copy", "45-copy"],
  ["deviations", "45-deviations"],
];

const SCENE_LIST = [
  { id: "desktop-bubble", w: 2560, h: 1440 },
  { id: "desktop-hold", w: 2560, h: 1440 },
  { id: "desktop-done", w: 2560, h: 1440 },
  { id: "phone", w: 390, h: 844 },
];

let b;

async function shotPage(theme, w, h, url) {
  const ctx = await b.newContext({ viewport: { width: w, height: h }, deviceScaleFactor: 2 });
  const p = await ctx.newPage();
  p.on("pageerror", (e) => console.log("  !! pageerror", e.message));
  await p.goto(url, { waitUntil: "load" });
  await p.evaluate(() => (document.fonts && document.fonts.ready) || null);
  await p.waitForTimeout(700);
  return { ctx, p };
}

/** Two 2x images side by side at 1x CSS, so the pair keeps every source pixel. */
async function pair(leftFile, rightFile, w, h, outFile) {
  const ctx = await b.newContext({ viewport: { width: w * 2 + 4, height: h }, deviceScaleFactor: 1 });
  const p = await ctx.newPage();
  const b64 = (f) => "data:image/png;base64," + fs.readFileSync(f).toString("base64");
  await p.setContent(
    `<style>html,body{margin:0;background:#0d0f12}img{display:block;width:${w}px;height:${h}px}
     body{display:flex;gap:4px}</style>
     <img src="${b64(leftFile)}"><img src="${b64(rightFile)}">`);
  await p.waitForTimeout(250);
  await p.screenshot({ path: outFile });
  await ctx.close();
  return outFile;
}

(async () => {
  b = await chromium.launch();

  for (const theme of ["light", "dark"]) {
    // ---- the sheet, section by section (already holds CURRENT | NEW side by side)
    const { ctx, p } = await shotPage(theme, 1200, 1000, SHEET + "?theme=" + theme);
    for (const [id, name] of GROUPS) {
      if (!want(id)) continue;
      const el = p.locator("#" + id).first();
      if (!(await el.count())) { console.log("  !! missing #" + id); continue; }
      const f = path.join(OUT, `${name}-${theme}.png`);
      await el.screenshot({ path: f });
      const bb = await el.boundingBox();
      console.log(`  ${path.basename(f)}  css ${Math.round(bb.width)}x${Math.round(bb.height)}`);
    }
    if (want("sheet")) {
      const h = await p.evaluate(() => Math.ceil(document.getElementById("doc").getBoundingClientRect().height + 20));
      await p.setViewportSize({ width: 1200, height: h });
      await p.waitForTimeout(200);
      await p.screenshot({ path: path.join(OUT, `sheet-${theme}.png`) });
      console.log("  sheet-" + theme + ".png");
    }
    await ctx.close();

    // ---- scenes, CURRENT | NEW
    for (const s of SCENE_LIST) {
      if (!want("scene")) continue;
      const files = {};
      for (const side of ["current", "new"]) {
        const { ctx: c2, p: p2 } = await shotPage(theme, s.w, s.h, `${SCENES}?s=${s.id}&side=${side}&theme=${theme}`);
        const f = path.join(OUT, `tmp-${s.id}-${side}-${theme}.png`);
        await p2.screenshot({ path: f });
        files[side] = f;
        await c2.close();
      }
      const out = path.join(OUT, `scene-${s.id}-${theme}.png`);
      await pair(files.current, files.new, s.w * 2, s.h * 2, out);
      for (const f of Object.values(files)) fs.unlinkSync(f);
      console.log("  " + path.basename(out));
    }
  }

  await b.close();
})();
