// Change 25: separate actions from recording options. Labelled rows; Record button names the mode.
(() => {
  const row = [...document.querySelectorAll(".row")].find((r) => /Live transcript/.test(r.textContent)); if (!row) return "no row";
  const choose = [...row.querySelectorAll("button")].find((b) => /Choose file/.test(b.textContent));
  const record = [...row.querySelectorAll("button")].find((b) => /^\s*Record\s*$/.test(b.textContent));
  const src = row.querySelector('[aria-label="Record source"]');
  const sw = [...row.children].find((c) => /Live transcript/.test(c.textContent));
  const lat = [...row.children].find((c) => /Balanced/.test(c.textContent));
  const call = src && /true/.test(src.querySelectorAll("button")[1].getAttribute("aria-pressed"));
  const liveOn = /· on/.test(sw?.textContent || "");
  record.innerHTML = `<span class="rdot25"></span>${call ? "Record call" : "Record"}`;
  record.classList.add("rec25");
  row.innerHTML = ""; row.append(choose, record); row.classList.add("acts25");
  const opts = document.createElement("div"); opts.className = "opts25";
  opts.innerHTML = `
    <div class="orow25"><span class="olab25">Source</span><span class="octl25" data-src></span>
      <span class="ohint25">${call ? "Your mic + everyone on the call (Slack, Meet, Teams…)" : "Only your microphone"}</span></div>
    <div class="orow25"><span class="olab25">Live transcript</span><span class="octl25" data-sw></span>
      <span class="ohint25">${liveOn ? "Text appears a few seconds behind; the final transcript replaces it when you stop" : "Off · the transcript appears after you stop"}</span></div>
    ${liveOn ? `<div class="orow25 sub25"><span class="olab25">Live speed</span><span class="octl25" data-lat></span>
      <span class="ohint25">Faster ~3 s · Balanced ~5 s · Accurate ~8 s, best live text</span></div>` : ""}`;
  row.after(opts);
  opts.querySelector("[data-src]").append(src); opts.querySelector("[data-sw]").append(sw);
  if (liveOn && lat) opts.querySelector("[data-lat]").append(lat); else lat?.remove();
  sw.querySelector(".lstate")?.remove();                         // "· on" duplicated the switch state
  document.querySelector(".lhint")?.remove();                    // moved into the row hint
  const s = document.createElement("style"); s.textContent = `
   .acts25{justify-content:center;gap:10px}
   .rec25{gap:8px}.rdot25{width:9px;height:9px;border-radius:50%;background:#e5484d;display:inline-block}
   .opts25{margin:14px auto 0;max-width:760px;width:100%;border:1px solid var(--border);border-radius:12px;background:var(--surface);padding:6px 14px;text-align:left}
   .orow25{display:grid;grid-template-columns:130px auto 1fr;align-items:center;gap:14px;padding:9px 0}
   .orow25+.orow25{border-top:1px solid var(--border)}
   .orow25.sub25{padding-left:16px;grid-template-columns:114px auto 1fr}
   .olab25{font-size:12.5px;font-weight:600;color:var(--text)}
   .ohint25{font-size:12px;color:var(--muted);line-height:1.4}
   .octl25 > *{margin:0!important}
   .octl25 button:focus{outline:none}
   @media (max-width:640px){.orow25,.orow25.sub25{grid-template-columns:1fr;gap:6px;padding-left:0}}`;
  document.head.appendChild(s); return "ok call=" + call + " live=" + liveOn;
})();
