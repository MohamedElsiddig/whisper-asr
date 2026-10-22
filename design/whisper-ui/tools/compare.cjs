// Side-by-side CURRENT | NEW captures of the mockup, rendered at 2x (HD).
// node compare.cjs <outName> <left> <right> [--phone] [--zoom N] [--ll LABEL] [--rl LABEL]
//   <left>/<right>: "ref" (reference.png) or a mockup query string, e.g. "c=1,2&theme=dark&state=done"
//   --zoom N: also write <outName>-zoom.png cropped to the [data-change="N"] elements of the right side.
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");

const ROOT = path.resolve(__dirname, "..");
const MOCK = "file://" + path.join(ROOT, "mockups/console.html");
const REF = path.join(ROOT, "reference/reference.png");
const OUT = path.join(ROOT, "review-out");

const args = process.argv.slice(2);
const flag = (k, d) => { const i = args.indexOf(k); return i < 0 ? d : args.splice(i, 2)[1]; };
const phone = args.includes("--phone") && args.splice(args.indexOf("--phone"), 1);
const zoom = flag("--zoom");
const clipArg = flag("--clip");
const zoomW = flag("--zoomw"); // cap the zoom crop width (CSS px, from the left edge of the crop) // "x,y,w,h" in CSS px, applied to both sides
const ll = flag("--ll", "CURRENT");
const rl = flag("--rl", "NEW");
const [name, left, right] = args;
const vp = phone ? { width: 390, height: 844 } : { width: 2560, height: 1440 };
fs.mkdirSync(OUT, { recursive: true });

async function shot(ctx, q, zoomSel) {
  if (q === "ref") return { full: fs.readFileSync(REF).toString("base64") };
  if (q.endsWith(".png")) return { full: fs.readFileSync(q).toString("base64"), file: true };
  const p = await ctx.newPage();
  await p.goto(`${MOCK}?${q}`, { waitUntil: "load" });
  await p.waitForTimeout(600);
  const full = (await p.screenshot({ fullPage: !!phone })).toString("base64");
  let crop;
  if (zoomSel) {
    const boxes = (await p.$$eval(zoomSel, (els) => els.map((e) => { const r = e.getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; })))
      .filter((b) => b[2] > b[0] && b[3] > b[1]);
    if (boxes.length) {
      const pad = Number(process.env.ZPAD || 24);
      const x = Math.max(0, Math.min(...boxes.map((b) => b[0])) - pad), y = Math.max(0, Math.min(...boxes.map((b) => b[1])) - pad);
      const w = Math.min(vp.width - x, Math.max(...boxes.map((b) => b[2])) + pad - x);
      const h = Math.max(...boxes.map((b) => b[3])) + pad - y;
      crop = { x, y, w: zoomW ? Math.min(w, Number(zoomW)) : w, h };
    }
  }
  await p.close();
  return { full, crop };
}

async function compose(ctx, file, l, r, w) {
  const c = await ctx.newPage();
  await c.setViewportSize({ width: w, height: 600 });
  await c.setContent(`<body style="margin:0;background:#0f172a;font:600 28px Inter,system-ui;color:#fff;display:flex;gap:40px;padding:28px;align-items:flex-start">
    <div style="flex:1;min-width:0"><div style="margin-bottom:14px">${ll}</div><img style="width:100%;border-radius:10px;display:block" src="data:image/png;base64,${l}"></div>
    <div style="flex:1;min-width:0"><div style="margin-bottom:14px;color:#93c5fd">${rl}</div><img style="width:100%;border-radius:10px;display:block" src="data:image/png;base64,${r}"></div></body>`);
  await c.waitForTimeout(200);
  await c.screenshot({ path: file, fullPage: true });
  await c.close();
  console.log(file);
}

// Crop a 2x screenshot (base64) to a CSS-pixel box, returned as base64 at 2x.
async function cropImg(ctx, b64, box) {
  const p = await ctx.newPage();
  await p.setViewportSize({ width: Math.ceil(box.w), height: Math.ceil(box.h) });
  await p.setContent(`<body style="margin:0;overflow:hidden"><img src="data:image/png;base64,${b64}" style="position:absolute;left:${-box.x}px;top:${-box.y}px;width:${vp.width}px"></body>`);
  await p.waitForTimeout(100);
  const out = (await p.screenshot()).toString("base64");
  await p.close();
  return out;
}

(async () => {
  const b = await chromium.launch(process.env.CHROME ? { executablePath: process.env.CHROME } : {});
  const ctx = await b.newContext({ viewport: vp, deviceScaleFactor: 2 });
  const sel = zoom ? `[data-change="${zoom}"]` : null;
  const L = await shot(ctx, left, null);
  const R = await shot(ctx, right, sel);
  await compose(ctx, `${OUT}/${name}.png`, L.full, R.full, phone ? 1000 : 2600);
  if (clipArg) { const [x, y, w, h] = clipArg.split(",").map(Number); R.crop = { x, y, w, h }; }
  if (R.crop && L.file) { const rz = await cropImg(ctx, R.full, R.crop); await compose(ctx, `${OUT}/${name}-zoom.png`, L.full, rz, 2600); R.crop = null; }
  if (R.crop) {
    // Same crop box on both sides so only the change differs (ref image is 1x, so scale it up via the same viewport).
    const lz = await cropImg(ctx, L.full, R.crop);
    const rz = await cropImg(ctx, R.full, R.crop);
    await compose(ctx, `${OUT}/${name}-zoom.png`, lz, rz, Math.min(2600, Math.max(1400, Math.round(R.crop.w * 2.2))));
  }
  await b.close();
})();
