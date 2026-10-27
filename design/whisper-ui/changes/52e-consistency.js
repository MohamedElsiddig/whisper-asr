/* #52e — consistency pass, injected on the real pages (design only). No new colours, no restyle: each fix makes
 * one screen use a pattern another screen already ships.
 *  e1  One control height per toolbar: History's field 30 · language seg 40 · selects 30 → all 32
 *      (the seg uses the shipped .seg.sm sizing: 3 px track, 26 px buttons).
 *  e2  One failure pattern: the Clean up page's red sentence + buttons under it (indented 13 px more than Compare's
 *      button) → the job card's failure strip: tinted row, lead in bold, reason after it, actions on the right.
 *  e3  One empty state: History's "No jobs match these filters." plain table row → the Search page's .sempty
 *      (icon, heading, one line, one button "Clear filters").
 *  e4  Primary count: a view keeps one filled primary. On Transcribe, "Upload another" (filled) sits under
 *      "Choose file" (filled) → "Upload another" becomes the soft-primary split the Documents button already uses.
 *  e6  Contrast: light "Others" speaker chip is 4.48:1 (11 px --muted on --inset) → --faint (4.86:1). Dark unchanged.
 */
(() => {
  const ICON = (n) => `<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><use href="#i-${n}"></use></svg>`;
  const st = document.createElement("style");
  st.textContent = `
  #p-history .toolbar .field{height:32px}#p-history .toolbar .sel{height:32px}
  #p-history .toolbar .seg{padding:3px;gap:3px;border-radius:9px}#p-history .toolbar .seg button{height:24px;padding:0 11px;font-size:12px;border-radius:6px}
  .cstart{display:grid!important;grid-template-columns:auto 1fr auto;align-items:center;column-gap:10px;row-gap:2px;margin:12px 13px;padding:10px 13px!important;border:1px solid color-mix(in srgb,var(--red) 30%,var(--border));background:var(--red-soft);border-radius:var(--r-ctl);text-align:left}
  .cstart:before{content:"";grid-row:1/3;width:14px;height:14px;background:var(--red);-webkit-mask:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='black' stroke-width='2' stroke-linecap='round'%3E%3Cpath d='M12 3 2 20h20L12 3zM12 10v4M12 17h.01'/%3E%3C/svg%3E") center/contain no-repeat}
  .cstart p{margin:0!important;font-size:12.5px;grid-column:2}.cstart .merr{font-weight:600}
  .cstart .acts{grid-column:3;grid-row:1/3;display:flex;gap:8px}
  .e52empty{padding:40px 24px 44px;text-align:center}
  .e52empty .ic{width:38px;height:38px;margin:0 auto 12px;border-radius:50%;background:var(--inset);display:grid;place-items:center;color:var(--muted)}
  .e52empty h3{margin:0 0 5px;font-size:14.5px;font-weight:600}.e52empty p{margin:0 auto 12px;font-size:12.5px;color:var(--muted)}
  :root:not([data-theme=dark]) .spk.oth{color:var(--faint)}
  .s52e-up .jh .right .split.primary .btn{background:var(--primary-soft);color:var(--primary);border-color:var(--soft-btn-border);box-shadow:none}
  @media (max-width:700px){#p-history .toolbar .field{height:44px}#p-history .toolbar .sel{height:40px}#p-history .toolbar .seg button{height:34px}}`;
  document.head.appendChild(st);
  document.body.classList.add("s52e-up");
  const msg = document.querySelector("#p-history td.msg");
  if (msg && /match|No jobs/.test(msg.textContent)) {
    const filtered = /match/.test(msg.textContent);
    msg.innerHTML = `<div class="e52empty"><div class="ic">${ICON(filtered ? "search" : "hist")}</div><h3>${filtered ? "No recordings match" : "No recordings yet"}</h3>
      <p>${filtered ? "Try another word, or widen the date range." : "Record or upload one on the Transcribe page."}</p>
      <button type="button" class="btn">${filtered ? "Clear filters" : "Open Transcribe"}</button></div>`;
  }
  window.__S52_APPLIED = true;
})();
