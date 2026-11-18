/** #92 QA against a REAL container (APP_URL). Only the connector test and note send POSTs are stubbed. IDS env = JSON {EN,EMP,AR}. */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs"), path = require("path");
const APP = process.env.APP_URL || "http://host.docker.internal:9392";
const IDS = JSON.parse(process.env.IDS);
const OUT = path.resolve(__dirname, "../review-out/" + (process.env.OUTDIR || "p92-qa"));
fs.mkdirSync(OUT, { recursive: true });
const VP = { desktop: { width: 2560, height: 1440 }, phone: { width: 390, height: 844 } };
let fails = 0;
const check = (ok, what) => (console.log(`  ${ok ? "ok  " : "FAIL"} ${what}`), ok || fails++);
const HOOK = "https://hooks.slack.com/services/T000/B000/XXXXFAKE1234";

async function run(b, vp, theme) {
  const tag = `${vp}-${theme}`;
  console.log(`== ${tag}`);
  const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, colorScheme: theme });
  await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch {} }, theme);
  const st = { sends: [], answer: () => ({ status: "sent", urls: [], failed: [] }), status: 200, testRes: { ok: true, error: null }, delay: 0 };
  await ctx.route(/\/api\/connectors\/[^/]+\/test$/, (r) => r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(st.testRes) }));
  await ctx.route(/\/api\/notes\/[^/]+\/send$/, async (r) => {
    const body = r.request().postDataJSON(); st.sends.push(body);
    const a = st.answer(body);
    if (st.delay) await new Promise((ok) => setTimeout(ok, st.delay));
    return r.fulfill({ status: st.status, contentType: "application/json", body: JSON.stringify(a) });
  });
  await ctx.route("**/api/providers/*/models", (r) => r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ models: [], fetched_at: new Date().toISOString(), source: "cache" }) }));
  const api = ctx.request;
  const reset = async () => { for (const c of await (await api.get(`${APP}/api/connectors`)).json()) await api.delete(`${APP}/api/connectors/${c.id}`); };
  await reset();
  { const an = await (await api.get(`${APP}/api/notes/${IDS.AR}`)).json(); await api.patch(`${APP}/api/notes/${IDS.AR}`, { data: { title: an.title, body: "", folder_id: an.folder_id || "", pinned: false } }); }
  const pg = await ctx.newPage();
  pg.on("pageerror", (e) => { console.log("  pageerror:", String(e.message).slice(0, 200)); fails++; });
  const ov = async (what) => check((await pg.evaluate(() => document.documentElement.scrollWidth - innerWidth)) <= 0, `${what}: no horizontal overflow`);
  const shot = async (n, el) => { await pg.waitForTimeout(300); await (el ? pg.locator(el).first() : pg).screenshot({ path: `${OUT}/${n}-${tag}.png`, fullPage: !el && vp === "phone" }); };
  const go = async (h) => { await pg.goto(`${APP}/${h}`, { waitUntil: "domcontentloaded" }); await pg.waitForTimeout(1500); };

  // ---- Connectors card (empty -> add Slack -> add GitHub -> edit -> remove)
  await go("#/system?tab=connections&sec=connectors");
  const card = pg.locator("section[aria-labelledby=h-conn]");
  await card.waitFor();
  check(await card.getByText("No connectors yet").isVisible(), "empty state");
  check((await pg.locator("#stpanel-connections button", { hasText: "Connectors" }).first().textContent()).includes("None"), "tile chip None");
  await ov("connectors empty"); await shot("1-empty");
  await card.getByRole("button", { name: "+ Slack webhook" }).click();
  const f = card.getByLabel("Slack Webhook URL");
  await f.fill("https://example.com/hooks/T000/B000/XXXX");
  check(await card.getByRole("button", { name: "Save" }).isDisabled(), "bad URL disables Save");
  check(await card.getByRole("alert").filter({ hasText: "isn't a Slack webhook" }).isVisible(), "bad URL red line");
  await shot("1-add-bad", "section[aria-labelledby=h-conn]");
  await f.fill(HOOK);
  await card.getByRole("button", { name: "Save" }).click();
  await card.getByText("webhook saved").waitFor();
  check(!(await card.innerText()).includes("hooks.slack.com/services"), "saved secret not shown");
  check((await card.innerText()).includes("••••1234"), "hint shown");
  // GitHub via menu
  await card.getByRole("button", { name: /Add connector/ }).click();
  await pg.getByRole("menuitem", { name: "GitHub" }).click();
  await card.getByLabel("GitHub Token").fill("github_pat_FAKEQA0000");
  await card.getByLabel("Add a repo").fill("acme/console");
  await card.getByLabel("Add a repo").press("Enter");
  await card.getByLabel("Add a repo").fill("acme/worker");
  await card.getByLabel("Issue label").fill("from-notes");
  await shot("1-add-github", "section[aria-labelledby=h-conn]");
  await card.getByRole("button", { name: "Save" }).click();
  await card.getByText("2 repos · label from-notes").waitFor();
  const lst = await (await api.get(`${APP}/api/connectors`)).json();
  check(lst.length === 2 && JSON.stringify(lst.find((c) => c.kind === "github").config) === JSON.stringify({ repos: ["acme/console", "acme/worker"], label: "from-notes" }), "API has GitHub repos + label (blur-add works)");
  check(!JSON.stringify(lst).includes("FAKEQA0000") && !JSON.stringify(lst).includes("XXXXFAKE"), "API never returns secrets");
  // Test (stubbed)
  await card.getByRole("button", { name: "Test" }).first().click();
  await pg.waitForTimeout(400);
  const results = await card.locator(".tres").allInnerTexts();
  check(results.some((t) => t.includes("ok")), "Test result shows (stub): " + results.join(" | "));
  st.testRes = { ok: false, error: "secret_rejected" };
  await card.getByRole("button", { name: "Test" }).nth(1).click(); await pg.waitForTimeout(400);
  check((await card.locator(".tres").allInnerTexts()).some((t) => t.includes("rejected")), "GitHub secret_rejected shows ✗ token rejected");
  await ov("connectors list"); await shot("1-list");
  // Edit label
  await card.getByRole("button", { name: "Edit" }).first().click();
  await card.getByRole("textbox").first().fill("Team updates");   // label is first field
  await card.getByRole("button", { name: "Save" }).click();
  await pg.waitForTimeout(600);
  check((await (await api.get(`${APP}/api/connectors`)).json()).some((c) => c.label === "Team updates"), "Edit label persisted");
  // Remove
  await card.getByRole("button", { name: "Remove" }).nth(1).click();
  check(await card.getByRole("alert").filter({ hasText: "Remove " }).isVisible(), "remove confirm shown");
  await shot("1-remove", "section[aria-labelledby=h-conn]");
  await card.getByRole("button", { name: "Cancel" }).last().click();
  check((await (await api.get(`${APP}/api/connectors`)).json()).length === 2, "Cancel keeps it");
  await card.getByRole("button", { name: "Remove" }).nth(1).click();
  await card.getByRole("button", { name: "Remove", exact: true }).last().click();
  await pg.waitForTimeout(600);
  const after = await (await api.get(`${APP}/api/connectors`)).json();
  check(after.length === 1 && after[0].kind === "slack_webhook", "Remove deleted the GitHub connector");
  // back to two connectors for sends
  await api.post(`${APP}/api/connectors`, { data: { kind: "github", label: "Work repos", secret: "github_pat_FAKEQA0000", config: { repos: ["acme/console", "acme/worker"], label: "from-notes" } } });

  // ---- Send dialog
  await go(`#/note/${IDS.EN}`);
  const send = pg.getByRole("button", { name: "Send to Slack, GitHub or Linear" });
  check(await send.isVisible(), "Send button");
  check((await pg.locator(".nt-sent li").count()) === 3, "Sent log 3 lines (real note.sends)");
  await ov("note page"); await shot("2-note");
  await send.click(); await pg.waitForSelector(".nd-dlg");
  check(await pg.getByRole("combobox", { name: "To" }).evaluate((e) => e === document.activeElement), "focus on To");
  await shot("2-slack", ".nd-dlg"); await ov("slack dialog");
  await pg.keyboard.press("Escape");
  await pg.waitForTimeout(300);
  check((await pg.locator(".nd-dlg").count()) === 0 && (await send.evaluate((e) => e === document.activeElement)), "Esc closes, focus back on Send");
  await send.click();
  const ta = pg.getByRole("textbox", { name: "Message" });
  const todo = pg.getByRole("button", { name: /My to-dos/ });
  if (await todo.count()) await todo.click();
  const prev = await ta.inputValue();
  console.log("  message preview:", JSON.stringify(prev.slice(0, 160)));
  await pg.getByRole("button", { name: "Send to Slack", exact: true }).click();
  await pg.getByText(/Posted to/).waitFor();
  check(st.sends[0].message === prev, "sent message === preview");
  check(/^[A-Za-z0-9_-]{8,64}$/.test(st.sends[0].client_send_id), "client_send_id valid shape: " + st.sends[0].client_send_id);
  await shot("2-slack-done", ".nd-dlg");
  await pg.getByRole("button", { name: "Done" }).click();
  // issues
  let n = 0;
  st.answer = (body) => (++n === 1 ? { status: "partial", urls: ["https://github.example/acme/console/issues/144"], failed: [{ index: 1, code: "secret_rejected" }] }
    : { status: "sent", urls: body.issues.map((_, i) => `https://github.example/acme/console/issues/${145 + i}`), failed: [] });
  await send.click();
  await pg.getByRole("combobox", { name: "To" }).selectOption({ label: "Work repos" }).catch(async () => { await pg.getByRole("combobox", { name: "To" }).selectOption({ index: 1 }); });
  await shot("2-issues-open", ".nd-dlg");
  const cb = pg.getByRole("checkbox", { name: /Create issue/ });
  check((await cb.count()) >= 2, "issue checkboxes: " + (await cb.count()));
  await ov("issues dialog");
  const btn = pg.getByRole("button", { name: /Create \d issues?/ });
  await btn.click();
  await pg.getByText(/1 of 2 created/).waitFor();
  await shot("2-partial", ".nd-dlg");
  check(st.sends[1].target === "acme/console" && st.sends[1].issues.length === 2, "issues body target+count");
  await pg.getByRole("button", { name: "Try the 1 left" }).click();
  await pg.getByText(/2 issues created/).waitFor();
  check(st.sends[2].issues.length === 1 && st.sends[2].client_send_id !== st.sends[1].client_send_id, "retry only failed w/ new id");
  await shot("2-issues-done", ".nd-dlg");
  await pg.getByRole("button", { name: "Done" }).click();
  // failed
  st.status = 502; st.answer = () => ({ error: "x", detail: "x", code: "send_failed" });
  await send.click(); await pg.getByRole("button", { name: "Send to Slack", exact: true }).click();
  await pg.getByText(/Couldn.t send/).waitFor();
  await shot("2-failed", ".nd-dlg");
  check(await pg.getByRole("button", { name: "Try again" }).isVisible(), "failed: Try again");
  await pg.keyboard.press("Escape");
  st.status = 200;
  // no connector
  await reset();
  await go(`#/note/${IDS.EN}`);
  await send.click(); await pg.waitForSelector(".nd-dlg");
  await pg.getByRole("heading", { name: "No connectors yet" }).waitFor().catch(() => {});
  check((await pg.locator(".nd-dlg").innerText()).includes("No connectors yet"), "no-connector state");
  await shot("2-noconn", ".nd-dlg");
  await pg.keyboard.press("Escape");

  // ---- templates
  await go(`#/note/${IDS.EMP}`);
  const chips = pg.getByRole("group", { name: "Start from a template" });
  check(await chips.isVisible(), "chips on empty EN note");
  await ov("empty note"); await shot("3-chips");
  await pg.getByRole("button", { name: "1:1", exact: true }).click();
  await pg.getByText("1:1 template added").waitFor();
  const body = (await (await api.get(`${APP}/api/notes/${IDS.EMP}`)).json()).body;
  check(body.startsWith("## Updates") && body.includes("## My to-dos"), "EN body = English 1:1 (server): " + JSON.stringify(body.slice(0, 30)));
  await shot("3-applied");
  await pg.getByRole("button", { name: "Undo" }).click();
  await chips.waitFor();
  check((await (await api.get(`${APP}/api/notes/${IDS.EMP}`)).json()).body === "", "Undo -> '' on server");
  await go(`#/note/${IDS.AR}`);
  await pg.getByRole("button", { name: "1:1", exact: true }).click();
  await pg.getByText(/Arabic headings/).waitFor();
  const ab = (await (await api.get(`${APP}/api/notes/${IDS.AR}`)).json()).body;
  check(ab.startsWith("## المستجدات") && ab.includes("## مهامي"), "AR body Arabic headings");
  const dir = await pg.locator(".ne-body, .ne-ta, textarea").first().evaluate((e) => getComputedStyle(e).direction).catch(() => "?");
  check(dir === "rtl", "editor RTL: " + dir);
  await ov("AR note"); await shot("3-ar");
  await pg.getByRole("button", { name: "Undo" }).click(); await pg.waitForTimeout(500);
  // settings
  await go("#/system?tab=storage&sec=notes");
  await pg.getByRole("button", { name: "Edit Standup" }).click();
  await ov("Notes tile"); await shot("3-settings", ".sysnotes");

  // ---- QA2 extensions
  console.log("  -- qa2");
  await reset();
  const mk = async (data) => (await (await api.post(`${APP}/api/connectors`, { data })).json());
  await mk({ kind: "slack_webhook", label: "Team updates", secret: HOOK });
  await mk({ kind: "linear", label: "Eng Linear", secret: "lin_api_FAKEQA0000", config: {} });
  await mk({ kind: "github", label: "Work repos", secret: "github_pat_FAKEQA0000", config: { repos: ["acme/console"], label: "from-notes" } });
  // Arabic note body with to-dos (the earlier template test leaves it empty)
  const an = await (await api.get(`${APP}/api/notes/${IDS.AR}`)).json();
  await api.patch(`${APP}/api/notes/${IDS.AR}`, { data: { title: an.title, body: "## مهامي\n- [ ] إرسال الميزانية إلى سارة\n- [ ] حجز قاعة المراجعة\n", folder_id: an.folder_id || "", pinned: false } });
  const nsend = pg.getByRole("button", { name: "Send to Slack, GitHub or Linear" });
  // pending send: dialog cannot be closed
  await go(`#/note/${IDS.EN}`);
  st.delay = 2500; st.sends.length = 0; st.answer = () => ({ status: "sent", urls: [], failed: [] });
  await nsend.click(); await pg.waitForSelector(".nd-dlg");
  await pg.getByRole("combobox", { name: "To" }).locator("option").nth(2).waitFor({ state: "attached" });
  const opts = await pg.getByRole("combobox", { name: "To" }).locator("option").evaluateAll((o) => o.map((x) => ({ t: x.textContent, d: x.disabled })));
  const lin = opts.find((o) => o.t.includes("Eng Linear"));
  check(lin && lin.d && lin.t.includes("pick a team"), "Linear without team disabled in To: " + JSON.stringify(lin));
  check(opts.find((o) => o.t.includes("Team updates") && !o.d) != null, "Slack enabled in To");
  await pg.getByRole("button", { name: "Send to Slack", exact: true }).click();
  await pg.waitForTimeout(500);
  const still = async () => (await pg.locator(".nd-dlg").count()) === 1;
  check(st.sends.length === 1, "send POST in flight");
  await pg.keyboard.press("Escape"); await pg.waitForTimeout(200);
  check(await still(), "Esc does not close while sending");
  await pg.mouse.click(vp === "phone" ? 5 : 20, 5); await pg.waitForTimeout(200);
  check(await still(), "backdrop click does not close while sending");
  check(await pg.getByRole("button", { name: "Close" }).isDisabled(), "X disabled while sending");
  await pg.getByRole("button", { name: "Close" }).click({ force: true }).catch(() => {}); await pg.waitForTimeout(200);
  check(await still(), "forced X click does not close while sending");
  check(await pg.getByRole("button", { name: "Cancel" }).isDisabled(), "Cancel disabled while sending");
  await shot("4-pending", ".nd-dlg");
  await pg.getByText(/Posted to/).waitFor({ timeout: 8000 });
  check(st.sends.length === 1, "exactly one POST");
  await pg.keyboard.press("Escape"); await pg.waitForTimeout(300);
  check(!(await still()), "Esc closes after the send finished");
  st.delay = 0;
  // Arabic note: Slack preview labels + RTL
  await go(`#/note/${IDS.AR}`);
  await nsend.click(); await pg.waitForSelector(".nd-dlg");
  const apv = await pg.getByRole("textbox", { name: "Message" }).inputValue();
  check(apv.includes("مهامي") && !apv.includes("My to-dos") && apv.includes("إرسال الميزانية"), "AR Slack preview Arabic labels: " + JSON.stringify(apv.slice(0, 60)));
  const ta2 = pg.getByRole("textbox", { name: "Message" });
  check((await ta2.getAttribute("dir")) === "auto" && (await ta2.evaluate((e) => getComputedStyle(e).direction)) === "rtl", "AR message textarea dir=auto -> rtl");
  const pvh = await pg.evaluate(() => getComputedStyle(document.querySelector(".nd-dlg .nd-issues-pv")).height);
  check(pvh === (vp === "phone" ? "220px" : "200px"), "message textarea .nd-issues-pv styled (200 desktop / 220 phone by design): " + pvh);
  await shot("4-ar-slack", ".nd-dlg"); await ov("AR slack dialog");
  await pg.getByRole("combobox", { name: "To" }).selectOption({ label: "Work repos · GitHub" }).catch(() => pg.getByRole("combobox", { name: "To" }).selectOption({ index: 2 }));
  const inp = pg.locator(".nd-issues input[dir]:not([type=checkbox])").first();
  check((await inp.count()) === 1 && (await inp.getAttribute("dir")) === "auto" && (await inp.evaluate((e) => getComputedStyle(e).direction)) === "rtl", "AR issue title input dir=auto -> rtl");
  // desktop CSS (not phone-only): computed styles on the #92 classes, any viewport
  const css = await pg.evaluate(() => {
    const g = (sel, prop) => { const e = document.querySelector(sel); return e ? getComputedStyle(e)[prop] : null; };
    return { issues: g(".nd-issues", "display"), sub: g(".nd-issues .sub", "marginInlineStart") };
  });
  check(css.issues === "grid" && css.sub === "26px", "dialog #92 CSS applied: " + JSON.stringify(css));
  await shot("4-ar-issues", ".nd-dlg"); await ov("AR issues dialog");
  await pg.keyboard.press("Escape");
  // note page Sent log + empty note chips
  await go(`#/note/${IDS.EN}`);
  const nts = await pg.evaluate(() => { const g = (s, p) => { const e = document.querySelector(s); return e ? getComputedStyle(e)[p] : null; }; return { ul: g(".nt-sent ul", "display"), li: g(".nt-sent ul", "listStyleType"), h4: g(".nt-sent h4", "textTransform"), mw: g(".nt-sent", "maxWidth") }; });
  check(nts.ul === "grid" && nts.li === "none" && nts.h4 === "uppercase" && nts.mw === "1180px", "Sent log CSS applied: " + JSON.stringify(nts));
  await go(`#/note/${IDS.EMP}`);
  const tpl = await pg.evaluate(() => { const e = document.querySelector(".nt-tpl"); return e ? { d: getComputedStyle(e).display, mw: getComputedStyle(e).maxWidth, fw: getComputedStyle(e).flexWrap } : null; });
  check(tpl && tpl.d === "flex" && tpl.mw === "1180px", "template chips CSS applied: " + JSON.stringify(tpl));
  await shot("4-chips");
  await ctx.close();
}

async function tablet(b) {
  console.log("== tablet 800 (touch targets)");
  const h = {};
  for (const [k, w] of [["tablet", 800], ["desktop", 1300], ["phone", 390]]) {
    const ctx = await b.newContext({ viewport: { width: w, height: 1000 } });
    const pg = await ctx.newPage();
    await pg.goto(`${APP}/#/note/${IDS.EN}`, { waitUntil: "domcontentloaded" }); await pg.waitForTimeout(1500);
    await pg.getByRole("button", { name: "Send to Slack, GitHub or Linear" }).waitFor();
    h[k] = await pg.evaluate(() => { const hh = (s) => { const e = document.querySelector(s); return e ? Math.round(e.getBoundingClientRect().height) : null; }; return { btn: hh(".nt-bar .btn, .btn"), sel: hh(".nt-bar select, select") }; });
    await pg.getByRole("button", { name: "Send to Slack, GitHub or Linear" }).click(); await pg.waitForSelector(".nd-dlg");
    h[k].dlgBtn = await pg.evaluate(() => Math.round(document.querySelector(".nd-dlg .btn.primary").getBoundingClientRect().height));
    h[k].iconbtn = await pg.evaluate(() => Math.round(document.querySelector(".nd-dlg .iconbtn").getBoundingClientRect().height));
    await ctx.close();
  }
  console.log("  heights", JSON.stringify(h));
  check(JSON.stringify(h.tablet) === JSON.stringify(h.desktop), "tablet 800 touch targets == desktop (phone-only rules not leaking)");
  check(h.phone.dlgBtn > h.desktop.dlgBtn || h.phone.iconbtn > h.desktop.iconbtn, "phone targets larger (phone rules still apply at 390)");
}
(async () => {
  const b = await chromium.launch();
  for (const vp of ["desktop", "phone"]) for (const t of ["light", "dark"]) await run(b, vp, t);
  await tablet(b);
  await b.close();
  console.log(fails ? `${fails} check(s) failed` : "all checks passed");
  process.exit(fails ? 1 : 0);
})();
