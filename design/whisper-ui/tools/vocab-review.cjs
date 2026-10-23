/**
 * #33 "Text" tab + Vocabulary card — CURRENT vs NEW review captures, taken on the real console.
 *
 *   APP_PORT=8010 design/whisper-ui/tools/run.sh vocab-review.cjs
 *   APP_PORT=8010 ONLY=states design/whisper-ui/tools/run.sh vocab-review.cjs   # one group
 *
 * CURRENT = the real System page (change 32's four tabs shipped) on Storage & access — the section
 *           the new tab follows.
 * NEW     = the same page after design/whisper-ui/changes/33-text-tab-vocabulary.js is injected,
 *           with the Text tab open and the Vocabulary card in it. Nothing is written to the app.
 * 2x (HD), 2560x1440 and 390x844, light + dark.
 *
 * The vocabulary backend does not exist yet: every term in these images is SAMPLE DATA.
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");

const APP = process.env.APP_URL || `http://host.docker.internal:${process.env.APP_PORT || 8010}`;
const ROOT = path.resolve(__dirname, "..");
const OUT = path.join(ROOT, "review-out/p38-vocabulary");
const INJECT = fs.readFileSync(path.join(ROOT, "changes/33-text-tab-vocabulary.js"), "utf8");
fs.mkdirSync(OUT, { recursive: true });

const VP = { desktop: { width: 2560, height: 1440 }, phone: { width: 390, height: 844 }, narrow: { width: 1280, height: 800 } };
const ONLY = process.env.ONLY || "";
const wait = (p, ms) => p.waitForTimeout(ms);
const want = (g) => !ONLY || ONLY.split(",").includes(g);
const measure = {};

let b;

async function open(theme, vp, hash = "/#/system?tab=storage") {
  const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, colorScheme: theme });
  await ctx.addInitScript((t) => {
    try { localStorage.setItem("theme", t); } catch (e) { /* private mode */ }
  }, theme);
  const p = await ctx.newPage();
  p.on("pageerror", (e) => console.log("   !! pageerror", e.message));
  for (let i = 0; i < 3; i++) {
    try { await p.goto(APP + hash, { waitUntil: "load", timeout: 30000 }); break; }
    catch (e) { if (i === 2) throw e; await wait(p, 1500); }
  }
  await p.waitForSelector(".sttabs", { timeout: 20000 }).catch(() => {});
  await wait(p, 2200);
  return { ctx, p };
}

/** Inject the proposal. opts = { state, order, tab, filter } */
async function inject(p, opts = {}) {
  await p.evaluate((o) => { window.__V = o; window.__V33_APPLIED = false; }, Object.assign({ tab: "text" }, opts));
  await p.addScriptTag({ content: INJECT });
  await p.waitForFunction(() => window.__V33_APPLIED === true, null, { timeout: 15000 })
    .catch(() => console.log("!! injection did not finish", JSON.stringify(opts)));
  await wait(p, 420);
}

const b64 = (buf) => buf.toString("base64");

async function compose(file, left, right, ll, rl, width) {
  const c = await b.newPage();
  await c.setViewportSize({ width, height: 700 });
  await c.setContent(`<body style="margin:0;background:#0f172a;font:600 22px Inter,system-ui;color:#fff;display:flex;gap:28px;padding:22px;align-items:flex-start">
    <div style="flex:1;min-width:0"><div style="margin-bottom:10px">${ll}</div><img style="width:100%;border-radius:8px;display:block" src="data:image/png;base64,${left}"></div>
    <div style="flex:1;min-width:0"><div style="margin-bottom:10px;color:#93c5fd">${rl}</div><img style="width:100%;border-radius:8px;display:block" src="data:image/png;base64,${right}"></div></body>`);
  await wait(c, 150);
  await c.screenshot({ path: file, fullPage: true });
  await c.close();
  console.log(path.basename(file));
}

/** One image, labelled, e.g. a strip crop or a card crop. */
async function labelled(file, img, caption, sub, width, pad = 20) {
  const c = await b.newPage();
  await c.setViewportSize({ width, height: 240 });
  await c.setContent(`<body style="margin:0;background:#0f172a;padding:${pad}px">
    <div style="color:#93c5fd;font:600 20px Inter,system-ui">${caption}</div>
    ${sub ? `<div style="color:#c7d2fe;font:500 15px Inter,system-ui;margin:5px 0 12px">${sub}</div>` : '<div style="height:10px"></div>'}
    <img style="border-radius:8px;display:block;max-width:100%" src="data:image/png;base64,${img}"></body>`);
  await wait(c, 120);
  await c.screenshot({ path: file, fullPage: true });
  await c.close();
  console.log(path.basename(file));
}

/** Stack labelled 2x crops at natural size (used for the tab strip, which is small and must stay sharp). */
async function stack(file, shots, width) {
  const c = await b.newPage();
  await c.setViewportSize({ width, height: 400 });
  await c.setContent(`<body style="margin:0;background:#0f172a;padding:18px;font:600 19px Inter,system-ui;color:#fff">
    ${shots.map(([l, s, sub], i) => `<div style="${i ? "margin-top:22px" : ""}">
      <div style="${i ? "color:#93c5fd" : ""}">${l}</div>
      ${sub ? `<div style="color:#8fa7c9;font:400 14px Inter,system-ui;margin:3px 0 8px">${sub}</div>` : '<div style="height:7px"></div>'}
      <img style="border-radius:8px;display:block;border:1px solid #24365a" src="data:image/png;base64,${s}"></div>`).join("")}
  </body>`);
  await wait(c, 150);
  await c.screenshot({ path: file, fullPage: true });
  await c.close();
  console.log(path.basename(file));
}

async function grid(file, cols, width, shots) {
  const c = await b.newPage();
  await c.setViewportSize({ width, height: 700 });
  await c.setContent(`<body style="margin:0;background:#0f172a;font:600 20px Inter,system-ui;color:#fff;padding:20px">
    <div style="display:grid;grid-template-columns:repeat(${cols},1fr);gap:20px;align-items:start">
    ${shots.map(([l, s, note]) => `<div><div style="margin-bottom:4px;color:#93c5fd">${l}</div>
      ${note ? `<div style="margin-bottom:8px;color:#8fa7c9;font:400 14px Inter,system-ui">${note}</div>` : '<div style="height:5px"></div>'}
      <img style="width:100%;border-radius:8px;display:block;border:1px solid #24365a" src="data:image/png;base64,${s}"></div>`).join("")}
    </div></body>`);
  await wait(c, 150);
  await c.screenshot({ path: file, fullPage: true });
  await c.close();
  console.log(path.basename(file));
}

/** The tab-strip band only (page column, no sidebar), 2x. */
async function stripClip(p) {
  const bar = await p.locator(".stbar").boundingBox();
  const tabs = await p.locator(".sttabs").boundingBox();
  const page = await p.locator("#p-system").boundingBox();
  const x = Math.max(0, Math.round(page.x) - 6);
  return {
    x,
    y: Math.max(0, Math.round(bar.y) - 10),
    width: Math.round(tabs.x + tabs.width + 26 - x),
    height: Math.round(bar.height) + 20,
  };
}

/** Metrics that the spec quotes. */
async function metrics(p) {
  return p.evaluate(() => {
    const r = (el) => {
      if (!el) return null;
      const b = el.getBoundingClientRect();
      return { x: Math.round(b.x), y: Math.round(b.y), w: Math.round(b.width), h: Math.round(b.height) };
    };
    const strip = document.querySelector(".sttabs");
    const tabs = [...strip.querySelectorAll("[role=tab]")].map((t) => ({ id: t.id.replace("sttab-", ""), ...r(t), top: Math.round(t.getBoundingClientRect().top) }));
    const main = document.querySelector(".main");
    const list = document.querySelector(".voc-list");
    return {
      vw: window.innerWidth,
      docScrollW: document.documentElement.scrollWidth,
      strip: r(strip),
      stripRows: new Set(tabs.map((t) => t.top)).size,
      tabs,
      mainScrollH: main ? main.scrollHeight : null,
      pageH: Math.round(document.querySelector("#p-system").getBoundingClientRect().height),
      card: r(document.querySelector(".voc")),
      listScrollH: list ? list.scrollHeight : null,
      listClientH: list ? list.clientHeight : null,
      budget: document.querySelector(".voc-bt") ? document.querySelector(".voc-bt").innerText.replace(/\s+/g, " ").trim() : null,
      rows: document.querySelectorAll(".voc-row").length,
      notSent: document.querySelectorAll(".ns").length,
      tabLabel: document.querySelector("#sttab-text") ? document.querySelector("#sttab-text").innerText.replace(/\s+/g, " ").trim() : null,
      tabAria: document.querySelector("#sttab-text") ? document.querySelector("#sttab-text").getAttribute("aria-label") : null,
      selected: document.querySelector(".sttabs [aria-selected=true]") ? document.querySelector(".sttabs [aria-selected=true]").innerText.replace(/\s+/g, " ").trim() : null,
      hash: location.hash,
    };
  });
}

const STATES = [
  ["loaded", "Loaded — 412 / 550, nothing cut"],
  ["over", "Over budget — 2 terms won't fit"],
  ["over-cut", "Over budget — “won't fit” clicked: only the 2 left out"],
  ["empty", "Empty — first visit"],
  ["import", "Import — paste panel open"],
  ["filtered", "Filtered — “ال”"],
  ["menu", "Export menu open"],
  ["loading", "Loading"],
  ["error", "Error"],
];

(async () => {
  b = await chromium.launch();

  // ---------------------------------------------------------------- CURRENT vs NEW, both widths/themes
  if (want("pair")) {
    for (const theme of ["light", "dark"]) {
      for (const vp of ["desktop", "phone"]) {
        const cur = await open(theme, vp);
        const before = b64(await cur.p.screenshot());
        const cm = await metrics(cur.p);
        await cur.ctx.close();

        const nw = await open(theme, vp);
        await inject(nw.p);
        const after = b64(await nw.p.screenshot());
        const nm = await metrics(nw.p);
        await nw.ctx.close();

        measure[`pair-${vp}-${theme}`] = { current: cm, new: nm };
        await compose(path.join(OUT, `33a-vocab-${vp}-${theme}.png`), before, after,
          `CURRENT · real app · ${vp} · 4 tabs · strip ${cm.strip.h}px`,
          `NEW · #33 · 5 tabs, Text open · strip ${nm.strip.h}px · ${nm.rows} sample terms`,
          vp === "phone" ? 1600 : 5120);
      }
    }
  }

  // ---------------------------------------------------------------- the tab strip, zoomed (2x)
  if (want("strip")) {
    for (const theme of ["light", "dark"]) {
      for (const vp of ["desktop", "phone"]) {
        const clipOf = async (p) => {
          const bar = await p.locator(".stbar").boundingBox();
          const tabs = await p.locator(".sttabs").boundingBox();
          const page = await p.locator("#p-system").boundingBox();
          const x = Math.max(0, Math.round(page.x) - 6);
          return {
            x,
            y: Math.max(0, Math.round(bar.y) - 10),
            width: Math.round(tabs.x + tabs.width + 26 - x),
            height: Math.round(bar.height) + 20,
          };
        };
        const cur = await open(theme, vp);
        const before = b64(await cur.p.screenshot({ clip: await clipOf(cur.p) }));
        const cm = await metrics(cur.p);
        await cur.ctx.close();

        const nw = await open(theme, vp);
        await inject(nw.p);
        const after = b64(await nw.p.screenshot({ clip: await clipOf(nw.p) }));
        const m = await metrics(nw.p);
        await nw.ctx.close();

        measure[`strip-${vp}-${theme}`] = { current: cm, new: m };
        await stack(path.join(OUT, `33b-strip-${vp}-${theme}.png`), [
          ["CURRENT · real app · 4 tabs", before,
            `strip ${cm.strip.h}px · ${vp === "desktop" ? "sticky" : "static"} · tab widths ${cm.tabs.map((t) => t.w).join(" / ")}`],
          ["NEW · 5 tabs — Text with its 25-term chip at the end", after,
            `strip ${m.strip.h}px · ${m.stripRows} row(s) at ${m.vw}px · tab widths ${m.tabs.map((t) => t.w).join(" / ")}`],
        ], Math.min(5120, VP[vp].width * 2 + 40));
      }
    }
  }

  // ---------------------------------------------------------------- the card alone, native 2x
  if (want("card")) {
    for (const theme of ["light", "dark"]) {
      const nw = await open(theme, "desktop");
      await inject(nw.p);
      const box = await nw.p.locator(".voc").boundingBox();
      const img = b64(await nw.p.screenshot({
        clip: { x: Math.round(box.x) - 2, y: Math.round(box.y) - 2, width: Math.round(box.width) + 4, height: Math.round(box.height) + 4 },
      }));
      await nw.ctx.close();
      await labelled(path.join(OUT, `33d-card-desktop-${theme}.png`), img,
        `#33 Vocabulary card · real app, injected · ${theme} · 2x`,
        `${Math.round(box.width)} × ${Math.round(box.height)} px · sample terms (the vocabulary backend is not built yet)`,
        1720);
    }
  }

  // ---------------------------------------------------------------- states, desktop + phone
  if (want("states")) {
    for (const theme of ["light", "dark"]) {
      const shots = [];
      for (const [state, label] of STATES) {
        const nw = await open(theme, "desktop");
        await inject(nw.p, { state });
        const box = await nw.p.locator(".voc").boundingBox();
        const img = b64(await nw.p.screenshot({
          clip: { x: Math.round(box.x) - 2, y: Math.round(box.y) - 2, width: Math.round(box.width) + 4, height: Math.round(box.height) + 4 },
          scale: "css",
        }));
        shots.push([label, img, ""]);
        await nw.ctx.close();
      }
      await grid(path.join(OUT, `33c-states-desktop-${theme}.png`), 2, 5120, shots);
    }

    const shots = [];
    for (const [state, label] of STATES) {
      const nw = await open("light", "phone");
      await inject(nw.p, { state });
      const box = await nw.p.locator(".voc").boundingBox();
      const img = b64(await nw.p.screenshot({
        clip: { x: 0, y: Math.round(box.y) - 2, width: VP.phone.width, height: Math.min(VP.phone.height, Math.round(box.height) + 4) },
        scale: "css",
      }));
      shots.push([label, img, ""]);
      await nw.ctx.close();
    }
    await grid(path.join(OUT, "33c-states-phone-light.png"), 4, 2000, shots);
  }

  // ---------------------------------------------------------------- alternate tab position (order)
  if (want("order")) {
    const cur = await open("light", "desktop");
    const before = b64(await cur.p.screenshot({ clip: await stripClip(cur.p) }));
    await cur.ctx.close();

    const last = await open("light", "desktop");
    await inject(last.p, { order: "last" });
    const imgLast = b64(await last.p.screenshot({ clip: await stripClip(last.p) }));
    await last.ctx.close();

    const early = await open("light", "desktop");
    await inject(early.p, { order: "before-storage" });
    const imgEarly = b64(await early.p.screenshot({ clip: await stripClip(early.p) }));
    await early.ctx.close();

    await stack(path.join(OUT, "33e-order-alt-strip.png"), [
      ["CURRENT · four tabs", before, "the shipped strip"],
      ["NEW · A (recommended): Text appended last — no existing tab moves", imgLast, "the same row, one tab longer"],
      ["NEW · B: Text before Storage & access — text settings next to Documents, housekeeping stays last", imgEarly, "an alternative only if the owner wants the order changed"],
    ], 1400);
  }

  // ---------------------------------------------------------------- 33b: count chip contrast inside the active pill
  if (want("chip")) {
    const p = await open("light", "desktop");
    await p.p.click("#sttab-workers");
    await wait(p.p, 400);
    const clip = async () => {
      const bar = await p.p.locator(".stbar").boundingBox();
      const tabs = await p.p.locator(".sttabs").boundingBox();
      const page = await p.p.locator("#p-system").boundingBox();
      const x = Math.max(0, Math.round(page.x) - 6);
      return { x, y: Math.max(0, Math.round(bar.y) - 10), width: Math.round(tabs.x + tabs.width + 26 - x), height: Math.round(bar.height) + 20 };
    };
    const before = b64(await p.p.screenshot({ clip: await clip() }));
    const beforeColor = await p.p.evaluate(() => getComputedStyle(document.querySelector(".sttabs [aria-selected=true] .stcnt")).color);
    await p.p.addStyleTag({ content: ".sttabs [role=tab][aria-selected=true] .stcnt { color: var(--on-primary); }" });
    await wait(p.p, 300);
    const after = b64(await p.p.screenshot({ clip: await clip() }));
    const afterColor = await p.p.evaluate(() => getComputedStyle(document.querySelector(".sttabs [aria-selected=true] .stcnt")).color);
    await p.ctx.close();
    measure["chip-contrast"] = { beforeColor, afterColor, before: 3.89, after: 5.17 };
    await stack(path.join(OUT, "33h-count-chip-contrast.png"), [
      ["CURRENT (shipped in #32) · chip at 80 % of on-primary · 3.89:1", before, `computed ${beforeColor} — below the 4.5:1 needed at 10.5 px`],
      ["NEW · #33b · chip at solid --on-primary · 5.17:1 light / 7.84:1 dark", after, `computed ${afterColor} — one line of CSS, applies to every tab`],
    ], 1400);
  }

  // ---------------------------------------------------------------- phone alternative: shorter labels, 2 rows
  if (want("short")) {
    const clipTabs = async (p) => {
      const bar = await p.locator(".stbar").boundingBox();
      const tabs = await p.locator(".sttabs").boundingBox();
      return { x: 0, y: Math.max(0, Math.round(bar.y) - 10), width: 390, height: Math.round(bar.height) + 20 };
    };
    const cur = await open("light", "phone");
    const curImg = b64(await cur.p.screenshot({ clip: await clipTabs(cur.p) }));
    const cm = await metrics(cur.p);
    await cur.ctx.close();

    const tall = await open("light", "phone");
    await inject(tall.p);
    const tallImg = b64(await tall.p.screenshot({ clip: await clipTabs(tall.p) }));
    const tm = await metrics(tall.p);
    await tall.ctx.close();

    const short = await open("light", "phone");
    await inject(short.p);
    await short.p.addStyleTag({ content: "@media (max-width: 700px) { .sttabs [role=tab] { flex: 1 1 calc(33.33% - 4px); padding: 0 6px; font-size: 13px; } }" });
    await short.p.evaluate(() => {
      const ren = { "sttab-workers": "Workers", "sttab-storage": "Storage" };
      Object.keys(ren).forEach((id) => {
        const el = document.getElementById(id);
        if (el && el.firstChild) el.firstChild.nodeValue = ren[id];
      });
    });
    await wait(short.p, 300);
    const shortImg = b64(await short.p.screenshot({ clip: await clipTabs(short.p) }));
    const sm = await metrics(short.p);
    await short.ctx.close();

    measure["phone-short"] = { current: cm, tall: tm, short: sm };
    await stack(path.join(OUT, "33g-strip-phone-2rows.png"), [
      ["CURRENT · 4 tabs, 2 × 2 (approved in #32)", curImg, `strip ${cm.strip.h}px`],
      ["NEW · A (as proposed): 5 tabs, 3 rows, Text full width", tallImg, `strip ${tm.strip.h}px — +44px of every phone screen`],
      ["NEW · B: 5 tabs, 2 rows by shortening two labels on a phone only", shortImg, `strip ${sm.strip.h}px — “Workers & models” → “Workers”, “Storage & access” → “Storage”`],
    ], 460);
  }

  // ---------------------------------------------------------------- narrow desktop (1280): does the strip wrap?
  if (want("narrow")) {
    const cur = await open("light", "narrow");
    const before = b64(await cur.p.screenshot());
    const cm = await metrics(cur.p);
    await cur.ctx.close();
    const nw = await open("light", "narrow");
    await inject(nw.p);
    const after = b64(await nw.p.screenshot());
    const nm = await metrics(nw.p);
    await nw.ctx.close();
    measure["narrow-1280-light"] = { current: cm, new: nm };
    await compose(path.join(OUT, "33f-narrow-1280-light.png"), before, after,
      `CURRENT · 1280 × 800 · strip ${cm.strip.h}px, ${cm.stripRows} row(s)`,
      `NEW · strip ${nm.strip.h}px, ${nm.stripRows} row(s) · card ${nm.card.w}px`, 5120);
  }

  // Merge with what is already there: a re-run of one group (ONLY=…) must not wipe the others.
  let prev = {};
  try { prev = JSON.parse(fs.readFileSync(path.join(OUT, "measure.json"), "utf8")); } catch (e) { /* first run */ }
  fs.writeFileSync(path.join(OUT, "measure.json"), JSON.stringify(Object.assign(prev, measure), null, 1));
  await b.close();
  console.log("done");
})();
