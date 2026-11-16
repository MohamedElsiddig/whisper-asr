/**
 * P9 F3 post-build check — the BUILT AI Summary panel (79-4 + #82-4) in a VITE_MOCK preview of the branch, under the
 * approved captures (copy review-out/p79/p79-4* and review-out/p82/p82-4* to review-out/p9-f3/ref/ first; gitignored).
 * Read-only: every non-GET is aborted; /api/events is cut; provider /models and /test are stubbed. Each state answers
 * GET …/summary (and /api/textmodel where it matters) here, so the mock's AI is never asked. All text is [sample].
 *   APP_URL=http://host.docker.internal:5193 tools/run.sh p9-f3-built.cjs            THEME=light · VP=desktop
 * Writes review-out/p9-f3/p9-f3-<sheet>-<vp>-<theme>.png (APPROVED above BUILT, 2×).
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");
const APP = process.env.APP_URL;
const OUT = path.resolve(__dirname, "../review-out/p9-f3");
const REF = path.join(OUT, "ref");
fs.mkdirSync(OUT, { recursive: true });
const VP = { desktop: { width: 2560, height: 1440 }, phone: { width: 390, height: 844 } };
const THEMES = process.env.THEME ? [process.env.THEME] : ["light", "dark"];
const VPS = process.env.VP ? [process.env.VP] : ["desktop", "phone"];
const JOB = "01JMOCKCLIP20"; // "Site visit [sample]": one part
const PARTS_JOB = "01JMOCKCONV"; // "Thursday standup [sample]": two parts (01JMOCKCONV, 01JMOCKCALL)
const AR_NOTE = "01JMOCKNOTE0004"; // Arabic, no recording
const ago = (m) => new Date(Date.now() - m * 60000).toISOString();

const base = (job, o = {}) => ({
  lang: "auto", status: "done", stale: false, stale_reasons: [], inputs: { notes: true, marks: 2, parts: 1, audio_sec: 1080 }, progress: null, error: null,
  model: "sample-7b-instruct", engine: "local", cloud: false, provider: null, created_at: ago(90), flags: [],
  purpose: "[sample] Weekly standup to agree the console rollout order and check for blockers.",
  subjects: ["[sample] Deployment timeline for the new console", "[sample] Keeping the API OpenAI-compatible", "[sample] Audio retention", "[sample] Worker stability on the GPU"],
  outcomes: ["[sample] The API stays OpenAI-compatible, so existing scripts keep working", "[sample] Audio is kept 7 days; transcripts are kept", "[sample] No blockers raised"],
  next_steps: [
    { text: "[sample] Share the rollout timeline for the new console by Friday", owner: "Sara", t: 3, job_id: job },
    { text: "[sample] Check which scripts still call the old endpoint", owner: null, t: 9, job_id: job },
    { text: "[sample] Send last week's retention numbers to the team", owner: null, t: null, job_id: null },
  ],
  discussion: [
    { text: "[sample] The timeline for the new console comes first", t: 3, job_id: job },
    { text: "[sample] Keeping the API compatible avoids breaking scripts", t: 9, job_id: job },
    { text: "[sample] The worker is stable on the GPU", t: 27, job_id: job },
  ],
  ...o,
});
const AR = {
  ...base(null), inputs: { notes: true, marks: 0, parts: 0, audio_sec: 0 },
  purpose: "[sample] اجتماع أسبوعي لمراجعة موعد الإطلاق وتوزيع المهام.", subjects: ["موعد الإطلاق", "صفحة الأسعار", "اختبار الجودة"],
  outcomes: ["تأجيل الإطلاق إلى ٢٤ نوفمبر لإتاحة أسبوع إضافي للاختبار"],
  next_steps: [{ text: "تحديث صفحة الأسعار قبل الخميس", owner: "سارة", t: null, job_id: null }, { text: "تأكيد الموعد الجديد مع فريق الاختبار", owner: null, t: null, job_id: null }],
  discussion: [{ text: "الفريق يحتاج أسبوعًا إضافيًا للاختبار", t: null, job_id: null }],
};
const NONE = { status: 404, body: { error: "no summary", code: "no_summary", detail: "no summary" } };
const TM = (o) => ({ source: "lmstudio", model: "sample-7b-instruct", provider_id: null, cloud_allowed: false, ready: true, reason: null, sources: [], ...o });

const STATES = [
  { id: "empty", lab: "Not written yet", sum: NONE },
  { id: "running", lab: "Writing · part 2 of 4", sum: base(JOB, { status: "running", progress: { step: "Reading", done: 1, total: 4 }, purpose: "", subjects: [], outcomes: [], next_steps: [], discussion: [] }) },
  { id: "stale", lab: "Out of date → Regenerate", sum: base(JOB, { stale: true, stale_reasons: ["notes"] }) },
  { id: "failed", lab: "New run failed its checks — the old one is kept", sum: base(JOB, { status: "failed", error: { code: "bad_structure", detail: "a section was missing" } }) },
  { id: "flags", lab: "Flags", sum: base(JOB, { flags: ["numbers_unchecked", "owner_dropped"] }) },
  { id: "cloud", lab: "Cloud text model in the meta line", sum: base(JOB, { cloud: true, engine: "cloud", provider: "OpenAI", model: "gpt-5-mini" }) },
  { id: "cloudempty", lab: "Cloud text model: the note under Write summary", sum: NONE, tm: TM({ source: "cloud", model: "gpt-5-mini", cloud_allowed: true }) },
  { id: "ar", lab: "Arabic note: Arabic summary + English switch", hash: `#/note/${AR_NOTE}?tab=summary`, sum: AR },
  { id: "nomodel", lab: "No text model", sum: NONE, tm: TM({ model: "" }) },
];
const PARTS = [
  { id: "added", lab: "Part 2 added → Out of date", hash: `#/job/${PARTS_JOB}?tab=summary&from=notes`,
    sum: base(PARTS_JOB, { stale: true, stale_reasons: ["part_added"], inputs: { notes: true, marks: 2, parts: 1, audio_sec: 1080 } }) },
  { id: "removed", lab: "A part removed → Out of date; its links become a grey chip", hash: `#/job/${PARTS_JOB}?tab=summary&from=notes`,
    sum: base(PARTS_JOB, { stale: true, stale_reasons: ["part_removed"], inputs: { notes: true, marks: 3, parts: 2, audio_sec: 1440 },
      outcomes: ["[sample] The API stays OpenAI-compatible", "[sample] Lina holds the price until the end of the month"],
      discussion: [{ text: "[sample] The timeline comes first", t: 3, job_id: PARTS_JOB }, { text: "[sample] The worker is stable", t: 15, job_id: "01JMOCKCALL" }, { text: "[sample] Confirm the 400 units", t: 40, job_id: "01JGONE" }] }) },
];

async function guard(ctx, o) {
  await ctx.route("**/*", async (r) => {
    const req = r.request();
    const u = new URL(req.url());
    const json = (b, status = 200) => r.fulfill({ status, contentType: "application/json", body: JSON.stringify(b) });
    if (/\/api\/providers\/[^/]+\/(models|test)/.test(u.pathname)) return json({ models: [], fetched_at: new Date().toISOString(), source: "cache" });
    if (u.pathname === "/api/events") return r.abort();
    if (!["GET", "HEAD", "OPTIONS"].includes(req.method())) return r.abort();
    if (o.sum && /^\/api\/notes\/[^/]+\/summary$/.test(u.pathname)) {
      if (u.searchParams.get("lang") === "en") return json(NONE.body, 404);
      return o.sum === NONE ? json(NONE.body, 404) : json(o.sum);
    }
    // the mock has no /api/textmodel: answer a local model unless the state sets one
    if (u.pathname === "/api/textmodel") return json(o.tm || TM());
    return r.fallback();
  });
}

async function shoot(b, o, vp, theme) {
  const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, colorScheme: theme });
  await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch {} }, theme);
  await guard(ctx, o);
  const p = await ctx.newPage();
  p.on("pageerror", (e) => console.log("  pageerror:", String(e.message).slice(0, 200)));
  await p.goto(`${APP}/${o.hash || `#/job/${JOB}?tab=summary&from=notes`}`, { waitUntil: "load", timeout: 30000 });
  await p.waitForTimeout(2500);
  const overflow = await p.evaluate(() => document.documentElement.scrollWidth - innerWidth);
  const buf = o.card ? await p.locator("main .card.job").first().screenshot() : await p.screenshot({ fullPage: vp === "phone" });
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
  await p.screenshot({ path: path.join(OUT, file), fullPage: true });
  console.log("wrote", file);
  await ctx.close();
}

(async () => {
  const b = await chromium.launch({ args: ["--disable-dev-shm-usage"] });
  for (const theme of THEMES) for (const vp of VPS) {
    const ph = vp === "phone";
    const W = ph ? 1000 : 2600;
    const shotW = ph ? 390 : 2560;
    const refW = ph ? 960 : W - 40;
    // 1 · the done panel (79-4)
    const d = await shoot(b, { sum: base(JOB) }, vp, theme);
    await sheet(b, `p9-f3-summary-${vp}-${theme}.png`, `P9 F3 built · AI Summary vs approved 79-4 · ${vp} · ${theme} · [sample] data`, [
      ref(`p79-4-ai-summary-${ph ? "phone" : "zoom-desktop"}-${theme}.png`, refW),
      `<h2>BUILT · #/job/{id}?tab=summary · ${VP[vp].width}×${VP[vp].height} · page overflow ${d.overflow} px</h2>${img(d.buf, shotW)}`,
    ], W);
    // 2 · states (79-4S)
    const cells = [];
    for (const st of STATES) {
      const s = await shoot(b, { ...st, card: !ph }, vp, theme);
      cells.push(`<div><h2>BUILT · ${st.lab} · overflow ${s.overflow} px</h2>${img(s.buf, ph ? 390 : 1240)}</div>`);
    }
    await sheet(b, `p9-f3-states-${vp}-${theme}.png`, `P9 F3 built · AI Summary states vs approved 79-4S · ${vp} · ${theme}`, [
      ref(`p79-4S-states-${vp}-${theme}.png`, refW),
      `<div style="display:grid;grid-template-columns:repeat(2, max-content);gap:16px">${cells.join("")}</div>`,
    ], W);
    // 3 · parts (82-4 / 82-4S): P1 / P2 refs, out-of-date reasons, part removed
    const pc = [];
    for (const st of PARTS) {
      const s = await shoot(b, { ...st, card: !ph }, vp, theme);
      pc.push(`<div><h2>BUILT · ${st.lab} · overflow ${s.overflow} px</h2>${img(s.buf, ph ? 390 : 1240)}</div>`);
    }
    await sheet(b, `p9-f3-parts-${vp}-${theme}.png`, `P9 F3 built · summary across parts vs approved 82-4 / 82-4S · ${vp} · ${theme}`, [
      ref(`p82-4S-states-${vp}-${theme}.png`, refW),
      `<div style="display:grid;grid-template-columns:repeat(2, max-content);gap:16px">${pc.join("")}</div>`,
    ], W);
  }
  await b.close();
})();
