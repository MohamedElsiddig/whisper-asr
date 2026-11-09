// node p71-zoom.cjs <in.png> <out.png> <y0> <y1> <title> : stack the left and right halves' top band, larger
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const [inp, out, y0, y1, title] = process.argv.slice(2);
(async () => {
  const b = await chromium.launch(); const p = await b.newPage({ viewport: { width: 2900, height: 400 } });
  const src = "data:image/png;base64," + fs.readFileSync(inp).toString("base64");
  const h = +y1 - +y0;
  const band = (x, label, c) => `<div style="margin:0 0 14px"><div style="font:600 34px system-ui;color:${c};margin:0 0 8px">${label}</div><div style="width:2880px;height:${h}px;overflow:hidden;position:relative;border-radius:8px"><img src="${src}" style="position:absolute;left:-${x}px;top:-${y0}px"></div></div>`;
  await p.setContent(`<body style="margin:0;padding:16px;background:#0f172a"><div style="font:700 38px system-ui;color:#fff;margin:0 0 14px">${title}</div>${band(15, "CURRENT · d without the change", "#fff")}${band(2930, "NEW · d + change 3", "#93c5fd")}</body>`);
  await p.waitForTimeout(300); await p.screenshot({ path: out, fullPage: true }); await b.close(); console.log(out);
})();
