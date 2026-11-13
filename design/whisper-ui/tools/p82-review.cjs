/**
 * #82 Resume a recording into the same note (A61) — CURRENT vs NEW captures. P9 is not built, so CURRENT = the approved
 * #79 note page (changes/79-notes.js on the VITE_MOCK preview of today's web source, 78-1 C bubbles); NEW = the same page
 * + changes/82-resume.js. Read-only (non-GET aborted; provider /models and /test stubbed). All note data is [sample].
 *   APP_URL=http://<p82-mockvite IP>:5174 tools/run.sh p82-review.cjs     only=3,4 theme=light vp=desktop nostates=1 html=1
 * html=1 also writes mockups/p82-resume-recording.html (self-contained DOM snapshots of every NEW view + states).
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");
const APP = process.env.APP_URL || "http://host.docker.internal:5182";
const ROOT = path.resolve(__dirname, "..");
const OUT = path.join(ROOT, "review-out/p82");
fs.mkdirSync(OUT, { recursive: true });
const JS79 = fs.readFileSync(path.join(ROOT, "changes/79-notes.js"), "utf8");
const JS82 = fs.readFileSync(path.join(ROOT, "changes/82-resume.js"), "utf8");
const JS78 = fs.readFileSync(path.join(ROOT, "changes/78-speakers.js"), "utf8");
const VP = { desktop: { width: 2560, height: 1440 }, phone: { width: 390, height: 844 } };
const ARG = Object.fromEntries(process.argv.slice(2).map((a) => a.split("=")));
const ONLY = (ARG.only || "").split(",").filter(Boolean);
const THEMES = ARG.theme ? [ARG.theme] : ["light", "dark"];
const VPS = ARG.vp ? [ARG.vp] : ["desktop", "phone"];
const wait = (p, ms) => p.waitForTimeout(ms);
let STANDUP = "";
const JOB = "#/job/{STANDUP}";
// [sample] standup lines with speakers (as p79-review.cjs), drawn as 78-1 C bubbles on both sides
const SL = [["s1", 0, "Okay, let's get started with the weekly sync."], ["s1", 3, "First item is the deployment timeline for the new console."],
  ["s2", 9, "We agreed the API stays OpenAI-compatible so existing scripts keep working."], ["s3", 16, "Retention is seven days for audio, transcripts are kept."],
  ["s1", 21, "Any blockers before we move on?"], ["s2", 27, "Nothing from my side, the worker is stable on the GPU."],
  ["s3", 31, "I still need the list of scripts that call the old endpoint."], ["s1", 36, "I'll share the rollout timeline by Friday."],
  ["s2", 44, "Great, I'll send last week's retention numbers to everyone."], ["s3", 48, "Thanks. That's all from me."], ["s1", 55, "Then let's wrap up. Same time next Thursday."]];
const SEGS = SL.map(([k, t, text], i) => ({ idx: i, start: t, end: (SL[i + 1] ? SL[i + 1][1] : 60) - 0.4, text, speaker: null, k }));
const D78 = { meet: { segs: SEGS, speakers: { named: [{ key: "s1", ordinal: 1, name: "Sara", me: false }, { key: "s2", ordinal: 2, name: "You", me: true }, { key: "s3", ordinal: 3, name: "Omar", me: false }] } } };
const NOTE = { base: ["hubA", "noteBack"] };            // 79-2 A note page + 79-1M "← Notes", Transcript tab
const NOTE_ED = { base: ["hubA", "noteBack"], chg: "editorA" };
const NOTE_SUM = { base: ["hubA", "noteBack"], chg: "summary" };
const TOP = "section.card.job";
const SC = [
  { id: "1", slug: "record-more", hash: JOB, bubbles: 1, s79: NOTE, zoom: ".p79-nbar .end, .ch.jh .right", zoomN: 2, pzoom: ".p79-nbar", zpad: 500, zw: "1.3x", zoomH: 300,
    t: "82-1 · “Record more” on the note bar starts the next part of this note",
    cols: [{ lab: "CURRENT · the note page (79-2 A, approved — P9 not built yet, drawn from the #79 mockup)" }, { lab: "NEW · “● Record more” next to Share → opens Transcribe set to this note", chg: "rec" }] },
  { id: "2", slug: "transcribe-target", hash: "#/transcribe", s79: { chg: "consentA", state: "line" }, zoom: ".dz .acts-r, .dz .sum, .p82-tgt, .p79-consline", zoomN: 4, zpad: 250, zw: "1.3x", pzoom: "main .card.newcard", zoomH: 700,
    t: "82-2 · Transcribe knows where the next recording goes",
    cols: [{ lab: "CURRENT · Transcribe (with the 79-8 line after “I understand”, approved)" }, { lab: "NEW · “Goes into note Thursday standup as part 2” + Don't add; Record / Upload / link unchanged", chg: "target" }] },
  { id: "3", slug: "parts", hash: JOB, bubbles: 1, s79: NOTE, base: ["rec"], zoom: TOP, zoomH: 640,
    t: "82-3 · A note with two parts (pick one)",
    
    cols: [{ lab: "BASE · note page + 82-1 (proposed): one recording" },
      { lab: "A (recommended) · a Parts row; each part keeps its own page (player, Compare, Clean up)", chg: "partsA" },
      { lab: "B · one long transcript with part dividers", chg: "partsB" }],
    states: [["part2", "A · part 2 selected (its header, player and transcript)"], ["running", "A · part 3 recording"], ["transcribing", "A · part 3 transcribing"]], stChg: "partsA", stZoom: TOP },
  { id: "4", slug: "summary-across-parts", hash: JOB, s79: NOTE_SUM, base: ["rec", "partsA"], zoom: ".p82-parts, .p79-sum", zoomN: 2, zw: "1.6x", pzoom: TOP, zoomH: 1300,
    t: "82-4 · One AI summary for the whole note; links name the part",
    cols: [{ lab: "BASE · AI Summary (79-4, approved) + 82-1 / 82-3 A (proposed)" }, { lab: "NEW · meta “2 parts (24 min)”, links “P1 00:09” / “P2 00:15”, part-2 points (outlined)", chg: "sum" }],
    states: [["stale", "Part 2 added → Out of date (never rewritten by itself)"], ["removed", "A part removed → Out of date; its links become plain text"]], stChg: "sum", stZoom: ".p79-sum" },
  { id: "5", slug: "part-menu-edges", hash: JOB, bubbles: 1, s79: NOTE, base: ["rec"], zoom: TOP, zoomH: 700, zmaxW: 1300, zw: "1.4x",
    t: "82-5 · Part ⋯ menu and edge cases: remove, delete, retention",
    cols: [{ lab: "BASE · note page + 82-1 (proposed)" }, { lab: "NEW · part ⋯: Open · Show in History · Remove from this note… · Delete recording…", chg: "edge" }],
    states: [["remove", "Remove from this note — the recording stays in History"], ["audiodel", "Audio retention: the part stays, transcript kept"], ["deleted", "A part's recording deleted: the rest renumber"]], stChg: "edge", stZoom: "section.card.job", stH: 640, stW: 1500 },
  { id: "6", slug: "notes-list-parts", hash: "#/history", s79: { chg: "wsM" }, zoom: ".p79-list > li:nth-child(2), .p79-prev > div:first-of-type, .p79-prev h3", zoomN: 3, zw: "1.3x", pzoom: "main .card", zoomH: 1100,
    t: "82-6 · Notes list and preview show the parts",
    cols: [{ lab: "CURRENT · Notes workspace (79-1M, approved)" }, { lab: "NEW · “24:16 · 2 parts” on the row and in the preview", chg: "list" }],
    states: [["history", "History: “Note · Thursday standup · part 1 of 2”", "#/history", { chg: "links" }]], stChg: "list", stZoom: "main .card" },
  { id: "7", slug: "speakers-across-parts", hash: JOB, bubbles: 1, s79: NOTE, base: ["rec", "partsA"], bstate: "part2", zoom: TOP, zoomH: 900,
    t: "82-7 · Speakers across parts: found per part, remembered voices named everywhere",
    cols: [{ lab: "BASE · part 2 of the note (82-3 A, proposed)" }, { lab: "NEW · one line: speakers are per part; name the new one here", chg: "spk" }] },
  { id: "8", slug: "consent-resume", hash: "#/transcribe", s79: { chg: "consentA", state: "line" }, base: ["target"], zoom: ".dz .acts-r, .dz .sum, .p82-tgt, .p79-consline", zoomN: 4, zpad: 250, zw: "1.3x", pzoom: "main .card.newcard", zoomH: 700,
    t: "82-8 · Consent when continuing a recording",
    cols: [{ lab: "BASE · Transcribe + 82-2 (proposed): the 79-8 line as approved" }, { lab: "NEW · the line asks to tell everyone again, incl. anyone who joined", chg: "cons" }] },
  { id: "9", slug: "marks-per-part", hash: JOB, s79: NOTE_ED, base: ["rec", "partsA"], zoom: TOP, zoomH: 900,
    t: "82-9 · Your notes: marks grouped per part",
    cols: [{ lab: "BASE · Your notes (79-3 A, approved) + 82-3 A" }, { lab: "NEW · Marks from the recordings, per part", chg: "marks" }] },
];
const CAP = "P9 is not built: CURRENT is the approved #79 note page drawn on the VITE_MOCK preview of today's web source. [sample] data: every note, part, name (Sara, Omar, Lina, Speaker 3), time, file name and text is invented for the review. Read-only, non-GET aborted.";

async function open(b, theme, vp, sc, col, state, st) {
  const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, colorScheme: theme });
  await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); localStorage.setItem("transcriptView", "timestamps"); } catch {} }, theme);
  await guard(ctx);
  const p = await ctx.newPage();
  p.on("pageerror", (e) => console.log("  pageerror:", String(e.message).slice(0, 200)));
  p.on("console", (m) => { if (/p79|p82/.test(m.text())) console.log("  console:", m.text()); });
  await p.goto(APP + "/" + ((st && st[2]) || sc.hash).replace("{STANDUP}", STANDUP), { waitUntil: "load", timeout: 30000 });
  await wait(p, 2800);
  if (sc.bubbles) {
    await p.evaluate((s) => { window.__S78 = s; window.__S78_APPLIED = false; }, { chgs: ["labelsC"], state: null, D: D78 });
    await p.addScriptTag({ content: JS78 });
    await p.waitForFunction(() => window.__S78_APPLIED === true, null, { timeout: 12000 }).catch(() => console.log("!! inject 78", sc.id));
  }
  await p.evaluate((s) => { window.__S79 = s; window.__S79_APPLIED = false; }, (st && st[3]) || sc.s79);
  await p.addScriptTag({ content: JS79 });
  await p.waitForFunction(() => window.__S79_APPLIED === true, null, { timeout: 8000 }).catch(() => console.log("!! inject 79", sc.id));
  const base = st && st[3] ? [] : sc.base || [];
  if (col.chg || base.length) {
    await p.evaluate((s) => { window.__S82 = s; window.__S82_APPLIED = false; }, { base, bstate: sc.bstate || null, chg: col.chg, state });
    await p.addScriptTag({ content: JS82 });
    await p.waitForFunction(() => window.__S82_APPLIED === true, null, { timeout: 8000 }).catch(() => console.log("!! inject 82", sc.id));
  }
  await wait(p, 400);
  return { ctx, p };
}

async function guard(ctx) {
  await ctx.route("**/*", async (r) => {
    const req = r.request();
    if (!["GET", "HEAD", "OPTIONS"].includes(req.method())) return r.abort();
    const u = new URL(req.url());
    if (/\/api\/providers\/[^/]+\/(models|test)/.test(u.pathname)) return r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ models: [], fetched_at: new Date().toISOString(), source: "cache" }) });
    if (u.pathname === "/api/jobs" || u.pathname === `/api/jobs/${STANDUP}`) {
      const res = await r.fetch();
      const b = JSON.parse((await res.text()).replaceAll('"source":"api"', '"source":"record"'));
      for (const j of b.items || [b]) if (j.id === STANDUP && j.segments) Object.assign(j, { segments: SEGS.map(({ k, ...x }) => x), segment_count: SEGS.length, filtered_count: 0 });
      return r.fulfill({ response: res, body: JSON.stringify(b) });
    }
    return r.fallback();
  });
}

async function grow(p, vp, cap) {
  const full = await p.evaluate(() => document.documentElement.scrollHeight);
  const h = Math.min(full + 10, cap || 4000);
  if (h > VP[vp].height) { await p.setViewportSize({ width: VP[vp].width, height: h }); await wait(p, 400); }
}
const rectOf = (p, sel, n) => p.evaluate(([q, n]) => {
  if (q === "viewport") return { x: 0, y: 0, w: innerWidth, h: innerHeight };
  const els = [...document.querySelectorAll(q)].filter((x) => x.getClientRects().length && getComputedStyle(x).display !== "none" && getComputedStyle(x).visibility !== "hidden").slice(0, n || 1);
  if (!els.length) return null;
  const rs = els.map((e) => e.getBoundingClientRect());
  const x = Math.min(...rs.map((r) => r.x)), y = Math.min(...rs.map((r) => r.y));
  const x2 = Math.max(...rs.map((r) => r.right)), y2 = Math.max(...rs.map((r) => r.bottom));
  return { x, y: y + scrollY, w: x2 - x, h: y2 - y };
}, [sel, n]);
const b64 = async (p, o) => (await p.screenshot(o || {})).toString("base64");
async function zoomShot(p, sel, n, maxH, padL = 0, maxW = 1e5) {
  const r = await rectOf(p, sel, n);
  if (!r) { console.log("!! no zoom target", sel); return null; }
  const W = await p.evaluate(() => innerWidth);
  const x = Math.max(0, r.x - 8 - padL), w = Math.min(r.w + 16 + padL, W - x, maxW);
  return b64(p, { clip: { x, y: Math.max(0, r.y - 8), width: w, height: Math.min(r.h + 16, maxH) }, fullPage: true });
}

async function compose(b, file, cols, { title, note, theme, w, stack, grid }) {
  const p = await b.newPage({ viewport: { width: 1200, height: 800 }, deviceScaleFactor: 1 });
  const bg = theme === "dark" ? "#05080d" : "#0f172a";
  const html = cols.map(([lab, imgs], i) => `<div style="flex:none"><div style="margin:0 0 10px;font-size:26px;max-width:${stack ? 2400 : 1400}px;${i ? "color:#93c5fd" : ""}">${lab}</div>${imgs.map((s) => `<img data-w="${w}" style="display:block;margin:0 0 14px;border-radius:8px;border:1px solid #334155" src="data:image/png;base64,${s}">`).join("")}</div>`).join("");
  await p.setContent(`<body style="margin:0;background:${bg};font:600 24px system-ui;color:#fff;padding:24px;width:max-content">
    <div style="font-size:36px;margin-bottom:6px">${title}</div><div style="font:400 19px system-ui;color:#cbd5e1;margin-bottom:18px;max-width:2400px">${note}</div>
    <div style="${grid ? "display:grid;grid-template-columns:repeat(2,max-content);gap:36px" : `display:flex;gap:36px;align-items:flex-start;${stack ? "flex-direction:column" : ""}`}">${html}</div></body>`);
  await p.evaluate(() => Promise.all([...document.images].map((i) => i.decode().then(() => { const w = i.dataset.w; i.style.width = (w.endsWith("x") ? Math.round(i.naturalWidth / Number(w.slice(0, -1))) : Number(w)) + "px"; }))));
  const sw = await p.evaluate(() => document.body.scrollWidth);
  await p.setViewportSize({ width: Math.max(1100, sw), height: 800 });
  await wait(p, 200);
  await p.screenshot({ path: path.join(OUT, file), fullPage: true });
  await p.close();
  console.log("wrote", file);
}


// DOM snapshot of a NEW view for the self-contained HTML mockup (scripts dropped; styles are inline in Vite dev)
async function snap(p) {
  return p.evaluate(() => { const d = document.documentElement.cloneNode(true); d.querySelectorAll("script").forEach((s) => s.remove()); d.removeAttribute("data-theme"); return "<!doctype html>" + d.outerHTML; });
}
(async () => {
  await fetch(APP + "/__mock/reset?scenario=done&freeze=1").catch((e) => console.log("reset failed", e.message));
  const jobs = (await (await fetch(APP + "/api/jobs")).json()).items;
  STANDUP = jobs.find((j) => j.filename === "standup.m4a").id;
  const b = await chromium.launch({ args: ["--disable-dev-shm-usage"] });
  const meta = [], views = [];
  for (const theme of THEMES) for (const vp of VPS) {
    const tag = vp === "desktop" ? "2560×1440 · 2×" : "390×844 · 2×";
    const note = `${theme} · ${tag} · ${CAP}`;
    for (const sc of SC) {
      if (ONLY.length && !ONLY.includes(sc.id)) continue;
      const rec = 1;
      const mains = [], zooms = [];
      for (const [i, col] of sc.cols.entries()) {
        const { ctx, p } = await open(b, theme, vp, sc, col, null);
        meta.push({ id: sc.id, col: i, vp, theme, overflow: await p.evaluate(() => document.documentElement.scrollWidth - innerWidth) });
        if (i === 0 || i === rec) mains[i] = await b64(p);
        if (ARG.html && theme === "light" && vp === "desktop" && i > 0) views.push([`82-${sc.id}${sc.cols.length > 2 ? (i === 1 ? " A" : " B") : ""}`, col.lab.replace(/^[^·]*· /, ""), await snap(p)]);
        await grow(p, vp, 4000);
        zooms[i] = await zoomShot(p, vp === "phone" ? sc.pzoom || sc.zoom : sc.zoom, sc.zoomN || 1, vp === "phone" ? 2400 : sc.zoomH, vp === "phone" ? 0 : sc.zpad, vp === "phone" ? 1e5 : sc.zmaxW);
        await ctx.close();
      }
      const R = sc.cols[rec];
      await compose(b, `p82-${sc.id}-${sc.slug}-${vp}-${theme}.png`, [[sc.cols[0].lab, [mains[0]]], [R.lab, [mains[rec]]]], { title: `#82 · ${sc.t}`, note, theme, w: vp === "desktop" ? "1600" : "2x" });
      await compose(b, `p82-${sc.id}-${sc.slug}-zoom-${vp}-${theme}.png`, sc.cols.map((c, i) => [c.lab, zooms[i] ? [zooms[i]] : []]), { title: `#82 · ${sc.t} — zoom`, note, theme, w: vp === "desktop" ? (sc.cols.length > 2 ? "1.5x" : sc.zw || "2.2x") : "2x", stack: vp === "desktop" && sc.cols.length > 2 });
      if (sc.states && !ARG.nostates) {
        const shots = [];
        for (const st of sc.states) {
          const col = sc.cols.find((c) => c.chg === sc.stChg);
          const { ctx, p } = await open(b, theme, vp, sc, col, st[0], st);
          meta.push({ id: `${sc.id}S-${st[0]}`, vp, theme, overflow: await p.evaluate(() => document.documentElement.scrollWidth - innerWidth) });
          if (ARG.html && theme === "light" && vp === "desktop") views.push([`82-${sc.id} state`, st[1], await snap(p)]);
          await grow(p, vp, 4000);
          const s = await zoomShot(p, vp === "phone" ? sc.pstZoom || sc.stZoom : sc.stZoom, sc.stZoomN || 1, vp === "phone" ? 1800 : sc.stH || 1100, 0, vp === "phone" ? 1e5 : sc.stW || 1e5);
          if (s) shots.push([st[1], s]);
          await ctx.close();
        }
        const p = await b.newPage({ viewport: { width: 1200, height: 800 } });
        const bg = theme === "dark" ? "#05080d" : "#0f172a";
        await p.setContent(`<body style="margin:0;background:${bg};font:600 22px system-ui;color:#fff;padding:24px;width:max-content">
          <div style="font-size:34px;margin-bottom:6px">#82 · ${sc.t.split(" · ")[0]} — states (NEW only)</div>
          <div style="font:400 18px system-ui;color:#cbd5e1;margin-bottom:18px;max-width:2400px">${note}</div>
          <div style="display:grid;grid-template-columns:repeat(${vp === "desktop" ? 2 : 3},max-content);gap:26px;align-items:start">${shots.map(([l, i]) => `<div><div style="margin-bottom:8px;color:#93c5fd">${l}</div><img data-s="${vp === "desktop" ? 2.2 : 2}" style="display:block;border-radius:8px;border:1px solid #334155" src="data:image/png;base64,${i}"></div>`).join("")}</div></body>`);
        await p.evaluate(() => Promise.all([...document.images].map((i) => i.decode().then(() => { i.style.width = Math.round(i.naturalWidth / Number(i.dataset.s)) + "px"; }))));
        const sw = await p.evaluate(() => document.body.scrollWidth);
        await p.setViewportSize({ width: sw, height: 800 });
        const file = `p82-${sc.id}S-states-${vp}-${theme}.png`;
        await p.screenshot({ path: path.join(OUT, file), fullPage: true });
        await p.close();
        console.log("wrote", file);
      }
    }
  }
  if (views.length) {
    // one self-contained page: each view is an iframe srcdoc; toggles for theme (data-theme) and width (desktop / 390 px)
    const esc = (s) => s.replace(/&/g, "&amp;").replace(/"/g, "&quot;");
    const html = `<!doctype html><html lang="en"><head><meta charset="utf-8"><title>#82 Resume a recording into the same note — mockup</title>
<style>body{margin:0;font:14px system-ui;background:#0f172a;color:#e2e8f0}header{position:sticky;top:0;z-index:2;background:#0f172a;padding:12px 18px;border-bottom:1px solid #334155;display:flex;gap:10px;flex-wrap:wrap;align-items:center}
button{font:600 13px system-ui;padding:6px 10px;border-radius:7px;border:1px solid #475569;background:#1e293b;color:#e2e8f0;cursor:pointer}button[aria-pressed=true]{background:#2563eb;border-color:#2563eb}
section{padding:14px 18px}h2{font-size:16px;margin:0 0 8px}iframe{display:block;border:1px solid #334155;border-radius:8px;background:#fff;width:1600px;height:1000px;max-width:100%}body.ph iframe{width:390px;height:844px}p{color:#94a3b8;margin:0 0 6px;font-size:12px}</style></head><body>
<header><b>#82 · Resume a recording into the same note</b><span style="color:#94a3b8">design mockup · [sample] data · spec p82-resume-recording-spec.md</span>
<button id="th" aria-pressed="false">Dark</button><button id="ph" aria-pressed="false">Phone 390 px</button></header>
${views.map(([id, lab, h]) => `<section><h2>${id} · ${lab}</h2><iframe title="${esc(id + " " + lab)}" srcdoc="${esc(h)}"></iframe></section>`).join("\n")}
<script>
const fr=()=>[...document.querySelectorAll("iframe")];
th.onclick=()=>{const on=th.getAttribute("aria-pressed")!=="true";th.setAttribute("aria-pressed",on);fr().forEach(f=>f.contentDocument.documentElement.dataset.theme=on?"dark":"light")};
ph.onclick=()=>{const on=ph.getAttribute("aria-pressed")!=="true";ph.setAttribute("aria-pressed",on);document.body.classList.toggle("ph",on)};
fr().forEach(f=>f.addEventListener("load",()=>{f.contentDocument.documentElement.dataset.theme=th.getAttribute("aria-pressed")==="true"?"dark":"light"}));
</script></body></html>`;
    fs.writeFileSync(path.join(ROOT, "mockups/p82-resume-recording.html"), html);
    console.log("wrote mockups/p82-resume-recording.html", Math.round(html.length / 1024), "KB");
  }
  fs.writeFileSync(path.join(OUT, `measure${ONLY.length ? "-" + ONLY.join("_") : ""}.json`), JSON.stringify(meta, null, 1));
  console.log("overflow > 0:", JSON.stringify(meta.filter((m) => m.overflow > 0)));
  await b.close();
})();
