/**
 * #49 — Add a custom clean-up model. CURRENT (the live card) vs NEW (approved #47 rows + #49), plus the
 * dialog steps, the row states and the measurements.
 *
 *   APP_PORT=8010 design/whisper-ui/tools/run.sh p49-review.cjs
 *   APP_PORT=8010 ONLY=pairs design/whisper-ui/tools/run.sh p49-review.cjs
 *   APP_PORT=8010 ONLY=states THEME=dark FORCE=1 design/whisper-ui/tools/run.sh p49-review.cjs
 *
 * 2× device pixels, light + dark, 2560×1440 and 390×844. Pairs are composed at the native pixel width
 * (never downscaled). The BASE every change is drawn on top of is the **approved #47 row**
 * (`changes/47-registry.js`), so each pair isolates one #49 change.
 *
 * CURRENT is the real app. Nothing here mutates anything: the prototype is DOM-only and every route is
 * answered from the live `/api/textmodel` payload where a request would be needed.
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");

const APP = process.env.APP_URL || `http://host.docker.internal:${process.env.APP_PORT || 8010}`;
const ROOT = path.resolve(__dirname, "..");
const OUT = path.join(ROOT, "review-out/p49-custom-models");
const C47 = fs.readFileSync(path.join(ROOT, "changes/47-registry.js"), "utf8");
const C49 = fs.readFileSync(path.join(ROOT, "changes/49-custom-models.js"), "utf8");
fs.mkdirSync(OUT, { recursive: true });
const ONLY = process.env.ONLY || "";
const THEME = process.env.THEME || "";
const want = (g) => !ONLY || ONLY.split(",").includes(g);
const themes = () => (THEME ? [THEME] : process.env.DARK ? ["dark"] : ["light", "dark"]);
const wait = (p, ms) => p.waitForTimeout(ms);
const VP = { desktop: { width: 2560, height: 1440 }, phone: { width: 390, height: 844 } };
let b;
/** The live card state: every write is answered with it, so a capture can never change the settings. */
let tmState = null;

/* ---------------------------------------------------------------- page */
async function open(theme, vpName, height) {
  const vp = { width: VP[vpName].width, height: height || VP[vpName].height };
  const ctx = await b.newContext({ viewport: vp, deviceScaleFactor: 2, colorScheme: theme });
  await ctx.addInitScript((t) => {
    try {
      localStorage.setItem("theme", t);
    } catch (e) {}
  }, theme);
  // Selecting Built-in is a PUT. Answer every write with the live state: the card stays consistent and
  // nothing on the machine changes.
  await ctx.route("**/api/textmodel**", (route) =>
    route.request().method() === "GET"
      ? route.continue()
      : route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ ...(tmState || {}), source: "builtin" }) }),
  );
  const p = await ctx.newPage();
  p.on("pageerror", (e) => console.log("   !! pageerror", e.message));
  for (let i = 0; i < 4; i++) {
    try {
      await p.goto(APP + "/#/system?tab=text", { waitUntil: "load", timeout: 30000 });
      break;
    } catch (e) {
      if (i === 3) throw e;
      await wait(p, 2000);
    }
  }
  await wait(p, 2200);
  await p.evaluate((t) => {
    document.documentElement.dataset.theme = t;
  }, theme);
  // Built-in is the third source button. Force it and prove it: every capture in this sheet is the built-in
  // panel, and a card that opened on LM Studio would make the pair meaningless.
  for (let i = 0; i < 3; i++) {
    if (await p.evaluate(() => !!document.querySelector("#tm-bi-model"))) break;
    const pressed = await p.evaluate(() => document.querySelector("#tmcard .seg button:nth-child(3)")?.getAttribute("aria-pressed"));
    if (pressed !== "true") await p.click("#tmcard .seg button:nth-child(3)").catch(() => {});
    await wait(p, 1300);
  }
  if (!(await p.evaluate(() => !!document.querySelector("#tm-bi-model")))) throw new Error("#49 capture: the card is not on Built-in");
  return { ctx, p };
}

/** #47 is the approved base; #49 is layered on it. */
async function inject(p, s47, s49) {
  if (s47 !== false) {
    await p.evaluate((s) => {
      window.__D47 = { state: s || "legacy", ctx: false };
    }, s47);
    await p.addScriptTag({ content: C47 });
    await wait(p, 350);
  }
  if (s49) {
    await p.evaluate((s) => {
      window.__D49 = { state: s };
    }, s49);
    await p.addScriptTag({ content: C49 });
    await wait(p, 400);
  }
}

/** The card, scrolled flush to the top of the `.main` scroller. */
async function shotCard(p) {
  // Flush to the top: `.main` is the app's scroller and clips a nested element capture, so unlock it and
  // let the window scroll instead. Nothing about the layout changes (no scrollbars at either width).
  await p.evaluate(() => {
    const app = document.querySelector(".app");
    document.documentElement.style.height = "auto";
    document.body.style.height = "auto";
    const main = document.querySelector(".main");
    if (app) app.style.height = "auto";
    if (main) {
      main.style.overflow = "visible";
      main.style.height = "auto";
    }
    const el = document.querySelector("#tmcard");
    if (el) window.scrollTo(0, el.getBoundingClientRect().top + window.scrollY - 12);
  });
  await wait(p, 300);
  const box = await p.evaluate(() => {
    const r = document.querySelector("#tmcard").getBoundingClientRect();
    return { x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height), vh: innerHeight };
  });
  const y = Math.max(0, box.y);
  const h = Math.min(box.h, box.vh - y);
  const buf = await p.screenshot({ clip: { x: box.x, y, width: box.w, height: h } });
  return { buf, box: { ...box, y, h } };
}

/** The dialog plus a 24 px ring of the dimmed page — enough to read it as a modal, nothing more. */
async function shotDialog(p) {
  const box = await p.evaluate(() => {
    const el = document.querySelector(".cm-dlg");
    if (!el) return null;
    const r = el.getBoundingClientRect();
    return { x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height) };
  });
  if (!box) throw new Error("no dialog");
  const pad = 22;
  const buf = await p.screenshot({
    clip: { x: Math.max(0, box.x - pad), y: Math.max(0, box.y - pad), width: box.w + pad * 2, height: box.h + pad * 2 },
  });
  return { buf, box };
}

/** Full viewport (the phone sheet owns the bottom of the screen). */
async function shotViewport(p, vpName) {
  const buf = await p.screenshot({ clip: { x: 0, y: 0, width: VP[vpName].width, height: VP[vpName].height } });
  return { buf, box: { w: VP[vpName].width, h: VP[vpName].height } };
}

async function cap(kind, theme, vpName, s47 = "legacy", s49 = null) {
  // A phone card is taller than 844: give it room, then clip. The bottom-sheet captures keep 844.
  const { ctx, p } = await open(theme, vpName, kind === "viewport" ? null : vpName === "phone" ? 1500 : null);
  await inject(p, s47, s49);
  let out;
  if (kind === "card") out = await shotCard(p);
  else if (kind === "dialog") out = await shotDialog(p);
  else out = await shotViewport(p, vpName);
  const info = await p.evaluate(() => {
    const r = (s) => {
      const el = document.querySelector(s);
      if (!el) return null;
      const b = el.getBoundingClientRect();
      return { w: Math.round(b.width), h: Math.round(b.height), x: Math.round(b.x), y: Math.round(b.y) };
    };
    const dd = document.querySelector("#tmcard dl.kv.tm")?.children?.[3];
    return {
      card: r("#tmcard"),
      modelRow: r("#tmcard dl.kv.tm > dd:nth-of-type(2)"),
      dialog: r(".cm-dlg"),
      dlgBody: r(".cm-dlg .lb"),
      addLine: r(".cm-facts"),
      addBtn: r(".cm-add"),
      files: document.querySelectorAll(".cm-file").length,
      fileRow: r(".cm-file"),
      srcCard: r(".cm-src"),
      tick: r(".cm-tick"),
      select: (() => {
        const s = document.querySelector("#tm-bi-model");
        return s ? { w: Math.round(s.getBoundingClientRect().width), groups: [...s.querySelectorAll("optgroup")].map((g) => g.label), options: [...s.options].map((o) => o.textContent + (o.disabled ? " [off]" : "")) } : null;
      })(),
      rowText: dd ? dd.innerText.replace(/\n+/g, " | ") : null,
      page: { sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth },
    };
  });
  await ctx.close();
  return { ...out, info };
}

/* ---------------------------------------------------------------- composition */
const b64 = (buf) => buf.toString("base64");

async function composePair(file, left, right) {
  const c = await b.newContext({ deviceScaleFactor: 1 });
  const p = await c.newPage();
  await p.setViewportSize({ width: 1200, height: 800 });
  const cell = (o) => `<div><div style="display:flex;gap:8px;align-items:baseline;margin:0 0 8px">
      <span style="font-size:12px;letter-spacing:.06em;text-transform:uppercase;color:${o.accent ? "#93c5fd" : "#94a3b8"}">${o.label}</span>
      <span style="font-weight:400;font-size:12px;color:#7c8798">${o.sub || ""}</span></div>
      <img style="display:block;border-radius:6px;border:1px solid #1e293b" src="data:image/png;base64,${b64(o.buf)}"></div>`;
  await p.setContent(`<!doctype html><meta charset="utf-8"><body style="margin:0;background:#0f172a;color:#e8eaf0;
    font:600 13px/1.35 system-ui,-apple-system,'DejaVu Sans',sans-serif;padding:18px">
    <div style="display:flex;gap:18px;align-items:flex-start">${cell(left)}${cell(right)}</div></body>`);
  await p.waitForFunction(() => [...document.images].every((i) => i.complete && i.naturalWidth > 0));
  await wait(p, 250);
  await p.screenshot({ path: file, fullPage: true });
  const sz = await p.evaluate(() => [document.documentElement.scrollWidth, document.documentElement.scrollHeight]);
  await c.close();
  console.log("  ✓", path.relative(ROOT, file), sz.join("×"));
}

async function composeColumn(file, cells, title) {
  const c = await b.newContext({ deviceScaleFactor: 1 });
  const p = await c.newPage();
  // Hug the widest cell so nothing is cropped and nothing is rescaled.
  const widths = [];
  for (const cell of cells) {
    const img = await p.evaluate(
      async (b64src) =>
        new Promise((res) => {
          const i = new Image();
          i.onload = () => res(i.naturalWidth);
          i.onerror = () => res(0);
          i.src = "data:image/png;base64," + b64src;
        }),
      cell.buf.toString("base64"),
    );
    widths.push(img);
  }
  const wide = Math.max(...widths);
  await p.setViewportSize({ width: wide + 36, height: 900 });
  await p.setContent(`<!doctype html><meta charset="utf-8"><body style="margin:0;background:#0f172a;color:#e8eaf0;
    font:600 13px/1.35 system-ui,-apple-system,'DejaVu Sans',sans-serif;padding:18px">
    <div style="font-size:13px;color:#94a3b8;margin:0 0 14px">${title}</div>
    ${cells
      .map(
        (c2) => `<div style="margin:0 0 20px"><div style="display:flex;gap:10px;align-items:baseline;margin:0 0 7px">
        <span style="font-size:12px;letter-spacing:.06em;text-transform:uppercase;color:#93c5fd">${c2.label}</span>
        <span style="font-weight:400;font-size:12.5px;color:#94a3b8">${c2.sub || ""}</span></div>
        <img style="display:block;border-radius:6px;border:1px solid #1e293b" src="data:image/png;base64,${b64(c2.buf)}"></div>`,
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

/* ---------------------------------------------------------------- the changes */
const PAIRS = [
  ["49-now", { kind: "card", s47: false }, { kind: "card", s47: "legacy", s49: "entry" }, "desktop",
    "CURRENT · the card today (two rows, no way to add)", "NEW · #47 rows + Add model…"],
  // name, left {kind, s47, s49}, right {…}, viewport
  ["49a-entry", { kind: "card", s47: "legacy" }, { kind: "card", s47: "legacy", s49: "entry" }, "desktop",
    "APPROVED #47 · the row as it will ship", "NEW · + Add model… · 1.3 GB of 24 GB used"],
  ["49b-source", { kind: "card", s47: "legacy" }, { kind: "dialog", s47: "legacy", s49: "source" }, "desktop",
    "APPROVED #47 · no way to add a model", "NEW · step 1 of 4 · Source"],
  ["49c-repo", { kind: "card", s47: "legacy" }, { kind: "dialog", s47: "legacy", s49: "repo" }, "desktop",
    "APPROVED #47 · no way to add a model", "NEW · step 2 of 4 · Repository"],
  ["49d-file", { kind: "card", s47: "legacy" }, { kind: "dialog", s47: "legacy", s49: "file" }, "desktop",
    "APPROVED #47 · no way to add a model", "NEW · step 3 of 4 · File"],
  ["49e-licence", { kind: "card", s47: "legacy" }, { kind: "dialog", s47: "legacy", s49: "licence" }, "desktop",
    "APPROVED #47 · no way to add a model", "NEW · step 4 of 4 · Licence and this card"],
  ["49f-added", { kind: "card", s47: "legacy" }, { kind: "card", s47: "legacy", s49: "added-dl" }, "desktop",
    "APPROVED #47 · a normal card", "NEW · after Add model: the row downloads, named"],
  ["49g-rows", { kind: "card", s47: "legacy", s49: "row-custom" }, { kind: "card", s47: "legacy", s49: "row-list" }, "desktop",
    "NEW · a custom model on disk (Remove from disk)", "NEW · in the list, not on disk (Remove from list)"],
  ["49h-phone-dialog", { kind: "viewport", s47: "legacy" }, { kind: "viewport", s47: "legacy", s49: "file" }, "phone",
    "CURRENT · the card at 390 (two rows)", "NEW · step 3 as the bottom sheet"],
];

async function pairs() {
  for (const theme of themes()) {
    for (const [name, L, R, vpName, ll, rl] of PAIRS) {
      const file = path.join(OUT, `${name}-${VP[vpName].width}-${theme}.png`);
      if (fs.existsSync(file) && process.env.FORCE !== "1") {
        console.log("  · skip", path.basename(file));
        continue;
      }
      console.log("·", name, vpName, theme);
      const left = await cap(L.kind, theme, vpName, L.s47, L.s49 || null);
      const right = await cap(R.kind, theme, vpName, R.s47, R.s49 || null);
      await composePair(file, { buf: left.buf, label: ll }, { buf: right.buf, label: rl, accent: true });
    }
  }
}

/* ---------------------------------------------------------------- states */
const STATES = [
  ["entry", "entry", "the quiet link + the disk budget on the Model row"],
  ["source", "dialog", "step 1 · Hugging Face, ModelScope Coming soon"],
  ["repo", "dialog", "step 2 · empty repository field"],
  ["repo-bad", "dialog", "step 2 · not owner/name (49b: no direct URL)"],
  ["repo-404", "dialog", "step 2 · no public repo"],
  ["repo-file", "dialog", "step 2 · the file left the revision"],
  ["checking", "dialog", "step 2 · the worker is reading the repo"],
  ["file", "dialog", "step 3 · six files, Q4_K_M picked"],
  ["file-blocked", "dialog", "step 3 · too big / split / unsupported arch"],
  ["licence", "dialog", "step 4 · Apache-2.0, ticked, ready"],
  ["licence-missing", "dialog", "step 4 · the repo names no licence"],
  ["toobig", "dialog", "step 4 · needs 16 GB, this card has 8.0"],
  ["diskfull", "dialog", "step 4 · 24 GB of 24 GB used"],
  ["added-dl", "card", "after Add: the new row downloads (42%)"],
  ["added-done", "card", "after Add: ready to use, not selected"],
  ["row-custom", "card", "a custom model is the saved choice, on disk"],
  ["row-loaded", "card", "loaded — Remove blocked"],
  ["row-failed", "card", "checksum failed — Retry download"],
  ["row-list", "card", "in the list, not on disk — Remove from list"],
];

const DIALOG_CELLS = [
  ["source", "step 1 · Hugging Face, ModelScope Coming soon"],
  ["repo", "step 2 · empty repository field"],
  ["repo-bad", "step 2 · not owner/name (49b: no direct URL)"],
  ["repo-404", "step 2 · no public repo"],
  ["repo-file", "step 2 · the file left the revision"],
  ["checking", "step 2 · the worker is reading the repo"],
  ["file", "step 3 · five files, Q4_K_M picked"],
  ["file-blocked", "step 3 · too big / split / unsupported arch"],
  ["licence", "step 4 · Apache-2.0, ticked, ready"],
  ["licence-missing", "step 4 · the repo names no licence"],
  ["toobig", "step 4 · needs 16 GB, this card has 8.0"],
  ["diskfull", "step 4 · 24 GB of 24 GB used"],
];
const ROW_CELLS = [
  ["entry", "the quiet link + the disk budget"],
  ["added-dl", "after Add: the new row downloads (42%)"],
  ["added-done", "after Add: ready to use, not selected"],
  ["row-custom", "a custom model is the saved choice, on disk"],
  ["row-loaded", "loaded — Remove blocked"],
  ["row-failed", "checksum failed — Retry download"],
  ["row-list", "in the list, not on disk — Remove from list"],
];

async function states() {
  for (const theme of themes()) {
    for (const [part, from, to] of [["1", 0, 6], ["2", 6, 12]]) {
      const cells = [];
      for (const [s49, sub] of DIALOG_CELLS.slice(from, to)) {
        console.log("· dialog", s49, theme);
        const c = await cap("dialog", theme, "desktop", "legacy", s49);
        cells.push({ buf: c.buf, label: s49, sub });
      }
      await composeColumn(path.join(OUT, `49-dialog-${part}-2560-${theme}.png`), cells,
        `#49 · dialog states ${part}/2 · 2×, ${theme} — sample repos and files; the card behind is this machine`);
    }
    const rows = [];
    for (const [s49, sub] of ROW_CELLS) {
      console.log("· row", s49, theme);
      const c = await cap("card", theme, "desktop", "legacy", s49);
      rows.push({ buf: c.buf, label: s49, sub });
    }
    await composeColumn(path.join(OUT, `49-rows-2560-${theme}.png`), rows,
      `#49 · row states · 2560 × 1440, 2×, ${theme} — the card is real, the custom models are sample data`);

    const phone = [];
    for (const s49 of ["entry", "source", "file-blocked", "licence"]) {
      const c = await cap(s49 === "entry" ? "card" : "viewport", theme, "phone", "legacy", s49);
      phone.push({ buf: c.buf, label: s49 });
    }
    await composeColumn(path.join(OUT, `49-states-390-${theme}.png`), phone, `#49 · phone 390 × 844, 2×, ${theme}`);
  }
}

/* ---------------------------------------------------------------- measurements */
async function measure() {
  const out = {};
  for (const theme of ["light", "dark"]) {
    const base = await cap("card", theme, "desktop", "legacy");
    const entry = await cap("card", theme, "desktop", "legacy", "entry");
    const src = await cap("dialog", theme, "desktop", "legacy", "source");
    const file = await cap("dialog", theme, "desktop", "legacy", "file");
    const lic = await cap("dialog", theme, "desktop", "legacy", "licence");
    const phoneEntry = await cap("card", theme, "phone", "legacy", "entry");
    const phoneFile = await cap("viewport", theme, "phone", "legacy", "file");
    out[theme] = {
      card: { base: base.info.card, modelRow: base.info.modelRow },
      entry: { card: entry.info.card, line: entry.info.addLine, btn: entry.info.addBtn, select: entry.info.select },
      source: { dlg: src.info.dialog, body: src.info.dlgBody, card: src.info.srcCard },
      file: { dlg: file.info.dialog, body: file.info.dlgBody, row: file.info.fileRow, rows: file.info.files },
      licence: { dlg: lic.info.dialog, body: lic.info.dlgBody, tick: lic.info.tick },
      phone: { card: phoneEntry.info.card, line: phoneEntry.info.addLine, btn: phoneEntry.info.addBtn, select: phoneEntry.info.select, page: phoneEntry.info.page, dlg: phoneFile.info.dialog },
    };
    console.log(theme, JSON.stringify(out[theme], null, 1));
  }
  fs.writeFileSync(path.join(OUT, "measurements.json"), JSON.stringify(out, null, 1));
}

(async () => {
  b = await chromium.launch();
  tmState = await (await fetch(`${APP}/api/textmodel`)).json();
  if (want("measure")) await measure();
  if (want("pairs")) await pairs();
  if (want("states")) await states();
  await b.close();
})();
