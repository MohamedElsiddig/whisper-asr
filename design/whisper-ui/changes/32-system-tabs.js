/**
 * Design proposal #32 — System page tabs. NOT production code.
 *
 * Runs against the real console (System page only) and re-groups the *existing* cards into tabs.
 * No card is rebuilt, restyled or reworded: the cards are moved as they are. Two taxonomies:
 *
 *   window.__ST = { mode: "a" | "b", tab: "<panel id>", counts: 1, cont: "machine" | "workers" }
 *
 *   mode "a"  (recommended)  This machine · Workers & models · Documents · Storage & access
 *   mode "b"  (one per card) This machine · Workers · Models · Storage · Security · Documents
 *                            (b splits two cards: Models out of Worker, Access out of Settings)
 *
 * Behaviour implemented here, as specced in mockups/system-tabs.md:
 *   - deep link `#/system?tab=<id>`, legacy `#/system?providers` opens Documents
 *   - last tab remembered in localStorage ("system.tab")
 *   - role=tablist / role=tab / role=tabpanel, roving tabindex, ArrowLeft/Right, Home/End
 *   - the scroller returns to the top when the tab changes
 *   - count chips only where the number is real (workers, installed models)
 */
(async () => {
  const O = Object.assign({ mode: "a", tab: null, counts: 1, cont: "machine" }, window.__ST || {});
  const page = document.getElementById("p-system");
  // Never inject twice: a second pass would wrap the panels again (and the panels carry .sysgrid).
  if (!page || page.querySelector(":scope > .stbar")) return;
  const grid = page && page.querySelector(".sysgrid");
  if (!grid) return;

  // ------------------------------------------------------------------ real data (counts only)
  const [health, workers] = await Promise.all([
    fetch("/api/health").then((r) => r.json()).catch(() => null),
    fetch("/api/workers").then((r) => r.json()).catch(() => null),
  ]);
  const models = (health && health.worker && health.worker.models) || [];
  const installed = models.filter((m) => m.installed).length || models.length || 0;

  // ------------------------------------------------------------------ the cards, as they are
  const card = {
    machine: page.querySelector(".sysgrid > .hmcard"),
    workers: page.querySelector("#workers"),
    worker: page.querySelector('section[aria-labelledby="h-worker"]'),
    containers: page.querySelector('section[aria-labelledby="h-cont"]'),
    settings: page.querySelector('section[aria-labelledby="h-set"]'),
    providers: page.querySelector("#providers"),
    prompts: page.querySelector("#prompts"),
  };
  if (!card.machine || !card.workers || !card.settings) return;

  // Row count actually rendered (the disabled builtin Mac row is filtered out on Linux).
  const workerRows = card.workers.querySelectorAll(".wlist > li:not(.padd)").length;

  // ---- mode b only: split "Access" out of the Settings card, "Models" out of the Worker card.
  function newCard(title, note, id) {
    const s = document.createElement("section");
    s.className = "card";
    s.setAttribute("aria-labelledby", id);
    s.innerHTML = `<div class="ch"><h2 id="${id}">${title}</h2><span class="note left">${note}</span></div>`;
    return s;
  }
  function splitForB() {
    const access = card.settings.querySelector(".access");
    if (access) {
      const sub = access.querySelector(".subh");
      if (sub) sub.style.display = "none"; // the card header says "Access" now
      const sec = newCard("Access", "password for the whole app on the LAN", "h-access");
      sec.append(access);
      card.access = sec;
    }
    const m = card.worker.querySelector(".models");
    if (m) {
      const micro = m.querySelector(".mh2 .micro");
      if (micro) micro.style.display = "none"; // the card header says "Models" now
      const sec = newCard("Models", "downloaded on this machine", "h-models");
      sec.append(m);
      card.models = sec;
    }
  }
  if (O.mode === "b") splitForB();

  // ------------------------------------------------------------------ plan
  const PLAN = {
    a: [
      { id: "machine", label: "This machine", cards: ["machine", O.cont === "workers" ? null : "containers"] },
      { id: "workers", label: "Workers & models", cards: ["workers", "worker"], count: workerRows || null },
      { id: "docs", label: "Documents", cards: ["providers", "prompts"] },
      { id: "storage", label: "Storage & access", cards: ["settings"] },
    ],
    b: [
      { id: "machine", label: "This machine", cards: ["machine"] },
      { id: "workers", label: "Workers", cards: ["workers", "worker"] },
      { id: "models", label: "Models", cards: ["models"], count: installed || null },
      { id: "storage", label: "Storage", cards: ["settings"] },
      { id: "security", label: "Security", cards: ["access"] },
      { id: "docs", label: "Documents", cards: ["providers", "prompts"] },
    ],
  };
  if (O.mode === "a" && O.cont === "workers") {
    PLAN.a[1].cards.push("containers");
  }
  const plan = PLAN[O.mode] || PLAN.a;

  // ------------------------------------------------------------------ styles (proposal only)
  const st = document.createElement("style");
  st.id = "st32";
  st.textContent = `
/* #32a page-level section tabs. Reuses the change-12 solid-switch language, one step larger than
   in-card tabs (34px/14px) so a card's own tabs never read as a sibling of these. */
.stbar { position: sticky; top: 0; z-index: 3; display: flex; align-items: center; gap: 10px; flex-wrap: wrap;
         margin: 0 -22px 14px; padding: 12px 22px 10px; background: var(--bg); border-bottom: 1px solid var(--border); }
.sttabs { display: inline-flex; align-items: center; gap: 4px; padding: 4px; background: var(--seg-track);
          border: 1px solid var(--border); border-radius: 10px; flex-wrap: wrap; }
.sttabs [role=tab] { display: inline-flex; align-items: center; gap: 7px; height: 36px; padding: 0 16px;
          border: 0; border-radius: 8px; background: none; font-size: 14px; font-weight: 600; color: var(--seg-text);
          white-space: nowrap; cursor: pointer; transition: background-color .12s, color .12s; }
.sttabs [role=tab]:hover:not([aria-selected=true]) { background: var(--seg-hover); color: var(--text); }
.sttabs [role=tab][aria-selected=true] { background: var(--primary); color: var(--on-primary); box-shadow: var(--seg-active-shadow); }
.sttabs [role=tab]:focus-visible { outline: 2px solid var(--primary); outline-offset: 2px; }
/* count chip: real numbers only, quiet so it never reads as a second tab */
.stcnt { display: inline-flex; align-items: center; justify-content: center; min-width: 13px; height: 16px; padding: 0 2px;
         border-radius: 5px; background: transparent; font: 600 10.5px var(--mono); color: var(--faint);
         font-feature-settings: normal; letter-spacing: 0; }
.sttabs [role=tab][aria-selected=true] .stcnt { color: color-mix(in srgb, var(--on-primary) 80%, transparent); }
.stpanel { flex: none; display: grid; gap: 14px; }
.stpanel[hidden] { display: none; }
.stpanel > .card { align-self: start; }
.stpanel > .card[style*="span 2"] { grid-row: auto !important; }
@media (prefers-reduced-motion: reduce) { .sttabs [role=tab] { transition: none; } }
/* phone: same segmented look, two per row, 40px targets, not sticky (it would stack a third bar
   under the page header + the mobile page nav) */
@media (max-width: 700px) {
  .stbar { position: static; margin: 0 0 12px; padding: 0 0 12px; }
  .sttabs { display: flex; width: 100%; }
  .sttabs [role=tab] { flex: 1 1 calc(50% - 4px); height: 40px; padding: 0 10px; font-size: 13.5px; justify-content: center; }
}
`;
  document.head.append(st);

  // ------------------------------------------------------------------ markup
  const bar = document.createElement("div");
  bar.className = "stbar";
  const list = document.createElement("div");
  list.className = "sttabs";
  list.setAttribute("role", "tablist");
  list.setAttribute("aria-label", "System sections");
  bar.append(list);

  const panels = {};
  const cells = {};
  const idxOf = {};
  plan.forEach((p, i) => {
    const panel = document.createElement("div");
    panel.className = "stpanel sysgrid";
    panel.setAttribute("role", "tabpanel");
    panel.id = `stpanel-${p.id}`;
    panel.setAttribute("aria-labelledby", `sttab-${p.id}`);
    panel.tabIndex = 0;
    p.cards.filter(Boolean).forEach((k) => { if (card[k]) panel.append(card[k]); });
    panel.hidden = true;
    panels[p.id] = panel;

    const b = document.createElement("button");
    b.type = "button";
    b.id = `sttab-${p.id}`;
    b.setAttribute("role", "tab");
    b.setAttribute("aria-controls", panel.id);
    b.setAttribute("aria-selected", "false");
    b.tabIndex = -1;
    b.textContent = p.label;
    if (O.counts && p.count) {
      const c = document.createElement("span");
      c.className = "stcnt";
      c.textContent = String(p.count);
      c.setAttribute("aria-hidden", "true");
      b.append(c);
      b.setAttribute("aria-label", `${p.label}, ${p.count}`);
    }
    list.append(b);
    cells[p.id] = b;
    idxOf[p.id] = i;
  });
  page.insertBefore(bar, grid);
  const frag = document.createDocumentFragment();
  plan.forEach((p) => frag.append(panels[p.id]));
  // The panels replace the single grid: the grid node is emptied and hidden, panels take its place.
  grid.replaceWith(frag);

  // ------------------------------------------------------------------ selection + URL
  const remembered = (() => { try { return localStorage.getItem("system.tab"); } catch { return null; } })();
  const hash = location.hash || "";
  const q = hash.split("?")[1] || "";
  const params = new URLSearchParams(q);
  const legacyProviders = params.has("providers");
  const wanted = params.get("tab") || (legacyProviders ? "docs" : null) || remembered;
  const first = wanted && panels[wanted] ? wanted : plan[0].id;
  const scroller = document.querySelector(".main");

  function select(id, { url = true, focus = false, scroll = true } = {}) {
    if (!panels[id]) id = plan[0].id;
    plan.forEach((p) => {
      const on = p.id === id;
      panels[p.id].hidden = !on;
      cells[p.id].setAttribute("aria-selected", on ? "true" : "false");
      cells[p.id].tabIndex = on ? 0 : -1;
    });
    if (url) {
      // replaceState keeps the SPA router asleep: no hashchange, the page is not re-rendered.
      const base = "#/system" + (id === plan[0].id && !params.get("tab") ? "" : `?tab=${id}`);
      try { history.replaceState(history.state, "", base); } catch { /* file:// */ }
    }
    try { localStorage.setItem("system.tab", id); } catch { /* private mode */ }
    if (scroll) {
      if (scroller && scroller.scrollHeight > scroller.clientHeight) scroller.scrollTo({ top: 0 });
      else window.scrollTo({ top: 0 });
    }
    if (focus) cells[id].focus();
  }

  list.addEventListener("click", (e) => {
    const b = e.target.closest("[role=tab]");
    if (b) select(b.id.replace("sttab-", ""), { focus: true });
  });
  list.addEventListener("keydown", (e) => {
    const ids = plan.map((p) => p.id);
    const cur = ids.indexOf(document.activeElement && document.activeElement.id.replace("sttab-", ""));
    if (cur < 0) return;
    let next = null;
    if (e.key === "ArrowRight") next = ids[(cur + 1) % ids.length];
    else if (e.key === "ArrowLeft") next = ids[(cur - 1 + ids.length) % ids.length];
    else if (e.key === "Home") next = ids[0];
    else if (e.key === "End") next = ids[ids.length - 1];
    if (next) { e.preventDefault(); select(next, { focus: true, scroll: false }); }
  });

  select(first, { url: true, scroll: false });
  window.__ST_APPLIED = true;
})();
