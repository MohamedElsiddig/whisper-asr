/**
 * #46 — Cleaned vs original. CURRENT (the real job page, today's Original | Cleaned switch) vs NEW (the
 * injected dedicated pair view), plus the states sheet and the measurements.
 *
 *   APP_PORT=8010 design/whisper-ui/tools/run.sh p46-review.cjs            # everything
 *   APP_PORT=8010 ONLY=measure design/whisper-ui/tools/run.sh p46-review.cjs
 *   APP_PORT=8010 ONLY=pairs,states design/whisper-ui/tools/run.sh p46-review.cjs
 *   DARK=1 … only the dark captures.   THEME=light …
 *
 * 2× device pixels, light + dark, 2560×1440 and 390×844. Pairs are composed at the native pixel width
 * (2 × 5120 + gutter for desktop, 2 × 780 + gutter for phone) — never downscaled.
 *
 * CURRENT is the real app on the real job. Every clean-up *mutation* is intercepted (PATCH/POST/DELETE on
 * /api/jobs/…) and answered with the job's own GET payload, so a capture can never change the archive.
 * The transcript inside the NEW view is SAMPLE DATA (the app's own job is a private recording).
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");

const APP = process.env.APP_URL || `http://host.docker.internal:${process.env.APP_PORT || 8010}`;
const JOB = process.env.JOB || "<job-id>";
const ROOT = path.resolve(__dirname, "..");
const OUT = path.join(ROOT, "review-out/p46-cleanup-pair");
const C46 = fs.readFileSync(path.join(ROOT, "changes/46-cleanup-pair.js"), "utf8");
fs.mkdirSync(OUT, { recursive: true });
const ONLY = process.env.ONLY || "";
const THEME = process.env.THEME || "";
const want = (g) => !ONLY || ONLY.split(",").includes(g);
const themes = () => (THEME ? [THEME] : process.env.DARK ? ["dark"] : ["light", "dark"]);
const wait = (p, ms) => p.waitForTimeout(ms);
const VP = { desktop: { width: 2560, height: 1440 }, phone: { width: 390, height: 844 } };
let b;
let jobJson = null;

/* ---------------------------------------------------------------- page helpers */
async function open({ theme, vp, intercept = true }) {
  const ctx = await b.newContext({ viewport: vp, deviceScaleFactor: 2, colorScheme: theme });
  await ctx.addInitScript((t) => {
    try {
      localStorage.setItem("theme", t);
    } catch (e) {}
  }, theme);
  if (intercept) {
    await ctx.route("**/api/jobs/**", async (route) => {
      const m = route.request().method();
      if (m === "GET" || m === "HEAD") return route.continue();
      if (m === "DELETE") return route.fulfill({ status: 204, body: "" });
      return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(jobJson || {}) });
    });
    await ctx.route("**/api/textmodel**", (route) => (route.request().method() === "GET" ? route.continue() : route.fulfill({ status: 200, contentType: "application/json", body: "{}" })));
  }
  const p = await ctx.newPage();
  p.on("pageerror", (e) => console.log("   !! pageerror", e.message));
  for (let i = 0; i < 4; i++) {
    try {
      await p.goto(`${APP}/#/job/${JOB}`, { waitUntil: "load", timeout: 30000 });
      break;
    } catch (e) {
      if (i === 3) throw e;
      await wait(p, 2000);
    }
  }
  await wait(p, 2600);
  await p.evaluate((t) => {
    document.documentElement.dataset.theme = t;
  }, theme);
  await wait(p, 300);
  return { ctx, p };
}

/** Swap the job page's real state line for another real state (only the words/classes change). */
const NOTE_STALE = `(() => {
  const n = document.querySelector(".cunote");
  if (!n) return "no note";
  n.className = "cunote info";
  n.innerHTML = '<svg class="i" aria-hidden="true"><use href="#i-note"></use></svg><span>3 lines edited since the clean-up.</span><span class="sp"></span>';
  return n.innerText;
})()`;
const NOTE_FAILED = `(() => {
  const n = document.querySelector(".cunote");
  if (!n) return "no note";
  n.className = "cunote err";
  n.setAttribute("role", "alert");
  n.innerHTML = '<svg class="i" aria-hidden="true"><use href="#i-alert"></use></svg><span><b>Clean up failed</b> — the original transcript is unchanged.</span><span class="sp"></span><button type="button" class="btn sm">Try again</button><button type="button" class="iconbtn" aria-label="Dismiss"><svg class="i" aria-hidden="true"><use href="#i-x"></use></svg></button>';
  return n.innerText;
})()`;
/** Today's running state: the Text group loses the switch and shows the spinner + batch count, the bar
 *  grows its 2 px progress line (ExportBar's own markup). */
const RUNNING = `(() => {
  const g = document.querySelector(".tgrp-text");
  if (!g) return "no text group";
  g.innerHTML = '<span class="tlab" aria-hidden="true">Text</span><button type="button" class="btn sm cl-btn" aria-disabled="true"><span class="spin" aria-hidden="true"></span><span aria-live="polite">Cleaning up</span><span class="cnt">3/7</span></button>';
  const bar = document.querySelector(".actsbar");
  if (bar) { bar.classList.add("clrun"); bar.style.setProperty("--clp", "43%"); }
  return g.innerText;
})()`;

/** The job card's top edge, as the card element (the shell is identical on both sides). */
/**
 * Screenshot one card, flush to the top of the viewport, cropped to `cssH` css px (or the whole card).
 *
 * Element screenshots are not usable here: `.main` is the scroller (not the window), and for a card
 * taller than the viewport Playwright's stitched capture lands on the wrong offset. Scrolling the card
 * to y = 0 and clipping a plain viewport screenshot is exact, and it keeps the 2× pixels.
 */
async function cardShot(p, sel, cssH) {
  for (let i = 0; i < 4; i++) {
    const moved = await p.evaluate((s) => {
      const el = document.querySelector(s);
      const main = document.querySelector(".main");
      if (!el || !main) return false;
      const top = el.getBoundingClientRect().top;
      if (Math.abs(top) < 2) return false;
      main.scrollTop += top;
      return true;
    }, sel);
    await wait(p, 250);
    if (!moved) break;
  }
  const box = await p.evaluate((s) => {
    const r = document.querySelector(s).getBoundingClientRect();
    return { x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height) };
  }, sel);
  const h = Math.min(cssH || box.h, box.h);
  const buf = await p.screenshot({ clip: { x: box.x, y: Math.max(0, box.y), width: box.w, height: h } });
  return { buf, box: { ...box, h } };
}

async function capCurrent(theme, vpName, { mode = "original", note = null, running = false } = {}, cssH = null) {
  const { ctx, p } = await open({ theme, vp: VP[vpName] });
  if (running) await p.evaluate(RUNNING);
  if (note) await p.evaluate(note === "stale" ? NOTE_STALE : NOTE_FAILED);
  if (mode === "cleaned") {
    const seg = await p.$(".tgrp-text .seg.vt button:nth-child(2)");
    if (seg) await seg.click();
    await wait(p, 700);
  }
  await wait(p, 200);
  const shot = await cardShot(p, "#p-transcribe .card.job", cssH);
  await ctx.close();
  return shot;
}

async function capNew(theme, vpName, state, cssH = null) {
  const full = state === "picker" && vpName === "phone"; // the picker is a fixed bottom sheet, wider than the card
  const { ctx, p } = await open({ theme, vp: VP[vpName] });
  await p.evaluate((s) => {
    window.__C46 = { state: s };
  }, state);
  await p.addScriptTag({ content: C46 });
  await wait(p, 450);
  await p.evaluate(() => {
    window.scrollTo(0, 0);
    if (window.__c46mount && !document.getElementById("p-cleanup")) window.__c46mount();
  });
  await wait(p, 350);
  const shot = full
    ? { buf: await p.screenshot({ clip: { x: 0, y: 0, width: VP[vpName].width, height: VP[vpName].height } }), box: null }
    : await cardShot(p, "#p-cleanup .card", cssH);
  const buf = shot.buf;
  const info = await p.evaluate(() => {
    const r = (el) => (el ? { w: Math.round(el.getBoundingClientRect().width), h: Math.round(el.getBoundingClientRect().height), top: Math.round(el.getBoundingClientRect().top) } : null);
    const card = document.querySelector("#p-cleanup .card");
    return {
      card: r(card),
      ch: r(document.querySelector(".cpair .ch")),
      strip: r(document.querySelector(".cpair .cstrip")),
      note: r(document.querySelector(".cpair .cunote")),
      tool: r(document.querySelector(".cpair .ctool")),
      grid: r(document.querySelector(".cpair .cgrid")),
      hd: r(document.querySelector(".cpair .crow.hd")),
      row: r(document.querySelector(".cpair .crow:not(.hd)")),
      foot: r(document.querySelector(".cpair .foot")),
      pop: r(document.querySelector(".cpair .pkpop")),
      runpop: r(document.querySelector(".cpair .runpop")),
      prose: r(document.querySelector(".cpair .cswap") || document.querySelector(".cpair .cprog") || document.querySelector(".cpair .cstart")),
      page: { sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth },
    };
  });
  await ctx.close();
  return { buf, info, box: shot.box };
}

/** The same, for the states sheet — no DOM readings. */
async function capNewCard(theme, vpName, state, cssH = null) {
  return capNew(theme, vpName, state, cssH);
}

/* ---------------------------------------------------------------- composition */
const b64 = (buf) => buf.toString("base64");

/** Crop = a fixed-height clipping box around the native-size image, so no pixel is rescaled. */
const frame = (buf, cropH) =>
  cropH
    ? `<div style="height:${cropH * 2}px;overflow:hidden;border-radius:6px;border:1px solid #1e293b"><img style="display:block" src="data:image/png;base64,${b64(buf)}"></div>`
    : `<img style="display:block;border-radius:6px;border:1px solid #1e293b" src="data:image/png;base64,${b64(buf)}">`;

/**
 * Two columns at their native pixel size (never rescaled): CURRENT on the left, NEW on the right.
 * The two cards have different widths on purpose — the job card is 1930 css px, the dedicated page 2284
 * (a plain `.page` with no KPI/recorder row, exactly like Compare), so the smaller one is centred.
 */
/** Widest image in the set, in device pixels (decoded through a throwaway page). */
async function widest(cells) {
  const c = await b.newContext({ deviceScaleFactor: 1 });
  const p = await c.newPage();
  await p.setContent(`<body style="margin:0">${cells.map((x, i) => `<img id="w${i}" src="data:image/png;base64,${b64(x.buf)}">`).join("")}</body>`);
  await p.waitForFunction((n) => [...document.images].length === n && [...document.images].every((i) => i.complete && i.naturalWidth), cells.length);
  const w = await p.evaluate(() => Math.max(...[...document.images].map((i) => i.naturalWidth)));
  await c.close();
  return w;
}

async function composePair(file, left, right) {
  const c = await b.newContext({ deviceScaleFactor: 1 });
  const p = await c.newPage();
  await p.setViewportSize({ width: 1200, height: 800 });
  const cell = (o) => `<div><div style="display:flex;gap:8px;align-items:baseline;margin:0 0 8px">
      <span style="font-size:12px;letter-spacing:.06em;text-transform:uppercase;color:${o.accent ? "#93c5fd" : "#94a3b8"}">${o.label}</span>
      <span style="font-weight:400;font-size:12px;color:#7c8798">${o.sub || ""}</span></div>
      ${frame(o.buf, o.cropH)}</div>`;
  await p.setContent(`<!doctype html><meta charset="utf-8"><body style="margin:0;background:#0f172a;color:#e8eaf0;
    font:600 13px/1.35 system-ui,-apple-system,'DejaVu Sans',sans-serif;padding:18px">
    <div style="display:flex;gap:18px;align-items:flex-start">${cell(left)}${cell(right)}</div></body>`);
  await p.waitForFunction(() => [...document.images].every((i) => i.complete && i.naturalWidth > 0));
  await wait(p, 300);
  await p.screenshot({ path: file, fullPage: true });
  const sz = await p.evaluate(() => [document.documentElement.scrollWidth, document.documentElement.scrollHeight]);
  await c.close();
  console.log("  ✓", path.relative(ROOT, file), sz.join("×"));
}

/** One column of full-width state cells, at native size. */
async function composeColumn(file, cells, title) {
  const c = await b.newContext({ deviceScaleFactor: 1 });
  const p = await c.newPage();
  // Hug the widest cell: one column, native width, nothing rescaled.
  const wide = await widest(cells);
  await p.setViewportSize({ width: wide + 36, height: 800 });
  await p.setContent(`<!doctype html><meta charset="utf-8"><body style="margin:0;background:#0f172a;color:#e8eaf0;
    font:600 13px/1.35 system-ui,-apple-system,'DejaVu Sans',sans-serif;padding:18px">
    <div style="font-size:13px;color:#94a3b8;margin:0 0 14px">${title}</div>
    ${cells
      .map(
        (c2) => `<div style="margin:0 0 18px"><div style="display:flex;gap:10px;align-items:baseline;margin:0 0 7px">
        <span style="font-size:12px;letter-spacing:.06em;text-transform:uppercase;color:#93c5fd">${c2.label}</span>
        <span style="font-weight:400;font-size:12.5px;color:#94a3b8">${c2.sub || ""}</span></div>
        ${frame(c2.buf, c2.cropH)}</div>`,
      )
      .join("")}
    </body>`);
  await p.waitForFunction(() => [...document.images].every((i) => i.complete && i.naturalWidth > 0));
  await wait(p, 300);
  await p.screenshot({ path: file, fullPage: true });
  const sz = await p.evaluate(() => [document.documentElement.scrollWidth, document.documentElement.scrollHeight]);
  await c.close();
  console.log("  ✓", path.relative(ROOT, file), sz.join("×"));
}

/** Raw (uncomposed) captures, for inspection and for the sheet's crops. */
async function raw() {
  const dir = path.join(OUT, "_raw");
  fs.mkdirSync(dir, { recursive: true });
  for (const theme of themes()) {
    for (const vpName of ["desktop", "phone"]) {
      const R = await capNew(theme, vpName, "done");
      fs.writeFileSync(path.join(dir, `new-done-${VP[vpName].width}-${theme}.png`), R.buf);
      const L = await capCurrent(theme, vpName, { mode: "cleaned" });
      fs.writeFileSync(path.join(dir, `cur-card-${VP[vpName].width}-${theme}.png`), L.buf);
      console.log("  ✓ raw", vpName, theme);
    }
  }
}

/* ---------------------------------------------------------------- the proposals, one at a time */
const PAIRS = [
  // name, CURRENT opts, NEW state, viewport, cropH (css px of the card top, null = whole card), caption
  ["46a-today", { mode: "original" }, { state: "done" }, "desktop", 470, "today: the original, with a note offering the flip"],
  ["46a-today-flipped", { mode: "cleaned" }, { state: "done" }, "desktop", 470, "today: flipped to Cleaned — the original is gone from the screen"],
  ["46b-pair", { mode: "cleaned" }, { state: "done" }, "desktop", null, "the whole card"],
  ["46c-picker", { mode: "cleaned" }, { state: "picker" }, "desktop", 620, "the per-run model picker"],
  ["46d-attribution", { mode: "cleaned", note: "stale" }, { state: "stale-edits" }, "desktop", 330, "attribution + the stale line"],
  ["46e-running", { running: true }, { state: "running-again" }, "desktop", 470, "Stop, and the previous copy kept while it runs"],
  ["46f-failed", { note: "failed" }, { state: "failed-again" }, "desktop", 330, "a failed re-run must not claim the old copy"],
  ["46g-swapped", { mode: "cleaned" }, { state: "stale-transcript" }, "desktop", 330, "a swapped transcript"],
  ["46h-phone", { mode: "cleaned" }, { state: "done" }, "phone", 620, "phone, first screen"],
  ["46i-phone-picker", { mode: "cleaned" }, { state: "picker" }, "phone", 620, "phone, the picker"],
];

const SUBS = {
  "46a-today": ["CURRENT · the job page", "the Original | Cleaned switch in the toolbar"],
  "46a-today-flipped": ["CURRENT · flipped to Cleaned", "one column at a time"],
  "46b-pair": ["CURRENT · Cleaned only", "the full job card"],
  "46c-picker": ["CURRENT · the model lives in System → Wording", "no per-run choice"],
  "46d-attribution": ["CURRENT · no attribution, no action on the stale line", "the job card"],
  "46e-running": ["CURRENT · Cleaning up 3/7, no way to stop", "the job card"],
  "46f-failed": ["CURRENT · the failure says nothing about which copy is on screen", "the job card"],
  "46g-swapped": ["CURRENT · nothing signals a stale copy after a transcript swap", "the job card"],
  "46h-phone": ["CURRENT · Cleaned at 390", "one column, the original is a flip away"],
  "46i-phone-picker": ["CURRENT · Cleaned at 390", "no model choice here"],
};

async function pairs() {
  for (const theme of themes()) {
    for (const [name, cur, nw, vpName, cropH] of PAIRS) {
      const file = path.join(OUT, `${name}-${VP[vpName].width}-${theme}.png`);
      if (fs.existsSync(file) && process.env.FORCE !== "1") {
        console.log("  · skip", path.basename(file));
        continue;
      }
      console.log("·", name, vpName, theme);
      const L = await capCurrent(theme, vpName, cur, cropH);
      const R = await capNew(theme, vpName, nw.state, cropH);
      await composePair(
        file,
        { buf: L.buf, label: SUBS[name][0], sub: SUBS[name][1] },
        { buf: R.buf, label: "NEW · #/cleanup/{id}", sub: "cleaned vs original, both on screen", accent: true },
      );
    }
  }
}

const STATES = [
  ["done", "A clean-up exists", "original left, cleaned right — the pair"],
  ["onlydiff", "Only differences (7)", "the same grid, filtered"],
  ["picker", "Model picker open", "four sources, a per-run override, Make it my default"],
  ["nocopy", "No clean-up yet", "the start block + Clean up transcript"],
  ["running", "First run", "progress + Stop, no grid"],
  ["running-again", "Re-run", "the previous copy stays on screen"],
  ["failed", "First run failed", "the model's reason + Try again / Change model"],
  ["failed-again", "Re-run failed", "the copy below is still the earlier model's"],
  ["stale-edits", "Stale · edits", "3 lines edited since this clean-up"],
  ["stale-filter", "Stale · hidden lines shown", "the copy doesn't cover them"],
  ["stale-transcript", "Stale · swapped transcript", "the banner replaces the grid"],
  ["confirm-reclean", "Re-clean confirm", "the cleaned text is replaced, the original stays"],
  ["confirm-cloud", "Cloud confirm", "names the provider; the text leaves the machine"],
  ["notready", "Model gone", "the copy's model is not on this machine"],
  ["runs", "Run log", "attribution history"],
  ["empty", "No transcript", "nothing to clean up"],
];

async function states() {
  for (const theme of themes()) {
    for (const [half, from, to] of [["1", 0, 8], ["2", 8, 16]]) {
      const cells = [];
      for (const [state, label, sub] of STATES.slice(from, to)) {
        console.log("· state", state, theme);
        const { buf } = await capNewCard(theme, "desktop", state, 430);
        cells.push({ buf, label, sub });
      }
      await composeColumn(path.join(OUT, `46-states-${half}-2560-${theme}.png`), cells, `#46 · states ${half}/2 · 2560 × 1440, 2×, ${theme} — sample transcript, real machine (RTX 4070 Laptop, 8.0 GB)`);
    }
    const phone = [];
    for (const state of ["done", "picker", "running-again", "stale-transcript", "confirm-reclean", "failed-again"]) {
      const { buf } = await capNewCard(theme, "phone", state, 700);
      phone.push({ buf, label: state });
    }
    await composeColumn(path.join(OUT, `46-states-390-${theme}.png`), phone, `#46 · phone 390 × 844, 2×, ${theme}`);
  }
}

async function measure() {
  const out = {};
  for (const theme of ["light", "dark"]) {
    const cur = await capCurrent(theme, "desktop", { mode: "cleaned" });
    const done = await capNew(theme, "desktop", "done");
    const pick = await capNew(theme, "desktop", "picker");
    const stale = await capNew(theme, "desktop", "stale-edits");
    const curPhone = await capCurrent(theme, "phone", { mode: "cleaned" });
    const pdone = await capNew(theme, "phone", "done");
    const ppick = await capNew(theme, "phone", "picker");
    out[theme] = {
      currentCard: cur.box,
      newDesktop: done.info,
      picker: { pop: pick.info.pop },
      staleNote: stale.info.note,
      phone: { currentCard: curPhone.box, card: pdone.info.card, tool: pdone.info.tool, pop: ppick.info.pop, page: pdone.info.page },
    };
    console.log(theme, JSON.stringify(out[theme], null, 1));
  }
  fs.writeFileSync(path.join(OUT, "measurements.json"), JSON.stringify(out, null, 1));
}

(async () => {
  b = await chromium.launch();
  jobJson = await (await fetch(`${APP}/api/jobs/${JOB}`)).json();
  if (want("measure")) await measure();
  if (want("raw")) await raw();
  if (want("pairs")) await pairs();
  if (want("states")) await states();
  await b.close();
})();
