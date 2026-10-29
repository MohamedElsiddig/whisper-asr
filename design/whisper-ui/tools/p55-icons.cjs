/**
 * #55a icon directions — writes one SVG per state per direction to mockups/p55-icons/<dir>/<state>.svg and renders
 * the variants sheet review-out/p55-mac-dictate/55a-icon-variants-{light,dark}.png. Design only; no app access.
 * 18 pt grid (viewBox 0 0 18 18), every coordinate a multiple of 0.5 pt, so it is pixel-snapped at @2x.
 * Template-image rules: single colour (currentColor), states differ by SHAPE; dimming uses alpha only.
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");
const ROOT = path.resolve(__dirname, "..");
const SRC = path.join(ROOT, "mockups/p55-icons");
const OUT = path.join(ROOT, "review-out/p55-mac-dictate");
const STATES = ["idle", "recording", "transcribing", "translating", "error", "offline"];
const LABEL = { idle: "Idle", recording: "Recording", transcribing: "Transcribing", translating: "Translating", error: "Error", offline: "No app" };

const S = (d, w = 1.75, extra = "") => `<path d="${d}" fill="none" stroke="currentColor" stroke-width="${w}" stroke-linecap="round" stroke-linejoin="round"${extra}/>`;
const F = (d, extra = "") => `<path d="${d}" fill="currentColor"${extra}/>`;
// A shape with parts knocked out: `cut` is drawn black inside a mask (alpha only — safe for template images).
let uid = 0;
const knock = (shape, cut) => { const id = "k" + ++uid; return `<mask id="${id}"><rect width="18" height="18" fill="#fff"/>${cut}</mask><g mask="url(#${id})">${shape}</g>`; };
const cutS = (d, w = 1.5) => `<path d="${d}" fill="none" stroke="#000" stroke-width="${w}" stroke-linecap="round" stroke-linejoin="round"/>`;
const cutC = (cx, cy, r) => `<circle cx="${cx}" cy="${cy}" r="${r}" fill="#000"/>`;
// Badges in the top-right, with a 1 pt gap cut out of the base.
const gap = (base) => knock(base, cutC(14.5, 3.5, 4.6));
const B = {
  dot: `<circle cx="14.5" cy="3.5" r="2.5" fill="currentColor"/>`,
  arrow: S("M11 3.5h6M14.5 1l2.5 2.5-2.5 2.5", 1.5),
  bang: `<path fill-rule="evenodd" fill="currentColor" d="M14.5 0a3.5 3.5 0 1 0 0 7 3.5 3.5 0 0 0 0-7Zm-.75 1.25h1.5v2.75h-1.5Zm0 3.5h1.5v1.25h-1.5Z"/>`,
  off: `<circle cx="14.5" cy="3.5" r="2.75" fill="none" stroke="currentColor" stroke-width="1.25"/>` + S("M12.5 5.5l4-4", 1.25),
};
const dim = (g) => `<g opacity=".45">${g}</g>`;

const MIC_O = S("M9 2a2.25 2.25 0 0 0-2.25 2.25v4a2.25 2.25 0 0 0 4.5 0v-4A2.25 2.25 0 0 0 9 2Z", 1.5);
const MIC_F = F("M9 2a2.25 2.25 0 0 0-2.25 2.25v4a2.25 2.25 0 0 0 4.5 0v-4A2.25 2.25 0 0 0 9 2Z");
const STAND = S("M4.25 8.5a4.75 4.75 0 0 0 9.5 0M9 13.5v2.5M7.25 16h3.5", 1.5);

// ---------- the directions ----------
const bars = (w = 1.75) => S("M2 7.5v3M5.5 5v8M9 2.5v13M12.5 5v8M16 7.5v3", w);
const tile = `<rect x="0.5" y="0.5" width="17" height="17" rx="4.5" fill="currentColor"/>`;
const tileBars = () => knock(tile, cutS("M4.5 8v2M7 6v6M9.5 4v10M12 6v6M14.5 8v2".replace(/M(\d+(\.\d+)?)/g, (m, x) => "M" + (parseFloat(x) - 0.5)), 1.5));
const tileDots = () => knock(tile, cutC(5, 9, 1.4) + cutC(9, 9, 1.4) + cutC(13, 9, 1.4));
const bubble = "M5 1.5h8A3.5 3.5 0 0 1 16.5 5v4.5A3.5 3.5 0 0 1 13 13H8.5l-4 3.5V13A3.5 3.5 0 0 1 1.5 9.5V5A3.5 3.5 0 0 1 5 1.5Z";
const bubbleBars = "M6 6.5v2M9 5v5M12 6.5v2";
const W = "M1.5 4.5 5 14l4-7.5 4 7.5 3.5-9.5";
const caret = S("M4.5 2.5v13M2.5 2.5h4M2.5 15.5h4", 1.6);
const caretBold = `<rect x="3" y="2" width="3" height="14" rx="1" fill="currentColor"/>`;
const arcs2 = S("M9 6a4.25 4.25 0 0 1 0 6M12 3.5a8 8 0 0 1 0 11", 1.6);
const arcs3 = S("M9 6.5a3.5 3.5 0 0 1 0 5M11.75 4.25a6.5 6.5 0 0 1 0 9.5M14.5 2a9.5 9.5 0 0 1 0 14", 1.5);
const inner = S("M5.75 6a4.25 4.25 0 0 0 0 6M12.25 6a4.25 4.25 0 0 1 0 6", 1.6);
const outer = S("M3 3.5a8 8 0 0 0 0 11M15 3.5a8 8 0 0 1 0 11", 1.6);

const DIRS = [
  { id: "mic", name: "CURRENT (rejected) · microphone", why: "The approved #42c mic set, redrawn on the 18 pt grid for comparison.", s: {
    idle: MIC_O + STAND, recording: MIC_F + STAND, transcribing: gap(MIC_F + STAND) + B.dot, translating: gap(MIC_F + STAND) + B.arrow,
    error: gap(MIC_O + STAND) + B.bang, offline: gap(dim(MIC_O + STAND)) + B.off } },
  { id: "bars", name: "1 · Voice bars (brand mark)", rec: true,
    why: "The console's own 5-bar mark; recording turns it into the app's logo tile, so the menu bar, the console and the app icon are one family.", s: {
    idle: bars(), recording: tileBars(), transcribing: tileDots(), translating: gap(tileBars()) + B.arrow,
    error: gap(bars()) + B.bang, offline: gap(dim(bars())) + B.off } },
  { id: "bubble", name: "2 · Speech bubble + wave", why: "Says 'speech becomes text'; states live inside the bubble — filled while it listens, dashed when the app is gone.", s: {
    idle: S(bubble, 1.5) + S(bubbleBars, 1.5), recording: knock(F(bubble), cutS(bubbleBars, 1.5)), transcribing: knock(F(bubble), cutC(5.5, 7.25, 1.25) + cutC(9, 7.25, 1.25) + cutC(12.5, 7.25, 1.25)),
    translating: gap(knock(F(bubble), cutS(bubbleBars, 1.5))) + B.arrow, error: S(bubble, 1.5) + S("M9 4.5v3.25", 1.75) + `<circle cx="9" cy="10" r="1" fill="currentColor"/>`,
    offline: S(bubble, 1.5, ' stroke-dasharray="2 2.25"') } },
  { id: "caret", name: "3 · Cursor + sound (dictate at the cursor)", why: "The text caret is where the words land; the right half is a status slot (waves, dots, arrow, !, ⊘) — no badges needed.", s: {
    idle: caret + arcs2, recording: caretBold + arcs3, transcribing: caret + `<circle cx="9.5" cy="9" r="1.25" fill="currentColor"/><circle cx="12.75" cy="9" r="1.25" fill="currentColor"/><circle cx="16" cy="9" r="1.25" fill="currentColor"/>`,
    translating: caret + S("M8.5 9h8M13.5 6l3 3-3 3", 1.6), error: caret + S("M12.5 4v5.5", 1.9) + `<circle cx="12.5" cy="13" r="1.15" fill="currentColor"/>`,
    offline: dim(caret) + `<circle cx="12.5" cy="9" r="3.75" fill="none" stroke="currentColor" stroke-width="1.4"/>` + S("M9.85 11.65l5.3-5.3", 1.4) } },
  { id: "w", name: "4 · W-wave monogram", why: "A 'W' drawn as one sound wave — a name mark; recording puts it in a solid disc like an on-air badge.", s: {
    idle: S(W, 1.75), recording: knock(`<circle cx="9" cy="9" r="8.5" fill="currentColor"/>`, cutS("M4 6.5 6.5 12.5 9 8l2.5 4.5L14 6.5", 1.6)),
    transcribing: gap(knock(`<circle cx="9" cy="9" r="8.5" fill="currentColor"/>`, cutS("M4 6.5 6.5 12.5 9 8l2.5 4.5L14 6.5", 1.6))) + B.dot,
    translating: gap(knock(`<circle cx="9" cy="9" r="8.5" fill="currentColor"/>`, cutS("M4 6.5 6.5 12.5 9 8l2.5 4.5L14 6.5", 1.6))) + B.arrow,
    error: gap(S(W, 1.75)) + B.bang, offline: gap(dim(S(W, 1.75))) + B.off } },
  { id: "ripple", name: "5 · Sound ripple", why: "A voice spreading outwards: more rings while it listens, a dashed ring while it works, a circular arrow to translate.", s: {
    idle: `<circle cx="9" cy="9" r="1.75" fill="currentColor"/>` + inner, recording: `<circle cx="9" cy="9" r="2.5" fill="currentColor"/>` + inner + outer,
    transcribing: `<circle cx="9" cy="9" r="1.75" fill="currentColor"/><circle cx="9" cy="9" r="5.75" fill="none" stroke="currentColor" stroke-width="1.6" stroke-dasharray="2.6 2.2"/>`,
    translating: `<circle cx="9" cy="9" r="1.75" fill="currentColor"/>` + S("M14.5 9A5.5 5.5 0 1 1 12.9 5.1", 1.6) + S("M10.6 4.4l2.4.6-.6 2.4", 1.6),
    error: S("M9 5v4.5", 1.9) + `<circle cx="9" cy="12.75" r="1.15" fill="currentColor"/>` + inner,
    offline: dim(inner) + `<circle cx="9" cy="9" r="2.75" fill="none" stroke="currentColor" stroke-width="1.3"/>` + S("M7 11l4-4", 1.3) } },
];

const svgFile = (inner) => `<svg xmlns="http://www.w3.org/2000/svg" width="18" height="18" viewBox="0 0 18 18" color="#000">${inner}</svg>\n`;
for (const d of DIRS) {
  fs.mkdirSync(path.join(SRC, d.id), { recursive: true });
  for (const st of STATES) fs.writeFileSync(path.join(SRC, d.id, `${st}.svg`), svgFile(d.s[st]));
}

const icon = (inner, px) => `<svg viewBox="0 0 18 18" width="${px}" height="${px}" style="display:block;color:inherit">${inner}</svg>`;
const wifi = `<svg viewBox="0 0 24 24" width="15" height="15"><path d="M3 9.5a13 13 0 0 1 18 0M6 12.8a8.6 8.6 0 0 1 12 0M9 16a4.2 4.2 0 0 1 6 0" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"/><circle cx="12" cy="19" r="1.6" fill="currentColor"/></svg>`;
const cc = `<svg viewBox="0 0 24 24" width="15" height="15"><rect x="3" y="5" width="18" height="5.5" rx="2.75" fill="none" stroke="currentColor" stroke-width="1.6"/><circle cx="7.6" cy="7.75" r="1.7" fill="currentColor"/><rect x="3" y="13.5" width="18" height="5.5" rx="2.75" fill="none" stroke="currentColor" stroke-width="1.6"/><circle cx="16.4" cy="16.25" r="1.7" fill="currentColor"/></svg>`;
const bar = (d, dark) => `<div class="mb ${dark ? "dk" : "lt"}"><span class="o">${wifi}</span>${STATES.map((s) => `<span class="it">${icon(d.s[s], 18)}</span>`).join("")}<span class="o">${cc}</span><span class="clk">Thu 10:42</span></div>`;

const html = (theme) => `<!doctype html><html><head><meta charset="utf-8"><style>
body{margin:0;background:${theme === "dark" ? "#0b0f14" : "#eef0f3"};color:${theme === "dark" ? "#e5e7eb" : "#111827"};font:13px/1.4 "Inter","DejaVu Sans",sans-serif}
.wrap{width:1560px;padding:22px 24px 28px}
h1{font-size:20px;margin:0 0 4px}.sub{font-size:12px;color:${theme === "dark" ? "#9aa3af" : "#6b7280"}}
.row{display:grid;grid-template-columns:300px 430px 1fr;gap:22px;align-items:center;padding:14px 16px;margin-top:10px;border-radius:12px;background:${theme === "dark" ? "#141a21" : "#fff"};border:1px solid ${theme === "dark" ? "#263040" : "#e5e7eb"}}
.row.rec{border:2px solid #2563eb;box-shadow:0 0 0 4px rgba(37,99,235,.15)}
.row.cur{opacity:.92;background:${theme === "dark" ? "#1a1416" : "#fbf5f5"}}
.nm{font-weight:700;font-size:14px}.why{font-size:11.5px;color:${theme === "dark" ? "#b6bcc6" : "#4b5563"};margin-top:4px}
.star{display:inline-block;background:#2563eb;color:#fff;border-radius:6px;padding:2px 7px;font-size:11px;font-weight:700;margin-top:6px}
.rej{display:inline-block;background:#b91c1c;color:#fff;border-radius:6px;padding:2px 7px;font-size:11px;font-weight:700;margin-top:6px}
.mb{height:24px;display:flex;align-items:center;gap:6px;padding:0 10px;font:500 13px "Inter",sans-serif;border-radius:6px;margin:3px 0}
.mb.lt{background:linear-gradient(90deg,#c9dcf0,#eadcef 60%,#f4e3c9);color:#000}
.mb.dk{background:linear-gradient(90deg,#1c2d4a,#3a2546 60%,#1a1f2c);color:#fff}
.mb .it{width:30px;height:22px;display:grid;place-items:center;border-radius:5px}
.mb .o{width:24px;display:grid;place-items:center;opacity:.95}
.mb .clk{margin-left:6px;white-space:nowrap}
.lbls{display:flex;gap:6px;padding:0 10px 0 40px;font-size:8.5px;color:${theme === "dark" ? "#8b93a0" : "#6b7280"}}
.lbls span{width:30px;text-align:center;white-space:nowrap;overflow:visible}
.z{display:flex;gap:10px}
.z div{text-align:center;font-size:10px;color:${theme === "dark" ? "#8b93a0" : "#6b7280"}}
.z .g{width:80px;height:80px;border-radius:10px;display:grid;place-items:center;margin-bottom:3px;color:${theme === "dark" ? "#fff" : "#000"};
 background-color:${theme === "dark" ? "#1e2630" : "#fff"};background-image:linear-gradient(45deg,${theme === "dark" ? "#263040" : "#eceef1"} 25%,transparent 25%,transparent 75%,${theme === "dark" ? "#263040" : "#eceef1"} 75%),linear-gradient(45deg,${theme === "dark" ? "#263040" : "#eceef1"} 25%,transparent 25%,transparent 75%,${theme === "dark" ? "#263040" : "#eceef1"} 75%);background-size:9px 9px;background-position:0 0,4.5px 4.5px;border:1px solid ${theme === "dark" ? "#263040" : "#e5e7eb"}}
.hdr{display:grid;grid-template-columns:300px 430px 1fr;gap:22px;padding:14px 16px 0;font-size:10.5px;font-weight:700;letter-spacing:.05em;text-transform:uppercase;color:${theme === "dark" ? "#8b93a0" : "#6b7280"}}
.foot{margin-top:14px;font-size:12px;color:${theme === "dark" ? "#b6bcc6" : "#4b5563"}}
</style></head><body><div class="wrap">
<h1>55a · Menu-bar icon — five new directions (owner rejected the mic)</h1>
<div class="sub">macOS template images: one colour, state = shape, 18 pt in a 24 pt menu bar. Bars below are true size (18 pt) at @2x, in a light and a dark menu bar.
Every coordinate sits on a 0.5 pt grid, so each glyph is pixel-snapped at @2x. Sources: <code>design/whisper-ui/mockups/p55-icons/&lt;direction&gt;/&lt;state&gt;.svg</code>. Theme of this sheet: ${theme}.</div>
<div class="hdr"><span>Direction</span><span>Menu bar at true size · light / dark · states 1–6</span><span>4× glyph</span></div>
${DIRS.map((d) => `<div class="row${d.rec ? " rec" : ""}${d.id === "mic" ? " cur" : ""}"><div><div class="nm">${d.name}</div><div class="why">${d.why}</div>${d.rec ? '<span class="star">★ Recommended</span>' : ""}${d.id === "mic" ? '<span class="rej">CURRENT (rejected)</span>' : ""}</div>
<div>${bar(d, false)}${bar(d, true)}<div class="lbls">${STATES.map((s, i) => `<span>${i + 1}</span>`).join("")}</div></div>
<div class="z">${STATES.map((s) => `<div><div class="g">${icon(d.s[s], 72)}</div>${STATES.indexOf(s) + 1} · ${LABEL[s]}</div>`).join("")}</div></div>`).join("")}
<div class="foot"><b>Pick: 1 · Voice bars.</b> It is already the brand (the console's 5-bar logo), it reads at 16 pt because it is just five vertical strokes, and its recording state is the logo tile itself — the same mark can later replace the Linux tray icon (symbolic SVG, same shapes) and stay the console's brand mark; not changed here.</div>
</div></body></html>`;

(async () => {
  const b = await chromium.launch();
  for (const theme of ["light", "dark"]) {
    const p = await b.newPage({ viewport: { width: 1608, height: 900 }, deviceScaleFactor: 2 });
    await p.setContent(html(theme));
    await p.waitForTimeout(300);
    await p.screenshot({ path: path.join(OUT, `55a-icon-variants-${theme}.png`), fullPage: true });
    await p.close();
    console.log("wrote", `55a-icon-variants-${theme}.png`);
  }
  await b.close();
})();
