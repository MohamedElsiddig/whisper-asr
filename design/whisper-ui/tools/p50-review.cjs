/**
 * #50 — Remote worker setup. CURRENT (the shipped Add worker button / form) vs NEW (the chooser + 6-step
 * wizard), plus the failure states and the measurements.
 *
 *   APP_PORT=8010 design/whisper-ui/tools/run.sh p50-review.cjs
 *   APP_PORT=8010 ONLY=pairs,states,measure design/whisper-ui/tools/run.sh p50-review.cjs
 *
 * 2× device pixels, light + dark, 2560×1440 and 390×844. Pairs are composed at native pixel width (never
 * downscaled). Nothing here writes anything: the prototype is DOM-only and every route is intercepted.
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");

const APP = process.env.APP_URL || `http://host.docker.internal:${process.env.APP_PORT || 8010}`;
const ROOT = path.resolve(__dirname, "..");
const OUT = path.join(ROOT, "review-out/p50-remote-worker");
const C50 = fs.readFileSync(path.join(ROOT, "changes/50-remote-worker.js"), "utf8");
fs.mkdirSync(OUT, { recursive: true });
const ONLY = process.env.ONLY || "";
const want = (g) => !ONLY || ONLY.split(",").includes(g);
const themes = () => (process.env.THEME ? [process.env.THEME] : ["light", "dark"]);
const wait = (p, ms) => p.waitForTimeout(ms);
const VP = { desktop: { width: 2560, height: 1440 }, phone: { width: 390, height: 844 } };
let b;

async function open(theme, vpName, height) {
  const vp = { width: VP[vpName].width, height: height || VP[vpName].height };
  const ctx = await b.newContext({ viewport: vp, deviceScaleFactor: 2, colorScheme: theme });
  await ctx.addInitScript((t) => {
    try {
      localStorage.setItem("theme", t);
    } catch (e) {}
  }, theme);
  // Nothing in this sheet may change a worker.
  await ctx.route("**/api/workers**", (route) =>
    route.request().method() === "GET" ? route.continue() : route.fulfill({ status: 200, contentType: "application/json", body: "{}" }),
  );
  const p = await ctx.newPage();
  p.on("pageerror", (e) => console.log("   !! pageerror", e.message));
  for (let i = 0; i < 4; i++) {
    try {
      await p.goto(APP + "/#/system?tab=workers", { waitUntil: "load", timeout: 30000 });
      break;
    } catch (e) {
      if (i === 3) throw e;
      await wait(p, 2000);
    }
  }
  await wait(p, 2400);
  await p.evaluate((t) => {
    document.documentElement.dataset.theme = t;
  }, theme);
  return { ctx, p };
}

/** The Workers & models card, flush to the top of the page. */
async function shotCard(p) {
  await p.evaluate(() => {
    document.documentElement.style.height = "auto";
    document.body.style.height = "auto";
    const app = document.querySelector(".app");
    if (app) app.style.height = "auto";
    const main = document.querySelector(".main");
    if (main) {
      main.style.overflow = "visible";
      main.style.height = "auto";
    }
    const el = [...document.querySelectorAll(".card")].find((c) => (c.querySelector("h2")?.textContent || "").trim() === "Workers");
    if (el) window.scrollTo(0, el.getBoundingClientRect().top + window.scrollY - 12);
  });
  await wait(p, 300);
  const box = await p.evaluate(() => {
    const el = [...document.querySelectorAll(".card")].find((c) => (c.querySelector("h2")?.textContent || "").trim() === "Workers");
    if (!el) return null;
    const r = el.getBoundingClientRect();
    return { x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height), vh: innerHeight };
  });
  if (!box) throw new Error("no Workers card");
  const y = Math.max(0, box.y);
  const buf = await p.screenshot({ clip: { x: box.x, y, width: box.w, height: Math.min(box.h, box.vh - y) } });
  return { buf, box };
}

async function shotDialog(p, vpName) {
  const box = await p.evaluate(() => {
    const el = document.querySelector(".w50-dlg");
    if (!el) return null;
    const r = el.getBoundingClientRect();
    return { x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height) };
  });
  if (!box) throw new Error("no dialog");
  if (vpName === "phone") {
    const buf = await p.screenshot({ clip: { x: 0, y: 0, width: VP.phone.width, height: VP.phone.height } });
    return { buf, box };
  }
  const pad = 22;
  const buf = await p.screenshot({
    clip: { x: Math.max(0, box.x - pad), y: Math.max(0, box.y - pad), width: box.w + pad * 2, height: box.h + pad * 2 },
  });
  return { buf, box };
}

const D50 = (s) => C50;

async function cap(kind, theme, vpName, state, { openForm = false, data = null } = {}) {
  const { ctx, p } = await open(theme, vpName, kind === "card" ? (vpName === "phone" ? 1600 : null) : null);
  if (openForm) {
    await p.click(".btn.addbtn").catch(() => console.log("   !! no Add worker"));
    await wait(p, 600);
  }
  if (state) {
    await p.evaluate(
      ([s, d]) => {
        window.__D50 = Object.assign({ state: s }, d || {});
      },
      [state, data],
    );
    await p.addScriptTag({ content: C50 });
    await wait(p, 350);
  }
  const shot = kind === "card" ? await shotCard(p) : await shotDialog(p, vpName);
  const info = await p.evaluate(() => {
    const r = (s) => {
      const el = document.querySelector(s);
      if (!el) return null;
      const b = el.getBoundingClientRect();
      return { w: Math.round(b.width), h: Math.round(b.height), y: Math.round(b.y) };
    };
    return {
      card: r(".card"),
      workers: (() => {
        const el = [...document.querySelectorAll(".card")].find((c) => (c.querySelector("h2")?.textContent || "").trim() === "Workers");
        if (!el) return null;
        const b = el.getBoundingClientRect();
        return { w: Math.round(b.width), h: Math.round(b.height) };
      })(),
      dlg: r(".w50-dlg"),
      lb: r(".w50-dlg .lb"),
      cmd: r(".w50-cmd"),
      steps: r(".w50-steps"),
      log: r(".w50-log"),
      page: { sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth },
    };
  });
  await ctx.close();
  return { ...shot, info };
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
  let wide = 900;
  for (const cell of cells) {
    const w = await p.evaluate(
      (src) =>
        new Promise((res) => {
          const i = new Image();
          i.onload = () => res(i.naturalWidth);
          i.onerror = () => res(0);
          i.src = "data:image/png;base64," + src;
        }),
      cell.buf.toString("base64"),
    );
    if (w > wide) wide = w;
  }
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
/** 50i — one page, two moments of the same live run: the steps advance without a refresh. */
async function livePair(file, theme) {
  const { ctx, p } = await open(theme, "desktop");
  await p.evaluate(() => {
    window.__D50 = { state: "progress" };
  });
  await p.addScriptTag({ content: C50 });
  await wait(p, 1500);
  const box = await p.evaluate(() => {
    const el = document.querySelector(".w50-dlg");
    const r = el.getBoundingClientRect();
    return { x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height) };
  });
  const shot = async () => {
    const pad = 22;
    // the card grows as the log fills — recompute the box for every moment
    const b2 = await p.evaluate(() => {
      const r = document.querySelector(".w50-dlg").getBoundingClientRect();
      return { x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height) };
    });
    return p.screenshot({
      clip: { x: Math.max(0, b2.x - pad), y: Math.max(0, b2.y - pad), width: b2.w + pad * 2, height: b2.h + pad * 2 },
    });
  };
  const a = await shot();
  const stepA = await p.evaluate(() => document.getElementById("w50step")?.textContent);
  await wait(p, 9000);
  const b = await shot();
  const stepB = await p.evaluate(() => document.getElementById("w50step")?.textContent);
  await ctx.close();
  console.log("   live moments:", stepA, "→", stepB);
  await composePair(file, { buf: a, label: `LIVE · moment 1 (${stepA})`, sub: "polling GET /api/workers/setup/{id} every 1 s" },
    { buf: b, label: `LIVE · moment 2, same page (${stepB})`, sub: "no refresh — the steps advanced on their own", accent: true });
}

const PAIRS = [
  ["50a-entry", { kind: "card" }, { kind: "dialog", state: "choose" }, "desktop",
    "CURRENT · one `Add worker` button", "NEW · the chooser: automatic / manual / this machine"],
  ["50b-code", { kind: "card" }, { kind: "dialog", state: "code" }, "desktop",
    "CURRENT · nothing to copy", "NEW · step 1: one command, a code that expires"],
  ["50i-reconnect", { kind: "card" }, { kind: "dialog", state: "reconnect" }, "desktop",
    "CURRENT · no progress to watch", "NEW · polling dropped: Reconnecting…, nothing lost"],
  ["50d-done", { kind: "card" }, { kind: "dialog", state: "done" }, "desktop",
    "CURRENT · the worker just appears", "NEW · the proposed row + Make it the default"],
  ["50e-url", { kind: "card", openForm: true }, { kind: "dialog", state: "url" }, "desktop",
    "CURRENT · the manual form, unchanged", "NEW · the same fields inside the chooser"],
  ["50f-phone", { kind: "card" }, { kind: "dialog", state: "code" }, "phone",
    "CURRENT · the card at 390", "NEW · step 1 as the bottom sheet, command wraps"],
];

const FAILS = [
  ["fail-docker", "Docker missing"],
  ["fail-compose", "compose plugin missing"],
  ["fail-nvidia", "no NVIDIA driver"],
  ["fail-toolkit", "no container toolkit"],
  ["fail-driver", "driver too old"],
  ["fail-port", "port 9001 busy"],
  ["fail-disk", "low disk (1.8 GB of 6 GB)"],
  ["fail-firewall", "unreachable (firewall)"],
  ["fail-code", "wrong / expired code"],
  ["fail-cancelled", "cancelled with --uninstall"],
  ["fail-lost", "lost contact"],
  ["fail-mac-python", "Mac Python 3.9"],
  ["wait-mac-fw", "Mac firewall prompt (waiting)"],
  ["fail-loopback", "app loopback-only"],
];

async function pairs() {
  for (const theme of themes()) {
    const liveFile = path.join(OUT, `50g-live-2560-${theme}.png`);
    if (!fs.existsSync(liveFile) || process.env.FORCE === "1") await livePair(liveFile, theme);
    for (const [name, L, R, vpName, ll, rl] of PAIRS) {
      if (process.env.PAIR && !name.includes(process.env.PAIR)) continue;
      const file = path.join(OUT, `${name}-${VP[vpName].width}-${theme}.png`);
      if (fs.existsSync(file) && process.env.FORCE !== "1") continue;
      console.log("·", name, theme);
      const left = await cap(L.kind, theme, vpName, L.state || null, { openForm: !!L.openForm });
      const right = await cap(R.kind, theme, vpName, R.state || null);
      await composePair(file, { buf: left.buf, label: ll }, { buf: right.buf, label: rl, accent: true });
    }
  }
}

async function states() {
  for (const theme of themes()) {
    const cells = [];
    for (const [state, sub, data] of [
      ["choose", "the three ways in"],
      ["code", "step 1 · the command"],
      ["progress", "step 2 · installing, live detail", { at: "s1", atPct: 60 }],
      ["progress", "step 4 · reaching it, same run", { at: "s3", atPct: 100 }],
      ["reconnect", "polling dropped — nothing lost"],
      ["done", "ready"],
      ["url", "manual"],
      ["machine", "this machine"],
      ...FAILS,
    ]) {
      console.log("· state", state, theme, data ? JSON.stringify(data) : "");
      const c = await cap("dialog", theme, "desktop", state, { data });
      cells.push({ buf: c.buf, label: state.replace(/^fail-/, "").replace(/-/g, " "), sub });
    }
    await composeColumn(path.join(OUT, `50-states-2560-${theme}.png`), cells,
      `#50 · every state · 2560 × 1440, 2×, ${theme} — hosts, codes and timings are sample data`);
    const phone = [];
    for (const state of ["choose", "code", "progress", "fail-firewall"]) {
      const c = await cap("dialog", theme, "phone", state);
      phone.push({ buf: c.buf, label: state });
    }
    await composeColumn(path.join(OUT, `50-states-390-${theme}.png`), phone, `#50 · phone 390 × 844, 2×, ${theme}`);
  }
}

async function measure() {
  const out = {};
  for (const theme of ["light", "dark"]) {
    const cur = await cap("card", theme, "desktop", null);
    const curForm = await cap("card", theme, "desktop", null, { openForm: true });
    const entry = await cap("dialog", theme, "desktop", "choose");
    const code = await cap("dialog", theme, "desktop", "code");
    const prog = await cap("dialog", theme, "desktop", "progress");
    const done = await cap("dialog", theme, "desktop", "done");
    const fail = await cap("dialog", theme, "desktop", "fail-firewall");
    const phone = await cap("dialog", theme, "phone", "code");
    out[theme] = {
      currentCard: cur.info.workers,
      currentCardWithForm: curForm.info.workers,
      entry: entry.info.dlg,
      code: { dlg: code.info.dlg, lb: code.info.lb, cmd: code.info.cmd },
      progress: { dlg: prog.info.dlg, steps: prog.info.steps, log: prog.info.log },
      done: done.info.dlg,
      fail: fail.info.dlg,
      phone: { dlg: phone.info.dlg, cmd: phone.info.cmd, page: phone.info.page },
    };
    console.log(theme, JSON.stringify(out[theme], null, 1));
  }
  fs.writeFileSync(path.join(OUT, "measurements.json"), JSON.stringify(out, null, 1));
}

(async () => {
  b = await chromium.launch();
  if (want("measure")) await measure();
  if (want("pairs")) await pairs();
  if (want("states")) await states();
  await b.close();
})();
