// Change 15: transcript actions move to the top of the job card (under the header) and stay sticky while scrolling the page.
(() => {
  const card = document.querySelector("section.card.job"); if (!card) return "no card";
  const head = card.querySelector(".jh") || card.firstElementChild;
  const acts = card.querySelector(".acts"); const docs = card.querySelector(".docs");
  if (!acts) return "no acts";
  const bar = document.createElement("div"); bar.className = "actsbar";
  bar.appendChild(acts); head.after(bar);
  if (docs) bar.after(docs);                        // documents directly under the actions
  const s = document.createElement("style");
  s.textContent = `
  .actsbar{position:sticky;top:0;z-index:5;background:var(--surface);border-bottom:1px solid var(--border);box-shadow:0 6px 12px -10px rgba(16,24,40,.25)}
  .actsbar .acts{padding:9px 13px}
  section.card.job .docs{margin:10px 13px 0}
  section.card.job > .stats, section.card.job .stats{border-top:1px solid var(--border)}
  `;
  // stick just below any sticky/fixed page header (phone top bar + tabs)
  let top = 0; document.querySelectorAll("body *").forEach((e) => { if (e === bar || bar.contains(e)) return; const cs = getComputedStyle(e);
    if ((cs.position === "sticky" || cs.position === "fixed") && parseFloat(cs.top || "0") <= 80) { const r = e.getBoundingClientRect(); if (r.top <= 80 && r.height < 200 && r.width > innerWidth * .6) top = Math.max(top, r.bottom); } });
  s.textContent += `.actsbar{top:${Math.round(top)}px}
  @media (max-width:640px){.actsbar .acts{flex-wrap:nowrap;overflow-x:auto;scrollbar-width:none;padding:8px 12px;gap:6px}.actsbar .acts::-webkit-scrollbar{display:none}
   .actsbar .acts > *{flex:none}.actsbar .acts .vsep{display:none}.actsbar .acts .push{margin-left:6px}
   .actsbar{-webkit-mask-image:linear-gradient(90deg,#000 88%,transparent);mask-image:linear-gradient(90deg,#000 88%,transparent)}}`;
  document.head.appendChild(s); return "ok top=" + Math.round(top);
})();
