/**
 * #35 Search across transcripts — injected prototype for the REAL console.
 *
 *   window.__S = {
 *     entry:    "nav" | "history"    // Search page + nav item, or the alternative (Files | Words inside History)
 *     link:     false | true         // History header gets "Search transcripts" (change 35c)
 *     state:    "results" | "empty" | "loading" | "none" | "error"
 *     data:     "budget" | "arabic"  // which sample result set
 *     lang:     "all" | "ar" | "en"  // pressed language filter
 *     range:    "any" | "7d" | "30d" | "1y"
 *     filtered: false | true         // "Include filtered lines" switch
 *     more:     false | true         // footer "Showing 12 of 48 results" + Show more
 *     jump:     false | true         // job page: opened at ?t= (change 35d)
 *   }
 *
 * Nothing is written to the app: no API call, no job created, no settings saved.
 * Every result is SAMPLE DATA — the app has no jobs, and no real recording was transcribed
 * for this review. The page, shell, tokens and classes are the real ones.
 */
(() => {
  const S = Object.assign(
    { entry: "nav", link: false, state: "results", data: "budget", lang: "all", range: "any", filtered: false, more: false, jump: false, jumpOn: true },
    window.__S || {},
  );
  const icon = (id, cls) => `<svg class="i${cls ? " " + cls : ""}" aria-hidden="true"><use href="#i-${id}"/></svg>`;
  const DOC = `<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M5 3h9l5 5v13H5z"/><path d="M14 3v5h5"/></svg>`;
  const CHEV = `<svg class="i chev" viewBox="0 0 24 24" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>`;

  // ---------------------------------------------------------------- CSS (tokens are the shipped ones)
  const CSS = `
/* ===== change 35: search across transcripts (proposed) ===== */
#p-search { max-width: 1120px; width: 100%; margin: 0 auto; }
.srch { display: block; }
.sbar { padding: 11px 13px 9px; min-width: 0; display: flex; }
.sfield { display: flex; flex: 1 1 auto; align-items: center; gap: 8px; height: 38px; padding: 0 6px 0 11px;
  border: 1px solid var(--btn-border); border-radius: var(--r-ctl); background: var(--surface); min-width: 0; max-width: 640px; }
.sfield > svg.i { width: 15px; height: 15px; color: var(--faint); flex: none; }
.sfield input { flex: 1 1 auto; min-width: 0; border: 0; outline: 0; background: none; font-size: 14px; }
.sfield input::placeholder { color: var(--faint); }
.sfield:focus-within { border-color: var(--primary); box-shadow: 0 0 0 3px var(--primary-soft); }
.sfield .clr { width: 26px; height: 26px; }
.sfield .clr svg.i { width: 13px; height: 13px; }
.sfilt { display: flex; align-items: center; gap: 10px; padding: 0 13px 11px; flex-wrap: wrap; }
.sfilt .sel { height: 38px; padding: 0 30px 0 11px; background-position: calc(100% - 14px) 17px, calc(100% - 10px) 17px; }
.sw-lab { display: inline-flex; align-items: center; gap: 8px; font-size: 12px; font-weight: 600; color: var(--text-2); white-space: nowrap; }
.smeta { display: flex; align-items: center; gap: 8px; padding: 0 13px 10px;
  font-size: 12px; color: var(--muted); border-bottom: 1px solid var(--border); }
.smeta b { color: var(--text); font-weight: 600; }
.smeta .right { margin-left: auto; color: var(--faint); white-space: nowrap; }
.sres { overflow: auto; max-height: calc(100vh - 300px); }
.sg { padding: 12px 13px 9px; }
.sg + .sg { border-top: 1px solid var(--border); }
.sg-h { display: flex; align-items: center; gap: 9px; min-width: 0; }
.sg-f { display: inline-flex; align-items: center; gap: 7px; min-width: 0; font-size: 13px; font-weight: 600; }
.sg-f svg.i { width: 14px; height: 14px; color: var(--faint); flex: none; }
.sg-f span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.sg-f:hover { color: var(--primary); }
.sg-n { flex: none; display: inline-flex; align-items: center; height: 19px; padding: 0 7px; border-radius: var(--r-chip);
  /* --muted on --inset is 4.48:1 in light (11 px needs 4.5); --faint is 4.86:1 there */
  background: var(--inset); border: 1px solid var(--border); color: var(--faint); font-size: 11px; font-weight: 600; }
.sg-m { margin-left: auto; font-size: 11.5px; color: var(--faint); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.snips { margin-top: 5px; display: flex; flex-direction: column; gap: 1px; }
.snip { display: grid; grid-template-columns: 54px minmax(0, 1fr); gap: 10px; align-items: start;
  padding: 6px 8px; border-radius: var(--r-ctl); }
.snip:hover { background: var(--inset); }
.snip:hover .tchip { color: var(--primary); border-color: var(--primary-soft-border); }
.tchip { justify-self: start; font-family: var(--mono); font-feature-settings: normal; font-size: 11.5px; font-weight: 500;
  line-height: 18px; padding: 1px 6px; border-radius: var(--r-chip); border: 1px solid var(--border); background: var(--surface); color: var(--muted); }
.stxt { font-size: 13px; line-height: 1.55; color: var(--text-2); overflow-wrap: anywhere; max-width: 620px;
  display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
.stxt[lang=ar] { font-family: var(--arabic); font-size: 13.5px; line-height: 1.75; }
.stxt .ell { color: var(--faint); }
mark { background: var(--primary-soft); color: var(--primary); font-weight: 600; border-radius: 3px; padding: 0 2px; }
.sg-more { margin: 3px 0 0 62px; display: inline-flex; align-items: center; gap: 5px; border: 0; background: none;
  color: var(--primary); font-size: 12px; font-weight: 600; padding: 4px 6px; border-radius: var(--r-chip); cursor: pointer; }
.sg-more svg.i { width: 12px; height: 12px; }
.sg-more:hover { background: var(--primary-soft); }
.sempty { padding: 46px 24px 52px; text-align: center; }
.sempty .ic { width: 38px; height: 38px; margin: 0 auto 12px; border-radius: 50%; background: var(--inset);
  border: 1px solid var(--border); display: grid; place-items: center; color: var(--faint); }
.sempty .ic svg.i { width: 17px; height: 17px; }
.sempty h3 { margin: 0 0 5px; font-size: 14.5px; font-weight: 600; color: var(--text); }
.sempty p { margin: 0 auto; max-width: 46ch; font-size: 12.5px; line-height: 1.6; color: var(--muted); }
.sempty p + p { margin-top: 6px; }
.sempty q { color: var(--text); font-weight: 600; quotes: "“" "”"; overflow-wrap: anywhere; }
.sempty .hint2 { font-size: 12px; color: var(--faint); }
.sload { padding: 14px 13px 8px; }
.skg { padding: 10px 0 12px; }
.skg + .skg { border-top: 1px solid var(--border); }
.skel.skh { height: 12px; border-radius: 4px; margin: 0 0 9px; }
.skrow { display: grid; grid-template-columns: 54px minmax(0, 1fr); gap: 10px; align-items: center; padding: 5px 0; }
.skrow .skel { height: 11px; border-radius: 4px; margin: 0; }
.serr { display: flex; align-items: center; gap: 10px; padding: 16px 13px; color: var(--red); font-size: 12.5px; }
.serr .btn { margin-left: auto; flex: none; }
.tfoot.on { border-top: 1px solid var(--border); }
/* 35d — jump state on a job */
.jumpnote { display: flex; align-items: center; gap: 8px; padding: 7px 13px; border-bottom: 1px solid var(--border);
  background: var(--primary-soft); font-size: 12px; color: var(--text-2); }
.jumpnote b { font-weight: 600; }
.jumpnote .iconbtn { width: 24px; height: 24px; margin-left: auto; }
.jumpnote .iconbtn svg.i { width: 12px; height: 12px; }
.segs li.jump { background: var(--primary-soft); box-shadow: inset 3px 0 0 var(--primary); }
.segs li.jump .ts { color: var(--primary); border-color: var(--primary-soft-border); }
@keyframes jflash { 0% { background: color-mix(in srgb, var(--primary) 24%, var(--surface)); } 100% { background: var(--primary-soft); } }
.segs li.jump { animation: jflash 1.4s ease-out 1; }
/* 35c — History entry */
.srchlink { display: inline-flex; align-items: center; gap: 6px; font-size: 12px; font-weight: 600; color: var(--primary); padding: 4px 2px; border-radius: 4px; }
.srchlink svg.i { width: 13px; height: 13px; }
.srchlink:hover { text-decoration: underline; }
/* phone */
@media (max-width: 700px) {
  /* five nav items must fit 390 px without a horizontal strip scroll (measured: 24 px over) */
  .mtabs { gap: 3px; padding: 8px 12px; }
  .mtabs a { padding: 0 11px; }
  .sbar { padding: 12px 14px 9px; }
  .sfield { height: 44px; padding: 0 6px 0 12px; }
  .sfield input { font-size: 16px; }
  .sfield .clr { width: 32px; height: 32px; }
  .sfilt { flex-wrap: wrap; padding: 0 14px 12px; gap: 8px; }
  .sfilt .seg { width: 100%; }
  .sfilt .seg button { flex: 1; height: 34px; }
  .sfilt .sel { flex: 1 1 110px; height: 40px; min-width: 0; background-position: calc(100% - 14px) 18px, calc(100% - 10px) 18px; }
  .sw-lab { font-size: 12px; }
  .smeta { padding: 0 14px 10px; font-size: 12.5px; }
  .smeta .right { display: none; }
  .sres { max-height: min(58vh, 560px); overflow: auto; }
  .sg { padding: 12px 14px 8px; }
  .sg-h { flex-wrap: wrap; row-gap: 3px; }
  .sg-f { font-size: 13.5px; max-width: 100%; }
  .sg-m { flex-basis: 100%; margin-left: 21px; white-space: normal; }
  .snip { grid-template-columns: 50px minmax(0, 1fr); padding: 7px 4px; min-height: 44px; }
  .stxt { font-size: 13.5px; }
  .stxt[lang=ar] { font-size: 15px; }
  .sg-more { margin-left: 58px; min-height: 40px; font-size: 13px; }
  .sempty { padding: 36px 18px 42px; }
  /* on a phone the Search tab is always one tap away, so History needs no extra link row */
  .srchlink { display: none; }
  .serr { flex-wrap: wrap; }
  .serr .btn { margin-left: 0; }
}
`;
  const st = document.createElement("style");
  st.id = "c35";
  st.textContent = CSS;
  document.head.appendChild(st);

  // ---------------------------------------------------------------- sample data (SAMPLE)
  const DATA = {
    budget: [
      {
        file: "Weekly sync.m4a", id: "j1", n: 12,
        meta: "26 Oct · 14:02 · whisper-large-v3 · Arabic · 26:14",
        hits: [
          { t: "02:14", text: "…ناقشنا الـ budget مع فريق المنتج ووافقنا على الرقم قبل الإطلاق…", ar: true },
          { t: "13:32", text: "The budget for Q4 is approved, so we can start hiring next month." },
          { t: "21:05", text: "So the remaining budget goes to the migration work, not the dashboard." },
        ],
      },
      {
        file: "Slack call with Omar · 22 Oct.m4a", id: "j2", n: 5,
        meta: "22 Oct · 09:41 · whisper-large-v3-turbo · Arabic · 12:08",
        hits: [
          { t: "04:12", text: "…الـ budget بتاع السيرفر خلص، محتاجين موافقة…", ar: true },
          { t: "09:58", text: "We still have budget left for the GPU box this quarter." },
        ],
      },
      {
        file: "Standup · 20 Oct.m4a", id: "j3", n: 3,
        meta: "20 Oct · 10:05 · whisper-large-v3-turbo · English · 06:31",
        hits: [
          { t: "00:48", text: "No budget news today, still waiting on finance." },
          { t: "03:12", text: "I moved the budget review to Thursday." },
        ],
      },
      {
        file: "NR2 — lecture.m4a", id: "j4", n: 2,
        meta: "19 Oct · 18:20 · whisper-large-v3 · Arabic · 1:02:44",
        hits: [{ t: "33:40", text: "…والميزانية هنا بمعنى الـ budget التشغيلي…", ar: true }],
      },
    ],
    arabic: [
      {
        file: "اجتماع الفريق · 21 Oct.m4a", id: "a1", n: 5,
        meta: "21 Oct · 11:30 · whisper-large-v3 · Arabic · 38:02",
        hits: [
          { t: "05:41", text: "…الميزانية المخصصة للسيرفر الجديد تكفي ثلاثة أشهر…", ar: true },
          { t: "18:20", text: "…راجعنا الميزانية مع المحاسب قبل الاجتماع…", ar: true },
          { t: "31:04", text: "…والميزانية دي لازم تتوثق في المحضر…", ar: true },
        ],
      },
      {
        file: "Weekly sync.m4a", id: "a2", n: 3,
        meta: "26 Oct · 14:02 · whisper-large-v3 · Arabic · 26:14",
        hits: [{ t: "02:14", text: "…ناقشنا الميزانية مع فريق المنتج ووافقنا على الرقم…", ar: true }],
      },
      {
        file: "Slack call with Omar · 22 Oct.m4a", id: "a3", n: 1,
        meta: "22 Oct · 09:41 · whisper-large-v3-turbo · Arabic · 12:08",
        hits: [{ t: "09:58", text: "…الميزانية لسه فيها متسع للربع ده…", ar: true }],
      },
    ],
  };
  const Q = S.q !== undefined ? S.q : S.data === "arabic" ? "الميزانية" : "budget";
  const GROUPS = DATA[S.data] || DATA.budget;
  const counts = S.filtered
    ? { results: S.data === "arabic" ? 12 : 26, recs: S.data === "arabic" ? 3 : 4, total: 52 }
    : { results: S.data === "arabic" ? 9 : 22, recs: S.data === "arabic" ? 3 : 4, total: 48 };

  const esc = (s) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  /** Prefix highlight like FTS5: the query matches the start of a word. */
  function hl(text) {
    const t = esc(text);
    if (!Q) return t;
    const re = new RegExp("(" + Q.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") + ")", "gi");
    return t.replace(re, "<mark>$1</mark>");
  }
  const langAttr = (h) => (h.ar ? ' lang="ar" dir="auto"' : ' dir="auto"');

  function groupHTML(g) {
    const hits = g.hits;
    return `<article class="sg">
      <div class="sg-h">
        <a class="sg-f" href="#/job/${g.id}">${DOC}<span dir="auto">${esc(g.file)}</span></a>
        <span class="sg-n">${g.n} ${g.n === 1 ? "match" : "matches"}</span>
        <span class="sg-m">${esc(g.meta)}</span>
      </div>
      <div class="snips">
        ${hits
          .map(
            (h) => `<a class="snip" href="#/job/${g.id}?t=${encodeURIComponent(h.t)}" aria-label="Open ${esc(g.file)} at ${h.t}">
          <span class="tchip">${h.t}</span>
          <span class="stxt"${langAttr(h)}>${hl(h.text)}</span>
        </a>`,
          )
          .join("")}
      </div>
      ${
        g.n > hits.length
          ? `<button type="button" class="sg-more">Show ${g.n - hits.length} more in this recording ${CHEV}</button>`
          : ""
      }
    </article>`;
  }

  function resultsHTML() {
    if (S.state === "empty") {
      return `<div class="sempty">
        <div class="ic">${icon("search")}</div>
        <h3>Search every transcript</h3>
        <p>Words and names, Arabic or English. A result opens the recording at the moment it was said.</p>
        <p class="hint2">Every finished transcript is searched, even when its audio has been deleted.</p>
      </div>`;
    }
    if (S.state === "loading") {
      const row = (w) => `<div class="skrow"><div class="skel" style="width:44px;height:16px"></div><div class="skel" style="width:${w}"></div></div>`;
      return `<div class="sload" aria-busy="true">
        ${[[260, 62, 74, 68], [300, 58, 70], [220, 66, 52]]
          .map(
            ([h, ...rows]) => `<div class="skg">
          <div class="skel skh" style="width:${h}px"></div>
          ${rows.map((w) => row(w + "%")).join("")}
        </div>`,
          )
          .join("")}
      </div>`;
    }
    if (S.state === "none") {
      return `<div class="sempty">
        <div class="ic">${icon("search")}</div>
        <h3>No matches for <q>${esc(Q)}</q></h3>
        <p>Try a shorter word — search matches the start of words. Arabic and English are matched as written.</p>
        <p class="hint2">Lines hidden as Whisper filler are not searched${S.filtered ? "" : " — include them above"}.</p>
      </div>`;
    }
    if (S.state === "error") {
      return `<div class="serr" role="alert">${icon("alert")}<span>Couldn't search: the index is being rebuilt (2 of 4 recordings).</span><button type="button" class="btn sm">Retry</button></div>`;
    }
    return GROUPS.map(groupHTML).join("");
  }

  function metaHTML() {
    if (S.state === "empty") return "";
    if (S.state === "loading") return `<div class="smeta" aria-live="polite">Searching…</div>`;
    if (S.state === "none" || S.state === "error") return "";
    const c = counts;
    return `<div class="smeta" aria-live="polite"><b>${c.results}</b> results in <b>${c.recs}</b> recordings${
      S.filtered ? " · includes hidden filler lines" : ""
    }<span class="right">newest first</span></div>`;
  }

  const RANGES = [
    ["any", "Any time"],
    ["7d", "Last 7 days"],
    ["30d", "Last 30 days"],
    ["1y", "Last year"],
  ];
  function stopHTML() {
    return `<div class="sbar">
      <label class="sfield">
        ${icon("search")}
        <span class="sr">Search all transcripts</span>
        <input type="search" placeholder="Search all transcripts" value="${esc(Q)}">
        ${Q ? `<button type="button" class="iconbtn clr" aria-label="Clear search">${icon("x")}</button>` : ""}
      </label>
    </div>
    <div class="sfilt">
      <div class="seg" role="group" aria-label="Language">
        ${[["all", "All"], ["ar", "Arabic"], ["en", "English"]]
          .map(([v, l]) => `<button type="button" aria-pressed="${S.lang === v}">${l}</button>`)
          .join("")}
      </div>
      <select class="sel" aria-label="Date range">
        ${RANGES.map(([v, l]) => `<option value="${v}"${S.range === v ? " selected" : ""}>${l}</option>`).join("")}
      </select>
      <label class="sw-lab" title="Whisper filler lines that are hidden in the transcript">
        <span class="sw2"><input type="checkbox"${S.filtered ? " checked" : ""}><i></i></span>
        Include filtered lines
      </label>
    </div>`;
  }

  function searchPageHTML() {
    return `<section class="card srch" aria-label="Search transcripts">
      ${stopHTML()}
      ${metaHTML()}
      <div class="sres">${resultsHTML()}</div>
      ${
        S.more
          ? `<div class="tfoot on"><span>Showing ${counts.results} of ${counts.total} results</span><button type="button" class="btn sm">Show more results</button></div>`
          : ""
      }
    </section>`;
  }

  // ---------------------------------------------------------------- nav + title
  function addNav(steal = true) {
    const nav = document.querySelector(".side .nav");
    if (nav && !nav.querySelector('a[href="#/search"]')) {
      const a = document.createElement("a");
      a.href = "#/search";
      a.innerHTML = `${icon("search")}Search`;
      const sys = [...nav.querySelectorAll("a")].find((x) => x.textContent.trim() === "System");
      sys ? sys.before(a) : nav.appendChild(a);
      if (steal) {
        nav.querySelectorAll("a").forEach((x) => x.removeAttribute("aria-current"));
        a.setAttribute("aria-current", "page");
      }
    }
    const mt = document.querySelector(".mtabs");
    if (mt && !mt.querySelector('a[href="#/search"]')) {
      const a = document.createElement("a");
      a.href = "#/search";
      a.textContent = "Search";
      const sys = [...mt.querySelectorAll("a")].find((x) => x.textContent.trim() === "System");
      sys ? sys.before(a) : mt.appendChild(a);
      if (steal) {
        mt.querySelectorAll("a").forEach((x) => x.removeAttribute("aria-current"));
        a.setAttribute("aria-current", "page");
      }
    }
    const h1 = document.querySelector(".top h1");
    const crumb = document.querySelector(".top .crumb");
    if (h1) h1.textContent = "Search";
    if (crumb) crumb.textContent = "/ all transcripts";
  }

  // ---------------------------------------------------------------- History entry link (35c)
  function addHistoryLink() {
    const ch = document.querySelector("#p-history .ch");
    if (!ch) return console.log("!! 35: History header not found");
    if (ch.querySelector(".srchlink")) return;
    const a = document.createElement("a");
    a.className = "srchlink";
    a.href = "#/search";
    a.innerHTML = `${icon("search")}Search transcripts`;
    const btn = ch.querySelector(".btn");
    btn ? btn.before(a) : ch.appendChild(a);
  }

  // ---------------------------------------------------------------- mount
  if (S.jump) {
    mountJump();
  } else if (S.entry === "link") {
    /* History stays exactly as it is today, plus the entry link (change 35c) */
  } else if (S.entry === "navonly") {
    addNav(false); /* the Search tab/nav item only, the page is untouched */
  } else if (S.entry === "history") {
    mountHistoryInline();
  } else {
    addNav();
    const old = document.querySelector("main.page");
    if (!old) console.log("!! 35: page not found");
    else {
      old.style.display = "none";
      const page = document.createElement("main");
      page.className = "page";
      page.id = "p-search";
      page.innerHTML = searchPageHTML();
      old.after(page);
    }
  }
  if (S.link) addHistoryLink();

  /* React re-renders the nav and the History header whenever the job store ticks (SSE), which drops
     injected nodes. Re-apply them, cheaply and idempotently. */
  if (S.link || S.entry === "nav" || S.entry === "navonly" || S.entry === "history") {
    setInterval(() => {
      if (S.link) addHistoryLink();
      if (S.entry === "nav" || S.entry === "navonly") {
        addNav(S.entry === "nav");
        const old = document.querySelector("main.page:not(#p-search):not(#p-jump)");
        if (old) old.style.display = "none";
      }
    }, 600);
  }

  window.__S35_APPLIED = true;

  // ---------------------------------------------------------------- entry B: Files | Words inside History
  function mountHistoryInline() {
    const card = document.querySelector("#p-history .card");
    if (!card) return console.log("!! 35: History card not found");
    const tb = card.querySelector(".toolbar");
    const seg = document.createElement("div");
    seg.className = "seg";
    seg.setAttribute("role", "group");
    seg.setAttribute("aria-label", "Search in");
    seg.innerHTML = `<button type="button">Files</button><button type="button" aria-pressed="true">Words</button>`;
    tb.prepend(seg);
    const field = tb.querySelector(".field");
    if (field) field.querySelector("input").placeholder = "Search all transcripts";
    const tw = card.querySelector(".tw");
    const tf = card.querySelector(".tfoot");
    if (tw) tw.style.display = "none";
    if (tf) tf.style.display = "none";
    const meta = document.createElement("div");
    meta.className = "smeta";
    meta.style.gridColumn = "auto";
    meta.innerHTML = metaHTML().replace(/^<div class="smeta"[^>]*>|<\/div>$/g, "");
    tb.after(meta);
    const res = document.createElement("div");
    res.className = "sres";
    res.innerHTML = resultsHTML();
    meta.after(res);
  }

  // ---------------------------------------------------------------- 35d: job opened at ?t=
  function mountJump() {
    const old = document.querySelector("main.page");
    const segs = [
      { t: "12:41", text: "Okay so before we start, the migration branch is merged and the tests are green.", on: false },
      { t: "13:02", text: "The only thing left is the storage cleanup on the old volume.", on: false },
      { t: "13:32", text: "The budget for Q4 is approved, so we can start hiring next month.", on: true },
      { t: "13:58", text: "Good. And the dashboard tiles stay as they are until the numbers arrive.", on: false },
      { t: "14:21", text: "…بعد كده نراجع جدول الاجتماع الأسبوع القادم…", on: false, ar: true },
    ];
    const card = document.createElement("section");
    card.className = "card job done";
    card.setAttribute("aria-labelledby", "h-jump");
    card.innerHTML = `
      <div class="ch jh">
        <span class="fic"><svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M5 3h9l5 5v13H5z"/><path d="M14 3v5h5"/></svg></span>
        <div class="fname">
          <h2 class="fn" id="h-jump" title="Weekly sync.m4a">Weekly sync.m4a</h2>
          <small><span class="jst ok">✓ Done</span> · 26:14.7 · Arabic (ar) · 486 segments · whisper-large-v3 · on GPU worker</small>
        </div>
        <div class="right"><button type="button" class="btn sm">Upload another</button></div>
      </div>
      ${S.jumpOn ? `<div class="jumpnote">${icon("search")}<span>Opened at <b>13:32</b> · “<b>budget</b>”</span><button type="button" class="iconbtn" aria-label="Dismiss">${icon("x")}</button></div>` : ""}
      <ul class="segs">
        ${segs
          .map(
            (s) => `<li class="${s.on && S.jumpOn ? "on jump" : ""}"${s.on && S.jumpOn ? ' tabindex="-1"' : ""}>
          <button type="button" class="ts">${s.t}</button>
          <p${s.ar ? ' lang="ar" dir="auto"' : ' dir="auto"'}>${s.text}</p>
        </li>`,
          )
          .join("")}
      </ul>`;
    if (!old) return console.log("!! 35: page not found for jump");
    old.style.display = "none";
    const page = document.createElement("main");
    page.className = "page";
    page.id = "p-jump";
    page.style.maxWidth = "1000px";
    page.appendChild(card);
    old.after(page);
  }
})();
