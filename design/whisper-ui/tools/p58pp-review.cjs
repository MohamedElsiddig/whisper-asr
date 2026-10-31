/**
 * #64 review captures (spec mockups/p58-proxy-parakeet-ha.md). READ-ONLY against the live app (:9000):
 * p52-lib's guard aborts every non-GET request and stubs /api/providers/{id}/models and /test (no provider keys used).
 *   tools/run.sh p58pp-review.cjs            → every pair + the sheet
 *   ONLY=A|B|C|page|sheet                     → one part
 * Each change is drawn on top of the ones before it in its part (BASE), so only that change differs; the first change
 * of A sits on the APPROVED 56n/56n3 renderer (changes/56-home-assistant.js), B on the BUILT MU56 form redrawn.
 */
const { chromium, fs, path, ROOT, wait, open } = require("./p52-lib.cjs");
const OUT = path.join(ROOT, "review-out/p58-proxy-parakeet-ha");
fs.mkdirSync(path.join(OUT, "raw"), { recursive: true });
const ONLY = process.env.ONLY || "";
const J = (f) => fs.readFileSync(path.join(ROOT, "changes", f), "utf8");
const SHEET = "file://" + path.join(ROOT, "mockups/p58-proxy-parakeet-ha.html");

const mask = (p) => p.evaluate(() => {
  const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let n; (n = w.nextNode());) if (/\/Users\/[^/\s"']+/.test(n.nodeValue)) n.nodeValue = n.nodeValue.replace(/\/Users\/[^/\s"']+/g, "/Users/you");
});
async function load(p) {
  await mask(p);
  await p.evaluate(() => { window.__P56_SHEET = true; window.__P64_SHEET = true; });
  await p.addScriptTag({ content: J("56-home-assistant.js") });
  await p.addScriptTag({ content: J("64-proxy-parakeet-idle.js") });
}
const apply = async (p, o) => { await p.evaluate((x) => window.P64.apply(x), o); await wait(p, 350); };
const overflow = (p) => p.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
async function shot(p, sel, pad = 12) {
  const clip = await p.evaluate(([s, pd]) => {
    const el = document.querySelector(s); if (!el) return null;
    window.scrollTo(0, 0); document.querySelector("main.page")?.scrollTo?.(0, 0);
    const r = el.getBoundingClientRect();
    const x = Math.max(0, r.x - pd);
    return { x, y: r.y + window.scrollY - pd, width: Math.min(r.width + pd * 2, window.innerWidth - x), height: r.height + pd * 2 };
  }, [sel, pad]);
  await wait(p, 150);
  if (!clip) { console.log("!! no element", sel); return (await p.screenshot()).toString("base64"); }
  return (await p.screenshot({ fullPage: true, clip })).toString("base64");
}
async function pair(b, out, left, right, { title, note, ll, rl, w, theme, stack }) {
  const p = await b.newPage({ viewport: { width: w, height: 800 }, deviceScaleFactor: 1 });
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

const NOTE = {
  A: "System → Connections → Conversation proxy. The live app at :9000 has no Connections tab or proxy card yet, so both sides are drawn on the real System page. [sample]: HA 192.168.1.60, laptop 192.168.1.50, key, models, requests. Read-only.",
  B: "System → Connections → Home Assistant, listener Assist EN. Not deployed at :9000 yet: LEFT = the built MU56 form/row (web/src/components/WyomingForm.tsx, HomeAssistant.tsx) redrawn, RIGHT = + Parakeet (MR). [sample] listeners, worker gpu-laptop, requests.",
  C: "System → Workers & models → Worker card (real card, real data: This Mac, Whisper large-v3-turbo, 5 min). home path masked. Read-only.",
};
// [id, part, base opts, new opts, caption, element]
const A0 = { part: "A", approved: "proxy3" };
const CH = [
  ["64a", "A", A0, { part: "A", steps: "a", state: "on" }, "64a · Port is fixed (no Edit)", "#p64-proxy,#p56-proxy"],
  ["64b", "A", { part: "A", steps: "a", state: "err-port_in_use" }, { part: "A", steps: "ab", state: "err-port_in_use" }, "64b · Not listening: reason + way out (port in use shown)", "#p64-proxy"],
  ["64b2", "A", { part: "A", steps: "a", state: "err-needs_allowlist" }, { part: "A", steps: "ab", state: "err-needs_allowlist" }, "64b · Not listening: LAN with no allowlist", "#p64-proxy"],
  ["64c", "A", { part: "A", steps: "ab", state: "on" }, { part: "A", steps: "abc", state: "keynew" }, "64c · Key made when first turned on (lmp_…), shown once", "#p64-proxy"],
  ["64c2", "A", { part: "A", steps: "ab", state: "on" }, { part: "A", steps: "abc", state: "rotate" }, "64c · Rotate key asks first (old key stops at once)", "#p64-proxy"],
  ["64d", "A", { part: "A", steps: "abc", state: "test-down" }, { part: "A", steps: "abcd", state: "test-down" }, "64d · Test button + result (LM Studio not answering)", "#p64-proxy"],
  ["64d2", "A", { part: "A", steps: "abc", state: "test-model" }, { part: "A", steps: "abcd", state: "test-model" }, "64d · Test: Always-use model missing", "#p64-proxy"],
  ["64e", "A", { part: "A", steps: "abcd", state: "on" }, { part: "A", steps: "abcde", state: "on" }, "64e · Recent requests (no text, no GPU column)", "#p64-proxy"],
  ["64f", "A", { part: "A", steps: "abcde", state: "refused" }, { part: "A", steps: "abcdef", state: "refused" }, "64f · Refused callers: counts only", "#p64-proxy"],
  ["64g", "A", { part: "A", steps: "abcdef", state: "warn" }, { part: "A", steps: "abcdefg", state: "warn" }, "64g · New warnings (Wording source, credentials, token host)", "#p64-proxy"],
  ["64h", "A", { part: "A", steps: "abcdefg", state: "fixed-err" }, { part: "A", steps: "abcdefgh", state: "fixed-err" }, "64h · Field fixes: host:port, model_required, model list source", "#p64-proxy"],
  ["64h2", "A", { part: "A", steps: "abcdefg", state: "loopback" }, { part: "A", steps: "abcdefgh", state: "loopback" }, "64h · No network access: URL replaced by the way out", "#p64-proxy"],
  ["64-A-all", "A", A0, { part: "A", steps: "abcdefgh", state: "on" }, "64a–64h together · APPROVED 56n3 vs NEW", "#p64-proxy,#p56-proxy"],
  ["64i", "B", { part: "B", steps: "", view: "form", state: "ok" }, { part: "B", steps: "i", view: "form", state: "ok" }, "64i · Parakeet v2 selectable for English", "#p64-ha form"],
  ["64i2", "B", { part: "B", steps: "", view: "empty" }, { part: "B", steps: "i", view: "empty" }, "64i · English preset = Parakeet v2", "#p64-ha"],
  ["64j", "B", { part: "B", steps: "i", view: "form", state: "how" }, { part: "B", steps: "ij", view: "form", state: "how" }, "64j · Fallback picker + How this works (0.8 bar, 6 s)", "#p64-ha form"],
  ["64k", "B", { part: "B", steps: "ij", view: "form", state: "ok" }, { part: "B", steps: "ijk", view: "form", state: "ok" }, "64k · Dictionary note with Parakeet", "#p64-ha form"],
  ["64l", "B", { part: "B", steps: "ijk", view: "details", state: "ok" }, { part: "B", steps: "ijkl", view: "details", state: "ok" }, "64l · Row + Last requests: which engine answered and why", "#p64-ha"],
  ["64m", "B", { part: "B", steps: "ijkl", view: "row", state: "addon" }, { part: "B", steps: "ijklm", view: "row", state: "addon" }, "64m · Add-on missing (fallback answering)", "#p64-ha"],
  ["64m2", "B", { part: "B", steps: "ijkl", view: "row", state: "nofb" }, { part: "B", steps: "ijklm", view: "row", state: "nofb" }, "64m · Not downloaded, no fallback", "#p64-ha"],
  ["64m3", "B", { part: "B", steps: "ijkl", view: "form", state: "notworker" }, { part: "B", steps: "ijklm", view: "form", state: "notworker" }, "64m · Form: not on the worker", "#p64-ha form"],
  ["64n", "C", { part: "C", steps: "" }, { part: "C", steps: "n" }, "64n · Unload when idle, per model kind (option A)", "#p64-thismachine"],
  ["64n-B", "C", { part: "C", steps: "" }, { part: "C", steps: "n", variant: "B" }, "64n option B · a select on each model row", "#p64-thismachine"],
  ["64o", "C", { part: "C", steps: "n" }, { part: "C", steps: "no" }, "64o · Plain-words GPU sharing line", "#p64-thismachine"],
  ["64p", "C", { part: "C", where: "settings", steps: "" }, { part: "C", where: "settings", steps: "p" }, "64p · Settings: global idle row becomes a pointer", "SETTINGS"],
];

async function settingsCard(p) {
  for (const name of ["Storage & access", "Settings"]) {
    const t = p.getByRole("tab", { name, exact: true });
    if (await t.count()) { await t.first().click(); await wait(p, 900); break; }
  }
  await p.evaluate(() => { const l = document.querySelector('label[for="set-idle"]'); const c = l && l.closest("section.card"); if (c) c.id = "p64-settings"; });
}

async function one(b, theme, vp, ch) {
  const [id, part, base, nw, cap, selRaw] = ch;
  const hash = part === "C" && base.where !== "settings" ? "#/system?tab=workers" : "#/system";
  const { ctx, p } = await open(b, theme, vp, hash);
  await load(p);
  if (base.where === "settings") await settingsCard(p);
  else if (part === "C") await apply(p, { part: "C", steps: "" });
  const sel = selRaw === "SETTINGS" ? "#p64-settings" : selRaw;
  await apply(p, base);
  const L = await shot(p, sel);
  if (part === "C") { await ctx.close(); const r = await open(b, theme, vp, hash); await load(r.p); if (nw.where === "settings") await settingsCard(r.p); await apply(r.p, nw); const R = await shot(r.p, sel); const ov = await overflow(r.p); await r.ctx.close(); return { L, R, ov }; }
  await apply(p, nw);
  const R = await shot(p, sel);
  const ov = await overflow(p);
  await ctx.close();
  return { L, R, ov };
}

async function changes(b, parts) {
  const log = [];
  for (const theme of ["light", "dark"]) for (const vp of ["desktop", "phone"]) {
    const tag = vp === "desktop" ? "2560×1440" : "390×844";
    for (const ch of CH) {
      if (!parts.includes(ch[1])) continue;
      const r = await one(b, theme, vp, ch);
      log.push({ id: ch[0], theme, vp, overflowNew: r.ov });
      const base = ch[2];
      const ll = base.approved ? "APPROVED · 56n + 56n3 prototype on the live page" : ch[1] === "B" && !base.steps ? "BUILT · MU56 form (not deployed), redrawn" : ch[1] === "C" && !base.steps ? "CURRENT · real app" : `BASE · ${ch[1] === "C" ? "real app + " : ""}earlier #64 changes (${(base.steps || "").split("").map((x) => "64" + x).join(" + ") || "none"})`;
      await pair(b, `${ch[0]}-zoom-${vp}-${theme}.png`, r.L, r.R, { title: `${ch[4]} · ${tag} · 2× · ${theme}`, note: NOTE[ch[1]], ll, rl: "NEW · injected on the real page", theme, w: vp === "desktop" ? 1700 : 1000, stack: vp === "desktop" });
    }
  }
  fs.writeFileSync(path.join(OUT, "raw/overflow.json"), JSON.stringify(log, null, 1));
  console.log("overflow (px past 390/2560):", JSON.stringify(log.filter((x) => x.overflowNew > 0)));
}

async function pages(b) {
  const P = [
    ["64-A-page", { part: "A", steps: "abcdefgh", state: "on" }, "A · proxy card (all of 64a–64h)"],
    ["64-B-page", { part: "B", steps: "ijklm", view: "details", state: "ok" }, "B · Parakeet listener (all of 64i–64m)"],
    ["64-C-page", { part: "C", steps: "no" }, "C · Unload when idle (64n option A + 64o)"],
  ];
  for (const theme of ["light", "dark"]) for (const vp of ["desktop", "phone"]) {
    const tag = vp === "desktop" ? "2560×1440" : "390×844";
    for (const [name, o, cap] of P) {
      const c = await open(b, theme, vp, o.part === "C" ? "#/system?tab=workers" : "#/system");
      await mask(c.p);
      const L = (await c.p.screenshot({ fullPage: vp === "phone" })).toString("base64");
      await load(c.p);
      await apply(c.p, o);
      if (o.part !== "C") await c.p.evaluate(() => window.scrollTo(0, 0));
      else await c.p.evaluate(() => document.getElementById("p64-thismachine")?.scrollIntoView({ block: "start" }));
      await wait(c.p, 200);
      const R = (await c.p.screenshot({ fullPage: vp === "phone" })).toString("base64");
      console.log(name, theme, vp, "overflow", await overflow(c.p));
      await c.ctx.close();
      await pair(b, `${name}-${vp}-${theme}.png`, L, R, { title: `${cap} · whole ${vp === "desktop" ? "viewport" : "page"} · ${tag} · ${theme}`, note: `LEFT = the real System page today (no Connections tab yet). RIGHT = the same page with the proposal injected. ${NOTE[o.part]}`, ll: "CURRENT · real app :9000", rl: "NEW · injected on the real page", theme, w: vp === "desktop" ? 2400 : 1100 });
    }
  }
}

async function sheet(b) {
  for (const theme of ["light", "dark"]) for (const [w, tag] of [[1440, "desktop"], [390, "phone"]]) {
    const ctx = await b.newContext({ viewport: { width: w, height: 900 }, deviceScaleFactor: 1, colorScheme: theme });
    const p = await ctx.newPage();
    await p.goto(SHEET + "?theme=" + theme + (tag === "phone" ? "&phone=1" : ""), { waitUntil: "load" });
    await wait(p, 500);
    console.log("sheet overflow", theme, tag, await overflow(p));
    for (const part of ["a", "b", "c"]) {
      await p.evaluate((x) => { document.querySelectorAll(".sh,.part").forEach((e) => { e.style.display = e.id.toLowerCase().startsWith(x) ? "" : "none"; }); }, part);
      await wait(p, 200);
      await p.screenshot({ path: path.join(OUT, `64-sheet-${part.toUpperCase()}-${tag}-${theme}.png`), fullPage: true });
    }
    await ctx.close();
  }
}

(async () => {
  const b = await chromium.launch();
  const parts = ONLY ? ONLY.split(",") : ["A", "B", "C", "page", "sheet"];
  const cp = parts.filter((x) => ["A", "B", "C"].includes(x));
  if (cp.length) await changes(b, cp);
  if (parts.includes("page")) await pages(b);
  if (parts.includes("sheet")) await sheet(b);
  await b.close();
})();
