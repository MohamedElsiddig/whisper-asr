/**
 * #92 built UI e2e (F2 Send + Sent log, F3 template chips + Templates row). Serves the worktree's `vite build` (DIST)
 * itself; every /api/connectors*, /api/notes/<sample>* and /send is stubbed by page.route, other GETs go read-only to
 * the live app (LIVE), every other write is aborted, /api/events is cut. Notes, names, repos, URLs are [sample].
 *   docker run --rm --add-host=host.docker.internal:host-gateway -v <web/dist>:/dist -v design/whisper-ui:/work \
 *     -w /work/tools -e PLAYWRIGHT=/tools/node_modules/playwright -e NODE_PATH=/tools/node_modules whisper-asr-tools node p92-e2e.cjs
 * Writes review-out/p92-built/<scene>-<vp>-<theme>.png (2×) and exits 1 on a failed check.
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");
const DIST = process.env.DIST || "/dist";
const LIVE = process.env.LIVE || "http://host.docker.internal:9000";
const APP = "http://app.test";
const OUT = path.resolve(__dirname, "../review-out/p92-built");
fs.mkdirSync(OUT, { recursive: true });
const VP = { desktop: { width: 2560, height: 1440 }, phone: { width: 390, height: 844 } };
const MIME = { ".js": "text/javascript", ".css": "text/css", ".html": "text/html", ".svg": "image/svg+xml", ".woff2": "font/woff2", ".woff": "font/woff", ".png": "image/png", ".ico": "image/x-icon", ".json": "application/json", ".webmanifest": "application/manifest+json" };
let fails = 0;
const check = (ok, what) => (console.log(`  ${ok ? "ok  " : "FAIL"} ${what}`), ok || fails++);

const now = new Date().toISOString();
const ago = (h) => new Date(Date.now() - h * 3600e3).toISOString();
const base = (o) => ({
  folder_id: "meetings", pinned: false, origin: "manual", preview: "", lang: "en", created_at: "2026-11-16T09:00:00Z", updated_at: now,
  jobs: [], total_sec: 0, summary: "none", recording_deleted_at: null, part_deleted_at: null, deleted_at: null, body: "", marks: [],
  summary_detail: null, email: null, versions: 2, ai_draft: false, draft: null, sends: [], ...o,
});
const SUM = {
  lang: "auto", status: "done", stale: false, stale_reasons: [], inputs: { notes: true, marks: 0, parts: 0, audio_sec: 0 }, progress: null, error: null,
  purpose: "Ship on the 24th. Audio is kept 7 days, transcripts 30 days.", subjects: [], outcomes: [], discussion: [],
  next_steps: [{ text: "update the changelog before the 24th", owner: "Brent", t: null, job_id: null }, { text: "move the worker to the GPU box", owner: "Sam", t: null, job_id: null }, { text: "send the retention numbers by Thursday", owner: "Me", t: null, job_id: null }],
  model: "sample", engine: "local", cloud: false, provider: null, created_at: now, flags: [],
};
const fresh = () => ({
  "n-e2e": base({
    id: "n-e2e", title: "Q4 launch sync", summary: "done", summary_detail: SUM,
    body: "## Agenda\n- Release date\n- Retention defaults\n\nDecided: ship on the **24th**. Brent owns the changelog.\n\n## My to-dos\n- [ ] Send Brent the retention numbers by Thursday [14:20]\n- [ ] Record a second voice sample for This is me [31:40]\n- [ ] Book the GPU box for Friday's test run [47:02]",
    sends: [
      { connector_label: "Team updates", connector_kind: "slack_webhook", target: "", kind: "message", what: "summary", count: 3, failed: 0, status: "sent", urls: [], at: ago(1) },
      { connector_label: "Work repos", connector_kind: "github", target: "acme/console", kind: "issues", what: "todos", count: 2, failed: 0, status: "sent", urls: ["https://github.example/acme/console/issues/142", "https://github.example/acme/console/issues/143"], at: ago(0.5) },
      { connector_label: "ENG", connector_kind: "linear", target: "team-1", kind: "issues", what: "next_steps", count: 2, failed: 1, status: "partial", urls: ["https://linear.example/acme/issue/ENG-88/sample"], at: ago(26) },
    ],
  }),
  "n-empty": base({ id: "n-empty", title: "Q4 launch sync" }),
  "n-ar": base({ id: "n-ar", title: "مزامنة إطلاق الربع الرابع", lang: "ar" }),
});
const CONS = [
  { id: "c-slack", kind: "slack_webhook", label: "Team updates", config: {}, has_secret: true, secret_hint: "••••x7Qa", enabled: true, last_test: null },
  { id: "c-gh", kind: "github", label: "Work repos", config: { repos: ["acme/console", "acme/worker"] }, has_secret: true, secret_hint: "••••9f2c", enabled: true, last_test: null },
  { id: "c-lin", kind: "linear", label: "Linear", config: { team_id: "team-1" }, has_secret: true, secret_hint: "••••k1Lm", enabled: false, last_test: null },
];
const TPL = [
  { id: "one-on-one", name: "1:1", body: "## Updates\n\n## Blockers\n\n## My to-dos\n- [ ] " },
  { id: "standup", name: "Standup", body: "## Yesterday\n\n## Today\n\n## Blockers\n" },
  { id: "interview", name: "Interview", body: "## Candidate\n\n## Strengths\n\n## Concerns\n\n## Decision\n" },
  { id: "meeting", name: "Meeting", body: "## Agenda\n\n## Decisions\n\n## My to-dos\n- [ ] " },
];

async function context(b, vp, theme, st) {
  const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, colorScheme: theme });
  await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch {} }, theme);
  await ctx.route("**/*", async (r) => {
    const req = r.request(), u = new URL(req.url()), m = req.method(), p = u.pathname;
    const json = (x, status = 200) => r.fulfill({ status, contentType: "application/json", body: JSON.stringify(x) });
    if (u.origin !== APP) return r.abort();
    if (!p.startsWith("/api/")) {
      const f = path.join(DIST, p === "/" ? "index.html" : p);
      if (!fs.existsSync(f)) return r.fulfill({ status: 404, body: "" });
      return r.fulfill({ status: 200, contentType: MIME[path.extname(f)] || "application/octet-stream", body: fs.readFileSync(f) });
    }
    if (p === "/api/events") return r.fulfill({ status: 200, contentType: "text/event-stream", body: ": e2e\n\n" });
    if (/\/api\/providers\/[^/]+\/(models|test)/.test(p)) return json({ models: [], fetched_at: now, source: "cache" });
    if (p === "/api/connectors") return json(CONS);
    let mm;
    if ((mm = p.match(/^\/api\/notes\/(n-[a-z0-9-]+)(\/.*)?$/))) {
      const n = st.notes[mm[1]], rest = mm[2] || "";
      if (!n) return json({ error: "not found", code: "note_not_found", detail: "" }, 404);
      if (rest === "/send" && m === "POST") {
        const body = JSON.parse(req.postData());
        st.sends.push(body);
        return json(st.answer(body));
      }
      if (rest === "/versions") return json([]);
      if (rest === "" && m === "PATCH") {
        Object.assign(n, { body: JSON.parse(req.postData()).body, updated_at: new Date().toISOString() });
        st.patches.push(JSON.parse(req.postData()));
        return json(n);
      }
      if (rest === "" && m === "GET") return json(n);
      return json({});
    }
    if (m !== "GET" && m !== "HEAD") return r.abort();
    try {
      const res = await r.fetch({ url: LIVE + p + u.search });
      if (p === "/api/settings") return json({ ...(await res.json()), note_templates: TPL });
      return r.fulfill({ response: res });
    } catch {
      return json({});
    }
  });
  const pg = await ctx.newPage();
  pg.on("pageerror", (e) => console.log("  pageerror:", String(e.message).slice(0, 200)));
  return { ctx, pg };
}
const overflow = (pg) => pg.evaluate(() => document.documentElement.scrollWidth - innerWidth);
const shot = async (pg, name, vp, theme, el) => {
  await pg.waitForTimeout(250);
  await (el ? pg.locator(el).first() : pg).screenshot({ path: `${OUT}/${name}-${vp}-${theme}.png` });
};

async function run(b, vp, theme) {
  console.log(`== ${vp} ${theme}`);
  const st = { notes: fresh(), sends: [], patches: [], answer: () => ({ status: "sent", urls: [], failed: [] }) };
  const { ctx, pg } = await context(b, vp, theme, st);
  const go = async (h) => { await pg.goto(`${APP}/${h}`, { waitUntil: "domcontentloaded" }); await pg.waitForTimeout(1500); };

  // 92-2 Send button + Sent log
  await go("#/note/n-e2e");
  const send = pg.getByRole("button", { name: "Send to Slack, GitHub or Linear" });
  check(await send.isVisible(), "Send button on the note bar");
  check((await pg.locator(".nt-sent li").count()) === 3, "Sent log has 3 lines");
  check(await pg.getByRole("link", { name: "#142 ↗" }).isVisible(), "Sent log links #142");
  check((await overflow(pg)) <= 0, "note page: no horizontal overflow");
  await shot(pg, "note", vp, theme);

  // Slack: preview == request body
  await send.click();
  await pg.waitForSelector(".nd-dlg");
  check(await pg.getByRole("combobox", { name: "To" }).evaluate((e) => e === document.activeElement), "focus starts on To");
  const ta = pg.getByRole("textbox", { name: "Message" });
  await ta.fill((await ta.inputValue()) + "\n[sample] edited line");
  const preview = await ta.inputValue();
  await shot(pg, "send-slack", vp, theme, ".nd-dlg");
  check((await overflow(pg)) <= 0, "Slack dialog: no horizontal overflow");
  await pg.getByRole("button", { name: "Send to Slack", exact: true }).click();
  await pg.getByText(/Posted to Team updates/).waitFor();
  check(st.sends[0].message === preview && st.sends[0].what === "summary" && st.sends[0].items === 3, "sent message === preview, what=summary, items=3");
  await shot(pg, "send-slack-done", vp, theme, ".nd-dlg");
  await pg.getByRole("button", { name: "Done" }).click();
  check(await send.evaluate((e) => e === document.activeElement), "focus back on Send");

  // GitHub issues: untick one → partial → Try the 1 left
  let n = 0;
  st.answer = (body) => (++n === 1
    ? { status: "partial", urls: ["https://github.example/acme/console/issues/144"], failed: [{ index: 1, code: "secret_rejected" }] }
    : { status: "sent", urls: body.issues.map((_, i) => `https://github.example/acme/console/issues/${145 + i}`), failed: [] });
  await send.click();
  await pg.getByRole("combobox", { name: "To" }).selectOption("c-gh");
  await pg.getByRole("checkbox", { name: "Create issue 2" }).uncheck();
  check(await pg.getByRole("button", { name: "Create 2 issues" }).isEnabled(), "unticking → Create 2 issues");
  await shot(pg, "send-issues", vp, theme, ".nd-dlg");
  check((await overflow(pg)) <= 0, "issues dialog: no horizontal overflow");
  await pg.getByRole("button", { name: "Create 2 issues" }).click();
  await pg.getByText("1 of 2 created").waitFor();
  await shot(pg, "send-partial", vp, theme, ".nd-dlg");
  await pg.getByRole("button", { name: "Try the 1 left" }).click();
  await pg.getByText("2 issues created in acme/console").waitFor();
  const [a, r2] = st.sends.slice(1);
  check(a.issues.length === 2 && a.target === "acme/console" && r2.issues.length === 1 && r2.issues[0].title === a.issues[1].title && r2.client_send_id !== a.client_send_id, "retry re-sends only the failed issue with a new id");
  await shot(pg, "send-issues-done", vp, theme, ".nd-dlg");
  await pg.getByRole("button", { name: "Done" }).click();

  // 92-3 chips on an empty EN note → apply → Undo
  await go("#/note/n-empty");
  check(await pg.getByRole("group", { name: "Start from a template" }).isVisible(), "chips on an empty note");
  check((await overflow(pg)) <= 0, "empty note: no horizontal overflow");
  await shot(pg, "tpl-chips", vp, theme);
  await pg.getByRole("button", { name: "1:1", exact: true }).click();
  await pg.getByText("1:1 template added").waitFor();
  check(st.patches.at(-1).body === TPL[0].body, "EN note gets the English 1:1");
  check(!(await pg.getByRole("group", { name: /start from a template/i }).count()), "chips gone once the note has text");
  await shot(pg, "tpl-applied", vp, theme);
  await pg.getByRole("button", { name: "Undo" }).click();
  await pg.getByRole("group", { name: "Start from a template" }).waitFor();
  check(st.patches.at(-1).body === "", "Undo patches back to ''");

  // AR note → Arabic headings, RTL
  await go("#/note/n-ar");
  await pg.getByRole("button", { name: "1:1", exact: true }).click();
  await pg.getByText(/Arabic headings, as the note is in Arabic/).waitFor();
  check(st.patches.at(-1).body.startsWith("## المستجدات"), "AR note gets Arabic headings");
  check((await overflow(pg)) <= 0, "AR note: no horizontal overflow");
  await shot(pg, "tpl-ar", vp, theme);

  // Settings → Notes → Templates row, editing Standup
  await go("#/system?tab=storage&sec=notes");
  await pg.getByRole("button", { name: "Edit Standup" }).click();
  check(await pg.getByRole("button", { name: "Reset to built-in" }).isVisible(), "editing a built-in offers Reset");
  check((await overflow(pg)) <= 0, "Notes tile: no horizontal overflow");
  await shot(pg, "tpl-settings", vp, theme, ".sysnotes");
  await ctx.close();
}

(async () => {
  const b = await chromium.launch();
  for (const vp of process.env.VP ? [process.env.VP] : ["desktop", "phone"]) for (const t of process.env.THEME ? [process.env.THEME] : ["light", "dark"]) await run(b, vp, t);
  await b.close();
  console.log(fails ? `${fails} check(s) failed` : "all checks passed");
  process.exit(fails ? 1 : 0);
})().catch((e) => (console.error(e), process.exit(1)));
