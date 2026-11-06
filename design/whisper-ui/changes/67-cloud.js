/* #67 — P6 Cloud transcription (Groq + OpenAI). Design prototype only: static DOM edits injected into the live, BUILT
 * pages for screenshots (web/src is never edited). Every cloud worker, key, price, job state and cost is [sample].
 *   window.__S52 = { state: "<id>" }  then load this file; it sets window.__S52_APPLIED = true.
 * States
 *   a1  Add worker chooser + "Use a cloud service"           (needs the Add worker dialog open)
 *   a2  Cloud form · Groq · key tested ok                    (dialog open)
 *   a3  Cloud form · OpenAI · "Use my saved OpenAI key" · untested · approx/deprecated chips
 *   a4  Cloud form · Groq · key rejected
 *   b1  Workers list: Groq row (ready) + privacy line + toggle off + fallback note
 *   b2  b1 with "Default for new transcriptions" on + who-uses-what footer
 *   b3  b1 + sample rows in the other states (untested / key rejected / rate limited / no key)
 *   c1  New transcription: worker select open, grouped Local / Cloud (drawn menu)
 *   c2  Groq picked: model fixed, privacy strip, Live stays on This Mac, summary
 *   c3  Groq is the default for new transcriptions (nothing picked)
 *   d1  Job header · done on Groq: cloud badge + "≈ $0.05 · estimate"
 *   d2  Job header · done on OpenAI gpt-4o-transcribe: + "timestamps approximate" chip
 *   d3  Failed on the cloud: clear sentence + Retry + Run on This Mac + Open Workers   (page stubbed to failed)
 *   d4  Queued behind a rate limit: resume time + Run on This Mac                     (page stubbed to queued)
 *   eA  System → Models: cloud left out, one line pointing at Workers (recommended)
 *   eB  System → Models: a "Cloud" catalogue group, no downloads (alternative)
 */
(function () {
  const o = window.__S52 || {};
  const st = o.state || "cur";
  const CLOUD = '<svg class="p67-ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M17.5 19H7a5 5 0 1 1 .9-9.92A6 6 0 0 1 19.4 11.1 4 4 0 0 1 17.5 19z"/></svg>';
  const CSS = `
.p67-ic{width:14px;height:14px;flex:none}
.ktag.p67-cloud{gap:4px;color:var(--primary);background:var(--primary-soft);border-color:var(--primary-soft-border)}
.ktag.p67-cloud .p67-ic{width:11px;height:11px}
.p67-priv{display:flex;align-items:flex-start;gap:8px;line-height:1.45;padding:7px 10px;border-radius:var(--r-ctl);background:var(--amber-soft);border:1px solid color-mix(in srgb,var(--amber) 35%,transparent);font-size:12px;color:var(--text-2)}
.p67-priv .p67-ic{color:var(--amber);margin-top:2px}
.p67-priv b{font-weight:600;color:var(--text)}
.p67-priv .p67-m{color:var(--muted)}
.p67-chip{display:inline-flex;align-items:center;gap:5px;height:19px;padding:0 7px;border-radius:var(--r-chip);font-size:11px;font-weight:600;white-space:nowrap;background:var(--inset);color:var(--text-2);border:1px solid var(--border)}
.p67-chip.cloud{background:var(--primary-soft);color:var(--primary);border-color:var(--primary-soft-border)}
.p67-chip.cloud .p67-ic{width:11px;height:11px}
.p67-chip.warn{background:var(--amber-soft);color:var(--amber);border-color:transparent}
.p67-chip.ok{background:var(--green-soft);color:var(--green-ink);border-color:transparent}
.p67-chip.bad{background:var(--red-soft);color:var(--red);border-color:transparent}
.p67-chip.mono{font-family:var(--mono);font-weight:500}
/* 67a cloud form (one column inside the 520 px dialog) */
.p67-form.wform{grid-template-columns:minmax(0,1fr);margin-top:6px}
.p67-form .fl small{font-weight:400;color:var(--faint)}
.p67-models{display:flex;flex-direction:column;gap:6px}
.p67-mrow{display:grid;grid-template-columns:auto minmax(0,1fr);gap:2px 9px;align-items:start;padding:8px 10px;border:1px solid var(--border);border-radius:var(--r-ctl);background:var(--surface);cursor:pointer}
.p67-mrow.on{border-color:var(--primary);background:var(--primary-soft)}
.p67-mrow input{width:15px;height:15px;margin:2px 0 0;accent-color:var(--primary);grid-row:span 2}
.p67-mrow .p67-mn{display:flex;flex-wrap:wrap;align-items:center;gap:6px;font-size:12.5px;color:var(--text)}
.p67-mrow .p67-mn code{font:600 12px var(--mono)}
.p67-mrow .p67-mn .p67-sub{color:var(--muted);font-weight:400}
.p67-mrow .p67-cs{display:flex;flex-wrap:wrap;gap:5px}
.p67-mrow.dep .p67-mn code{color:var(--text-2)}
.p67-usekey{display:flex;align-items:flex-start;gap:8px;font-size:12px;color:var(--text);cursor:pointer;line-height:1.4}
.p67-usekey input{width:15px;height:15px;margin:1px 0 0;accent-color:var(--primary);flex:none}
.p67-usekey small{display:block;color:var(--muted)}
.p67-form .field.p67-off{background:var(--inset);color:var(--muted);font-size:12px}
.p67-how summary{cursor:pointer;font-size:12px;font-weight:600;color:var(--primary);list-style:none}
.p67-how summary::-webkit-details-marker{display:none}
.p67-how p{margin:6px 0 0;font-size:12px;color:var(--muted);line-height:1.45}
.p67-form .facts .btn{min-height:32px}
.p67-testrow{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.p67-testrow .btn{min-height:32px}
/* 67b row */
.wlist > li.p67-row .wrow{min-height:56px}
.p67-rsub{display:flex;align-items:center;gap:14px;flex-wrap:wrap;padding:0 13px 10px}
.p67-rsub .p67-priv{flex:1 1 360px;min-width:0}
.p67-rsub .lswitch{white-space:nowrap}
.p67-rsub .lswitch:disabled{opacity:.55;cursor:not-allowed}
.p67-rsub .lswitch .p67-sw-l{font-weight:600}
.p67-rsub .lswitch .p67-sw-s{display:block;font-size:11.5px;font-weight:400;color:var(--muted);text-align:left}
.p67-defcol{font-size:12px;color:var(--faint)}
.p67-price{font-size:12.5px;color:var(--text-2)}
.p67-price small{display:block;color:var(--muted);font-size:11.5px}
.p67-never{color:var(--faint);font-size:12px;margin-left:2px}
.p67-uses{display:flex;flex-wrap:wrap;gap:4px 14px;font-size:12px;color:var(--text-2);padding:8px 13px;border-top:1px solid var(--border);background:var(--inset)}
.p67-uses b{font-weight:600;color:var(--text)}
.p67-uses .p67-ic{width:12px;height:12px;vertical-align:-2px;color:var(--primary)}
/* 67c transcribe */
.wsel.p67-wrel{position:relative}
.p67-menu{position:absolute;z-index:30;top:calc(100% + 4px);left:0;min-width:300px;padding:6px;border-radius:var(--r-ctl);background:var(--surface);border:1px solid var(--border-strong);box-shadow:0 8px 24px rgba(16,24,40,.16);display:flex;flex-direction:column;gap:1px;text-align:left}
.p67-menu .p67-g{padding:6px 8px 3px;font-size:10.5px;font-weight:700;letter-spacing:.06em;text-transform:uppercase;color:var(--faint);display:flex;align-items:center;gap:6px}
.p67-menu .p67-g + .p67-o{margin-top:0}
.p67-menu .p67-o{display:flex;flex-direction:column;gap:1px;padding:6px 8px 6px 18px;border-radius:6px;font-size:12.5px;color:var(--text);min-height:32px;justify-content:center}
.p67-menu .p67-o.on{background:var(--primary-soft);color:var(--primary);font-weight:600}
.p67-menu .p67-o.off{color:var(--faint)}
.p67-menu .p67-o small{font-size:11px;color:var(--muted);font-weight:400}
.p67-menu .p67-sep{height:1px;background:var(--border);margin:4px 2px}
.p67-ro{display:inline-flex;align-items:center;gap:6px;height:30px;padding:0 10px;border:1px dashed var(--border-strong);border-radius:var(--r-ctl);background:var(--inset);font:500 12px var(--mono);color:var(--text-2);white-space:nowrap;max-width:100%;overflow:hidden;text-overflow:ellipsis}
.p67-ctlnote{flex-basis:100%;margin:6px 0 0}
.optdrw > .p67-ctlnote, .optsheet .p67-ctlnote{margin:8px 0 2px}
.orow .ohint.p67-live{color:var(--text-2)}
.orow .ohint.p67-live b{font-weight:600}
/* 67d job */
.jh .qline.p67-q{display:flex;flex-wrap:wrap;gap:6px;align-items:center}
.p67-jerr{display:flex;flex-direction:column;gap:4px}
.p67-jerr b{font-weight:600}
.p67-jerr .p67-m{color:var(--text-2);font-weight:400}
.acts .p67-lnk{font-size:12.5px;font-weight:600;color:var(--primary);text-decoration:none;align-self:center}
.p67-qtbox{display:flex;flex-direction:column;gap:3px}
.p67-qtbox b{font-weight:600;color:var(--text)}
/* 67e models */
.mnote.p67-mnote{display:flex;align-items:flex-start;gap:6px}
.mnote.p67-mnote .p67-ic{color:var(--primary);width:13px;height:13px;margin-top:2px}
.p67-cgrp{margin-top:12px}
.p67-cgrp .mrow .mst a{font-size:12px;font-weight:600;color:var(--primary);text-decoration:none}
@media (max-width:700px){
  .p67-rsub{padding:0 12px 12px;gap:10px}
  .p67-defcol{display:none}
  .p67-rsub .p67-priv{flex-basis:100%}
  .p67-menu{min-width:0;width:100%}
  .p67-ro{height:40px;width:100%}
  .p67-form .facts .btn,.p67-testrow .btn{min-height:44px}
  .p67-mrow{padding:10px}
}
`;
  const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
  const $ = (s, r) => (r || document).querySelector(s);
  const $$ = (s, r) => Array.from((r || document).querySelectorAll(s));
  function css() {
    if ($("#p67-css")) return;
    const s = document.createElement("style"); s.id = "p67-css"; s.textContent = CSS; document.head.appendChild(s);
  }
  const PRIV = (prov) => `<div class="p67-priv" role="note">${CLOUD}<span><b>Audio leaves this machine.</b> It is sent to ${prov} (US) for transcription and billed to your key.</span></div>`;
  const PRIVX = (prov, extra) => `<div class="p67-priv" role="note">${CLOUD}<span><b>Audio leaves this machine.</b> It is sent to ${prov} (US) for transcription and billed to your key.${extra ? ` <span class="p67-m">${extra}</span>` : ""}</span></div>`;

  // ------------------------------------------------------------------ 67a
  const CAT = {
    groq: [
      { id: "whisper-large-v3-turbo", sub: "fast · most recordings", chips: [["ok", "line timestamps"], ["", "~$0.04 per hour"]] },
      { id: "whisper-large-v3", sub: "more accurate, slower", chips: [["ok", "line timestamps"], ["", "~$0.11 per hour"]] },
    ],
    openai: [
      { id: "gpt-4o-mini-transcribe", sub: "cheapest", chips: [["warn", "timestamps approximate (±30 s)"], ["", "~$0.18 per hour"]] },
      { id: "gpt-4o-transcribe", sub: "most accurate", chips: [["warn", "timestamps approximate (±30 s)"], ["", "~$0.36 per hour"]] },
      { id: "whisper-1", sub: "", chips: [["ok", "line timestamps"], ["", "~$0.36 per hour"], ["bad", "deprecated · ends 26 Feb 2027"]], dep: true },
    ],
  };
  function chooser() {
    const lb = $(".li-dlg.w50 .lb"); if (!lb) return;
    const link = $(".w50-link", lb);
    $$(".w50-src", lb).forEach((l) => { l.classList.remove("on"); const i = $("input", l); if (i) i.checked = false; });
    $(".w50-target", lb)?.remove();
    const html = `<label class="w50-src on p67-src"><input type="radio" name="w50-choice" value="cloud" checked>
      <span class="w50-src-t"><b>Use a cloud service</b><small>Groq or OpenAI transcribes with your API key. Audio leaves this machine.</small></span>
      <span class="w50-eta">Groq · OpenAI<br>pay per use</span></label>`;
    link ? link.insertAdjacentHTML("beforebegin", html) : lb.insertAdjacentHTML("beforeend", html);
    const sub = $(".w50-sub", lb); if (sub) sub.textContent = "A worker is what does the transcribing: this machine, another one on your network, or a cloud service.";
  }
  function form(v) {
    const dlg = $(".li-dlg.w50"); if (!dlg) return;
    const lb = $(".lb", dlg);
    $(".lf", dlg)?.remove();
    const h3 = $(".lh h3", dlg); if (h3) h3.textContent = v.edit ? "Edit Groq" : "Add a worker";
    const groq = v.prov === "groq";
    const P = groq ? "Groq" : "OpenAI";
    const rows = CAT[v.prov].map((m) => `<label class="p67-mrow${m.id === v.model ? " on" : ""}${m.dep ? " dep" : ""}"><input type="radio" name="p67-m" ${m.id === v.model ? "checked" : ""}>
      <span class="p67-mn"><code>${m.id}</code>${m.sub ? `<span class="p67-sub">${m.sub}</span>` : ""}</span>
      <span class="p67-cs">${m.chips.map(([k, t]) => `<span class="p67-chip ${k}">${t}</span>`).join("")}</span></label>`).join("");
    const key = v.useSaved
      ? `<span class="field p67-off">Uses the Documents OpenAI key ••••3f9a — copied when you save</span>`
      : `<span class="field"><input type="password" class="mono" value="${groq ? "gsk_sampleKEYnotreal0000000000" : ""}" placeholder="${groq ? "gsk_…" : "sk-…"}" autocomplete="off"><button type="button" class="show">Show</button></span>`;
    const test = v.test === "ok" ? `<span class="tres ok">✓ Key works · ${CAT[v.prov].length} models · free check, no audio sent</span>`
      : v.test === "bad" ? `<span class="tres bad" role="alert">✗ ${P} rejected this key (401). Check it on console.groq.com → API keys.</span>`
      : `<span class="tres none">Not tested yet — Test is free and sends no audio</span>`;
    lb.innerHTML = `<h4 class="w50-h">Add a cloud service</h4>
      <p class="w50-sub">Paste your API key, press Test, then pick a model.</p>
      <form class="wform p67-form" aria-label="Add a cloud service" onsubmit="return false">
        <div class="fl"><span id="p67-svc">Service</span><div class="seg" role="group" aria-labelledby="p67-svc"><button type="button" aria-pressed="${groq}">Groq</button><button type="button" aria-pressed="${!groq}">OpenAI</button></div></div>
        ${groq ? "" : `<label class="p67-usekey"><input type="checkbox" ${v.useSaved ? "checked" : ""}><span>Use my saved OpenAI key<small>The key from Text &amp; documents → Documents (••••3f9a). It is copied on the server and never shown here.</small></span></label>`}
        <label class="fl"><span>API key ${groq ? "<small>from console.groq.com → API keys</small>" : "<small>from platform.openai.com → API keys</small>"}</span>${key}</label>
        <div class="fl"><span id="p67-ml">Model <small>prices are the provider's list price, an estimate</small></span><div class="p67-models" role="radiogroup" aria-labelledby="p67-ml">${rows}</div></div>
        <label class="fl"><span>Name</span><span class="field"><input type="text" value="${P}"></span></label>
        ${PRIV(P)}
        <details class="p67-how"><summary>How this works</summary><p>${P} is used only when you pick it in New transcription, or make it the default for new transcriptions. Live, dictation, Home Assistant, MCP and the API always stay on your own machines. If ${P} fails, the job stops and offers Run on This Mac; it never switches by itself.</p></details>
        <div class="p67-testrow"><button type="button" class="btn sm">Test</button><span aria-live="polite">${test}</span></div>
        <div class="facts"><span class="sp"></span><button type="button" class="btn sm">Back</button><button type="submit" class="btn sm primary">Add ${P}</button></div>
      </form>`;
  }

  // ------------------------------------------------------------------ 67b
  function cloudRow(r) {
    const status = {
      ready: ['<span class="wsdot ok"><span class="dot"></span>ready</span>', "tested 2 min ago"],
      untested: ['<span class="wsdot off"><span class="dot"></span>untested</span>', "press Test — free, no audio"],
      rejected: ['<span class="wsdot bad"><span class="dot"></span>key rejected</span>', "update the key · Edit"],
      limited: ['<span class="wsdot warn"><span class="dot"></span>rate limited</span>', "until 14:05 · jobs wait"],
      nokey: ['<span class="wsdot warn"><span class="dot"></span>no key</span>', "add a key · Edit"],
    }[r.st];
    const key = r.st === "nokey" ? '<span class="kst off"><span class="dot"></span>no key</span>' : `<span class="kst on"><span class="dot"></span>key saved <code>${r.hint}</code></span>`;
    const sw = `<button type="button" role="switch" aria-checked="${!!r.def}" class="lswitch${r.def ? " on" : ""}"><span class="ltrack" aria-hidden="true"><i></i></span><span class="llab"><span class="p67-sw-l">Default for new transcriptions</span><span class="p67-sw-s">uploads, recordings and links</span></span></button>`;
    return `<li class="p67-row"><div class="wrow">
      <div class="wname"><b>${r.name}</b><span class="ktag p67-cloud">${CLOUD}cloud</span><small>${r.host} · ${r.model}</small></div>
      ${key}
      <div class="wst">${status[0]}<small>${status[1]}</small></div>
      <div class="wdev p67-price">${r.price}<small>${r.ts}</small></div>
      <span class="p67-defcol" title="A cloud service can't be the system default">—</span>
      <div class="pacts"><button type="button" class="btn sm">Test</button><button type="button" class="btn sm ghost">Edit</button><button type="button" class="btn sm ghost danger">Remove</button></div>
    </div>
    <div class="p67-rsub">${PRIV(r.prov)}${(r.st === "nokey" || r.st === "rejected") ? sw.replace('class="lswitch', 'disabled title="Needs a working key first" class="lswitch').replace("uploads, recordings and links", "needs a working key first") : sw}</div>
    ${r.st === "rejected" ? '<div class="perr" role="alert">✗ Groq rejected the API key (401) on the last job · 2 Nov 09:14. Edit to paste a new one.</div>' : ""}
    </li>`;
  }
  const GROQ = { name: "Groq", prov: "Groq", host: "api.groq.com", model: "whisper-large-v3-turbo", hint: "••••7Qa1", st: "ready", price: "~$0.04 per hour of audio", ts: "line timestamps" };
  function rows(list, def) {
    const ul = $("#workers ul.wlist"); if (!ul) return;
    const add = $("li.padd", ul);
    add.insertAdjacentHTML("beforebegin", list.map((r) => cloudRow({ ...r, def })).join(""));
    const lg = $$("fieldset.route label", ul).pop();
    if (lg && !$(".p67-never", lg)) lg.insertAdjacentHTML("beforeend", '<span class="p67-never">· never a cloud service</span>');
    if (def) {
      ul.insertAdjacentHTML("afterend", `<div class="p67-uses" role="note"><span>${CLOUD} <b>New transcriptions:</b> Groq (cloud)</span><span><b>Live, dictation, Home Assistant, MCP and the API:</b> This Mac</span></div>`);
    }
  }

  // ------------------------------------------------------------------ 67c
  function wsel() { return $$(".wsel").find((l) => /Worker/.test($(".lab", l)?.textContent || "")); }
  function msel() { return $$(".wsel").find((l) => /Model/.test($(".lab", l)?.textContent || "")); }
  function pick(label, defaultPick) {
    const w = wsel(); if (!w) return;
    const s = $("select", w);
    const opt = document.createElement("option"); opt.textContent = label; opt.value = "p67"; s.appendChild(opt); s.value = "p67";
    const m = msel();
    if (m) {
      m.style.display = "none";
      m.insertAdjacentHTML("afterend", `<span class="wsel p67-mfix"><span class="lab">Model</span><span class="p67-ro" title="Set on the Groq worker (System → Workers)">whisper-large-v3-turbo</span></span>`);
    }
    const ctl = $(".optctl") || w.parentElement;
    ctl.insertAdjacentHTML("afterend", `<div class="p67-ctlnote">${PRIVX("Groq", defaultPick ? "Groq is the default for new transcriptions · ~$0.04 per hour of audio · <a href=\"#/system?tab=workers\">Change</a>" : "~$0.04 per hour of audio")}</div>`);
    const live = $$(".orow").find((r) => /Live transcript/.test(r.textContent));
    const hint = live && $(".ohint", live);
    if (hint) { hint.classList.add("p67-live"); hint.innerHTML = "<b>Live stays on This Mac</b> — only the final transcript goes to Groq."; }
    const sum = $(".sum");
    if (sum) sum.innerHTML = `<b>Auto</b> · ${defaultPick ? "Default · " : ""}Groq (cloud) · whisper-large-v3-turbo · No names · Mic only · Live off`;
  }
  function menu() {
    const w = wsel(); if (!w) return;
    w.classList.add("p67-wrel");
    w.insertAdjacentHTML("beforeend", `<div class="p67-menu" role="listbox" aria-label="Worker (open)">
      <div class="p67-g">Local · on your machines</div>
      <div class="p67-o on" role="option" aria-selected="true">Default · This Mac</div>
      <div class="p67-o off" role="option" aria-disabled="true">This Mac (offline)</div>
      <div class="p67-sep"></div>
      <div class="p67-g">${CLOUD} Cloud · audio leaves this machine</div>
      <div class="p67-o" role="option">Groq · whisper-large-v3-turbo<small>~$0.04 per hour · line timestamps</small></div>
      <div class="p67-o" role="option">OpenAI · gpt-4o-mini-transcribe<small>~$0.18 per hour · timestamps approximate</small></div>
    </div>`);
  }

  // ------------------------------------------------------------------ 67d
  function header(v) {
    const jh = $("section.card.job .jh"); if (!jh) return;
    const sm = $(".fname small", jh);
    if (sm) {
      // replace the "on <worker> · <model>" tail of the meta line
      const w = document.createTreeWalker(sm, NodeFilter.SHOW_TEXT);
      for (let n; (n = w.nextNode());) n.nodeValue = n.nodeValue.replace(/on [^·]+· (large-v3|turbo|Large-v3|Turbo)\s*$/, `on ${v.prov} · ${v.model}`);
    }
    let q = $(".qline", jh);
    if (!q) { jh.classList.add("q2"); jh.insertAdjacentHTML("beforeend", '<div class="qline"></div>'); q = $(".qline", jh); }
    q.classList.add("p67-q");
    q.insertAdjacentHTML("afterbegin", `<span class="p67-chip cloud" title="Audio was sent to ${v.prov} (US) for transcription">${CLOUD}Cloud · ${v.prov}</span>`
      + `<span class="p67-chip" title="${v.prov} list price × audio sent; the bill comes from ${v.prov}">≈ ${v.cost} · estimate</span>`
      + (v.approx ? '<span class="p67-chip warn" title="This model returns text without times; each line is placed within about 30 seconds">timestamps approximate (±30 s)</span>' : ""));
  }
  function failed() {
    const c = $("section.card.job"); if (!c) return;
    header({ prov: "Groq", model: "whisper-large-v3-turbo", cost: "$0.00", approx: false });
    const cost = $$(".p67-chip", c).find((x) => /estimate/.test(x.textContent)); if (cost) cost.remove();
    const tb = $(".tbox.err", c);
    if (tb) tb.innerHTML = `<span class="p67-jerr"><b>Groq rejected the API key — update it in System → Workers.</b><span class="p67-m">Nothing was transcribed and nothing was billed. Run on This Mac uses your own machine instead.</span></span>`;
    const acts = $(".acts", c);
    const retry = acts && $$("button", acts).find((b) => /Retry/.test(b.textContent));
    if (retry) {
      retry.insertAdjacentHTML("afterend", `<button type="button" class="btn sm"><svg class="i" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="4" width="18" height="12" rx="2"/><path d="M8 20h8M12 16v4"/></svg>Run on This Mac</button><a class="p67-lnk" href="#/system?tab=workers">Open Workers</a>`);
    }
  }
  function queued() {
    const c = $("section.card.job"); if (!c) return;
    header({ prov: "Groq", model: "whisper-large-v3-turbo", cost: "$0.02", approx: false });
    const cost = $$(".p67-chip", c).find((x) => /estimate/.test(x.textContent)); if (cost) cost.textContent = "≈ $0.02 so far · estimate";
    const sm = $(".jh .fname small", c);
    if (sm) {
      const j = $(".jst", sm); if (j) j.textContent = "Waiting · Groq rate limit";
      const w = document.createTreeWalker(sm, NodeFilter.SHOW_TEXT);
      for (let n; (n = w.nextNode());) n.nodeValue = n.nodeValue.replace(/· (large-v3|turbo)\s*$/, "· on Groq · whisper-large-v3-turbo");
    }
    const tb = $(".tbox", c);
    if (tb) tb.innerHTML = `<span class="p67-qtbox"><b>Groq's rate limit is reached — this job resumes about 14:05.</b><span>2 of 6 parts are done and kept. Run on This Mac to finish it now on your own machine.</span></span>`;
    const right = $(".jh .right", c);
    if (right) right.insertAdjacentHTML("afterbegin", `<button type="button" class="btn sm">Run on This Mac</button>`);
  }

  // ------------------------------------------------------------------ 67e
  function modelsA() {
    const m = $(".models"); if (!m) return;
    const notes = $$(":scope > p.mnote", m);
    const last = notes[notes.length - 1] || $(":scope > fieldset.mdef:last-of-type", m);
    last.insertAdjacentHTML("afterend", `<p class="mnote p67-mnote">${CLOUD}<span>Cloud services aren't listed here: nothing is downloaded, and each cloud worker's model is set on its row in <a href="#/system?tab=workers">Workers</a>.</span></p>`);
  }
  function modelsB() {
    const m = $(".models"); if (!m) return;
    const ul = $(":scope > ul.mlist", m);
    ul.insertAdjacentHTML("afterend", `<div class="p67-cgrp"><div class="mh2"><span class="micro">Cloud</span><span class="fold">set per worker in Workers · nothing to download</span></div>
      <ul class="mlist">
        <li class="mrow"><div class="mid"><code>whisper-large-v3-turbo</code><span class="mnm">Groq</span><span class="ktag p67-cloud">${CLOUD}cloud</span></div><span class="msz">—</span><span class="mspd">~$0.04 per hour · line timestamps</span><span class="mst"><span class="wsdot ok"><span class="dot"></span>used by Groq</span></span></li>
        <li class="mrow"><div class="mid"><code>gpt-4o-mini-transcribe</code><span class="mnm">OpenAI</span><span class="ktag p67-cloud">${CLOUD}cloud</span></div><span class="msz">—</span><span class="mspd">~$0.18 per hour · timestamps approximate</span><span class="mst"><a href="#/system?tab=workers">Add in Workers</a></span></li>
      </ul></div>`);
  }

  css();
  try { document.activeElement && document.activeElement.blur && document.activeElement.blur(); } catch (e) {}
  try {
    switch (st) {
      case "a1": chooser(); break;
      case "a2": form({ prov: "groq", model: "whisper-large-v3-turbo", test: "ok" }); break;
      case "a3": form({ prov: "openai", model: "gpt-4o-mini-transcribe", test: "none", useSaved: true }); break;
      case "a4": form({ prov: "groq", model: "whisper-large-v3-turbo", test: "bad" }); break;
      case "b1": rows([GROQ], false); break;
      case "b2": rows([GROQ], true); break;
      case "b3": rows([GROQ,
        { name: "OpenAI", prov: "OpenAI", host: "api.openai.com", model: "gpt-4o-mini-transcribe", hint: "••••3f9a", st: "untested", price: "~$0.18 per hour of audio", ts: "timestamps approximate" },
        { name: "Groq · large-v3", prov: "Groq", host: "api.groq.com", model: "whisper-large-v3", hint: "••••c0de", st: "limited", price: "~$0.11 per hour of audio", ts: "line timestamps" },
        { name: "Groq (old key)", prov: "Groq", host: "api.groq.com", model: "whisper-large-v3-turbo", hint: "••••9z2b", st: "rejected", price: "~$0.04 per hour of audio", ts: "line timestamps" },
        { name: "OpenAI · whisper-1", prov: "OpenAI", host: "api.openai.com", model: "whisper-1", hint: "", st: "nokey", price: "~$0.36 per hour of audio", ts: "deprecated · ends 26 Feb 2027" },
      ], false); break;
      case "c1": menu(); break;
      case "c2": pick("Groq (cloud)", false); break;
      case "c3": {
        const w = wsel(); const s = w && $("select", w);
        if (s) { s.options[0].textContent = "Default · Groq (cloud)"; }
        pick("Default · Groq (cloud)", true);
        break;
      }
      case "d1": header({ prov: "Groq", model: "whisper-large-v3-turbo", cost: "$0.05", approx: false }); break;
      case "d2": header({ prov: "OpenAI", model: "gpt-4o-transcribe", cost: "$0.48", approx: true }); break;
      case "d3": failed(); break;
      case "d4": queued(); break;
      case "eA": modelsA(); break;
      case "eB": modelsB(); break;
    }
  } catch (e) { console.log("P67 error", e && e.message); }
  window.__S52_APPLIED = true;
})();
