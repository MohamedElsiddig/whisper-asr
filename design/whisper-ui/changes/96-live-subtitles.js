/**
 * #96 Live translation subtitles — design prototype (injected into the VITE_MOCK preview for review captures only; never shipped).
 * window.__S96 = { state, subs }:
 *   subs: true  → the "English subtitles" switch rows (Options drawer + recorder top row), shown On
 *   state:
 *     ""        nothing else (switch only)
 *     on        a muted English line under each finished Arabic line (not under the "… listening" line)
 *     loading   first finished line: "Loading translator…", nothing under the rest yet
 *     p-lm      paused: LM Studio isn't running            + Retry
 *     p-model   paused: no text model chosen               + Retry
 *     p-gpu     paused: not enough GPU memory              + Retry
 *     behind    merged group (one English under the last line of the group) + oldest "not translated (behind)"
 *     english   an English session: one note in the Live header, no subtitle lines
 * Only existing classes (orow sub, olab, octl, ohint, lswitch, lreason, btn sm, lhead .muted) plus .p96-sub.
 * English text is [sample] and written here, not produced by any model.
 */
(() => {
  const o = window.__S96 || {};
  const S = o.state || "";
  const done = () => { window.__S96_APPLIED = true; };
  const ICON_ALERT = document.querySelector(".lreason svg")?.outerHTML || '<svg class="i" aria-hidden="true" focusable="false"><use href="#i-alert"></use></svg>';
  // [sample] English for the sample Arabic lines the review script feeds the Live list, in order
  const EN = [
    "Okay, let's start by reviewing the agenda.",
    "The first item is the new sign-up page.",
    "We need a clear checklist before the launch.",
    "Let's set a review for Sunday.",
  ];
  const MERGED = "We need a clear checklist before the launch, so let's set a review for Sunday.";

  document.head.insertAdjacentHTML("beforeend", `<style>
    /* 96-2: the English line sits in the text column, under the line it translates, on the same edge */
    .llist li.lline p.p96-sub { grid-column: -2 / -1; margin-top: -4px; font-family: inherit; font-size: 13px; line-height: 1.5; color: var(--muted); }
    .llist[dir=rtl] li.lline p.p96-sub { text-align: right; }
    .llist li.lline p.p96-sub.pend { font-style: italic; }
    .p96-pause { justify-content: flex-start; }
    .p96-pause .btn { margin-left: auto; flex: none; }
    @media (max-width: 760px) { .llist li.lline p.p96-sub { grid-column: 1 / -1; font-size: 14px; } }
  </style>`);

  const sw = (compact, labelledBy) =>
    `<button type="button" role="switch" aria-checked="true" aria-labelledby="${labelledBy}" class="lswitch on${compact ? " compact" : ""}">` +
    `<span class="ltrack" aria-hidden="true"><i></i></span><span class="lstate solo">On</span></button>`;

  // 96-1: Options drawer — one more sub-row after Live model (only while Live is on)
  function optsRow() {
    const rows = [...document.querySelectorAll(".orow.sub")];
    const last = rows[rows.length - 1];
    if (!last || document.querySelector("[data-p96=opt]")) return;
    last.insertAdjacentHTML("afterend", `<div class="orow sub" data-p96="opt">
      <span class="olab" id="opt-subs">English subtitles</span>
      <span class="octl">${sw(false, "opt-subs")}</span>
      <span class="ohint">An English line under each finished line · by LM Studio · not saved</span></div>`);
  }
  // 96-1: recorder top row — after "Live speed", same label + compact switch
  function recRow() {
    const g = document.querySelector(".rec-top .rec-live");
    if (!g || g.querySelector("[data-p96=rec]")) return;
    g.insertAdjacentHTML("beforeend", `<span class="lspeed" data-p96="rec"><span class="olab" id="rec-opt-subs">English subtitles</span>${sw(true, "rec-opt-subs")}</span>`);
  }

  const sub = (li, text, cls = "") => {
    if (li.querySelector(".p96-sub")) return;
    li.insertAdjacentHTML("beforeend", `<p class="p96-sub${cls ? " " + cls : ""}" lang="en" dir="ltr">${text}</p>`);
  };
  const lines = () => [...document.querySelectorAll(".livep li.lline:not(.partial)")].map((li) => ({ li }));

  function subs() {
    const L = lines();
    if (S === "on") L.forEach(({ li }, i) => EN[i] && sub(li, EN[i]));
    if (S === "loading") L[0] && sub(L[0].li, "Loading translator…", "pend");
    if (S === "behind") {
      // >6 waiting: the oldest are given up; a merged group gets one English line under its last line
      L[0] && sub(L[0].li, "not translated (behind)", "pend");
      L[1] && sub(L[1].li, "not translated (behind)", "pend");
      L[3] && sub(L[3].li, MERGED);
    }
  }
  function pause(reason) {
    const head = document.querySelector(".livep .lhead");
    if (!head || document.querySelector("[data-p96=pause]")) return;
    head.insertAdjacentHTML("afterend", `<p class="lreason p96-pause" role="status" data-p96="pause">${ICON_ALERT}<span>Subtitles paused — ${reason}</span><button type="button" class="btn sm">Retry</button></p>`);
  }
  function english() {
    const m = document.querySelector(".livep .lhead .muted");
    if (!m || document.querySelector("[data-p96=en]")) return;
    m.insertAdjacentHTML("afterend", `<span class="muted" data-p96="en">· English speech, no subtitles needed</span>`);
  }

  const apply = () => {
    if (o.subs) { optsRow(); recRow(); }
    if (["on", "loading", "behind"].includes(S)) subs();
    if (S === "p-lm") pause("LM Studio isn't running.");
    if (S === "p-model") pause("no text model chosen (System → Text &amp; documents).");
    if (S === "p-gpu") pause("not enough GPU memory for the text model.");
    if (S === "english") english();
  };
  apply();
  // the Live list re-renders as windows arrive; re-apply (idempotent) for a moment
  let n = 0;
  const t = setInterval(() => { apply(); if (++n > 10) { clearInterval(t); done(); } }, 100);
})();
