/* #52a — proposed navigation, injected on the real page (design only).
 * Sidebar: Transcribe · History · Notes (P9, later) | SETTINGS: System · API. Search folds into History (52b);
 * Compare / Clean up become transcript tabs (52c), so a transcript highlights History instead of nothing.
 * Phone tabs: Transcribe · History · System · API (4 instead of 5). window.__S52 = { page: "history" | ... } */
(() => {
  const o = window.__S52 || {};
  const route = location.hash.replace(/^#\/?/, "").split(/[/?]/)[0];
  const cur = o.page || ({ "": "transcribe", job: "history", compare: "history", cleanup: "history", search: "history", history: "history", system: "system", "api-docs": "api" }[route] || "transcribe");
  const ICON = (id) => `<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><use href="#i-${id}"></use></svg>`;
  const items = [["transcribe", "Transcribe", "mic", "#/"], ["history", "History", "hist", "#/history"], ["notes", "Notes", "note", "#", "P9"], ["-", "Settings"], ["system", "System", "srv", "#/system"], ["api", "API", "code", "#/api-docs"]];
  const st = document.createElement("style");
  st.textContent = `.s52a .nav:not(.n52){display:none}.n52 .grp{font:600 10.5px/1 var(--sans);letter-spacing:.06em;text-transform:uppercase;color:var(--faint);padding:16px 11px 6px}
  .n52 a.later{color:var(--faint)}.n52 a .lt{margin-left:auto;font:500 10.5px var(--mono);color:var(--faint);border:1px dashed var(--border-strong);border-radius:6px;padding:1px 6px}
  @media (max-width:700px){.s52a .mtabs:not(.m52){display:none}.m52{display:flex!important}.m52 a{flex:1;justify-content:center}}`;
  document.head.appendChild(st);
  document.body.classList.add("s52a");
  const nav = document.querySelector(".side .nav");
  if (nav) {
    const n = document.createElement("nav"); n.className = "nav n52"; n.setAttribute("aria-label", "Pages");
    n.innerHTML = items.map(([id, l, ic, h, later]) => id === "-" ? `<div class="grp">${l}</div>` :
      `<a href="${h}" class="${later ? "later" : ""}" ${id === cur ? 'aria-current="page"' : ""} ${later ? 'aria-disabled="true"' : ""}>${ICON(ic)}${l}${later ? `<span class="lt">${later}</span>` : ""}</a>`).join("");
    nav.after(n);
  }
  const mt = document.querySelector(".mtabs");
  if (mt) {
    const m = document.createElement("nav"); m.className = "mtabs m52"; m.setAttribute("aria-label", "Pages (compact)");
    m.innerHTML = items.filter(([id, , , , later]) => id !== "-" && !later).map(([id, l, , h]) => `<a href="${h}" ${id === cur ? 'aria-current="page"' : ""}>${l}</a>`).join("");
    mt.after(m);
  }
  window.__S52_APPLIED = true;
})();
