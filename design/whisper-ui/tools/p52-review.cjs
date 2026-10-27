/**
 * #52 Structure pass — CURRENT vs NEW on the REAL console (design only, read-only).
 *   JOB=<job-id> design/whisper-ui/tools/run.sh p52-review.cjs            (APP_PORT defaults to 9000)
 *   ONLY=a,b,c,d,e,f THEME=light|dark  … to limit the run.
 * CURRENT = the real page; NEW = the same page after changes/52x-*.js. Every capture first runs
 * changes/52-pre-sample.js, which swaps the owner's transcript lines and /Users/<name> paths for SAMPLE text.
 * Non-GET requests are aborted and provider model/test routes stubbed (p52-lib.cjs).
 */
const { chromium, fs, path, OUT, open, inject, b64, wait } = require("./p52-lib.cjs");
const JOB = process.env.JOB;
if (!JOB) throw new Error("JOB=<job id> is required (a finished job with a clean-up run)");
const ONLY = (process.env.ONLY || "a,b,c,d,e,f").split(",");
const THEMES = process.env.THEME ? [process.env.THEME] : ["light", "dark"];
const SAMPLE = "Transcript lines are SAMPLE text (privacy); rows, buttons, layout and numbers are the real app.";

async function shot(b, theme, vp, hash, { change, opts, clip, full, before } = {}) {
  // clip may be a function(page) → rect, e.g. the bounding box of one element
  const { ctx, p } = await open(b, theme, vp, hash);
  await inject(p, "52-pre-sample.js").catch(() => {});
  if (before) await before(p);
  await wait(p, 300);
  if (typeof clip === "function") clip = await clip(p);
  const sh = async () => b64(p, clip ? { clip } : full ? { fullPage: true } : {});
  const cur = await sh();
  let nu = null;
  if (change) { for (const [f, o] of [].concat(change.map ? change : [[change, opts]])) await inject(p, f, o); nu = await sh(); }
  await ctx.close();
  return { cur, nu };
}

/** left/right may be arrays of base64 images (stacked inside the side). */
async function pairN(b, out, L, R, o = {}) {
  const side = (imgs, lab, col) => `<div style="flex:1;min-width:0"><div style="margin-bottom:10px;color:${col}">${lab}</div>${[].concat(imgs).map((s) => `<img style="width:100%;border-radius:8px;border:1px solid #334155;display:block;margin-bottom:14px" src="data:image/png;base64,${s}">`).join("")}</div>`;
  const p = await b.newPage({ viewport: { width: o.w || 2400, height: 600 }, deviceScaleFactor: o.dsf || 1 });
  await p.setContent(`<body style="margin:0;background:${o.theme === "dark" ? "#05080d" : "#0f172a"};font:600 24px system-ui;color:#fff;padding:24px">
    <div style="font-size:30px;margin-bottom:6px">${o.title || ""}</div><div style="font:400 19px system-ui;color:#cbd5e1;margin-bottom:18px">${o.note || ""}</div>
    <div style="display:flex;gap:36px;align-items:flex-start;${o.stack ? "flex-direction:column" : ""}">${side(L, o.ll || "CURRENT · real app", "#fff")}${side(R, o.rl || "NEW · injected on the real page", "#93c5fd")}</div></body>`);
  await wait(p, 400);
  await p.screenshot({ path: path.join(OUT, out), fullPage: true });
  await p.close();
  console.log("wrote", out);
}

(async () => {
  const b = await chromium.launch();
  const job = `#/job/${JOB}`;
  for (const t of THEMES) {
    const T = t === "dark" ? " · dark" : " · light";
    if (ONLY.includes("a")) {
      const d = await shot(b, t, "desktop", `#/cleanup/${JOB}`, { change: "52a-nav-map.js", clip: { x: 0, y: 0, width: 520, height: 300 } });
      await pairN(b, `52a-sidebar-desktop-${t}.png`, d.cur, d.nu, { theme: t, w: 2000, title: "52a · Sidebar on the Clean up page, 2560 × 1440 (zoomed)" + T, note: "Today no item is highlighted on Compare / Clean up. NEW: Search folds into History, a transcript highlights History, Notes (P9) gets its slot, System + API under Settings." });
      const m = await shot(b, t, "phone", "#/history", { change: "52a-nav-map.js", clip: { x: 0, y: 0, width: 390, height: 130 } });
      await pairN(b, `52a-tabs-phone-${t}.png`, m.cur, m.nu, { theme: t, w: 1700, title: "52a · Phone tabs, 390 × 844" + T, note: "5 tabs → 4 (Search lives in History). Tabs share the row evenly." });
    }
    if (ONLY.includes("b")) {
      const clip = { x: 232, y: 60, width: 1560, height: 440 };
      const h = await shot(b, t, "desktop", "#/history", { clip });
      const s = await shot(b, t, "desktop", "#/search", { clip });
      const n = await shot(b, t, "desktop", "#/history", { change: [["52a-nav-map.js"], ["52b-history-search.js", { q: "budget" }]], clip });
      const n0 = await shot(b, t, "desktop", "#/history", { change: [["52b-history-search.js", { q: "" }]], clip });
      await pairN(b, `52b-history-search-desktop-${t}.png`, [h.cur, s.cur], [n0.nu, n.nu], { theme: t, w: 2600, stack: false, title: "52b · Search folds into History, 2560 × 1440 (content area)" + T, note: "CURRENT: History (file names) and Search (what was said) are two pages with two bars and different date defaults. NEW: one bar + Language · Date · Model · Source · Status. Top = empty field (today's table + Model, Source); bottom = “budget” typed. Rows are the real jobs; snippets are SAMPLE." });
      const hp = await shot(b, t, "phone", "#/history", { change: [["52a-nav-map.js"], ["52b-history-search.js", { q: "budget" }], ["52f-phone.js"]] });
      await pairN(b, `52b-history-search-phone-${t}.png`, hp.cur, hp.nu, { theme: t, w: 1700, title: "52b · History + search on a phone, 390 × 844" + T, note: "NEW shown with 52a tabs and 52f rows. Snippets SAMPLE." });
    }
    if (ONLY.includes("c")) {
      const d = await shot(b, t, "desktop", job, { change: [["52a-nav-map.js"], ["52c-transcript-hub.js", { tab: "transcript" }]] });
      await pairN(b, `52c-hub-desktop-${t}.png`, d.cur, d.nu, { theme: t, w: 2600, stack: true, title: "52c · The transcript page is the hub, 2560 × 1440" + T, note: "CURRENT: a transcript opens under the New transcription card + KPIs, Compare and Clean up are separate pages. NEW: one recording per page, tabs Transcript · Compare models · Clean up · Summary (later Speakers P4, Action items P5). " + SAMPLE });
      const z = await shot(b, t, "desktop", job, { change: [["52c-transcript-hub.js", { tab: "transcript" }]], before: async (p) => { await p.evaluate(() => window.scrollTo(0, 0)); } });
      const c0 = await shot(b, t, "desktop", `#/cleanup/${JOB}`, { clip: { x: 232, y: 0, width: 2328, height: 560 } });
      const c1 = await shot(b, t, "desktop", job, { change: [["52a-nav-map.js"], ["52c-transcript-hub.js", { tab: "cleanup" }]], clip: { x: 232, y: 0, width: 2328, height: 560 } });
      await pairN(b, `52c-cleanup-tab-desktop-${t}.png`, c0.cur, c1.nu, { theme: t, w: 2600, stack: true, title: "52c · Clean up as a tab of the transcript, 2560 × 1440 (top)" + T, note: "Same real Clean up card, moved under the transcript's tab strip. #/cleanup/{id} keeps working and opens this tab." });
      const s1 = await shot(b, t, "desktop", job, { change: [["52c-transcript-hub.js", { tab: "summary" }]], clip: { x: 232, y: 0, width: 2328, height: 600 } });
      await pairN(b, `52c-summary-tab-desktop-${t}.png`, z.cur, s1.nu, { theme: t, w: 2600, stack: true, ll: "CURRENT · real app (no summary anywhere)", rl: "NEW · Summary tab, P9 placeholder (not built)", title: "52c · Where the P9 AI Summary lands" + T, note: "Summary is a tab of the transcript, not a new page." });
      const m = await shot(b, t, "phone", job, { change: [["52a-nav-map.js"], ["52c-transcript-hub.js", { tab: "transcript" }]] });
      await pairN(b, `52c-hub-phone-${t}.png`, m.cur, m.nu, { theme: t, w: 1700, title: "52c · Transcript page on a phone, 390 × 844 (first screen)" + T, note: "CURRENT: the transcript's header starts 1.6 screens down. NEW: it is the first thing on the page. " + SAMPLE });
    }
    if (ONLY.includes("d")) {
      const clip = { x: 232, y: 190, width: 2328, height: 460 };
      const a = await shot(b, t, "desktop", "#/", { change: [["52d-simple-transcribe.js", { open: false }]], clip });
      const o = await shot(b, t, "desktop", "#/", { change: [["52d-simple-transcribe.js", { open: true }]], clip: { x: 232, y: 190, width: 2328, height: 520 } });
      await pairN(b, `52d-transcribe-desktop-${t}.png`, a.cur, [a.nu, o.nu], { theme: t, w: 2600, stack: true, rl: "NEW · closed (top) and Options open (bottom)", title: "52d · New transcription with one primary action, 2560 × 1440 (card)" + T, note: "One filled button (● Record ▾), Upload file and From a link beside it; Language · Worker · Model · Names · Microphone · Source · Live move behind Options (card top-right); the summary line says what will be used." });
      const m = await shot(b, t, "phone", "#/", { change: [["52d-simple-transcribe.js", { open: false }]], before: async (p) => { await p.evaluate(() => document.querySelector(".newcard")?.scrollIntoView()); } });
      await pairN(b, `52d-transcribe-phone-${t}.png`, m.cur, m.nu, { theme: t, w: 1700, title: "52d · New transcription on a phone, 390 × 844" + T, note: "Card scrolled to the top of the screen on both sides." });
    }
    if (ONLY.includes("e")) {
      const tb = { x: 232, y: 60, width: 1200, height: 130 };
      const e1 = await shot(b, t, "desktop", "#/history", { change: "52e-consistency.js", clip: tb });
      await pairN(b, `52e1-toolbar-heights-${t}.png`, e1.cur, e1.nu, { theme: t, w: 2400, stack: true, title: "52e · 1 — one control height per toolbar (History, zoomed)" + T, note: "Field 30 · language seg 40 · selects 30 px in one row → all 32 px (shipped .seg.sm sizing)." });
      const cc = { x: 232, y: 60, width: 2328, height: 200 };
      const e2a = await shot(b, t, "desktop", `#/cleanup/${JOB}`, { change: "52e-consistency.js", clip: cc });
      const e2j = await shot(b, t, "desktop", "#/", { clip: async (p) => { const r = await p.evaluate(() => { const el = [...document.querySelectorAll(".card.job [role=alert], .card.job div")].find((e) => /^Clean up failed/.test(e.textContent.trim()) && e.getBoundingClientRect().height < 80); el?.scrollIntoView({ block: "center" }); const b = el?.getBoundingClientRect(); return b ? { x: b.x - 8, y: b.y - 8, width: b.width + 16, height: b.height + 16 } : null; }); return r || { x: 232, y: 0, width: 1400, height: 120 }; } });
      await pairN(b, `52e2-failure-pattern-${t}.png`, [e2a.cur, e2j.cur], e2a.nu, { theme: t, w: 2600, stack: true, ll: "CURRENT · Clean up page (top) vs the job card's strip for the same kind of failure (bottom)", rl: "NEW · Clean up page uses the job card's strip", title: "52e · 2 — one failure pattern" + T, note: "Real failed clean-up runs on the owner's console." });
      const fill = async (p) => { await p.fill("#p-history .toolbar input", "zzqx"); await wait(p, 1500); };
      const e3 = await shot(b, t, "desktop", "#/history", { change: "52e-consistency.js", clip: { x: 232, y: 60, width: 1300, height: 330 }, before: fill });
      const e3s = await shot(b, t, "desktop", "#/search", { clip: { x: 860, y: 60, width: 1300, height: 330 } });
      await pairN(b, `52e3-empty-states-${t}.png`, [e3.cur, e3s.cur], e3.nu, { theme: t, w: 2600, ll: "CURRENT · History empty result (top) vs Search empty state (bottom)", rl: "NEW · History uses the Search pattern", title: "52e · 3 — one empty-state pattern" + T, note: "History filtered by a word that matches nothing (typed into the real field; GET only)." });
      const e4 = await shot(b, t, "desktop", "#/", { change: "52e-consistency.js", clip: { x: 232, y: 330, width: 2328, height: 1040 } });
      await pairN(b, `52e4-one-primary-${t}.png`, e4.cur, e4.nu, { theme: t, w: 2600, stack: true, title: "52e · 4 — one filled primary per view (Transcribe)" + T, note: "Choose file and Upload another are both filled blue on one screen → Upload another uses the soft split the Documents button ships. Moot if 52c is approved." });
    }
    if (ONLY.includes("f")) {
      const h = await shot(b, t, "phone", "#/history", { change: "52f-phone.js" });
      await pairN(b, `52f1-history-phone-${t}.png`, h.cur, h.nu, { theme: t, w: 1700, title: "52f · 1 — History rows at 390 × 844" + T, note: "Status and Open start off-screen in a sideways-scrolling table; names wrap to 3 lines → 2-line rows, the row opens the job, ⋯ keeps the menu." });
      const k = await shot(b, t, "phone", "#/", { change: "52f-phone.js" });
      await pairN(b, `52f2-transcribe-phone-${t}.png`, k.cur, k.nu, { theme: t, w: 1700, title: "52f · 2 — status cards at 390 × 844" + T, note: "Four KPI cards + runtime line → one status line with Details (System)." });
      const j = await shot(b, t, "phone", job, { change: "52f-phone.js", before: async (p) => { await p.evaluate(() => { const e = document.querySelector(".segs"); if (e) window.scrollTo(0, e.getBoundingClientRect().top + scrollY - 160); }); } });
      await pairN(b, `52f3-targets-phone-${t}.png`, j.cur, j.nu, { theme: t, w: 1700, title: "52f · 3 — touch targets on the job page, 390 × 844" + T, note: "30 px view toggle, timestamp chips and line-edit buttons, 26 px Try again → 40 px. " + SAMPLE });
    }
  }
  await b.close();
})();
