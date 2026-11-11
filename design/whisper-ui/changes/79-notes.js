/**
 * #79 Notes & Collaboration (P9) — DESIGN PROTOTYPE for the console changes 79-1..79-12, injected into the running
 * console (VITE_MOCK preview) for review captures. Not production code (see mockups/p79-notes.md). The Mac changes
 * 79-13..79-15 are drawn by tools/p79-mac.cjs.
 *
 * window.__S79 = {
 *   base:  [chg, …]   applied first, on both sides of a capture (already-recommended changes this one sits on)
 *   chg:   "wsA" | "wsB" | "wsC"        79-1  Notes sidebar item + workspace (B recommended: folders column + list)
 *          "hubA" | "pageB"             79-2  note page: the transcript hub + two tabs (A, recommended) or its own page (B)
 *          "editorA" | "editorB"        79-3  Your notes editor: light rich editor (A, recommended) or Markdown + Preview (B)
 *          "summary"                    79-4  AI Summary panel (replaces the disabled Summary placeholder)
 *          "askA" | "askB"              79-5  Ask your note: column beside the summary (A, recommended) or a drawer (B)
 *          "emailA" | "emailB"          79-6  Follow-up email: dialog (A, recommended) or inline panel (B)
 *          "share"                      79-7  Share → Export dialog
 *          "consentA" | "consentB"      79-8  consent notice: one-time dialog (A, recommended) or inside the Record ▾ menu (B)
 *          "search"                     79-9  Notes search (on 79-1 B)
 *          "links"                      79-10 History rows link to their note
 *          "clear"                      79-11 Clear all history: a Notes tick box (unticked)
 *          "settings"                   79-12 System → Storage & access: a Notes tile (auto notes switch, Trash)
 *   tab:   hub tab for hubA: "transcript" (default) | "notes" | "summary"
 *   state: per change, see the switch at the bottom.
 * }
 * Sets window.__S79_APPLIED = true when done. Reuses .card/.ch/.btn/.seg/.sttabs/.sempty/.sysd-t · .lswitch/.li-dlg; new
 * classes are prefixed p79-. All note titles, texts, names (Sara, Omar, Lina, Karim, Nour Studio) are [sample].
 */
(function () {
  const S = window.__S79 || {};
  const $ = (q, r = document) => r.querySelector(q);
  const $$ = (q, r = document) => [...r.querySelectorAll(q)];
  const ic = (n, s) => `<svg class="i" aria-hidden="true" focusable="false"${s ? ` style="width:${s}px;height:${s}px"` : ""}><use href="#i-${n}"></use></svg>`;
  const chev = `<svg class="i chev" viewBox="0 0 24 24" aria-hidden="true"><path d="m6 9 6 6 6-6"></path></svg>`;
  const pinI = `<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 17v5M8 3h8l-1 6 3 3v2H6v-2l3-3z"/></svg>`;
  const notesI = `<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M6 3h9l4 4v14H6z"/><path d="M15 3v4h4M9 12h7M9 16h5"/></svg>`;
  const trashI = `<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3"/></svg>`;
  const mailI = `<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="5" width="18" height="14" rx="2"/><path d="m3 7 9 6 9-6"/></svg>`;
  const shareI = `<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 15V3M7 8l5-5 5 5M5 13v6a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2v-6"/></svg>`;
  const infoI = `<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 8h.01"/></svg>`;
  const cloudI = `<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M7 18a4 4 0 0 1-.6-8A6 6 0 0 1 18 9a4.5 4.5 0 0 1-.5 9z"/></svg>`;
  const t = (s) => `<a class="p79-t" href="#" title="Play from ${s}">${s}</a>`;
  const AR = (s) => `<span dir="rtl" lang="ar" class="p79-ar">${s}</span>`;

  const CSS = `
  .p79-ar { font-family: var(--arabic); }
  .p79-t { display: inline-flex; align-items: center; height: 19px; padding: 0 5px; margin: 0 2px; border-radius: 5px; background: var(--primary-soft); border: 1px solid var(--primary-soft-border); color: var(--primary); font: 600 11px var(--mono); font-feature-settings: normal; vertical-align: 1px; white-space: nowrap; }
  .p79-chip { display: inline-flex; align-items: center; gap: 5px; height: 21px; padding: 0 7px; border-radius: 6px; font-size: 11.5px; font-weight: 600; background: var(--inset); border: 1px solid var(--border); color: var(--text-2); white-space: nowrap; }
  .p79-chip .i { width: 12px; height: 12px; }
  .p79-chip.ok { background: var(--green-soft); border-color: color-mix(in srgb, var(--green) 30%, var(--border)); color: var(--green-ink); }
  .p79-chip.amb { background: var(--amber-soft); border-color: color-mix(in srgb, var(--amber) 35%, var(--border)); color: var(--amber); }
  .p79-chip.run { background: var(--primary-soft); border-color: var(--primary-soft-border); color: var(--primary); }
  .p79-chip.ask { background: var(--ask-soft); border-color: var(--ask-border); color: var(--ask); }
  .p79-chip.who { background: var(--surface); border-color: var(--border-strong); color: var(--text); }
  .p79-sub { font-size: 12px; color: var(--muted); }
  .p79-strip { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; padding: 9px 12px; border-radius: var(--r-ctl); font-size: 12.5px; border: 1px solid var(--border); background: var(--inset); color: var(--text-2); }
  .p79-strip .i { width: 15px; height: 15px; flex: none; }
  .p79-strip .end { margin-left: auto; display: flex; gap: 8px; }
  .p79-strip.amb { background: var(--amber-soft); border-color: color-mix(in srgb, var(--amber) 35%, var(--border)); }
  .p79-strip.amb > .i { color: var(--amber); }
  .p79-strip.bad { background: var(--red-soft); border-color: color-mix(in srgb, var(--red) 35%, var(--border)); }
  .p79-strip.bad > .i { color: var(--red); }
  .p79-strip.info > .i { color: var(--muted); }
  .p79-strip.ask { background: var(--ask-soft); border-color: var(--ask-border); }
  .p79-bar { height: 6px; border-radius: 3px; background: var(--seg-track); overflow: hidden; }
  .p79-bar i { display: block; height: 100%; background: var(--primary); border-radius: 3px; }
  /* ---------- 79-1 workspace ---------- */
  .p79-ws .ch .end { margin-left: auto; }
  .p79-wsq { display: flex; gap: 14px; align-items: center; padding: 12px 13px; border-bottom: 1px solid var(--border); flex-wrap: wrap; }
  .p79-search { position: relative; flex: 1 1 420px; max-width: 640px; }
  .p79-search .i { position: absolute; left: 11px; top: 50%; transform: translateY(-50%); color: var(--muted); }
  .p79-search input { width: 100%; height: 34px; border: 1px solid var(--border-strong); border-radius: var(--r-ctl); background: var(--surface); padding: 0 12px 0 32px; font-size: 13px; }
  .p79-wsb { display: grid; grid-template-columns: 236px minmax(0, 1fr); min-height: 560px; }
  .p79-wsb.three { grid-template-columns: 220px minmax(0, 520px) minmax(0, 1fr); }
  .p79-wsb.one { grid-template-columns: minmax(0, 1fr); }
  /* 79-1M (owner, 11 Nov: a mix of A and B) — two panes below 1600 px, three panes (with the preview) from 1600 px */
  .p79-wsb.mix { grid-template-columns: 236px minmax(0, 1fr); }
  .p79-wsb.mix .p79-prev { display: none; }
  .p79-wsb.mix .p79-li[aria-current=true] { background: none; box-shadow: none; }
  @media (min-width: 1600px) {
    .p79-wsb.mix { grid-template-columns: 220px minmax(0, 620px) minmax(0, 1fr); }
    .p79-wsb.mix .p79-prev { display: flex; }
    .p79-wsb.mix .p79-li[aria-current=true] { background: var(--primary-soft); box-shadow: inset 3px 0 0 var(--primary); }
  }
  .p79-back { display: inline-flex; align-items: center; gap: 6px; }
  .p79-fold { border-right: 1px solid var(--border); padding: 10px 8px; display: flex; flex-direction: column; gap: 2px; }
  .p79-fold .g { padding: 10px 10px 4px; font: 600 10.5px/1 var(--sans); letter-spacing: .06em; text-transform: uppercase; color: var(--faint); }
  .p79-fi { display: flex; align-items: center; gap: 9px; height: 34px; padding: 0 10px; border-radius: var(--r-ctl); color: var(--text-2); font-weight: 600; font-size: 13px; border: 0; background: none; width: 100%; text-align: left; cursor: pointer; }
  .p79-fi .i { color: var(--muted); }
  .p79-fi .n { margin-left: auto; font: 500 11.5px var(--sans); color: var(--muted); }
  .p79-fi[aria-current=true] { background: var(--primary-soft); color: var(--primary); }
  .p79-fi[aria-current=true] .i, .p79-fi[aria-current=true] .n { color: var(--primary); }
  .p79-fi.add { color: var(--primary); font-weight: 600; }
  .p79-fi.add .i { color: var(--primary); }
  .p79-fold hr { border: 0; border-top: 1px solid var(--border); margin: 8px 4px; width: auto; }
  .p79-list { list-style: none; margin: 0; padding: 0; min-width: 0; }
  .p79-li { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 4px 16px; padding: 12px 16px; border-bottom: 1px solid var(--row); cursor: pointer; }
  .p79-li[aria-current=true] { background: var(--primary-soft); box-shadow: inset 3px 0 0 var(--primary); }
  .p79-li .tt { display: flex; align-items: center; gap: 8px; min-width: 0; font-weight: 600; font-size: 13.5px; color: var(--text); }
  .p79-li .tt b { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-weight: 600; }
  .p79-li .tt .i { color: var(--muted); width: 13px; height: 13px; }
  .p79-li .dt { font: 500 12px var(--mono); color: var(--muted); text-align: right; white-space: nowrap; font-feature-settings: normal; }
  .p79-li .pv { grid-column: 1 / -1; font-size: 12.5px; color: var(--muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .p79-li .mt { grid-column: 1 / -1; display: flex; gap: 6px; flex-wrap: wrap; align-items: center; }
  .p79-li .hit { grid-column: 1 / -1; font-size: 12.5px; color: var(--text-2); display: flex; gap: 8px; align-items: baseline; min-width: 0; }
  .p79-li .hit .k { font: 600 10.5px var(--sans); text-transform: uppercase; letter-spacing: .05em; color: var(--faint); width: 74px; flex: none; }
  .p79-li .hit span.x { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .p79-li mark { background: color-mix(in srgb, var(--amber) 22%, transparent); color: inherit; border-radius: 3px; padding: 0 1px; }
  .p79-lh { display: flex; align-items: center; gap: 10px; padding: 10px 16px; border-bottom: 1px solid var(--border); font-size: 12px; color: var(--muted); }
  .p79-lh b { color: var(--text); font-size: 13px; }
  .p79-lh .end { margin-left: auto; display: flex; gap: 8px; align-items: center; }
  .p79-prev { border-left: 1px solid var(--border); padding: 18px 22px; display: flex; flex-direction: column; gap: 12px; min-width: 0; }
  .p79-prev h3 { margin: 0; font-size: 17px; }
  .p79-prev h4 { margin: 6px 0 0; font: 600 10.5px var(--sans); text-transform: uppercase; letter-spacing: .05em; color: var(--faint); }
  .p79-prev p, .p79-prev li { font-size: 13px; color: var(--text-2); margin: 0; line-height: 1.6; }
  .p79-prev ul { margin: 0; padding-left: 18px; }
  .p79-chips { display: flex; gap: 6px; flex-wrap: wrap; padding: 10px 13px; border-bottom: 1px solid var(--border); }
  .p79-chips .seg { flex-wrap: nowrap; overflow-x: auto; max-width: 100%; }
  .p79-fsel { display: none; }
  .p79-menu { position: absolute; z-index: 30; min-width: 250px; background: var(--surface); border: 1px solid var(--border-strong); border-radius: 10px; box-shadow: 0 12px 32px rgba(16,24,40,.18); padding: 5px; }
  .p79-menu button { display: flex; width: 100%; align-items: center; gap: 9px; height: 34px; padding: 0 10px; border: 0; background: none; border-radius: 7px; font-size: 13px; font-weight: 500; color: var(--text); text-align: left; }
  .p79-menu button.on { background: var(--inset); }
  .p79-menu button.red { color: var(--red); }
  .p79-menu hr { border: 0; border-top: 1px solid var(--border); margin: 4px 2px; }
  .p79-menu .mv { padding: 6px 10px 8px; font-size: 12px; color: var(--muted); display: grid; gap: 6px; }
  .p79-sel { display: inline-flex; align-items: center; justify-content: space-between; gap: 8px; height: 30px; padding: 0 10px; border: 1px solid var(--border-strong); border-radius: var(--r-ctl); background: var(--surface); font-size: 12.5px; font-weight: 600; color: var(--text); min-width: 150px; }
  .p79-sk { height: 12px; border-radius: 4px; background: var(--inset); }
  /* ---------- 79-2 note bar + hub ---------- */
  .p79-nbar { display: flex; align-items: center; gap: 10px; min-height: 52px; padding: 8px 13px; border-bottom: 1px solid var(--border); background: color-mix(in srgb, var(--primary-soft) 45%, var(--surface)); flex-wrap: wrap; border-radius: var(--r-card) var(--r-card) 0 0; }
  .p79-nbar .ntitle { font-size: 16px; font-weight: 650; color: var(--text); padding: 3px 6px; border-radius: 6px; border: 1px solid transparent; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .p79-nbar .ntitle:hover { border-color: var(--border-strong); }
  .p79-nbar .end { margin-left: auto; display: flex; gap: 8px; align-items: center; }
  .p79-nbar .pin { color: var(--primary); }
  .p79-nbar .kind { font: 600 10.5px var(--sans); text-transform: uppercase; letter-spacing: .06em; color: var(--faint); }
  .p79-panel { padding: 16px 13px 22px; }
  .p79-split { display: grid; grid-template-columns: minmax(0, 980px) 420px; gap: 18px; align-items: start; }
  .p79-split.b { grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); }
  .p79-card { border: 1px solid var(--border); border-radius: var(--r-card); background: var(--surface); min-width: 0; }
  .p79-card > .ch { min-height: 44px; }
  .p79-card > .bd { padding: 14px 16px; }
  .p79-tline { display: grid; grid-template-columns: 56px minmax(0, 1fr); gap: 10px; padding: 7px 0; font-size: 14px; color: var(--text); }
  .p79-tline .tm { font: 500 11.5px var(--mono); color: var(--muted); padding-top: 2px; font-feature-settings: normal; }
  .p79-mini { display: flex; align-items: center; gap: 10px; padding: 8px 10px; border: 1px solid var(--border); border-radius: var(--r-ctl); background: var(--inset); margin-bottom: 8px; }
  .p79-mini .pl { width: 28px; height: 28px; border-radius: 50%; background: var(--primary); display: grid; place-items: center; color: var(--on-primary); flex: none; }
  .p79-mini .tr { flex: 1; height: 3px; border-radius: 2px; background: var(--border-strong); }
  /* ---------- 79-3 editor ---------- */
  .p79-ed { border: 1px solid var(--border-strong); border-radius: var(--r-card); background: var(--surface); min-width: 0; max-width: 1180px; }
  .p79-body a.p79-t { text-decoration: none; }
  .p79-tb { display: flex; align-items: center; gap: 4px; padding: 6px 8px; border-bottom: 1px solid var(--border); flex-wrap: wrap; }
  .p79-tb .tbb { height: 30px; min-width: 32px; padding: 0 8px; border: 0; border-radius: 6px; background: none; color: var(--text-2); font-weight: 600; font-size: 13px; display: inline-flex; align-items: center; justify-content: center; gap: 4px; }
  .p79-tb .tbb:hover { background: var(--inset); }
  .p79-tb .sep { width: 1px; height: 18px; background: var(--border); margin: 0 4px; }
  .p79-tb .end { margin-left: auto; display: flex; gap: 8px; align-items: center; }
  .p79-save { display: inline-flex; align-items: center; gap: 6px; font-size: 12px; color: var(--muted); white-space: nowrap; }
  .p79-save .d { width: 7px; height: 7px; border-radius: 50%; background: var(--green); }
  .p79-save.run .d { background: var(--primary); }
  .p79-save.bad { color: var(--red); } .p79-save.bad .d { background: var(--red); }
  .p79-body { padding: 18px 22px 24px; font-size: 14.5px; line-height: 1.65; color: var(--text); min-height: 360px; outline: none; }
  .p79-body h3 { font-size: 16px; margin: 4px 0 6px; }
  .p79-body ul { margin: 0 0 12px; padding-left: 22px; }
  .p79-body p { margin: 0 0 10px; }
  .p79-body .ck { list-style: none; padding-left: 2px; }
  .p79-body .ck li { display: flex; gap: 9px; align-items: baseline; }
  .p79-body .ck li i { width: 14px; height: 14px; border: 1.5px solid var(--btn-border); border-radius: 4px; flex: none; position: relative; top: 2px; }
  .p79-body .ck li.on i { background: var(--primary); border-color: var(--primary); }
  .p79-body .ck li.on span { color: var(--muted); text-decoration: line-through; }
  .p79-body a { color: var(--primary); text-decoration: underline; }
  .p79-body .caret { display: inline-block; width: 1.5px; height: 18px; background: var(--primary); vertical-align: -3px; }
  .p79-md { font: 13px/1.7 var(--mono); white-space: pre-wrap; font-feature-settings: normal; color: var(--text); }
  .p79-marks { margin-top: 14px; }
  .p79-marks h4 { margin: 0 0 6px; font: 600 10.5px var(--sans); text-transform: uppercase; letter-spacing: .05em; color: var(--faint); }
  .p79-marks div { font-size: 13px; color: var(--text-2); padding: 3px 0; }
  .p79-vers { position: relative; display: grid; grid-template-columns: minmax(0, 1fr) 340px; gap: 0; }
  .p79-vlist { border-left: 1px solid var(--border); background: var(--surface); }
  .p79-vlist .vh { display: flex; align-items: center; gap: 8px; height: 44px; padding: 0 12px; border-bottom: 1px solid var(--border); font-weight: 600; }
  .p79-vlist .vh .iconbtn, .p79-vlist .vh .end { margin-left: auto; }
  .p79-v { display: grid; gap: 2px; padding: 9px 14px; border-bottom: 1px solid var(--row); font-size: 12.5px; }
  .p79-v b { font-size: 13px; }
  .p79-v[aria-current=true] { background: var(--primary-soft); box-shadow: inset 3px 0 0 var(--primary); }
  /* ---------- 79-4 summary ---------- */
  .p79-sum { max-width: 980px; display: grid; gap: 14px; }
  .p79-sh { display: flex; align-items: flex-start; gap: 12px; flex-wrap: wrap; }
  .p79-sh h3 { margin: 0; font-size: 15px; display: flex; gap: 8px; align-items: center; }
  .p79-sh h3 .i { color: var(--violet); width: 16px; height: 16px; }
  .p79-sh .meta { font-size: 12px; color: var(--muted); margin-top: 3px; display: flex; gap: 6px; flex-wrap: wrap; align-items: center; }
  .p79-sh .end { margin-left: auto; display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
  .p79-sec { border-top: 1px solid var(--border); padding-top: 12px; }
  .p79-sec h4 { margin: 0 0 7px; display: flex; align-items: center; gap: 8px; font-size: 12px; font-weight: 700; text-transform: uppercase; letter-spacing: .05em; color: var(--text-2); }
  .p79-sec h4 .cp { margin-left: auto; height: 24px; padding: 0 8px; font-size: 11.5px; font-weight: 600; color: var(--muted); border: 1px solid transparent; border-radius: 6px; background: none; text-transform: none; letter-spacing: 0; }
  .p79-sec p { margin: 0; font-size: 14px; line-height: 1.6; color: var(--text); }
  .p79-sec ul { margin: 0; padding-left: 20px; display: grid; gap: 5px; }
  .p79-sec li { font-size: 14px; line-height: 1.55; color: var(--text); }
  .p79-sec ul.steps { list-style: none; padding-left: 0; }
  .p79-sec ul.steps li { display: block; position: relative; padding-left: 22px; }
  .p79-sum[dir=rtl] .p79-sec ul.steps li { padding-left: 0; padding-right: 22px; }
  .p79-sum[dir=rtl] .p79-sec ul.steps li::before { left: auto; right: 0; }
  .p79-sec ul.steps li::before { content: ""; position: absolute; left: 0; top: 4px; width: 13px; height: 13px; border: 1.5px solid var(--btn-border); border-radius: 4px; }
  .p79-sec ul.steps li .p79-chip { margin-right: 4px; vertical-align: 1px; }
  .p79-foot { font-size: 12px; color: var(--muted); display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
  .p79-sum[dir=rtl] .p79-sec ul { padding-left: 0; padding-right: 20px; }
  .p79-sum[dir=rtl] .p79-sec ul.steps { padding-right: 0; }
  .p79-sum[dir=rtl] .p79-sec p, .p79-sum[dir=rtl] .p79-sec li { font-family: var(--arabic); font-size: 15px; }
  .p79-sum[dir=rtl] .p79-sh .end { margin-left: 0; margin-right: auto; }
  .p79-sum[dir=rtl] .p79-sec h4 .cp { margin-left: 0; margin-right: auto; }
  .p79-sum[dir=rtl] .p79-sec h4 { font-family: var(--arabic); letter-spacing: 0; font-size: 13px; }
  .p79-faded { opacity: .55; }
  /* ---------- 79-5 ask ---------- */
  .p79-ask { display: grid; gap: 12px; }
  .p79-ask .ah { display: flex; align-items: center; gap: 8px; font-weight: 600; font-size: 14px; }
  .p79-ask .ah .i { color: var(--ask); width: 16px; height: 16px; }
  .p79-ask .ah .end { margin-left: auto; }
  .p79-qbox { display: flex; gap: 8px; }
  .p79-qbox input { flex: 1; min-width: 0; height: 34px; border: 1px solid var(--border-strong); border-radius: var(--r-ctl); background: var(--surface); padding: 0 11px; font-size: 13px; }
  .p79-qa { border: 1px solid var(--border); border-radius: var(--r-ctl); padding: 11px 12px; display: grid; gap: 7px; background: var(--surface); }
  .p79-qa .q { font-size: 12.5px; font-weight: 600; color: var(--text-2); display: flex; gap: 6px; }
  .p79-qa .q::before { content: "Q"; font: 700 10.5px var(--sans); color: var(--ask); background: var(--ask-soft); border: 1px solid var(--ask-border); border-radius: 4px; padding: 0 4px; height: 17px; display: inline-flex; align-items: center; }
  .p79-qa .a { font-size: 13.5px; line-height: 1.55; color: var(--text); }
  .p79-qa .a sup { font: 700 10px var(--sans); color: var(--ask); background: var(--ask-soft); border-radius: 4px; padding: 0 3px; margin: 0 1px; }
  .p79-cites { display: grid; gap: 5px; }
  .p79-cite { display: flex; gap: 7px; align-items: baseline; font-size: 12px; color: var(--muted); min-width: 0; }
  .p79-cite b { font: 700 10.5px var(--sans); color: var(--ask); flex: none; }
  .p79-cite span { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .p79-qa .m { font-size: 11.5px; color: var(--muted); display: flex; gap: 8px; align-items: center; }
  .p79-qa .m .end { margin-left: auto; display: flex; gap: 6px; }
  .p79-qa .a.none { color: var(--text-2); font-style: italic; }
  .p79-drw-back { position: fixed; inset: 0; background: rgba(10,14,22,.35); z-index: 40; }
  .p79-drw { position: fixed; z-index: 41; top: 0; right: 0; bottom: 0; width: 440px; max-width: 100vw; background: var(--surface); border-left: 1px solid var(--border); box-shadow: -18px 0 48px rgba(16,24,40,.2); display: flex; flex-direction: column; }
  .p79-drw .dh { display: flex; align-items: center; gap: 8px; height: 56px; padding: 0 10px 0 16px; border-bottom: 1px solid var(--border); font-weight: 600; font-size: 14px; }
  .p79-drw .dh .iconbtn { margin-left: auto; }
  .p79-drw .db { padding: 14px 16px; overflow: auto; }
  /* ---------- dialogs (email, share, consent) ---------- */
  .p79-dlg { width: 640px; }
  .p79-cons { width: 500px; }
  .p79-dlg .lb { display: grid; gap: 12px; }
  .p79-row { display: grid; grid-template-columns: 96px minmax(0, 1fr); gap: 10px; align-items: center; font-size: 13px; }
  .p79-row > label, .p79-row > .lab { color: var(--muted); font-weight: 600; font-size: 12.5px; }
  .p79-in { height: 34px; border: 1px solid var(--border-strong); border-radius: var(--r-ctl); background: var(--surface); padding: 0 11px; font-size: 13px; display: flex; align-items: center; min-width: 0; color: var(--text); }
  .p79-in.ph { color: var(--faint); }
  .p79-ta { border: 1px solid var(--border-strong); border-radius: var(--r-ctl); background: var(--surface); padding: 10px 12px; font-size: 13.5px; line-height: 1.6; white-space: pre-wrap; color: var(--text); min-height: 220px; }
  .p79-nosend { display: flex; gap: 7px; align-items: center; font-size: 12.5px; font-weight: 600; color: var(--text-2); }
  .p79-nosend .i { color: var(--green); }
  .p79-ck { display: flex; gap: 10px; align-items: flex-start; font-size: 13px; padding: 4px 0; }
  .p79-ck i { width: 16px; height: 16px; border: 1.5px solid var(--btn-border); border-radius: 4px; flex: none; margin-top: 1px; display: grid; place-items: center; }
  .p79-ck.on i { background: var(--primary); border-color: var(--primary); }
  .p79-ck.on i::after { content: ""; width: 8px; height: 4px; border: 2px solid var(--on-primary); border-top: 0; border-right: 0; transform: rotate(-45deg) translate(1px, -1px); }
  .p79-ck.dis { color: var(--faint); }
  .p79-ck.dis i { border-color: var(--border-strong); background: var(--inset); }
  .p79-ck .sub { display: block; font-size: 12px; color: var(--muted); margin-top: 1px; }
  .p79-ck.ind { margin-left: 26px; }
  .p79-cons p { margin: 0; font-size: 13.5px; line-height: 1.6; color: var(--text); }
  .p79-cons .legal { font-size: 12px; color: var(--muted); }
  .p79-cons .ic2 { width: 40px; height: 40px; border-radius: 50%; background: var(--amber-soft); color: var(--amber); display: grid; place-items: center; }
  .p79-cons .ic2 .i { width: 20px; height: 20px; }
  .p79-consline { display: flex; align-items: center; justify-content: center; gap: 6px; margin-top: 8px; font-size: 12px; color: var(--text-2); }
  .p79-consline .i { width: 13px; height: 13px; color: var(--amber); }
  .p79-mnote { margin: 4px 4px 6px; padding: 9px 10px; border-radius: 8px; background: var(--amber-soft); border: 1px solid color-mix(in srgb, var(--amber) 35%, var(--border)); font-size: 12px; line-height: 1.5; color: var(--text); white-space: normal; max-width: 300px; }
  .p79-mnote b { display: block; font-size: 12.5px; margin-bottom: 2px; }
  .p79-mnote .lk { display: inline-block; margin-top: 6px; color: var(--primary); font-weight: 600; }
  /* ---------- 79-10 links ---------- */
  .p79-nlink { display: inline-flex; align-items: center; gap: 4px; margin-top: 2px; font-size: 11.5px; font-weight: 600; color: var(--primary); }
  .p79-nlink .i { width: 12px; height: 12px; }
  /* ---------- 79-11 clear ---------- */
  .p79-clr { margin-top: 8px; padding: 10px 12px; border: 1px solid var(--border); border-radius: var(--r-ctl); background: var(--surface); }
  @media (max-width: 700px) {
    .p79-wsb, .p79-wsb.three, .p79-wsb.mix { grid-template-columns: minmax(0, 1fr); min-height: 0; }
    .p79-fold, .p79-prev { display: none; }
    .p79-menu { left: 13px !important; right: 13px; top: 0 !important; min-width: 0; }
    .p79-fsel { display: flex; gap: 8px; align-items: center; padding: 10px 13px; border-bottom: 1px solid var(--border); }
    .p79-fsel .p79-sel { flex: 1; height: 40px; }
    .p79-fsel .btn { height: 40px; }
    .p79-li { padding: 12px 14px; }
    .p79-li .hit .k { width: 64px; }
    .p79-wsq { padding: 10px 13px; }
    .p79-search input { height: 42px; }
    .p79-split, .p79-split.b { grid-template-columns: minmax(0, 1fr); }
    .p79-nbar .ntitle { font-size: 15px; flex: 1 1 100%; order: 3; padding-left: 0; }
    .p79-nbar .end .btn { height: 40px; }
    .p79-body { padding: 14px 14px 18px; min-height: 260px; font-size: 15px; }
    .p79-tb .tbb { height: 40px; min-width: 40px; }
    .p79-vers { grid-template-columns: minmax(0, 1fr); }
    .p79-row { grid-template-columns: minmax(0, 1fr); gap: 4px; }
    .p79-dlg, .p79-cons { width: 100%; }
    .p79-nbar .kind, .p79-nbar .pin, .p79-back .bt { display: none; }
    .p79-drw { width: 100vw; top: 64px; border-radius: 16px 16px 0 0; }
    .p79-sh .end { margin-left: 0; width: 100%; }
    .p79-sh .end .btn { height: 40px; }
    .p79-qbox input, .p79-qbox .btn { height: 42px; }
    .p79-panel { padding: 14px 12px 18px; }
  }`;

  // ---------------------------------------------------------------- [sample] data
  const FOLDERS = [["personal", "Personal", 3], ["meetings", "Meetings", 5], ["videos", "Videos", 1], ["clients", "Clients", 1]];
  const NOTES = [
    { id: "inbox", t: "Inbox", f: "Personal", pin: 1, d: "11 Nov 14:02", src: "mac", pv: "14:02 Ask Omar about the venue deposit · 11:40 Idea: a weekly digest email · 09:15 Call the bank about the card" },
    { id: "standup", t: "Thursday standup", f: "Meetings", pin: 1, d: "11 Nov 04:15", dur: "18:04", sum: "ok", pv: "Sara owns the rollout timeline — wants dates by Friday. Ask Omar which scripts still use the old endpoint." },
    { id: "lina", t: "Call with Lina — supplier pricing", f: "Meetings", d: "11 Nov 06:50", dur: "00:20", voices: 1, sum: "stale", pv: "Lina can hold the price until the end of the month if we confirm 400 units." },
    { id: "ar", t: "اجتماع المتابعة الأسبوعي", ar: 1, f: "Meetings", d: "11 Nov 07:11", dur: "26:14", sum: "ok", pv: "تأجيل الإطلاق إلى ٢٤ نوفمبر، وسارة تحدّث صفحة الأسعار قبل الخميس." },
    { id: "offsite", t: "Board offsite — full day", f: "Meetings", d: "11 Nov 02:15", dur: "3:12:00", sum: "run", pv: "No text yet — the AI summary is being written." },
    { id: "lecture", t: "Lecture week 3 — distributed systems", f: "Videos", d: "9 Nov 07:15", dur: "52:10", src: "link", pv: "Consensus, leader election, Raft vs Paxos. Re-watch 31:00 for the log replication example." },
    { id: "trip", t: "Trip packing list", f: "Personal", d: "8 Nov 21:40", pv: "Passport, both chargers, the grey jacket, adapter for the UK sockets." },
    { id: "nour", t: "Client kickoff — Nour Studio", f: "Clients", d: "6 Nov 10:00", dur: "41:30", sum: "ok", pv: "Brand refresh in two phases; first draft on 2 Dec. Karim sends the brief tomorrow." },
    { id: "book", t: "Book notes — Deep Work", f: "Personal", d: "3 Nov 22:05", pv: "Ch. 3: plan every minute of the workday; protect the first two hours." },
    { id: "weekly", t: "Weekly sync — 10 Oct", f: "Meetings", d: "31 Oct 07:15", dur: "23:42", sum: "ok", gone: 1, pv: "Hiring plan for Q1; Lina to draft the job post." },
  ];
  const sumChip = (s) => s === "ok" ? `<span class="p79-chip ok">${ic("spark")}Summary</span>` : s === "stale" ? `<span class="p79-chip amb">${ic("spark")}Out of date</span>` : s === "run" ? `<span class="p79-chip run">${ic("spark")}Writing · part 3 of 12</span>` : "";
  const durChip = (n) => n.dur ? `<span class="p79-chip">${ic("note")}${n.dur}${n.voices ? " · You + Others" : ""}${n.gone ? " · audio deleted" : ""}</span>` : `<span class="p79-chip">${notesI}Text only</span>`;
  const srcChip = (n) => n.src === "mac" ? `<span class="p79-chip ask">${ic("dict")}From Whisper Dictate</span>` : n.src === "link" ? `<span class="p79-chip">${ic("link")}From a link</span>` : "";
  const li = (n, o = {}) => `<li class="p79-li" ${o.cur === n.id ? 'aria-current="true"' : ""}>
      <div class="tt">${n.pin ? pinI : ""}<b ${n.ar ? 'dir="rtl" lang="ar" class="p79-ar"' : ""}>${n.t}</b></div><div class="dt">${n.d}</div>
      ${o.hits ? o.hits.map(([k, x]) => `<div class="hit"><span class="k">${k}</span><span class="x">${x}</span></div>`).join("") : `<div class="pv" ${n.ar ? 'dir="rtl" lang="ar"' : ""}>${n.ar ? AR(n.pv) : n.pv}</div>`}
      <div class="mt">${o.folder !== false ? `<span class="p79-chip">${ic("folder")}${n.f}</span>` : ""}${durChip(n)}${sumChip(n.sum)}${srcChip(n)}</div></li>`;
  const folders = (cur = "all", menu = false, zero = false) => `<nav class="p79-fold" aria-label="Folders">
      <button class="p79-fi" ${cur === "all" ? 'aria-current="true"' : ""}>${notesI}All notes<span class="n">${zero ? 0 : 10}</span></button>
      <div class="g">Folders</div>
      ${FOLDERS.filter(([id]) => !zero || id !== "clients").map(([id, n, c]) => `<button class="p79-fi" ${cur === id ? 'aria-current="true"' : ""}>${ic("folder")}${n}<span class="n">${zero ? 0 : c}</span>${menu && id === "clients" ? `<span class="iconbtn" style="margin-left:6px;width:24px;height:24px">${ic("more")}</span>` : ""}</button>`).join("")}
      <button class="p79-fi add">+ New folder</button><hr>
      <button class="p79-fi" ${cur === "trash" ? 'aria-current="true"' : ""}>${trashI}Trash<span class="n">${zero ? 0 : 1}</span></button></nav>`;
  const fsel = (lab = "All notes · 10") => `<div class="p79-fsel"><span class="p79-sel">${lab}${chev}</span><button class="btn">+ Folder</button></div>`;
  const searchRow = (q = "", meaning = false) => `<div class="p79-wsq"><label class="p79-search">${ic("search")}<input value="${q}" placeholder="Search notes and what was said" aria-label="Search notes and what was said"></label>
      <button type="button" role="switch" aria-checked="${meaning}" class="lswitch${meaning ? " on" : ""}"><span class="ltrack" aria-hidden="true"><i></i></span><span>Search by meaning</span></button>
      <span class="p79-sub">Meaning search covers the recordings; your text is searched by words</span></div>`;

  function sidebar(lit) {
    const nav = $(".nav"), hist = nav && $$("a", nav).find((a) => /History/.test(a.textContent));
    if (hist && !$(".p79-navn")) {
      const a = hist.cloneNode(true);
      a.classList.add("p79-navn");
      a.setAttribute("href", "#/notes");
      a.innerHTML = `${notesI}Notes`;
      hist.after(a);
    }
    const m = $(".mtabs"), mh = m && $$("a", m).find((a) => /History/.test(a.textContent));
    if (mh && !$(".p79-mtn")) { const a = mh.cloneNode(true); a.classList.add("p79-mtn"); a.textContent = "Notes"; a.setAttribute("href", "#/notes"); mh.after(a); }
    if (lit) {
      $$(".nav a, .mtabs a").forEach((a) => a.removeAttribute("aria-current"));
      $$(".p79-navn, .p79-mtn").forEach((a) => a.setAttribute("aria-current", "page"));
    }
  }
  function topbar(h, crumb) { const t = $("header.top h1"); if (t) t.textContent = h; const c = $("header.top .crumb"); if (c) c.textContent = crumb; }

  // ---------------------------------------------------------------- 79-1 workspace
  const prevM = () => `<aside class="p79-prev" aria-label="Preview: Thursday standup"><div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap"><span class="p79-chip">${ic("folder")}Meetings</span><span class="p79-chip">${ic("note")}18:04 · Sara, You, Omar</span><span class="p79-chip ok">${ic("spark")}Summary</span><span style="margin-left:auto;display:flex;gap:8px;align-items:center"><span class="p79-sub">or double-click the row</span><a class="btn sm primary" href="#">Open note</a></span></div>
        <h3>Thursday standup</h3><span class="p79-sub" style="margin-top:-8px">11 Nov 04:15 · standup-thursday.m4a</span>
        <h4>AI summary · purpose</h4><p>Weekly standup to agree the console rollout order and check for blockers.</p>
        <h4>Immediate next steps</h4><ul><li><span class="p79-chip who">Sara</span> Share the rollout timeline for the new console by Friday ${t("00:03")}</li><li>Check which scripts still call the old endpoint ${t("00:09")}</li><li>Send last week's retention numbers to the team</li></ul>
        <h4>Major outcomes</h4><ul><li>The API stays OpenAI-compatible ${t("00:09")}</li><li>Audio is kept 7 days; transcripts are kept ${t("00:16")}</li></ul>
        <h4>Your notes</h4><p>Sara owns the rollout timeline — wants dates by Friday.</p><ul><li>☐ Ask Omar which scripts still use the old endpoint</li><li>☑ Share last week's retention numbers</li></ul>
        <p class="p79-sub" style="margin-top:6px">Read-only preview · edit, ask and export on the note page.</p></aside>`;
  function workspace(kind, state) {
    sidebar(true);
    topbar("Notes", state === "trash" ? "/ Trash" : "/ all notes");
    const main = $("main.page");
    main.id = "p-notes";
    let lhead = `<div class="p79-lh"><b>All notes</b><span>pinned first, then newest</span><span class="end"><span class="p79-sel" style="min-width:0">Newest first${chev}</span></span></div>`;
    let items = NOTES.map((n) => li(n, { cur: kind === "A" || kind === "M" ? "standup" : null })).join("");
    let curF = "all";
    if (state === "empty") {
      items = ""; lhead = "";
    } else if (state === "trash") {
      curF = "trash";
      lhead = `<div class="p79-lh"><b>Trash</b><span>Notes here are deleted for good after 30 days.</span><span class="end"><button class="btn sm ghost danger">Empty Trash…</button></span></div>`;
      items = `<li class="p79-li"><div class="tt"><b>Old interview prep</b></div><div class="dt">deleted 3 Nov</div><div class="pv">Questions for the design lead role; portfolio links.</div><div class="mt"><span class="p79-chip">${ic("folder")}Personal</span><span class="p79-chip">${notesI}Text only</span><span class="p79-chip amb">Deleted for good in 22 days</span><span style="margin-left:auto;display:flex;gap:8px"><button class="btn sm">Restore</button><button class="btn sm ghost danger">Delete forever…</button></span></div></li>`;
    } else if (state === "folder") {
      curF = "clients";
      lhead = `<div class="p79-lh"><b>Clients</b><span>1 note</span></div>`;
      items = li(NOTES.find((n) => n.id === "nour"), { folder: false });
    } else if (state === "loading") {
      items = [1, 2, 3, 4].map(() => `<li class="p79-li"><div class="p79-sk" style="width:${180 + Math.random() * 160}px"></div><div class="p79-sk" style="width:70px"></div><div class="p79-sk pv" style="width:70%;margin-top:6px"></div></li>`).join("");
    } else if (state === "search") {
      lhead = `<div class="p79-lh"><b>3 notes</b><span>· 5 matches for “timeline”, newest first</span><span class="end"><button class="btn sm">Clear</button></span></div>`;
      const s = NOTES.find((n) => n.id === "standup"), o = NOTES.find((n) => n.id === "offsite"), nr = NOTES.find((n) => n.id === "nour");
      items = li(s, { hits: [["Your notes", "Sara owns the rollout <mark>timeline</mark> — wants dates by Friday."], ["Transcript", `${t("00:03")} First item is the deployment <mark>timeline</mark> for the new console.`], ["Summary", "Sara: share the rollout <mark>timeline</mark> for the new console by Friday."]] })
        + li(nr, { hits: [["Transcript", `${t("12:41")} …so the <mark>timeline</mark> is two phases, first draft on the second of December.`]] })
        + li(o, { hits: [["Title", "Board offsite — full day"], ["Transcript", `${t("1:47:10")} Let's park the hiring <mark>timeline</mark> until after lunch.`]] });
    }
    const list = state === "empty"
      ? `<div class="sempty"><div class="ic">${notesI}</div><h3>No notes yet</h3><p>Every recording you make, upload or import from a link gets a note here. You can also write one without audio.</p><p style="margin-top:14px"><button class="btn primary">+ New note</button></p></div>`
      : `<div>${lhead}<ul class="p79-list">${items}</ul></div>`;
    const menu = state === "folder" ? `<div class="p79-menu" style="left:200px;top:300px"><button>Rename</button><button>Move up</button><hr><button class="red">${trashI}Delete folder…</button><div class="mv">Its 1 note moves to<span class="p79-sel">Personal${chev}</span><button class="btn sm dangerfill" style="justify-self:start">Delete folder</button></div></div>` : "";
    const showPrev = (kind === "A" || kind === "M") && !["empty", "trash", "folder", "loading"].includes(state);
    const prev = showPrev && kind === "M" ? prevM() : showPrev ? `<aside class="p79-prev"><div style="display:flex;gap:8px;align-items:center"><span class="p79-chip">${ic("folder")}Meetings</span><span class="p79-chip">${ic("note")}18:04</span><span style="margin-left:auto"><a class="btn sm primary" href="#">Open note</a></span></div>
        <h3>Thursday standup</h3><h4>Your notes</h4><p>Sara owns the rollout timeline — wants dates by Friday.<br>Ask Omar which scripts still use the old endpoint.</p>
        <h4>AI summary · purpose</h4><p>Weekly standup to agree the console rollout order and check for blockers.</p><h4>Next steps</h4><ul><li>Sara: share the rollout timeline by Friday ${t("00:03")}</li><li>Check the scripts that call /v1 after the update ${t("00:09")}</li></ul></aside>` : "";
    const body = kind === "C"
      ? `${searchRow()}<div class="p79-chips"><div class="seg" role="group"><button aria-pressed="true">All 10</button><button aria-pressed="false">Personal 3</button><button aria-pressed="false">Meetings 5</button><button aria-pressed="false">Videos 1</button><button aria-pressed="false">Clients 1</button><button aria-pressed="false">Trash 1</button></div><button class="btn sm addbtn">+ Folder</button><span class="iconbtn" title="Folder actions">${ic("more")}</span></div><div class="p79-wsb one">${list}</div>`
      : `${searchRow(state === "search" ? "timeline" : "")}${fsel(state === "trash" ? "Trash · 1" : state === "folder" ? "Clients · 1" : state === "empty" ? "All notes · 0" : "All notes · 10")}<div class="p79-wsb${kind === "A" ? " three" : kind === "M" ? " mix" : ""}" style="position:relative">${folders(curF, state === "folder", state === "empty")}${list}${prev}${menu}</div>`;
    main.innerHTML = `<section class="card p79-ws" aria-labelledby="h-notes"><div class="ch"><h2 id="h-notes">Notes</h2><span class="p79-sub">${state === "empty" ? "" : "10 notes · 4 folders"}</span><span class="end"><button class="btn sm primary">+ New note</button></span></div>${body}</section>`;
  }

  // ---------------------------------------------------------------- 79-2 hub (A) / page (B)
  const nbar = (o = {}) => `<div class="p79-nbar"><span class="kind">Note</span><button class="btn sm ghost">${ic("folder")}${o.folder || "Meetings"}${chev}</button><span class="ntitle" title="Rename">${o.title || "Thursday standup"}</span><button class="iconbtn pin" title="Pinned" aria-pressed="true">${pinI}</button>
      <span class="end">${o.ask ? `<button class="btn sm">${ic("ask")}Ask</button>` : ""}<button class="btn sm">${shareI}Share</button><button class="iconbtn" aria-label="More note actions">${ic("more")}</button></span></div>`;
  function hubTabs(card, tab, opts = {}) {
    const strip = $(".jtabs .sttabs", card);
    if (!strip) return;
    const T = opts.noaudio ? [["notes", "Your notes"], ["summary", "AI Summary"]] : [["transcript", "Transcript"], ["notes", "Your notes"], ["summary", "AI Summary"], ["compare", "Compare models"], ["cleanup", "Clean up"]];
    strip.innerHTML = T.map(([id, l]) => `<button type="button" role="tab" id="jtab-${id}" aria-selected="${id === tab}" tabindex="${id === tab ? 0 : -1}">${l}</button>`).join("");
  }
  function hubPanel(card, html) {
    $$(".jpanel", card).forEach((p) => (p.hidden = true));
    const d = document.createElement("div");
    d.className = "jpanel p79-panel";
    d.setAttribute("role", "tabpanel");
    d.innerHTML = html;
    card.appendChild(d);
    return d;
  }
  function hubA(state) {
    sidebar(true);
    const card = $("section.card.job");
    if (!card) return;
    card.insertAdjacentHTML("afterbegin", nbar({ ask: S.askDrawer }));
    const tab = S.tab || (state === "noaudio" ? "notes" : "transcript");
    if (state === "noaudio") {
      topbar("Notes", "/ Personal / Trip packing list");
      $(".p79-nbar .ntitle", card).textContent = "Trip packing list";
      $(".p79-nbar .btn.ghost", card).innerHTML = `${ic("folder")}Personal${chev}`;
      const jh = $(".ch.jh", card); if (jh) jh.remove();
      hubTabs(card, tab, { noaudio: true });
      hubPanel(card, editorHTML("A", "saved", true));
      return;
    }
    topbar("Notes", "/ Meetings / Thursday standup");
    hubTabs(card, tab);
    if (state === "deleted") {
      topbar("Notes", "/ Meetings / Design review — 28 Oct");
      $(".p79-nbar .ntitle", card).textContent = "Design review — 28 Oct";
      const jh = $(".ch.jh", card);
      if (jh) jh.outerHTML = `<div class="ch jh"><span class="fic">${ic("note", 12)}</span><div class="fname"><h2 class="fn">design-review-oct-28.m4a</h2><small>Recording deleted 4 Nov — your notes, the AI summary and questions are kept.</small></div></div>`;
      hubTabs(card, "notes", { noaudio: true });
      hubPanel(card, editorHTML("A", "saved"));
    }
  }
  function pageB() {
    sidebar(true);
    topbar("Notes", "/ Meetings / Thursday standup");
    const main = $("main.page");
    main.id = "p-note";
    main.innerHTML = `<section class="card">${nbar()}<div class="p79-panel"><div class="p79-split b">
        <div class="p79-card"><div class="ch"><h2>Your notes</h2><span class="end"><span class="p79-save"><i class="d"></i>Saved 14:02</span></span></div>${editorHTML("A", "saved", false, true)}</div>
        <div class="p79-card"><div class="ch"><h2>AI summary</h2><span class="end"><button class="btn sm">Regenerate</button></span></div><div class="bd">${summaryBody("compact")}</div></div></div>
        <div class="p79-card" style="margin-top:18px"><div class="ch"><h2>Recording</h2><span class="p79-sub">standup-thursday.m4a · 18:04 · English</span><span class="end"><a class="btn sm" href="#">Open transcript page ↗</a></span></div><div class="bd">
          <div class="p79-mini"><span class="pl">${ic("play")}</span><span class="mono" style="font-size:12px">0:00</span><span class="tr"></span><span class="mono" style="font-size:12px">18:04</span></div>
          ${$("#p78-css")
            // #78-1 C (owner, 11 Nov): the transcript is chat bubbles — the same classes as the transcript page
            ? `<ol class="segs p78-chat" style="list-style:none;margin:0;padding:0">${[["s1", "Sara", "00:00", "Okay, let's get started with the weekly sync.", 0], ["s1", "", "00:03", "First item is the deployment timeline for the new console.", 1], ["s2", "You", "00:09", "We agreed the API stays OpenAI-compatible so existing scripts keep working.", 0], ["s3", "Omar", "00:16", "Retention is seven days for audio, transcripts are kept.", 0]].map(([k, n, a, b, c]) => { const cl = k === "s2" ? "p78-cyou p78-me" : k === "s1" ? "p78-c1" : "p78-c3"; return `<li data-idx="${a}" class="${cl}${c ? " p78-cont" : ""}">${n ? `<span class="p78-bn ${cl.split(" ")[0]}">${n}</span>` : ""}<span class="ts mono">${a}</span><p>${b}</p></li>`; }).join("")}</ol>`
            : [["00:00", "Okay, let's get started with the weekly sync."], ["00:03", "First item is the deployment timeline for the new console."], ["00:09", "We agreed the API stays OpenAI-compatible so existing scripts keep working."], ["00:16", "Retention is seven days for audio, transcripts are kept."]].map(([a, b]) => `<div class="p79-tline"><span class="tm">${a}</span><span>${b}</span></div>`).join("")}
          <p class="p79-sub" style="margin:8px 0 0">Compare models and Clean up stay on the transcript page.</p></div></div></div></section>`;
  }

  // ---------------------------------------------------------------- 79-3 editor
  function editorHTML(kind, state, noaudio, bare) {
    const save = state === "saving" ? `<span class="p79-save run"><i class="d"></i>Saving…</span>` : state === "failed" ? `<span class="p79-save bad"><i class="d"></i>Not saved — retrying</span>` : `<span class="p79-save"><i class="d"></i>Saved 14:02</span>`;
    const vers = `<button class="btn sm">${ic("hist")}Versions · 12</button>`;
    const content = noaudio
      ? `<h3>Before the trip</h3><ul class="ck"><li class="on"><i></i><span>Passport</span></li><li><i></i><span>Both chargers + the UK adapter</span></li><li><i></i><span>The grey jacket</span></li></ul><p>Hotel check-in after 15:00 — <a>booking link</a>.</p>`
      : `<h3>Agenda</h3><ul><li>Rollout timeline for the new console</li><li>Scripts that call <code>/v1</code></li></ul><h3>My notes</h3><p>Sara owns the rollout timeline — wants dates by Friday.</p><ul class="ck"><li><i></i><span>Ask Omar which scripts still use the old endpoint</span></li><li class="on"><i></i><span>Share last week's retention numbers</span></li></ul><p>Follow up next Thursday<span class="caret"></span></p>`;
    const marks = noaudio ? "" : `<div class="p79-marks"><h4>Marks from the recording</h4><div>${t("00:16")} retention</div><div>${t("00:27")} worker stable on the GPU</div></div>`;
    const md = `## Agenda\n- Rollout timeline for the new console\n- Scripts that call \`/v1\`\n\n## My notes\nSara owns the rollout timeline — wants dates by Friday.\n- [ ] Ask Omar which scripts still use the old endpoint\n- [x] Share last week's retention numbers\n\nFollow up next Thursday`;
    const tbA = `<div class="p79-tb" role="toolbar" aria-label="Formatting"><button class="tbb" title="Heading">H</button><button class="tbb" title="Bold"><b>B</b></button><button class="tbb" title="Italic"><i style="font-family:serif">I</i></button><span class="sep"></span><button class="tbb" title="Bulleted list">•≡</button><button class="tbb" title="Checklist">☐</button><button class="tbb" title="Link">${ic("link")}</button>${bare ? "" : `<span class="end">${save}${vers}</span>`}</div>`;
    const tbB = `<div class="p79-tb"><div class="seg" role="group" aria-label="Editor view"><button aria-pressed="true">Write</button><button aria-pressed="false">Preview</button></div><span class="p79-sub" style="margin-left:8px">Markdown: ## heading · - list · - [ ] task</span>${bare ? "" : `<span class="end">${save}${vers}</span>`}</div>`;
    const body = kind === "B" ? `<div class="p79-body p79-md">${md}<span class="caret"></span></div>` : `<div class="p79-body" contenteditable="true" aria-label="Your notes">${content}${marks}</div>`;
    const ed = `<div class="p79-ed">${kind === "B" ? tbB : tbA}${body}</div>`;
    if (bare) return `<div class="p79-ed" style="border:0">${kind === "B" ? tbB : tbA}${body}</div>`;
    const strip = state === "conflict" ? `<div class="p79-strip amb" style="margin-bottom:12px">${ic("alert")}<span><b>Changed in another tab at 14:05.</b> Your typing here is not saved yet.</span><span class="end"><button class="btn sm">Show theirs</button><button class="btn sm primary">Keep mine</button></span></div>`
      : state === "failed" ? `<div class="p79-strip bad" style="margin-bottom:12px">${ic("alert")}<span><b>Couldn't save</b> — the app isn't answering. Your text stays in this tab; it retries every 5 s.</span><span class="end"><button class="btn sm">Try again</button></span></div>` : "";
    if (state === "versions") {
      return `<div class="p79-ed p79-vers"><div>${tbA}<div class="p79-strip info" style="margin:12px 16px 0">${infoI}<span>Viewing the version from <b>Yesterday 17:12</b> — read-only.</span><span class="end"><button class="btn sm primary">Restore this version</button></span></div><div class="p79-body" style="opacity:.9"><h3>Agenda</h3><ul><li>Rollout timeline for the new console</li></ul><h3>My notes</h3><p>Sara owns the rollout timeline.</p></div></div>
        <aside class="p79-vlist" aria-label="Versions"><div class="vh">Versions<span class="p79-sub" style="font-weight:400">last 20 kept</span><button class="iconbtn" aria-label="Close versions">${ic("x")}</button></div>
        ${[["Now", "current · 412 characters", 0], ["Today 13:40", "398 characters", 0], ["Yesterday 17:12", "201 characters", 1], ["Yesterday 16:55", "188 characters", 0], ["10 Nov 09:03", "64 characters · first save", 0]].map(([a, b, c]) => `<div class="p79-v" ${c ? 'aria-current="true"' : ""}><b>${a}</b><span class="p79-sub">${b}</span></div>`).join("")}</aside></div>`;
    }
    if (state === "empty") return `<div class="p79-ed">${tbA}<div class="p79-body"><span class="caret"></span><span style="color:var(--faint)"> Write your notes — agenda, decisions, to-dos. They feed the AI summary.</span>${marks}</div></div>`;
    return `${strip}${ed}`;
  }
  function editor(kind, state) {
    const card = $("section.card.job");
    if (!card) return;
    if (!$(".p79-nbar")) hubA("");
    hubTabs(card, "notes");
    hubPanel(card, editorHTML(kind, state || "saved"));
  }

  // ---------------------------------------------------------------- 79-4 summary
  function summaryBody(mode, state) {
    if (mode === "ar") return `<div class="p79-sum" dir="rtl" lang="ar">
        <div class="p79-sh"><div><h3>${ic("spark")}<span class="p79-ar">ملخّص بالذكاء الاصطناعي</span></h3><div class="meta" dir="ltr">sample-7b-instruct · local · 11 Nov 07:20 · 26 min recording</div></div>
        <span class="end" dir="ltr"><span class="p79-sub">Summary language</span><div class="seg" role="group"><button aria-pressed="true">${AR("العربية")}</button><button aria-pressed="false">English</button></div><button class="btn sm">${ic("copy")}Copy</button><button class="btn sm">Regenerate</button></span></div>
        <div class="p79-sec"><h4>الغرض</h4><p>اجتماع أسبوعي لمراجعة موعد الإطلاق وتوزيع المهام.</p></div>
        <div class="p79-sec"><h4>المواضيع الرئيسية</h4><ul><li>موعد الإطلاق</li><li>صفحة الأسعار</li><li>اختبار الجودة</li></ul></div>
        <div class="p79-sec"><h4>النتائج والقرارات</h4><ul><li>تأجيل الإطلاق إلى ٢٤ نوفمبر لإتاحة أسبوع إضافي للاختبار ${t("03:12")}</li></ul></div>
        <div class="p79-sec"><h4>الخطوات التالية</h4><ul class="steps"><li><span class="p79-chip who">سارة</span> تحديث صفحة الأسعار قبل الخميس ${t("08:40")}</li><li>تأكيد الموعد الجديد مع فريق الاختبار ${t("11:05")}</li></ul></div>
        <div class="p79-sec"><h4>النقاش</h4><ul><li>الفريق يحتاج أسبوعًا إضافيًا للاختبار ${t("02:30")}</li><li>هل نُبقي الباقة المجانية للفرق الحالية؟ لم يُحسم ${t("15:52")}</li></ul></div>
        <div class="p79-foot" dir="ltr">${infoI}AI summary — check it against the transcript.</div></div>`;
    const head = (extra = "") => `<div class="p79-sh"><div><h3>${ic("spark")}AI summary</h3><div class="meta">${state === "cloud" ? `<span class="p79-chip">${cloudI}cloud · OpenAI</span> gpt-5-mini` : "sample-7b-instruct · local"} · 11 Nov 14:06 · from your notes, 2 marks and the 18 min transcript</div></div>
        <span class="end">${extra}<button class="btn sm">${ic("copy")}Copy${chev}</button><button class="btn sm">${ic("restart")}Regenerate</button>${S.emailBtn ? `<button class="btn sm">${mailI}Follow-up email</button>` : ""}</span></div>`;
    const secs = `
        <div class="p79-sec"><h4>Purpose<button class="cp">Copy</button></h4><p>Weekly standup to agree the console rollout order and check for blockers.</p></div>
        <div class="p79-sec"><h4>Key subjects<button class="cp">Copy</button></h4><ul><li>Deployment timeline for the new console</li><li>Keeping the API OpenAI-compatible</li><li>Audio retention</li><li>Worker stability on the GPU</li></ul></div>
        <div class="p79-sec"><h4>Major outcomes / decisions<button class="cp">Copy</button></h4><ul><li>The API stays OpenAI-compatible, so existing scripts keep working ${t("00:09")}</li><li>Audio is kept 7 days; transcripts are kept ${t("00:16")}</li><li>No blockers raised ${t("00:27")}</li></ul></div>
        <div class="p79-sec"><h4>Immediate next steps<button class="cp">Copy</button></h4><ul class="steps"><li><span class="p79-chip who">Sara</span> Share the rollout timeline for the new console by Friday ${t("00:03")}</li><li>Check which scripts still call the old endpoint ${t("00:09")}</li><li>Send last week's retention numbers to the team</li></ul></div>
        <div class="p79-sec"><h4>Discussion<button class="cp">Copy</button></h4><ul><li>The timeline for the new console comes first ${t("00:03")}</li><li>Keeping the API compatible avoids breaking scripts ${t("00:09")}</li><li>The worker is stable on the GPU ${t("00:27")}</li></ul></div>
        <div class="p79-foot">${infoI}AI summary — check it against the transcript.${state === "flags" ? ` <span class="p79-chip amb">numbers not checked</span><span class="p79-chip amb">1 owner removed — not named in the recording</span>` : ""}</div>`;
    if (mode === "compact") return `<div class="p79-sum" style="gap:10px"><div class="p79-sec" style="border:0;padding:0"><h4>Purpose</h4><p>Weekly standup to agree the console rollout order and check for blockers.</p></div><div class="p79-sec"><h4>Immediate next steps</h4><ul class="steps"><li><span class="p79-chip who">Sara</span> Share the rollout timeline by Friday ${t("00:03")}</li><li>Check which scripts still call the old endpoint ${t("00:09")}</li></ul></div><div class="p79-sec"><h4>Major outcomes</h4><ul><li>The API stays OpenAI-compatible ${t("00:09")}</li></ul></div></div>`;
    const sempty = (h, p, btn, hint) => `<div class="sempty"><div class="ic">${ic("spark")}</div><h3>${h}</h3><p>${p}</p><p style="margin-top:14px">${btn}</p>${hint ? `<p class="hint2" style="margin-top:8px">${hint}</p>` : ""}</div>`;
    if (state === "empty") return sempty("No summary yet", "Purpose, key subjects, decisions, next steps and the discussion — from your notes, your marks and the transcript.", `<button class="btn primary">${ic("spark")}Write summary</button>`, "sample-7b-instruct · local · about 1 min for 18 min of audio");
    if (state === "nomodel") return sempty("No text model", "Summaries, questions and the follow-up email use your text model. Set one up first.", `<a class="btn primary" href="#">Open System → Text &amp; documents</a>`, "");
    if (state === "cloudempty") return sempty("No summary yet", "Purpose, key subjects, decisions, next steps and the discussion — from your notes, your marks and the transcript.", `<button class="btn primary">${ic("spark")}Write summary</button>`, `${cloudI.replace('class="i"', 'class="i" style="width:12px;height:12px;vertical-align:-2px"')} Cloud text model (OpenAI): the transcript text leaves this machine.`);
    if (state === "running") return `<div class="p79-sum"><div class="p79-sh"><div><h3>${ic("spark")}AI summary</h3><div class="meta">sample-7b-instruct · local</div></div></div>
        <div class="p79-card"><div class="bd" style="display:grid;gap:9px"><div style="display:flex;align-items:center;gap:10px"><b style="font-size:13px">Writing summary · part 2 of 4</b><span class="p79-sub">about 40 s left</span><span style="margin-left:auto"><button class="btn sm">Cancel</button></span></div><div class="p79-bar"><i style="width:45%"></i></div><span class="p79-sub">Reading 18 min of transcript in 4 parts, then merging. You can leave this page.</span></div></div></div>`;
    const strip = state === "stale" ? `<div class="p79-strip amb">${ic("alert")}<span><b>Out of date</b> — your notes changed since this summary (14:06).</span><span class="end"><button class="btn sm primary">${ic("restart")}Regenerate</button></span></div>`
      : state === "failed" ? `<div class="p79-strip bad">${ic("alert")}<span><b>The new summary didn't pass its checks</b> (a section was missing). The previous summary below is kept.</span><span class="end"><button class="btn sm">Try again</button></span></div>` : "";
    return `<div class="p79-sum">${head()}${strip}${secs}</div>`;
  }
  function summary(state) {
    const card = $("section.card.job");
    if (!card) return;
    // 79-4 alone (no 79-2 base): drawn in today's Summary tab, the strip unchanged — the panel is the same in A and B.
    const inPlace = !(S.base || []).includes("hubA") && !$(".p79-nbar");
    let p;
    if (inPlace) {
      p = $("#jpanel-summary", card);
      if (!p) return;
      p.classList.add("p79-panel");
      p.innerHTML = summaryBody(state === "ar" ? "ar" : "full", state || "done");
    } else {
      hubTabs(card, "summary");
      p = hubPanel(card, summaryBody(state === "ar" ? "ar" : "full", state || "done"));
    }
    if (state === "ar") return;
    if (S.askCol) {
      const sum = $(".p79-sum", p);
      const wrap = document.createElement("div");
      wrap.className = "p79-split";
      sum.replaceWith(wrap);
      wrap.appendChild(sum);
      wrap.insertAdjacentHTML("beforeend", `<div class="p79-card" style="position:sticky;top:12px"><div class="bd">${askHTML(S.askState)}</div></div>`);
    }
  }

  // ---------------------------------------------------------------- 79-5 ask
  function askHTML(state) {
    const q1 = `<div class="p79-qa"><div class="q">Who owns the rollout timeline, and by when?</div><div class="a">Sara owns it and wants dates by Friday<sup>1</sup>. The meeting put the timeline first on the agenda<sup>2</sup>.</div>
        <div class="p79-cites"><div class="p79-cite"><b>1</b><span>Your notes · “Sara owns the rollout timeline — wants dates by Friday.”</span></div><div class="p79-cite"><b>2</b>${t("00:03")}<span>“First item is the deployment timeline for the new console.”</span></div></div>
        <div class="m">sample-7b-instruct · local · 5.8 s<span class="end"><button class="btn sm">${ic("copy")}Copy</button></span></div></div>`;
    const q2 = `<div class="p79-qa"><div class="q">Did anyone mention the budget?</div><div class="a none">Not in this note. Neither your notes nor the transcript talk about a budget.</div><div class="m">sample-7b-instruct · local · 3.1 s</div></div>`;
    const run = `<div class="p79-qa"><div class="q">What did we decide about retention?</div><div class="a" style="display:flex;gap:8px;align-items:center"><span class="p79-chip run">Answering…</span><span class="p79-sub">reading 4 passages</span></div></div>`;
    const box = (dis) => `<div class="p79-qbox"><input placeholder="Ask about this note…" aria-label="Ask about this note" ${dis ? "disabled" : ""}><button class="btn ${dis ? "" : "primary"}" ${dis ? "disabled" : ""}>Ask</button></div>`;
    const head = `<div class="ah">${ic("ask")}Ask your note<span class="end p79-sub" style="font-weight:400">answers from this note only</span></div>`;
    if (state === "nomodel") return `<div class="p79-ask">${head}${box(true)}<div class="p79-strip info">${infoI}<span>No text model — set one in <a href="#" style="color:var(--primary);font-weight:600">System → Text &amp; documents</a>.</span></div></div>`;
    if (state === "empty") return `<div class="p79-ask">${head}${box()}<p class="p79-sub" style="margin:0">Try “What did we decide?” or “Who said they'd do what?”. Each answer points to the lines it used.</p></div>`;
    return `<div class="p79-ask">${head}${box()}${state === "running" ? run : ""}${q1}${q2}<button class="btn sm ghost" style="justify-self:start">Show 3 earlier questions</button></div>`;
  }
  // ---------------------------------------------------------------- 79-16 chat with your notes
  const CHAT_CSS = `
  .p79-chat { display: flex; flex-direction: column; gap: 10px; min-width: 0; }
  .p79-chat .chh { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; font-weight: 600; font-size: 14px; }
  .p79-chat .chh .i { color: var(--ask); width: 16px; height: 16px; }
  .p79-chat .chh .end { margin-left: auto; display: flex; gap: 8px; align-items: center; }
  .p79-thread { display: flex; flex-direction: column; gap: 10px; }
  .p79-msg { max-width: 92%; padding: 9px 12px; border-radius: 14px; font-size: 13.5px; line-height: 1.55; }
  .p79-msg.me { align-self: flex-end; background: var(--primary-soft); border: 1px solid var(--primary-soft-border); border-bottom-right-radius: 4px; color: var(--text); }
  .p79-msg.ai { align-self: flex-start; background: var(--surface); border: 1px solid var(--border); border-bottom-left-radius: 4px; color: var(--text); display: grid; gap: 7px; }
  .p79-msg.ai.none { font-style: italic; color: var(--text-2); }
  .p79-msg sup { font: 700 10px var(--sans); color: var(--ask); background: var(--ask-soft); border-radius: 4px; padding: 0 3px; margin: 0 1px; }
  .p79-msg .m { font-size: 11.5px; color: var(--muted); display: flex; gap: 8px; align-items: center; font-style: normal; }
  .p79-ctx { align-self: center; font-size: 11.5px; color: var(--muted); }
  .p79-comp { display: flex; gap: 8px; align-items: flex-end; border-top: 1px solid var(--border); padding-top: 10px; }
  .p79-comp .ta { flex: 1; min-width: 0; min-height: 38px; border: 1px solid var(--border-strong); border-radius: var(--r-ctl); background: var(--surface); padding: 9px 11px; font-size: 13px; color: var(--faint); }
  .p79-scope { display: inline-flex; align-items: center; gap: 6px; height: 28px; padding: 0 9px; border: 1px solid var(--border-strong); border-radius: var(--r-ctl); background: var(--surface); font-size: 12px; font-weight: 600; color: var(--text); }
  .p79-ptabs { display: flex; gap: 8px; align-items: center; margin-bottom: 4px; }
  .p79-cite .nt { font-weight: 600; color: var(--text-2); flex: none; }
  .p79-threads { border: 1px solid var(--border-strong); border-radius: 10px; background: var(--surface); box-shadow: 0 12px 32px rgba(16,24,40,.16); padding: 5px; display: grid; }
  .p79-threads button { display: grid; text-align: left; gap: 1px; padding: 7px 10px; border: 0; background: none; border-radius: 7px; font-size: 12.5px; color: var(--text); }
  .p79-threads button.on { background: var(--inset); }
  .p79-threads button span { font-size: 11.5px; color: var(--muted); }
  @media (max-width: 700px) { .p79-comp .ta, .p79-comp .btn { min-height: 42px; } .p79-msg { max-width: 100%; } }`;
  const cloudLine = `<div class="p79-strip info" style="padding:7px 10px;font-size:12px">${cloudI}<span>Cloud text model (OpenAI): your notes and transcripts leave this machine for each answer.</span></div>`;
  function chatNoteHTML(state) {
    const head = `<div class="chh">${ic("ask")}Chat about this note<span class="end"><span class="p79-scope" title="Saved chats on this note">${ic("hist", 12)}Chats · 3${chev}</span><button class="btn sm">+ New chat</button></span></div>`;
    const threads = state === "threads" ? `<div class="p79-threads"><button class="on"><b>Rollout timeline</b><span>today 14:12 · 4 messages</span></button><button><b>Retention numbers</b><span>today 10:05 · 2 messages</span></button><button><b>Who checks the scripts?</b><span>yesterday · 6 messages</span></button></div>` : "";
    const msgs = state === "notfound"
      ? `<div class="p79-msg me">Did anyone mention the budget?</div><div class="p79-msg ai none">I couldn't find that in this note — neither your notes nor the transcript talk about a budget.<div class="m">sample-7b-instruct · local · 3.1 s</div></div>`
      : `<div class="p79-msg me">Who owns the rollout timeline, and by when?</div>
        <div class="p79-msg ai"><span>Sara owns it and will share dates by Friday<sup>1</sup><sup>2</sup>.</span><div class="p79-cites"><div class="p79-cite"><b>1</b><span>Your notes · “Sara owns the rollout timeline — wants dates by Friday.”</span></div><div class="p79-cite"><b>2</b>${t("00:36")}<span>Sara: “I'll share the rollout timeline by Friday.”</span></div></div><div class="m">sample-7b-instruct · local · 5.8 s</div></div>
        <div class="p79-msg me">And who is checking the scripts?</div>
        <div class="p79-msg ai"><span>Nobody took it yet. Omar asked for the list of scripts that call the old endpoint<sup>3</sup>; it's an open next step in the summary<sup>4</sup>.</span><div class="p79-cites"><div class="p79-cite"><b>3</b>${t("00:31")}<span>Omar: “I still need the list of scripts that call the old endpoint.”</span></div><div class="p79-cite"><b>4</b><span>AI summary · Immediate next steps</span></div></div><div class="m">sample-7b-instruct · local · 4.2 s · follows on from the question above<span style="margin-left:auto"><button class="btn sm">${ic("copy")}Copy</button></span></div></div>`;
    const running = state === "running" ? `<div class="p79-msg me">Summarise what Omar said.</div><div class="p79-msg ai"><span class="p79-chip run">Answering…</span></div>` : "";
    return `<div class="p79-chat">${head}${threads}<div class="p79-ctx">Answers come only from this note · the chat is saved with it</div><div class="p79-thread">${msgs}${running}</div>${state === "cloud" ? cloudLine : ""}<div class="p79-comp"><div class="ta">Ask a follow-up…</div><button class="btn primary">Send</button></div></div>`;
  }
  function chatNote(state) {
    if (!$("#p79-chat-css")) { const st = document.createElement("style"); st.id = "p79-chat-css"; st.textContent = CHAT_CSS; document.head.appendChild(st); }
    S.askCol = 1; S.askState = "done";
    summary("done");
    const card = $(".p79-split > .p79-card .bd");
    if (card) card.innerHTML = chatNoteHTML(state);
  }
  function chatNotesHTML(state, scope) {
    const sc = scope || "All notes · 10";
    const head = `<div class="chh">${ic("ask")}Chat with your notes<span class="end"><span class="p79-scope">${ic("folder", 12)}${sc}${chev}</span><button class="btn sm">+ New chat</button></span></div>`;
    const msgs = state === "notfound"
      ? `<div class="p79-msg me">Did anyone mention the office move?</div><div class="p79-msg ai none">I couldn't find that in your notes. I looked through ${sc.replace(" · ", " (")} notes)${sc.startsWith("All") ? ", every folder" : ""} — notes, summaries and transcripts.<div class="m">sample-7b-instruct · local · 6.4 s</div></div>`
      : `<div class="p79-msg me">What did we decide about the launch date?</div>
        <div class="p79-msg ai"><span>The launch moved to 24 Nov so QA gets one more week<sup>1</sup>. For the new console the dates are still open — Sara shares the rollout timeline by Friday<sup>2</sup>.</span>
          <div class="p79-cites"><div class="p79-cite"><b>1</b><span class="nt" dir="rtl" lang="ar">اجتماع المتابعة الأسبوعي</span>${t("03:12")}<span dir="rtl" lang="ar" class="p79-ar">“تأجيل الإطلاق إلى ٢٤ نوفمبر…”</span></div><div class="p79-cite"><b>2</b><span class="nt">Thursday standup</span>${t("00:36")}<span>Sara: “I'll share the rollout timeline by Friday.”</span></div></div>
          <div class="m">sample-7b-instruct · local · 9.2 s · searched 10 notes</div></div>
        <div class="p79-msg me">Who owns the pricing page?</div>
        <div class="p79-msg ai"><span>Sara — she updates the pricing page before Thursday<sup>3</sup>.</span><div class="p79-cites"><div class="p79-cite"><b>3</b><span class="nt" dir="rtl" lang="ar">اجتماع المتابعة الأسبوعي</span>${t("08:40")}<span>AI summary · next steps</span></div></div><div class="m">sample-7b-instruct · local · 4.0 s</div></div>`;
    return `<div class="p79-chat">${head}<div class="p79-ctx">Answers come only from your notes, their summaries and transcripts · every claim is cited</div><div class="p79-thread">${msgs}</div>${state === "cloud" ? cloudLine : ""}<div class="p79-comp"><div class="ta">Ask your notes…</div><button class="btn primary">Send</button></div></div>`;
  }
  function chatNotes(state) {
    if (!$("#p79-chat-css")) { const st = document.createElement("style"); st.id = "p79-chat-css"; st.textContent = CHAT_CSS; document.head.appendChild(st); }
    if (!$(".p79-ws")) workspace("M", "");
    const end = $(".p79-ws .ch .end");
    if (end && !$(".p79-chatbtn")) end.insertAdjacentHTML("afterbegin", `<button class="btn sm p79-chatbtn" style="box-shadow:0 0 0 2px var(--ask)">${ic("ask")}Chat</button>`);
    const scope = state === "folder" ? "Meetings · 5" : null;
    if (state === "folder") { $$(".p79-fi").forEach((b) => b.removeAttribute("aria-current")); const f = $$(".p79-fi").find((b) => /Meetings/.test(b.textContent)); if (f) f.setAttribute("aria-current", "true"); }
    const pane = $(".p79-wsb.mix .p79-prev");
    if (innerWidth >= 1600 && pane) {
      pane.innerHTML = `<div class="p79-ptabs"><div class="seg" role="tablist" aria-label="Right pane"><button aria-pressed="false">Preview</button><button aria-pressed="true">Chat</button></div></div>${chatNotesHTML(state, scope)}`;
    } else {
      document.body.insertAdjacentHTML("beforeend", `<div class="p79-drw-back"></div><aside class="p79-drw" role="dialog" aria-label="Chat with your notes"><div class="dh">${ic("ask")}Chat with your notes<button class="iconbtn" aria-label="Close">${ic("x")}</button></div><div class="db">${chatNotesHTML(state, scope).replace(/<div class="chh">[\s\S]*?Chat with your notes/, '<div class="chh">')}</div></aside>`);
    }
  }

  function askDrawer(state) {
    document.body.insertAdjacentHTML("beforeend", `<div class="p79-drw-back"></div><aside class="p79-drw" role="dialog" aria-label="Ask your note"><div class="dh">${ic("ask")}Ask your note · Thursday standup<button class="iconbtn" aria-label="Close">${ic("x")}</button></div><div class="db">${askHTML(state).replace(/<div class="ah">.*?<\/div>/, "")}</div></aside>`);
  }

  // ---------------------------------------------------------------- 79-6 email
  const EMAIL = `Hi all,\n\nThanks for today's standup. A short recap:\n\n• The API stays OpenAI-compatible, so existing scripts keep working.\n• Audio is kept for 7 days; transcripts are kept.\n\nNext steps\n• Sara — share the rollout timeline for the new console by Friday.\n• Check which scripts still call the old endpoint.\n\nBest regards`;
  function emailForm(state) {
    const body = state === "running" ? `<div class="p79-ta" style="display:grid;place-items:center;color:var(--muted)"><span><span class="p79-chip run">Writing the draft…</span></span></div>` : `<div class="p79-ta">${state === "casual" ? EMAIL.replace("Hi all,", "Hey all,").replace("Best regards", "Thanks!").replace("A short recap", "Quick recap") : EMAIL}</div>`;
    return `<div class="p79-row"><span class="lab">Tone</span><div class="seg" role="group" style="justify-self:start"><button aria-pressed="${state !== "casual"}">Formal</button><button aria-pressed="${state === "casual"}">Casual</button></div></div>
      <div class="p79-row"><label>To</label><span class="p79-in ph">Add addresses — optional, the app never fills them</span></div>
      <div class="p79-row"><label>Subject</label><span class="p79-in">Thursday standup — recap and next steps</span></div>
      ${body}
      ${state === "long" ? `<div class="p79-strip info">${infoI}<span>Too long for a mail link — use <b>Copy</b> and paste it into your mail.</span></div>` : ""}
      <div class="p79-nosend">${ic("check")}Nothing is sent by this app — you send it from your own mail.</div>`;
  }
  function emailFoot(state) {
    const dis = state === "long" ? "disabled" : "";
    return `<button class="btn">${ic("restart")}Rewrite</button><span style="flex:1"></span><button class="btn" ${dis}>Open in mail app</button><button class="btn" ${dis}>Open in Gmail ↗</button><button class="btn primary">${ic("copy")}Copy</button>`;
  }
  function emailA(state) {
    document.body.insertAdjacentHTML("beforeend", `<div class="li-back"></div><div class="li-dlg p79-dlg" role="dialog" aria-modal="true" aria-labelledby="p79-em"><div class="lh"><h3 id="p79-em">Follow-up email</h3><span class="p79-sub">from the AI summary · English</span><button class="iconbtn" aria-label="Close">${ic("x")}</button></div><div class="lb">${emailForm(state)}</div><div class="lf">${emailFoot(state)}</div></div>`);
  }
  function emailB(state) {
    const p = $(".p79-panel .p79-sum");
    if (!p) return;
    p.insertAdjacentHTML("afterbegin", `<div class="p79-card"><div class="ch"><h2>${mailI} Follow-up email</h2><span class="end"><button class="iconbtn" aria-label="Close">${ic("x")}</button></span></div><div class="bd" style="display:grid;gap:12px">${emailForm(state)}<div style="display:flex;gap:8px;flex-wrap:wrap">${emailFoot(state)}</div></div></div>`);
  }

  // ---------------------------------------------------------------- 79-7 share / export
  function share(state) {
    const fmt = state === "md" ? "Markdown" : "PDF";
    const status = state === "running" ? `<div class="p79-strip info"><span class="p79-chip run">Making the PDF…</span><span class="p79-sub">a few seconds</span></div>`
      : state === "done" ? `<div class="p79-strip" style="background:var(--green-soft);border-color:color-mix(in srgb,var(--green) 30%,var(--border))">${ic("check")}<span><b>Thursday-standup.pdf</b> downloaded · copy saved to <span class="mono">~/Downloads/whisper-asr/</span></span></div>`
      : state === "failed" ? `<div class="p79-strip bad">${ic("alert")}<span><b>Couldn't make the PDF</b> — the PDF tool didn't start. HTML and Markdown still work.</span><span class="end"><button class="btn sm">Try again</button></span></div>` : "";
    document.body.insertAdjacentHTML("beforeend", `<div class="li-back"></div><div class="li-dlg p79-dlg" role="dialog" aria-modal="true" aria-labelledby="p79-sh"><div class="lh"><h3 id="p79-sh">Share · export this note</h3><button class="iconbtn" aria-label="Close">${ic("x")}</button></div><div class="lb">
      <div class="p79-row"><span class="lab">Format</span><div class="seg" role="group" style="justify-self:start"><button aria-pressed="${fmt === "PDF"}">PDF</button><button aria-pressed="false">HTML</button><button aria-pressed="${fmt === "Markdown"}">Markdown</button></div></div>
      <div class="p79-row" style="align-items:start"><span class="lab" style="padding-top:5px">Include</span><div>
        <div class="p79-ck on"><i></i><span>Your notes<span class="sub">412 characters</span></span></div>
        <div class="p79-ck on"><i></i><span>AI summary<span class="sub">11 Nov 14:06</span></span></div>
        <div class="p79-ck on"><i></i><span>Transcript<span class="sub">198 lines · 18 min</span></span></div>
        <div class="p79-ck on ind"><i></i><span>with timestamps</span></div>
        <div class="p79-ck dis"><i></i><span>Audio<span class="sub">never in an export — it carries other people's voices</span></span></div></div></div>
      <div class="p79-row"><span class="lab">Save</span><div class="p79-ck"><i></i><span>Also keep a copy in <span class="mono">~/Downloads/whisper-asr/</span></span></div></div>
      ${status}
      <p class="p79-sub" style="margin:0">The file is yours to send — nothing is uploaded. Links that others can open come later, off by default.</p></div>
      <div class="lf"><span style="flex:1"></span><button class="btn">Cancel</button><button class="btn primary" ${state === "running" ? "disabled" : ""}>${ic("dl")}Export ${fmt}</button></div></div>`);
  }

  // ---------------------------------------------------------------- 79-8 consent
  const CONS_EN = { h: "Recording other people?", p: "Tell everyone on the call or in the room that you're recording, and get their OK before you start. Recording laws differ by country and state — in some places everyone has to agree.", l: "A reminder, not legal advice. Shown once; dictation never asks.", b: "I understand — start recording", line: "Recording others? Tell them and get their OK." };
  const CONS_AR = { h: "هل تسجّل أشخاصًا آخرين؟", p: "أخبر كل من في المكالمة أو في الغرفة أنك تسجّل، واحصل على موافقتهم قبل البدء. تختلف قوانين التسجيل من بلد لآخر، وفي بعض الأماكن يجب أن يوافق الجميع.", l: "هذا تذكير وليس استشارة قانونية. يظهر مرة واحدة، ولا يظهر عند الإملاء.", b: "فهمت — ابدأ التسجيل", line: "تسجّل آخرين؟ أخبرهم واحصل على موافقتهم." };
  function consentA(state) {
    if (state === "line" || state === "settings") return consentLine(state);
    const C = state === "ar" ? CONS_AR : CONS_EN;
    const ar = state === "ar" ? ' dir="rtl" lang="ar" style="font-family:var(--arabic)"' : "";
    document.body.insertAdjacentHTML("beforeend", `<div class="li-back"></div><div class="li-dlg p79-cons" role="alertdialog" aria-modal="true" aria-labelledby="p79-cn"${ar}><div class="lb" style="display:grid;gap:12px;padding-top:22px"><div class="ic2">${ic("alert")}</div><h3 id="p79-cn" style="margin:0;font-size:16px">${C.h}</h3><p>${C.p}</p><p class="legal">${C.l}</p></div>
      <div class="lf"><span style="flex:1"></span><button class="btn">${state === "ar" ? "إلغاء" : "Cancel"}</button><button class="btn primary">${C.b}</button></div></div>`);
  }
  function consentB() {
    const tog = $("button[aria-label^='Recording options']");
    if (!tog) return;
    const sp = tog.closest(".split");
    sp.insertAdjacentHTML("beforeend", `<div class="menu up" role="menu" aria-label="Record with" style="min-width:330px"><div class="p79-mnote"><b>${CONS_EN.h}</b>${CONS_EN.p}<br><a class="lk" href="#">I understand</a></div><button type="button" role="menuitem">${ic("mic")}Mic only<span class="sub">your microphone</span></button><button type="button" role="menuitem" disabled>${ic("mic")}Mic + call audio<span class="sub">after “I understand” above</span></button></div>`);
  }
  function consentLine(state) {
    const sumLine = $$("main .card").map((c) => c).find((c) => /New transcription/.test(c.textContent));
    const row = sumLine && $(".acts-r", sumLine);
    if (row) row.insertAdjacentHTML("afterend", `<div class="p79-consline">${ic("alert")}${CONS_EN.line}</div>`);
    if (state === "settings") {
      // System → Storage & access → Transcription defaults gets the reset row (drawn on its own page in the review)
    }
  }
  function consentSettings() {
    const sec = $("#sysd-transcription");
    const nav = $(".sysd-nav button[aria-controls='sysd-transcription']");
    if (nav) { $$(".sysd-nav button").forEach((b) => b.removeAttribute("aria-current")); nav.setAttribute("aria-current", "true"); }
    $$(".sysd-sec").forEach((s) => (s.hidden = true));
    if (!sec) return;
    sec.hidden = false;
    const dl = $("dl.kv", sec) || $("form", sec);
    dl.insertAdjacentHTML("beforeend", `<dt class="p79-dt" style="outline:2px solid var(--primary);outline-offset:3px;border-radius:4px">Recording notice</dt><dd style="display:flex;gap:10px;align-items:center;flex-wrap:wrap"><span class="p79-chip ok">${ic("check")}Acknowledged 11 Nov</span><span class="p79-sub">the one-time “Recording other people?” notice</span><button class="btn sm">Show it again</button></dd>`);
    const c = $("header.top .crumb"); if (c) c.textContent = "/ Storage & access · Transcription defaults";
  }

  // ---------------------------------------------------------------- 79-10 history links
  function links() {
    const map = { "clip20.ogg": "clip20", "conversation.m4a": "اجتماع المتابعة الأسبوعي", "call-2026-10-21-153012.webm": "Call with Lina — supplier pricing", "standup-thursday.m4a": "Thursday standup", "board-offsite-full-day.mov": "Board offsite — full day", "meeting-notes.ogg": "meeting-notes", "weekly-sync-oct-10.m4a": "Weekly sync — 10 Oct", "voice-note-1432.ogg": "voice-note-1432" };
    for (const fc of $$(".fcell")) {
      const nm = map[fc.textContent.trim()];
      if (nm === undefined || fc.dataset.p79) continue;
      fc.dataset.p79 = 1;
      fc.insertAdjacentHTML("afterend", `<div><a class="p79-nlink" href="#">${notesI}Note · ${/[؀-ۿ]/.test(nm) ? AR(nm) : nm}</a></div>`);
    }
  }
  function linksHub() {
    // a recording with no note (an API job): Your notes tab offers "Add to notes"
    const card = $("section.card.job");
    if (!card) return;
    hubTabs(card, "notes");
    topbar("History", "/ lecture-week-3.mp3");
    hubPanel(card, `<div class="sempty"><div class="ic">${notesI}</div><h3>Not in Notes yet</h3><p>Recordings from the API, MCP or Home Assistant don't get a note by themselves. Add this one to write notes and keep its summary.</p><p style="margin-top:14px"><button class="btn primary">+ Add to notes</button> <span class="p79-sel" style="min-width:0;margin-left:6px">Meetings${chev}</span></p></div>`);
  }

  // ---------------------------------------------------------------- 79-11 clear all history
  function clear() {
    const d = $(".hist .histrow .sub");
    if (d) d.textContent = "Deletes every recording, transcript and document, and clears both search indexes. Kept: notes (unless you tick them), workers, settings, vocabulary, providers.";
    const cf = $(".hist .confirm");
    if (cf) {
      $(".cbtns", cf).insertAdjacentHTML("beforebegin", `<div class="p79-clr"><div class="p79-ck"><i></i><span><b>Also delete notes</b><span class="sub">10 notes with their summaries, questions and versions, the Trash and your folders. Unticked: notes stay and lose their recording.</span></span></div></div>`);
      const s = $("#hist-confirm-d", cf); if (s) s.textContent = "Search and the meaning index are cleared too. Notes, workers, settings, vocabulary and providers stay.";
    }
  }

  // ---------------------------------------------------------------- 79-12 settings tile
  function settings(state) {
    const tr = $("button[aria-controls='sysd-transcription']");
    const nav = tr && tr.closest(".sysd-nav");
    if (!nav) return;
    const off = state === "off";
    tr.insertAdjacentHTML("afterend", `<button type="button" class="sysd-t" aria-current="true" aria-controls="sysd-notes"><b><span class="sysd-tn">Notes</span><span class="schip ${off ? "off" : "ok"}">${off ? "Off" : "On"}</span></b><small>${off ? "no automatic notes · Trash 30 d" : "a note per recording · Trash 30 d"}</small></button>`);
    $$("button", nav).forEach((b) => { if (b.getAttribute("aria-controls") !== "sysd-notes") b.removeAttribute("aria-current"); });
    nav.parentElement.querySelectorAll(".sysd-sec").forEach((x) => (x.hidden = true));
    nav.parentElement.querySelector(".sysd-main").insertAdjacentHTML("beforeend", `<div class="sysd-sec" id="sysd-notes"><section class="card"><div class="ch"><h2>Notes</h2></div><dl class="kv">
      <dt>Note for each recording</dt><dd style="display:grid;gap:4px"><button type="button" role="switch" aria-checked="${!off}" class="lswitch${off ? "" : " on"}" style="justify-self:start"><span class="ltrack" aria-hidden="true"><i></i></span><span class="lstate">${off ? "Off" : "On"}</span></button><span class="sub">Recordings you make, upload or import from a link get a note (links → Videos, the rest → Meetings). Dictation, API, MCP and Home Assistant never do. Older recordings: <b>Add to notes</b> on their page.</span></dd>
      <dt>Trash</dt><dd><span>30 days</span><span class="sub">then deleted for good</span></dd>
      <dt>Where notes live</dt><dd><a href="#" style="color:var(--primary);font-weight:600">Open Notes</a><span class="sub">10 notes · 4 folders</span></dd></dl></section></div>`);
    const c = $("header.top .crumb"); if (c) c.textContent = "/ Storage & access · Notes";
  }

  // ---------------------------------------------------------------- apply
  function apply(chg, state) {
    switch (chg) {
      case "wsA": return workspace("A", state);
      case "wsB": return workspace("B", state);
      case "wsC": return workspace("C", state);
      case "wsM": return workspace("M", state);
      case "chatNote": return chatNote(state);
      case "chatNotes": return chatNotes(state);
      case "noteBack": { if (!$(".p79-nbar")) hubA(""); const nb = $(".p79-nbar"); if (nb && !$(".p79-back")) nb.insertAdjacentHTML("afterbegin", `<a class="btn sm p79-back" href="#/notes" title="Back to Notes — same folder, scroll position and selection" aria-label="Back to Notes">←<span class="bt"> Notes</span></a>`); return; }
      case "search": return workspace((S.base || []).includes("wsA") ? "A" : (S.base || []).includes("wsM") ? "M" : "B", "search");
      case "hubA": return hubA(state);
      case "pageB": return pageB();
      case "editorA": return editor("A", state);
      case "editorB": return editor("B", state);
      case "summary": return summary(state);
      case "askA": S.askCol = 1; S.askState = state; return summary("done");
      case "askB": S.askDrawer = 1; summary("done"); { const e = $(".p79-nbar .end"); if (e && !/Ask/.test(e.textContent)) e.insertAdjacentHTML("afterbegin", `<button class="btn sm" style="box-shadow:0 0 0 2px var(--primary)">${ic("ask")}Ask</button>`); } return askDrawer(state);
      case "emailA": S.emailBtn = 1; summary("done"); return emailA(state);
      case "emailB": S.emailBtn = 1; summary("done"); return emailB(state);
      case "emailBtn": S.emailBtn = 1; return summary("done");
      case "share": return share(state);
      case "consentA": return state === "settings" ? consentSettings() : consentA(state);
      case "consentB": return consentB();
      case "links": return state === "hub" ? linksHub() : links();
      case "clear": return clear();
      case "settings": return settings(state);
      case "sidebar": return sidebar(true);
    }
  }
  try {
    if (!$("#p79-css")) { const st = document.createElement("style"); st.id = "p79-css"; st.textContent = CSS; document.head.appendChild(st); }
    for (const b of S.base || []) apply(b, b === S.chg ? S.state : S.baseState);
    if (S.chg) apply(S.chg, S.state);
  } catch (e) {
    console.log("p79 error", e && e.message);
  }
  window.__S79_APPLIED = true;
})();
