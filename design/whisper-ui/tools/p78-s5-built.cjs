/**
 * P4 S5 post-build check — the BUILT 78-9 (call echo note) and 78-10 (Hide call echo row), CURRENT (HEAD before the
 * build) vs NEW (the branch), each in its own VITE_MOCK preview, for comparison with review-out/p78/p78-9-*, p78-10-*.
 * The call's lines are [sample] (tools/p78-sample.cjs, 3 echo lines); every non-GET is aborted, /api/events is cut,
 * provider /models and /test are stubbed.
 *   APP_URL=http://<CURRENT preview IP>:5173,http://<NEW preview IP>:5173 tools/run.sh p78-s5-built.cjs   (Vite refuses
 *   host.docker.internal, so use the preview containers' bridge IPs)        THEME=light · VP=desktop
 * Writes review-out/p78/built/p78-s5-<shot>-<vp>-<theme>.png (CURRENT above NEW, 2×).
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");
const S = require("./p78-sample.cjs");
const [CUR, NEW] = (process.env.APP_URL || "").split(",");   // run.sh forwards APP_URL only
const SIDES = { CURRENT: CUR, NEW };
const OUT = path.resolve(__dirname, "../review-out/p78/built");
fs.mkdirSync(OUT, { recursive: true });
const VP = { desktop: { width: 2560, height: 1440 }, phone: { width: 390, height: 844 } };
const THEMES = process.env.THEME ? [process.env.THEME] : ["light", "dark"];
const VPS = process.env.VP ? [process.env.VP] : ["desktop", "phone"];
const CALL = "01JMOCKCALL";
const SEGS = S.callSegments().map(({ k, echo, ...s }) => ({ ...s, ...(echo ? { filtered: true, filter_reason: "echo" } : {}) }));
const NECHO = SEGS.filter((s) => s.filtered).length;

const SHOTS = [
  { id: "9-hidden", hash: `#/job/${CALL}`, zoom: ".acts.tb, ol.segs", n: 2, maxH: 1300 },
  { id: "9-shown", hash: `#/job/${CALL}`, zoom: ".acts.tb, ol.segs", n: 2, maxH: 1300, show: true },
  { id: "9-off", hash: `#/job/${CALL}`, zoom: ".acts.tb, ol.segs", n: 2, maxH: 1300, off: true },
  { id: "10-defaults", hash: "#/system?sec=transcription", zoom: ".sysd-nav, section.systrans", n: 2, maxH: 1300 },
];

async function guard(ctx, sh) {
  await ctx.route("**/*", async (r) => {
    const req = r.request();
    const u = new URL(req.url());
    const json = (b) => r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(b) });
    if (/\/api\/providers\/[^/]+\/(models|test)/.test(u.pathname)) return json({ models: [], fetched_at: new Date().toISOString(), source: "cache" });
    if (u.pathname === "/api/events") return r.abort();
    if (!["GET", "HEAD", "OPTIONS"].includes(req.method())) return r.abort();
    if (u.pathname === "/api/settings" && sh.off) return json({ ...(await (await r.fetch()).json()), echo_filter: false });
    if (u.pathname === `/api/jobs/${CALL}`) {
      const d = await (await r.fetch()).json();
      const all = sh.off ? SEGS.map(({ filtered, filter_reason, ...s }) => s) : SEGS;
      const kept = all.filter((s) => !s.filtered);
      const n = sh.off ? 0 : NECHO;
      return json({ ...d, language: "en", language_req: "en", audio_sec: S.CALL_SEC, segment_count: kept.length, filtered_count: n,
        hidden_count: { you: n, others: 0 }, echo_count: n, segments: u.searchParams.get("include_filtered") ? all : kept });
    }
    return r.fallback();
  });
}

async function shoot(b, base, sh, vp, theme) {
  const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, colorScheme: theme });
  await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch {} }, theme);
  await guard(ctx, sh);
  const p = await ctx.newPage();
  p.on("pageerror", (e) => console.log("  pageerror:", String(e.message).slice(0, 200)));
  await p.goto(`${base}/${sh.hash}`, { waitUntil: "load", timeout: 30000 });
  await p.waitForTimeout(2500);
  if (sh.show) { await p.locator('[role="group"][aria-label="Hidden lines"] button').first().click(); await p.waitForTimeout(1200); }
  const overflow = await p.evaluate(() => document.documentElement.scrollWidth - innerWidth);
  const full = await p.evaluate(() => Math.ceil(document.documentElement.scrollHeight));
  if (full > VP[vp].height) { await p.setViewportSize({ width: VP[vp].width, height: Math.min(full + 10, 9000) }); await p.waitForTimeout(400); }
  const rect = await p.evaluate(([q, n]) => {
    const els = [...document.querySelectorAll(q)].filter((x) => x.offsetParent).slice(0, n);
    if (!els.length) return null;
    const rs = els.map((e) => e.getBoundingClientRect());
    const x = Math.min(...rs.map((r) => r.x)), y = Math.min(...rs.map((r) => r.y));
    return { x, y: y + scrollY, w: Math.max(...rs.map((r) => r.right)) - x, h: Math.max(...rs.map((r) => r.bottom)) - y };
  }, [sh.zoom, sh.n]);
  const buf = rect ? await p.screenshot({ clip: { x: Math.max(0, rect.x - 6), y: Math.max(0, rect.y - 6), width: rect.w + 12, height: Math.min(rect.h + 12, sh.maxH) } }) : null;
  await ctx.close();
  return { buf, overflow, w: rect ? rect.w + 12 : 0 };
}

(async () => {
  const b = await chromium.launch({ args: ["--disable-dev-shm-usage"] });
  for (const theme of THEMES) for (const vp of VPS) for (const sh of SHOTS) {
    const parts = [];
    for (const [side, base] of Object.entries(SIDES)) {
      const { buf, overflow, w } = await shoot(b, base, sh, vp, theme);
      if (!buf) console.log("!! no target", side, sh.id, vp, theme);
      parts.push(`<h2>${side} · page overflow ${overflow} px</h2>${buf ? `<img width="${w}" src="data:image/png;base64,${buf.toString("base64")}">` : "<p>no target</p>"}`);
    }
    const ctx = await b.newContext({ viewport: { width: vp === "phone" ? 440 : 2600, height: 800 }, deviceScaleFactor: 2 });
    const p = await ctx.newPage();
    await p.setContent(`<body style="margin:0;padding:16px;background:#0f172a;color:#fff;font:600 22px system-ui">
      <h1 style="font-size:26px">P4 S5 built · 78-${sh.id} · ${vp} · ${theme} · [sample] call lines</h1>
      ${parts.join("").replace(/<img /g, '<img style="display:block;border:1px solid #334155" ')}</body>`);
    const file = `p78-s5-${sh.id}-${vp}-${theme}.png`;
    await p.screenshot({ path: path.join(OUT, file), fullPage: true });
    console.log("wrote", file);
    await ctx.close();
  }
  await b.close();
})();
