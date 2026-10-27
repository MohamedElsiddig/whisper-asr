// crop a PNG region: run.sh p52-crop.cjs <in> <out> x y w h  (pixel coords of the source image)
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs"); const path = require("path");
const [inp, out, x, y, w, h] = process.argv.slice(2);
const R = path.resolve(__dirname, "..");
(async () => { const b = await chromium.launch(); const p = await b.newPage({ viewport: { width: +w, height: +h } });
  await p.setContent(`<body style="margin:0;overflow:hidden"><img style="position:absolute;left:${-x}px;top:${-y}px" src="data:image/png;base64,${fs.readFileSync(path.join(R, inp)).toString("base64")}">`);
  await p.screenshot({ path: path.join(R, out) }); await b.close(); })();
