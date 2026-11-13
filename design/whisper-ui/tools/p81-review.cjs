/**
 * #81 — System → Text & documents vs Storage & access: CURRENT | A (recommended) | B, on the VITE_MOCK preview of the
 * current web source (container p81-mockvite). Read-only: non-GET aborted, provider /models + /test stubbed.
 * [sample] text model state (Cloud, Off); scene "nokey" also strips every provider key.
 *   APP_URL=http://<p81-mockvite IP>:5174 tools/run.sh p81-review.cjs     (THEME=light · ONLY=nav,keys)
 * Output review-out/p81/p81-<scene>-<desktop|phone>-<theme>.png
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");
const APP = process.env.APP_URL;
const ROOT = path.resolve(__dirname, "..");
const OUT = path.join(ROOT, "review-out/p81");
fs.mkdirSync(OUT, { recursive: true });
const JS = fs.readFileSync(path.join(ROOT, "changes/81-text-docs.js"), "utf8");
const VP = { desktop: { width: 2560, height: 1440 }, phone: { width: 390, height: 844 } };
const THEMES = process.env.THEME ? [process.env.THEME] : ["light", "dark"];
const ONLY = (process.env.ONLY || "").split(",").filter(Boolean);

const SRC = (cloud) => [
  { id: "lmstudio", label: "LM Studio", available: true, reason: null },
  { id: "ollama", label: "Ollama", available: true, reason: null },
  { id: "builtin", label: "Built-in", available: true, reason: null },
  { id: "cloud", label: "Cloud", available: cloud, reason: cloud ? null : "No cloud provider with an API key is saved (System → Providers)." },
];
const TM = (cloud) => ({ source: "cloud", base_url: "http://host.docker.internal:1234/v1", model: "", provider_id: null, cloud_allowed: false, cleanup_auto: false,
  ready: false, reason: cloud ? "Cloud clean-up is off (turn it on in System → Wording)." : "No cloud provider with an API key is saved (System → Providers).", sources: SRC(cloud) });

// tab: the panel captured; hash per column (B opens the keys on Storage & access).
const SC = [
  { id: "nav", tab: "text", hash: "#/system?tab=text", t: "81 · Text & documents: the tile list + the Text model header", cloud: true },
  { id: "keys", tab: "text", wide: true, hash: "#/system?tab=text&sec=documents", hashB: "#/system?tab=storage", show: "keys", t: "81 · The provider keys card (today “Documents” / “Document generation”)", cloud: true },
  { id: "storage", tab: "storage", hash: "#/system?tab=storage", t: "81 · Storage & access: the tile list + API keys header", cloud: true, sec: "api-keys" },
  { id: "nokey", tab: "text", hash: "#/system?tab=text", t: "81 · Text model on Cloud with no key saved: the link to the keys", cloud: false, zoom: "#tmcard", zw: 1100, zh: 320 },
];
const COLS = [
  { lab: "CURRENT" },
  { lab: "A (recommended) · keys stay here as “Cloud AI”, own group", opt: "A" },
  { lab: "B · “Cloud AI” moves to Storage & access, after API keys", opt: "B" },
];

async function shot(b, theme, vp, sc, col) {
  const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, colorScheme: theme });
  await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch {} }, theme);
  await ctx.route("**/*", async (r) => {
    const req = r.request();
    if (!["GET", "HEAD", "OPTIONS"].includes(req.method())) return r.abort();
    const u = new URL(req.url());
    const json = (x) => r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(x) });
    if (/\/api\/providers\/[^/]+\/(models|test)/.test(u.pathname)) return json({ models: [], fetched_at: new Date().toISOString(), source: "cache" });
    if (u.pathname === "/api/textmodel") return json(TM(sc.cloud));
    if (u.pathname === "/api/providers" && !sc.cloud) {
      const d = await (await r.fetch()).json();
      const strip = (p) => ({ ...p, has_key: false, key_hint: null, is_default: false, last_test: null });
      return json(Array.isArray(d) ? d.map(strip) : { ...d, items: (d.items || []).map(strip) });
    }
    return r.fallback();
  });
  const p = await ctx.newPage();
  p.on("pageerror", (e) => console.log("  pageerror:", String(e.message).slice(0, 200)));
  const b2 = col.opt === "B" && sc.hashB;
  await p.goto(APP + "/" + (b2 ? sc.hashB : sc.hash), { waitUntil: "load", timeout: 30000 });
  await p.waitForTimeout(3500);
  if (sc.sec) await p.click(`#stpanel-${sc.tab} [aria-controls="sysd-${sc.sec}"]`), await p.waitForTimeout(600);
  if (col.opt) {
    await p.evaluate(([o, s]) => { window.__S81 = { opt: o, show: s }; }, [col.opt, sc.show]);
    await p.addScriptTag({ content: JS });
    await p.waitForFunction(() => window.__S81_APPLIED === true, null, { timeout: 5000 }).catch(() => console.log("!! inject", sc.id, col.opt));
    await p.waitForTimeout(300);
  }
  const tab = b2 ? "storage" : sc.tab;
  let clip;
  if (sc.zoom) {
    const r = await p.locator(sc.zoom).boundingBox();
    clip = { x: Math.max(0, r.x - 12), y: Math.max(0, r.y - 12), width: Math.min(r.width + 24, vp === "phone" ? 390 : sc.zw), height: Math.min(r.height + 24, vp === "phone" ? 1100 : sc.zh) };
    if (vp === "phone") await p.setViewportSize({ width: 390, height: Math.ceil(r.y + clip.height + 20) });
  } else if (vp === "desktop") {
    const s = await p.locator(`#stpanel-${tab} .sysd`).boundingBox();
    clip = { x: Math.max(0, s.x - 24), y: 0, width: sc.wide ? s.width + 48 : 1250, height: s.y + (sc.wide ? 420 : 380) };
  } else {
    clip = { x: 0, y: 0, width: 390, height: 844 };
  }
  const buf = await p.screenshot({ clip });
  await ctx.close();
  return buf.toString("base64");
}

(async () => {
  const b = await chromium.launch();
  for (const vp of ["desktop", "phone"]) for (const theme of THEMES) for (const sc of SC) {
    if (ONLY.length && !ONLY.includes(sc.id)) continue;
    const cols = sc.id === "nokey" ? COLS.slice(0, 2).map((c, i) => (i ? { ...c, lab: "A and B (same strings)" } : c)) : COLS;
    const imgs = [];
    for (const col of cols) imgs.push(await shot(b, theme, vp, sc, col));
    const stack = sc.wide && vp === "desktop";
    const w = stack ? 2300 : vp === "desktop" ? 1150 : 420;
    const c = await b.newPage({ viewport: { width: stack ? w + 60 : w * cols.length + 40 * cols.length, height: 600 }, deviceScaleFactor: 2 });
    const bg = theme === "dark" ? "#0b1020" : "#e5e7eb", fg = theme === "dark" ? "#fff" : "#0f172a";
    await c.setContent(`<body style="margin:0;background:${bg};color:${fg};font:600 15px system-ui;padding:20px">
      <div style="font-size:18px;margin-bottom:6px">${sc.t} · ${vp === "desktop" ? "2560×1440" : "390×844"} · ${theme}</div>
      <div style="font-weight:400;opacity:.75;margin-bottom:14px">VITE_MOCK preview of today's source. [sample] data: text model state (Cloud, Off)${sc.cloud ? "" : ", no provider has a key"}, provider rows, tone rules, API keys. The NEW columns are injected into the live page.</div>
      <div style="display:flex;${stack ? "flex-direction:column;" : ""}gap:30px;align-items:flex-start">${cols.map((col, i) => `<div style="width:${w}px"><div style="margin-bottom:8px;${i ? "color:" + (theme === "dark" ? "#93c5fd" : "#1d4ed8") : ""}">${col.lab}</div><img style="width:100%;border-radius:8px;outline:1px solid #8884" src="data:image/png;base64,${imgs[i]}"></div>`).join("")}</div></body>`);
    const f = path.join(OUT, `p81-${sc.id}-${vp}-${theme}.png`);
    await c.screenshot({ path: f, fullPage: true });
    await c.close();
    console.log(f.replace(ROOT, "design/whisper-ui"));
  }
  await b.close();
})();
