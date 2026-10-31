/**
 * #66 review — the LM Studio proxy serves AS LM Studio. READ-ONLY against the live app:
 *  - p52-lib's guard aborts every non-GET request and stubs /api/providers/{id}/models and /test (the owner's keys are
 *    never used); nothing is clicked except the "Show every route" disclosure, which is local DOM only.
 *  - GET /api/lm-proxy is fetched live ONCE, its addresses replaced with placeholders, and served frozen to every page,
 *    so the 10 s poll never re-renders the card under the injected prototype.
 *  CURRENT = the live built card (APP_URL, default host.docker.internal:8010). NEW = changes/66-proxy-serves-lmstudio.js
 *  injected on the same page. Desktop 2560×1440 and phone 390×844, deviceScaleFactor 2, light + dark.
 *    tools/run.sh p66-review.cjs
 */
const { chromium, fs, path, ROOT, VP, wait, guard } = require("./p52-lib.cjs");

const APP = process.env.APP_URL || "http://host.docker.internal:8010";
const OUT = path.join(ROOT, "review-out/p66-proxy-serve-lmstudio");
fs.mkdirSync(path.join(OUT, "raw"), { recursive: true });
const HASH = "#/system?tab=connections";
const SEL = "#ha-proxy";
const JS = fs.readFileSync(path.join(ROOT, "changes/66-proxy-serves-lmstudio.js"), "utf8");

// ---------------------------------------------------------------- sanitising (placeholders, never real addresses)
const IPMAP = new Map();
const PH = ["192.168.1.60", "192.168.1.61", "192.168.1.62", "192.168.1.63"];
const ph = (ip) => { if (!IPMAP.has(ip)) IPMAP.set(ip, PH[IPMAP.size] || "192.168.1.64"); return IPMAP.get(ip); };
function sanitize(j) {
  const s = JSON.parse(JSON.stringify(j));
  s.allow = (s.allow || []).map(ph);
  if (s.upstream) s.upstream.base_url = "192.168.1.50:1234";
  s.url_hint = s.url_hint ? "http://192.168.1.40:10320/v1" : s.url_hint;
  s.recent = [];
  return s;
}
const maskPage = (p) => p.evaluate(() => {
  const res = [[/\b(?:10|172|192\.168)\.\d{1,3}\.\d{1,3}(?:\.\d{1,3})?\b/g, (m) => (/^192\.168\.1\.(40|50|6\d)$/.test(m) ? m : "192.168.1.40")],
    [/\b[\w-]+\.local\b/g, () => "app.local"], [/\/(Users|home)\/[^/\s"']+/g, (m, a) => `/${a}/you`]];
  const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let n; (n = w.nextNode());) {
    let v = n.nodeValue;
    for (const [re, f] of res) v = v.replace(re, f);
    if (v !== n.nodeValue) n.nodeValue = v;
  }
});

// [sample] recent requests, as the new backend would record them (today's UI names unknown routes "Other")
const at = (m, s) => new Date(Date.UTC(2026, 9, 31, 9, m, s)).toISOString();
const R = (route, method, model, outcome, fb, d, extra = {}) => ({ at: at(12, 0), peer: "192.168.1.60", route, method, model, model_from: "request", stream: true, status: 200, outcome, first_byte_ms: fb, duration_ms: d, bytes_in: 900, bytes_out: 4200, mcp_removed: 0, ...extra });
const RECENT = [
  R("native_chat", "POST", "qwen3-4b", "ok", 410, 2310, { at: at(14, 3), peer: "192.168.1.62" }),
  R("embeddings", "POST", "nomic-embed-text-v1.5", "ok", 95, 120, { at: at(13, 41), peer: "192.168.1.62", stream: false }),
  R("chat", "POST", "qwen3-4b", "ok", 380, 1940, { at: at(12, 9) }),
  R("download", "POST", null, "load_disabled", null, 3, { at: at(11, 50), peer: "192.168.1.62", stream: false, status: 404 }),
  R("native_read", "GET", null, "ok", 22, 24, { at: at(11, 49), peer: "192.168.1.62", stream: false }),
];
const RECENT_KEYS = RECENT.map((r) => r.route);

let LIVE = null;
async function open(b, theme, vp, { recent = false } = {}) {
  const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, colorScheme: theme });
  await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch {} }, theme);
  await guard(ctx);
  const body = JSON.stringify({ ...LIVE, recent: recent ? RECENT : [] });
  await ctx.route("**/api/lm-proxy", (r) => (r.request().method() === "GET" ? r.fulfill({ status: 200, contentType: "application/json", body }) : r.abort()));
  const p = await ctx.newPage();
  for (let i = 0; i < 3; i++) {
    try { await p.goto(APP + "/" + HASH, { waitUntil: "load", timeout: 30000 }); break; }
    catch (e) { if (i === 2) throw e; await wait(p, 1500); }
  }
  await p.waitForSelector("#ha-proxy .kv", { timeout: 20000 });
  await wait(p, 1200);
  await p.evaluate(() => { for (const el of document.querySelectorAll("body *")) { const ps = getComputedStyle(el).position; if (ps === "sticky" || ps === "fixed") el.style.position = "static"; } });
  return { ctx, p };
}

async function apply(p, o) {
  if (!o) return;
  await p.addScriptTag({ content: JS });
  await p.evaluate((x) => window.P66.apply(x), { ...o, recent: RECENT_KEYS });
  await wait(p, 350);
}

async function shot(p) {
  await maskPage(p);
  // the System panel can end at the viewport: grow the viewport (height only) so the whole card is in the document
  const need = await p.evaluate((s) => { const r = document.querySelector(s).getBoundingClientRect(); return Math.ceil(r.top + window.scrollY + r.height + 48); }, SEL);
  const vs = p.viewportSize();
  if (need > vs.height) { await p.setViewportSize({ width: vs.width, height: need }); await wait(p, 250); }
  const c = await p.evaluate((s) => {
    const el = document.querySelector(s);
    el.scrollIntoView({ block: "start" });
    const r = el.getBoundingClientRect();
    const pd = 16;
    return { x: Math.max(0, r.x - pd), y: Math.max(0, r.y + window.scrollY - pd), width: Math.min(r.width + pd * 2, document.documentElement.clientWidth - Math.max(0, r.x - pd)), height: r.height + pd * 2 };
  }, SEL);
  return (await p.screenshot({ clip: c, fullPage: true })).toString("base64");
}

const checks = (p) => p.evaluate(() => {
  const d = document.documentElement;
  const tw = document.querySelector("#ha-proxy .p66-tw");
  const sum = document.querySelector("#ha-proxy .p66-det > summary");
  const sr = sum && sum.getBoundingClientRect();
  return {
    scrollWidth: d.scrollWidth, innerWidth: window.innerWidth, pageOverflow: d.scrollWidth > window.innerWidth,
    tableOverflow: tw ? tw.scrollWidth > tw.clientWidth + 1 : null,
    summaryTarget: sr ? [Math.round(sr.width), Math.round(sr.height)] : null,
  };
});

/** One labelled sheet. Desktop: stacked, 2560 css × 2 = 5120 px. Phone: side by side, 880 css × 2 = 1760 px. */
async function sheet(b, out, left, right, { title, note, ll, rl, vp, theme }) {
  const desk = vp === "desktop";
  const p = await b.newPage({ viewport: { width: desk ? 2560 : 880, height: 800 }, deviceScaleFactor: 2 });
  const bg = theme === "dark" ? "#05080d" : "#0f172a";
  await p.setContent(`<body style="margin:0;background:${bg};font:600 ${desk ? 26 : 17}px system-ui;color:#fff;padding:${desk ? 28 : 16}px">
    <div style="font-size:${desk ? 32 : 19}px;margin-bottom:6px">${title}</div>
    <div style="font:400 ${desk ? 20 : 13}px/1.4 system-ui;color:#cbd5e1;margin-bottom:${desk ? 18 : 12}px">${note}</div>
    <div style="display:flex;gap:${desk ? 30 : 14}px;align-items:flex-start;${desk ? "flex-direction:column" : ""}">
    <div style="flex:1;min-width:0;width:100%"><div style="margin-bottom:8px">${ll}</div><img style="width:100%;border-radius:8px;border:1px solid #334155" src="data:image/png;base64,${left}"></div>
    <div style="flex:1;min-width:0;width:100%"><div style="margin-bottom:8px;color:#93c5fd">${rl}</div><img style="width:100%;border-radius:8px;border:1px solid #334155" src="data:image/png;base64,${right}"></div></div></body>`);
  await wait(p, 300);
  await p.screenshot({ path: path.join(OUT, out), fullPage: true });
  await p.close();
  console.log("wrote", out);
}

const NOTE = "System → Connections → LM Studio proxy card, live app. GET /api/lm-proxy is the live answer frozen once, addresses replaced with placeholders "
  + "(LM Studio 192.168.1.50, allowed callers 192.168.1.6x). Read-only: non-GET aborted, provider routes stubbed. NEW = changes/66-proxy-serves-lmstudio.js injected on the same page.";

// [key, title, left opts|null, right opts, labels, extra]
const A = { stored: "A", read: "A" };
const PAIRS = [
  ["66a", "66a · header says what it is", null, { steps: "a", ...A }, ["CURRENT · live app", "NEW · 66a"]],
  ["66b", "66b · “Serves” row replaces “Passed through” (disclosure closed)", { steps: "a", ...A }, { steps: "ab", ...A }, ["CURRENT + 66a", "NEW · 66b"]],
  ["66b-open", "66b · “Show every route” opened (recommended choices A + A)", { steps: "a", ...A }, { steps: "ab", ...A, open: true }, ["CURRENT + 66a", "NEW · 66b, disclosure open"]],
  ["66c", "66c · the switch now covers download too", { steps: "ab", ...A }, { steps: "abc", ...A }, ["CURRENT + 66a–b", "NEW · 66c"]],
  ["66d", "66d · OWNER CHOICE: stored responses", { steps: "abc", stored: "A", read: "A", open: true }, { steps: "abc", stored: "B", read: "A", open: true }, ["OPTION A (recommended) · read + stop forwarded, delete never", "OPTION B · delete forwarded too"]],
  ["66e", "66e · OWNER CHOICE: what LM Studio reads are forwarded", { steps: "abc", stored: "A", read: "A", open: true }, { steps: "abc", stored: "A", read: "B", open: true }, ["OPTION A (recommended) · every read under /api/v0/ and /api/v1/", "OPTION B · only a fixed list of reads"]],
  ["66f", "66f · “Other apps” address + names for the new requests [sample requests]", { steps: "abc", ...A }, { steps: "abcf", ...A }, ["CURRENT + 66a–c (today's names: “Other”)", "NEW · 66f"], { recent: true }],
  ["66-all", "66 all together (recommended A + A)", null, { steps: "abcf", ...A }, ["CURRENT · live app", "NEW · 66a–f"], { recent: true }],
];

(async () => {
  const b = await chromium.launch();
  const rq = await b.newContext();
  LIVE = sanitize(await (await rq.request.get(APP + "/api/lm-proxy")).json());
  await rq.close();
  const log = [];
  const only = process.env.ONLY ? process.env.ONLY.split(",") : null;
  for (const theme of ["light", "dark"]) {
    for (const vp of ["desktop", "phone"]) {
      const tag = vp === "desktop" ? "2560×1440" : "390×844";
      for (const [key, title, lo, ro, [ll, rl], extra = {}] of PAIRS) {
        if (only && !only.includes(key)) continue;
        const sides = [];
        for (const o of [lo, ro]) {
          const { ctx, p } = await open(b, theme, vp, extra);
          await apply(p, o);
          sides.push(await shot(p));
          if (o === ro) log.push({ key, theme, vp, ...(await checks(p)) });
          await ctx.close();
        }
        const note = NOTE + (extra.recent ? " Recent requests are [sample] rows as the new backend would record them." : "")
          + (key === "66b-open" || key === "66d" || key === "66e" ? " The violet “new” marker is for this review only (not built)." : "");
        await sheet(b, `${key}-${vp}-${theme}.png`, sides[0], sides[1], { title: `#${title} · ${tag} · 2× · ${theme}`, note, ll, rl, vp, theme });
      }
    }
  }
  fs.writeFileSync(path.join(OUT, "raw/checks.json"), JSON.stringify(log, null, 1));
  for (const r of log) console.log(r.key, r.theme, r.vp, "scrollWidth", r.scrollWidth, "/", r.innerWidth, "pageOverflow", r.pageOverflow, "tableOverflow", r.tableOverflow, "summary", r.summaryTarget);
  await b.close();
})();
