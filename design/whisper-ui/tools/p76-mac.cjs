/**
 * #76 Streaming dictation preview — Whisper Dictate (Mac): 76-1 the live preview in the pill (options A/B/C + states on
 * the recommended one), 76-2 Settings → Recording "Show words while speaking". CURRENT = the installed app's own renders
 * (--render-ui 55b, --render-p58 58b / 58a Recording), copied to review-out/p76/src/; the edit listening pill is the
 * approved #74 drawing. NEW = the same pill / window with only the named part redrawn (see p75-maclib.cjs).
 *   APP_URL=http://<preview IP>:5174 tools/run.sh p76-mac.cjs
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const path = require("path");
const L = require("./p75-maclib.cjs");
const ROOT = path.resolve(__dirname, "..");
const OUT = path.join(ROOT, "review-out/p76");
const SRC = path.join(OUT, "src");
const APP = process.env.APP_URL || "http://host.docker.internal:5174";
const THEMES = process.env.THEME ? [process.env.THEME] : ["light", "dark"];
const CUR = { listen: ["55b", 0, 0], listenT: ["55b", 1, 0], trans: ["55b", 2, 1], done: ["55b", 2, 2] };

// [sample] words: stable (settled) + tentative (may still change)
const EN = ["…the report is ready and I've shared it with the team, so", "you can review it before"];
const EN_SHORT = ["Hi Sam, the report is", "ready and"];
const LONG = ["…the hiring plan, which we agreed to keep flat until", "the budget review in"];
const AR = ["…التقرير جاهز وأرسلته للفريق، ويمكنك", "مراجعته قبل الاجتماع"];
const MIX = ["سأرسل الـ API keys على Slack بعد", "الـ stand‑up"];
const TR = ["ذكّرني أتصل بالبنك بخصوص", "التحويل يوم"];
const ED = ["make it more formal and", "a bit shorter"];

(async () => {
  const F = await L.loadFonts(APP);
  const b = await chromium.launch({ args: ["--disable-dev-shm-usage"] });
  for (const theme of THEMES) {
    const p = await b.newPage({ viewport: { width: 1200, height: 900 }, deviceScaleFactor: 2 });
    const sheets = { "55b": L.b64f(SRC, `55b-pill-${theme}.png`), "58b": L.b64f(SRC, `58b-pill-${theme}.png`) };
    const keys = Object.keys(CUR);
    const boxes = await L.pillBoxes(p, sheets, keys.map((k) => L.cell(...CUR[k])));
    const crop = Object.fromEntries(keys.map((k, i) => [k, boxes[i]]));
    const C = L.colours(theme, crop.done);
    const NEUTRAL = C.T; // dictate bars are neutral (today)
    const CSS = L.css(F, C);
    const cur = (k) => `<div class="crop"><img style="width:340px;left:0;top:0" src="${crop[k].url}"></div>`;
    const rtl = (w) => /[؀-ۿ]/.test(w[0]);
    const words = (w, dim) => `<span class="pv${dim ? " dim" : ""}"${rtl(w) ? ' dir="rtl"' : ""}>${w[0]} <i>${w[1]}</i></span>`;
    const row = (r) => `<span class="g">${L.glyph(r.glyph || "bars", C, r.ink || NEUTRAL)}</span><span class="tx"><span class="t">${r.title}</span><span class="s">${r.sub}</span></span>${r.stop === false ? "" : '<span class="stop"><i></i></span>'}`;
    // A · grows upward to two text lines (300 × 94 pt), the tail kept
    const pvA = (w, r, o = {}) => `<div class="stage"><div class="pc" style="height:94px;border-radius:24px;flex-direction:column;align-items:stretch;gap:0;padding:9px 10px 0 12px">
      <div style="height:34px;overflow:hidden;display:flex;flex-direction:column;justify-content:flex-end;padding:0 6px 0 6px;${rtl(w) ? "text-align:right" : ""}">${words(w, o.dim)}</div>
      <div style="display:flex;align-items:center;gap:12px;height:51px">${row(r)}</div></div></div>`;
    // B · fixed 300 × 56: one line of the newest words replaces line 1, the timer moves to line 2
    const pvB = (w, r) => `<div class="stage"><div class="pc" style="padding-right:10px"><span class="g">${L.glyph(r.glyph || "bars", C, r.ink || NEUTRAL)}</span>
      <span class="tx"><span style="display:flex;justify-content:flex-end;white-space:nowrap;overflow:hidden;font-size:13px;line-height:17px;-webkit-mask-image:linear-gradient(${rtl(w) ? "to left" : "to right"},transparent,#000 22px)"${rtl(w) ? ' dir="rtl"' : ""}>${words(w)}</span><span class="s">${r.title} · ${r.sub}</span></span><span class="stop"><i></i></span></div></div>`;
    // C · today's pill + a caption bubble above it (up to 3 lines)
    const pvC = (w, r) => `<div class="stage" style="padding-top:8px"><div style="position:relative;width:300px;margin-bottom:8px;padding:8px 12px;border-radius:14px;background:${C.BG};box-shadow:inset 0 0 0 1px ${C.rim},0 6px 18px rgba(0,0,0,${C.dark ? ".45" : ".12"});font-size:14px;line-height:19px;max-height:${19 * 3 + 16}px;overflow:hidden;${rtl(w) ? "text-align:right" : ""}">${words(w).replace('class="pv"', 'class="pv" style="font-size:14px;line-height:19px"')}</div>
      <div class="pc" style="padding-right:10px">${row(r)}</div></div>`;
    const R = { glyph: "bars", title: "00:12", sub: "Dictate · English" };
    const RA = { glyph: "bars", title: "00:09", sub: "Dictate · Arabic" };
    const page = (title, note, body) => `<style>${CSS}</style><body style="margin:0;background:${C.page};font:600 22px system-ui;color:#fff;padding:24px;width:max-content">
      <div style="font-size:30px;margin-bottom:6px">${title}</div><div style="font:400 15px system-ui;color:#cbd5e1;margin-bottom:18px;max-width:2300px">${note}</div>${body}</body>`;
    const note = `${theme} · Whisper Dictate 0.1.0 PillView (2×) · CURRENT = the installed app's own render (--render-ui 55b / --render-p58 58b) · NEW = the same pill fill with only the preview drawn in HTML (Inter stands in for SF Pro; colours sampled from the render) · settled words in the normal colour, still-changing words dimmed · [sample] words`;
    const H = (t, blue) => `<div style="font-size:18px;${blue ? "color:#93c5fd" : ""}">${t}</div>`;

    // ------------------------------------------------------------------ 76-1 options
    const SCN = [
      ["English, mid-sentence", cur("listen"), pvA(EN, R), pvB(EN, R), pvC(EN, R)],
      ["Arabic (RTL), tail on the left", cur("listen").replace("", ""), pvA(AR, RA), pvB(AR, RA), pvC(AR, RA)],
      ["A long take — the tail", cur("listen"), pvA(LONG, { ...R, title: "01:48" }), pvB(LONG, { ...R, title: "01:48" }), pvC(LONG, { ...R, title: "01:48" })],
    ];
    await L.shoot(p, page("#76 · 76-1 — Mac pill: live words while you speak (pick one)", note, `<div style="display:grid;grid-template-columns:repeat(5,max-content);gap:14px 34px;align-items:end">
      ${H("")}${H("CURRENT · today: bars only")}${H("A (recommended) · grows to 2 lines (300 × 94 pt)", true)}${H("B · one line in today's 300 × 56 pt", true)}${H("C · a caption bubble above the pill", true)}
      ${SCN.map(([l, ...c]) => `<div style="font-size:16px;color:#e2e8f0;max-width:200px;align-self:center">${l}</div>${c.map((x) => `<div>${x}</div>`).join("")}`).join("")}</div>
      <div style="font:400 16px system-ui;color:#cbd5e1;margin-top:18px;max-width:1700px">A: ~12–16 words, one element, the stop button stays where it is · B: ~6 words, the same size as today, the timer drops to line 2 · C: the most text, but a second floating element that can cover what you are typing into.</div>`),
      path.join(OUT, `p76-1-mac-preview-options-${theme}.png`));

    // ------------------------------------------------------------------ 76-1 states on A
    const editCur = L.pill({ glyph: "bars", ink: C.EDIT, title: "00:03", sub: "Edit · “hey can u send me the file by…”", stop: true }, C);
    const ROWS = [
      ["1 · Before the first words (and in Auto until the language check, ~1.5 s): today's pill", cur("listen"), L.pill({ glyph: "bars", ink: NEUTRAL, title: "00:01", sub: "Dictate · English", stop: true }, C)],
      ["2 · First words (~1.3 s); the pill grows upward", cur("listen"), pvA(EN_SHORT, { ...R, title: "00:02" })],
      ["3 · English — settled vs still changing", cur("listen"), pvA(EN, R)],
      ["4 · Arabic (RTL)", cur("listen"), pvA(AR, RA)],
      ["5 · Arabic + English terms (natural bidi)", cur("listen"), pvA(MIX, { ...RA, title: "00:06" })],
      ["6 · Long take — the tail kept, “…” in front", cur("listen"), pvA(LONG, { ...R, title: "01:48" })],
      ["7 · Translate key — what you say; translated once at release", cur("listenT"), pvA(TR, { glyph: "bars", ink: C.BLUE, title: "00:05", sub: "Translate → English · on release" })],
      ["8 · Edit key — your instruction (the selection is never sent)", editCur, pvA(ED, { glyph: "bars", ink: C.EDIT, title: "00:03", sub: "Edit · “hey can u send me the file by…”" })],
      ["9 · Worker busy > 5 s (Home Assistant / a job): words wait, recording goes on", cur("listen"), pvA(EN, { ...R, title: "00:14", sub: "Dictate · preview paused" }, { dim: true })],
      ["10 · Preview unavailable / stopped (cloud worker, error): today's pill + a word", cur("listen"), L.pill({ glyph: "bars", ink: NEUTRAL, title: "00:12", sub: "Dictate · English · no preview", stop: true }, C)],
      ["11 · Released: the words stay dimmed while the final pass runs", cur("trans"), pvA(EN, { glyph: "spin", ink: NEUTRAL, title: "Transcribing…", sub: "14.2 s of audio · large-v3-turbo", stop: false }, { dim: true })],
      ["12 · Then today's result pill (the final text, which may differ)", cur("done"), `<div class="crop"><img style="width:340px;left:0;top:0" src="${crop.done.url}"></div>`],
    ];
    const grid = (rows, z) => `<div style="display:grid;grid-template-columns:max-content max-content max-content;gap:${14 * z}px ${30 * z}px;align-items:center">
      ${H("State")}${H("CURRENT · today's pill")}${H("NEW · A, live words", true)}
      ${rows.map(([l, c, n]) => `<div style="font-size:${15 * z}px;color:#e2e8f0;max-width:${300 * z}px">${l}</div><div style="zoom:${z}">${c}</div><div style="zoom:${z}">${n}</div>`).join("")}</div>`;
    const note2 = note.replace("· settled", "· row 8 CURRENT = the approved #74 edit pill (drawn; being built) · settled");
    await L.shoot(p, page("#76 · 76-1 — Mac pill: live preview states (drawn on A)", note2, grid(ROWS, 1)), path.join(OUT, `p76-1-mac-preview-states-${theme}.png`));
    await L.shoot(p, page("#76 · 76-1 — Mac pill: live preview states — zoom", note2, grid([ROWS[2], ROWS[3], ROWS[6], ROWS[7], ROWS[8], ROWS[10]], 1.6)), path.join(OUT, `p76-1-mac-preview-states-zoom-${theme}.png`));

    // ------------------------------------------------------------------ 76-2 Settings → Recording
    const set = L.b64f(SRC, `58a-full-recording-${theme}.png`);
    const m = await L.settingsProbe(p, set, 540, 930);
    console.log(theme, "recording", JSON.stringify(m));
    const [d1, d2, d3] = m.lines.filter((y) => y > 600);
    const rowH = d3 - d2;
    const cut = await L.recut(p, set, 402, [{ y0: 0, y1: d3 }, { y0: d2, y1: d3 }, { y0: d3, y1: m.h }], 1300);
    const Y1 = d3, Y2 = d3 + rowH;
    const sw = (y, dis) => `<div style="position:absolute;left:${1528 / 2}px;top:${y / 2}px;width:${(1618 - 1528) / 2}px;height:${54 / 2}px;overflow:hidden;background:${m.card}"><img style="${dis ? "filter:grayscale(1);opacity:.42;" : ""}display:block;width:840px;margin-left:-${1528 / 2}px;margin-top:-${(d3 + 24) / 2}px" src="data:image/png;base64,${set}"></div>`;
    const lab = (y, t, s, sc) => `<div style="position:absolute;left:${462 / 2}px;top:${(y + 6) / 2}px;width:${(1520 - 462) / 2}px;height:${(rowH - 12) / 2}px;background:${m.card}"></div>
      <div style="position:absolute;left:${470 / 2}px;top:${(y + 36) / 2 - 9}px;font-size:13px;color:${C.T}">${t}</div>
      <div style="position:absolute;left:${470 / 2}px;top:${(y + 69) / 2 - 8}px;font-size:11px;color:${sc || C.T2}">${s}</div>`;
    const setNew = (dis) => `<div class="mw" style="position:relative;width:840px"><img style="display:block;width:840px" src="${cut.url}">
      <div style="position:absolute;left:${1420 / 2}px;top:${(Y1 + 6) / 2}px;width:${(1625 - 1420) / 2}px;height:${(rowH - 12) / 2}px;background:${m.card}"></div>
      ${lab(Y1, "Mic bubble", "Hold it to dictate; release to stop.")}${sw(Y1 + 24)}
      ${lab(Y2, "Show words while speaking", dis ? "Turned off in the console — System → Dictation → Live preview." : "Words appear in the pill as you talk; the pasted text is still checked first.")}${dis ? sw(Y2 + 24, true) : ""}</div>`;
    const setCur = `<img style="display:block;width:840px" src="data:image/png;base64,${set}">`;
    const mcol = (l, inner, blue) => `<div><div style="margin:0 0 10px;font-size:20px;${blue ? "color:#93c5fd" : ""}">${l}</div><div style="border-radius:8px;border:1px solid #334155;overflow:hidden;width:max-content">${inner}</div></div>`;
    const snote = `${theme} · Whisper Dictate 0.1.0 Settings window (840 pt, 2×) · CURRENT = the installed app's render (--render-p58 Settings → Recording) · NEW = that render with only the new last row drawn (the Mic bubble row moves up one; its real switch reused) · no approved change touches this page`;
    await L.shoot(p, page("#76 · 76-2 — Mac Settings → Recording: “Show words while speaking” (PREVIEW, on by default)", snote, `<div style="display:flex;gap:30px;align-items:flex-start">
      ${mcol("CURRENT · Settings → Recording", setCur)}${mcol("NEW · Show words while speaking — On", setNew(false), true)}${mcol("NEW · turned off in the console (switch disabled + why)", setNew(true), true)}</div>`), path.join(OUT, `p76-2-mac-settings-preview-${theme}.png`));
    const zc = (img, y0, y1) => `<div style="height:${(y1 - y0) * 1.6}px;width:${(840 - 215) * 1.6}px;overflow:hidden"><div style="zoom:1.6;margin-top:-${y0}px;margin-left:-${215}px">${img}</div></div>`;
    await L.shoot(p, page("#76 · 76-2 — Mac Settings → Recording — zoom", snote, `<div style="display:flex;flex-direction:column;gap:20px">
      ${mcol("CURRENT", zc(setCur, 230, 520))}${mcol("NEW · On", zc(setNew(false), 230, 572), true)}${mcol("NEW · off in the console", zc(setNew(true), 230, 572), true)}</div>`), path.join(OUT, `p76-2-mac-settings-preview-zoom-${theme}.png`));
    await p.close();
  }
  await b.close();
})();
