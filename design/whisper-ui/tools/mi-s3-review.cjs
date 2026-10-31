/**
 * MI · S3 (#64n–p, approved 2026-10-30) — CURRENT vs NEW captures for the built "Unload when idle" screen.
 * CURRENT = the live app (APP_PORT, read-only). NEW = the uncommitted web/ bundle (review-out/mi-s3/_dist), served
 * by Playwright on the same origin; `/api/workers/{id}/idle` is answered locally with [sample] data matching
 * docs/API-CONTRACT.md (the live app predates S2). p52-lib's guard aborts every other non-GET and stubs the
 * provider /models and /test routes, so nothing is written to the live app and no provider key is used.
 *   APP_PORT=8010 tools/run.sh mi-s3-review.cjs        ONLY=64n,64p → some scenes
 * Chromium is launched without its Local Network Access check: the NEW page is a Playwright-served document, which
 * Chromium otherwise treats as public and blocks from the app's own GETs (CORS "more-private address space").
 */
const { chromium, fs, path, APP, ROOT, VP, wait, guard } = require("./p52-lib.cjs");
const OUT = path.join(ROOT, "review-out/mi-s3");
const DIST = path.join(OUT, "_dist");
const ONLY = (process.env.ONLY || "").split(",").filter(Boolean);
const OPTIONS = [1, 2, 5, 10, 15, 30, 60, 120, 480, 1440, "never"];

const K = (o) => ({ supported: true, reason: null, minutes: 5, default: 5, floor: 0, loaded: false, busy: false, models: [], vram_mb: null, last_used_at: null, idle_for_s: null, unloads_in_s: null, ...o });
const UPD = { supported: false, reason: "worker_update_needed" };
const IDLE = {
  worker: (id, name, tts = {}) => ({
    worker_id: id, worker_name: name, mode: "worker", saved: true, options: OPTIONS, read_at: new Date().toISOString(),
    kinds: {
      whisper: K({ loaded: true, models: ["large-v3-turbo"], vram_mb: 2200, unloads_in_s: 239, idle_for_s: 61 }),
      text: K({ models: [] }),
      tts: K({ minutes: 30, default: 30, loaded: true, models: ["lfm3-audio-2b-q8"], vram_mb: 3300, unloads_in_s: 1320, ...tts }),
    },
  }),
  legacy: (id, name) => ({
    worker_id: id, worker_name: name, mode: "legacy", saved: true, options: OPTIONS, read_at: new Date().toISOString(),
    kinds: { whisper: K({ default: null, loaded: true, models: ["large-v3-turbo"] }), text: UPD, tts: UPD },
  }),
};

/** d.idle(id, name) → the GET answer; d.put → { status, body } for a PUT (answered locally, never sent). */
async function stub(ctx, d) {
  let names = {};
  await ctx.route(/\/api\/workers(\?.*)?$/, async (r) => {
    if (r.request().method() !== "GET") return r.abort();
    const res = await r.fetch();
    const j = await res.json();
    names = Object.fromEntries(j.workers.map((w) => [w.id, w.name]));
    r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(j) });
  });
  await ctx.route(/\/api\/workers\/([^/]+)\/idle$/, async (r) => {
    const id = decodeURIComponent(new URL(r.request().url()).pathname.split("/")[3]);
    if (r.request().method() === "PUT" && d.put) return r.fulfill({ status: d.put.status, contentType: "application/json", body: JSON.stringify(d.put.body) });
    if (r.request().method() !== "GET") return r.abort();
    r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(d.idle(id, names[id] || "worker")) });
  });
}

const MIME = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml", ".png": "image/png", ".woff2": "font/woff2", ".woff": "font/woff", ".json": "application/json", ".ico": "image/x-icon", ".webmanifest": "application/manifest+json" };
async function serveBuilt(ctx) {
  await ctx.route((u) => u.origin === new URL(APP).origin && !u.pathname.startsWith("/api") && !u.pathname.startsWith("/v1"), (r) => {
    const u = new URL(r.request().url());
    let f = path.join(DIST, decodeURIComponent(u.pathname));
    if (!f.startsWith(DIST) || !fs.existsSync(f) || fs.statSync(f).isDirectory()) f = path.join(DIST, "index.html");
    r.fulfill({ status: 200, contentType: MIME[path.extname(f)] || "application/octet-stream", body: fs.readFileSync(f) });
  });
}

async function openPage(b, theme, vp, hash, d, built) {
  const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, colorScheme: theme });
  await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch {} }, theme);
  await guard(ctx);
  if (built) { await stub(ctx, d); await serveBuilt(ctx); }
  const p = await ctx.newPage();
  for (let i = 0; i < 4; i++) {
    try { await p.goto(APP + "/" + hash, { waitUntil: "load", timeout: 30000 }); break; }
    catch (e) { if (i === 3) throw e; await wait(p, 3000); }
  }
  await wait(p, 2800);
  // /api/health can take a few seconds on the live app: wait until the Worker card has it (and the idle block read).
  await p.waitForFunction(() => !/checking…/.test(document.querySelector("section.card:has(#h-worker) .ch")?.textContent || ""), null, { timeout: 30000 }).catch(() => console.log("!! health still checking"));
  await wait(p, 800);
  return { ctx, p };
}
/** Sanitise what the capture shows: home paths and the LAN address. */
const scrub = (p) => p.evaluate(() => {
  const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let n; (n = w.nextNode());) {
    let v = n.nodeValue;
    v = v.replace(/\/(home|Users)\/[^/\s"']+/g, "/Users/you").replace(/\b(10|172|192)\.\d{1,3}\.\d{1,3}\.\d{1,3}\b/g, "192.168.1.50");
    if (v !== n.nodeValue) n.nodeValue = v;
  }
  document.querySelectorAll("input").forEach((i) => { if (/\b(10|172|192)\.\d+\.\d+\.\d+/.test(i.value)) i.value = i.value.replace(/\b(10|172|192)\.\d+\.\d+\.\d+/g, "192.168.1.50"); });
});
const overflow = (p) => p.evaluate(() => ({ sw: document.documentElement.scrollWidth, iw: window.innerWidth }));
async function shot(p, sel, pad = 12) {
  // A full-page clip lower down the page would otherwise carry the sticky tab bar / top bar over the card.
  await p.addStyleTag({ content: ".sttabs, .top, header { position: static !important; }" });
  const clip = await p.evaluate(([s, pd]) => {
    const el = typeof s === "string" ? document.querySelector(s) : null;
    if (!el) return null;
    el.scrollIntoView({ block: "start" });
    window.scrollTo(0, 0);
    const r = el.getBoundingClientRect();
    const x = Math.max(0, r.x - pd);
    return { x, y: Math.max(0, r.y + window.scrollY - pd), width: Math.min(r.width + pd * 2, window.innerWidth - x), height: r.height + pd * 2 };
  }, [sel, pad]);
  await wait(p, 150);
  if (!clip) { console.log("!! no element", sel); return (await p.screenshot({ fullPage: true })).toString("base64"); }
  return (await p.screenshot({ fullPage: true, clip })).toString("base64");
}
async function pair(b, out, left, right, { title, note, theme, w, stack }) {
  const p = await b.newPage({ viewport: { width: w, height: 800 }, deviceScaleFactor: 1 });
  const bg = theme === "dark" ? "#05080d" : "#0f172a";
  await p.setContent(`<body style="margin:0;background:${bg};font:600 24px system-ui;color:#fff;padding:24px">
    <div style="font-size:30px;margin-bottom:6px">${title}</div>
    <div style="font:400 19px system-ui;color:#cbd5e1;margin-bottom:18px">${note}</div>
    <div style="display:flex;gap:36px;align-items:flex-start;${stack ? "flex-direction:column" : ""}">
    <div style="flex:1;min-width:0;width:100%"><div style="margin-bottom:10px">CURRENT · live app (read-only)</div><img style="max-width:100%;border-radius:8px;border:1px solid #334155" src="data:image/png;base64,${left}"></div>
    <div style="flex:1;min-width:0;width:100%"><div style="margin-bottom:10px;color:#93c5fd">NEW · built web/ bundle (uncommitted) · [sample] idle data</div><img style="max-width:100%;border-radius:8px;border:1px solid #334155" src="data:image/png;base64,${right}"></div></div></body>`);
  await wait(p, 300);
  await p.screenshot({ path: path.join(OUT, out), fullPage: true });
  await p.close();
  console.log("wrote", out);
}

const WORKER_CARD = "section.card:has(#h-worker)";
const SETTINGS = "section.card:has(#h-set)";
/** Click Edit on the GPU worker's row (UI only: opens the panel, sends nothing). */
async function openEdit(p) {
  const row = p.locator("li", { has: p.locator("button", { hasText: "Edit" }) }).filter({ hasText: /GPU worker|gpu/i }).first();
  if (!(await row.count())) { console.log("!! no GPU worker row"); return; }
  await row.locator("button", { hasText: "Edit" }).first().click();
  await wait(p, 1500);
  await p.evaluate(() => document.querySelector("form.wform")?.setAttribute("data-shot", "1"));
}
async function changeSel(p, name, value) {
  const s = p.getByRole("combobox", { name });
  if (!(await s.count())) { console.log("!! no select", name); return; }
  await s.selectOption(value);
  await wait(p, 900);
}

// [id, caption, hash, idle data, selector, after-open action (NEW only unless both), put stub]
const SC = [
  ["64n", "64n · Worker card: Unload when idle per kind (worker mode) + 64o", "#/system?tab=workers", { idle: (id, n) => IDLE.worker(id, n) }, WORKER_CARD],
  ["64n-never", "64n · Voice model set to Never: amber held memory, then Saved", "#/system?tab=workers",
    { idle: (id, n) => IDLE.worker(id, n), put: { status: 200, body: IDLE.worker("x", "GPU worker (this machine)", { minutes: "never", unloads_in_s: null }) } }, WORKER_CARD,
    async (p) => changeSel(p, "Unload Voice model after", "never")],
  ["64n-rollback", "64n · A refused save rolls back and says why (worker_refused, answered locally)", "#/system?tab=workers",
    { idle: (id, n) => IDLE.worker(id, n), put: { status: 502, body: { error: "worker_refused", detail: "the worker refused", worker: { error: "idle_not_saved", detail: "disk full" } } } }, WORKER_CARD,
    async (p) => changeSel(p, "Unload Whisper after", "15")],
  ["64n-legacy", "64n · Legacy worker: only Whisper is editable, no Never; text and voice say why", "#/system?tab=workers", { idle: (id, n) => IDLE.legacy(id, n) }, WORKER_CARD],
  ["64n-form", "64n · Workers → Edit: the same block for a remote worker", "#/system?tab=workers", { idle: (id, n) => IDLE.worker(id, n) }, "form.wform", openEdit, true],
  ["64p", "64p · Settings: the global idle row becomes a pointer", "#/system?tab=storage", { idle: (id, n) => IDLE.worker(id, n) }, SETTINGS],
];
const NOTE = "System → Machines & models / Storage & access. LEFT = the live app as deployed (read-only). RIGHT = the uncommitted web/ bundle on the same live GETs; /api/workers/{id}/idle is [sample] data per the contract (the live app predates S2). No request was sent that changes state.";

(async () => {
  const b = await chromium.launch({ args: ["--disable-features=BlockInsecurePrivateNetworkRequests,PrivateNetworkAccessSendPreflights,PrivateNetworkAccessRespectPreflightResults,LocalNetworkAccessChecks"] });
  const log = [];
  for (const theme of ["light", "dark"]) for (const vp of ["desktop", "phone"]) {
    const tag = vp === "desktop" ? "2560×1440" : "390×844";
    for (const [id, cap, hash, data, sel, act, both] of SC) {
      if (ONLY.length && !ONLY.includes(id)) continue;
      const side = async (built) => {
        const { ctx, p } = await openPage(b, theme, vp, hash, data, built);
        if (act && (built || both)) await act(p);
        await scrub(p);
        const s = await shot(p, sel);
        const o = await overflow(p);
        await ctx.close();
        return { s, o };
      };
      const L = await side(false);
      const R = await side(true);
      log.push({ id, theme, vp, current: L.o, new: R.o });
      await pair(b, `${id}-${vp}-${theme}.png`, L.s, R.s, { title: `${cap} · ${tag} · 2× · ${theme}`, note: NOTE, theme, w: vp === "desktop" ? 5168 : 1660, stack: vp === "desktop" });
    }
  }
  const ofile = path.join(OUT, "overflow.json");
  const prev = fs.existsSync(ofile) ? JSON.parse(fs.readFileSync(ofile, "utf8")) : [];
  const key = (x) => `${x.id}/${x.theme}/${x.vp}`;
  fs.writeFileSync(ofile, JSON.stringify([...prev.filter((x) => !log.some((y) => key(y) === key(x))), ...log], null, 1));
  console.log("NEW overflow at 390:", JSON.stringify(log.filter((x) => x.vp === "phone").map((x) => [x.id, x.theme, x.new.sw])));
  await b.close();
})();
