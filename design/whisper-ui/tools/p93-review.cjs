/**
 * #93 Cohere Transcribe 2 — review captures. READ-ONLY against the live app (APP_URL, default host.docker.internal:8010):
 * p52-lib's guard aborts every non-GET and stubs /api/providers/*. The only click is Options (local UI). NEW =
 * changes/93-cohere.js injected. Download figures are [sample]; the Model list is drawn open (a native list can't be shot).
 *   tools/run.sh p93-review.cjs     → 2560×1440 and 390×844, 2×, light + dark; ONLY=93-1,93-3 for some
 */
const { chromium, fs, path, ROOT, VP, wait, guard } = require("./p52-lib.cjs");
const APP = process.env.APP_URL || "http://host.docker.internal:8010";
const OUT = path.join(ROOT, "review-out/p93-cohere");
fs.mkdirSync(OUT, { recursive: true });
const JS = fs.readFileSync(path.join(ROOT, "changes/93-cohere.js"), "utf8");
const ONLY = (process.env.ONLY || "").split(",").filter(Boolean);
const M = "#/system?tab=models", T = "#/";
const SAMPLE = "real app, read-only · [sample] download figures · the Model list is drawn open (native lists can't be captured)";

const CH = [
  { id: "93-1", slug: "models-row", hash: M, sides: ["cur", "m-absent"], crop: "models", t: "System → Models · new row Cohere Transcribe 2 (worker lists it, not downloaded)", labels: ["CURRENT · real Models list", "NEW · row after Parakeet v2 · not in the Final / Live radios"] },
  { id: "93-1S", slug: "models-states", hash: M, sides: ["m-dl", "m-inst"], crop: "models", t: "System → Models · the row's other states (existing ModelRow states)", labels: ["NEW · downloading [sample]", "NEW · installed"] },
  { id: "93-2", slug: "picker-list", hash: T, opts: true, sides: ["p-menu-cur", "p-menu-new", "p-menu-nodl"], crop: "picker", t: "Transcribe → Options · Model list", labels: ["CURRENT · real options", "NEW · installed", "NEW · not downloaded (greyed)"] },
  { id: "93-3", slug: "picker-picked", hash: T, opts: true, sides: ["cur", "p-picked"], crop: "picker", t: "Transcribe → Options · Cohere picked", labels: ["CURRENT · real (Default)", "NEW · picked + the existing “Dictionary not used” note"] },
];
const want = (id) => !ONLY.length || ONLY.includes(id);

async function open(b, theme, vp, c, st) {
  const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, colorScheme: theme });
  await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch {} }, theme);
  await guard(ctx);
  const p = await ctx.newPage();
  await p.goto(APP + "/" + c.hash, { waitUntil: "load", timeout: 30000 });
  await wait(p, 2800);
  if (c.opts) {
    await p.getByRole("button", { name: "Options", exact: true }).first().click().catch(() => console.log("!! no Options"));
    await wait(p, 800);
  }
  if (st !== "cur") {
    await p.evaluate((s) => { window.__S52 = { state: s }; window.__S52_APPLIED = false; }, st);
    await p.addScriptTag({ content: JS });
    await p.waitForFunction(() => window.__S52_APPLIED === true, null, { timeout: 10000 }).catch(() => console.log("!! inject", st));
  }
  await wait(p, 400);
  return { ctx, p };
}

async function rect(p, kind) {
  return p.evaluate((kind) => {
    document.querySelectorAll("body *").forEach((h) => { if (getComputedStyle(h).position === "sticky") h.style.position = "static"; });
    let els;
    if (kind === "models") els = [document.querySelector(".models ul.mlist"), document.querySelector(".models fieldset.mdef:last-of-type")];
    else {
      const s = [...document.querySelectorAll("label.wsel")].find((l) => /Model/.test(l.querySelector(".lab")?.textContent || ""));
      const ctl = s?.closest(".ctl2");
      els = [ctl, s?.querySelector(".p93-menu"), ...document.querySelectorAll(".p57-note")];
    }
    els = els.filter(Boolean);
    if (!els.length) return null;
    els[0].scrollIntoView({ block: "start" });
    window.scrollBy(0, -70);
    const rs = els.map((e) => e.getBoundingClientRect()).filter((r) => r.height > 0);
    const x = Math.min(...rs.map((r) => r.x)), y = Math.min(...rs.map((r) => r.y));
    const r = Math.max(...rs.map((r) => r.right)), bt = Math.max(...rs.map((r) => r.bottom));
    return { x: Math.max(0, x - 12), y: Math.max(0, y - 12), w: r - x + 24, h: bt - y + 24 };
  }, kind);
}
async function crop(p, kind, vp) {
  const width = VP[vp].width;
  let r = await rect(p, kind);
  if (!r) { console.log("!! no crop", kind); return (await p.screenshot()).toString("base64"); }
  if (r.y + r.h > VP[vp].height) {
    await p.setViewportSize({ width, height: Math.ceil(r.y + r.h + 80) });
    await wait(p, 400);
    r = await rect(p, kind);
  }
  return (await p.screenshot({ clip: { x: r.x, y: r.y, width: Math.min(r.w, width - r.x), height: r.h } })).toString("base64");
}

/** WCAG contrast of the new/greyed text against its painted background. */
async function contrast(p) {
  return p.evaluate(() => {
    const rgb = (s) => (s.match(/[\d.]+/g) || []).map(Number);
    const lum = ([r, g, b]) => { const f = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; }; return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b); };
    const bg = (e) => { for (; e; e = e.parentElement) { const c = rgb(getComputedStyle(e).backgroundColor); if (c.length === 3 || (c.length === 4 && c[3] > 0.5)) return c.slice(0, 3); } return [255, 255, 255]; };
    const sels = ['[data-p93] .mnm', '[data-p93] code', '[data-p93] .mspd', '[data-p93] .p57-lic', '[data-p93] .wsdot', '[data-p93] .mdt', '.p93-menu .g', '.p93-menu .o.new', '.p93-menu .o.off', '#p57-nn'];
    return sels.map((s) => { const e = document.querySelector(s); if (!e) return null; const a = lum(rgb(getComputedStyle(e).color)), b = lum(bg(e)); return `${s} ${((Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05)).toFixed(2)}`; }).filter(Boolean);
  });
}

async function compose(b, out, panels, { title, theme, desktop }) {
  const w = desktop ? 2560 : panels.length > 2 ? 1200 : 800;
  const p = await b.newPage({ viewport: { width: w, height: 800 }, deviceScaleFactor: 2 });
  const bg = theme === "dark" ? "#05080d" : "#0f172a";
  const cols = panels.map(([lab, img], i) => `<div style="flex:1;min-width:0;width:100%"><div style="margin-bottom:8px;${i ? "color:#93c5fd" : ""}">${lab}</div><img style="width:100%;border-radius:6px;border:1px solid #334155;display:block" src="data:image/png;base64,${img}"></div>`).join("");
  await p.setContent(`<body style="margin:0;background:${bg};font:600 ${desktop ? 20 : 13}px system-ui;color:#fff;padding:${desktop ? 20 : 12}px">
    <div style="font-size:${desktop ? 24 : 15}px;margin-bottom:4px">${title}</div>
    <div style="font:400 ${desktop ? 15 : 11}px system-ui;color:#cbd5e1;margin-bottom:12px">${theme} · ${SAMPLE}</div>
    <div style="display:flex;gap:${desktop ? 26 : 14}px;align-items:flex-start;${desktop ? "flex-direction:column" : ""}">${cols}</div></body>`);
  await wait(p, 300);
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
      const imgs = [];
      for (const s of c.sides) {
        const x = await open(b, theme, vp, c, s);
        if (s !== "cur") meta.push({ id: c.id, s, vp, theme, overflow: await x.p.evaluate(() => document.documentElement.scrollWidth - innerWidth), contrast: await contrast(x.p) });
        imgs.push(await crop(x.p, c.crop, vp));
        await x.ctx.close();
      }
      const tag = vp === "desktop" ? "2560×1440, 2×" : "390×844, 2×";
      await compose(b, `${c.id}-${c.slug}-${vp}-${theme}.png`, imgs.map((im, i) => [c.labels[i], im]), { title: `${c.id} · ${c.t} · ${tag} · ${theme}`, theme, desktop: vp === "desktop" });
    }
  }
  fs.writeFileSync(path.join(OUT, "checks.json"), JSON.stringify(meta, null, 1));
  console.log(JSON.stringify(meta.map((m) => [m.id, m.s, m.vp, m.theme, m.overflow, m.contrast.join(" | ")])));
  await b.close();
})();
