/**
 * #57 English fast engines — review captures (design only, READ-ONLY against the live app).
 *   tools/run.sh p57-review.cjs        → every change, light + dark: 2560×1440 (2×) full + zoom crop, 390×844 (2×) crop
 *   ONLY=57a,57c                       → just those ids (prefix match: 57a matches 57a, 57a2 …)
 * Reuses p52-lib's guard: every non-GET request is aborted, /api/providers/{id}/models and /test are stubbed.
 * Transcript lines and /Users/<name> paths are masked on BOTH sides. Parakeet / LFM3 data is [sample].
 */
const { chromium, fs, path, ROOT, wait, open } = require("./p52-lib.cjs");
const OUT = path.join(ROOT, "review-out/p57-english-engines");
fs.mkdirSync(path.join(OUT, "raw"), { recursive: true });
const JS = fs.readFileSync(path.join(ROOT, "changes/57-english-engines.js"), "utf8");
const ONLY = (process.env.ONLY || "").split(",").filter(Boolean);
const EN = process.env.EN_JOB || "<job-id>"; // a real English recording on the capturing machine (never committed)
const AR = process.env.AR_JOB || "<job-id>"; // a real Arabic recording on the capturing machine (never committed)

const W = "#/system?tab=workers", T = "#/", D = "#/system?tab=dictionary", H = "#/history";
const J = (id, tab) => `#/job/${id}${tab ? "?tab=" + tab : ""}`;
const S = "Parakeet v2 / LFM3-Audio rows, states and model values are [sample]; transcript text masked [sample]. Real app at :9000, read-only.";
const CH = [
  { id: "57a", slug: "model-rows-mac", hash: W, L: "cur", R: "rows", crop: ".models", t: "Workers & models · Parakeet v2 + LFM3-Audio rows (this Mac)", ll: "CURRENT · real app", rl: "NEW · two English-only rows: licence line, LM Studio-backed LFM3" },
  { id: "57a2", slug: "model-rows-laptop", hash: W, L: "rows-lx-cur", R: "rows-lx", crop: ".models", t: "Workers & models · laptop rows · Runs on CPU", ll: "CURRENT · laptop rows as shipped (31a/48), drawn on this page [sample]", rl: "NEW · Parakeet on the CPU (0.7 GB, no VRAM), LFM3 loaded in LM Studio" },
  { id: "57a3", slug: "model-rows-laptop-gpu", hash: W, L: "rows-lx", R: "rows-lx-gpu", crop: ".models", t: "Workers & models · laptop · Runs on GPU", ll: "BEFORE · Runs on CPU", rl: "NEW · Runs on GPU: 2.5 GB, about 3 GB VRAM, swaps with Large-v3" },
  { id: "57b", slug: "job-fallback", hash: J(AR), L: "cur", R: "fb-ar", crop: "section.card.job", maxH: 340, t: "Job page · fallback note (Arabic recording, asked for Parakeet)", ll: "CURRENT · real Arabic job", rl: "NEW · one line under the header says what ran and why" },
  { id: "57b2", slug: "job-fallback-lmstudio", hash: J(EN), L: "cur", R: "fb-lms", crop: "section.card.job", maxH: 340, t: "Job page · fallback note (asked for LFM3-Audio, LM Studio down)", ll: "CURRENT · real English job", rl: "NEW · same line, LM Studio reason" },
  { id: "57c", slug: "options-auto", hash: T, pre: "opts", L: "cur", R: "opts-auto", crop: ".newcard", maxH: 520, t: "Transcribe → Options · Parakeet picked, language Auto", ll: "CURRENT · real Options", rl: "NEW · Auto: English → Parakeet, anything else → Large-v3" },
  { id: "57c2", slug: "options-menu", hash: T, pre: "opts", L: "cur", R: "opts-menu", crop: ".newcard", maxH: 520, t: "Transcribe → Options · model picker", ll: "CURRENT · real Options", rl: "NEW · grouped picker: Any language / English only" },
  { id: "57c3", slug: "options-arabic", hash: T, pre: "opts", L: "opts-auto", R: "opts-ar", crop: ".newcard", maxH: 520, t: "Transcribe → Options · Parakeet picked, language Arabic", ll: "BEFORE · 57c (Auto)", rl: "NEW · Arabic uses Large-v3 — Parakeet is English only" },
  { id: "57d", slug: "fallback-picker", hash: W, L: "radios-cur", R: "radios", crop: ".models", t: "Workers & models · default radios + fallback model picker", ll: "BEFORE · 57a rows", rl: "NEW · Parakeet as a default + “Other languages use [Large-v3]”" },
  { id: "57e", slug: "compare-picker", hash: J(EN, "compare"), L: "cur", R: "cmp-en", crop: "section.card.job", maxH: 460, t: "Compare models · B picker (English recording)", ll: "CURRENT · real Compare tab (A/B flip)", rl: "NEW · Compare with [model ▾], any installed model except A" },
  { id: "57e2", slug: "compare-picker-arabic", hash: J(AR, "compare"), L: "cur", R: "cmp-ar", crop: "section.card.job", maxH: 460, t: "Compare models · B picker (Arabic recording)", ll: "CURRENT · real Compare tab", rl: "NEW · English-only models disabled, with the reason" },
  { id: "57f", slug: "live-auto", hash: T, pre: "live", L: "cur", R: "live-auto", crop: ".newcard", maxH: 560, t: "Live model · language Auto", ll: "CURRENT · real Live model control", rl: "NEW · Parakeet v2 shown, disabled: set the language to English" },
  { id: "57f2", slug: "live-english", hash: T, pre: "live", L: "live-auto", R: "live-en", crop: ".newcard", maxH: 560, t: "Live model · language English", ll: "BEFORE · 57f (Auto)", rl: "NEW · English: Parakeet v2 can run Live" },
  { id: "57g", slug: "dictionary-note", hash: D, L: "cur", R: "dict", crop: ".stpanel:not([hidden]) .card", t: "Dictionary card · one quiet note", ll: "CURRENT · real Dictionary card", rl: "NEW · which engines use the words" },
  { id: "57g2", slug: "dictionary-job", hash: J(EN), L: "job-pk-cur", R: "job-pk", crop: "section.card.job", maxH: 340, t: "Job page · Parakeet job · Dictionary not used", ll: "BEFORE · a Parakeet job, no note [sample model]", rl: "NEW · “Dictionary not used — Parakeet v2 can't take a word list.”" },
  { id: "57g3", slug: "dictionary-options", hash: T, pre: "opts", L: "opts-en", R: "opts-names", crop: ".newcard", maxH: 520, t: "Options · Parakeet + English · names field", ll: "BEFORE · Parakeet picked, English", rl: "NEW · names field read-only + why" },
  { id: "57h", slug: "errors-mac", hash: W, L: "rows", R: "err-mac", crop: ".models", t: "Error states · this Mac", ll: "BEFORE · 57a", rl: "NEW · add-on missing (copy command), LM Studio not running" },
  { id: "57h2", slug: "errors-laptop", hash: W, L: "rows-lx-gpu", R: "err-lx", crop: ".models", t: "Error states · laptop", ll: "BEFORE · 57a3 (GPU)", rl: "NEW · not enough VRAM → Run it on the CPU; LFM3 not loaded → Load" },
  { id: "57h3", slug: "errors-picker", hash: T, pre: "opts", L: "opts-menu", R: "opts-missing", crop: ".newcard", maxH: 520, t: "Error states · model picker", ll: "BEFORE · 57c2", rl: "NEW · not downloaded / LM Studio not running, greyed with the reason" },
  { id: "57i", slug: "history-model", hash: H, L: "cur", R: "hist", crop: "main .card", maxH: 520, t: "History · Model column + filter", ll: "CURRENT · real History", rl: "NEW · new model names, “fallback from …”, filter lists them [sample values]" },
];

const want = (id) => !ONLY.length || ONLY.some((o) => id === o || (id.startsWith(o) && /^\d*$/.test(id.slice(o.length))));

async function state(b, theme, vp, c, st) {
  const { ctx, p } = await open(b, theme, vp, c.hash);
  if (c.pre === "opts" || c.pre === "live") {
    await p.click(".optbtn").catch(() => {});
    await wait(p, 500);
    if (c.pre === "live") {
      await p.click("#nt-opts .lswitch").catch(() => console.log("!! no live switch"));
      await wait(p, 600);
    }
  }
  await p.evaluate((s) => { window.__S52 = { state: s }; window.__S52_APPLIED = false; }, st || "cur");
  await p.addScriptTag({ content: JS });
  await p.waitForFunction(() => window.__S52_APPLIED === true, null, { timeout: 10000 }).catch(() => console.log("!! inject", st));
  await wait(p, 350);
  return { ctx, p };
}

async function rect(p, c) {
  return p.evaluate(({ sel, maxH }) => {
    const e = document.querySelector(sel);
    if (!e) return null;
    e.scrollIntoView({ block: "start" });
    let r = e.getBoundingClientRect();
    let x0 = r.x, y0 = r.y, x1 = r.right, y1 = maxH ? Math.min(r.bottom, r.y + maxH) : r.bottom;
    document.querySelectorAll(".p57-menu").forEach((m) => { const q = m.getBoundingClientRect(); y1 = Math.max(y1, q.bottom + 8); x1 = Math.max(x1, q.right); });
    return { x: Math.max(0, x0 - 8), y: Math.max(0, y0 - 8), w: x1 - x0 + 16, h: y1 - y0 + 16 };
  }, { sel: c.crop, maxH: c.maxH || 0 });
}

async function crop(p, c, vp) {
  const base = vp === "desktop" ? 1440 : 844;
  const width = vp === "desktop" ? 2560 : 390;
  let r = await rect(p, c);
  if (!r) return (await p.screenshot()).toString("base64");
  if (r.y + r.h > base) { await p.setViewportSize({ width, height: Math.ceil(r.y + r.h + 20) }); await wait(p, 350); r = await rect(p, c); }
  const clip = { x: r.x, y: r.y, width: Math.min(r.w, width - r.x), height: r.h };
  return (await p.screenshot({ clip })).toString("base64");
}

async function pair(b, out, left, right, { title, note, ll, rl, w = 2400, theme, stack = false, dsf = 1 }) {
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

(async () => {
  const b = await chromium.launch();
  const meta = {};
  for (const c of CH) {
    if (!want(c.id)) continue;
    for (const theme of ["light", "dark"]) {
      const note = `${theme} · ${S}`;
      // desktop: full viewport + zoom crop
      const L = await state(b, theme, "desktop", c, c.L);
      const R = await state(b, theme, "desktop", c, c.R);
      const fl = (await L.p.screenshot()).toString("base64");
      const fr = (await R.p.screenshot()).toString("base64");
      await pair(b, `${c.id}-${c.slug}-desktop-${theme}.png`, fl, fr, { title: `${c.id} · ${c.t} · 2560×1440 · ${theme}`, note, ll: c.ll, rl: c.rl, theme });
      const zl = await crop(L.p, c, "desktop");
      const zr = await crop(R.p, c, "desktop");
      await L.ctx.close(); await R.ctx.close();
      await pair(b, `${c.id}-${c.slug}-zoom-${theme}.png`, zl, zr, { title: `${c.id} · ${c.t} · 2560×1440, 2× crop · ${theme}`, note, ll: c.ll, rl: c.rl, theme, stack: true, dsf: 2, w: 2372 });
      // phone 390×844: the same part of the page
      const pl = await state(b, theme, "phone", c, c.L);
      const pr = await state(b, theme, "phone", c, c.R);
      const sheet = async (x) => {
        if (c.pre) await x.p.evaluate(() => { const s = document.querySelector(".optsheet .p57-note, .optsheet .p57-menu, .optsheet [aria-labelledby=opt-lmodel], .optsheet .wsel"); s && s.scrollIntoView({ block: "center" }); });
        await wait(x.p, 250);
        return c.pre ? (await x.p.screenshot()).toString("base64") : crop(x.p, c, "phone");
      };
      const ql = await sheet(pl), qr = await sheet(pr);
      if (theme === "light") meta[c.id] = await pr.p.evaluate(() => ({ scrollW: document.documentElement.scrollWidth, vw: innerWidth }));
      await pl.ctx.close(); await pr.ctx.close();
      await pair(b, `${c.id}-${c.slug}-phone-${theme}.png`, ql, qr, { title: `${c.id} · ${c.t} · 390×844 · ${theme}`, note, ll: c.ll, rl: c.rl, theme, w: 1100, dsf: 2 });
    }
  }
  fs.writeFileSync(path.join(OUT, "raw/measure.json"), JSON.stringify(meta, null, 1));
  await b.close();
})();
