// node c27real.cjs [only=<scene,…>]  -> change 27a/27b in the REAL app on the mock preview (:5174, sample data).
// Fakes 4 microphones (built-in one silent when "quiet"), call audio, and stubs provider model/test calls.
// Outputs review-out/qa/r7-27-<scene>-<d|p>-<light|dark>.png; prints horizontal-scroll and console errors per shot.
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const path = require("path");
const BASE = `http://${process.env.APP_HOST || "host.docker.internal"}:${process.env.APP_PORT || 5174}`;
const OUT = path.resolve(__dirname, "../review-out/qa");
const only = (process.argv.find((a) => a.startsWith("only=")) || "").slice(5).split(",").filter(Boolean);
const want = (s) => !only.length || only.includes(s);
const combos = (process.env.COMBOS || "d-light,d-dark,p-light,p-dark").split(",");

const fakeMedia = () => {
  const devs = [
    { deviceId: "default", kind: "audioinput", label: "Default - MacBook Pro Microphone (Built-in)", groupId: "g1" },
    { deviceId: "mbp", kind: "audioinput", label: "MacBook Pro Microphone (Built-in)", groupId: "g1" },
    { deviceId: "air", kind: "audioinput", label: "AirPods Pro", groupId: "g2" },
    { deviceId: "usb", kind: "audioinput", label: "USB Headset (0d8c:0014)", groupId: "g3" },
  ];
  const md = navigator.mediaDevices;
  if (!md) return; // about:blank
  md.enumerateDevices = async () => devs.map((d) => ({ ...d, toJSON() { return d; } }));
  const mk = (amp) => {
    const ctx = new AudioContext();
    const o = ctx.createOscillator();
    o.frequency.value = 220;
    const lfo = ctx.createOscillator(); // speech-like envelope
    lfo.frequency.value = 0.7;
    const g = ctx.createGain();
    g.gain.value = amp;
    const lg = ctx.createGain();
    lg.gain.value = amp * 0.8;
    lfo.connect(lg).connect(g.gain);
    o.connect(g);
    const d = ctx.createMediaStreamDestination();
    g.connect(d);
    o.start();
    lfo.start();
    return d.stream;
  };
  md.getUserMedia = async (c) => {
    const a = c && c.audio;
    const id = a && a.deviceId && (a.deviceId.exact || a.deviceId);
    const builtIn = !id || id === "default" || id === "mbp";
    return mk(builtIn ? (window.__quiet ? 0 : 0.25) : id === "air" ? 0.2 : 0);
  };
  md.getDisplayMedia = async () => mk(0.3);
};

async function reset(page, q) {
  await page.request.get(`${BASE}/__mock/reset?${q}`);
}

(async () => {
  const b = await chromium.launch({ args: ["--autoplay-policy=no-user-gesture-required"] });
  const results = [];
  for (const combo of combos) {
    const [dev, theme] = combo.split("-");
    const vp = dev === "p" ? { width: 390, height: 844 } : { width: 2560, height: 1440 };
    const ctx = await b.newContext({ viewport: vp, deviceScaleFactor: 2, colorScheme: theme, permissions: ["microphone"] });
    await ctx.addInitScript(([t]) => {
      try {
        localStorage.setItem("theme", t);
        localStorage.setItem("recSrc", "call");
        if (!sessionStorage.getItem("c27init")) {
          localStorage.removeItem("micDevice");
          localStorage.removeItem("micDeviceLabel");
          localStorage.setItem("transcriptView", "timestamps");
          sessionStorage.setItem("c27init", "1");
        }
      } catch (e) {}
    }, [theme]);
    await ctx.addInitScript(fakeMedia);
    const page = await ctx.newPage();
    await page.route("**/api/providers/*/models*", (r) => r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ models: [], fetched_at: new Date().toISOString(), source: "cache" }) }));
    await page.route("**/api/providers/*/test*", (r) => r.abort());
    const errs = [];
    page.on("pageerror", (e) => errs.push(e.message));
    page.on("console", (m) => m.type() === "error" && !/EventSource|ERR_ABORTED|net::/.test(m.text()) && errs.push(m.text()));
    const shot = async (scene, el, crop) => {
      const ov = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
      const file = path.join(OUT, `r7-27-${scene}-${combo}.png`);
      if (el) await page.locator(el).first().scrollIntoViewIfNeeded().catch(() => {});
      if (crop) await page.locator(crop).first().screenshot({ path: file });
      else await page.screenshot({ path: file });
      results.push(`${path.basename(file)} hscroll=${ov} errors=${errs.length ? errs.splice(0).slice(0, 2).join(" | ") : 0}`);
    };
    const goto = async (hash, wait = 1500) => {
      await page.goto("about:blank");
      await page.goto(`${BASE}/${hash}`, { waitUntil: "load" });
      await page.waitForTimeout(wait);
    };

    // ---- 27a: This machine, every state
    for (const hm of ["ready", "missing", "setting", "apponly", "linux", "error", "offline"]) {
      if (!want("sys-" + hm) && !want("sys")) continue;
      await reset(page, `scenario=done&hm=${hm}${hm === "missing" ? "&env=1" : ""}`);
      await goto("#/system");
      await shot(`sys-${hm}`, "#h-hm");
      if (hm === "ready") {
        await page.getByRole("button", { name: "Remove worker from this machine" }).click();
        await page.waitForTimeout(300);
        await shot("sys-ready-confirm", "#h-hm");
      }
    }
    // a real setup run (mock steps advance each second) → ready
    if (want("sys-run")) {
      await reset(page, "scenario=done&hm=missing");
      await goto("#/system");
      await page.getByRole("button", { name: "Set up this Mac as a worker" }).click();
      await page.waitForTimeout(3500);
      await shot("sys-run-progress", "#h-hm");
      await page.waitForTimeout(8000);
      await shot("sys-run-done", "#h-hm");
    }

    // ---- 27b: Microphone row + picker
    if (want("rec")) {
      await reset(page, "scenario=done");
      await goto("#/");
      await shot("rec-idle", ".ropts");
      await page.locator(".micb").click();
      await page.waitForTimeout(1500);
      await shot("rec-menu", ".micmenu");
      await page.keyboard.press("Escape");
    }
    // ---- 27b: no speech on the mic (2-channel job)
    if (want("nomic")) {
      await reset(page, "scenario=done&nomic=1");
      await goto("#/job/01JMOCKCALL");
      await shot("nomic", ".nomic", "section.card.job");
      await page.getByRole("button", { name: "(show)" }).click();
      await page.waitForTimeout(700);
      await shot("nomic-show", ".nomic", "section.card.job");
      await page.getByRole("button", { name: "Full text" }).click();
      await page.waitForTimeout(400);
      await shot("nomic-full", ".nomicp", "section.card.job");
      await page.getByRole("button", { name: "Timestamps" }).click();
    }
    // ---- 27b: quiet mic while recording a call (needs ~20 s of quiet You + audible Others)
    if (want("quiet")) {
      await reset(page, "scenario=done");
      await goto("#/");
      await page.evaluate(() => (window.__quiet = true));
      await page.getByRole("button", { name: "Record call" }).click();
      await page.waitForTimeout(23000);
      await shot("quiet", ".quiet27");
      await page.getByRole("button", { name: "Change microphone" }).click();
      await page.waitForTimeout(1500);
      await shot("quiet-menu", ".quiet27 .micmenu");
      await page.keyboard.press("Escape");
      await page.evaluate(() => (location.hash = "#/system"));
      await page.waitForTimeout(1200);
      await page.evaluate(() => window.scrollTo(0, 0));
      await shot("quiet-bar");
      await page.getByRole("button", { name: "Mic very quiet · Change" }).click();
      await page.waitForTimeout(1500);
      await shot("quiet-bar-change", ".quiet27");
      page.once("dialog", (d) => d.accept());
      await page.getByRole("button", { name: "Discard" }).first().click().catch(() => {});
      await page.waitForTimeout(500);
    }
    await ctx.close();
  }
  await b.close();
  console.log(results.join("\n"));
})();
