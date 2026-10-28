/**
 * #50 S2 — the remote-worker setup wizard, in a real browser, against the mock app plus stubbed setup routes.
 *
 * Run it from the repo root (the mock app and Playwright both need node_modules; nothing runs on the host):
 *
 *   docker run --rm --add-host=host.docker.internal:host-gateway \
 *     -v "$PWD/design/whisper-ui:/work" -v "$PWD/web:/web" -w /work/tools \
 *     -e PLAYWRIGHT=/tools/node_modules/playwright -e NODE_PATH=/tools/node_modules \
 *     whisper-asr-tools node p50s2-shots.cjs
 *
 * 2× device pixels, light + dark, 2560×1440 and 390×844. Seven states: chooser, the code screen, three
 * moments of one live run (step 1 → 3 → 5), `Reconnecting…`, and done. The 390 sheets also assert
 * `scrollWidth === clientWidth === 390` and write `measurements.json`.
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const { spawn } = require("child_process");
const fs = require("fs");
const path = require("path");

const ROOT = path.resolve(__dirname, "..");
const OUT = path.join(ROOT, "review-out/p50-s2");
const WEB = "/web";
const PORT = Number(process.env.PORT || 5199);
const BASE = `http://127.0.0.1:${PORT}`;
const VP = { desktop: { width: 2560, height: 1440 }, phone: { width: 390, height: 844 } };
const THEMES = process.env.THEME ? [process.env.THEME] : ["light", "dark"];
const ONLY = process.env.ONLY || "";
const want = (s) => !ONLY || ONLY.split(",").includes(s);

fs.mkdirSync(OUT, { recursive: true });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const CREATED = {
  id: "ws_1",
  target: "nvidia",
  name: "GPU worker",
  code: "KITE-7M42",
  expires_at: "2026-10-28T10:30:00Z",
  expires_in_s: 1790,
  app_url: "http://192.168.1.50:8010",
  command:
    "curl -fsSL http://192.168.1.50:8010/api/worker/install.sh | sh -s -- --code KITE-7M42 --app http://192.168.1.50:8010",
  plain_http: true,
  note: "Plain HTTP on your LAN: the code pairs that one machine with this app and expires in 30 minutes. Nothing leaves your network.",
};

const STEPS = [
  "Checking the machine",
  "Installing the worker",
  "Starting the worker",
  "Reaching it from this app",
  "Downloading the model",
  "Testing the connection",
];
const stepsAt = (current, failed = false) =>
  STEPS.map((name, i) => ({
    n: i + 1,
    name,
    state: i + 1 < current ? "done" : i + 1 === current ? (failed ? "failed" : "current") : "pending",
    detail: null,
  }));

const progress = (o = {}) => ({
  id: "ws_1",
  target: "nvidia",
  name: "whisper-gpu",
  phase: "installing",
  step: 1,
  steps: stepsAt(1),
  detail: null,
  pct: null,
  log_tail: [],
  elapsed_s: 0,
  machine: null,
  worker: null,
  error: null,
  expires_at: "2026-10-28T10:30:00Z",
  expires_in_s: 1790,
  ...o,
});

const MOMENTS = [
  {
    step: 1,
    phase: "installing",
    detail: "Ubuntu 24.04 · Python 3.11 · NVIDIA driver 550.54.14",
    pct: null,
    elapsed_s: 4,
    log_tail: ["$ uname -a", "Linux gpu-laptop 6.11.0-24-generic x86_64", "✓ docker 27.5.1", "✓ nvidia driver 550.54.14"],
  },
  {
    step: 3,
    phase: "starting",
    detail: "worker listening on 0.0.0.0:9001",
    pct: null,
    elapsed_s: 42,
    log_tail: ["$ docker compose -f worker/docker-compose.yaml up -d", "✓ image pulled (1.2 GB)", "✓ container started", "  worker listening on 0.0.0.0:9001"],
  },
  {
    step: 5,
    phase: "downloading",
    detail: "1.7 / 4.0 GB",
    pct: 42,
    elapsed_s: 96,
    log_tail: ["✓ container started", "  worker listening on 0.0.0.0:9001", "  gpu: NVIDIA GeForce RTX 3060 · 12.0 GB", "↓ large-v3 42% (1.7 / 4.0 GB)"],
  },
];

const DONE = progress({
  phase: "done",
  step: 6,
  steps: stepsAt(7),
  detail: null,
  pct: null,
  elapsed_s: 312,
  machine: { hostname: "gpu-laptop", os: "Ubuntu 24.04", gpu: "NVIDIA GeForce RTX 3060 · 12 GB" },
  worker: { id: "wk_new", name: "whisper-gpu", url: "http://192.168.1.60:9001/v1", status: "ready" },
  log_tail: ["✓ container started", "✓ model downloaded (4.0 GB)", "✓ worker answered /v1/models", "✓ test transcription in 44 ms"],
});

const json = (status, body) => ({ status, contentType: "application/json", body: JSON.stringify(body) });

/** Per-page setup wiring; `mode` decides what the 1 s poll answers. */
function wire(page, state) {
  return page.route("**/api/workers/setup**", (route) => {
    const req = route.request();
    const url = new URL(req.url());
    const m = req.method();
    if (m === "POST" && url.pathname === "/api/workers/setup") return route.fulfill(json(201, CREATED));
    if (m === "POST" && url.pathname.endsWith("/cancel")) return route.fulfill(json(200, progress({ phase: "cancelled", error: null })));
    if (m === "GET") {
      state.calls++;
      if (state.mode === "waiting") return route.fulfill(json(200, progress({ phase: "waiting" })));
      if (state.mode === "done") return route.fulfill(json(200, DONE));
      if (state.mode === "reconnect") {
        if (state.calls <= 1) return route.fulfill(json(200, progress({ ...MOMENTS[1], steps: stepsAt(3) })));
        return route.abort("failed");
      }
      const moment = MOMENTS[Math.min(state.calls - 1, MOMENTS.length - 1)];
      return route.fulfill(json(200, progress({ ...moment, steps: stepsAt(moment.step) })));
    }
    return route.continue();
  });
}

async function launchServer() {
  const out = [];
  const p = spawn(process.execPath, [path.join(WEB, "node_modules/vite/bin/vite.js"), "--host", "127.0.0.1", "--port", String(PORT), "--strictPort"], {
    cwd: WEB,
    env: { ...process.env, VITE_MOCK: "1" },
    stdio: ["ignore", "pipe", "pipe"],
  });
  p.stdout.on("data", (d) => out.push(String(d)));
  p.stderr.on("data", (d) => out.push(String(d)));
  for (let i = 0; i < 160; i++) {
    try {
      const r = await fetch(BASE + "/");
      if (r.ok) return p;
    } catch {
      /* not up yet */
    }
    await sleep(150);
  }
  throw new Error("vite did not start:\n" + out.join(""));
}

async function context(browser, theme, vpName) {
  const vp = VP[vpName];
  const ctx = await browser.newContext({ viewport: vp, deviceScaleFactor: 2, colorScheme: theme, isMobile: vpName === "phone", hasTouch: vpName === "phone" });
  await ctx.addInitScript((t) => {
    try {
      localStorage.setItem("theme", t);
    } catch {
      /* ignore */
    }
  }, theme);
  const page = await ctx.newPage();
  page.on("pageerror", (e) => console.log("   !! pageerror", e.message));
  page.on("console", (m) => {
    if (m.type() === "error" && !/Failed to load resource|net::ERR_FAILED/.test(m.text())) console.log("   !! console", m.text());
  });
  return { ctx, page };
}

/** Reset the mock to the Linux laptop, then open System → Workers. */
async function openWorkers(page) {
  await page.request.get(`${BASE}/__mock/reset?hm=linux&scenario=running`);
  await page.goto(`${BASE}/#/system?tab=workers`, { waitUntil: "domcontentloaded" });
  await page.getByRole("heading", { name: "Workers", exact: true }).waitFor({ timeout: 20000 });
  await page.getByRole("button", { name: "Add worker" }).click();
  await page.getByRole("dialog", { name: "Add a worker" }).waitFor();
}

async function shot(page, theme, vpName, name) {
  const file = path.join(OUT, `50s2-${name}-${vpName === "desktop" ? "2560" : "390"}-${theme}.png`);
  await page.screenshot({ path: file });
  console.log("   ·", path.relative(ROOT, file));
  const m = await page.evaluate(() => {
    const dlg = document.querySelector(".w50");
    const cmd = document.querySelector(".w50-cmd");
    const copy = document.querySelector(".w50-copy");
    const box = (el) => (el ? Math.round(el.getBoundingClientRect().width) + "×" + Math.round(el.getBoundingClientRect().height) : null);
    return {
      scrollWidth: document.documentElement.scrollWidth,
      clientWidth: document.documentElement.clientWidth,
      bodyScrollWidth: document.body.scrollWidth,
      dialog: box(dlg),
      command: box(cmd),
      copy: box(copy),
    };
  });
  return { name, theme, vp: vpName, ...m };
}

async function run(browser, theme, vpName) {
  const measurements = [];
  const base = async (state) => {
    const { ctx, page } = await context(browser, theme, vpName);
    await wire(page, state);
    await openWorkers(page);
    return { ctx, page };
  };

  if (want("chooser")) {
    const { ctx, page } = await base({ mode: "waiting", calls: 0 });
    measurements.push(await shot(page, theme, vpName, "chooser"));
    // QA D1: a backdrop click closes and leaves focus on Add worker, never <body>.
    await page.evaluate(() => document.getElementById("w50-add-worker")?.focus());
    await page.mouse.click(10, 10);
    await page.waitForFunction(
      () => !document.querySelector(".w50") && document.activeElement?.id === "w50-add-worker",
      null,
      { timeout: 3000 },
    );
    console.log("   · backdrop close keeps focus on", await page.evaluate(() => document.activeElement?.id));
    await ctx.close();
  }

  if (want("code")) {
    const { ctx, page } = await base({ mode: "waiting", calls: 0 });
    await page.getByRole("button", { name: "Continue" }).click();
    await page.getByText("Waiting for that machine…").waitFor();
    measurements.push(await shot(page, theme, vpName, "code"));
    await ctx.close();
  }

  if (want("steps")) {
    const { ctx, page } = await base({ mode: "steps", calls: 0 });
    await page.getByRole("button", { name: "Continue" }).click();
    // The first moment is the *progress* card at step 1, not the waiting screen (both carry the chip).
    await page.locator(".w50-steps").waitFor({ timeout: 15000 });
    for (const [n, label] of [
      [1, "step1"],
      [3, "step3"],
      [5, "step5"],
    ]) {
      await page.getByText(`Step ${n} of 6`, { exact: true }).waitFor({ timeout: 15000 });
      measurements.push(await shot(page, theme, vpName, label));
    }
    await ctx.close();
  }

  if (want("reconnect")) {
    const { ctx, page } = await base({ mode: "reconnect", calls: 0 });
    await page.getByRole("button", { name: "Continue" }).click();
    await page.getByText("Step 3 of 6", { exact: true }).waitFor({ timeout: 15000 });
    await page.getByText("Reconnecting…").waitFor({ timeout: 15000 });
    measurements.push(await shot(page, theme, vpName, "reconnect"));
    await ctx.close();
  }

  if (want("done")) {
    const { ctx, page } = await base({ mode: "done", calls: 0 });
    await page.route("**/api/workers/wk_new/test", (route) => route.fulfill(json(200, { ok: true, latency_ms: 44, device: "NVIDIA GeForce RTX 3060" })));
    await page.getByRole("button", { name: "Continue" }).click();
    await page.getByText("Worker ready").waitFor({ timeout: 15000 });
    await page.getByText("44 ms").waitFor({ timeout: 15000 });
    measurements.push(await shot(page, theme, vpName, "done"));
    await ctx.close();
  }

  return measurements;
}

(async () => {
  const server = await launchServer();
  console.log("mock app on", BASE);
  let browser;
  const all = [];
  try {
    browser = await chromium.launch();
    for (const theme of THEMES) {
      for (const vpName of ["desktop", "phone"]) {
        console.log(`\n# ${theme} · ${vpName}`);
        all.push(...(await run(browser, theme, vpName)));
      }
    }
  } finally {
    if (browser) await browser.close();
    server.kill("SIGTERM");
  }
  const phone = all.filter((m) => m.vp === "phone");
  const bad = phone.filter((m) => m.scrollWidth !== 390 || m.clientWidth !== 390);
  const copyH = (m) => Number(String(m.copy || "").split("×")[1] || 0);
  const badCopy = phone.filter((m) => m.copy && copyH(m) !== 46);
  fs.writeFileSync(path.join(OUT, "measurements.json"), JSON.stringify({ phone, all, overflow: bad, copyOverflow: badCopy.map((m) => ({ theme: m.theme, copy: m.copy })) }, null, 2));
  console.log(`\n${all.length} captures · phone overflow: ${bad.length ? JSON.stringify(bad) : "none"} · phone Copy ≠ 46 px: ${badCopy.length ? JSON.stringify(badCopy.map((m) => `${m.theme}:${m.copy}`)) : "none"}`);
  if (bad.length || badCopy.length) process.exitCode = 1;
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
