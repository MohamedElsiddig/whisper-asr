/**
 * #78 Speakers (P4) — CURRENT vs NEW captures on the real current web source (VITE_MOCK preview in Docker,
 * container p78-mockvite). [sample] lines, names, scores and counts come from tools/p78-sample.cjs; the preview's
 * own mock data fills the rest. Read-only: every non-GET is aborted (POST /api/search is answered from the sample,
 * never forwarded), /api/events is cut so nothing re-renders under the prototype, provider /models and /test stubbed.
 *   APP_URL=http://<p78-mockvite IP>:5174 tools/run.sh p78-review.cjs        ONLY=1,2 · THEME=light · (VP via 2nd arg: desktop|phone)
 * Per change: p78-<n>-<slug>-<vp>-<theme>.png (CURRENT | recommended NEW, the page), …-zoom-… (every option next to
 * CURRENT, zoomed on the part that changes) and, where the change has states, p78-<n>S-states-<vp>-<theme>.png.
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");
const S = require("./p78-sample.cjs");
const APP = process.env.APP_URL || "http://host.docker.internal:5178";
const ROOT = path.resolve(__dirname, "..");
const OUT = path.join(ROOT, "review-out/p78");
fs.mkdirSync(OUT, { recursive: true });
const JS = fs.readFileSync(path.join(ROOT, "changes/78-speakers.js"), "utf8");
const VP = { desktop: { width: 2560, height: 1440 }, phone: { width: 390, height: 844 } };
const ONLY = (process.env.ONLY || "").split(",").filter(Boolean);
const THEMES = process.env.THEME ? [process.env.THEME] : ["light", "dark"];
const VPS = process.argv[2] ? [process.argv[2]] : ["desktop", "phone"];
const wait = (p, ms) => p.waitForTimeout(ms);
const MEET = "01JMOCKCONV", CALL = "01JMOCKCALL";
const D = {
  meet: { segs: S.meetingSegments(), speakers: S.MEETING_SPEAKERS },
  call: { segs: S.callSegments(), speakers: S.CALL_SPEAKERS },
  people: S.PEOPLE, counts: S.VOICE_COUNTS, searchSpeakers: S.SEARCH_SPEAKERS, haSpeakers: S.HA_SPEAKERS,
};
const JM = `#/job/${MEET}`, JC = `#/job/${CALL}`;
const LBL = "base on both sides = today + 78-1 C (chat bubbles, approved by the owner 11 Nov)";
const LBLC = "base on both sides = 78-1 C (approved): transcript lines are drawn as bubbles";

const SC = [
  { id: "1", slug: "speaker-labels", hash: JM, rec: 1, zoom: "ol.segs", zoomH: 1300,
    t: "78-1 · Speaker labels and colours in the transcript (pick one)",
    cols: [
      { lab: "CURRENT · an upload has no speakers: one undivided list" },
      { lab: "A (recommended) · a name chip where the speaker changes; a thin colour bar on their next lines", chg: ["labelsA"] },
      { lab: "B · a name column (no chips), names only where the speaker changes", chg: ["labelsB"] },
      { lab: "C · chat bubbles (You on the right) — the P9 layout option", chg: ["labelsC"] },
    ] },
  { id: "2", slug: "name-a-speaker", hash: JM, base: ["labelsC"], rec: 1, scroll: `ol.segs li[data-idx="5"]`, sheet: true,
    zoom: `ol.segs li[data-idx="5"], ol.segs li[data-idx="6"], .p78-pop`, zoomN: 3, zoomH: 900, note: LBL,
    t: "78-2 · Name a speaker: click the name on a bubble group → rename for this recording, pick or add a person, This is me, Remember this voice",
    cols: [{ lab: "CURRENT* · bubbles (78-1 C), names can't be changed" }, { lab: "NEW · click the name on top of a bubble group → Name popover (phone: sheet) · one Save", chg: ["rename"] }] },
  { id: "3", slug: "remember-voice-consent", hash: JM, base: ["labelsC"], rec: 1, scroll: `ol.segs li[data-idx="5"]`, sheet: true, zoom: `.li-dlg, ol.segs li[data-idx="5"], ol.segs li[data-idx="6"]`, zoomN: 2, zoomH: 900, note: LBL,
    t: "78-3 · Remember this voice: a one-time consent notice per person (voiceprints are biometric)",
    cols: [{ lab: "CURRENT* · no voices are kept" }, { lab: "NEW · after Save with “Remember this voice” ticked", chg: ["consent"] }],
    states: [["first", "First time for a person — full notice + “agreed” tick (required)"], ["again", "Later people — short form, tick still required"], ["me", "This is me — no tick needed"],
      ["short", "Too little speech (< 30 s) — can't remember yet"], ["done", "Remembered — toast; older recordings matched"]], stChg: ["labelsC", "consent"], stZoom: `.li-dlg, .p78-strip, ol.segs li[data-idx="5"], ol.segs li[data-idx="6"]` },
  { id: "4", slug: "move-one-line", hash: JM, base: ["labelsC"], rec: 1, scroll: `ol.segs li[data-idx="6"]`,
    zoom: `ol.segs li[data-idx="4"], ol.segs li[data-idx="5"], ol.segs li[data-idx="6"], ol.segs li[data-idx="7"], .p78-menu`, zoomN: 5, zoomH: 900, note: LBL,
    t: "78-4 · Change the speaker of one line (wrong split on a single line), keyboard reachable",
    cols: [{ lab: "CURRENT* · bubbles (78-1 C), a wrong line can't be moved" }, { lab: "NEW · a small ▾ on the bubble (hover / focus) opens “This line” — a moved line is tagged", chg: ["lineMove"] }] },
  { id: "5", slug: "speakers-tab", hash: `${JM}?tab=summary`, rec: 1, note: LBLC, zoom: ".jtabs, .jpanel:not([hidden])", zoomN: 2, zoomH: 1000,
    t: "78-5 · The Speakers tab on the transcript page (reserved by #52c): who spoke, how much, recognised, remember, merge, re-run",
    cols: [{ lab: "CURRENT · Transcript (bubbles, 78-1 C) · Compare models · Clean up · Summary", hash: JM, chg: ["labelsC"] }, { lab: "NEW · Speakers after Transcript (count chip), its panel", chg: ["tab"] }],
    states: [["running", "Finding speakers (the transcript is usable)"], ["rerun", "Re-run speakers — how many people + renames kept"], ["failed", "Couldn't find speakers"], ["gone", "Audio deleted — rename and merge only"],
      ["skipped", "Under 1 minute — not looked for"], ["one", "Only one voice found"]], stChg: ["tab"], stZoom: ".jpanel:not([hidden])" },
  { id: "6", slug: "finding-speakers-status", hash: JM, base: ["labelsCNone"], rec: 1, note: "base on both sides = 78-1 C; before speakers are found the bubbles have no names (one neutral group on the left)", zoom: ".card.job.hub", zoomH: 760,
    t: "78-6 · While speakers are being found: the transcript is ready at once; a quiet line, a dot on the Speakers tab",
    cols: [{ lab: "CURRENT* · bubbles without names, nothing says speakers are coming" }, { lab: "NEW · Finding speakers… line under the toolbar + tab dot", chg: ["status"] }],
    states: [["queued", "Waiting (another recording first)"], ["running", "Finding speakers…"], ["done", "Done — the line goes, named bubbles appear (78-1 C)"], ["failed", "Failed — Try again; the transcript is fine"], ["skipped", "Skipped (< 1 min) — no line, no tab"]], stBase: ["labelsCNone"], stChg: ["status"], stZoom: ".card.job.hub", stH: 760 },
  { id: "7", slug: "calls-split-others", hash: JC, rec: 1, note: LBLC, zoom: "ol.segs", zoomH: 1300,
    t: "78-7 · Calls: You stays; Others is split into people (pick how unnamed people are called)",
    cols: [
      { lab: "CURRENT* · You / Others (bubbles, 78-1 C)", chg: ["callTodayC"] },
      { lab: "A (recommended) · You · Speaker 1 · Speaker 2 (same words as uploads)", chg: ["callAC"] },
      { lab: "B · You · Others 1 · Others 2 (says which side)", chg: ["callBC"] },
    ] },
  { id: "8", slug: "several-people-one-mic", hash: "#/", base: ["openOptions"], rec: 1, zoom: ".ropts", zoomH: 700,
    t: "78-8 · “Several people at this mic” — split your side of a call too (A60)",
    cols: [{ lab: "CURRENT · Options → Source: Mic + call audio" }, { lab: "NEW · a “Your side” tick under Source", chg: ["oneMic"] }],
    states: [["rerunCall", "After the call: Speakers tab → Re-run speakers has the same tick"]], stChg: ["tab"], stHash: `${JC}?tab=summary`, stZoom: ".jpanel:not([hidden])" },
  { id: "9", slug: "call-echo-hidden", hash: JC, rec: 1, note: LBLC, zoom: ".acts.tb, ol.segs", zoomN: 2, zoomH: 1300,
    t: "78-9 · Call echo: lines your mic picked up from the speakers are hidden (reversible), with one line saying why (A59)",
    cols: [{ lab: "CURRENT* · echo lines repeat the call on You (no headphones)", chg: ["callTodayC"] }, { lab: "NEW · hidden + a note + Hidden lines: 3 (show)", chg: ["echo", "callTodayC"] }],
    states: [["shown", "Shown — dimmed, tagged “hidden · echo”"], ["off", "Hide call echo switched off"]], stChg: ["echo", "callTodayC"], stZoom: ".acts.tb, ol.segs" },
  { id: "10", slug: "transcription-defaults", hash: "#/system?sec=transcription", rec: 1, zoom: ".sysd-nav, section.systrans", zoomN: 2, zoomH: 1100,
    t: "78-10 · Settings: Find speakers (automatic, > 1 min) and Hide call echo, in Transcription defaults (#71-8)",
    cols: [{ lab: "CURRENT · Transcription defaults" }, { lab: "NEW · two switch rows, tile says “speakers on”", chg: ["defaults"] }] },
  { id: "11", slug: "people-voices-placement", hash: "#/system?tab=dictionary", rec: 2, zoom: ".sysd", zoomH: 1200,
    t: "78-11 · Where People & voices lives (pick one; same section in each place)",
    cols: [
      { lab: "CURRENT · System → Dictionary (one tile)" },
      { lab: "A · System → Storage & access, a fifth tile", chg: ["placeA"], hash: "#/system?tab=storage" },
      { lab: "B (recommended) · System → Dictionary, a second tile next to the words", chg: ["placeB"] },
      { lab: "C · its own page “People” in the sidebar (and a 6th phone tab)", chg: ["placeC"], hash: "#/dictation", zoom: "aside.side, main.page", zoomN: 2, pzoom: "nav.mtabs, main.page" },
    ] },
  { id: "12", slug: "person-voices-forget", hash: "#/dictation", rec: 1, zoom: "main.page", zoomN: 2, zoomH: 1400,
    note: "base on both sides = 78-11 C (its own People page, approved) + #79 Notes in the sidebar (approved)", pzoom: "nav.mtabs, main.page",
    t: "78-12 · A person on the People page: voices (enrol / remove), recognise in recordings and Home Assistant, find in old recordings; Forget all voices",
    cols: [{ lab: "CURRENT* · the People page (78-11 C), list closed", chg: ["pageC"] }, { lab: "NEW · Sara opened: voices, record a sample, find, delete", chg: ["personC"] }],
    states: [["record", "Record a voice sample (30 s, agreed tick)"], ["found", "Find in past recordings → result"], ["forget", "Forget all voices — confirm with counts"], ["forgot", "After forgetting"], ["empty", "No people yet"]],
    stChg: ["personC"], stZoom: "main.page, .li-dlg" },
  { id: "12T", slug: "nav-notes-people", hash: "#/dictation", rec: 1, zoom: "aside.side", zoomN: 2, zoomH: 560, pzoom: "header.top, nav.mtabs",
    note: "base = today's build; NEW adds both approved nav items: Notes (#79) and People (78-11 C)",
    t: "78-12T · Navigation with Notes and People: sidebar Transcribe · History · Notes · Dictation · People | System · API; phone: one tab row that scrolls sideways",
    cols: [{ lab: "CURRENT · 5 phone tabs, 5 sidebar items" }, { lab: "NEW · 7 items; phone row scrolls, People scrolled into view, edges fade", chg: ["pageC"] }],
    states: [["tabsStart", "Phone row at its start (on History): API is a swipe away; the right edge fades"]], stChg: ["navNotesPeople"], stHash: "#/history", stZoom: "header.top, nav.mtabs" },
  { id: "13", slug: "names-in-exports", hash: JM, base: ["labelsC", "openCopy"], note: LBLC, rec: 1, zoom: ".acts.tb .tgrp:has(.mbtn), .tbmenu", zoomN: 2, zoomH: 700,
    t: "78-13 · Speaker names in Copy, Download (txt / srt / vtt / json) and documents",
    cols: [{ lab: "CURRENT · an upload: “Copy with timestamps”, no names anywhere" }, { lab: "NEW · names in every copy and download", chg: ["exports"] }],
    states: [["outputs", "What you get (txt, srt, a document's action items)"]], stBase: ["labelsC", "openCopy"], stChg: ["exports"], stZoom: ".p78-spp" },
  { id: "14", slug: "history-who-said-it", hash: "#/history?q=Saturday", rec: 1, zoom: "main.page .card", zoomH: 760,
    t: "78-14 · History: search hits say who said it; filter by person",
    cols: [{ lab: "CURRENT · snippets without a speaker" }, { lab: "NEW · name chip on each hit + an “Anyone” filter", chg: ["history"] }] },
  { id: "15", slug: "ha-who-is-speaking", hash: "#/system?sec=home-assistant", base: ["haDetails"], rec: 1, zoom: "div:has(> .tw > table.ha-rq)", zoomH: 900,
    t: "78-15 · Home Assistant → Last requests: who was speaking (a guess, never a lock) — D1 of the plan",
    cols: [{ lab: "CURRENT · Assist EN → Details → Last requests" }, { lab: "NEW · a Speaker column (name + match) and one line on what it is", chg: ["ha"] }] },
];
const CAP = "[sample] data: names, lines, scores, voices and requests are invented (tools/p78-sample.cjs); the rest is the VITE_MOCK preview's own sample data. Read-only, non-GET aborted.";

function patchJob(j) {
  if (!j || typeof j !== "object") return j;
  if (j.id === MEET) {
    const segs = S.meetingSegments().map(({ k, ...x }) => x);
    Object.assign(j, { segments: segs, segment_count: segs.length, audio_sec: S.MEETING_SEC, language: "en", language_req: "en", filtered_count: 0, processing_sec: 13.2, speed_x: 23.6 });
  } else if (j.id === CALL) {
    const segs = S.callSegments().map(({ k, echo, ...x }) => x);
    Object.assign(j, { segments: segs, segment_count: segs.length, audio_sec: S.CALL_SEC, language: "en", language_req: "en", filtered_count: 0, hidden_count: null, processing_sec: 6.9, speed_x: 13.9 });
  }
  if (j.segments === undefined) delete j.segments;
  return j;
}

async function guard(ctx) {
  await ctx.route("**/*", async (r) => {
    const req = r.request();
    const u = new URL(req.url());
    const json = (b) => r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(b) });
    if (u.pathname === "/api/search" && req.method() === "POST") return json(S.search({ id: MEET, filename: "conversation.m4a", created_at: new Date(Date.now() - 4 * 60000).toISOString() }));
    if (!["GET", "HEAD", "OPTIONS"].includes(req.method())) return r.abort();
    // /api/events passes through to the preview (aborting it shows "Reconnecting…" in the top bar)
    if (/\/api\/providers\/[^/]+\/(models|test)/.test(u.pathname)) return json({ models: [], fetched_at: new Date().toISOString(), source: "cache" });
    if (u.pathname === "/api/vocabulary") return json(S.VOCAB);
    if (u.pathname === "/api/wyoming") return json(S.wyoming());
    if (u.pathname === "/api/wyoming/network") return json(S.WY_NETWORK);
    if (u.pathname === `/api/jobs/${MEET}` || u.pathname === `/api/jobs/${CALL}`) {
      const res = await r.fetch();
      return json(patchJob(await res.json()));
    }
    if (u.pathname === "/api/jobs") {
      const res = await r.fetch();
      const b = await res.json();
      (b.items || b.jobs || []).forEach(patchJob);
      return json(b);
    }
    return r.fallback();
  });
}

async function open(b, theme, vp, sc, chgs, state, hash) {
  const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, colorScheme: theme });
  await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); localStorage.setItem("transcriptView", "timestamps"); } catch {} }, theme);
  await guard(ctx);
  const p = await ctx.newPage();
  p.on("pageerror", (e) => console.log("  pageerror:", String(e.message).slice(0, 200)));
  p.on("console", (m) => { if (/p78/.test(m.text())) console.log("  console:", m.text().slice(0, 300)); });
  await p.goto(APP + "/" + hash, { waitUntil: "load", timeout: 30000 });
  await wait(p, 2600);
  if (chgs.length) {
    await p.evaluate((s) => { window.__S78 = s; window.__S78_APPLIED = false; }, { chgs, state, D });
    await p.addScriptTag({ content: JS });
    await p.waitForFunction(() => window.__S78_APPLIED === true, null, { timeout: 30000 }).catch(() => console.log("!! inject", sc.id));
  }
  if (sc.scroll) await p.evaluate((q) => { const e = document.querySelector(q); if (e) { e.scrollIntoView({ block: innerWidth <= 700 ? "start" : "center" }); if (innerWidth > 700) scrollBy(0, -40); else scrollBy(0, -120); } }, sc.scroll);
  await wait(p, 400);
  return { ctx, p };
}

async function grow(p, vp) {
  const full = await p.evaluate(() => { let mx = document.documentElement.scrollHeight; document.querySelectorAll("*").forEach((e) => { if (e.clientHeight > innerHeight * 0.6 && e.scrollHeight > e.clientHeight + 4 && /auto|scroll/.test(getComputedStyle(e).overflowY)) mx = Math.max(mx, e.scrollHeight + e.getBoundingClientRect().top); }); return Math.ceil(mx); });
  if (full > VP[vp].height) { await p.setViewportSize({ width: VP[vp].width, height: Math.min(full + 10, 9000) }); await wait(p, 400); }
}
const rectOf = (p, sel, n) => p.evaluate(([q, n]) => {
  const els = [...document.querySelectorAll(q)].filter((x) => (x.offsetParent || getComputedStyle(x).position === "fixed") && getComputedStyle(x).display !== "none").slice(0, n || 1);
  if (!els.length) return null;
  const rs = els.map((e) => e.getBoundingClientRect());
  const x = Math.min(...rs.map((r) => r.x)), y = Math.min(...rs.map((r) => r.y));
  const x2 = Math.max(...rs.map((r) => r.right)), y2 = Math.max(...rs.map((r) => r.bottom));
  return { x: x + scrollX, y: y + scrollY, w: x2 - x, h: y2 - y };
}, [sel, n]);
// one retry: the machine is shared with other review runs, so a screenshot can time out once
const b64 = async (p, o) => {
  try { return (await p.screenshot({ timeout: 60000, ...(o || {}) })).toString("base64"); }
  catch (e) { console.log("  retry screenshot:", String(e.message).split("\n")[0]); await p.waitForTimeout(1500); return (await p.screenshot({ timeout: 90000, ...(o || {}) })).toString("base64"); }
};

async function compose(b, file, cols, { title, note, theme, w, stack }) {
  const p = await b.newPage({ viewport: { width: 1200, height: 800 }, deviceScaleFactor: 1 });
  const bg = theme === "dark" ? "#05080d" : "#0f172a";
  const html = cols.map(([lab, imgs], i) => `<div style="flex:none"><div style="margin:0 0 10px;font-size:26px;max-width:${stack ? 2400 : 1400}px;${i ? "color:#93c5fd" : ""}">${lab}</div>${imgs.map((s) => `<img data-w="${w}" style="display:block;margin:0 0 14px;border-radius:8px;border:1px solid #334155" src="data:image/png;base64,${s}">`).join("")}</div>`).join("");
  await p.setContent(`<body style="margin:0;background:${bg};font:600 24px system-ui;color:#fff;padding:24px;width:max-content">
    <div style="font-size:36px;margin-bottom:6px;max-width:2600px">${title}</div><div style="font:400 19px system-ui;color:#cbd5e1;margin-bottom:18px;max-width:2400px">${note}</div>
    <div style="display:flex;gap:36px;align-items:flex-start;${stack ? "flex-direction:column" : ""}">${html}</div></body>`);
  await p.evaluate(() => Promise.all([...document.images].map((i) => i.decode().then(() => { const w = i.dataset.w; i.style.width = (w.endsWith("x") ? Math.round(i.naturalWidth / Number(w.slice(0, -1))) : Number(w)) + "px"; }))));
  const sw = await p.evaluate(() => document.body.scrollWidth);
  await p.setViewportSize({ width: Math.max(1100, sw), height: 800 });
  await wait(p, 200);
  await p.screenshot({ path: path.join(OUT, file), fullPage: true });
  await p.close();
  console.log("wrote", file);
}

async function zoomShot(p, sel, n, maxH, vp, sheet, padUp = 0) {
  if (sheet && vp === "phone") return b64(p);
  // a fixed dialog / toast: clip the viewport around it (fullPage would move it)
  const fx = await p.evaluate((q) => {
    const all = [...document.querySelectorAll(q)].filter((e) => getComputedStyle(e).display !== "none" && e.getClientRects().length);
    if (!all.some((e) => getComputedStyle(e).position === "fixed")) return null;
    // a fixed dialog / toast plus any in-flow element named with it (e.g. the line it is about), in viewport coordinates
    const els = all.filter((e) => { const r = e.getBoundingClientRect(); return r.bottom > 0 && r.top < innerHeight; });
    const rs = els.map((e) => e.getBoundingClientRect());
    return { x: Math.min(...rs.map((r) => r.x)), y: Math.min(...rs.map((r) => r.y)), r: Math.max(...rs.map((r) => r.right)), b: Math.max(...rs.map((r) => r.bottom)), W: innerWidth, H: innerHeight };
  }, sel);
  if (fx) {
    if (vp === "phone") return b64(p);
    const pad = 120, x = Math.max(0, fx.x - pad), y = Math.max(0, fx.y - pad - padUp);
    return b64(p, { clip: { x, y, width: Math.min(fx.W - x, fx.r - fx.x + pad * 2), height: Math.min(fx.H - y, fx.b - y + pad) } });
  }
  const r = await rectOf(p, sel, n);
  if (!r) { console.log("!! no zoom target", sel); return null; }
  const W = await p.evaluate(() => document.documentElement.scrollWidth);
  const x = Math.max(0, r.x - 8), y = Math.max(0, r.y - 8);
  return b64(p, { clip: { x, y, width: Math.min(r.w + 16, W - x), height: Math.min(r.h + 16, maxH) }, fullPage: true });
}

(async () => {
  const b = await chromium.launch({ args: ["--disable-dev-shm-usage"] });
  const meta = [];
  for (const theme of THEMES) for (const vp of VPS) {
    const tag = vp === "desktop" ? "2560×1440 · 2×" : "390×844 · 2×";
    for (const sc of SC) {
      if (ONLY.length && !ONLY.includes(sc.id)) continue;
      const note = `${theme} · ${tag} · base = the current web source (#71–#77 built) in the VITE_MOCK preview${sc.note ? ` · ${sc.note}` : ""} · NEW adds only this change · ${CAP}`;
      const mains = [], zooms = [];
      for (const [i, col] of sc.cols.entries()) {
        const chgs = [...(sc.base || []), ...(col.chg || [])];
        const { ctx, p } = await open(b, theme, vp, sc, chgs, null, col.hash || sc.hash);
        meta.push({ id: sc.id, col: i, vp, theme, overflow: await p.evaluate(() => document.documentElement.scrollWidth - innerWidth) });
        if (i === 0 || i === sc.rec) {
          if (vp === "phone" && !sc.sheet && !sc.scroll) await grow(p, vp);
          mains[i] = await b64(p);
        }
        if (!(sc.sheet && vp === "phone")) await grow(p, vp);
        const zsel = vp === "phone" && (col.pzoom || sc.pzoom) ? col.pzoom || sc.pzoom : col.zoom || sc.zoom;
        zooms[i] = await zoomShot(p, zsel, col.zoom ? col.zoomN : sc.zoomN, sc.zoomH, vp, sc.sheet && i > 0);
        await ctx.close();
      }
      const R = sc.cols[sc.rec];
      await compose(b, `p78-${sc.id}-${sc.slug}-${vp}-${theme}.png`, [[sc.cols[0].lab, [mains[0]]], [R.lab, [mains[sc.rec]]]], { title: `#78 · ${sc.t}`, note, theme, w: vp === "desktop" ? "1600" : "2x" });
      await compose(b, `p78-${sc.id}-${sc.slug}-zoom-${vp}-${theme}.png`, sc.cols.map((c, i) => [c.lab, zooms[i] ? [zooms[i]] : []]), { title: `#78 · ${sc.t} — zoom${sc.cols.length > 2 ? ", every option next to CURRENT" : ""}`, note, theme, w: vp === "desktop" ? "1.6x" : "1.4x", stack: vp === "desktop" });
      if (sc.states) {
        const shots = [];
        for (const [k, lab] of sc.states) {
          const { ctx, p } = await open(b, theme, vp, sc, [...(sc.stBase || []), ...sc.stChg], k, sc.stHash || sc.hash);
          meta.push({ id: `${sc.id}S-${k}`, vp, theme, overflow: await p.evaluate(() => document.documentElement.scrollWidth - innerWidth) });
          const fixed = await p.evaluate(() => !!document.querySelector(".li-dlg, .p78-sheet") || [...document.querySelectorAll(".p78-strip")].some((e) => getComputedStyle(e).position === "fixed"));
          if (!fixed) await grow(p, vp);
          const z = await zoomShot(p, fixed ? (sc.stZoom || ".li-dlg, .p78-sheet, .p78-strip") : (sc.stZoom || sc.zoom), 3, sc.stH || 1100, vp, false, fixed ? 260 : 0);
          if (z) shots.push([lab, z]);
          await ctx.close();
        }
        const p = await b.newPage({ viewport: { width: 1200, height: 800 } });
        const bg = theme === "dark" ? "#05080d" : "#0f172a";
        const cols = vp === "desktop" ? 2 : 3;
        await p.setContent(`<body style="margin:0;background:${bg};font:600 22px system-ui;color:#fff;padding:24px;width:max-content">
          <div style="font-size:34px;margin-bottom:6px">#78 · ${sc.t.split(" · ")[0]} — states (NEW only${sc.cols.length > 2 ? ", on the recommended option" : ""})</div>
          <div style="font:400 18px system-ui;color:#cbd5e1;margin-bottom:18px;max-width:2400px">${theme} · ${tag} · ${CAP}</div>
          <div style="display:grid;grid-template-columns:repeat(${cols},max-content);gap:26px;align-items:start">${shots.map(([l, i]) => `<div><div style="margin-bottom:8px;color:#93c5fd">${l}</div><img data-s="${vp === "desktop" ? 2.2 : 2}" style="display:block;border-radius:8px;border:1px solid #334155" src="data:image/png;base64,${i}"></div>`).join("")}</div></body>`);
        await p.evaluate(() => Promise.all([...document.images].map((i) => i.decode().then(() => { i.style.width = Math.round(i.naturalWidth / Number(i.dataset.s)) + "px"; }))));
        const sw = await p.evaluate(() => document.body.scrollWidth);
        await p.setViewportSize({ width: sw, height: 800 });
        const file = `p78-${sc.id}S-states-${vp}-${theme}.png`;
        await p.screenshot({ path: path.join(OUT, file), fullPage: true });
        await p.close();
        console.log("wrote", file);
      }
    }
  }
  fs.writeFileSync(path.join(OUT, `measure${ONLY.length ? "-" + ONLY.join("_") : ""}.json`), JSON.stringify(meta, null, 1));
  console.log("overflow > 0:", JSON.stringify(meta.filter((m) => m.overflow > 0)));
  await b.close();
})();
