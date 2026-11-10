/** #72 independent QA walk (temporary): the built Dictation page against an ISOLATED app (APP_URL). Non-GET aborted. */
const { chromium, fs, path, ROOT, VP, wait, guard } = require("./p52-lib.cjs");
const APP = process.env.APP_URL;
const OUT = path.join(ROOT, "review-out/p72/qa");
fs.mkdirSync(OUT, { recursive: true });
(async () => {
  const b = await chromium.launch();
  for (const theme of ["light", "dark"]) for (const vp of ["desktop", "phone"]) {
    const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, colorScheme: theme, permissions: ["clipboard-read", "clipboard-write"] });
    await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch {} }, theme);
    await ctx.addInitScript(() => { window.__clip = null; document.execCommand = (c) => { window.__clip = document.activeElement && document.activeElement.value; return true; }; try { Object.defineProperty(navigator, "clipboard", { value: { writeText: async (t) => { window.__clip = t; }, readText: async () => window.__clip }, configurable: true }); } catch {} });
    await guard(ctx);
    await ctx.route("**/api/host", async (r) => { const j = await (await r.fetch()).json(); r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ ...j, platform: "darwin", os: "macOS", helper: { online: true, last_seen: new Date().toISOString() } }) }); });
    await ctx.route(/\/api\/dictate$/, (r) => r.request().method() === "GET" ? r.fulfill({ status: 200, contentType: "application/json", body: fs.readFileSync(path.join(__dirname, ".qa72-dictate.json"), "utf8") }) : r.abort());
    const p = await ctx.newPage();
    const errs = [], writes = [];
    p.on("pageerror", (e) => errs.push(e.message));
    p.on("request", (r) => { if (!["GET", "HEAD", "OPTIONS"].includes(r.method())) writes.push(r.method() + " " + r.url()); });
    const tag = `${vp}-${theme}`;
    const shot = (n, full) => p.screenshot({ path: path.join(OUT, `${n}-${tag}.png`), fullPage: !!full });
    await p.goto(APP + "/#/dictation", { waitUntil: "load" }); await wait(p, 3000);
    const rows = await p.locator('ul[aria-label="Dictations"] > li').count();
    console.log(tag, "rows", rows, "first:", (await p.locator(".dk-txt").first().innerText()).slice(0, 60));
    await shot("list", vp === "phone");
    // Copy on the first row
    const copyBtn = p.locator('button[aria-label^="Copy:"]').first();
    if (await copyBtn.count()) {
      await copyBtn.click(); await wait(p, 400);
      const clip = await p.evaluate(() => navigator.clipboard.readText()).catch((e) => "ERR " + e.message);
      console.log(tag, "clipboard:", JSON.stringify(String(clip).slice(0, 60)));
    } else console.log(tag, "no row Copy button (phone?)");
    // open a row
    await p.locator(".dk-txt").first().click(); await wait(p, 600);
    console.log(tag, "details region:", await p.locator('[role="region"][aria-label="Dictation details"]').count());
    await shot("open", vp === "phone");
    // Re-transcribe form
    const rt = p.locator('[role="region"][aria-label="Dictation details"] button[aria-expanded]', { hasText: "Re-transcribe" }).first();
    if (await rt.count()) { await rt.click(); await wait(p, 500); console.log(tag, "retx form:", await p.locator('[role="group"][aria-label="Re-transcribe"]').count()); await shot("retx", vp === "phone"); await p.locator('[role="group"][aria-label="Re-transcribe"] button', { hasText: "Cancel" }).click(); await wait(p, 300); }
    // another row: translate (the 0003 id) open + filters
    await p.locator(".dk-txt").first().click(); await wait(p, 300);
    // Clear confirm (cancel)
    const clr = p.locator("button.danger", { hasText: /clear/i }).first();
    if (await clr.count()) { await clr.click(); await wait(p, 500); console.log(tag, "clear dialog:", await p.locator('[role="alertdialog"]').count()); await shot("clear", vp === "phone"); await p.locator('[role="alertdialog"] button', { hasText: "Cancel" }).click(); await wait(p, 300); console.log(tag, "dialog after cancel:", await p.locator('[role="alertdialog"]').count()); }
    else console.log(tag, "NO clear button");
    // History hides dictations
    await p.goto(APP + "/#/history", { waitUntil: "load" }); await wait(p, 2500);
    const hist = await p.locator("main").innerText();
    console.log(tag, "history has 'Dictation ·':", /Dictation ·/.test(hist), "| has a.wav:", /a\.wav/.test(hist));
    await shot("history", vp === "phone");
    // Dictation card switch row
    await p.goto(APP + "/#/system?tab=machine&sec=dictation", { waitUntil: "load" }); await wait(p, 3000);
    const sw = p.getByRole("switch", { name: /Keep dictation history/ });
    console.log(tag, "switch:", await sw.count(), await sw.count() ? await sw.first().getAttribute("aria-checked") : "");
    if (await sw.count()) await sw.first().scrollIntoViewIfNeeded();
    await shot("card", false);
    console.log(tag, "page errors:", JSON.stringify(errs), "writes attempted:", JSON.stringify(writes));
    await ctx.close();
  }
  await b.close();
})();
