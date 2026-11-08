/**
 * #68 Arabic dialect model — review captures (spec mockups/p68-arabic-dialect.md). READ-ONLY against the live app
 * (APP_URL, default host.docker.internal:8010): p68-lib serves a frozen, sanitised /api/wyoming ([sample] addresses
 * and Last requests, never the owner's commands), p52-lib's guard aborts every non-GET and stubs /api/providers/*.
 * The only clicks are Edit and Details (local UI; nothing is saved). NEW = changes/68-arabic-dialect.js injected.
 *   tools/run.sh p68-review.cjs            → every change: 2560×1440 and 390×844, 2×, light + dark
 *   ONLY=68a1,68b3                          → some
 * Sheets are true 2×: desktop composed at 5120 px wide, phone at 1600 px (2400 px with three panels).
 */
const { chromium, fs, path, ROOT, VP, wait, freeze, openPage, maskIps } = require("./p68-lib.cjs");
const OUT = path.join(ROOT, "review-out/p68-arabic-dialect");
fs.mkdirSync(OUT, { recursive: true });
const JS = fs.readFileSync(path.join(ROOT, "changes/68-arabic-dialect.js"), "utf8");
const ONLY = (process.env.ONLY || "").split(",").filter(Boolean);
const M = "#/system?tab=workers", C = "#/system?tab=connections";
const SAMPLE = "[sample] listener addresses, Last requests, download figures and errors — nothing is saved (read-only, non-GET aborted).";

const CH = [
  { id: "68a1", slug: "models-row", hash: M, L: "cur", R: "a-absent", crop: "models", t: "System → Models · a fourth row: Whisper Turbo · Arabic dialects (not downloaded)", ll: "CURRENT · real Models block", rl: "NEW · Arabic only chip, 3.2 GB download · 1.6 GB on disk, About line, Download" },
  { id: "68a2", slug: "models-states", hash: M, L: "a-absent", R: "a-states", crop: "models", t: "System → Models · the row's other states", ll: "BASE · 68a1 (not downloaded)", rl: "NEW · downloading · converting (new) · ready · in VRAM · failed · conversion failed · checksum mismatch" },
  { id: "68b1", slug: "form-assist-ar", hash: C, pre: "edit:Assist AR", L: "cur", R: "b-form", crop: "form", t: "Edit listener · Assist AR · the fourth engine card", ll: "CURRENT · real form (Large-v3)", rl: "NEW · Turbo · Arabic dialects picked · Large-v3 reworded · Dictionary off with the reason" },
  { id: "68b2", slug: "form-assist-en", hash: C, pre: "edit:Assist EN", L: "cur", R: "b-form-en", crop: "form", t: "Edit listener · an English listener", ll: "CURRENT · real form", rl: "NEW · the card is disabled: “Arabic only”, like Parakeet for Arabic" },
  { id: "68b3", slug: "switched-note", hash: C, L: "cur", R: "b-note-A", R2: "b-note-B", crop: "table", t: "Listeners · Assist AR was switched automatically — how the card says so", ll: "CURRENT · real listeners", rl: "A (recommended) · one-time note, Got it", rl2: "B · no note, a quiet line in the Engine cell" },
  { id: "68b4", slug: "not-downloaded", hash: C, L: "cur", R: "b-miss-A", R2: "b-miss-B", crop: "table", t: "Listeners · the model isn't downloaded yet", ll: "CURRENT · real listeners", rl: "A (recommended) · switched now, Large-v3 answers until it's downloaded", rl2: "B · stays on Large-v3, switches by itself after the download" },
  { id: "68b5", slug: "form-not-downloaded", hash: C, pre: "edit:Assist AR", L: "b-form", R: "b-form-dl", crop: "form", t: "Edit listener · picked but not downloaded", ll: "BASE · 68b1 (downloaded)", rl: "NEW · amber card text + “Download in Models”, savable" },
  { id: "68c", slug: "recent-hint", hash: C, pre: "details:Assist AR", L: "cur", R: "c-hint", crop: "table", t: "Details → Last requests · Home Assistant's language hint differed", ll: "CURRENT · real Details (sample requests)", rl: "NEW · “Home Assistant asked for English · answered in Arabic”" },
];
const want = (id) => !ONLY.length || ONLY.some((o) => id === o || id.startsWith(o));

async function state(b, theme, vp, c, st) {
  const x = await openPage(b, theme, vp, c.hash);
  const p = x.p;
  if (c.pre?.startsWith("edit:")) {
    await p.click(`button[aria-label="Edit ${c.pre.slice(5)}"]`).catch(() => console.log("!! no edit", c.pre));
    await wait(p, 900);
  }
  if (c.pre?.startsWith("details:")) {
    await p.click(`button[aria-label="Details for ${c.pre.slice(8)}"]`).catch(() => console.log("!! no details", c.pre));
    await wait(p, 700);
  }
  await maskIps(p);
  if (st !== "cur") {
    await p.evaluate((s) => { window.__S52 = { state: s }; window.__S52_APPLIED = false; }, st);
    await p.addScriptTag({ content: JS });
    await p.waitForFunction(() => window.__S52_APPLIED === true, null, { timeout: 10000 }).catch(() => console.log("!! inject", st));
  }
  await wait(p, 400);
  return x;
}

async function rect(p, kind) {
  return p.evaluate((kind) => {
    let top, bot;
    if (kind === "models") {
      top = document.querySelector(".models");
      bot = document.querySelector(".models > p.cl-mnote") || [...document.querySelectorAll(".models > p.mnote")].pop();
    } else if (kind === "form") {
      top = document.querySelector(".ha-form");
      bot = top && top.querySelector(".ha-checks");
    } else {
      top = document.querySelector("#ha-card .tw");
      bot = top;
    }
    if (!top) return null;
    // sticky bars (top bar, System tabs) would sit over the crop: make them static for the capture
    document.querySelectorAll("body *").forEach((h) => { const cs = getComputedStyle(h); if (cs.position === "sticky") h.style.position = "static"; });
    top.scrollIntoView({ block: "start" });
    let hdr = 0;
    document.querySelectorAll("body *").forEach((h) => { const cs = getComputedStyle(h); if (cs.position !== "sticky" && cs.position !== "fixed") return; const q = h.getBoundingClientRect(); if (q.height > 0 && q.top < 260 && q.bottom < 400 && q.width > innerWidth / 3) hdr = Math.max(hdr, q.bottom); });
    if (top.getBoundingClientRect().top < hdr + 8) window.scrollBy(0, top.getBoundingClientRect().top - hdr - 12);
    const r = top.getBoundingClientRect(), q = (bot || top).getBoundingClientRect();
    return { x: Math.max(0, r.x - 8), y: Math.max(0, r.y - 8), w: r.width + 16, h: q.bottom - r.y + 16 };
  }, kind);
}
async function crop(p, c, vp) {
  const width = VP[vp].width;
  let r = await rect(p, c.crop);
  if (!r) { console.log("!! no crop", c.id); return (await p.screenshot()).toString("base64"); }
  if (r.y + r.h > VP[vp].height) {
    await p.setViewportSize({ width, height: Math.ceil(r.y + r.h + 60) });
    await wait(p, 400);
    r = await rect(p, c.crop);
  }
  return (await p.screenshot({ clip: { x: r.x, y: r.y, width: Math.min(r.w, width - r.x), height: r.h } })).toString("base64");
}

async function compose(b, out, panels, { title, note, theme, stack, w }) {
  const p = await b.newPage({ viewport: { width: w, height: 800 }, deviceScaleFactor: 2 });
  const bg = theme === "dark" ? "#05080d" : "#0f172a";
  const cols = panels.map(([lab, img], i) => `<div style="flex:1;min-width:0;width:100%"><div style="margin-bottom:8px;${i ? "color:#93c5fd" : ""}">${lab}</div><img style="width:100%;border-radius:6px;border:1px solid #334155;display:block" src="data:image/png;base64,${img}"></div>`).join("");
  await p.setContent(`<body style="margin:0;background:${bg};font:600 ${stack ? 20 : 13}px system-ui;color:#fff;padding:${stack ? 20 : 12}px">
    <div style="font-size:${stack ? 24 : 15}px;margin-bottom:4px">${title}</div>
    <div style="font:400 ${stack ? 15 : 11}px system-ui;color:#cbd5e1;margin-bottom:12px">${note}</div>
    <div style="display:flex;gap:${stack ? 26 : 14}px;align-items:flex-start;${stack ? "flex-direction:column" : ""}">${cols}</div></body>`);
  await wait(p, 300);
  await p.screenshot({ path: path.join(OUT, out), fullPage: true });
  await p.close();
  console.log("wrote", out);
}

(async () => {
  const b = await chromium.launch();
  await freeze(b);
  const meta = [];
  for (const c of CH) {
    if (!want(c.id)) continue;
    for (const theme of ["light", "dark"]) for (const vp of ["desktop", "phone"]) {
      const tag = vp === "desktop" ? "2560×1440, 2×" : "390×844, 2×";
      const sides = [c.L, c.R].concat(c.R2 ? [c.R2] : []);
      const imgs = [];
      for (const s of sides) {
        const x = await state(b, theme, vp, c, s);
        imgs.push(await crop(x.p, c, vp));
        if (s !== "cur") meta.push({ id: c.id, s, vp, theme, overflow: await x.p.evaluate(() => document.documentElement.scrollWidth - innerWidth) });
        await x.ctx.close();
      }
      const labels = [c.ll, c.rl, c.rl2].filter(Boolean);
      await compose(b, `${c.id}-${c.slug}-${vp}-${theme}.png`, imgs.map((im, i) => [labels[i], im]), {
        title: `${c.id} · ${c.t} · ${tag} · ${theme}`, note: `${theme} · real app (built) · ${SAMPLE}`, theme,
        stack: vp === "desktop", w: vp === "desktop" ? 2560 : sides.length > 2 ? 1200 : 800,
      });
    }
  }
  fs.writeFileSync(path.join(OUT, "overflow.json"), JSON.stringify(meta, null, 1));
  console.log("overflow > 0:", JSON.stringify(meta.filter((m) => m.overflow > 0)));
  await b.close();
})();
