/**
 * #75 Assistant key — Whisper Dictate (Mac): 75-4 the answer card (options A/B/C) and its states; 75-5 Settings →
 * Shortcuts fourth row + header chip, and the menu items. CURRENT = the installed app's own renders (--render-ui 55a / 55b,
 * --render-p58 58b) and, for Settings, the approved #74 base (p74-4-settings-new-*, drawn by p74-mac.cjs); copied to
 * review-out/p75/src/. NEW = those renders with only the named part redrawn (see p75-maclib.cjs).
 *   APP_URL=http://<preview IP>:5174 tools/run.sh p75-mac.cjs        (the preview only serves the Inter font)
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const path = require("path");
const L = require("./p75-maclib.cjs");
const ROOT = path.resolve(__dirname, "..");
const OUT = path.join(ROOT, "review-out/p75");
const SRC = path.join(OUT, "src");
const APP = process.env.APP_URL || "http://host.docker.internal:5174";
const THEMES = process.env.THEME ? [process.env.THEME] : ["light", "dark"];

// today's nearest pills: [key, sheet, col, row]
const CUR = {
  listen: ["55b", 0, 0], trans: ["55b", 2, 1], clean: ["58b", 1, 0], done: ["55b", 2, 2], copied: ["55b", 0, 3],
  nothing: ["55b", 1, 3], unreach: ["55b", 2, 3], cantx: ["55b", 2, 4], nomodel: ["58b", 2, 1], cleaned: ["58b", 2, 0],
};
const SUM = "<b>Weekly sync: the launch moves to 24 Nov; Sara owns the pricing page.</b>\n• Launch date moved from 17 to 24 Nov (QA needs one more week).\n• Sara updates the pricing page by Thursday.\n• Open question: do we keep the free tier for existing teams?";
const SUM_AR = "<b>اجتماع التخطيط: تأجيل الإطلاق أسبوعاً واحداً.</b>\n• نُقل موعد الإطلاق إلى ٢٤ نوفمبر.\n• سارة تحدّث صفحة الأسعار قبل الخميس.";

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
    const CSS = L.css(F, C);
    const cur = (k, z = 1) => `<div class="crop" style="zoom:${z}"><img style="width:340px;left:0;top:0" src="${crop[k].url}"></div>`;
    const B = (t, o = {}) => `<span class="bt${o.pri ? " pri" : ""}${o.dis ? " dis" : ""}">${t}</span>`;

    // ------------------------------------------------------------------ the answer card (option A) and its relatives
    const card = (o) => `<div class="stage"><div class="card" style="${o.w ? `width:${o.w}px` : ""}">
      <div class="ch"><span class="g">${L.glyph(o.glyph || "ask", C, o.ink)}</span><span class="tx"><span class="t${o.err ? " err" : ""}" dir="auto">${o.title}</span><span class="s" dir="auto">${o.sub || ""}</span></span>${o.x === false ? "" : '<span class="x">✕</span>'}</div>
      ${o.body ? `<div class="cb${o.scroll ? " scroll" : ""}"${o.rtl ? ' dir="rtl"' : ""}>${o.body}</div>` : ""}
      ${o.rows || ""}
      ${o.src ? `<div class="src">${o.src}</div>` : ""}
      ${o.note ? `<div class="cnote">${L.glyph("cloud", C)}<span>${o.note}</span></div>` : ""}
      ${o.foot ? `<div class="cf">${o.foot}</div>` : ""}
      ${o.drain ? `<span class="bar" style="width:${320 * o.drain}px;background:${C.DRAIN};left:20px"></span>` : ""}
      ${o.budget ? `<span class="bar" style="width:${320 * o.budget}px;background:${C.ASK};left:20px"></span>` : ""}
    </div>${o.tip ? `<span class="tip" style="${o.tip.pos}">${o.tip.t}</span>` : ""}</div>`;
    const ansFoot = (extra = "") => `<span class="sp">${extra}</span>${B("Read aloud", { dis: true })}${B("Open recording")}${B("Copy <kbd>↩</kbd>", { pri: true })}`;
    const SRC1 = `Source <a>Weekly sync ↗</a>`;
    const answerA = (o = {}) => card({ title: "Summarise “Weekly sync”", sub: "10 Nov · 42 min · sample-7b-instruct · 6.8 s", body: SUM, src: SRC1, foot: ansFoot(), drain: 0.75, ...o });

    // ------------------------------------------------------------------ 75-4 options A / B / C
    const optA = answerA({ tip: { t: "No voice installed — download one in System → Voices", pos: "left:46px;bottom:-14px" } });
    const optB = `<div class="stage">${L.pill({ glyph: "ask", title: "Answered", sub: "Summarise “Weekly sync”", buttons: [{ t: "Hide" }] }, C).replace('<div class="stage">', "<div>")}
      <div class="panel"><div class="cb" style="padding-top:12px">${SUM}</div><div class="src">${SRC1}</div><div class="cf">${ansFoot()}</div></div></div>`;
    const optC1 = L.pill({ glyph: "ask", title: "Launch moves to 24 Nov; Sara…", sub: "Weekly sync · summary", buttons: [{ t: "Copy" }, { t: "Show all" }], drain: 0.75 }, C);
    const optC2 = `<div class="stage">${L.pill({ glyph: "ask", title: "Launch moves to 24 Nov; Sara…", sub: "Weekly sync · summary", buttons: [{ t: "Copy" }, { t: "Hide" }] }, C).replace('<div class="stage">', "<div>")}
      <div class="panel"><div class="cb" style="padding-top:12px">${SUM}</div><div class="src">${SRC1}</div><div class="cf">${ansFoot()}</div></div></div>`;
    const col = (lab, sub, html, blue) => `<div><div style="font-size:20px;margin-bottom:4px;${blue ? "color:#93c5fd" : ""}">${lab}</div><div style="font:400 14px system-ui;color:#cbd5e1;margin-bottom:10px;max-width:420px">${sub}</div>${html}</div>`;
    const note = `${theme} · Whisper Dictate 0.1.0 (2×) · CURRENT = the installed app's own PillView render (--render-ui 55b / --render-p58 58b), the nearest state it has today · NEW = drawn in HTML on the same pill fill (Inter stands in for SF Pro; colours sampled from the render; metrics from Pill.swift) · [sample] question and answer`;
    const page = (title, body, maxw = 2400) => `<style>${CSS}</style><body style="margin:0;background:${C.page};font:600 22px system-ui;color:#fff;padding:24px;width:max-content">
      <div style="font-size:30px;margin-bottom:6px">${title}</div><div style="font:400 15px system-ui;color:#cbd5e1;margin-bottom:18px;max-width:${maxw}px">${note}</div>${body}</body>`;
    await L.shoot(p, page("#75 · 75-4 — Mac: where the answer shows (pick one) · the “summarise my last recording” answer", `<div style="display:flex;gap:40px;align-items:flex-start">
      ${col("CURRENT · today's nearest: a result pill", "Done · pasted (8 s, Copy). Today the pill never shows more than two lines.", cur("done"))}
      ${col("A (recommended) · the pill grows into a card", "One floating element: 360 pt wide, the answer under the same header, max 8 lines then scrolls; Copy is the default (↩); Esc closes. Read aloud disabled without a voice (tooltip).", optA, true)}
      ${col("B · the pill + a panel under it", "The pill says “Answered”, a separate panel carries the answer; two things to place and dismiss.", optB, true)}
      ${col("C · the gist in the pill, Show all opens the panel", "Left: the pill alone (one line of the answer). Right: after Show all. Two steps to read any answer.", `<div style="display:flex;gap:20px;align-items:flex-start">${optC1}${optC2}</div>`, true)}
    </div>`), path.join(OUT, `p75-4-mac-answer-options-${theme}.png`));

    // ------------------------------------------------------------------ 75-4 states, drawn on A
    const ROWS = [
      ["1 · Listening for the question", "listen", L.pill({ glyph: "bars", title: "00:02", sub: "Ask about your recordings", stop: true }, C)],
      ["2 · Thinking (the understood line as soon as it is known)", "trans", L.pill({ glyph: "spin", title: "Thinking…", sub: "Summarise “Weekly sync” · 42 min", dismiss: true }, C)],
      ["3 · Running — a long summary (progress; × or Esc cancels)", "clean", L.pill({ glyph: "spin", title: "Summarising… part 2 of 4", sub: "“Weekly sync” · sample-7b-instruct", dismiss: true, budget: 0.5 }, C)],
      ["4 · Answer (stays until Esc, a click away or the next key; 30 s after the last hover)", "done", answerA({ tip: { t: "No voice installed — download one in System → Voices", pos: "left:46px;bottom:-14px" } })],
      ["5 · Answer — Arabic (RTL), sources numbered", "done", card({ title: "لخّص «تخطيط الإطلاق»", sub: "٩ نوفمبر · ٢٨ دقيقة · sample-7b-instruct", body: SUM_AR, rtl: true, src: "المصدر <a>تخطيط الإطلاق ↗</a>", foot: ansFoot(), drain: 0.75 })],
      ["6 · Answer with a cloud Text model (A2) — the cloud note", "done", card({ title: "What did we say about the budget?", sub: "Last week · 2 recordings · OpenCode Go · 4.1 s", body: "You agreed to cap the Q1 tools budget at 4 000 and to review it again in January [1]. Ahmed asked for the hosting costs to be split per team [2].", src: "Sources <a>[1] Weekly sync 13:32 ↗</a> <a>[2] Budget review 01:35 ↗</a>", note: "Answered by OpenCode Go (cloud): the matching transcript lines left this Mac. Audio stayed here.", foot: ansFoot(), drain: 0.75 })],
      ["7 · Confirm — documents (always; names the provider)", "nomodel", card({ glyph: "alert", title: "Generate documents?", sub: "“Weekly sync” · 42 min · expires in 2:00", body: "Uses <b>Claude · Anthropic</b> — a paid cloud call. The transcript is sent to Anthropic; the documents open in the console when they're ready.", foot: `<span class="sp"></span>${B("Cancel <kbd>esc</kbd>")}${B("Generate <kbd>↩</kbd>", { pri: true })}` })],
      ["8 · Confirm — a long summary (> 30 min)", "nomodel", card({ glyph: "alert", title: "Summarise a 64-min recording?", sub: "“All-hands” · 10 Nov · expires in 2:00", body: "About 3 minutes on sample-7b-instruct. You can keep working; the answer shows here.", foot: `<span class="sp"></span>${B("Cancel <kbd>esc</kbd>")}${B("Summarise <kbd>↩</kbd>", { pri: true })}` })],
      ["9 · Choose one (2–3 matches; keys 1–3)", "nomodel", card({ glyph: "list", title: "Which “design review”?", sub: "3 recordings match · expires in 2:00", rows: `<div class="rows"><div class="row on"><span class="k">1</span>Design review<small>10 Nov · 35 min</small></div><div class="row"><span class="k">2</span>Design review — follow-up<small>6 Nov · 18 min</small></div><div class="row"><span class="k">3</span>Design review notes<small>2 Nov · 9 min</small></div></div>`, foot: `<span class="sp">Press 1–3</span>${B("Cancel <kbd>esc</kbd>")}` })],
      ["10 · Refused — not something it does (8 s)", "nothing", L.pill({ glyph: "info", title: "I can't do that", sub: "Try “summarise my last recording”", drain: 0.7 }, C)],
      ["11 · No match (8 s)", "nothing", L.pill({ glyph: "info", title: "Couldn't find “design sync”", sub: "No recording has that name", drain: 0.7 }, C)],
      ["12 · Needs a text model (summaries, questions)", "nomodel", L.pill({ glyph: "none", tone: "error", title: "Needs a text model", sub: "Set one in the console", buttons: [{ t: "Set Up" }], drain: 0.7 }, C)],
      ["13 · Failed — took too long / model failed", "cantx", L.pill({ glyph: "none", tone: "error", title: "The answer took too long", sub: "Nothing changed · 2:05", buttons: [{ t: "Retry" }], drain: 0.7 }, C)],
      ["14 · Documents running → ready", "cleaned", `<div style="display:flex;gap:16px">${L.pill({ glyph: "spin", title: "Writing documents…", sub: "“Weekly sync” · Claude · Anthropic", dismiss: true, budget: 0.35 }, C)}${L.pill({ glyph: "doc", ink: C.ASK, title: "Documents ready", sub: "Meeting notes · Translation", buttons: [{ t: "Open" }], drain: 0.7 }, C)}</div>`],
      ["15 · Reading aloud (only with a voice installed)", "done", L.pill({ glyph: "speaker", title: "Reading aloud…", sub: "Paradee · 0:12 of 0:41", buttons: [{ t: "Stop" }] }, C)],
      ["16 · Expired question / app restarted", "nothing", L.pill({ glyph: "info", title: "That question expired", sub: "Ask again", drain: 0.7 }, C)],
    ];
    const grid = (rows, z) => `<div style="display:grid;grid-template-columns:max-content max-content max-content;gap:${14 * z}px ${30 * z}px;align-items:start">
      <div style="font-size:18px">State</div><div style="font-size:18px">CURRENT · today's nearest pill</div><div style="font-size:18px;color:#93c5fd">NEW · assistant (on A)</div>
      ${rows.map(([lab, k, html]) => `<div style="font-size:${15 * z}px;color:#e2e8f0;max-width:${260 * z}px;padding-top:${18 * z}px">${lab}</div><div style="zoom:${z}">${cur(k)}</div><div style="zoom:${z}">${html}</div>`).join("")}</div>`;
    await L.shoot(p, page("#75 · 75-4 — Mac pill: assistant states (drawn on A; teal = the assistant)", grid(ROWS, 1)), path.join(OUT, `p75-4-mac-pill-states-${theme}.png`));
    await L.shoot(p, page("#75 · 75-4 — Mac pill: assistant states — zoom", grid([ROWS[0], ROWS[2], ROWS[3], ROWS[6], ROWS[8], ROWS[9]], 1.6)), path.join(OUT, `p75-4-mac-pill-states-zoom-${theme}.png`));

    // ------------------------------------------------------------------ 75-5 Settings → Shortcuts (base = approved #74)
    const set = L.b64f(SRC, `p74-4-settings-new-${theme}.png`);
    const m = await L.settingsProbe(p, set, 540, 960);
    console.log(theme, "settings", JSON.stringify(m));
    const [d1, d2, d3] = m.lines.filter((y) => y > 600);
    const rowH = d3 - d2;
    const cut = await L.recut(p, set, 402, [{ y0: 0, y1: 418 }, { fill: 417, h: 56 }, { y0: 418, y1: d3 }, { y0: d2, y1: d3 }, { y0: d3, y1: m.h }], 1300);
    const Y = d3 + 56; // the cloned row's top (image px)
    const T = C.T, T2 = C.T2, INK = C.dark ? "#e5e5ea" : "#1d1d1f";
    const ov = `<div style="position:absolute;left:${462 / 2}px;top:${(Y + 8) / 2}px;width:${(1250 - 462) / 2}px;height:${(rowH - 16) / 2}px;background:${m.card}"></div>
      <div style="position:absolute;left:${470 / 2}px;top:${(Y + 34) / 2 - 9}px;font-size:13px;color:${T}">Ask assistant</div>
      <div style="position:absolute;left:${470 / 2}px;top:${(Y + 73) / 2 - 8}px;font-size:11px;color:${T2}">Press, ask about your recordings.</div>
      <div style="position:absolute;left:${1330 / 2}px;top:${(Y + 30) / 2}px;width:${(1505 - 1330) / 2}px;height:21px;background:${m.field}"></div>
      <div style="position:absolute;left:${1330 / 2}px;top:${(Y + 32) / 2}px;width:${(1495 - 1330) / 2}px;text-align:center;font-size:14px;font-weight:600;letter-spacing:.5px;color:${INK}">⌃⌥A</div>
      <span style="position:absolute;left:${611 / 2}px;top:${424 / 2}px;display:inline-flex;align-items:center;gap:6px;height:22px;padding:0 10px;border-radius:11px;border:1px solid ${m.chipEdge};background:${m.chip};color:${T};font-size:12.5px;white-space:nowrap"><b style="font-weight:600;letter-spacing:.5px">⌃⌥A</b>${L.glyph("ask", C).replace('width="22" height="22"', 'width="12" height="12"')}Ask assistant</span>`;
    const setNew = `<div class="mw" style="position:relative;width:840px"><img style="display:block;width:840px" src="${cut.url}">${ov}</div>`;
    const setCur = `<img style="display:block;width:840px" src="data:image/png;base64,${set}">`;

    // ------------------------------------------------------------------ 75-5 the menu (Idle; base = approved #74 Edit row)
    const menu = L.b64f(SRC, `55a-menu-${theme}.png`);
    const MX = 712, MY0 = 150, MY1 = 790, TR = [326, 372], CL = [396, 442];
    await p.setContent(`<img id="m" src="data:image/png;base64,${menu}">`);
    const mc = await p.evaluate(async ([tr]) => {
      const img = document.getElementById("m"); await img.decode();
      const c = document.createElement("canvas"); c.width = img.naturalWidth; c.height = img.naturalHeight;
      const g = c.getContext("2d"); g.drawImage(img, 0, 0);
      const d = g.getImageData(400, Math.round((tr[0] + tr[1]) / 2), 1, 1).data;
      return "#" + [d[0], d[1], d[2]].map((v) => v.toString(16).padStart(2, "0")).join("");
    }, [TR]);
    const mslice = (y0, y1, extra = "") => `<div class="mw" style="position:relative;height:${(y1 - y0) / 2}px;overflow:hidden;width:${MX / 2}px"><img style="display:block;width:1060px;margin-top:-${y0 / 2}px" src="data:image/png;base64,${menu}">${extra}</div>`;
    const relabel = (row, left, right) => mslice(row[0], row[1], `<div style="position:absolute;left:${80 / 2}px;top:2px;width:${(668 - 80) / 2}px;height:${(row[1] - row[0]) / 2 - 4}px;background:${mc}"></div>
      <div style="position:absolute;left:${92 / 2}px;top:${(row[1] - row[0]) / 4 - 9}px;font-size:13px;color:${T}">${left}</div>
      ${right ? `<div style="position:absolute;right:${(MX - 662) / 2}px;top:${(row[1] - row[0]) / 4 - 9}px;font-size:13px;color:${T2}">${right}</div>` : ""}`);
    const menuBase = `${mslice(MY0, TR[1])}${relabel(TR, "Edit Selection by Voice", "⌃⌥E")}${mslice(TR[1], MY1)}`;
    const menuNew = `${mslice(MY0, TR[1])}${relabel(TR, "Edit Selection by Voice", "⌃⌥E")}${relabel(TR, "Ask Assistant", "⌃⌥A")}${mslice(TR[1], CL[1])}${relabel(CL, "Last Answer…", "")}${mslice(CL[1], MY1)}`;
    const mcol = (lab, inner, blue, z = 1) => `<div><div style="margin:0 0 10px;font-size:20px;${blue ? "color:#93c5fd" : ""}">${lab}</div><div style="zoom:${z};border-radius:8px;border:1px solid #334155;overflow:hidden;width:max-content">${inner}</div></div>`;
    const snote = `${theme} · Whisper Dictate 0.1.0 Settings window (840 pt, 2×) and menu facsimile · CURRENT = the installed app's render (--render-p58 Settings → Shortcuts, --render-ui 55a menu) WITH the approved #74 Edit selection row / chip / menu item drawn in (p74-mac.cjs; being built) · NEW = that base + only the Ask assistant row, its header chip and the two menu items`;
    const page2 = (title, body) => `<style>${CSS}</style><body style="margin:0;background:${C.page};font:600 22px system-ui;color:#fff;padding:24px;width:max-content">
      <div style="font-size:30px;margin-bottom:6px">${title}</div><div style="font:400 15px system-ui;color:#cbd5e1;margin-bottom:18px;max-width:2300px">${snote}</div>${body}</body>`;
    await L.shoot(p, page2("#75 · 75-5 — Mac: fourth shortcut “Ask assistant ⌃⌥A” in Settings → Shortcuts + the menu items", `<div style="display:flex;gap:30px;align-items:flex-start">
      ${mcol("CURRENT · Settings → Shortcuts (#74 base)", setCur)}${mcol("NEW · + Ask assistant ⌃⌥A row · header chip", setNew, true)}
      ${mcol("CURRENT · menu, Idle (#74 base)", menuBase)}${mcol("NEW · Ask Assistant ⌃⌥A · Last Answer… (after an answer)", menuNew, true)}</div>`), path.join(OUT, `p75-5-mac-settings-menu-${theme}.png`));
    const zc = (img, y0, y1, w0 = 215) => `<div style="height:${(y1 - y0) * 1.6}px;width:${(840 - w0) * 1.6}px;overflow:hidden"><div style="zoom:1.6;margin-top:-${y0}px;margin-left:-${w0}px">${img}</div></div>`;
    await L.shoot(p, page2("#75 · 75-5 — Mac: Settings → Shortcuts and menu — zoom", `<div style="display:flex;flex-direction:column;gap:20px">
      ${mcol("CURRENT · Settings → Shortcuts (#74 base)", zc(setCur, 60, 480))}${mcol("NEW · + Ask assistant ⌃⌥A · header chip", zc(setNew, 60, 540), true)}
      <div style="display:flex;gap:30px">${mcol("CURRENT · menu (#74 base)", menuBase, false, 1.6)}${mcol("NEW · Ask Assistant ⌃⌥A · Last Answer…", menuNew, true, 1.6)}</div></div>`), path.join(OUT, `p75-5-mac-settings-menu-zoom-${theme}.png`));
    await p.close();
  }
  await b.close();
})();
