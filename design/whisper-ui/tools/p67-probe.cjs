/** #67 probe: what the real pages look like today (read-only, p52-lib guard). Output: review-out/p67-cloud/raw/probe-* */
const { chromium, fs, path, APP, ROOT, wait, open } = require("./p52-lib.cjs");
const OUT = path.join(ROOT, "review-out/p67-cloud/raw");
(async () => {
  const b = await chromium.launch();
  const vp = process.env.VPN || "desktop";
  const { ctx, p } = await open(b, "light", vp, "#/system?tab=workers");
  await p.screenshot({ path: path.join(OUT, `probe-workers-${vp}.png`), fullPage: false });
  fs.writeFileSync(path.join(OUT, "probe-workers.html"), await p.evaluate(() => (document.querySelector("#workers")?.outerHTML || "") + "\n\n<!--WORKER-->\n" + (document.querySelector("[aria-labelledby=h-worker]")?.outerHTML || "")));
  await p.goto(APP + "/#/", { waitUntil: "load" }); await wait(p, 2500);
  await p.click(".optbtn").catch(() => console.log("no optbtn")); await wait(p, 600);
  await p.screenshot({ path: path.join(OUT, `probe-transcribe-${vp}.png`) });
  fs.writeFileSync(path.join(OUT, "probe-transcribe.html"), await p.evaluate(() => document.querySelector("main")?.outerHTML || ""));
  const id = await p.evaluate(async () => { const r = await (await fetch("/api/jobs?limit=20")).json(); return (r.items.find((j) => j.status === "done" && j.source === "upload") || r.items[0]).id; });
  await p.goto(APP + "/#/job/" + id, { waitUntil: "load" }); await wait(p, 3000);
  await p.evaluate(() => { document.querySelectorAll(".fn").forEach((e) => (e.textContent = "Team sync [sample name].m4a")); });
  await p.screenshot({ path: path.join(OUT, `probe-job-${vp}.png`) });
  fs.writeFileSync(path.join(OUT, "probe-job.html"), await p.evaluate(() => (document.querySelector("section.card.job")?.outerHTML || "").slice(0, 20000)));
  await ctx.close(); await b.close();
})();
