// crop helper: node p56-crop.cjs <in.png> <out.png> x y w h  (review-out/p56-home-assistant relative)
const { chromium, fs, path, ROOT } = require("./p52-lib.cjs");
const D = path.join(ROOT, "review-out/p56-home-assistant");
const [i, o, x, y, w, h] = process.argv.slice(2);
(async () => { const b = await chromium.launch(); const p = await b.newPage({ viewport: { width: +w, height: +h } });
  await p.setContent(`<body style="margin:0;overflow:hidden"><img style="position:absolute;left:-${x}px;top:-${y}px" src="data:image/png;base64,${fs.readFileSync(path.join(D, i)).toString("base64")}">`);
  await p.screenshot({ path: path.join(D, o) }); await b.close(); })();
