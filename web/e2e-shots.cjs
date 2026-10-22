// Screenshots of the built UI in mock mode (VITE_MOCK=1 dev server).
// node e2e-shots.cjs [baseUrl] [outDir] [filter]
// Needs Playwright: PLAYWRIGHT=/path/to/node_modules/playwright
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const path = require("path");
const BASE = process.argv[2] || "http://127.0.0.1:5175";
const OUT = process.argv[3] || path.resolve(__dirname, "../design/whisper-ui/review-out/build");
const FILTER = process.argv[4] || "";

const STATES = [
  { name: "transcribe-done", reset: "scenario=done", hash: "#/job/01JMOCKCLIP20" },
  { name: "transcribe-running", reset: "scenario=running&freeze=1", hash: "#/" },
  { name: "transcribe-recording", reset: "scenario=done", hash: "#/job/01JMOCKCLIP20", act: async (p) => { await p.getByRole("button", { name: "Record", exact: true }).click(); await p.waitForTimeout(3500); } },
  { name: "transcribe-empty", reset: "scenario=empty", hash: "#/" },
  { name: "transcribe-menu", reset: "scenario=done", hash: "#/job/01JMOCKCLIP20", act: async (p) => { await p.getByRole("button", { name: "Choose provider" }).click(); await p.waitForTimeout(200); } },
  { name: "transcribe-docs-409", reset: "scenario=done&providers=none", hash: "#/job/01JMOCKCLIP20", act: async (p) => { await p.getByRole("button", { name: /^Generate documents/ }).click(); await p.waitForTimeout(500); } },
  { name: "transcribe-docs-done", reset: "scenario=done", hash: "#/job/01JMOCKCLIP20", act: async (p) => { await p.getByRole("button", { name: /^Generate documents/ }).click(); await p.waitForTimeout(4600); } },
  { name: "transcribe-fulltext", reset: "scenario=done", hash: "#/job/01JMOCKCLIP20", view: "full" },
  { name: "transcribe-long-3h", reset: "scenario=done", hash: "#/job/01JMOCKLONG3H" },
  { name: "transcribe-long-3h-fulltext", reset: "scenario=done", hash: "#/job/01JMOCKLONG3H", view: "full" },
  { name: "history", reset: "scenario=done", hash: "#/history" },
  { name: "system", reset: "scenario=done&loaded=0", hash: "#/system" },
  { name: "system-picker", reset: "scenario=done&loaded=0", hash: "#/system", act: async (p) => { await p.getByRole("button", { name: /^Claude model/ }).click(); await p.waitForTimeout(500); } },
  { name: "system-picker-search", reset: "scenario=done&loaded=0", hash: "#/system", act: async (p) => { await p.getByRole("button", { name: /^OpenCode Go model/ }).click(); await p.keyboard.type("glm"); await p.waitForTimeout(500); } },
  { name: "system-picker-nomatch", reset: "scenario=done&loaded=0", hash: "#/system", act: async (p) => { await p.getByRole("button", { name: /^OpenCode Go model/ }).click(); await p.keyboard.type("gpt-oss"); await p.waitForTimeout(400); } },
  { name: "system-picker-error", reset: "scenario=done&loaded=0&models=error", hash: "#/system", act: async (p) => { await p.getByRole("button", { name: /^Claude model/ }).click(); await p.waitForTimeout(500); } },
  { name: "system-retention-confirm", reset: "scenario=done&loaded=0", hash: "#/system", act: async (p) => { await p.getByLabel("Audio").fill("1"); await p.getByRole("checkbox", { name: "Never" }).nth(1).uncheck(); await p.getByLabel("Transcripts").fill("7"); await p.locator("section[aria-labelledby=h-set]").getByRole("button", { name: "Save" }).click(); await p.waitForTimeout(600); } },
  { name: "api", reset: "scenario=done", hash: "#/api-docs" },
  // ---- change 14: call recording ----
  { name: "call-idle", reset: "scenario=done", hash: "#/job/01JMOCKCALL", src: "call" },
  { name: "call-unsupported", reset: "scenario=done", hash: "#/job/01JMOCKCALL", init: () => { delete Object.getPrototypeOf(navigator.mediaDevices).getDisplayMedia; } },
  { name: "call-picking", reset: "scenario=done", hash: "#/job/01JMOCKCALL", src: "call", init: () => { navigator.mediaDevices.getDisplayMedia = () => new Promise(() => {}); }, act: async (p) => { await p.getByRole("button", { name: "Record", exact: true }).click(); await p.waitForTimeout(1200); } },
  { name: "call-recording", reset: "scenario=done", hash: "#/job/01JMOCKCALL", src: "call", act: async (p) => { await p.getByRole("button", { name: "Record", exact: true }).click(); await p.waitForTimeout(3500); } },
  { name: "call-nocall", reset: "scenario=done", hash: "#/job/01JMOCKCALL", src: "call", init: () => { const md = navigator.mediaDevices; const orig = md.getDisplayMedia.bind(md); md.getDisplayMedia = async (o) => { const s = await orig(o); s.getAudioTracks().forEach((t) => { t.stop(); s.removeTrack(t); }); return s; }; }, act: async (p) => { await p.getByRole("button", { name: "Record", exact: true }).click(); await p.waitForTimeout(2500); } },
  { name: "call-speakers", reset: "scenario=done", hash: "#/job/01JMOCKCALL" },
  { name: "call-speakers-fulltext", reset: "scenario=done", hash: "#/job/01JMOCKCALL", view: "full" },
  // ---- change 17: visible buttons ----
  { name: "buttons-system", reset: "scenario=done&loaded=0", hash: "#/system" },
  { name: "buttons-system-dirty", reset: "scenario=done&loaded=0", hash: "#/system", act: async (p) => { await p.getByLabel("Audio").fill("14"); await p.locator("section[aria-labelledby=h-set]").scrollIntoViewIfNeeded(); await p.waitForTimeout(200); } },
  { name: "buttons-transcribe", reset: "scenario=done", hash: "#/job/01JMOCKCONV" },
  { name: "buttons-history", reset: "scenario=done", hash: "#/history" },
  { name: "buttons-api", reset: "scenario=done", hash: "#/api-docs" },
  // ---- change 16: Upload another ----
  { name: "upload-another", reset: "scenario=done", hash: "#/job/01JMOCKCLIP20" },
  { name: "upload-another-menu", reset: "scenario=done", hash: "#/job/01JMOCKCLIP20", act: async (p) => { await p.getByRole("button", { name: "Record instead" }).click(); await p.waitForTimeout(300); } },
  { name: "workers-system", reset: "scenario=done&loaded=0", hash: "#/system" },
  { name: "workers-system-add", reset: "scenario=done&loaded=0", hash: "#/system", act: async (p) => { await p.getByRole("button", { name: "+ Add worker" }).click(); await p.getByLabel("Name").fill("Studio PC"); await p.getByLabel("URL").fill("http://192.168.1.57:9000/v1"); await p.getByLabel("API key").fill("sk-local-82d1"); await p.getByRole("button", { name: "Test connection" }).click(); await p.waitForTimeout(900); } },
  { name: "workers-system-busy", reset: "scenario=running&freeze=1", hash: "#/system" },
  { name: "workers-system-model-missing", reset: "scenario=done&model=missing", hash: "#/system" },
  { name: "workers-system-model-downloading", reset: "scenario=done&model=downloading&freeze=1", hash: "#/system" },
  { name: "workers-transcribe", reset: "scenario=done", hash: "#/job/01JMOCKCLIP20" },
  { name: "workers-transcribe-select", reset: "scenario=done", hash: "#/job/01JMOCKCLIP20", act: async (p) => { await p.getByRole("combobox", { name: "Worker" }).focus(); await p.waitForTimeout(200); } },
  { name: "workers-transcribe-model-missing", reset: "scenario=done&model=missing", hash: "#/" },
  { name: "workers-transcribe-model-downloading", reset: "scenario=done&model=downloading&freeze=1", hash: "#/" },
  { name: "workers-history", reset: "scenario=done", hash: "#/history" },
  { name: "docs-ready", reset: "scenario=done", hash: "#/job/01JMOCKCLIP20", act: async (p) => { await p.getByRole("button", { name: /^Generate documents/ }).click(); await p.waitForTimeout(4600); await p.locator(".docs.v2").scrollIntoViewIfNeeded(); } },
  { name: "docs-notes", reset: "scenario=done", hash: "#/job/01JMOCKCONV", act: async (p) => { await p.locator(".docs.v2").scrollIntoViewIfNeeded(); } },
  { name: "docs-running", reset: "scenario=done", hash: "#/job/01JMOCKCLIP20", act: async (p) => { await p.getByRole("button", { name: /^Generate documents/ }).click(); await p.waitForTimeout(700); } },
  { name: "docs-regenerate-menu", reset: "scenario=done", hash: "#/job/01JMOCKCONV", act: async (p) => { await p.getByRole("button", { name: /Regenerate/ }).click(); await p.waitForTimeout(300); } },
  { name: "docs-409", reset: "scenario=done&providers=none", hash: "#/job/01JMOCKCLIP20", act: async (p) => { await p.getByRole("button", { name: /^Generate documents/ }).click(); await p.waitForTimeout(600); } },
  { name: "workers-transcribe-download-cancelled", reset: "scenario=done&model=cancelled", hash: "#/" },
  { name: "workers-transcribe-detecting", reset: "scenario=running&detecting=1&freeze=1", hash: "#/" },
  { name: "system-providers-none", reset: "scenario=done&providers=none&loaded=0", hash: "#/system" },
  { name: "system-providers-none-claude", reset: "scenario=done&providers=none&loaded=0", hash: "#/system", act: async (p) => { await p.locator(".prow", { hasText: "Claude" }).getByRole("button", { name: /Claude model/ }).click(); await p.waitForTimeout(700); } },
];
const VPS = { desk: { width: 2560, height: 1440 }, phone: { width: 390, height: 844 } };

(async () => {
  const b = await chromium.launch({ args: ["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream", "--autoplay-policy=no-user-gesture-required", "--auto-select-desktop-capture-source=Entire screen", "--enable-usermedia-screen-capturing"] });
  const report = [];
  for (const st of STATES) {
    if (FILTER && !st.name.includes(FILTER)) continue;
    for (const theme of ["light", "dark"]) {
      for (const [vpn, vp] of Object.entries(VPS)) {
        const ctx = await b.newContext({ viewport: vp, deviceScaleFactor: 2, permissions: ["microphone"] });
        await ctx.addInitScript(([t, v, src]) => { localStorage.setItem("theme", t); localStorage.setItem("transcriptView", v); if (src) localStorage.setItem("recSrc", src); }, [theme, st.view || "timestamps", st.src || ""]);
        if (st.init) await ctx.addInitScript(st.init);
        const p = await ctx.newPage();
        p.setDefaultTimeout(8000);
        const errs = [];
        p.on("pageerror", (e) => errs.push(String(e)));
        await p.request.get(`${BASE}/__mock/reset?${st.reset}`);
        await p.goto(`${BASE}/${st.hash}`, { waitUntil: "load" });
        await p.waitForSelector(".kpis, .pgrid, #p-history", { timeout: 8000 }).catch(() => {});
        await p.waitForTimeout(900);
        await p.waitForTimeout(700);
        if (st.act) await st.act(p).catch((e) => errs.push("act: " + e.message.split("\n")[0]));
        const m = await p.evaluate(() => ({ sw: document.documentElement.scrollWidth, iw: innerWidth, sh: document.documentElement.scrollHeight }));
        const file = `${OUT}/${st.name}-${theme}-${vpn}.png`;
        await p.screenshot({ path: file, fullPage: vpn === "phone" && !st.name.includes("picker") && !st.name.includes("menu") });
        report.push(`${path.basename(file)} sw=${m.sw} iw=${m.iw} sh=${m.sh}${m.sw > m.iw ? " OVERFLOW" : ""}${errs.length ? " ERR " + errs.join(";") : ""}`);
        await ctx.close();
      }
    }
  }
  await b.close();
  console.log(report.join("\n"));
})();
