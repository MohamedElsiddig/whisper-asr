/**
 * #95 iPhone share — review captures + the self-contained review board. READ-ONLY against the UI preview with sample
 * data (APP_URL, default host.docker.internal:5174; VITE_MOCK=1): p52-lib's guard aborts every non-GET and stubs
 * /api/providers/*. NEW = changes/95-iphone-share.js injected; 95-2 = mockups/95-iphone-share-flow.html (iOS drawn as an
 * illustration) + a real History capture with one [sample] row renamed.
 *   APP_URL=http://<preview-container-ip>:5173 tools/run.sh p95-review.cjs
 * Out: review-out/p95-iphone-share/*.png (true 2×), checks.json, and review-out/95-iphone-share-board.html.
 */
const { chromium, fs, path, ROOT, VP, wait, guard } = require("./p52-lib.cjs");
const APP = process.env.APP_URL || "http://host.docker.internal:5174";
const OUT = path.join(ROOT, "review-out/p95-iphone-share");
fs.mkdirSync(OUT, { recursive: true });
const JS = fs.readFileSync(path.join(ROOT, "changes/95-iphone-share.js"), "utf8");
const KEYS = "#/system?tab=storage&sec=api-keys";
const SAMPLE = "UI preview with sample data (not the owner's app) · key, address and usage are [sample]";
const JPG = {}; // board images: "<set>-<desktop|phone>-<light|dark>" → data URI

async function open(b, theme, vp, hash, st) {
  const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, colorScheme: theme });
  await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch {} }, theme);
  await guard(ctx);
  const p = await ctx.newPage();
  await p.goto(APP + "/" + hash, { waitUntil: "load", timeout: 30000 });
  await wait(p, 2800);
  if (st) {
    await p.evaluate((s) => { window.__S52 = { state: s }; window.__S52_APPLIED = false; }, st);
    await p.addScriptTag({ content: JS });
    await p.waitForFunction(() => window.__S52_APPLIED === true, null, { timeout: 10000 }).catch(() => console.log("!! inject", st));
  }
  await wait(p, 2200); // a few SSE ticks: a React re-render would have moved the injected nodes by now
  return { ctx, p };
}

/** The API keys card from its top to the end of the first key row (the panel, when open, sits above it). */
async function cardShot(p, vp) {
  const rect = () => p.evaluate(() => {
    document.querySelectorAll("body *").forEach((h) => { if (getComputedStyle(h).position === "sticky") h.style.position = "static"; });
    const c = document.getElementById("api-keys");
    const conf = document.querySelector("[data-p95] .ak-conf");
    const end = conf || document.querySelector("#api-keys .ak-row") || c;
    c.scrollIntoView({ block: "start" });
    const a = c.getBoundingClientRect(), z = end.getBoundingClientRect();
    return { x: Math.max(0, a.x - 10), y: Math.max(0, a.y - 10), w: a.width + 20, h: z.bottom - a.y + 22 };
  });
  let r = await rect();
  if (r.y + r.h > VP[vp].height) { await p.setViewportSize({ width: VP[vp].width, height: Math.ceil(r.y + r.h + 60) }); await wait(p, 400); r = await rect(); }
  return (await p.screenshot({ clip: { x: r.x, y: r.y, width: Math.min(r.w, VP[vp].width - r.x), height: r.h } })).toString("base64");
}

async function contrast(p) {
  return p.evaluate(() => {
    const rgb = (s) => (s.match(/[\d.]+/g) || []).map(Number);
    const lum = ([r, g, b]) => { const f = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; }; return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b); };
    const bg = (e) => { for (; e; e = e.parentElement) { const c = rgb(getComputedStyle(e).backgroundColor); if (c.length === 3 || (c.length === 4 && c[3] > 0.5)) return c.slice(0, 3); } return [255, 255, 255]; };
    const sels = [".p95-t b", ".p95-t .sub", ".p95-n", ".p95-where", ".p95-steps .akp-amber", ".p95-steps .btn.primary", ".p95-steps .ak-secret", "[data-p95] .ak-scope", "[data-p95] .ak-l3", "[data-p95] .ak-prefix", "#p95-cf"];
    return sels.map((s) => { const e = document.querySelector(s); if (!e) return null; const a = lum(rgb(getComputedStyle(e).color)), b = lum(bg(e)); return `${s} ${((Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05)).toFixed(2)}`; }).filter(Boolean);
  });
}

/** One labelled sheet: PNG at true 2× for the record, JPEG at 1× (≤ 2560 px) embedded in the board. */
async function compose(b, set, vp, theme, title, panels, stack) {
  const w = vp === "desktop" ? 2560 : Math.min(2400, 40 + panels.length * 420);
  const bgc = theme === "dark" ? "#05080d" : "#0f172a";
  const cols = panels.map(([lab, img], i) => `<div style="flex:1;min-width:0;width:100%"><div style="margin-bottom:8px;${i ? "color:#93c5fd" : ""}">${lab}</div><img style="width:100%;border-radius:6px;border:1px solid #334155;display:block" src="data:image/png;base64,${img}"></div>`).join("");
  const html = `<body style="margin:0;background:${bgc};font:600 ${vp === "desktop" ? 20 : 14}px system-ui;color:#fff;padding:20px">
    <div style="font-size:${vp === "desktop" ? 24 : 16}px;margin-bottom:4px">${title}</div>
    <div style="font:400 ${vp === "desktop" ? 15 : 12}px system-ui;color:#cbd5e1;margin-bottom:12px">${theme} · ${SAMPLE}</div>
    <div style="display:flex;gap:24px;align-items:flex-start;${stack ? "flex-direction:column" : ""}">${cols}</div></body>`;
  const name = `${set}-${vp}-${theme}`;
  for (const dpr of [2, 1]) {
    const p = await b.newPage({ viewport: { width: w, height: 800 }, deviceScaleFactor: dpr });
    await p.setContent(html); await wait(p, 300);
    if (dpr === 2) await p.screenshot({ path: path.join(OUT, name + ".png"), fullPage: true });
    else JPG[name] = "data:image/jpeg;base64," + (await p.screenshot({ fullPage: true, type: "jpeg", quality: 80 })).toString("base64");
    await p.close();
  }
  console.log("wrote", name);
}

/** 95-2 frame 6: the real History list (phone), its newest row renamed to the shared file ([sample]). */
async function history(b, theme) {
  const { ctx, p } = await open(b, theme, "phone", "#/history", null);
  await p.evaluate(() => {
    const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let n; (n = w.nextNode());) {
      if (/^all-hands-recording/.test(n.nodeValue)) n.nodeValue = "Team sync.m4a";
      else if (/1:30:22\.8/.test(n.nodeValue)) n.nodeValue = n.nodeValue.replace(/15 Dec 17:17 · 1:30:22\.8 · English \(en\)/, "15 Dec 17:20 · 04:12.0 · English (en)");
    }
  });
  await wait(p, 300);
  const img = (await p.screenshot()).toString("base64");
  await ctx.close();
  return img;
}

async function flow(b, theme, vp, hist) {
  const p = await b.newPage({ viewport: { width: vp === "desktop" ? 2000 : 700, height: 900 }, deviceScaleFactor: 2 });
  await p.goto("file://" + path.join(ROOT, "mockups/95-iphone-share-flow.html") + "?theme=" + theme);
  await p.evaluate((h) => { const f = document.getElementById("p95-hist"); f.innerHTML = `<img alt="History, real console" src="data:image/png;base64,${h}">`; }, hist);
  await wait(p, 400);
  const img = (await p.screenshot({ fullPage: true })).toString("base64");
  await p.close();
  return img;
}

(async () => {
  const b = await chromium.launch();
  const meta = [];
  for (const theme of ["light", "dark"]) for (const vp of ["desktop", "phone"]) {
    const tag = vp === "desktop" ? "2560×1440, 2×" : "390×844, 2×";
    const shots = {};
    for (const st of ["", "p-open", "p-copied", "p-http", "p-set", "p-revoke"]) {
      const { ctx, p } = await open(b, theme, vp, KEYS, st);
      if (st) meta.push({ st, vp, theme, overflow: await p.evaluate(() => document.documentElement.scrollWidth - innerWidth), contrast: await contrast(p) });
      shots[st || "cur"] = await cardShot(p, vp);
      await ctx.close();
    }
    const desk = vp === "desktop";
    await compose(b, "95-1", vp, theme, `95-1 · System → Storage & access → API keys · iPhone share · ${tag}`,
      [["CURRENT · API keys today", shots.cur], ["NEW · “iPhone share” opens the setup steps (HTTPS on)", shots["p-open"]]], desk);
    await compose(b, "95-1S", vp, theme, `95-1 · more states · ${tag}`,
      [["NEW · setup code copied (shown once)", shots["p-copied"]], ["NEW · plain http: no certificate step", shots["p-http"]],
       ["NEW · set up: the key in the list (no Rotate)", shots["p-set"]], ["NEW · Revoke confirm", shots["p-revoke"]]], desk);
    const hist = await history(b, theme);
    const sheet = await flow(b, theme, vp, hist);
    await compose(b, "95-2", vp, theme, `95-2 · On the iPhone · ${vp === "desktop" ? "one row" : "two columns"}`,
      [["NEW · frames 1–5 iOS illustration · frame 6 real console History ([sample] row)", sheet]], true);
    await compose(b, "95-2H", vp, theme, "95-2 · frame 6 close-up · real console History, 390×844, 2×",
      [["UI preview · newest row renamed to the shared file [sample]", hist]], true);
  }
  fs.writeFileSync(path.join(OUT, "checks.json"), JSON.stringify(meta, null, 1));
  console.log(JSON.stringify(meta.map((m) => [m.st, m.vp, m.theme, m.overflow, m.contrast.join(" | ")])));
  await b.close();

  // Board: the skill's template, images embedded (self-contained), one section per change.
  let t = fs.readFileSync(path.join(OUT, "board-template.html") /* copied in from .claude/skills/design-review before the run */, "utf8");
  const sec = fs.readFileSync(path.join(ROOT, "tools/p95-board-sections.html"), "utf8");
  t = t.replace(/\{\{TITLE\}\}/g, "iPhone share").replace("{{HEADING}}", "#95 · Send from the iPhone share sheet")
    .replace("{{LEDE}}", "Share a Voice Memo, video or file from the iPhone straight into History, through a shortcut and an upload-only key. Two changes; 95-3 was dropped (it needs a new backend field).")
    .replace("{{NAV}}", '<a href="#c-95-1">95-1 Setup in API keys</a> <a href="#c-95-2">95-2 On the iPhone</a>')
    .replace(/<section id="c-1"[\s\S]*?<\/section>/, sec)
    .replace("const src=`img/${key()}.jpg`", "const src=IMG[key()]||`img/${key()}.jpg`")
    .replace("<script>", `<script>const IMG=${JSON.stringify(JPG)};</script>\n<script>`);
  fs.writeFileSync(path.join(ROOT, "review-out/95-iphone-share-board.html"), t);
  console.log("board", Object.keys(JPG).length, "images");
})();
