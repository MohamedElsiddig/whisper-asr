/**
 * #71-1b — page layout variants on top of C. READ-ONLY against the live app (:9000) via p52-lib's guard (non-GET
 * aborted, provider /models and /test stubbed). NEW = changes/71b-page-layout.js injected into the same real page.
 *   tools/run.sh p71b-review.cjs measure        → review-out/p71/1b/measure.json + measure.md (all 5 tabs, 2560 + 390)
 *   tools/run.sh p71b-review.cjs shots          → Machines & models: CURRENT vs each variant, 2560 then 390, light then dark
 *   ONLY=a,d (variants) · THEME=light
 */
const { chromium, fs, path, APP, ROOT, VP, wait, guard } = require("./p52-lib.cjs");
const OUT = path.join(ROOT, "review-out/p71/1b");
fs.mkdirSync(OUT, { recursive: true });
const JS = fs.readFileSync(path.join(ROOT, "changes/71b-page-layout.js"), "utf8");
const MODE = process.argv[2] || "shots";
const ONLY = (process.env.ONLY || "").split(",").filter(Boolean);
const THEMES = process.env.THEME ? [process.env.THEME] : ["light", "dark"];
const VARS = [
  ["a", "two columns + sticky jump row"],
  ["b", "collapsible sections"],
  ["c", "compact density"],
  ["ac", "mix: two columns + compact (a + c)"],
  ["d", "fresh layout · overview + detail"],
];
const TABS = ["machine", "dictionary", "text", "storage", "connections"];

async function mask(p) {
  await p.evaluate(() => {
    const scrub = (v) => v.replace(/\/Users\/[^/\s"'<]+/g, "/Users/you").replace(/\b(192\.168|10)\.\d{1,3}\.\d{1,3}\.\d{1,3}\b/g, "192.168.1.50").replace(/\b[\w-]+\.local\b/g, "app.local");
    const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let n; (n = w.nextNode());) { const v = scrub(n.nodeValue); if (v !== n.nodeValue) n.nodeValue = v; }
    document.querySelectorAll("[title]").forEach((e) => e.setAttribute("title", scrub(e.getAttribute("title"))));
    document.querySelectorAll("input").forEach((i) => { if (i.value) i.value = scrub(i.value); });
  });
}

async function openState(b, theme, vp, tab, v, sel) {
  const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: MODE === "measure" ? 1 : 2, colorScheme: theme });
  await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch {} }, theme);
  await guard(ctx);
  const p = await ctx.newPage();
  const hash = tab === "machine" ? "#/system" : `#/system?tab=${tab}`;
  for (let i = 0; i < 4; i++) { try { await p.goto(APP + "/" + hash, { waitUntil: "load", timeout: 30000 }); break; } catch (e) { if (i === 3) throw e; await wait(p, 3000); } }
  await wait(p, 3200);
  await mask(p);
  if (v) {
    await p.evaluate((s) => { window.__S52 = s; window.__S52_APPLIED = false; }, { v, sel, tab });
    await p.addScriptTag({ content: JS });
    await p.waitForFunction(() => window.__S52_APPLIED === true, null, { timeout: 10000 }).catch(() => console.log("!! inject", v));
  }
  await wait(p, 500);
  return { ctx, p };
}

async function grow(p, vp) {
  const full = await p.evaluate(() => { let mx = document.documentElement.scrollHeight; document.querySelectorAll("*").forEach((e) => { if (e.clientHeight > innerHeight * 0.6 && e.scrollHeight > e.clientHeight + 4 && /auto|scroll/.test(getComputedStyle(e).overflowY)) mx = Math.max(mx, e.scrollHeight + e.getBoundingClientRect().top); }); return Math.ceil(mx); });
  await p.setViewportSize({ width: VP[vp].width, height: Math.min(full + 10, 9000) });
  await wait(p, 500);
  return full;
}

async function sections(p) {
  return p.evaluate(() => {
    const panel = [...document.querySelectorAll(".stpanel")].find((x) => !x.hidden);
    const tiles = [...document.querySelectorAll(".p71d-t")];
    if (tiles.length) return tiles.map((t) => ({ t: t.querySelector("b").childNodes[0].textContent.trim(), y: Math.round(t.getBoundingClientRect().top), how: "tile" }));
    return [...panel.querySelectorAll("section.card")].filter((c) => !c.parentElement.closest("section.card") && c.offsetParent).map((c) => {
      const h = c.querySelector(":scope > .ch, :scope > form > .ch");
      return { t: (h?.querySelector("h2")?.textContent || "").trim(), y: Math.round((h || c).getBoundingClientRect().top) };
    });
  });
}

async function compose(b, out, cols, { title, note, theme, scale }) {
  const p = await b.newPage({ viewport: { width: 1200, height: 800 }, deviceScaleFactor: 1 });
  const bg = theme === "dark" ? "#05080d" : "#0f172a";
  const html = cols.map(([lab, s], i) => `<div style="flex:none"><div style="margin-bottom:10px;${i ? "color:#93c5fd" : ""}">${lab}</div><img data-s="${scale}" style="display:block;border-radius:8px;border:1px solid #334155" src="data:image/png;base64,${s}"></div>`).join("");
  await p.setContent(`<body style="margin:0;background:${bg};font:600 24px system-ui;color:#fff;padding:24px;width:max-content">
    <div style="font-size:34px;margin-bottom:6px">${title}</div><div style="font:400 19px system-ui;color:#cbd5e1;margin-bottom:18px;max-width:2600px">${note}</div>
    <div style="display:flex;gap:36px;align-items:flex-start">${html}</div></body>`);
  await p.evaluate(() => Promise.all([...document.images].map((i) => i.decode().then(() => { i.style.width = Math.round(i.naturalWidth / Number(i.dataset.s)) + "px"; }))));
  const w = await p.evaluate(() => document.body.scrollWidth);
  await p.setViewportSize({ width: Math.max(1100, w), height: 800 });
  await wait(p, 200);
  await p.screenshot({ path: path.join(OUT, out), fullPage: true });
  await p.close();
  console.log("wrote", out);
}

(async () => {
  const b = await chromium.launch();
  if (MODE === "measure") {
    const res = {};
    for (const vp of ["desktop", "phone"]) for (const tab of TABS) for (const [v] of [["", ""], ...VARS]) {
      if (ONLY.length && v && !ONLY.includes(v)) continue;
      const x = await openState(b, "light", vp, tab, v);
      const H = await grow(x.p, vp);
      const s = await sections(x.p);
      res[`${vp}|${tab}|${v || "today"}`] = { H, s };
      console.log(vp, tab, v || "today", H, s.map((q) => `${q.t}@${q.y}`).join(" "));
      await x.ctx.close();
    }
    fs.writeFileSync(path.join(OUT, "measure.json"), JSON.stringify(res, null, 1));
  } else if (MODE === "zoom") {
    // the first screen only (2560×1440), CURRENT vs d, at a readable scale
    for (const theme of THEMES) {
      const cols = [];
      for (const [v, sel, lab] of [["", "", "CURRENT · real app · first screen"], ["d", "This machine", "NEW · variant d · first screen = the whole tab"], ["d", "Workers", "NEW · variant d · one click on “Workers”"]]) {
        const x = await openState(b, theme, "desktop", "machine", v, sel);
        cols.push([lab, (await x.p.screenshot()).toString("base64")]);
        await x.ctx.close();
      }
      await compose(b, `p71-1b-d-first-screen-zoom-desktop-${theme}.png`, cols, { title: "1b · variant d · fresh layout · overview + detail — first screen, zoomed", note: `2560×1440 · 2× · ${theme} · real app at :9000, read-only · paths masked · NEW injected with changes/71b-page-layout.js · no sample data`, theme, scale: 1.8 });
    }
  } else {
    for (const theme of THEMES) for (const vp of ["desktop", "phone"]) {
      const cur = await openState(b, theme, vp, "machine", "");
      const Hc = await grow(cur.p, vp);
      const curImg = (await cur.p.screenshot()).toString("base64");
      await cur.ctx.close();
      for (const [v, name] of VARS) {
        if (ONLY.length && !ONLY.includes(v)) continue;
        const sides = v === "d" ? [["d", "This machine"], ["d", "Worker"]] : [[v, ""]];
        const cols = [[`CURRENT · real app · page ${Hc} px`, curImg]];
        for (const [vv, sel] of sides) {
          const x = await openState(b, theme, vp, "machine", vv, sel);
          const H = await grow(x.p, vp);
          cols.push([`NEW · variant ${v}${sel ? ` · “${sel}” open` : ""} · page ${H} px`, (await x.p.screenshot()).toString("base64")]);
          await x.ctx.close();
        }
        const tag = vp === "desktop" ? "2560×1440 · 2×" : "390×844 · 2×";
        await compose(b, `p71-1b-${v}-${name.replace(/[^a-z0-9]+/gi, "-").replace(/-+$/, "").toLowerCase()}-${vp}-${theme}.png`, cols, {
          title: `1b · variant ${v} · ${name}`,
          note: `Machines & models, whole tab · ${tag} · ${theme} · real app at :9000, read-only · paths masked · built on the owner's 71-1 = C (jump row)${v === "d" ? " — d replaces the stack: one click per section, nothing below the fold" : ""} · NEW injected with changes/71b-page-layout.js · no sample data`,
          theme, scale: vp === "desktop" ? 2.4 : 1.6,
        });
      }
    }
  }
  await b.close();
})();
