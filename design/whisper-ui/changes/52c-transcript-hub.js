/* #52c — the transcript page is the hub, injected on the real #/job/{id} page (design only).
 * The page shows one recording only (no New transcription card, KPIs or side column above/beside it), and a tab strip
 * under the job header: Transcript · Compare models · Clean up · Summary, later Speakers (P4) and Action items (P5).
 * The toolbar loses its "Compare models ▾" and "Clean up transcript" buttons — they are tabs now.
 * #/compare/{id} and #/cleanup/{id} keep working: they open the job on that tab.
 * window.__S52 = { tab: "transcript" | "compare" | "cleanup" | "summary", later: true }.
 * Compare / Clean up panels are the REAL pages' cards, cloned from a same-origin iframe. Summary is a P9 placeholder. */
(async () => {
  const o = window.__S52 || {};
  const tab = o.tab || "transcript";
  const id = decodeURIComponent((location.hash.match(/#\/job\/([^/?]+)/) || [])[1] || "");
  const ICON = (n) => `<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><use href="#i-${n}"></use></svg>`;
  const st = document.createElement("style");
  st.textContent = `.s52c #p-transcribe > :not(.work), .s52c .newcard, .s52c .work > .col:last-child{display:none!important}
  .s52c .work{display:block}.s52c .work > .col{display:block}
  .t52{display:flex;align-items:center;gap:10px;padding:10px 13px;border-bottom:1px solid var(--border);overflow-x:auto}
  .t52 .sttabs [role=tab] .lt{font:500 10.5px var(--mono);color:var(--faint);border:1px dashed var(--border-strong);border-radius:6px;padding:1px 6px}
  .t52 .sttabs [role=tab][aria-disabled=true]{color:var(--faint);cursor:default}
  .s52c .x52{display:none!important}
  .c52alt > :not(.jh):not(.t52):not(.p52){display:none!important}
  .p52 > .card{border:0;box-shadow:none;border-radius:0}.p52 > .card > .ch:first-child{display:none}
  .p52 .sempty{padding:46px 24px 52px;text-align:center}
  .p52 .samp{font:600 10px var(--mono);color:var(--amber);border:1px dashed var(--amber);border-radius:5px;padding:1px 5px}
  @media (max-width:700px){.t52{padding:8px 12px}.t52 .sttabs{flex-wrap:nowrap}.t52 .sttabs [role=tab]{height:40px;padding:0 12px}}`;
  document.head.appendChild(st);
  document.body.classList.add("s52c");
  const card = document.querySelector(".card.job");
  const jh = card && card.querySelector(".jh");
  if (!card || !jh) { window.__S52_APPLIED = true; return; }
  // the two toolbar buttons that become tabs
  card.querySelectorAll(".actsbar button, .actsbar .split").forEach((b) => { if (/Compare models|Clean up transcript/.test(b.textContent)) (b.closest(".split") || b).classList.add("x52"); });
  card.querySelectorAll(".actsbar .micro, .actsbar .glab, .actsbar [class*=lab]").forEach((l) => { if (/^TEXT$/i.test(l.textContent.trim())) l.classList.add("x52"); });
  const fname = jh.querySelector("h2")?.textContent || "";
  const h1 = document.querySelector(".top h1"), crumb = document.querySelector(".top .crumb");
  if (h1) h1.textContent = "History"; if (crumb) crumb.textContent = "/ " + fname;
  const T = [["transcript", "Transcript"], ["compare", "Compare models"], ["cleanup", "Clean up"], ["summary", "Summary"], ["speakers", "Speakers", "P4"], ["actions", "Action items", "P5"]];
  const strip = document.createElement("div");
  strip.className = "t52";
  strip.innerHTML = `<div class="sttabs" role="tablist" aria-label="${fname}">${T.filter((t) => o.later !== false || !t[2]).map(([k, l, later]) =>
    `<button type="button" role="tab" aria-selected="${k === tab}" ${later ? 'aria-disabled="true" tabindex="-1"' : ""}>${l}${later ? ` <span class="lt">${later}</span>` : ""}</button>`).join("")}</div>`;
  jh.after(strip);
  if (tab !== "transcript") {
    card.classList.add("c52alt");
    const panel = document.createElement("div"); panel.className = "p52"; panel.setAttribute("role", "tabpanel");
    strip.after(panel);
    if (tab === "summary") {
      panel.innerHTML = `<div class="sempty"><div class="ic" style="width:38px;height:38px;margin:0 auto 12px;border-radius:50%;background:var(--inset);display:grid;place-items:center;color:var(--muted)">${ICON("spark")}</div>
        <h3 style="margin:0 0 5px;font-size:14.5px">No summary yet</h3><p style="margin:0 auto 14px;max-width:46ch;font-size:12.5px;color:var(--muted)">A short summary, decisions and next steps from this transcript, written by your text model.</p>
        <button type="button" class="btn primary">${ICON("spark")}Write summary</button><p style="margin-top:12px"><span class="samp">P9 · placeholder, not built</span></p></div>`;
    } else {
      const f = document.createElement("iframe");
      f.style.cssText = "position:fixed;left:-5000px;top:0;width:" + innerWidth + "px;height:" + innerHeight + "px;border:0";
      f.src = `/#/${tab}/${encodeURIComponent(id)}`;
      document.body.appendChild(f);
      await new Promise((r) => (f.onload = r));
      await new Promise((r) => setTimeout(r, 2500));
      const src = f.contentDocument.querySelector("main .card");
      if (src) { const c = src.cloneNode(true); c.querySelector(".ch .iconbtn, .ch a.btn")?.remove(); panel.appendChild(c); }
      f.remove();
    }
  }
  window.__S52_APPLIED = true;
})();
