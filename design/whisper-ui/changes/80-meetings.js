/**
 * #80 P5 Meet and Teams — DESIGN PROTOTYPE for the console changes 80-7..80-15, injected into the running console
 * (VITE_MOCK preview) for review captures. Not production code (see mockups/p80-meetings.md). The Mac changes
 * 80-1..80-6 are drawn by tools/p80-mac.cjs.
 *
 * window.__S80 = {
 *   chg:   "card"             80-7  Dictation card: a "Calls" row (states on · off · silent · older)
 *          "cal"              80-8  Connections → Calendars tile + section (states list · empty · addics · home · err)
 *          "signin"           80-9  Calendars → sign-in flows (states mscode · msdone · reauth · gopen · gpaste · consent)
 *          "headA" | "headB"  80-10 the job page for a meeting (A title + attendee strip in the header · B a Meeting box)
 *                                   states (on A): auto · suggested · none · edit
 *          "namesA"|"namesB"  80-11 attendee names → speakers (A strip + review panel in Transcript · B Speakers tab)
 *                                   states (on A): review · nop4 · applied
 *          "import"           80-12 import the meeting's own transcript (states entry · dialog · found · nonames · teams)
 *          "actA" | "actB"    80-13 Action items tab (A checklist · B table); states (on A): list · picker · empty · nodoc
 *          "hist"             80-14 History: meeting title on rows + Source "Meeting"
 *          "cloud"            80-15 the cloud note on a meeting job (states done · names)
 *   state: see above
 * }
 * Sets window.__S80_APPLIED = true when done. Reuses the app's .card / .ch / .btn / .pill / .schip / .kv / .sub /
 * .sysd-* / .sttabs / .spk classes and tokens; new classes are prefixed p80-. [sample] data only (tools/p80-sample.cjs).
 */
(function () {
  const S = window.__S80 || {};
  const $ = (q, r = document) => r.querySelector(q);
  const $$ = (q, r = document) => [...r.querySelectorAll(q)];
  const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
  const ic = {
    cal: `<svg width="14" height="14" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><rect x="3.5" y="5" width="17" height="15.5" rx="2.5" fill="none" stroke="currentColor" stroke-width="2"/><path d="M3.5 10h17M8 3v4M16 3v4" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>`,
    vid: `<svg width="14" height="14" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><rect x="3" y="6.5" width="12.5" height="11" rx="2.5" fill="none" stroke="currentColor" stroke-width="2"/><path d="m15.5 10.5 5-3v9l-5-3" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"/></svg>`,
    cloud: `<svg width="13" height="13" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M7 18.5h10.5a4 4 0 0 0 .4-8 6 6 0 0 0-11.6 1.6A3.3 3.3 0 0 0 7 18.5Z" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linejoin="round"/></svg>`,
    home: `<svg width="13" height="13" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M4 11 12 4l8 7v9h-5.5v-5.5h-5V20H4z" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"/></svg>`,
    globe: `<svg width="13" height="13" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><circle cx="12" cy="12" r="8.5" fill="none" stroke="currentColor" stroke-width="2"/><path d="M3.5 12h17M12 3.5c2.6 2.6 2.6 14.4 0 17M12 3.5c-2.6 2.6-2.6 14.4 0 17" fill="none" stroke="currentColor" stroke-width="1.8"/></svg>`,
    play: `<svg width="10" height="10" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M7 4.5v15l12.5-7.5z" fill="currentColor"/></svg>`,
    file: `<svg width="14" height="14" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M6 3h8l4 4v14H6z" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"/><path d="M14 3v4h4" fill="none" stroke="currentColor" stroke-width="2"/></svg>`,
    chev: `<svg width="12" height="12" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="m6 9 6 6 6-6" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"/></svg>`,
    ext: `<svg width="11" height="11" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M14 4h6v6M20 4l-9 9M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg>`,
    flag: `<svg width="12" height="12" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M5 21V4h11l-2 4 2 4H5" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linejoin="round"/></svg>`,
  };
  const ATT = [
    { n: "Alex Example", tag: "organiser", talk: "9:12", st: "on" },
    { n: "Sam Sample", talk: "6:40", st: "on" },
    { n: "You", talk: "12:05", st: "me" },
    { n: "Riley Test", tag: "silent", st: "silent" },
    { n: "Jordan Demo", tag: "declined", st: "off" },
  ];
  const ini = (n) => (n === "You" || n === "Me" ? "Me" : n.split(" ").map((w) => w[0]).join(""));
  const HUE = { "Alex Example": 210, "Sam Sample": 150, "Riley Test": 35, "Jordan Demo": 280, You: 0, Me: 0 };
  const av = (n, s = 20) => `<span class="p80-av" style="--h:${HUE[n] ?? 200};width:${s}px;height:${s}px;font-size:${s < 20 ? 8.5 : 9.5}px" aria-hidden="true">${ini(n)}</span>`;

  const CSS = `
  .p80-strip { order: 10; flex: 0 0 100%; display: flex; align-items: center; gap: 8px 14px; flex-wrap: wrap; padding: 2px 0 10px 34px; font-size: 12px; color: var(--text-2); min-width: 0; }
  .p80-strip .lab { font-weight: 600; color: var(--muted); font-size: 11px; text-transform: uppercase; letter-spacing: .04em; }
  .p80-chips { display: flex; gap: 6px; flex-wrap: wrap; align-items: center; min-width: 0; }
  .p80-chip { display: inline-flex; align-items: center; gap: 6px; height: 26px; padding: 0 9px 0 3px; border-radius: var(--r-pill); background: var(--inset); border: 1px solid var(--border); font-size: 12px; color: var(--text); white-space: nowrap; }
  .p80-chip small { color: var(--muted); font-size: 11px; font-variant-numeric: tabular-nums; }
  .p80-chip.silent { border-style: dashed; }
  .p80-chip.off { color: var(--muted); background: transparent; }
  .p80-chip.off .p80-nm { text-decoration: line-through; }
  .p80-chip.add { padding: 0 10px; color: var(--primary); background: transparent; border-style: dashed; font-weight: 600; cursor: pointer; }
  .p80-av { --h: 210; display: inline-flex; align-items: center; justify-content: center; flex: none; border-radius: 50%; font-weight: 700; color: hsl(var(--h) 60% 28%); background: hsl(var(--h) 70% 90%); letter-spacing: 0; }
  [data-theme="dark"] .p80-av, .dark .p80-av { color: hsl(var(--h) 80% 86%); background: hsl(var(--h) 35% 26%); }
  .p80-av[style*="--h:0"] { color: var(--primary); background: var(--primary-soft); }
  .p80-ev { display: inline-flex; align-items: center; gap: 6px; margin-left: auto; white-space: nowrap; }
  .p80-ev .lnk, .p80-lnk { color: var(--primary); font-weight: 600; background: none; border: 0; padding: 0; font: inherit; cursor: pointer; }
  .p80-plat { display: inline-flex; align-items: center; gap: 4px; }
  .p80-fnsub { font-family: var(--mono); font-size: 11px; color: var(--muted); font-feature-settings: normal; }
  .p80-box { margin: 0 13px 12px; padding: 12px 14px; border: 1px solid var(--border); border-radius: var(--r-ctl); background: var(--surface); }
  .p80-box.soft { background: var(--primary-soft); border-color: var(--primary-soft-border); }
  .p80-box.warn { background: var(--amber-soft); border-color: color-mix(in srgb, var(--amber) 35%, var(--border)); }
  .p80-box.ok { background: var(--green-soft); border-color: color-mix(in srgb, var(--green) 35%, var(--border)); }
  .p80-box h3 { margin: 0 0 4px; font-size: 13px; font-weight: 600; color: var(--text); display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
  .p80-box p { margin: 0; font-size: 12px; color: var(--text-2); }
  .p80-row { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
  .p80-row .end { margin-left: auto; display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
  .p80-cands { display: grid; gap: 6px; margin: 10px 0; }
  .p80-cand { display: flex; align-items: center; gap: 10px; padding: 8px 10px; border: 1px solid var(--border); border-radius: var(--r-ctl); background: var(--surface); font-size: 12.5px; color: var(--text); flex-wrap: wrap; }
  .p80-cand.on { border-color: var(--primary); box-shadow: 0 0 0 1px var(--primary); }
  .p80-cand .r { width: 14px; height: 14px; border-radius: 50%; border: 1.5px solid var(--muted); flex: none; }
  .p80-cand.on .r { border: 4px solid var(--primary); }
  .p80-cand small { color: var(--muted); font-size: 11.5px; }
  .p80-mkv { display: grid; grid-template-columns: max-content minmax(0, 1fr); gap: 8px 18px; margin: 0; font-size: 12.5px; }
  .p80-mkv dt { color: var(--muted); font-weight: 600; }
  .p80-mkv dd { margin: 0; display: flex; gap: 6px; flex-wrap: wrap; align-items: center; color: var(--text); min-width: 0; }
  .p80-pop { position: absolute; z-index: 30; width: 320px; max-width: calc(100vw - 24px); background: var(--surface); border: 1px solid var(--border); border-radius: var(--r-ctl); box-shadow: 0 12px 32px rgba(0,0,0,.18); padding: 6px; font-size: 12.5px; color: var(--text); }
  .p80-pop .h { padding: 6px 8px 4px; font-size: 11px; font-weight: 600; color: var(--muted); text-transform: uppercase; letter-spacing: .04em; }
  .p80-pop .o { display: flex; align-items: center; gap: 8px; padding: 6px 8px; border-radius: 6px; min-height: 32px; }
  .p80-pop .o.on { background: var(--primary-soft); }
  .p80-pop .o small { margin-left: auto; color: var(--muted); font-size: 11px; }
  .p80-pop .sep { height: 1px; background: var(--row); margin: 4px 2px; }
  .p80-pop .o.add { color: var(--primary); font-weight: 600; }
  .p80-pop input, .p80-in { height: 30px; border: 1px solid var(--border); border-radius: var(--r-ctl); background: var(--surface); color: var(--text); padding: 0 9px; font: 12.5px var(--sans); min-width: 0; }
  /* names (80-11) */
  .p80-names { display: grid; grid-template-columns: max-content max-content minmax(180px, 280px) minmax(0, 1fr); gap: 8px 14px; align-items: center; margin: 10px 0 12px; font-size: 12.5px; color: var(--text); }
  .p80-names .ar { color: var(--muted); }
  .p80-conf { font-size: 11.5px; color: var(--text-2); }
  .p80-conf b.hi { color: var(--green-ink); } .p80-conf b.un { color: var(--amber); }
  .p80-sel { display: inline-flex; align-items: center; justify-content: space-between; gap: 8px; height: 30px; padding: 0 8px 0 4px; border: 1px solid var(--border); border-radius: var(--r-ctl); background: var(--surface); color: var(--text); font-size: 12.5px; min-width: 0; }
  .p80-sel.un { border-color: color-mix(in srgb, var(--amber) 55%, var(--border)); }
  .p80-sel > span { display: inline-flex; gap: 6px; align-items: center; min-width: 0; }
  .spk.p80-s1 { background: hsl(210 70% 92%); color: hsl(210 60% 28%); } .spk.p80-s2 { background: hsl(150 55% 90%); color: hsl(150 60% 22%); } .spk.p80-s3 { background: hsl(35 80% 90%); color: hsl(30 70% 28%); }
  [data-theme="dark"] .spk.p80-s1, .dark .spk.p80-s1 { background: hsl(210 35% 26%); color: hsl(210 80% 86%); } [data-theme="dark"] .spk.p80-s2, .dark .spk.p80-s2 { background: hsl(150 30% 22%); color: hsl(150 60% 80%); } [data-theme="dark"] .spk.p80-s3, .dark .spk.p80-s3 { background: hsl(35 35% 24%); color: hsl(35 85% 80%); }
  .p80-sug { margin-left: 6px; font-size: 11px; color: var(--muted); white-space: nowrap; }
  .p80-sug b { color: var(--text-2); font-weight: 600; }
  .p80-tstrip { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; margin: 0 13px 8px; padding: 8px 12px; border-radius: var(--r-ctl); background: var(--primary-soft); border: 1px solid var(--primary-soft-border); font-size: 12px; color: var(--text); }
  .p80-tstrip .end { margin-left: auto; display: flex; gap: 8px; flex-wrap: wrap; }
  /* action items (80-13) */
  .p80-ai { padding: 4px 13px 14px; }
  .p80-aih { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; padding: 10px 0 8px; border-bottom: 1px solid var(--row); }
  .p80-aih h3 { margin: 0; font-size: 13px; font-weight: 600; color: var(--text); }
  .p80-aih .end { margin-left: auto; display: flex; gap: 8px; flex-wrap: wrap; }
  .p80-list { list-style: none; margin: 0; padding: 0; }
  .p80-it { display: grid; grid-template-columns: 22px minmax(0, 1fr) auto; gap: 4px 12px; align-items: start; padding: 10px 2px; border-bottom: 1px solid var(--row); position: relative; }
  .p80-cb { width: 18px; height: 18px; border-radius: 5px; border: 1.5px solid var(--muted); margin-top: 1px; display: inline-flex; align-items: center; justify-content: center; color: #fff; font-size: 12px; font-weight: 700; }
  .p80-cb.on { background: var(--green); border-color: var(--green); }
  .p80-it .tx { font-size: 13px; color: var(--text); line-height: 1.4; }
  .p80-it.done .tx { color: var(--muted); text-decoration: line-through; }
  .p80-it .mt { grid-column: 2; display: flex; gap: 8px; flex-wrap: wrap; align-items: center; font-size: 11.5px; color: var(--text-2); }
  .p80-it .act { grid-column: 3; grid-row: 1 / span 2; display: flex; gap: 4px; align-items: center; }
  .p80-who { display: inline-flex; align-items: center; gap: 5px; height: 24px; padding: 0 8px 0 2px; border-radius: var(--r-pill); border: 1px solid var(--border); background: var(--surface); color: var(--text); font-size: 12px; font-weight: 500; }
  .p80-who.un { padding-left: 8px; color: var(--muted); border-style: dashed; }
  .p80-due { display: inline-flex; align-items: center; gap: 4px; height: 24px; padding: 0 8px; border-radius: var(--r-pill); border: 1px solid var(--border); color: var(--text-2); font-size: 11.5px; }
  .p80-due.add { border-style: dashed; color: var(--muted); }
  .p80-tref { display: inline-flex; align-items: center; gap: 4px; font: 11px var(--mono); color: var(--primary); font-feature-settings: normal; }
  .p80-said { color: var(--muted); font-style: italic; }
  .p80-donex { display: flex; align-items: center; gap: 6px; padding: 10px 2px 0; font-size: 12px; font-weight: 600; color: var(--text-2); }
  .p80-tbl { width: 100%; border-collapse: collapse; font-size: 12.5px; margin-top: 4px; }
  .p80-tbl th { text-align: left; font-size: 11px; color: var(--muted); font-weight: 600; text-transform: uppercase; letter-spacing: .04em; padding: 8px 8px; border-bottom: 1px solid var(--row); }
  .p80-tbl td { padding: 9px 8px; border-bottom: 1px solid var(--row); color: var(--text); vertical-align: middle; }
  .p80-tbl tr.done td { color: var(--muted); } .p80-tbl tr.done td.t { text-decoration: line-through; }
  .p80-empty { text-align: center; padding: 34px 16px 30px; color: var(--text-2); font-size: 12.5px; }
  .p80-empty h3 { margin: 6px 0 4px; font-size: 14px; color: var(--text); }
  .p80-empty .btns { display: flex; gap: 8px; justify-content: center; margin-top: 12px; flex-wrap: wrap; }
  .p80-tabn { margin-left: 6px; font-size: 11px; font-weight: 700; padding: 0 6px; border-radius: var(--r-pill); background: var(--inset); color: var(--text-2); }
  /* calendars (80-8 / 80-9) */
  .p80-acc { display: grid; grid-template-columns: 30px minmax(0, 1fr) auto; gap: 4px 12px; align-items: center; padding: 12px 13px; border-top: 1px solid var(--row); }
  .p80-acc:first-of-type { border-top: 0; }
  .p80-ai2 { width: 30px; height: 30px; border-radius: 8px; display: inline-flex; align-items: center; justify-content: center; font: 700 11px var(--sans); color: #fff; }
  .p80-acc .nm { font-size: 13px; font-weight: 600; color: var(--text); display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
  .p80-acc .ds { grid-column: 2; font-size: 12px; color: var(--text-2); display: flex; gap: 6px; flex-wrap: wrap; align-items: center; min-width: 0; }
  .p80-acc .ds code { font: 11.5px var(--mono); color: var(--text-2); overflow-wrap: anywhere; font-feature-settings: normal; }
  .p80-acc .ac { grid-column: 3; grid-row: 1 / span 2; display: flex; gap: 8px; align-items: center; flex-wrap: wrap; justify-content: flex-end; }
  .p80-acc .xtra { grid-column: 2 / span 2; }
  .p80-grp { padding: 9px 13px 5px; font-size: 11px; font-weight: 600; color: var(--muted); text-transform: uppercase; letter-spacing: .04em; border-top: 1px solid var(--row); background: var(--inset); }
  .p80-net { display: inline-flex; align-items: center; gap: 4px; height: 20px; padding: 0 7px; border-radius: var(--r-pill); font-size: 11px; font-weight: 600; background: var(--inset); border: 1px solid var(--border); color: var(--text-2); }
  .p80-form { display: grid; gap: 8px; margin-top: 8px; }
  .p80-form .p80-row .p80-in { flex: 1 1 340px; }
  .p80-code { font: 600 26px/1 var(--mono); letter-spacing: .1em; padding: 10px 14px; border: 1px solid var(--border); border-radius: var(--r-ctl); background: var(--surface); color: var(--text); user-select: all; font-feature-settings: normal; }
  .p80-wait { display: inline-flex; align-items: center; gap: 7px; font-size: 12px; font-weight: 600; color: var(--text-2); }
  .p80-spin { width: 12px; height: 12px; border-radius: 50%; border: 2px solid color-mix(in srgb, var(--primary) 25%, transparent); border-top-color: var(--primary); }
  .p80-steps { margin: 8px 0 0; padding-left: 18px; font-size: 12px; color: var(--text-2); display: grid; gap: 3px; }
  .p80-how { font-size: 12px; color: var(--primary); font-weight: 600; }
  .p80-drop { border: 1.5px dashed var(--border); border-radius: var(--r-ctl); padding: 18px; text-align: center; font-size: 12.5px; color: var(--text-2); background: var(--inset); }
  .p80-rm { list-style: none; padding: 0; margin: 8px 0 0; display: grid; gap: 6px; }
  .p80-rm li { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; padding: 8px 10px; border: 1px solid var(--border); border-radius: var(--r-ctl); font-size: 12.5px; color: var(--text); background: var(--surface); }
  .p80-rm li .end { margin-left: auto; display: flex; gap: 8px; align-items: center; }
  .p80-yes { color: var(--green-ink); font-weight: 600; } .p80-no { color: var(--muted); }
  .p80-cl { display: flex; gap: 8px; align-items: flex-start; font-size: 12px; color: var(--text); padding: 8px 12px; margin: 0 13px 10px; border-radius: var(--r-ctl); background: var(--amber-soft); border: 1px solid color-mix(in srgb, var(--amber) 30%, var(--border)); }
  .p80-cl svg { color: var(--amber); flex: none; margin-top: 1px; }
  .p80-cl b { font-weight: 600; }
  #p-history .p80-ttl { font-weight: 600; color: var(--text); }
  #p-history .p80-hs { display: block; font-size: 11px; color: var(--muted); margin-top: 1px; }
  .p80-srcm { display: inline-flex; align-items: center; gap: 4px; }
  @media (max-width: 700px) {
    .p80-strip { padding-left: 0; }
    .p80-ev { margin-left: 0; }
    .p80-names { grid-template-columns: max-content minmax(0, 1fr); }
    .p80-names .ar { display: none; }
    .p80-names .p80-conf { grid-column: 2; margin-top: -4px; }
    .p80-it { grid-template-columns: 22px minmax(0, 1fr); }
    .p80-it .act { grid-column: 2; grid-row: auto; }
    .p80-acc { grid-template-columns: 30px minmax(0, 1fr); }
    .p80-acc .ac { grid-column: 2; grid-row: auto; justify-content: flex-start; }
    .p80-acc .xtra { grid-column: 1 / span 2; }
    .p80-mkv { grid-template-columns: minmax(0, 1fr); gap: 2px; } .p80-mkv dd { margin-bottom: 8px; }
    .p80-box .btn, .p80-tstrip .btn, .p80-ai .btn, .p80-acc .btn, .p80-cand { min-height: 44px; }
    .p80-code { font-size: 22px; }
  }`;
  const st = document.createElement("style");
  st.textContent = CSS;
  document.head.appendChild(st);
  const dark = document.documentElement.dataset.theme === "dark" || document.documentElement.classList.contains("dark") || (localStorage.getItem("theme") === "dark");
  if (dark) document.documentElement.classList.add("dark");

  // ------------------------------------------------------------------ job page helpers
  const head = () => $("#p-job section.card.job > .ch.jh");
  const card = () => $("#p-job section.card.job");
  const chips = (withAdd = true) => `<span class="p80-chips">${ATT.map((a) => `<span class="p80-chip ${a.st === "silent" ? "silent" : a.st === "off" ? "off" : ""}" title="${esc(a.n)}${a.tag ? " · " + a.tag : ""}">${av(a.n, 20)}<span class="p80-nm">${a.n}</span>${a.talk ? `<small>${a.talk}</small>` : a.tag ? `<small>${a.tag}</small>` : ""}</span>`).join("")}${withAdd ? `<button type="button" class="p80-chip add">+ Add</button>` : ""}</span>`;
  function retitle(title, meta) {
    const h = head();
    const fn = $(".fname .fn", h);
    fn.textContent = title;
    fn.title = "call-2026-11-10-100204.wav";
    const sm = $(".fname small", h);
    if (meta) sm.innerHTML = sm.innerHTML.replace(/ · 38:38\.4/, ` · ${meta} · 38:38`);
  }
  function headA(state) {
    const h = head();
    h.classList.add("q2");
    if (state === "none") {
      const s = document.createElement("div");
      s.className = "p80-strip";
      s.innerHTML = `<span class="p80-plat">${ic.cal} Not linked to a calendar event</span><button type="button" class="p80-lnk">Link to an event…</button><span class="sub">Nothing on your calendars overlapped this recording.</span>`;
      h.appendChild(s);
      return;
    }
    if (state === "suggested") {
      const box = document.createElement("div");
      box.className = "p80-box warn";
      box.setAttribute("role", "group");
      box.innerHTML = `<h3>${ic.cal} Which meeting was this?</h3><p>Two events on your calendars overlap this recording. Pick one to add its title and attendees.</p>
        <div class="p80-cands" role="radiogroup" aria-label="Calendar events">
          <div class="p80-cand on" role="radio" aria-checked="true"><span class="r"></span><b>Q4 launch sync</b><small>10:00–10:45 · ${ic.vid} Teams · 5 people · covers 94 % of the recording</small></div>
          <div class="p80-cand" role="radio" aria-checked="false"><span class="r"></span><b>Design review</b><small>10:30–11:00 · ${ic.vid} Google Meet · 3 people · covers 38 %</small></div>
        </div>
        <div class="p80-row"><button type="button" class="btn sm primary">Link this event</button><button type="button" class="btn sm ghost">Not a meeting</button><span class="sub">You can change it later.</span></div>`;
      card().insertBefore(box, h.nextElementSibling);
      return;
    }
    retitle("Q4 launch sync", `${ic.cal.replace('width="14" height="14"', 'width="11" height="11" style="vertical-align:-1px"')} Tue 10 Nov 10:00–10:45 · Teams`);
    const s = document.createElement("div");
    s.className = "p80-strip";
    s.innerHTML = `<span class="lab">Attendees</span>${chips()}<span class="p80-ev">${ic.cal}<span>Work calendar · matched automatically</span><button type="button" class="p80-lnk">Change event</button></span>`;
    h.appendChild(s);
    if (state === "edit") {
      const add = $(".p80-chip.add", s);
      const r = add.getBoundingClientRect();
      const pop = document.createElement("div");
      pop.className = "p80-pop";
      pop.setAttribute("role", "dialog");
      pop.setAttribute("aria-label", "Add an attendee");
      pop.innerHTML = `<div class="h">Add someone who was there</div><div style="display:grid;gap:6px;padding:4px 8px 8px"><input value="Morgan Mock" aria-label="Name"><input placeholder="Email (optional, kept on this machine)" aria-label="Email"></div>
        <div class="sep"></div><div class="o"><span class="sub" style="margin:0">From the calendar · Jordan Demo declined</span></div><div class="p80-row" style="padding:6px 8px 4px;justify-content:flex-end"><button type="button" class="btn sm ghost">Cancel</button><button type="button" class="btn sm primary">Add</button></div>`;
      document.body.appendChild(pop);
      pop.style.left = Math.max(8, Math.min(r.left + scrollX, innerWidth - pop.offsetWidth - 12)) + "px";
      pop.style.top = r.bottom + scrollY + 6 + "px";
    }
  }
  function headB() {
    const h = head();
    retitle("Q4 launch sync", null);
    const box = document.createElement("div");
    box.className = "p80-box";
    box.innerHTML = `<div class="p80-row" style="margin-bottom:8px"><h3 style="margin:0">${ic.cal} Meeting</h3><span class="end"><button type="button" class="btn sm ghost">Change event</button><button type="button" class="btn sm ghost">Unlink</button></span></div>
      <dl class="p80-mkv"><dt>Event</dt><dd>Q4 launch sync · Work calendar · matched automatically</dd><dt>When</dt><dd>Tue 10 Nov · 10:00–10:45 (recording 10:02–10:41)</dd><dt>Platform</dt><dd>${ic.vid} Microsoft Teams</dd><dt>Attendees</dt><dd>${chips()}</dd></dl>`;
    card().insertBefore(box, h.nextElementSibling);
  }

  // ------------------------------------------------------------------ names (80-11)
  const SPK = { 0: 1, 2: 1, 4: 1, 6: 2, 7: 1, 9: 3, 11: 1, 13: 1 };
  function p4chips(named) {
    if (S.p78) return; // the #78-1 C bubbles (injected by the review) already carry the speaker labels
    $$("#jpanel-transcript li[data-idx]").forEach((li) => {
      const i = +li.dataset.idx;
      const c = $(".spk", li);
      if (!c || !c.classList.contains("oth")) return;
      const k = SPK[i] || 2;
      c.classList.remove("oth");
      c.classList.add("p80-s" + k);
      c.textContent = named ? ["", "Alex Example", "Sam Sample", "Speaker 3"][k] : "Speaker " + k;
    });
  }
  function tstrip(html) {
    const panel = $("#jpanel-transcript");
    const bar = $(".actsbar", panel);
    const d = document.createElement("div");
    d.className = "p80-tstrip";
    d.innerHTML = html;
    bar.after(d);
    return d;
  }
  const K78 = { you: "p78-cyou", "p80-s1": "p78-c1", "p80-s2": "p78-c2", "p80-s3": "p78-c3" };
  const nameRow = (chip, cls, sel, conf, un) => `${S.p78 ? `<span class="p78-spk ${K78[cls]}" style="cursor:default">${chip}</span>` : `<span class="spk ${cls}">${chip}</span>`}<span class="ar" aria-hidden="true">→</span><span class="p80-sel${un ? " un" : ""}" role="button" aria-haspopup="listbox"><span>${sel ? av(sel, 20) + sel : '<span class="sub" style="margin:0">Choose…</span>'}</span>${ic.chev}</span><span class="p80-conf">${conf}</span>`;
  function namesA(state) {
    if (state === "nop4") {
      tstrip(`${ic.flag.replace(/flag/, "")}<b>Names from the meeting</b><span class="sub" style="margin:0">Each “Others” line shows who most likely said it — from the Teams transcript.</span><span class="end"><button type="button" class="btn sm">Hide suggestions</button></span>`);
      const sug = { 0: "Alex Example", 2: "Alex Example", 4: "Alex Example", 5: "Sam Sample", 6: "Alex Example", 7: "Alex Example", 9: "Alex Example", 11: "Alex Example", 13: "Alex Example" };
      $$("#jpanel-transcript li[data-idx]").forEach((li) => {
        const n = sug[+li.dataset.idx];
        const c = $(".spk.oth", li) || (li.dataset.p78k === "others" ? li : null);
        if (n && c) { const s = document.createElement("span"); s.className = "p80-sug"; s.innerHTML = `likely <b>${n}</b>`; $("p", li).appendChild(s); }
      });
      return;
    }
    p4chips(state === "applied");
    if (state === "applied") {
      tstrip(`<span class="p80-yes">✓</span><b>Names applied</b><span class="sub" style="margin:0">Alex Example and Sam Sample · Speaker 3 left unnamed · Riley Test was silent</span><span class="end"><button type="button" class="btn sm ghost">Review again</button><button type="button" class="btn sm ghost">Undo</button></span>`);
      return;
    }
    const d = tstrip("");
    d.style.display = "block";
    d.innerHTML = `<div class="p80-row"><b>Names from the meeting</b><span class="sub" style="margin:0">3 speakers matched to the attendee list and the Teams transcript (Q4-launch-sync.vtt, lined up +38 s)</span><span class="end"><button type="button" class="btn sm ghost">Not now</button><button type="button" class="btn sm primary">Apply 2 names</button></span></div>
      <div class="p80-names">
        ${nameRow("You", "you", "You", "your mic channel", false)}
        ${nameRow("Speaker 1", "p80-s1", "Alex Example", "<b class='hi'>Sure</b> · 78 % of their time", false)}
        ${nameRow("Speaker 2", "p80-s2", "Sam Sample", "<b class='hi'>Sure</b> · 64 %", false)}
        ${nameRow("Speaker 3", "p80-s3", null, "<b class='un'>Not sure</b> · Riley Test 41 %, Alex Example 33 % — pick or leave unnamed", true)}
      </div>
      <div class="sub" style="margin:0">Silent: Riley Test (joined, never spoke). Names are saved as speaker names; people stay separate until you link them.</div>`;
  }
  function namesB() {
    p4chips(false);
    const strip = $(".jtabs .sttabs");
    const b = document.createElement("button");
    b.type = "button"; b.setAttribute("role", "tab"); b.setAttribute("aria-selected", "true"); b.textContent = "Speakers";
    $$("button", strip).forEach((x) => x.setAttribute("aria-selected", "false"));
    $("#jtab-transcript").after(b);
    const panel = $("#jpanel-transcript");
    panel.innerHTML = `<div class="p80-ai"><div class="p80-aih"><h3>Speakers</h3><span class="sub" style="margin:0">P4's Speakers tab (#78 decides its look) · names proposed from the meeting</span><span class="end"><button type="button" class="btn sm primary">Apply 2 names</button></span></div>
      <div class="p80-names" style="margin-top:12px">
        ${nameRow("You", "you", "You", "your mic channel · 12:05 talk", false)}
        ${nameRow("Speaker 1", "p80-s1", "Alex Example", "<b class='hi'>Sure</b> · 78 % · 9:12 talk", false)}
        ${nameRow("Speaker 2", "p80-s2", "Sam Sample", "<b class='hi'>Sure</b> · 64 % · 6:40 talk", false)}
        ${nameRow("Speaker 3", "p80-s3", null, "<b class='un'>Not sure</b> · Riley Test 41 % · 0:52 talk", true)}
      </div><div class="sub" style="margin:0">Silent: Riley Test.</div></div>`;
  }

  // ------------------------------------------------------------------ import (80-12)
  function importChg(state) {
    if (state === "entry") {
      tstrip(`${ic.file}<span>Have the meeting's own transcript (Teams or Meet)? It puts real names on the lines.</span><span class="end"><button type="button" class="btn sm">Import transcript…</button></span>`);
      return;
    }
    {
      const panel = $("#jpanel-transcript");
      const box = document.createElement("div");
      box.className = "p80-box" + (state === "found" ? " ok" : state === "nonames" ? " warn" : "");
      box.setAttribute("role", "dialog");
      box.setAttribute("aria-label", "Import the meeting's transcript");
      const head = `<div class="p80-row" style="margin-bottom:8px"><h3 style="margin:0">${ic.file} Import the meeting's transcript</h3><span class="end"><button type="button" class="btn sm ghost">Close</button></span></div>`;
      if (state === "dialog") box.innerHTML = head + `<div class="p80-drop"><b>Drop a file here</b> or <button type="button" class="p80-lnk">choose one</button><div class="sub" style="margin:4px 0 0">Teams .vtt or .docx · Google Meet transcript saved as .txt or .docx · up to 10 MB</div></div>
        <p style="margin-top:8px">The file only adds names and times. Your Whisper transcript stays the transcript.</p>
        <div class="p80-row" style="margin-top:10px"><span class="sub" style="margin:0">${ic.vid} From Teams or Meet directly</span><span class="end"><span class="pill neutral">After you connect Microsoft 365 or Google</span></span></div>`;
      if (state === "found") box.innerHTML = head + `<p><b style="color:var(--text)">Q4-launch-sync.vtt</b> · Teams transcript · 212 lines · 4 names: Alex Example, Sam Sample, You, Riley Test</p>
        <p style="margin-top:4px">Lined up with this recording: the file starts 38 s earlier (you started recording late).</p>
        <div class="p80-row" style="margin-top:10px"><button type="button" class="btn sm primary">Review names</button><button type="button" class="btn sm ghost">Remove the file</button></div>`;
      if (state === "nonames") box.innerHTML = head + `<p><b style="color:var(--text)">notes-export.txt</b> has no speaker names, so it can't name anyone.</p><p style="margin-top:4px">Use the transcript file from Teams (Download → .vtt) or the Meet transcript document.</p>
        <div class="p80-row" style="margin-top:10px"><button type="button" class="btn sm">Choose another file</button></div>`;
      if (state === "teams") box.innerHTML = head + `<div class="p80-row"><b style="font-size:12.5px">From Teams · Work (owner@example.com)</b><span class="sub" style="margin:0">meetings you organised, last 2 days</span></div>
        <ul class="p80-rm">
          <li><b>Q4 launch sync</b><span class="sub" style="margin:0">Tue 10 Nov 10:00</span><span class="end"><span class="p80-yes">✓ Attendance</span><span class="p80-yes">✓ Transcript</span><span class="p80-no">– Recording</span><button type="button" class="btn sm primary">Import</button></span></li>
          <li><b>Hiring panel prep</b><span class="sub" style="margin:0">Mon 9 Nov 15:00</span><span class="end"><span class="p80-yes">✓ Attendance</span><span class="p80-no">– Transcript</span><span class="p80-yes">✓ Recording</span><button type="button" class="btn sm">Import</button></span></li>
        </ul><p style="margin-top:8px">Only meetings you organised with transcription on. Others: download the file in Teams and import it above.</p>`;
      panel.querySelector(".actsbar").after(box);
    }
  }

  // ------------------------------------------------------------------ action items (80-13)
  const ITEMS = [
    ["Send the revised launch checklist to the team", "Alex Example", "Fri 13 Nov", "18:05", false],
    ["Book the venue for the customer preview", "Me", "Tue 17 Nov", "6:06", false],
    ["Check the pricing page copy with legal", "Sam Sample", "Fri 13 Nov", "9:02", false],
    ["Ask Morgan about the beta numbers", null, null, "24:12", false, "Morgan"],
    ["Share the recording with Riley", "Me", null, "32:01", true],
  ];
  function addTab(label, n) {
    const strip = $(".jtabs .sttabs");
    const b = document.createElement("button");
    b.type = "button"; b.setAttribute("role", "tab"); b.setAttribute("aria-selected", "true");
    b.innerHTML = `${label}${n != null ? `<span class="p80-tabn">${n}</span>` : ""}`;
    $$("button", strip).forEach((x) => x.setAttribute("aria-selected", "false"));
    $("#jtab-transcript").after(b);
  }
  const who = (w, said) => (w ? `<span class="p80-who">${av(w, 20)}${w}</span>` : `<span class="p80-who un">Unassigned${said ? ` · <span class="p80-said">said “${said}”</span>` : ""}</span>`);
  function actions(kind, state) {
    addTab("Action items", state === "empty" || state === "nodoc" ? null : 4);
    const panel = $("#jpanel-transcript");
    const head = (n) => `<div class="p80-aih"><h3>Action items</h3><span class="sub" style="margin:0">${n}</span><span class="end"><button type="button" class="btn sm">Get from Meeting notes</button><button type="button" class="btn sm primary">Add item</button></span></div>`;
    if (state === "empty" || state === "nodoc") {
      panel.innerHTML = `<div class="p80-ai"><div class="p80-empty"><div style="font-size:22px">☐</div><h3>No action items yet</h3>${state === "empty" ? `<p>Meeting notes for this recording list 4 actions.</p><div class="btns"><button type="button" class="btn sm primary">Get them from Meeting notes</button><button type="button" class="btn sm">Add item</button></div>` : `<p>Generate Meeting notes first — they pick out who does what — or add one yourself.</p><div class="btns"><button type="button" class="btn sm primary">Generate Meeting notes</button><button type="button" class="btn sm">Add item</button></div>`}</div></div>`;
      return;
    }
    if (kind === "B") {
      panel.innerHTML = `<div class="p80-ai">${head("4 open · 1 done")}<div style="overflow-x:auto"><table class="p80-tbl"><thead><tr><th>#</th><th>Action</th><th>Owner</th><th>Due</th><th>Time</th><th>Done</th></tr></thead><tbody>
        ${ITEMS.map(([t, w, d, tr, done, said], i) => `<tr class="${done ? "done" : ""}"><td>${i + 1}</td><td class="t">${t}</td><td>${w || `<span class="p80-said">${said ? "“" + said + "”" : "—"}</span>`}</td><td>${d || "—"}</td><td><span class="p80-tref">${ic.play}${tr}</span></td><td><span class="p80-cb${done ? " on" : ""}">${done ? "✓" : ""}</span></td></tr>`).join("")}</tbody></table></div></div>`;
      return;
    }
    const open = ITEMS.filter((x) => !x[4]);
    panel.innerHTML = `<div class="p80-ai">${head("4 open · from Meeting notes, matched to the attendees")}<ul class="p80-list">
      ${open.map(([t, w, d, tr, done, said]) => `<li class="p80-it"><span class="p80-cb" role="checkbox" aria-checked="false" aria-label="Done: ${esc(t)}"></span><span class="tx">${t}</span>
        <span class="mt">${who(w, said)}${d ? `<span class="p80-due">${ic.cal.replace('width="14" height="14"', 'width="11" height="11"')} ${d}</span>` : `<span class="p80-due add">+ Due date</span>`}<span class="p80-tref">${ic.play}${tr}</span></span>
        <span class="act"><button type="button" class="iconbtn" aria-label="More actions">⋯</button></span></li>`).join("")}
      </ul><div class="p80-donex">▸ 1 done</div></div>`;
    if (state === "picker") {
      const w = $$(".p80-who", panel)[3];
      const r = w.getBoundingClientRect();
      const pop = document.createElement("div");
      pop.className = "p80-pop";
      pop.setAttribute("role", "listbox");
      pop.innerHTML = `<div class="h">Assign to</div><div class="o">${av("Me", 20)}Me</div>${["Alex Example", "Sam Sample", "Riley Test", "Jordan Demo"].map((n) => `<div class="o">${av(n, 20)}${n}<small>${n === "Riley Test" ? "silent" : n === "Jordan Demo" ? "declined" : "attendee"}</small></div>`).join("")}
        <div class="sep"></div><div class="o on"><span class="p80-who un" style="height:22px">Unassigned</span><small>said “Morgan”</small></div><div class="o add">+ Add Morgan as an attendee…</div>`;
      document.body.appendChild(pop);
      pop.style.left = Math.max(8, Math.min(r.left + scrollX, innerWidth - pop.offsetWidth - 12)) + "px";
      pop.style.top = r.top + scrollY - pop.offsetHeight - 6 + "px";
    }
  }

  // ------------------------------------------------------------------ History (80-14)
  function hist() {
    const rows = $$("#p-history tbody tr");
    const map = { "01JMOCKCALL": ["Q4 launch sync", "Teams · 5 attendees · 4 open action items"], "01JMOCKMEET2": ["Hiring panel prep", "Teams · 4 attendees · no action items"] };
    rows.forEach((tr) => {
      const a = $(".fcell a", tr);
      if (!a) return;
      const id = a.getAttribute("href").split("/").pop();
      if (!map[id]) return;
      const fn = a.textContent;
      a.innerHTML = `<span class="p80-ttl">${map[id][0]}</span>`;
      a.title = fn;
      const s = document.createElement("small");
      s.className = "p80-hs";
      s.textContent = map[id][1] + " · " + fn;
      $(".fcell", tr).after(s);
      const src = tr.children[5];
      src.innerHTML = `<span class="p80-srcm">Meeting</span>`;
    });
    const sel = $$("#p-history select.sel").find((x) => x.getAttribute("aria-label") === "Source");
    if (sel) {
      const o = document.createElement("option");
      o.textContent = "Meeting";
      [...sel.options].find((x) => /Call/.test(x.textContent))?.after(o);
    }
  }

  // ------------------------------------------------------------------ cloud (80-15)
  function cloud(state) {
    const h = head();
    const d = document.createElement("div");
    d.className = "p80-cl";
    d.setAttribute("role", "note");
    d.innerHTML = state === "prompt"
      ? `${ic.cloud}<span><b>Meeting recordings follow your default worker — Groq (cloud) today.</b> The call audio leaves this machine; attendee names, emails and the calendar never do.</span>`
      : `${ic.cloud}<span><b>Transcribed by Groq (cloud).</b> The call audio left this machine. Attendee names, emails and the calendar stayed here.</span><button type="button" class="btn sm ghost" style="margin-left:auto">Run on This Mac</button>`;
    card().insertBefore(d, h.nextElementSibling);
  }

  // ------------------------------------------------------------------ Dictation card (80-7)
  function cardRow(state) {
    const kv = $("#dict-card dl.kv");
    const dt = $$("dt", kv).find((x) => /Live preview/.test(x.textContent)) || $$("dt", kv).find((x) => x.textContent.trim() === "Clean up");
    const dd = dt.nextElementSibling;
    const t = document.createElement("template");
    const how = `<button type="button" class="p80-lnk" style="font-size:12px">How this works</button>`;
    const body = {
      on: `<span class="pill ok">On</span><span class="sub">asks when Teams, Zoom, Meet in a browser and 11 more use the mic · call audio allowed · live text on · Mac: Settings → Calls</span>${how}`,
      off: `<span class="pill neutral">Off</span><span class="sub">turned off on the Mac — “Record a Call” in its menu still works</span>${how}`,
      silent: `<span class="pill warn">Others silent</span><span class="sub">the last call had no sound from the other side — on the Mac, allow System Audio Recording (Privacy &amp; Security)</span>${how}`,
      older: `<span class="pill neutral">Not in this version</span><span class="sub">update Whisper Dictate to record calls from the Mac</span>`,
    }[state || "on"];
    t.innerHTML = `<dt>Calls</dt><dd>${body}</dd>`;
    dd.after(t.content);
    const perm = $$("dt", kv).find((x) => x.textContent.trim() === "Permissions");
    if (perm && state !== "older") {
      const pr = document.createElement("div");
      pr.className = "pr";
      pr.innerHTML = state === "silent" ? `<span class="pn">System Audio Recording</span><span class="schip warn">Others silent</span><span class="pw">needed for the other side of a call</span>` : `<span class="pn">System Audio Recording</span><span class="schip ok">Allowed</span><span class="pw">the other side of a call</span>`;
      $(".dperm", perm.nextElementSibling).appendChild(pr);
    }
  }

  // ------------------------------------------------------------------ Calendars (80-8 / 80-9)
  const accRow = (logo, bg, name, chip, desc, actions, xtra = "") => `<div class="p80-acc"><span class="p80-ai2" style="background:${bg}" aria-hidden="true">${logo}</span><span class="nm">${name}${chip}</span><span class="ds">${desc}</span><span class="ac">${actions}</span>${xtra ? `<div class="xtra">${xtra}</div>` : ""}</div>`;
  const syncB = `<button type="button" class="btn sm ghost">Sync now</button><button type="button" class="btn sm ghost danger">Disconnect</button>`;
  function calCard(state) {
    const ms = (s) => s === "reauth"
      ? accRow("M", "#2f6fd6", "Work", `<span class="schip warn">Sign in again</span>`, `Microsoft 365 · owner@example.com · <span style="color:var(--amber)">access expired 2 days ago — nothing synced since</span>`, `<button type="button" class="btn sm primary">Sign in again</button><button type="button" class="btn sm ghost danger">Disconnect</button>`)
      : accRow("M", "#2f6fd6", "Work", `<span class="schip ok">Synced</span>`, `Microsoft 365 · owner@example.com · 4 min ago · 18 events this week`, syncB, `<span class="sub" style="margin:0">${ic.vid} Teams: attendance and transcripts of meetings you organise · <button type="button" class="p80-lnk">Settings</button></span>`);
    const icsPub = accRow(ic.globe.replace(/currentColor/g, "#fff"), "#6b7280", "Personal", `<span class="schip ok">Synced</span>`, `Calendar link · <code>https://calendar.example.com/••••/basic.ics</code> · <span class="p80-net">${ic.globe} Internet</span> · 12 min ago`, syncB);
    const icsHome = accRow(ic.home.replace(/currentColor/g, "#fff"), "#0e7c74", "Family (home server)", `<span class="schip ok">Synced</span>`, `Calendar link · <code>http://192.168.1.50:5232/••••/family.ics</code> · <span class="p80-net">${ic.home} Home network</span> · 12 min ago`, syncB);
    const apple = accRow(ic.cal.replace(/currentColor/g, "#fff"), "#e5484d", "Apple Calendar", `<span class="schip ok">On the Mac</span>`, `read by Whisper Dictate on this Mac · calendar “Work” · only the matched event comes with a recording`, `<button type="button" class="btn sm ghost">How to change</button>`);
    const google = (s) => accRow("G", "#1a73e8", "Google Calendar", s === "unset" ? `<span class="schip off">Not set up</span>` : `<span class="schip off">Not connected</span>`, s === "unset" ? `needs a Google client id in <code>.env</code> (GOOGLE_CLIENT_ID) — <button type="button" class="p80-lnk">How to set it up</button>` : `Google Workspace · read-only · also Meet attendance and transcripts`, s === "unset" ? "" : `<button type="button" class="btn sm">Sign in with Google</button>`);
    const msNew = accRow("M", "#2f6fd6", "Microsoft 365 / Outlook", `<span class="schip off">Not connected</span>`, `read-only · also Teams attendance and transcripts`, `<button type="button" class="btn sm">Sign in with Microsoft</button>`);
    const header = `<div class="ch"><h2>Calendars</h2><span class="note left">titles and attendees for your meeting recordings · read-only</span><span class="end" style="margin-left:auto;display:flex;gap:8px"><button type="button" class="btn sm primary">Add calendar link</button></span></div>`;
    let body = "";
    if (state === "empty") body = `<div class="p80-empty" style="padding:22px 16px 18px"><h3>No calendars yet</h3><p>Add one so a recording gets its meeting's title and attendees. Nothing is written to your calendars.</p></div>` + `<div class="p80-grp">Sign in</div>` + msNew + google("unset") + `<div class="p80-grp">On the Mac</div>` + accRow(ic.cal.replace(/currentColor/g, "#fff"), "#e5484d", "Apple Calendar", `<span class="schip off">Off</span>`, `turn it on in Whisper Dictate → Settings → Calls`, ``);
    else if (state === "addics" || state === "home" || state === "err") {
      const val = state === "home" ? "http://192.168.1.50:5232/owner/family.ics" : state === "err" ? "https://calendar.example.com/share/team" : "https://calendar.example.com/a1b2c3/basic.ics";
      const form = `<div class="p80-box soft" style="margin:12px 13px"><h3>Add a calendar link</h3><p>The secret address (ICS) from Google, Outlook, iCloud or your own server. It is kept like a key: only its end is shown.</p>
        <div class="p80-form"><div class="p80-row"><input class="p80-in" value="${val}" aria-label="Calendar link"><input class="p80-in" style="flex:0 1 180px" value="${state === "home" ? "Family (home server)" : "Personal"}" aria-label="Name"><button type="button" class="btn sm primary">${state === "home" ? "Add home-network link" : "Add"}</button><button type="button" class="btn sm ghost">Cancel</button></div>
        ${state === "home" ? `<div class="p80-row" style="color:var(--text);font-size:12px">${ic.home}<span><b>Home-network address.</b> This machine will fetch it on your network — only this link, because you added it. Other private addresses stay blocked.</span></div>` : state === "err" ? `<div class="p80-row" style="color:var(--red);font-size:12px">That address answered, but it isn't a calendar (ICS). Copy the “secret address in iCal format”.</div>` : `<div class="sub" style="margin:0">Checked once when you add it, then every 15 minutes.</div>`}</div></div>`;
      body = form + `<div class="p80-grp">Connected</div>` + ms() + icsPub + apple + `<div class="p80-grp">Sign in</div>` + google();
    } else body = `<div class="p80-grp">Connected</div>` + ms(state) + icsPub + icsHome + apple + `<div class="p80-grp">Sign in</div>` + google();
    return `<section class="card p80-cal" aria-labelledby="p80-cal-h">${header.replace("<h2>", '<h2 id="p80-cal-h">')}${body}<div class="hint" style="padding:10px 13px;border-top:1px solid var(--row);font-size:12px;color:var(--text-2)">Polled every 15 minutes, now − 1 day to now + 2 days. Tokens and attendee emails stay on this machine.</div></section>`;
  }
  function placeCal(state) {
    const panel = $("#stpanel-connections");
    const nav = $(".sysd-nav", panel);
    const tile = document.createElement("button");
    tile.type = "button";
    tile.className = "sysd-t";
    const word = state === "empty" ? '<span class="schip off">None</span>' : state === "reauth" ? '<span class="schip warn">Sign in again</span>' : '<span class="schip ok">4 connected</span>';
    tile.innerHTML = `<b><span class="sysd-tn">Calendars</span>${word}</b><small>${state === "empty" ? "for meeting titles and attendees" : "Work · Personal · Family · Apple"}</small>`;
    $$(".sysd-t", nav).forEach((t) => t.removeAttribute("aria-current"));
    tile.setAttribute("aria-current", "true");
    nav.appendChild(tile);
    $$(".sysd-sec", panel).forEach((s) => (s.hidden = true));
    const sec = document.createElement("div");
    sec.className = "sysd-sec";
    sec.innerHTML = calCard(state);
    $(".sysd-main", panel).appendChild(sec);
    $$("header *, .top *").forEach((e) => { if (e.childNodes.length === 1 && e.firstChild.nodeType === 3 && e.textContent.includes("Home Assistant")) e.textContent = e.textContent.replace("Home Assistant", "Calendars"); });
    return sec;
  }
  function signin(state) {
    const sec = placeCal(state === "reauth" ? "reauth" : "list");
    if (state === "reauth") return;
    const target = $(".p80-cal .p80-grp", sec);
    const box = document.createElement("div");
    box.className = "p80-box soft";
    box.style.margin = "12px 13px";
    box.setAttribute("role", "dialog");
    const B = {
      mscode: `<div class="p80-row"><h3 style="margin:0">Sign in with Microsoft</h3><span class="end"><span class="sub" style="margin:0">expires in 14:32</span><button type="button" class="btn sm ghost">Cancel</button></span></div>
        <div class="p80-row" style="margin-top:10px;align-items:flex-start;gap:18px"><span class="p80-code" aria-label="Code F 7 K Q 2 M 9 X">F7KQ-2M9X</span><div><ol class="p80-steps" style="margin-top:0"><li>Open <button type="button" class="p80-lnk">microsoft.com/devicelogin ${ic.ext}</button> on any device</li><li>Enter the code and sign in with your work account</li><li>Allow <b>read your calendars</b> — nothing is written</li></ol>
        <div class="p80-row" style="margin-top:8px"><button type="button" class="btn sm">Copy code</button><span class="p80-wait"><span class="p80-spin"></span>Waiting for you to sign in…</span></div></div></div>`,
      msdone: `<div class="p80-row"><h3 style="margin:0"><span class="p80-yes">✓</span> Signed in as owner@example.com</h3><span class="end"><button type="button" class="btn sm primary">Done</button></span></div><p style="margin-top:4px">Work calendar added · first sync: 18 events this week.</p>
        <div class="p80-row" style="margin-top:10px"><span class="sub" style="margin:0">${ic.vid} Teams attendance and transcripts need your admin to allow them once.</span><button type="button" class="btn sm">Turn on Teams import…</button></div>`,
      gopen: `<div class="p80-row"><h3 style="margin:0">Sign in with Google</h3><span class="end"><button type="button" class="btn sm ghost">Cancel</button></span></div><p style="margin-top:4px">A Google page opened in a new tab. After you allow <b>read your calendar</b>, it comes back here by itself.</p>
        <div class="p80-row" style="margin-top:10px"><span class="p80-wait"><span class="p80-spin"></span>Waiting for Google…</span><span class="end"><button type="button" class="btn sm ghost">Open the page again</button></span></div>`,
      gpaste: `<div class="p80-row"><h3 style="margin:0">Sign in with Google — one more step</h3><span class="end"><button type="button" class="btn sm ghost">Cancel</button></span></div><p style="margin-top:4px">You opened the console from another computer, so Google's page ends on “This site can't be reached”. That's expected: copy the whole address from that tab and paste it here.</p>
        <div class="p80-form"><div class="p80-row"><input class="p80-in" placeholder="http://127.0.0.1:9000/api/calendars/google/callback?code=…" aria-label="Address from the Google tab"><button type="button" class="btn sm primary">Finish sign-in</button></div></div>`,
      consent: `<div class="p80-row"><h3 style="margin:0">${ic.vid} Teams import needs an admin's OK</h3><span class="end"><button type="button" class="btn sm ghost">Close</button></span></div><p style="margin-top:4px">Reading attendance and transcripts needs a one-time approval by an admin of your Microsoft 365 (you are one). Your calendar keeps working without it.</p>
        <ol class="p80-steps"><li>Open <button type="button" class="p80-lnk">the approval page ${ic.ext}</button> and sign in as an admin</li><li>Accept the 3 read-only permissions for “Whisper ASR”</li><li>Come back and press Check again</li></ol>
        <div class="p80-row" style="margin-top:10px"><button type="button" class="btn sm primary">Check again</button><span class="sub" style="margin:0">Only meetings you organise, with transcription on.</span></div>`,
    };
    box.innerHTML = B[state] || B.mscode;
    target.before(box);
  }

  function run(chg, state) {
    if (chg === "card") cardRow(state);
    else if (chg === "cal") placeCal(state || "list");
    else if (chg === "signin") signin(state || "mscode");
    else if (chg === "headA") headA(state || "auto");
    else if (chg === "headB") headB();
    else if (chg === "namesA") namesA(state || "review");
    else if (chg === "namesB") namesB();
    else if (chg === "import") importChg(state || "entry");
    else if (chg === "actA") actions("A", state || "list");
    else if (chg === "actB") actions("B", "list");
    else if (chg === "hist") hist();
    else if (chg === "cloud") cloud(state || "done");
  }
  try {
    (S.base || []).forEach((c) => run(c, null));
    if (S.chg) run(S.chg, S.state);
  } catch (e) {
    console.log("p80 inject error", e && e.stack);
  }
  window.__S80_APPLIED = true;
})();
