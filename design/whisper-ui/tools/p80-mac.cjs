/**
 * #80 P5 Meet and Teams — the Mac app (80-1..80-6). CURRENT = the installed app's own offscreen renders (--render-ui 55b
 * pill / 55d first run, --render-p58 58a Permissions / Recording / General / Clean up, --render-p75 75b menu, --render-p76
 * 76b pill), copied to review-out/p80/src/. The approved-but-not-built #77 sidebar (a Server page after General) is drawn
 * onto both sides so the base matches decisions.md. NEW = the same pill / menu / window with only the named part drawn
 * in HTML (Inter stands in for SF Pro; colours sampled from the renders; sidebar icons cut from the renders).
 * [sample] data: Microsoft Teams / Google Chrome are generic app names; "Q4 launch sync", "Design review", Groq,
 * the transcript words and timings are invented. No real meeting, person or calendar.
 *   APP_URL=http://<preview IP>:5174 tools/run.sh p80-mac.cjs        (THEME=light|dark · ONLY=1,2,…)
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const path = require("path");
const L = require("./p75-maclib.cjs");
const ROOT = path.resolve(__dirname, "..");
const OUT = path.join(ROOT, "review-out/p80");
const SRC = path.join(OUT, "src");
const APP = process.env.APP_URL || "http://host.docker.internal:5180";
const THEMES = process.env.THEME ? [process.env.THEME] : ["light", "dark"];
const ONLY = (process.env.ONLY || "").split(",").filter(Boolean);
const want = (id) => !ONLY.length || ONLY.includes(id);

async function sample(p, b64) {
  await p.setContent(`<img id="s" src="data:image/png;base64,${b64}">`);
  return p.evaluate(async () => {
    const img = document.getElementById("s"); await img.decode();
    const c = document.createElement("canvas"); c.width = img.naturalWidth; c.height = img.naturalHeight;
    const g = c.getContext("2d"); g.drawImage(img, 0, 0);
    const hex = (x, y) => "#" + [...g.getImageData(x, y, 1, 1).data.slice(0, 3)].map((v) => v.toString(16).padStart(2, "0")).join("");
    return { side: hex(100, 1000), page: hex(1100, 1300), card: hex(1300, 600), sel: hex(300, 95), field: hex(1550, 700) };
  });
}

(async () => {
  const F = await L.loadFonts(APP);
  const b = await chromium.launch({ args: ["--disable-dev-shm-usage"] });
  for (const theme of THEMES) {
    const dark = theme === "dark";
    const p = await b.newPage({ viewport: { width: 1200, height: 900 }, deviceScaleFactor: 2 });
    const GEN = L.b64f(SRC, `58a-full-general-${theme}.png`);
    const CLN = L.b64f(SRC, `58a-full-cleanup-${theme}.png`);
    const PRM = L.b64f(SRC, `58a-full-permissions-${theme}.png`);
    const REC = L.b64f(SRC, `58a-full-recording-${theme}.png`);
    const FR = L.b64f(SRC, `55d-permissions-1-fresh-${theme}.png`);
    const MENU = L.b64f(SRC, `75b-menu-${theme}.png`);
    const PILL = L.b64f(SRC, `55b-pill-${theme}.png`);
    const PV = L.b64f(SRC, `76b-pill-03-settled-vs-changing-${theme}.png`);
    const K = await sample(p, GEN);
    const [listen] = await L.pillBoxes(p, { "55b": PILL }, [L.cell("55b", 0, 0)]);
    const C = L.colours(theme, listen);
    const G = dark ? "#30d158" : "#1a7f37";
    const T = C.T, T2 = C.T2, T3 = C.T3;
    const BTN = dark ? "rgba(255,255,255,.12)" : "rgba(0,0,0,.065)";
    const MBG = dark ? "#2a2a2c" : "#f7f7f8";
    const OTH = dark ? "#64A8FF" : "#0A6CFF";
    const REDDOT = "#e5484d";

    const CSS = L.css(F, C) + `
      .win,.menu,.pp,.nb,.alert,.mbar{font-family:I,system-ui;font-weight:400;color:${T};letter-spacing:0;-webkit-font-smoothing:antialiased}
      .win{position:relative;width:840px;background:${K.page};overflow:hidden;border-radius:10px;box-shadow:0 0 0 1px ${C.rim}}
      .side{position:absolute;left:0;top:0;bottom:0;width:201px;background:${K.side};border-right:1px solid ${C.sep};z-index:2}
      .si{position:absolute;left:10px;width:180px;height:30px;border-radius:6px;display:flex;align-items:center;gap:8px;padding-left:8px;font-size:13.5px;color:${T}}
      .si.on{background:${K.sel};color:#fff}
      .si .ic{width:20px;height:20px;border-radius:5px;flex:none;background-repeat:no-repeat}
      .ver{position:absolute;left:18px;bottom:12px;font-size:11px;color:${T2}}
      .band{width:639px;margin-left:201px;background-repeat:no-repeat}
      .mainh{margin-left:201px;width:639px;padding:0 22.5px 0 22.5px;box-sizing:border-box}
      .sec{display:flex;align-items:center;font-size:13.5px;font-weight:700;margin:14px 4px 9px 4px;height:22px}
      .grp{background:${K.card};border-radius:10px;box-shadow:inset 0 0 0 1px ${dark ? "rgba(255,255,255,.09)" : "rgba(0,0,0,.05)"};overflow:hidden}
      .row{display:flex;gap:12px;align-items:center;padding:9px 11px;min-height:50px;border-top:1px solid ${C.sep};font-size:13px;color:${T}}
      .row:first-child{border-top:0}
      .row .l{flex:1;min-width:0}
      .row .l b{display:block;font-weight:500;font-size:13.5px}
      .row .l small{display:block;font-size:11.5px;line-height:15px;color:${T2};margin-top:2px}
      .row .rt{flex:none;display:flex;gap:8px;align-items:center;justify-content:flex-end}
      .pic{width:30px;height:30px;border-radius:7px;flex:none;display:flex;align-items:center;justify-content:center}
      .ok{color:${G};font-size:13px;font-weight:500;white-space:nowrap} .amb{color:${C.AMB};font-size:13px;font-weight:500;white-space:nowrap} .nn{color:${T2};font-size:13px;white-space:nowrap}
      .mb{height:22px;padding:0 10px;border-radius:6px;background:${BTN};font-size:13px;display:inline-flex;align-items:center;gap:5px;color:${T};white-space:nowrap;box-shadow:${dark ? "inset 0 .5px 0 rgba(255,255,255,.12)" : "0 .5px 1px rgba(0,0,0,.12)"}}
      .mb.pri{background:${C.ACC};color:#fff}
      .sw{width:38px;height:22px;border-radius:11px;background:${C.ACC};position:relative;display:inline-block;flex:none}
      .sw i{position:absolute;right:2px;top:2px;width:18px;height:18px;border-radius:9px;background:#fff;box-shadow:0 1px 2px rgba(0,0,0,.2)}
      .sw.off{background:${dark ? "rgba(255,255,255,.18)" : "rgba(0,0,0,.12)"}} .sw.off i{right:auto;left:2px}
      .pop{height:24px;padding:0 6px 0 9px;border-radius:6px;background:${dark ? "rgba(255,255,255,.1)" : "#fff"};box-shadow:${dark ? "inset 0 .5px 0 rgba(255,255,255,.12)" : "0 0 0 .5px rgba(0,0,0,.15),0 .5px 1.5px rgba(0,0,0,.12)"};display:inline-flex;align-items:center;gap:8px;font-size:13px;white-space:nowrap}
      .pop:after{content:"⌃⌄";font-size:9px;letter-spacing:-1px;writing-mode:vertical-lr;color:${T2};line-height:6px}
      .appr{display:flex;align-items:center;gap:10px;padding:6px 11px;border-top:1px solid ${C.sep};font-size:13px;min-height:36px}
      .appr:first-child{border-top:0}
      .appr small{color:${T2};font-size:11.5px;margin-left:4px}
      .appr .sw{margin-left:auto}
      .ai{width:20px;height:20px;border-radius:5px;flex:none;display:flex;align-items:center;justify-content:center;font:700 10px I;color:#fff}
      .foot{display:flex;gap:9px;align-items:center;font-size:12px;color:${T2};margin:16px 6px 0 6px}
      .note{font:400 15px system-ui;color:#cbd5e1;max-width:2300px}
      .lab{font:600 19px system-ui;margin:0 0 10px;color:#fff}
      .lab.n{color:#93c5fd}
      .tile{border-radius:8px;overflow:hidden;width:max-content;box-shadow:0 0 0 1px #334155}
      .desk{background:${dark ? "#1b2333" : "#c9d6ea"};padding:0 0 26px;border-radius:10px;overflow:hidden;position:relative}
      .mbar{height:26px;background:${dark ? "rgba(30,30,32,.85)" : "rgba(246,246,246,.85)"};display:flex;align-items:center;justify-content:flex-end;gap:14px;padding:0 14px;font-size:13px;color:${T}}
      .mbar .me{display:inline-flex;align-items:center;gap:5px;padding:2px 6px;border-radius:5px}
      .mbar .me.on{background:${dark ? "rgba(255,255,255,.18)" : "rgba(0,0,0,.1)"}}
      .mbar .rec{color:${REDDOT};font-weight:600;font-variant-numeric:tabular-nums}
      /* the prompt panel (80-1 A) */
      .pp{position:relative;width:340px;border-radius:18px;background:${C.BG};box-shadow:inset 0 0 0 1px ${C.rim},0 10px 28px rgba(0,0,0,${dark ? ".5" : ".18"});padding:12px 12px 12px 14px;overflow:hidden}
      .pp .hd{display:flex;gap:11px;align-items:center}
      .pp .hd .tt{font-size:14px;font-weight:600;color:${T}} .pp .hd .sb{font-size:11.5px;color:${T2};margin-top:1px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:270px}
      .pp .ln{display:flex;gap:6px;align-items:flex-start;font-size:11.5px;line-height:15px;color:${T2};margin:9px 0 0 1px}
      .pp .ln.cl{color:${T};background:${dark ? "rgba(255,179,64,.12)" : "rgba(178,80,0,.08)"};border-radius:9px;padding:6px 9px;margin-left:0}
      .pp .bb{display:flex;gap:6px;justify-content:flex-end;align-items:center;margin-top:11px}
      .pp .bb .more{width:30px;padding:0;justify-content:center}
      .pp .body{font-size:12px;line-height:17px;color:${T};margin-top:9px}
      .pp .body p{margin:0 0 7px}
      .pp .bar{left:16px;bottom:4px}
      .appic{width:34px;height:34px;border-radius:8px;flex:none;display:flex;align-items:center;justify-content:center}
      .dotr{width:8px;height:8px;border-radius:4px;background:${REDDOT};display:inline-block}
      .bt.pri .dotr{background:#fff}
      /* notification (80-1 B) */
      .nb{width:344px;border-radius:16px;background:${dark ? "rgba(52,52,56,.92)" : "rgba(246,246,248,.92)"};box-shadow:0 0 0 .5px ${C.rim},0 8px 24px rgba(0,0,0,${dark ? ".5" : ".18"});padding:11px 12px;display:flex;gap:10px;position:relative}
      .nb .ap{font-size:11px;color:${T2};display:flex;justify-content:space-between}
      .nb b{display:block;font-size:13px;font-weight:600;margin-top:1px} .nb span.m{display:block;font-size:12.5px;line-height:16px;color:${T}}
      .nb .acts{position:absolute;right:-118px;top:0;width:108px;border-radius:12px;background:${dark ? "rgba(52,52,56,.95)" : "rgba(246,246,248,.95)"};box-shadow:0 0 0 .5px ${C.rim},0 8px 20px rgba(0,0,0,.18);overflow:hidden}
      .nb .acts div{height:34px;display:flex;align-items:center;justify-content:center;font-size:13px;border-top:1px solid ${C.sep}} .nb .acts div:first-child{border-top:0}
      /* menu facsimile */
      .menu{width:300px;border-radius:10px;background:${MBG};box-shadow:0 0 0 1px ${C.rim},0 10px 30px rgba(0,0,0,${dark ? ".5" : ".18"});padding:5px 0;font-size:13px;color:${T}}
      .mi{display:flex;align-items:center;height:22px;padding:0 14px 0 21px;position:relative;white-space:nowrap}
      .mi.d{color:${T3}} .mi kbd{margin-left:auto;font:400 12px I;color:${T2}} .mi.d kbd{color:${T3}}
      .mi.hd{color:${T2};padding-left:14px}
      .mi.hl{background:${C.ACC};color:#fff;margin:0 5px;border-radius:5px;padding-left:16px} .mi.hl kbd{color:#fff}
      .mi .ck{position:absolute;left:7px;font-size:11px}
      .mi.new{font-weight:500}
      .ms{height:1px;background:${C.sep};margin:5px 10px}
      .msub{font-size:11px;color:${T2};padding:0 14px 3px 14px;line-height:14px}
      /* alert (80-2 B) */
      .alert{width:400px;border-radius:12px;background:${dark ? "#2c2c2e" : "#ececec"};box-shadow:0 0 0 1px ${C.rim},0 18px 50px rgba(0,0,0,${dark ? ".6" : ".28"});padding:18px 20px 16px 20px}
      .alert h3{margin:10px 0 6px;font-size:13px;font-weight:700}
      .alert p{margin:0 0 8px;font-size:11.5px;line-height:15px}
      .alert .bts2{display:flex;gap:8px;justify-content:flex-end;margin-top:14px}
      .alert .bts2 .mb{height:24px;padding:0 14px}
      /* call pill extras (80-3) */
      .flagb{width:30px;height:30px;border-radius:15px;background:${C.BTN};border:1px solid ${C.rim};display:flex;align-items:center;justify-content:center;flex:none}
      .pc.two{height:94px;flex-wrap:wrap;align-content:flex-end;padding-bottom:10px;border-radius:26px}
      .pvl{position:absolute;left:18px;right:18px;top:11px;font-size:13px;line-height:17px;color:${T}}
      .pvl div{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
      .pvl i{font-style:normal;color:${T3}} .pvl em{font-style:normal;font-weight:600;color:${T2};font-size:11.5px;margin-right:4px}
      .pvl.dim, .pvl.dim i, .pvl.dim em{color:${T3}}
      .pc .row2{display:flex;align-items:center;gap:12px;width:100%}
    `;
    const page = (title, note, body) => `<style>${CSS}</style><body style="margin:0;background:${C.page};font:600 22px system-ui;color:#fff;padding:24px;width:max-content">
      <div style="font-size:30px;margin-bottom:6px">${title}</div><div class="note" style="margin-bottom:18px">${note}</div>${body}</body>`;
    const col = (lab, inner, n) => `<div><div class="lab${n ? " n" : ""}">${lab}</div>${inner}</div>`;
    const flex = (...c) => `<div style="display:flex;gap:30px;align-items:flex-start;flex-wrap:wrap;max-width:3800px">${c.join("")}</div>`;
    const grid = (n, cells) => `<div style="display:grid;grid-template-columns:repeat(${n},max-content);gap:24px 30px">${cells.join("")}</div>`;
    /** A crop of a render (image px), shown at 1 pt = 2 px. */
    const cropN = (b64, W, x, y, w, h) => `<div class="tile" style="width:${w / 2}px;height:${h / 2}px;background:url(data:image/png;base64,${b64}) no-repeat;background-size:${W / 2}px auto;background-position:-${x / 2}px -${y / 2}px"></div>`;
    const cropBare = (b64, W, x, y, w, h) => `<div style="width:${w / 2}px;height:${h / 2}px;background:url(data:image/png;base64,${b64}) no-repeat;background-size:${W / 2}px auto;background-position:-${x / 2}px -${y / 2}px"></div>`;
    const pillCrop = (url) => `<div class="crop" style="width:340px;height:75px"><img src="${url}" style="width:340px;left:0;top:0"></div>`;

    // ------------------------------------------------------------ glyphs
    const vid = (s = 18, c = "#fff") => `<svg width="${s}" height="${s}" viewBox="0 0 24 24"><rect x="3" y="6.5" width="12.5" height="11" rx="2.5" fill="none" stroke="${c}" stroke-width="2.2"/><path d="m15.5 10.5 5-3v9l-5-3" fill="none" stroke="${c}" stroke-width="2.2" stroke-linejoin="round"/></svg>`;
    const meetApp = (s = 34) => `<span class="appic" style="width:${s}px;height:${s}px;background:linear-gradient(#6b6fe0,#4b4fc4)">${vid(s * 0.55)}</span>`;
    const browserApp = (s = 34) => `<span class="appic" style="width:${s}px;height:${s}px;background:linear-gradient(#5aa0f0,#2f74d0)"><svg width="${s * 0.58}" height="${s * 0.58}" viewBox="0 0 24 24"><circle cx="12" cy="12" r="8.5" fill="none" stroke="#fff" stroke-width="2"/><path d="M3.5 12h17M12 3.5c2.6 2.6 2.6 14.4 0 17M12 3.5c-2.6 2.6-2.6 14.4 0 17" fill="none" stroke="#fff" stroke-width="1.8"/></svg></span>`;
    const appIcon = (s = 34) => `<span style="width:${s}px;height:${s}px;border-radius:${s * 0.23}px;flex:none;display:inline-block;background-image:url(data:image/png;base64,${FR});background-size:${s * 11.07}px auto;background-position:-${s * 0.358}px -${s * 0.358}px"></span>`;
    const info = `<svg width="12" height="12" viewBox="0 0 24 24" style="flex:none;margin-top:1.5px"><circle cx="12" cy="12" r="9.5" fill="none" stroke="${T2}" stroke-width="2"/><path d="M12 11v6" stroke="${T2}" stroke-width="2.2" stroke-linecap="round"/><circle cx="12" cy="7.6" r="1.3" fill="${T2}"/></svg>`;
    const flag = `<svg width="14" height="14" viewBox="0 0 24 24"><path d="M5 21V4h11l-2 4 2 4H5" fill="none" stroke="${T}" stroke-width="2.2" stroke-linejoin="round"/></svg>`;
    const callBars = (lvY = [0.4, 0.8, 0.55], lvO = [0.7, 1, 0.5], dimO) => `<svg width="30" height="26" viewBox="0 0 30 26">${lvY.map((h, i) => `<rect x="${2 + i * 4.5}" y="${13 - 11 * h}" width="2.6" height="${22 * h}" rx="1.3" fill="${T}"/>`).join("")}${lvO.map((h, i) => `<rect x="${17 + i * 4.5}" y="${13 - 11 * h}" width="2.6" height="${22 * h}" rx="1.3" fill="${dimO ? C.AMB : OTH}" ${dimO ? 'opacity=".9"' : ""}/>`).join("")}</svg>`;
    const meter = (v, c) => `<span style="display:inline-block;width:22px;height:4px;border-radius:2px;background:${dark ? "rgba(255,255,255,.14)" : "rgba(0,0,0,.1)"};vertical-align:1px;margin:0 2px 0 3px;position:relative;overflow:hidden"><i style="position:absolute;left:0;top:0;bottom:0;width:${v * 100}%;background:${c}"></i></span>`;
    const tri = (c = C.AMB) => `<svg width="12" height="12" viewBox="0 0 24 24" style="flex:none;margin-top:1px"><path d="M12 3.5 21.5 20h-19z" fill="none" stroke="${c}" stroke-width="2.2" stroke-linejoin="round"/><path d="M12 10v4.5" stroke="${c}" stroke-width="2.2" stroke-linecap="round"/><circle cx="12" cy="17.2" r="1.2" fill="${c}"/></svg>`;

    // ------------------------------------------------------------ Settings window: drawn sidebar (#77 Server included) + render bands
    const ICON_Y = { general: 110, shortcuts: 174, language: 238, cleanup: 302, recording: 366, paste: 430, permissions: 494 };
    const iconCss = (k) => `background-image:url(data:image/png;base64,${k === "cleanup" ? GEN : CLN});background-size:840px auto;background-position:-18px -${ICON_Y[k] / 2 - 10}px`;
    const serverIcon = () => `<span style="width:20px;height:20px;border-radius:5px;flex:none;display:inline-flex;align-items:center;justify-content:center;background:linear-gradient(#38c0d4,#1597ae)"><svg width="13.6" height="13.6" viewBox="0 0 24 24"><rect x="4" y="4" width="16" height="6.5" rx="1.6" fill="none" stroke="#fff" stroke-width="2.2"/><rect x="4" y="13.5" width="16" height="6.5" rx="1.6" fill="none" stroke="#fff" stroke-width="2.2"/><circle cx="8" cy="7.25" r="1.3" fill="#fff"/><circle cx="8" cy="16.75" r="1.3" fill="#fff"/></svg></span>`;
    const callsIcon = () => `<span style="width:20px;height:20px;border-radius:5px;flex:none;display:inline-flex;align-items:center;justify-content:center;background:linear-gradient(#3ccf6e,#22a653)">${vid(13.5)}</span>`;
    const sidebar = (sel, withCalls, newMark) => {
      const items = [["general", "General"], ["server", "Server"], ["shortcuts", "Shortcuts"], ["language", "Language &amp; Model"], ["cleanup", "Clean up"], ["recording", "Recording"], ...(withCalls ? [["calls", "Calls"]] : []), ["paste", "Paste"], ["permissions", "Permissions"]];
      return `<div class="side">${items.map(([k, t], i) => `<div class="si${k === sel ? " on" : ""}" style="top:${40 + i * 32}px">${k === "server" ? serverIcon() : k === "calls" ? callsIcon() : `<span class="ic" style="${iconCss(k)}"></span>`}${t}${k === "permissions" ? `<span style="margin-left:auto;margin-right:8px;width:16px;height:16px;border-radius:8px;background:${C.AMB};color:#fff;font:700 11px I;display:flex;align-items:center;justify-content:center">!</span>` : ""}${k === "calls" && newMark ? "" : ""}</div>`).join("")}<div class="ver">Whisper Dictate 0.1.0</div></div>`;
    };
    const band = (b64, y0, y1) => `<div class="band" style="height:${(y1 - y0) / 2}px;background-image:url(data:image/png;base64,${b64});background-size:840px auto;background-position:-201px -${y0 / 2}px"></div>`;
    const win = (sel, withCalls, inner, h = 720) => `<div class="win" style="min-height:${h}px">${sidebar(sel, withCalls)}${inner}</div>`;
    /** A render page with its own title replaced (the Calls page reuses Recording's title band). */
    const titleBand = (b64, title) => `<div style="position:relative">${band(b64, 0, 500)}<div style="position:absolute;left:223.5px;top:20px;width:400px;height:30px;background:${K.page}"></div><div style="position:absolute;left:223.5px;top:19px;font:700 17px I;color:${T}">${title}</div></div>`;
    const sec = (t) => `<div class="sec">${t}</div>`;
    const grp = (...r) => `<div class="grp">${r.join("")}</div>`;
    const row = (t, s, r, ico = "") => `<div class="row">${ico}<div class="l"><b>${t}</b>${s ? `<small>${s}</small>` : ""}</div>${r != null ? `<div class="rt">${r}</div>` : ""}</div>`;
    const pic = (bg, svg) => `<span class="pic" style="background:${bg}">${svg}</span>`;
    const sw = (on = true) => `<span class="sw${on ? "" : " off"}"><i></i></span>`;
    const mb = (t, cls = "") => `<span class="mb ${cls}">${t}</span>`;
    const pop = (t) => `<span class="pop">${t}</span>`;
    const notes = (what, win) => `${theme} · Whisper Dictate (2×) · CURRENT = the installed app's own render (${what})${win ? " with the approved #77 sidebar (Server after General) drawn on both sides" : ""} · NEW = only the named part drawn (Inter for SF Pro; colours from the renders) · [sample] apps, meeting titles, words and timings`;

    // ------------------------------------------------------------ the call prompt (80-1 A) and its parts
    const prompt = (o = {}) => `<div class="pp">
      <div class="hd">${o.icon || meetApp()}<div style="min-width:0"><div class="tt">${o.title || "Record this call?"}</div><div class="sb">${o.sub || "Microsoft Teams · Q4 launch sync · 10:00–10:45"}</div></div></div>
      ${o.body || ""}
      ${o.cloud ? `<div class="ln cl">${L.glyph("cloud", C)}<span>Groq (cloud) transcribes it — the call audio leaves this Mac.</span></div>` : ""}
      ${o.noReminder ? "" : `<div class="ln">${info}<span>${o.reminder || "Let everyone know you're recording."}</span></div>`}
      <div class="bb">${o.buttons || `<span class="bt more">⋯</span><span class="bt">Not now</span><span class="bt pri"><span class="dotr"></span>Record</span>`}</div>
      ${o.drain != null ? `<span class="bar" style="width:${300 * o.drain}px;background:${T3}"></span>` : ""}</div>`;
    const PROMPT = prompt({ drain: 0.62 });
    const mbar = (badge, recTime) => `<div class="mbar"><span style="color:${T2}">Tue 10 Nov 10:02</span><span class="me on" style="position:relative"><svg width="16" height="14" viewBox="0 0 30 26">${[0.35, 0.7, 1, 0.6, 0.3].map((h, i) => `<rect x="${3 + i * 5.5}" y="${13 - 11 * h}" width="3" height="${22 * h}" rx="1.5" fill="${T}"/>`).join("")}</svg>${recTime ? `<span class="rec">● ${recTime}</span>` : ""}${badge ? `<span style="position:absolute;right:2px;top:1px;width:7px;height:7px;border-radius:4px;background:${REDDOT}"></span>` : ""}</span><span style="color:${T2}">⌕</span></div>`;
    const desk = (inner, w = 420, h) => `<div class="desk tile" style="width:${w}px${h ? `;height:${h}px` : ""}">${mbar()}<div style="display:flex;justify-content:flex-end;padding:8px 12px 0">${inner}</div></div>`;
    const deskB = (inner, w, barArgs = []) => `<div class="desk tile" style="width:${w}px">${mbar(...barArgs)}<div style="display:flex;justify-content:flex-end;padding:4px 12px 0">${inner}</div></div>`;
    // today's idle menu, cut from the render (image px on 2724 × 558)
    const curMenu = cropBare(MENU, 2724, 30, 70, 532, 380);

    // ================================================================= 80-1 "Record this call?" prompt (pick one) + states
    if (want("1")) {
      const optB = `<div class="desk tile" style="width:500px;padding-bottom:30px">${mbar()}<div style="padding:10px 140px 0 14px;display:flex;justify-content:flex-end"><div class="nb">${appIcon(32)}<div style="flex:1;min-width:0"><div class="ap"><span>WHISPER DICTATE</span><span>now</span></div><b>Record this call?</b><span class="m">Microsoft Teams is using the microphone · Q4 launch sync. Let everyone know you're recording.</span></div><div class="acts"><div style="font-weight:600;color:${C.ACC}">Record</div><div>Not now</div><div>Never for Teams</div></div></div></div></div>`;
      const menuC = `<div class="menu"><div class="mi hd">Whisper Dictate · Idle</div><div class="mi new"><span class="dotr" style="position:absolute;left:8px"></span>Record This Call — Teams</div><div class="msub" style="padding-left:21px">Q4 launch sync · let everyone know</div><div class="mi">Not This Call</div><div class="ms"></div><div class="mi">Start Dictation<kbd>⌃⌥D</kbd></div><div class="mi">Translate into English<kbd>⌃⌥T</kbd></div><div class="mi d">…</div></div>`;
      const optC = deskB(menuC, 420, [true]);
      await L.shoot(p, page("#80 · 80-1 — “Record this call?” when a meeting app uses the microphone (pick one)", notes("--render-p75 menu, idle") + " · the prompt appears after Teams has used the mic for 8 s; nothing records until you press Record",
        flex(col("CURRENT · nothing asks; no call recording", `<div class="tile" style="padding:10px;background:${dark ? "#1b2333" : "#c9d6ea"}">${curMenu}</div>`),
          col("A (recommended) · a panel under the menu-bar icon, in the pill's style", desk(PROMPT, 420, 250), 1),
          col("B · a macOS notification with actions (needs Notifications permission)", optB, 1),
          col("C · a red dot on the icon + a top menu item only (quietest)", optC, 1))),
        path.join(OUT, `p80-1-mac-prompt-options-${theme}.png`));
      const moreMenu = `<div class="menu" style="position:absolute;left:44px;top:120px;width:236px;z-index:3"><div class="mi">Not This Call</div><div class="mi">Never for Microsoft Teams</div><div class="ms"></div><div class="mi">Calls Settings…</div></div>`;
      const ST = [
        ["1 · Teams, matched to a calendar event (title + time)", prompt({ drain: 0.62 })],
        ["2 · Google Meet in a browser, matched (browser + Meet link)", prompt({ icon: browserApp(), sub: "Google Meet in Chrome · Design review · 10:30–11:00", drain: 0.4 })],
        ["3 · A browser with no event: it says what it knows", prompt({ icon: browserApp(), title: "Record this call?", sub: "Google Chrome is using the microphone", drain: 0.8 })],
        ["4 · ⋯ opened: Not this call · Never for Microsoft Teams · Settings", `<div style="position:relative;height:230px">${prompt({ drain: 0.5 })}${moreMenu}</div>`],
        ["5 · Your default worker is a cloud one: the existing cloud note", prompt({ cloud: true, drain: 0.7 })],
        ["6 · First time ever: Record… opens the one-time notice (80-2)", prompt({ buttons: `<span class="bt more">⋯</span><span class="bt">Not now</span><span class="bt pri"><span class="dotr"></span>Record…</span>`, drain: 0.9 })],
        ["7 · Manual: menu → Record a Call (no app detected)", prompt({ icon: appIcon(34), title: "Record a call", sub: "Records your mic and everything this Mac plays", buttons: `<span class="bt">Cancel</span><span class="bt pri"><span class="dotr"></span>Record</span>` })],
      ];
      await L.shoot(p, page("#80 · 80-1 — prompt states (on A)", notes("--render-p75 menu") + " · the line under the buttons is the 30 s before it closes by itself (= Not now) · one prompt per mic session · never while dictating or recording",
        grid(3, ST.map(([l, h]) => col(l, `<div style="padding:4px">${h}</div>`, 1)))), path.join(OUT, `p80-1S-mac-prompt-states-${theme}.png`));
    }

    // ================================================================= 80-2 one-time consent (pick one)
    if (want("2")) {
      const consentBody = `<div class="body"><p><b>Before you record other people</b></p><p>Tell everyone on the call that you're recording and check they're OK with it. Rules differ by country and state — following them is up to you.</p><p style="color:${T2};font-size:11.5px">Whisper Dictate never joins the call or announces anything in it. Asked once: it counts on this Mac, the Linux app and the console.</p></div>`;
      const A = prompt({ body: consentBody, noReminder: true, buttons: `<span class="bt">Cancel</span><span class="bt pri"><span class="dotr"></span>I understand · Record</span>` });
      const Bw = `<div class="alert">${appIcon(52)}<h3>Before you record other people</h3><p>Tell everyone on the call that you're recording and check they're OK with it. Rules differ by country and state — following them is up to you.</p><p style="color:${T2}">Whisper Dictate never joins the call or announces anything in it. Asked once: it counts on this Mac, the Linux app and the console.</p><div class="bts2">${mb("Cancel")}${mb("I Understand", "pri")}</div></div>`;
      await L.shoot(p, page("#80 · 80-2 — the one-time recording notice (shared with P9 #79), then a reminder line on every prompt (pick one)", notes("--render-p75 menu") + " · wording is P9's #79 notice once the owner approves it there; nothing records before “I understand”",
        flex(col("CURRENT · no notice (the console's web recorder has none either until #79)", `<div class="tile" style="padding:10px;background:${dark ? "#1b2333" : "#c9d6ea"}">${curMenu}</div>`),
          col("A (recommended) · the prompt itself turns into the notice — one click records", desk(A, 420, 330), 1),
          col("B · a separate alert window, then Record again", `<div style="padding:10px">${Bw}</div>`, 1),
          col("After “I understand” · every prompt keeps one reminder line", desk(PROMPT, 420, 250), 1))),
        path.join(OUT, `p80-2-mac-consent-${theme}.png`));
    }

    // ================================================================= 80-3 recording in progress (pick one) + states
    if (want("3")) {
      const cp = (o) => `<div class="stage"><div class="pc${o.two ? " two" : ""}" style="padding-right:10px${o.w ? `;width:${o.w}px` : ""}">
        ${o.two ? `<div class="pvl${o.dim ? " dim" : ""}">${o.two}</div>` : ""}
        <div class="row2" style="${o.two ? "" : "display:contents"}"><span class="g">${o.glyph || callBars()}</span>
        <span class="tx"><span class="t${o.err ? " err" : ""}">${o.title}</span><span class="s"${o.subc ? ` style="color:${o.subc}"` : ""}>${o.sub}</span></span>
        ${o.btns != null ? `<span class="bts${o.btns.length > 1 ? " two" : ""}">${o.btns.map((x) => `<span class="bt${x.pri ? " pri" : ""}">${x.t}</span>`).join("")}</span>` : `<span class="flagb" title="Mark">${flag}</span><span class="stop"><i></i></span>`}</div>
        ${o.drain != null ? `<span class="bar" style="width:${260 * o.drain}px;background:${C.DRAIN}"></span>` : ""}</div></div>`;
      const sub = "Q4 launch sync · Teams";
      const live = `<div><em>Others</em>…so the checklist goes out on Friday, <i>and Sam takes</i></div><div><em>You</em>Sounds good. I'll book the <i>venue this…</i></div>`;
      const A1 = cp({ title: "12:04 · Call", sub });
      const A2 = cp({ title: "12:04 · Call", sub, two: live });
      const menuB = `<div class="menu" style="width:290px"><div class="mi hd">Recording call · 12:04</div><div class="msub">Teams · Q4 launch sync · You ▮▮▮ Others ▮▮</div><div class="mi">Add Mark</div><div class="mi">Stop Recording Call</div><div class="ms"></div><div class="mi d">Start Dictation<kbd>⌃⌥D</kbd></div></div>`;
      await L.shoot(p, page("#80 · 80-3 — while a call is recording: timer, You / Others levels, Mark, Stop, live words (pick one)", notes("--render-ui 55b and --render-p76 76b pills") + " · 300 pt like every pill; the live words reuse #76-1 A's two-line pill (approved); glyph = two level meters (dark You = your mic, blue Others = the meeting app)",
        flex(col("CURRENT · the pill only dictates (listening · and #76 live words)", `<div class="tile" style="padding:8px;background:${dark ? "#1b2333" : "#c9d6ea"}">${pillCrop(listen.url)}${cropBare(PV, 656, 0, 0, 656, 244)}</div>`),
          col("A (recommended) · the pill stays on screen while recording", `<div class="tile" style="padding:8px;background:${dark ? "#1b2333" : "#c9d6ea"}">${A1}${A2}</div>`, 1),
          col("B · only the menu bar: a red timer + the menu", deskB(menuB, 360, [false, "12:04"]), 1))),
        path.join(OUT, `p80-3-mac-recording-options-${theme}.png`));
      const ST = [
        ["Recording (live words off)", A1],
        ["Live words on (Settings → Calls)", A2],
        ["Live words paused — Home Assistant needs the GPU", cp({ title: "18:30 · Call", sub, two: `<div><em>Others</em>…let's move on, we can <i>catch up</i></div><div style="font-size:11.5px">live words paused · the recording goes on</div>`, dim: true })],
        ["Mark added (⚑ in the menu or the pill)", cp({ title: "24:13 · Mark 3 added", sub: "⚑ at 24:13 · Q4 launch sync" })],
        ["Your mic is quiet (You flat while Others talk)", cp({ glyph: callBars([0.06, 0.08, 0.06], [0.7, 1, 0.5]), title: "09:40 · Mic quiet", sub: `You${meter(0.04, C.AMB)} Others${meter(0.8, OTH)} check the mic`, subc: C.AMB })],
        ["Others silent ≥ 20 s — System Audio Recording missing", cp({ glyph: callBars([0.4, 0.8, 0.5], [0.08, 0.1, 0.08], true), title: "Others are silent", sub: "Allow System Audio Recording", btns: [{ t: "Fix", pri: true }] })],
        ["Teams left the mic for 30 s — ask (auto-stop after 2 min)", cp({ glyph: L.glyph("pause", C), title: "Call ended?", sub: "Teams left · stops in 1:30", btns: [{ t: "Keep" }, { t: "Stop", pri: true }], drain: 0.75 })],
        ["Stopped → uploading (the files stay until it's in)", cp({ glyph: L.glyph("spin", C, T), title: "Uploading the call…", sub: "38:38 · 52 % of 71 MB", btns: [] })],
        ["In the console — transcribing", cp({ glyph: L.glyph("doc", C, G), title: "Transcribing…", sub: "Q4 launch sync · ~2 min", btns: [{ t: "Open" }], drain: 0.6 })],
        ["Upload failed — kept on this Mac", cp({ glyph: L.glyph("alert", C), err: true, title: "Upload failed", sub: "Kept on this Mac", btns: [{ t: "Retry" }], drain: 0.6 })],
      ];
      await L.shoot(p, page("#80 · 80-3 — recording states (on A)", notes("--render-ui 55b pills") + " · the glyph is two level meters: dark bars = You (your mic), blue bars = Others (the meeting app) · the pill can be dragged aside; it never covers the meeting's own controls; × is not offered while recording (Stop is the only end)",
        grid(2, ST.map(([l, h]) => col(l, `<div class="tile" style="padding:6px;background:${dark ? "#1b2333" : "#c9d6ea"}">${h}</div>`, 1)))), path.join(OUT, `p80-3S-mac-recording-states-${theme}.png`));
    }

    // ================================================================= 80-4 menu
    if (want("4")) {
      const idle = `<div class="menu"><div class="mi hd">Whisper Dictate · Idle</div><div class="mi">Start Dictation<kbd>⌃⌥D</kbd></div><div class="mi">Translate into English<kbd>⌃⌥T</kbd></div><div class="mi">Edit Selection by Voice<kbd>⌃⌥E</kbd></div><div class="mi">Ask Assistant<kbd>⌃⌥A</kbd></div><div class="ms"></div><div class="mi new">Record a Call</div><div class="mi new"><span class="ck">✓</span>Ask to Record Calls</div><div class="ms"></div><div class="mi">Copy Last Transcript</div><div class="mi">Recent Dictations ›</div></div>`;
      const rec = `<div class="menu"><div class="mi hd"><span class="dotr" style="margin-right:6px"></span>Recording call · 12:04</div><div class="msub">Teams · Q4 launch sync</div><div class="mi">Add Mark</div><div class="mi"><span class="ck">✓</span>Show Live Words</div><div class="mi new">Stop Recording Call</div><div class="ms"></div><div class="mi d">Start Dictation<kbd>⌃⌥D</kbd></div><div class="mi d">Translate into English<kbd>⌃⌥T</kbd></div><div class="mi d">Edit Selection by Voice<kbd>⌃⌥E</kbd></div><div class="mi d">Ask Assistant<kbd>⌃⌥A</kbd></div><div class="ms"></div><div class="mi">Copy Last Transcript</div><div class="mi">Recent Dictations ›</div></div>`;
      const failed = `<div style="position:relative;width:560px;height:330px"><div class="menu" style="position:absolute;left:0;top:0"><div class="mi hd">Whisper Dictate · Idle</div><div class="mi">Start Dictation<kbd>⌃⌥D</kbd></div><div class="mi">Translate into English<kbd>⌃⌥T</kbd></div><div class="mi">Edit Selection by Voice<kbd>⌃⌥E</kbd></div><div class="mi">Ask Assistant<kbd>⌃⌥A</kbd></div><div class="ms"></div><div class="mi">Record a Call</div><div class="mi"><span class="ck">✓</span>Ask to Record Calls</div><div class="mi hl new">Calls Not Uploaded (1)<kbd>›</kbd></div><div class="ms"></div><div class="mi">Copy Last Transcript</div><div class="mi">Recent Dictations ›</div></div>
        <div class="menu" style="position:absolute;left:296px;top:172px;width:262px"><div class="mi hd">Q4 launch sync · 38 min · 71 MB</div><div class="mi">Retry Upload</div><div class="mi">Show in Finder</div><div class="ms"></div><div class="mi" style="color:${C.RED}">Delete Recording…</div></div></div>`;
      await L.shoot(p, page("#80 · 80-4 — menu: Record a Call, the detection switch, the recording state, calls not uploaded", notes("--render-p75 75b menu"),
        flex(col("CURRENT · idle", `<div class="tile" style="padding:10px;background:${dark ? "#1b2333" : "#c9d6ea"}">${curMenu}</div>`),
          col("NEW · idle: Record a Call + ✓ Ask to Record Calls", `<div style="padding:10px">${idle}</div>`, 1),
          col("NEW · recording: timer, event, Mark, Live words, Stop", `<div style="padding:10px">${rec}</div>`, 1),
          col("NEW · a call that didn't upload (survives a restart)", `<div style="padding:10px">${failed}</div>`, 1))),
        path.join(OUT, `p80-4-mac-menu-${theme}.png`));
    }

    // ================================================================= 80-5 Permissions: System Audio Recording + Calendars
    if (want("5")) {
      const sar = (st) => row("System Audio Recording", "To hear the other side of a call — only the meeting app's sound.", {
        ask: `<span class="nn">— Asked at your first call</span>`,
        ok: `<span class="ok">✓ Allowed</span>`,
        silent: `<span class="amb">⚠ Others were silent</span>${mb("Open System Settings")}`,
      }[st], pic("linear-gradient(#ff5e57,#e5484d)", `<svg width="18" height="18" viewBox="0 0 24 24"><path d="M4 9.5h3.5L12 5.5v13l-4.5-4H4z" fill="none" stroke="#fff" stroke-width="2" stroke-linejoin="round"/><path d="M15.5 9a4 4 0 0 1 0 6M18 6.5a7.5 7.5 0 0 1 0 11" fill="none" stroke="#fff" stroke-width="2" stroke-linecap="round"/></svg>`));
      const cal = (st) => row("Calendars", st === "off" ? "Optional · titles and attendees from Apple Calendar. Turn on in Calls." : "Titles and attendees from Apple Calendar for your call recordings.", {
        off: `<span class="nn">— Off</span>`,
        ok: `<span class="ok">✓ Allowed</span>`,
        denied: `<span class="amb">⚠ Not allowed</span>${mb("Open System Settings")}`,
      }[st], pic("linear-gradient(#fff,#f2f2f2);box-shadow:inset 0 0 0 .5px rgba(0,0,0,.15)", `<svg width="20" height="20" viewBox="0 0 24 24"><rect x="3.5" y="5" width="17" height="15.5" rx="2.5" fill="none" stroke="#e5484d" stroke-width="2"/><path d="M3.5 10h17" stroke="#e5484d" stroke-width="2"/><text x="12" y="18.3" font-size="7.5" text-anchor="middle" fill="#333" font-family="I" font-weight="700">11</text></svg>`));
      const newG = (s1, s2) => `<div class="mainh">${sec("For calls")}${grp(sar(s1), cal(s2))}</div>`;
      const cur = win("permissions", false, `${band(PRM, 0, 1440)}`);
      const nw = win("permissions", false, `${band(PRM, 0, 940)}${newG("ok", "ok")}${band(PRM, 940, 1100)}<div style="height:40px"></div>`, 900);
      await L.shoot(p, page("#80 · 80-5 — Settings → Permissions: System Audio Recording and Calendars", notes("--render-p58 Permissions", 1) + " · System Audio Recording has no silent check in macOS: a denial records silence, so “allowed” is inferred from the last call",
        flex(col("CURRENT · Microphone, Accessibility, Input Monitoring", `<div class="tile">${cur}</div>`), col("NEW · a “For calls” group: System Audio Recording + Calendars", `<div class="tile">${nw}</div>`, 1))),
        path.join(OUT, `p80-5-mac-permissions-${theme}.png`));
      const box = (r) => `<div class="tile" style="width:600px;background:${K.page};padding:0 3px 8px">${grp(r)}</div>`;
      const ST = [["System Audio · not asked yet (no call recorded)", sar("ask")], ["System Audio · allowed (the last call had Others sound)", sar("ok")], ["System Audio · Others were silent → the fix", sar("silent")],
        ["Calendars · Off (default)", cal("off")], ["Calendars · allowed", cal("ok")], ["Calendars · not allowed", cal("denied")]];
      await L.shoot(p, page("#80 · 80-5 — permission row states", notes("--render-p58 Permissions", 1) + " · the sidebar ! appears for ⚠ rows as today",
        grid(2, ST.map(([l, h]) => col(l, box(h), 1)))), path.join(OUT, `p80-5S-mac-permission-states-${theme}.png`));
    }

    // ================================================================= 80-6 Settings → Calls (pick one)
    if (want("6")) {
      const APPS = [["Zoom", "#2d8cff", "Z", true], ["Microsoft Teams", "#5b5fc7", "T", true], ["Webex", "#00a0d1", "W", true], ["FaceTime", "#34c759", "F", true], ["Slack", "#611f69", "S", true], ["Discord", "#5865f2", "D", true], ["WhatsApp", "#25d366", "W", false, "never — from a prompt"], ["Browsers", "#2f74d0", "◎", true, "Chrome, Edge, Safari, Firefox, Arc, Brave · for Meet and Teams on the web"]];
      const apps = `<div class="grp">${APPS.map(([n, c, l, on, s]) => `<div class="appr"><span class="ai" style="background:${c}">${l}</span>${n}${s ? `<small>${s}</small>` : ""}${sw(on)}</div>`).join("")}</div>`;
      const groups = sec("Record calls") + grp(
        row("Ask to record calls", "When a meeting app uses the mic for 8 s. Nothing records until you press Record.", sw(true)),
        row("Call audio", "What the other side is recorded from.", pop("Only the meeting app")),
        row("Live words", "Words in the pill during a call. Pause when Home Assistant needs the GPU.", sw(true)),
        row("When the call ends", "Asks after 30 s · stops by itself after 2 min.", null)) +
        sec("Meeting apps") + apps +
        sec("Calendar") + grp(row("Apple Calendar", "Adds the event title and attendees to a recording. Only the matched event leaves this Mac.", pop("Work")),
          row("Console calendars", "Microsoft 365, Google and calendar links are set up in the console.", `<span style="color:${C.ACC};font-size:12px">Open ↗</span>`));
      const pageA = win("calls", true, `${titleBand(REC, "Calls")}<div class="mainh">${groups}</div>${band(REC, 1100, 1190)}<div style="height:20px"></div>`, 1100);
      const pageB = win("recording", false, `${band(REC, 0, 1084)}<div class="mainh">${sec("Calls")}${grp(row("Ask to record calls", "When a meeting app uses the mic for 8 s.", sw(true)), row("Call audio", "", pop("Only the meeting app")), row("Live words", "", sw(true)), row("Meeting apps", "Zoom, Teams, Webex, FaceTime, Slack, Discord, browsers · WhatsApp never", mb("Edit…")), row("Apple Calendar", "", pop("Work")))}</div>${band(REC, 1100, 1190)}<div style="height:20px"></div>`, 1100);
      const cur = win("recording", false, band(REC, 0, 1440));
      await L.shoot(p, page("#80 · 80-6 — Settings: where call recording is set (pick one)", notes("--render-p58 Recording", 1) + " · same keys in dictate.conf as the Linux app (MEETING_DETECT, MEETING_APPS, MEETING_NEVER, MEETING_TAP, APPLE_CALENDAR)",
        flex(col("CURRENT · Recording (dictation only)", `<div class="tile">${cur}</div>`),
          col("A (recommended) · its own Calls page after Recording", `<div class="tile">${pageA}</div>`, 1),
          col("B · a Calls group at the end of Recording", `<div class="tile">${pageB}</div>`, 1))),
        path.join(OUT, `p80-6-mac-settings-calls-${theme}.png`));
    }
    await p.close();
  }
  await b.close();
})();
