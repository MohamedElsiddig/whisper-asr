/**
 * #78 Speakers (P4) — design prototype injected into the real console (VITE_MOCK preview) for CURRENT vs NEW
 * captures. Not production code: the build follows mockups/p78-speakers.md and decisions.md (#78 rows).
 *
 * window.__S78 = { chgs: ["labelsA", …], state: "<state key>|null", D: <tools/p78-sample.cjs data> }
 * Sets window.__S78_APPLIED = true when done. Every name, line, score and count is [sample].
 *
 * Change keys (review numbers in brackets):
 *   labelsA / labelsB / labelsC  [78-1]  speaker labels + colours in the Timestamps view (A chip at each change,
 *                                        B name column, C chat bubbles)
 *   rename                       [78-2]  click a chip → Name this speaker popover (phone: bottom sheet)
 *   consent                      [78-3]  Remember this voice → one-time consent dialog (+ states)
 *   lineMove                     [78-4]  change the speaker of one line (line menu)
 *   tab                          [78-5]  Speakers tab on the transcript hub (+ states)
 *   status                       [78-6]  Finding speakers… while the post-step runs (+ states)
 *   callA / callB                [78-7]  calls: Others split into people (Speaker N / Others N)
 *   oneMic                       [78-8]  "Several people at this mic" under Source (+ re-run state)
 *   echo                         [78-9]  call echo lines hidden, with a note and the hidden-lines tag (+ states)
 *   defaults                     [78-10] Transcription defaults: Find speakers + Hide call echo
 *   placeA / placeB / placeC     [78-11] People & voices: Storage & access tile / Dictionary tab tile / own page
 *   person                       [78-12] a person opened: voices, recognise switches, forget (+ states)
 *   exports                      [78-13] names in Copy / Download / Documents (+ output samples)
 *   history                      [78-14] History search hits show who said it + an "Anyone" filter
 *   ha                           [78-15] Home Assistant Last requests: Speaker (a guess) column
 *   Helpers used as a shared BASE on both sides: openCopy (opens the Copy menu), haDetails (opens Assist EN's
 *   details), openOptions (Transcribe → Options, Source = Mic + call audio).
 */
(async () => {
  const S = window.__S78 || {};
  const D = S.D || {};
  const ST = S.state || null;
  const chgs = S.chgs || (S.chg ? [S.chg] : []);
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const $ = (q, r = document) => r.querySelector(q);
  const $$ = (q, r = document) => [...r.querySelectorAll(q)];
  const H = (html) => { const t = document.createElement("template"); t.innerHTML = html.trim(); return t.content.firstElementChild; };
  const until = async (q, n = 40) => { for (let i = 0; i < n; i++) { const e = $(q); if (e) return e; await sleep(100); } console.log("p78 missing " + q); return null; };
  const phone = innerWidth <= 700;
  const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
  const mmss = (s) => `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, "0")}`;
  const chip2 = (t) => `${String(Math.floor(t / 60)).padStart(2, "0")}:${String(Math.floor(t % 60)).padStart(2, "0")}`;

  // ------------------------------------------------------------------ styles (tokens from styles.css)
  if (!$("#p78-css")) {
    const css = `
:root { --s1:#6d28d9; --s1s:#f3effe; --s1b:#d9cdfb; --s2:#0f6b63; --s2s:#e3f4f1; --s2b:#a9dcd3; --s3:#8a4b08; --s3s:#fbf0dc; --s3b:#ecd2a2;
  --s4:#a2195e; --s4s:#fcebf3; --s4b:#f1bdd6; --s5:#17663a; --s5s:#e6f4ea; --s5b:#b2dcbf; --s6:#0b5f86; --s6s:#e2f1f8; --s6b:#a7d3e8;
  --s7:#a3400c; --s7s:#fdeee4; --s7b:#f4c5a6; --s8:#56620f; --s8s:#eff3dc; --s8b:#cdd89c; }
[data-theme=dark] { --s1:#c4b5fd; --s1s:#241c3f; --s1b:#3d2f6b; --s2:#5eead4; --s2s:#0c2724; --s2b:#1a4a44; --s3:#fcd34d; --s3s:#2b2210; --s3b:#4d3d17;
  --s4:#f9a8d4; --s4s:#331828; --s4b:#5a2a45; --s5:#86efac; --s5s:#102617; --s5b:#1f4a2c; --s6:#7dd3fc; --s6s:#0b2431; --s6b:#18455c;
  --s7:#fdba74; --s7s:#2f1b0c; --s7b:#56331a; --s8:#d9f99d; --s8s:#1d2510; --s8b:#38461d; }
.p78-c1{--sc:var(--s1);--ss:var(--s1s);--sb:var(--s1b)} .p78-c2{--sc:var(--s2);--ss:var(--s2s);--sb:var(--s2b)} .p78-c3{--sc:var(--s3);--ss:var(--s3s);--sb:var(--s3b)}
.p78-c4{--sc:var(--s4);--ss:var(--s4s);--sb:var(--s4b)} .p78-c5{--sc:var(--s5);--ss:var(--s5s);--sb:var(--s5b)} .p78-c6{--sc:var(--s6);--ss:var(--s6s);--sb:var(--s6b)}
.p78-c7{--sc:var(--s7);--ss:var(--s7s);--sb:var(--s7b)} .p78-c8{--sc:var(--s8);--ss:var(--s8s);--sb:var(--s8b)}
.p78-cyou{--sc:var(--primary);--ss:var(--primary-soft);--sb:var(--primary-soft-border)}
.p78-avn{--sc:var(--text-2);--ss:var(--inset);--sb:var(--border-strong)}
.p78-coth{--sc:var(--faint);--ss:var(--inset);--sb:var(--border)}
.p78-cnone{--sc:var(--muted);--ss:var(--inset);--sb:var(--border)}
.p78-spk { display:inline-flex; align-items:center; gap:5px; height:22px; max-width:100%; padding:0 9px; border-radius:999px; font:600 11.5px var(--sans);
  white-space:nowrap; overflow:hidden; text-overflow:ellipsis; border:1px solid var(--sb); background:var(--ss); color:var(--sc); cursor:pointer; flex:none; direction:ltr; justify-self:start; }
.p78-spk .p78-ch { width:10px; height:10px; opacity:.75; }
.p78-spk.p78-ghost { background:transparent; border-style:dashed; }
.p78-spk:focus-visible { outline:2px solid var(--primary); outline-offset:2px; }
.segs li.p78-two { grid-template-columns: 62px 104px minmax(0,1fr); }
.p78-bar { justify-self:start; align-self:stretch; width:3px; min-height:18px; margin-left:9px; border:0; padding:0; border-radius:2px; background:var(--sc); opacity:.6; cursor:pointer; }
.segs li.p78-gut { grid-template-columns: 62px 112px minmax(0,1fr); }
.segs li.er.p78-two { grid-template-columns: 62px 104px minmax(0,1fr) 26px; }
.segs li.er.p78-gut { grid-template-columns: 62px 112px minmax(0,1fr) 26px; }
.p78-gn { font:600 12.5px var(--sans); color:var(--sc); white-space:nowrap; overflow:hidden; text-overflow:ellipsis; border:0; background:none; padding:0; text-align:left; cursor:pointer; justify-self:start; max-width:100%; }
.segs li.p78-turn { margin-top:8px; }
.segs.p78-chat li[data-idx] { display:block; max-width:min(72%, 760px); margin:8px 0; padding:8px 12px 9px; border-radius:14px; background:var(--ss); border:1px solid var(--sb); }
.segs.p78-chat li[data-idx].p78-me { margin-left:auto; border-bottom-right-radius:4px; }
.segs.p78-chat li[data-idx]:not(.p78-me) { border-bottom-left-radius:4px; }
.segs.p78-chat li.p78-cont { margin-top:2px; }
.segs.p78-chat li[data-idx] { position:relative; }
.segs.p78-chat li.p78-cont:not(.p78-me) { border-top-left-radius:4px; }
.segs.p78-chat li.p78-cont.p78-me { border-top-right-radius:4px; }
.segs.p78-chat li[data-idx]:not(.p78-cont) { margin-top:12px; }
.p78-lv { float:right; width:22px; height:20px; margin:0 0 0 4px; border:1px solid var(--sb); border-radius:6px; background:var(--surface); color:var(--sc); display:inline-grid; place-items:center; cursor:pointer; padding:0; }
.p78-lv svg { width:12px; height:12px; }
.segs.p78-chat li.hid { opacity:.8; }
.segs.p78-chat li[data-idx] .ts { height:20px; font-size:10.5px; padding:0 5px; float:right; margin:0 0 0 10px; }
.segs.p78-chat li[data-idx] p { margin:0; }
.segs.p78-chat .p78-bn { display:block; font:600 12px var(--sans); color:var(--sc); margin:0 0 2px; }
.segs.p78-chat li[data-idx] .ed { display:none; }
.p78-moved { font:600 10px var(--sans); color:var(--faint); border:1px dashed var(--border-strong); border-radius:4px; padding:0 5px; margin-inline-start:8px; vertical-align:2px; white-space:nowrap; text-transform:uppercase; letter-spacing:.05em; }
.p78-pop { position:absolute; z-index:45; width:360px; background:var(--surface); border:1px solid var(--border); border-radius:var(--r-card); box-shadow:0 12px 32px rgba(16,24,40,.18); font-size:12.5px; }
[data-theme=dark] .p78-pop { box-shadow:0 12px 32px rgba(0,0,0,.55); }
.p78-ph { display:flex; align-items:center; gap:8px; padding:10px 10px 8px 14px; border-bottom:1px solid var(--border); }
.p78-ph .sub { color:var(--muted); font-size:12px; }
.p78-ph .iconbtn { margin-left:auto; }
.p78-pb { padding:10px 14px 4px; display:flex; flex-direction:column; gap:8px; }
.p78-lab { font:600 11px var(--sans); letter-spacing:.05em; text-transform:uppercase; color:var(--faint); }
.p78-in { height:34px; border:1px solid var(--primary); border-radius:var(--r-ctl); padding:0 10px; background:var(--surface); color:var(--text); font:500 13px var(--sans); box-shadow:0 0 0 3px var(--primary-soft); }
.p78-sug { border:1px solid var(--border); border-radius:var(--r-ctl); padding:4px; display:flex; flex-direction:column; }
.p78-sug .o { display:flex; align-items:center; gap:8px; min-height:32px; padding:0 8px; border-radius:var(--r-chip); }
.p78-sug .o.act { background:var(--primary-soft); color:var(--primary); font-weight:600; }
.p78-sug .o small { margin-left:auto; color:var(--muted); font-weight:400; font-size:11.5px; }
.p78-sug .gh { font:600 10.5px var(--sans); letter-spacing:.05em; text-transform:uppercase; color:var(--faint); padding:6px 8px 2px; }
.p78-av { width:22px; height:22px; border-radius:50%; display:inline-grid; place-items:center; font:700 11px var(--sans); background:var(--ss); color:var(--sc); border:1px solid var(--sb); flex:none; }
.p78-ck { display:grid; grid-template-columns:18px minmax(0,1fr); column-gap:8px; align-items:start; padding:2px 0; }
.p78-ck input { width:16px; height:16px; margin:1px 0 0; accent-color:var(--primary); }
.p78-ck b { font-weight:600; }
.p78-ck small { grid-column:2; color:var(--muted); font-size:11.5px; line-height:1.35; }
.p78-pnote { color:var(--muted); font-size:11.5px; }
.p78-pf { display:flex; align-items:center; gap:8px; padding:10px 14px 12px; }
.p78-pf .push { margin-left:auto; }
.p78-lnk { border:0; background:none; padding:0; color:var(--primary); font:600 12.5px var(--sans); cursor:pointer; }
.p78-sheet { position:fixed; left:0; right:0; bottom:0; z-index:45; width:auto; border-radius:16px 16px 0 0; max-height:86vh; overflow:auto; }
.p78-sheet .p78-in { height:44px; font-size:16px; }
.p78-sheet .p78-sug .o { min-height:44px; }
.p78-sheet .btn { min-height:44px; }
.p78-sheet .p78-ck { padding:6px 0; }
.p78-sheet .p78-ck input { width:20px; height:20px; }
.p78-dlg { width:min(520px, calc(100vw - 24px)); }
.p78-dlg .lb p { margin:0 0 10px; line-height:1.5; }
.p78-dlg ul { margin:0 0 12px; padding:0; list-style:none; display:flex; flex-direction:column; gap:8px; }
.p78-dlg li { display:grid; grid-template-columns:18px minmax(0,1fr); gap:8px; color:var(--text-2); line-height:1.45; }
.p78-dlg li svg { width:15px; height:15px; margin-top:2px; color:var(--green-ink); }
.p78-agree { border:1px solid var(--border-strong); border-radius:var(--r-ctl); padding:10px 12px; background:var(--inset); }
.p78-menu { position:absolute; z-index:45; min-width:250px; }
.p78-menu .mh { font:600 11px var(--sans); letter-spacing:.05em; text-transform:uppercase; color:var(--faint); }
.p78-menu button .ck { width:14px; color:var(--primary); font-weight:700; }
.p78-tab .stcnt { margin-left:6px; }
.p78-spp { padding:14px 16px 16px; max-width:1400px; }
.p78-sph { display:flex; align-items:center; gap:10px; flex-wrap:wrap; margin:0 0 10px; }
.p78-sph h3 { margin:0; font-size:14px; }
.p78-sph .sub { color:var(--muted); font-size:12.5px; }
.p78-sph .end { margin-left:auto; display:flex; gap:8px; }
.p78-spt td { vertical-align:middle; }
.p78-spt .who { display:flex; align-items:center; gap:10px; min-width:0; }
.p78-spt .who .t { display:flex; flex-direction:column; min-width:0; }
.p78-spt .who small { color:var(--muted); font-size:11.5px; }
.p78-tt { display:flex; align-items:center; gap:10px; min-width:200px; }
.p78-tt .trk { all:unset; position:relative; display:block; width:160px; height:6px; border-radius:999px; background:var(--inset); border:1px solid var(--border); overflow:hidden; }
.p78-tt .trk i { position:absolute; left:0; top:0; bottom:0; background:var(--sc); border-radius:999px; }
.p78-tt .v { font:500 12px var(--mono); color:var(--text-2); white-space:nowrap; }
.p78-ok { color:var(--green-ink); font-weight:600; font-size:12px; white-space:nowrap; }
.p78-acts { display:flex; gap:6px; justify-content:flex-end; align-items:center; }
.p78-foot { margin:12px 2px 0; color:var(--muted); font-size:12.5px; }
.p78-badge { display:inline-flex; align-items:center; gap:4px; height:18px; padding:0 7px; border-radius:999px; font:600 10.5px var(--sans); background:var(--inset); color:var(--muted); border:1px solid var(--border); white-space:nowrap; }
.p78-badge.auto { background:var(--green-soft); color:var(--green-ink); border-color:color-mix(in srgb, var(--green) 35%, var(--border)); }
.p78-strip { display:flex; align-items:center; gap:10px; margin:10px 16px 0; padding:8px 12px; border:1px solid var(--border); border-radius:var(--r-ctl); background:var(--inset); font-size:12.5px; color:var(--text-2); }
.p78-strip .spin { flex:none; }
.p78-strip.bad { background:var(--red-soft); border-color:color-mix(in srgb, var(--red) 35%, var(--border)); }
.p78-strip.bad b { color:var(--red); }
.p78-strip .btn { margin-left:auto; }
.p78-strip .muted { color:var(--muted); }
.p78-skel td { height:44px; }
.p78-skel .skeleton { height:12px; border-radius:6px; }
.p78-ppl { display:flex; flex-direction:column; }
.p78-pr { display:grid; grid-template-columns: minmax(220px, 1.3fr) minmax(320px, 1fr) auto; align-items:center; gap:14px; padding:10px 13px; border-bottom:1px solid var(--row); }
.p78-pr .nm { display:flex; align-items:center; gap:10px; min-width:0; }
.p78-pr .nm .p78-av { width:30px; height:30px; font-size:13px; }
.p78-pr .nm .t { display:flex; flex-direction:column; min-width:0; }
.p78-pr .nm b { font-size:13px; display:flex; align-items:center; gap:6px; }
.p78-pr .nm small { color:var(--muted); font-size:12px; }
.p78-pr .rc { display:flex; gap:18px; flex-wrap:wrap; align-items:center; }
.p78-pr .rc .lswitch { font-weight:500; }
.p78-pr .rc .lswitch[disabled] { opacity:1; color:var(--faint); cursor:not-allowed; }
.p78-pr .rc .lswitch[disabled] .ltrack { opacity:.5; }
.p78-pr .rc .why { color:var(--faint); font-size:12px; }
.p78-pr.open { background:var(--inset); border-bottom:0; }
.p78-pd { background:var(--inset); padding:2px 13px 14px 53px; border-bottom:1px solid var(--row); }
.p78-pd .subh { margin:8px 0 6px; }
.p78-vp { display:grid; grid-template-columns: minmax(0,1fr) auto auto; gap:10px; align-items:center; padding:7px 10px; background:var(--surface); border:1px solid var(--border); border-radius:var(--r-ctl); margin-bottom:6px; font-size:12.5px; }
.p78-vp small { color:var(--muted); }
.p78-pd .row { display:flex; gap:8px; flex-wrap:wrap; align-items:center; margin-top:10px; }
.p78-pd .row .push { margin-left:auto; }
.p78-pd .cons { color:var(--muted); font-size:12px; margin-top:8px; }
.p78-tagme { font:600 10.5px var(--sans); color:var(--primary); background:var(--primary-soft); border:1px solid var(--primary-soft-border); border-radius:999px; padding:0 6px; height:17px; display:inline-flex; align-items:center; }
.p78-hint { margin:0; padding:10px 13px 12px; color:var(--muted); font-size:12px; }
.p78-orow-ck { display:inline-flex; align-items:center; gap:8px; font-weight:500; }
.p78-orow-ck input { width:16px; height:16px; accent-color:var(--primary); margin:0; }
.p78-out { margin:0; padding:10px 12px; font:12px/1.55 var(--mono); background:var(--inset); border:1px solid var(--border); border-radius:var(--r-ctl); white-space:pre-wrap; color:var(--text-2); }
.p78-out b { font-weight:700; color:var(--text); }
.p78-snspk { margin-inline-end:6px; vertical-align:1px; height:19px; font-size:11px; padding:0 7px; cursor:default; }
.p78-hasp { display:flex; align-items:center; gap:6px; white-space:nowrap; }
.p78-hasp .sc { font:500 11.5px var(--mono); color:var(--muted); }
.p78-hasp .unsure { color:var(--faint); font-style:italic; }
.p78-tstat { font-size:11.5px; color:var(--muted); }
.mtabs.p78-fade a { flex:none; }
.mtabs.p78-fade { justify-content:flex-start; scroll-padding:0 24px; -webkit-mask-image:linear-gradient(to right, transparent 0, #000 14px, #000 calc(100% - 28px), transparent 100%); mask-image:linear-gradient(to right, transparent 0, #000 14px, #000 calc(100% - 28px), transparent 100%); }
@media (max-width:700px) {
  .segs li.p78-two, .segs li.p78-gut { grid-template-columns: 58px minmax(0,1fr); }
  .segs li.er.p78-two, .segs li.er.p78-gut { grid-template-columns: 58px minmax(0,1fr) 30px; }
  .segs li.p78-two > .ed, .segs li.p78-gut > .ed { grid-column:3; grid-row:1; }
  .segs li.p78-two > p, .segs li.p78-gut > p { grid-row:2; }
  .segs li.p78-two > .p78-spk, .segs li.p78-two > .p78-bar, .segs li.p78-gut > .p78-gn { grid-column:2; grid-row:1; }
  .segs li.p78-two > p, .segs li.p78-gut > p { grid-column:1 / -1; }
  .p78-bar { min-height:22px; width:4px; margin-left:4px; }
  .segs li.er.p78-two.p78-cont { grid-template-columns: 58px 10px minmax(0,1fr) 30px; }
  .segs li.p78-two.p78-cont > .p78-bar { grid-column:2; grid-row:1; margin-left:0; }
  .segs li.p78-two.p78-cont > p { grid-column:3; grid-row:1; }
  .segs li.p78-two.p78-cont > .ed { grid-column:4; }
  .segs.p78-chat li[data-idx] { max-width:92%; }
  .p78-spt thead { display:none; }
  .p78-spt, .p78-spt tbody { display:block; width:100%; min-width:0 !important; }
  .p78-spt tr { display:grid; grid-template-columns:minmax(0,1fr) auto; gap:8px 10px; align-items:center; border:1px solid var(--border); border-radius:var(--r-card); padding:10px 12px; margin-bottom:10px; }
  .p78-spt td { display:block; height:auto !important; border:0 !important; padding:0 !important; white-space:normal; min-width:0; }
  .p78-spt td:nth-child(1), .p78-spt td:nth-child(2) { grid-column:1 / -1; }
  .p78-spt td:nth-child(3) { display:none; }
  .p78-spt td:nth-child(4), .p78-spt td:nth-child(5) { grid-column:1 / -1; }
  .p78-tt { min-width:0; } .p78-tt .trk { flex:1 1 auto; width:auto; }
  .p78-spt .p78-acts { flex-wrap:nowrap; }
  .p78-acts { justify-content:flex-start; flex-wrap:wrap; } .p78-acts .btn { min-height:40px; }
  .p78-sph .end { margin-left:0; width:100%; } .p78-sph .end .btn { flex:1; min-height:40px; }
  .p78-pr { grid-template-columns: minmax(0,1fr) auto; } .p78-pr .rc { grid-column:1 / -1; grid-row:2; gap:10px 18px; }
  .p78-pd { padding-left:13px; }
  .p78-pd .row .btn { min-height:40px; }
  .p78-strip { margin:10px 14px 0; flex-wrap:wrap; } .p78-strip .btn { margin-left:0; }
}`;
    document.head.appendChild(H(`<style id="p78-css">${css}</style>`));
  }

  // ------------------------------------------------------------------ shared pieces
  const cls = (sp) => sp.cls || (sp.me ? "p78-cyou" : `p78-c${((sp.ordinal - 1) % 8) + 1}`);
  const chev = `<svg class="i p78-ch" viewBox="0 0 24 24" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>`;
  const chipHTML = (sp, extra = "") => `<button type="button" class="p78-spk ${cls(sp)} ${extra}" aria-label="Speaker: ${esc(sp.name)} — rename or change" title="${esc(sp.name)}">${esc(sp.name)}</button>`;
  const check = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M20 6 9 17l-5-5"/></svg>`;
  const meet = D.meet || { segs: [], speakers: {} };
  const callD = D.call || { segs: [], speakers: {} };
  const spMap = (list) => Object.fromEntries((list || []).map((s) => [s.key, s]));
  const talk = (segs, key) => segs.filter((x) => x.k === key).reduce((a, x) => a + (x.end - x.start), 0);
  const swHTML = (on, label, dis) => `<button type="button" role="switch" aria-checked="${on}" class="lswitch${on ? " on" : ""}" ${dis ? "disabled" : ""}><span class="ltrack" aria-hidden="true"><i></i></span><span class="lstate">${label}</span></button>`;

  /** 78-1: labels. mode A = chip at each change + bar; B = name column; C = bubbles; perLine = today's chip on every line (calls). */
  function labels(mode, list, segs, opts = {}) {
    const sp = spMap(list);
    const byIdx = Object.fromEntries(segs.map((x) => [x.idx, x]));
    const ol = $("ol.segs");
    if (!ol) return;
    let prev = null;
    $$("li[data-idx]", ol).forEach((li) => {
      const seg = byIdx[li.dataset.idx];
      if (!seg) return;
      const s = sp[seg.k];
      if (!s) return;
      const turn = seg.k !== prev;
      prev = seg.k;
      li.querySelector(":scope > .spk")?.remove();
      li.querySelectorAll(".p78-spk,.p78-bar,.p78-gn,.p78-bn,.p78-lv").forEach((e) => e.remove());
      [...li.classList].forEach((c) => { if (c === "two" || (/^p78-/.test(c) && c !== "p78-moved")) li.classList.remove(c); });
      const ts = li.querySelector(":scope > .ts");
      li.classList.add(cls(s));
      li.dataset.p78k = seg.k;
      if (mode === "A" || mode === "line") {
        li.classList.add("p78-two");
        const showChip = mode === "line" || turn;
        ts.after(H(showChip ? chipHTML(s) : `<button type="button" class="p78-bar ${cls(s)}" aria-label="Speaker: ${esc(s.name)} — change for this line"></button>`));
        if (turn && mode === "A" && li.previousElementSibling) li.classList.add("p78-turn");
        if (!showChip) li.classList.add("p78-cont");
      } else if (mode === "B") {
        li.classList.add("p78-gut");
        ts.after(H(turn ? `<button type="button" class="p78-gn ${cls(s)}" aria-label="Speaker: ${esc(s.name)} — rename or change">${esc(s.name)}</button>` : `<span aria-hidden="true"></span>`));
        if (turn && li.previousElementSibling) li.classList.add("p78-turn");
      } else if (mode === "C") {
        ol.classList.add("p78-chat");
        if (s.me) li.classList.add("p78-me");
        if (!turn) li.classList.add("p78-cont");
        const p = li.querySelector(":scope > p");
        if (turn) li.insertBefore(H(`<button type="button" class="p78-gn p78-bn ${cls(s)}" aria-label="Speaker: ${esc(s.name)} — rename">${esc(s.name)}</button>`), li.firstChild);
        p.before(ts);
      }
    });
  }

  function popoverAt(anchor, html, { sheet = phone, width = 360, side = "left" } = {}) {
    const el = H(html);
    if (sheet) {
      document.body.appendChild(H(`<div class="li-back" aria-hidden="true"></div>`));
      el.classList.add("p78-sheet");
      document.body.appendChild(el);
      return el;
    }
    const r = anchor.getBoundingClientRect();
    el.style.width = width + "px";
    el.style.top = r.bottom + scrollY + 6 + "px";
    el.style.left = Math.max(8, Math.min(side === "right" ? r.right - width : r.left, document.documentElement.clientWidth - width - 8)) + scrollX + "px";
    document.body.appendChild(el);
    return el;
  }

  async function openJobTab(id, label, count, dot) {
    const strip = await until(".jtabs .sttabs");
    if (!strip) return null;
    let b = $("#jtab-speakers");
    if (!b) {
      b = H(`<button type="button" role="tab" id="jtab-speakers" class="p78-tab" aria-selected="false" aria-controls="jpanel-speakers" tabindex="-1">${label}${count ? `<span class="stcnt" aria-hidden="true">${count}</span>` : ""}${dot ? `<span class="tdot" aria-hidden="true"></span>` : ""}</button>`);
      $("#jtab-transcript").after(b);
    }
    return b;
  }
  function selectSpeakersTab() {
    $$(".jtabs .sttabs [role=tab]").forEach((t) => { t.setAttribute("aria-selected", "false"); t.tabIndex = -1; });
    const b = $("#jtab-speakers");
    b.setAttribute("aria-selected", "true");
    b.tabIndex = 0;
    const panel = $("#jpanel-summary") || $(".jpanel:not([hidden])");
    $$(".jpanel").forEach((p) => (p.hidden = true));
    panel.hidden = false;
    panel.id = "jpanel-speakers";
    panel.innerHTML = "";
    return panel;
  }

  // ------------------------------------------------------------------ 78-5 Speakers panel
  function speakersPanel(list, segs, st, { call = false } = {}) {
    const total = segs.reduce((a, x) => a + (x.end - x.start), 0) || 1;
    const named = list.filter((s) => s.match === "auto").length;
    const head = (sub, btn = true) => `<div class="p78-sph"><h3>${list.length} speakers</h3><span class="sub">${sub}</span>${btn ? `<span class="end"><button type="button" class="btn sm" aria-haspopup="dialog"><svg class="i" aria-hidden="true"><use href="#i-restart"></use></svg>Re-run speakers${chev}</button></span>` : ""}</div>`;
    if (st === "running")
      return `<div class="p78-spp"><div class="p78-sph"><h3>Speakers</h3><span class="sub"><span class="spin" aria-hidden="true"></span> Finding speakers… about 1 min left · the transcript is ready to use</span></div>
        <table class="dt p78-spt p78-skel" aria-busy="true"><tbody>${[0, 1, 2].map(() => `<tr><td><span class="skeleton" style="width:140px;display:block"></span></td><td><span class="skeleton" style="width:220px;display:block"></span></td><td><span class="skeleton" style="width:90px;display:block"></span></td></tr>`).join("")}</tbody></table></div>`;
    if (st === "failed")
      return `<div class="p78-spp"><div class="p78-sph"><h3>Speakers</h3></div><div class="p78-strip bad" style="margin:0" role="alert"><svg class="i" aria-hidden="true"><use href="#i-alert"></use></svg><span><b>Couldn't find speakers</b> — the speaker model didn't load. The transcript is fine.</span><button type="button" class="btn sm">Try again</button></div></div>`;
    if (st === "skipped")
      return `<div class="p78-spp"><div class="sempty"><div class="ic"><svg class="i" aria-hidden="true"><use href="#i-mic"></use></svg></div><h3>Speakers not looked for</h3><p>This recording is under 1 minute, so speakers aren't found automatically.</p><button type="button" class="btn primary">Find speakers</button></div></div>`;
    if (st === "gone")
      return `<div class="p78-spp">${head("found automatically · 4 Nov", false)}<div class="p78-strip" style="margin:0 0 10px"><svg class="i" aria-hidden="true"><use href="#i-alert"></use></svg><span>The audio was deleted after 7 days (Retention). You can still rename and merge speakers; finding them again needs the audio.</span></div>${rows(true)}</div>`;
    if (st === "one")
      return `<div class="p78-spp"><div class="p78-sph"><h3>1 speaker</h3><span class="sub">found automatically · 2 min ago</span><span class="end"><button type="button" class="btn sm">Re-run speakers${chev}</button></span></div><p class="p78-foot" style="margin-top:0">Only one voice was found. If more people spoke, re-run with the number of people.</p></div>`;
    if (st === "rerun" || st === "rerunCall")
      return `<div class="p78-spp">${head(`found automatically · 2 min ago${named ? ` · ${named} recognised` : ""}`)}${rows(false)}
        <div class="p78-pop" style="position:static;width:${phone ? "100%" : "380px"};margin:-4px 0 0 auto" role="dialog" aria-label="Re-run speakers">
          <div class="p78-ph"><b>Re-run speakers</b></div>
          <div class="p78-pb"><span class="p78-lab" id="p78-hm">How many people spoke?</span>
            <div class="seg sm" role="group" aria-labelledby="p78-hm"><button type="button" aria-pressed="true">Auto</button><button type="button" aria-pressed="false">2</button><button type="button" aria-pressed="false">3</button><button type="button" aria-pressed="false">4</button><button type="button" aria-pressed="false">5</button><button type="button" aria-pressed="false">6+</button></div>
            ${st === "rerunCall" ? `<label class="p78-ck"><input type="checkbox" checked><span><b>Several people at my mic</b></span><small>Also split your side into people (you weren't alone in the room).</small></label>` : ""}
            <span class="p78-pnote">Names you gave are kept. Lines you moved by hand stay where you put them.</span></div>
          <div class="p78-pf"><button type="button" class="btn sm push">Cancel</button><button type="button" class="btn sm primary">Re-run</button></div></div></div>`;
    return `<div class="p78-spp">${head(`found automatically · 2 min ago${named ? ` · ${named} recognised` : ""}`)}${rows(false)}
      <p class="p78-foot">Wrong split? Use <b>⋯ → Merge into…</b>, or re-run with the number of people. <a class="p78-lnk" href="#">How this works</a></p></div>`;
    function rows(gone) {
      return `<div class="tw"><table class="dt p78-spt"><thead><tr><th>Speaker</th><th>Talk time</th><th class="num">Lines</th><th>Voice</th><th><span class="sr">Actions</span></th></tr></thead><tbody>${list.map((s) => {
        const t = talk(segs, s.key);
        const pct = Math.round((t / total) * 100);
        const n = segs.filter((x) => x.k === s.key).length;
        const sub = s.me ? (s.match === "auto" ? `This is you · ${Math.round(s.score * 100)}% match` : "This is you") : s.match === "auto" ? `Recognised · ${Math.round(s.score * 100)}% match` : s.match === "manual" ? "Named by you" : "Not named yet";
        const voice = s.person && s.match === "auto" ? `<span class="p78-ok">✓ Remembered</span>` : gone ? `<span class="p78-tstat">audio deleted</span>` : `<button type="button" class="btn sm">Remember voice</button>`;
        return `<tr class="${cls(s)}"><td><span class="who">${chipHTML(s)}<span class="t"><small>${sub}</small></span></span></td>
          <td><span class="p78-tt ${cls(s)}"><span class="trk"><i style="width:${pct}%"></i></span><span class="v">${mmss(t)} · ${pct}%</span></span></td>
          <td class="num mono">${n}</td><td>${voice}</td>
          <td><span class="p78-acts"><button type="button" class="btn sm" ${gone ? "disabled title=\"The audio was deleted\"" : ""} aria-label="Play a sample of ${esc(s.name)}"><svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M7 5v14l11-7z" fill="currentColor" stroke="none"/></svg>Play</button><button type="button" class="btn sm">Rename</button><button type="button" class="iconbtn" aria-label="More for ${esc(s.name)}"><svg class="i" viewBox="0 0 24 24" aria-hidden="true"><circle cx="5" cy="12" r="1.6" fill="currentColor"/><circle cx="12" cy="12" r="1.6" fill="currentColor"/><circle cx="19" cy="12" r="1.6" fill="currentColor"/></svg></button></span></td></tr>`;
      }).join("")}</tbody></table></div>`;
    }
  }

  // ------------------------------------------------------------------ 78-11/12 People & voices section
  function peopleCard({ open = null, state = null } = {}) {
    const ppl = state === "forgot" ? (D.people || []).map((p) => ({ ...p, prints: [] })) : D.people || [];
    const avc = (p) => (p.me ? "p78-cyou" : "p78-avn");
    if (state === "empty")
      return `<section class="card p78-people" aria-labelledby="p78-ph"><div class="ch"><h2 id="p78-ph">People &amp; voices</h2><span class="note left">who the app can name in recordings</span><span class="end"><button type="button" class="btn sm primary">Add person</button></span></div>
        <div class="sempty"><div class="ic"><svg class="i" aria-hidden="true"><use href="#i-mic"></use></svg></div><h3>No people yet</h3><p>Name a speaker in a transcript (Speakers tab) and tick “Remember this voice”, or add a person here.</p></div></section>`;
    const rowsH = ppl.map((p, i) => {
      const sec = p.prints.reduce((a, v) => a + v.sec, 0);
      const voices = p.prints.length ? `${p.prints.length} ${p.prints.length === 1 ? "voice" : "voices"} · ${mmss(sec)}` : "No voice remembered";
      const isOpen = open === p.id;
      const dis = !p.prints.length;
      return `<div class="p78-pr${isOpen ? " open" : ""}"><span class="nm"><span class="p78-av ${avc(p)}" aria-hidden="true">${p.me ? "Y" : esc(p.name[0])}</span><span class="t"><b>${esc(p.name)}${p.me ? ` <span class="p78-tagme">me</span>` : ""}</b><small>${voices} · in ${p.recordings} recordings</small></span></span>
        <span class="rc">${dis ? `<span class="why">Remember a voice to recognise ${esc(p.name)}</span>` : `${swHTML(p.recognise, "Recordings")}${swHTML(p.ha, "Home Assistant")}`}</span>
        <button type="button" class="btn sm ghost" aria-expanded="${isOpen}" aria-label="Details for ${esc(p.name)}">Details${chev}</button></div>${isOpen ? personDetail(p) : ""}`;
    }).join("");
    const c = D.counts || { voiceprints: 0, recordings: 0 };
    return `<section class="card p78-people" aria-labelledby="p78-ph"><div class="ch"><h2 id="p78-ph">People &amp; voices</h2><span class="note left">who the app can name in recordings</span><span class="end"><button type="button" class="btn sm primary">Add person</button></span></div>
      <div class="p78-ppl">${rowsH}</div>
      <div class="sysdanger"><div class="hist"><dl class="kv"><dt>Forget all voices</dt><dd><div class="histrow"><span class="sub">${state === "forgot" ? "No voices are kept." : `Deletes ${c.voiceprints} voiceprints and the voice fingerprints kept for ${c.recordings} recordings. Names on recordings stay.`}</span><button type="button" class="btn sm ghost danger" ${state === "forgot" ? "disabled" : ""}>Forget all voices…</button></div></dd></dl></div></div>
      ${state === "forget" ? `<div class="confirm" role="alertdialog" aria-labelledby="p78-fg" style="margin:0 13px 12px"><p id="p78-fg"><b>Forget all voices?</b> This deletes ${c.voiceprints} voiceprints and the fingerprints of ${c.recordings} recordings. Nobody is recognised until you remember a voice again. Names already on recordings stay.</p><div class="row"><button type="button" class="btn sm">Cancel</button><button type="button" class="btn sm dangerfill">Forget all voices</button></div></div>` : ""}
      ${state === "forgot" ? `<div class="p78-strip" role="status" style="margin:0 13px 12px"><span>${check.replace("<svg", '<svg class="i" style="color:var(--green-ink)"')}</span><span><b>All voices forgotten</b> — ${c.voiceprints} voiceprints and ${c.recordings} recording fingerprints deleted. Names on recordings are kept.</span></div>` : ""}
      <p class="p78-hint">Voices stay on this computer — never exported, never sent to a text model or the API. A speaker name is a guess and never unlocks anything. <a class="p78-lnk" href="#">How this works</a></p></section>`;
  }
  function personDetail(p) {
    const st = ST;
    const prints = p.prints.map((v) => `<div class="p78-vp"><span>${esc(v.src)} <small>· ${v.date} · ${mmss(v.sec)}</small></span><button type="button" class="btn sm" aria-label="Play this voice sample"><svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M7 5v14l11-7z" fill="currentColor" stroke="none"/></svg>Play</button><button type="button" class="btn sm ghost danger">Remove</button></div>`).join("");
    return `<div class="p78-pd"><div class="subh">Voices</div>${prints}
      <div class="row"><button type="button" class="btn sm">Record a voice sample…</button><button type="button" class="btn sm">Find in past recordings</button><button type="button" class="btn sm ghost">Rename</button><button type="button" class="btn sm ghost danger push">Delete person…</button></div>
      ${st === "found" ? `<div class="p78-strip" role="status" style="margin:10px 0 0"><span>${check.replace("<svg", '<svg class="i" style="color:var(--green-ink)"')}</span><span><b>Found ${esc(p.name)} in 2 more recordings</b> — named there now.</span><a class="p78-lnk" href="#/history">Review</a></div>` : ""}
      <div class="cons">${p.me ? "Your own voice" : `${esc(p.name)} agreed on ${p.consent}`} · voices stay on this computer.</div></div>`;
  }
  function recordSampleDialog(name) {
    return `<div class="li-back" aria-hidden="true"></div><div class="li-dlg p78-dlg" role="dialog" aria-modal="true" aria-labelledby="p78-rs"><div class="lh"><h3 id="p78-rs">Record ${esc(name)}'s voice</h3><button type="button" class="iconbtn" aria-label="Close"><svg class="i" aria-hidden="true"><use href="#i-x"></use></svg></button></div>
      <div class="lb"><p>Ask ${esc(name)} to read this aloud in a normal voice — about 30 seconds.</p>
      <p class="p78-out" style="font-family:var(--sans);font-size:13px">“The garden opens at nine on Saturdays. Bring gloves, water and a hat. We plant tomatoes first, then beans, and the herbs go along the fence by the gate.”</p>
      <div style="display:flex;align-items:center;gap:10px;margin:12px 0"><span class="recdot" aria-hidden="true"></span><b class="mono">00:18</b><span class="meter" style="flex:1"><i style="width:62%"></i></span><span class="p78-tstat">12 s to go</span></div>
      <label class="p78-ck p78-agree"><input type="checkbox" checked><span><b>${esc(name)} agreed to have their voice remembered</b></span></label></div>
      <div class="lf"><button type="button" class="btn">Cancel</button><button type="button" class="btn primary" style="margin-left:auto" disabled>Save voice</button></div></div>`;
  }

  // ------------------------------------------------------------------ handlers
  const H78 = {
    async labelsA() { await until("ol.segs li[data-idx]"); labels("A", meet.speakers.named, meet.segs); },
    async labelsB() { await until("ol.segs li[data-idx]"); labels("B", meet.speakers.named, meet.segs); },
    async labelsC() { await until("ol.segs li[data-idx]"); labels("C", meet.speakers.named, meet.segs); },

    async rename() {
      await until("ol.segs li[data-idx]");
      const li = $(`ol.segs li[data-idx="5"]`);
      li.scrollIntoView({ block: phone ? "start" : "center" });
      if (!phone) scrollBy(0, -40);
      const chip = li.querySelector(".p78-bn") || li.querySelector(".p78-spk");
      chip.classList.add("p78-focus");
      chip.style.outline = "2px solid var(--primary)"; chip.style.outlineOffset = "2px";
      popoverAt(chip, `<div class="p78-pop" role="dialog" aria-label="Name Speaker 3">
        <div class="p78-ph"><span class="p78-spk p78-c3">Speaker 3</span><span class="sub">6 lines · 1:21 talk</span><button type="button" class="iconbtn" aria-label="Close"><svg class="i" aria-hidden="true"><use href="#i-x"></use></svg></button></div>
        <div class="p78-pb"><label class="p78-lab" for="p78-nm">Name</label><input id="p78-nm" class="p78-in" value="Nadia" aria-autocomplete="list">
          <div class="p78-sug" role="listbox" aria-label="People"><div class="o act" role="option" aria-selected="true">＋ New person “Nadia”</div><div class="gh">or pick someone</div>
            <div class="o" role="option"><span class="p78-av p78-avn">L</span>Lina<small>no voice yet</small></div><div class="o" role="option"><span class="p78-av p78-avn">O</span>Omar<small>voice remembered</small></div></div>
          <label class="p78-ck"><input type="checkbox"><span><b>This is me</b></span></label>
          <label class="p78-ck"><input type="checkbox"><span><b>Remember this voice</b></span><small>Name Nadia automatically in new recordings. Stays on this computer.</small></label>
          <span class="p78-pnote">Renames all 6 lines of Speaker 3 in this recording.</span></div>
        <div class="p78-pf"><button type="button" class="p78-lnk">Merge with…</button><button type="button" class="btn sm push">Cancel</button><button type="button" class="btn sm primary">Save</button></div></div>`);
    },

    async consent() {
      await until("ol.segs li[data-idx]");
      const st = ST || "first";
      if (st === "done") {
        const li = $(`ol.segs li[data-idx="5"]`);
        $$("ol.segs li[data-idx]").forEach((x) => { if (x.dataset.p78k === "s3") { const c = x.querySelector(".p78-bn, .p78-spk"); if (c) { c.textContent = "Nadia"; c.setAttribute("aria-label", "Speaker: Nadia — rename"); } const b = x.querySelector(".p78-bar"); if (b) b.setAttribute("aria-label", "Speaker: Nadia"); } });
        li.scrollIntoView({ block: "center" });
        const t = H(`<div class="p78-strip" role="status" style="position:fixed;left:50%;bottom:24px;transform:translateX(-50%);z-index:50;margin:0;box-shadow:0 8px 24px rgba(16,24,40,.18);background:var(--surface);width:${phone ? "calc(100vw - 24px)" : "auto"}">${check.replace("<svg", '<svg class="i" style="color:var(--green-ink);width:16px;height:16px"')}<span><b>Nadia's voice remembered.</b> Also found in 2 older recordings.</span><a class="p78-lnk" href="#">Review</a></div>`);
        document.body.appendChild(t);
        return;
      }
      const name = st === "me" ? "your" : "Nadia's";
      const body = st === "short"
        ? `<p><b>Nadia speaks for only 12 seconds here.</b> A voice needs at least 30 seconds to be recognised reliably.</p><p>Remember her voice from a longer recording, or record a 30-second sample on the People page.</p>`
        : st === "again"
          ? `<p>Nadia will be named automatically in new recordings. Her voice stays on this computer.</p><label class="p78-ck p78-agree"><input type="checkbox" checked><span><b>Nadia agreed to have her voice remembered</b></span></label>`
          : `<p>Whisper ASR keeps a <b>voiceprint</b> — numbers made from how ${st === "me" ? "you sound" : "Nadia sounds"}, not the recording — so it can name ${st === "me" ? "you" : "her"} in new recordings.</p>
             <ul><li>${check}<span>Stays on this computer. Never in exports, documents, the API or Home Assistant unless you turn that on.</span></li>
             <li>${check}<span>You can see and delete it any time on the <b>People</b> page.</span></li>
             <li>${check}<span>A guess, never a lock: a name is never used to unlock anything.</span></li></ul>
             ${st === "me" ? "" : `<label class="p78-ck p78-agree"><input type="checkbox" checked><span><b>Nadia agreed to have her voice remembered</b></span><small>Needed once per person. Recorded with today's date.</small></label>`}`;
      const btn = st === "short" ? `<button type="button" class="btn" style="margin-left:auto">OK</button>` : `<button type="button" class="btn">Cancel</button><button type="button" class="btn primary" style="margin-left:auto">Remember ${st === "me" ? "my voice" : "voice"}</button>`;
      document.body.appendChild(H(`<div class="li-back" aria-hidden="true"></div>`));
      document.body.appendChild(H(`<div class="li-dlg p78-dlg" role="dialog" aria-modal="true" aria-labelledby="p78-ct"><div class="lh"><h3 id="p78-ct">${st === "short" ? "Not enough of Nadia's voice" : `Remember ${name} voice?`}</h3><button type="button" class="iconbtn" aria-label="Close"><svg class="i" aria-hidden="true"><use href="#i-x"></use></svg></button></div><div class="lb">${body}</div><div class="lf">${btn}</div></div>`));
    },

    async lineMove() {
      await until("ol.segs li[data-idx]");
      const li = $(`ol.segs li[data-idx="6"]`);
      li.scrollIntoView({ block: phone ? "start" : "center" });
      if (phone) scrollBy(0, -120);
      // a small ▾ on the bubble (shown on hover / focus) — drawn focused, its menu open
      const g = H(`<button type="button" class="p78-lv" aria-haspopup="menu" aria-expanded="true" aria-label="Change the speaker of this line" style="outline:2px solid var(--primary);outline-offset:2px">${chev}</button>`);
      li.querySelector(":scope > .ts").before(g);
      const moved = $(`ol.segs li[data-idx="4"] > p`);
      if (moved) moved.appendChild(H(`<span class="p78-moved" title="You moved this line to another speaker">moved</span>`));
      const t = chip2(+li.querySelector(".ts").textContent.split(":")[0] * 60 + +li.querySelector(".ts").textContent.split(":")[1]);
      popoverAt(g, `<div class="menu p78-menu" role="menu" aria-label="Speaker for this line" style="position:absolute">
        <div class="mh">This line · ${t}</div>
        <button type="button" role="menuitemradio" aria-checked="true"><span class="ck">✓</span><span class="p78-spk p78-c3" style="cursor:inherit">Speaker 3</span></button>
        <button type="button" role="menuitemradio" aria-checked="false"><span class="ck"></span><span class="p78-spk p78-c1" style="cursor:inherit">Sara</span></button>
        <button type="button" role="menuitemradio" aria-checked="false"><span class="ck"></span><span class="p78-spk p78-cyou" style="cursor:inherit">You</span></button>
        <button type="button" role="menuitem"><span class="ck"></span>New speaker</button><hr>
        <button type="button" role="menuitem"><span class="ck"></span>Rename Speaker 3…<span class="sub">all 6 lines</span></button></div>`, { sheet: false, width: 260 });
    },

    async tab() {
      const isCall = location.hash.includes("01JMOCKCALL");
      const list = isCall ? callD.speakers.named : meet.speakers.named;
      const segs = isCall ? callD.segs.filter((x) => !x.echo) : meet.segs;
      const st = ST && ST !== "default" ? ST : null;
      await openJobTab("speakers", "Speakers", st === "running" || st === "failed" || st === "skipped" ? null : st === "one" ? 1 : list.length, st === "running");
      const panel = selectSpeakersTab();
      panel.innerHTML = speakersPanel(list, segs, st);
    },

    async status() {
      await until("ol.segs li[data-idx]");
      const st = ST || "running";
      if (st === "done") { labels("C", meet.speakers.named, meet.segs); await openJobTab("speakers", "Speakers", 3); return; }
      await openJobTab("speakers", "Speakers", null, st === "running" || st === "queued");
      const tb = $(".acts.tb");
      const strip = st === "failed"
        ? `<div class="p78-strip bad" role="alert"><svg class="i" aria-hidden="true"><use href="#i-alert"></use></svg><span><b>Couldn't find speakers</b> — the speaker model didn't load. The transcript is fine.</span><button type="button" class="btn sm">Try again</button></div>`
        : st === "queued"
          ? `<div class="p78-strip" role="status"><span class="spin" aria-hidden="true"></span><span><b>Waiting to find speakers</b> <span class="muted">· after 1 other recording · the transcript is ready to use</span></span></div>`
          : st === "skipped" ? "" : `<div class="p78-strip" role="status"><span class="spin" aria-hidden="true"></span><span><b>Finding speakers…</b> <span class="muted">· about 1 min · names appear on the lines when it's done</span></span></div>`;
      if (strip) tb.after(H(strip));
      if (st === "skipped") $("#jtab-speakers").remove();
    },

    // C base for a job whose speakers aren't known yet: neutral bubbles on the left, no names (the layout doesn't jump later)
    async labelsCNone() { await until("ol.segs li[data-idx]"); labels("C", [{ key: "?", name: "", cls: "p78-cnone" }], meet.segs.map((x) => ({ ...x, k: "?" }))); $$("ol.segs .p78-bn").forEach((e) => e.parentNode.removeChild(e)); },
    // C base for a call as today: You (right) / Others
    async callTodayC() { await until("ol.segs li[data-idx]"); labels("C", [{ key: "you", name: "You", me: true }, { key: "others", name: "Others", cls: "p78-coth" }], callD.segs.map((x) => ({ ...x, k: x.speaker }))); },
    async callAC() { await until("ol.segs li[data-idx]"); labels("C", callD.speakers.speakerN, callD.segs); },
    async callBC() { await until("ol.segs li[data-idx]"); labels("C", callD.speakers.othersN, callD.segs); },
    async callA() { await until("ol.segs li[data-idx]"); labels("line", callD.speakers.speakerN, callD.segs); },
    async callB() { await until("ol.segs li[data-idx]"); labels("line", callD.speakers.othersN, callD.segs); },

    async openOptions() {
      const b = await until("button.optbtn");
      if (b && b.getAttribute("aria-expanded") !== "true") { b.click(); await sleep(500); }
      const call = $$("#nt-opts .seg.sm button, .optsheet .seg.sm button, [role=dialog] .seg.sm button").find((x) => /call audio/.test(x.textContent));
      if (call && !call.disabled && call.getAttribute("aria-pressed") !== "true") { call.click(); await sleep(400); }
      else if (call && call.disabled) {
        // the capture browser can't share call audio, so Source is drawn as Chrome shows it after choosing "Mic + call audio"
        call.disabled = false; call.removeAttribute("title");
        call.parentElement.querySelectorAll("button").forEach((x) => x.setAttribute("aria-pressed", String(x === call)));
        const hint = call.closest(".orow")?.querySelector(".ohint");
        if (hint) hint.textContent = "Your mic + everyone on the call (Slack, Meet, Teams…)";
      }
    },
    async oneMic() {
      const src = (await until("#opt-src"))?.closest(".orow");
      if (!src) return;
      src.after(H(`<div class="orow sub"><span class="olab" id="p78-om">Your side</span><span class="octl"><label class="p78-orow-ck"><input type="checkbox" aria-labelledby="p78-om"> Several people at this mic</label></span><span class="ohint">Tick when others in your room are on the call too — your side is split into people as well</span></div>`));
    },

    async echo() {
      await until("ol.segs li[data-idx]");
      const st = ST;
      const echoIdx = callD.segs.filter((x) => x.echo).map((x) => String(x.idx));
      const ol = $("ol.segs");
      let hl = $(".acts.tb .hidl");
      if (!hl && st !== "off") {
        const sep = $(".acts.tb .tsep");
        hl = H(`<span class="tgrp hidl" role="group" aria-label="Hidden lines"></span>`);
        sep.after(hl); hl.after(H(`<span class="tsep" aria-hidden="true"></span>`));
      }
      if (hl) hl.innerHTML = `<button type="button" class="lnk" aria-expanded="${st === "shown"}"><span class="hl">Hidden lines: ${echoIdx.length} </span>${st === "shown" ? "(hide)" : "(show)"}</button>`;
      if (st === "off") {
        ol.insertBefore(H(`<li class="nomic"><svg class="i" aria-hidden="true"><use href="#i-alert"></use></svg><span><b>Call echo isn't hidden</b> — “Hide call echo” is off in System → Storage &amp; access → Transcription defaults. Lines your mic picked up from the speakers stay in the transcript.</span></li>`), ol.firstChild);
        if (hl) hl.innerHTML = "";
        return;
      }
      $$("li[data-idx]", ol).forEach((li) => {
        if (!echoIdx.includes(li.dataset.idx)) return;
        if (st === "shown") { li.classList.add("hid"); li.querySelector(":scope > p").appendChild(H(`<span class="htag" title="Hidden: the call's sound reached your mic through the speakers (echo)">hidden · echo</span>`)); li.querySelector(".ed")?.remove(); }
        else li.remove();
      });
      ol.insertBefore(H(`<li class="nomic"><svg class="i" aria-hidden="true"><use href="#i-alert"></use></svg><span><b>${echoIdx.length} lines hidden as call echo</b> — your mic picked up the call from your speakers. Headphones avoid it.</span><button type="button" class="lnk">${st === "shown" ? "Hide them" : "Show them"}</button></li>`), ol.firstChild);
    },

    async defaults() {
      const dl = await until("section.systrans dl.kv");
      if (!dl) return;
      dl.appendChild(H(`<dt id="p78-fs-l">Find speakers</dt>`));
      dl.appendChild(H(`<dd class="swrow">${swHTML(true, "On").replace('role="switch"', 'role="switch" aria-labelledby="p78-fs-l"')}<span class="sub">uploads, recordings and links over 1 minute · not the API, dictation or Home Assistant</span></dd>`));
      dl.appendChild(H(`<dt id="p78-ec-l">Hide call echo</dt>`));
      dl.appendChild(H(`<dd class="swrow">${swHTML(true, "On").replace('role="switch"', 'role="switch" aria-labelledby="p78-ec-l"')}<span class="sub">on calls, hide lines your mic picked up from the speakers · each call can show them again</span></dd>`));
      const tile = $(`.sysd-t[aria-controls="sysd-transcription"] small`);
      if (tile) tile.textContent = tile.textContent.replace(/\s*$/, "") + " · speakers on";
    },

    async placeA() { await placeTile("Retention", "sysd-retention"); },
    async placeB() { await placeTile("Dictionary", "sysd-dictionary"); },
    // 78-11 C (approved) + #79 Notes (approved): sidebar Transcribe · History · Notes · Dictation · People | System · API;
    // the phone tab bar keeps one row and scrolls sideways (7 tabs), fading at the edges, the open tab scrolled into view.
    async navNotesPeople() {
      const lit = ST === "tabsStart" ? "History" : "People";
      const nav = await until("nav.nav");
      const pI = `<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><circle cx="9" cy="8" r="3.2"/><path d="M3.5 19c.6-3.2 2.9-5 5.5-5s4.9 1.8 5.5 5"/><circle cx="17" cy="9" r="2.4"/><path d="M15.8 14.2c2.3.1 4.1 1.6 4.7 4.8"/></svg>`;
      const nI = `<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M6 3h9l3 3v15H6z"/><path d="M9 9h6M9 13h6M9 17h4"/></svg>`;
      const find = (root, re) => $$("a", root).find((a) => re.test(a.textContent));
      if (!$(".p78-nn")) find(nav, /History/).after(H(`<a class="p78-nn" href="#/notes">${nI}Notes</a>`));
      if (!$(".p78-np")) find(nav, /Dictation/).after(H(`<a class="p78-np" href="#/people">${pI}People</a>`));
      const mt = $("nav.mtabs");
      if (mt) {
        if (!$(".p78-mn")) find(mt, /History/).after(H(`<a class="p78-mn" href="#/notes">Notes</a>`));
        if (!$(".p78-mp")) find(mt, /Dictation/).after(H(`<a class="p78-mp" href="#/people">People</a>`));
        mt.classList.add("p78-fade");
      }
      $$(".nav a, .mtabs a").forEach((a) => (a.textContent.trim() === lit ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current")));
      if (mt) { const cur = $$("a", mt).find((a) => a.textContent.trim() === lit); mt.scrollLeft = lit === "History" ? 0 : cur.offsetLeft - (mt.clientWidth - cur.offsetWidth) / 2; }
    },
    async pageC() {
      await H78.navNotesPeople();
      if (ST === "tabsStart") return;
      $$("header *").forEach((e) => { if (e.childElementCount === 0 && /^(Dictation|History)$/.test(e.textContent.trim())) e.textContent = "People"; if (e.childElementCount === 0 && /every take|all recordings/.test(e.textContent)) e.textContent = "/ who the app can name"; });
      $("main.page").innerHTML = peopleCard();
    },
    async personC() {
      await H78.navNotesPeople();
      $$("header *").forEach((e) => { if (e.childElementCount === 0 && /^(Dictation|History)$/.test(e.textContent.trim())) e.textContent = "People"; if (e.childElementCount === 0 && /every take|all recordings/.test(e.textContent)) e.textContent = "/ who the app can name"; });
      $("main.page").innerHTML = peopleCard({ open: ST === "empty" || ST === "forget" || ST === "forgot" ? null : "p-sara", state: ST });
      if (ST === "record") document.body.insertAdjacentHTML("beforeend", recordSampleDialog("Sara"));
    },

    async placeC() {
      const nav = await until("nav.nav");
      const dict = $$("a", nav).find((a) => /Dictation/.test(a.textContent));
      $$("a", nav).forEach((a) => a.removeAttribute("aria-current"));
      const a = H(`<a href="#/people" aria-current="page"><svg class="i" viewBox="0 0 24 24" aria-hidden="true"><circle cx="9" cy="8" r="3.2"/><path d="M3.5 19c.6-3.2 2.9-5 5.5-5s4.9 1.8 5.5 5"/><circle cx="17" cy="9" r="2.4"/><path d="M15.8 14.2c2.3.1 4.1 1.6 4.7 4.8"/></svg>People</a>`);
      dict.after(a);
      const mt = $("nav.mtabs");
      if (mt) { $$("a", mt).forEach((x) => x.removeAttribute("aria-current")); const md = $$("a", mt).find((x) => /Dictation/.test(x.textContent)); md?.after(H(`<a href="#/people" aria-current="page">People</a>`)); }
      const crumb = $(".topbar h1, .top h1, header h1, .crumb b, .tb-title");
      $$("header *").forEach((e) => { if (e.childElementCount === 0 && /^Dictation$/.test(e.textContent.trim())) e.textContent = "People"; if (e.childElementCount === 0 && /every take/.test(e.textContent)) e.textContent = "/ who the app can name"; });
      const main = $("main.page");
      main.innerHTML = peopleCard();
    },

    async person() {
      await placeTile("Dictionary", "sysd-dictionary", { open: ST === "empty" || ST === "forget" || ST === "forgot" ? null : "p-sara", state: ST });
      if (ST === "record") document.body.insertAdjacentHTML("beforeend", recordSampleDialog("Sara"));
    },

    async openCopy() {
      const b = await until(".acts.tb .mbtn button");
      b.click();
      await sleep(400);
    },
    async exports() {
      const m = await until(".tbmenu");
      const items = $$("button,a", m);
      if (items[0]) items[0].insertAdjacentHTML("beforeend", `<span class="sub">names at each change</span>`);
      if (items[1]) items[1].firstChild ? (items[1].textContent = "Copy with timestamps and speakers") : 0;
      // Download menu sub-labels + Generate note are shown in the states sheet (outputs)
      if (ST === "outputs") {
        m.remove();
        const box = H(`<div class="p78-spp" style="display:grid;grid-template-columns:${phone ? "1fr" : "1fr 1fr"};gap:14px;background:var(--surface);border:1px solid var(--border);border-radius:var(--r-card);margin:12px 16px">
          <div><div class="subh first">Copy with timestamps and speakers · .txt</div><pre class="p78-out">[00:00] <b>Sara:</b> Okay, let's start. The main thing today is the spring planting schedule.
[00:14] <b>Sara:</b> We have six weekends before the end of April, so we need to decide the order.
[00:28] <b>You:</b> I've drafted a plan for the north beds. Tomatoes first, then the beans in mid-April.
[01:10] <b>Speaker 3:</b> I can bring four people on Saturday, but Sunday is harder for us.</pre></div>
          <div><div class="subh first">Subtitles · .srt</div><pre class="p78-out">6
00:01:10,700 --> 00:01:24,200
<b>[Speaker 3]</b> I can bring four people on Saturday,
but Sunday is harder for us.</pre>
          <div class="subh">Document · action items</div><pre class="p78-out" style="font-family:var(--sans)">• <b>Speaker 3</b> — order the compost this week.
• <b>Sara</b> — pay the compost invoice from the club account.
• <b>You</b> — poster draft by Friday.</pre></div>
          <p class="p78-pnote" style="grid-column:1/-1;margin:0">Names come from the Speakers tab at the moment you copy, download or generate. JSON adds <code>speaker</code> and <code>speaker_name</code> per segment. Voiceprints are never exported.</p></div>`);
        $(".acts.tb").after(box);
      }
    },

    async history() {
      await until(".snip");
      const sp = D.searchSpeakers || [];
      $$(".snip").forEach((a, i) => {
        const s = sp[i];
        if (!s) return;
        const [name, ord] = s;
        const c = name === "You" ? "p78-cyou" : `p78-c${((ord - 1) % 8) + 1}`;
        a.querySelector(".stxt").insertAdjacentHTML("afterbegin", `<span class="p78-spk p78-snspk ${c}">${esc(name)}</span>`);
        a.setAttribute("aria-label", a.getAttribute("aria-label").replace(": ", `: ${name} — `));
      });
      const st = $$("select").find((x) => /All statuses|statuses/.test(x.textContent));
      const wrap = st?.closest("label, .sel, span, div");
      if (wrap) {
        const c = wrap.cloneNode(true);
        const s = c.querySelector("select") || c;
        s.innerHTML = `<option>Anyone</option><option>You</option><option>Sara</option><option>Omar</option><option>Lina</option><option>Speaker not named</option>`;
        s.setAttribute("aria-label", "Who spoke");
        wrap.after(c);
      }
    },

    async haDetails() {
      const b = await until(`button[aria-label="Details for Assist EN"]`);
      if (b && b.getAttribute("aria-expanded") !== "true") { b.click(); await sleep(600); }
    },
    async ha() {
      const t = await until("table.ha-rq");
      const sp = D.haSpeakers || [];
      const th = $$("th", t).find((x) => x.textContent === "Heard");
      th.before(H(`<th>Speaker <span class="p78-tstat">(a guess)</span></th>`));
      $$("tbody tr", t).filter((tr) => tr.querySelector("td.ha-txt")).forEach((tr, i) => {
        const s = sp[i];
        const td = tr.querySelector("td.ha-txt");
        if (!td) return;
        const cell = !s ? `<span style="color:var(--faint)">–</span>` : s.unsure ? `<span class="p78-hasp"><span class="unsure">not sure</span></span>` : `<span class="p78-hasp"><span class="p78-spk ${s.name === "You" ? "p78-cyou" : "p78-c1"}" style="cursor:default;height:20px">${esc(s.name)}</span><span class="sc">${Math.round(s.score * 100)}%</span></span>`;
        td.before(H(`<td>${cell}</td>`.replace("<td>", "<td>")));
      });
      const hint = t.closest(".tw")?.parentElement?.querySelector(".hint");
      const line = H(`<div class="hint">Speaker is a guess from the voices you allowed for Home Assistant (on the People page). It is never used to unlock anything; Home Assistant doesn't receive it.</div>`);
      if (hint) hint.after(line); else t.closest(".tw").after(line);
    },
  };

  async function placeTile(afterTitle, afterId, opts = {}) {
    await until(".stpanel:not([hidden]) .sysd-nav");
    const nav = $(".stpanel:not([hidden]) .sysd-nav");
    if (!nav) return;
    const after = nav.querySelector(`.sysd-t[aria-controls="${afterId}"]`) || $$(".sysd-t", nav).pop();
    const lastInTab = $$(".sysd-t", nav).pop();
    const tile = H(`<button type="button" class="sysd-t" aria-current="true" aria-controls="sysd-people"><b><span class="sysd-tn">People &amp; voices</span><span class="schip ok">3 recognised</span></b><small>4 people · 4 voices</small></button>`);
    (afterId === "sysd-retention" ? lastInTab : after).after(tile);
    $$(".sysd-t", nav).forEach((t) => { if (t !== tile) t.removeAttribute("aria-current"); });
    const main = $(".stpanel:not([hidden]) .sysd-main") || $(".sysd-main");
    $$(".sysd-sec", main).forEach((s) => (s.hidden = true));
    const sec = H(`<div class="sysd-sec" id="sysd-people">${peopleCard(opts)}</div>`);
    main.appendChild(sec);
    $$("header *").forEach((e) => { if (e.childElementCount === 0 && /·/.test(e.textContent) && /\/\s/.test(e.textContent)) e.textContent = e.textContent.replace(/·\s.*$/, "· People & voices"); });
  }

  try {
    for (const c of chgs) {
      if (!H78[c]) { console.log("p78 unknown change " + c); continue; }
      await H78[c]();
      await sleep(150);
    }
  } catch (e) {
    console.log("p78 error " + (e && e.stack ? e.stack : e));
  }
  window.__S78_APPLIED = true;
})();
