/**
 * #67 Cloud transcription — review captures (spec mockups/p67-cloud.md). READ-ONLY against the live app (:9000):
 * p52-lib's guard aborts every non-GET request and stubs /api/providers/{id}/models and /test, so no key is ever used.
 * Cloud workers, keys, prices, costs and the failed/queued job states are [sample] (drawn by changes/67-cloud.js).
 * The job page uses the newest finished upload on the capturing machine (picked at run time, never written here);
 * its file name, transcript lines, document titles and paths are masked on BOTH sides.
 *   tools/run.sh p67-review.cjs            → every change: 2560×1440 and 390×844, 2×, light + dark
 *   ONLY=67a1,67c2                          → some;  KEEP=1 → also dump the NEW markup for the sheet (raw/*.html)
 */
const { chromium, fs, path, APP, ROOT, VP, wait, guard } = require("./p52-lib.cjs");
const OUT = path.join(ROOT, "review-out/p67-cloud");
fs.mkdirSync(path.join(OUT, "raw"), { recursive: true });
const JS = fs.readFileSync(path.join(ROOT, "changes/67-cloud.js"), "utf8");
const ONLY = (process.env.ONLY || "").split(",").filter(Boolean);
const W = "#/system?tab=workers", T = "#/";
const SAMPLE = "[sample] cloud workers, keys, prices and costs — no real key; nothing is saved (read-only, non-GET aborted).";

// id, slug, page, left state, right state, crop selector, title, left label, right label, extra note, opts
const CH = [
  { id: "67a1", slug: "add-chooser", hash: W, pre: "dlg", L: "cur", R: "a1", crop: ".li-dlg.w50", t: "Add worker → a third choice: Use a cloud service", ll: "CURRENT · real Add worker dialog", rl: "NEW · “Use a cloud service” (Groq · OpenAI)" },
  { id: "67a2", slug: "cloud-form-groq", hash: W, pre: "dlg", Lpre: "url", L: "cur", R: "a2", crop: ".li-dlg.w50", t: "Cloud form · Groq · key tested", ll: "CURRENT · today the only way: “I already run a worker” (URL + key)", rl: "NEW · service, key, Test, model catalogue, privacy note" },
  { id: "67a3", slug: "cloud-form-openai", hash: W, pre: "dlg", L: "a2", R: "a3", crop: ".li-dlg.w50", t: "Cloud form · OpenAI · use my saved OpenAI key · approximate / deprecated chips", ll: "BASE · 67a2 (Groq)", rl: "NEW · OpenAI: saved Documents key, gpt-4o chips, whisper-1 deprecated" },
  { id: "67a4", slug: "cloud-form-rejected", hash: W, pre: "dlg", L: "a2", R: "a4", crop: ".li-dlg.w50", t: "Cloud form · Test says the key was rejected", ll: "BASE · 67a2 (key works)", rl: "NEW · key rejected, says where to get a new one" },
  { id: "67b1", slug: "workers-row", hash: W, L: "cur", R: "b1", crop: "#workers", t: "Workers list · a cloud row", ll: "CURRENT · real Workers card", rl: "NEW · Groq row: cloud badge, price, privacy line, no VRAM/idle/dashboard/default" },
  { id: "67b2", slug: "workers-default-jobs", hash: W, L: "b1", R: "b2", crop: "#workers", t: "Workers list · “Default for new transcriptions” on", ll: "BASE · 67b1 (switch off)", rl: "NEW · switch on + who uses what" },
  { id: "67b3", slug: "workers-states", hash: W, L: "b1", R: "b3", crop: "#workers", t: "Workers list · cloud row states", ll: "BASE · 67b1 (ready)", rl: "NEW · untested · rate limited · key rejected · no key" },
  { id: "67c1", slug: "transcribe-picker", hash: T, pre: "opts", L: "cur", R: "c1", crop: "section.card.newcard", maxH: 520, t: "New transcription · Worker grouped Local / Cloud", ll: "CURRENT · real header", rl: "NEW · the open list, grouped (drawn: a native select can't be captured open)" },
  { id: "67c2", slug: "transcribe-cloud-picked", hash: T, pre: "opts", L: "cur", R: "c2", crop: "section.card.newcard", t: "New transcription · Groq picked for this job", ll: "CURRENT · real header + Options", rl: "NEW · model fixed by the worker, “Audio leaves this machine”, Live stays on This Mac" },
  { id: "67c3", slug: "transcribe-cloud-default", hash: T, pre: "opts", L: "cur", R: "c3", crop: "section.card.newcard", t: "New transcription · Groq is the default for new transcriptions", ll: "CURRENT · real header + Options", rl: "NEW · “Default · Groq (cloud)” + the note, with Change" },
  { id: "67d1", slug: "job-header-groq", hash: "job", L: "cur", R: "d1", crop: "section.card.job", maxH: 300, pMaxH: 360, t: "Job header · done on Groq", ll: "CURRENT · real finished job (name + text masked)", rl: "NEW · cloud badge + “≈ $0.05 · estimate” [sample]" },
  { id: "67d2", slug: "job-header-approx", hash: "job", L: "cur", R: "d2", crop: "section.card.job", maxH: 300, pMaxH: 360, t: "Job header · done on OpenAI gpt-4o-transcribe", ll: "CURRENT · real finished job (name + text masked)", rl: "NEW · + “timestamps approximate (±30 s)” [sample]" },
  { id: "67d3", slug: "job-failed", hash: "job", job: "failed", L: "cur", R: "d3", crop: "section.card.job", t: "Job · failed on the cloud", ll: "CURRENT · built failed card [sample error]", rl: "NEW · clear sentence + Retry + Run on This Mac + Open Workers" },
  { id: "67d4", slug: "job-rate-limited", hash: "job", job: "queued", L: "cur", R: "d4", crop: "section.card.job", maxH: 360, t: "Job · waiting for Groq's rate limit", ll: "CURRENT · built queued card [sample state]", rl: "NEW · resume time, parts kept, Run on This Mac" },
  { id: "67e", slug: "models", hash: W, L: "cur", R: "eA", R2: "eB", crop: ".models", maxH: 640, t: "System → Models · how cloud appears", ll: "CURRENT · real Models block", rl: "A (recommended) · left out, one line pointing at Workers", rl2: "B · a Cloud group, nothing to download" },
];
const want = (id) => !ONLY.length || ONLY.some((o) => id === o || id.startsWith(o));

let JOB = null, NAMES = [];
async function pickJob(b) {
  const ctx = await b.newContext();
  const r = await ctx.request.get(APP + "/api/jobs?limit=100");
  const items = (await r.json()).items || [];
  NAMES = [...new Set(items.map((j) => j.filename).filter(Boolean))];
  const j = items.find((x) => x.status === "done" && x.source === "upload" && x.segment_count > 0) || items.find((x) => x.status === "done");
  JOB = j ? j.id : null;
  await ctx.close();
}

async function mask(p) {
  await p.evaluate((names) => {
    const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let n; (n = w.nextNode());) {
      let v = n.nodeValue;
      for (const nm of names) if (nm && v.includes(nm)) v = v.split(nm).join("Team sync [sample].m4a");
      v = v.replace(/\/Users\/[^/\s"']+/g, "/Users/you").replace(/whisper-asr\/[^\s/]+\//g, "whisper-asr/sample/");
      if (v !== n.nodeValue) n.nodeValue = v;
    }
    document.querySelectorAll(".segs").forEach((s) => {
      const tw = document.createTreeWalker(s, NodeFilter.SHOW_TEXT);
      for (let n; (n = tw.nextNode());) if (/\p{L}/u.test(n.nodeValue) && !/^\s*\d+:\d+/.test(n.nodeValue)) n.nodeValue = "[transcript line masked]";
    });
    document.querySelectorAll(".dtit,.dtxt,.dlab").forEach((e) => (e.textContent = "[sample document]"));
    const scrub = (v) => { for (const nm of names) if (nm) v = v.split(nm).join("Team sync [sample].m4a"); return v.replace(/\/Users\/[^/\s"']+/g, "/Users/you").replace(/whisper-asr\/[^\s/"]+\//g, "whisper-asr/sample/"); };
    document.querySelectorAll("*").forEach((e) => { for (const a of ["title", "aria-label", "href", "download"]) { const v = e.getAttribute(a); if (v) { const w2 = scrub(v); if (w2 !== v) e.setAttribute(a, w2); } } });
  }, NAMES);
}

async function stubJob(ctx, kind) {
  if (!JOB || !kind) return;
  await ctx.route(new RegExp(`/api/jobs/${JOB}(\\?.*)?$`), async (r) => {
    if (r.request().method() !== "GET") return r.abort();
    const j = await (await r.fetch()).json();
    if (kind === "failed") Object.assign(j, { status: "failed", error: "worker error 401: Invalid API Key [sample]", segments: [], segment_count: 0, processing_sec: null, speed_x: null, documents: null, cleanup: null, quiet: null });
    if (kind === "queued") Object.assign(j, { status: "queued", queue_position: 1, segments: [], segment_count: 0, processing_sec: null, speed_x: null, started_at: null, finished_at: null, documents: null, cleanup: null, quiet: null, chunks_done: 2, chunks_total: 6 });
    r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(j) });
  });
}

async function state(b, theme, vp, c, st) {
  const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, colorScheme: theme });
  await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch {} }, theme);
  await guard(ctx);
  await stubJob(ctx, c.job);
  const p = await ctx.newPage();
  const hash = c.hash === "job" ? `#/job/${JOB}` : c.hash;
  for (let i = 0; i < 4; i++) {
    try { await p.goto(APP + "/" + hash, { waitUntil: "load", timeout: 30000 }); break; }
    catch (e) { if (i === 3) throw e; await wait(p, 3000); }
  }
  await wait(p, 2800);
  await p.addStyleTag({ content: ".li-dlg{max-height:none!important}.li-dlg .lb{max-height:none!important;overflow:visible!important}" });
  if (c.pre === "dlg") {
    await p.click("#w50-add-worker").catch(() => console.log("!! no add"));
    await wait(p, 600);
    const lp = st === "cur" && c.Lpre === "url";
    if (lp) {
      await p.locator(".w50-src", { hasText: "I already run a worker" }).click().catch(() => console.log("!! no existing"));
      await wait(p, 200);
      await p.locator(".li-dlg .lf .btn.primary").click().catch(() => console.log("!! no continue"));
      await wait(p, 600);
    }
  }
  if (c.pre === "opts") {
    const exp = await p.getAttribute(".optbtn", "aria-expanded").catch(() => null);
    if (exp !== "true") { await p.click(".optbtn").catch(() => console.log("!! no optbtn")); await wait(p, 700); }
  }
  await mask(p);
  if (st !== "cur") {
    await p.evaluate((s) => { window.__S52 = { state: s }; window.__S52_APPLIED = false; }, st);
    await p.addScriptTag({ content: JS });
    await p.waitForFunction(() => window.__S52_APPLIED === true, null, { timeout: 10000 }).catch(() => console.log("!! inject", st));
  }
  await wait(p, 400);
  return { ctx, p };
}

async function rect(p, c, vp) {
  return p.evaluate(({ sel, maxH, phone }) => {
    let e = document.querySelector(phone && sel === "section.card.newcard" ? ".optsheet" : sel) || document.querySelector(sel);
    if (!e) return null;
    if (!e.closest(".li-dlg") && !e.closest(".optsheet")) {
      e.scrollIntoView({ block: "start" });
      // keep the crop clear of the sticky top bar / phone tabs
      let hdr = 0;
      document.querySelectorAll(".top, .mtabs, .stbar").forEach((h) => { const cs = getComputedStyle(h); if (cs.position === "sticky" || cs.position === "fixed") hdr = Math.max(hdr, h.getBoundingClientRect().bottom); });
      if (hdr > 0 && e.getBoundingClientRect().top < hdr + 8) {
        const d = e.getBoundingClientRect().top - hdr - 12;
        window.scrollBy(0, d);
        let a = e.parentElement; while (a && a !== document.body) { if (a.scrollHeight > a.clientHeight && /auto|scroll/.test(getComputedStyle(a).overflowY)) { a.scrollTop += d; break; } a = a.parentElement; }
      }
    }
    const r = e.getBoundingClientRect();
    let y1 = maxH ? Math.min(r.bottom, r.y + maxH) : r.bottom, x1 = r.right;
    document.querySelectorAll(".p67-menu").forEach((m) => { const q = m.getBoundingClientRect(); y1 = Math.max(y1, q.bottom + 8); x1 = Math.max(x1, q.right); });
    return { x: Math.max(0, r.x - 8), y: Math.max(0, r.y - 8), w: x1 - r.x + 16, h: y1 - r.y + 16 };
  }, { sel: c.crop, maxH: vp === "phone" ? c.pMaxH || 0 : c.maxH || 0, phone: vp === "phone" });
}
async function crop(p, c, vp) {
  const width = VP[vp].width;
  let r = await rect(p, c, vp);
  if (!r) { console.log("!! no crop", c.id); return (await p.screenshot()).toString("base64"); }
  if (r.y + r.h > VP[vp].height) { await p.setViewportSize({ width, height: Math.ceil(r.y + r.h + 40) }); await wait(p, 400); r = await rect(p, c, vp); }
  const clip = { x: r.x, y: r.y, width: Math.min(r.w, width - r.x), height: r.h };
  return (await p.screenshot({ clip })).toString("base64");
}

async function compose(b, out, panels, { title, note, theme, stack, w }) {
  const p = await b.newPage({ viewport: { width: w, height: 800 }, deviceScaleFactor: 1 });
  const bg = theme === "dark" ? "#05080d" : "#0f172a";
  const cols = panels.map(([lab, img], i) => `<div style="flex:1;min-width:0;width:100%"><div style="margin-bottom:10px;${i ? "color:#93c5fd" : ""}">${lab}</div><img style="width:100%;border-radius:8px;border:1px solid #334155" src="data:image/png;base64,${img}"></div>`).join("");
  await p.setContent(`<body style="margin:0;background:${bg};font:600 24px system-ui;color:#fff;padding:24px">
    <div style="font-size:30px;margin-bottom:6px">${title}</div>
    <div style="font:400 19px system-ui;color:#cbd5e1;margin-bottom:18px">${note}</div>
    <div style="display:flex;gap:36px;align-items:flex-start;${stack ? "flex-direction:column" : ""}">${cols}</div></body>`);
  await wait(p, 300);
  await p.screenshot({ path: path.join(OUT, out), fullPage: true });
  await p.close();
  console.log("wrote", out);
}

(async () => {
  const b = await chromium.launch();
  await pickJob(b);
  const meta = [];
  for (const c of CH) {
    if (!want(c.id)) continue;
    if (c.hash === "job" && !JOB) { console.log("!! no finished job to draw on", c.id); continue; }
    for (const theme of ["light", "dark"]) for (const vp of ["desktop", "phone"]) {
      const tag = vp === "desktop" ? "2560×1440, 2× crop" : "390×844, 2×";
      const sides = [c.L, c.R].concat(c.R2 ? [c.R2] : []);
      const imgs = [];
      for (const s of sides) {
        const x = await state(b, theme, vp, c, s);
        imgs.push(await crop(x.p, c, vp));
        if (s !== "cur") meta.push({ id: c.id, s, vp, theme, overflow: await x.p.evaluate(() => document.documentElement.scrollWidth - innerWidth) });
        if (process.env.KEEP && s !== "cur" && theme === "light") {
          const html = await x.p.evaluate((sel) => { const e = document.querySelector(sel); if (!e) return ""; const k = e.cloneNode(true); k.querySelectorAll(".segs, .ftext, .player, .docs, audio").forEach((n) => n.remove()); return k.outerHTML; }, vp === "phone" && c.crop === "section.card.newcard" ? ".optsheet" : c.crop);
          fs.writeFileSync(path.join(OUT, `raw/${c.id}-${s}-${vp}.html`), html.replace(/\b0[0-9A-HJKMNP-TV-Z]{25}\b/g, "SAMPLEULID0000000000000000"));
        }
        await x.ctx.close();
      }
      const labels = [c.ll, c.rl, c.rl2].filter(Boolean);
      const note = `${theme} · real app at :9000 · ${SAMPLE}${c.hash === "job" ? " Job name, transcript and documents masked." : ""}`;
      await compose(b, `${c.id}-${c.slug}-${vp}-${theme}.png`, imgs.map((im, i) => [labels[i], im]), {
        title: `${c.id} · ${c.t} · ${tag} · ${theme}`, note, theme,
        stack: vp === "desktop" && !c.crop.startsWith(".li-dlg"), w: vp === "desktop" ? (c.crop.startsWith(".li-dlg") ? 2300 : 2372) : (sides.length > 2 ? 1500 : 1100),
      });
    }
  }
  fs.writeFileSync(path.join(OUT, "raw/overflow.json"), JSON.stringify(meta, null, 1));
  console.log("overflow > 0:", JSON.stringify(meta.filter((m) => m.overflow > 0)));
  await b.close();
})();
