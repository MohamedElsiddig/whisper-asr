/* #52d — simpler Transcribe, injected on the real New transcription card (design only).
 * One row of actions with ONE primary: [● Record ▾] (primary, ▾ = Mic only / Mic + call audio) · [Upload file] · [From a link].
 * Language, worker, model, names, microphone, source and live move into an "Options" drawer, opened from the card
 * header (top-right). A one-line summary under the actions says what will be used, so nothing is hidden silently.
 * window.__S52 = { open: false|true }. The drawer content is a clone of the card's own controls (real markup). */
(() => {
  const o = window.__S52 || {};
  const ICON = (n) => `<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><use href="#i-${n}"></use></svg>`;
  const card = document.querySelector(".newcard");
  if (!card) { window.__S52_APPLIED = true; return; }
  const ch = card.querySelector(".ch"), ctl = card.querySelector(".ctl2"), dz = card.querySelector(".dz");
  const ropts = card.querySelector(".ropts");
  const txt = (sel) => (card.querySelector(sel)?.textContent || "").trim();
  const langOn = card.querySelector(".ctl2 .seg button[aria-pressed=true]")?.textContent || "Auto";
  const sels = [...card.querySelectorAll(".ctl2 select")].map((s) => s.options[s.selectedIndex]?.text || "");
  const mic = txt(".ropts .orow:nth-child(1) .octl") || "Default microphone";
  const source = card.querySelector(".ropts .seg button[aria-pressed=true]")?.textContent || "Mic only";
  const live = /on/i.test(txt(".ropts .orow:nth-child(3) .octl")) && !/off/i.test(txt(".ropts .orow:nth-child(3) .octl")) ? "Live on" : "Live off";
  const st = document.createElement("style");
  st.textContent = `.s52d .newcard .ch > .ctl2,.s52d .newcard .dz > :not(.d52):not(.ic):not(h3):not(p),.s52d .newcard .callnote,.s52d .newcard .dz ~ *{display:none!important}
  .s52d .newcard .dz{min-height:0;padding:18px 16px 14px}
  .d52 .row{display:flex;gap:10px;justify-content:center;flex-wrap:wrap}
  .d52 .split{display:inline-flex}.d52 .split .btn:first-child{border-radius:var(--r-ctl) 0 0 var(--r-ctl)}.d52 .split .btn:last-child{border-radius:0 var(--r-ctl) var(--r-ctl) 0;border-left:1px solid color-mix(in srgb,var(--on-primary) 35%,transparent);padding:0 8px}
  .d52 .rdot{width:9px;height:9px;border-radius:50%;background:#fff;display:inline-block}
  [data-theme=dark] .d52 .rdot{background:var(--on-primary)}
  .d52 .sum{margin-top:12px;font-size:12px;color:var(--muted)}.d52 .sum b{color:var(--text-2);font-weight:600}
  .optbtn[aria-expanded=true]{background:var(--primary-soft);border-color:var(--primary-soft-border);color:var(--primary)}
  .drw52{border-bottom:1px solid var(--border);padding:12px 13px;display:grid;gap:10px;background:var(--surface)}
  .drw52 .ctl2{display:flex!important;flex-wrap:wrap;align-items:center;gap:10px;margin:0;padding:0 0 10px;border-bottom:1px solid var(--border)}.drw52 .ctl2 .field{width:320px}.drw52 .ropts{display:block!important;margin:0;max-width:none}
  @media (max-width:700px){.d52 .row .btn,.d52 .split{flex:1 1 100%;height:44px}.d52 .split .btn:first-child{flex:1}.d52 .split .btn:last-child{flex:none;width:48px;height:44px}.d52 .row > .btn{flex:1 1 40%}}`;
  document.head.appendChild(st);
  document.body.classList.add("s52d");
  const ob = document.createElement("button");
  ob.type = "button"; ob.className = "btn sm optbtn"; ob.style.marginLeft = "auto"; ob.setAttribute("aria-expanded", o.open ? "true" : "false");
  ob.innerHTML = `Options ${ICON("chev")}`;
  ch.appendChild(ob);
  if (o.open) {
    const d = document.createElement("div"); d.className = "drw52"; d.setAttribute("role", "region"); d.setAttribute("aria-label", "Options");
    if (ctl) d.appendChild(ctl.cloneNode(true));
    if (ropts) d.appendChild(ropts.cloneNode(true));
    ch.after(d);
  }
  const box = document.createElement("div"); box.className = "d52";
  box.innerHTML = `<div class="row"><span class="split"><button type="button" class="btn primary"><span class="rdot" aria-hidden="true"></span>Record</button><button type="button" class="btn primary" aria-label="Record options: Mic only or Mic + call audio">${ICON("chev")}</button></span>
    <button type="button" class="btn">${ICON("up")}Upload file</button><button type="button" class="btn">${ICON("link")}From a link</button></div>
    <div class="sum"><b>${langOn}</b> · ${sels[0] || "Default · This Mac"} · ${sels[1] || "Default · Large-v3"} · ${source} · ${live}</div>`;
  dz.appendChild(box);
  const h3 = dz.querySelector("h3"); if (h3) h3.textContent = "Record, upload, or drop a file here";
  window.__S52_APPLIED = true;
})();
