// Change 18: job header + toolbar regrouped. 8 equal buttons -> 4 clear controls in labelled groups.
(() => {
  const card = document.querySelector("section.card.job"); if (!card) return "no card";
  const jh = card.querySelector(".jh"), right = jh.querySelector(".right"), small = jh.querySelector("small");
  const acts = card.querySelector(".actsbar .acts") || card.querySelector(".acts");
  const hasDocs = !!card.querySelector(".docs");
  const gbtn = [...acts.querySelectorAll("button")].find((b) => /Generate documents/.test(b.textContent));
  const provider = gbtn ? gbtn.textContent.replace(/.*Generate documents\s*·\s*/, "").trim() : "Claude";
  const I = (d) => `<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="${d}"/></svg>`;
  const CHEV = I("m6 9 6 6 6-6"), COPY = I("M9 9h10v10H9zM5 15V5h10"), DL = I("M12 4v11m-4-4 4 4 4-4M5 20h14"), DOC = I("M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8zM14 3v5h5M9 13h6M9 17h6"), UP = I("M12 20V9m-4 4 4-4 4 4M5 4h14");
  // header: status folded into the meta line; page action on the right
  card.querySelector(".badge.done")?.remove();
  small.innerHTML = `<span class="ok18">✓ Done</span> · ` + small.innerHTML;
  const view = right.querySelector(".seg"); view?.remove();
  right.innerHTML = `<span class="split18"><button class="btn sm primary">${UP}Upload another</button><button class="btn sm primary">${CHEV}</button></span>`;
  // toolbar: View | Copy ▾ Download ▾ | Generate
  acts.innerHTML = `
    <span class="grp18"><span class="lab18">View</span></span>
    <span class="vsep18"></span>
    <span class="grp18"><span class="lab18">Transcript</span>
      <span class="mwrap18"><button class="btn sm">${COPY}Copy${CHEV}</button>
        <div class="menu18" data-m="copy"><button>Copy text</button><button>Copy with timestamps</button></div></span>
      <span class="mwrap18"><button class="btn sm">${DL}Download${CHEV}</button>
        <div class="menu18" data-m="dl"><button><b>.txt</b> plain text</button><button><b>.txt</b> with timestamps</button><button><b>.srt</b> subtitles</button><button><b>.vtt</b> web subtitles</button><button><b>.json</b> segments</button></div></span>
    </span>
    <span class="grow18"></span>
    <span class="grp18"><span class="lab18">Documents</span>
      <span class="split18"><button class="btn sm docbtn18">${DOC}${hasDocs ? "Regenerate" : "Generate"} · ${provider}</button><button class="btn sm docbtn18">${CHEV}</button></span></span>`;
  if (view) acts.querySelector(".grp18").appendChild(view);
  card.querySelector(".docs .dhead .btn")?.remove();     // Regenerate lives only in the toolbar now
  const s = document.createElement("style"); s.textContent = `
   .ok18{color:var(--green);font-weight:600}
   .acts{gap:10px!important;align-items:center}
   .grp18{display:inline-flex;align-items:center;gap:8px}
   .lab18{font-size:11px;font-weight:600;letter-spacing:.04em;text-transform:uppercase;color:var(--muted)}
   .vsep18{width:1px;height:22px;background:var(--border)}
   .grow18{flex:1}
   .split18{display:inline-flex}.split18 .btn:first-child{border-top-right-radius:0;border-bottom-right-radius:0}
   .split18 .btn:last-child{border-top-left-radius:0;border-bottom-left-radius:0;margin-left:-1px;padding:0 8px}
   .acts .btn svg, .jh .btn svg{margin-right:6px}.acts .btn svg:last-child:not(:first-child){margin:0 0 0 6px}
   .split18 .btn:last-child svg{margin:0}
   .docbtn18{border-color:var(--primary-soft-border)!important;background:var(--primary-soft)!important;color:var(--primary)!important}
   .mwrap18{position:relative}.menu18{display:none;position:absolute;top:calc(100% + 4px);left:0;z-index:20;min-width:200px;background:var(--surface);border:1px solid var(--border);border-radius:8px;box-shadow:0 8px 24px rgba(16,24,40,.14);padding:4px}
   .menu18 button{display:flex;gap:8px;width:100%;height:32px;align-items:center;padding:0 10px;border:0;background:none;border-radius:6px;font-size:12.5px;color:var(--text);text-align:left}
   .menu18 button:hover{background:var(--inset)}.menu18 b{font-family:var(--mono,ui-monospace);font-weight:600;min-width:38px}
   .menu18.open{display:block}
   @media (max-width:640px){.lab18{display:none}.vsep18{display:none}}`;
  document.head.appendChild(s);
  if (window.__open18) acts.querySelector('.menu18[data-m="dl"]').classList.add("open");
  return "ok";
})();
