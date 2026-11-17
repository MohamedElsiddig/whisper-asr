/**
 * #84-4 Past recordings — DESIGN PROTOTYPE injected into the live console (System → Storage & access → Notes).
 * Not production code. Adds one .kv row under the live "Draft my notes automatically" row (84-3), reusing
 * .kv / .sub / .btn sm / .spin / .msg / <details> + the house icons. Counts are [sample].
 *
 * window.__S844 = { state }
 *   idle      N recordings where you speak have no draft yet + [Draft notes for past recordings]
 *   running   spinner · Drafting 2 of 5… · you can leave this page
 *   done      5 drafted · 3 skipped — Why? (closed)      done_open  the same, reasons open
 *   none      All past recordings are drafted
 *   no_model  No text model set up — Set up a text model (System → Text model)
 *   cloud_off The text model is in the cloud and cloud is off — Open Text model
 */
(function () {
  const S = window.__S844 || {};
  const $ = (q, r = document) => r.querySelector(q);
  const ic = (n) => `<svg class="i" aria-hidden="true" focusable="false"><use href="#i-${n}"></use></svg>`;
  const css = `
    .sysnotes .p844 .spin { color: var(--violet); }
    .sysnotes .p844 > svg.i { width: 14px; height: 14px; flex: none; }
    .sysnotes .p844 .ok { color: var(--green); }
    .sysnotes .p844 details { flex-basis: 100%; }
    .sysnotes .p844 summary { display: inline-flex; align-items: center; min-height: 32px; cursor: pointer; color: var(--primary); font-weight: 600; }
    .sysnotes .p844 ul { margin: 2px 0 4px; padding-left: 18px; color: var(--muted); line-height: 1.7; }
    .sysnotes .p844 ul b { color: var(--text); font-weight: 600; }
    @media (max-width: 760px) { .sysnotes .p844 .btn { flex-basis: 100%; height: 44px; justify-content: center; } }`;
  document.head.insertAdjacentHTML("beforeend", `<style>${css}</style>`);
  const TM = "#/system?sec=text-model"; // build: hrefFor.systemSection("text-model")
  const why = (open) => `<details${open ? " open" : ""}><summary>Why 3 skipped?</summary><ul>
      <li><b>2</b> — you don't speak in them (no 65 %+ match or This is me)</li>
      <li><b>1</b> — no speakers found · fix: Re-run ▾ → Find speakers on its page</li>
      <li>Also: <b>2</b> of the 5 already had your writing → only <b>My to-dos</b> added at the end</li>
    </ul></details>`;
  const R = {
    idle: `<span><b>5</b> recordings where you speak have no draft yet</span>
      <button type="button" class="btn sm">${ic("spark")}Draft notes for past recordings</button>`,
    running: `<span class="spin" aria-hidden="true"></span><span><b>Drafting 2 of 5…</b></span>
      <span class="sub">you can leave this page</span>`,
    done: `${ic("check").replace('class="i"', 'class="i ok"')}<span><b>5 drafted</b> · 3 skipped</span>${why(false)}`,
    done_open: `${ic("check").replace('class="i"', 'class="i ok"')}<span><b>5 drafted</b> · 3 skipped</span>${why(true)}`,
    none: `${ic("check").replace('class="i"', 'class="i ok"')}<span>All past recordings are drafted</span>`,
    no_model: `<span>No text model set up — drafting needs one.</span><a href="${TM}">Open Text model</a>`,
    cloud_off: `<span>Your text model is in the cloud and cloud is off.</span><a href="${TM}">Open Text model</a>`,
  };
  const dd = $("#set-draft-l").nextElementSibling;
  dd.insertAdjacentHTML("afterend", `<dt id="set-past-l">Past recordings</dt>
    <dd class="p844" role="status" aria-labelledby="set-past-l">${R[S.state || "idle"]}</dd>`);
})();
