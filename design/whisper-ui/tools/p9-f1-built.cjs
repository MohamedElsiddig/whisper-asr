/**
 * P9 F1 post-build check — the BUILT Notes page (79-1M) in a VITE_MOCK preview of the branch, under the approved #79
 * capture (review-out/p79/p79-1M-*, p79-1MS-states-*; copy them to review-out/p9-f1/ref/ first, they are gitignored).
 * Read-only: every non-GET is aborted, /api/events is cut, provider /models and /test are stubbed. The mock's notes are
 * [sample]; one [sample] custom folder ("Clients") is added to GET /api/notes/folders so the Delete folder state shows.
 *   APP_URL=http://<preview IP>:5174 tools/run.sh p9-f1-built.cjs            THEME=light · VP=desktop
 * Writes review-out/p9-f1/p9-f1-<shot>-<vp>-<theme>.png (APPROVED above BUILT, 2×).
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");
const APP = process.env.APP_URL;
const OUT = path.resolve(__dirname, "../review-out/p9-f1");
const REF = path.join(OUT, "ref");
fs.mkdirSync(OUT, { recursive: true });
const VP = { desktop: { width: 2560, height: 1440 }, laptop: { width: 1280, height: 800 }, phone: { width: 390, height: 844 } };
const THEMES = process.env.THEME ? [process.env.THEME] : ["light", "dark"];
const VPS = process.env.VP ? [process.env.VP] : ["desktop", "phone"];
const CLIENTS = { id: "clients", name: "Clients", system: null, position: 3, count: 0 };

const STATES = [
  { id: "empty", lab: "No notes yet", empty: true },
  { id: "folder", lab: "Folder ⋯ menu → Delete folder…", hash: "#/notes?folder=clients", menu: true },
  { id: "trash", lab: "Trash", hash: "#/notes?folder=trash" },
  { id: "loading", lab: "Loading", hang: true },
];

async function guard(ctx, o) {
  await ctx.route("**/*", async (r) => {
    const req = r.request();
    const u = new URL(req.url());
    const json = (b) => r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(b) });
    if (/\/api\/providers\/[^/]+\/(models|test)/.test(u.pathname)) return json({ models: [], fetched_at: new Date().toISOString(), source: "cache" });
    if (u.pathname === "/api/events") return r.abort();
    if (!["GET", "HEAD", "OPTIONS"].includes(req.method())) return r.abort();
    if (o.hang && u.pathname === "/api/notes") return; // never answered: the skeleton stays
    if (o.empty && u.pathname === "/api/notes") return json({ items: [], next_cursor: null });
    if (u.pathname === "/api/notes/folders") {
      const f = await (await r.fetch()).json();
      return json([...f.map((x) => (o.empty ? { ...x, count: 0 } : x)), ...(o.empty ? [] : [CLIENTS])]);
    }
    return r.fallback();
  });
}

async function shoot(b, o, vp, theme) {
  const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, colorScheme: theme });
  await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch {} }, theme);
  await guard(ctx, o);
  const p = await ctx.newPage();
  p.on("pageerror", (e) => console.log("  pageerror:", String(e.message).slice(0, 200)));
  await p.goto(`${APP}/${o.hash || "#/notes"}`, { waitUntil: "load", timeout: 30000 });
  await p.waitForTimeout(2500);
  if (o.menu) {
    const btn = vp === "phone" ? p.locator(".nt-fsel .iconbtn") : p.getByRole("button", { name: "Actions for folder Clients" });
    await btn.click();
    await p.getByRole("menuitem", { name: "Delete folder…" }).click();
    await p.waitForTimeout(400);
  }
  const overflow = await p.evaluate(() => document.documentElement.scrollWidth - innerWidth);
  const buf = o.card
    ? await p.locator("main .card").first().screenshot()
    : await p.screenshot({ fullPage: vp === "phone" && !o.menu });
  await ctx.close();
  return { buf, overflow };
}

const img = (buf, w) => `<img style="display:block;border:1px solid #334155;width:${w}px" src="data:image/png;base64,${buf.toString("base64")}">`;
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
    const W = vp === "phone" ? 1000 : 2600;
    const shotW = vp === "phone" ? 390 : 2560;
    // 1 · the page (+ the 1280 px laptop two-pane layout under the desktop one)
    const ref = path.join(REF, `p79-1M-notes-mix-${vp === "phone" ? "zoom-phone" : "desktop"}-${theme}.png`);
    const parts = [`<h2>APPROVED · 79-1M (${path.basename(ref)})</h2>${fs.existsSync(ref) ? img(fs.readFileSync(ref), vp === "phone" ? 960 : W - 40) : "<p>missing ref</p>"}`];
    const main = await shoot(b, {}, vp, theme);
    parts.push(`<h2>BUILT · #/notes · ${VP[vp].width}×${VP[vp].height} · page overflow ${main.overflow} px</h2>${img(main.buf, shotW)}`);
    if (vp === "desktop") {
      const lap = await shoot(b, {}, "laptop", theme);
      parts.push(`<h2>BUILT · 1280×800 (below 1600 px: two panes, a click opens the note) · overflow ${lap.overflow} px</h2>${img(lap.buf, 1280)}`);
    }
    await sheet(b, `p9-f1-notes-${vp}-${theme}.png`, `P9 F1 built · Notes page vs approved 79-1M · ${vp} · ${theme} · [sample] mock data`, parts, W);
    // 2 · states
    const sref = path.join(REF, `p79-1MS-states-${vp}-${theme}.png`);
    const sp = [`<h2>APPROVED · 79-1M states (${path.basename(sref)})</h2>${fs.existsSync(sref) ? img(fs.readFileSync(sref), vp === "phone" ? 960 : W - 40) : "<p>missing ref</p>"}`];
    const cells = [];
    for (const st of STATES) {
      const s = await shoot(b, { ...st, card: vp !== "phone" && !st.menu }, vp, theme);
      cells.push(`<div><h2>BUILT · ${st.lab} · overflow ${s.overflow} px</h2>${img(s.buf, vp === "phone" ? 390 : 1240)}</div>`);
    }
    sp.push(`<div style="display:grid;grid-template-columns:repeat(${vp === "phone" ? 2 : 2}, max-content);gap:16px">${cells.join("")}</div>`);
    await sheet(b, `p9-f1-states-${vp}-${theme}.png`, `P9 F1 built · Notes states vs approved 79-1MS · ${vp} · ${theme}`, sp, W);
  }
  await b.close();
})();
