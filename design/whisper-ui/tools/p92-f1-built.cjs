/**
 * #92-1 post-build check — the BUILT Connectors tile + card (System → Connections → Connectors) in a VITE_MOCK preview of
 * the branch. /api/connectors* is answered here by page.route ([sample] names, hints and fake secrets only); every
 * other non-GET is aborted, /api/events is cut, provider /models and /test are stubbed (the owner's keys are never used).
 *   APP_URL=http://host.docker.internal:5197 tools/run.sh p92-f1-built.cjs          THEME=light · VP=desktop|phone
 * Checks: tile + card render, the add-Slack flow (bad URL disables Save, a good one saves), no horizontal overflow at
 * 390 px; light + dark. Writes review-out/p92-f1/p92-f1-<state>-<vp>-<theme>.png (2×). Exits 1 on a failed check.
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");
const APP = process.env.APP_URL;
const OUT = path.resolve(__dirname, "../review-out/p92-f1");
fs.mkdirSync(OUT, { recursive: true });
const VP = { desktop: { width: 2560, height: 1440 }, phone: { width: 390, height: 844 } };
const THEMES = process.env.THEME ? [process.env.THEME] : ["light", "dark"];
const VPS = process.env.VP ? [process.env.VP] : ["desktop", "phone"];
const at = "2026-11-17T10:00:00Z";
const SAMPLE = () => [
  { id: "c1", kind: "slack_webhook", label: "Team updates", config: {}, has_secret: true, secret_hint: "••••x7Qa", enabled: true, last_test: { ok: true, at, error: null } },
  { id: "c2", kind: "github", label: "Work repos", config: { repos: ["acme/console", "acme/worker"], label: "from-notes" }, has_secret: true, secret_hint: "••••9fK2", enabled: true, last_test: { ok: true, at, error: null } },
  { id: "c3", kind: "linear", label: "Linear", config: { team_id: "team-eng" }, has_secret: true, secret_hint: "••••Lm4d", enabled: false, last_test: { ok: false, at, error: "secret_rejected" } },
];
let fails = 0;
const check = (ok, what) => {
  console.log(`  ${ok ? "ok  " : "FAIL"} ${what}`);
  if (!ok) fails++;
};

async function run(b, vp, theme, empty) {
  const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, colorScheme: theme });
  await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch {} }, theme);
  let list = empty ? [] : SAMPLE();
  let posted = null;
  await ctx.route("**/*", async (r) => {
    const req = r.request();
    const u = new URL(req.url());
    const json = (body, status = 200) => r.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
    if (u.pathname === "/api/connectors" && req.method() === "GET") return json(list);
    if (u.pathname === "/api/connectors" && req.method() === "POST") {
      posted = req.postDataJSON();
      const n = { id: "c9", kind: posted.kind, label: posted.label || "Slack", config: {}, has_secret: true, secret_hint: `••••${posted.secret.slice(-4)}`, enabled: true, last_test: null };
      list = [...list, n];
      return json(n, 201);
    }
    if (u.pathname.startsWith("/api/connectors/")) return r.abort(); // nothing else is exercised here
    if (/\/api\/providers\/[^/]+\/(models|test)/.test(u.pathname)) return json({ models: [], fetched_at: new Date().toISOString(), source: "cache" });
    if (u.pathname === "/api/events") return r.abort();
    if (!["GET", "HEAD", "OPTIONS"].includes(req.method())) return r.abort();
    return r.fallback();
  });
  const p = await ctx.newPage();
  p.on("pageerror", (e) => { console.log("  pageerror:", String(e.message).slice(0, 200)); fails++; });
  await p.goto(`${APP}/#/system?tab=connections&sec=connectors`, { waitUntil: "domcontentloaded", timeout: 60000 });
  const card = p.locator("section[aria-labelledby=h-conn]");
  await card.waitFor({ timeout: 30000 });
  await p.waitForTimeout(800);
  const tag = `${vp}-${theme}`;
  const shot = async (state) => {
    await p.waitForTimeout(300);
    const overflow = await p.evaluate(() => document.documentElement.scrollWidth - innerWidth);
    check(overflow <= 0, `${state} ${tag}: no horizontal overflow (${overflow}px)`);
    await p.screenshot({ path: path.join(OUT, `p92-f1-${state}-${tag}.png`), fullPage: vp === "phone" });
  };
  const tile = p.locator("#stpanel-connections button", { hasText: "Connectors" }).first();
  if (!empty) {
    check(await tile.isVisible(), `list ${tag}: Connectors tile shown`);
    check((await tile.textContent()).includes("2 on"), `list ${tag}: tile chip "2 on"`);
    check(await card.getByText("✓ ok · nothing posted").isVisible(), `list ${tag}: Slack test result`);
    check(await card.getByText("✓ 2 repos found").isVisible(), `list ${tag}: GitHub test result`);
    check(await card.getByText("2 repos · label from-notes").isVisible(), `list ${tag}: GitHub issue label on the row`);
    check(await card.getByText("✗ key rejected").isVisible(), `list ${tag}: Linear test result`);
    await shot("list");
    return ctx.close();
  }
  check((await tile.textContent()).includes("None"), `empty ${tag}: tile chip "None"`);
  await shot("empty");
  await card.getByRole("button", { name: "+ Slack webhook" }).click();
  const field = card.getByLabel("Slack Webhook URL");
  check((await field.getAttribute("type")) === "password", `add ${tag}: secret field is masked`);
  await field.fill("https://example.com/hooks/T000/B000/XXXX");
  check(await card.getByRole("button", { name: "Save" }).isDisabled(), `add ${tag}: a bad webhook disables Save`);
  await shot("add-bad");
  await field.fill("https://hooks.slack.com/services/T000/B000/XXXXXXXX");
  await shot("add-slack");
  await card.getByRole("button", { name: "Save" }).click();
  await card.getByText("webhook saved").waitFor({ timeout: 5000 });
  check(posted?.kind === "slack_webhook" && posted?.secret.startsWith("https://hooks.slack.com/services/"), `add ${tag}: POST /api/connectors sent the webhook`);
  check(!(await card.innerText()).includes("hooks.slack.com"), `add ${tag}: the saved secret is not shown`);
  await shot("added");
  await ctx.close();
}

(async () => {
  const b = await chromium.launch();
  for (const theme of THEMES) for (const vp of VPS) for (const empty of [false, true]) await run(b, vp, theme, empty);
  await b.close();
  console.log(fails ? `${fails} check(s) failed` : "all checks passed");
  process.exit(fails ? 1 : 0);
})();
