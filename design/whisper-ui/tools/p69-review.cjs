/**
 * #69 Live screen updates — review captures (spec mockups/p69-live-updates.md). FAKE DATA ONLY: p69-lib answers every
 * /api/* request from [sample] fixtures (the live app's API is never called; only its built bundle is loaded), aborts
 * every non-GET and stubs /api/providers/*. The only interactions are typing into a form and clicking Edit (local
 * React state; nothing is saved). NEW = changes/69-live-updates.js injected.
 *   tools/run.sh p69-review.cjs        → every change: 2560×1440 and 390×844, 2×, light + dark
 *   ONLY=69b1                           → some
 * Sheets are true 2×: desktop composed at 5120 px wide; phone at 1600 px (2400 px for three or more panels).
 */
const { chromium, fs, path, ROOT, VP, wait, openPage, HEALTH } = require("./p69-lib.cjs");
const OUT = path.join(ROOT, "review-out/p69-live-updates");
fs.mkdirSync(OUT, { recursive: true });
const JS = fs.readFileSync(path.join(ROOT, "changes/69-live-updates.js"), "utf8");
const ONLY = (process.env.ONLY || "").split(",").filter(Boolean);
const S = "#/system?tab=storage", W = "#/system?tab=machine";
const SAMPLE = "[sample] data only — every API answer is a fixture (the live app's data is never read), nothing is saved.";
const OFFLINE = { "/api/health": { ...HEALTH, status: "worker_offline", error: "worker_offline", worker: { ...HEALTH.worker, online: false, loaded_model: null } } };

const set = (s, lab, o = {}) => ({ s, lab, hash: S, pre: "dirty-settings", crop: "settings", ...o });
const wk = (s, lab, o = {}) => ({ s, lab, hash: W, pre: "dirty-worker", crop: "worker", ...o });
const top = (s, lab, o = {}) => ({ s, lab, hash: S, crop: "top", ...o });
const CH = [
  { id: "69a1", slug: "settings-note", t: "System → Storage & access → Settings · the form is being edited and the same settings changed elsewhere",
    P: [set("cur", "CURRENT · real card, your edits (Audio 14, Accurate) — nothing says the data changed"), set("a-settings", "NEW · “Changed elsewhere” note · Reload")] },
  { id: "69a2", slug: "worker-note", t: "System → Workers → Edit · the worker changed elsewhere while its form is open",
    P: [wk("cur", "CURRENT · real edit form, your edit (URL)"), wk("a-worker", "NEW · the same note inside the form")] },
  { id: "69a3", slug: "note-states", t: "69a · the other states of the note",
    P: [set("a-settings-clash", "NEW · you and the other change both edited Audio"), set("a-settings-done", "NEW · after Reload", { pre: null }), wk("a-worker-removed", "NEW · removed elsewhere: Save off, Close")] },
  { id: "69b1", slug: "dot-placement", t: "69b · where the live/offline indicator sits (all shown live)",
    P: [top("cur", "CURRENT · no indicator"), top("b-A-live", "A (recommended) · top bar, left of Healthy"), top("b-B-live", "B · sidebar Endpoint box (phone: no sidebar, so the top-bar chip)"), top("b-C-live", "C · joined to the Healthy pill")] },
  { id: "69b2", slug: "dot-states", t: "69b · option A, its states",
    P: [top("b-A-live", "Live"), top("b-A-rec", "Reconnecting… (desktop: Healthy turns grey “last known”; phone: the chip takes its place)"), top("b-A-off", "Offline"), top("b-A-auth", "Signed out (the existing Reload banner shows too)"),
        top("b-A-pop", "Offline · clicked / tapped: the details + Retry now", { tall: true }), top("b-A-long", "Longest: Worker offline + Reconnecting…", { extra: OFFLINE })] },
];
const want = (id) => !ONLY.length || ONLY.some((o) => id.startsWith(o));

async function state(b, theme, vp, c) {
  const x = await openPage(b, theme, vp, c.hash, c.extra);
  const p = x.p;
  if (c.pre === "dirty-settings") {
    await p.fill("#set-audio_retention_days", "14");
    await p.locator("button", { hasText: /^Accurate/ }).click();
  }
  if (c.pre === "dirty-worker") {
    await p.locator("button", { hasText: /^Edit$/ }).nth(1).click();
    await wait(p, 600);
    await p.fill("form.wform input[type=url]", "http://192.168.1.51:9001");
    await p.evaluate(() => document.activeElement?.blur());
  }
  if (c.s !== "cur") {
    await p.evaluate((s) => { window.__S52 = { state: s }; window.__S52_APPLIED = false; }, c.s);
    await p.addScriptTag({ content: JS });
    await p.waitForFunction(() => window.__S52_APPLIED === true, null, { timeout: 10000 }).catch(() => console.log("!! inject", c.s));
  }
  await wait(p, 350);
  return x;
}

async function rectOf(p, kind) {
  return p.evaluate((kind) => {
    document.querySelectorAll("body *").forEach((h) => { const cs = getComputedStyle(h); if (cs.position === "sticky") h.style.position = "static"; });
    let a, z;
    if (kind === "settings") { a = document.querySelector("#h-set").closest("section"); z = [...a.querySelectorAll("dd")].find((d) => /stays loaded/.test(d.textContent)) || a; }
    else { a = document.querySelector("li.editing") || document.querySelector("form.wform"); z = a; }
    a.scrollIntoView({ block: "start" });
    window.scrollBy(0, -10);
    const r = a.getBoundingClientRect(), q = z.getBoundingClientRect();
    return { x: Math.max(0, r.x - 8), y: Math.max(0, r.y - 8), w: r.width + 16, h: q.bottom - r.y + 16 };
  }, kind);
}
async function shot(p, clip) { return (await p.screenshot({ clip })).toString("base64"); }
async function crops(p, c, vp) {
  const W = VP[vp].width;
  if (c.crop === "top") {
    if (vp === "phone") return [await shot(p, { x: 0, y: 0, width: W, height: c.tall ? 330 : 130 })];
    const ep = await p.evaluate(() => { const r = document.querySelector(".endpoint").getBoundingClientRect(); return { x: 0, y: r.y - 12, width: 232, height: r.height + 24 }; });
    return [await shot(p, ep), await shot(p, { x: W - 980, y: 0, width: 980, height: c.tall ? 240 : 60 })];
  }
  let r = await rectOf(p, c.crop);
  if (r.y + r.h > VP[vp].height) { await p.setViewportSize({ width: W, height: Math.ceil(r.y + r.h + 80) }); await wait(p, 300); r = await rectOf(p, c.crop); }
  return [await shot(p, { x: r.x, y: r.y, width: Math.min(r.w, W - r.x), height: r.h })];
}

async function compose(b, out, panels, { title, note, theme, desktop, w }) {
  const p = await b.newPage({ viewport: { width: w, height: 800 }, deviceScaleFactor: 2 });
  const bg = theme === "dark" ? "#05080d" : "#0f172a";
  const fs_ = desktop ? 20 : 13;
  const cols = panels.map(([lab, imgs], i) => `<div style="min-width:0"><div style="margin-bottom:8px;${i ? "color:#93c5fd" : ""}">${lab}</div>
    <div style="display:flex;gap:16px;align-items:flex-start">${imgs.map((im, k) => `<img style="${desktop ? "" : "width:100%;"}${desktop && imgs.length > 1 && k === 0 ? "align-self:flex-end;" : ""}border-radius:6px;border:1px solid #334155;display:block" ${desktop ? `onload="this.style.width=this.naturalWidth/2+'px'"` : ""} src="data:image/png;base64,${im}">`).join("")}</div></div>`).join("");
  const grid = desktop ? "display:flex;flex-direction:column;gap:26px" : `display:grid;grid-template-columns:repeat(${Math.min(3, panels.length)},minmax(0,1fr));gap:14px;align-items:start`;
  await p.setContent(`<body style="margin:0;background:${bg};font:600 ${fs_}px system-ui;color:#fff;padding:${desktop ? 20 : 12}px">
    <div style="font-size:${desktop ? 24 : 15}px;margin-bottom:4px">${title}</div>
    <div style="font:400 ${desktop ? 15 : 11}px system-ui;color:#cbd5e1;margin-bottom:12px">${note}</div>
    <div style="${grid}">${cols}</div></body>`);
  await wait(p, 400);
  await p.screenshot({ path: path.join(OUT, out), fullPage: true });
  await p.close();
  console.log("wrote", out);
}

(async () => {
  const b = await chromium.launch();
  const meta = [];
  for (const c of CH) {
    if (!want(c.id)) continue;
    for (const theme of ["light", "dark"]) for (const vp of ["desktop", "phone"]) {
      const tag = vp === "desktop" ? "2560×1440, 2×" : "390×844, 2×";
      const panels = [];
      for (const pn of c.P) {
        const x = await state(b, theme, vp, pn);
        meta.push({ id: c.id, s: pn.s, vp, theme, overflow: await x.p.evaluate(() => document.documentElement.scrollWidth - innerWidth),
          topFits: await x.p.evaluate(() => { const t = document.querySelector(".top"); return t ? t.scrollWidth <= t.clientWidth : true; }) });
        panels.push([pn.lab, await crops(x.p, pn, vp)]);
        await x.ctx.close();
      }
      const w = vp === "desktop" ? 2560 : panels.length > 2 ? 1200 : 800;
      await compose(b, `${c.id}-${c.slug}-${vp}-${theme}.png`, panels, { title: `${c.id} · ${c.t} · ${tag} · ${theme}`, note: `${theme} · real app (built bundle) · ${SAMPLE}`, theme, desktop: vp === "desktop", w });
    }
  }
  fs.writeFileSync(path.join(OUT, "overflow.json"), JSON.stringify(meta, null, 1));
  console.log("problems:", JSON.stringify(meta.filter((m) => m.overflow > 0 || !m.topFits)));
  await b.close();
})();
