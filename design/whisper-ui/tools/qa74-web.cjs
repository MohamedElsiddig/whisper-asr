/** QA #74 / P8.1 item 3 web check against an ISOLATED app instance (APP_URL), real edit entries seeded through the API.
 * Read-only stubs for /api/providers/*; the Re-run edit click is observed (clipboard + network), nothing else is written.
 * Output: review-out/p74/qa/qa74-<id>-<vp>-<theme>.png and a console report. */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs"), path = require("path");
const APP = process.env.APP_URL || "http://host.docker.internal:19000";
const OUT = path.resolve(__dirname, "../review-out/p74/qa"); fs.mkdirSync(OUT, { recursive: true });
const VP = { desktop: { width: 2560, height: 1440 }, phone: { width: 390, height: 844 } };
const res = { pass: 0, fail: 0 };
const ok = (n, c, i = "") => { res[c ? "pass" : "fail"]++; console.log((c ? "PASS " : "FAIL ") + n + (c ? "" : "  -> " + String(i).slice(0, 300))); };
const wait = (p, ms) => p.waitForTimeout(ms);
async function open(b, theme, vp, hash, setup) {
  const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, colorScheme: theme });
  await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch {} window.__clip = []; try { Object.defineProperty(navigator, "clipboard", { value: { writeText: async (x) => { window.__clip.push(x); } }, configurable: true }); } catch {} }, theme);
  const reqs = [];
  await ctx.route("**/api/providers/**", (r) => r.request().url().match(/models|test/) ? r.fulfill({ json: { models: [], ok: true } }) : r.continue());
  if (setup) await setup(ctx);
  const p = await ctx.newPage(); p.__reqs = reqs;
  p.on("request", (r) => { if (r.method() !== "GET") reqs.push(r.method() + " " + new URL(r.url()).pathname); });
  p.on("pageerror", (e) => console.log("  pageerror:", String(e.message).slice(0, 200)));
  await p.goto(APP + "/" + hash, { waitUntil: "load", timeout: 30000 }); await wait(p, 2500);
  return { ctx, p };
}
const shot = async (p, id, vp, theme) => { await p.screenshot({ path: path.join(OUT, `qa74-${id}-${vp}-${theme}.png`), fullPage: true }); };
(async () => {
  const b = await chromium.launch({ args: ["--disable-dev-shm-usage"] });
  for (const theme of ["light", "dark"]) for (const vp of ["desktop", "phone"]) {
    const T = `${vp}/${theme} `;
    // ---- list
    let { ctx, p } = await open(b, theme, vp, "#/dictation");
    const rows = await p.locator(".dk-it").count();
    ok(T + "list shows the 9 seeded rows", rows === 9, rows);
    const meta = await p.locator(".dk-it").allInnerTexts();
    const all = meta.join("\n---\n");
    ok(T + "edit rows: instruction marker + 'Edit ·' meta", /Edit\s*·/.test(all) && /make it formal/i.test(all), all.slice(0, 600));
    for (const w of ["Replaced", "Copied", "Not changed"]) ok(T + `status word '${w}' present`, new RegExp(w).test(all), "");
    ok(T + "no horizontal overflow", await p.evaluate(() => document.documentElement.scrollWidth - innerWidth) <= 0);
    if (theme === "light" || true) console.log("  rows text sample:\n" + meta.slice(0, 9).map((x) => "   | " + x.replace(/\n+/g, " ⏎ ").slice(0, 170)).join("\n"));
    await shot(p, "1-list", vp, theme);
    // ---- opened row (the pasted edit)
    await p.locator(".dk-it").nth(8 - 0).scrollIntoViewIfNeeded().catch(() => {});
    const first = p.locator(".dk-it", { hasText: "Could you please send me the file" }).first();
    await first.locator(".dk-txt").first().click(); await wait(p, 600);
    const opened = await first.innerText();
    ok(T + "opened edit row: Instruction, Original, Result, Steps/Take, Re-run edit", /Instruction/i.test(opened) && /Original/.test(opened) && /Result/.test(opened) && /Re-run edit/.test(opened) && /Re-transcribe instruction/.test(opened), opened.slice(0, 800));
    ok(T + "opened row has no Re-run clean-up", !/clean-up/i.test(opened) || !/Re-run clean/i.test(opened), "");
    await shot(p, "2-opened", vp, theme);
    // ---- Re-run edit: never pastes/copies
    await p.evaluate(() => { window.__clip.length = 0; });
    p.__reqs.length = 0;
    await first.getByRole("button", { name: /Re-run edit/ }).first().click().catch(async () => { await first.locator("button", { hasText: /Re-run edit/ }).first().click(); });
    await wait(p, 500);
    const box = p.locator("form[aria-label='Re-run edit']").first();
    ok(T + "Re-run edit inline form opens with the instruction", await box.count() === 1, "");
    await shot(p, "3-rerun-open", vp, theme);
    const submit = box.locator("button[type=submit]");
    await submit.click(); await wait(p, 2500);
    const clip = await p.evaluate(() => window.__clip.length);
    ok(T + "Re-run edit: POST /api/dictations/{id}/edit only (no clipboard, no /report, no /v1)", p.__reqs.length >= 1 && p.__reqs.every((r) => /^POST \/api\/dictations\/[^/]+\/edit$/.test(r)) && clip === 0, JSON.stringify({ reqs: p.__reqs, clip }));
    await shot(p, "4-rerun-done", vp, theme);
    await ctx.close();
    // ---- refused / failed / timeout rows opened
    ({ ctx, p } = await open(b, theme, vp, "#/dictation"));
    for (const [k, txt] of [["refused", "quick brown fox"], ["timeout", "Visual Studio Code"], ["failed", "Notes"]]) {
      const it = p.locator(".dk-it", { hasText: txt }).first();
      if (await it.count()) { await it.locator(".dk-txt").first().click().catch(() => {}); await wait(p, 300); }
    }
    await shot(p, "5-states-opened", vp, theme);
    await ctx.close();
    // ---- Mode filter Edit
    ({ ctx, p } = await open(b, theme, vp, "#/dictation"));
    const mode = p.locator("select[aria-label='Mode']");
    const opts = await mode.locator("option").allInnerTexts();
    ok(T + "Mode filter options All modes/Dictate/Translate/Edit", /All modes/.test(opts.join()) && /Edit/.test(opts.join()), opts);
    await mode.selectOption({ label: "Edit" }); await wait(p, 1500);
    const n = await p.locator(".dk-it").count();
    ok(T + "Mode=Edit lists only edit rows (8 of 9)", n === 8, n);
    const cl = p.locator(".sfilt .clr"); const cs = await cl.evaluate((e) => { const c = getComputedStyle(e); return { bg: c.backgroundColor, border: c.borderTopWidth, pad: c.paddingLeft, ml: c.marginLeft, color: c.color, minh: c.minHeight, w: e.getBoundingClientRect().width, h: e.getBoundingClientRect().height }; }).catch(() => null);
    ok(T + "Clear button styled (padding, not UA button)", cs && cs.pad !== "6px" ? true : !!cs && /^(0px|none)/.test(cs.border), JSON.stringify(cs));
    console.log("  clear style:", JSON.stringify(cs));
    await shot(p, "6-mode-edit", vp, theme);
    await ctx.close();
    // ---- empty state
    ({ ctx, p } = await open(b, theme, vp, "#/dictation", async (c) => {
      await c.route("**/api/dictations?*", async (r) => { const u = new URL(r.request().url()); if (u.searchParams.get("mode") === "edit") return r.fulfill({ json: { items: [], next_cursor: null, keep_history: true } }); return r.continue(); });
    }));
    await p.locator("select[aria-label='Mode']").selectOption({ label: "Edit" }); await wait(p, 1500);
    const body = await p.locator("#p-dictation, main").first().innerText();
    console.log("  empty text:", body.replace(/\n+/g, " ⏎ ").slice(0, 300));
    ok(T + "Edit filter with no edits shows an empty state", /no .*edit|nothing|No dictations/i.test(body), body.slice(0, 300));
    await shot(p, "7-empty-edit", vp, theme);
    await ctx.close();
    // ---- card Edit selection row (stub /api/dictate with shortcuts.edit)
    const dictate = { platform: "darwin", helper: { online: true }, installed: true, version: "0.1.0", running: true, autostart: true,
      shortcuts: { dictate: "RightAlt", translate: "Ctrl+Alt+T", edit: "Ctrl+Alt+E" }, chords: { dictate: "RightAlt", translate: "Ctrl+Alt+T", edit: "Ctrl+Alt+E" },
      kde_ok: false, kde_settings: false, app_url: "http://localhost:9000", translate_target: "en", shortcut_mode: "hold", hold_available: true, chords_owned: "app", listener: { state: "off", devices: 0, reason: "the Mac app registers its own shortcuts" },
      build: "1", launch_at_login: true, toolchain: true, permissions: { microphone: "granted", accessibility: "granted", input_monitoring: "granted", restart_needed: false }, cleanup: { mode: "off", style: "standard", timeout_sec: 15 }, action: null };
    ({ ctx, p } = await open(b, theme, vp, "#/system?sec=dictation", async (c) => { await c.route("**/api/dictate", (r) => r.request().method() === "GET" ? r.fulfill({ json: dictate }) : r.abort()); }));
    const card = p.locator("#dict-card");
    const ct = await card.innerText().catch(() => "");
    ok(T + "card has 'Edit selection' row with ⌃⌥E chord + hint", /Edit selection/.test(ct) && /(⌃⌥E|Ctrl\+Alt\+E|Ctrl ?\+ ?Alt ?\+ ?E)/.test(ct), ct.slice(0, 600));
    ok(T + "card hint 'Select text, press, say how to change it'", /Select text/i.test(ct), ct.slice(0, 600));
    await card.scrollIntoViewIfNeeded().catch(() => {});
    await card.screenshot({ path: path.join(OUT, `qa74-8-card-${vp}-${theme}.png`) });
    ctx.close();
    // ---- without edit in the helper answer: no row
    const d2 = { ...dictate, shortcuts: { dictate: "RightAlt", translate: "Ctrl+Alt+T" }, chords: { dictate: "RightAlt", translate: "Ctrl+Alt+T" } };
    ({ ctx, p } = await open(b, theme, vp, "#/system?sec=dictation", async (c) => { await c.route("**/api/dictate", (r) => r.request().method() === "GET" ? r.fulfill({ json: d2 }) : r.abort()); }));
    ok(T + "card without shortcuts.edit shows no Edit selection row", !/Edit selection/.test(await p.locator("#dict-card").innerText().catch(() => "")), "");
    await ctx.close();
    // ---- History page Clear button (phone)
    ({ ctx, p } = await open(b, theme, vp, "#/history"));
    await shot(p, "9-history", vp, theme);
    const sel0 = p.locator(".sfilt select.sel").first(); if (await sel0.count()) { await sel0.selectOption({ index: 1 }).catch(() => {}); await wait(p, 800); }
    await shot(p, "9b-history-filtered", vp, theme);
    const hcs = await p.locator(".sfilt .clr").first().evaluate((e) => { const c = getComputedStyle(e); return { bg: c.backgroundColor, border: c.borderTopWidth, pad: c.paddingLeft, minh: c.minHeight, ml: c.marginLeft, w: e.getBoundingClientRect().width, h: e.getBoundingClientRect().height }; }).catch(() => null);
    console.log("  history clear style:", JSON.stringify(hcs));
    await ctx.close();
  }
  console.log(`== ${res.pass} pass, ${res.fail} fail`);
  await b.close();
})();
