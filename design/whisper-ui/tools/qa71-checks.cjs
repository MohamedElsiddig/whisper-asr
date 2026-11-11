const { chromium, fs, path, ROOT, VP, wait, guard } = require("./p52-lib.cjs");
const APP = process.env.APP_URL;
const OUT = path.join(ROOT, "review-out/p71/qa");
(async () => {
  const b = await chromium.launch();
  const r0 = await b.newPage(); await r0.goto(APP + "/__mock/reset?scenario=done"); await r0.close();
  const ctx = await b.newContext({ viewport: VP.desktop, deviceScaleFactor: 1 });
  await guard(ctx);
  const reqs = [];
  ctx.on("request", (q) => { if (q.method() !== "GET") reqs.push(q.method() + " " + new URL(q.url()).pathname + " " + (q.postData() || "").slice(0, 300)); });
  const p = await ctx.newPage();
  // deep links
  const links = ["#/system", "#/system?tab=workers", "#/system?tab=docs", "#/system?providers", "#/system?tab=models", "#/system?tab=transcription", "#/system?tab=dictation", "#/system?sec=api-keys", "#/system?tab=storage&sec=access", "#/system?tab=text&sec=api-keys", "#/system?tab=bogus", "#/system?sec=nonsense", "#/system?tab=connections&sec=lm-proxy", "#/system?tab=dictionary"];
  for (const l of links) {
    await p.goto(APP + "/" + l, { waitUntil: "load" }); await p.reload({ waitUntil: "load" }); await wait(p, 1800);
    const r = await p.evaluate(() => ({ crumb: document.querySelector(".top .crumb")?.textContent, hash: location.hash, tab: document.querySelector("[role=tab][aria-selected=true]")?.textContent?.trim() }));
    console.log("LINK", l, "=>", JSON.stringify(r));
  }
  // tab click lands on first section; no remembered tab
  await p.goto(APP + "/#/system?tab=storage&sec=api-keys"); await wait(p, 1200);
  await p.goto(APP + "/#/system"); await wait(p, 1200);
  console.log("PLAIN after storage visit:", await p.evaluate(() => document.querySelector(".top .crumb")?.textContent));
  // settings saves
  await p.goto(APP + "/#/system?tab=storage"); await wait(p, 1800);
  const sec = p.locator("#sysd-retention");
  await sec.locator("input[type=number]").first().fill("9"); await wait(p, 300);
  const saveBtn = sec.getByRole("button", { name: /^Save/ });
  console.log("retention save btn count", await saveBtn.count());
  if (await saveBtn.count()) await saveBtn.first().click();
  await wait(p, 800);
  console.log("AFTER retention edit:", JSON.stringify(reqs.splice(0)));
  await p.locator("#stpanel-storage .sysd-t", { hasText: "Transcription defaults" }).click(); await wait(p, 500);
  const ts = p.locator("#sysd-transcription");
  await ts.getByRole("button", { name: "Accurate (~8 s)" }).click(); await wait(p, 300);
  await ts.getByRole("switch").first().click(); await wait(p, 300);
  const tsave = ts.getByRole("button", { name: /^Save/ });
  if (await tsave.count()) await tsave.first().click();
  await wait(p, 800);
  console.log("AFTER transcription edit:", JSON.stringify(reqs.splice(0)));
  // On/Off legacy pairs + switch inventory per section
  for (const tab of ["machine", "dictionary", "text", "storage", "connections"]) {
    await p.goto(APP + "/#/system?tab=" + tab); await wait(p, 1200);
    const n = await p.locator(`#stpanel-${tab} .sysd-t`).count();
    for (let i = 0; i < n; i++) {
      await p.locator(`#stpanel-${tab} .sysd-t`).nth(i).click(); await wait(p, 400);
      const r = await p.evaluate(() => {
        const s = [...document.querySelectorAll(".stpanel:not([hidden]) .sysd-sec")].find((x) => !x.hidden);
        const sw = [...s.querySelectorAll("[role=switch]")].map((e) => e.getAttribute("aria-checked"));
        const pairs = [...s.querySelectorAll("button")].filter((b) => /^(On|Off)$/.test(b.textContent.trim()));
        const radios = [...s.querySelectorAll("input[type=checkbox]:not([role=switch])")].length;
        return { id: s.id, switches: sw.join(","), onOffButtons: pairs.length, plainCheckboxes: radios };
      });
      console.log("SW", tab, JSON.stringify(r));
    }
  }
  // workers grid
  await p.goto(APP + "/#/system?tab=workers"); await wait(p, 1500);
  console.log("GRID", JSON.stringify(await p.evaluate(() => { const r = document.querySelector("#sysd-workers .wrow, #sysd-workers [class*=wk]"); const rows = [...document.querySelectorAll("#sysd-workers *")].filter((e) => getComputedStyle(e).display === "grid").map((e) => e.className + ":" + Math.round(e.getBoundingClientRect().width)); return rows.slice(0, 8); })));
  console.log("Token under URL:", await p.evaluate(() => [...document.querySelectorAll("#sysd-workers .url, #sysd-workers .mono")].slice(0, 3).map((e) => e.textContent.slice(0, 30))));
  console.log("REQS leftover:", JSON.stringify(reqs));
  // phone picker height
  const pc = await b.newContext({ viewport: VP.phone, deviceScaleFactor: 1 }); await guard(pc);
  const q = await pc.newPage(); await q.goto(APP + "/#/system"); await wait(q, 1800);
  console.log("PICKER", JSON.stringify(await q.evaluate(() => { const e = document.querySelector(".syspick-b").getBoundingClientRect(); return { h: e.height, tabsVisible: getComputedStyle(document.querySelector("[role=tablist]")).display }; })));
  await q.click(".syspick-b"); await wait(q, 500);
  console.log("PICKER opts", JSON.stringify(await q.evaluate(() => [...document.querySelectorAll(".syspick-o")].map((e) => Math.round(e.getBoundingClientRect().height) + ":" + e.textContent.trim()))));
  await q.screenshot({ path: path.join(OUT, "base-phone-picker-open.png") });
  const small = await q.evaluate(() => { document.querySelector(".syspick-o:last-child")?.click(); return 0; });
  await b.close();
})();
