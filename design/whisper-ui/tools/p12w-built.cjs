/**
 * P12 p12w items 1–4 as BUILT, next to the approved mockup (review-out/p12w/*-new-*, copied to
 * review-out/p12w-built/approved/). Same pages, sizes, themes and blur as p12w-shot.cjs. READ-ONLY: p52-lib's guard
 * aborts every non-GET; calendars and the meeting are [sample] stubs (as the mockup drew them).
 * The desktop window is `window.whisperDesktop` set by an init script; offline = every /api request aborted after
 * the pages were opened once online (so the saved copies exist).
 *
 *   APP_URL=http://host.docker.internal:4180 tools/run.sh p12w-built.cjs shoot     → p12w-<item>-built-<size>-<theme>.png
 *   tools/run.sh p12w-built.cjs compare                                           → p12w-<item>-check-<size>-<theme>.png
 * APP_URL = this branch's build served by `vite preview` (proxying /api to the live app).
 */
const { chromium, fs, path, ROOT, wait, guard } = require("./p52-lib.cjs");

const APP = process.env.APP_URL || "http://host.docker.internal:4180";
const OUT = path.join(ROOT, "review-out/p12w-built");
const SIZES = { wide: { width: 2560, height: 1440 }, phone: { width: 390, height: 844 } };
const THEMES = ["light", "dark"];
const MODE = process.argv[2] || "shoot";
fs.mkdirSync(OUT, { recursive: true });

const MASK = `.card.nt li, .nt-prev, .segs, .ftext, .fcell, main bdi, .hmeta, .mnote, .bname, .p80-hs, .jh .fn, .jh small, .jpanel .seglist, .jpanel .bub, .lines, .tx, .rlog .f, .log .f, .sysd-main .mono, .top .crumb { filter: blur(5px) !important; }`;
const DESK = { platform: "mac", device: "Alex's Mac", bridge: 1 };
const ago = (min) => new Date(Date.now() - min * 60000).toISOString();
const acc = (o) => ({ network: "internet", status: "ok", last_error: null, scopes: [], ...o });
// [sample] — the mockup's three accounts.
const ACCS = [
  acc({ id: "c1", kind: "microsoft", label: "Work", account_hint: "owner@example.com", last_sync: ago(4), held: "device", device: "Alex's Mac" }),
  acc({ id: "c2", kind: "google", label: "Personal", account_hint: "alex@example.com", last_sync: ago(6), held: "device", device: "Alex's Mac" }),
  acc({ id: "c3", kind: "google", label: "Projects", account_hint: "owner@example.com", last_sync: ago(9), held: "server", device: null }),
];
const at = (name, o) => ({ id: "a-" + name, name, email: null, is_self: false, is_organizer: false, invited: true, response: "accepted", attended: true, attended_sec: null, source: "calendar", speaker_key: null, talk_sec: null, ...o });
const MEET = {
  id: "m1", job_id: "x", title: "Q4 launch sync", starts_at: "2026-11-18T10:00:00Z", ends_at: "2026-11-18T10:45:00Z", platform: "teams", detected_app: null,
  match: "auto", event: { account_id: "c1", uid: "u1" },
  attendees: [at("You", { is_self: true, is_organizer: true, talk_sec: 962 }), at("Alex Example", { talk_sec: 860 }), at("Sam Sample", { talk_sec: 545 }), at("Riley Test", { talk_sec: 0 }), at("Jordan Demo", { response: "declined", attended: false })],
};

async function context(b, vp, theme, desk) {
  const ctx = await b.newContext({ viewport: vp, deviceScaleFactor: 2, colorScheme: theme });
  await ctx.addInitScript(([t, d]) => {
    try { localStorage.setItem("theme", t); } catch {}
    if (d) window.whisperDesktop = d;
  }, [theme, desk ? DESK : null]);
  await guard(ctx);
  const ok = (body) => (r) => r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(body) });
  await ctx.route(/\/api\/calendars$/, ok({ accounts: ACCS }));
  await ctx.route(/\/api\/jobs\/[^/]+\/meeting$/, ok(MEET));
  await ctx.route(/\/api\/calendar\/events$/, ok({ items: [] }));
  return ctx;
}

async function go(p, hash) {
  await p.goto("about:blank"); // hash changes don't reload the SPA
  await p.goto(APP + "/" + hash, { waitUntil: "load" });
  await wait(p, 3000);
  await p.addStyleTag({ content: MASK });
}

async function shot(p, name, size, theme, focus) {
  if (focus) await p.evaluate(([sel, block]) => document.querySelector(sel)?.scrollIntoView({ block }), focus);
  await wait(p, 500);
  const out = path.join(OUT, `p12w-${name}-built-${size}-${theme}.png`);
  await p.screenshot({ path: out });
  console.log(out);
}

async function shoot(b) {
  for (const [size, vp] of Object.entries(SIZES)) {
    for (const theme of THEMES) {
      // 1a / 2a / 4 / 3a / 3b: inside the desktop window.
      let ctx = await context(b, vp, theme, true);
      let p = await ctx.newPage();
      const list = await (await p.request.get(APP + "/api/jobs?limit=50&source=meeting&status=done")).json();
      const job = (list.items || []).find((x) => x.segment_count > 20) || (list.items || [])[0];
      const recent = (await (await p.request.get(APP + "/api/jobs?limit=50")).json()).items || [];
      await go(p, "#/system?tab=connections&sec=calendars");
      await shot(p, "1a-calendars-desktop", size, theme, [".p80-cal", "start"]);
      await go(p, "#/job/" + job.id);
      await shot(p, "2a-meeting-from-teams", size, theme, [".card.job .p80-box", "center"]);
      await go(p, "#/transcribe");
      await p.evaluate(() => document.querySelector(".newcard .optbtn")?.click());
      await wait(p, 300);
      await p.evaluate(() => document.querySelector('.newcard .split [aria-haspopup="menu"]')?.click());
      await shot(p, "4-call-audio", size, theme);
      // Offline: open History and two more recordings online (saved copies), then cut the server off.
      for (const j of recent.filter((x) => x.status === "done" && x.id !== job.id).slice(0, 2)) await go(p, "#/job/" + j.id);
      await go(p, "#/history");
      await ctx.route("**/api/**", (r) => r.abort());
      await go(p, "#/history");
      await shot(p, "3a-offline-history", size, theme);
      await go(p, "#/job/" + job.id);
      await shot(p, "3b-offline-job", size, theme, [".card.job .p80-box", "center"]);
      await ctx.close();
      // 1b / 2b: a plain browser.
      ctx = await context(b, vp, theme, false);
      p = await ctx.newPage();
      await go(p, "#/system?tab=connections&sec=calendars");
      await shot(p, "1b-calendars-browser", size, theme, [".p80-cal", "start"]);
      await go(p, "#/job/" + job.id);
      await shot(p, "2b-meeting-from-teams-browser", size, theme, [".card.job .p80-box", "center"]);
      await ctx.close();
    }
  }
}

async function compare(b) {
  const files = fs.readdirSync(OUT);
  const p = await b.newPage({ viewport: { width: 2400, height: 800 }, deviceScaleFactor: 1 });
  for (const f of files.filter((x) => x.includes("-built-"))) {
    const m = f.match(/^p12w-(.+)-built-(wide|phone)-(light|dark)\.png$/);
    const appr = path.join(OUT, "approved", f.replace("-built-", "-new-"));
    if (!m || !fs.existsSync(appr)) continue;
    const b64 = (x) => fs.readFileSync(x).toString("base64");
    const w = m[2] === "phone" ? "max-width:560px" : "";
    await p.setContent(`<body style="margin:0;background:${m[3] === "dark" ? "#05080d" : "#0f172a"};font:600 24px system-ui;color:#fff;padding:24px">
      <div style="font-size:28px;margin-bottom:6px">p12w-${m[1]} · ${m[2] === "phone" ? "390×844" : "2560×1440"} · ${m[3]}</div>
      <div style="font:400 18px system-ui;color:#cbd5e1;margin-bottom:16px">APPROVED = the p12w mockup injected on the live page (19 Nov). BUILT = this branch's console, desktop flag / offline simulated. Calendar and meeting data are [sample]; real titles and lines blurred.</div>
      <div style="display:flex;gap:32px;align-items:flex-start">
      <div style="flex:1;min-width:0;${w}"><div style="margin-bottom:10px">APPROVED · mockup</div><img style="width:100%;border-radius:8px;border:1px solid #334155" src="data:image/png;base64,${b64(appr)}"></div>
      <div style="flex:1;min-width:0;${w}"><div style="margin-bottom:10px;color:#93c5fd">BUILT · this branch</div><img style="width:100%;border-radius:8px;border:1px solid #334155" src="data:image/png;base64,${b64(path.join(OUT, f))}"></div></div></body>`);
    await wait(p, 300);
    const out = path.join(OUT, f.replace("-built-", "-check-"));
    await p.screenshot({ path: out, fullPage: true });
    console.log(out);
  }
}

(async () => {
  const b = await chromium.launch();
  if (MODE === "compare") await compare(b);
  else await shoot(b);
  await b.close();
})();
