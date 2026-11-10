/**
 * #76 Streaming dictation preview (P8.1 item 5) — DESIGN PROTOTYPE for 76-3, injected into the running console for
 * review captures. Not production code (see mockups/p76-streaming.md). 76-1 / 76-2 (the Mac pill and Settings) are drawn
 * by tools/p76-mac.cjs; their exact strings, sizes and colours are in the spec.
 *
 * window.__S76 = {
 *   chg:   "row"            76-3 — the Dictation card's master "Live preview" switch (#71-7 switch), after Clean up
 *   state: "on" | "off" | "macoff" | "cloud" | "old"   which row to draw (default "on")
 * }
 * Sets window.__S76_APPLIED = true when done. Reuses the app's .lswitch / .sub / .rowhint / .pill classes.
 */
(function () {
  const S = window.__S76 || {};
  const $ = (q, r = document) => r.querySelector(q);
  const $$ = (q, r = document) => [...r.querySelectorAll(q)];
  const info = `<svg class="i" viewBox="0 0 24 24" aria-hidden="true" focusable="false" style="width:13px;height:13px"><circle cx="12" cy="12" r="9" fill="none" stroke="currentColor" stroke-width="2"/><path d="M12 11v5" stroke="currentColor" stroke-width="2" stroke-linecap="round"/><circle cx="12" cy="7.8" r="1.2" fill="currentColor"/></svg>`;
  const CSS = `.p76-how { display: inline-flex; align-items: center; gap: 4px; font-size: 12px; color: var(--muted); background: none; border: 0; padding: 0; cursor: help; }
  .p76-how:hover { color: var(--text-2); }
  @media (max-width: 700px) { .p76-how { min-height: 44px; } }`;
  const st = document.createElement("style");
  st.textContent = CSS;
  document.head.appendChild(st);

  const ROW = {
    on: { on: true, sub: "words appear in the pill while you speak · Mac: on" },
    off: { on: false, sub: "no device shows words while speaking · takes are unchanged" },
    macoff: { on: true, sub: "words appear in the pill while you speak · Mac: off in Whisper Dictate → Settings → Recording" },
    cloud: { on: true, pill: "Not available", sub: "the default worker is a cloud service — audio is only sent once, at release" },
    old: { on: true, sub: "words appear in the pill while you speak · Mac: this app version has no preview — update Whisper Dictate" },
  };
  const HOW = "The words in the pill are a preview. When you stop, the whole take is transcribed again, cleaned up and pasted exactly as before. The preview gives way to Home Assistant, Live and jobs, and is never stored.";

  function row() {
    const kv = $("#dict-card dl.kv");
    const dt = $$(":scope > dt", kv).find((d) => d.textContent.trim() === "Clean up");
    const r = ROW[S.state || "on"];
    dt.nextElementSibling.insertAdjacentHTML("afterend", `<dt id="p76-pv-l">Live preview</dt><dd>
      <button type="button" role="switch" id="p76-pv" aria-checked="${r.on}" aria-labelledby="p76-pv-l" aria-describedby="p76-pv-w" class="lswitch${r.on ? " on" : ""}"><span class="ltrack" aria-hidden="true"><i></i></span><span class="lstate" aria-hidden="true">${r.on ? "On" : "Off"}</span></button>
      ${r.pill ? `<span class="pill warn">${r.pill}</span>` : ""}<span class="sub" id="p76-pv-w">${r.sub}</span>
      <button type="button" class="p76-how" title="${HOW}" aria-label="How this works: ${HOW}">${info}How this works</button></dd>`);
  }
  try {
    if (S.chg === "row") row();
  } catch (e) {
    console.log("p76 inject error", e && e.message);
  }
  window.__S76_APPLIED = true;
})();
