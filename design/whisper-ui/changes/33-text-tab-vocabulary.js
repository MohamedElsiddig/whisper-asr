/**
 * Design proposal #33 — System gets a fifth tab "Text" with the Vocabulary card (P3.8 · S1).
 * NOT production code. Nothing is written to the app.
 *
 * Runs against the real console (System page, change-32 tabs already shipped) and adds:
 *   1. a fifth tab `Text` (last, or before Storage & access with order:"before-storage"),
 *   2. a `#stpanel-text` panel holding the Vocabulary card,
 *   3. two dashed placeholder cards for the later stages (changes 37/38) — layout only.
 *
 *   window.__V = { state, order, tab, filter }
 *
 *   state: "loaded"  (default, 412 / 550, nothing cut)
 *          "over"    (two terms past the budget → "2 terms won't fit", per-row "not sent")
 *          "empty"   (no terms yet)
 *          "import"  (paste panel open)
 *          "filtered"(filter pre-filled with "ال")
 *          "loading"
 *          "error"
 *          "menu"    (Export menu open)
 *   order: "last" (default) | "before-storage"
 *   tab:   "text" preselects the new tab after injecting
 *   filter: pre-fill the filter field
 *
 * ALL TERMS ARE SAMPLE DATA: the vocabulary backend does not exist yet.
 */
(() => {
  const O = Object.assign({ state: "loaded", order: "last", tab: null, filter: "" }, window.__V || {});
  const page = document.getElementById("p-system");
  if (!page || document.getElementById("stpanel-text")) return; // never inject twice
  const strip = page.querySelector(".sttabs");
  const lastPanel = document.getElementById("stpanel-storage");
  if (!strip || !lastPanel) return;

  const CAP = 550; // characters, ≈ 223 Whisper tokens (docs/plans/P38-PLAN.md)
  const SEP = ", ";

  // ------------------------------------------------------------------ sample data
  // [term, kind, lang, enabled] — kind and lang are optional hints (null renders nothing)
  const LIST = [
    ["Nawaf Al-Harbi", "person", "en", true],
    ["نواف بن سعد الحربي", "person", "ar", true],
    ["Abdulrahman Al-Mutairi", "person", "en", true],
    ["عبدالرحمن بن ناصر المطيري", "person", "ar", true],
    ["Maram Al-Otaibi", "person", "en", true],
    ["Qimam Platform", "product", "en", true],
    ["Tanfeeth Program", "product", "en", true],
    ["مصرف الراجحي", "org", "ar", true],
    ["Alinma Bank", "org", "en", true],
    ["SDAIA", "org", "en", true],
    ["الهيئة السعودية للبيانات والذكاء الاصطناعي", "org", "ar", true],
    ["مسرّعة الأعمال", "product", "ar", true],
    ["WhisperX", "product", "en", true],
    ["Stripe Connect", "product", "en", true],
    ["لوحة تحكم المنصة", "product", "ar", true],
    ["Hijri Calendar Integration", "product", "en", true],
    ["NEOM", "place", "en", true],
    ["تصاريح البناء", "product", "ar", true],
    ["Fasah", "product", "en", true],
    ["Absher", "product", "en", true],
    ["المركز الوطني للذكاء الاصطناعي", "org", "ar", true],
    ["الهيئة العامة للغذاء والدواء", "org", "ar", true],
    ["Riyadh Air", "org", "en", true],
    ["توكلنا", null, null, false],
    ["Hala", "person", "en", false],
  ];
  // The over-budget state appends three long entries so exactly two stay past 550.
  const OVER_EXTRA = [
    ["الجامعة الإسلامية بالمدينة المنورة", "org", "ar", true],
    ["مدينة الملك عبدالعزيز للعلوم والتقنية", "org", "ar", true],
    ["Abdulrahman Al-Mutairi Consulting", "org", "en", true],
    ["Saudi Data and AI Authority", "org", "en", true],
    ["المركز الوطني للبيانات", "org", "ar", true],
  ];
  const OVERS = O.state === "over" || O.state === "over-cut";
  const SOURCE = O.state === "empty" ? [] : OVERS ? LIST.concat(OVER_EXTRA) : LIST;
  let terms = SOURCE.map((t, i) => ({ term: t[0], kind: t[1], lang: t[2], on: t[3], id: i }));

  /** What the prompt would be: enabled terms in list order, ", " separated, capped at 550. */
  function budget(list) {
    let chars = 0;
    let sent = 0;
    const noFit = new Set();
    for (const t of list.filter((x) => x.on)) {
      const add = (sent ? SEP.length : 0) + t.term.length;
      // Whisper reads the prompt from the start: once one term spills past the cap, it and every
      // term after it are left out (never trimmed mid-word, never silently dropped).
      if (chars + add > CAP) {
        noFit.add(t.id);
        continue;
      }
      if (noFit.size) {
        noFit.add(t.id); // a later short term must not jump the queue past a dropped one
        continue;
      }
      chars += add;
      sent++;
    }
    return { chars, cut: noFit.size, noFit };
  }

  // ------------------------------------------------------------------ styles (proposal only)
  const style = document.createElement("style");
  style.id = "v33";
  style.textContent = `
/* #33 Vocabulary card. Tokens are the shipped ones; only layout for the new card is added. */
.voc .ch { flex-wrap: wrap; row-gap: 8px; padding: 9px 13px; }
.voc .ch .end { margin-left: auto; gap: 6px; flex-wrap: wrap; }
.voc .fld { width: 172px; }
.voc .fld input { font-size: 12px; }
.voc-fc { font: 500 11.5px var(--mono); color: var(--faint); font-feature-settings: normal; }
.voc-fl { display: inline-flex; align-items: center; gap: 6px; }
/* the app's .hint is a flex row; this footnote is prose, so it must not split around its <code> */
.voc-foot { display: block; }
.voc-add { display: flex; gap: 8px; padding: 10px 13px; border-bottom: 1px solid var(--border); }
.voc-add .field { flex: 0 1 620px; min-width: 0; }
.voc-add .btn { margin-left: auto; }
.voc-budget { padding: 10px 13px 11px; border-bottom: 1px solid var(--border); }
.voc-bt { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; font-size: 12px; color: var(--muted); }
.voc-bt b { font: 600 12.5px var(--mono); color: var(--text); font-feature-settings: normal; }
.voc-bt .mono { color: var(--muted); }
.voc-cut { height: 28px; padding: 0 10px; border: 1px solid color-mix(in srgb, var(--amber) 35%, transparent);
  font: 600 12px var(--sans); cursor: pointer; }
.voc-cut:hover { border-color: var(--amber); }
.voc-bar { height: 5px; }
.voc-bar.over i { background: var(--amber); }
.voc-note { margin-top: 7px; font-size: 11.5px; color: var(--muted); }
.voc-listwrap { position: relative; }
.voc-listwrap:after { content: ""; position: absolute; left: 0; right: 0; bottom: 0; height: 20px; pointer-events: none;
  background: linear-gradient(to bottom, transparent, var(--surface)); }
.voc-list { list-style: none; margin: 0; padding: 0; max-height: 302px; overflow: auto; }
.voc-row { display: flex; align-items: center; gap: 10px; padding: 7px 13px; min-height: 38px; border-bottom: 1px solid var(--row); }
.voc-row:last-child { border-bottom: 0; }
.voc-row .t { flex: 1 1 auto; min-width: 0; }
.voc-row .t b { display: block; text-align: left; font-size: 13px; font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.voc-row .t .k { display: block; font: 11px var(--mono); color: var(--faint); font-feature-settings: normal; }
.voc-row.off .t b { color: var(--muted); font-weight: 500; }
.ns { flex: none; font-size: 11px; font-weight: 600; color: var(--amber); background: var(--amber-soft); border-radius: var(--r-chip); padding: 2px 6px; }
/* the per-term switch: 44x30 hit area, 32x18 track, knob position is the non-colour signal */
.sw2 { position: relative; flex: none; width: 44px; height: 30px; display: inline-flex; align-items: center; justify-content: center; }
.sw2 input { position: absolute; inset: 0; margin: 0; opacity: 0; cursor: pointer; }
.sw2 i { position: relative; display: block; width: 32px; height: 18px; border-radius: 9px; background: var(--btn-border); transition: background-color .12s; }
.sw2 i:after { content: ""; position: absolute; top: 2px; left: 2px; width: 14px; height: 14px; border-radius: 50%; background: #fff; box-shadow: 0 1px 2px rgba(0, 0, 0, .35); transition: left .12s; }
.sw2 input:checked + i { background: var(--primary); }
.sw2 input:checked + i:after { left: 16px; }
.sw2 input:focus-visible + i { outline: 2px solid var(--primary); outline-offset: 2px; }
.voc-empty { padding: 26px 16px 28px; text-align: center; }
.voc-empty .ic { width: 30px; height: 30px; margin: 0 auto 10px; border-radius: 8px; display: grid; place-items: center; background: var(--primary-soft); color: var(--primary); }
.voc-empty p { margin: 0 auto 12px; max-width: 44ch; font-size: 12.5px; color: var(--muted); }
.voc-empty p b { display: block; margin-bottom: 2px; font-size: 13px; color: var(--text); }
.voc-imp { padding: 11px 13px; border-bottom: 1px solid var(--border); }
.voc-imph { display: block; margin-bottom: 8px; }
.voc-imph b { font-size: 12.5px; margin-right: 7px; }
.voc-imph .sub { font-size: 12px; color: var(--muted); }
.recta { min-height: 92px; height: 92px; font-size: 12px; }
.voc-impf { display: flex; align-items: center; gap: 8px; margin-top: 9px; flex-wrap: wrap; }
.voc-prev { margin-right: auto; font-size: 12px; color: var(--muted); }
.voc-err { display: flex; align-items: center; gap: 10px; padding: 12px 13px; flex-wrap: wrap; font-size: 12.5px; color: var(--red); }
.voc-nores { padding: 16px 13px; font-size: 12.5px; color: var(--muted); }
.mwrap { position: relative; }
.voc .menu { min-width: 224px; top: calc(100% + 6px); }
.voc .menu button { white-space: nowrap; }
.deck { border-style: dashed; background: transparent; box-shadow: none; }
.deck .hint { font-size: 12px; }
.voc-side { display: grid; gap: 14px; align-content: start; }
@media (min-width: 1181px) { .voc-side { grid-column: 2; grid-row: 1; } }
@media (max-width: 700px) {
  .voc .ch { padding: 10px 13px; }
  .voc .ch .end { width: 100%; margin-left: 0; gap: 8px; }
  .voc .fld { flex: 1 1 90px; width: auto; height: 40px; min-width: 0; }
  .voc .end .btn { flex: none; height: 40px; }
  .voc-fl { flex: 1 1 100%; }
  .voc-cut { height: 34px; padding: 0 12px; font-size: 12.5px; }
  .voc-add { padding: 10px 13px 12px; }
  .voc-add .field { flex: 1 1 auto; height: 40px; }
  .voc-add .btn { height: 40px; padding: 0 16px; margin-left: 0; }
  .voc-row { padding: 9px 13px; min-height: 52px; gap: 12px; }
  .voc-list { max-height: 348px; }
  .voc-note { font-size: 12px; }
  .voc-imp .btn, .voc-impf .voc-prev { flex: none; }
  .voc-impf .voc-prev { flex: 1 1 100%; margin-bottom: 2px; }
  .voc-impf .btn { flex: 1; height: 40px; }
  .recta { height: 120px; font-size: 13px; }
}
@media (prefers-reduced-motion: reduce) { .sw2 i, .sw2 i:after { transition: none; } }
`;
  document.head.append(style);

  // ------------------------------------------------------------------ the fifth tab
  const tab = document.createElement("button");
  tab.type = "button";
  tab.id = "sttab-text";
  tab.setAttribute("role", "tab");
  tab.setAttribute("aria-controls", "stpanel-text");
  tab.setAttribute("aria-selected", "false");
  tab.tabIndex = -1;
  const chip = document.createElement("span");
  chip.className = "stcnt";
  chip.setAttribute("aria-hidden", "true");
  chip.textContent = String(terms.length);
  tab.append("Text", chip);
  tab.setAttribute("aria-label", `Text, ${terms.length}`);
  const storageTab = document.getElementById("sttab-storage");
  if (O.order === "before-storage" && storageTab) strip.insertBefore(tab, storageTab);
  else strip.append(tab);

  // ------------------------------------------------------------------ the panel
  const panel = document.createElement("div");
  panel.className = "stpanel sysgrid";
  panel.id = "stpanel-text";
  panel.setAttribute("role", "tabpanel");
  panel.setAttribute("aria-labelledby", "sttab-text");
  panel.tabIndex = 0;
  panel.hidden = true;
  lastPanel.after(panel);

  const ICON = {
    search: '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg>',
    trash: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 7h16M9 7V5h6v2M6 7l1 13h10l1-13M10 11v6M14 11v6"/></svg>',
    chev: '<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><path d="m6 9 6 6 6-6"/></svg>',
    mark: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M6 4h12v17l-6-4.5L6 21z"/></svg>',
  };

  const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const hint = (t) => (t.kind && t.lang ? `${t.kind} · ${t.lang}` : t.kind || t.lang || "");

  let filter = O.filter || (O.state === "filtered" ? "ال" : "");
  let importing = O.state === "import";
  let menuOpen = O.state === "menu";
  let cutOnly = O.state === "over-cut";

  function rowsHTML(list, b) {
    let shown = list.filter((t) => !filter || t.term.toLowerCase().includes(filter.toLowerCase()));
    if (cutOnly) shown = shown.filter((t) => b.noFit.has(t.id));
    if (!shown.length) {
      return `<li class="voc-nores">No terms match “${esc(filter)}”. <button type="button" class="show" data-act="clear">Clear filter</button></li>`;
    }
    return shown.map((t) => {
      const noFit = b.noFit.has(t.id);
      const k = hint(t);
      return `<li class="voc-row${t.on ? "" : " off"}">
        <span class="t"><b dir="auto"${t.lang === "ar" ? ' lang="ar"' : ""}>${esc(t.term)}</b>${k ? `<span class="k">${esc(k)}</span>` : ""}</span>
        ${noFit ? '<span class="ns">not sent</span>' : ""}
        <label class="sw2"><input type="checkbox" ${t.on ? "checked" : ""} data-id="${t.id}" aria-label="Send “${esc(t.term)}” in the prompt"><i aria-hidden="true"></i></label>
        <button type="button" class="iconbtn" data-del="${t.id}" aria-label="Delete “${esc(t.term)}”">${ICON.trash}</button>
      </li>`;
    }).join("");
  }

  function budgetHTML(b) {
    const over = b.cut > 0;
    const pct = Math.min(100, Math.round((b.chars / CAP) * 100));
    return `<div class="voc-budget">
      <div class="voc-bt">
        <span><b>${b.chars}</b> / ${CAP} characters <span>used for the Whisper prompt</span></span>
        ${over ? `<button type="button" class="pill warn voc-cut" data-act="show-cut">${b.cut} term${b.cut === 1 ? "" : "s"} won't fit</button>` : ""}
      </div>
      <div class="bar voc-bar${over ? " over" : ""}" role="img" aria-label="${b.chars} of ${CAP} characters used for the Whisper prompt"><i style="width:${pct}%"></i></div>
      <div class="voc-note">Whisper reads a short prompt only — past ${CAP} characters it ignores the end of the list.</div>
    </div>`;
  }

  function importHTML() {
    // 10 pasted lines: 8 new + 2 that already exist, so the preview can be checked against them
    const pasted = "نواف الحربي, person, ar\nQimam Platform, product, en\nTanfeeth Program\nMaram Al-Otaibi, person, en\nالهيئة السعودية للبيانات\nNEOM, place, en\nAbsher, product, en\nتصاريح البناء\nQimam Platform\nAbsher";
    return `<div class="voc-imp">
      <div class="voc-imph"><b>Import terms</b><span class="sub">One per line — <code>term</code> or <code>term,kind,lang</code></span></div>
      <textarea class="ptext recta" dir="ltr" aria-label="Terms to import" spellCheck="false">${esc(pasted)}</textarea>
      <div class="voc-impf">
        <span class="voc-prev">8 new · 2 duplicates skipped</span>
        <button type="button" class="btn sm" data-act="cancel-import">Cancel</button>
        <button type="button" class="btn sm primary">Import 8 terms</button>
      </div>
    </div>`;
  }

  function bodyHTML() {
    const b = budget(terms);
    if (O.state === "loading") {
      return `<div class="voc-add"><span class="field"><input placeholder="Add a name or word…" aria-label="New term" disabled></span><button class="btn sm primary" disabled>Add</button></div>
        <div class="hint" aria-busy="true">Loading vocabulary…</div>`;
    }
    if (O.state === "error") {
      return `<div class="voc-err" role="alert">Couldn't load the vocabulary. <button type="button" class="btn sm">Retry</button></div>`;
    }
    const empty = !terms.length;
    const list = empty
      ? `<div class="voc-empty">
           <div class="ic">${ICON.mark}</div>
           <p><b>No terms yet</b>Add names or words Whisper gets wrong — people, products, places.</p>
           <button type="button" class="btn sm" data-act="open-import">Paste a list…</button>
         </div>`
      : `<div class="voc-listwrap"><ul class="voc-list">${rowsHTML(terms, b)}</ul></div>`;
    return `<div class="voc-add"><span class="field"><input id="voc-new" dir="auto" placeholder="Add a name or word…" aria-label="New term"></span><button class="btn sm primary">Add</button></div>
      ${importing ? importHTML() : ""}
      ${empty ? "" : budgetHTML(b)}
      ${list}
      <div class="hint top voc-foot">Sent with every final transcript and the next Live session. API clients on <code>/v1</code> keep their own prompt.</div>`;
  }

  function headerHTML() {
    const filtered = !!filter;
    const total = terms.length;
    const shown = terms.filter((t) => !filter || t.term.toLowerCase().includes(filter.toLowerCase())).length;
    return `<div class="ch">
      <h2 id="h-voc">Vocabulary</h2>
      <span class="note left">names and words Whisper gets wrong</span>
      <span class="end">
        ${cutOnly ? `<span class="voc-fl"><span class="voc-fc">${budget(terms).cut} not sent</span><button type="button" class="show" data-act="show-all">Back to all</button></span>`
          : filtered ? `<span class="voc-fl"><span class="voc-fc">${shown} of ${total}</span><button type="button" class="show" data-act="clear">Clear</button></span>` : ""}
        <span class="field fld">${ICON.search}<input id="voc-filter" dir="auto" placeholder="Filter terms" aria-label="Filter terms" value="${esc(filter)}"${O.state === "loading" || O.state === "error" ? " disabled" : ""}></span>
        <button type="button" class="btn sm" data-act="open-import" ${O.state === "loading" || O.state === "error" ? "disabled" : ""}>Import</button>
        <span class="mwrap">
          <button type="button" class="btn sm" aria-haspopup="menu" aria-expanded="${menuOpen}" data-act="menu" ${O.state === "loading" || O.state === "error" ? "disabled" : ""}>Export ${ICON.chev}</button>
          ${menuOpen ? `<div class="menu" role="menu" aria-label="Export vocabulary">
            <button type="button" role="menuitem">Export as .txt<span class="sub">${total} terms</span></button>
            <button type="button" role="menuitem">Export as .json<span class="sub">all fields</span></button>
          </div>` : ""}
        </span>
      </span>
    </div>`;
  }

  const card = document.createElement("section");
  card.className = "card voc";
  card.setAttribute("aria-labelledby", "h-voc");
  const side = document.createElement("div");
  side.className = "voc-side";
  side.innerHTML = `
    <section class="card deck" aria-labelledby="h-tmodel">
      <div class="ch"><h2 id="h-tmodel">Text model</h2><span class="end"><span class="pill neutral">Next stage</span></span></div>
      <div class="hint">What cleans up and translates a transcript. Designed in change 37 — not part of this proposal.</div>
    </section>
    <section class="card deck" aria-labelledby="h-clean">
      <div class="ch"><h2 id="h-clean">Clean up</h2><span class="end"><span class="pill neutral">Next stage</span></span></div>
      <div class="hint">Fixes names, terms and punctuation; the original transcript is kept. Designed in change 38.</div>
    </section>`;
  panel.append(card, side);

  function render() {
    card.innerHTML = headerHTML() + bodyHTML();
  }

  // ------------------------------------------------------------------ selection
  const others = () => [...page.querySelectorAll(".stpanel")].filter((p) => p.id !== "stpanel-text");
  function selectText(on) {
    panel.hidden = !on;
    if (on) others().forEach((p) => (p.hidden = true));
    strip.querySelectorAll("[role=tab]").forEach((b) => {
      const me = b === tab;
      b.setAttribute("aria-selected", String(on && me));
      b.tabIndex = me ? (on ? 0 : -1) : -1;
    });
  }
  // A real (React) tab was clicked: our panel must go and that tab's panel must show — even when
  // React does not re-render (clicking the tab that was already selected).
  strip.addEventListener("click", (e) => {
    const b = e.target.closest("[role=tab]");
    if (!b || b === tab) return;
    panel.hidden = true;
    const own = document.getElementById("stpanel-" + b.id.replace("sttab-", ""));
    if (own) own.hidden = false;
  }, true);
  tab.addEventListener("click", () => {
    selectText(true);
    try { localStorage.setItem("system.tab", "text"); } catch { /* private */ }
    try { history.replaceState(history.state, "", "#/system?tab=text"); } catch { /* file:// */ }
    const sc = document.querySelector(".main");
    if (sc && sc.scrollHeight > sc.clientHeight) sc.scrollTop = 0;
    else window.scrollTo({ top: 0 });
  });

  // ------------------------------------------------------------------ light interactivity (demo only)
  card.addEventListener("input", (e) => {
    if (e.target.id === "voc-filter") {
      filter = e.target.value;
      const pos = e.target.selectionStart;
      render();
      const f = card.querySelector("#voc-filter");
      if (f) { f.focus(); try { f.setSelectionRange(pos, pos); } catch { /* noop */ } }
    }
  });
  card.addEventListener("change", (e) => {
    const id = e.target.dataset && e.target.dataset.id;
    if (id == null) return;
    const t = terms.find((x) => String(x.id) === id);
    if (t) { t.on = e.target.checked; render(); }
  });
  card.addEventListener("click", (e) => {
    const act = e.target.closest("[data-act]");
    if (act) {
      const a = act.dataset.act;
      if (a === "clear") { filter = ""; render(); return; }
      if (a === "show-cut") { cutOnly = true; render(); return; }
      if (a === "show-all") { cutOnly = false; render(); return; }
      if (a === "open-import") { importing = true; render(); return; }
      if (a === "cancel-import") { importing = false; render(); return; }
      if (a === "menu") { menuOpen = !menuOpen; render(); return; }
    }
    const del = e.target.closest("[data-del]");
    if (del) { terms = terms.filter((x) => String(x.id) !== del.dataset.del); render(); }
  });

  render();
  if (O.tab === "text") selectText(true);
  window.__V33_APPLIED = true;
})();
