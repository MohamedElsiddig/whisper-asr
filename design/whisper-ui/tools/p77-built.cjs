/**
 * #77 post-build check — the BUILT console parts 77-1..77-5 (no injection) in the VITE_MOCK preview, for comparison
 * with the approved review-out/p77/ images. [sample] data only (web/mock/server.ts #77 block: gpu-laptop.local,
 * 192.168.1.50, "Studio Mac", the fingerprint). Only the pairing POST/DELETE reach the mock (it holds no real key);
 * every other non-GET is aborted, provider /models and /test are stubbed.
 *   APP_URL=http://<preview container IP>:5174 tools/run.sh p77-built.cjs        ONLY=1,3 · THEME=light · VP=desktop
 * Writes review-out/p77/built/p77-<n>-<state>-<vp>-<theme>.png (the card, 2×) and built/measure.json (overflow px).
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");
const APP = process.env.APP_URL || "http://host.docker.internal:5174";
const OUT = path.resolve(__dirname, "../review-out/p77/built");
fs.mkdirSync(OUT, { recursive: true });
const VP = { desktop: { width: 2560, height: 1440 }, phone: { width: 390, height: 844 } };
const ONLY = (process.env.ONLY || "").split(",").filter(Boolean);
const THEMES = process.env.THEME ? [process.env.THEME] : ["light", "dark"];
const VPS = process.env.VP ? [process.env.VP] : ["desktop", "phone"];
const wait = (p, ms) => p.waitForTimeout(ms);
const st = (s, device = null) => ({ id: "x", status: s, expires_at: new Date(Date.now() + 6e5).toISOString(), device });

const SHOTS = [
  ...["waiting", "paired", "http", "expired", "cancelled", "loopback", "full"].map((s) => ({
    id: "1", state: s, hash: "#/system?sec=api-keys", zoom: "#api-keys", maxH: 1400,
    reset: s === "http" ? "pair=http" : s === "loopback" ? "pair=loopback" : s === "full" ? "pair=full" : "pair=slow",
    pairStatus: s === "paired" ? st("paired", { name: "Studio Mac", key_id: "k3" }) : s === "expired" || s === "cancelled" ? st(s) : null,
    click: "#api-keys .ch .end button:first-child",
  })),
  { id: "2", state: "rows", hash: "#/system?sec=api-keys", zoom: "#api-keys", maxH: 1400, reset: "" },
  { id: "3", state: "connected", hash: "#/system?sec=dictation", zoom: "#dict-card", maxH: 900, reset: "dictate=remote" },
  { id: "3", state: "unreachable", hash: "#/system?sec=dictation", zoom: "#dict-card", maxH: 900, reset: "dictate=unreachable" },
  { id: "4", state: "list", hash: "#/dictation", zoom: "#p-dictation li.dk-it", zoomN: 5, maxH: 1400, reset: "" },
  { id: "4", state: "opened", hash: "#/dictation", zoom: "#p-dictation li.dk-it.open", maxH: 1400, reset: "", open: true },
  { id: "5", state: "on", hash: "#/system?sec=access", zoom: "section.sysaccess", maxH: 700, reset: "tls=on" },
  { id: "5", state: "off", hash: "#/system?sec=access", zoom: "section.sysaccess", maxH: 700, reset: "tls=off" },
];

async function guard(ctx, sh) {
  await ctx.route("**/*", async (r) => {
    const req = r.request();
    const u = new URL(req.url());
    const json = (b, s = 200) => r.fulfill({ status: s, contentType: "application/json", body: JSON.stringify(b) });
    if (/\/api\/providers\/[^/]+\/(models|test)/.test(u.pathname)) return json({ models: [], fetched_at: new Date().toISOString(), source: "cache" });
    if (sh.pairStatus && req.method() === "GET" && /^\/api\/dictate\/pairings\/[^/]+$/.test(u.pathname)) return json(sh.pairStatus);
    const pairing = u.pathname.startsWith("/api/dictate/pairings");
    if (!["GET", "HEAD", "OPTIONS"].includes(req.method()) && !pairing) return r.abort();
    return r.fallback();
  });
}

async function grow(p, vp) {
  const full = await p.evaluate(() => Math.ceil(document.documentElement.scrollHeight));
  if (full > VP[vp].height) { await p.setViewportSize({ width: VP[vp].width, height: Math.min(full + 10, 9000) }); await wait(p, 400); }
}

(async () => {
  const b = await chromium.launch({ args: ["--disable-dev-shm-usage"] });
  const meta = [];
  for (const theme of THEMES) for (const vp of VPS) for (const sh of SHOTS) {
    if (ONLY.length && !ONLY.includes(sh.id)) continue;
    const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, colorScheme: theme });
    await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch {} }, theme);
    const r = await ctx.request.get(`${APP}/__mock/reset?${sh.reset}`);
    if (!r.ok()) console.log("!! reset", r.status());
    await guard(ctx, sh);
    const p = await ctx.newPage();
    p.on("pageerror", (e) => console.log("  pageerror:", String(e.message).slice(0, 200)));
    await p.goto(`${APP}/${sh.hash}`, { waitUntil: "load", timeout: 30000 });
    await wait(p, 2500);
    if (sh.click) { await p.click(sh.click); await wait(p, sh.pairStatus ? 2200 : 1200); }
    if (sh.open) { await p.locator("#p-dictation li.dk-it", { has: p.locator(".dk-dev") }).first().locator("button.dk-txt").click(); await wait(p, 800); }
    // the countdown and spinner move: freeze the spinner for a stable image
    await p.addStyleTag({ content: ".akp-spin{animation:none!important}" });
    const overflow = await p.evaluate(() => document.documentElement.scrollWidth - innerWidth);
    await grow(p, vp);
    const rect = await p.evaluate(([q, n]) => {
      const els = [...document.querySelectorAll(q)].filter((x) => x.offsetParent).slice(0, n || 1);
      if (!els.length) return null;
      const rs = els.map((e) => e.getBoundingClientRect());
      const x = Math.min(...rs.map((r) => r.x)), y = Math.min(...rs.map((r) => r.y));
      return { x, y: y + scrollY, w: Math.max(...rs.map((r) => r.right)) - x, h: Math.max(...rs.map((r) => r.bottom)) - y };
    }, [sh.zoom, sh.zoomN]);
    const file = `p77-${sh.id}-${sh.state}-${vp}-${theme}.png`;
    if (!rect) console.log("!! no target", file);
    else {
      await p.screenshot({ path: path.join(OUT, file), clip: { x: Math.max(0, rect.x - 6), y: Math.max(0, rect.y - 6), width: rect.w + 12, height: Math.min(rect.h + 12, sh.maxH) } });
      console.log("wrote", file, "overflow", overflow);
    }
    meta.push({ file, overflow });
    await ctx.close();
  }
  fs.writeFileSync(path.join(OUT, "measure.json"), JSON.stringify(meta, null, 1));
  console.log("overflow > 0:", JSON.stringify(meta.filter((m) => m.overflow > 0)));
  await b.close();
})();
