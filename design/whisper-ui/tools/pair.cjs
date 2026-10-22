// node pair.cjs <out.png> <left.png> <right.png> [leftLabel] [rightLabel] [vertical]
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const [out, l, r, ll = "CURRENT", rl = "NEW", vert] = process.argv.slice(2);
const b64 = (f) => fs.readFileSync(f).toString("base64");
(async () => { const b = await chromium.launch(); const p = await b.newPage({ viewport: { width: 2600, height: 800 } });
  await p.setContent(`<body style="margin:0;background:#0f172a;font:600 28px system-ui;color:#fff;display:flex;${vert ? "flex-direction:column;" : ""}gap:36px;padding:28px;align-items:flex-start">
  <div style="flex:1;min-width:0"><div style="margin-bottom:12px">${ll}</div><img style="width:100%;border-radius:10px" src="data:image/png;base64,${b64(l)}"></div>
  <div style="flex:1;min-width:0"><div style="margin-bottom:12px;color:#93c5fd">${rl}</div><img style="width:100%;border-radius:10px" src="data:image/png;base64,${b64(r)}"></div></body>`);
  await p.screenshot({ path: out, fullPage: true }); await b.close(); console.log(out); })();
