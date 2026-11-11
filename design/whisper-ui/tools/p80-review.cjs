/**
 * #80 P5 Meet and Teams — CURRENT vs NEW captures for the console (80-7..80-15). The Mac changes 80-1..80-6 are
 * p80-mac.cjs. VITE_MOCK preview of the current web source in Docker (container p80-mockvite); [sample] meeting, attendees,
 * calendars and action items (p80-sample.cjs); read-only (non-GET aborted; provider /models and /test stubbed; nothing
 * under /api/calendar* is ever read from a live app).
 *   APP_URL=http://<preview container IP>:5174 tools/run.sh p80-review.cjs      ONLY=7,8 · THEME=light
 * Per change: p80-<n>-<slug>-<vp>-<theme>.png (CURRENT | recommended NEW, whole page), …-zoom-… (every option next to
 * CURRENT, zoomed), and a states sheet p80-<n>S-states-… where the change has states.
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");
const { DICTATE } = require("./p72-sample.cjs");
const S80 = require("./p80-sample.cjs");
const APP = process.env.APP_URL || "http://host.docker.internal:5180";
const ROOT = path.resolve(__dirname, "..");
const OUT = path.join(ROOT, "review-out/p80");
fs.mkdirSync(OUT, { recursive: true });
const JS = fs.readFileSync(path.join(ROOT, "changes/80-meetings.js"), "utf8");
const VP = { desktop: { width: 2560, height: 1440 }, phone: { width: 390, height: 844 } };
const ONLY = (process.env.ONLY || "").split(",").filter(Boolean);
const THEMES = process.env.THEME ? [process.env.THEME] : ["light", "dark"];
const VPS = process.env.VP ? [process.env.VP] : ["desktop", "phone"];
const wait = (p, ms) => p.waitForTimeout(ms);
const NOW = Date.now();
// today's Mac app publishes all four shortcuts and the #76 preview (P8.1 built and live)
const SC4 = { ...DICTATE.shortcuts, edit: "Ctrl+Alt+E", assistant: "Ctrl+Alt+A" };
const D0 = { ...DICTATE, shortcuts: SC4, chords: SC4, preview: { master: true, enabled: true }, assistant: { enabled: true } };
const JOB = "#/job/" + S80.MEETING_JOB_ID;
const DJ = "#p-job section.card.job";
// #78-1 C (owner, 11 Nov: chat bubbles, You on the right) — drawn with changes/78-speakers.js on both sides of every job-page image
const JS78 = fs.readFileSync(path.join(ROOT, "changes/78-speakers.js"), "utf8");
const SPK = { 0: 1, 2: 1, 4: 1, 6: 2, 7: 1, 9: 3, 11: 1, 13: 1 };
const SEGS78 = S80.meetingJob().segments.map((x) => ({ idx: x.idx, start: x.start, end: x.end, speaker: x.speaker, k: x.speaker === "you" ? "you" : "o" + (SPK[x.idx] || 2) }));
const SPN = [{ key: "you", ordinal: 0, name: "You", me: true }, { key: "o1", ordinal: 1, name: "Speaker 1" }, { key: "o2", ordinal: 2, name: "Speaker 2" }, { key: "o3", ordinal: 3, name: "Speaker 3" }];
const NAMED = [SPN[0], { ...SPN[1], name: "Alex Example" }, { ...SPN[2], name: "Sam Sample" }, SPN[3]];
const D78 = (named) => ({ call: { segs: SEGS78, speakers: { speakerN: named ? NAMED : SPN, named: NAMED } } });
const BASE80 = ["headB"]; // 80-10 B (owner, 11 Nov)

const SC = [
  { id: "7", slug: "dictation-card-calls", hash: "#/system?sec=dictation", rec: 1, zoom: "#dict-card", zoomH: 1300,
    t: "80-7 · Dictation card: a “Calls” row (is the Mac asking to record calls, is call audio allowed) + System Audio Recording under Permissions",
    cols: [{ lab: "CURRENT · no word about calls" }, { lab: "NEW · Calls ● On · what it asks for · call audio allowed · live text", chg: "card" }],
    states: [["on", "On (default)"], ["off", "Turned off on the Mac"], ["silent", "Last call: the other side was silent → the fix"], ["older", "Older Whisper Dictate — no call recording"]], stChg: "card" },
  { id: "8", slug: "connections-calendars", hash: "#/system?tab=connections", rec: 1, zoom: "#stpanel-connections .sysd", zoomH: 1500,
    t: "80-8 · System → Connections: a Calendars tile — calendar links (internet and home network), Apple Calendar from the Mac, Microsoft 365, Google",
    cols: [{ lab: "CURRENT · Connections: Home Assistant + LM Studio proxy" }, { lab: "NEW · Calendars tile + section: connected accounts, Sync now, Disconnect, sign-in rows", chg: "cal" }],
    states: [["empty", "Nothing connected yet (Google not set up in .env)"], ["addics", "Add a calendar link (internet)"], ["home", "Add a home-network link — allowed only because you added it"], ["err", "The link isn't a calendar"], ["list", "Four connected"]], stChg: "cal" },
  { id: "9", slug: "calendar-sign-in", hash: "#/system?tab=connections", rec: 1, zoom: "#stpanel-connections .sysd", zoomH: 1100,
    t: "80-9 · Calendars → signing in: Microsoft code, Google (and its paste-the-address fallback), Teams admin approval, expired sign-in",
    cols: [{ lab: "CURRENT · no calendar sign-in anywhere" }, { lab: "NEW · Sign in with Microsoft: the code, where to enter it, waiting", chg: "signin" }],
    states: [["mscode", "Microsoft: enter the code on any device"], ["msdone", "Microsoft: signed in (Teams needs an admin OK)"], ["consent", "Teams import: the admin approval steps"], ["gopen", "Google: page opened, waiting"], ["gpaste", "Google from another computer: paste the address"], ["reauth", "Access expired: Sign in again"]], stChg: "signin" },
  { id: "10", slug: "meeting-header", hash: JOB, rec: 1, zoom: DJ, zoomH: 560, stH: 460,
    t: "80-10 · A recording linked to a calendar event: its title, time, platform and attendees on the job page (pick one)",
    cols: [{ lab: "CURRENT · a call shows its file name" }, { lab: "A (recommended) · the event title in the header + an attendee strip", chg: "headA" }, { lab: "B · a separate Meeting box under the header", chg: "headB" }],
    states: [["auto", "Matched automatically"], ["suggested", "Two events overlap — pick one"], ["none", "No event — Link to an event…"], ["edit", "+ Add someone who was there"]], stChg: "headA" },
  { id: "11", slug: "names-from-attendees", hash: JOB, rec: 1, zoom: DJ, zoomH: 1800, stH: 1500, base80: BASE80, p78: ["callTodayC"],
    t: "80-11 · Attendee names on the speakers (with P4): review the proposal, then apply (pick a place)",
    cols: [{ lab: "CURRENT* · You / Others bubbles (78-1 C) + the Meeting box (80-10 B)" }, { lab: "A (recommended) · a review panel at the top of Transcript (P4 speakers in the bubbles)", chg: "namesA", p78: ["callAC"] }, { lab: "B · inside P4's Speakers tab", chg: "namesB", p78: ["callAC"] }],
    states: [["review", "Review: 2 sure, 1 not sure, 1 silent"], ["applied", "Applied (Undo)"], ["nop4", "Without P4: a likely name on each Others line"]], stChg: "namesA",
    stP78: { review: ["callAC"], applied: ["callAC"], nop4: ["callTodayC"] } },
  { id: "12", slug: "import-meeting-transcript", hash: JOB, rec: 1, zoom: DJ, zoomH: 1700, stH: 1400, base80: BASE80, p78: ["callTodayC"],
    t: "80-12 · Import the meeting's own transcript — a Teams / Meet file first, the Teams / Meet APIs later",
    cols: [{ lab: "CURRENT* · bubbles (78-1 C) + the Meeting box (80-10 B); no way to bring in the meeting's transcript" }, { lab: "NEW · Import transcript… above the lines", chg: "import" }],
    states: [["dialog", "Choose a file"], ["found", "Found 4 names, lined up +38 s"], ["nonames", "File without names"], ["teams", "Later: straight from Teams (Microsoft connected)"]], stChg: "import" },
  { id: "13", slug: "action-items-tab", hash: JOB, rec: 1, zoom: DJ, zoomH: 1700, stH: 1500, base80: BASE80, p78: ["callTodayC"],
    t: "80-13 · Action items tab: who does what by when, ticked off here (pick one)",
    cols: [{ lab: "CURRENT* · bubbles (78-1 C) + the Meeting box (80-10 B); actions only inside a Meeting notes document" }, { lab: "A (recommended) · a checklist", chg: "actA" }, { lab: "B · a table", chg: "actB" }],
    states: [["list", "4 open, 1 done (collapsed)"], ["picker", "Assign: Me, attendees, Unassigned, add a person"], ["empty", "Empty, Meeting notes exist"], ["nodoc", "Empty, no Meeting notes"]], stChg: "actA" },
  { id: "14", slug: "history-meeting-rows", hash: "#/history", rec: 1, zoom: "#p-history section.card", zoomH: 1000,
    t: "80-14 · History: a meeting shows its title (file name under it) and Source “Meeting”",
    cols: [{ lab: "CURRENT · call-2026-11-10-100204.wav · Call" }, { lab: "NEW · Q4 launch sync · Teams · 5 attendees · 4 open action items", chg: "hist" }] },
  { id: "15", slug: "meeting-cloud-note", hash: JOB, data: { cloud: true }, rec: 1, zoom: DJ, zoomH: 760, stH: 460, base80: BASE80, p78: ["callTodayC"],
    t: "80-15 · A meeting transcribed by a cloud worker: one line on what left the machine and what didn't",
    cols: [{ lab: "CURRENT* · the Meeting box (80-10 B) + bubbles (78-1 C); “on Groq” + the cloud chips" }, { lab: "NEW · the meeting's cloud note: audio left, names/emails/calendar stayed", chg: "cloud" }] },
];
const CAP = "CURRENT* = today's build + the owner-approved 80-10 B Meeting box and 78-1 C chat bubbles (both not built yet) on both sides. [sample] data: the meeting “Q4 launch sync”, attendees (Alex Example, Sam Sample, Riley Test, Jordan Demo), example.com emails, transcript lines, action items, calendars and addresses are invented (tools/p80-sample.cjs); the rest is the VITE_MOCK preview's own sample data (it has no Home Assistant / LM proxy, so those tiles read Not available today). Read-only, non-GET aborted.";

async function guard(ctx, sc) {
  const job = S80.meetingJob(NOW);
  if (sc.data && sc.data.cloud) Object.assign(job, { cloud_provider: "groq", cloud_model: "whisper-large-v3-turbo", worker_id: "wk_groq", worker_label: "Groq", model: "whisper-large-v3-turbo", speed_x: 61.2, processing_sec: 37.9 });
  await ctx.route("**/*", async (r) => {
    const req = r.request();
    if (!["GET", "HEAD", "OPTIONS"].includes(req.method())) return r.abort();
    const u = new URL(req.url());
    const json = (b) => r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(b) });
    if (/\/api\/providers\/[^/]+\/(models|test)/.test(u.pathname)) return json({ models: [], fetched_at: new Date().toISOString(), source: "cache" });
    if (u.pathname === "/api/dictate") return json(D0);
    if (u.pathname === "/api/jobs/" + S80.MEETING_JOB_ID) return json(job);
    if (u.pathname === "/api/jobs" && !u.searchParams.get("q")) {
      const resp = await r.fetch();
      const d = await resp.json();
      const strip = ({ segments, ...x }) => x;
      d.items = (d.items || []).map((x) => (x.id === S80.MEETING_JOB_ID ? strip(job) : x));
      const add = strip(S80.secondMeeting(NOW));
      d.items = [...d.items, add].sort((a, b) => (a.created_at < b.created_at ? 1 : -1));
      return json(d);
    }
    return r.fallback();
  });
}

async function open(b, theme, vp, sc, col, state) {
  const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, colorScheme: theme, timezoneId: "UTC" });
  await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch {} }, theme);
  await guard(ctx, sc);
  const p = await ctx.newPage();
  p.on("pageerror", (e) => console.log("  pageerror:", String(e.message).slice(0, 200)));
  p.on("console", (m) => { if (/p80/.test(m.text())) console.log("  console:", m.text()); });
  await p.goto(APP + "/" + (col.hash || sc.hash), { waitUntil: "load", timeout: 30000 });
  await wait(p, 3000);
  const c78 = (state && sc.stP78 && sc.stP78[state]) || col.p78 || sc.p78;
  if (c78) {
    await p.evaluate((s) => { window.__S78 = s; window.__S78_APPLIED = false; }, { chgs: c78, state: null, D: D78(state === "applied") });
    await p.addScriptTag({ content: JS78 });
    await p.waitForFunction(() => window.__S78_APPLIED === true, null, { timeout: 8000 }).catch(() => console.log("!! inject78", sc.id));
  }
  if (col.chg || sc.base80) {
    await p.evaluate((s) => { window.__S80 = s; window.__S80_APPLIED = false; }, { chg: col.chg, state, base: sc.base80 || [], p78: !!c78 });
    await p.addScriptTag({ content: JS });
    await p.waitForFunction(() => window.__S80_APPLIED === true, null, { timeout: 8000 }).catch(() => console.log("!! inject", sc.id));
  }
  await wait(p, 400);
  return { ctx, p };
}

async function grow(p, vp) {
  const full = await p.evaluate(() => { let mx = document.documentElement.scrollHeight; document.querySelectorAll("*").forEach((e) => { if (e.clientHeight > innerHeight * 0.6 && e.scrollHeight > e.clientHeight + 4 && /auto|scroll/.test(getComputedStyle(e).overflowY)) mx = Math.max(mx, e.scrollHeight + e.getBoundingClientRect().top); }); return Math.ceil(mx); });
  if (full > VP[vp].height) { await p.setViewportSize({ width: VP[vp].width, height: Math.min(full + 10, 9000) }); await wait(p, 400); }
}
const rectOf = (p, sel, n) => p.evaluate(([q, n]) => {
  const els = [...document.querySelectorAll(q)].filter((x) => x.offsetParent && getComputedStyle(x).display !== "none").slice(0, n || 1);
  if (!els.length) return null;
  const rs = els.map((e) => e.getBoundingClientRect());
  const x = Math.min(...rs.map((r) => r.x)), y = Math.min(...rs.map((r) => r.y));
  const x2 = Math.max(...rs.map((r) => r.right)), y2 = Math.max(...rs.map((r) => r.bottom));
  return { x, y: y + scrollY, w: x2 - x, h: y2 - y };
}, [sel, n]);
const b64 = async (p, o) => (await p.screenshot(o || {})).toString("base64");

async function compose(b, file, cols, { title, note, theme, w, stack }) {
  const p = await b.newPage({ viewport: { width: 1200, height: 800 }, deviceScaleFactor: 1 });
  const bg = theme === "dark" ? "#05080d" : "#0f172a";
  const html = cols.map(([lab, imgs], i) => `<div style="flex:none"><div style="margin:0 0 10px;font-size:26px;max-width:${stack ? 2400 : 1400}px;${i ? "color:#93c5fd" : ""}">${lab}</div>${imgs.map((s) => `<img data-w="${w}" style="display:block;margin:0 0 14px;border-radius:8px;border:1px solid #334155" src="data:image/png;base64,${s}">`).join("")}</div>`).join("");
  await p.setContent(`<body style="margin:0;background:${bg};font:600 24px system-ui;color:#fff;padding:24px;width:max-content">
    <div style="font-size:36px;margin-bottom:6px">${title}</div><div style="font:400 19px system-ui;color:#cbd5e1;margin-bottom:18px;max-width:2400px">${note}</div>
    <div style="display:flex;gap:36px;align-items:flex-start;${stack ? "flex-direction:column" : ""}">${html}</div></body>`);
  await p.evaluate(() => Promise.all([...document.images].map((i) => i.decode().then(() => { const w = i.dataset.w; i.style.width = (w.endsWith("x") ? Math.round(i.naturalWidth / Number(w.slice(0, -1))) : Number(w)) + "px"; }))));
  const sw = await p.evaluate(() => document.body.scrollWidth);
  await p.setViewportSize({ width: Math.max(1100, sw), height: 800 });
  await wait(p, 200);
  await p.screenshot({ path: path.join(OUT, file), fullPage: true });
  await p.close();
  console.log("wrote", file);
}

async function zoomShot(p, sc, col) {
  const r = await rectOf(p, col.zoom || sc.zoom, sc.zoomN);
  if (!r) { console.log("!! no zoom target", sc.id, col.lab); return null; }
  return b64(p, { clip: { x: Math.max(0, r.x - 6), y: Math.max(0, r.y - 6), width: r.w + 12, height: Math.min(r.h + 12, sc.zoomH) } });
}

(async () => {
  const b = await chromium.launch({ args: ["--disable-dev-shm-usage"] });
  const meta = [];
  for (const theme of THEMES) for (const vp of VPS) {
    const tag = vp === "desktop" ? "2560×1440 · 2×" : "390×844 · 2×";
    const note = `${theme} · ${tag} · base = the current web source (#71 layout d + #72–#76 built, #77 approved (console parts not on these pages)) in the VITE_MOCK preview · NEW adds only this change · ${CAP}`;
    for (const sc of SC) {
      if (ONLY.length && !ONLY.includes(sc.id)) continue;
      const mains = [], zooms = [];
      for (const [i, col] of sc.cols.entries()) {
        const { ctx, p } = await open(b, theme, vp, sc, col, null);
        meta.push({ id: sc.id, col: i, vp, theme, overflow: await p.evaluate(() => document.documentElement.scrollWidth - innerWidth) });
        if (i === 0 || i === sc.rec) {
          if (vp === "phone") await grow(p, vp);
          mains[i] = await b64(p);
        }
        await grow(p, vp);
        zooms[i] = await zoomShot(p, sc, col);
        await ctx.close();
      }
      const R = sc.cols[sc.rec];
      await compose(b, `p80-${sc.id}-${sc.slug}-${vp}-${theme}.png`, [[sc.cols[0].lab, [mains[0]]], [R.lab, [mains[sc.rec]]]], { title: `#80 · ${sc.t}`, note, theme, w: vp === "desktop" ? "1600" : "2x" });
      await compose(b, `p80-${sc.id}-${sc.slug}-zoom-${vp}-${theme}.png`, sc.cols.map((c, i) => [c.lab, zooms[i] ? [zooms[i]] : []]), { title: `#80 · ${sc.t} — zoom${sc.cols.length > 2 ? ", every option next to CURRENT" : ""}`, note, theme, w: vp === "desktop" ? "1.6x" : "1.4x", stack: vp === "desktop" });
      if (sc.states) {
        const shots = [];
        for (const [k, lab] of sc.states) {
          const col = sc.cols.find((c) => c.chg === sc.stChg);
          const { ctx, p } = await open(b, theme, vp, sc, col, k);
          meta.push({ id: `${sc.id}S-${k}`, vp, theme, overflow: await p.evaluate(() => document.documentElement.scrollWidth - innerWidth) });
          await grow(p, vp);
          const z = await zoomShot(p, { ...sc, zoomH: sc.stH || 900 }, col);
          if (z) shots.push([lab, z]);
          await ctx.close();
        }
        const p = await b.newPage({ viewport: { width: 1200, height: 800 } });
        const bg = theme === "dark" ? "#05080d" : "#0f172a";
        const cols = vp === "desktop" ? 1 : 3;
        await p.setContent(`<body style="margin:0;background:${bg};font:600 22px system-ui;color:#fff;padding:24px;width:max-content">
          <div style="font-size:34px;margin-bottom:6px">#80 · ${sc.t.split(" · ")[0]} — states (NEW only, on the recommended option)</div>
          <div style="font:400 18px system-ui;color:#cbd5e1;margin-bottom:18px;max-width:2400px">${theme} · ${tag} · ${CAP}</div>
          <div style="display:grid;grid-template-columns:repeat(${cols},max-content);gap:26px">${shots.map(([l, i]) => `<div><div style="margin-bottom:8px;color:#93c5fd">${l}</div><img data-s="${vp === "desktop" ? 1.6 : 2}" style="display:block;border-radius:8px;border:1px solid #334155" src="data:image/png;base64,${i}"></div>`).join("")}</div></body>`);
        await p.evaluate(() => Promise.all([...document.images].map((i) => i.decode().then(() => { i.style.width = Math.round(i.naturalWidth / Number(i.dataset.s)) + "px"; }))));
        const sw = await p.evaluate(() => document.body.scrollWidth);
        await p.setViewportSize({ width: sw, height: 800 });
        const file = `p80-${sc.id}S-states-${vp}-${theme}.png`;
        await p.screenshot({ path: path.join(OUT, file), fullPage: true });
        await p.close();
        console.log("wrote", file);
      }
    }
  }
  fs.writeFileSync(path.join(OUT, "measure.json"), JSON.stringify(meta, null, 1));
  console.log("overflow > 0:", JSON.stringify(meta.filter((m) => m.overflow > 0)));
  await b.close();
})();
