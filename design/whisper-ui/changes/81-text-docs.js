// #81 — System → Text & documents vs Storage & access (proposal, not approved). Injected by tools/p81-review.cjs.
// window.__S81 = { opt: "A" | "B", show: "keys" }. Both options: the provider-keys tile is "Cloud AI" (card "Cloud AI providers"),
// the "System → Wording/Providers" hints name real sections.
// A: Cloud AI stays on Text & documents, its own group between Wording and Documents.
// B: Cloud AI moves to Storage & access, after API keys (show: "keys" opens it there).
(() => {
  const { opt = "A", show } = window.__S81 || {};
  const EXACT = {
    Documents: "Cloud AI", // the tile (scoped below); "Cloud providers" is cut off on a 390 phone tile
    "Document generation": "Cloud AI providers",
    "writes the requirements doc + English translation": "API keys for Claude, OpenAI and others · used by the Text model (Cloud) and Generate documents",
    "cleans up and translates a transcript": "clean-up · translation · edit by voice · assistant · summaries · speaker names",
    Default: "For docs", // the radio (scoped below); "Writes documents" is cut off in the 2560 column
    "Open Providers": "Open Cloud AI",
    "Open Wording": "Open Text model",
    "Keys are stored in the app's local volume, never shown again in full. Transcripts are sent to the chosen provider only when you press Generate documents.":
      "Keys are stored in the app's local volume, never shown again in full. Text goes to a provider only when you press Generate documents, or when the Text model is set to Cloud.",
  };
  const PHRASE = [
    [/System → Providers/g, "System → Cloud AI"],
    [/System → Wording/g, "System → Text model"],
    [/^(\d+) keyed$/g, (_, n) => `${n} key${n === "1" ? "" : "s"}`],
    [/Text & documents · Documents$/g, opt === "B" ? "Storage & access · Cloud AI" : "Text & documents · Cloud AI"],
  ];
  if (opt === "B" && show === "keys") PHRASE.push([/Storage & access · Retention$/g, "Storage & access · Cloud AI"]);
  const SCOPE = { Documents: ".sysd-tn", Default: ".prov" };
  const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  const nodes = [];
  while (w.nextNode()) nodes.push(w.currentNode);
  for (const n of nodes) {
    const t = n.nodeValue.trim();
    if (!t) continue;
    if (EXACT[t] !== undefined && (!SCOPE[t] || n.parentElement.closest(SCOPE[t]))) { n.nodeValue = n.nodeValue.replace(t, EXACT[t]); continue; }
    let v = n.nodeValue;
    for (const [re, to] of PHRASE) v = v.replace(re, to);
    if (v !== n.nodeValue) n.nodeValue = v;
  }
  for (const el of document.querySelectorAll("[title]")) {
    let x = el.getAttribute("title");
    for (const [re, to] of PHRASE) x = x.replace(re, to);
    el.setAttribute("title", x);
  }
  for (const r of document.querySelectorAll(".prov input[name=defprov]")) r.closest("label")?.setAttribute("title", "This provider writes meeting documents");

  const nav = document.querySelector("#stpanel-text .sysd-nav");
  const tile = (root, id) => root.querySelector(`[aria-controls="sysd-${id}"]`);
  const g = [...nav.querySelectorAll(".sysd-g")]; // desktop only (a phone hides group labels)
  if (opt === "A") {
    if (g.length === 2) {
      g[1].textContent = "Cloud";
      const g3 = g[1].cloneNode(); g3.textContent = "Documents";
      nav.append(g[1], tile(nav, "documents"), g3, tile(nav, "prompts"));
    }
  } else {
    // B: the keys tile leaves Text & documents (Wording · Documents = Document prompts) and joins Storage & access.
    const snav = document.querySelector("#stpanel-storage .sysd-nav");
    const t = tile(nav, "documents");
    snav.append(t);
    // The two kinds of keys side by side need their own one-liners.
    const ak = [...document.querySelectorAll("#stpanel-storage h2")].find((h) => h.textContent === "API keys")?.closest(".ch")?.querySelector(".note");
    if (ak && !/other apps/.test(ak.textContent)) ak.textContent = "keys other apps use to call this app · " + ak.textContent;
    const pn = document.querySelector("#providers .ch .note");
    if (pn) pn.textContent = "keys this app uses for Claude, OpenAI and others · Text model (Cloud) and Generate documents";
    if (show === "keys") {
      const smain = document.querySelector("#stpanel-storage .sysd-main");
      for (const s of smain.children) s.hidden = true;
      const sec = document.getElementById("sysd-documents");
      smain.append(sec);
      sec.hidden = false;
      for (const x of snav.querySelectorAll(".sysd-t")) x.removeAttribute("aria-current");
      t.setAttribute("aria-current", "true");
    }
  }
  window.__S81_APPLIED = true;
})();
