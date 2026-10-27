/**
 * Change #53 — worker dashboard, statistics only. Before/after captures.
 *
 * CURRENT = the dashboard as deployed (commit ac5d085: the files that are live in the container,
 *           served from a frozen copy of `git show HEAD:worker/cuda/static/*`) with every /api/*
 *           call proxied to the real worker on :9000, so the 401s are real and the tiles are empty.
 *           Why not screenshot :9000 directly: the working tree was being edited by another agent
 *           while this sheet was made (16:05-16:20), so the live files were a half-migrated page.
 * NEW      = design/dashboard/mockups/53-stats-only.html (sample data, labelled).
 *
 * Everything is captured at deviceScaleFactor 2 and composed at the native pixel width — never
 * downscaled. Run it in Docker (no host Node):
 *
 *   docker run --rm --add-host=host.docker.internal:host-gateway \
 *     -v "$PWD/design/dashboard:/work" -w /work \
 *     -e PLAYWRIGHT=/tools/node_modules/playwright -e NODE_PATH=/tools/node_modules \
 *     whisper-asr-tools node capture-53.js
 *
 * ONLY=pairs,states,geo   THEME=light,dark   WORKER=host.docker.internal:9000
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");
const http = require("http");

const WORKER = process.env.WORKER || "host.docker.internal:9000";
const SITE = "/work/.tmp-current";
const OUT = "/work/review/53";
const TMP = "/work/review/53/.raw";
const MOCK = "file:///work/mockups/53-stats-only.html";
const ONLY = process.env.ONLY || "";
const want = (g) => !ONLY || ONLY.split(",").includes(g);
const THEMES = (process.env.THEME || "light,dark").split(",");
const PORT = 8123;
fs.mkdirSync(OUT, { recursive: true });
fs.mkdirSync(TMP, { recursive: true });

const MIME = { ".html": "text/html", ".css": "text/css", ".js": "text/javascript", ".woff2": "font/woff2" };

/** static server for the frozen CURRENT copy + a pass-through to the live worker for /api/* */
function serve() {
  return new Promise((resolve) => {
    const srv = http.createServer(async (req, res) => {
      const url = new URL(req.url, "http://x");
      if (url.pathname.startsWith("/api/") || url.pathname === "/health") {
        try {
          const chunks = [];
          for await (const c of req) chunks.push(c);
          const r = await fetch(`http://${WORKER}${req.url}`, {
            method: req.method,
            headers: { ...req.headers, host: WORKER },
            body: chunks.length ? Buffer.concat(chunks) : undefined,
          });
          const body = Buffer.from(await r.arrayBuffer());
          res.writeHead(r.status, { "content-type": r.headers.get("content-type") || "application/json" });
          res.end(body);
        } catch (e) {
          res.writeHead(502, { "content-type": "application/json" });
          res.end('{"error":"proxy"}');
        }
        return;
      }
      // the app is served at / with its assets under /static; the frozen copy keeps them flat
      const rel = url.pathname.replace(/^\/static\//, "/");
      const file = path.join(SITE, rel === "/" ? "index.html" : rel);
      if (!fs.existsSync(file) || fs.statSync(file).isDirectory()) {
        if (process.env.DEBUG) console.log("404", url.pathname, file);
        res.writeHead(404).end("not found");
        return;
      }
      res.writeHead(200, { "content-type": MIME[path.extname(file)] || "application/octet-stream" });
      res.end(fs.readFileSync(file));
    });
    srv.listen(PORT, "127.0.0.1", () => resolve(srv));
  });
}

async function shoot(b, { url, theme, w, h, out, fullPage, init }) {
  const ctx = await b.newContext({ viewport: { width: w, height: h }, deviceScaleFactor: 2, colorScheme: theme });
  if (init) await ctx.addInitScript(init, theme);
  const p = await ctx.newPage();
  const errors = [];
  p.on("pageerror", (e) => errors.push(e.message));
  await p.goto(url, { waitUntil: "load", timeout: 30000 });
  await p.waitForTimeout(2200);
  const geo = await p.evaluate(() => ({
    docW: document.documentElement.scrollWidth,
    docH: document.documentElement.scrollHeight,
    vw: innerWidth,
    vh: innerHeight,
    overflowX: [...document.querySelectorAll("body *")]
      .filter((e) => e.getBoundingClientRect().right > innerWidth + 1)
      .map((e) => (e.className || e.tagName).toString().slice(0, 40))
      .slice(0, 4),
  }));
  await p.screenshot({ path: out, fullPage: !!fullPage });
  await ctx.close();
  return { geo, errors };
}

/** compose images side by side (or in a grid) at their native pixel size, with labels */
async function sheet(b, { out, images, width, title, sub, cols, cell }) {
  const b64 = (f) => `data:image/png;base64,${fs.readFileSync(f).toString("base64")}`;
  const S = 1; // composition happens at native pixel size; the sheet is as wide as the images
  const pad = 40;
  const gap = 40;
  const colW = cell ? cell.w : Math.max(...images.map((i) => i.w));
  const rowsHtml = [];
  if (cols === 1) {
    rowsHtml.push(
      `<div class="row">${images
        .map(
          (im) =>
            `<figure><figcaption>${im.label}</figcaption><img src="${b64(im.file)}" style="width:${im.w}px;height:${im.h}px"></figure>`,
        )
        .join("")}</div>`,
    );
  } else {
    // grid of labelled cells, 2 per row
    const per = 2;
    for (let i = 0; i < images.length; i += per) {
      rowsHtml.push(
        `<div class="row">${images
          .slice(i, i + per)
          .map(
            (im) =>
              `<figure><figcaption>${im.label}</figcaption><img src="${b64(im.file)}" style="width:${im.w}px;height:${im.h}px"></figure>`,
          )
          .join("")}</div>`,
      );
    }
  }
  const totalW = cols === 1 ? images.reduce((a, i) => a + i.w, 0) + gap * (images.length - 1) + pad * 2 : colW * 2 + gap + pad * 2;
  const p = await b.newPage({ viewport: { width: totalW, height: 600 }, deviceScaleFactor: 1 });
  await p.setContent(`<body style="margin:0;background:#0b0e14;font-family:Inter,system-ui,sans-serif;color:#e8edf6">
    <div style="padding:${pad}px ${pad}px 8px">
      <div style="font-size:56px;font-weight:700;letter-spacing:-1px">${title}</div>
      <div style="font-size:30px;color:#94a2b8;margin-top:12px">${sub}</div>
    </div>
    <div style="display:flex;flex-direction:column;gap:${gap}px;padding:24px ${pad}px ${pad}px">${rowsHtml.join("")}</div>
    <style>
      .row{display:flex;gap:${gap}px;align-items:flex-start}
      figure{margin:0}
      figcaption{font-size:30px;font-weight:600;padding:0 0 14px 4px;color:#93c5fd;letter-spacing:.2px}
      img{display:block;border-radius:12px;border:1px solid #232a38}
    </style></body>`);
  await p.waitForTimeout(400);
  await p.screenshot({ path: out, fullPage: true });
  const size = await p.evaluate(() => [document.documentElement.scrollWidth, document.documentElement.scrollHeight]);
  await p.close();
  return size;
}

(async () => {
  const b = await chromium.launch();
  const srv = want("pairs") ? await serve() : null;
  const geo = {};
  const cur = `http://127.0.0.1:${PORT}/`;
  const initTheme = (t) => {
    try {
      localStorage.setItem("asr-theme", t);
    } catch (e) {}
  };

  if (want("pairs")) {
    for (const theme of THEMES) {
      // ---- desktop 2560x1440 ----
      const c = await shoot(b, { url: cur, theme, w: 2560, h: 1440, out: `${TMP}/cur-desktop-${theme}.png`, init: initTheme });
      const n = await shoot(b, { url: `${MOCK}?theme=${theme}&state=idle`, theme, w: 2560, h: 1440, out: `${TMP}/new-desktop-${theme}.png` });
      geo[`desktop-${theme}`] = { current: c, new: n };
      // ---- phone 390x844 (full page) ----
      const cp = await shoot(b, { url: cur, theme, w: 390, h: 844, out: `${TMP}/cur-phone-${theme}.png`, fullPage: true, init: initTheme });
      const np = await shoot(b, { url: `${MOCK}?theme=${theme}&state=idle`, theme, w: 390, h: 844, out: `${TMP}/new-phone-${theme}.png`, fullPage: true });
      geo[`phone-${theme}`] = { current: cp, new: np };

      const t = theme === "dark" ? "dark" : "light";
      await sheet(b, {
        out: `${OUT}/45-desktop-${t}.png`,
        cols: 1,
        title: `Change 45 — worker dashboard: statistics only · ${t}`,
        sub: `2560 × 1440 at 2× (composed at native 5120 px per side, not downscaled). LEFT = CURRENT: the dashboard as deployed (commit ac5d085) talking to the live worker — WORKER_TOKEN is on and the page sends none, so every /api/* call is 401 and the tiles are empty. RIGHT = NEW mockup, sample data.`,
        images: [
          { label: "CURRENT — live dashboard (401, no token sent)", file: `${TMP}/cur-desktop-${theme}.png`, w: 5120, h: Math.round(5120 * (c.geo.vh / c.geo.vw)) },
          { label: "NEW — statistics only", file: `${TMP}/new-desktop-${theme}.png`, w: 5120, h: Math.round(5120 * (n.geo.vh / n.geo.vw)) },
        ],
      });
      await sheet(b, {
        out: `${OUT}/45-phone-${t}.png`,
        cols: 1,
        title: `Change 45 — worker dashboard: statistics only · phone 390 × 844 · ${t}`,
        sub: `390 × 844 at 2×, full page, composed at native 780 px per side. LEFT = CURRENT, RIGHT = NEW mockup.`,
        images: [
          { label: "CURRENT — live dashboard", file: `${TMP}/cur-phone-${theme}.png`, w: 780, h: Math.round(780 * (cp.geo.docH / cp.geo.docW)) },
          { label: "NEW — statistics only", file: `${TMP}/new-phone-${theme}.png`, w: 780, h: Math.round(780 * (np.geo.docH / np.geo.docW)) },
        ],
      });
      // single NEW at 2x, for zooming into detail
      fs.copyFileSync(`${TMP}/new-desktop-${theme}.png`, `${OUT}/45-new-desktop-${t}.png`);
    }
  }

  if (want("states")) {
    const cells = [
      ["gate", "1. Token gate — first visit, no token stored"],
      ["rejected", "2. Token rejected — the saved token is wrong"],
      ["unreachable", "3. Worker unreachable — frozen values, retrying"],
      ["empty", "4. No jobs yet — nothing finished"],
      ["live", "5. Mid-job — live rate at 2 Hz"],
      ["paused", "6. Tab hidden — polling pauses, the badge says so"],
      ["idle&popover=1", "7. Working — the quiet change / forget menu"],
    ];
    for (const theme of THEMES) {
      const imgs = [];
      for (const [state, label] of cells) {
        const out = `${TMP}/state-${state.split("&")[0]}-${theme}.png`;
        const r = await shoot(b, { url: `${MOCK}?theme=${theme}&state=${state}`, theme, w: 1280, h: 800, out });
        geo[`state-${state}-${theme}`] = r;
        imgs.push({ label, file: out, w: 2560, h: 1600 });
      }
      await sheet(b, {
        out: `${OUT}/45-states-${theme}.png`,
        cols: 2,
        cell: { w: 2560 },
        title: `Change 45 — every state the dashboard must survive · ${theme}`,
        sub: "1280 × 800 at 2× per cell, composed at native size. Sample data throughout.",
        images: imgs,
      });
    }
  }

  if (srv) srv.close();
  await b.close();
  fs.writeFileSync(`${OUT}/geometry.json`, JSON.stringify(geo, null, 2));
  for (const [k, v] of Object.entries(geo)) {
    const line = (x) => `${x.geo.vw}x${x.geo.vh} doc ${x.geo.docW}x${x.geo.docH} overflowX ${JSON.stringify(x.geo.overflowX)} errors ${JSON.stringify(x.errors)}`;
    console.log(k.padEnd(22), "current:", line(v.current ?? v), "\n", "".padEnd(22), "new:", v.new ? line(v.new) : "-");
  }
  console.log("sheets:", fs.readdirSync(OUT).filter((f) => f.endsWith(".png")).join(", "));
})();
