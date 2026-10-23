/**
 * #40 Vocabulary suggestions from edits — injected prototype on the real Wording tab.
 *
 *   window.__G = { state, n }
 *     state : none | few | many | dismissed | error
 *     n     : how many suggestions to draw (default 3; "many" = 20, the cap)
 *
 * The vocabulary card is empty in the real app, so this also draws a sample term list and meter
 * (same classes and numbers as change 33). Every term and suggestion is SAMPLE DATA.
 * Re-applies every 500 ms because React re-renders the page on store ticks.
 */
(() => {
  const G = Object.assign({ state: "few", n: 3 }, window.__G || {});
  const CSS = `
/* ---------- #40 suggestions from edits (proposed) ---------- */
.sug { border-top: 1px solid var(--border); padding: 9px 13px 2px; }
.sug-h { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.sug-h h3 { margin: 0; display: flex; align-items: center; gap: 7px; font-size: 12px; font-weight: 600; color: var(--text); }
.sug-n { display: inline-flex; align-items: center; justify-content: center; min-width: 18px; height: 18px; padding: 0 5px;
  border-radius: 9px; background: var(--primary-soft); color: var(--primary); font-size: 11px; font-weight: 600; }
.sug-x { font-size: 11.5px; color: var(--muted); }
.sug-all { margin-left: auto; }
.sug-list { list-style: none; margin: 8px 0 2px; padding: 0; max-height: 212px; overflow: auto; }
.sug-row { display: grid; grid-template-columns: minmax(0, 1fr) auto; align-items: center; gap: 2px 12px;
  padding: 8px 10px; border-radius: var(--r-ctl); }
.sug-row + .sug-row { margin-top: 1px; }
.sug-row:hover { background: var(--inset); }
.sug-t2 { display: flex; align-items: baseline; gap: 8px; min-width: 0; }
.sug-t2 b { font-size: 13px; font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.sug-t2 b[lang=ar] { font-family: var(--arabic); }
.sug-f { font-size: 11.5px; color: var(--muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.sug-a { grid-row: 1 / span 2; grid-column: 2; display: flex; gap: 6px; }
.sug-c { grid-column: 1; font-size: 11.5px; color: var(--muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.sug-c a { color: var(--primary); font-weight: 600; }
.sug-err { grid-column: 1 / -1; font-size: 11.5px; font-weight: 600; color: var(--red); }
.sug-empty { padding: 12px 10px 14px; font-size: 12px; color: var(--muted); }
.sug-empty b { color: var(--text); font-weight: 600; }
.sug-empty .lnk { margin-left: 8px; }
@media (max-width: 700px) {
  .sug { padding: 10px 12px 2px; }
  .sug-x { flex: 1 0 100%; order: 3; }
  .sug-all { margin-left: 0; order: 2; }
  .sug-row { grid-template-columns: minmax(0, 1fr); gap: 4px; padding: 10px 8px; }
  .sug-c { grid-row: 2; white-space: normal; }
  .sug-a { grid-row: 3; grid-column: 1; margin-top: 4px; }
  .sug-row .btn { height: 40px; padding: 0 14px; }
  .sug-list { max-height: none; overflow: visible; }
}
`;
  if (!document.getElementById("css40")) {
    const s = document.createElement("style");
    s.id = "css40";
    s.textContent = CSS;
    document.head.append(s);
  }

  const TERMS = [
    ["Nawaf Al-Harbi", "person · en", "en"],
    ["نواف بن سعد الحربي", "person · ar", "ar"],
    ["SABIC", "org · en", "en"],
    ["مها العتيبي", "person · ar", "ar"],
    ["Daoud Mansour", "person · en", "en"],
    ["OpenCode Go", "product · en", "en"],
    ["المراجعة الداخلية", "term · ar", "ar"],
  ];

  const SUGG = [
    ["Nawaf Al-Harbi", "en", "nawaf al harbi", "…the request from Nawaf Al-Harbi about the budget…", "recording-2.m4a", "12:48", "3 edits"],
    ["SABIC", "en", "sabic", "…we review the contract with SABIC before Sunday…", "recording-2.m4a", "18:04", "2 edits"],
    ["مها العتيبي", "ar", "مها العتيبى", "…ومها العتيبي بتجهز العرض التقديمي الأسبوع الجاي…", "Weekly sync.m4a", "04:12", "1 edit"],
    ["Daoud Mansour", "en", "dawood mansoor", "…Daoud Mansour sent the file yesterday evening…", "Weekly sync.m4a", "09:37", "2 edits"],
    ["المراجعة الداخلية", "ar", "المراجعه الداخليه", "…نبدأ بالمراجعة الداخلية قبل إرسال النسخة…", "client-call.ogg", "02:21", "1 edit"],
    ["OpenCode Go", "en", "open code go", "…we bill it through OpenCode Go this quarter…", "client-call.ogg", "15:50", "1 edit"],
    ["Layla Al-Sayed", "en", "layla al sayed", "…Layla Al-Sayed owns the delivery schedule…", "Weekly sync.m4a", "22:10", "1 edit"],
    ["شركة سابك", "ar", "شركه سابك", "…العقد مع شركة سابك ينتهي في مارس…", "client-call.ogg", "06:44", "1 edit"],
  ];
  const MORE = ["Huda Nasser", "Fahad Al-Qahtani", "Riyadh office", "Oracle Fusion", "Tarek Aziz", "منى الشمري",
    "Nada Fahmy", "Abdullah Zaid", "Project Falcon", "سارة القحطاني", "Yousef Kamal", "Zain KSA"];

  const esc = (s) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;");

  const budget = () => `
    <div class="voc-budget">
      <div class="voc-bt"><span><b>412</b> / 550 characters <span>used for the Whisper prompt</span></span></div>
      <div class="bar voc-bar" role="img" aria-label="412 of 550 characters used for the Whisper prompt"><i style="width:75%"></i></div>
      <div class="voc-note">Whisper reads a short prompt only — past 550 characters it ignores the end of the list.</div>
    </div>
    <div class="voc-listwrap">
      <ul class="voc-list" aria-label="Vocabulary terms" tabindex="0">
        ${TERMS.map(([t, k, lang], i) => `<li class="voc-row${i === 6 ? " off" : ""}">
          <span class="t"><b dir="auto" ${lang === "ar" ? 'lang="ar"' : ""}>${esc(t)}</b><span class="k">${k}</span></span>
          <label class="sw2"><input type="checkbox" ${i === 6 ? "" : "checked"} aria-label="Send “${esc(t)}” in the prompt"><i aria-hidden="true"></i></label>
          <button type="button" class="iconbtn" aria-label="Delete “${esc(t)}”">
            <svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7h16M9 7V5h6v2M6 7l1 13h10l1-13M10 11v5M14 11v5"/></svg>
          </button></li>`).join("")}
      </ul>
    </div>`;

  function rows() {
    const n = G.state === "none" || G.state === "dismissed" ? 0 : G.state === "many" ? 20 : Math.max(1, G.n || 3);
    const base = [...SUGG];
    while (base.length < n) {
      const name = MORE[(base.length - SUGG.length) % MORE.length];
      const ar = /[\u0600-\u06FF]/.test(name);
      base.push([name, ar ? "ar" : "en", ar ? name.replace(/ي$/, "ى") : name.toLowerCase(), ar
        ? `…و${name} قال إن الملف جاهز للمراجعة…`
        : `…and ${name} will review the file before Thursday…`, "Weekly sync.m4a", `${String(8 + base.length).padStart(2, "0")}:12`, "1 edit"]);
    }
    return base.slice(0, n);
  }

  const panel = () => {
    const list = rows();
    const n = list.length;
    const dismissed = G.state === "dismissed";
    const body = n === 0
      ? `<div class="sug-empty">${dismissed
        ? `<b>All caught up.</b> You dismissed 3 suggestions.<button type="button" class="lnk">Undo</button>`
        : `<b>Nothing yet.</b> Correct a line in a transcript and the fix shows up here.`}</div>`
      : `<ul class="sug-list" aria-label="Suggested terms">${list.map(([term, lang, from, ctx, file, ts, ev], i) => `
          <li class="sug-row">
            <div class="sug-t2"><b dir="auto" ${lang === "ar" ? 'lang="ar"' : ""}>${esc(term)}</b><span class="sug-f">from “${esc(from)}”</span></div>
            <div class="sug-a"><button type="button" class="btn sm${G.state === "error" && i === 1 ? " primary" : ""}">${G.state === "error" && i === 1 ? "Retry" : "Add"}</button><button type="button" class="btn sm">Dismiss</button></div>
            <div class="sug-c">“${esc(ctx.replace(/^…|…$/g, ""))}” · <a href="#/job/x?t=768">${file} · ${ts}</a> · ${ev}</div>
            ${G.state === "error" && i === 1 ? `<div class="sug-err" role="alert">Couldn't add “SABIC”. Try again.</div>` : ""}
          </li>`).join("")}</ul>`;
    return `<section class="sug" data-g="${G.state}:${G.n}" aria-labelledby="h-sug">
      <div class="sug-h">
        <h3 id="h-sug">Suggested from your edits ${n ? `<span class="sug-n">${n}</span>` : ""}</h3>
        <span class="sug-x">Only from your own edits — nothing is added until you press Add. A/B compare runs are ignored.</span>
        ${n ? `<button type="button" class="btn sm sug-all">Add all${n > 1 ? ` ${n}` : ""}</button>` : ""}
      </div>
      ${body}
    </section>`;
  };

  const fill = () => {
    const card = document.querySelector("section.card.voc");
    if (!card) return false;
    const foot = card.querySelector(".voc-foot");
    const empty = card.querySelector(".voc-empty");
    if (!foot) return false;
    if (!card.querySelector(".voc-budget")) {
      if (empty) {
        empty.insertAdjacentHTML("beforebegin", budget());
        empty.style.display = "none";
      } else card.insertAdjacentHTML("beforeend", budget());
    }
    // the tab's count chip counts saved terms (change 33) — 7 here
    const tab = document.querySelector('#sttab-text .stcnt');
    if (tab) tab.textContent = "7";
    else {
      const t = document.querySelector("#sttab-text");
      if (t && !t.querySelector(".stcnt")) t.insertAdjacentHTML("beforeend", '<span class="stcnt" aria-hidden="true">7</span>');
    }
    const old = card.querySelector(".sug");
    const html = panel();
    if (!old) foot.insertAdjacentHTML("beforebegin", html);
    else if (old.dataset.g !== `${G.state}:${G.n}`) old.outerHTML = html;
    return true;
  };

  fill();
  if (window.__G40_TIMER) clearInterval(window.__G40_TIMER);
  window.__G40_TIMER = setInterval(fill, 500);
  window.__G40_APPLIED = true;
})();
