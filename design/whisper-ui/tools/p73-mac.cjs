/**
 * #73-5 — Whisper Dictate (Mac) Settings → Clean up: Style gains "Per app" (+ Casual, Plain) and a link to the console.
 * CURRENT = the real Settings page drawn by the installed app (`WhisperDictate --render-p58 <dir>`, its own [sample]
 * state: no text model, Accessibility off), copied to review-out/p73/src/. NEW = the same render with ONLY the Style row
 * and the header's "Clean up · …" chip redrawn in HTML (Inter stands in for SF Pro; colours are sampled from the render).
 *   APP_URL=http://<preview IP>:5174 tools/run.sh p73-mac.cjs      (the preview only serves the Inter font)
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");
const ROOT = path.resolve(__dirname, "..");
const OUT = path.join(ROOT, "review-out/p73");
const APP = process.env.APP_URL || "http://host.docker.internal:5174";
const THEMES = process.env.THEME ? [process.env.THEME] : ["light", "dark"];
const font = (w) => `${APP}/node_modules/@fontsource/inter/files/inter-latin-${w}-normal.woff2`;

(async () => {
  const b = await chromium.launch({ args: ["--disable-dev-shm-usage"] });
  for (const theme of THEMES) {
    const src = fs.readFileSync(path.join(OUT, `src/58a-full-cleanup-${theme}.png`)).toString("base64");
    const p = await b.newPage({ viewport: { width: 840, height: 900 }, deviceScaleFactor: 2 });
    await p.setContent(`<img id="s" src="data:image/png;base64,${src}">`);
    // sample colours and find the two dividers around the Style row (image px)
    const m = await p.evaluate(async () => {
      const img = document.getElementById("s"); await img.decode();
      const c = document.createElement("canvas"); c.width = img.naturalWidth; c.height = img.naturalHeight;
      const g = c.getContext("2d"); g.drawImage(img, 0, 0);
      const px = (x, y) => { const d = g.getImageData(x, y, 1, 1).data; return [d[0], d[1], d[2]]; };
      const hex = (a) => "#" + a.map((v) => v.toString(16).padStart(2, "0")).join("");
      const card = px(1300, 665), page = px(1660, 700), side = px(200, 700), sideEdge = px(401, 700), cardEdge = px(447, 700);
      const diff = (a, b2) => Math.abs(a[0] - b2[0]) + Math.abs(a[1] - b2[1]) + Math.abs(a[2] - b2[2]);
      let d1 = null, d2 = null;
      for (let y = 630; y < 665; y++) if (diff(px(1300, y), card) > 6) { d1 = y; }
      for (let y = 790; y < 825; y++) if (diff(px(1300, y), card) > 6 && d2 == null) d2 = y;
      // the header chip "Clean up · Light": purple ink = the most saturated pixel in its text
      let ink = [0, 0, 0], best = -1;
      for (let x = 660; x < 840; x += 2) for (let y = 378; y < 400; y++) { const q = px(x, y); const s = Math.max(...q) - Math.min(...q); if (s > best) { best = s; ink = q; } }
      const popup = px(1150, 1022), divider = px(1300, d1 ?? 646);
      return { card: hex(card), page: hex(page), side: hex(side), sideEdge: hex(sideEdge), cardEdge: hex(cardEdge), chipBg: hex(px(700, 372)), hdr: hex(px(1300, 420)), chipEdge: hex(px(611, 388)), ink: hex(ink), popup: hex(popup), divider: hex(divider), d1, d2, w: img.naturalWidth, h: img.naturalHeight };
    });
    console.log(theme, JSON.stringify(m));
    const dark = theme === "dark";
    const T = dark ? "rgba(255,255,255,.86)" : "rgba(0,0,0,.85)", T2 = dark ? "rgba(235,235,245,.6)" : "rgba(60,60,67,.62)";
    const link = dark ? "#3a9bff" : "#0a68d8";
    const top = m.d1 + 1, bot = m.d2; // keep the dividers from the render
    const css = `@font-face{font-family:I;src:url(${font(400)})}@font-face{font-family:I;font-weight:600;src:url(${font(600)})}
      *{box-sizing:border-box} body{margin:0;font-family:I,system-ui;-webkit-font-smoothing:antialiased;background:${m.page}}
      .sl{display:block;width:840px} .band{position:relative;display:flex;width:840px;background:${m.page}}
      .sb{width:200px;background:${m.side};border-right:1px solid ${m.sideEdge};flex:none} .gap{width:24px;flex:none}
      .card{width:593px;flex:none;background:${m.card};border-left:1px solid ${m.cardEdge};border-right:1px solid ${m.cardEdge};padding:12px 11px 13px 11px;display:flex;gap:12px}
      .l{flex:1;min-width:0} .t{font-size:13px;color:${T};margin:0 0 3px} .h{font-size:11px;line-height:14px;color:${T2}}
      .h b{color:${T};font-weight:600}
      .r{display:flex;flex-direction:column;align-items:flex-end;gap:9px;padding-top:6px}
      .pop{display:flex;align-items:center;justify-content:space-between;width:178px;height:24px;padding:0 8px 0 10px;border-radius:6px;background:${m.popup};font-size:13px;color:${T}}
      .pop svg{width:9px;height:13px}
      .ln{font-size:12.5px;color:${link};white-space:nowrap}
      .chip{position:absolute;display:inline-flex;align-items:center;gap:5px;height:20px;padding:0 9px 0 8px;border-radius:10px;border:1px solid ${m.chipEdge};background:${m.chipBg};color:${m.ink};font-size:12.5px;font-weight:500}
      .menu{position:absolute;width:224px;white-space:nowrap;padding:5px;border-radius:8px;background:${dark ? "#2c2c2e" : "#f6f6f6"};box-shadow:0 0 0 .5px ${dark ? "rgba(255,255,255,.18)" : "rgba(0,0,0,.18)"},0 10px 30px rgba(0,0,0,${dark ? ".55" : ".22"});font-size:13px;color:${T}}
      .menu div{height:22px;display:flex;align-items:center;padding:0 8px 0 22px;border-radius:4px;position:relative}
      .menu div.on{background:${dark ? "#0a5bd8" : "#0a64d8"};color:#fff}
      .menu div .ck{position:absolute;left:7px} .menu hr{border:0;border-top:1px solid ${dark ? "rgba(255,255,255,.12)" : "rgba(0,0,0,.1)"};margin:5px 8px}
      .menu small{margin-left:auto;font-size:11px;opacity:.6}`;
    const chev = `<svg viewBox="0 0 9 13"><path d="M1.5 5 4.5 2l3 3M1.5 8l3 3 3-3" fill="none" stroke="${T}" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/></svg>`;
    const row = `<div class="band"><div class="sb"></div><div class="gap"></div><div class="card">
        <div class="l"><div class="t">Style</div>
          <div class="h"><b>Per app</b> — picks the tone from the app you're dictating into:<br>email Formal · chat Casual · code and terminals Plain · others Light.<br>The rules live in the console, shared with the Linux app.</div></div>
        <div class="r"><div class="pop" role="button" aria-haspopup="menu">Per app${chev}</div><span class="ln">Edit Tone per app ↗</span></div>
      </div></div>`;
    const chip = (y) => `<span class="chip" style="left:305px;top:${y}px"><svg width="11" height="11" viewBox="0 0 20 20"><path d="M10 3.5l1.7 4.6 4.6 1.7-4.6 1.7L10 16.1l-1.7-4.6L3.7 9.8l4.6-1.7L10 3.5Z" fill="none" stroke="${m.ink}" stroke-width="1.6" stroke-linejoin="round"/></svg>Clean up · Per app</span>`;
    const menu = `<div class="menu" style="left:596px;top:${top / 2 + 13}px" role="menu">
        <div class="on"><span class="ck">✓</span>Per app<small>rules in the console</small></div><hr>
        <div>Light<small>today's style</small></div><div>Standard</div><div>Formal</div><div>Casual</div><div>Plain<small>no text model</small></div></div>`;
    const crop = (y0, y1, img = src) => `<div style="height:${(y1 - y0) / 2}px;overflow:hidden;width:840px"><img class="sl" style="margin-top:-${y0 / 2}px" src="data:image/png;base64,${img}"></div>`;
    // chip overlay: hide the old chip first (paint the card colour over it), then draw the new one
    const page = (withMenu) => `<style>${css}</style><div style="position:relative;width:840px">${crop(0, top)}
        <div style="position:absolute;left:304px;top:182px;width:125px;height:24px;background:${m.hdr}"></div>${chip(183)}
        ${row}${crop(bot, m.h)}${withMenu ? menu : ""}</div>`;
    const shots = {};
    for (const [k, html] of [["new", page(false)], ["menu", page(true)]]) {
      await p.setContent(html);
      await p.evaluate(() => document.fonts.ready);
      await p.waitForTimeout(300);
      const h = await p.evaluate(() => document.body.scrollHeight);
      await p.setViewportSize({ width: 840, height: h });
      shots[k] = (await p.screenshot()).toString("base64");
      fs.writeFileSync(path.join(OUT, `src/p73-5-mac-${k}-${theme}.png`), Buffer.from(shots[k], "base64"));
      await p.setViewportSize({ width: 840, height: 900 });
    }
    // sheet: CURRENT | NEW | NEW (menu open), then a zoom on the Clean up group
    const bg = dark ? "#05080d" : "#0f172a";
    const s = await b.newPage({ viewport: { width: 1200, height: 800 } });
    // full: the whole window at 840 px; zoom (clip = [y0, y1] in pt): the Clean up group at 2× (1680 px image), sidebar cut off
    const col = (lab, img, blue, clip) => clip
      ? `<div><div style="margin:0 0 10px;font-size:24px;${blue ? "color:#93c5fd" : ""}">${lab}</div><div style="height:${(clip[1] - clip[0]) * 1.6}px;width:${(840 - 210) * 1.6}px;overflow:hidden;border-radius:8px;border:1px solid #334155"><img style="display:block;width:${840 * 1.6}px;margin-top:-${clip[0] * 1.6}px;margin-left:-${210 * 1.6}px" src="data:image/png;base64,${img}"></div></div>`
      : `<div><div style="margin:0 0 10px;font-size:24px;${blue ? "color:#93c5fd" : ""}">${lab}</div><div style="border-radius:8px;border:1px solid #334155;width:840px"><img style="display:block;width:840px" src="data:image/png;base64,${img}"></div></div>`;
    const note = `${theme} · Whisper Dictate 0.1.0 Settings window (840×860 pt, 2×) · CURRENT = the installed app's own render (--render-p58, its [sample] state: no text model, Accessibility off) · NEW = that render with only the Style row and the header chip redrawn (HTML; Inter stands in for SF Pro, colours sampled from the render)`;
    for (const [suffix, clip] of [["", null], ["-zoom", [175, 505]]]) {
      await s.setContent(`<body style="margin:0;background:${bg};font:600 22px system-ui;color:#fff;padding:24px;width:max-content">
        <div style="font-size:34px;margin-bottom:6px">#73 · 73-5 — Mac Settings → Clean up: Style “Per app” + Edit Tone per app ↗${suffix ? " — zoom" : ""}</div>
        <div style="font:400 17px system-ui;color:#cbd5e1;margin-bottom:18px;max-width:2600px">${note}</div>
        <div style="display:flex;gap:30px;align-items:flex-start;${suffix ? "flex-direction:column" : ""}">${col("CURRENT · Style = Light / Standard / Formal (segmented)", src, false, clip)}${col("NEW · Style pop-up set to Per app, rules summary + link", shots.new, true, clip)}${col("NEW · the pop-up open (Casual and Plain added)", shots.menu, true, clip)}</div></body>`);
      await s.evaluate(() => Promise.all([...document.images].map((i) => i.decode())));
      const sw = await s.evaluate(() => document.body.scrollWidth);
      await s.setViewportSize({ width: sw, height: 800 });
      const file = `p73-5-mac-settings-style${suffix}-${theme}.png`;
      await s.screenshot({ path: path.join(OUT, file), fullPage: true });
      console.log("wrote", file);
    }
    await s.close();
    await p.close();
  }
  await b.close();
})();
