/**
 * #84 review — CURRENT (live console) vs NEW (changes/84-auto-draft.js injected) for 84-1, 84-1S, 84-2, 84-3.
 * Read-only: every non-GET is aborted, /api/events is cut, provider /models and /test are stubbed. Note bodies for the
 * drafted / owner-text cases are rewritten on the GET answer (labelled [sample]); the empty notes are real.
 *   tools/run.sh p84-review.cjs        THEME=light|dark · VP=desktop|phone · ONLY=1,1S,2,3
 * Writes review-out/p84/p84-<id>-<vp>-<theme>.png (2×).
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");
const APP = process.env.APP_URL || "http://host.docker.internal:9000";
const OUT = path.resolve(__dirname, "../review-out/p84");
const CHG = fs.readFileSync(path.resolve(__dirname, "../changes/84-auto-draft.js"), "utf8");
fs.mkdirSync(OUT, { recursive: true });
const VP = { desktop: { width: 2560, height: 1440 }, phone: { width: 390, height: 844 } };
const THEMES = process.env.THEME ? [process.env.THEME] : ["light", "dark"];
const VPS = process.env.VP ? [process.env.VP] : ["desktop", "phone"];
// live ids are never committed: pass an empty English and an empty Arabic note (and their recordings) in the environment
const EN = { note: process.env.EN_NOTE || "<note-id>", job: process.env.EN_JOB || "<job-id>" };
const AR = { note: process.env.AR_NOTE || "<note-id>", job: process.env.AR_JOB || "<job-id>" };
const tab = (n) => `#/job/${n.job}?tab=notes&from=notes`;

const MD_EN = `## What I said
- The worker should move to the GPU box before the next release. [12:04]
- Audio stays 7 days; transcripts can keep 30 days. [18:40]
- A 61 % voice match is too low — we need a second voice sample. [31:15]

## My to-dos
- [ ] Send Brent the retention numbers by Thursday [14:20]
- [ ] Record a second voice sample for This is me [31:40]
- [ ] Book the GPU box for Friday's test run [47:02]`;
const MD_AR = `## ما قلته
- ننقل العامل إلى جهاز الـGPU قبل الإصدار القادم. [12:04]
- يبقى الصوت سبعة أيام، والنصوص ثلاثين يوماً. [18:40]
- نسبة تطابق ٦١٪ قليلة، نحتاج عيّنة صوت ثانية. [31:15]

## مهامي
- [ ] أرسل أرقام مدة الحفظ إلى خالد يوم الخميس [14:20]
- [ ] سجّل عيّنة صوت ثانية لخيار «هذا أنا» [31:40]
- [ ] احجز جهاز الـGPU لتجربة يوم الجمعة [47:02]`;
const MD_OWN = `## Agenda
- Release date
- Retention defaults

Decided: ship on the **24th**. Brent owns the changelog.`;
const MD_TODO = `## My to-dos
- [ ] Send Brent the retention numbers by Thursday [14:20]
- [ ] Record a second voice sample for This is me [31:40]
- [ ] Book the GPU box for Friday's test run [47:02]`;
const body = (md, versions) => (n) => ({ ...n, body: md, preview: md.slice(0, 80), versions });

async function shoot(b, o, vp, theme) {
  const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, colorScheme: theme });
  await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch {} }, theme);
  await ctx.route("**/*", async (r) => {
    const req = r.request(), u = new URL(req.url());
    const json = (x) => r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(x) });
    if (/\/api\/providers\/[^/]+\/(models|test)/.test(u.pathname)) return json({ models: [], fetched_at: new Date().toISOString(), source: "cache" });
    if (u.pathname === "/api/events") return r.fulfill({ status: 200, contentType: "text/event-stream", body: ": review\n\n" });
    if (!["GET", "HEAD", "OPTIONS"].includes(req.method())) return r.abort();
    if (o.note && u.pathname === `/api/notes/${o.n.note}`) return json(o.note(await (await r.fetch()).json()));
    return r.fallback();
  });
  const p = await ctx.newPage();
  p.on("pageerror", (e) => console.log("  pageerror:", String(e.message).slice(0, 200)));
  await p.goto(`${APP}/${o.hash}`, { waitUntil: "domcontentloaded", timeout: 60000 });
  await p.waitForTimeout(3500);
  if (o.s84) {
    await p.evaluate((s) => (window.__S84 = s), o.s84);
    await p.evaluate(CHG);
  }
  await p.waitForTimeout(400);
  const overflow = await p.evaluate(() => document.documentElement.scrollWidth - innerWidth);
  const r = await p.evaluate((sel) => {
    const [a, z] = sel.map((q) => document.querySelector(q).getBoundingClientRect());
    return { x: a.left + scrollX, y: a.top + scrollY, r: z.right + scrollX, b: z.bottom + scrollY };
  }, o.sel);
  const ph = vp === "phone";
  const x = ph ? 0 : r.x - 8, w = ph ? 390 : Math.min(o.w || 1330, 2560 - x);
  const h = Math.min(r.b - r.y + 16, ph ? 1500 : o.maxH || 760);
  const buf = await p.screenshot({ fullPage: true, clip: { x, y: Math.max(0, r.y - 8 - (o.above || 0)), width: w, height: h + (o.above || 0) }, timeout: 120000 });
  await ctx.close();
  return { buf, overflow };
}

const img = (buf, w) => `<img style="display:block;border:1px solid #334155;border-radius:6px;width:${w}px" src="data:image/png;base64,${buf.toString("base64")}">`;
async function sheet(b, file, title, rows, ph, wide) {
  const W = ph ? 1000 : 2760, iw = ph ? 390 : wide ? 2300 : 1330;
  const cols = ph ? 2 : 2;
  const html = rows.map((row) => `<div style="display:grid;grid-template-columns:repeat(${Math.min(cols, row.length)},${iw}px);gap:${ph ? 40 : 50}px;margin:0 0 26px;align-items:start">${row
    .map((c) => `<div><div style="margin:0 0 8px;color:${c.lab.startsWith("NEW") ? "#93c5fd" : "#e2e8f0"}">${c.lab}${c.ov ? ` · overflow ${c.ov}px` : ""}</div>${img(c.buf, iw)}</div>`).join("")}</div>`).join("");
  const ctx = await b.newContext({ viewport: { width: W, height: 800 }, deviceScaleFactor: 2 });
  const p = await ctx.newPage();
  await p.setContent(`<body style="margin:0;padding:20px;background:#0f172a;color:#fff;font:600 ${ph ? 15 : 22}px system-ui"><h1 style="font-size:${ph ? 18 : 28}px;margin:0 0 16px">${title}</h1>${html}</body>`);
  await p.screenshot({ path: path.join(OUT, file), fullPage: true, timeout: 240000 });
  await ctx.close();
  console.log("wrote", file);
}

const NOTESEL = ["section.card.hub", ".ne-wrap"];
const C = (lab, o) => ({ lab, o: { n: EN, hash: tab(EN), sel: NOTESEL, ...o } });
const SHEETS = [
  { id: "1", title: "84-1 Draft from what I said — empty Your notes", rows: [[
    C("CURRENT · live, empty note", {}),
    C("NEW · ready (Speaker 2 = you, 82 % is [sample]; model = live setting)", { s84: { chg: "btn", state: "ready" } }),
  ]] },
  { id: "1S", title: "84-1 states — NEW only (CURRENT has no strip); speaker numbers / % are [sample]", strip: true, rows: [
    [C("NEW · drafting", { s84: { chg: "btn", state: "drafting" } }), C("NEW · failed (one-line reason)", { s84: { chg: "btn", state: "failed" } })],
    [C("NEW · not found: no This is me (= this note's real state today)", { s84: { chg: "btn", state: "no_me" } }), C("NEW · not found: no speakers yet", { s84: { chg: "btn", state: "not_diarized" } })],
    [C("NEW · not found: no speaker matched 65 %+", { s84: { chg: "btn", state: "not_matched" } }), C("NEW · not found: too little speech", { s84: { chg: "btn", state: "too_little" } })],
  ] },
  { id: "2", title: "84-2 A drafted note — note text is [sample]", rows: [
    [C("CURRENT · live, empty note (EN)", {}), C("NEW · drafted (EN)", { note: body(MD_EN, 1), s84: { chg: "drafted" }, maxH: 900 })],
    [C("CURRENT · live, empty note (AR)", { n: AR, hash: tab(AR) }), C("NEW · drafted (AR, RTL)", { n: AR, hash: tab(AR), note: body(MD_AR, 1), s84: { chg: "drafted" }, maxH: 900 })],
    [C("CURRENT · your own text [sample]", { note: body(MD_OWN, 3) }), C("NEW · My to-dos appended at the end", { note: body(`${MD_OWN}\n\n${MD_TODO}`, 4), s84: { chg: "drafted", state: "append" }, maxH: 900 })],
  ] },
  { id: "3", title: "84-3 Settings → Storage & access → Notes", rows: [[
    { lab: "CURRENT · live", o: { hash: "#/system?tab=storage&sec=notes", sel: [".sttabs", ".sysnotes"], w: 2300 } },
    { lab: "NEW · Draft my notes automatically (on)", o: { hash: "#/system?tab=storage&sec=notes", sel: [".sttabs", ".sysnotes"], w: 2300, s84: { chg: "tile" } } },
  ]] },
];

(async () => {
  const b = await chromium.launch({ args: ["--disable-dev-shm-usage"] });
  for (const theme of THEMES) for (const vp of VPS) {
    for (const sh of SHEETS.filter((s) => !process.env.ONLY || process.env.ONLY.split(",").includes(s.id))) {
      const rows = [];
      for (const row of sh.rows) {
        const out = [];
        for (const c of row) {
          const o = { ...c.o };
          if (sh.strip) (o.sel = [".ne-wrap", ".ne-tb"]), (o.above = 0);
          if (sh.id === "3" && vp === "phone") o.sel = [".sysnotes", ".sysnotes"];
          const s = await shoot(b, o, vp, theme);
          out.push({ lab: c.lab, buf: s.buf, ov: s.overflow });
        }
        rows.push(out);
      }
      const wide = sh.id === "3" && vp === "desktop";
      await sheet(b, `p84-${sh.id}-${vp}-${theme}.png`, `${sh.title} · ${vp} ${vp === "phone" ? "390×844" : "2560×1440"} · ${theme}`, wide ? rows[0].map((c) => [c]) : rows, vp === "phone", wide); // the tile is wide: CURRENT above NEW
    }
  }
  await b.close();
})();
