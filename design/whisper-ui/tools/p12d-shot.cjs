/**
 * P12 MVP 1 design (p12d) captures. READ-ONLY against the live console: p52-lib's guard aborts every non-GET request
 * and stubs /api/providers/{id}/models and /test (the owner's keys are never used). Nothing is clicked.
 *
 *   tools/run.sh p12d-shot.cjs current   → CURRENT: the real web console (APP_URL, default host.docker.internal:9000)
 *   tools/run.sh p12d-shot.cjs new       → NEW: the self-contained mockup mockups/p12d-mvp1.html, one frame per item
 *   tools/run.sh p12d-shot.cjs compare   → CURRENT | NEW pairs from the two folders above
 * Sizes: the owner's window 2560×1440 and a smaller 1280×800, both 2×, light + dark (ONLY=wide|small to limit).
 * Privacy: transcript lines, titles and speaker names on the live pages are blurred; the job is picked at run time
 * (first finished upload with lines) and its id is never printed or written.
 */
const { chromium, fs, path, ROOT, wait, guard } = require("./p52-lib.cjs");

const APP = process.env.APP_URL || "http://host.docker.internal:9000";
const OUT = path.join(ROOT, "review-out/p12d");
const SIZES = { wide: { width: 2560, height: 1440 }, small: { width: 1280, height: 800 } };
const THEMES = ["light", "dark"];
const MODE = process.argv[2] || "current";
const only = (k) => !process.env.ONLY || process.env.ONLY.split(",").includes(k);
fs.mkdirSync(OUT, { recursive: true });

// Live console pages ↔ NEW frames (same nn; a NEW "06s" pairs with CURRENT "06"). There are no meeting recordings on
// the live server, so 05's CURRENT is the same job page as 04 (the web Meeting box exists, it just has nothing to show).
const CURRENT = [
  ["01-shell", "#/notes"],
  ["02-connect", "#/history"],
  ["03-history", "#/history"],
  ["04-transcript", "JOB"],
  ["05-meeting", "JOB"],
  ["06-calendars", "#/system?tab=connections&sec=calendars"],
  ["07-calendars-gtk", "#/system?tab=connections&sec=calendars"],
  ["08-transcribe", "#/transcribe"],
];
const MASK = `.card.nt li, .nt-prev, .segs, .ftext, .fcell a, main bdi, .hmeta, .mnote, .bname, .p80-hs { filter: blur(5px) !important; }`;

async function current(b) {
  for (const [size, vp] of Object.entries(SIZES)) {
    if (!only(size)) continue;
    for (const theme of THEMES) {
      const ctx = await b.newContext({ viewport: vp, deviceScaleFactor: 2, colorScheme: theme });
      await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch {} }, theme);
      await guard(ctx);
      const p = await ctx.newPage();
      const list = await (await p.request.get(APP + "/api/jobs?limit=50&source=upload&status=done")).json();
      const job = (list.items || []).find((x) => x.segment_count > 100);
      for (const [name, hash] of CURRENT) {
        if (hash === "JOB" && !job) { console.log("!! no finished upload to show", name); continue; }
        await p.goto(APP + "/" + (hash === "JOB" ? "#/job/" + job.id : hash), { waitUntil: "load" });
        await wait(p, 3000); // SSE never goes idle
        await p.addStyleTag({ content: MASK });
        // Notes list rows (titles + transcript previews): blur everything under the list heading.
        await p.evaluate(() => { const h = document.querySelector(".nt-lh"); h?.parentElement?.querySelectorAll(":scope > :not(.nt-lh)").forEach((e) => (e.style.filter = "blur(5px)")); });
        if (name.endsWith("calendars") || name.endsWith("calendars-gtk")) await p.evaluate(() => document.querySelector(".p80-cal")?.scrollIntoView({ block: "start" }));
        await wait(p, 400);
        const out = path.join(OUT, `p12d-${name}-current-${size}-${theme}.png`);
        await p.screenshot({ path: out });
        console.log(out);
      }
      await ctx.close();
    }
  }
}

// NEW: every frame of the mockup is a <section class="frame" id="f-<nn>-<name>">; the page sizes it to the viewport.
async function shotNew(b) {
  const file = "file://" + path.join(ROOT, "mockups/p12d-mvp1.html");
  for (const [size, vp] of Object.entries(SIZES)) {
    if (!only(size)) continue;
    for (const theme of THEMES) {
      const ctx = await b.newContext({ viewport: vp, deviceScaleFactor: 2, colorScheme: theme });
      const p = await ctx.newPage();
      await p.goto(file + "?theme=" + theme, { waitUntil: "load" });
      await wait(p, 300);
      const ids = await p.evaluate(() => [...document.querySelectorAll(".frame")].map((f) => f.id));
      for (const id of ids) {
        if (process.env.FRAMES && !process.env.FRAMES.split(",").some((f) => id.startsWith("f-" + f))) continue;
        await p.evaluate((i) => { document.querySelectorAll(".frame").forEach((f) => (f.hidden = f.id !== i)); }, id);
        await wait(p, 150);
        const over = await p.evaluate(() => document.documentElement.scrollWidth - innerWidth);
        if (over > 0) console.log("!! horizontal overflow", id, size, over);
        const out = path.join(OUT, `p12d-${id.slice(2)}-new-${size}-${theme}.png`);
        await p.screenshot({ path: out });
        console.log(out);
      }
      await ctx.close();
    }
  }
}

// Pairs: CURRENT (left) | NEW (right). A NEW frame "<nn><letter>-…" pairs with CURRENT "<nn>-…".
async function compare(b) {
  const files = fs.readdirSync(OUT);
  const p = await b.newPage({ viewport: { width: 2400, height: 800 }, deviceScaleFactor: 1 });
  for (const f of files.filter((x) => x.includes("-new-"))) {
    const m = f.match(/^p12d-(\d\d)[a-z]?-(.+)-new-(wide|small)-(light|dark)\.png$/);
    if (!m) continue;
    const cur = files.find((x) => x.startsWith(`p12d-${m[1]}-`) && x.endsWith(`-current-${m[3]}-${m[4]}.png`));
    if (!cur) continue;
    const b64 = (x) => fs.readFileSync(path.join(OUT, x)).toString("base64");
    const bg = m[4] === "dark" ? "#05080d" : "#0f172a";
    await p.setContent(`<body style="margin:0;background:${bg};font:600 24px system-ui;color:#fff;padding:24px">
      <div style="font-size:28px;margin-bottom:6px">p12d-${m[1]} · ${m[2]} · ${m[3] === "wide" ? "2560×1440" : "1280×800"} · ${m[4]}</div>
      <div style="font:400 18px system-ui;color:#cbd5e1;margin-bottom:16px">CURRENT = the real web console (transcript text, titles and names blurred for privacy). NEW = native Mac mockup; data is [sample].</div>
      <div style="display:flex;gap:32px;align-items:flex-start">
      <div style="flex:1;min-width:0"><div style="margin-bottom:10px">CURRENT · web console</div><img style="width:100%;border-radius:8px;border:1px solid #334155" src="data:image/png;base64,${b64(cur)}"></div>
      <div style="flex:1;min-width:0"><div style="margin-bottom:10px;color:#93c5fd">NEW · native app</div><img style="width:100%;border-radius:8px;border:1px solid #334155" src="data:image/png;base64,${b64(f)}"></div></div></body>`);
    await wait(p, 300);
    const out = path.join(OUT, f.replace("-new-", "-compare-"));
    await p.screenshot({ path: out, fullPage: true });
    console.log(out);
  }
}

(async () => {
  const b = await chromium.launch();
  if (MODE === "current") await current(b);
  else if (MODE === "new") await shotNew(b);
  else if (MODE === "compare") await compare(b);
  await b.close();
})();
