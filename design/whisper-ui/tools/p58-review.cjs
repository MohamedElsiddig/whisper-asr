/**
 * #58 Dictation clean-up + GPU sharing — review captures (design only, READ-ONLY against the live app).
 *   tools/run.sh p58-review.cjs        → sheet sections 58a–58d + 58e / 58f CURRENT vs NEW on the real app
 *   ONLY=sheet | ONLY=live             → one half
 * Live half uses p52-lib's guard: every non-GET request is aborted, /api/providers/{id}/models and /test are stubbed.
 * No job ids are needed (System page only); /Users/<name> paths are masked before any capture.
 */
const { chromium, fs, path, ROOT, wait, open, inject } = require("./p52-lib.cjs");
const OUT = path.join(ROOT, "review-out/p58-dictation-cleanup");
fs.mkdirSync(path.join(OUT, "raw"), { recursive: true });
const ONLY = process.env.ONLY || "";
const SHEET = "file://" + path.join(ROOT, "mockups/p58-dictation-cleanup.html");

const mask = (p) => p.evaluate(() => {
  const re = /\/Users\/[^/\s"']+/g;
  const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let n; (n = w.nextNode());) if (re.test(n.nodeValue)) n.nodeValue = n.nodeValue.replace(re, "/Users/<name>");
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
  for (const theme of ["light", "dark"]) {
    for (const [dsf, shots] of [
      [2, [["#s58a", "58a-mac-settings"], ["#s58b", "58b-mac-pill"], ["#s58c", "58c-gtk-settings"], ["#s58d", "58d-gtk-pill"]]],
      [4, [["#a-crop", "58a-crop-new"], ["#c-crop", "58c-crop-new"]]],
    ]) {
      const ctx = await b.newContext({ viewport: { width: 1820, height: 1200 }, deviceScaleFactor: dsf, colorScheme: theme });
      const p = await ctx.newPage();
      await p.goto(SHEET + "?theme=" + theme, { waitUntil: "load" });
      await p.evaluate(() => document.fonts.ready);
      await wait(p, 500);
      for (const [sel, name] of shots) {
        await p.locator(sel).first().screenshot({ path: path.join(OUT, `${name}-${theme}.png`) });
        console.log("wrote", `${name}-${theme}.png`);
      }
      await ctx.close();
    }
  }
}

const clipOf = (p, sel, pad = 24) => p.evaluate(([s, pd]) => {
  const r = document.querySelector(s).getBoundingClientRect();
  return { x: Math.max(0, r.x - pd), y: Math.max(0, r.y + window.scrollY - pd), width: r.width + pd * 2, height: r.height + pd * 2 };
}, [sel, pad]);

async function live(b) {
  const NE = "System → Wording on the owner's Mac, real app, read-only (non-GET aborted). NEW = the 58e block injected in place of the switch. "
    + "The model id and the migrated choice come from the live card; sizes, free memory, swaps and laptop rows are [sample].";
  const NF = "System → This machine, real app, read-only. The Mac Dictation card is approved (55e) but not built, so BOTH sides inject 55e; "
    + "NEW adds only the Clean up row. Version, chords, permissions, style and seconds are [sample]; /Users paths masked.";
  for (const theme of ["light", "dark"]) {
    for (const vp of ["desktop", "phone"]) {
      const full = vp === "phone";
      const tag = vp === "desktop" ? "2560×1440" : "390×844 (full page)";
      const pw = vp === "desktop" ? { w: 2400, dsf: 1 } : { w: 1100, dsf: 2 };
      // ---- 58e
      {
        const { ctx, p } = await open(b, theme, vp, "#/system?tab=text");
        await mask(p);
        const cur = (await p.screenshot({ fullPage: full })).toString("base64");
        const zc = await clipOf(p, "#tmcard");
        const cz = (await p.screenshot({ clip: zc, fullPage: full })).toString("base64");
        await inject(p, "58e-gpu-sharing.js", { state: "migrated" });
        const nw = (await p.screenshot({ fullPage: full })).toString("base64");
        await pair(b, `58e-wording-${vp}-${theme}.png`, cur, nw, { title: `58e · GPU sharing in System → Wording · ${tag} · ${theme}`, note: NE, theme, ll: "CURRENT · real app", rl: "NEW · injected on the real page", ...pw });
        const zn = await clipOf(p, "#tmcard");
        const nz = (await p.screenshot({ clip: zn, fullPage: full })).toString("base64");
        await pair(b, `58e-wording-zoom-${vp}-${theme}.png`, cz, nz, { title: `58e · Text model card · 2× zoom · ${vp} · ${theme}`, note: NE, theme, ll: "CURRENT · real app", rl: "NEW · migrated from the live switch", stack: vp === "desktop", dsf: 2, w: vp === "desktop" ? 1300 : 900 });
        if (vp === "desktop") {
          const shot = async (state) => { await inject(p, "58e-gpu-sharing.js", { state }); return (await p.screenshot({ clip: await clipOf(p, "#tmcard") })).toString("base64"); };
          const sets = [["a", "smart", "Smart [sample] — the recommended default", "force", "Force unload pressed while answering (reused 56d4)"],
                        ["b", "other", "Worker and LM Studio on different machines", "laptop8", "8 GB laptop card: swaps + the 2B hint [sample]"],
                        ["c", "unknown", "Free memory unknown on this worker", "smart", "Smart (for comparison)"]];
          for (const [k, s1, l1, s2, l2] of sets) {
            const x = await shot(s1); const y = await shot(s2);
            await pair(b, `58e-states-${k}-${theme}.png`, x, y, { title: `58e · GPU sharing states (${k}) · 2× · ${theme}`, note: NE, theme, ll: "NEW · " + l1, rl: "NEW · " + l2, stack: true, dsf: 2, w: 1300 });
          }
        }
        await ctx.close();
      }
      // ---- 58f
      {
        const { ctx, p } = await open(b, theme, vp, "#/system");
        await inject(p, "55e-mac-dictation-card.js", { state: "ready" });
        await mask(p);
        const cur = (await p.screenshot({ fullPage: full })).toString("base64");
        const cz = (await p.screenshot({ clip: await clipOf(p, "#dict-card"), fullPage: full })).toString("base64");
        await inject(p, "58f-dictation-cleanup-line.js", { cleanup: "on" });
        await mask(p);
        const nw = (await p.screenshot({ fullPage: full })).toString("base64");
        await pair(b, `58f-card-${vp}-${theme}.png`, cur, nw, { title: `58f · Dictation card · Clean up row · ${tag} · ${theme}`, note: NF, theme, ll: "CURRENT · real app + approved 55e (injected)", rl: "NEW · + Clean up row", ...pw });
        const nz = (await p.screenshot({ clip: await clipOf(p, "#dict-card"), fullPage: full })).toString("base64");
        await pair(b, `58f-card-zoom-${vp}-${theme}.png`, cz, nz, { title: `58f · Dictation card · 2× zoom · ${vp} · ${theme}`, note: NF, theme, ll: "CURRENT · approved 55e", rl: "NEW · Clean up: On · Light [sample]", stack: vp === "desktop", dsf: 2, w: vp === "desktop" ? 1300 : 900 });
        if (theme === "light" && vp === "desktop") {
          const shots = [];
          for (const c of ["off", "nomodel", "cloud"]) {
            await inject(p, "55e-mac-dictation-card.js", { state: "ready" });
            await inject(p, "58f-dictation-cleanup-line.js", { cleanup: c });
            await mask(p);
            shots.push((await p.screenshot({ clip: await clipOf(p, "#dict-card") })).toString("base64"));
          }
          await pair(b, `58f-states-zoom-light.png`, shots[0], shots[1], { title: "58f · Clean up row · other states · 2× zoom", note: NF, theme, ll: "NEW · Clean up off (the default)", rl: "NEW · no text model set up", stack: true, dsf: 2, w: 1300 });
          await pair(b, `58f-states-cloud-light.png`, shots[1], shots[2], { title: "58f · Clean up row · cloud source refused · 2× zoom", note: NF, theme, ll: "NEW · no text model", rl: "NEW · Wording uses a cloud model", stack: true, dsf: 2, w: 1300 });
        }
        await ctx.close();
      }
    }
  }
}

(async () => {
  const b = await chromium.launch();
  if (ONLY !== "live") await sheet(b);
  if (ONLY !== "sheet") await live(b);
  await b.close();
})();
