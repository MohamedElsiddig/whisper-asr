/**
 * #55 Whisper Dictate for macOS — review captures (design only, READ-ONLY against the live app).
 *   tools/run.sh p55-review.cjs            → sheet sections (55a–55d) + 55e CURRENT vs NEW on the real app
 *   ONLY=sheet | ONLY=live                 → one half
 * The live half reuses p52-lib's guard: every non-GET request is aborted, /api/providers/{id}/models and /test
 * are stubbed. /Users/<name> paths are masked as /Users/<name> before any capture.
 */
const { chromium, fs, path, APP, ROOT, wait, open, inject } = require("./p52-lib.cjs");
const OUT = path.join(ROOT, "review-out/p55-mac-dictate");
fs.mkdirSync(path.join(OUT, "raw"), { recursive: true });
const ONLY = process.env.ONLY || "";
const SHEET = "file://" + path.join(ROOT, "mockups/p55-mac-dictate.html");

const mask = (p) => p.evaluate(() => {
  const re = /\/Users\/[^/\s"']+/g;
  const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let n; (n = w.nextNode());) if (re.test(n.nodeValue)) n.nodeValue = n.nodeValue.replace(re, "/Users/<name>");
  for (const el of document.querySelectorAll("[title]")) el.title = el.title.replace(re, "/Users/<name>");
});

async function pair(b, out, left, right, { title, note, ll, rl, w = 2400, theme = "light", stack = false, dsf = 1 }) {
  const p = await b.newPage({ viewport: { width: w, height: 800 }, deviceScaleFactor: dsf });
  const bg = theme === "dark" ? "#05080d" : "#0f172a";
  await p.setContent(`<body style="margin:0;background:${bg};font:600 24px system-ui;color:#fff;padding:24px">
    <div style="font-size:30px;margin-bottom:6px">${title}</div>
    <div style="font:400 19px system-ui;color:#cbd5e1;margin-bottom:18px">${note}</div>
    <div style="display:flex;gap:36px;align-items:flex-start;${stack ? "flex-direction:column" : ""}">
    <div style="flex:1;min-width:0;width:100%"><div style="margin-bottom:10px">${ll}</div><img style="width:100%;border-radius:8px;border:1px solid #334155" src="data:image/png;base64,${left}"></div>
    <div style="flex:1;min-width:0;width:100%"><div style="margin-bottom:10px;color:#93c5fd">${rl}</div><img style="width:100%;border-radius:8px;border:1px solid #334155" src="data:image/png;base64,${right}"></div></div></body>`);
  await wait(p, 300);
  await p.screenshot({ path: path.join(OUT, out), fullPage: true });
  await p.close();
  console.log("wrote", out);
}

async function sheet(b) {
  const names = { s55a: "55a-menubar", s55b: "55b-pill", s55c: "55c-settings", s55d: "55d-permissions" };
  for (const theme of ["light", "dark"]) {
    const ctx = await b.newContext({ viewport: { width: 1800, height: 1200 }, deviceScaleFactor: 2, colorScheme: theme });
    const p = await ctx.newPage();
    await p.goto(SHEET + "?theme=" + theme, { waitUntil: "load" });
    await p.evaluate(() => document.fonts.ready);
    await wait(p, 600);
    for (const [id, n] of Object.entries(names)) {
      await p.locator("#" + id).screenshot({ path: path.join(OUT, `${n}-${theme}.png`) });
      console.log("wrote", `${n}-${theme}.png`);
    }
    // full sheet for the record
    await p.screenshot({ path: path.join(OUT, `sheet-${theme}.png`), fullPage: true });
    await ctx.close();
  }
}

async function live(b) {
  const NOTE_D = "System → This machine on the owner's Mac, real app, read-only. CURRENT: the Dictation card renders nothing on macOS. "
    + "NEW: the shipped #42i card injected with Mac rows. Sample data: version, chords and permission states; /Users paths masked.";
  for (const theme of ["light", "dark"]) {
    for (const vp of ["desktop", "phone"]) {
      const { ctx, p } = await open(b, theme, vp, "#/system");
      await mask(p);
      const full = vp === "phone";
      const cur = (await p.screenshot({ fullPage: full })).toString("base64");
      await p.screenshot({ path: path.join(OUT, "raw", `55e-cur-${vp}-${theme}.png`), fullPage: full });
      await inject(p, "55e-mac-dictation-card.js", { state: "ready" });
      await mask(p);
      const nw = (await p.screenshot({ fullPage: full })).toString("base64");
      await p.screenshot({ path: path.join(OUT, "raw", `55e-new-${vp}-${theme}.png`), fullPage: full });
      const tag = vp === "desktop" ? "2560×1440" : "390×844 (full page)";
      await pair(b, `55e-card-${vp}-${theme}.png`, cur, nw, {
        title: `55e · Dictation card on macOS · ${tag} · ${theme}`, note: NOTE_D, theme,
        ll: "CURRENT · real app (no card on a Mac)", rl: "NEW · injected on the real page",
        w: vp === "desktop" ? 2400 : 1100, dsf: vp === "desktop" ? 1 : 2,
      });
      if (vp === "desktop") {
        // 2× zoom on the part that changes: from the tab strip to the Containers card.
        const box = await p.evaluate(() => { const r = document.getElementById("dict-card").getBoundingClientRect(); return { y: r.y, h: r.height }; });
        const clip = { x: 236, y: 56, width: 2324, height: Math.min(1440 - 56, box.y + box.h - 56 + 60) };
        const nz = (await p.screenshot({ clip })).toString("base64");
        await p.evaluate(() => document.getElementById("dict-card").remove());
        const cz = (await p.screenshot({ clip })).toString("base64");
        await pair(b, `55e-card-zoom-${theme}.png`, cz, nz, {
          title: `55e · Dictation card on macOS · 2× zoom · ${theme}`, note: NOTE_D, theme,
          ll: "CURRENT · real app", rl: "NEW · ready, Accessibility not allowed [sample]", stack: true, dsf: 2, w: 2372,
        });
        if (theme === "light") {
          await inject(p, "55e-mac-dictation-card.js", { state: "notset" });
          const ns = (await p.screenshot({ clip })).toString("base64");
          await pair(b, `55e-card-notset-light.png`, cz, ns, {
            title: "55e · Dictation card on macOS · not set up · 2× zoom", note: NOTE_D, theme,
            ll: "CURRENT · real app", rl: "NEW · not set up, plan expanded", stack: true, dsf: 2, w: 2372,
          });
        }
      }
      await ctx.close();
    }
  }
}

(async () => {
  const b = await chromium.launch();
  if (ONLY !== "live") await sheet(b);
  if (ONLY !== "sheet") await live(b);
  await b.close();
})();
