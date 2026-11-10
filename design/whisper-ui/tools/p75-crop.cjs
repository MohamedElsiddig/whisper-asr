// crop a region of a review PNG for a close self-check: run.sh p75-crop.cjs <in> <out> x y w h
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs"); const path = require("path");
const [i, o, x, y, w, h] = process.argv.slice(2);
(async () => { const b = await chromium.launch(); const p = await b.newPage({ viewport: { width: +w, height: +h } });
  await p.setContent(`<body style="margin:0;overflow:hidden"><img style="display:block;margin:-${y}px 0 0 -${x}px" src="data:image/png;base64,${fs.readFileSync(path.resolve("/work", i)).toString("base64")}">`);
  await p.screenshot({ path: path.resolve("/work", o) }); await b.close(); })();
