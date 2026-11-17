/**
 * #80-16 P5 — the web recorder's "Link to a calendar event". DESIGN PROTOTYPE injected into the running console
 * (VITE_MOCK preview) for review captures. Not production code (see mockups/p80-16-recorder-event.md).
 *
 * window.__S8016 = {
 *   chg:   "A"  a "Now in your calendar" strip in the recorder (idle drop zone + the recording panel), in the .ntgt style
 *          "B"  a "Calendar event" picker row in Options (+ the summary line names the event)
 *   state: (A) one · soon · two · twomenu · linked · none   — on the recording panel too when the page is recording
 * }
 * Sets window.__S8016_APPLIED = true when done. Reuses .ntgt / .btn / .menu / .orow / .seg classes and tokens;
 * new classes are prefixed p8016-. [sample] data only.
 */
(function () {
  const S = window.__S8016 || {};
  const $ = (q, r = document) => r.querySelector(q);
  const cal = `<svg class="i" width="15" height="15" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><rect x="3.5" y="5" width="17" height="15.5" rx="2.5" fill="none" stroke="currentColor" stroke-width="2"/><path d="M3.5 10h17M8 3v4M16 3v4" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>`;
  const x = `<svg width="12" height="12" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M6 6l12 12M18 6 6 18" stroke="currentColor" stroke-width="2.4" stroke-linecap="round"/></svg>`;
  const chev = `<svg width="12" height="12" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="m6 9 6 6 6-6" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"/></svg>`;
  // [sample] events from GET /api/calendar/now?margin_min=5
  const E1 = { t: "Q4 launch sync", when: "10:00–10:45", p: "Teams", acc: "Work", n: 5 };
  const E2 = { t: "Design review", when: "10:15–11:00", p: "Meet", acc: "Personal", n: 3 };

  const CSS = `
  #p-transcribe .newcard .dz:has(.p8016) { height: auto; padding: 16px; }
  .p8016.ntgt { position: relative; display: flex; width: min(560px, 100%); margin: 0 auto 12px; text-align: left; }
  .dz.rec .p8016.ntgt { width: 100%; margin: 10px 0 2px; }
  .p8016 .tx { overflow-wrap: anywhere; }
  .p8016 .nt-sub { color: var(--text-2); font-size: 12px; }
  .p8016 .btn { flex: none; }
  .p8016.on { background: var(--surface); border-color: var(--primary); }
  .p8016 .menu { min-width: 280px; top: calc(100% + 4px); }
  .p8016 .menu button { height: auto; min-height: 40px; padding: 6px 10px; align-items: flex-start; flex-direction: column; gap: 1px; }
  .p8016 .menu button .sub { margin: 0; }
  .p8016-sum { color: var(--primary); font-weight: 600; }
  @media (max-width: 700px) {
    .p8016.ntgt { flex-wrap: wrap; }
    .p8016 .tx { flex: 1 1 calc(100% - 30px); }
    .p8016 .btn { margin-left: 25px; height: 44px; padding: 0 16px; }
    .p8016 .menu { left: 0; right: auto; min-width: 0; width: 100%; }
  }`;
  const st = document.createElement("style");
  st.textContent = CSS;
  document.head.appendChild(st);

  function strip(state) {
    if (state === "none") return "";
    if (state === "linked")
      return `<div class="ntgt p8016 on" role="status">${cal}<span class="tx">Linked to <b>${E1.t}</b><span class="nt-sub">${E1.when} · ${E1.p} · its title and ${E1.n} invitees go with this recording</span></span><button type="button" class="btn sm ghost" aria-label="Unlink Q4 launch sync">${x}Unlink</button></div>`;
    if (state === "two" || state === "twomenu")
      return `<div class="ntgt p8016" role="status">${cal}<span class="tx"><b>2 events now</b><span class="nt-sub">${E1.t} · ${E2.t}</span></span><button type="button" class="btn sm" aria-haspopup="menu" aria-expanded="${state === "twomenu"}">Link ${chev}</button>${state === "twomenu" ? `<div class="menu" role="menu" aria-label="Link to"><button type="button" role="menuitem"><span><b>${E1.t}</b></span><span class="sub">${E1.when} · ${E1.p} · ${E1.acc} calendar</span></button><button type="button" role="menuitem"><span><b>${E2.t}</b></span><span class="sub">${E2.when} · ${E2.p} · ${E2.acc} calendar</span></button></div>` : ""}</div>`;
    const when = state === "soon" ? "starts in 4 min" : `now, ${E1.when}`;
    return `<div class="ntgt p8016" role="status">${cal}<span class="tx"><b>${E1.t}</b> · ${when}<span class="nt-sub">${E1.p} · ${E1.acc} calendar · ${E1.n} invited</span></span><button type="button" class="btn sm">Link</button></div>`;
  }

  function A(state) {
    const rec = $("#p-transcribe .dz.rec");
    const html = strip(state || "one");
    if (!html) return;
    if (rec) $(".rec-top", rec).insertAdjacentHTML("afterend", html);
    else $("#p-transcribe .newcard .dz .row.acts-r").insertAdjacentHTML("beforebegin", html);
  }

  function B() {
    const ro = $("#nt-opts .ropts") || $(".optsheet .ropts");
    if (ro) ro.insertAdjacentHTML("afterbegin", `<div class="orow"><span class="olab" id="opt-ev">Calendar event</span><span class="octl"><span class="btn sm" role="combobox" aria-labelledby="opt-ev" aria-expanded="false" style="min-width:200px;justify-content:space-between">${E1.t} · ${E1.when} ${chev}</span></span><span class="ohint">Happening now in your Work calendar · None, ${E1.t}, ${E2.t}</span></div>`);
    const sum = $("#p-transcribe .newcard .dz .sum");
    if (sum) sum.insertAdjacentHTML("beforeend", ` · <span class="p8016-sum">Event: ${E1.t}</span>`);
  }

  if (S.chg === "A") A(S.state);
  else if (S.chg === "B") B();
  window.__S8016_APPLIED = true;
})();
