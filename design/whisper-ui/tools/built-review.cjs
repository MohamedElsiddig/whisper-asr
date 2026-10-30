/**
 * Built-UI review captures for GS-7 (#58e GPU sharing), 56n4 (LM Studio token) and G2-S2 (#55e + #58f Mac Dictation
 * card). READ-ONLY: p52-lib's guard aborts every non-GET request and stubs /api/providers/{id}/models and /test, so
 * nothing is written and the owner's provider keys are never used.
 *
 *   CURRENT  = the live app (APP_URL, default host.docker.internal:9000), today's build.
 *   NEW      = the new web build served by a Vite dev container (NEW_URL, default host.docker.internal:5181)
 *              proxying /api to the same live app.
 *   APPROVED = the approved mockup prototype injected on the live page (changes/*.js), for the zoom comparisons.
 *
 *   tools/run.sh built-review.cjs gs7|token|dict|all http://<preview container IP>:5181
 * Sample data ([sample] in the captions) is route-stubbed on the NEW page only where the live state can't show a
 * state (an answering model, a 401, a Mac dictation install that G2-S1 has not built yet).
 */
const { chromium, fs, path, ROOT, VP, wait, guard, inject } = require("./p52-lib.cjs");

const CUR = process.env.APP_URL || "http://host.docker.internal:9000";
// Vite refuses a "host.docker.internal" Host header, so pass the preview container's bridge IP (argv[3]).
const NEW = process.argv[3] || process.env.NEW_URL || "http://host.docker.internal:5181";
const OUT = path.join(ROOT, "review-out/built-gs7-56n4-g2s2");
fs.mkdirSync(OUT, { recursive: true });
const WHAT = process.argv[2] || process.env.ONLY || "all";

const mask = (p) => p.evaluate(() => {
  const re = /\/Users\/[^/\s"']+/g;
  const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let n; (n = w.nextNode());) if (re.test(n.nodeValue)) n.nodeValue = n.nodeValue.replace(re, "/Users/<name>");
});

async function open(b, base, theme, vp, hash, stubs = {}, ready = null) {
  const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, colorScheme: theme });
  await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch {} }, theme);
  await guard(ctx);
  for (const [pattern, body] of Object.entries(stubs)) {
    await ctx.route(pattern, async (r) => {
      if (r.request().method() !== "GET") return r.abort();
      if (body.live) {
        // the live answer, one field changed ([sample]); GET only, so nothing is ever written
        const res = await r.fetch();
        const j = await res.json().catch(() => ({}));
        return r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(body.live(j)) });
      }
      return r.fulfill({ status: body.status || 200, contentType: "application/json", body: JSON.stringify(body.json) });
    });
  }
  const p = await ctx.newPage();
  for (let i = 0; i < 3; i++) {
    try { await p.goto(base + "/" + hash, { waitUntil: "load", timeout: 30000 }); break; }
    catch (e) { if (i === 2) throw e; await wait(p, 1500); }
  }
  if (ready) await p.waitForSelector(ready, { timeout: 20000 }).catch(() => console.log("!! not ready:", ready, hash));
  await wait(p, ready ? 800 : 3000);
  await mask(p);
  return { ctx, p };
}

const clipOf = (p, sel, pad = 24) => p.evaluate(([s, pd]) => {
  const el = document.querySelector(s);
  if (!el) return null;
  el.scrollIntoView({ block: "start" });
  const r = el.getBoundingClientRect();
  return { x: Math.max(0, r.x - pd), y: Math.max(0, r.y + window.scrollY - pd), width: r.width + pd * 2, height: r.height + pd * 2 };
}, [sel, pad]);

async function shot(p, sel, full) {
  if (!sel) return (await p.screenshot({ fullPage: full })).toString("base64");
  const c = await clipOf(p, sel);
  if (!c) return (await p.screenshot({ fullPage: full })).toString("base64");
  return (await p.screenshot({ clip: c, fullPage: true })).toString("base64");
}

async function pair(b, out, left, right, { title, note, ll, rl, w = 2400, theme = "light", stack = false, dsf = 1 }) {
  const p = await b.newPage({ viewport: { width: w, height: 800 }, deviceScaleFactor: dsf });
  const bg = theme === "dark" ? "#05080d" : "#0f172a";
  await p.setContent(`<body style="margin:0;background:${bg};font:600 24px system-ui;color:#fff;padding:24px">
    <div style="font-size:30px;margin-bottom:6px">${title}</div>
    <div style="font:400 19px system-ui;color:#cbd5e1;margin-bottom:18px">${note}</div>
    <div style="display:flex;gap:36px;align-items:flex-start;${stack ? "flex-direction:column" : ""}">
    <div style="flex:1;min-width:0;width:100%"><div style="margin-bottom:10px">${ll}</div><img style="width:100%;border-radius:8px;border:1px solid #334155" src="data:image/png;base64,${left}"></div>
    <div style="flex:1;min-width:0;width:100%"><div style="margin-bottom:10px;color:#93c5fd">${rl}</div><img style="width:100%;border-radius:8px;border:1px solid #334155" src="data:image/png;base64,${right}"></div></div></body>`);
  await wait(p, 300);
  await p.screenshot({ path: path.join(OUT, out), fullPage: true });
  await p.close();
  console.log("wrote", out);
}

const VPS = [["desktop", "2560×1440"], ["phone", "390×844 (full page)"]];
const PW = (vp) => (vp === "desktop" ? { w: 2400, dsf: 1 } : { w: 1100, dsf: 2 });
const ZW = (vp) => ({ stack: vp === "desktop", dsf: 2, w: vp === "desktop" ? 1300 : 900 });

/** A generic "show these two cards side by side" run: CURRENT full page vs NEW, then APPROVED vs NEW zoomed. */
async function feature(b, { key, hash, sel, title, note, approved, newStubs = {}, curPrep, newPrep, ready = null }) {
  for (const theme of ["light", "dark"]) {
    for (const [vp, tag] of VPS) {
      const full = vp === "phone";
      const c = await open(b, CUR, theme, vp, hash);
      if (curPrep) await curPrep(c.p);
      const cur = await shot(c.p, null, full);
      let appr = null;
      if (approved) {
        for (const [file, opts] of approved) await inject(c.p, file, opts);
        await mask(c.p);
        appr = await shot(c.p, sel, full);
      }
      await c.ctx.close();
      const n = await open(b, NEW, theme, vp, hash, newStubs, ready);
      if (newPrep) await newPrep(n.p);
      const nw = await shot(n.p, null, full);
      const nz = await shot(n.p, sel, full);
      await n.ctx.close();
      await pair(b, `${key}-${vp}-${theme}.png`, cur, nw, { title: `${title} · ${tag} · ${theme}`, note, theme, ll: "CURRENT · live app (today's build)", rl: "NEW · built (this change)", ...PW(vp) });
      if (appr) await pair(b, `${key}-zoom-${vp}-${theme}.png`, appr, nz, { title: `${title} · 2× zoom · ${vp} · ${theme}`, note, theme, ll: "APPROVED · mockup prototype injected on the live page", rl: "NEW · built", ...ZW(vp) });
    }
  }
}

/** NEW-only states (desktop, 2×, card clip), two per image. */
async function states(b, { key, hash, sel, title, note, list, ready = null }) {
  for (const theme of ["light", "dark"]) {
    for (let i = 0; i < list.length; i += 2) {
      const imgs = [];
      for (const s of list.slice(i, i + 2)) {
        const n = await open(b, NEW, theme, "desktop", hash, s.stubs || {}, s.ready === undefined ? ready : s.ready);
        if (s.prep) await s.prep(n.p);
        imgs.push(await shot(n.p, sel, false));
        await n.ctx.close();
      }
      if (imgs.length < 2) imgs.push(imgs[0]);
      await pair(b, `${key}-states-${String.fromCharCode(97 + i / 2)}-${theme}.png`, imgs[0], imgs[1], { title: `${title} · states · 2× · ${theme}`, note, theme, ll: "NEW · " + list[i].label, rl: "NEW · " + (list[i + 1] || list[i]).label, stack: true, dsf: 2, w: 1300 });
    }
  }
}

// ------------------------------------------------------------------------------------------------ GS-7 · #58e
const GPU_BASE = {
  policy: "smart", may_unload: [], worker: "auto", margin_mb: 600, min_resident_sec: 10, source: "lmstudio", applies: true,
  domain: { worker_id: "w1", worker_name: "This Mac", lm_base_url: "http://host.docker.internal:1234/v1", lm_host: "host.docker.internal:1234", shared: true, why: "same machine" },
  memory: { kind: "unified", total_mb: 49152, free_mb: 31744 }, footprints: [], events: [],
};
const at = (h, m) => new Date(2026, 9, 30, h, m).toISOString();
const EV = (laptop) => [
  { at: at(14, 2), task: "dictation-cleanup", policy: "smart", outcome: laptop ? "freed" : "fit", line: laptop ? "freed Whisper large-v3 · 3.1 GB · 0.6 s" : null },
  { at: at(13, 58), task: "clean-up", policy: "smart", outcome: laptop ? "freed" : "fit", line: laptop ? "freed Whisper large-v3 · 3.1 GB · 0.7 s" : null },
  { at: at(13, 40), task: "clean-up", policy: "smart", outcome: "kept:answering", line: "kept: LM Studio was answering" },
];
const LM = (key, gb, o = {}) => [{ key, display_name: null, type: "llm", size_bytes: gb * 1024 ** 3, loaded: [{ instance_id: "inst-1", ours: false, in_flight: o.answering ? 1 : 0, claimed: false, loaded_sec: 40 }] },
  { key: "nvidia-nemotron-3.5-bolt-e4b", display_name: null, type: "llm", size_bytes: 4.1 * 1024 ** 3, loaded: [] }];
const gpuStub = (share, lm) => ({ "**/api/gpu-share": { json: share }, "**/api/gpu-share/lmstudio": { json: lm } });

async function gs7(b) {
  const note = "System → Wording. CURRENT = the live app; NEW = this build against the same live API (real policy, domain, memory, events and LM Studio list); "
    + "APPROVED = changes/58e-gpu-sharing.js injected on the live page (its sizes/free memory/swaps are [sample]). Read-only: non-GET aborted, providers stubbed.";
  await feature(b, { key: "gs7-wording", hash: "#/system?tab=text", sel: "#tmcard", title: "GS-7 · GPU sharing (#58e)", note, ready: "#gpu-sharing .seg", approved: [["58e-gpu-sharing.js", { state: "smart" }]] });
  const sn = "NEW build, desktop 2560, Text model card. /api/gpu-share and /api/gpu-share/lmstudio are stubbed with [sample] data for each state (models, sizes, memory, swaps).";
  const SAMPLE = gpuStub({ ...GPU_BASE, events: EV(false) }, LM("google/gemma-4-26b-a4b-qat", 15.6));
  await states(b, { key: "gs7", hash: "#/system?tab=text", sel: "#tmcard", title: "GS-7 · GPU sharing", note: sn, ready: "#gpu-sharing .seg", list: [
    { label: "Smart · same machine · loaded model + swaps [sample]", stubs: SAMPLE },
    { label: "Force unload pressed while LM Studio is answering (56d4 confirm) [sample]", stubs: gpuStub({ ...GPU_BASE, events: EV(false) }, LM("google/gemma-4-26b-a4b-qat", 15.6, { answering: true })),
      prep: async (p) => { await p.getByRole("button", { name: /^Force unload / }).first().click({ timeout: 8000 }); await wait(p, 300); } },
    { label: "Worker and LM Studio on different machines [sample]", stubs: gpuStub({ ...GPU_BASE, domain: { ...GPU_BASE.domain, worker_name: "gpu-laptop", lm_host: "host.docker.internal:1234", shared: false, why: "LM Studio is on another machine — nothing to share" } }, []) },
    { label: "8 GB laptop card: swaps + the 2B tip [sample]", stubs: gpuStub({ ...GPU_BASE, domain: { ...GPU_BASE.domain, worker_name: "gpu-laptop", why: "chosen on the card" }, memory: { kind: "vram", total_mb: 8188, free_mb: 2150 }, events: EV(true) }, LM("qwen3.8-4b", 3.4)) },
    { label: "Free memory unknown on this worker [sample]", stubs: gpuStub({ ...GPU_BASE, memory: { kind: null, total_mb: null, free_mb: null } }, []) },
    { label: "Change → Share memory with (worker choice) [sample]", stubs: { ...SAMPLE, "**/api/workers": { json: { workers: [{ id: "w1", name: "This Mac" }, { id: "w2", name: "gpu-laptop" }], routing: {} } } },
      prep: async (p) => { await p.getByRole("button", { name: "Change" }).click(); await wait(p, 500); } },
  ] });
}

module.exports = { open, shot, pair, feature, states, mask, wait, inject, CUR, NEW, OUT };

if (require.main === module) {
  (async () => {
    const b = await chromium.launch();
    const extra = (() => { try { return require("./built-review-more.cjs"); } catch { return {}; } })();
    if (WHAT === "all" || WHAT === "gs7") await gs7(b);
    if ((WHAT === "all" || WHAT === "token") && extra.token) await extra.token(b);
    if ((WHAT === "all" || WHAT === "dict") && extra.dict) await extra.dict(b);
    await b.close();
  })();
}
