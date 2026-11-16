/**
 * P9 F6 post-build check — the BUILT 79-8 recording notice (+ the line under Record, Show it again), 79-12 Notes tile and
 * 79-11 "Also delete notes" in a VITE_MOCK preview of the branch, under the approved captures (copy
 * review-out/p79/p79-{8,8S,11,12,12S}-* to review-out/p9-f6/ref/ first; gitignored). Read-only: every non-GET is
 * aborted; /api/events is cut; provider /models and /test are stubbed; GET /api/consent is answered here.
 *   APP_URL=http://host.docker.internal:5196 tools/run.sh p9-f6-built.cjs            THEME=light · VP=desktop
 * Writes review-out/p9-f6/p9-f6-<sheet>-<vp>-<theme>.png (APPROVED above BUILT, 2×). All data is [sample].
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");
const APP = process.env.APP_URL;
const OUT = path.resolve(__dirname, "../review-out/p9-f6");
const REF = path.join(OUT, "ref");
fs.mkdirSync(OUT, { recursive: true });
const VP = { desktop: { width: 2560, height: 1440 }, phone: { width: 390, height: 844 } };
const THEMES = process.env.THEME ? [process.env.THEME] : ["light", "dark"];
const VPS = process.env.VP ? [process.env.VP] : ["desktop", "phone"];
const consent = (at) => ({ acknowledged_at: at, version: 1, text: { en: "", ar: "" } });

async function shoot(b, o, vp, theme) {
  const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, colorScheme: theme, locale: o.ar ? "ar-SA" : "en-US" });
  await ctx.addInitScript(([t, live]) => { try { localStorage.setItem("theme", t); if (live) localStorage.setItem("liveOn", "on"); } catch {} }, [theme, !!o.live]);
  await ctx.route("**/*", async (r) => {
    const req = r.request();
    const u = new URL(req.url());
    const json = (body) => r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(body) });
    if (/\/api\/providers\/[^/]+\/(models|test)/.test(u.pathname)) return json({ models: [], fetched_at: new Date().toISOString(), source: "cache" });
    if (u.pathname === "/api/events") return r.abort();
    if (!["GET", "HEAD", "OPTIONS"].includes(req.method())) return r.abort();
    if (u.pathname === "/api/consent") return json(consent(o.acked ? "2026-11-11T10:00:00Z" : null));
    if (o.off && u.pathname === "/api/settings") {
      const res = await r.fetch();
      return json({ ...(await res.json()), notes_auto_create: false });
    }
    return r.fallback();
  });
  const p = await ctx.newPage();
  p.on("pageerror", (e) => console.log("  pageerror:", String(e.message).slice(0, 200)));
  await p.goto(`${APP}/${o.hash}`, { waitUntil: "domcontentloaded", timeout: 60000 });
  await p.waitForTimeout(2000);
  if (o.act) await o.act(p);
  await p.waitForTimeout(500);
  const overflow = await p.evaluate(() => document.documentElement.scrollWidth - innerWidth);
  const buf = o.sel && vp === "desktop" ? await p.locator(o.sel).first().screenshot({ timeout: 120000 }) : await p.screenshot({ fullPage: vp === "phone" && !o.noFull, timeout: 120000 });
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
const record = (p) => p.locator("button.recbtn:visible").first().click();

const SHEETS = [
  { id: "consent", title: "79-8 A recording notice", refs: (vp, t) => [`p79-8-consent-notice-${vp === "phone" ? "phone" : "zoom-desktop"}-${t}.png`, `p79-8S-states-${vp}-${t}.png`], cells: [
    { lab: "First Record with Live on → the notice (EN)", hash: "#/transcribe", live: true, act: record, noFull: true, sel: ".consdlg" },
    { lab: "Arabic browser", hash: "#/transcribe", live: true, ar: true, act: record, noFull: true, sel: ".consdlg" },
    { lab: "After “I understand”: the line under Record", hash: "#/transcribe", acked: true, sel: "main .card:has(.dz)" },
    { lab: "Transcription defaults → Recording notice · Show it again", hash: "#/system?tab=storage&sec=transcription", acked: true, sel: "main .systrans:visible" },
  ] },
  { id: "notes", title: "79-12 Notes tile", refs: (vp, t) => [`p79-12-notes-settings-${vp === "phone" ? "phone" : "zoom-desktop"}-${t}.png`, `p79-12S-states-${vp}-${t}.png`], cells: [
    { lab: "On (default)", hash: "#/system?tab=storage&sec=notes", sel: "main .sysd:visible" },
    { lab: "Switched off", hash: "#/system?tab=storage&sec=notes", off: true, sel: "main .sysd:visible" },
  ] },
  { id: "clear", title: "79-11 Clear all history · Also delete notes", refs: (vp, t) => [`p79-11-clear-history-notes-${vp === "phone" ? "zoom-phone" : "zoom-desktop"}-${t}.png`], cells: [
    { lab: "Confirm open, unticked", hash: "#/system?tab=storage&sec=retention", sel: "main .hist:visible", act: (p) => p.getByRole("button", { name: "Clear history…" }).click() },
  ] },
];

(async () => {
  const b = await chromium.launch({ args: ["--disable-dev-shm-usage"] });
  for (const theme of THEMES) for (const vp of VPS) {
    const ph = vp === "phone";
    const W = ph ? 1000 : 2600;
    const refW = ph ? 960 : W - 40;
    for (const sh of SHEETS.filter((s) => !process.env.ONLY || s.id === process.env.ONLY)) {
      const cells = [];
      for (const c of sh.cells) {
        const s = await shoot(b, c, vp, theme);
        cells.push(`<div><h2>BUILT · ${c.lab} · overflow ${s.overflow} px</h2>${img(s.buf, ph ? 390 : 2520)}</div>`);
      }
      await sheet(b, `p9-f6-${sh.id}-${vp}-${theme}.png`, `P9 F6 built · ${sh.title} vs approved · ${vp} · ${theme} · [sample] data`, [
        ...sh.refs(vp, theme).map((r) => ref(r, refW)),
        `<div style="display:grid;grid-template-columns:repeat(${ph ? 2 : 1}, max-content);gap:16px">${cells.join("")}</div>`,
      ], W);
    }
  }
  await b.close();
})();
