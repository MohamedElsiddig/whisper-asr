/**
 * #74 Edit by voice — Whisper Dictate (Mac): 74-3 pill states for an edit take, 74-4 Settings → Shortcuts third row +
 * the menu items. CURRENT = the installed app's own offscreen renders (`--render-ui` 55a menu / 55b pill,
 * `--render-p58` 58b pill / 58a Settings → Shortcuts), copied to review-out/p74/src/. NEW = those renders with ONLY the
 * named parts redrawn in HTML on top (Inter stands in for SF Pro; colours are sampled from the render; pill metrics from
 * Pill.swift: 300 × 56 pt, title 14 pt semibold, line 2 11.5 pt, buttons 13 pt medium × 30 pt, drain bar 260 pt × 2 pt).
 *   APP_URL=http://<preview IP>:5174 tools/run.sh p74-mac.cjs        (the preview only serves the Inter font)
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");
const ROOT = path.resolve(__dirname, "..");
const OUT = path.join(ROOT, "review-out/p74");
const SRC = path.join(OUT, "src");
const APP = process.env.APP_URL || "http://host.docker.internal:5174";
const THEMES = process.env.THEME ? [process.env.THEME] : ["light", "dark"];
// Inter from the preview, embedded as data: URLs (a setContent page can't load cross-origin fonts)
const FONTS = {};
const font = (w) => FONTS[w];
async function loadFonts() {
  for (const w of [400, 500, 600]) {
    const r = await fetch(`${APP}/node_modules/@fontsource/inter/files/inter-latin-${w}-normal.woff2`);
    if (!r.ok) throw new Error(`font ${w}: ${r.status}`);
    FONTS[w] = `data:font/woff2;base64,${Buffer.from(await r.arrayBuffer()).toString("base64")}`;
  }
}
const b64f = (f) => fs.readFileSync(path.join(SRC, f)).toString("base64");

// pill cells on the app's sheets (image px centres; 55b 2200×1370 and 58b 2200×1094 share one grid)
const COLX = [375, 1071, 1768], ROWY = [233, 426, 617, 810, 1001, 1193];
const cell = (sheet, c, r) => ({ sheet, cx: COLX[c], cy: ROWY[r] });
// [label, CURRENT analog (real pill), NEW (drawn on that analog's capsule)]
const ROWS = [
  ["1 · Listening for the instruction", "Listening · Dictate", cell("55b", 0, 0),
    { glyph: "bars", title: "00:03", sub: "Edit · “hey can u send me the file by…”", stop: true }],
  ["2 · No selection (no recording, 2 s)", "Nothing heard", cell("55b", 1, 3),
    { glyph: "info", title: "Select some text first", sub: "Then press ⌃⌥E and say the change", drain: 0.85 }],
  ["3 · Editing (text model; budget bar; × cancels)", "Cleaning up…", cell("58b", 1, 0),
    { glyph: "spin", title: "Editing…", sub: "“make it formal” · sample-7b-instruct", budget: 0.3, dismiss: true }],
  ["4 · Replaced (8 s; ⌘Z undoes)", "Done · pasted", cell("55b", 2, 2),
    { glyph: "pencil", title: "Replaced", sub: "⌘Z to undo", buttons: ["Original", "Result"], drain: 0.7 }],
  ["5 · Copied instead — terminal", "Copied", cell("55b", 0, 3),
    { glyph: "pencil", title: "Edited text copied", sub: "Terminal · press ⌘V", buttons: ["Copy"], drain: 0.7 }],
  ["6 · Copied instead — selection moved", "Copied", cell("55b", 0, 3),
    { glyph: "pencil", title: "Edited text copied", sub: "Selection changed · press ⌘V", buttons: ["Copy"], drain: 0.7 }],
  ["7 · Refused — not an edit", "Nothing heard", cell("55b", 1, 3),
    { glyph: "info", title: "That isn't an edit", sub: "Try “make it shorter”", drain: 0.7 }],
  ["8 · Refused — a guard (text unchanged)", "Didn't paste (dictionary echo)", cell("58b", 1, 2),
    { glyph: "info", title: "Not changed", sub: "Rewrite wasn't shorter", buttons: ["Result"], drain: 0.7 }],
  ["9 · Timeout (text unchanged)", "Pasted as spoken · took too long", cell("58b", 0, 1),
    { glyph: "none", tone: "error", title: "Edit took too long", sub: "Text unchanged · 30 s", buttons: ["Retry"], drain: 0.7 }],
  ["10 · Password field (nothing read)", "Nothing heard", cell("55b", 1, 3),
    { glyph: "lock", title: "Can't edit a password field", sub: "Nothing was read", drain: 0.7 }],
];
const ZOOM = [0, 2, 3, 4];

(async () => {
  await loadFonts();
  const b = await chromium.launch({ args: ["--disable-dev-shm-usage"] });
  for (const theme of THEMES) {
    const dark = theme === "dark";
    const T = dark ? "rgba(255,255,255,.86)" : "rgba(0,0,0,.85)", T2 = dark ? "rgba(235,235,245,.6)" : "rgba(60,60,67,.62)";
    const INK = dark ? "#C084FC" : "#7E22CE"; // Theme.cleanupInk — the text-model colour (edit shares it with clean-up)
    const RED = dark ? "#ff6961" : "#d70015";
    const BTN = dark ? "#3a3a3d" : "#ffffff", DRAIN = dark ? "#656567" : "#c0c0c1"; // sampled from the 55b render
    const sheets = { "55b": b64f(`55b-pill-${theme}.png`), "58b": b64f(`58b-pill-${theme}.png`) };
    const p = await b.newPage({ viewport: { width: 1200, height: 900 }, deviceScaleFactor: 2 });
    await p.setContent(`<img id="a" src="data:image/png;base64,${sheets["55b"]}"><img id="b" src="data:image/png;base64,${sheets["58b"]}">`);
    // find every pill's box + colours on its sheet (image px)
    const boxes = await p.evaluate(async (cells) => {
      const ctxOf = {};
      for (const [k, id] of [["55b", "a"], ["58b", "b"]]) {
        const img = document.getElementById(id); await img.decode();
        const c = document.createElement("canvas"); c.width = img.naturalWidth; c.height = img.naturalHeight;
        const g = c.getContext("2d"); g.drawImage(img, 0, 0); ctxOf[k] = g;
      }
      const hex = (a) => "#" + a.map((v) => v.toString(16).padStart(2, "0")).join("");
      return cells.map(({ sheet, cx, cy }) => {
        const g = ctxOf[sheet];
        const px = (x, y) => { const d = g.getImageData(x, y, 1, 1).data; return [d[0], d[1], d[2]]; };
        const diff = (a, b2) => Math.abs(a[0] - b2[0]) + Math.abs(a[1] - b2[1]) + Math.abs(a[2] - b2[2]);
        // the pill fill: a point near the top inside, away from text
        const bg = px(cx, cy - 46);
        let x0 = cx - 340; while (x0 < cx && diff(px(x0, cy - 46), bg) > 10) x0++;
        let x1 = cx + 340; while (x1 > cx && diff(px(x1, cy - 46), bg) > 10) x1--;
        // the capsule ends are round: at cy-46 the edge sits inside; widen to the true 600 px width, centred
        const mid = (x0 + x1) / 2;
        let y0 = cy - 80; while (y0 < cy && diff(px(Math.round(mid), y0), bg) > 10) y0++;
        const W = 600, H = 112;
        const X0 = Math.round(mid - W / 2), Y0 = y0 - 2;
        // the drain bar (grey) and a button fill, when there is one
        const drain = px(X0 + 60, Y0 + H - 7);
        const btn = px(X0 + W - 60, Y0 + H / 2 + 22);
        const stop = px(X0 + W - 20 - 36, Y0 + H / 2);
        // the pill + its shadow room as its own small image (680 × 172 px = 340 × 86 pt)
        const cc = document.createElement("canvas"); cc.width = 680; cc.height = 150;
        cc.getContext("2d").drawImage(g.canvas, X0 - 40, Y0 - 22, 680, 150, 0, 0, 680, 150);
        return { X0, Y0, W, H, bg: hex(bg), drain: hex(drain), btn: hex(btn), stop: hex(stop), url: cc.toDataURL("image/png") };
      });
    }, ROWS.map((r) => r[2]));
    console.log(theme, JSON.stringify(boxes.slice(0, 3).map(({ url, ...x }) => x)));

    const css = `@font-face{font-family:I;src:url(${font(400)})}@font-face{font-family:I;font-weight:500;src:url(${font(500)})}@font-face{font-family:I;font-weight:600;src:url(${font(600)})}
      *{box-sizing:border-box} body{margin:0;font-family:I,system-ui;-webkit-font-smoothing:antialiased}
      .crop{position:relative;overflow:hidden;width:340px;height:75px;border-radius:6px}
      .crop img{position:absolute;display:block}
      .pc{position:absolute;font-weight:400;font-family:I,system-ui;width:300px;height:56px;border-radius:28px;display:flex;align-items:center;gap:12px;padding:0 14px 0 12px;overflow:hidden}
      .pc.ng{padding-left:18px}
      .g{width:30px;height:26px;display:flex;align-items:center;justify-content:center;flex:none}
      .tx{flex:1;min-width:0;display:flex;flex-direction:column;gap:1px}
      .t{font-size:14px;font-weight:600;color:${T};white-space:nowrap;overflow:hidden;text-overflow:ellipsis;font-variant-numeric:tabular-nums}
      .t.err{color:${RED}}
      .s{font-size:11.5px;color:${T2};white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
      .bt{flex:none;height:30px;padding:0 14px;border-radius:15px;font-size:13px;font-weight:500;color:${T};display:flex;align-items:center;box-shadow:0 1px 1px rgba(0,0,0,.06)}
      .bts{display:flex;gap:6px;flex:none} .bts.two .bt{padding:0 10px}
      .x{width:22px;height:22px;display:flex;align-items:center;justify-content:center;flex:none;color:${T2};font-size:12px;font-weight:700}
      .stop{width:36px;height:36px;border-radius:18px;display:flex;align-items:center;justify-content:center;flex:none;margin-right:-4px}
      .stop i{width:12px;height:12px;border-radius:2.5px;background:#fff}
      .bar{position:absolute;left:20px;bottom:3px;height:2px;border-radius:1px}`;
    const rim = dark ? "rgba(255,255,255,.14)" : "rgba(0,0,0,.08)";
    const glyph = (g) => {
      if (g === "bars") return `<svg width="30" height="26" viewBox="0 0 30 26">${[0.35, 0.7, 1, 0.6, 0.3].map((h, i) => `<rect x="${3 + i * 5.5}" y="${13 - 11 * h}" width="3" height="${22 * h}" rx="1.5" fill="${INK}"/>`).join("")}</svg>`;
      if (g === "spin") return `<svg width="24" height="24" viewBox="0 0 24 24"><circle cx="12" cy="12" r="9.5" fill="none" stroke="${INK}" stroke-opacity=".22" stroke-width="2.2"/><path d="M12 2.5a9.5 9.5 0 0 1 9.5 9.5" fill="none" stroke="${INK}" stroke-width="2.2" stroke-linecap="round"/></svg>`;
      if (g === "pencil") return `<svg width="20" height="20" viewBox="0 0 24 24"><path d="M4 20h4L19 9a2.8 2.8 0 0 0-4-4L4 16v4Z" fill="none" stroke="${INK}" stroke-width="1.9" stroke-linejoin="round"/><path d="m13.5 6.5 4 4M12 20h8" fill="none" stroke="${INK}" stroke-width="1.9" stroke-linecap="round"/></svg>`;
      if (g === "info") return `<svg width="21" height="21" viewBox="0 0 24 24"><circle cx="12" cy="12" r="9.5" fill="none" stroke="${T}" stroke-width="1.7"/><path d="M12 11v6" stroke="${T}" stroke-width="1.9" stroke-linecap="round"/><circle cx="12" cy="7.6" r="1.2" fill="${T}"/></svg>`;
      if (g === "lock") return `<svg width="20" height="20" viewBox="0 0 24 24"><rect x="5" y="10.5" width="14" height="10" rx="2.2" fill="none" stroke="${T}" stroke-width="1.8"/><path d="M8.2 10.5V7.8a3.8 3.8 0 0 1 7.6 0v2.7" fill="none" stroke="${T}" stroke-width="1.8"/></svg>`;
      return "";
    };
    // a pill crop (CURRENT) or the same crop with the content redrawn (NEW); scale = CSS px per pt
    const pill = (i, nw, scale = 1) => {
      const bx = boxes[i];

      let over = "";
      if (nw) {
        const n = ROWS[i][3];
        const btns = n.buttons ? `<span class="bts${n.buttons.length > 1 ? " two" : ""}">${n.buttons.map((t) => `<span class="bt" style="background:${BTN};border:1px solid ${rim}">${t}</span>`).join("")}</span>` : "";
        const bar = n.drain ? `<span class="bar" style="width:${260 * n.drain}px;background:${DRAIN}"></span>` : n.budget ? `<span class="bar" style="width:${260 * n.budget}px;background:${INK}"></span>` : "";
        over = `<div class="pc${n.glyph === "none" ? " ng" : ""}" style="left:20px;top:11px;background:${bx.bg};box-shadow:inset 0 0 0 1px ${rim};${n.stop ? "padding-right:10px" : ""}">
          ${n.glyph === "none" ? "" : `<span class="g">${glyph(n.glyph)}</span>`}
          <span class="tx"><span class="t${n.tone === "error" ? " err" : ""}">${n.title}</span><span class="s">${n.sub}</span></span>
          ${btns}${n.dismiss ? '<span class="x" title="Cancel · esc">✕</span>' : ""}${n.stop ? `<span class="stop" style="background:#e5484d"><i></i></span>` : ""}${bar}</div>`;
      }
      return `<div class="crop" style="zoom:${scale}"><img style="width:340px;left:0;top:0" src="${bx.url}">${over}</div>`;
    };
    const bg = dark ? "#05080d" : "#0f172a";
    const note = `${theme} · Whisper Dictate 0.1.0 PillView (300 × 56 pt, 2×) · CURRENT = the installed app's own render (--render-ui 55b / --render-p58 58b), the nearest state it has today · NEW = the same capsule with only its content redrawn in HTML (Inter stands in for SF Pro; colours sampled from the render; metrics from Pill.swift) · [sample] text`;
    const sheet = async (idx, scale, suffix) => {
      const rows = idx.map((i) => `<div style="display:contents"><div style="font-size:${15 * scale}px;color:#e2e8f0;align-self:center;max-width:${260 * scale}px">${ROWS[i][0]}</div>
        <div><div style="font:400 ${12 * scale}px system-ui;color:#94a3b8;margin-bottom:4px">today: ${ROWS[i][1]}</div>${pill(i, false, scale)}</div>
        <div><div style="font:400 ${12 * scale}px system-ui;color:#93c5fd;margin-bottom:4px">edit</div>${pill(i, true, scale)}</div></div>`).join("");
      await p.setContent(`<style>${css}</style><body style="margin:0;background:${bg};font:600 22px system-ui;color:#fff;padding:24px;width:max-content">
        <div style="font-size:30px;margin-bottom:6px">#74 · 74-3 — Mac pill states for Edit selection (⌃⌥E)${suffix ? " — zoom" : ""}</div>
        <div style="font:400 15px system-ui;color:#cbd5e1;margin-bottom:16px;max-width:${1100 * Math.max(1, scale * 0.9)}px">${note}</div>
        <div style="display:grid;grid-template-columns:max-content max-content max-content;gap:${14 * scale}px ${30 * scale}px">
          <div style="font-size:18px">State</div><div style="font-size:18px">CURRENT · today's nearest pill</div><div style="font-size:18px;color:#93c5fd">NEW · the edit take</div>${rows}</div></body>`);
      await p.evaluate(() => document.fonts.ready);
      console.log("  fonts:", await p.evaluate(() => [...document.fonts].map((f) => f.weight + ":" + f.status).join(" ")));
      await p.evaluate(() => Promise.all([...document.images].map((i) => i.decode())));
      await p.waitForTimeout(300);
      const sw = await p.evaluate(() => document.body.scrollWidth);
      await p.setViewportSize({ width: sw, height: 900 });
      const file = `p74-3-mac-pill-states${suffix}-${theme}.png`;
      await p.screenshot({ path: path.join(OUT, file), fullPage: true });
      await p.setViewportSize({ width: 1200, height: 900 });
      console.log("wrote", file);
    };
    await sheet(ROWS.map((_, i) => i), 1, "");
    await sheet(ZOOM, 1.6, "-zoom");

    // ------------------------------------------------------------------ 74-4 · Settings → Shortcuts
    const set = b64f(`58a-full-shortcuts-${theme}.png`);
    await p.setContent(`<img id="s" src="data:image/png;base64,${set}">`);
    const m = await p.evaluate(async () => {
      const img = document.getElementById("s"); await img.decode();
      const c = document.createElement("canvas"); c.width = img.naturalWidth; c.height = img.naturalHeight;
      const g = c.getContext("2d"); g.drawImage(img, 0, 0);
      const px = (x, y) => { const d = g.getImageData(x, y, 1, 1).data; return [d[0], d[1], d[2]]; };
      const hex = (a) => "#" + a.map((v) => v.toString(16).padStart(2, "0")).join("");
      const diff = (a, b2) => Math.abs(a[0] - b2[0]) + Math.abs(a[1] - b2[1]) + Math.abs(a[2] - b2[2]);
      const card = px(1150, 670);
      // the dividers above and below the Translate row (column x = 1150, inside the card, away from text)
      const lines = [];
      for (let y = 590; y < 760; y++) if (diff(px(1150, y), card) > 5 && (!lines.length || y - lines[lines.length - 1] > 3)) lines.push(y);
      const field = px(1340, 670), chip = px(1180, 316);
      // the shortcut glyph ink in the Translate field: darkest pixel
      let ink = [255, 255, 255], best = 999;
      for (let x = 1380; x < 1445; x += 1) for (let y = 655; y < 685; y++) { const q = px(x, y); const s = q[0] + q[1] + q[2]; if (s < best) { best = s; ink = q; } }
      return { card: hex(card), field: hex(field), chip: hex(chip), chipEdge: hex(px(1000, 332)), ink: hex(ink), lines, w: img.naturalWidth, h: img.naturalHeight };
    });
    console.log(theme, "settings", JSON.stringify(m));
    const dark2 = dark ? "#e5e5ea" : m.ink;
    const [d1, d2] = [m.lines[0], m.lines[1]];
    const rowH = d2 - d1;
    const slice = (y0, y1, extra = "") => `<div style="position:relative;height:${(y1 - y0) / 2}px;overflow:hidden;width:840px">${`<img style="display:block;width:840px;margin-top:-${y0 / 2}px" src="data:image/png;base64,${set}">`}${extra}</div>`;
    const css2 = `@font-face{font-family:I;src:url(${font(400)})}@font-face{font-family:I;font-weight:500;src:url(${font(500)})}@font-face{font-family:I;font-weight:600;src:url(${font(600)})}
      *{box-sizing:border-box} body{margin:0;font-family:I,system-ui;-webkit-font-smoothing:antialiased}
      .cv{position:absolute} .tt{position:absolute;font-size:13px;color:${T};white-space:nowrap} .st{position:absolute;font-size:11px;color:${T2};white-space:nowrap}
      .kg{position:absolute;font-size:14px;font-weight:600;color:${dark2};letter-spacing:.5px;text-align:center}
      .chip{position:absolute;display:inline-flex;align-items:center;gap:6px;height:22px;padding:0 10px;border-radius:11px;border:1px solid ${m.chipEdge};background:${m.chip};color:${T};font-size:12.5px;white-space:nowrap}
      .chip b{font-weight:600;letter-spacing:.5px}`;
    // the cloned Translate row with its words and key redrawn
    const editRow = slice(d1, d2, `<div class="cv" style="left:232px;top:6px;width:300px;height:${rowH / 2 - 12}px;background:${m.card}"></div>
      <div class="tt" style="left:235px;top:${(640 - d1) / 2 - 2}px">Edit selection</div>
      <div class="st" style="left:235px;top:${(678 - d1) / 2}px">Select text, press, say how to change it.</div>
      <div class="cv" style="left:${1330 / 2}px;top:${(650 - d1) / 2}px;width:${(1505 - 1330) / 2}px;height:20px;background:${m.field}"></div>
      <div class="kg" style="left:${1330 / 2}px;top:${(652 - d1) / 2}px;width:${(1495 - 1330) / 2}px">⌃⌥E</div>`);
    const chipNew = `<span class="chip" style="left:${896 / 2}px;top:${370 / 2}px"><b>⌃⌥E</b><svg width="11" height="11" viewBox="0 0 24 24"><path d="M4 20h4L19 9a2.8 2.8 0 0 0-4-4L4 16v4Z" fill="none" stroke="${T}" stroke-width="2.2" stroke-linejoin="round"/></svg>Edit selection</span>`;
    const setNew = `<style>${css2}</style><div style="width:840px">${slice(0, d2, chipNew)}${editRow}${slice(d2, m.h)}</div>`;
    await p.setContent(setNew);
    await p.evaluate(() => document.fonts.ready);
    await p.evaluate(() => Promise.all([...document.images].map((i) => i.decode())));
    await p.waitForTimeout(300);
    await p.setViewportSize({ width: 840, height: Math.ceil((m.h + rowH) / 2) });
    const setShot = (await p.screenshot()).toString("base64");
    fs.writeFileSync(path.join(SRC, `p74-4-settings-new-${theme}.png`), Buffer.from(setShot, "base64"));

    // ------------------------------------------------------------------ 74-4 · the menu (Idle)
    const menu = b64f(`55a-menu-${theme}.png`);
    // image px: the Idle column (x 0…740), its rows: Translate 325…373, Copy Last Transcript 395…443 (2120 × 1542 sheet)
    const MX = 712, MY0 = 150, MY1 = 790, TR = [326, 372], CL = [396, 442];
    await p.setViewportSize({ width: 1200, height: 900 });
    await p.setContent(`<img id="m" src="data:image/png;base64,${menu}">`);
    const mc = await p.evaluate(async ([tr]) => {
      const img = document.getElementById("m"); await img.decode();
      const c = document.createElement("canvas"); c.width = img.naturalWidth; c.height = img.naturalHeight;
      const g = c.getContext("2d"); g.drawImage(img, 0, 0);
      const d = g.getImageData(400, Math.round((tr[0] + tr[1]) / 2), 1, 1).data;
      return "#" + [d[0], d[1], d[2]].map((v) => v.toString(16).padStart(2, "0")).join("");
    }, [TR]);
    const DIS = dark ? "rgba(255,255,255,.28)" : "rgba(0,0,0,.27)";
    const mslice = (y0, y1, extra = "") => `<div style="position:relative;height:${(y1 - y0) / 2}px;overflow:hidden;width:${MX / 2}px"><img style="display:block;width:1060px;margin-top:-${y0 / 2}px" src="data:image/png;base64,${menu}">${extra}</div>`;
    const relabel = (row, left, right, dis) => mslice(row[0], row[1], `<div class="cv" style="left:${80 / 2}px;top:2px;width:${(668 - 80) / 2}px;height:${(row[1] - row[0]) / 2 - 4}px;background:${mc}"></div>
      <div class="tt" style="left:${92 / 2}px;top:${(row[1] - row[0]) / 4 - 9}px;color:${dis ? DIS : T}">${left}</div>
      ${right ? `<div class="tt" style="right:${(MX - 662) / 2}px;top:${(row[1] - row[0]) / 4 - 9}px;color:${dis ? DIS : T2}">${right}</div>` : ""}`);
    const menuOf = (variant) => {
      if (variant === "cur") return `<style>${css2}</style><div id="w">${mslice(MY0, MY1)}</div>`;
      const dis = variant === "noax";
      return `<style>${css2}</style><div id="w">${mslice(MY0, TR[1])}${relabel(TR, "Edit Selection by Voice", dis ? "Needs Accessibility" : "⌃⌥E", dis)}${mslice(TR[1], CL[1])}${dis ? "" : relabel(CL, "Copy Last Edit Original", "")}${mslice(CL[1], MY1)}</div>`;
    };
    const mshots = {};
    for (const v of ["cur", "new", "noax"]) {
      await p.setContent(menuOf(v));
      await p.evaluate(() => document.fonts.ready);
      await p.evaluate(() => Promise.all([...document.images].map((i) => i.decode())));
      await p.waitForTimeout(200);
      const h = await p.evaluate(() => Math.ceil(document.getElementById("w").getBoundingClientRect().height));
      await p.setViewportSize({ width: MX / 2, height: h });
      mshots[v] = (await p.screenshot()).toString("base64");
      await p.setViewportSize({ width: 1200, height: 900 });
    }

    // sheets: Settings CURRENT | NEW, menu CURRENT | NEW | NEW (no Accessibility); plus a zoom on the Shortcuts group
    const col = (lab, img, blue, w, clip) => clip
      ? `<div><div style="margin:0 0 10px;font-size:22px;${blue ? "color:#93c5fd" : ""}">${lab}</div><div style="height:${(clip[1] - clip[0]) * 1.6}px;width:${(840 - 215) * 1.6}px;overflow:hidden;border-radius:8px;border:1px solid #334155"><img style="display:block;width:${840 * 1.6}px;margin-top:-${clip[0] * 1.6}px;margin-left:-${215 * 1.6}px" src="data:image/png;base64,${img}"></div></div>`
      : `<div><div style="margin:0 0 10px;font-size:22px;${blue ? "color:#93c5fd" : ""}">${lab}</div><img style="display:block;width:${w}px;border-radius:8px;border:1px solid #334155" src="data:image/png;base64,${img}"></div>`;
    const snote = `${theme} · Whisper Dictate 0.1.0 Settings window (840 pt wide, 2×) and menu facsimile · CURRENT = the installed app's own render (--render-p58 Settings → Shortcuts, --render-ui 55a menu) · NEW = that render with only the third shortcut row, its header chip and the two menu items drawn (HTML; Inter stands in for SF Pro; colours sampled from the render)`;
    for (const [suffix, clip] of [["", null], ["-zoom", [55, 470]]]) {
      await p.setContent(`<body style="margin:0;background:${bg};font:600 22px system-ui;color:#fff;padding:24px;width:max-content">
        <div style="font-size:32px;margin-bottom:6px">#74 · 74-4 — Mac: third shortcut “Edit selection ⌃⌥E” in Settings → Shortcuts + the menu items${suffix ? " — zoom" : ""}</div>
        <div style="font:400 16px system-ui;color:#cbd5e1;margin-bottom:18px;max-width:2400px">${snote}</div>
        <div style="display:flex;gap:30px;align-items:flex-start;${suffix ? "flex-direction:column" : ""}">
          ${col("CURRENT · Settings → Shortcuts (Dictate, Translate)", set, false, 840, clip)}${col("NEW · + Edit selection ⌃⌥E row · header chip", setShot, true, 840, clip)}
          ${suffix ? "" : `${col("CURRENT · menu (Idle)", mshots.cur, false, MX / 2)}${col("NEW · Edit Selection by Voice ⌃⌥E · Copy Last Edit Original (after an edit)", mshots.new, true, MX / 2)}${col("NEW · without Accessibility (disabled + reason)", mshots.noax, true, MX / 2)}`}
        </div></body>`);
      await p.evaluate(() => Promise.all([...document.images].map((i) => i.decode())));
      const sw = await p.evaluate(() => document.body.scrollWidth);
      await p.setViewportSize({ width: sw, height: 900 });
      const file = `p74-4-mac-settings-menu${suffix}-${theme}.png`;
      await p.screenshot({ path: path.join(OUT, file), fullPage: true });
      await p.setViewportSize({ width: 1200, height: 900 });
      console.log("wrote", file);
    }
    // menu zoom: the Idle menu at 1.6×, CURRENT | NEW | NEW without Accessibility
    await p.setContent(`<body style="margin:0;background:${bg};font:600 22px system-ui;color:#fff;padding:24px;width:max-content">
      <div style="font-size:32px;margin-bottom:6px">#74 · 74-4 — Mac menu: Edit Selection by Voice ⌃⌥E + Copy Last Edit Original — zoom</div>
      <div style="font:400 16px system-ui;color:#cbd5e1;margin-bottom:18px;max-width:1900px">${snote}</div>
      <div style="display:flex;gap:30px;align-items:flex-start">${col("CURRENT · menu (Idle)", mshots.cur, false, MX / 2 * 1.6)}${col("NEW · Edit Selection by Voice ⌃⌥E · Copy Last Edit Original (only after an edit)", mshots.new, true, MX / 2 * 1.6)}${col("NEW · without Accessibility (disabled + reason)", mshots.noax, true, MX / 2 * 1.6)}</div></body>`);
    await p.evaluate(() => Promise.all([...document.images].map((i) => i.decode())));
    {
      const sw = await p.evaluate(() => document.body.scrollWidth);
      await p.setViewportSize({ width: sw, height: 900 });
      await p.screenshot({ path: path.join(OUT, `p74-4-mac-menu-zoom-${theme}.png`), fullPage: true });
      console.log("wrote", `p74-4-mac-menu-zoom-${theme}.png`);
    }
    await p.close();
  }
  await b.close();
})();
