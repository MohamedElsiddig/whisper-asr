/**
 * #79 Notes & Collaboration (P9) — CURRENT vs NEW captures for the console (79-1..79-12). The Mac changes are p79-mac.cjs.
 * VITE_MOCK preview of the current web source in Docker (container p79-mockvite, own instance, reset to scenario=done);
 * read-only (non-GET aborted; provider /models and /test stubbed). Every note, name and text the prototype draws is [sample].
 *   APP_URL=http://<p79-mockvite IP>:5174 tools/run.sh p79-review.cjs      only=1,2 theme=light vp=desktop nostates=1 (args)
 * Per change: p79-<n>-<slug>-<vp>-<theme>.png (CURRENT | recommended NEW, first screen), …-zoom-… (every option next to
 * CURRENT, zoomed), and p79-<n>S-states-… where the change has states.
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");
const APP = process.env.APP_URL || "http://host.docker.internal:5179";
const ROOT = path.resolve(__dirname, "..");
const OUT = path.join(ROOT, "review-out/p79");
fs.mkdirSync(OUT, { recursive: true });
const JS = fs.readFileSync(path.join(ROOT, "changes/79-notes.js"), "utf8");
const VP = { desktop: { width: 2560, height: 1440 }, laptop: { width: 1280, height: 800 }, phone: { width: 390, height: 844 } };
const JS78 = fs.readFileSync(path.join(ROOT, "changes/78-speakers.js"), "utf8");
const ARG = Object.fromEntries(process.argv.slice(2).map((a) => a.split("=")));
const ONLY = (ARG.only || process.env.ONLY || "").split(",").filter(Boolean);
const THEMES = ARG.theme || process.env.THEME ? [ARG.theme || process.env.THEME] : ["light", "dark"];
const VPS = ARG.vp ? [ARG.vp] : ["desktop", "phone"];
const wait = (p, ms) => p.waitForTimeout(ms);
let STANDUP = "", LECTURE = "", CONV = ""; // resolved by file name after the mock reset (ids change on every reset)
const JOB = "#/job/{STANDUP}";

// [sample] standup lines with speakers, shown as 78-1 C bubbles (owner, 11 Nov) on both sides where transcript lines show
const SL = [["s1", 0, "Okay, let's get started with the weekly sync."], ["s1", 3, "First item is the deployment timeline for the new console."],
  ["s2", 9, "We agreed the API stays OpenAI-compatible so existing scripts keep working."], ["s3", 16, "Retention is seven days for audio, transcripts are kept."],
  ["s1", 21, "Any blockers before we move on?"], ["s2", 27, "Nothing from my side, the worker is stable on the GPU."],
  ["s3", 31, "I still need the list of scripts that call the old endpoint."], ["s1", 36, "I'll share the rollout timeline by Friday."],
  ["s2", 44, "Great, I'll send last week's retention numbers to everyone."], ["s3", 48, "Thanks. That's all from me."], ["s1", 55, "Then let's wrap up. Same time next Thursday."]];
const SEGS = SL.map(([k, t, text], i) => ({ idx: i, start: t, end: (SL[i + 1] ? SL[i + 1][1] : 60) - 0.4, text, speaker: null, k }));
const D78 = { meet: { segs: SEGS, speakers: { named: [{ key: "s1", ordinal: 1, name: "Sara", me: false }, { key: "s2", ordinal: 2, name: "You", me: true }, { key: "s3", ordinal: 3, name: "Omar", me: false }] } } };
const SC = [
  { id: "1", slug: "notes-workspace", hash: "#/history", rec: 2, zoom: "main .card", zoomH: 1300,
    t: "79-1 · Notes in the sidebar + the Notes workspace: folders, list, Trash (pick a layout)",
    cols: [
      { lab: "CURRENT · no Notes page — recordings live in History" },
      { lab: "A · three panes: folders · list · a preview of the open note", chg: "wsA" },
      { lab: "B (recommended) · two panes: folders · list; a note opens its own page", chg: "wsB" },
      { lab: "C · one list with folder chips above it", chg: "wsC" },
    ],
    states: [["empty", "No notes yet"], ["folder", "Folder ⋯ menu: Rename · Delete folder (moves its notes)"], ["trash", "Trash: deleted for good after 30 days · Restore"], ["loading", "Loading"]], stChg: "wsB" },
  { id: "1M", slug: "notes-mix", hash: "#/history", rec: 1, zoom: "main .card", zoomH: 1300,
    t: "79-1M · Notes workspace, the owner's mix of A and B: wide = folders · list · preview (+ Open note); narrower = folders · list; phone = list",
    cols: [{ lab: "CURRENT · no Notes page — recordings live in History" }, { lab: "NEW · ≥ 1600 px: three panes with the preview · below: two panes · phone: the list; a click (wide: Open note or double-click) opens the full note page", chg: "wsM" }],
    states: [["empty", "No notes yet"], ["folder", "Folder ⋯ menu"], ["trash", "Trash"], ["loading", "Loading"]], stChg: "wsM" },
  { id: "1Mb", slug: "notes-mix-note-page", hash: JOB, rec: 1, bubbles: 1, zoom: "section.card.job", zoomH: 1000,
    t: "79-1M · Open note → the full note page (79-2 A on 78-1 C bubbles); “← Notes” returns to the same folder, scroll position and selection",
    cols: [{ lab: "CURRENT · the transcript page today (78-1 C bubbles, approved)" }, { lab: "NEW · note page with “← Notes” in the note bar (opened on the tab used last — here Transcript)", chg: "noteBack" }] },
  { id: "16a", slug: "chat-this-note", hash: JOB, rec: 1, bubbles: 1, base: ["hubA"], zoom: "section.card.job", zoomH: 1300,
    t: "79-16 · Chat with your notes (1/2) — on the note page, Ask becomes a conversation: follow-ups keep context, chats are saved, New chat",
    cols: [{ lab: "BASE · AI Summary + Ask your note (79-5 A, proposed): one question, one answer", chg: "askA" }, { lab: "NEW · Chat about this note: thread, follow-ups, saved chats ▾, + New chat, composer", chg: "chatNote" }],
    states: [["notfound", "“I couldn't find that in this note”"], ["running", "Answering a follow-up"], ["threads", "Saved chats on this note"], ["cloud", "Cloud text model — the privacy line"]], stChg: "chatNote", stZoom: ".p79-split > .p79-card" },
  { id: "16b", slug: "chat-all-notes", hash: "#/history", rec: 1, base: ["wsM"], zoom: "main .card", zoomN: 2, zoomH: 1300,
    t: "79-16 · Chat with your notes (2/2) — on the Notes page, over all notes or the selected folder; answers cite each note + [MM:SS]",
    cols: [{ lab: "BASE · the Notes workspace (79-1M, the owner's mix)" }, { lab: "NEW · Chat button; wide: the right pane switches Preview | Chat; narrower / phone: a side sheet", chg: "chatNotes", zoom: "main .card, .p79-drw", zoomN: 2 }],
    states: [["notfound", "“I couldn't find that in your notes”"], ["folder", "Scope = the selected folder (Meetings)"], ["cloud", "Cloud text model — the privacy line"]], stChg: "chatNotes", stZoom: "main .card, .p79-drw" },
  { id: "2", slug: "note-page", hash: JOB, rec: 1, bubbles: 1, zoom: "section.card.job, #p-note .card", zoomH: 760,
    t: "79-2 · The note page: the transcript page + two tabs (A) or a page of its own (B)",
    cols: [
      { lab: "CURRENT · transcript page: Transcript · Compare models · Clean up · Summary (disabled)" },
      { lab: "A (recommended) · same page + note bar; tabs Transcript · Your notes · AI Summary · Compare · Clean up", chg: "hubA" },
      { lab: "B · its own page: Your notes | AI summary, the recording below, Compare / Clean up via a link", chg: "pageB" },
    ],
    states: [["noaudio", "A · a note without a recording: Your notes · AI Summary only"], ["deleted", "A · the recording was deleted: the note stays"]], stChg: "hubA", stZoom: "section.card.job" },
  { id: "3", slug: "your-notes-editor", hash: JOB, rec: 1, bubbles: 1, zoom: "section.card.job", zoomH: 1000, base: ["hubA"],
    t: "79-3 · Your notes: the editor, autosave and versions (pick an editor)",
    cols: [
      { lab: "BASE · 79-2 A (proposed) — today there is nowhere to write your own notes" },
      { lab: "A (recommended) · light rich editor (heading, bold, list, checklist, link) — stored as Markdown", chg: "editorA" },
      { lab: "B · Markdown text with a Write / Preview switch", chg: "editorB" },
    ],
    states: [["saving", "Saving…"], ["conflict", "Changed in another tab"], ["failed", "Couldn't save — kept in the tab, retries"], ["versions", "Versions (last 20) · view + Restore"], ["empty", "Empty — hint, marks listed"]], stChg: "editorA" },
  { id: "4", slug: "ai-summary", hash: `${JOB}?tab=summary`, rec: 1, zoom: "section.card.job", zoomH: 1300,
    t: "79-4 · AI Summary: five fixed sections, [MM:SS] links, meta, out-of-date, cloud note, language switch",
    cols: [
      { lab: "CURRENT · Summary tab: disabled “Write summary”, “arrives with notes (P9)”" },
      { lab: "NEW · in today's Summary tab (same panel in 79-2 A or B): Purpose · Key subjects · Outcomes · Next steps (owner chips) · Discussion", chg: "summary" },
    ],
    states: [["empty", "Not written yet"], ["running", "Writing · part 2 of 4"], ["stale", "Out of date → Regenerate"], ["failed", "New run failed its checks — the old one is kept"], ["flags", "Flags: numbers not checked · owner removed"], ["cloud", "Cloud text model: cloud · OpenAI in the meta line"], ["cloudempty", "Cloud text model: the note under Write summary"], ["ar", "Arabic recording (conversation.m4a): Arabic summary + English switch", "#/job/{CONV}?tab=summary"], ["nomodel", "No text model"]], stChg: "summary" },
  { id: "5", slug: "ask-your-note", hash: JOB, rec: 1, zoom: "section.card.job", zoomH: 1300, base: ["hubA"],
    t: "79-5 · Ask your note: answers from this note only, citing the lines used (pick a place)",
    cols: [
      { lab: "BASE · the AI Summary tab of 79-4 (proposed), no Ask", chg: "summary" },
      { lab: "A (recommended) · a column beside the summary", chg: "askA" },
      { lab: "B · an Ask button in the note bar opens a drawer (any tab)", chg: "askB", zoom: "viewport" },
    ],
    states: [["empty", "No questions yet"], ["running", "Answering…"], ["nomodel", "No text model"]], stChg: "askA" },
  { id: "6", slug: "follow-up-email", hash: JOB, rec: 1, zoom: "section.card.job", zoomH: 1300, base: ["hubA"],
    t: "79-6 · Follow-up email draft: tone, editable subject/body, Copy · mail app · Gmail; nothing is sent (pick a form)",
    cols: [
      { lab: "BASE · AI Summary (79-4) with a “Follow-up email” button", chg: "emailBtn" },
      { lab: "A (recommended) · a dialog", chg: "emailA", zoom: ".li-dlg" },
      { lab: "B · a panel above the summary", chg: "emailB" },
    ],
    states: [["casual", "Casual tone"], ["running", "Writing the draft"], ["long", "Too long for a mail link → Copy only"]], stChg: "emailA", stZoom: ".li-dlg" },
  { id: "7", slug: "share-export", hash: JOB, rec: 1, bubbles: 1, zoom: ".li-dlg", zoomH: 1200, base: ["hubA"],
    t: "79-7 · Share → export the note as PDF / HTML / Markdown, choosing what goes in",
    cols: [
      { lab: "BASE · the note bar of 79-2 A (Share button)", zoom: ".p79-nbar" },
      { lab: "NEW · Share opens the export dialog", chg: "share" },
    ],
    states: [["running", "Making the PDF"], ["done", "Downloaded (+ copy kept)"], ["failed", "PDF failed — HTML / Markdown still work"], ["md", "Markdown chosen"]], stChg: "share" },
  { id: "8", slug: "consent-notice", hash: "#/transcribe", rec: 1, zoom: "main .card:has(.acts-r), .li-dlg, .menu", zoomN: 3, zoomH: 900,
    t: "79-8 · Consent notice before the first recording of other people (pick a form) — wording for approval",
    cols: [
      { lab: "CURRENT · Record starts at once; nothing about consent", click: "button[aria-label^='Recording options']" },
      { lab: "A (recommended) · a one-time dialog on the first Record (call audio or Live)", chg: "consentA" },
      { lab: "B · a note inside the Record ▾ menu; call audio waits for “I understand”", chg: "consentB" },
    ],
    states: [["ar", "A · the same notice in Arabic"], ["line", "After “I understand”: one short line stays under Record"], ["settings", "System → Transcription defaults: Show it again", "#/system?tab=storage"]], stChg: "consentA", stZoom: "main .card:has(.acts-r), .li-dlg, .sysd-sec:not([hidden]) .card" },
  { id: "9", slug: "notes-search", hash: "#/history", rec: 1, zoom: "main .card", zoomH: 1100, base: ["wsM"],
    t: "79-9 · Notes search: your text by words + what was said in each note's recording, grouped per note",
    cols: [{ lab: "BASE · the Notes workspace (79-1M, the owner's mix)" }, { lab: "NEW · “timeline”: 3 notes, hits from your notes, the transcript and the summary", chg: "search" }] },
  { id: "10", slug: "history-note-links", hash: "#/history", rec: 1, stack: 1, zoom: "main .card", zoomH: 1100,
    t: "79-10 · History ↔ Notes: a recording with a note links to it; one without offers Add to notes",
    cols: [{ lab: "CURRENT · History rows: file name only" }, { lab: "NEW · “Note · (its title)” under the file name", chg: "links" }],
    states: [["hub", "A recording without a note (an MCP job): Your notes tab → Add to notes", "#/job/{LECTURE}"]], stChg: "links", stBase: ["hubA"], stZoom: "section.card.job" },
  { id: "11", slug: "clear-history-notes", hash: "#/system?tab=storage", rec: 1, stack: 1, zoom: ".hist", zoomH: 700, click: "button:has-text('Clear history')",
    t: "79-11 · Clear all history: notes stay unless you tick “Also delete notes”",
    cols: [{ lab: "CURRENT · the confirm deletes recordings, transcripts, documents" }, { lab: "NEW · + an unticked “Also delete notes” box; the line says notes are kept", chg: "clear" }] },
  { id: "12", slug: "notes-settings", hash: "#/system?tab=storage", rec: 1, zoom: ".sysd", zoomH: 900,
    t: "79-12 · System → Storage & access: a Notes tile — the switch for automatic notes, Trash",
    cols: [{ lab: "CURRENT · no notes settings" }, { lab: "NEW · Notes tile after Transcription defaults (switch on by default)", chg: "settings" }],
    states: [["off", "Switched off"]], stChg: "settings" },
];
const CAP = "[sample] data: every note, folder, name (Sara, Omar, Lina, Karim, Nour Studio), notes text, summary, question, email and Arabic text is invented for the review; recordings and transcripts are the VITE_MOCK preview's own sample data (standup-thursday.m4a shown as a console recording). Read-only, non-GET aborted.";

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

async function open(b, theme, vp, sc, col, state, hash) {
  const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, colorScheme: theme });
  await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); localStorage.setItem("transcriptView", "timestamps"); } catch {} }, theme);
  await guard(ctx);
  const p = await ctx.newPage();
  p.on("pageerror", (e) => console.log("  pageerror:", String(e.message).slice(0, 200)));
  p.on("console", (m) => { if (/p79/.test(m.text())) console.log("  console:", m.text()); });
  await p.goto(APP + "/" + (hash || col.hash || sc.hash).replace("{STANDUP}", STANDUP).replace("{LECTURE}", LECTURE).replace("{CONV}", CONV), { waitUntil: "load", timeout: 30000 });
  await wait(p, 2800);
  const click = col.click || sc.click;
  if (click) { await p.click(click, { timeout: 4000 }).catch((e) => console.log("  click fail", sc.id, e.message.slice(0, 80))); await wait(p, 500); }
  if (sc.bubbles) {
    await p.evaluate((s) => { window.__S78 = s; window.__S78_APPLIED = false; }, { chgs: ["labelsC"], state: null, D: D78 });
    await p.addScriptTag({ content: JS78 });
    await p.waitForFunction(() => window.__S78_APPLIED === true, null, { timeout: 12000 }).catch(() => console.log("!! inject 78", sc.id));
  }
  const base = state && sc.stBase ? sc.stBase : sc.base || [];
  if (col.chg || base.length) {
    await p.evaluate((s) => { window.__S79 = s; window.__S79_APPLIED = false; }, { base, chg: col.chg, state });
    await p.addScriptTag({ content: JS });
    await p.waitForFunction(() => window.__S79_APPLIED === true, null, { timeout: 8000 }).catch(() => console.log("!! inject", sc.id));
  }
  await wait(p, 400);
  return { ctx, p };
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
async function zoomShot(p, sel, n, maxH) {
  const r = await rectOf(p, sel, n);
  if (!r) { console.log("!! no zoom target", sel); return null; }
  const W = await p.evaluate(() => innerWidth);
  const x = Math.max(0, r.x - 8), w = Math.min(r.w + 16, W - x);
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

(async () => {
  // noreset=1: parallel runs share one reset (a reset renumbers the job ids under the other runs)
  if (!ARG.noreset) await fetch(APP + "/__mock/reset?scenario=done&freeze=1").catch((e) => console.log("reset failed", e.message));
  const jobs = (await (await fetch(APP + "/api/jobs")).json()).items;
  STANDUP = jobs.find((j) => j.filename === "standup-thursday.m4a").id;
  LECTURE = jobs.find((j) => j.filename === "lecture-week-3.mp3").id;
  CONV = jobs.find((j) => j.filename === "conversation.m4a").id;
  const b = await chromium.launch({ args: ["--disable-dev-shm-usage"] });
  const meta = [];
  for (const theme of THEMES) for (const vp of VPS) {
    const tag = vp === "desktop" ? "2560×1440 · 2×" : vp === "laptop" ? "1280×800 window · 2×" : "390×844 · 2×";
    const note = `${theme} · ${tag} · base = the current web source (#71–#77 built) in the VITE_MOCK preview · NEW adds only this change · ${CAP}`;
    for (const sc of SC) {
      if (ONLY.length && !ONLY.includes(sc.id)) continue;
      const mains = [], zooms = [];
      for (const [i, col] of sc.cols.entries()) {
        const { ctx, p } = await open(b, theme, vp, sc, col, null);
        meta.push({ id: sc.id, col: i, vp, theme, overflow: await p.evaluate(() => document.documentElement.scrollWidth - innerWidth) });
        if (i === 0 || i === sc.rec) mains[i] = await b64(p);
        const z = col.zoom || sc.zoom;
        if (z !== "viewport") await grow(p, vp, 4000);
        zooms[i] = await zoomShot(p, z, sc.zoomN, vp === "phone" ? 2400 : sc.zoomH);
        await ctx.close();
      }
      const R = sc.cols[sc.rec];
      await compose(b, `p79-${sc.id}-${sc.slug}-${vp}-${theme}.png`, [[sc.cols[0].lab, [mains[0]]], [R.lab, [mains[sc.rec]]]], { title: `#79 · ${sc.t}`, note, theme, w: vp === "desktop" ? "1600" : vp === "laptop" ? "1.6x" : "2x" });
      await compose(b, `p79-${sc.id}-${sc.slug}-zoom-${vp}-${theme}.png`, sc.cols.map((c, i) => [c.lab, zooms[i] ? [zooms[i]] : []]), { title: `#79 · ${sc.t} — zoom${sc.cols.length > 2 ? ", every option next to CURRENT" : ""}`, note, theme, w: vp === "desktop" ? (sc.stack ? "1.5x" : "2.2x") : vp === "laptop" ? "1.6x" : "2x", grid: vp === "desktop" && sc.cols.length > 2, stack: vp === "desktop" && sc.stack });
      if (sc.states && !ARG.nostates) {
        const shots = [];
        for (const [k, lab, h] of sc.states) {
          const col = sc.cols.find((c) => c.chg === sc.stChg);
          const { ctx, p } = await open(b, theme, vp, sc, col, k, h);
          meta.push({ id: `${sc.id}S-${k}`, vp, theme, overflow: await p.evaluate(() => document.documentElement.scrollWidth - innerWidth) });
          const z = sc.stZoom || col.zoom || sc.zoom;
          if (z !== "viewport") await grow(p, vp, 4000);
          const s = await zoomShot(p, z, 4, vp === "phone" ? 1800 : 1100);
          if (s) shots.push([lab, s]);
          await ctx.close();
        }
        const p = await b.newPage({ viewport: { width: 1200, height: 800 } });
        const bg = theme === "dark" ? "#05080d" : "#0f172a";
        const cols = vp === "desktop" ? 2 : 4;
        await p.setContent(`<body style="margin:0;background:${bg};font:600 22px system-ui;color:#fff;padding:24px;width:max-content">
          <div style="font-size:34px;margin-bottom:6px">#79 · ${sc.t.split(" · ")[0]} — states (NEW only, on the recommended option)</div>
          <div style="font:400 18px system-ui;color:#cbd5e1;margin-bottom:18px;max-width:2400px">${theme} · ${tag} · ${CAP}</div>
          <div style="display:grid;grid-template-columns:repeat(${cols},max-content);gap:26px;align-items:start">${shots.map(([l, i]) => `<div><div style="margin-bottom:8px;color:#93c5fd">${l}</div><img data-s="${vp === "desktop" ? 2.2 : 2}" style="display:block;border-radius:8px;border:1px solid #334155" src="data:image/png;base64,${i}"></div>`).join("")}</div></body>`);
        await p.evaluate(() => Promise.all([...document.images].map((i) => i.decode().then(() => { i.style.width = Math.round(i.naturalWidth / Number(i.dataset.s)) + "px"; }))));
        const sw = await p.evaluate(() => document.body.scrollWidth);
        await p.setViewportSize({ width: sw, height: 800 });
        const file = `p79-${sc.id}S-states-${vp}-${theme}.png`;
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
