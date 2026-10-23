/**
 * #41 Semantic search (P3.8 · S7) — injected prototype for the REAL console, on top of #35.
 *
 *   window.__M = {
 *     on:      false | true          // "Search by meaning" switch (default off)
 *     index:   "ready" | "building" | "none" | "error"
 *     drawer:  false | true          // the Local index panel expanded
 *     data:    "mixed" | "wordonly" | "none"
 *     q:       "…"                   // override the query
 *   }
 *
 * Load order: 35-search.js first (it draws the Search page), then this file mutates it.
 * Nothing is written to the app: no API call, no job created, no settings saved, no index built.
 * Every result and every index number is SAMPLE DATA — the semantic index does not exist yet.
 */
(() => {
  const M = Object.assign({ on: false, index: "ready", drawer: false, data: "mixed", q: null, bare: false }, window.__M || {});
  const icon = (id, cls) => `<svg class="i${cls ? " " + cls : ""}" aria-hidden="true"><use href="#i-${id}"/></svg>`;
  const DOC = `<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M5 3h9l5 5v13H5z"/><path d="M14 3v5h5"/></svg>`;
  const CHEV = `<svg class="i chev" viewBox="0 0 24 24" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>`;
  const SPARK = `<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3v3M12 18v3M3 12h3M18 12h3M5.6 5.6l2.1 2.1M16.3 16.3l2.1 2.1M18.4 5.6l-2.1 2.1M7.7 16.3l-2.1 2.1"/><circle cx="12" cy="12" r="3"/></svg>`;

  // ---------------------------------------------------------------- CSS (shipped tokens only + one new pair)
  const CSS = `
/* ===== change 41: search by meaning (proposed) ===== */
#p-search { --sem: var(--violet); --sem-soft: #f4f0ff; --sem-border: #ded2fb; }
[data-theme=dark] #p-search { --sem-soft: #221a38; --sem-border: #3a2c5e; }

/* 41a — the mode switch, next to the word search */
.sbar { align-items: center; }
.sbar .mean { display: inline-flex; align-items: center; gap: 8px; flex: none; margin-left: 14px;
  font-size: 12px; font-weight: 600; color: var(--text-2); white-space: nowrap; cursor: pointer; }
.sbar .mean .sw2 { margin: 0; }
.snote { display: flex; align-items: center; gap: 6px; padding: 0 13px 10px; font-size: 11.5px; color: var(--faint); }
.snote svg.i { width: 12px; height: 12px; color: var(--sem); }

/* 41b — why a line is in the list (only when both kinds are present) */
.snips.mixed .snip { grid-template-columns: 66px 54px minmax(0, 1fr); }
.snips.mixed .mk { grid-column: 1; grid-row: 1; }
.snips.mixed .tchip { grid-column: 2; grid-row: 1; }
.snips.mixed .stxt { grid-column: 3; grid-row: 1; }
.mk { justify-self: start; display: inline-flex; align-items: center; height: 19px; padding: 0 7px;
  border-radius: var(--r-chip); font-size: 11px; font-weight: 600; letter-spacing: .01em; white-space: nowrap; }
.mk.word { color: var(--primary); background: var(--primary-soft); border: 1px solid var(--primary-soft-border); }
.mk.sem { color: var(--sem); background: var(--sem-soft); border: 1px solid var(--sem-border); }

/* 41c — the local index strip + its drawer */
.idxbox { border-top: 1px solid var(--border); }
.idx { display: flex; align-items: center; gap: 8px; padding: 7px 13px 7px; font-size: 11.5px; color: var(--faint);
  position: relative; overflow: hidden; }
.idx .dot { width: 6px; height: 6px; }
.idx .dot.ok { color: var(--green); }
.idx .dot.busy { color: var(--primary); }
.idx .dot.bad { color: var(--red); }
.idx b { color: var(--text-2); font-weight: 600; }
.idx .iright { margin-left: auto; color: var(--faint); white-space: nowrap; }
.idx.err { color: var(--red); }
.idx .idx-more { display: inline-flex; align-items: center; gap: 4px; margin-left: 6px; border: 0; background: none;
  color: var(--primary); font-size: 11.5px; font-weight: 600; padding: 3px 5px; border-radius: var(--r-chip); cursor: pointer; }
.idx .idx-more svg.i { width: 11px; height: 11px; }
.idx .idx-more:hover { background: var(--primary-soft); }
.idx .idx-more[aria-expanded=true] svg.i { transform: rotate(180deg); }
.pbar { position: absolute; left: 0; right: 0; bottom: 0; height: 2px; background: var(--inset); }
.pbar i { display: block; height: 100%; background: var(--primary); }
.idxpanel { padding: 2px 13px 11px; background: var(--inset); border-top: 1px solid var(--border); }
.idxpanel .row { display: grid; grid-template-columns: 84px minmax(0, 1fr); gap: 10px; padding: 3px 0; font-size: 11.5px; }
.idxpanel .row span { color: var(--faint); }
.idxpanel .row b { color: var(--text-2); font-weight: 500; }
.idxpanel .priv { margin: 7px 0 9px; font-size: 11.5px; line-height: 1.5; color: var(--muted); }
.idxpanel .acts { display: flex; gap: 8px; }
.idxpanel .btn.danger { color: var(--red); border-color: color-mix(in srgb, var(--red) 45%, var(--btn-border)); }

/* 41d — "no index yet" callout, above whatever word results exist */
.sneed { padding: 24px 24px 26px; text-align: center; border-bottom: 1px solid var(--border); }
.sneed .ic { width: 34px; height: 34px; margin: 0 auto 10px; border-radius: 50%; background: var(--sem-soft);
  border: 1px solid var(--sem-border); display: grid; place-items: center; color: var(--sem); }
.sneed .ic svg.i { width: 16px; height: 16px; }
.sneed h3 { margin: 0 0 5px; font-size: 14px; font-weight: 600; color: var(--text); }
.sneed p { margin: 0 auto; max-width: 52ch; font-size: 12.5px; line-height: 1.6; color: var(--muted); }
.sneed .acts { display: flex; gap: 8px; justify-content: center; margin: 12px 0 0; }
.sneed .hint2 { margin-top: 9px; font-size: 11.5px; color: var(--faint); }
.sneed .btn.primary { background: var(--primary); border-color: var(--primary); color: var(--on-primary); box-shadow: var(--btn-primary-shadow); }

@media (max-width: 700px) {
  .sbar { flex-wrap: wrap; }
  .sbar .mean { margin: 11px 0 0; width: 100%; justify-content: space-between; min-height: 32px; }
  .snote { padding: 0 14px 11px; }
  .idx { padding: 8px 14px; flex-wrap: wrap; row-gap: 3px; }
  .idx .ihint { display: none; } /* the panel carries the exact time; Retry/Stop stay */
  .idxpanel { padding: 4px 14px 12px; }
  .idxpanel .row { grid-template-columns: 74px minmax(0, 1fr); }
  .idxpanel .acts { flex-wrap: wrap; }
  /* a 3-column grid leaves ~150 px of text at 390: the badge moves up beside the timestamp and the
     snippet gets the full card width */
  .snips.mixed .snip { grid-template-columns: 50px minmax(0, 1fr); padding: 7px 4px 8px; min-height: 44px; }
  .snips.mixed .tchip { grid-column: 1; grid-row: 1; }
  .snips.mixed .mk { grid-column: 2; grid-row: 1; }
  .snips.mixed .stxt { grid-column: 1 / -1; grid-row: 2; margin-top: 4px; }
  .sneed { padding: 22px 18px 24px; }
  .sneed .acts { flex-direction: column-reverse; }
  .sneed .acts .btn { width: 100%; height: 40px; }
}
`;
  const st = document.createElement("style");
  st.id = "c41";
  st.textContent = CSS;
  document.head.appendChild(st);

  // ---------------------------------------------------------------- SAMPLE results (semantic index does not exist)
  const Q = M.q || "when will we start hiring";
  const GROUPS = [
    {
      file: "Weekly sync.m4a", id: "j1", n: 4,
      meta: "26 Oct · 14:02 · whisper-large-v3 · Arabic · 26:14",
      hits: [
        { t: "13:32", k: "word", text: "The budget for Q4 is approved, so we can start <mark>hiring</mark> next month." },
        { t: "22:40", k: "sem", text: "We agreed to open two backend roles once finance signs off." },
        { t: "09:15", k: "sem", text: "…لسه مستنيين موافقة المالية قبل ما نبدأ نوظف…", ar: true },
      ],
    },
    {
      file: "Hiring plan · 18 Oct.m4a", id: "j2", n: 3,
      meta: "18 Oct · 11:20 · whisper-large-v3-turbo · English · 41:07",
      hits: [
        { t: "04:10", k: "sem", text: "Recruiting stays paused until the new headcount is signed." },
        { t: "11:52", k: "sem", text: "The first interviews would be in November if the paperwork clears." },
      ],
    },
    {
      file: "Standup · 20 Oct.m4a", id: "j3", n: 2,
      meta: "20 Oct · 10:05 · whisper-large-v3-turbo · English · 06:31",
      hits: [
        { t: "00:48", k: "word", text: "No <mark>hiring</mark> news today, still waiting on finance." },
        { t: "03:12", k: "sem", text: "We can't post the job until the req is approved." },
      ],
    },
  ];
  const SEM_N = GROUPS.reduce((a, g) => a + g.hits.filter((h) => h.k === "sem").length, 0);
  const esc = (s) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  const raw = (s) => s.replace(/<mark>/g, "\u0001").replace(/<\/mark>/g, "\u0002");
  const safe = (s) => esc(raw(s)).replace(/\u0001/g, "<mark>").replace(/\u0002/g, "</mark>");

  function groupHTML(g, mixed) {
    const hits = g.hits;
    return `<article class="sg">
      <div class="sg-h">
        <a class="sg-f" href="#/job/${g.id}">${DOC}<span dir="auto">${esc(g.file)}</span></a>
        <span class="sg-n">${g.n} ${g.n === 1 ? "match" : "matches"}</span>
        <span class="sg-m">${esc(g.meta)}</span>
      </div>
      <div class="snips${mixed ? " mixed" : ""}">
        ${hits
          .map(
            (h) => `<a class="snip" href="#/job/${g.id}?t=${encodeURIComponent(h.t)}"
            aria-label="Open ${esc(g.file)} at ${h.t}${mixed ? (h.k === "sem" ? ", found by meaning" : ", word match") : ""}">
          ${mixed ? `<span class="mk ${h.k === "sem" ? "sem" : "word"}"${h.k === "sem" ? ' title="Found by meaning — no words in common with your search"' : ' title="Contains your words"'}>${h.k === "sem" ? "meaning" : "word"}</span>` : ""}
          <span class="tchip">${h.t}</span>
          <span class="stxt"${h.ar ? ' lang="ar" dir="auto"' : ' dir="auto"'}>${safe(h.text)}</span>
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

  const RES = { ready: "Local index", building: "Building index", none: "", error: "" };

  function stripHTML() {
    if (M.index === "ready") {
      return `<div class="idxbox">
        <div class="idx">
          <span class="dot ok"></span>
          <span><b>${RES.ready}</b> · 300 recordings · 14 MB</span>
          <span class="iright ihint">built 2 h ago</span>
          <button type="button" class="idx-more" aria-expanded="${M.drawer}">Details ${CHEV}</button>
        </div>
        ${
          M.drawer
            ? `<div class="idxpanel">
          <div class="row"><span>Built</span><b>26 Oct 12:04 · 2 h ago</b></div>
          <div class="row"><span>Indexed</span><b>300 recordings · 1,284 paragraphs</b></div>
          <div class="row"><span>Size</span><b>14 MB</b></div>
          <div class="row"><span>Model</span><b>local multilingual · 118 MB on disk</b></div>
          <p class="priv">Nothing leaves this machine — the text is embedded here and the vectors stay in the local database.</p>
          <div class="acts"><button type="button" class="btn sm">Rebuild index</button><button type="button" class="btn sm danger">Delete index</button></div>
        </div>`
            : ""
        }
      </div>`;
    }
    if (M.index === "building") {
      return `<div class="idxbox">
        <div class="idx">
          <span class="dot busy"></span>
          <span><b>Building index</b> · 41% · 120 of 300 recordings</span>
          <span class="iright ihint">about 2 min left</span>
          <button type="button" class="idx-more">Stop</button>
          <span class="pbar"><i style="width:41%"></i></span>
        </div>
      </div>`;
    }
    if (M.index === "error") {
      return `<div class="idxbox">
        <div class="idx err">
          <span class="dot bad"></span>
          <span>Couldn't build the index — the database is out of space.</span>
          <span class="iright"><button type="button" class="idx-more">Retry</button></span>
        </div>
      </div>`;
    }
    return "";
  }

  const offLike = () => M.bare || !M.on; /* the mode is off: nothing meaning-related may show */
  const onlyWord = () => offLike() || M.index === "none" || M.index === "building" || M.index === "error" || M.data === "wordonly";
  const wordGroups = () =>
    GROUPS.map((g) => ({ ...g, hits: g.hits.filter((h) => h.k === "word") }))
      .filter((g) => g.hits.length)
      .map((g) => ({ ...g, n: g.hits.length }));

  function metaHTML() {
    if (M.data === "none") return "";
    const word = onlyWord();
    const total = word ? wordGroups().reduce((a, g) => a + g.n, 0) : 9;
    const recs = word ? wordGroups().length : GROUPS.length;
    let right = offLike() ? "newest first" : "best match first";
    let extra = "";
    if (offLike()) { /* #35 baseline / switch off: no meaning layer at all */ }
    else if (M.index === "none") right = "word matches only";
    else if (M.index === "building") right = "word matches only for now";
    else if (M.index === "error") right = "word matches only";
    else if (M.data === "wordonly") right = "no meaning matches";
    else extra = ` · <b>${SEM_N}</b> by meaning`;
    return `<div class="smeta" aria-live="polite"><b>${total}</b> results in <b>${recs}</b> recordings${extra}<span class="right">${right}</span></div>`;
  }

  function needHTML() {
    return `<div class="sneed">
      <div class="ic">${SPARK}</div>
      <h3>Search by meaning needs a local index</h3>
      <p>It reads your transcripts once and stores a small vector for each paragraph — 300 recordings, about 4 minutes, 14 MB.</p>
      <div class="acts"><button type="button" class="btn primary">Build index</button><button type="button" class="btn">Turn off</button></div>
      <p class="hint2">Nothing leaves this machine.</p>
    </div>`;
  }

  function resultsHTML() {
    if (M.data === "none") {
      return `<div class="sempty">
        <div class="ic">${icon("search")}</div>
        <h3>No matches for <q>${esc(Q)}</q></h3>
        <p>No line has these words, and nothing in the index was close in meaning.</p>
        <p class="hint2">Try a shorter phrase, the way you would say it out loud. Lines hidden as Whisper filler are not searched.</p>
      </div>`;
    }
    const mixed = !offLike() && M.index === "ready" && M.data === "mixed";
    const groups = onlyWord() ? wordGroups() : GROUPS;
    return (M.index === "none" ? needHTML() : "") + groups.map((g) => groupHTML(g, mixed)).join("");
  }

  // ---------------------------------------------------------------- mount on top of #35
  function mount() {
    const page = document.getElementById("p-search");
    if (!page) return false;
    if (page.dataset.c41) return true;
    page.dataset.c41 = "1";

    const sbar = page.querySelector(".sbar");
    const filt = page.querySelector(".sfilt");
    if (!sbar || !filt) return false;

    if (M.bare) {
      /* the #35 baseline, same query + data, no meaning layer */
      const smeta0 = page.querySelector(".smeta");
      const sres0 = page.querySelector(".sres");
      if (smeta0) smeta0.outerHTML = metaHTML();
      if (sres0) sres0.innerHTML = resultsHTML();
      window.__M41_APPLIED = true;
      return true;
    }

    // 41a — the switch, right of the word field
    const sw = document.createElement("label");
    sw.className = "mean";
    sw.title = "Finds lines with the same meaning, not just the same words. Runs on this machine.";
    sw.innerHTML = `<span class="sw-lab">Search by meaning</span><span class="sw2"><input type="checkbox"${M.on ? " checked" : ""} role="switch" aria-label="Search by meaning"${M.on ? ' aria-describedby="snote41"' : ""}><i></i></span>`;
    sbar.appendChild(sw);

    if (M.on) {
      // 41a — one-line explanation while the mode is on
      const note = document.createElement("div");
      note.className = "snote";
      note.id = "snote41";
      note.innerHTML = `${SPARK}<span>Finds the same meaning, not just the same words — runs on this machine.</span>`;
      sbar.after(note);

      // 41c — index strip (ready / building / error); "none" has no strip
      if (M.index !== "none") {
        const box = document.createElement("div");
        box.innerHTML = stripHTML();
        filt.after(box.firstElementChild);
      }
    }

    // 41b/41d — the count line and the results
    const smeta = page.querySelector(".smeta");
    const sres = page.querySelector(".sres");
    if (smeta) smeta.outerHTML = metaHTML() || '<div class="smeta" hidden></div>';
    if (sres) sres.innerHTML = resultsHTML();

    // the footer pagination only makes sense with results
    const foot = page.querySelector(".tfoot");
    if (foot) foot.remove();

    window.__M41_APPLIED = true;
    return true;
  }

  if (!mount()) {
    let n = 0;
    const t = setInterval(() => {
      if (mount() || ++n > 40) clearInterval(t);
    }, 250);
  }
})();
