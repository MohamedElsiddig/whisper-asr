/**
 * #52 Structure pass — shared helpers (design only, READ-ONLY against the live app).
 * Every non-GET request is aborted, /api/providers/{id}/models and /test are stubbed, so nothing is written
 * and the owner's provider keys are never used. /api/search is stubbed with labelled sample results.
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");
const APP = process.env.APP_URL || `http://host.docker.internal:${process.env.APP_PORT || 9000}`;
const ROOT = path.resolve(__dirname, "..");
const OUT = path.join(ROOT, "review-out/p52-structure");
fs.mkdirSync(path.join(OUT, "raw"), { recursive: true });
const VP = { desktop: { width: 2560, height: 1440 }, phone: { width: 390, height: 844 } };
const wait = (p, ms) => p.waitForTimeout(ms);

async function guard(ctx) {
  await ctx.route("**/api/providers/*/models*", (r) => r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ models: [], fetched_at: new Date().toISOString(), source: "cache" }) }));
  await ctx.route("**/api/providers/*/test*", (r) => r.abort());
  await ctx.route("**/api/search", (r) => r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ groups: [], total: 0 }) }));
  await ctx.route("**/*", (r) => {
    const m = r.request().method();
    if (m === "GET" || m === "HEAD" || m === "OPTIONS") return r.fallback();
    return r.abort(); // read-only: never create, edit or delete
  });
}

async function open(b, theme, vp, hash) {
  const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, colorScheme: theme });
  await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch {} }, theme);
  await guard(ctx);
  const p = await ctx.newPage();
  for (let i = 0; i < 3; i++) {
    try { await p.goto(APP + "/" + hash, { waitUntil: "load", timeout: 30000 }); break; }
    catch (e) { if (i === 2) throw e; await wait(p, 1500); }
  }
  await wait(p, 2600);
  return { ctx, p };
}

async function inject(p, file, opts) {
  await p.evaluate((o) => { window.__S52 = o || {}; window.__S52_APPLIED = false; }, opts || {});
  await p.addScriptTag({ content: fs.readFileSync(path.join(ROOT, "changes", file), "utf8") });
  await p.waitForFunction(() => window.__S52_APPLIED === true, null, { timeout: 15000 }).catch(() => console.log("!! inject not finished", file));
  await wait(p, 500);
}

const b64 = async (p, o) => (await p.screenshot(o || {})).toString("base64");

/** One labelled CURRENT | NEW image. `note` is the caption (sample data stated there). */
async function pair(b, out, left, right, { title = "", note = "", ll = "CURRENT · real app", rl = "NEW · injected on the real page", w = 2400, stack = false, theme = "light" } = {}) {
  const p = await b.newPage({ viewport: { width: w, height: 800 }, deviceScaleFactor: 1 });
  const bg = theme === "dark" ? "#05080d" : "#0f172a";
  const flex = stack ? "flex-direction:column" : "";
  await p.setContent(`<body style="margin:0;background:${bg};font:600 24px system-ui;color:#fff;padding:24px">
    ${title ? `<div style="font-size:30px;margin-bottom:6px">${title}</div>` : ""}
    ${note ? `<div style="font:400 19px system-ui;color:#cbd5e1;margin-bottom:18px">${note}</div>` : ""}
    <div style="display:flex;gap:36px;align-items:flex-start;${flex}">
    <div style="flex:1;min-width:0"><div style="margin-bottom:10px">${ll}</div><img style="width:100%;border-radius:8px;border:1px solid #334155" src="data:image/png;base64,${left}"></div>
    <div style="flex:1;min-width:0"><div style="margin-bottom:10px;color:#93c5fd">${rl}</div><img style="width:100%;border-radius:8px;border:1px solid #334155" src="data:image/png;base64,${right}"></div></div></body>`);
  await wait(p, 300);
  await p.screenshot({ path: path.join(OUT, out), fullPage: true });
  await p.close();
  console.log("wrote", out);
}

module.exports = { chromium, fs, path, APP, ROOT, OUT, VP, wait, open, inject, b64, pair, guard };
