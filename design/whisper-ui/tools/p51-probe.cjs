/**
 * #51 System tabs — measurement probe (design only, nothing is written to the app).
 *
 *   APP_PORT=8010 design/whisper-ui/tools/run.sh p51-probe.cjs
 *
 * Measures the REAL five-tab strip (today, at 2560x1440 and 390x844) and the six-tab strip the
 * change proposes, using the shipped `.sttabs` CSS. Three phone options are measured:
 *   A  the shipped CSS unchanged (2 per row → 3 rows for six tabs)
 *   B  3 per row at 12.5 px
 *   C  one horizontally scrolling row
 * The overlay lives outside the React root, so nothing re-renders under it.
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");

const APP = process.env.APP_URL || `http://host.docker.internal:${process.env.APP_PORT || 8010}`;
const ROOT = path.resolve(__dirname, "..");
const OUT = path.join(ROOT, "review-out/p51-system-tabs");
fs.mkdirSync(OUT, { recursive: true });
const wait = (p, ms) => p.waitForTimeout(ms);

const VP = { desktop: { width: 2560, height: 1440 }, phone: { width: 390, height: 844 } };
const SIX = [
  { id: "machine", label: "This machine" },
  { id: "workers", label: "Workers & models", count: 1 },
  { id: "docs", label: "Documents" },
  { id: "storage", label: "Storage & access" },
  { id: "dictionary", label: "Dictionary", count: 12 },
  { id: "text", label: "Wording" },
];

async function open(b, theme, vp) {
  const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, colorScheme: theme });
  await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch {} }, theme);
  const p = await ctx.newPage();
  for (let i = 0; i < 3; i++) {
    try { await p.goto(APP + "/#/system?tab=text", { waitUntil: "load", timeout: 30000 }); break; }
    catch (e) { if (i === 2) throw e; await wait(p, 1500); }
  }
  await p.waitForSelector(".sttabs", { timeout: 20000 }).catch(() => {});
  await wait(p, 2200);
  return { ctx, p };
}

/** Real strip geometry, as shipped. */
const realMeasure = (p) => p.evaluate(() => {
  const r = (el) => { const b = el.getBoundingClientRect(); return { x: Math.round(b.x), y: Math.round(b.y), w: Math.round(b.width), h: Math.round(b.height) }; };
  const bar = document.querySelector(".stbar");
  const list = document.querySelector(".sttabs");
  const tabs = [...list.querySelectorAll("[role=tab]")].map((t) => ({ label: t.textContent.trim(), ...r(t), top: Math.round(t.getBoundingClientRect().top) }));
  const rows = [...new Set(tabs.map((t) => t.top))].length;
  return {
    docScrollWidth: document.documentElement.scrollWidth,
    docClientWidth: document.documentElement.clientWidth,
    page: r(document.querySelector("#p-system")),
    bar: r(bar),
    barPad: getComputedStyle(bar).padding,
    list: r(list),
    listPad: getComputedStyle(list).padding,
    tabs, rows,
    stripRows: rows,
  };
});

/**
 * Six tabs in the shipped CSS, rendered in an overlay that sits outside the React tree.
 * `mode` = "a" (shipped CSS) · "b" (3 per row, 12.5 px) · "c" (one scrolling row).
 */
const simMeasure = (p, mode) => p.evaluate(({ tabs, mode }) => {
  const bar = document.querySelector(".stbar");
  const list = document.querySelector(".sttabs");
  const cs = getComputedStyle(bar);
  const width = bar.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
  const host = document.createElement("div");
  // Same available width as the real bar, positioned off-screen so it can still be measured.
  host.setAttribute("style", `position:absolute;left:-20000px;top:0;width:${width}px;`);
  const wrap = document.createElement("div");
  wrap.className = "stbar";
  wrap.style.margin = "0";
  wrap.style.position = "static";
  wrap.style.background = "transparent";
  const l = document.createElement("div");
  l.className = "sttabs";
  if (mode === "b") {
    const st = document.createElement("style");
    st.textContent = `@media (max-width:700px){
      .sttabs.p51b [role=tab]{ flex:1 1 calc(33.333% - 4px); height:40px; padding:0 6px; font-size:12.5px; justify-content:center; gap:5px; }
      .sttabs.p51b .stcnt{ min-width:12px; height:15px; font-size:10px; }
    }`;
    document.head.append(st);
    l.classList.add("p51b");
  }
  if (mode === "c") {
    const st = document.createElement("style");
    st.textContent = `.sttabs.p51c{ flex-wrap:nowrap !important; overflow-x:auto; -webkit-overflow-scrolling:touch; scrollbar-width:none; }
      .sttabs.p51c::-webkit-scrollbar{ display:none }
      .sttabs.p51c [role=tab]{ flex:0 0 auto !important; }`;
    document.head.append(st);
    l.classList.add("p51c");
  }
  tabs.forEach((t, i) => {
    const b = document.createElement("button");
    b.type = "button";
    b.setAttribute("role", "tab");
    b.setAttribute("aria-selected", i === 0 ? "true" : "false");
    b.textContent = t.label;
    if (t.count) {
      const c = document.createElement("span");
      c.className = "stcnt";
      c.textContent = String(t.count);
      b.append(c);
    }
    l.append(b);
  });
  wrap.append(l);
  host.append(wrap);
  document.body.append(host);
  const rect = (el) => el.getBoundingClientRect();
  const items = [...l.querySelectorAll("[role=tab]")].map((b) => {
    const r = rect(b);
    return { label: b.textContent.trim(), x: Math.round(r.x), top: Math.round(r.top), w: Math.round(r.width), h: Math.round(r.height) };
  });
  const tops = [...new Set(items.map((i) => i.top))];
  const cb = getComputedStyle(l);
  const out = {
    available: Math.round(width),
    listWidth: Math.round(rect(l).width),
    listHeight: Math.round(rect(l).height),
    contentWidth: Math.round(l.scrollWidth),
    overflowX: l.scrollWidth > l.clientWidth + 1,
    rows: tops.length,
    rowHeights: tops.map((t) => Math.round(Math.max(...items.filter((i) => i.top === t).map((i) => i.h)))),
    fontSize: cb.fontSize,
    tabFont: getComputedStyle(l.querySelector("[role=tab]")).fontSize,
    items,
    pageScrollWidth: document.documentElement.scrollWidth,
  };
  host.remove();
  document.querySelectorAll("style").forEach((s) => { if (s.textContent.includes("p51b") || s.textContent.includes("p51c")) s.remove(); });
  return out;
}, { tabs: SIX, mode });

let b;
(async () => {
  b = await chromium.launch();
  const out = {};
  for (const vp of ["desktop", "phone"]) {
    for (const theme of ["light"]) {
      const { ctx, p } = await open(b, theme, vp);
      const cur = await realMeasure(p);
      out[`${vp}-current`] = cur;
      console.log("\n== CURRENT", vp, JSON.stringify({ bar: cur.bar, list: cur.list, rows: cur.rows, docScrollWidth: cur.docScrollWidth }));
      console.log(cur.tabs.map((t) => `   ${t.label.padEnd(20)} ${t.w}x${t.h} @${t.x},${t.top}`).join("\n"));
      const modes = vp === "phone" ? ["a", "b", "c"] : ["a"];
      for (const m of modes) {
        const s = await simMeasure(p, m);
        out[`${vp}-six-${m}`] = s;
        console.log(`== SIX ${vp} · option ${m}: rows ${s.rows} (${s.rowHeights.join("+")}) · strip ${s.listWidth}x${s.listHeight} · content ${s.contentWidth} · overflow ${s.overflowX} · font ${s.tabFont}`);
        console.log(s.items.map((t) => `   ${t.label.padEnd(20)} ${t.w}x${t.h} @${t.x},${t.top}`).join("\n"));
      }
      // the Wording tab today, at 2x, for the CURRENT side of the pair
      await p.screenshot({ path: path.join(OUT, `probe-current-wording-${vp}-${theme}.png`) });
      // a zoomed crop of the strip (2x native)
      const box = await p.locator(".stbar").boundingBox();
      if (box) await p.screenshot({ path: path.join(OUT, `probe-current-bar-${vp}-${theme}.png`), clip: { x: 0, y: 0, width: VP[vp].width, height: Math.round(box.y + box.height + 14) } });
      await ctx.close();
    }
  }
  fs.writeFileSync(path.join(OUT, "probe.json"), JSON.stringify(out, null, 1));
  await b.close();
  console.log("\nwrote", path.join(OUT, "probe.json"));
})();
