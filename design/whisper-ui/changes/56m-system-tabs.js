/**
 * Change 56m (proposed) — fewer System tabs. Review only, not imported by the app.
 * Injected on the real System page: hides the six shipped tab buttons, adds the grouped ones, shows the shipped
 * panels that belong to the open group one after another with a section heading between them (no card is changed).
 * Connections is the #56 card (changes/56-home-assistant.js must be loaded first for its panel).
 *
 *   window.__S52 = { opt: "A" | "B" | "C", open: <group id> }
 *
 * Group ids reuse the first member's shipped id, so old deep links keep working without a rewrite:
 *   A (5): machine[machine, workers] · dictionary · text[text, docs] · storage · connections
 *   B (4): machine[machine, workers] · dictionary · text[text, docs] · storage[storage, connections]
 *   C (3): machine[machine, workers, dictionary] · text[text, docs] · storage[storage, connections]
 * Aliases: ?tab=workers → machine#sec-workers, ?tab=docs → text#sec-docs, ?tab=connections → its group,
 *          (C) ?tab=dictionary → machine#sec-dictionary. A plain #/system still opens the first group at the top.
 */
(function () {
  const o = window.__S52 || {};
  const OPT = {
    A: [["machine", "Machines & models", ["machine", "workers"]], ["dictionary", "Dictionary", ["dictionary"]], ["text", "Text & documents", ["text", "docs"]], ["storage", "Storage & access", ["storage"]], ["connections", "Connections", ["connections"]]],
    B: [["machine", "Machines & models", ["machine", "workers"]], ["dictionary", "Dictionary", ["dictionary"]], ["text", "Text & documents", ["text", "docs"]], ["storage", "Access & connections", ["storage", "connections"]]],
    C: [["machine", "Transcription", ["machine", "workers", "dictionary"]], ["text", "Text & documents", ["text", "docs"]], ["storage", "Access & connections", ["storage", "connections"]]],
  };
  const SEC = { machine: "This machine", workers: "Workers & models", dictionary: "Dictionary", text: "Wording", docs: "Documents", storage: "Storage & access", connections: "Connections" };
  const groups = OPT[o.opt || "A"];
  const openId = o.open || groups[0][0];
  const css = `
.p56m-sec{grid-column:1/-1;display:flex;align-items:center;gap:10px;margin:10px 0 -2px;font-size:11px;font-weight:600;letter-spacing:.05em;text-transform:uppercase;color:var(--faint)}
.p56m-sec:after{content:"";flex:1;height:1px;background:var(--border)}
.p56m-sec:first-child{margin-top:0}
.stpanel.p56m-follow{margin-top:14px}
`;
  let st = document.getElementById("p56m-css");
  if (!st) { st = document.createElement("style"); st.id = "p56m-css"; document.head.appendChild(st); }
  st.textContent = css;

  const strip = document.querySelector(".sttabs");
  const count = (id) => { const b = document.getElementById("sttab-" + id); const c = b && b.querySelector(".stcnt"); return c ? c.textContent : ""; };
  const counts = { workers: count("workers"), dictionary: count("dictionary") };
  strip.querySelectorAll("[role=tab]").forEach((b) => { if (!b.dataset.p56m) { b.hidden = true; b.style.display = "none"; } });
  strip.querySelectorAll("[data-p56m]").forEach((b) => b.remove());
  for (const [id, label, members] of groups) {
    const b = document.createElement("button");
    b.type = "button"; b.setAttribute("role", "tab"); b.dataset.p56m = "1"; b.id = "sttab-g-" + id;
    b.setAttribute("aria-selected", String(id === openId)); b.tabIndex = id === openId ? 0 : -1;
    const n = members.includes("workers") && !members.includes("dictionary") ? counts.workers : members.length === 1 && members[0] === "dictionary" ? counts.dictionary : "";
    b.innerHTML = label + (n ? `<span class="stcnt" aria-hidden="true">${n}</span>` : "");
    strip.appendChild(b);
  }

  // show the open group's shipped panels in order, each after the first with a section heading
  const members = groups.find((g) => g[0] === openId)[2];
  const page = document.querySelector("#p-system");
  document.querySelectorAll(".stpanel").forEach((p) => (p.hidden = true));
  document.querySelectorAll(".p56m-sec").forEach((h) => h.remove());
  members.forEach((m, i) => {
    const p = document.getElementById("stpanel-" + m);
    if (!p) return;
    p.hidden = false;
    page.appendChild(p); // order: as listed
    p.classList.toggle("p56m-follow", i > 0);
    if (members.length > 1) {
      const h = document.createElement("h2");
      h.className = "p56m-sec"; h.id = "sec-" + m; h.textContent = SEC[m];
      p.insertBefore(h, p.firstChild);
    }
  });
  window.__S52_APPLIED = true;
})();
