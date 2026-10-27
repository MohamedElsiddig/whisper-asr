/* #52f — phone 390 px fixes, injected on the real pages (design only). Applies at ≤700 px only.
 *  f1  History: the 8-column table scrolls sideways inside the card, so Status and Open start off-screen and each
 *      file name wraps to 3 lines → each job becomes a 2-line row: name (1 line, ellipsis) + "date · duration ·
 *      language · status"; the whole row opens the job; ⋯ keeps the menu (44 px).
 *  f2  Transcribe: four KPI cards + the runtime line take the first ~330 px → one status line
 *      ("● Healthy · 15.5× realtime · 0 jobs today") that links to System; the full cards stay on desktop.
 *  f3  Targets under 40 px on the job page (Timestamps / Full text 30, line timestamp chips 30, line edit 30,
 *      the failure strip's Try again 26) → 40 px, the height the phone already uses for buttons and tabs.
 */
(() => {
  const st = document.createElement("style");
  st.textContent = `@media (max-width:700px){
  .s52f #p-history .dt thead{display:none}
  .s52f #p-history .dt, .s52f #p-history .dt tbody{display:block;min-width:0!important;width:100%}
  .s52f #p-history .dt tr{display:grid;grid-template-columns:1fr auto;grid-template-areas:"f a" "m a";align-items:center;column-gap:8px;padding:10px 14px;border-bottom:1px solid var(--row);min-height:60px}
  .s52f #p-history .dt td{display:none;padding:0;border:0;height:auto;min-height:0;line-height:1.35}
  .s52f #p-history .dt td.wrap{display:block;grid-area:f;min-width:0}
  .s52f #p-history .dt td.wrap .fcell a{display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;font-weight:600}
  .s52f #p-history .dt td.f52m{display:block;grid-area:m;font-size:12.5px;color:var(--muted)}
  .s52f #p-history .dt td:last-child{display:block;grid-area:a}
  .s52f #p-history .dt tr.sn{display:block;min-height:0;padding:0 14px 8px}.s52f #p-history .dt tr.sn td{display:none}.s52f #p-history .dt tr.sn td[colspan]{display:block}
  .s52f #p-history .dt tr:has(+ tr.sn){border-bottom:0}
  .s52f #p-history .dt td:last-child .btn{display:none}.s52f #p-history .dt td:last-child .rowacts{display:flex}.s52f #p-history .dt td:last-child .iconbtn{display:inline-grid;place-items:center;width:44px;height:44px}
  .s52f .kpis,.s52f .runtime{display:none!important}
  .f52k{display:flex;align-items:center;gap:8px;font-size:13px;padding:2px 2px 10px;color:var(--text-2)}.f52k .dot{width:8px;height:8px;border-radius:50%;background:var(--green)}.f52k a{margin-left:auto;color:var(--primary);font-weight:600;padding:10px 0}
  .s52f .seg.vt button,.s52f .segs li .ts,.s52f .segs li .ledit,.s52f .segs li button[aria-label="Edit this line"]{min-height:40px;height:40px}
  .s52f .segs li button[aria-label="Edit this line"]{min-width:40px}
  .s52f .card.job [role=alert] .btn, .s52f .card.job .btn.sm{height:40px}}`;
  document.head.appendChild(st);
  document.body.classList.add("s52f");
  document.querySelectorAll("#p-history .dt tbody tr").forEach((tr) => {
    const td = tr.children; if (td.length < 8 || tr.querySelector(".f52m")) return;
    const m = document.createElement("td"); m.className = "f52m";
    m.textContent = [td[0].textContent, tr.querySelector("td.num.mono")?.textContent || "", td[3].textContent.replace(/\s*\(.*\)/, ""), tr.querySelector(".status")?.textContent || ""].map((s) => s.trim()).filter(Boolean).join(" · ");
    tr.insertBefore(m, td[1].nextSibling);
  });
  const k = document.querySelector("#p-transcribe .kpis");
  if (k && !document.querySelector(".f52k")) {
    const v = (i) => (k.children[i]?.querySelector(".v b, .v")?.textContent || "").trim().split(/\s/)[0];
    const d = document.createElement("div"); d.className = "f52k";
    d.innerHTML = `<span class="dot" aria-hidden="true"></span><span><b>${v(0) || "Healthy"}</b> · ${v(1) || "15.5"}× realtime · ${v(3) || "0.0"} min today</span><a href="#/system">Details</a>`;
    k.before(d);
  }
  window.__S52_APPLIED = true;
})();
