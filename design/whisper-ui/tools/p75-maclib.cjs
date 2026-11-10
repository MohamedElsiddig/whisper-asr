/**
 * Shared drawing for the #75 / #76 Mac reviews (Whisper Dictate pill, answer card, Settings and menu slices).
 * CURRENT always comes from the installed app's own offscreen renders (--render-ui / --render-p58, and the approved #74
 * Settings base drawn by p74-mac.cjs). NEW = the same capsule / window with only the named part redrawn in HTML
 * (Inter stands in for SF Pro; colours are sampled from the renders; pill metrics from Pill.swift: 300 × 56 pt,
 * title 14 pt semibold, line 2 11.5 pt, buttons 13 pt medium × 30 pt, drain bar 260 × 2 pt).
 */
const fs = require("fs");
const path = require("path");

async function loadFonts(APP) {
  const F = {};
  for (const w of [400, 500, 600]) {
    const r = await fetch(`${APP}/node_modules/@fontsource/inter/files/inter-latin-${w}-normal.woff2`);
    if (!r.ok) throw new Error(`font ${w}: ${r.status}`);
    F[w] = `data:font/woff2;base64,${Buffer.from(await r.arrayBuffer()).toString("base64")}`;
  }
  return F;
}

// pill cells on the app's sheets (image px centres; 55b 2200×1370 and 58b 2200×1094 share one grid)
const COLX = [375, 1071, 1768], ROWY = [233, 426, 617, 810, 1001, 1193];
const cell = (sheet, c, r) => ({ sheet, cx: COLX[c], cy: ROWY[r] });

/** Find each pill on its sheet: its 340 × 75 pt crop (as a data URL) and the colours inside it. */
async function pillBoxes(p, sheets, cells) {
  await p.setContent(Object.entries(sheets).map(([k, b]) => `<img data-k="${k}" src="data:image/png;base64,${b}">`).join(""));
  return p.evaluate(async (cells) => {
    const ctxOf = {};
    for (const img of document.images) {
      await img.decode();
      const c = document.createElement("canvas"); c.width = img.naturalWidth; c.height = img.naturalHeight;
      const g = c.getContext("2d"); g.drawImage(img, 0, 0); ctxOf[img.dataset.k] = g;
    }
    const hex = (a) => "#" + a.map((v) => v.toString(16).padStart(2, "0")).join("");
    return cells.map(({ sheet, cx, cy }) => {
      const g = ctxOf[sheet];
      const px = (x, y) => { const d = g.getImageData(x, y, 1, 1).data; return [d[0], d[1], d[2]]; };
      const diff = (a, b2) => Math.abs(a[0] - b2[0]) + Math.abs(a[1] - b2[1]) + Math.abs(a[2] - b2[2]);
      const bg = px(cx, cy - 46);
      let x0 = cx - 340; while (x0 < cx && diff(px(x0, cy - 46), bg) > 10) x0++;
      let x1 = cx + 340; while (x1 > cx && diff(px(x1, cy - 46), bg) > 10) x1--;
      const mid = (x0 + x1) / 2;
      let y0 = cy - 80; while (y0 < cy && diff(px(Math.round(mid), y0), bg) > 10) y0++;
      const W = 600, H = 112;
      const X0 = Math.round(mid - W / 2), Y0 = y0 - 2;
      const cc = document.createElement("canvas"); cc.width = 680; cc.height = 150;
      cc.getContext("2d").drawImage(g.canvas, X0 - 40, Y0 - 22, 680, 150, 0, 0, 680, 150);
      return { bg: hex(bg), drain: hex(px(X0 + 60, Y0 + H - 7)), url: cc.toDataURL("image/png") };
    });
  }, cells);
}

/** Theme colours. `bg`/`drain` come from the render (pillBoxes); the rest are the app's Theme values. */
function colours(theme, sampled) {
  const dark = theme === "dark";
  return {
    dark,
    BG: sampled.bg, DRAIN: sampled.drain,
    T: dark ? "rgba(255,255,255,.86)" : "rgba(0,0,0,.85)",
    T2: dark ? "rgba(235,235,245,.6)" : "rgba(60,60,67,.62)",
    T3: dark ? "rgba(235,235,245,.38)" : "rgba(60,60,67,.42)",
    ASK: dark ? "#40D2C2" : "#0E7C74",          // new: Theme.assistantInk (teal; distinct from translate blue and edit purple)
    EDIT: dark ? "#C084FC" : "#7E22CE",         // Theme.cleanupInk (edit / clean-up)
    BLUE: dark ? "#64A8FF" : "#0A6CFF",         // translate bars
    ACC: dark ? "#0A84FF" : "#007AFF",          // macOS accent (default button)
    RED: dark ? "#ff6961" : "#d70015",
    AMB: dark ? "#FFB340" : "#B25000",
    BTN: dark ? "#3a3a3d" : "#ffffff",
    rim: dark ? "rgba(255,255,255,.14)" : "rgba(0,0,0,.08)",
    sep: dark ? "rgba(255,255,255,.10)" : "rgba(0,0,0,.08)",
    page: dark ? "#05080d" : "#0f172a",
  };
}

function css(F, C) {
  return `@font-face{font-family:I;src:url(${F[400]})}@font-face{font-family:I;font-weight:500;src:url(${F[500]})}@font-face{font-family:I;font-weight:600;src:url(${F[600]})}
  *{box-sizing:border-box} body{margin:0;font-family:I,"Geeza Pro","Noto Sans Arabic",system-ui;-webkit-font-smoothing:antialiased}
  .stage,.card,.panel,.pc,.crop,.mw{font-family:I,"Noto Sans Arabic","Geeza Pro",system-ui;font-weight:400;font-size:13px;letter-spacing:0}
  .crop{position:relative;overflow:hidden;width:340px;height:75px;border-radius:6px}
  .crop img{position:absolute;display:block}
  .stage{position:relative;padding:11px 20px 10px;display:inline-block}
  .pc{position:relative;width:300px;height:56px;border-radius:28px;display:flex;align-items:center;gap:12px;padding:0 14px 0 12px;overflow:hidden;background:${C.BG};box-shadow:inset 0 0 0 1px ${C.rim},0 6px 18px rgba(0,0,0,${C.dark ? ".45" : ".12"})}
  .pc.ng{padding-left:18px}
  .g{width:30px;height:26px;display:flex;align-items:center;justify-content:center;flex:none}
  .tx{flex:1;min-width:0;display:flex;flex-direction:column;gap:1px}
  .t{font-size:14px;font-weight:600;color:${C.T};white-space:nowrap;overflow:hidden;text-overflow:ellipsis;font-variant-numeric:tabular-nums}
  .t.err{color:${C.RED}}
  .s{font-size:11.5px;color:${C.T2};white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
  .bt{flex:none;height:30px;padding:0 14px;border-radius:15px;font-size:13px;font-weight:500;color:${C.T};display:inline-flex;align-items:center;gap:5px;background:${C.BTN};border:1px solid ${C.rim};box-shadow:0 1px 1px rgba(0,0,0,.06);white-space:nowrap}
  .bt.pri{background:${C.ACC};color:#fff;border-color:transparent}
  .bt.dis{color:${C.T3};box-shadow:none}
  .bt kbd{font:500 11px I;opacity:.7}
  .bts{display:flex;gap:6px;flex:none} .bts.two .bt{padding:0 10px}
  .x{width:22px;height:22px;display:flex;align-items:center;justify-content:center;flex:none;color:${C.T2};font-size:12px;font-weight:700}
  .stop{width:36px;height:36px;border-radius:18px;display:flex;align-items:center;justify-content:center;flex:none;margin-right:-4px;background:#e5484d}
  .stop i{width:12px;height:12px;border-radius:2.5px;background:#fff}
  .bar{position:absolute;left:20px;bottom:3px;height:2px;border-radius:1px}
  /* the answer card (75-4) */
  .card{position:relative;width:360px;border-radius:22px;background:${C.BG};box-shadow:inset 0 0 0 1px ${C.rim},0 10px 28px rgba(0,0,0,${C.dark ? ".5" : ".16"});overflow:hidden}
  .ch{display:flex;align-items:center;gap:12px;height:56px;padding:0 12px 0 12px}
  .cb{padding:2px 18px 0 18px;font-size:13px;line-height:18px;color:${C.T};max-height:${18 * 8 + 2}px;overflow:hidden;position:relative;white-space:pre-line}
  .cb.scroll::after{content:"";position:absolute;right:5px;top:4px;width:3px;height:52px;border-radius:2px;background:${C.T3}}
  .cb b{font-weight:600}
  .cb[dir=rtl]{text-align:right}
  .src{padding:8px 18px 0;font-size:11.5px;color:${C.T2};display:flex;gap:6px;flex-wrap:wrap;align-items:center}
  .src a{color:${C.ACC};text-decoration:none;font-weight:500}
  .cf{display:flex;gap:6px;justify-content:flex-end;padding:12px 12px 14px;align-items:center}
  .cf .sp{flex:1;font-size:11px;color:${C.T2};padding-left:6px}
  .cnote{margin:10px 14px 0;padding:7px 10px;border-radius:10px;font-size:11px;line-height:15px;color:${C.T};background:${C.dark ? "rgba(255,179,64,.12)" : "rgba(178,80,0,.08)"};display:flex;gap:7px;align-items:flex-start}
  .ch .t{white-space:nowrap}
  .rows{padding:0 10px}
  .row{display:flex;align-items:center;gap:10px;height:40px;padding:0 8px;border-radius:9px;font-size:13px;color:${C.T}}
  .row.on{background:${C.dark ? "rgba(255,255,255,.08)" : "rgba(0,0,0,.05)"}}
  .row .k{width:20px;height:20px;border-radius:5px;border:1px solid ${C.rim};background:${C.BTN};font:600 11px I;color:${C.T2};display:flex;align-items:center;justify-content:center;flex:none}
  .row small{margin-left:auto;color:${C.T2};font-size:11.5px}
  .tip{position:absolute;z-index:3;padding:5px 9px;border-radius:6px;font-size:11px;color:${C.T};background:${C.dark ? "#2c2c2e" : "#fff"};border:1px solid ${C.rim};box-shadow:0 4px 12px rgba(0,0,0,.18);white-space:nowrap}
  .panel{width:360px;border-radius:14px;background:${C.BG};box-shadow:inset 0 0 0 1px ${C.rim},0 10px 28px rgba(0,0,0,${C.dark ? ".5" : ".16"});overflow:hidden;margin-top:8px}
  /* the live preview (76-1) */
  .pv{font-size:13px;line-height:17px;color:${C.T}}
  .pv i{font-style:normal;color:${C.T2}}
  .pv.dim, .pv.dim i{color:${C.T3}}`;
}

function glyph(g, C, ink) {
  const I = ink || C.ASK;
  if (g === "bars" || g === "bars-flat") { const hs = g === "bars" ? [0.35, 0.7, 1, 0.6, 0.3] : [0.15, 0.2, 0.15, 0.2, 0.15]; return `<svg width="30" height="26" viewBox="0 0 30 26">${hs.map((h, i) => `<rect x="${3 + i * 5.5}" y="${13 - 11 * h}" width="3" height="${22 * h}" rx="1.5" fill="${I}"/>`).join("")}</svg>`; }
  if (g === "spin") return `<svg width="24" height="24" viewBox="0 0 24 24"><circle cx="12" cy="12" r="9.5" fill="none" stroke="${I}" stroke-opacity=".22" stroke-width="2.2"/><path d="M12 2.5a9.5 9.5 0 0 1 9.5 9.5" fill="none" stroke="${I}" stroke-width="2.2" stroke-linecap="round"/></svg>`;
  if (g === "ask") return `<svg width="22" height="22" viewBox="0 0 24 24"><path d="M5 4.5h14a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2h-6.5L8 21v-3.5H5a2 2 0 0 1-2-2v-9a2 2 0 0 1 2-2Z" fill="none" stroke="${I}" stroke-width="1.9" stroke-linejoin="round"/><path d="M9.8 9.3a2.2 2.2 0 1 1 3.1 2c-.6.3-.9.7-.9 1.4" fill="none" stroke="${I}" stroke-width="1.9" stroke-linecap="round"/><circle cx="12" cy="15.3" r="1.1" fill="${I}"/></svg>`;
  if (g === "doc") return `<svg width="20" height="20" viewBox="0 0 24 24"><path d="M6 3h8l4 4v14H6z" fill="none" stroke="${I}" stroke-width="1.9" stroke-linejoin="round"/><path d="M14 3v4h4M9 12h6M9 16h6" fill="none" stroke="${I}" stroke-width="1.9" stroke-linecap="round"/></svg>`;
  if (g === "speaker") return `<svg width="22" height="22" viewBox="0 0 24 24"><path d="M4 9.5h3.5L12 5.5v13l-4.5-4H4z" fill="none" stroke="${I}" stroke-width="1.9" stroke-linejoin="round"/><path d="M15.5 9a4 4 0 0 1 0 6M18 6.5a7.5 7.5 0 0 1 0 11" fill="none" stroke="${I}" stroke-width="1.9" stroke-linecap="round"/></svg>`;
  if (g === "alert") return `<svg width="21" height="21" viewBox="0 0 24 24"><path d="M12 3.5 21.5 20h-19z" fill="none" stroke="${C.AMB}" stroke-width="1.8" stroke-linejoin="round"/><path d="M12 10v4.5" stroke="${C.AMB}" stroke-width="1.9" stroke-linecap="round"/><circle cx="12" cy="17.2" r="1.1" fill="${C.AMB}"/></svg>`;
  if (g === "list") return `<svg width="21" height="21" viewBox="0 0 24 24"><path d="M9 7h11M9 12h11M9 17h11" stroke="${I}" stroke-width="1.9" stroke-linecap="round"/><circle cx="4.5" cy="7" r="1.3" fill="${I}"/><circle cx="4.5" cy="12" r="1.3" fill="${I}"/><circle cx="4.5" cy="17" r="1.3" fill="${I}"/></svg>`;
  if (g === "info") return `<svg width="21" height="21" viewBox="0 0 24 24"><circle cx="12" cy="12" r="9.5" fill="none" stroke="${C.T}" stroke-width="1.7"/><path d="M12 11v6" stroke="${C.T}" stroke-width="1.9" stroke-linecap="round"/><circle cx="12" cy="7.6" r="1.2" fill="${C.T}"/></svg>`;
  if (g === "pause") return `<svg width="21" height="21" viewBox="0 0 24 24"><circle cx="12" cy="12" r="9.5" fill="none" stroke="${C.T2}" stroke-width="1.7"/><path d="M10 8.5v7M14 8.5v7" stroke="${C.T2}" stroke-width="1.9" stroke-linecap="round"/></svg>`;
  if (g === "cloud") return `<svg width="13" height="13" viewBox="0 0 24 24" style="flex:none;margin-top:1px"><path d="M7 18.5h10.5a4 4 0 0 0 .4-8 6 6 0 0 0-11.6 1.6A3.3 3.3 0 0 0 7 18.5Z" fill="none" stroke="${C.AMB}" stroke-width="2.2" stroke-linejoin="round"/></svg>`;
  if (g === "pencil") return `<svg width="20" height="20" viewBox="0 0 24 24"><path d="M4 20h4L19 9a2.8 2.8 0 0 0-4-4L4 16v4Z" fill="none" stroke="${I}" stroke-width="1.9" stroke-linejoin="round"/><path d="m13.5 6.5 4 4M12 20h8" fill="none" stroke="${I}" stroke-width="1.9" stroke-linecap="round"/></svg>`;
  return "";
}

/** One pill (NEW), drawn in its own 340 × 75 stage like the crops. */
function pill(n, C) {
  const btns = n.buttons ? `<span class="bts${n.buttons.length > 1 ? " two" : ""}">${n.buttons.map((b) => `<span class="bt${b.pri ? " pri" : ""}${b.dis ? " dis" : ""}">${b.t}</span>`).join("")}</span>` : "";
  const bar = n.drain ? `<span class="bar" style="width:${260 * n.drain}px;background:${C.DRAIN}"></span>` : n.budget ? `<span class="bar" style="width:${260 * n.budget}px;background:${n.ink || C.ASK}"></span>` : "";
  return `<div class="stage"><div class="pc${n.glyph === "none" ? " ng" : ""}" style="${n.stop ? "padding-right:10px" : ""}">
    ${n.glyph === "none" ? "" : `<span class="g">${glyph(n.glyph, C, n.ink)}</span>`}
    <span class="tx"><span class="t${n.tone === "error" ? " err" : ""}">${n.title}</span><span class="s">${n.sub}</span></span>
    ${btns}${n.dismiss ? '<span class="x">✕</span>' : ""}${n.stop ? '<span class="stop"><i></i></span>' : ""}${bar}</div></div>`;
}

/** Compose a sheet page: rows of [label, CURRENT html, NEW html] or free html; returns a PNG path written. */
async function shoot(p, html, file) {
  await p.setViewportSize({ width: 1200, height: 900 });
  await p.setContent(html);
  await p.evaluate(() => document.fonts.ready);
  await p.evaluate(() => Promise.all([...document.images].map((i) => i.decode())));
  await p.waitForTimeout(250);
  const sw = await p.evaluate(() => document.body.scrollWidth);
  await p.setViewportSize({ width: sw, height: 900 });
  await p.screenshot({ path: file, fullPage: true });
  console.log("wrote", path.basename(file));
}

/**
 * Re-cut a window render (image px) into a taller one: `bands` is a list of {y0, y1} (copied) or {fill, h} (a 2-px
 * strip at y=fill stretched to h px) for the columns right of `split` px; the left column (the sidebar) is kept and
 * stretched at `leftFill` by the total added height. Returns a PNG data URL and its height.
 */
async function recut(p, b64, split, bands, leftFill) {
  await p.setContent(`<img id="s" src="data:image/png;base64,${b64}">`);
  return p.evaluate(async ({ split, bands, leftFill }) => {
    const img = document.getElementById("s"); await img.decode();
    const W = img.naturalWidth, H0 = img.naturalHeight;
    const H = bands.reduce((a, b) => a + (b.fill != null ? b.h : b.y1 - b.y0), 0);
    const c = document.createElement("canvas"); c.width = W; c.height = H;
    const g = c.getContext("2d");
    let y = 0;
    for (const b of bands) {
      if (b.fill != null) { g.drawImage(img, split, b.fill, W - split, 2, split, y, W - split, b.h); y += b.h; }
      else { g.drawImage(img, split, b.y0, W - split, b.y1 - b.y0, split, y, W - split, b.y1 - b.y0); y += b.y1 - b.y0; }
    }
    const add = H - H0;
    g.drawImage(img, 0, 0, split, leftFill, 0, 0, split, leftFill);
    if (add > 0) g.drawImage(img, 0, leftFill, split, 2, 0, leftFill, split, add);
    g.drawImage(img, 0, leftFill, split, H0 - leftFill, 0, leftFill + Math.max(0, add), split, H0 - leftFill);
    return { url: c.toDataURL("image/png"), h: H, w: W };
  }, { split, bands, leftFill });
}

/** Sample a few things from a Settings render: horizontal dividers (x = 1150) in [ya, yb], card and field colours. */
async function settingsProbe(p, b64, ya, yb) {
  await p.setContent(`<img id="s" src="data:image/png;base64,${b64}">`);
  return p.evaluate(async ({ ya, yb }) => {
    const img = document.getElementById("s"); await img.decode();
    const c = document.createElement("canvas"); c.width = img.naturalWidth; c.height = img.naturalHeight;
    const g = c.getContext("2d"); g.drawImage(img, 0, 0);
    const px = (x, y) => { const d = g.getImageData(x, y, 1, 1).data; return [d[0], d[1], d[2]]; };
    const hex = (a) => "#" + a.map((v) => v.toString(16).padStart(2, "0")).join("");
    const diff = (a, b2) => Math.abs(a[0] - b2[0]) + Math.abs(a[1] - b2[1]) + Math.abs(a[2] - b2[2]);
    const card = px(1150, ya + 30);
    const lines = [];
    for (let y = ya; y < yb; y++) if (diff(px(1150, y), card) > 5 && (!lines.length || y - lines[lines.length - 1] > 3)) lines.push(y);
    return { card: hex(card), chip: hex(px(1180, 316)), chipEdge: hex(px(1000, 332)), field: hex(px(1340, 670)), page: hex(px(1100, 1300)), lines, w: img.naturalWidth, h: img.naturalHeight };
  }, { ya, yb });
}

const b64f = (dir, f) => fs.readFileSync(path.join(dir, f)).toString("base64");
module.exports = { loadFonts, cell, pillBoxes, colours, css, glyph, pill, shoot, recut, settingsProbe, b64f };
