/**
 * Design proposal #51 — split the System "Wording" tab into "Dictionary" + "Wording".
 * NOT production code. Nothing is written to the app.
 *
 *   window.__S51 = {
 *     tab: "dictionary" | "text" | null,   // select after injecting (null = keep the page's tab)
 *     dic: "half" | "full",                // Dictionary card width at >=1181 px (half = as today)
 *     word: "side" | "stack",              // Text model | Clean up side by side, or stacked in column 2
 *     heading: "keep" | "dictionary" | "terms",  // the Vocabulary card's own <h2>
 *   }
 *
 * Runs on the real System page (change-32 tabs shipped, change-33 Wording tab shipped) and:
 *   1. adds `Dictionary` (chip = term count) before `Wording`,
 *   2. gives the Vocabulary card its own panel — a *clone* of the real, React-rendered card, so the
 *      prototype can never fight React for the node; the shipped build moves the same component,
 *   3. hides that card inside the Wording panel and lays Text model | Clean up out side by side,
 *   4. answers `#/system?tab=dictionary` / `?tab=text` the way SYSTEM_TABS will once `dictionary` is in it,
 *   5. keeps the roving tabindex, ←/→, Home/End, the remembered tab ("system.tab") and the URL.
 *
 * All terms and suggestions on screen are SAMPLE DATA, stubbed at the network layer by the capture
 * script (p51-review.cjs); the owner's vocabulary is empty, so nothing here claims to be real.
 */
(() => {
  const O = Object.assign({ tab: null, dic: "half", word: "side", heading: "keep" }, window.__S51 || {});
  const page = document.getElementById("p-system");
  if (!page || document.getElementById("sttab-dictionary")) return; // never inject twice
  const bar = page.querySelector(".stbar");
  const strip = page.querySelector(".sttabs");
  const wpanel = document.getElementById("stpanel-text");
  const voc = page.querySelector("#stpanel-text .card.voc");
  if (!bar || !strip || !wpanel || !voc) return;

  // ------------------------------------------------------------------ styles (proposal only)
  const st = document.createElement("style");
  st.id = "s51";
  st.textContent = `
/* #51: the Dictionary panel's one card. "full" spans both columns at >=1181 px; "half" is today. */
${O.dic === "full" ? "#stpanel-dictionary > .card.voc { grid-column: 1 / -1; }" : ""}
/* #51: Wording keeps only Text model + Clean up. "side" lets them become the two grid columns
   (the shipped .voc-side is a column of column 2); "stack" keeps today's stacked column.
   The cards' DOM parent stays .voc-side, so the sysgrid's own "align-self: start" rule does not reach
   them: without this line the short Clean up card stretches to the Text model's height. */
${O.word === "side" ? "#stpanel-text .voc-side { display: contents; } #stpanel-text .voc-side > .card { align-self: start; }" : "#stpanel-text .voc-side { grid-column: 1; grid-row: 1; }"}
/* The card the Dictionary panel answers for is hidden in the Wording panel (the prototype clones it). */
#stpanel-text > .card.voc { display: none; }
`;
  document.head.append(st);

  // ------------------------------------------------------------------ panels
  const ids = ["machine", "workers", "docs", "storage", "text"];
  const panels = {};
  ids.forEach((id) => { panels[id] = document.getElementById(`stpanel-${id}`); });

  const dicPanel = document.createElement("div");
  dicPanel.className = "stpanel sysgrid";
  dicPanel.setAttribute("role", "tabpanel");
  dicPanel.id = "stpanel-dictionary";
  dicPanel.setAttribute("aria-labelledby", "sttab-dictionary");
  dicPanel.tabIndex = 0;
  dicPanel.hidden = true;

  const dicCard = voc.cloneNode(true);
  // the clone is inert: no React, no live list. Strip the ids the real card owns so nothing collides.
  dicCard.querySelectorAll("[id]").forEach((n) => n.removeAttribute("id"));
  dicCard.querySelectorAll("input, textarea").forEach((n) => { n.disabled = false; n.tabIndex = -1; });
  if (O.heading !== "keep") {
    const h = dicCard.querySelector("h2");
    if (h) h.textContent = O.heading === "dictionary" ? "Dictionary" : "Terms";
  }
  dicPanel.append(dicCard);
  wpanel.parentNode.insertBefore(dicPanel, wpanel);
  panels.dictionary = dicPanel;

  // ------------------------------------------------------------------ the tab strip (no React fibers: cloned buttons)
  const list = strip.cloneNode(false);
  const PLAN = [
    { id: "machine", label: "This machine" },
    { id: "workers", label: "Workers & models" },
    { id: "docs", label: "Documents" },
    { id: "storage", label: "Storage & access" },
    { id: "dictionary", label: "Dictionary", count: (dicCard.querySelectorAll(".voc-list > li.voc-row").length || 0) || null },
    { id: "text", label: "Wording" },
  ];
  // The workers chip is a real number: keep whatever the shipped tab shows.
  const wChip = strip.querySelector("#sttab-workers .stcnt");
  if (wChip) PLAN[1].count = Number(wChip.textContent) || null;

  const cells = {};
  PLAN.forEach((p, i) => {
    const b = document.createElement("button");
    b.type = "button";
    b.id = `sttab-${p.id}`;
    b.setAttribute("role", "tab");
    b.setAttribute("aria-controls", `stpanel-${p.id}`);
    b.setAttribute("aria-selected", "false");
    b.tabIndex = -1;
    b.textContent = p.label;
    if (p.count) {
      const c = document.createElement("span");
      c.className = "stcnt";
      c.textContent = String(p.count);
      c.setAttribute("aria-hidden", "true");
      b.append(c);
      b.setAttribute("aria-label", `${p.label}, ${p.count}`);
    }
    list.append(b);
    cells[p.id] = b;
    void i;
  });
  strip.replaceWith(list);

  // ------------------------------------------------------------------ selection
  const hashTab = (() => {
    const q = (location.hash.split("?")[1] || "");
    const v = new URLSearchParams(q).get("tab");
    return v && cells[v] ? v : null;
  })();
  const remembered = (() => { try { return localStorage.getItem("system.tab"); } catch { return null; } })();
  const first = O.tab && cells[O.tab] ? O.tab : hashTab || (remembered && cells[remembered] ? remembered : "machine");
  const scroller = document.querySelector(".main");

  function select(id, { url = true, focus = false, scroll = true } = {}) {
    if (!cells[id]) id = "machine";
    PLAN.forEach((p) => {
      const on = p.id === id;
      if (panels[p.id]) panels[p.id].hidden = !on;
      cells[p.id].setAttribute("aria-selected", on ? "true" : "false");
      cells[p.id].tabIndex = on ? 0 : -1;
    });
    if (url) {
      const href = "#/system" + (id === "machine" ? "" : `?tab=${id}`);
      try { history.replaceState(history.state, "", href); } catch { /* file:// */ }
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
    const order = PLAN.map((p) => p.id);
    const cur = order.indexOf(document.activeElement && document.activeElement.id.replace("sttab-", ""));
    if (cur < 0) return;
    let next = null;
    if (e.key === "ArrowRight") next = order[(cur + 1) % order.length];
    else if (e.key === "ArrowLeft") next = order[(cur - 1 + order.length) % order.length];
    else if (e.key === "Home") next = order[0];
    else if (e.key === "End") next = order[order.length - 1];
    if (next) { e.preventDefault(); select(next, { focus: true, scroll: false }); }
  });

  select(first, { url: true, scroll: false });
  window.__S51_APPLIED = true;
})();
