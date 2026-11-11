// P12 exploration · illustrative — CURRENT (GTK 3) | NEW (GTK 4 + libadwaita), one image per surface, light + dark, 2560×1440 @2×
// + one secondary 3-way overview (GTK 3 | GTK 4 | Qt 6 + Kirigami) from p12-kde-mini-app.html.
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const path = require("path");
const ids = { tray: "tray", pill: "pill", "settings-1": "settings-connection-shortcuts", "settings-2": "settings-language-cleanup",
  "settings-3": "settings-recording-paste-access", history: "history", assistant: "assistant-edit", pairing: "pairing" };
(async () => {
  const b = await chromium.launch();
  const ctx = await b.newContext({ viewport: { width: 2560, height: 1440 }, deviceScaleFactor: 2 });
  const only = process.env.ONLY;
  for (const theme of ["light", "dark"]) {
    const p = await ctx.newPage();
    await p.goto("file://" + path.resolve(__dirname, "../mockups/p12-gtk4-mini-app.html") + "?theme=" + theme, { waitUntil: "load" });
    await p.waitForTimeout(400);
    console.log(theme, "overflow", await p.evaluate(() => document.documentElement.scrollWidth - innerWidth));
    for (const [id, name] of Object.entries(ids)) {
      if (only && !only.split(",").includes(id)) continue;
      const out = path.resolve(__dirname, `../review-out/p12/mini-gtk4-${name}-${theme}.png`);
      await p.locator("#" + id).screenshot({ path: out });
      console.log(out);
    }
    await p.close();
  }
  if (!only) {
    const p = await ctx.newPage();
    await p.goto("file://" + path.resolve(__dirname, "../mockups/p12-kde-mini-app.html") + "?theme=light", { waitUntil: "load" });
    await p.waitForTimeout(400);
    const out = path.resolve(__dirname, "../review-out/p12/kde-overview-3way-settings-light.png");
    await p.locator("#settings-general").screenshot({ path: out });
    console.log(out);
  }
  await b.close();
})();
