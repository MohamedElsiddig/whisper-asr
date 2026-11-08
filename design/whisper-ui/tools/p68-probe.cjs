/** #68 probe: current Models block + HA card (Assist AR form open), light desktop; dumps markup to review-out/p68-arabic-dialect/probe. */
const { chromium, fs, path, ROOT, wait, freeze, openPage } = require("./p68-lib.cjs");
const OUT = path.join(ROOT, "review-out/p68-arabic-dialect/probe");
fs.mkdirSync(OUT, { recursive: true });
(async () => {
  const b = await chromium.launch();
  await freeze(b);
  const vp = process.env.VPN || "desktop";
  let { ctx, p } = await openPage(b, "light", vp, "#/system?tab=workers");
  const m = p.locator(".models").first();
  await m.scrollIntoViewIfNeeded();
  await m.screenshot({ path: path.join(OUT, `models-${vp}.png`) });
  fs.writeFileSync(path.join(OUT, "models.html"), await m.evaluate((e) => e.outerHTML));
  await ctx.close();
  ({ ctx, p } = await openPage(b, "light", vp, "#/system?tab=connections"));
  const card = p.locator("#ha-card");
  await card.scrollIntoViewIfNeeded();
  await card.screenshot({ path: path.join(OUT, `ha-${vp}.png`) });
  fs.writeFileSync(path.join(OUT, "ha.html"), await card.evaluate((e) => e.outerHTML));
  await p.locator('button[aria-label="Edit Assist AR"]').click();
  await wait(p, 800);
  const f = p.locator(".ha-form");
  await f.screenshot({ path: path.join(OUT, `ha-form-${vp}.png`) });
  fs.writeFileSync(path.join(OUT, "ha-form.html"), await f.evaluate((e) => e.outerHTML));
  await ctx.close();
  await b.close();
  console.log("ok");
})();
