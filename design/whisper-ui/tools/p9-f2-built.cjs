/**
 * P9 F2 post-build check — the BUILT note page (79-2 A note bar + tabs, 79-3 A editor and its states, 79-10 History link)
 * in a VITE_MOCK preview of the branch, under the approved #79 captures (copy review-out/p79/p79-{2,2S,3,3S,10}-* to
 * review-out/p9-f2/ref/ first; they are gitignored). Read-only: every non-GET is aborted except the PATCH a state needs,
 * which is answered here (409 / no answer) without reaching the mock; /api/events is cut; provider /models and /test are
 * stubbed. The mock's notes are [sample].
 *   APP_URL=http://<preview IP>:5174 tools/run.sh p9-f2-built.cjs            THEME=light · VP=desktop
 * Writes review-out/p9-f2/p9-f2-<sheet>-<vp>-<theme>.png (APPROVED above BUILT, 2×).
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");
const APP = process.env.APP_URL;
const OUT = path.resolve(__dirname, "../review-out/p9-f2");
const REF = path.join(OUT, "ref");
fs.mkdirSync(OUT, { recursive: true });
const VP = { desktop: { width: 2560, height: 1440 }, phone: { width: 390, height: 844 } };
const THEMES = process.env.THEME ? [process.env.THEME] : ["light", "dark"];
const VPS = process.env.VP ? [process.env.VP] : ["desktop", "phone"];
const JOB = "01JMOCKCLIP20"; // the mock's "Site visit [sample]" note, with marks
const NOTE = "01JMOCKNOTE0002";
const TEXT_NOTE = "01JMOCKNOTE0003"; // no recording
const iso = (d) => new Date(Date.now() - d * 86400000).toISOString();

const STATES = [
  { id: "noaudio", lab: "A note without a recording (#/note/{id})", hash: `#/note/${TEXT_NOTE}` },
  { id: "deleted", lab: "The recording was deleted", hash: `#/note/${TEXT_NOTE}`, note: { id: TEXT_NOTE, set: { recording_deleted_at: iso(9) } } },
  { id: "conflict", lab: "Changed in another tab", type: true, patch: "conflict" },
  { id: "failed", lab: "Couldn't save — kept in the tab, retries", type: true, patch: "abort" },
  { id: "versions", lab: "Versions (last 20) · a past version read-only + Restore this version", versions: true, note: { id: NOTE, set: { versions: 12 } } },
  { id: "empty", lab: "Empty — the hint right after the caret", hash: "#/note/01JMOCKNOTE0005", focus: true },
  { id: "trash", lab: "In Trash — read-only", note: { id: NOTE, set: { deleted_at: iso(2) } } },
  { id: "add", lab: "Not in Notes yet · Add to notes", noNote: true },
];

async function guard(ctx, o) {
  await ctx.route("**/*", async (r) => {
    const req = r.request();
    const u = new URL(req.url());
    const json = (b, status = 200) => r.fulfill({ status, contentType: "application/json", body: JSON.stringify(b) });
    if (/\/api\/providers\/[^/]+\/(models|test)/.test(u.pathname)) return json({ models: [], fetched_at: new Date().toISOString(), source: "cache" });
    if (u.pathname === "/api/events") return r.abort();
    if (req.method() === "PATCH" && o.patch === "conflict") {
      const theirs = await (await r.fetch({ method: "GET", postData: undefined })).json();
      return json({ error: "edited elsewhere", code: "edited_elsewhere", detail: "edited elsewhere", note: { ...theirs, updated_at: new Date().toISOString() } }, 409);
    }
    if (!["GET", "HEAD", "OPTIONS"].includes(req.method())) return r.abort();
    if (o.versions && /\/versions\/\d+$/.test(u.pathname))
      return json({ n: 3, title: "Site visit [sample]", body: "## Before the visit\n\n- [sample] Pricing sheet\n- [ ] Ask about parking", created_at: iso(1) });
    if (o.versions && u.pathname.endsWith("/versions"))
      return json([["Today 13:40", 0.05, 398], ["Yesterday 17:12", 1, 201], ["Yesterday 16:55", 1.01, 188], ["10 Nov 09:03", 3, 64]].map(([, d, c], i) => ({ n: 4 - i, title: "Site visit [sample]", chars: c, created_at: iso(d) })));
    if (o.note && u.pathname === `/api/notes/${o.note.id}`) return json({ ...(await (await r.fetch()).json()), ...o.note.set });
    if (o.noNote && u.pathname === `/api/jobs/${JOB}`) return json({ ...(await (await r.fetch()).json()), note: null });
    return r.fallback();
  });
}

async function shoot(b, o, vp, theme) {
  const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, colorScheme: theme });
  await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch {} }, theme);
  await guard(ctx, o);
  const p = await ctx.newPage();
  p.on("pageerror", (e) => console.log("  pageerror:", String(e.message).slice(0, 200)));
  await p.goto(`${APP}/${o.hash || `#/job/${JOB}?tab=notes&from=notes`}`, { waitUntil: "load", timeout: 30000 });
  await p.waitForTimeout(2500);
  if (o.type) {
    const ed = p.getByRole("textbox", { name: "Your notes" });
    await ed.click();
    await p.keyboard.press("End");
    await p.keyboard.type(" Follow up next Thursday.");
    await p.waitForTimeout(1800);
  }
  if (o.versions) {
    await p.getByRole("button", { name: /^Versions · / }).click();
    await p.waitForTimeout(600);
    await p.getByRole("complementary", { name: "Versions" }).getByRole("button").nth(2).click();
    await p.waitForTimeout(600);
  }
  if (o.focus) await p.getByRole("textbox", { name: "Your notes" }).click();
  // typing scrolled the page: shoot from the top
  await p.evaluate(() => { scrollTo(0, 0); document.querySelectorAll("*").forEach((e) => e.scrollTop && (e.scrollTop = 0)); });
  await p.waitForTimeout(200);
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
    // 1 · the note page: Your notes (79-3 A) and the transcript tab under the note bar (79-2 A)
    const notes = await shoot(b, {}, vp, theme);
    const tr = await shoot(b, { hash: `#/job/${JOB}` }, vp, theme);
    await sheet(b, `p9-f2-note-page-${vp}-${theme}.png`, `P9 F2 built · note page vs approved 79-3 A / 79-2 A · ${vp} · ${theme} · [sample] mock data`, [
      ref(`p79-3-your-notes-editor-${ph ? "phone" : "zoom-desktop"}-${theme}.png`, refW),
      `<h2>BUILT · #/job/{id}?tab=notes · ${VP[vp].width}×${VP[vp].height} · page overflow ${notes.overflow} px</h2>${img(notes.buf, shotW)}`,
      ref(`p79-2-note-page-${ph ? "phone" : "zoom-desktop"}-${theme}.png`, refW),
      `<h2>BUILT · #/job/{id} (Transcript tab, note bar on top) · overflow ${tr.overflow} px</h2>${img(tr.buf, shotW)}`,
    ], W);
    // 2 · states
    const cells = [];
    for (const st of STATES) {
      const s = await shoot(b, { ...st, card: !ph }, vp, theme);
      cells.push(`<div><h2>BUILT · ${st.lab} · overflow ${s.overflow} px</h2>${img(s.buf, ph ? 390 : 1240)}</div>`);
    }
    await sheet(b, `p9-f2-states-${vp}-${theme}.png`, `P9 F2 built · note page states vs approved 79-2S / 79-3S · ${vp} · ${theme}`, [
      ref(`p79-2S-states-${vp}-${theme}.png`, refW),
      ref(`p79-3S-states-${vp}-${theme}.png`, refW),
      `<div style="display:grid;grid-template-columns:repeat(${ph ? 2 : 2}, max-content);gap:16px">${cells.join("")}</div>`,
    ], W);
    // 3 · History link (79-10)
    const h = await shoot(b, { hash: "#/history" }, vp, theme);
    await sheet(b, `p9-f2-history-${vp}-${theme}.png`, `P9 F2 built · History ▤ Note · title vs approved 79-10 · ${vp} · ${theme}`, [
      ref(`p79-10-history-note-links-${ph ? "phone" : "zoom-desktop"}-${theme}.png`, refW),
      `<h2>BUILT · #/history · overflow ${h.overflow} px</h2>${img(h.buf, shotW)}`,
    ], W);
  }
  await b.close();
})();
