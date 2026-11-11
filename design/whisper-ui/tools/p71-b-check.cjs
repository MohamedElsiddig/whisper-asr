/** #71 batch B (temporary QA): Storage & access (71-8) and Text & documents (71-9) on the BUILT page (VITE_MOCK=1
 *  throwaway Vite, never the live app). Every tile at 2560 and 390, light and dark: overflow, clipped content, one open
 *  section, crumb, URL. Screenshots per section, plus the Prompts editor and the Access password editing state
 *  (UI clicks only; non-GET requests are aborted). Output: review-out/p71/batch-b/. */
const { chromium, fs, path, ROOT, VP, wait, guard } = require("./p52-lib.cjs");

/** #71-10: at ≤700 px the tab strip is hidden; pick the tab through the phone section picker instead. */
const pickTab = async (p, tab) => {
  const t = p.locator(`#sttab-${tab}`);
  if (await t.isVisible()) return t.click();
  await p.click(".syspick-b");
  await p.click(`.syspick-o:has-text(${JSON.stringify({ machine: "Machines & models", dictionary: "Dictionary", text: "Text & documents", storage: "Storage & access", connections: "Connections" }[tab])})`);
};
const APP = process.env.APP_URL;
const OUT = path.join(ROOT, "review-out/p71/batch-b");
fs.mkdirSync(OUT, { recursive: true });
const TABS = ["storage", "text"];
// The mock has no /api/keys or /api/textmodel: sample GET answers (labelled sample data). VARIANT=empty draws the empty states.
const EMPTY = process.env.VARIANT === "empty";
const SUF = EMPTY ? "-empty" : "";
const ago = (m) => new Date(Date.now() - m * 60000).toISOString();
const KEY = (o) => ({ id: "k1", name: "Sample app", prefix: "wak_ab12cd34", scopes: ["v1"], created_at: ago(9000), last_used_at: ago(3), revoked_at: null, uses_24h: 41, uses_7d: 212, legacy: null, ...o });
const KEYS = { keys: EMPTY ? [] : [KEY(), KEY({ id: "k2", name: "Sample MCP client", prefix: "wak_zz99yy88", scopes: ["mcp", "lm_proxy"], last_used_at: null, uses_24h: 0, uses_7d: 0 })],
  require: { v1: { on: !EMPTY, source: "setting" }, mcp: { on: false, source: "default" } }, scopes: ["v1", "mcp", "lm_proxy"], limits: { max_keys: 50, max_name: 64 } };
const SRC = [{ id: "lmstudio", label: "LM Studio", available: true, reason: null }, { id: "ollama", label: "Ollama", available: true, reason: null },
  { id: "builtin", label: "Built-in", available: true, reason: null }, { id: "cloud", label: "Cloud", available: true, reason: null }];
const TM = { source: "lmstudio", base_url: "http://host.docker.internal:1234/v1", model: EMPTY ? "" : "sample-7b-instruct", provider_id: null, cloud_allowed: false, cleanup_auto: false, ready: !EMPTY, reason: null, sources: SRC };
const PROBE = (src, running) => ({ source: src, available: true, running, models: running ? [{ id: "sample-7b-instruct", name: "Sample 7B", context_tokens: 32768, loaded: true }] : [], detail: null, cached: false, fetched_at: new Date().toISOString(), source_kind: "local", base_url: `http://host.docker.internal:${src === "lmstudio" ? 1234 : 11434}/v1` });
async function stubs(ctx) {
  const ok = (body) => (r) => (r.request().method() === "GET" ? r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(body) }) : r.abort());
  await ctx.route("**/api/keys", ok(KEYS));
  await ctx.route("**/api/textmodel", ok(TM));
  await ctx.route("**/api/textmodel/models?source=lmstudio*", ok(PROBE("lmstudio", !EMPTY)));
  await ctx.route("**/api/textmodel/models?source=ollama*", ok(PROBE("ollama", false)));
}
(async () => {
  const b = await chromium.launch();
  for (const theme of ["light", "dark"]) for (const vp of ["desktop", "phone"]) {
    const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 1, colorScheme: theme });
    await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch {} }, theme);
    await guard(ctx);
    await stubs(ctx);
    const p = await ctx.newPage();
    const errs = [];
    p.on("pageerror", (e) => errs.push(e.message));
    await p.goto(APP + "/#/system", { waitUntil: "load" }); await wait(p, 2500);
    for (const tab of TABS) {
      await pickTab(p, tab); await wait(p, 600);
      const n = await p.locator(`#stpanel-${tab} .sysd-t`).count();
      for (let i = 0; i < n; i++) {
        await p.locator(`#stpanel-${tab} .sysd-t`).nth(i).click(); await wait(p, 700);
        const r = await p.evaluate((tab) => {
          const panel = document.getElementById("stpanel-" + tab);
          const main = panel.querySelector(".sysd-main"); const mr = main.getBoundingClientRect();
          const open = [...panel.querySelectorAll(".sysd-sec")].filter((s) => !s.hidden);
          const sec = open[0];
          const clipped = [...sec.querySelectorAll("*")].filter((e) => { if (!e.offsetParent) return false; const q = e.getBoundingClientRect(); let a = e.parentElement, inScroll = false; while (a && a !== sec) { if (/auto|scroll|hidden/.test(getComputedStyle(a).overflowX)) { inScroll = true; break; } a = a.parentElement; } return !inScroll && q.width > 0 && q.right > mr.right + 1; }).map((e) => e.className || e.tagName).slice(0, 4);
          const t = panel.querySelector(".sysd-t[aria-current=true]");
          return { sec: sec.id, open: open.length, tile: t?.querySelector(".sysd-tn")?.textContent, chip: t?.querySelector(".schip")?.textContent ?? null, value: t?.querySelector("small")?.textContent, crumb: document.querySelector(".top .crumb")?.textContent, url: location.hash, clipped, sw: document.documentElement.scrollWidth - innerWidth };
        }, tab);
        console.log(theme, vp, tab, JSON.stringify(r));
        await p.screenshot({ path: path.join(OUT, `b-${r.sec.replace("sysd-", "")}${SUF}-${vp}-${theme}.png`), fullPage: vp === "phone" });
      }
    }
    // Prompts: the editor opens on Edit (no write)
    await pickTab(p, "text"); await wait(p, 400);
    await p.locator("#stpanel-text .sysd-t", { hasText: "Prompts" }).click(); await wait(p, 500);
    const edit = p.getByRole("button", { name: "Edit Requirements / Meeting notes" });
    if (await edit.count()) { await edit.click(); await wait(p, 500); await p.screenshot({ path: path.join(OUT, `b-prompts-editing${SUF}-${vp}-${theme}.png`), fullPage: vp === "phone" }); }
    // Access password: Set/Change password opens the fields (no write)
    await pickTab(p, "storage"); await wait(p, 400);
    await p.locator("#stpanel-storage .sysd-t", { hasText: "Access password" }).click(); await wait(p, 500);
    const set = p.locator(".sysaccess .ch .end button");
    if (await set.count()) { await set.click(); await wait(p, 400); await p.screenshot({ path: path.join(OUT, `b-access-editing${SUF}-${vp}-${theme}.png`), fullPage: vp === "phone" }); }
    if (errs.length) console.log("PAGE ERRORS", errs);
    await ctx.close();
  }
  await b.close();
})();
