/**
 * #77 Remote server for Whisper Dictate — CURRENT vs NEW captures for the console (77-1..77-5). The Mac changes are
 * p77-mac.cjs. VITE_MOCK preview of the current web source in Docker; [sample] keys / takes / addresses (p77-sample.cjs,
 * p72-sample.cjs, p75-sample.cjs); read-only (non-GET aborted; provider /models and /test stubbed).
 *   APP_URL=http://<preview container IP>:5174 tools/run.sh p77-review.cjs      ONLY=1,2 · THEME=light · VP=desktop
 * Per change: p77-<n>-<slug>-<vp>-<theme>.png (CURRENT | recommended NEW, whole page), …-zoom-… (every option next to
 * CURRENT, zoomed on the card), and a states sheet p77-<n>S-states-… where the change has states.
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");
const { DICTATE } = require("./p72-sample.cjs");
const { takes } = require("./p75-sample.cjs");
const S77 = require("./p77-sample.cjs");
const APP = process.env.APP_URL || "http://host.docker.internal:5174";
const ROOT = path.resolve(__dirname, "..");
const OUT = path.join(ROOT, "review-out/p77");
fs.mkdirSync(OUT, { recursive: true });
const JS = fs.readFileSync(path.join(ROOT, "changes/77-remote-server.js"), "utf8");
const VP = { desktop: { width: 2560, height: 1440 }, phone: { width: 390, height: 844 } };
const ONLY = (process.env.ONLY || "").split(",").filter(Boolean);
const THEMES = process.env.THEME ? [process.env.THEME] : ["light", "dark"];
const VPS = process.env.VP ? [process.env.VP] : ["desktop", "phone"];
const wait = (p, ms) => p.waitForTimeout(ms);
const NOW = Date.now();
const D0 = { ...DICTATE, shortcuts: { ...DICTATE.shortcuts, edit: "Ctrl+Alt+E" }, chords: { ...DICTATE.chords, edit: "Ctrl+Alt+E" } };
const REMOTE = "https://gpu-laptop.local:8443";

const SC = [
  { id: "1", slug: "pair-a-mac", hash: "#/system?sec=api-keys", data: { paired: false }, rec: 1, zoom: "#api-keys", zoomH: 1100,
    t: "77-1 · Pair Whisper Dictate on another Mac — a code card with the server address and certificate fingerprint (pick a place)",
    cols: [
      { lab: "CURRENT · API keys: Create key only (copy a key by hand)" },
      { lab: "A (recommended) · “Pair a Mac” in the API keys header → code card", chg: "pairA" },
      { lab: "B · inside New key, a “For Whisper Dictate” tab", chg: "pairB" },
      { lab: "C · an “Other Macs” row in the Dictation card", chg: "pairC", hash: "#/system?sec=dictation", zoom: "#dict-card" },
    ],
    states: [["waiting", "Waiting — code, 10:00 countdown, address, fingerprint"], ["paired", "Paired — the new key is listed below"], ["http", "Plain http server — no fingerprint, amber line"],
      ["expired", "Expired (10 min) — New code"], ["loopback", "Page opened as localhost — can't pair (409)"], ["full", "20 keys already — no room (409 too_many_keys)"]], stChg: "pairA" },
  { id: "2", slug: "paired-key-rows", hash: "#/system?sec=api-keys", data: { paired: true }, rec: 1, zoom: "#api-keys", zoomH: 1100,
    t: "77-2 · Key rows made by pairing: Mac glyph + “Paired Mac” chip + app version; no Rotate (the Mac can't receive a rotated key)",
    cols: [{ lab: "CURRENT · a paired key looks like any other key" }, { lab: "NEW · Mac glyph · Paired Mac · Whisper Dictate 0.2.0 · Edit, Revoke", chg: "keyrow" }] },
  { id: "3", slug: "dictation-card-remote", hash: "#/system?sec=dictation", data: { remote: true }, rec: 2, zoom: "#dict-card", zoomH: 1200,
    t: "77-3 · Dictation card when this Mac's Whisper Dictate sends to another server (pick one)",
    cols: [
      { lab: "CURRENT · every row as if local; only the footer says gpu-laptop.local" },
      { lab: "A · a one-line note on top; rows that don't apply are dimmed", chg: "remoteA" },
      { lab: "B (recommended) · collapsed to one row: where it sends + Open", chg: "remoteB" },
    ],
    states: [["ready", "B · connected"], ["unreachable", "B · server can't be reached (laptop asleep)"]], stChg: "remoteB" },
  { id: "4", slug: "device-on-entries", hash: "#/dictation", data: {}, rec: 1, zoom: "#p-dictation li.dk-it", zoomN: 5, zoomH: 1400,
    t: "77-4 · Dictation page: which device sent the take (pick one)",
    cols: [
      { lab: "CURRENT · “Mac” for every Mac" },
      { lab: "A (recommended) · the device name replaces “Mac” in the meta line", chg: "deviceA" },
      { lab: "B · a device chip at the end of the meta line", chg: "deviceB" },
    ] },
  { id: "5", slug: "https-fingerprint", hash: "#/system?sec=access", data: {}, rec: 1, zoom: "section.sysaccess", zoomH: 700,
    t: "77-5 · Access password card: an HTTPS row with the certificate fingerprint (the same one the Mac shows)",
    cols: [{ lab: "CURRENT · no HTTPS information in the console" }, { lab: "NEW · HTTPS ● On · address · fingerprint · Copy", chg: "https" }],
    states: [["on", "On — after make tls"], ["off", "Off — make tls never run"]], stChg: "https" },
];
const CAP = "[sample] data: API keys, device names, takes, the fingerprint and gpu-laptop.local / 192.168.1.50 are placeholders (tools/p77-sample.cjs); the rest is the VITE_MOCK preview's own sample data. Read-only, non-GET aborted.";

async function guard(ctx, sc, state) {
  const data = takes(NOW, {});
  await ctx.route("**/*", async (r) => {
    const req = r.request();
    if (!["GET", "HEAD", "OPTIONS"].includes(req.method())) return r.abort();
    const u = new URL(req.url());
    const json = (b) => r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(b) });
    if (/\/api\/providers\/[^/]+\/(models|test)/.test(u.pathname)) return json({ models: [], fetched_at: new Date().toISOString(), source: "cache" });
    if (u.pathname === "/api/keys") return json(S77.keys(NOW, { paired: sc.data.paired !== false || state === "paired" }));
    if (u.pathname === "/api/dictate") return json(sc.data.remote ? { ...D0, app_url: REMOTE } : D0);
    if (u.pathname === "/api/dictations") return json({ items: data, next_cursor: null, keep_history: true, total: data.length });
    return r.fallback();
  });
}

async function open(b, theme, vp, sc, col, state) {
  const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, colorScheme: theme });
  await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch {} }, theme);
  await guard(ctx, sc, state);
  const p = await ctx.newPage();
  p.on("pageerror", (e) => console.log("  pageerror:", String(e.message).slice(0, 200)));
  p.on("console", (m) => { if (/p77/.test(m.text())) console.log("  console:", m.text()); });
  await p.goto(APP + "/" + (col.hash || sc.hash), { waitUntil: "load", timeout: 30000 });
  await wait(p, 3000);
  if (col.chg) {
    await p.evaluate((s) => { window.__S77 = s; window.__S77_APPLIED = false; }, { chg: col.chg, state });
    await p.addScriptTag({ content: JS });
    await p.waitForFunction(() => window.__S77_APPLIED === true, null, { timeout: 8000 }).catch(() => console.log("!! inject", sc.id));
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
    const note = `${theme} · ${tag} · base = the current web source (#71 layout d + #72–#76 built) in the VITE_MOCK preview · NEW adds only this change · ${CAP}`;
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
      await compose(b, `p77-${sc.id}-${sc.slug}-${vp}-${theme}.png`, [[sc.cols[0].lab, [mains[0]]], [R.lab, [mains[sc.rec]]]], { title: `#77 · ${sc.t}`, note, theme, w: vp === "desktop" ? "1600" : "2x" });
      await compose(b, `p77-${sc.id}-${sc.slug}-zoom-${vp}-${theme}.png`, sc.cols.map((c, i) => [c.lab, zooms[i] ? [zooms[i]] : []]), { title: `#77 · ${sc.t} — zoom${sc.cols.length > 2 ? ", every option next to CURRENT" : ""}`, note, theme, w: vp === "desktop" ? "1.6x" : "1.4x", stack: vp === "desktop" });
      if (sc.states) {
        const shots = [];
        for (const [k, lab] of sc.states) {
          const col = sc.cols.find((c) => c.chg === sc.stChg);
          const { ctx, p } = await open(b, theme, vp, sc, col, k);
          meta.push({ id: `${sc.id}S-${k}`, vp, theme, overflow: await p.evaluate(() => document.documentElement.scrollWidth - innerWidth) });
          await grow(p, vp);
          const z = await zoomShot(p, { ...sc, zoomH: 900 }, col);
          if (z) shots.push([lab, z]);
          await ctx.close();
        }
        const p = await b.newPage({ viewport: { width: 1200, height: 800 } });
        const bg = theme === "dark" ? "#05080d" : "#0f172a";
        const cols = vp === "desktop" ? 1 : 3;
        await p.setContent(`<body style="margin:0;background:${bg};font:600 22px system-ui;color:#fff;padding:24px;width:max-content">
          <div style="font-size:34px;margin-bottom:6px">#77 · ${sc.t.split(" · ")[0]} — states (NEW only, on the recommended option)</div>
          <div style="font:400 18px system-ui;color:#cbd5e1;margin-bottom:18px;max-width:2400px">${theme} · ${tag} · ${CAP}</div>
          <div style="display:grid;grid-template-columns:repeat(${cols},max-content);gap:26px">${shots.map(([l, i]) => `<div><div style="margin-bottom:8px;color:#93c5fd">${l}</div><img data-s="${vp === "desktop" ? 1.6 : 2}" style="display:block;border-radius:8px;border:1px solid #334155" src="data:image/png;base64,${i}"></div>`).join("")}</div></body>`);
        await p.evaluate(() => Promise.all([...document.images].map((i) => i.decode().then(() => { i.style.width = Math.round(i.naturalWidth / Number(i.dataset.s)) + "px"; }))));
        const sw = await p.evaluate(() => document.body.scrollWidth);
        await p.setViewportSize({ width: sw, height: 800 });
        const file = `p77-${sc.id}S-states-${vp}-${theme}.png`;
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
