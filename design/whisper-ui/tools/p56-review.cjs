/**
 * #56 Home Assistant (Wyoming) — review captures (design only, READ-ONLY against the live app).
 *   tools/run.sh p56-review.cjs        → every change, light + dark, 2560×1440 crop (2×) + 390×844 (2×)
 *   ONLY=56c,56d                       → just those changes;  SHEETONLY=1 → only the HTML sheet shots
 * Reuses p52-lib's guard: every non-GET request is aborted, /api/providers/{id}/models and /test are stubbed,
 * and /api/wyoming* (does not exist yet) is fulfilled empty. /Users/<name> paths are masked before any capture.
 * LEFT is the real app for 56a/56b; for later changes LEFT is the previous proposed state injected on the
 * real page (so only that change differs). All Home Assistant data is [sample].
 */
const { chromium, fs, path, ROOT, wait, open } = require("./p52-lib.cjs");
const OUT = path.join(ROOT, "review-out/p56-home-assistant");
fs.mkdirSync(path.join(OUT, "raw"), { recursive: true });
const JS = fs.readFileSync(path.join(ROOT, "changes/56-home-assistant.js"), "utf8");
const ONLY = (process.env.ONLY || "").split(",").filter(Boolean);

const mask = (p) => p.evaluate(() => {
  const re = /\/Users\/[^/\s"']+/g;
  const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let n; (n = w.nextNode());) if (re.test(n.nodeValue)) n.nodeValue = n.nodeValue.replace(re, "/Users/<name>");
});

async function apply(p, state, extra) {
  if (state == null) return;
  await p.evaluate((o) => { window.__S52 = o; window.__S52_APPLIED = false; window.scrollTo(0, 0); document.querySelectorAll("main, .main").forEach((m) => (m.scrollTop = 0)); }, { state, ...(extra || {}) });
  await p.addScriptTag({ content: JS });
  await p.waitForFunction(() => window.__S52_APPLIED === true, null, { timeout: 10000 });
  if (extra && extra.noPhone) await p.evaluate(() => { const s = document.getElementById("p56-css"); s.textContent = s.textContent.split("@container")[0]; });
  await wait(p, 350);
}

async function pair(b, out, left, right, { title, note, ll, rl, w = 2400, theme, stack = false, dsf = 1 }) {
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

const SAMPLE = "Home Assistant data is [sample]: HA 192.168.1.60, laptop 192.168.1.50 / gpu-laptop, migration range 10310–10319. Real app at :9000, read-only.";
const CH = [
  { id: "56a", slug: "connections-tab", L: null, R: "tab", t: "Connections tab in the System strip", ll: "CURRENT · real app (6 tabs)", rl: "NEW · 7th tab “Connections”", full: true, strip: true },
  { id: "56b", slug: "card-empty", L: "empty-env", R: "empty", t: "Home Assistant card · empty / off · network access from the UI", ll: "BEFORE · 56b as first proposed (.env block)", rl: "NEW · “Network access · Only this machine” + button, no .env" },
  { id: "56b0", slug: "card-empty-real", L: null, R: "empty", t: "Home Assistant card · empty / off (vs the real app)", ll: "CURRENT · real app (no Home Assistant settings)", rl: "NEW · Connections → card, only this machine", full: true },
  { id: "56b2", slug: "network-panel", L: "empty", R: "net-panel", t: "Network access · choose the address (56b)", ll: "BEFORE · 56b", rl: "NEW · addresses from the host helper, ports, one warning, Apply" },
  { id: "56b3", slug: "network-progress", L: "net-panel", R: "net-progress", t: "Network access · applying (56b)", ll: "BEFORE · panel", rl: "NEW · live steps, Reconnecting… while the app restarts" },
  { id: "56b4", slug: "network-busy", L: "net-panel", R: "net-busy", t: "Network access · a transcription is running (56b)", ll: "BEFORE · panel", rl: "NEW · refused with Wait and apply automatically" },
  { id: "56b5", slug: "network-done", L: "net-progress", R: "net-done", t: "Network access · done (56b)", ll: "BEFORE · applying", rl: "NEW · reachable + Change… / Turn off" },
  { id: "56c", slug: "listeners", L: "empty", R: "list", t: "Listeners table", ll: "BEFORE · 56b injected", rl: "NEW · two listeners (the owner's pipelines) [sample]" },
  { id: "56d", slug: "form", L: "list", R: "form", t: "Add / edit listener form", ll: "BEFORE · 56c injected", rl: "NEW · Add listener opened" },
  { id: "56d2", slug: "form-validation", L: "form", R: "form-errors", t: "Form validation (56d)", ll: "BEFORE · 56d form", rl: "NEW · inline errors: name taken, port outside range, bad address" },
  { id: "56d3", slug: "parakeet-gpu", L: "form", R: "form-gpu", t: "Form · Parakeet v2 on GPU (56d/56e)", ll: "BEFORE · Parakeet on CPU: No GPU needed", rl: "NEW · Runs on GPU → GPU sharing applies; LM Studio model dropdown + Loaded now" },
  { id: "56d4", slug: "force-unload", L: "form-gpu", R: "form-force", t: "Form · Force unload confirm (56d)", ll: "BEFORE · 56d3", rl: "NEW · Force unload while LM Studio is answering → confirm" },
  { id: "56c2", slug: "listeners-parakeet-gpu", L: "list", R: "list-gpu", t: "Listeners table · Parakeet on GPU (56c)", ll: "BEFORE · Parakeet on CPU", rl: "NEW · Parakeet on GPU: GPU sharing Smart" },
  { id: "56e", slug: "engine-guard", L: "form", R: "engine-ar", t: "Engine picker · English-only guard", ll: "BEFORE · English picked (Parakeet v2 + Turbo fallback)", rl: "NEW · Arabic picked: Parakeet v2 and LFM3-Audio disabled" },
  { id: "56f", slug: "security", L: "list", R: "security", t: "Security warnings", ll: "BEFORE · 56c injected", rl: "NEW · amber LAN banner, red “Any address”, red refused listener" },
  { id: "56g", slug: "test", L: "list", R: "test", t: "Per-listener Test", ll: "BEFORE · 56c injected", rl: "NEW · Test passed line with latency [sample]" },
  { id: "56h", slug: "ha-steps", L: "list", R: "howto", t: "“Add it in Home Assistant” steps", ll: "BEFORE · 56c injected", rl: "NEW · Details open: host + port with Copy, no requests yet" },
  { id: "56i", slug: "last-requests", L: "howto", R: "requests", t: "Last requests", ll: "BEFORE · 56h (empty)", rl: "NEW · four requests incl. fallback, blocked, busy [sample]" },
  { id: "56j", slug: "error-states", L: "list", R: "errors", t: "Error states", ll: "BEFORE · 56c injected", rl: "NEW · engine missing, port in use, LM Studio down, worker busy" },
  { id: "56k", slug: "mac-note", L: "list", R: "mac", t: "Mac host note", ll: "BEFORE · 56c injected", rl: "NEW · on the Mac app: caller hidden, use the laptop" },
  { id: "56n", slug: "conversation-proxy", L: "list", R: "proxy", t: "Conversation proxy (LM Studio)", ll: "BEFORE · 56c injected", rl: "NEW · proxy on, key just generated (shown once) [sample]" },
  { id: "56n2", slug: "proxy-errors", L: "proxy", R: "proxy-errors", t: "Conversation proxy · error states (56n)", ll: "BEFORE · 56n on", rl: "NEW · port 1234 refused, LM Studio down, model not found, 401 count" },
  { id: "56l", slug: "phone", L: "requests", R: "requests", t: "Phone layout (390)", ll: "BEFORE · same card as a scrolling table", rl: "NEW · rows become blocks, 40 px targets", phoneOnly: true, Lx: { noPhone: true } },
];

async function shotState(b, theme, vp, state, extra, clip) {
  const { ctx, p } = await open(b, theme, vp, "#/system");
  await mask(p);
  await apply(p, state, extra);
  await mask(p);
  let img, box = null;
  if (vp === "desktop") {
    box = await p.evaluate(() => { const c = document.getElementById("p56-proxy") || document.getElementById("p56-card"); const r = c ? c.getBoundingClientRect() : null; return r ? { y: r.y, h: r.height } : null; });
    img = clip ? (await p.screenshot({ clip })).toString("base64") : null;
  } else {
    img = (await p.screenshot({ fullPage: true })).toString("base64");
  }
  return { ctx, p, img, box };
}

(async () => {
  const b = await chromium.launch();
  const meta = {};
  for (const c of CH) {
    if (ONLY.length && !ONLY.includes(c.id)) continue;
    for (const theme of ["light", "dark"]) {
      const note = `${theme} · ${SAMPLE}`;
      if (!c.phoneOnly) {
        // desktop: both sides share one clip, tall enough for the taller card (the shell scrolls inside .main)
        const n = await shotState(b, theme, "desktop", c.R, {}, null);
        const l = await shotState(b, theme, "desktop", c.L, c.Lx || {}, null);
        const bot = (x) => (x.box ? x.box.y + x.box.h : 0);
        const need = c.strip ? 160 : Math.max(420, bot(n) + 20, bot(l) + 20);
        if (need > 1440) for (const x of [n, l]) { await x.p.setViewportSize({ width: 2560, height: Math.ceil(need + 4) }); await wait(x.p, 400); }
        const re = async (x) => (await x.p.evaluate(() => { const c = document.getElementById("p56-proxy") || document.getElementById("p56-card"); if (!c) return 0; const r = c.getBoundingClientRect(); return r.y + r.height; }));
        const h2 = Math.max(c.strip ? 160 : 420, (await re(n)) + 20, (await re(l)) + 20);
        const clip = { x: 232, y: 56, width: 2328, height: Math.ceil((c.strip ? 160 : h2) - 56) };
        const rightImg = (await n.p.screenshot({ clip })).toString("base64");
        const leftImg = (await l.p.screenshot({ clip })).toString("base64");
        if (c.full) {
          for (const x of [n, l]) { await x.p.setViewportSize({ width: 2560, height: 1440 }); await wait(x.p, 300); }
          const fullR = (await n.p.screenshot()).toString("base64");
          const fullL = (await l.p.screenshot()).toString("base64");
          await pair(b, `${c.id}-${c.slug}-desktop-${theme}.png`, fullL, fullR, { title: `${c.id} · ${c.t} · 2560×1440 · ${theme}`, note, ll: c.ll, rl: c.rl, theme });
        }
        await n.ctx.close(); await l.ctx.close();
        await pair(b, `${c.id}-${c.slug}-zoom-${theme}.png`, leftImg, rightImg, { title: `${c.id} · ${c.t} · 2560×1440, 2× crop · ${theme}`, note, ll: c.ll, rl: c.rl, theme, stack: true, dsf: 2, w: 2372 });
      }
      // phone 390×844, full page
      const lp = await shotState(b, theme, "phone", c.L, c.Lx || {}, null); await lp.ctx.close();
      const rp = await shotState(b, theme, "phone", c.R, {}, null);
      if (theme === "light") meta[c.id] = await rp.p.evaluate(() => ({ scrollW: document.documentElement.scrollWidth, tabsH: document.querySelector(".sttabs")?.getBoundingClientRect().height }));
      await rp.ctx.close();
      await pair(b, `${c.id}-${c.slug}-phone-${theme}.png`, lp.img, rp.img, { title: `${c.id} · ${c.t} · 390×844 (full page) · ${theme}`, note, ll: c.ll, rl: c.rl, theme, w: 1100, dsf: 2 });
    }
  }
  fs.writeFileSync(path.join(OUT, "raw/measure.json"), JSON.stringify(meta, null, 1));
  await b.close();
})();
