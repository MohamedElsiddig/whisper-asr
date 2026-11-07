/**
 * BUG (7 Nov): System → Connections → LM Studio proxy — the "Manage models" switch could not be turned on by a click
 * or tap. This drives the real card on a THROWAWAY app (never the live :8010) like a user would: a real mouse click
 * or touchscreen tap at the switch's visible centre, with the "Show every route" table closed and open, in Chromium
 * and (when installed) WebKit, at 2560×1440, 390×844 (phone, touch) and iPad landscape 1024×768 / 1180×820 (touch).
 *
 * For every switch, clicked at its centre and at the "on" end of the track, it records: what `document.elementFromPoint`
 * hits there (it must be the input itself — a WebKit tap can be rescued by touch adjustment, Safari's may not be), the input's checked state after
 * the click, the PATCH bodies sent and their statuses, and the saved value read back from the API.
 * It also checks that the route table's Load / Unload / Download rows follow `allow_load` (Needs switch ↔ Forwarded).
 *
 *   APP_URL=http://host.docker.internal:8013 tools/run.sh lmp-switch-click.cjs
 *   (WebKit: run in an image that has `npx playwright install webkit`; BROWSERS=chromium,webkit)
 *
 * Writes go only to APP_URL, which must be a throwaway app on ports 8011-8019 (never the live app). Output: review-out/lmp-switch/result.json + shots.
 */
const pw = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");

const APP = process.env.APP_URL || "http://host.docker.internal:8013";
// It PATCHes /api/lm-proxy, so only a throwaway app on 8011-8019 is accepted (live runs on 8010 or the default 9000).
{
  const port = Number(new URL(APP).port);
  if (!(port >= 8011 && port <= 8019)) throw new Error(`refusing ${APP}: only a throwaway app on ports 8011-8019`);
}
const OUT = path.resolve(__dirname, "../review-out/lmp-switch");
fs.mkdirSync(OUT, { recursive: true });
const BROWSERS = (process.env.BROWSERS || "chromium,webkit").split(",");
const CTX = {
  desktop: { viewport: { width: 2560, height: 1440 }, deviceScaleFactor: 2, how: "click" },
  phone: { viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true, how: "tap" },
  "ipad-1024": { viewport: { width: 1024, height: 768 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true, how: "tap" },
  "ipad-1180": { viewport: { width: 1180, height: 820 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true, how: "tap" },
};
const ONLY = process.env.ONLY ? process.env.ONLY.split(",") : null;

async function api(method, body) {
  const r = await fetch(`${APP}/api/lm-proxy`, { method, headers: { "content-type": "application/json" }, body: body ? JSON.stringify(body) : undefined });
  return r.json();
}

/** The proxy card's switches (by what they control) + every other switch on the Connections panel. */
async function switches(page) {
  return page.evaluate(() => {
    const out = [];
    document.querySelectorAll("#stpanel-connections .sw2 input").forEach((el, i) => {
      if (el.closest("[hidden]")) return;
      const card = el.closest("#ha-proxy") ? "proxy" : "other";
      const dd = el.closest("dd");
      const dt = dd && dd.previousElementSibling;
      const name = el.getAttribute("aria-label") || (dt && dt.textContent.trim()) || `switch ${i}`;
      el.setAttribute("data-probe", String(i));
      out.push({ i, card, name });
    });
    return out;
  });
}

async function hit(page, i) {
  return page.evaluate((i) => {
    const el = document.querySelector(`[data-probe="${i}"]`);
    const box = el.closest(".sw2").getBoundingClientRect();
    const x = box.left + box.width / 2, y = box.top + box.height / 2;
    const top = document.elementFromPoint(x, y);
    const xr = box.right - 8; // the "on" end of the track (where the knob sits), far from a corner-sized input
    const topR = document.elementFromPoint(xr, y);
    const desc = (n) => (n ? `${n.tagName.toLowerCase()}${n.id ? "#" + n.id : ""}${n.className && typeof n.className === "string" ? "." + n.className.trim().split(/\s+/).join(".") : ""}` : null);
    const ib = el.getBoundingClientRect();
    return { x, y, w: box.width, h: box.height, input: `${Math.round(ib.width)}x${Math.round(ib.height)}@${Math.round(ib.left - box.left)},${Math.round(ib.top - box.top)}`,
      top: desc(top), isInput: top === el, xr, isInputR: topR === el, checked: el.checked, disabled: el.disabled };
  }, i);
}

async function rows(page) {
  return page.evaluate(() => [...document.querySelectorAll("#ha-proxy .lmp-rt tbody tr:not(.g)")]
    .filter((tr) => /models\/(load|unload|download)/.test(tr.textContent))
    .map((tr) => tr.querySelector("td.s").textContent.trim()));
}

async function run(bname, cname) {
  const type = pw[bname];
  let browser;
  try {
    browser = await type.launch();
  } catch (e) {
    return [{ browser: bname, ctx: cname, skipped: String(e.message).split("\n")[0] }];
  }
  const { how, ...opts } = CTX[cname];
  const ctx = await browser.newContext(opts);
  const page = await ctx.newPage();
  const patches = [];
  page.on("request", (r) => {
    if (r.method() === "PATCH" && r.url().includes("/api/lm-proxy")) patches.push({ body: r.postData() });
  });
  page.on("response", async (r) => {
    if (r.request().method() === "PATCH" && r.url().includes("/api/lm-proxy")) {
      const p = patches.find((x) => x.status === undefined && x.body === r.request().postData());
      if (p) { p.status = r.status(); if (r.status() >= 400) p.answer = (await r.text()).slice(0, 300); }
    }
  });
  const results = [];
  for (const table of ["closed", "open"]) {
    await api("PATCH", { allow_load: false, allow_mcp: false, enabled: true });
    await page.goto(`${APP}/#/system?tab=connections`, { waitUntil: "networkidle" });
    await page.waitForSelector("#ha-proxy dd.lmp-sw input");
    if (table === "open") {
      const s = page.locator("#ha-proxy .lmp-det > summary");
      await s.scrollIntoViewIfNeeded();
      if (how === "tap") await s.tap(); else await s.click();
      await page.waitForTimeout(300);
    }
    const list = await switches(page);
    for (const sw of list) for (const point of ["centre", "on-end"]) {
      const loc = page.locator(`[data-probe="${sw.i}"]`);
      await loc.evaluate((el) => el.closest(".sw2").scrollIntoView({ block: "center" }));
      await page.waitForTimeout(150);
      const before = await hit(page, sw.i);
      const rowsBefore = sw.name === "Manage models" ? await rows(page) : null;
      const n0 = patches.length;
      const px = point === "centre" ? before.x : before.xr;
      if (how === "tap") await page.touchscreen.tap(px, before.y);
      else await page.mouse.click(px, before.y);
      await page.waitForTimeout(1200);
      const after = await hit(page, sw.i);
      const sent = patches.slice(n0);
      const saved = sw.card === "proxy" ? await api("GET") : null;
      const rowsAfter = sw.name === "Manage models" ? await rows(page) : null;
      if (sw.name === "Manage models" && point === "centre") await page.screenshot({ path: path.join(OUT, `${bname}-${cname}-${table}-load.png`) });
      results.push({
        browser: bname, ctx: cname, how, table, point, switch: sw.name, card: sw.card,
        hitTop: before.top, hitIsInput: point === "centre" ? before.isInput : before.isInputR, size: `${before.w}x${before.h}`, input: before.input,
        before: before.checked, after: after.checked, toggled: before.checked !== after.checked,
        patches: sent, savedLoad: saved && saved.allow_load, savedMcp: saved && saved.allow_mcp, savedEnabled: saved && saved.enabled,
        rowsBefore, rowsAfter,
      });
      // put the header switch back on so the rest of the card stays rendered
      if (sw.name === "LM Studio proxy on" && !after.checked) {
        await api("PATCH", { enabled: true });
        await page.reload({ waitUntil: "networkidle" });
        await page.waitForSelector("#ha-proxy dd.lmp-sw input");
        if (table === "open") {
          const s = page.locator("#ha-proxy .lmp-det > summary");
          await s.scrollIntoViewIfNeeded();
          if (how === "tap") await s.tap(); else await s.click();
        }
        await switches(page);
      }
    }
  }
  // (c) the 422 in the owner's log: which body? Tap "Always use:" with no model picked (the card's 64h path).
  await api("PATCH", { model_mode: "passthrough", model: null });
  await page.goto(`${APP}/#/system?tab=connections`, { waitUntil: "networkidle" });
  const fixed = page.locator("#ha-proxy .lmp-model label.radio").nth(1);
  await fixed.scrollIntoViewIfNeeded();
  const n0 = patches.length;
  if (how === "tap") await fixed.tap(); else await fixed.click();
  await page.waitForTimeout(1200);
  results.push({ browser: bname, ctx: cname, how, table: "-", point: "-", switch: "Model: Always use (no model)", card: "proxy", toggled: true, hitIsInput: true, before: false, after: true,
    patches: patches.slice(n0), alert: await page.locator("#ha-proxy .lmp-ferr").textContent().catch(() => null) });
  await api("PATCH", { model_mode: "passthrough", model: null });
  await browser.close();
  return results;
}

(async () => {
  const all = [];
  for (const b of BROWSERS) for (const c of Object.keys(CTX)) {
    if (ONLY && !ONLY.includes(c)) continue;
    const r = await run(b, c);
    all.push(...r);
    for (const x of r) {
      if (x.skipped) { console.log(`${b} ${c}: skipped (${x.skipped})`); continue; }
      const ok = x.toggled && x.hitIsInput ? "OK  " : "FAIL";
      console.log(`${ok} ${b.padEnd(8)} ${c.padEnd(9)} ${x.how} table=${x.table.padEnd(6)} ${String(x.point).padEnd(6)} ${x.switch.padEnd(20)} hit=${x.hitIsInput ? "input" : x.hitTop} box=${x.size} input=${x.input} ${x.before}->${x.after}` +
        ` patches=${JSON.stringify(x.patches.map((p) => `${p.body}:${p.status}`))}` +
        (x.rowsAfter ? ` rows ${JSON.stringify(x.rowsBefore)}->${JSON.stringify(x.rowsAfter)}` : ""));
    }
  }
  fs.writeFileSync(path.join(OUT, "result.json"), JSON.stringify(all, null, 2));
  await api("PATCH", { allow_load: false, allow_mcp: false });
  const fails = all.filter((x) => !x.skipped && (!x.toggled || !x.hitIsInput));
  const stale = all.filter((x) => x.rowsAfter && x.rowsAfter.length && x.after && !x.rowsAfter.every((s) => /^Forwarded/.test(s)));
  console.log(`\n${all.filter((x) => !x.skipped).length} clicks, ${fails.length} missed the input or did not toggle, ${stale.length} with stale "Needs switch" rows after turning Manage models on`);
  process.exitCode = fails.length || stale.length ? 1 : 0;
})();
