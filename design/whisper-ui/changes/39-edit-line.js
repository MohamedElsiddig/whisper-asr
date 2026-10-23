/**
 * #39 Edit a line — injected prototype on the real console (design only, nothing is written to the app).
 *
 *   window.__E = { state, row, full }
 *     state : read | hover | editing | saving | saved | error | long
 *     row   : which sample segment (0-based, default 2)
 *     full  : false (Timestamps) | "a" (Full text, pencil opens the line in Timestamps)
 *             | "b" (Full text, edit in place)
 *
 * Runs on top of tools/pre-edit-sample.js (the sample transcript). Re-applies itself every 500 ms
 * because React re-renders the job card on store ticks.
 */
(() => {
  const S = Object.assign({ state: "read", row: 2, full: false }, window.__E || {});
  const CSS = `
/* ---------- #39 edit a line (proposed) ---------- */
.segs.sample li { grid-template-columns: 62px minmax(0, 1fr) 26px; }
.segs.sample li.two { grid-template-columns: 62px 58px minmax(0, 1fr) 26px; }
.segs .ed { width: 26px; height: 26px; display: grid; place-items: center; padding: 0; border: 0; border-radius: 7px;
  background: none; color: var(--faint); cursor: pointer; opacity: 0; align-self: start; margin-top: 2px; justify-self: end; flex: none; }
.segs li:hover .ed, .segs li:focus-within .ed, .segs li.hov .ed, .ftext p.hov .ed { opacity: 1; }
.segs .ed:hover { background: var(--surface); color: var(--primary); box-shadow: var(--btn-shadow); }
.segs .ed:focus-visible { opacity: 1; outline: 2px solid var(--primary); outline-offset: 2px; }
.segs .ed svg, .ftext .ed svg { width: 14px; height: 14px; fill: none; stroke: currentColor; stroke-width: 2; stroke-linecap: round; stroke-linejoin: round; }
.segs.sample li.hov { background: var(--inset); }
.segs li.editing { align-items: start; background: var(--inset); }
.segs li.editing .ed { display: none; }
.edw { display: block; grid-column: 2 / -1; grid-row: 1; min-width: 0; }
.edf { display: block; width: 100%; box-sizing: border-box; padding: 7px 10px; border: 1px solid var(--primary);
  border-radius: var(--r-ctl); background: var(--surface); color: var(--text-2); font: 400 16px/1.75 var(--sans);
  resize: none; overflow: auto; }
.edf[dir=rtl] { font-family: var(--arabic); }
.edf:disabled { color: var(--muted); background: var(--inset); }
.edfoot { display: flex; align-items: center; gap: 8px; margin-top: 8px; direction: ltr; }
.edhint { font-size: 11px; color: var(--faint); }
.edsp { margin-left: auto; }
.ederr { display: block; margin-top: 6px; font-size: 12px; font-weight: 600; color: var(--red); direction: ltr; }
.edok { grid-column: 2 / -1; grid-row: 2; display: flex; align-items: center; gap: 10px; margin-top: 2px; font-size: 12px; }
.edok .ok { font-weight: 600; color: var(--green-ink); }
/* Full text */
.ftext p.hov .ed, .ftext .fs.hov .ed { opacity: 1; }
.ftext .ed { display: none; width: 20px; height: 20px; vertical-align: middle; margin: 0 2px; border-radius: 5px; }
.ftext p.hov .fs .ed, .ftext .fs.hov .ed { display: inline-grid; }
.ftext .edw { display: block; width: 100%; margin: 6px 0 2px; }
.ftext .edf { font: inherit; line-height: 1.7; }
/* phone */
@media (max-width: 700px) {
  .segs.sample li { grid-template-columns: 58px minmax(0, 1fr) 30px; }
  .segs .ed { width: 30px; height: 30px; opacity: .55; margin-top: 0; }
  .segs .ed svg { width: 16px; height: 16px; }
  .edf { font-size: 17px; }
  .edhint { display: none; }
  .edfoot .btn { height: 40px; padding: 0 16px; }
}
`;
  if (!document.getElementById("css39")) {
    const s = document.createElement("style");
    s.id = "css39";
    s.textContent = CSS;
    document.head.append(s);
  }

  const PENCIL = `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 20h4L19 9a2.83 2.83 0 0 0-4-4L4 16v4z"/><path d="M13.5 6.5 17.5 10.5"/></svg>`;
  const ed = (label) => `<button type="button" class="ed" aria-label="${label}" title="${label}">${PENCIL}</button>`;

  const editor = (text, dir, st) => `
    <span class="edw">
      <textarea class="edf" rows="1" dir="${dir}" ${st === "saving" ? "disabled" : ""}>${text}</textarea>
      <span class="edfoot">
        <span class="edhint">Enter to save · Esc to cancel</span>
        <span class="edsp"></span>
        <button type="button" class="btn sm" ${st === "saving" ? "disabled" : ""}>Cancel</button>
        <button type="button" class="btn sm primary" ${st === "saving" ? "disabled" : ""}>${st === "saving" ? "Saving…" : "Save"}</button>
      </span>
      ${st === "error" ? `<span class="ederr" role="alert">Couldn't save this line. Try again.</span>` : ""}
    </span>`;

  const saved = () => `<span class="edok" role="status"><span class="ok">✓ Line saved</span><button type="button" class="lnk">Undo</button></span>`;

  const dirOf = (p) => (p.getAttribute("dir") === "rtl" ? "rtl" : "auto");

  function reset(li) {
    li.classList.remove("hov", "editing");
    li.querySelectorAll(":scope > .edw, :scope > .edok").forEach((n) => n.remove());
    const p = li.querySelector(":scope > p");
    if (p) p.style.display = "";
  }

  function fit(ta) {
    ta.style.height = "auto";
    const cap = Math.round(window.innerHeight * 0.32);
    ta.style.height = Math.min(ta.scrollHeight, cap) + "px";
    ta.scrollTop = 0;
  }

  function paintList() {
    const list = document.querySelector(".segs.sample");
    if (!list) return false;
    const rows = [...list.querySelectorAll(":scope > li")].filter((li) => li.querySelector(":scope > p"));
    rows.forEach((li, i) => {
      if (!li.querySelector(":scope > .ed")) li.insertAdjacentHTML("beforeend", ed("Edit this line"));
      if (li.dataset.e !== S.state) {
        reset(li);
        li.dataset.e = S.state;
        if (i === S.row) {
          const p = li.querySelector(":scope > p");
          const st = S.state === "hover" ? "hover" : S.state === "long" ? "editing" : S.state;
          if (st === "hover") li.classList.add("hov");
          if (st === "editing" || st === "saving" || st === "error") {
            li.classList.add("editing");
            const text = p.textContent.trim();
            p.style.display = "none";
            li.insertAdjacentHTML("beforeend", editor(text, dirOf(p), st));
            const ta = li.querySelector(".edf");
            if (ta) fit(ta);
          }
          if (st === "saved") {
            if (S.text) p.textContent = S.text;
            li.insertAdjacentHTML("beforeend", saved());
          }
        }
      }
    });
    // The long state grows to its text, then caps and scrolls (see fit()).
    return true;
  }

  function paintFull() {
    const box = document.querySelector(".ftext.sample");
    if (!box) return false;
    const paras = [...box.querySelectorAll(":scope > p")];
    paras.forEach((p, pi) => {
      [...p.querySelectorAll(".fs")].forEach((fs, si) => {
        if (!fs.querySelector(".ed")) fs.insertAdjacentHTML("beforeend", ed("Edit this sentence"));
        if (S.full === "b" && pi === 0 && si === 1 && !p.querySelector(".edw")) {
          fs.style.display = "none";
          fs.insertAdjacentHTML("afterend", editor(fs.textContent.trim(), "rtl", S.state === "error" ? "error" : S.state === "saving" ? "saving" : "editing"));
        }
      });
      p.classList.toggle("hov", pi === 0 && S.state !== "read");
    });
    const ta = box.querySelector(".edf");
    if (ta) fit(ta);
    return true;
  }

  const paint = () => {
    if (S.full) {
      const segs = document.querySelector(".segs.sample");
      if (segs) segs.style.display = "none";
      paintFull();
    } else {
      const box = document.querySelector(".ftext.sample");
      if (box) box.style.display = "none";
      paintList();
    }
  };

  paint();
  if (window.__E39_TIMER) clearInterval(window.__E39_TIMER);
  window.__E39_TIMER = setInterval(paint, 500);
  window.__E39_APPLIED = true;
})();
