/**
 * P12 S6 design gate (p12w) captures. READ-ONLY against the live console: p52-lib's guard aborts every non-GET
 * request and stubs /api/providers/{id}/models and /test (the owner's keys are never used). Only local UI is clicked
 * (Options disclosure, the Record split's menu); nothing is sent.
 *
 *   tools/run.sh p12w-shot.cjs current   → CURRENT web items 1–4 (live app) + native 5–6 (approved p12d mockup frames)
 *   tools/run.sh p12w-shot.cjs new       → NEW web items = the p12w.html fragments injected into the live page;
 *                                          native items = p12w.html frames
 *   tools/run.sh p12w-shot.cjs compare   → CURRENT | NEW pairs
 * Sizes: web 2560×1440 + 390×844, native 2560×1440 + 1280×800 (a Mac/GTK window has no phone size); 2×, light + dark.
 * Privacy: transcript lines, titles, file names and speaker names on live pages are blurred; job ids are never printed.
 */
const { chromium, fs, path, ROOT, wait, guard } = require("./p52-lib.cjs");

const APP = process.env.APP_URL || "http://host.docker.internal:9000";
const OUT = path.join(ROOT, "review-out/p12w");
const MOCK = path.join(ROOT, "mockups/p12w.html");
const P12D = path.join(ROOT, "mockups/p12d-mvp1.html");
const WEB = { wide: { width: 2560, height: 1440 }, phone: { width: 390, height: 844 } };
const NAT = { wide: { width: 2560, height: 1440 }, small: { width: 1280, height: 800 } };
const THEMES = ["light", "dark"];
const MODE = process.argv[2] || "current";
const only = (k) => !process.env.ONLY || process.env.ONLY.split(",").includes(k);
fs.mkdirSync(OUT, { recursive: true });

const MASK = `.card.nt li, .nt-prev, .segs, .ftext, .fcell, main bdi, .hmeta, .mnote, .bname, .p80-hs, .jh .fn, .jh small, .jpanel .seglist, .jpanel .bub, .lines, .tx, .p80-nm, .rlog .f, .log .f, .sysd-main .mono { filter: blur(5px) !important; }
  .p12w-sample { filter: none !important; } .p12w-sample * { filter: none !important; }`;

// Web items: [id, page, prepare(p) run on both sides, template ids injected on NEW]
const WEBITEMS = [
  ["1a-calendars-desktop", "#/system?tab=connections&sec=calendars", "cal", ["t1a", "t1tile"]],
  ["1b-calendars-browser", "#/system?tab=connections&sec=calendars", "cal", ["t1b", "t1tile"]],
  ["2a-meeting-from-teams", "JOB", "meet", ["t2"]],
  ["2b-meeting-from-teams-browser", "JOB", "meet", ["t2b"]],
  ["3a-offline-history", "#/history", null, ["t3", "t3hist"]],
  ["3b-offline-job", "JOB", "meet", ["t3", "t3job"]],
  ["4-call-audio", "#/transcribe", "opts", ["t4", "t4menu"]],
];

const tpl = (id) => {
  const html = fs.readFileSync(MOCK, "utf8");
  const m = html.match(new RegExp(`<template id="${id}"[^>]*data-target="([^"]+)"[^>]*data-mode="([^"]+)"[^>]*>([\\s\\S]*?)</template>`));
  if (!m) throw new Error("no template " + id);
  return { target: m[1], mode: m[2], html: m[3] };
};

// Put markup on the live page. mode: replace | before | after | prepend | append | inner | js (html = a script body).
async function put(p, t) {
  await p.evaluate(({ target, mode, html }) => {
    if (mode === "js") return new Function(html)();
    const el = document.querySelector(target);
    if (!el) return console.log("!! no target " + target);
    if (mode === "inner") el.innerHTML = html;
    else el.insertAdjacentHTML({ replace: "afterend", before: "beforebegin", after: "afterend", prepend: "afterbegin", append: "beforeend" }[mode], html);
    if (mode === "replace") el.remove();
  }, t);
}

async function prepare(p, kind) {
  if (kind === "cal") await p.evaluate(() => document.querySelector(".p80-cal")?.scrollIntoView({ block: "start" }));
  if (kind === "meet") await put(p, tpl("t2base")); // the approved #80-10 B box with [sample] data, both sides
  if (kind === "opts") {
    await p.evaluate(() => document.querySelector(".newcard .optbtn")?.click());
    await wait(p, 300);
    await p.evaluate(() => document.querySelector('.newcard .split [aria-haspopup="menu"]')?.click());
  }
}

async function web(b, side) {
  for (const [size, vp] of Object.entries(WEB)) {
    if (!only(size)) continue;
    for (const theme of THEMES) {
      const ctx = await b.newContext({ viewport: vp, deviceScaleFactor: 2, colorScheme: theme });
      await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch {} }, theme);
      await guard(ctx);
      const p = await ctx.newPage();
      const list = await (await p.request.get(APP + "/api/jobs?limit=50&source=meeting&status=done")).json();
      const job = (list.items || []).find((x) => x.segment_count > 20) || (list.items || [])[0];
      for (const [name, hash, kind, tids] of WEBITEMS) {
        if (process.env.FRAMES && !process.env.FRAMES.split(",").some((f) => name.startsWith(f))) continue;
        await p.goto("about:blank"); // hash changes don't reload the SPA, so injected markup would leak into the next item
        await p.goto(APP + "/" + (hash === "JOB" ? "#/job/" + job.id : hash), { waitUntil: "load" });
        await wait(p, 3000); // SSE never goes idle
        await p.addStyleTag({ content: MASK });
        if (hash === "JOB") await p.addStyleTag({ content: ".top .crumb { filter: blur(5px); }" });
        await p.evaluate(() => { const h = document.querySelector(".nt-lh"); h?.parentElement?.querySelectorAll(":scope > :not(.nt-lh)").forEach((e) => (e.style.filter = "blur(5px)")); });
        await prepare(p, kind);
        if (side === "new") for (const id of tids) await put(p, tpl(id));
        if (kind === "cal") await p.evaluate(() => document.querySelector(".p80-cal")?.scrollIntoView({ block: "start" }));
        if (kind === "meet") await p.evaluate(() => document.querySelector(".p12w-sample")?.scrollIntoView({ block: "center" }));
        await wait(p, 500);
        const out = path.join(OUT, `p12w-${name}-${side}-${size}-${theme}.png`);
        await p.screenshot({ path: out });
        console.log(out);
      }
      await ctx.close();
    }
  }
}

// Native: CURRENT = the approved p12d frame, NEW = the p12w frame.
const NATITEMS = [
  ["5-starting-server", P12D, "f-02-connect", MOCK, "f-5-starting"],
  ["6a-gtk-calendars-placement", P12D, "f-07-calendars-gtk", MOCK, "f-6a-gtk-after-connection"],
  ["6b-gtk-calendars-placement-alt", P12D, "f-07-calendars-gtk", MOCK, "f-6b-gtk-after-recording"],
];
async function native(b, side) {
  for (const [size, vp] of Object.entries(NAT)) {
    if (!only(size)) continue;
    for (const theme of THEMES) {
      const ctx = await b.newContext({ viewport: vp, deviceScaleFactor: 2, colorScheme: theme });
      const p = await ctx.newPage();
      for (const [name, curFile, curId, newFile, newId] of NATITEMS) {
        if (process.env.FRAMES && !process.env.FRAMES.split(",").some((f) => name.startsWith(f))) continue;
        const [file, id] = side === "current" ? [curFile, curId] : [newFile, newId];
        await p.goto("file://" + file + "?theme=" + theme, { waitUntil: "load" });
        await p.evaluate((i) => { document.querySelectorAll(".frame").forEach((f) => (f.hidden = f.id !== i)); }, id);
        await wait(p, 200);
        const over = await p.evaluate(() => document.documentElement.scrollWidth - innerWidth);
        if (over > 0) console.log("!! horizontal overflow", name, size, over);
        const out = path.join(OUT, `p12w-${name}-${side}-${size}-${theme}.png`);
        await p.screenshot({ path: out });
        console.log(out);
      }
      await ctx.close();
    }
  }
}

const CAP = {
  web: "CURRENT = the real web console at http://localhost:9000 (titles, file names, transcript lines and names blurred). NEW = the p12w.html fragment injected into the same live page. Meeting, attendee and calendar data are [sample].",
  nat: "CURRENT = the approved mockup baseline (p12d), not a running app. NEW = p12w.html mockup. All data is [sample].",
};
async function compare(b) {
  const files = fs.readdirSync(OUT);
  const p = await b.newPage({ viewport: { width: 2400, height: 800 }, deviceScaleFactor: 1 });
  for (const f of files.filter((x) => x.includes("-new-"))) {
    const m = f.match(/^p12w-(.+)-new-(wide|phone|small)-(light|dark)\.png$/);
    if (!m) continue;
    const cur = f.replace("-new-", "-current-");
    if (!files.includes(cur)) continue;
    const nat = /^[56]/.test(m[1]);
    const b64 = (x) => fs.readFileSync(path.join(OUT, x)).toString("base64");
    const bg = m[3] === "dark" ? "#05080d" : "#0f172a";
    const vp = { wide: "2560×1440", phone: "390×844", small: "1280×800" }[m[2]];
    const w = m[2] === "phone" ? "max-width:560px" : "";
    await p.setContent(`<body style="margin:0;background:${bg};font:600 24px system-ui;color:#fff;padding:24px">
      <div style="font-size:28px;margin-bottom:6px">p12w-${m[1]} · ${vp} · ${m[3]}</div>
      <div style="font:400 18px system-ui;color:#cbd5e1;margin-bottom:16px">${nat ? CAP.nat : CAP.web}</div>
      <div style="display:flex;gap:32px;align-items:flex-start">
      <div style="flex:1;min-width:0;${w}"><div style="margin-bottom:10px">${nat ? "CURRENT · approved p12d mockup (baseline)" : "CURRENT · real app"}</div><img style="width:100%;border-radius:8px;border:1px solid #334155" src="data:image/png;base64,${b64(cur)}"></div>
      <div style="flex:1;min-width:0;${w}"><div style="margin-bottom:10px;color:#93c5fd">${nat ? "NEW · p12w mockup" : "NEW · injected on the real page"}</div><img style="width:100%;border-radius:8px;border:1px solid #334155" src="data:image/png;base64,${b64(f)}"></div></div></body>`);
    await wait(p, 300);
    const out = path.join(OUT, f.replace("-new-", "-compare-"));
    await p.screenshot({ path: out, fullPage: true });
    console.log(out);
  }
}

(async () => {
  const b = await chromium.launch();
  if (MODE === "current" || MODE === "new") {
    if (!process.env.NATIVE_ONLY) await web(b, MODE);
    if (!process.env.WEB_ONLY) await native(b, MODE);
  } else if (MODE === "compare") await compare(b);
  await b.close();
})();
