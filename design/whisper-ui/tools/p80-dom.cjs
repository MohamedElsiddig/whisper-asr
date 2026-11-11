/** #80: print trimmed outerHTML for selectors on a page of the VITE_MOCK preview (read-only). HASH, SEL=a|b|c */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const { DICTATE } = require("./p72-sample.cjs");
const S = require("./p80-sample.cjs");
(async () => {
  const b = await chromium.launch();
  const ctx = await b.newContext({ viewport: { width: 2560, height: 1440 } });
  await ctx.route("**/*", async (r) => {
    const u = new URL(r.request().url());
    if (!["GET", "HEAD", "OPTIONS"].includes(r.request().method())) return r.abort();
    if (u.pathname === "/api/dictate") return r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(DICTATE) });
    if (u.pathname === "/api/jobs/" + S.MEETING_JOB_ID) return r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(S.meetingJob()) });
    return r.fallback();
  });
  const p = await ctx.newPage();
  await p.goto(process.env.APP_URL + "/" + process.argv[2]); await p.waitForTimeout(2500);
  for (const s of process.argv[3].split("|")) console.log("=== " + s + "\n" + (await p.evaluate((q) => [...document.querySelectorAll(q)].slice(0, 2).map((e) => e.outerHTML.replace(/<svg[\s\S]*?<\/svg>/g, "<svg/>")).join("\n---\n").slice(0, 2600), s)));
  await b.close();
})();
