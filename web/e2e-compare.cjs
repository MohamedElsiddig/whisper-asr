// Side-by-side: approved mockup (left) vs build screenshot (right).
// node e2e-compare.cjs   (PLAYWRIGHT=/path/to/playwright)
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");
const ROOT = path.resolve(__dirname, "../design/whisper-ui");
const MOCK = "file://" + path.join(ROOT, "mockups/console.html");
const OUT = path.join(ROOT, "review-out/build");
const C = "c=1,2,3,4,5,6,7,8,9,10";
const PAIRS = [
  ["transcribe-done", `${C}&state=done&page=transcribe`],
  ["transcribe-running", `${C}&state=running&page=transcribe`],
  ["transcribe-recording", `${C}&state=recording&page=transcribe`],
  ["transcribe-empty", `${C}&state=empty&page=transcribe`],
  ["transcribe-menu", `${C}&state=done&page=transcribe&menu=1`],
  ["history", `${C}&page=history`],
  ["system", `${C}&page=system`],
  ["system-picker", `${C}&page=system&picker=1`],
  ["api", `${C}&page=api`],
];
(async () => {
  const b = await chromium.launch();
  for (const [name, q] of PAIRS)
    for (const theme of ["light", "dark"])
      for (const vpn of ["desk", "phone"]) {
        const built = `${OUT}/${name}-${theme}-${vpn}.png`;
        if (!fs.existsSync(built)) continue;
        const vp = vpn === "desk" ? { width: 2560, height: 1440 } : { width: 390, height: 844 };
        const ctx = await b.newContext({ viewport: vp, deviceScaleFactor: 2 });
        const p = await ctx.newPage();
        await p.goto(`${MOCK}?${q}&theme=${theme}`);
        await p.waitForTimeout(500);
        const L = (await p.screenshot({ fullPage: vpn === "phone" && !name.includes("picker") })).toString("base64");
        const R = fs.readFileSync(built).toString("base64");
        const c = await ctx.newPage();
        await c.setViewportSize({ width: vpn === "desk" ? 2600 : 1000, height: 600 });
        await c.setContent(`<body style="margin:0;background:#0f172a;font:600 28px system-ui;color:#fff;display:flex;gap:40px;padding:28px;align-items:flex-start">
          <div style="flex:1;min-width:0"><div style="margin-bottom:14px">MOCKUP</div><img style="width:100%;border-radius:10px;display:block" src="data:image/png;base64,${L}"></div>
          <div style="flex:1;min-width:0"><div style="margin-bottom:14px;color:#93c5fd">BUILD</div><img style="width:100%;border-radius:10px;display:block" src="data:image/png;base64,${R}"></div></body>`);
        await c.waitForTimeout(200);
        const f = `${OUT}/compare-${name}-${theme}-${vpn}.png`;
        await c.screenshot({ path: f, fullPage: true });
        console.log(path.basename(f));
        await ctx.close();
      }
  await b.close();
})();
