/**
 * #51 System tabs — CURRENT vs NEW on the real console (design only).
 *
 *   APP_PORT=8010 design/whisper-ui/tools/run.sh p51-review.cjs
 *   APP_PORT=8010 ONLY=strip design/whisper-ui/tools/run.sh p51-review.cjs
 *
 * CURRENT = the real System page. NEW = the same page after changes/51-system-tabs.js.
 * 2x, 2560x1440 and 390x844, light + dark. Nothing is written to the app.
 *
 * Vocabulary terms and edit suggestions are STUBBED at the network layer (the owner's list is empty),
 * so the card renders its real markup with labelled sample data.
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");

const APP = process.env.APP_URL || `http://host.docker.internal:${process.env.APP_PORT || 8010}`;
const ROOT = path.resolve(__dirname, "..");
const OUT = path.join(ROOT, "review-out/p51-system-tabs");
const INJECT = fs.readFileSync(path.join(ROOT, "changes/51-system-tabs.js"), "utf8");
fs.mkdirSync(OUT, { recursive: true });

const VP = { desktop: { width: 2560, height: 1440 }, phone: { width: 390, height: 844 } };
const ONLY = process.env.ONLY || "";
const wait = (p, ms) => p.waitForTimeout(ms);

// ------------------------------------------------------------------ SAMPLE DATA (invented)
const TERMS = [
  ["Nawaf Al-Harbi", "person", "en"],
  ["نواف الحربي", "person", "ar"],
  ["Qimam Platform", "product", "en"],
  ["منصة قمم", "product", "ar"],
  ["Tanfeeth", "product", "en"],
  ["Alinma Bank", "org", "en"],
  ["مصرف الإنماء", "org", "ar"],
  ["SDAIA", "org", "en"],
  ["WhisperX", "product", "en"],
  ["Fasah", "product", "en"],
  ["Absher", "product", "en"],
  ["NEOM", "place", "en"],
].map(([term, kind, lang], i) => ({ id: `t${i + 1}`, term, kind, lang, enabled: true }));

const CANDS = [
  { id: "c1", term: "Maram Al-Otaibi", from: "Maram Al-Otaiby", edits: 3, filename: "NR2.m4a", t: 812.4, job_id: "j1" },
  { id: "c2", term: "لوحة تحكم المنصة", from: "لوحة تحكم المنصه", edits: 2, filename: "slack-call.m4a", t: 134.2, job_id: "j2" },
];

/** Terms are stubbed only for /api/vocabulary — never the candidates route by accident. */
async function stub(ctx) {
  await ctx.route("**/api/vocabulary", (r) =>
    r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ terms: TERMS, chars_used: 412, budget: 550, omitted: 0, not_sent_ids: [], on: true }) }));
  await ctx.route("**/api/vocabulary/candidates**", (r) =>
    r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ items: CANDS }) }));
  // a stale job id must not make the suggestions panel ask the jobs API
  await ctx.route("**/api/jobs/**", (r) => r.fulfill({ status: 404, contentType: "application/json", body: "{}" }));
}

async function open(b, theme, vp, hash = "/#/system?tab=text", { withStub = true } = {}) {
  const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, colorScheme: theme });
  await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch {} }, theme);
  if (withStub) await stub(ctx);
  const p = await ctx.newPage();
  for (let i = 0; i < 3; i++) {
    try { await p.goto(APP + hash, { waitUntil: "load", timeout: 30000 }); break; }
    catch (e) { if (i === 2) throw e; await wait(p, 1500); }
  }
  await p.waitForSelector(".sttabs", { timeout: 20000 }).catch(() => {});
  await wait(p, 2400);
  return { ctx, p };
}

async function inject(p, opts) {
  await p.evaluate((o) => { window.__S51 = o; window.__S51_APPLIED = false; }, opts || {});
  await p.addScriptTag({ content: INJECT });
  await p.waitForFunction(() => window.__S51_APPLIED === true, null, { timeout: 15000 })
    .catch(() => console.log("!! injection did not finish", JSON.stringify(opts)));
  await wait(p, 400);
}

const b64 = async (p, opts) => (await p.screenshot(opts)).toString("base64");

/** 1:1 composed pair — never downscaled (owner rule). */
async function compose(b, file, left, right, ll, rl, width) {
  const c = await b.newPage();
  await c.setViewportSize({ width, height: 200 });
  await c.setContent(`<body style="margin:0;background:#0f172a;font:600 22px Inter,system-ui;color:#fff;display:flex;gap:26px;padding:22px;align-items:flex-start">
    <div style="flex:1;min-width:0"><div style="margin-bottom:10px;color:#cbd5e1">${ll}</div><img style="width:100%;border-radius:8px;display:block" src="data:image/png;base64,${left}"></div>
    <div style="flex:1;min-width:0"><div style="margin-bottom:10px;color:#93c5fd">${rl}</div><img style="width:100%;border-radius:8px;display:block" src="data:image/png;base64,${right}"></div></body>`);
  await wait(c, 200);
  await c.screenshot({ path: file, fullPage: true });
  await c.close();
  console.log(file);
}

/** Labelled row of N images (for the phone strip options). */
async function row(b, file, shots, width) {
  const c = await b.newPage();
  await c.setViewportSize({ width, height: 200 });
  await c.setContent(`<body style="margin:0;background:#0f172a;font:600 20px Inter,system-ui;color:#fff;padding:20px">
    <div style="display:flex;gap:22px;align-items:flex-start">
    ${shots.map(([l, s]) => `<div style="flex:1;min-width:0"><div style="margin-bottom:8px;color:#93c5fd">${l}</div><img style="width:100%;border-radius:8px;display:block;border:1px solid #24365a" src="data:image/png;base64,${s}"></div>`).join("")}
    </div></body>`);
  await wait(c, 200);
  await c.screenshot({ path: file, fullPage: true });
  await c.close();
  console.log(file);
}

/** Stacked images at 1:1 (for a zoom of one element: nothing is downscaled). */
async function stack(b, file, shots, width) {
  const c = await b.newPage();
  await c.setViewportSize({ width, height: 200 });
  await c.setContent(`<body style="margin:0;background:#0f172a;font:600 18px Inter,system-ui;color:#fff;padding:18px">
    ${shots.map(([l, s]) => `<div style="margin-bottom:14px"><div style="margin-bottom:7px;color:#93c5fd">${l}</div><img style="display:block;border-radius:8px" src="data:image/png;base64,${s}"></div>`).join("")}
    </body>`);
  await wait(c, 200);
  await c.screenshot({ path: file, fullPage: true });
  await c.close();
  console.log(file);
}

/** Contrast of a chip's text against the pill it sits in (WCAG ratio, 2 decimals). */
const CONTRAST = `(() => {
  const lum = (c) => {
    const v = c.map((x) => { const s = x / 255; return s <= 0.03928 ? s / 12.92 : Math.pow((s + 0.055) / 1.055, 2.4); });
    return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2];
  };
  const rgb = (s) => (s.match(/[\\d.]+/g) || []).slice(0, 3).map(Number);
  const ratio = (a, b) => { const [x, y] = [lum(rgb(a)), lum(rgb(b))].sort((m, n) => n - m); return Math.round(((x + 0.05) / (y + 0.05)) * 100) / 100; };
  // the chip sits on a transparent pill on a transparent track: walk up to the first opaque background
  const under = (el) => {
    for (let n = el; n; n = n.parentElement) {
      const c = getComputedStyle(n).backgroundColor;
      if (c && c !== "rgba(0, 0, 0, 0)" && c !== "transparent") return c;
    }
    return "rgb(255,255,255)";
  };
  const tab = document.querySelector(".sttabs [role=tab][aria-selected=true]");
  const chip = tab && tab.querySelector(".stcnt");
  const idleTab = document.querySelector(".sttabs [role=tab]:not([aria-selected=true]) .stcnt");
  const idle = idleTab && idleTab.closest("[role=tab]");
  return {
    activeChip: chip ? { color: getComputedStyle(chip).color, on: under(chip), ratio: ratio(getComputedStyle(chip).color, under(chip)) } : null,
    idleChip: idle ? { color: getComputedStyle(idleTab).color, on: under(idleTab), ratio: ratio(getComputedStyle(idleTab).color, under(idleTab)) } : null,
    fontSize: chip ? getComputedStyle(chip).fontSize : null,
  };
})()`;

const GEOM = `(() => {
  const r = (el) => { const x = el.getBoundingClientRect(); return { x: Math.round(x.x), y: Math.round(x.y), w: Math.round(x.width), h: Math.round(x.height) }; };
  const bar = document.querySelector(".stbar");
  const list = document.querySelector(".sttabs");
  const tabs = [...list.querySelectorAll("[role=tab]")].map((t) => {
    const box = t.getBoundingClientRect();
    const chip = t.querySelector(".stcnt");
    const label = { text: t.textContent.trim(), ...r(t), top: Math.round(box.top) };
    if (chip) label.chip = { text: chip.textContent, ...r(chip) };
    return label;
  });
  const rows = [...new Set(tabs.map((t) => t.top))];
  const pageEl = document.getElementById("p-system");
  return {
    viewport: { w: window.innerWidth, h: window.innerHeight },
    docScrollWidth: document.documentElement.scrollWidth,
    docClientWidth: document.documentElement.clientWidth,
    pageH: Math.round(pageEl.getBoundingClientRect().height),
    bar: r(bar),
    strip: r(list),
    stripContentWidth: Math.round(list.scrollWidth),
    rows: rows.length,
    rowTops: rows,
    rowPitches: rows.slice(1).map((t, i) => t - rows[i]),
    tabs,
    pageScrollWidthVsClient: document.documentElement.scrollWidth + " / " + document.documentElement.clientWidth,
    minTarget: Math.min(...tabs.map((t) => t.h)),
  };
})()`;

let b;
(async () => {
  b = await chromium.launch();
  const measure = {};
  const want = (k) => !ONLY || ONLY.split(",").includes(k);

  // ------------------------------------------------------------------ 1 · the strip, current vs new
  if (want("strip")) {
    for (const theme of ["light", "dark"]) {
      for (const vp of ["desktop", "phone"]) {
        const { ctx, p } = await open(b, theme, vp);
        const cur = await p.evaluate(GEOM);
        const curC = await p.evaluate(CONTRAST);
        const zoom = [];
        await wait(p, 100);
        const box = await p.locator(".stbar").boundingBox();
        const clip = { x: 0, y: 0, width: VP[vp].width, height: Math.round(box.y + box.height + 16) };
        const before = await b64(p, { clip });
        const s1 = await p.evaluate(GEOM);
        zoom.push([`CURRENT · five tabs · ${cur.rows} row${cur.rows > 1 ? "s" : ""} · strip ${s1.strip.w} × ${s1.strip.h} px`, await b64(p, { clip: { x: Math.max(0, s1.strip.x - 10), y: Math.max(0, s1.strip.y - 8), width: s1.strip.w + 20, height: s1.strip.h + 16 } })]);
        await inject(p, { tab: "dictionary" });
        const now = await p.evaluate(GEOM);
        const nowC = await p.evaluate(CONTRAST);
        const box2 = await p.locator(".stbar").boundingBox();
        const clip2 = { x: 0, y: 0, width: VP[vp].width, height: Math.round(box2.y + box2.height + 16) };
        const after = await b64(p, { clip: clip2 });
        const s2 = await p.evaluate(GEOM);
        zoom.push([`NEW · six tabs · ${now.rows} row${now.rows > 1 ? "s" : ""} · strip ${s2.strip.w} × ${s2.strip.h} px`, await b64(p, { clip: { x: Math.max(0, s2.strip.x - 10), y: Math.max(0, s2.strip.y - 8), width: s2.strip.w + 20, height: s2.strip.h + 16 } })]);
        measure[`strip-${vp}-${theme}`] = { current: cur, new: now, contrastCurrent: curC, contrastNew: nowC };
        console.log(`== STRIP ${vp} ${theme}: current ${cur.rows} rows / ${cur.strip.h}px · new ${now.rows} rows / ${now.strip.h}px · minTarget ${now.minTarget} · doc ${now.pageScrollWidthVsClient}`);
        console.log("   chips", JSON.stringify(nowC));
        await compose(b, path.join(OUT, `51-strip-${vp}-${theme}.png`), before, after,
          `CURRENT · five tabs · ${cur.rows} rows · ${cur.strip.h} px`, `NEW · six tabs · ${now.rows} rows · ${now.strip.h} px`,
          vp === "phone" ? 1600 : 5120);
        await stack(b, path.join(OUT, `51-strip-zoom-${vp}-${theme}.png`), zoom, Math.max(1700, now.strip.w * 2 + 60));
        await ctx.close();
      }
    }
  }

  // ------------------------------------------------------------------ 2 · the Dictionary panel
  if (want("panels")) {
    for (const theme of ["light", "dark"]) {
      for (const vp of ["desktop", "phone"]) {
        // CURRENT: the same card where it lives today (the Wording tab, scrolled to the top)
        const { ctx, p } = await open(b, theme, vp);
        const before = await b64(p);
        await ctx.close();
        // NEW: the Dictionary tab
        const { ctx: c2, p: p2 } = await open(b, theme, vp);
        await inject(p2, { tab: "dictionary" });
        await wait(p2, 500);
        const after = await b64(p2);
        const info = await p2.evaluate(() => {
          const panel = document.getElementById("stpanel-dictionary");
          const card = panel.querySelector(".card.voc");
          const x = card.getBoundingClientRect();
          return { cardW: Math.round(x.width), cardH: Math.round(x.height), panelH: Math.round(panel.getBoundingClientRect().height), rows: panel.querySelectorAll(".voc-list > li.voc-row").length, heading: panel.querySelector("h2").textContent };
        });
        measure[`dict-${vp}-${theme}`] = info;
        console.log(`== DICTIONARY ${vp} ${theme}`, JSON.stringify(info));
        await compose(b, path.join(OUT, `51-dictionary-${vp}-${theme}.png`), before, after,
          `CURRENT · inside the Wording tab`, `NEW · System → Dictionary`, vp === "phone" ? 1600 : 5120);
        await c2.close();
      }
    }
  }

  // ------------------------------------------------------------------ 3 · the Wording panel (left behind)
  if (want("panels")) {
    for (const theme of ["light", "dark"]) {
      for (const vp of ["desktop", "phone"]) {
        const { ctx, p } = await open(b, theme, vp);
        // CURRENT: the Wording tab as shipped (Vocabulary + Text model + Clean up)
        const before = await b64(p);
        await ctx.close();
        const { ctx: c2, p: p2 } = await open(b, theme, vp);
        await inject(p2, { tab: "text" });
        await wait(p2, 500);
        const after = await b64(p2);
        const info = await p2.evaluate(() => {
          const panel = document.getElementById("stpanel-text");
          return [...panel.querySelectorAll(":scope > *")].map((n) => { const x = n.getBoundingClientRect(); return { cls: String(n.className).slice(0, 22), x: Math.round(x.x), w: Math.round(x.width), h: Math.round(x.height) }; })
            .concat([...panel.querySelectorAll(".voc-side > *")].map((n) => { const x = n.getBoundingClientRect(); return { cls: "side:" + String(n.className).slice(0, 20), x: Math.round(x.x), w: Math.round(x.width), h: Math.round(x.height) }; }));
        });
        measure[`wording-${vp}-${theme}`] = info;
        console.log(`== WORDING ${vp} ${theme}`, JSON.stringify(info));
        await compose(b, path.join(OUT, `51-wording-${vp}-${theme}.png`), before, after,
          `CURRENT · five tabs · Vocabulary + Text model + Clean up`, `NEW · six tabs · Wording = Text model + Clean up`, vp === "phone" ? 1600 : 5120);
        await c2.close();
      }
    }
  }

  // ------------------------------------------------------------------ 4 · the three 390 px options
  if (want("options")) {
    for (const theme of ["light", "dark"]) {
      const shots = [];
      for (const opt of ["a", "b", "c"]) {
        const { ctx, p } = await open(b, theme, "phone");
        await inject(p, { tab: "dictionary" });
        const clipH = await p.evaluate(() => {
          const bar = document.querySelector(".stbar");
          return Math.round(bar.getBoundingClientRect().bottom + 14);
        });
        if (opt !== "a") {
          await p.evaluate((m) => {
            const list = document.querySelector(".sttabs");
            const st = document.createElement("style");
            st.id = `opt-${m}`;
            st.textContent = m === "b"
              ? `.sttabs [role=tab]{ flex:1 1 calc(33.333% - 4px); height:40px; padding:0 6px; font-size:12.5px; justify-content:center; gap:5px; }
                 .sttabs .stcnt{ min-width:12px; height:15px; font-size:10px; }`
              : `.sttabs{ flex-wrap:nowrap !important; overflow-x:auto; scrollbar-width:none; width:100%; }
                 .sttabs::-webkit-scrollbar{ display:none }
                 .sttabs [role=tab]{ flex:0 0 auto; }`;
            document.head.append(st);
            void list;
          }, opt);
          await wait(p, 300);
        }
        const g = await p.evaluate(GEOM);
        measure[`opt-${opt}-phone-${theme}`] = g;
        console.log(`== OPTION ${opt} phone ${theme}: rows ${g.rows} · strip ${g.strip.h}px · content ${g.stripContentWidth} · targets ${g.minTarget}`);
        shots.push([`${opt.toUpperCase()} · ${g.rows} row${g.rows > 1 ? "s" : ""} · ${g.strip.h} px${opt === "c" ? ` · ${g.stripContentWidth - g.strip.w} px hidden` : ""}`, await b64(p, { clip: { x: 0, y: 0, width: 390, height: clipH } })]);
        await ctx.close();
      }
      await row(b, path.join(OUT, `51-phone-options-${theme}.png`), shots, 1600);
    }
  }

  // ------------------------------------------------------------------ 5 · deep links, keyboard, remembered
  if (want("links")) {
    const shots = [];
    // (a) today's link still works: no injection at all
    {
      const { ctx, p } = await open(b, "light", "desktop", "/#/system?tab=text");
      const st = await p.evaluate(() => ({ sel: (document.querySelector(".sttabs [aria-selected=true]") || {}).textContent, url: location.hash }));
      measure["link-text-shipped"] = st;
      console.log(`== LINK ?tab=text (no prototype) → ${st.sel} · ${st.url}`);
      const box = await p.locator(".stbar").boundingBox();
      shots.push([`#/system?tab=text · shipped router, nothing injected → "${st.sel}" · URL ${st.url}`, await b64(p, { clip: { x: 0, y: 0, width: 2560, height: Math.round(box.y + box.height + 14) } })]);
      await ctx.close();
    }
    // (b) ?tab=dictionary with `dictionary` registered (the prototype stands in for the one-line SYSTEM_TABS change)
    {
      const { ctx, p } = await open(b, "light", "desktop", "/#/system?tab=dictionary");
      await inject(p, { tab: "dictionary" });
      await wait(p, 400);
      const st = await p.evaluate(() => ({
        sel: (document.querySelector(".sttabs [aria-selected=true]") || {}).textContent,
        url: location.hash,
        remembered: (() => { try { return localStorage.getItem("system.tab"); } catch { return null; } })(),
      }));
      measure["link-dictionary-proto"] = st;
      console.log(`== LINK ?tab=dictionary → ${st.sel} · ${st.url} · remembered ${st.remembered}`);
      const box = await p.locator(".stbar").boundingBox();
      shots.push([`#/system?tab=dictionary · with the id registered → "${st.sel}" · URL ${st.url} · remembered "${st.remembered}"`, await b64(p, { clip: { x: 0, y: 0, width: 2560, height: Math.round(box.y + box.height + 14) } })]);
      await ctx.close();
    }
    // (c) an unknown id, today's rule: This machine, URL normalised (unchanged by #51)
    {
      const { ctx, p } = await open(b, "light", "desktop", "/#/system?tab=nonsense");
      const st = await p.evaluate(() => ({ sel: (document.querySelector(".sttabs [aria-selected=true]") || {}).textContent, url: location.hash }));
      measure["link-unknown"] = st;
      const box = await p.locator(".stbar").boundingBox();
      shots.push([`#/system?tab=nonsense · smuggled in via clip · still "#/system" (This machine) — untouched rule`, await b64(p, { clip: { x: 0, y: 0, width: 2560, height: Math.round(box.y + box.height + 14) } })]);
      await ctx.close();
    }
    // keyboard + focus ring on the new tab
    {
      const { ctx, p } = await open(b, "light", "desktop");
      await inject(p, { tab: "dictionary" });
      await wait(p, 300);
      await p.focus("#sttab-storage");
      await p.keyboard.press("ArrowRight");
      await wait(p, 350);
      const kb = await p.evaluate(() => ({
        sel: (document.querySelector(".sttabs [aria-selected=true]") || {}).textContent,
        focused: document.activeElement.id,
        ring: getComputedStyle(document.activeElement).outlineWidth + " " + getComputedStyle(document.activeElement).outlineColor,
      }));
      measure.keyboard = kb;
      console.log("== KEYBOARD", JSON.stringify(kb));
      await p.keyboard.press("End");
      await wait(p, 300);
      const end = await p.evaluate(() => ({
        sel: (document.querySelector(".sttabs [aria-selected=true]") || {}).textContent,
        focused: document.activeElement.id,
        ring: getComputedStyle(document.activeElement).outlineWidth,
      }));
      measure.keyboardEnd = end;
      const box = await p.locator(".stbar").boundingBox();
      shots.push([`ArrowRight from "Storage & access" → "${kb.sel}" · focus ${kb.focused} · outline ${kb.ring}; then End → "${end.sel}"`, await b64(p, { clip: { x: 0, y: 0, width: 2560, height: Math.round(box.y + box.height + 14) } })]);
      await ctx.close();
    }
    await stack(b, path.join(OUT, "51-links-and-keys-light.png"), shots, 2600);
  }

  fs.writeFileSync(path.join(OUT, "measure.json"), JSON.stringify(measure, null, 1));
  await b.close();
  console.log("\nwrote", path.join(OUT, "measure.json"));
})();
