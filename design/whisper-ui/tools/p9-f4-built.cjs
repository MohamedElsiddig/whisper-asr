/**
 * P9 F4 post-build check — the BUILT chat (79-16a note page, 79-16b Notes page) and notes search (79-9) in a VITE_MOCK
 * preview of the branch, under the approved captures (copy review-out/p79/p79-16* and p79-9* to review-out/p9-f4/ref/
 * first; gitignored). Read-only: every non-GET is aborted except the search POST, which is answered here; /api/events is
 * cut; provider /models and /test are stubbed. Chats, summary and search answers come from here, never from an AI.
 * All text is [sample].
 *   APP_URL=http://host.docker.internal:5194 tools/run.sh p9-f4-built.cjs            THEME=light · ONLY=desktop
 * Writes review-out/p9-f4/p9-f4-<sheet>-<vp>-<theme>.png (APPROVED above BUILT, 2×).
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");
const APP = process.env.APP_URL;
const OUT = path.resolve(__dirname, "../review-out/p9-f4");
const REF = path.join(OUT, "ref");
fs.mkdirSync(OUT, { recursive: true });
const VP = { desktop: { width: 2560, height: 1440 }, phone: { width: 390, height: 844 } };
const THEMES = process.env.THEME ? [process.env.THEME] : ["light", "dark"];
const VPS = process.env.ONLY ? [process.env.ONLY] : ["desktop", "phone"]; // run.sh forwards ONLY, not VP
const JOB = "01JMOCKCLIP20"; // "Site visit [sample]": one part
const NOTE = "01JMOCKNOTE0002";
const STAND = "01JMOCKNOTE0001"; // two parts: 01JMOCKCONV, 01JMOCKCALL
const AR_NOTE = "01JMOCKNOTE0004";
const ago = (m) => new Date(Date.now() - m * 60000).toISOString();

const meta = { model: "sample-7b-instruct", engine: "local", cloud: false, provider: null, created_at: ago(30), flags: [] };
const U = (id, text) => ({ id, role: "user", text, status: "done", citations: [], error: null, ...meta, model: null, engine: null });
const A = (id, text, citations = [], o = {}) => ({ id, role: "assistant", text, status: "done", citations, error: null, ...meta, ...o });
const C = (n, kind, note_id, job_id, t, quote) => ({ n, kind, note_id, job_id, t, quote });
const chat = (id, title, messages, o = {}) => ({ id, note_id: NOTE, folder_id: null, title, updated_at: ago(10), message_count: messages.length, messages, ...o });

const THREAD = [
  U("u1", "[sample] Who owns the rollout timeline, and by when?"),
  A("a1", "[sample] Sara owns it and will share dates by Friday [1][2].", [C(1, "notes", NOTE, null, null, "[sample] Sara owns the rollout timeline — wants dates by Friday."), C(2, "transcript", NOTE, JOB, 36, "[sample] Sara: I'll share the rollout timeline by Friday.")]),
  U("u2", "[sample] And who is checking the scripts?"),
  A("a2", "[sample] Nobody took it yet. Omar asked for the list of scripts that call the old endpoint [3]; it's an open next step in the summary [4].", [C(3, "transcript", NOTE, JOB, 31, "[sample] Omar: I still need the list of scripts that call the old endpoint."), C(4, "summary", NOTE, null, null, "[sample] Immediate next steps")]),
];
const THREADS = [
  { id: "c1", note_id: NOTE, folder_id: null, title: "[sample] Rollout timeline", updated_at: ago(10), message_count: 4 },
  { id: "c2", note_id: NOTE, folder_id: null, title: "[sample] Retention numbers", updated_at: ago(240), message_count: 2 },
  { id: "c3", note_id: NOTE, folder_id: null, title: "[sample] Who checks the scripts?", updated_at: ago(1500), message_count: 6 },
];
const NOTE_STATES = [
  { id: "thread", lab: "Thread, follow-ups, saved chats ▾, + New chat, composer", c: chat("c1", THREADS[0].title, THREAD) },
  { id: "notfound", lab: "“I couldn't find that in this note”", c: chat("c1", "[sample] Budget", [U("u1", "[sample] Did anyone mention the budget?"), A("a1", "[sample] I couldn't find that in this note — neither your notes nor the transcript talk about a budget.")]) },
  { id: "running", lab: "Answering a follow-up", c: chat("c1", THREADS[0].title, [...THREAD, U("u3", "[sample] Summarise what Omar said."), A("a3", "", [], { status: "running" })]) },
  { id: "threads", lab: "Saved chats on this note", c: chat("c1", THREADS[0].title, THREAD), open: true },
  { id: "cloud", lab: "Cloud text model — the privacy line", c: chat("c1", THREADS[0].title, THREAD), tm: { source: "cloud", cloud_allowed: true } },
];
const WS = [
  U("w1", "[sample] What did we decide about the launch date?"),
  A("w2", "[sample] The launch moved to 24 Nov so QA gets one more week [1]. For the new console the dates are still open — Sara shares the rollout timeline by Friday [2].", [C(1, "notes", AR_NOTE, null, null, "[sample] تأجيل الإطلاق إلى ٢٤ نوفمبر…"), C(2, "transcript", STAND, "01JMOCKCALL", 36, "[sample] Sara: I'll share the rollout timeline by Friday.")]),
  U("w3", "[sample] Who owns the pricing page?"),
  A("w4", "[sample] Sara — she updates the pricing page before Thursday [3].", [C(3, "summary", AR_NOTE, null, null, "[sample] next steps")]),
];
const WS_STATES = [
  { id: "all", lab: "All notes", c: chat("w", "[sample] Launch date", WS, { note_id: null }) },
  { id: "notfound", lab: "“I couldn't find that in your notes”", c: chat("w", "[sample] Office move", [U("w1", "[sample] Did anyone mention the office move?"), A("w2", "[sample] I couldn't find that in your notes. I looked through All notes (6 notes), every folder — notes, summaries and transcripts.")], { note_id: null }) },
  { id: "folder", lab: "Scope = the selected folder (Meetings)", c: chat("w", "[sample] Launch date", WS, { note_id: null, folder_id: "meetings" }), folder: "meetings" },
  { id: "cloud", lab: "Cloud text model — the privacy line", c: chat("w", "[sample] Launch date", WS, { note_id: null }), tm: { source: "cloud", cloud_allowed: true } },
];
const SUM = {
  lang: "auto", status: "done", stale: false, stale_reasons: [], inputs: { notes: true, marks: 2, parts: 1, audio_sec: 1080 }, progress: null, error: null, ...meta, created_at: ago(90),
  purpose: "[sample] Weekly standup to agree the console rollout order and check for blockers.",
  subjects: ["[sample] Deployment timeline for the new console", "[sample] Keeping the API OpenAI-compatible", "[sample] Audio retention", "[sample] Worker stability on the GPU"],
  outcomes: ["[sample] The API stays OpenAI-compatible, so existing scripts keep working", "[sample] Audio is kept 7 days; transcripts are kept", "[sample] No blockers raised"],
  next_steps: [{ text: "[sample] Share the rollout timeline for the new console by Friday", owner: "Sara", t: 3, job_id: JOB }, { text: "[sample] Check which scripts still call the old endpoint", owner: null, t: 9, job_id: JOB }, { text: "[sample] Send last week's retention numbers to the team", owner: null, t: null, job_id: null }],
  discussion: [{ text: "[sample] The timeline for the new console comes first", t: 3, job_id: JOB }, { text: "[sample] Keeping the API compatible avoids breaking scripts", t: 9, job_id: JOB }, { text: "[sample] The worker is stable on the GPU", t: 27, job_id: JOB }],
};
const TM = (o) => ({ source: "lmstudio", model: "sample-7b-instruct", provider_id: null, cloud_allowed: false, ready: true, reason: null, sources: [], ...o });

async function guard(ctx, o) {
  let notes = null;
  await ctx.route("**/*", async (r) => {
    const req = r.request();
    const u = new URL(req.url());
    const json = (b, status = 200) => r.fulfill({ status, contentType: "application/json", body: JSON.stringify(b) });
    if (/\/api\/providers\/[^/]+\/(models|test)/.test(u.pathname)) return json({ models: [], fetched_at: new Date().toISOString(), source: "cache" });
    if (u.pathname === "/api/events") return r.abort();
    if (u.pathname === "/api/notes/search" && req.method() === "POST" && o.search) {
      // [sample] hits on the mock's own notes (fetched once, so the rows carry their real chips)
      notes ??= (await (await fetch(`${APP}/api/notes?limit=100`)).json()).items;
      const n = (id) => notes.find((x) => x.id === id);
      return json({ next_cursor: null, items: [
        { note: n(STAND), hits: [
          { kind: "body", snippet: "[sample] Sara owns the rollout <mark>timeline</mark> — wants dates by Friday.", job_id: null, t: null },
          { kind: "transcript", snippet: "[sample] First item is the deployment <mark>timeline</mark> for the new console.", job_id: "01JMOCKCONV", t: 3 },
          { kind: "summary", snippet: "[sample] Sara: share the rollout <mark>timeline</mark> for the new console by Friday.", job_id: null, t: null },
        ] },
        { note: n(NOTE), hits: [{ kind: "transcript", snippet: "[sample] …so the <mark>timeline</mark> is two phases, first draft on the second of December.", job_id: JOB, t: 761 }] },
        { note: n(AR_NOTE), hits: [{ kind: "title", snippet: "ملاحظات المشروع [sample]", job_id: null, t: null }, { kind: "body", snippet: "[sample] نقاط للمراجعة قبل <mark>timeline</mark> يوم الأحد.", job_id: null, t: null }] },
      ].filter((g) => g.note) });
    }
    if (!["GET", "HEAD", "OPTIONS"].includes(req.method())) return r.abort();
    if (u.pathname === "/api/textmodel") return json(TM(o.tm));
    if (/^\/api\/notes\/[^/]+\/summary$/.test(u.pathname)) return u.searchParams.get("lang") === "en" ? json({ code: "no_summary" }, 404) : json(SUM);
    if (o.c && u.pathname === "/api/notes/chats") return json(o.threads || [{ ...o.c, messages: undefined }]);
    if (o.c && /^\/api\/notes\/chats\/[^/]+$/.test(u.pathname)) return json(o.c);
    return r.fallback();
  });
}

async function shoot(_b, o, vp, theme, act) {
  // a fresh browser per shot: 2560×1440 @2× in one long-lived browser crashed in a busy Docker VM
  const b = await chromium.launch({ args: ["--disable-dev-shm-usage"] });
  const ctx = await b.newContext({ viewport: VP[vp], deviceScaleFactor: 2, colorScheme: theme });
  await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch {} }, theme);
  await guard(ctx, o);
  const p = await ctx.newPage();
  p.on("pageerror", (e) => console.log("  pageerror:", String(e.message).slice(0, 200)));
  await p.goto(`${APP}/${o.hash}`, { waitUntil: "load", timeout: 90000 });
  await p.waitForTimeout(3500);
  if (act) await act(p);
  await p.waitForTimeout(800);
  const overflow = await p.evaluate(() => document.documentElement.scrollWidth - innerWidth);
  const buf = o.card && vp === "desktop" ? await p.locator(o.card).first().screenshot() : await p.screenshot({ fullPage: vp === "phone" && !o.sheet });
  await b.close();
  return { buf, overflow };
}

const img = (buf, w) => `<img style="display:block;border:1px solid #334155;width:${w}px" src="data:image/png;base64,${buf.toString("base64")}">`;
const ref = (name, w) => {
  const f = path.join(REF, name);
  return `<h2>APPROVED · ${name}</h2>${fs.existsSync(f) ? img(fs.readFileSync(f), w) : "<p>missing ref</p>"}`;
};
async function sheet(b, file, title, parts, width) {
  const ctx = await b.newContext({ viewport: { width, height: 800 }, deviceScaleFactor: 2 });
  const p = await ctx.newPage();
  await p.setContent(`<body style="margin:0;padding:16px;background:#0f172a;color:#fff;font:600 20px system-ui"><h1 style="font-size:24px;margin:0 0 10px">${title}</h1>${parts.join("")}</body>`);
  await p.screenshot({ path: path.join(OUT, file), fullPage: true });
  console.log("wrote", file);
  await ctx.close();
}
const openChat = async (p) => p.getByRole("button", { name: "Chat", exact: true }).first().click();

(async () => {
  const b = await chromium.launch({ args: ["--disable-dev-shm-usage"] });
  for (const theme of THEMES) for (const vp of VPS) {
    const ph = vp === "phone";
    const W = ph ? 1000 : 2600, shotW = ph ? 390 : 2560, refW = ph ? 960 : W - 40;
    const noteHash = `#/job/${JOB}?tab=summary&from=notes`;
    const scrollChat = async (p) => { if (ph) await p.locator(".nch").first().scrollIntoViewIfNeeded(); };
    // 1 · 79-16a chat about this note
    const a = await shoot(b, { ...NOTE_STATES[0], hash: noteHash, threads: THREADS }, vp, theme, scrollChat);
    await sheet(b, `p9-f4-16a-note-chat-${vp}-${theme}.png`, `P9 F4 built · Chat about this note vs approved 79-16a · ${vp} · ${theme} · [sample]`, [
      ref(`p79-16a-chat-this-note-${ph ? "zoom-phone" : "zoom-desktop"}-${theme}.png`, refW),
      `<h2>BUILT · ${noteHash} · overflow ${a.overflow} px</h2>${img(a.buf, shotW)}`,
    ], W);
    const cells = [];
    for (const st of NOTE_STATES) {
      const s = await shoot(b, { ...st, hash: noteHash, threads: st.open ? THREADS : undefined, card: "main .card.job" }, vp, theme, async (p) => {
        await scrollChat(p);
        if (st.open) await p.getByRole("button", { name: /Chats ·/ }).click();
      });
      cells.push(`<div><h2>BUILT · ${st.lab} · overflow ${s.overflow} px</h2>${img(s.buf, ph ? 390 : 1240)}</div>`);
    }
    await sheet(b, `p9-f4-16aS-states-${vp}-${theme}.png`, `P9 F4 built · note chat states vs approved 79-16aS · ${vp} · ${theme}`, [
      ref(`p79-16aS-states-${vp}-${theme}.png`, refW), `<div style="display:grid;grid-template-columns:repeat(2, max-content);gap:16px">${cells.join("")}</div>`,
    ], W);
    // 2 · 79-16b chat with your notes (wide pane / phone sheet)
    const wb = await shoot(b, { ...WS_STATES[0], hash: "#/notes", sheet: ph }, vp, theme, openChat);
    await sheet(b, `p9-f4-16b-notes-chat-${vp}-${theme}.png`, `P9 F4 built · Chat with your notes vs approved 79-16b · ${vp} · ${theme} · [sample]`, [
      ref(`p79-16b-chat-all-notes-${ph ? "zoom-phone" : "zoom-desktop"}-${theme}.png`, refW),
      `<h2>BUILT · #/notes → Chat · overflow ${wb.overflow} px</h2>${img(wb.buf, shotW)}`,
    ], W);
    const wc = [];
    for (const st of WS_STATES.slice(1)) {
      const s = await shoot(b, { ...st, hash: st.folder ? `#/notes?folder=${st.folder}` : "#/notes", sheet: ph }, vp, theme, openChat);
      wc.push(`<div><h2>BUILT · ${st.lab} · overflow ${s.overflow} px</h2>${img(s.buf, ph ? 390 : 1240)}</div>`);
    }
    await sheet(b, `p9-f4-16bS-states-${vp}-${theme}.png`, `P9 F4 built · Notes chat states vs approved 79-16bS · ${vp} · ${theme}`, [
      ref(`p79-16bS-states-${vp}-${theme}.png`, refW), `<div style="display:grid;grid-template-columns:repeat(2, max-content);gap:16px">${wc.join("")}</div>`,
    ], W);
    // 3 · 79-9 search
    const s9 = await shoot(b, { hash: "#/notes", search: true }, vp, theme, async (p) => {
      await p.getByRole("searchbox", { name: "Search notes and what was said" }).fill("timeline");
    });
    await sheet(b, `p9-f4-9-search-${vp}-${theme}.png`, `P9 F4 built · Notes search vs approved 79-9 · ${vp} · ${theme} · [sample]`, [
      ref(`p79-9-notes-search-${ph ? "zoom-phone" : "zoom-desktop"}-${theme}.png`, refW),
      `<h2>BUILT · #/notes · “timeline” · overflow ${s9.overflow} px</h2>${img(s9.buf, shotW)}`,
    ], W);
  }
  await b.close();
})();
