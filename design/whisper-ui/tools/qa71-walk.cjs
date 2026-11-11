/** #71 independent QA walk (temporary). Throwaway VITE_MOCK vite only; non-GET aborted; providers stubbed.
 *  Env: APP_URL, SCEN (base|linux|offline|empty|error|slow), COMBOS (e.g. "desktop-light,phone-dark"), TABS (csv). */
const { chromium, fs, path, ROOT, VP, wait, guard } = require("./p52-lib.cjs");
const APP = process.env.APP_URL;
const SCEN = process.env.SCEN || "base";
const OUT = path.join(ROOT, "review-out/p71/qa");
fs.mkdirSync(OUT, { recursive: true });
const COMBOS = (process.env.COMBOS || "desktop-light,desktop-dark,phone-light,phone-dark").split(",");
const TABS = (process.env.TABS || "machine,dictionary,text,storage,connections").split(",");
const LABEL = { machine: "Machines & models", dictionary: "Dictionary", text: "Text & documents", storage: "Storage & access", connections: "Connections" };
const ago = (m) => new Date(Date.now() - m * 60000).toISOString();
const KEY = (o) => ({ id: "k1", name: "Sample app", prefix: "wak_ab12cd34", scopes: ["v1"], created_at: ago(9000), last_used_at: ago(3), revoked_at: null, uses_24h: 41, uses_7d: 212, legacy: null, ...o });
const EMPTY = SCEN === "empty";
const KEYS = { keys: EMPTY ? [] : [KEY(), KEY({ id: "k2", name: "Sample MCP client", prefix: "wak_zz99yy88", scopes: ["mcp", "lm_proxy"], last_used_at: null })], require: { v1: { on: !EMPTY, source: "setting" }, mcp: { on: false, source: "default" } }, scopes: ["v1", "mcp", "lm_proxy"], limits: { max_keys: 50, max_name: 64 } };
const SRC = [{ id: "lmstudio", label: "LM Studio", available: true, reason: null }, { id: "ollama", label: "Ollama", available: true, reason: null }, { id: "builtin", label: "Built-in", available: true, reason: null }, { id: "cloud", label: "Cloud", available: true, reason: null }];
const TM = { source: "lmstudio", base_url: "http://host.docker.internal:1234/v1", model: EMPTY ? "" : "sample-7b-instruct", provider_id: null, cloud_allowed: false, cleanup_auto: false, ready: !EMPTY, reason: null, sources: SRC };
const PROBE = (src, running) => ({ source: src, available: true, running, models: running ? [{ id: "sample-7b-instruct", name: "Sample 7B", context_tokens: 32768, loaded: true }] : [], detail: null, cached: false, fetched_at: new Date().toISOString(), source_kind: "local", base_url: "http://host.docker.internal:1234/v1" });
const GB = 1024 ** 3;
const json = (r, body, status = 200) => r.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });

async function patchCtx(ctx) {
  const get = (r) => r.request().method() === "GET";
  await ctx.route("**/api/keys", (r) => (get(r) ? (SCEN === "error" ? json(r, { error: "boom" }, 500) : json(r, KEYS)) : r.abort()));
  await ctx.route("**/api/textmodel", (r) => (get(r) ? (SCEN === "error" ? json(r, { error: "boom" }, 500) : json(r, TM)) : r.abort()));
  await ctx.route("**/api/textmodel/models?source=lmstudio*", (r) => json(r, PROBE("lmstudio", !EMPTY)));
  await ctx.route("**/api/textmodel/models?source=ollama*", (r) => json(r, PROBE("ollama", false)));
  // The mock has no dictate / wyoming / tts / vocabulary: GET them read-only from the live app (never written).
  const LIVE = "http://host.docker.internal:9000";
  await ctx.route(/\/api\/(dictate|wyoming|wyoming\/network|tts\/models|vocabulary)(\?.*)?$/, async (r) => {
    if (!get(r)) return r.abort();
    if (SCEN === "error") return json(r, { error: "boom" }, 500);
    const u = new URL(r.request().url());
    const res = await ctx.request.get(LIVE + u.pathname + u.search);
    r.fulfill({ status: res.status(), contentType: "application/json", body: await res.text() });
  });
  if (SCEN === "linux") {
    await ctx.route("**/api/events", (r) => r.abort()); // the mock's stream would overwrite the patched health
    await ctx.route("**/api/host", async (r) => { const j = await (await r.fetch()).json(); json(r, { ...j, os: "Linux", chip: "AMD Ryzen 9 7900", platform: "linux", memory_bytes: 64 * GB, gpu: { vendor: "nvidia", name: "NVIDIA RTX 4070", docker_gpu: true } }); });
    await ctx.route("**/api/health", async (r) => { const j = await (await r.fetch()).json(); j.worker = { ...j.worker, backend: "cuda", device: "cuda", runtime: "faster-whisper", model: "large-v3", loaded_model: "large-v3", model_id: "large-v3", dtype: "float16", model_path: "/models/large-v3", mem_kind: "vram", gpu_name: "NVIDIA GeForce RTX 4070 Laptop GPU", total_mem_bytes: 8 * GB, active_mem_bytes: 3.4 * GB, peak_mem_bytes: 3.9 * GB, model_loaded: true }; json(r, j); });
    await ctx.route("**/api/workers", async (r) => { if (!get(r)) return r.abort(); const j = await (await r.fetch()).json(); j.workers = j.workers.map((w) => (w.is_default ? { ...w, id: "wk_gpu", name: "GPU worker (this machine)", builtin: false, device: "cuda", model_line: "large-v3 · float16" } : w)); json(r, j); });
  }
  if (SCEN === "offline") {
    await ctx.route("**/api/events", (r) => r.abort());
    await ctx.route("**/api/health", async (r) => { const j = await (await r.fetch()).json(); j.status = "worker_offline"; j.error = "worker_offline"; j.worker = { online: false, backend: null, model_present: null, model_loaded: false, busy: false, error: "worker_offline", device: null, runtime: null, model: null, loaded_model: null, total_mem_bytes: 0, active_mem_bytes: 0, peak_mem_bytes: 0, models: [] }; json(r, j); });
    await ctx.route("**/api/workers", async (r) => { if (!get(r)) return r.abort(); const j = await (await r.fetch()).json(); j.workers = j.workers.map((w) => (w.is_default ? { ...w, status: "offline", latency_ms: null, device: null, model_line: null } : w)); json(r, j); });
  }
  if (SCEN === "error") {
    for (const u of ["workers", "providers", "prompts", "vocabulary", "vocab*"]) await ctx.route(`**/api/${u}`, (r) => (get(r) ? json(r, { error: "boom" }, 500) : r.abort()));
  }
  if (SCEN === "slow") {
    await ctx.route(/\/api\/(workers|providers|prompts|keys|textmodel|settings|health|host)(\?|$)/, async (r) => { await new Promise((x) => setTimeout(x, 15000)); r.fallback(); });
  }
}
const pickTab = async (p, tab) => {
  const t = p.locator(`#sttab-${tab}`);
  if (await t.isVisible()) return t.click();
  await p.click(".syspick-b");
  await p.click(`.syspick-o:has-text(${JSON.stringify(LABEL[tab])})`);
};
(async () => {
  const hm = SCEN === "linux" ? "linux" : SCEN === "offline" ? "offline" : "ready";
  const b = await chromium.launch();
  const reset = await b.newPage();
  await reset.goto(`${APP}/__mock/reset?scenario=done&hm=${hm}${SCEN === "offline" ? "&health=worker_offline" : ""}${EMPTY ? "&providers=none" : ""}`);
  await reset.close();
  for (const combo of COMBOS) {
    const [vp, theme] = combo.split("-");
    const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 1, colorScheme: theme });
    await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch {} }, theme);
    await guard(ctx);
    await patchCtx(ctx);
    const p = await ctx.newPage();
    const errs = [];
    p.on("pageerror", (e) => errs.push("pageerror " + e.message));
    p.on("console", (m) => { if (m.type() === "error" && !/Failed to load resource|ERR_FAILED|500|404/.test(m.text())) errs.push("console " + m.text().slice(0, 200)); });
    await p.goto(APP + "/#/system", { waitUntil: "load" });
    await wait(p, SCEN === "slow" ? 1500 : 2800);
    for (const tab of TABS) {
      await pickTab(p, tab); await wait(p, 500);
      const n = await p.locator(`#stpanel-${tab} .sysd-t`).count();
      for (let i = 0; i < n; i++) {
        await p.locator(`#stpanel-${tab} .sysd-t`).nth(i).click(); await wait(p, SCEN === "slow" ? 200 : 600);
        const r = await p.evaluate(({ tab, LABEL }) => {
          const panel = document.getElementById("stpanel-" + tab);
          const tiles = [...panel.querySelectorAll(".sysd-t")].map((t) => ({ n: t.querySelector(".sysd-tn")?.textContent, chips: [...t.querySelectorAll(".schip")].map((c) => c.textContent + "/" + [...c.classList].filter((x) => x !== "schip").join("")), sub: t.querySelector("small")?.textContent }));
          const open = [...panel.querySelectorAll(".sysd-sec")].filter((s) => !s.hidden);
          const cur = panel.querySelector(".sysd-t[aria-current=true] .sysd-tn")?.textContent;
          const main = panel.querySelector(".sysd-main").getBoundingClientRect();
          const sec = open[0];
          const clipped = [...sec.querySelectorAll("*")].filter((e) => { if (!e.offsetParent) return false; const q = e.getBoundingClientRect(); let a = e.parentElement; while (a && a !== sec) { if (/auto|scroll|hidden/.test(getComputedStyle(a).overflowX)) return false; a = a.parentElement; } return q.width > 0 && q.right > main.right + 1; }).map((e) => e.className || e.tagName).slice(0, 3);
          const text = sec.innerText;
          return { cur, crumb: document.querySelector(".top .crumb")?.textContent, hash: location.hash, open: open.length, tiles, clipped, sw: document.documentElement.scrollWidth - innerWidth, switches: sec.querySelectorAll('[role=switch]').length, bad: /· ·|\b0 GB\b|undefined|NaN|\[object/.test(text) ? text.match(/.{0,30}(· ·|\b0 GB\b|undefined|NaN|\[object).{0,20}/)?.[0] : null, h: sec.getBoundingClientRect().height | 0 };
        }, { tab, LABEL });
        const exp = `${LABEL[tab]} · ${r.cur}`;
        const flags = [];
        if (!r.crumb?.endsWith(exp)) flags.push(`CRUMB "${r.crumb}" != "${exp}"`);
        if (r.open !== 1) flags.push("open=" + r.open);
        if (r.clipped.length) flags.push("clipped " + r.clipped);
        if (r.sw > 0) flags.push("hscroll " + r.sw);
        if (r.bad) flags.push("BADTEXT " + r.bad);
        const slug = (r.cur || "x").toLowerCase().replace(/[^a-z0-9]+/g, "-");
        await p.screenshot({ path: path.join(OUT, `${SCEN}-${tab}-${slug}-${vp}-${theme}.png`), fullPage: vp === "phone" });
        if (i === 0) console.log(combo, tab, "tiles:", r.tiles.map((t) => `${t.n}[${t.chips.join(",")}|${t.chips.length}]`).join(" "));
        console.log(combo, tab, r.cur, "hash", r.hash, "sw", r.switches, flags.length ? "FLAGS " + flags.join("; ") : "ok");
      }
    }
    if (process.env.DETAILS) {
      await pickTab(p, "machine"); await wait(p, 400);
      await p.locator("#stpanel-machine .sysd-t", { hasText: "Workers" }).click(); await wait(p, 600);
      const wsec = p.locator("#sysd-workers");
      await wsec.getByRole("button", { name: /Details/ }).first().click(); await wait(p, 600);
      await wsec.getByRole("button", { name: /More details/ }).first().click().catch(() => {}); await wait(p, 300);
      console.log(combo, "DETAILS", JSON.stringify(await p.evaluate(() => [...document.querySelectorAll("#sysd-workers .wdet dt")].map((d) => d.textContent + "=" + d.nextElementSibling?.textContent.slice(0, 90)))));
      await p.screenshot({ path: path.join(OUT, `${SCEN}-workers-details-${vp}-${theme}.png`), fullPage: vp === "phone" });
      const more = wsec.getByRole("button", { name: "More actions" }).or(wsec.locator("button", { hasText: "···" })).first();
      await wsec.locator("button:has-text('⋯'), button:has-text('···'), button[aria-label*='ore']").first().click().catch((e) => console.log("no more btn")); await wait(p, 400);
      console.log(combo, "MENU", JSON.stringify(await p.evaluate(() => [...document.querySelectorAll("[role=menu] [role=menuitem], .rowmenu button, .menu button")].map((x) => x.textContent.trim()))));
      await p.screenshot({ path: path.join(OUT, `${SCEN}-workers-menu-${vp}-${theme}.png`), fullPage: vp === "phone" });
    }
    if (errs.length) console.log(combo, "ERRORS", [...new Set(errs)].join(" || "));
    await ctx.close();
  }
  await b.close();
})();
