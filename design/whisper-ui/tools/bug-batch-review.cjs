/**
 * Bug batch (31 Oct) — CURRENT vs NEW captures for the web half: "Re-run as Arabic / English" on a finished job
 * (owner Q3 A, mockup waived) and the GPU sharing card's idle rule + Protected list (Q5, mockup waived) + BUG-12's
 * "Share memory with".
 * CURRENT = the live app (APP_PORT, read-only). NEW = the uncommitted web/ bundle (review-out/bug-batch/_dist), served
 * by Playwright on the same origin. p52-lib's guard aborts every non-GET and stubs the provider /models and /test
 * routes, so nothing is written to the live app and no provider key is used.
 * [sample] data, on BOTH sides so no real recording or meeting text is ever captured: the job (`bb-sample`).
 * NEW only: `/api/gpu-share` and `/api/gpu-share/lmstudio` (the live app predates the bug batch's rule/protected/
 * worker_options fields), shaped per docs/API-CONTRACT.md.
 *   APP_PORT=8010 tools/run.sh bug-batch-review.cjs        ONLY=gpu,job → some scenes
 */
const { chromium, fs, path, APP, ROOT, VP, wait, guard } = require("./p52-lib.cjs");
const OUT = path.join(ROOT, "review-out/bug-batch");
const DIST = path.join(OUT, "_dist");
const ONLY = (process.env.ONLY || "").split(",").filter(Boolean);
const NOW = Date.now();
const iso = (ms) => new Date(NOW - ms).toISOString();

// ------------------------------------------------------------------ [sample] data
const JOB_ID = "bb-sample";
const SEGS = [
  [0, 4.2, "[sample] Good morning, let's start with the release plan."],
  [4.2, 9.8, "[sample] The build is green, and the installer is ready for testing."],
  [9.8, 15.1, "[sample] Next week we look at the dictation shortcuts."],
  [15.1, 21.4, "[sample] Any questions before we close?"],
].map(([start, end, text], idx) => ({ idx, start, end, text, speaker: null }));
const JOB = {
  id: JOB_ID, filename: "Sample call.webm", source: "record", size_bytes: 3_400_000, audio_sec: 2878, language_req: "auto",
  language: "id", language_source: "detected", language_confidence: "unsure", prompt: "", status: "done", progress: 1, eta_sec: null, queue_position: null,
  error: null, created_at: iso(3600_000), started_at: iso(3500_000), finished_at: iso(3000_000), processing_sec: 300, speed_x: 9.6,
  segment_count: SEGS.length, audio_available: true, documents: { status: "none", error: null, files: [] }, model: "large-v3",
  channels: 1, worker_label: "GPU worker", marks: [], segments: SEGS,
};
const OPTS = [{ id: "gpu", name: "GPU worker (this machine)", default: true, same_machine: true }];
const SHARE = (o = {}) => ({
  policy: "always", may_unload: ["*"], rule: "idle", protected: ["qwen3.5-4b"], worker: "auto", worker_options: OPTS,
  margin_mb: 600, min_resident_sec: 10, source: "lmstudio", applies: true,
  domain: { worker_id: "gpu", worker_name: "GPU worker (this machine)", lm_base_url: "http://192.168.1.50:1234/v1", lm_host: "192.168.1.50:1234", shared: true, why: "same machine (this host's own address)" },
  memory: { kind: "vram", total_mb: 8188, free_mb: 7688 }, footprints: [],
  events: [
    { at: iso(120_000), task: "transcription", policy: "always", outcome: "freed", line: "freed lfm3-1.7b · 4.6 GB · 0.3 s" },
    { at: iso(600_000), task: "clean-up", policy: "always", outcome: "kept:protected", line: null },
  ],
  ...o,
});
const LM = [
  { key: "lfm3-1.7b", display_name: "LFM3 1.7B", type: "llm", size_bytes: 1.9 * 1024 ** 3, loaded: [{ instance_id: "lfm3-1.7b", ours: true, in_flight: 0, claimed: false, loaded_sec: 40 }] },
  { key: "qwen3.5-4b", display_name: "Qwen3.5 4B", type: "llm", size_bytes: 2.7 * 1024 ** 3, loaded: [] },
  { key: "gemma-4-e4b", display_name: "Gemma 4 E4B", type: "llm", size_bytes: 3.1 * 1024 ** 3, loaded: [] },
  { key: "text-embedding-nomic", display_name: null, type: "embedding", size_bytes: 1e8, loaded: [] },
];

const j = (r, body, status = 200) => r.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
async function stubJob(ctx) {
  await ctx.route(/\/api\/jobs\/bb-sample(\?.*)?$/, (r) => (r.request().method() === "GET" ? j(r, JOB) : r.abort()));
  await ctx.route(/\/api\/jobs\/bb-sample\/.+/, (r) => (r.request().method() === "GET" ? j(r, { error: "sample job" }, 404) : r.abort()));
}
async function stubShare(ctx, share) {
  await ctx.route(/\/api\/gpu-share(\?.*)?$/, (r) => (r.request().method() === "GET" ? j(r, share) : r.abort()));
  await ctx.route(/\/api\/gpu-share\/lmstudio(\?.*)?$/, (r) => (r.request().method() === "GET" ? j(r, LM) : r.abort()));
}

const MIME = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml", ".png": "image/png", ".woff2": "font/woff2", ".woff": "font/woff", ".json": "application/json", ".ico": "image/x-icon", ".webmanifest": "application/manifest+json" };
async function serveBuilt(ctx) {
  await ctx.route((u) => u.origin === new URL(APP).origin && !u.pathname.startsWith("/api") && !u.pathname.startsWith("/v1"), (r) => {
    const u = new URL(r.request().url());
    let f = path.join(DIST, decodeURIComponent(u.pathname));
    if (!f.startsWith(DIST) || !fs.existsSync(f) || fs.statSync(f).isDirectory()) f = path.join(DIST, "index.html");
    r.fulfill({ status: 200, contentType: MIME[path.extname(f)] || "application/octet-stream", body: fs.readFileSync(f) });
  });
}

async function openPage(b, theme, vp, sc, built) {
  const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, colorScheme: theme });
  await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch {} }, theme);
  await guard(ctx);
  await stubJob(ctx);
  if (built) {
    if (sc.share) await stubShare(ctx, sc.share);
    await serveBuilt(ctx);
  }
  const p = await ctx.newPage();
  for (let i = 0; i < 4; i++) {
    try { await p.goto(APP + "/" + sc.hash, { waitUntil: "load", timeout: 30000 }); break; }
    catch (e) { if (i === 3) throw e; await wait(p, 3000); }
  }
  await wait(p, 2500);
  if (sc.ready) await p.waitForSelector(sc.ready, { timeout: 30000 }).catch(() => console.log("!! not ready", sc.ready));
  // Before any action: a full-page clip lower down would otherwise carry the sticky bars over the card, and
  // changing them later re-lays out the page (which closes an open portal menu).
  await p.addStyleTag({ content: ".sttabs, .top, header { position: static !important; }" });
  await wait(p, 1200);
  return { ctx, p };
}
/** Sanitise what the capture shows: home paths and LAN addresses. */
const scrub = (p) => p.evaluate(() => {
  const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let n; (n = w.nextNode());) {
    let v = n.nodeValue;
    v = v.replace(/\/(home|Users)\/[^/\s"']+/g, "/Users/you").replace(/\b(10|172|192)\.\d{1,3}\.\d{1,3}\.\d{1,3}\b/g, "192.168.1.50");
    if (v !== n.nodeValue) n.nodeValue = v;
  }
  document.querySelectorAll("input, option").forEach((i) => {
    const re = /\b(10|172|192)\.\d+\.\d+\.\d+/g;
    if (i.value && re.test(i.value)) i.value = i.value.replace(re, "192.168.1.50");
  });
});
const overflow = (p) => p.evaluate(() => ({ sw: document.documentElement.scrollWidth, iw: window.innerWidth }));
/** One clip around the union of the selectors' boxes (the portal menu lives outside the card). */
async function shot(p, sels, pad = 12) {
  const clip = await p.evaluate(([ss, pd]) => {
    const els = ss.map((s) => document.querySelector(s)).filter(Boolean);
    if (!els.length) return null;
    if (!document.querySelector(".pmenu-host")) { els[0].scrollIntoView({ block: "start" }); window.scrollTo(0, 0); }
    const rs = els.map((e) => e.getBoundingClientRect());
    const x0 = Math.max(0, Math.min(...rs.map((r) => r.left)) - pd);
    const y0 = Math.max(0, Math.min(...rs.map((r) => r.top)) + window.scrollY - pd);
    const x1 = Math.min(window.innerWidth, Math.max(...rs.map((r) => r.right)) + pd);
    const y1 = Math.max(...rs.map((r) => r.bottom)) + window.scrollY + pd;
    return { x: x0, y: y0, width: x1 - x0, height: y1 - y0 };
  }, [sels, pad]);
  await wait(p, 150);
  if (!clip) { console.log("!! no element", sels.join(", ")); return (await p.screenshot({ fullPage: true })).toString("base64"); }
  // A full-page shot resizes the viewport, which closes an open portal menu: stay in the viewport when it fits.
  const vh = await p.evaluate(() => window.innerHeight);
  const fits = clip.y - (await p.evaluate(() => window.scrollY)) + clip.height <= vh;
  if (fits) clip.y -= await p.evaluate(() => window.scrollY);
  return (await p.screenshot({ fullPage: !fits, clip })).toString("base64");
}
async function pair(b, out, left, right, { title, note, theme, w, stack }) {
  const p = await b.newPage({ viewport: { width: w, height: 800 }, deviceScaleFactor: 1 });
  const bg = theme === "dark" ? "#05080d" : "#0f172a";
  await p.setContent(`<body style="margin:0;background:${bg};font:600 24px system-ui;color:#fff;padding:24px">
    <div style="font-size:30px;margin-bottom:6px">${title}</div>
    <div style="font:400 19px system-ui;color:#cbd5e1;margin-bottom:18px">${note}</div>
    <div style="display:flex;gap:36px;align-items:flex-start;${stack ? "flex-direction:column" : ""}">
    <div style="flex:1;min-width:0;width:100%"><div style="margin-bottom:10px">CURRENT · live app (read-only)</div><img style="max-width:100%;border-radius:8px;border:1px solid #334155" src="data:image/png;base64,${left}"></div>
    <div style="flex:1;min-width:0;width:100%"><div style="margin-bottom:10px;color:#93c5fd">NEW · built web/ bundle (uncommitted) · [sample] data</div><img style="max-width:100%;border-radius:8px;border:1px solid #334155" src="data:image/png;base64,${right}"></div></div></body>`);
  await wait(p, 300);
  await p.screenshot({ path: path.join(OUT, out), fullPage: true });
  await p.close();
  console.log("wrote", out);
}

/** Open "Change" and show the select's choices as a list box (capture only: a closed native select hides them). */
async function openChange(p) {
  const btn = p.locator("#gpu-sharing button.link", { hasText: "Change" });
  if (!(await btn.count())) return console.log("!! no Change");
  await btn.first().click();
  await p.waitForSelector("#gpu-worker", { timeout: 15000 }).catch(() => console.log("!! no #gpu-worker"));
  await wait(p, 1500);
  await p.evaluate(() => { const s = document.getElementById("gpu-worker"); if (s) { s.size = s.options.length; s.style.height = "auto"; } });
  await wait(p, 200);
}
async function openRerun(p) {
  const t = p.getByRole("button", { name: "More re-run languages" });
  if (!(await t.count())) return console.log("!! no re-run toggle");
  await t.first().click();
  await wait(p, 500);
}

const GPU = ["#gpu-sharing"];
const JOBSEL = [".card.job .jh", ".card.job .actsbar", ".pmenu-host"];
// [id, caption, scene, act]
const SC = [
  ["gpu", "GPU sharing · idle rule + Protected (keep loaded)", { hash: "#/system?tab=text", ready: "#gpu-sharing .p58row", share: SHARE(), sel: GPU }],
  ["gpu-change", "GPU sharing · Change → Share memory with (BUG-12: no This Mac, no offline worker, one 'same machine')", { hash: "#/system?tab=text", ready: "#gpu-sharing .p58row", share: SHARE(), sel: GPU }, openChange],
  ["gpu-allowlist", "GPU sharing · a saved explicit list (allow_list) is read-only, with Switch to the idle rule", { hash: "#/system?tab=text", ready: "#gpu-sharing .p58row", share: SHARE({ rule: "allow_list", may_unload: ["qwen3.5-4b", "gemma-4-e4b"], protected: [] }), sel: GPU }],
  ["job", "Finished job · Re-run as Arabic (detected Indonesian, marked unsure; the Settings default first)", { hash: `#/job/${JOB_ID}`, ready: ".card.job .jh", sel: JOBSEL }],
  ["job-menu", "Finished job · ▾ offers Re-run as English", { hash: `#/job/${JOB_ID}`, ready: ".card.job .jh", sel: JOBSEL }, openRerun],
];
const NOTE = "LEFT = the live app as deployed (read-only). RIGHT = the uncommitted web/ bundle on the same live GETs. The job is [sample] data on both sides; NEW's /api/gpu-share + /lmstudio are [sample] data per the contract (the live app predates the bug batch). The worker select is drawn as an open list for the capture only. No request was sent that changes state.";

(async () => {
  const b = await chromium.launch({ args: ["--disable-features=BlockInsecurePrivateNetworkRequests,PrivateNetworkAccessSendPreflights,PrivateNetworkAccessRespectPreflightResults,LocalNetworkAccessChecks"] });
  const log = [];
  for (const theme of ["light", "dark"]) for (const vp of ["desktop", "phone"]) {
    const tag = vp === "desktop" ? "2560×1440" : "390×844";
    for (const [id, cap, sc, act] of SC) {
      if (ONLY.length && !ONLY.some((o) => id === o || id.startsWith(o + "-"))) continue;
      const side = async (built) => {
        const { ctx, p } = await openPage(b, theme, vp, sc, built);
        if (act) await act(p);
        await scrub(p);
        const s = await shot(p, sc.sel);
        const o = await overflow(p);
        await ctx.close();
        return { s, o };
      };
      const L = await side(false);
      const R = await side(true);
      log.push({ id, theme, vp, current: L.o, new: R.o });
      await pair(b, `${id}-${vp}-${theme}.png`, L.s, R.s, { title: `${cap} · ${tag} · 2× · ${theme}`, note: NOTE, theme, w: vp === "desktop" ? 5168 : 1660, stack: vp === "desktop" });
    }
  }
  const ofile = path.join(OUT, "overflow.json");
  const prev = fs.existsSync(ofile) ? JSON.parse(fs.readFileSync(ofile, "utf8")) : [];
  const key = (x) => `${x.id}/${x.theme}/${x.vp}`;
  fs.writeFileSync(ofile, JSON.stringify([...prev.filter((x) => !log.some((y) => key(y) === key(x))), ...log], null, 1));
  console.log("NEW overflow at 390:", JSON.stringify(log.filter((x) => x.vp === "phone").map((x) => [x.id, x.theme, x.new.sw])));
  await b.close();
})();
