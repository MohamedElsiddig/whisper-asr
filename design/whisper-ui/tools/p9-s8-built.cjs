/**
 * P9 S8 post-build check — the BUILT #82 (resume a recording into the same note, all nine approved 13 Nov) in a VITE_MOCK
 * preview of the branch, under the approved captures (copy review-out/p82/p82-* to review-out/p9-s8/ref/ first;
 * gitignored). Read-only: every non-GET is aborted; /api/events is cut; provider /models and /test are stubbed. The
 * mock's two-part note (01JMOCKNOTE0001 = 01JMOCKCONV + 01JMOCKCALL) is the base; the part states (transcribing, audio
 * deleted, a part deleted, out of date, part removed, marks) are rewritten here on the GET answers.
 *   APP_URL=http://<preview>:5174 tools/run.sh p9-s8-built.cjs            THEME=light · VP=desktop · ONLY=<sheet id>
 * Writes review-out/p9-s8/p9-s8-<sheet>-<vp>-<theme>.png (APPROVED above BUILT, 2×). All data is [sample].
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");
const APP = process.env.APP_URL;
const OUT = path.resolve(__dirname, "../review-out/p9-s8");
const REF = path.join(OUT, "ref");
fs.mkdirSync(OUT, { recursive: true });
const VP = { desktop: { width: 2560, height: 1440 }, phone: { width: 390, height: 844 } };
const THEMES = process.env.THEME ? [process.env.THEME] : ["light", "dark"];
const VPS = process.env.VP ? [process.env.VP] : ["desktop", "phone"];
const NOTE = "01JMOCKNOTE0001", P1 = "01JMOCKCONV", P2 = "01JMOCKCALL";
const consent = { acknowledged_at: "2026-11-11T10:00:00Z", version: 1, text: { en: "", ar: "" } };

async function shoot(b, o, vp, theme) {
  const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, colorScheme: theme, locale: o.ar ? "ar-SA" : "en-US", permissions: ["microphone"] });
  await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch {} }, theme);
  await ctx.route("**/*", async (r) => {
    const req = r.request();
    const u = new URL(req.url());
    const json = (body) => r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(body) });
    if (/\/api\/providers\/[^/]+\/(models|test)/.test(u.pathname)) return json({ models: [], fetched_at: new Date().toISOString(), source: "cache" });
    if (u.pathname === "/api/events") return r.abort();
    if (!["GET", "HEAD", "OPTIONS"].includes(req.method())) return r.abort();
    if (u.pathname === "/api/consent") return json(consent);
    const rw = u.pathname === `/api/notes/${NOTE}` ? o.note : u.pathname === `/api/notes/${NOTE}/summary` ? o.sum : u.pathname.startsWith("/api/jobs/") ? o.job : null;
    if (rw) {
      const res = await r.fetch();
      return json(rw(await res.json(), u.pathname));
    }
    return r.fallback();
  });
  const p = await ctx.newPage();
  p.on("pageerror", (e) => console.log("  pageerror:", String(e.message).slice(0, 200)));
  await p.goto(`${APP}/${o.pre || o.hash}`, { waitUntil: "domcontentloaded", timeout: 60000 });
  await p.waitForTimeout(2000);
  if (o.pre) {
    if (o.preAct) await o.preAct(p);
    await p.evaluate((h) => (location.hash = h), o.hash);
    await p.waitForTimeout(1500);
  }
  if (o.act) await o.act(p);
  await p.waitForTimeout(600);
  const overflow = await p.evaluate(() => document.documentElement.scrollWidth - innerWidth);
  let buf;
  if (o.sel && vp === "desktop") {
    const box = await p.locator(o.sel).first().boundingBox();
    buf = await p.screenshot({ clip: { x: box.x, y: box.y, width: box.width, height: Math.min(box.height, o.top || 1100) }, timeout: 120000 });
  } else buf = await p.screenshot({ fullPage: vp === "phone" && !o.noFull, timeout: 120000 });
  await ctx.close();
  return { buf, overflow };
}

const img = (buf, w) => `<img style="display:block;border:1px solid #334155;width:${w}px" src="data:image/png;base64,${buf.toString("base64")}">`;
const ref = (name, w) => {
  const f = path.join(REF, name);
  return `<h2>APPROVED · ${name}</h2>${fs.existsSync(f) ? img(fs.readFileSync(f), w) : "<p>missing ref</p>"}`;
};
async function sheet(b, file, title, parts, width) {
  const ctx = await b.newContext({ viewport: { width, height: 800 }, deviceScaleFactor: 2 });
  const p = await ctx.newPage();
  await p.setContent(`<body style="margin:0;padding:16px;background:#0f172a;color:#fff;font:600 20px system-ui"><h1 style="font-size:24px;margin:0 0 10px">${title}</h1>${parts.join("")}</body>`);
  await p.screenshot({ path: path.join(OUT, file), fullPage: true, timeout: 240000 });
  console.log("wrote", file);
  await ctx.close();
}

const job1 = `#/job/${P1}?tab=transcript&from=notes`;
const job2 = `#/job/${P2}?tab=transcript&from=notes`;
const HUB = "section.card.hub";
const at = (h) => new Date(Date.now() - h * 3600_000).toISOString();
const third = (o) => (n) => ({ ...n, jobs: [...n.jobs, { ...n.jobs[1], id: "01JMOCKPART3", n: 3, filename: "Recording 11 Nov 10-05.webm", created_at: at(1), audio_sec: 252, ...o }], total_sec: n.total_sec + 252 });
const zoom = (id) => (vp, t) => [`p82-${id}-zoom-${vp}-${t}.png`];
const SHEETS = [
  { id: "1-record-more", title: "82-1 Record more", refs: zoom("1-record-more"), cells: [
    { lab: "Note bar: ● Record more left of Share", hash: job1, sel: HUB, top: 260 },
    { lab: "⋯ menu: Record more", hash: job1, sel: "body", top: 500, act: (p) => p.getByRole("button", { name: "More note actions" }).click() },
  ] },
  { id: "2-target", title: "82-2 Transcribe target + 82-8 line", refs: (vp, t) => [...zoom("2-transcribe-target")(vp, t), ...zoom("8-consent-resume")(vp, t)], cells: [
    { lab: "#/transcribe?note=… (EN)", hash: `#/transcribe?note=${NOTE}`, sel: "main .card:has(.dz)" },
    { lab: "Arabic browser (82-8 AR)", hash: `#/transcribe?note=${NOTE}`, ar: true, sel: "main .card:has(.dz)" },
  ] },
  { id: "3-parts", title: "82-3 A Parts row", refs: zoom("3-parts"), cells: [
    { lab: "Part 1 open", hash: job1, sel: HUB, top: 700 },
    { lab: "Part 2 open (its header, player, transcript)", hash: job2, sel: HUB, top: 700 },
  ] },
  { id: "3S-states", title: "82-3 / 82-5 states", refs: (vp, t) => [`p82-3S-states-${vp}-${t}.png`, `p82-5S-states-${vp}-${t}.png`], cells: [
    { lab: "Part 3 recording", pre: `#/transcribe?note=${NOTE}`, preAct: (p) => p.locator("button.recbtn:visible").first().click().then(() => p.waitForTimeout(2500)), hash: job1, sel: HUB, top: 320 },
    { lab: "Part 3 transcribing 40%", hash: job1, note: third({ status: "running", progress: 0.4 }), sel: HUB, top: 320 },
    { lab: "Audio retention: part 1 audio deleted", hash: job1, note: (n) => ({ ...n, jobs: n.jobs.map((j, i) => (i ? j : { ...j, audio_available: false })) }), sel: HUB, top: 320 },
    { lab: "A part's recording deleted: the rest renumber", hash: job2, note: (n) => ({ ...n, jobs: [{ ...n.jobs[1], n: 1 }], total_sec: n.jobs[1].audio_sec, part_deleted_at: at(20) }), sel: HUB, top: 320 },
  ] },
  { id: "4-summary", title: "82-4 one summary across parts", refs: (vp, t) => [...zoom("4-summary-across-parts")(vp, t), `p82-4S-states-${vp}-${t}.png`], cells: [
    { lab: "P1 / P2 refs, meta “2 parts”", hash: `#/job/${P1}?tab=summary&from=notes`, sel: ".nsum" },
    { lab: "Out of date: part 2 added", hash: `#/job/${P1}?tab=summary&from=notes`, sum: (s) => ({ ...s, stale: true, stale_reasons: ["part_added"], inputs: { ...s.inputs, parts: 1 } }), sel: ".nsum" },
    { lab: "Part removed: grey chip", hash: `#/job/${P1}?tab=summary&from=notes`, sum: (s) => ({ ...s, stale: true, stale_reasons: ["part_removed"], next_steps: s.next_steps.map((x, i) => (i ? { ...x, job_id: "gone" } : x)) }), sel: ".nsum" },
  ] },
  { id: "5-menu", title: "82-5 part ⋯ menu + remove confirm", refs: zoom("5-part-menu-edges"), cells: [
    { lab: "Part 1 ⋯ menu", hash: job1, sel: "body", top: 600, act: (p) => p.getByRole("button", { name: "Part 1 actions" }).click() },
    { lab: "Remove from this note… confirm", hash: job1, noFull: true, act: (p) => p.getByRole("button", { name: "Part 1 actions" }).click().then(() => p.getByRole("menuitem", { name: "Remove from this note…" }).click()) },
  ] },
  { id: "6-list", title: "82-6 Notes list / preview / History", refs: (vp, t) => [...zoom("6-notes-list-parts")(vp, t), `p82-6S-states-${vp}-${t}.png`], cells: [
    { lab: "Notes list + preview", hash: `#/notes?folder=meetings&sel=${NOTE}`, sel: "main", top: 900 },
    { lab: "History row link", hash: "#/history", sel: "main", top: 900 },
  ] },
  { id: "7-speakers", title: "82-7 speakers per part", refs: zoom("7-speakers-across-parts"), cells: [
    { lab: "Part 2: the info line after the player", hash: job2, sel: HUB, top: 800 },
  ] },
  { id: "9-marks", title: "82-9 marks per part", refs: zoom("9-marks-per-part"), cells: [
    { lab: "Your notes: marks grouped per part", hash: `#/job/${P1}?tab=notes&from=notes`, sel: HUB, top: 900,
      note: (n) => ({ ...n, marks: [{ job_id: P1, t: 16, note: "[sample] retention" }, { job_id: P1, t: 27, note: "[sample] worker stable on the GPU" }, { job_id: P2, t: 11, note: "[sample] 400 units by Friday" }] }) },
  ] },
];

(async () => {
  const b = await chromium.launch({ args: ["--disable-dev-shm-usage", "--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream", `--unsafely-treat-insecure-origin-as-secure=${APP}`] });
  for (const theme of THEMES) for (const vp of VPS) {
    const ph = vp === "phone";
    const W = ph ? 1000 : 2600;
    const refW = ph ? 960 : W - 40;
    for (const sh of SHEETS.filter((s) => !process.env.ONLY || process.env.ONLY.split(",").includes(s.id))) {
      const cells = [];
      for (const c of sh.cells) {
        const s = await shoot(b, c, vp, theme);
        cells.push(`<div><h2>BUILT · ${c.lab} · overflow ${s.overflow} px</h2>${img(s.buf, ph ? 390 : 2520)}</div>`);
      }
      await sheet(b, `p9-s8-${sh.id}-${vp}-${theme}.png`, `P9 S8 built · ${sh.title} vs approved · ${vp} · ${theme} · [sample] data`, [
        ...sh.refs(vp, theme).map((r) => ref(r, refW)),
        `<div style="display:grid;grid-template-columns:repeat(${ph ? 2 : 1}, max-content);gap:16px">${cells.join("")}</div>`,
      ], W);
    }
  }
  await b.close();
})();
