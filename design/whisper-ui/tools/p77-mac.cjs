/**
 * #77 Remote server for Whisper Dictate — the Mac app (77-6..77-13). CURRENT = the installed app's own offscreen renders
 * (--render-ui 55a menu / 55b pill / 55d first-run, --render-p58 58a General / Clean up), copied to review-out/p77/src/.
 * NEW = the same window / pill / menu with only the named part redrawn in HTML: the sidebar icons, the status header card
 * and the app icon are cut from the renders; rows, fields and buttons are drawn to the renders' metrics (Settings window
 * 840 pt, sidebar 201 pt, groups 593 pt, row text 13 / 11 pt). Inter stands in for SF Pro; colours sampled from the renders.
 * [sample] data: gpu-laptop.local, 192.168.1.50, "Studio Mac", the fingerprint, key prefixes and timings are placeholders.
 *   APP_URL=http://<preview IP>:5174 tools/run.sh p77-mac.cjs        (THEME=light|dark · ONLY=6,7,…)
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const path = require("path");
const L = require("./p75-maclib.cjs");
const ROOT = path.resolve(__dirname, "..");
const OUT = path.join(ROOT, "review-out/p77");
const SRC = path.join(OUT, "src");
const APP = process.env.APP_URL || "http://host.docker.internal:5174";
const THEMES = process.env.THEME ? [process.env.THEME] : ["light", "dark"];
const ONLY = (process.env.ONLY || "").split(",").filter(Boolean);
const want = (id) => !ONLY.length || ONLY.includes(id);

const HOST = "gpu-laptop.local";
const URLR = "https://gpu-laptop.local:8443";
const FP = "AB12 CD34 EF56 7890 1A2B 3C4D 5E6F 7A8B";
const FP2 = "9F3E 61C0 D7A4 22B9 E815 4C6D 0B3A 7F52";

/** Sample the render colours (image px on the 1680 × 1440 Settings render). */
async function sample(p, b64) {
  await p.setContent(`<img id="s" src="data:image/png;base64,${b64}">`);
  return p.evaluate(async () => {
    const img = document.getElementById("s"); await img.decode();
    const c = document.createElement("canvas"); c.width = img.naturalWidth; c.height = img.naturalHeight;
    const g = c.getContext("2d"); g.drawImage(img, 0, 0);
    const hex = (x, y) => "#" + [...g.getImageData(x, y, 1, 1).data.slice(0, 3)].map((v) => v.toString(16).padStart(2, "0")).join("");
    return { side: hex(100, 1000), page: hex(1100, 1300), card: hex(1300, 945), sel: hex(300, 95), field: hex(1550, 700), line: hex(1150, 619), edge: hex(447, 900) };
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
    const FR = L.b64f(SRC, `55d-permissions-1-fresh-${theme}.png`);
    const MENU = L.b64f(SRC, `55a-menu-${theme}.png`);
    const PILL = L.b64f(SRC, `55b-pill-${theme}.png`);
    const K = await sample(p, GEN);
    const cells = [L.cell("55b", 2, 3), L.cell("55b", 0, 4)];
    const [cantReach, wrongPw] = await L.pillBoxes(p, { "55b": PILL }, cells);
    const C = L.colours(theme, cantReach);
    const G = dark ? "#30d158" : "#1a7f37";
    const T = C.T, T2 = C.T2, T3 = C.T3;
    const BTN = dark ? "rgba(255,255,255,.12)" : "rgba(0,0,0,.065)";
    const FB = dark ? "rgba(255,255,255,.18)" : "rgba(0,0,0,.14)";
    const MBG = dark ? "#2a2a2c" : "#f7f7f8";

    // ---------------------------------------------------------------- shared CSS (pt as CSS px; the page is shot at 2×)
    const CSS = L.css(F, C) + `
      .win,.tile,.alert,.menu,.fr{font-family:I,system-ui;font-weight:400;color:${T};letter-spacing:0;-webkit-font-smoothing:antialiased}
      .win{position:relative;width:840px;background:${K.page};overflow:hidden;font-family:I,system-ui;color:${T};border-radius:10px;box-shadow:0 0 0 1px ${C.rim}}
      .side{position:absolute;left:0;top:0;bottom:0;width:201px;background:${K.side};border-right:1px solid ${C.sep}}
      .si{position:absolute;left:10px;width:180px;height:30px;border-radius:6px;display:flex;align-items:center;gap:8px;padding-left:8px;font-size:13.5px;color:${T}}
      .si.on{background:${K.sel};color:#fff}
      .si .ic{width:20px;height:20px;border-radius:5px;flex:none;background-repeat:no-repeat}
      .ver{position:absolute;left:18px;bottom:12px;font-size:11px;color:${T2}}
      .main{margin-left:201px;padding:20px 22px 22px 22px;min-height:720px;box-sizing:border-box}
      .ttl{font-size:17px;font-weight:700;margin:2px 0 18px 1px;height:24px}
      .hdr{width:596px;height:160px;margin:0 0 12px -1px;background-repeat:no-repeat;position:relative}
      .chipx{position:absolute;left:82.5px;top:39.5px;height:21px;padding:0 9px;border-radius:11px;display:flex;align-items:center;gap:5px;font-size:11.5px;font-weight:500;color:${G};background:${K.card};box-shadow:inset 0 0 0 1px ${C.rim}}
      .chipx i{width:6px;height:6px;border-radius:3px;background:${G}}
      .sec{display:flex;align-items:center;font-size:13.5px;font-weight:600;margin:16px 4px 7px 4px;height:22px}
      .sec .r{margin-left:auto;display:flex;gap:6px;align-items:center}
      .grp{background:${K.card};border-radius:10px;box-shadow:inset 0 0 0 1px ${dark ? "rgba(255,255,255,.08)" : "rgba(0,0,0,.05)"}}
      .row{display:flex;gap:14px;align-items:center;padding:9px 11px 9px 11px;min-height:50px;border-top:1px solid ${C.sep};font-size:13px;color:${T};height:auto;border-radius:0}
      .row:first-child{border-top:0}
      .row .l{flex:1;min-width:0}
      .row .l b{display:block;font-weight:400;font-size:13.5px}
      .row .l small{display:block;font-size:11.5px;line-height:15px;color:${T2};margin-top:2px}
      .row .rt{flex:none;display:flex;gap:6px;align-items:center;justify-content:flex-end;max-width:330px;flex-wrap:wrap}
      .fld{width:240px;height:25px;border-radius:6px;background:${K.field};box-shadow:inset 0 0 0 1px ${FB};display:flex;align-items:center;padding:0 7px;font-size:13px;color:${T};white-space:nowrap;overflow:hidden}
      .fld.ph{color:${T3}} .fld.dots{letter-spacing:1px;font-size:11px}
      .fld.focus{box-shadow:inset 0 0 0 1px ${C.ACC},0 0 0 3px ${dark ? "rgba(10,132,255,.35)" : "rgba(0,122,255,.25)"}}
      .fld.mono,.mono{font-family:"DejaVu Sans Mono",ui-monospace,monospace;font-size:11.5px;letter-spacing:.02em}
      .mb{height:22px;padding:0 10px;border-radius:6px;background:${BTN};font-size:13px;display:inline-flex;align-items:center;gap:5px;color:${T};white-space:nowrap;box-shadow:${dark ? "inset 0 .5px 0 rgba(255,255,255,.12)" : "0 .5px 1px rgba(0,0,0,.12)"}}
      .mb.pri{background:${C.ACC};color:#fff}
      .mb.dis{color:${T3}}
      .mb.dng{color:${C.RED}}
      .lnk{color:${C.ACC};font-size:12px;white-space:nowrap}
      .warnl{color:${C.AMB};font-size:11px;line-height:14px;display:flex;gap:5px;align-items:flex-start;margin-top:4px}
      .errl{color:${C.RED};font-size:11px;line-height:14px;display:flex;gap:5px;align-items:flex-start;margin-top:4px}
      .okl{color:${G}}
      .chk{padding:6px 11px 10px 11px}
      .cl{display:flex;gap:8px;align-items:flex-start;font-size:12px;line-height:16px;padding:4px 0;color:${T}}
      .cl .g{width:14px;height:16px;flex:none;display:flex;align-items:center;justify-content:center;font-weight:700;font-size:12px}
      .cl small{display:block;color:${T2};font-size:11px;line-height:14px;margin-top:1px}
      .cl.fail{color:${C.RED}} .cl.amb{color:${C.AMB}} .cl.skip{color:${T3}}
      .foot{display:flex;gap:9px;align-items:center;font-size:12px;color:${T2};margin:16px 6px 0 6px}
      .seg{display:inline-flex;border-radius:7px;background:${BTN};padding:1px}
      .seg span{padding:2px 11px;border-radius:6px;font-size:12.5px;color:${T}}
      .seg span.on{background:${dark ? "#636366" : "#fff"};box-shadow:0 .5px 1.5px rgba(0,0,0,.2)}
      .spin{width:12px;height:12px;border-radius:50%;border:2px solid ${dark ? "rgba(255,255,255,.2)" : "rgba(0,0,0,.15)"};border-top-color:${T2};display:inline-block}
      .ro13 .sec{margin:6px 4px 7px 4px} .ro13 .row{min-height:44px;padding-top:6px;padding-bottom:6px}
      .note{font:400 15px system-ui;color:#cbd5e1;max-width:2300px}
      .lab{font:600 19px system-ui;margin:0 0 10px;color:#fff}
      .lab.n{color:#93c5fd}
      .tile{border-radius:8px;overflow:hidden;width:max-content;box-shadow:0 0 0 1px #334155}
      /* the alert window (77-9) */
      .alert{width:420px;border-radius:12px;background:${dark ? "#2c2c2e" : "#ececec"};box-shadow:0 0 0 1px ${C.rim},0 18px 50px rgba(0,0,0,${dark ? ".6" : ".28"});padding:18px 20px 16px 20px;font-family:I,system-ui;color:${T}}
      .alert h3{margin:10px 0 6px;font-size:13px;font-weight:700}
      .alert p{margin:0 0 8px;font-size:11.5px;line-height:15px;color:${T}}
      .alert .fp{font-family:"DejaVu Sans Mono",ui-monospace,monospace;font-size:12.5px;letter-spacing:.04em;padding:8px 10px;border-radius:7px;background:${dark ? "rgba(255,255,255,.07)" : "rgba(255,255,255,.75)"};box-shadow:inset 0 0 0 1px ${C.rim};line-height:18px}
      .alert .kv{display:grid;grid-template-columns:max-content 1fr;gap:3px 10px;font-size:11px;color:${T2};margin:8px 0 0}
      .alert .bts2{display:flex;gap:8px;justify-content:flex-end;margin-top:14px}
      .alert .bts2 .mb{height:24px;padding:0 14px}
      /* the menu facsimile (77-12) */
      .menu{width:300px;border-radius:10px;background:${MBG};box-shadow:0 0 0 1px ${C.rim},0 10px 30px rgba(0,0,0,${dark ? ".5" : ".18"});padding:5px 0;font-family:I,system-ui;font-size:13px;color:${T}}
      .mi{display:flex;align-items:center;height:22px;padding:0 14px 0 21px}
      .mi.d{color:${T3}} .mi kbd{margin-left:auto;font:400 12px I;color:${T2}} .mi.d kbd{color:${T3}}
      .mi.hd{color:${T2};padding-left:14px}
      .ms{height:1px;background:${C.sep};margin:5px 10px}
      .mst{padding:3px 14px 3px 14px}
      .mst b{display:flex;align-items:center;gap:7px;font-weight:500;font-size:13px}
      .mst small{display:block;color:${T2};font-size:11px;line-height:14px;margin:2px 0 0 15px}
      .dot{width:8px;height:8px;border-radius:4px;flex:none}
      /* the first-run window (77-11) */
      .fr{width:620px;background:${K.page};border-radius:10px;box-shadow:0 0 0 1px ${C.rim};padding:20px 20px 18px 20px;font-family:I,system-ui;color:${T};position:relative}
      .fr h2{margin:0;font-size:15px;font-weight:700}
      .fr .lead{font-size:11.5px;color:${T2};margin-top:4px}
      .fic{width:56px;height:56px;border-radius:13px;flex:none;background-repeat:no-repeat}
      .rico{width:30px;height:30px;border-radius:7px;flex:none;display:flex;align-items:center;justify-content:center}
    `;
    const page = (title, note, body) => `<style>${CSS}</style><body style="margin:0;background:${C.page};font:600 22px system-ui;color:#fff;padding:24px;width:max-content">
      <div style="font-size:30px;margin-bottom:6px">${title}</div><div class="note" style="margin-bottom:18px">${note}</div>${body}</body>`;
    const col = (lab, inner, n) => `<div><div class="lab${n ? " n" : ""}">${lab}</div>${inner}</div>`;
    const flex = (...c) => `<div style="display:flex;gap:30px;align-items:flex-start">${c.join("")}</div>`;
    const img = (b64, w) => `<img style="display:block;width:${w}px" src="data:image/png;base64,${b64}">`;
    /** A crop of a render (image px) shown at 1 pt = 2 image px. */
    const crop = (b64, x, y, w, h, z = 1) => `<div class="tile" style="width:${(w / 2) * z}px;height:${(h / 2) * z}px;background:url(data:image/png;base64,${b64}) no-repeat;background-size:${0.5 * z * 100}% auto;background-position:-${(x / 2) * z}px -${(y / 2) * z}px;${z !== 1 ? "" : ""}"></div>`;
    const cropN = (b64, W, x, y, w, h) => `<div class="tile" style="width:${w / 2}px;height:${h / 2}px;background:url(data:image/png;base64,${b64}) no-repeat;background-size:${W / 2}px auto;background-position:-${x / 2}px -${y / 2}px"></div>`;

    // ---------------------------------------------------------------- glyphs
    const g = {
      ok: `<span class="g okl">✓</span>`,
      amb: `<span class="g" style="color:${C.AMB}">⚠</span>`,
      no: `<span class="g" style="color:${C.RED}">✕</span>`,
      info: `<span class="g" style="color:${T2}">ⓘ</span>`,
      skip: `<span class="g" style="color:${T3}">–</span>`,
      spin: `<span class="g"><span class="spin"></span></span>`,
      lock: (c = T2) => `<svg width="12" height="12" viewBox="0 0 24 24" style="flex:none"><rect x="5" y="10.5" width="14" height="10" rx="2" fill="none" stroke="${c}" stroke-width="2.2"/><path d="M8 10.5V8a4 4 0 0 1 8 0v2.5" fill="none" stroke="${c}" stroke-width="2.2"/></svg>`,
      ext: `<svg width="10" height="10" viewBox="0 0 24 24"><path d="M14 4h6v6M20 4l-9 9M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5" fill="none" stroke="${C.ACC}" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/></svg>`,
      tri: (c = C.AMB) => `<svg width="12" height="12" viewBox="0 0 24 24" style="flex:none;margin-top:1px"><path d="M12 3.5 21.5 20h-19z" fill="none" stroke="${c}" stroke-width="2.2" stroke-linejoin="round"/><path d="M12 10v4.5" stroke="${c}" stroke-width="2.2" stroke-linecap="round"/><circle cx="12" cy="17.2" r="1.2" fill="${c}"/></svg>`,
    };
    const serverIcon = (s = 20, r = 5) => `<span style="width:${s}px;height:${s}px;border-radius:${r}px;flex:none;display:inline-flex;align-items:center;justify-content:center;background:linear-gradient(#38c0d4,#1597ae)"><svg width="${s * 0.68}" height="${s * 0.68}" viewBox="0 0 24 24"><rect x="4" y="4" width="16" height="6.5" rx="1.6" fill="none" stroke="#fff" stroke-width="2.2"/><rect x="4" y="13.5" width="16" height="6.5" rx="1.6" fill="none" stroke="#fff" stroke-width="2.2"/><circle cx="8" cy="7.25" r="1.3" fill="#fff"/><circle cx="8" cy="16.75" r="1.3" fill="#fff"/></svg></span>`;
    const keyIcon = (s = 30) => `<span class="rico" style="width:${s}px;height:${s}px;background:linear-gradient(#9b9ba1,#77777d)"><svg width="${s * 0.6}" height="${s * 0.6}" viewBox="0 0 24 24"><circle cx="8" cy="12" r="4" fill="none" stroke="#fff" stroke-width="2.2"/><path d="M12 12h9M18 12v3.5M21 12v2.5" stroke="#fff" stroke-width="2.2" stroke-linecap="round"/></svg></span>`;

    // ---------------------------------------------------------------- the Settings window (NEW)
    // sidebar icons cut from the renders (General / Clean up from the Clean up page so neither sits on the selection)
    const ICON_Y = { general: 110, shortcuts: 174, language: 238, cleanup: 302, recording: 366, paste: 430, permissions: 494 };
    const iconCss = (k) => {
      const src = k === "cleanup" ? GEN : CLN;
      return `background-image:url(data:image/png;base64,${src});background-size:840px auto;background-position:-18px -${ICON_Y[k] / 2 - 10}px`;
    };
    const ITEMS = [["general", "General"], ["server", "Server"], ["shortcuts", "Shortcuts"], ["language", "Language &amp; Model"], ["cleanup", "Clean up"], ["recording", "Recording"], ["paste", "Paste"], ["permissions", "Permissions"]];
    const sidebar = (sel, withServer = true) => `<div class="side">${ITEMS.filter(([k]) => withServer || k !== "server").map(([k, t], i) => `<div class="si${k === sel ? " on" : ""}" style="top:${40 + i * 32}px">${k === "server" ? serverIcon() : `<span class="ic" style="${iconCss(k)}"></span>`}${t}${k === "permissions" ? `<span style="margin-left:auto;margin-right:8px;width:16px;height:16px;border-radius:8px;background:${C.AMB};color:#fff;font:700 11px I;display:flex;align-items:center;justify-content:center">!</span>` : ""}</div>`).join("")}<div class="ver">Whisper Dictate 0.2.0</div></div>`;
    /** The status header card cut from the render; `chip` redraws the connection chip. */
    const header = (chip) => `<div class="hdr" style="background-image:url(data:image/png;base64,${GEN});background-size:840px auto;background-position:-223px -60px">${chip ? `<span class="chipx" style="${chip.tone === "amb" ? `color:${C.AMB}` : chip.tone === "red" ? `color:${C.RED}` : ""}"><i style="${chip.tone === "amb" ? `background:${C.AMB}` : chip.tone === "red" ? `background:${C.RED}` : ""}"></i>${chip.t}</span>` : ""}</div>`;
    const win = ({ sel = "server", title = "Server", chip = { t: `Connected · ${HOST} · 42 ms` }, body, h = 720, withServer = true }) =>
      `<div class="win" style="height:${h}px">${sidebar(sel, withServer)}<div class="main" style="min-height:${h}px"><div class="ttl">${title}</div>${header(chip)}${body}</div></div>`;
    const sec = (t, r = "") => `<div class="sec">${t}${r ? `<span class="r">${r}</span>` : ""}</div>`;
    const grp = (...rows) => `<div class="grp">${rows.join("")}</div>`;
    const row = (t, s, r, extra = "") => `<div class="row"><div class="l"><b>${t}</b>${s ? `<small>${s}</small>` : ""}${extra}</div>${r != null ? `<div class="rt">${r}</div>` : ""}</div>`;
    const fld = (v, cls = "") => `<span class="fld ${cls}">${v}</span>`;
    const mb = (t, cls = "", st = "") => `<span class="mb ${cls}"${st ? ` style="${st}"` : ""}>${t}</span>`;
    const foot = `<div class="foot"><svg width="13" height="15" viewBox="0 0 20 24"><path d="M3 2h9l5 5v15H3z" fill="none" stroke="${T2}" stroke-width="1.6"/></svg><span style="flex:1">Settings file ~/.config/whisper-asr/dictate.conf — the same file and keys as the Linux app.</span>${mb("Show in Finder")}</div>`;
    const lines = (L2) => `<div class="chk">${L2.map(([gl, t, s, cls]) => `<div class="cl ${cls || ""}">${gl}<span>${t}${s ? `<small>${s}</small>` : ""}</span></div>`).join("")}</div>`;
    const FEAT = [g.info, "Vocabulary 12 terms · Clean-up on · Assistant on · Live words on", null, ""];
    const ALLOK = [
      [g.ok, `Reached ${HOST} · 42 ms`],
      [g.ok, "Encrypted · pinned certificate"],
      [g.ok, "Signed in with key “Whisper Dictate — Studio Mac”"],
      [g.ok, "Whisper ASR 0.9 · worker large-v3-turbo ready"],
      FEAT,
    ];
    const testGrp = (L2, hint = "Last test 14:02") => sec("Test", `<span style="font-size:11px;font-weight:400;color:${T2}">${hint}</span>${mb("Test")}`) + grp(lines(L2));
    const urlRow = (v = URLR, extra = "", cls = "") => row("Server URL", "The Whisper ASR app this Mac sends to.", fld(v, cls), extra);
    const SIGN = {
      paired: row("Sign-in", "Paired · key kept in your login Keychain.", `<span style="font-size:12.5px">Studio Mac</span><span class="mono" style="color:${T2}">wak_k3x9…</span>${mb("Unpair")}`),
      none: row("Sign-in", "Not signed in. Get a code in the console: System → Storage &amp; access → API keys → Pair a Mac.", `${mb("Pair with a Code…", "pri")}`, `<div style="margin-top:5px"><span class="lnk">Use a key or password instead</span></div>`),
      code: row("Sign-in", "Code from the console · works once, for 10 minutes.", `${fld("KXPT-7M3Q", "mono focus").replace("width:240px", "")}${mb("Cancel")}${mb("Pair", "pri")}`.replace('class="fld mono focus"', 'class="fld mono focus" style="width:120px"')),
      pairing: row("Sign-in", "Pairing with " + HOST + "…", `<span style="display:inline-flex;gap:6px;align-items:center;font-size:12px;color:${T2}"><span class="spin"></span>Checking the certificate</span>${mb("Cancel")}`),
      badcode: row("Sign-in", "Code from the console · works once, for 10 minutes.", `${fld("KXPT-7M3Q", "mono").replace('class="fld mono"', 'class="fld mono" style="width:120px"')}${mb("Pair", "pri")}`, `<div class="errl">${g.tri(C.RED)}That code didn't work — it may have expired or been used. Get a new one in the console.</div>`),
      key: row("Sign-in", "API key from the console (Transcription API). Kept in your login Keychain.", `${fld("••••••••••••••••", "dots")}`, `<div style="margin-top:5px"><span class="lnk">Pair with a code instead</span></div>`),
      password: row("Sign-in", "Console password — for this Mac's own server or older setups. It opens the whole console.", `${fld("••••••••••••", "dots")}`, `<div style="margin-top:5px"><span class="lnk">Pair with a code instead</span></div>`),
    };
    const certRow = (state = "pinned") => ({
      pinned: row("Certificate", "Checked on every request. If it changes, nothing is sent.", `${g.lock(G)}<span style="font-size:12px;color:${G}">Pinned</span><span class="mono" style="color:${T2}">AB12 CD34 EF56 7890</span>${mb("Forget")}`),
      pending: row("Certificate", "First connection — self-signed.", `${g.tri()}<span style="font-size:12px;color:${C.AMB}">Not trusted yet</span>${mb("Review…", "pri")}`),
      changed: row("Certificate", `<span style="color:${C.RED}">Changed — nothing is sent until you review it.</span>`, `${g.tri(C.RED)}<span class="mono" style="color:${C.RED}">was AB12 CD34 · now 9F3E 61C0</span>${mb("Review…")}`),
      ca: row("Certificate", "Issued by a trusted authority.", `${g.lock(G)}<span style="font-size:12px;color:${G}">Trusted</span>`),
    })[state];

    const notes = (what) => `${theme} · Whisper Dictate Settings window (840 pt, 2×) · CURRENT = the installed app's own render (${what}) · NEW = drawn to the render's metrics: sidebar icons and the status header are cut from the render, rows/fields/buttons drawn (Inter for SF Pro) · [sample] ${HOST}, “Studio Mac”, fingerprint, key prefix, timings`;

    // ================================================================= 77-6 Settings → Server page (M1)
    if (want("6")) {
      const serverPage = win({ body: sec("Server") + grp(urlRow(), SIGN.paired, certRow("pinned")) + testGrp(ALLOK) + foot, h: 720 });
      const generalNew = win({ sel: "general", title: "General", body: sec("Startup") + grp(row("Launch at login", "Starts with your Mac, in the menu bar (System Settings → Login Items).", `<span style="width:38px;height:22px;border-radius:11px;background:${C.ACC};position:relative;display:inline-block"><i style="position:absolute;right:2px;top:2px;width:18px;height:18px;border-radius:9px;background:#fff"></i></span>`)) + foot, h: 420 });
      const generalB = win({ sel: "general", title: "General", withServer: false, body: sec("Connection") + grp(urlRow(), SIGN.paired, certRow("pinned")) + testGrp(ALLOK) + sec("Startup") + grp(row("Launch at login", "Starts with your Mac, in the menu bar (System Settings → Login Items).", `<span style="width:38px;height:22px;border-radius:11px;background:${C.ACC};position:relative;display:inline-block"><i style="position:absolute;right:2px;top:2px;width:18px;height:18px;border-radius:9px;background:#fff"></i></span>`)) + foot, h: 900 });
      await L.shoot(p, page("#77 · 77-6 — Mac Settings: where the server lives (pick one)", notes("--render-p58 General") + " · both options show a paired remote server after a passing Test",
        flex(col("CURRENT · General → Connection (App URL + Password)", `<div class="tile">${img(GEN, 840)}</div>`),
          col("A (recommended) · a new <b>Server</b> page after General", `<div class="tile">${serverPage}</div><div class="lab n" style="margin-top:16px">A · General keeps Startup only</div><div class="tile">${generalNew}</div>`, 1),
          col("B · the Connection group in General, rebuilt", `<div class="tile">${generalB}</div>`, 1))),
        path.join(OUT, `p77-6-mac-server-page-${theme}.png`));
    }

    // ================================================================= 77-7 Sign-in control (M2) + states
    if (want("7")) {
      const cur = cropN(GEN, 1680, 446, 470, 1192, 284);
      const segA = row("Sign-in", "Pair with a code from the console (recommended), paste a key, or use the console password.", `<span class="seg"><span class="on">Pair</span><span>Key</span><span>Password</span></span>`, `<div style="display:flex;gap:6px;margin-top:7px">${fld("XXXX-XXXX", "mono ph").replace('class="fld mono ph"', 'class="fld mono ph" style="width:120px"')}${mb("Pair", "pri")}</div>`);
      const box = (h) => `<div class="tile" style="width:600px;background:${K.page};padding:0 3px 8px 3px">${sec("Server")}${grp(urlRow(), h)}</div>`;
      await L.shoot(p, page("#77 · 77-7 — Mac Settings → Server: how you sign in (pick one)", notes("--render-p58 General → Connection"),
        flex(col("CURRENT · App URL + Password", cur), col("A · a segmented control (Pair · Key · Password)", box(segA), 1), col("B (recommended) · Pair as the button, the others behind a link", box(SIGN.none), 1))),
        path.join(OUT, `p77-7-mac-signin-options-${theme}.png`));
      const ST = [["1 · Not signed in", SIGN.none], ["2 · Typing the code (the field takes XXXX-XXXX, upper-cased)", SIGN.code], ["3 · Pairing… (then the certificate prompt, 77-9)", SIGN.pairing],
        ["4 · Paired — device name, key prefix, Unpair", SIGN.paired], ["5 · Wrong / expired / used code", SIGN.badcode], ["6 · Use a key instead (secure field)", SIGN.key], ["7 · Use the password (loopback and older setups)", SIGN.password]];
      await L.shoot(p, page("#77 · 77-7 — Sign-in states (on B)", notes("--render-p58 General → Connection") + " · Unpair revokes the key on the server when it can be reached, then forgets it here",
        `<div style="display:grid;grid-template-columns:repeat(2,max-content);gap:22px 30px">${ST.map(([l, h]) => col(l, box(h), 1)).join("")}</div>`),
        path.join(OUT, `p77-7-mac-signin-states-${theme}.png`));
    }

    // ================================================================= 77-8 Test with one line per check
    if (want("8")) {
      const cur = cropN(GEN, 1680, 446, 118, 1192, 324);
      const box = (L2, hint) => `<div class="tile" style="width:600px;background:${K.page};padding:0 3px 10px 3px">${testGrp(L2, hint)}</div>`;
      const ST = [
        ["Testing… (each line appears as it finishes)", [[g.ok, `Reached ${HOST} · 42 ms`], [g.spin, "Checking the secure link…"]], "Testing…"],
        ["All checks pass", ALLOK],
        ["Can't reach — stops at the first check", [[g.no, `Can't reach ${URLR}`, "Is the app running, and is this Mac on the same network?", "fail"], [g.skip, "Secure link", null, "skip"], [g.skip, "Sign-in", null, "skip"], [g.skip, "Server", null, "skip"]]],
        ["Certificate changed — hard stop, nothing sent", [[g.ok, `Reached ${HOST} · 42 ms`], [g.no, "The certificate changed — not sending anything.", "Review it in the Certificate row above.", "fail"], [g.skip, "Sign-in", null, "skip"], [g.skip, "Server", null, "skip"]]],
        ["Key refused (revoked) — polling stops", [[g.ok, `Reached ${HOST} · 42 ms`], [g.ok, "Encrypted · pinned certificate"], [g.no, "The key was refused — it may have been revoked. Pair again.", "Nothing more is sent until you test or change Settings.", "fail"], [g.skip, "Server", null, "skip"]]],
        ["Worker offline (amber: takes will fail)", [[g.ok, `Reached ${HOST} · 42 ms`], [g.ok, "Encrypted · pinned certificate"], [g.ok, "Signed in with key “Whisper Dictate — Studio Mac”"], [g.amb, "Server answered, but its worker is offline.", "Takes are kept on this Mac for Retry.", "amb"], FEAT]],
        ["Plain http to a LAN name (amber, allowed)", [[g.ok, "Reached 192.168.1.50 · 8 ms"], [g.amb, "Not encrypted (http)", "Someone on this network could read your dictations and the key.", "amb"], [g.ok, "Signed in with key “Whisper Dictate — Studio Mac”"], [g.ok, "Whisper ASR 0.9 · worker large-v3-turbo ready"], FEAT]],
        ["Older server (no /v1/dictate/state) — falls back", [[g.ok, "Reached this Mac · 3 ms"], [g.ok, "Local (127.0.0.1)"], [g.ok, "Signed in with the console password"], [g.ok, "Whisper ASR 0.8 · worker large-v3-turbo ready"], [g.info, "Older server: settings read the old way", null, ""]]],
      ];
      await L.shoot(p, page("#77 · 77-8 — Mac Settings → Server → Test: one line per check, the first failure ends it", notes("--render-p58 General: today's Test… button and chip") + " · order: reach → secure link → sign-in → server → features; only the failing check gets a fix sentence",
        `${col("CURRENT · Test… sets one chip (e.g. “Wrong password”)", cur)}<div style="height:22px"></div><div style="display:grid;grid-template-columns:repeat(2,max-content);gap:22px 30px">${ST.map(([l, L2, h]) => col("NEW · " + l, box(L2, h), 1)).join("")}</div>`),
        path.join(OUT, `p77-8-mac-test-${theme}.png`));
    }

    // ================================================================= 77-9 Certificate prompt (M3) incl. the changed state
    if (want("9")) {
      const icon = `<div class="fic" style="width:52px;height:52px;border-radius:12px;background-image:url(data:image/png;base64,${FR});background-size:576px auto;background-position:-18.6px -18.6px"></div>`;
      const iconBad = `<div style="position:relative;width:52px;height:52px">${icon}<span style="position:absolute;left:32px;top:30px;width:24px;height:24px;border-radius:12px;background:${C.RED};color:#fff;font:700 15px I;display:flex;align-items:center;justify-content:center;box-shadow:0 0 0 2px ${dark ? "#2c2c2e" : "#ececec"}">!</span></div>`;
      const first = `<div class="alert">${icon}<h3>First connection to ${HOST}</h3><p>Its certificate is self-signed. Compare this fingerprint with the one in the console — System → Storage &amp; access → API keys (the pairing card) or Access password → HTTPS — before you trust it.</p>
        <div class="fp">${FP.slice(0, 19)}<br>${FP.slice(20)}</div>
        <div class="kv"><span>Issued to</span><span>${HOST} · 192.168.1.50</span><span>Valid until</span><span>10 Nov 2028</span></div>
        <div class="bts2">${mb("Cancel")}${mb("Trust This Server", "pri")}</div></div>`;
      const changed = `<div class="alert">${iconBad}<h3>The certificate of ${HOST} changed</h3>
        <p>Nothing was sent. This is expected only if the server was set up again with a new key (<span class="mono">make tls ROTATE_KEY=1</span>). It can also mean another machine is pretending to be ${HOST}. Ask whoever runs it before you trust the new one.</p>
        <div class="kv" style="font-size:11.5px"><span>Pinned</span><span class="mono">${FP}</span><span style="color:${C.RED}">Now</span><span class="mono" style="color:${C.RED}">${FP2}</span></div>
        <div class="bts2">${mb("Trust the New Certificate…", "dng")}${mb("Keep Blocked", "pri")}</div></div>`;
      const confirm2 = `<div class="alert" style="width:380px"><h3 style="margin-top:0">Trust the new certificate for ${HOST}?</h3><p>Only do this if you know the server's key was changed on purpose. From now on this Mac sends your dictation and key to the machine holding it.</p><div class="bts2">${mb("Cancel", "pri")}${mb("Trust It", "dng")}</div></div>`;
      // A · a sheet on the Settings window
      const sheetWin = `<div style="position:relative">${win({ body: sec("Server") + grp(urlRow(), SIGN.pairing, certRow("pending")) + foot, h: 560 })}
        <div style="position:absolute;inset:0;background:rgba(0,0,0,${dark ? ".35" : ".18"});border-radius:10px"></div>
        <div style="position:absolute;left:${201 + (639 - 420) / 2}px;top:0">${first.replace('class="alert"', 'class="alert" style="border-radius:0 0 12px 12px"')}</div></div>`;
      const curPill = `<div class="crop" style="width:340px;height:75px"><img style="width:340px;left:0;top:0" src="${cantReach.url}"></div>`;
      await L.shoot(p, page("#77 · 77-9 — Self-signed HTTPS: the certificate prompt (pick a form) and the changed-certificate stop", notes("--render-ui 55b: what a self-signed server gives today") + " · fingerprint = SHA-256 of the certificate's public key, shown as 8 × 4 hex (the console shows the same)",
        flex(col("CURRENT · a self-signed server just fails", `${curPill}<div class="note" style="max-width:340px;margin-top:8px">TransportError “untrusted”: no prompt, no pin, every take fails.</div>`),
          col("A · a sheet on the Settings window (only when Settings is open)", sheetWin, 1),
          col("B (recommended) · its own alert window (also when a take triggered it)", `${first}<div class="note" style="margin:10px 0 0;max-width:420px">Opens centred, on top, from a take or from Settings; the take that met it is kept for Retry.</div>`, 1))),
        path.join(OUT, `p77-9-mac-cert-prompt-options-${theme}.png`));
      await L.shoot(p, page("#77 · 77-9 — Certificate states (on B)", notes("--render-p58 General") + " · a changed key is a hard stop for every request; it is never accepted automatically",
        `<div style="display:grid;grid-template-columns:repeat(3,max-content);gap:24px 30px;align-items:start">
          ${col("1 · First contact (after Pair / Test / a take)", first, 1)}${col("2 · Pinned key changed — default button keeps it blocked", changed, 1)}${col("3 · Trust the New Certificate… asks once more", confirm2, 1)}</div>
         <div style="height:24px"></div>
         <div style="display:grid;grid-template-columns:repeat(2,max-content);gap:22px 30px">
          ${["pending", "pinned", "changed", "ca"].map((s) => col(`Settings → Server · Certificate row · ${{ pending: "not trusted yet", pinned: "pinned (Forget = ask again next time)", changed: "changed", ca: "a real CA certificate (no pin needed)" }[s]}`, `<div class="tile" style="width:600px;background:${K.page};padding:8px 3px">${grp(certRow(s))}</div>`, 1)).join("")}</div>`),
        path.join(OUT, `p77-9-mac-cert-states-${theme}.png`));
    }

    // ================================================================= 77-10 Plain http rules + Send anyway
    if (want("10")) {
      const cur = cropN(GEN, 1680, 446, 470, 1192, 284);
      const box = (...rows) => `<div class="tile" style="width:600px;background:${K.page};padding:0 3px 10px 3px">${sec("Server")}${grp(...rows)}</div>`;
      const ambUrl = urlRow("http://192.168.1.50:9000", `<div class="warnl">${g.tri()}Not encrypted — someone on this network could read your dictations and the key.</div>`);
      const badUrl = urlRow("http://app.example.org", `<div class="errl">${g.tri(C.RED)}Use https:// for a domain name (macOS blocks plain http).</div>`, "focus");
      const pwStop = `<div class="tile" style="width:600px;background:${K.page};padding:0 3px 10px 3px">${sec("Server")}${grp(urlRow("http://gpu-laptop.local:9000", `<div class="warnl">${g.tri()}Not encrypted — someone on this network could read your dictations and the password.</div>`), SIGN.password)}${testGrp([[g.ok, `Reached ${HOST} · 9 ms`], [g.amb, "This sends the console password unencrypted.", `Pair with a key instead, or send it anyway. Remembered for this server.<div style="display:flex;gap:6px;margin-top:6px">${mb("Pair Instead", "pri")}${mb("Send Anyway")}</div>`, "amb"], [g.skip, "Sign-in", null, "skip"], [g.skip, "Server", null, "skip"]], "Testing…")}</div>`;
      const pill = L.pill({ glyph: "alert", title: "Password not sent", sub: "the link isn't encrypted · audio kept", buttons: [{ t: "Open" }], tone: "error" }, C);
      await L.shoot(p, page("#77 · 77-10 — Plain http: allowed on the LAN with a warning, refused for domain names; the password needs “Send anyway”", notes("--render-p58 General → Connection") + " · loopback (127.0.0.1, localhost) shows nothing, as today",
        `${col("CURRENT · any URL is accepted silently", cur)}<div style="height:22px"></div><div style="display:grid;grid-template-columns:repeat(2,max-content);gap:22px 30px;align-items:start">
          ${col("NEW · http to an IP / .local / bare name + key → amber line, allowed", box(ambUrl, SIGN.paired), 1)}
          ${col("NEW · http to a real domain → refused when you leave the field", box(badUrl, SIGN.none), 1)}
          ${col("NEW · password over http → Test stops: Pair Instead / Send Anyway (once per server)", pwStop, 1)}
          ${col("NEW · the same stop on the first take (pill, audio kept; Open → Settings → Server)", `<div style="padding-top:6px">${pill}</div>`, 1)}</div>`),
        path.join(OUT, `p77-10-mac-plain-http-${theme}.png`));
    }

    // ================================================================= 77-11 First-run Connect step (M6)
    if (want("11")) {
      const icon = `<div class="fic" style="background-image:url(data:image/png;base64,${FR});background-size:620px auto;background-position:-20px -20px"></div>`;
      const fr = ({ url, code, pair, status, cont, extra = "" }) => `<div class="fr">
        <div style="display:flex;gap:14px;align-items:center">${icon}<div><h2>Connect to Whisper ASR</h2><div class="lead">Step 1 of 2 · Where your dictation is transcribed. Change it later in Settings → Server.</div></div></div>
        <div class="grp" style="margin-top:14px">
          <div class="row" style="min-height:58px"><span class="rico">${serverIcon(30, 7)}</span><div class="l"><b>Server</b><small>The Mac or PC that runs Whisper ASR, e.g. https://gpu-laptop.local:8443</small></div><div class="rt">${url}</div></div>
          <div class="row" style="min-height:58px">${keyIcon()}<div class="l"><b>Pairing code</b><small>In the console: System → Storage &amp; access → API keys → Pair a Mac.</small>${extra}</div><div class="rt">${code}${pair}</div></div>
        </div>
        <div style="display:flex;gap:16px;margin:10px 4px 0;font-size:12px"><span class="lnk">Use a key or password instead</span><span class="lnk">Whisper ASR runs on this Mac</span></div>
        <div style="display:flex;align-items:center;gap:8px;margin-top:16px;font-size:12px">${status}<span style="margin-left:auto;display:flex;gap:8px">${mb("Later", "", "height:24px;padding:0 14px")}${mb("Continue", cont ? "pri" : "dis", "height:24px;padding:0 14px")}</span></div></div>`;
      const S1 = fr({ url: fld("https://", "focus"), code: fld("XXXX-XXXX", "mono ph").replace('class="fld mono ph"', 'class="fld mono ph" style="width:110px"'), pair: mb("Pair", "dis"), status: `<span style="color:${T2}">○ Not connected yet</span>` });
      const S2 = fr({ url: fld(URLR), code: fld("KXPT-7M3Q", "mono").replace('class="fld mono"', 'class="fld mono" style="width:110px"'), pair: mb("Pair", "pri"), status: `<span style="display:inline-flex;gap:6px;align-items:center;color:${T2}"><span class="spin"></span>Pairing… checking the certificate</span>` });
      const S3 = `<div style="position:relative">${S2}<div style="position:absolute;inset:0;background:rgba(0,0,0,${dark ? ".35" : ".18"});border-radius:10px"></div><div style="position:absolute;left:100px;top:22px;transform:scale(.92);transform-origin:top left">
        <div class="alert"><h3 style="margin-top:0">First connection to ${HOST}</h3><p>Its certificate is self-signed. Compare the fingerprint with the pairing card in the console.</p><div class="fp">${FP.slice(0, 19)}<br>${FP.slice(20)}</div><div class="bts2">${mb("Cancel")}${mb("Trust This Server", "pri")}</div></div></div></div>`;
      const S4 = fr({ url: fld(URLR), code: `<span style="font-size:12.5px;color:${G}">✓ Paired as Studio Mac</span>`, pair: "", status: `<span style="color:${G}">● Connected · ${HOST} · encrypted · 42 ms</span>`, cont: true });
      const S5 = fr({ url: fld("http://192.168.1.50:9000"), code: fld("KXPT-7M3Q", "mono").replace('class="fld mono"', 'class="fld mono" style="width:110px"'), pair: mb("Pair", "pri"), status: `<span style="color:${C.AMB};display:inline-flex;gap:5px;align-items:center">${g.tri()}Not encrypted — someone on this network could read your dictations and the key.</span>` });
      const cur = `<div class="tile">${img(FR, 620)}</div>`;
      await L.shoot(p, page("#77 · 77-11 — First run: a Connect step before the permissions (layout of #55d)", `${theme} · CURRENT = the installed app's first-run window render (--render-ui 55d) · NEW = the same window size and grouped rows, drawn (app icon cut from the render); step 2 is today's permissions window with “Step 2 of 2”, then Launch at login (Login Items) · [sample] ${HOST}, code, fingerprint`,
        `<div style="display:grid;grid-template-columns:repeat(2,max-content);gap:24px 30px;align-items:start">
          ${col("CURRENT · first run starts with the permissions (assumes 127.0.0.1:9000)", cur)}${col("NEW 1 · Connect: server + pairing code", S1, 1)}
          ${col("NEW 2 · Pairing…", S2, 1)}${col("NEW 3 · the certificate prompt (77-9 B) on top", S3, 1)}
          ${col("NEW 4 · Paired → Continue (to the permissions)", S4, 1)}${col("NEW 5 · plain http on the LAN: the amber line, still allowed", S5, 1)}</div>`),
        path.join(OUT, `p77-11-mac-first-run-${theme}.png`));
    }

    // ================================================================= 77-12 Menu + pill states for an offline / unpaired remote (M4)
    if (want("12")) {
      const curIdle = cropN(MENU, 2120, 40, 186, 656, 580), curNo = cropN(MENU, 2120, 1392, 186, 656, 540), curFail = cropN(MENU, 2120, 716, 872, 656, 630);
      const tail = (open = `Open Whisper ASR on ${HOST}`) => `<div class="ms"></div><div class="mi">Copy Last Transcript</div><div class="mi" style="padding-left:14px">Recent Dictations<kbd>›</kbd></div><div class="ms"></div><div class="mi" style="padding-left:14px">Shortcut Mode<kbd>›</kbd></div><div class="ms"></div><div class="mi">${open}</div><div class="mi">Settings…<kbd>⌘,</kbd></div><div class="ms"></div><div class="mi">Quit Whisper Dictate<kbd>⌘Q</kbd></div>`;
      const keys = (d) => `<div class="mi${d ? " d" : ""}">Start Dictation<kbd>^⌥D</kbd></div><div class="mi${d ? " d" : ""}">Translate into English<kbd>^⌥T</kbd></div>`;
      const stat = (dot, t, s, act) => `<div class="mst"><b>${dot}${t}</b><small>${s}</small></div>${act ? `<div class="mi">${act}</div>` : ""}<div class="ms"></div>`;
      const dot = (c) => `<span class="dot" style="background:${c}"></span>`;
      const stop = `<svg width="10" height="10" viewBox="0 0 24 24" style="flex:none"><circle cx="12" cy="12" r="10" fill="none" stroke="${C.RED}" stroke-width="3"/><path d="M5 19 19 5" stroke="${C.RED}" stroke-width="3"/></svg>`;
      const M = {
        idle: `<div class="menu"><div class="mst"><b style="color:${T2};font-weight:400">Whisper Dictate · Idle</b><small style="margin-left:0">${g.lock(T2).replace("width=\"12\"", "width=\"10\"")} ${HOST} · 42 ms</small></div><div class="ms"></div>${keys()}${tail()}</div>`,
        off: `<div class="menu">${stat(dot(C.RED), `Can't reach ${HOST}`, "Is it awake and on this network? Your takes are kept.", "Try Again")}${keys(true)}<div class="ms"></div><div class="mi">Retry Last Take</div>${tail().replace('<div class="ms"></div>', "")}</div>`,
        refused: `<div class="menu">${stat(dot(C.AMB), "Sign-in refused — pair again", `The key for ${HOST} was revoked or is wrong.`, "Pair Again…")}${keys(true)}${tail()}</div>`,
        changed: `<div class="menu">${stat(stop, "Server certificate changed", "Nothing is sent until you review it.", "Review Certificate…")}${keys(true)}${tail()}</div>`,
        approve: `<div class="menu">${stat(dot(C.AMB), "Approve the server's certificate", `First connection to ${HOST}.`, "Review Certificate…")}${keys(true)}${tail()}</div>`,
      };
      await L.shoot(p, page("#77 · 77-12 — Menu: the server's host in the header + four new states", `${theme} · CURRENT = the installed app's menu facsimile (--render-ui 55a; macOS draws the real NSMenu) · NEW = the same items drawn; only the status block and the Open item change · [sample] ${HOST} · Pair Again… / Review Certificate… open Settings → Server (Review shows the 77-9 window)`,
        `<div style="display:grid;grid-template-columns:repeat(3,max-content);gap:24px 30px;align-items:start">
          ${col("CURRENT · Idle", curIdle)}${col("CURRENT · No app connection", curNo)}${col("CURRENT · after a failed take (Wrong password)", curFail)}
          ${col("NEW · Idle — host + latency, Open … on the host", M.idle, 1)}${col("NEW · remote offline (laptop asleep) — Retry kept", M.off, 1)}${col("NEW · sign-in refused (amber; polling stops)", M.refused, 1)}
          ${col("NEW · certificate changed (red ⊘; hard stop)", M.changed, 1)}${col("NEW · first contact — approve the certificate", M.approve, 1)}
          ${col("Menu bar icon", `<div class="note" style="max-width:300px">Changed certificate: the icon gets today's error badge (as “Can't reach”); refused / approve: the amber badge. No new icon shapes.</div>`, 1)}</div>`),
        path.join(OUT, `p77-12-mac-menu-states-${theme}.png`));
      const cp = (u) => `<div class="crop" style="width:340px;height:75px"><img style="width:340px;left:0;top:0" src="${u}"></div>`;
      const P = (o) => L.pill({ glyph: "none", tone: "error", ...o }, C);
      const ROWS = [
        ["Remote offline / asleep (audio kept)", cp(cantReach.url), P({ title: `Can't reach ${HOST}`, sub: "audio kept — Retry when it's back", buttons: [{ t: "Retry" }], drain: 0.6 })],
        ["Key refused (revoked)", cp(wrongPw.url), P({ title: "Sign-in refused", sub: "pair again in Settings → Server", buttons: [{ t: "Open" }], drain: 0.6 })],
        ["Certificate changed (nothing sent)", cp(cantReach.url), P({ title: "Certificate changed", sub: "nothing was sent · audio kept", buttons: [{ t: "Review" }], drain: 0.6 })],
        ["First contact, not approved yet", cp(cantReach.url), P({ title: "Approve the server", sub: "first connection — check its certificate", buttons: [{ t: "Review" }], drain: 0.6, tone: "" })],
      ];
      const grid = (z) => `<div style="display:grid;grid-template-columns:max-content max-content max-content;gap:${14 * z}px ${30 * z}px;align-items:center">
        <div class="lab">State</div><div class="lab">CURRENT · today's pill for it</div><div class="lab n">NEW</div>
        ${ROWS.map(([l, c, n]) => `<div style="font-size:${15 * z}px;color:#e2e8f0;max-width:${260 * z}px">${l}</div><div style="zoom:${z}">${c}</div><div style="zoom:${z}">${n}</div>`).join("")}</div>`;
      await L.shoot(p, page("#77 · 77-12 — Pill after a take meets a remote problem", `${theme} · Whisper Dictate PillView (300 × 56 pt, 2×) · CURRENT = the installed app's render (--render-ui 55b: “Can't reach the app” / “Wrong password”) · NEW = the same pill fill, only the words and button drawn · [sample] ${HOST}`, grid(1.4)),
        path.join(OUT, `p77-12-mac-pill-states-${theme}.png`));
    }

    // ================================================================= 77-13 Clean up read-only with a key (M5)
    if (want("13")) {
      // the Text model group on the 1680 × 1720 Clean up render: section title y ≈ 940, group 988–1282 (image px)
      const y0 = 936, y1 = 1290;
      const ro = `<div class="ro13" style="position:absolute;left:${446 / 2}px;top:${y0 / 2}px;width:${(1636 - 446) / 2}px;height:${(y1 - y0) / 2}px;background:${K.page};font-family:I,system-ui">
        ${sec("Text model", `<span style="display:inline-flex;gap:5px;align-items:center;font-size:11px;font-weight:400;color:${T2}">${g.lock()}Set in the console</span>`)}
        ${grp(row("Text model", "App-wide: console clean-up and translate use it too.", `<span style="font-size:12.5px;color:${T2}">sample-7b-instruct · LM Studio</span>`),
          row("GPU sharing", "Smart — frees Whisper only when the text model doesn't fit.", `<span style="font-size:12.5px;color:${T2}">Smart</span>`),
          `<div class="row" style="min-height:0;padding:8px 11px;font-size:11px;color:${T2};gap:6px">${g.lock()}<span style="flex:1">Read-only: this Mac signs in with a key. Change them in the console.</span><span class="lnk">Open console ${g.ext}</span></div>`)}</div>`;
      const neu = `<div class="tile" style="position:relative;width:840px">${img(CLN, 840)}${ro}</div>`;
      const z = (h) => `<div class="tile" style="width:${(1636 - 430) / 2 * 1.4}px;height:${(1300 - 920) / 2 * 1.4}px;overflow:hidden"><div style="zoom:1.4;margin-left:-${430 / 2}px;margin-top:-${920 / 2}px;width:840px">${h}</div></div>`;
      await L.shoot(p, page("#77 · 77-13 — Mac Settings → Clean up with a key: text model and GPU sharing read-only", notes("--render-p58 Clean up; its Text model group is the no-model state") + " · NEW = only the Text model group redrawn; with the password, loopback or an open server it stays as today",
        flex(col("CURRENT · pickers (writes need the console password)", `<div class="tile">${img(CLN, 840)}</div>`), col("NEW · signed in with a key", neu, 1)) +
        `<div style="height:22px"></div>` + flex(col("CURRENT · zoom", z(`<div class="tile">${img(CLN, 840)}</div>`)), col("NEW · zoom", z(neu), 1))),
        path.join(OUT, `p77-13-mac-cleanup-readonly-${theme}.png`));
    }
    await p.close();
  }
  await b.close();
})();
