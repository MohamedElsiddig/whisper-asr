/**
 * #63 built review (GPU sharing help, approved 2026-10-30). READ-ONLY: p52-lib's guard aborts every non-GET request and
 * stubs /api/providers/{id}/models and /test, so nothing is written and the owner's provider keys are never used.
 *
 *   APPROVED = changes/63-gpu-help.js (steps abc) injected on the live app (APP_URL, default host.docker.internal:9000)
 *   NEW      = this build, a Vite dev container proxying /api to the same live app (argv[2], the container's bridge IP)
 *   tools/run.sh p63-built.cjs http://<preview IP>:5173
 * States the live data can't show (another machine, a picked worker, None, a long name) are route-stubbed on NEW only
 * and labelled [sample]. "Change" is pressed so the control shows (local state + GET /api/workers only).
 */
const { chromium, fs, path, ROOT, wait, inject } = require("./p52-lib.cjs");
const br = require("./built-review.cjs");
const { open, shot, mask } = br;
// built-review's pair() writes into its own folder; send ours to review-out/built-p63
const pair = (b, out, ...rest) => br.pair(b, path.join("..", "built-p63", out), ...rest);

const CUR = process.env.APP_URL || "http://host.docker.internal:9000";
const NEW = process.argv[2] || process.env.NEW_URL;
const OUT = path.join(ROOT, "review-out/built-p63");
fs.mkdirSync(path.join(OUT, "raw"), { recursive: true });
const HASH = "#/system?tab=text";
const SEL = "#gpu-sharing";

async function change(p) {
  const g = p.locator("#gpu-sharing");
  await g.waitFor({ timeout: 20000 });
  await g.scrollIntoViewIfNeeded();
  await g.getByRole("button", { name: "Change" }).click();
  await p.waitForSelector("#gpu-worker", { timeout: 10000 });
  await wait(p, 900);
}

/** Capture only: sticky bars (the System tabs) would cover the top of the card clip. */
const unstick = (p) => p.evaluate(() => {
  for (const el of document.querySelectorAll("body *")) {
    const pos = getComputedStyle(el).position;
    if (pos === "sticky" || pos === "fixed") el.style.position = "static";
  }
});

/** Label fit, page overflow, 44 px targets and Done-after-hint on the NEW page. */
const checks = (p) => p.evaluate(() => {
  const s = document.getElementById("gpu-worker");
  const cs = getComputedStyle(s);
  const c = document.createElement("canvas").getContext("2d");
  c.font = `${cs.fontWeight} ${cs.fontSize} ${cs.fontFamily}`;
  const box = s.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
  const r = (el) => el && el.getBoundingClientRect();
  const done = [...s.closest(".p58row").querySelectorAll(":scope > .link")][0];
  const hint = document.getElementById("gpu-worker-hint");
  const i = document.querySelector(".p63i");
  const x = document.querySelector(".p63close");
  return {
    box: Math.round(box),
    opts: [...s.options].map((o) => ({ t: o.text, w: Math.round(c.measureText(o.text).width), fits: c.measureText(o.text).width <= box })),
    overflow: document.documentElement.scrollWidth > window.innerWidth,
    doneBelowHint: r(done).top > r(hint).bottom - 1,
    info: [Math.round(r(i).width), Math.round(r(i).height)],
    close: x && r(x).width ? [Math.round(r(x).width), Math.round(r(x).height)] : null,
  };
});

const SHARED = { worker_id: "w1", worker_name: "This Mac", lm_base_url: "http://host.docker.internal:1234/v1", lm_host: "host.docker.internal:1234", shared: true, why: "same machine" };
let BASE = null; // the live GET /api/gpu-share, read once
const live = (patch) => ({ json: { ...BASE, ...patch } });
const WORKERS = { json: { workers: [{ id: "w1", name: "This Mac" }, { id: "w2", name: "gpu-laptop" }, { id: "w3", name: "studio-transcriber-rtx-4090-basement" }], routing: {} } };
const STATES = () => [
  ["auto-same", "Automatic · same machine (live)", {}],
  ["auto-other", "Automatic · another machine [sample]", { "**/api/gpu-share": live({ worker: "auto", domain: { ...SHARED, worker_id: "w2", worker_name: "gpu-laptop", shared: false, why: "LM Studio is on another machine — nothing to share" } }) }],
  ["chosen", "A worker picked by hand [sample]", { "**/api/gpu-share": live({ worker: "w2", domain: { ...SHARED, worker_id: "w2", worker_name: "gpu-laptop", why: "chosen on the card" } }) }],
  ["none", "None [sample]", { "**/api/gpu-share": live({ worker: "none", domain: { ...SHARED, worker_id: null, worker_name: null, shared: false, why: "no worker" } }) }],
  ["long", "Picked worker with a long name [sample]", { "**/api/gpu-share": live({ worker: "w3", domain: { ...SHARED, worker_id: "w3", worker_name: "studio-transcriber-rtx-4090-basement", why: "chosen on the card" } }) }],
];

(async () => {
  if (!NEW) throw new Error("pass the preview URL: tools/run.sh p63-built.cjs http://<ip>:5173");
  const b = await chromium.launch();
  const rq = await b.newContext();
  BASE = await (await rq.request.get(CUR + "/api/gpu-share")).json();
  await rq.close();
  const log = [];
  const note = "System → Wording → GPU sharing, \"Change\" pressed. APPROVED = changes/63-gpu-help.js (abc) injected on the live app; NEW = this build against the same live API "
    + "(Automatic, This Mac, same machine). Read-only: non-GET aborted, providers stubbed.";
  for (const theme of ["light", "dark"]) {
    for (const vp of ["desktop", "phone"]) {
      const tag = vp === "desktop" ? "2560×1440" : "390×844";
      for (const [name, openHow] of [["all", false], ["open", true]]) {
        const a = await open(b, CUR, theme, vp, HASH, {}, "#gpu-sharing .seg");
        await change(a.p);
        await inject(a.p, "63-gpu-help.js", { steps: "abc", open: openHow });
        await mask(a.p);
        const appr = await shot(a.p, SEL, false);
        await a.ctx.close();
        const n = await open(b, NEW, theme, vp, HASH, {}, "#gpu-sharing .seg"); // live workers, like APPROVED
        await change(n.p);
        await unstick(n.p);
        if (openHow) { await n.p.getByRole("button", { name: "How Share memory with works" }).click(); await wait(n.p, 300); }
        await mask(n.p);
        const nw = await shot(n.p, SEL, false);
        log.push({ theme, vp, name, ...(await checks(n.p)) });
        await n.ctx.close();
        await pair(b, `63-${name}-${vp}-${theme}.png`, appr, nw, {
          title: `#63 ${name === "open" ? "ⓘ pressed (How this works)" : "63a + 63b + 63c"} · GPU sharing · ${tag} · 2× · ${theme}`, note, theme,
          ll: "APPROVED · mockup injected on the live app", rl: "NEW · built", stack: vp === "desktop", dsf: 2, w: vp === "desktop" ? 1300 : 900,
        });
      }
      // NEW-only states (two per image), every state the detected line can say
      const imgs = [];
      for (const [key, label, stubs] of STATES()) {
        const n = await open(b, NEW, theme, vp, HASH, { "**/api/workers": WORKERS, ...stubs }, "#gpu-sharing .seg");
        await change(n.p);
        await unstick(n.p);
        await mask(n.p);
        imgs.push([label, await shot(n.p, SEL, false)]);
        log.push({ theme, vp, name: `state:${key}`, line: await n.p.evaluate(() => document.getElementById("gpu-worker-state")?.textContent ?? null), ...(await checks(n.p)) });
        await n.ctx.close();
      }
      for (let i = 0; i < imgs.length; i += 2) {
        const [l1, s1] = imgs[i];
        const [l2, s2] = imgs[i + 1] || imgs[i];
        await pair(b, `63-states-${String.fromCharCode(97 + i / 2)}-${vp}-${theme}.png`, s1, s2, {
          title: `#63 built · states · ${tag} · 2× · ${theme}`, note: "NEW build. /api/gpu-share is the live answer with worker/domain replaced where marked [sample]; /api/workers is [sample].",
          theme, ll: "NEW · " + l1, rl: "NEW · " + l2, stack: vp === "desktop", dsf: 2, w: vp === "desktop" ? 1300 : 900,
        });
      }
    }
  }
  fs.writeFileSync(path.join(OUT, "raw/checks.json"), JSON.stringify(log, null, 1));
  for (const r of log) console.log(r.theme, r.vp, r.name, "box", r.box, "fits", r.opts.map((o) => o.fits).join(","), "overflow", r.overflow, "doneBelowHint", r.doneBelowHint, "info", r.info, "close", r.close, r.line ? `| ${r.line}` : "");
  await b.close();
})();
