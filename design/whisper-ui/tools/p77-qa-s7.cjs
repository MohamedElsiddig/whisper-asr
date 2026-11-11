/**
 * P8.1 item 6 S7 QA: drives the BUILT console of an isolated app instance behind a throwaway TLS proxy.
 * RUN AGAINST A THROWAWAY STACK ONLY — never the owner's live app (it pairs devices, i.e. creates real API keys).
 * Guard (as p77-built.cjs): every non-GET/HEAD/OPTIONS from the page is aborted except the pairing routes
 * (/api/dictate/pairings*, /v1/dictate/pair); the device's pair POST below goes through ctx.request, the same route only.
 * Env: BASE (e.g. https://app-tls), PW (access password), PAIR_CMD (host-side pairing hook is replaced by PAIR_URL),
 * PAIR_URL (https URL the "device" posts to; the script itself POSTs from the Playwright container).
 * Stubs /api/providers/*\/models and /test; sends no other writes except the pairing routes, key revoke is NOT clicked
 * through (only the confirm text is read). Writes review-out/p77/qa/*.png and qa/result.json.
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs"), path = require("path");
const BASE = process.env.BASE, PW = process.env.PW;
const OUT = path.resolve(__dirname, "../review-out/p77/qa");
fs.mkdirSync(OUT, { recursive: true });
const VP = { desktop: { width: 2560, height: 1440 }, phone: { width: 390, height: 844 } };
const res = { checks: [] };
const ok = (n, c, d = "") => { res.checks.push({ n, pass: !!c, d }); console.log(c ? "PASS" : "FAIL", n, d); };
const wait = (p, ms) => p.waitForTimeout(ms);

(async () => {
  const b = await chromium.launch({ args: ["--disable-dev-shm-usage", "--ignore-certificate-errors"] });
  for (const vp of ["desktop", "phone"]) {
    const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, ignoreHTTPSErrors: true,
      httpCredentials: { username: "", password: PW }, colorScheme: "light" });
    await ctx.route("**/*", async (r) => {
      const u = new URL(r.request().url());
      if (/\/api\/providers\/[^/]+\/(models|test)/.test(u.pathname))
        return r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ models: [], fetched_at: new Date().toISOString(), source: "cache" }) });
      const pairing = u.pathname.startsWith("/api/dictate/pairings") || u.pathname === "/v1/dictate/pair";
      if (!["GET", "HEAD", "OPTIONS"].includes(r.request().method()) && !pairing) return r.abort();
      return r.fallback();
    });
    const p = await ctx.newPage();
    const errs = []; p.on("pageerror", (e) => errs.push(String(e.message).slice(0, 200)));
    const ovf = () => p.evaluate(() => document.documentElement.scrollWidth - innerWidth);
    const shot = async (name, sel) => {
      const f = path.join(OUT, `qa-${name}-${vp}.png`);
      const el = sel ? p.locator(sel).first() : null;
      if (el && (await el.count())) await el.screenshot({ path: f }); else await p.screenshot({ path: f, fullPage: true });
    };
    await p.goto(`${BASE}/#/system?sec=api-keys`, { waitUntil: "load", timeout: 30000 });
    await wait(p, 2500);
    // --- open the Pair panel
    const pairBtn = p.getByRole("button", { name: /Pair Whisper Dictate/ }).first();
    ok(`[${vp}] Pair Whisper Dictate button`, await pairBtn.count());
    await pairBtn.click(); await wait(p, 1800);
    const panel = p.locator(".akp").first();
    const txt = (await panel.innerText()).replace(/\s+/g, " ");
    const code = ((await p.locator(".akp-code span").first().innerText().catch(() => "")) || "").trim();
    const server = ((await p.locator(".akp-kv code").first().innerText().catch(() => "")) || "").trim();
    const fp = ((await p.locator(".akp-fp").first().innerText().catch(() => "")) || "").trim();
    ok(`[${vp}] code shown (#50 alphabet)`, /^[A-Z2-9]{4}-[A-Z2-9]{4}$/.test(code), code.replace(/./g, (c, i) => (i > 1 && i < 7 ? "*" : c)));
    ok(`[${vp}] countdown`, /Expires in \d+:\d\d/.test(txt), (txt.match(/Expires in [\d:]+/) || [""])[0]);
    ok(`[${vp}] server address`, /^https:\/\/app-tls$/.test(server), server);
    ok(`[${vp}] fingerprint 8x4`, /^([0-9A-F]{4} ){7}[0-9A-F]{4}$/.test(fp), fp);
    ok(`[${vp}] waiting`, /Waiting for the device/.test(txt));
    ok(`[${vp}] panel wording`, /Pair Whisper Dictate on another computer/.test(txt));
    ok(`[${vp}] no horizontal overflow (waiting)`, (await ovf()) <= 0, String(await ovf()));
    res[`fp_${vp}`] = fp;
    await shot("1-waiting", "#api-keys");
    // --- the "device" pairs from inside this container (through the same proxy)
    const dev = vp === "desktop" ? "Studio Mac" : "Phone-sized Mac";
    const r = await ctx.request.post(`${BASE}/v1/dictate/pair`, { data: { code, device: { name: dev, client: "mac/0.2.0" } }, headers: { Authorization: "" }, failOnStatusCode: false });
    ok(`[${vp}] pair POST`, r.status() === 201, String(r.status()));
    await wait(p, 2500);
    const t2 = (await panel.innerText().catch(() => "")).replace(/\s+/g, " ");
    ok(`[${vp}] "Paired with ${dev}"`, new RegExp(`Paired with ${dev}`).test(t2), t2.slice(0, 120));
    ok(`[${vp}] key added line`, /Whisper Dictate — /.test(t2), "");
    ok(`[${vp}] no horizontal overflow (paired)`, (await ovf()) <= 0, String(await ovf()));
    await shot("2-paired", "#api-keys");
    await p.getByRole("button", { name: "Done" }).first().click(); await wait(p, 800);
    // --- key row
    const row = p.locator("li.ak-row", { hasText: `Whisper Dictate — ${dev}` }).first();
    const rt = (await row.innerText()).replace(/\s+/g, " ");
    ok(`[${vp}] Paired chip`, await row.locator(".ak-paired").count() === 1, rt);
    ok(`[${vp}] "Whisper Dictate 0.2.0"`, /Whisper Dictate 0\.2\.0/.test(rt), rt);
    ok(`[${vp}] no Rotate on paired row`, (await row.getByRole("button", { name: /^Rotate/ }).count()) === 0);
    ok(`[${vp}] Revoke present`, (await row.getByRole("button", { name: /^Revoke/ }).count()) === 1);
    await row.getByRole("button", { name: /^Revoke/ }).click(); await wait(p, 500);
    const ct = (await p.locator("li.ak-row", { hasText: `Whisper Dictate — ${dev}` }).first().innerText()).replace(/\s+/g, " ");
    ok(`[${vp}] revoke text`, /Revoke 'Whisper Dictate — .*'\? That device stops dictating to this machine at once; pair it again to undo\./.test(ct), ct.slice(0, 200));
    ok(`[${vp}] no horizontal overflow (rows)`, (await ovf()) <= 0, String(await ovf()));
    await shot("3-rows-revoke-confirm", "#api-keys");
    const ar = p.locator("li.ak-row", { hasText: `Whisper Dictate — ${dev}` }).first().getByRole("button", { name: /^Cancel/ });
    if (await ar.count()) await ar.click();
    // --- access card
    await p.goto(`${BASE}/#/system?sec=access`, { waitUntil: "load" }); await wait(p, 2200);
    const acc = p.locator("section.sysaccess").first();
    const at = (await acc.innerText()).replace(/\s+/g, " ");
    const afp = ((await acc.locator("[role=img]").first().innerText().catch(() => "")) || "").trim();
    ok(`[${vp}] Access card HTTPS row`, /HTTPS/.test(at) && /Paired devices check this fingerprint/.test(at), at.slice(at.indexOf("HTTPS"), at.indexOf("HTTPS") + 160));
    ok(`[${vp}] access fingerprint == pairing fingerprint`, afp === res[`fp_${vp}`], afp);
    ok(`[${vp}] no horizontal overflow (access)`, (await ovf()) <= 0, String(await ovf()));
    await shot("4-access", "section.sysaccess");
    // --- dictation page
    await p.goto(`${BASE}/#/dictation`, { waitUntil: "load" }); await wait(p, 2500);
    const devs = await p.locator(".dk-dev").allInnerTexts();
    const items = (await p.locator("#p-dictation li.dk-it").allInnerTexts()).map((s) => s.replace(/\s+/g, " ").slice(0, 90));
    ok(`[${vp}] dictation entry shows device`, devs.some((d) => /Studio Mac|Renamed|Whisper Dictate/.test(d)), JSON.stringify(devs));
    res[`items_${vp}`] = items;
    ok(`[${vp}] no horizontal overflow (dictation)`, (await ovf()) <= 0, String(await ovf()));
    await shot("5-dictation", "#p-dictation");
    await p.screenshot({ path: path.join(OUT, `qa-5-dictation-page-${vp}.png`) });
    ok(`[${vp}] no page errors`, errs.length === 0, errs.join(" | "));
    await ctx.close();
  }
  await b.close();
  fs.writeFileSync(path.join(OUT, "result.json"), JSON.stringify(res, null, 1));
  process.exit(res.checks.every((c) => c.pass) ? 0 : 1);
})();
