/**
 * #92 review — CURRENT (live console) vs NEW (changes/92-connectors.js injected) for 92-1, 92-1S, 92-2, 92-2S, 92-3, 92-3E.
 * Read-only: every non-GET is aborted, /api/events is cut, provider /models and /test are stubbed. The note's GET answer
 * is rewritten with [sample] text (title, body, language; summary/email dropped) so no meeting content is shown.
 *   NOTE=<note-id> tools/run.sh p92-review.cjs     (NOTE optional: else the first note in /api/notes)
 *   THEME=light|dark · VP=desktop|phone · ONLY=1,1S,2,2S,3,3E
 * Writes review-out/p92/p92-<id>-<vp>-<theme>.png (2×).
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");
const APP = process.env.APP_URL || "http://host.docker.internal:9000";
const OUT = path.resolve(__dirname, "../review-out/p92");
const CHG = fs.readFileSync(path.resolve(__dirname, "../changes/92-connectors.js"), "utf8");
const C84 = fs.readFileSync(path.resolve(__dirname, "../changes/84-auto-draft.js"), "utf8"); // approved #84-3 row, drawn when the live app lacks it
fs.mkdirSync(OUT, { recursive: true });
const VP = { desktop: { width: 2560, height: 1440 }, phone: { width: 390, height: 844 } };
const THEMES = process.env.THEME ? [process.env.THEME] : ["light", "dark"];
const VPS = process.env.VP ? [process.env.VP] : ["desktop", "phone"];

const MD_EN = `## Agenda
- Release date
- Retention defaults

Decided: ship on the **24th**. Brent owns the changelog.

## My to-dos
- [ ] Send Brent the retention numbers by Thursday [14:20]
- [ ] Record a second voice sample for This is me [31:40]
- [ ] Book the GPU box for Friday's test run [47:02]`;
const MD_AR_11 = `## المستجدات


## العوائق


## مهامي
- [ ] `;
const note = (title, body, lang = null) => (n) => ({ ...n, title, body, lang, preview: body.slice(0, 80), summary: null, summary_detail: null, email: null, recording_deleted_at: null, versions: 3 });
const EN = (body) => note("Q4 launch sync", body);
const AR = (body) => note("مزامنة إطلاق الربع الرابع", body, "ar");

async function shoot(b, o, vp, theme, id) {
  const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, colorScheme: theme });
  await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch {} }, theme);
  await ctx.route("**/*", async (r) => {
    const req = r.request(), u = new URL(req.url());
    const json = (x) => r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(x) });
    if (/\/api\/providers\/[^/]+\/(models|test)/.test(u.pathname)) return json({ models: [], fetched_at: new Date().toISOString(), source: "cache" });
    if (u.pathname === "/api/events") return r.fulfill({ status: 200, contentType: "text/event-stream", body: ": review\n\n" });
    if (!["GET", "HEAD", "OPTIONS"].includes(req.method())) return r.abort();
    if (o.note && u.pathname === `/api/notes/${id}`) return json(o.note(await (await r.fetch()).json()));
    return r.fallback();
  });
  const p = await ctx.newPage();
  p.on("pageerror", (e) => console.log("  pageerror:", String(e.message).slice(0, 200)));
  await p.goto(`${APP}/${o.hash.replace("<note>", id)}`, { waitUntil: "domcontentloaded", timeout: 60000 });
  await p.waitForTimeout(3500);
  if (o.base84tile && !(await p.$("#set-draft-l"))) await p.evaluate((src) => { window.__S84 = { chg: "tile" }; (0, eval)(src); }, C84);
  if (o.s92) {
    await p.evaluate((s) => (window.__S92 = s), o.s92);
    await p.evaluate(CHG);
  }
  await p.waitForTimeout(400);
  const overflow = await p.evaluate(() => document.documentElement.scrollWidth - innerWidth);
  const ph = vp === "phone";
  let clip;
  if (o.dlg) {
    // the dialog is fixed: shoot the viewport (phone = the whole bottom sheet; desktop = the dialog + a margin)
    const d = await p.evaluate(() => { const r = document.querySelector(".li-dlg").getBoundingClientRect(); return { x: r.left, y: r.top, w: r.width, h: r.height }; });
    clip = ph ? { x: 0, y: 0, width: 390, height: 844 } : { x: d.x - 40, y: Math.max(0, d.y - 40), width: d.w + 80, height: Math.min(1440, d.h + 80) };
    const buf = await p.screenshot({ clip, timeout: 120000 });
    await ctx.close();
    return { buf, overflow };
  }
  const r = await p.evaluate((sel) => {
    const [a, z] = sel.map((q) => document.querySelector(q).getBoundingClientRect());
    return { x: a.left + scrollX, y: a.top + scrollY, r: z.right + scrollX, b: z.bottom + scrollY };
  }, o.sel);
  const x = ph ? 0 : r.x - 8, w = ph ? 390 : Math.min(o.w || r.r - r.x + 16, 2560 - x);
  const h = Math.min(r.b - r.y + 16, ph ? 1600 : o.maxH || 760);
  const buf = await p.screenshot({ fullPage: true, clip: { x, y: Math.max(0, r.y - 8), width: w, height: h }, timeout: 120000 });
  await ctx.close();
  return { buf, overflow };
}

const img = (buf, w) => `<img style="display:block;border:1px solid #334155;border-radius:6px;width:${w}px" src="data:image/png;base64,${buf.toString("base64")}">`;
async function sheet(b, file, title, rows, ph, wide) {
  const W = ph ? 1000 : 2760, iw = ph ? 390 : wide ? 2300 : 1330;
  const html = rows.map((row) => `<div style="display:grid;grid-template-columns:repeat(${Math.min(2, row.length)},${ph ? iw + "px" : "max-content"});gap:${ph ? 40 : 50}px;margin:0 0 26px;align-items:start">${row
    .map((c) => `<div><div style="margin:0 0 8px;color:${c.lab.startsWith("NEW") ? "#93c5fd" : "#e2e8f0"}">${c.lab}${c.ov ? ` · overflow ${c.ov}px` : ""}</div>${img(c.buf, c.dlg && !ph ? Math.min(iw, 900) : iw)}</div>`).join("")}</div>`).join("");
  const ctx = await b.newContext({ viewport: { width: W, height: 800 }, deviceScaleFactor: 2 });
  const p = await ctx.newPage();
  await p.setContent(`<body style="margin:0;padding:20px;background:#0f172a;color:#fff;font:600 ${ph ? 15 : 22}px system-ui"><h1 style="font-size:${ph ? 18 : 28}px;margin:0 0 16px">${title}</h1>${html}</body>`);
  await p.screenshot({ path: path.join(OUT, file), fullPage: true, timeout: 240000 });
  await ctx.close();
  console.log("wrote", file);
}

const NOTEPG = "#/note/<note>";
const NOTESEL = ["section.card.hub", ".ne-wrap"];
const NE = ["section.card.hub", ".ne-wrap > .ne"];
const N = (lab, o) => ({ lab, o: { hash: NOTEPG, sel: NOTESEL, note: EN(MD_EN), ...o } });
const N3 = (lab, o) => N(lab, { sel: NE, ...o });
const D = (lab, state) => ({ lab, dlg: true, o: { hash: NOTEPG, note: EN(MD_EN), dlg: true, s92: { chg: "send", state } } });
const CONN = "#/system?tab=connections&sec=home-assistant";
const C = (lab, state) => ({ lab, o: { hash: CONN, sel: [".sttabs", "#stpanel-connections .sysd"], w: 2300, maxH: 900, ...(state ? { s92: { chg: "tile", state } } : {}) } });
const NOTESET = "#/system?tab=storage&sec=notes";
const T = (lab, s92) => ({ lab, o: { hash: NOTESET, base84tile: true, sel: [".sttabs", ".sysnotes"], w: 2300, maxH: 1000, ...(s92 ? { s92 } : {}) } });
const SHEETS = [
  { id: "1", title: "92-1 System → Connections → Connectors (names, repos, hints, results are [sample])", wide: true, rows: [[C("CURRENT · live Connections tab"), C("NEW · Connectors tile: Slack webhook · GitHub · Linear rows, Test results", "list")]] },
  { id: "1S", title: "92-1 states — NEW only (all values [sample]; the URLs are fakes)", wide: true, rows: [[
    C("NEW · empty", "empty"), C("NEW · add a Slack webhook (masked)", "add_slack"), C("NEW · not a Slack webhook URL", "add_bad"),
    C("NEW · edit GitHub: token kept, repo allowlist, label", "edit_github"), C("NEW · Test running", "testing"), C("NEW · remove confirm", "remove"),
  ]] },
  { id: "2", wide: true, title: "92-2 Send from a note — note text is [sample]", rows: [
    [N("CURRENT · live note page", {}), N("NEW · Send next to Share + Sent log under the note", { s92: { chg: "sent" }, maxH: 1000 })],
    [D("NEW · Send to Slack: exact message preview", "slack"), D("NEW · Create GitHub issues: one per ticked to-do", "issues")],
  ] },
  { id: "2S", title: "92-2 Send states — NEW only (links, numbers [sample])", rows: [
    [D("NEW · sending", "sending"), D("NEW · posted to Slack (webhook: no link)", "done_slack")],
    [D("NEW · issues created, with links", "done"), D("NEW · partial: 1 of 2", "partial")],
    [D("NEW · failed: nothing posted", "failed"), D("NEW · no connector yet", "none")],
  ] },
  { id: "3", title: "92-3 Template chips on an empty Your notes (note text [sample])", rows: [
    [N3("CURRENT · empty note + approved #84 strip ([sample]: no recording in the live app now)", { note: EN(""), s92: { chg: "tpl", state: "none", base84: true } }), N3("NEW · templates beside the #84 strip", { note: EN(""), s92: { chg: "tpl", state: "chips", base84: true } })],
    [N3("CURRENT · live text-only empty note (no #84 strip)", { note: EN("") }), N3("NEW · templates alone", { note: EN(""), s92: { chg: "tpl", state: "chips" } })],
    [N3("CURRENT · empty Arabic note", { note: AR("") }), N3("NEW · 1:1 picked → Arabic headings, RTL, Undo", { note: AR(MD_AR_11), s92: { chg: "tpl", state: "applied" } })],
  ] },
  { id: "3E", title: "92-3 Settings → Storage & access → Notes → Templates", wide: true, rows: [[
    T("CURRENT · live + approved #84-3 row (drawn: not deployed yet)"), T("NEW · Templates row (4 built-ins)", { chg: "tplset" }), T("NEW · editing Standup", { chg: "tplset", state: "edit" }),
  ]] },
];

(async () => {
  const id = process.env.NOTE || (await (await fetch(`${APP}/api/notes`)).json()).items[0].id;
  const b = await chromium.launch({ args: ["--disable-dev-shm-usage"] });
  for (const theme of THEMES) for (const vp of VPS) {
    for (const sh of SHEETS.filter((s) => !process.env.ONLY || process.env.ONLY.split(",").includes(s.id))) {
      const rows = [];
      for (const row of sh.rows) {
        const out = [];
        for (const c of row) {
          const o = { ...c.o };
          if (vp === "phone" && sh.id === "1" || vp === "phone" && sh.id === "1S") o.sel = ["#stpanel-connections .sysd-nav", "#stpanel-connections .sysd-main"];
          if (vp === "phone" && sh.id === "3E") o.sel = [".sysnotes", ".sysnotes"];
          const s = await shoot(b, o, vp, theme, id);
          out.push({ lab: c.lab, buf: s.buf, ov: s.overflow, dlg: c.dlg });
        }
        rows.push(out);
      }
      const ph = vp === "phone", wide = sh.wide && !ph;
      // wide tiles: one per line on desktop; phone: two per line
      const laid = wide ? rows.flatMap((row) => (row.every((c) => c.dlg) ? [row] : row.map((c) => [c]))) : ph ? rows.flat().reduce((a, c, i) => (i % 2 ? a[a.length - 1].push(c) : a.push([c]), a), []) : rows;
      await sheet(b, `p92-${sh.id}-${vp}-${theme}.png`, `${sh.title} · ${vp} ${ph ? "390×844" : "2560×1440"} · ${theme}`, laid, ph, wide);
    }
  }
  await b.close();
})();
