/**
 * Change 58f (proposed) — the Dictation card (System → This machine) gains one "Clean up" row, read from the app's
 * dictation status (dictate.conf CLEANUP / CLEANUP_STYLE / CLEANUP_TIMEOUT_SEC, docs/plans/GPU-SHARING-PLAN.md §4.4) — on top of the approved 55e card.
 * Review only: run AFTER changes/55e-mac-dictation-card.js (tools/p58-review.cjs does both). Not imported by the app.
 *
 *   window.__S52 = { cleanup: 'on' | 'off' | 'nomodel' | 'cloud' }
 *
 * Reuses shipped classes: .kv dt/dd .pill(.ok/.neutral/.warn) .sub .link. New CSS: one icon size rule (.p58ci).
 * Sample data: style, seconds and model are [sample] (labelled in the capture caption).
 */
(function () {
  const o = window.__S52 || {};
  const c = o.cleanup || "on";
  const card = document.getElementById("dict-card");
  const kv = card && card.querySelector("dl.kv");
  if (!kv) { window.__S52_APPLIED = true; return; }
  let st = document.getElementById("p58f-css");
  if (!st) { st = document.createElement("style"); st.id = "p58f-css"; document.head.appendChild(st); }
  st.textContent = `.dict .p58ci{width:11px;height:11px;margin-right:4px;vertical-align:-1px}
@media (max-width:700px){.dict .p58cl{flex-basis:100%}}`;
  const spark = '<svg class="p58ci" viewBox="0 0 24 24" aria-hidden="true"><path d="M10 3.5l1.7 4.6 4.6 1.7-4.6 1.7L10 16.1l-1.7-4.6L3.7 9.8l4.6-1.7L10 3.5ZM17.5 13.5l.9 2.3 2.3.9-2.3.9-.9 2.3-.9-2.3-2.3-.9 2.3-.9.9-2.3Z" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linejoin="round"/></svg>';
  const model = o.model || "google/gemma-4-26b-a4b-qat";
  const dd = c === "off"
    ? `<span class="pill neutral">Off</span><span class="sub">pasted as spoken · change it in Whisper Dictate → Settings → Clean up</span>`
    : c === "nomodel"
      ? `<span class="pill warn">No text model</span><span class="sub">pasted as spoken until one is set</span><a class="link" href="#/system?tab=text">Set up in Wording</a>`
      : c === "cloud"
        ? `<span class="pill warn">Cloud not used</span><span class="sub">dictation needs a local text model</span><a class="link" href="#/system?tab=text">Open Wording</a>`
        : `<span class="pill ok">${spark}On · Light</span><span class="sub">${model} · as spoken after 15 s</span><a class="link p58cl" href="#/system?tab=text">Wording</a>`;
  const modeDd = [...kv.querySelectorAll("dt")].find((d) => /Shortcut mode/.test(d.textContent));
  const at = modeDd ? modeDd.nextElementSibling.nextElementSibling : null;
  const dt = document.createElement("dt"); dt.textContent = "Clean up"; dt.id = "p58-cl";
  const d2 = document.createElement("dd"); d2.innerHTML = dd;
  kv.insertBefore(dt, at); kv.insertBefore(d2, at);
  window.__S52_APPLIED = true;
})();
