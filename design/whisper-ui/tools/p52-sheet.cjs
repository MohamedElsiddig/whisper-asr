/**
 * #52 — sheet captures + dark/light contrast probe (design only, read-only).
 *   JOB=<job-id> design/whisper-ui/tools/run.sh p52-sheet.cjs
 * 1) mockups/p52-structure.html → 52a-map-*.png (the map IS the CURRENT | NEW pair) + sheet-*.png
 * 2) contrast of small text on the real console in light + dark → contrast.json
 */
const { chromium, fs, path, OUT, ROOT, VP, open, wait } = require("./p52-lib.cjs");
const JOB = process.env.JOB || "";
(async () => {
  const b = await chromium.launch();
  const file = "file://" + path.join(ROOT, "mockups/p52-structure.html");
  for (const t of ["light", "dark"]) for (const vp of ["desktop", "phone"]) {
    const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2 });
    const p = await ctx.newPage();
    await p.goto(file + "?theme=" + t); await wait(p, 400);
    await (await p.$("#s52a")).screenshot({ path: path.join(OUT, `52a-map-${vp}-${t}.png`) });
    await p.screenshot({ path: path.join(OUT, `sheet-${vp}-${t}.png`), fullPage: true });
    console.log("sheet", vp, t, "scrollW", await p.evaluate(() => document.documentElement.scrollWidth));
    await ctx.close();
  }
  const res = {};
  for (const t of ["light", "dark"]) for (const [n, h] of [["transcribe", "#/"], ["history", "#/history"], ["search", "#/search"], ["job", `#/job/${JOB}`], ["cleanup", `#/cleanup/${JOB}`]]) {
    const { ctx, p } = await open(b, t, "desktop", h);
    res[`${n}-${t}`] = await p.evaluate(() => {
      const lum = (c) => { const m = c.match(/[\d.]+/g).map(Number); const [r, g, bb] = m.slice(0, 3).map((v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; }); return 0.2126 * r + 0.7152 * g + 0.0722 * bb; };
      const bg = (el) => { while (el) { const c = getComputedStyle(el).backgroundColor; const a = c.match(/[\d.]+/g); if (a && (a.length < 4 || +a[3] > 0.5)) return c; el = el.parentElement; } return "rgb(255,255,255)"; };
      const out = []; const seen = new Set();
      document.querySelectorAll(".crumb, .ch .note, th, td.mono, td.muted, .lab, .micro, .ohint, .kpi .s, .runtime span, .dz p, .sempty p, .merr, .status, .ts, .spk, .htag, .note, small").forEach((el) => {
        if (!el.offsetWidth || !el.textContent.trim()) return;
        const s = getComputedStyle(el); const k = el.className + s.color; if (seen.has(k)) return; seen.add(k);
        const L1 = lum(s.color), L2 = lum(bg(el)); const cr = (Math.max(L1, L2) + 0.05) / (Math.min(L1, L2) + 0.05);
        out.push([el.tagName + "." + String(el.className).split(" ")[0], el.textContent.trim().slice(0, 24), s.fontSize, +cr.toFixed(2)]);
      });
      return out.sort((a, b) => a[3] - b[3]).slice(0, 8);
    });
    await ctx.close();
  }
  fs.writeFileSync(path.join(OUT, "contrast.json"), JSON.stringify(res, null, 1));
  for (const [k, v] of Object.entries(res)) console.log(k, JSON.stringify(v.slice(0, 3)));
  await b.close();
})();
