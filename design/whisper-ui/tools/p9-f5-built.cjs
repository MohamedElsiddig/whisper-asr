/**
 * P9 F5 post-build check — the BUILT 79-6 A follow-up email dialog and 79-7 Share → export dialog in a VITE_MOCK preview
 * of the branch, under the approved captures (copy review-out/p79/p79-{6,6S,7,7S}-* to review-out/p9-f5/ref/ first;
 * gitignored). Read-only: every non-GET is aborted except POST /email and /export, answered here; /api/events is cut;
 * provider /models and /test are stubbed.
 *   APP_URL=http://host.docker.internal:5197 tools/run.sh p9-f5-built.cjs            THEME=light · VP=desktop · ONLY=email
 * Writes review-out/p9-f5/p9-f5-<sheet>-<vp>-<theme>.png (APPROVED above BUILT, 2×). All data is [sample].
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");
const APP = process.env.APP_URL;
const OUT = path.resolve(__dirname, "../review-out/p9-f5");
const REF = path.join(OUT, "ref");
fs.mkdirSync(OUT, { recursive: true });
const VP = { desktop: { width: 2560, height: 1440 }, phone: { width: 390, height: 844 } };
const THEMES = process.env.THEME ? [process.env.THEME] : ["light", "dark"];
const VPS = process.env.VP ? [process.env.VP] : ["desktop", "phone"];
const HASH = "#/job/01JMOCKCONV?tab=summary";

const BODY = "[sample] Hi all,\n\nThanks for today's standup. A short recap:\n\n• The API stays OpenAI-compatible, so existing scripts keep working.\n• Audio is kept for 7 days; transcripts are kept.\n\nNext steps\n• Sara — share the rollout timeline for the new console by Friday.\n• Check which scripts still call the old endpoint.\n\nBest regards";
const CASUAL = BODY.replace("Hi all,", "Hey all,").replace("Best regards", "Thanks!").replace("A short recap", "Quick recap");
const mail = (o) => ({ status: "done", subject: "[sample] Thursday standup — recap and next steps", body: BODY, tone: "formal", mailto: null, gmail_url: null,
  model: "sample-7b", engine: "local", cloud: false, provider: null, created_at: "2026-11-11T14:10:00", flags: [], ...o });

async function shoot(b, o, vp, theme) {
  const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, colorScheme: theme });
  await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch {} }, theme);
  await ctx.route("**/*", async (r) => {
    const req = r.request();
    const u = new URL(req.url());
    const json = (body, status = 200) => r.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
    if (/\/api\/providers\/[^/]+\/(models|test)/.test(u.pathname)) return json({ models: [], fetched_at: new Date().toISOString(), source: "cache" });
    if (u.pathname === "/api/events") return r.abort();
    if (req.method() === "POST" && u.pathname.endsWith("/email")) return json(o.mail ? o.mail(JSON.parse(req.postData() || "{}")) : mail(), 202);
    if (req.method() === "POST" && u.pathname.endsWith("/export")) {
      if (o.exp === "hang") return; // never answered: the "making" state
      if (o.exp === "pdf_failed") return json({ error: "pdf failed", code: "pdf_failed", detail: "pdf failed" }, 502);
      return r.fulfill({ status: 200, contentType: "application/pdf", body: "%PDF [sample]", headers: { "Content-Disposition": "attachment; filename=\"Thursday-standup-2026-11-11.pdf\"; filename*=UTF-8''Thursday-standup-2026-11-11.pdf" } });
    }
    if (!["GET", "HEAD", "OPTIONS"].includes(req.method())) return r.abort();
    return r.fallback();
  });
  const p = await ctx.newPage();
  p.on("pageerror", (e) => console.log("  pageerror:", String(e.message).slice(0, 200)));
  await p.goto(`${APP}/${HASH}`, { waitUntil: "domcontentloaded", timeout: 60000 });
  await p.waitForTimeout(2500);
  await o.act(p);
  await p.waitForTimeout(o.wait ?? 600);
  const overflow = await p.evaluate(() => document.documentElement.scrollWidth - innerWidth);
  const buf = vp === "desktop" ? await p.locator(".nd-dlg").first().screenshot({ timeout: 120000 }) : await p.screenshot({ timeout: 120000 });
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
const openEmail = (p) => p.getByRole("button", { name: "Follow-up email" }).first().click();
const openShare = (p) => p.getByRole("button", { name: "Share", exact: true }).first().click();

const SHEETS = [
  { id: "email", title: "79-6 A follow-up email", refs: (vp, t) => [`p79-6-follow-up-email-zoom-${vp}-${t}.png`, `p79-6S-states-${vp}-${t}.png`], cells: [
    { lab: "Formal draft", act: openEmail },
    { lab: "Casual", act: async (p) => (await openEmail(p), await p.waitForTimeout(400), await p.getByRole("button", { name: "Casual" }).click()),
      mail: (b) => mail(b.tone === "casual" ? { tone: "casual", body: CASUAL } : {}) },
    { lab: "Writing", act: openEmail, mail: () => mail({ status: "running", subject: "", body: "" }), wait: 300 },
    { lab: "Too long for a mail link", act: openEmail, mail: () => mail({ body: BODY + "\n\n" + "[sample] More detail. ".repeat(80) }) },
    { lab: "Bad recipient refused on screen", act: async (p) => (await openEmail(p), await p.locator("#nd-to").fill("sara@example.com, a@b.c?bcc=x")) },
  ] },
  { id: "export", title: "79-7 Share → export", refs: (vp, t) => [`p79-7-share-export-zoom-${vp}-${t}.png`, `p79-7S-states-${vp}-${t}.png`], cells: [
    { lab: "Share opens the export dialog", act: openShare },
    { lab: "Making", exp: "hang", act: async (p) => (await openShare(p), await p.getByRole("button", { name: "Export PDF" }).click()) },
    { lab: "Downloaded + copy saved", act: async (p) => (await openShare(p), await p.getByLabel(/Also keep a copy/).check(), await p.getByRole("button", { name: "Export PDF" }).click()) },
    { lab: "PDF failed", exp: "pdf_failed", act: async (p) => (await openShare(p), await p.getByRole("button", { name: "Export PDF" }).click()) },
    { lab: "Markdown", act: async (p) => (await openShare(p), await p.getByRole("button", { name: "Markdown" }).click()) },
  ] },
];

(async () => {
  const b = await chromium.launch({ args: ["--disable-dev-shm-usage"] });
  for (const theme of THEMES) for (const vp of VPS) {
    const ph = vp === "phone";
    const W = ph ? 2100 : 2600;
    const refW = ph ? 1400 : W - 40;
    for (const sh of SHEETS.filter((s) => !process.env.ONLY || s.id === process.env.ONLY)) {
      const cells = [];
      for (const c of sh.cells) {
        const s = await shoot(b, c, vp, theme);
        cells.push(`<div><h2>BUILT · ${c.lab} · overflow ${s.overflow} px</h2>${img(s.buf, ph ? 390 : 1280)}</div>`);
      }
      await sheet(b, `p9-f5-${sh.id}-${vp}-${theme}.png`, `P9 F5 built · ${sh.title} vs approved · ${vp} · ${theme} · [sample] data`, [
        ...sh.refs(vp, theme).map((r) => ref(r, refW)),
        `<div style="display:grid;grid-template-columns:repeat(${ph ? 5 : 2}, max-content);gap:16px">${cells.join("")}</div>`,
      ], W);
    }
  }
  await b.close();
})();
