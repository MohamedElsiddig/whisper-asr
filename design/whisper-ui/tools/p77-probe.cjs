/** #77 probe: plain screenshots of the base pages (no change injected) to place the prototype. Read-only. */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");
const { DICTATE } = require("./p72-sample.cjs");
const { takes } = require("./p75-sample.cjs");
const S = require("./p77-sample.cjs");
const APP = process.env.APP_URL || "http://host.docker.internal:5174";
const OUT = path.resolve(__dirname, "../review-out/p77/probe");
fs.mkdirSync(OUT, { recursive: true });
(async () => {
  const b = await chromium.launch({ args: ["--disable-dev-shm-usage"] });
  const NOW = Date.now();
  for (const [name, hash, vp] of [["keys", "#/system?sec=api-keys", 2560], ["dict", "#/system?sec=dictation", 2560], ["page", "#/dictation", 2560], ["access", "#/system?sec=access", 2560], ["keys-phone", "#/system?sec=api-keys", 390]]) {
    const ctx = await b.newContext({ viewport: { width: vp, height: vp > 1000 ? 1440 : 844 }, deviceScaleFactor: 1 });
    await ctx.route("**/*", async (r) => {
      const u = new URL(r.request().url());
      const json = (x) => r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(x) });
      if (!["GET", "HEAD", "OPTIONS"].includes(r.request().method())) return r.abort();
      if (/\/api\/providers\/[^/]+\/(models|test)/.test(u.pathname)) return json({ models: [] });
      if (u.pathname === "/api/keys") return json(S.keys(NOW));
      if (u.pathname === "/api/dictate") return json({ ...DICTATE, app_url: "https://gpu-laptop.local:8443" });
      if (u.pathname === "/api/dictations") { const d = takes(NOW, {}); return json({ items: d, next_cursor: null, keep_history: true, total: d.length }); }
      return r.fallback();
    });
    const p = await ctx.newPage();
    await p.goto(APP + "/" + hash, { waitUntil: "load" });
    await p.waitForTimeout(3000);
    await p.screenshot({ path: path.join(OUT, name + ".png"), fullPage: true });
    if (name === "page") fs.writeFileSync(path.join(OUT, "page.html"), await p.content());
    await ctx.close();
  }
  await b.close();
})();
