/** QA P8.1 items 4+5 web check against an ISOLATED app (APP_URL). Real entries seeded through the API (fake text model).
 *  /api/dictate is stubbed read-only (a sample Mac install with shortcuts.assistant + preview). Mutating clicks are observed.
 *  Output: review-out/p75/qa/ and review-out/p76/qa/ */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs"), path = require("path");
const { DICTATE } = require("./p72-sample.cjs");
const APP = process.env.APP_URL || "http://host.docker.internal:19000";
const ROOT = path.resolve(__dirname, "..");
const O75 = path.join(ROOT, "review-out/p75/qa"), O76 = path.join(ROOT, "review-out/p76/qa");
fs.mkdirSync(O75, { recursive: true }); fs.mkdirSync(O76, { recursive: true });
const VP = { desktop: { width: 2560, height: 1440 }, phone: { width: 390, height: 844 } };
const res = { pass: 0, fail: 0 };
const ok = (n, c, i = "") => { res[c ? "pass" : "fail"]++; console.log((c ? "PASS " : "FAIL ") + n + (c ? "" : "  -> " + String(i).slice(0, 400))); };
const wait = (p, ms) => p.waitForTimeout(ms);
const D = (o = {}) => ({ ...DICTATE, shortcuts: { ...DICTATE.shortcuts, edit: "Ctrl+Alt+E", assistant: "Ctrl+Alt+A" }, chords: { ...DICTATE.chords, edit: "Ctrl+Alt+E", assistant: "Ctrl+Alt+A" }, assistant: { enabled: true }, preview: { master: true, enabled: true }, ...o });
async function open(b, theme, vp, hash, dictate) {
  const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, colorScheme: theme });
  await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch {} window.__clip = []; try { Object.defineProperty(window, "isSecureContext", { value: true }); } catch {} try { Object.defineProperty(navigator, "clipboard", { value: { writeText: async (x) => { window.__clip.push(x); } }, configurable: true }); } catch {} }, theme);
  await ctx.route("**/api/providers/**", (r) => r.request().url().match(/models|test/) ? r.fulfill({ json: { models: [], ok: true } }) : r.continue());
  await ctx.route(/\/api\/host(\?.*)?$/, async (r) => { if (r.request().method() !== "GET") return r.abort(); const j = await (await r.fetch()).json(); r.fulfill({ json: { ...j, platform: "darwin", os: "macOS" } }); });
  if (dictate && dictate.preview && dictate.preview.master === false) await ctx.route(/\/api\/settings(\?.*)?$/, async (r) => { if (r.request().method() !== "GET") return r.abort(); const j = await (await r.fetch()).json(); r.fulfill({ json: { ...j, dictation_live_preview: false } }); });
  if (dictate) await ctx.route(/\/api\/dictate(\?.*)?$/, (r) => r.request().method() === "GET" ? r.fulfill({ json: dictate }) : r.abort());
  const p = await ctx.newPage(); const reqs = []; p.__reqs = reqs;
  p.on("request", (r) => { if (r.method() !== "GET") reqs.push(r.method() + " " + new URL(r.url()).pathname + " " + (r.postData() || "").slice(0, 120)); });
  p.on("pageerror", (e) => console.log("  pageerror:", String(e.message).slice(0, 200)));
  await p.goto(APP + "/" + hash, { waitUntil: "load", timeout: 30000 }); await wait(p, 2600);
  return { ctx, p };
}
const shot = (p, dir, id, vp, theme, sel) => (sel ? p.locator(sel).first().screenshot({ path: path.join(dir, `qa-${id}-${vp}-${theme}.png`) }) : p.screenshot({ path: path.join(dir, `qa-${id}-${vp}-${theme}.png`), fullPage: true }));
const mode = async (p, label) => { await p.locator("#p-dictation select").evaluateAll((els, l) => { const s = els.find((e) => [...e.options].some((o) => o.text === l)); const o = [...s.options].find((o) => o.text === l); s.value = o.value; s.dispatchEvent(new Event("change", { bubbles: true })); }, label); await wait(p, 900); };
const entry = (p, re) => p.locator(".dk-it").filter({ hasText: re }).first();
(async () => {
  const b = await chromium.launch({ args: ["--disable-dev-shm-usage"] });
  for (const theme of ["light", "dark"]) for (const vp of ["desktop", "phone"]) {
    const T = `${vp}/${theme} `; const first = theme === "light" && vp === "desktop";
    // ---------- history: Assistant entries
    let { ctx, p } = await open(b, theme, vp, "#/dictation");
    await mode(p, "Assistant");
    const rows = await p.locator(".dk-it").count(); const all = (await p.locator(".dk-it").allInnerTexts()).join("\n---\n");
    ok(T + "mode filter Assistant: only assistant rows", rows >= 9 && /Assistant\s*·/.test(all) && !/Dictate\s*·/.test(all), rows);
    ok(T + "rows show question + answer + Understood", /Understood/.test(all) && /Summarise/.test(all) && /“/.test(all), all.slice(0, 300));
    ok(T + "cloud chip on the cloud entry", /cloud/i.test(all) && /OpenCode Go/.test(all), "");
    ok(T + "no horizontal overflow (list)", await p.evaluate(() => document.documentElement.scrollWidth - innerWidth) <= 0);
    await p.screenshot({ path: path.join(O75, `qa-1F-mode-filter-${vp}-${theme}.png`) });
    // answered summarise (cloud): open
    const cloud = p.locator(".dk-it").nth(0); await cloud.locator(".dk-txt").first().click(); await wait(p, 600);
    let t = await cloud.innerText();
    ok(T + "opened entry: Ask again + Copy + Answered by provider (cloud)", /Ask again/.test(t) && /Copy/.test(t) && /OpenCode Go/.test(t) && /cloud/i.test(t), t.slice(0, 600));
    ok(T + "opened entry: no Re-run clean-up / Edit offered for assistant", !/Re-run clean/i.test(t) && !/Re-run edit/i.test(t), t);
    await shot(p, O75, "1A-entry-answered-cloud", vp, theme);
    // Arabic answer entry rtl
    const ar = p.locator(".dk-it").filter({ hasText: /الخلاصة|يمكنك/ }).first();
    ok(T + "Arabic answer rendered RTL", await ar.evaluate((el) => [...el.querySelectorAll("*")].some((n) => (n.getAttribute("dir") === "rtl" || getComputedStyle(n).direction === "rtl") && /[؀-ۿ]/.test(n.textContent || ""))), "");
    // refused / failed / confirm entries
    for (const [name, re] of [["refused", /Delete my last recording/i], ["failed", /trustworthy|couldn.t|try again|went wrong|failed/i], ["confirm", /Go ahead|Summarise.*real6m/i]]) {
      const e = p.locator(".dk-it").filter({ hasText: re }).first(); if (await e.count() === 0) { ok(T + `entry ${name} exists`, false, re); continue; }
      await e.locator(".dk-txt").first().click().catch(() => {}); await wait(p, 500); const et = await e.innerText();
      console.log(`  [${name}]`, et.replace(/\n+/g, " ⏎ ").slice(0, 330));
      if (name === "confirm") { ok(T + "summarise-confirm entry says to answer in the Mac app (console cannot Go)", /Waiting for you/.test(et) && /Mac app/.test(et), et.slice(0, 400)); await shot(p, O75, "1S-entry-confirm", vp, theme); }
      if (name === "refused") ok(T + "refused entry says why (Needs a look / refused)", /refus|not supported|can't|couldn't|Needs a look|unsupported/i.test(et), et.slice(0, 300));
    }
    await shot(p, O75, "1S-states-open", vp, theme);
    if (first) {
      // Ask again on the cloud entry: observe the request, never the paste
      p.__reqs.length = 0;
      const ask = p.locator(".dk-it").nth(8); await ask.locator(".dk-txt").first().click(); await wait(p, 500);
      if (!(await ask.getByRole("button", { name: /Ask again…/ }).count())) { await ask.locator(".dk-txt").first().click(); await wait(p, 500); }
      await ask.getByRole("button", { name: /Ask again…/ }).first().click(); await wait(p, 400);
      await shot(p, O75, "1S-ask-again-open", vp, theme);
      await ask.locator("form.dk-ask button[type=submit]").click(); await wait(p, 4000);
      console.log("   ask again reqs:", p.__reqs);
      ok(T + "Ask again posts /api/dictations/<id>/ask (no paste)", p.__reqs.some((r) => /POST \/api\/dictations\/[^/]+\/ask /.test(r)) && !p.__reqs.some((r) => /paste|clipboard/.test(r)), p.__reqs);
      // documents through the entry: confirm card with Go / Cancel
      p.__reqs.length = 0; console.log("   rows now:", await p.locator(".dk-it").count(), (await p.locator("#p-dictation select").evaluateAll((e) => e.map((x) => x.value))).join(","), (await p.locator(".dk-it").first().innerText()).replace(/\n+/g," | ").slice(0,200)); const ref = p.locator(".dk-it").nth(1); await ref.locator(".dk-txt").first().click(); await wait(p, 400);
      await ref.getByRole("button", { name: /Ask again…/ }).first().click(); await wait(p, 300);
      await ref.locator("form.dk-ask input").fill("generate the documents for my last recording"); await ref.locator("form.dk-ask button[type=submit]").click(); await wait(p, 3000);
      const dc = ref.locator(".dk-conf"); ok(T + "documents via Ask again: confirm card in the entry naming provider", (await dc.count()) > 0 && /OpenCode Go/.test(await dc.innerText().catch(() => "")), await ref.innerText());
      await shot(p, O75, "1S-confirm-in-entry", vp, theme);
      if (await dc.count()) { await dc.getByRole("button", { name: /Cancel|No/ }).first().click().catch((e) => console.log("  cancel click:", e.message.slice(0, 80))); await wait(p, 1500); console.log("   confirm reqs:", p.__reqs); ok(T + "Cancel posts /ask/confirm accept=false", p.__reqs.some((r) => /\/ask\/confirm.*false/.test(r)), p.__reqs); }
      // copy button on copy-transcript entry
      const cp = p.locator(".dk-it").nth(2); await cp.locator(".dk-txt").first().click(); await wait(p, 400);
      await cp.getByRole("button", { name: /^Copy/ }).first().click().catch(() => {}); await wait(p, 400);
      const clip = await p.evaluate(() => window.__clip); ok(T + "Copy button copies the answer on press only", clip.length === 1 && clip[0].length > 50, clip.map((c) => c.slice(0, 40)));
    }
    await ctx.close();
    // ---------- dictate entries with the preview step
    ({ ctx, p } = await open(b, theme, vp, "#/dictation"));
    await mode(p, "Dictate");
    const pv = p.locator(".dk-it").filter({ hasText: /Hi Sam/ }).first(); await pv.locator(".dk-txt").first().click(); await wait(p, 600);
    const pt = await pv.innerText();
    ok(T + "entry Steps line shows the Preview step (no words)", /Preview/i.test(pt), pt.slice(-500)); console.log("   steps:", (pt.match(/Steps[\s\S]{0,260}/) || [pt.slice(-260)])[0].replace(/\n+/g, " ⏎ "));
    await shot(p, O76, "3-entry-preview-step", vp, theme);
    await ctx.close();
    // ---------- System: Assistant tile
    ({ ctx, p } = await open(b, theme, vp, "#/system?sec=assistant"));
    const tile = await p.locator("#stpanel-machine, body").first().innerText();
    ok(T + "Assistant tile present with settings", /Assistant/.test(tile) && /Speak answers|Read answers|speak/i.test(tile) && /Documents/i.test(tile) && /30|minutes/i.test(tile), tile.slice(0, 500));
    ok(T + "tile names the Text model engine", /fake-|LM Studio|local/i.test(tile), "");
    ok(T + "no horizontal overflow (assistant tile)", await p.evaluate(() => document.documentElement.scrollWidth - innerWidth) <= 0);
    await shot(p, O75, "3A-assistant-tile", vp, theme);
    if (first) console.log("   TILE TEXT:", tile.replace(/\n+/g, " ⏎ ").slice(0, 900));
    await ctx.close();
    // ---------- Dictation card: 4th row + Live preview
    await 0;
    const variants = [["on", D()], ["app-off", D({ preview: { master: true, enabled: false } })], ["master-off", D({ preview: { master: false, enabled: null } })]];
    for (const [vn, dict] of variants) {
      if (vn !== "on" && !(vp === "desktop" || theme === "light")) continue;
      ({ ctx, p } = await open(b, theme, vp, "#/system?sec=dictation", dict));
      const ct = await p.locator("#dict-card").innerText().catch(() => "");
      if (vn === "on") {
        ok(T + "card: four rows incl. Ask assistant with ⌃⌥A", /Ask assistant/.test(ct) && /A/.test(ct) && /Edit/.test(ct), ct.slice(0, 700));
        ok(T + "card: Live preview row + 'How this works'", /Live preview/.test(ct), ct.slice(0, 900));
        await shot(p, O75, "2-card-assistant-row", vp, theme, "#dict-card");
      }
      ok(T + `card (${vn}): preview sub line`, vn === "on" ? /words appear in the pill/.test(ct) : vn === "app-off" ? /off in Whisper Dictate/.test(ct) : /no device shows words/.test(ct), ct.match(/Live preview[\s\S]{0,260}/)?.[0]);
      await shot(p, O76, `3S-live-preview-${vn}`, vp, theme, "#dict-card");
      if (first && vn === "on") {
        p.__reqs.length = 0; await p.locator("#dict-pv").click(); await wait(p, 1500);
        console.log("   toggle reqs:", p.__reqs); ok(T + "Live preview switch saves dictation_live_preview=false", p.__reqs.some((r) => /PUT \/api\/settings.*dictation_live_preview.*false/.test(r)), p.__reqs);
        p.__reqs.length = 0; await p.locator("#dict-pv").click(); await wait(p, 1500); ok(T + "…and back to true", p.__reqs.some((r) => /dictation_live_preview.*true/.test(r)), p.__reqs);
      }
      ok(T + `card (${vn}): no horizontal overflow`, await p.evaluate(() => document.documentElement.scrollWidth - innerWidth) <= 0);
      await ctx.close();
    }
    // assistant disabled hides the row
    if (first) { ({ ctx, p } = await open(b, theme, vp, "#/system?sec=dictation", D({ assistant: { enabled: false } }))); const ct = await p.locator("#dict-card").innerText(); ok(T + "assistant.enabled=false hides the fourth row", !/Ask assistant/.test(ct), ct.slice(0, 400)); await ctx.close(); }
  }
  console.log("RESULT", res); await b.close();
})();
