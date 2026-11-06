/** P6 + P11 S1b end-to-end QA captures against the ISOLATED app (port 9100, fake Groq/OpenAI behind it). Never :9000.
 *  tools/run.sh p6-qa.cjs  (APP_URL=http://host.docker.internal:9100). Output: review-out/p6-qa/. */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs"), path = require("path");
const APP = process.env.APP_URL || "http://host.docker.internal:9100";
if (/:9000\b/.test(APP)) throw new Error("refusing to touch :9000");
const OUT = path.resolve(__dirname, "../review-out/p6-qa"); fs.mkdirSync(OUT, { recursive: true });
const J = JSON.parse(process.env.JOBS || "{}");
const VP = { desktop: { width: 2560, height: 1440 }, phone: { width: 390, height: 844 } };
const res = [];
const chk = (n, ok, info = "") => { res.push([n, ok]); console.log((ok ? "PASS " : "FAIL ") + n + (info ? " | " + info : "")); };
const wait = (p, ms) => p.waitForTimeout(ms);
async function open(b, vp, hash, theme = "light") {
  const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, colorScheme: theme });
  await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch {} }, theme);
  await ctx.route("**/api/providers/*/models*", (r) => r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ models: [], fetched_at: new Date().toISOString(), source: "cache" }) }));
  await ctx.route("**/api/providers/*/test*", (r) => r.abort());
  const p = await ctx.newPage(); p.on("pageerror", (e) => console.log("PAGEERROR", e.message.slice(0, 200)));
  await p.goto(APP + "/" + hash, { waitUntil: "load", timeout: 30000 }); await wait(p, 2500);
  return { ctx, p };
}
const noHScroll = async (p, name) => { const [sw, iw] = await p.evaluate(() => [document.documentElement.scrollWidth, window.innerWidth]); chk(`${name}: no horizontal scroll (${sw} <= ${iw})`, sw <= iw + 1); };
const shot = (p, n, o = {}) => p.screenshot({ path: path.join(OUT, n + ".png"), ...o });
(async () => {
  const b = await chromium.launch();
  for (const vp of ["desktop", "phone"]) {
    // --- Workers
    let { ctx, p } = await open(b, vp, "#/system?tab=workers");
    const txt = await p.innerText("body");
    console.log("--- workers text (", vp, ")\n" + txt.replace(/\n+/g, " | ").slice(0, 1800));
    const rows = await p.evaluate(() => [...document.querySelectorAll("[class*=wrow], .wk, li, article")].map((e) => e.className + ":" + (e.innerText || "").slice(0, 60).replace(/\n/g, " ")).filter((s) => /Groq|OpenAI/.test(s)).slice(0, 8));
    console.log("rows", JSON.stringify(rows));
    chk(`${vp} workers: cloud badge`, /cloud/i.test(txt));
    chk(`${vp} workers: price`, /\$0\.04/.test(txt) && /per hour/i.test(txt), (txt.match(/~?\$0\.04[^\n]*/) || [""])[0]);
    chk(`${vp} workers: privacy line`, /Audio leaves this machine/.test(txt));
    chk(`${vp} workers: Default for new transcriptions switch`, /Default for new transcriptions/.test(txt));
    chk(`${vp} workers: never a cloud service legend`, /never a cloud service/.test(txt));
    const radios = await p.evaluate(() => [...document.querySelectorAll("input[type=radio]")].map((r) => (r.closest("label,li,article,div")?.innerText || "").slice(0, 80).replace(/\n/g, " ")));
    console.log("radios", JSON.stringify(radios));
    chk(`${vp} workers: no Default radio on cloud rows`, !radios.some((r) => /Groq|OpenAI/.test(r)));
    await noHScroll(p, vp + " workers");
    await shot(p, `${vp}-01-workers`, { fullPage: true });
    // --- Add worker -> cloud form
    await p.getByRole("button", { name: /Add worker/ }).first().click(); await wait(p, 800);
    const t2 = await p.innerText("body");
    chk(`${vp} add worker: cloud card`, /Use a cloud service/.test(t2));
    await p.getByText(/Use a cloud service/).first().click(); await p.getByRole("button", { name: /^Continue$/ }).click(); await wait(p, 900);
    const t3 = await p.innerText("body");
    chk(`${vp} cloud form: service, key, models, privacy`, /Groq/.test(t3) && /API key/i.test(t3) && /whisper-large-v3-turbo/.test(t3) && /Audio leaves this machine/.test(t3));
    chk(`${vp} cloud form: no URL field`, (await p.locator("form.cl-form input[placeholder*=http], form.cl-form input[type=url]").count()) === 0);
    await shot(p, `${vp}-02-cloud-form`, { fullPage: true });
    await p.locator("form.cl-form .seg button", { hasText: "OpenAI" }).first().click(); await wait(p, 500);
    const t4 = await p.innerText("form.cl-form").catch(() => "");
    chk(`${vp} cloud form OpenAI: models + deprecated + approx chips`, /gpt-4o-mini-transcribe/.test(t4) && /deprecated/i.test(t4) && /approximate/i.test(t4), t4.slice(0, 200).replace(/\n/g, " "));
    await shot(p, `${vp}-03-cloud-form-openai`, { fullPage: true });
    await noHScroll(p, vp + " cloud form");
    await ctx.close();
    // --- Home: New transcription
    ({ ctx, p } = await open(b, vp, "#/"));
    const sels = await p.evaluate(() => [...document.querySelectorAll("select")].map((s) => ({ label: s.getAttribute("aria-label"), groups: [...s.querySelectorAll("optgroup")].map((g) => g.label + ":" + [...g.children].map((o) => o.textContent.slice(0, 40) + (o.disabled ? "[disabled]" : "")).join(" / ")), opts: [...s.options].length })));
    console.log("home selects", JSON.stringify(sels));
    const openOpts = p.getByRole("button", { name: /Options/ }).first(); if (await openOpts.count()) { await openOpts.click().catch(() => {}); await wait(p, 600); }
    const wsel = p.locator("select[aria-label=Worker]").first();
    chk(`${vp} new transcription: worker select grouped Local/Cloud`, (await wsel.count()) > 0 && (await wsel.evaluate((s) => [...s.querySelectorAll("optgroup")].map((g) => g.label).join(","))) === "Local,Cloud");
    if (await wsel.count()) {
      const vals = await wsel.evaluate((s) => [...s.options].map((o) => o.value + "|" + o.textContent + "|" + o.disabled));
      console.log("worker options", JSON.stringify(vals));
      await shot(p, `${vp}-04-new-before`);
      const g = vals.find((v) => /Groq QA/.test(v)); await wsel.selectOption(g.split("|")[0]); await wait(p, 600);
      const t = await p.innerText("body");
      chk(`${vp} new transcription: privacy note`, /Audio leaves this machine/.test(t));
      chk(`${vp} new transcription: Live stays on This Mac`, /Live stays on This Mac/.test(t));
      chk(`${vp} new transcription: model read-only`, /whisper-large-v3-turbo/.test(t));
      await shot(p, `${vp}-05-new-cloud-picked`, { fullPage: true });
      await noHScroll(p, vp + " new transcription");
    }
    await ctx.close();
    // --- Jobs
    for (const [k, id] of Object.entries(J)) {
      ({ ctx, p } = await open(b, vp, `#/job/${id}`));
      const t = await p.innerText("body");
      console.log(`--- job ${k} (${vp}):`, t.replace(/\n+/g, " | ").slice(0, 700));
      if (k === "done") chk(`${vp} job done: chips`, /Cloud/.test(t) && /Groq/.test(t) && /\$0\.0003|\$0\.00|estimate/.test(t) && /whisper-large-v3-turbo/.test(t));
      if (k === "approx") chk(`${vp} job openai: approx chip`, /approximate/i.test(t) && /OpenAI/.test(t));
      if (k === "failed") chk(`${vp} job failed: Run on This Mac + Retry + Open Workers`, /Run on This Mac/.test(t) && /Retry/.test(t) && /Open Workers/.test(t) && /rejected/i.test(t));
      if (k === "queued") chk(`${vp} job queued: rate limit + Run on This Mac`, /rate limit/i.test(t) && /Run on This Mac/.test(t));
      await shot(p, `${vp}-06-job-${k}`, { fullPage: true });
      await noHScroll(p, `${vp} job ${k}`);
      await ctx.close();
    }
    // --- Home Assistant picker
    ({ ctx, p } = await open(b, vp, "#/system?tab=homeassistant"));
    console.log("HA tab text:", (await p.innerText("body")).replace(/\n+/g, " | ").slice(0, 300));
    await ctx.close();
  }
  console.log("SUMMARY", res.filter((r) => r[1]).length, "/", res.length, "failed:", JSON.stringify(res.filter((r) => !r[1]).map((r) => r[0])));
  await b.close();
})();
