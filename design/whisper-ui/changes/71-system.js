/**
 * #71 System overhaul — review prototype (PROPOSED, not approved). Injected into the real System page by
 * tools/p71-review.cjs; never imported by the app. Moves and restyles the shipped DOM only: no request is made, no
 * data changes (the capture guard aborts every non-GET anyway).
 *
 *   window.__S52 = { on: [1,3,...], opt: "A" | "B" | "C", tab: "<open tab id>", phone: bool }
 *   sets window.__S52_APPLIED = true when done.
 *
 * Changes (spec: mockups/p71-system.md):
 *   1 regroup the cards across the 5 tabs (opt A recommended · B settings sidebar · C jump row)
 *   2 crumb names the open tab           3 one status chip, one worker truth     4 This machine absorbs Containers
 *   5 Worker · Models · Voices cards     6 Workers row grid                       7 one on/off control (switch)
 *   8 Storage & access: one box, one button   9 Text & documents tidy-up         10 phone section picker
 *   11 one empty pattern (Workers with only This Mac)
 */
(function () {
  const o = window.__S52 || {};
  const ON = new Set((o.on || []).map(Number));
  const opt = o.opt || "A";
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => [...r.querySelectorAll(s)];
  const el = (html) => { const t = document.createElement("template"); t.innerHTML = html.trim(); return t.content.firstElementChild; };
  const TABS = { machine: "Machines & models", dictionary: "Dictionary", text: "Text & documents", storage: "Storage & access", connections: "Connections" };
  const openTab = o.tab || ($(".sttabs [aria-selected=true]")?.id || "sttab-machine").replace("sttab-", "");

  const css = `
.p71-st{display:inline-flex;align-items:center;gap:6px;font-size:12px;font-weight:600;white-space:nowrap}
.p71-st:before{content:"";width:7px;height:7px;border-radius:50%;background:currentColor;flex:none}
.p71-st.ok{color:var(--green-ink)}.p71-st.busy,.p71-st.warn{color:var(--amber)}.p71-st.bad{color:var(--red)}.p71-st.off{color:var(--muted)}
.p71-st.off:before{background:none;border:1.5px solid currentColor;width:5px;height:5px}
.p71-st.hd{height:24px;padding:0 10px;border-radius:999px}.p71-st.hd.ok{background:var(--green-soft)}.p71-st.hd.warn,.p71-st.hd.busy{background:var(--amber-soft)}.p71-st.hd.bad{background:var(--red-soft)}.p71-st.hd.off{background:var(--inset)}
.p71-sub{font-size:12px;color:var(--muted);font-weight:400}
.p71c3 .wsdot,.p71c3 .status,.p71c3 .kst{font-size:12px!important;font-weight:600!important}
.p71c3 .wsdot .dot,.p71c3 .status .dot{width:7px!important;height:7px!important}
.p71-foot{display:flex;align-items:center;gap:8px;flex-wrap:wrap;padding:10px 13px;border-top:1px solid var(--border);font-size:12px;color:var(--muted)}
.p71-foot b{color:var(--text)}
.p71-disc{border:0;background:none;color:var(--primary);font-size:12px;font-weight:600;padding:0;display:inline-flex;gap:4px;align-items:center;cursor:pointer}
.p71-syssec{grid-column:1/-1}
#workers .wlist > li.p71-open{background:color-mix(in srgb,var(--primary-soft) 45%,transparent)}
.p71-wdet{margin:0 13px 12px;border:1px solid var(--border);border-radius:8px;background:var(--surface);overflow:hidden}
.p71-wdet[hidden]{display:none}
.p71-wdet .kv{border-top:0!important}
.p71-wexp span{font-size:10px}
.p71-new{outline:2px dashed color-mix(in srgb,var(--primary) 55%,transparent);outline-offset:3px}
.p71c6 #workers .wrow{display:grid!important;grid-template-columns:minmax(220px,1.4fr) 150px minmax(160px,1fr) 110px auto!important;gap:14px!important;align-items:center;max-width:1400px}
.p71c6 #workers .wname .kst{display:flex;margin-top:2px;font-weight:500!important;font-size:11.5px!important}
.p71c6 #workers .whint{display:none}
@media (max-width:700px){.p71c6 #workers .wrow{grid-template-columns:1fr!important;gap:6px!important}.p71c6 #workers .pacts{justify-content:flex-start}}
.p71c7 .chk input[type=checkbox],.p71c7 input.p71sw{appearance:none;-webkit-appearance:none;position:relative;width:30px;height:18px;margin:0;border-radius:999px;background:var(--seg-track);border:1px solid var(--btn-border);cursor:pointer;flex:none}
.p71c7 .chk input[type=checkbox]:before{content:"";position:absolute;top:2px;left:2px;width:12px;height:12px;border-radius:50%;background:var(--surface);box-shadow:0 1px 2px rgba(16,24,40,.3)}
.p71c7 .chk input[type=checkbox]:checked{background:var(--primary);border-color:var(--primary)}
.p71c7 .chk input[type=checkbox]:checked:before{left:14px;background:var(--on-primary)}
.p71c7 .radio input:disabled+span,.p71c7 .mdef label:has(input:disabled){opacity:1!important;color:var(--faint)!important}
.p71c7 .mdef input:disabled{opacity:.6}
@media (max-width:700px){.p71c7 .chk{min-height:44px}}
.p71-danger{display:flex;align-items:center;gap:10px;padding:11px 13px;border-top:1px solid var(--border);background:color-mix(in srgb,var(--red-soft) 60%,transparent);border-radius:0 0 var(--r-card) var(--r-card);flex-wrap:wrap}
.p71-danger .btn{margin-left:auto}
.p71c8 #api-keys{grid-column:1/-1}
.p71c8 #api-keys .ak-req{display:flex;flex-wrap:wrap;gap:6px 22px;align-items:center;background:var(--inset);border-top:1px solid var(--border);border-bottom:1px solid var(--border);padding:6px 13px;margin-top:10px}
.p71c8 #api-keys .ak-req .ak-reqh{flex-basis:100%;margin:0}
.p71-sum{display:flex;align-items:center;gap:10px;padding:11px 13px;border-bottom:1px solid var(--row);flex-wrap:wrap}.p71-sum:last-of-type{border-bottom:0}.p71-sum .end{margin-left:auto;display:flex;gap:8px}
.p71-picker{display:flex;width:100%;height:44px;align-items:center;gap:8px;padding:0 14px;border:1px solid var(--btn-border);border-radius:10px;background:var(--surface);font-size:14px;font-weight:600;color:var(--text);box-shadow:var(--btn-shadow)}
.p71-picker .stcnt{font-size:11px}.p71-picker svg{margin-left:auto;width:16px;height:16px}
.p71-empty{display:grid;justify-items:center;text-align:center;gap:6px;padding:16px 13px;margin:10px 13px;border:1px dashed var(--border-strong);border-radius:8px}
.p71-empty b{font-size:13px}
.p71-bwrap{display:grid;grid-template-columns:220px minmax(0,1fr);gap:18px;align-items:start}
.p71-bnav{position:sticky;top:12px;background:var(--surface);border:1px solid var(--border);border-radius:10px;padding:6px}
.p71-bnav button{display:flex;width:100%;align-items:center;gap:8px;height:34px;padding:0 10px;border:0;background:none;border-radius:7px;font-weight:600;font-size:13px;color:var(--text-2)}
.p71-bnav button.on{background:var(--primary-soft);color:var(--primary)}.p71-bnav .stcnt{margin-left:auto}
.p71-bnav span{display:block;padding:0 10px 0 26px;font-size:12px;color:var(--muted);line-height:26px}
@media (max-width:700px){.p71-bwrap{grid-template-columns:1fr}.p71-bnav{display:none}}
.p71-jump{display:flex;gap:4px;flex-wrap:wrap;align-items:center;margin-top:8px;width:100%}.p71-jump a{font-size:12px;padding:4px 8px;border-radius:6px;background:var(--surface);border:1px solid var(--border);color:var(--text-2);font-weight:500}
`;
  let st = $("#p71-css");
  if (!st) { st = document.createElement("style"); st.id = "p71-css"; document.head.appendChild(st); }
  st.textContent = css;
  const page = $("#p-system");
  const chip = (tone, word, hd) => `<span class="p71-st ${tone}${hd ? " hd" : ""}">${word}</span>`;
  const card = (id, title, note, end = "") => el(`<section class="card p71-card" id="${id}" aria-labelledby="${id}-h"><div class="ch"><h2 id="${id}-h">${title}</h2>${note ? `<span class="note left">${note}</span>` : ""}<span class="end">${end}</span></div></section>`);
  const panel = (id) => $("#stpanel-" + id);
  const workerCard = () => $("#h-worker")?.closest("section");
  const containersCard = () => $$("#stpanel-machine section.card").find((s) => $(".ch h2", s)?.textContent.trim() === "Containers");
  const settingsCard = () => $("#h-set")?.closest("section");
  const cleanCard = () => $$("#stpanel-text section.card").find((s) => $(".ch h2", s)?.textContent.trim() === "Clean up");
  const kvPair = (dl, label) => { const dt = $$(":scope > dt", dl).find((d) => d.textContent.trim().startsWith(label)); return dt ? [dt, dt.nextElementSibling] : null; };
  const SVG_CHEV = '<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>';

  // ---- 5 · Worker · Models · Voices (before 1, so 1 can place the new cards)
  if (ON.has(5)) {
    const wc = workerCard();
    const dl = wc && $(":scope > dl.kv", wc);
    if (dl) {
      const order = ["Model", "Model memory", "GPU memory", "Queue", "Unload when idle", "Uptime", "Host"];
      const hide = ["Runtime", "Model path", "Decoding", "Limits"];
      for (const h of hide) { const p = kvPair(dl, h); if (p) p.forEach((n) => (n.style.display = "none")); }
      for (const k of order) { const p = kvPair(dl, k); if (p && !(k === "Model" && p[0].textContent.trim() !== "Model")) p.forEach((n) => dl.appendChild(n)); }
      const mp = kvPair(dl, "Model memory"); if (mp) mp[0].textContent = "Memory";
      // Owner, 9 Nov: "Worker" next to "Workers" confused him — name the card after the machine it describes.
      const h = $("#h-worker"); if (h) h.textContent = /macOS/.test($(".hmcard")?.textContent || "") ? "This Mac's worker" : "This machine's worker";
      const models = $(".models", wc);
      wc.appendChild(el(`<div class="p71-foot"><button type="button" class="p71-disc" aria-expanded="false">Details ${SVG_CHEV}</button><span>runtime · decoding · limits · model path</span></div>`));
      if (models) {
        const head = $(".mh2", models);
        const note = head ? head.textContent.replace(/^Models\s*/, "").replace(/^Saved to\s*/, "saved to ") : "";
        const mc = card("p71-models", "Models", note);
        const tts = $(".tts-g", models);
        $$(".mnote", models).forEach((n) => (n.style.display = "none"));
        if (head) head.style.display = "none";
        models.style.borderTop = "0"; models.style.padding = "0 0 4px";
        mc.appendChild(models);
        mc.appendChild(el(`<div class="p71-foot">Managed by LM Studio · cloud models are set on their worker row. <button type="button" class="p71-disc">How this works ${SVG_CHEV}</button></div>`));
        wc.after(mc);
        if (tts) {
          const vc = card("p71-voices", "Voices · text-to-speech", 'used by <a class="link" href="#/system?tab=connections">Speak listeners</a>');
          const th = tts.firstElementChild; if (th && /Voices/.test(th.textContent)) th.style.display = "none";
          tts.style.padding = "0 13px 6px"; tts.style.borderTop = "0"; tts.style.marginTop = "0";
          vc.appendChild(tts);
          mc.after(vc);
        }
      }
      // Owner, 9 Nov (on d): a "Workers" tile next to a "Worker" tile reads as a duplicate. There is no separate worker
      // card any more: the default local worker's details open inside its own row in the Workers list (▸ Details).
      // Remote and cloud rows keep what they show today. `expand: true` draws the row open.
      if (o.merge !== false) {
        const rows = $$("#workers .wlist > li").filter((li) => $(".wrow", li));
        const row = rows.find((li) => $("input[type=radio]:checked", li)) || rows.find((li) => /This Mac|This machine/.test($(".wname b", li)?.textContent || "")) || rows[0];
        if (row) {
          const open = !!o.expand;
          const det = el(`<div class="p71-wdet" id="p71-wdet" ${open ? "" : "hidden"}></div>`);
          dl.style.borderTop = "1px solid var(--row)";
          det.appendChild(dl);
          det.appendChild(el(`<div class="p71-foot" style="border-top:0"><button type="button" class="p71-disc" aria-expanded="false">More details ${SVG_CHEV}</button><span>runtime · decoding · limits · model path</span></div>`));
          row.appendChild(det);
          const acts = $(".pacts", row);
          const btn = el(`<button type="button" class="btn sm p71-wexp" aria-expanded="${open}" aria-controls="p71-wdet">${open ? "Hide details" : "Details"} <span aria-hidden="true">${open ? "▴" : "▾"}</span></button>`);
          if (acts) acts.prepend(btn);
          row.classList.toggle("p71-open", open);
          wc.style.display = "none";
        }
      }
    }
  }

  // ---- 4 · This machine absorbs Containers
  if (ON.has(4)) {
    const cc = containersCard(), hm = $(".hmcard");
    if (cc && hm) {
      const tds = $$("tbody td", cc).map((t) => t.textContent.trim());
      const [, role, status, ver, up] = tds;
      hm.appendChild(el(`<div class="p71-foot"><b>App</b><span class="mono">${ver || ""}</span>${chip(/running/i.test(status) ? "ok" : "bad", (status || "").replace(/^./, (c) => c.toUpperCase()))}<span>up ${up || "—"} · ${role || ""}</span><span title="${$(".hint", cc)?.textContent.trim() || ""}">· history in the <code>whisper-data</code> volume</span></div>`));
      cc.style.display = "none";
    }
  }

  // ---- 3 · one status chip, one worker truth
  if (ON.has(3)) {
    page.classList.add("p71c3");
    const truth = (() => {
      const s = $(".hmcard .wstate .wsdot");
      const cls = s ? s.className : "";
      if (/warn/.test(cls)) return ["warn", "Not set up"];
      if (/bad|off/.test(cls)) return ["bad", "Offline"];
      if (/busy/.test(cls)) return ["busy", "Busy"];
      return ["ok", "Ready"];
    })();
    const ws = $(".hmcard .wstate .wsdot");
    if (ws) { const rest = ws.textContent.replace(/·?\s*(ready|offline|not set up)\s*/i, "").replace(/\s*·\s*$/, "").trim(); ws.replaceWith(el(`<span>${chip(truth[0], truth[1])}<span class="p71-sub"> · ${rest.replace(/·\s*·/g, "·")}</span></span>`)); }
    const wch = workerCard() && $(".ch .end", workerCard());
    if (wch) {
      const old = $(".pill", wch); const idle = old && /unloaded|idle/i.test(old.textContent);
      // With 71-5 the worker card is hidden (its details live in the This Mac row), so the same words go on that row:
      // the row's state chip reads the worker truth, plus "model unloaded" when the model is not on the GPU.
      const rows = $$("#workers .wlist > li").filter((li) => $(".wrow", li));
      const def = rows.find((li) => $("input[type=radio]:checked", li)) || rows[0];
      const wst = def && $(".wst", def);
      const dot = wst && $(".wsdot", wst);
      if (dot) { const lat = $("small", wst)?.textContent || ""; wst.replaceChildren(el(`<span style="display:inline-flex;flex-direction:column;gap:2px">${chip(truth[0], truth[1])}<span class="p71-sub">${idle ? "model unloaded" : "model loaded"}${lat ? " · " + lat : ""}</span></span>`)); }
      if (old) old.replaceWith(el(`<span style="display:inline-flex;gap:8px;align-items:center">${idle ? '<span class="p71-sub">model unloaded · loads on the next job</span>' : ""}${chip(truth[0], truth[1], true)}</span>`));
    }
    // capitalised state words wherever a dot leads a status (rows, models, containers, listeners)
    $$("#p-system .dot").forEach((d) => { const n = d.nextSibling; if (n && n.nodeType === 3 && /^[a-z]/.test(n.nodeValue)) n.nodeValue = n.nodeValue.replace(/^./, (c) => c.toUpperCase()); });
    $$("#dict-card .dperm .pill.ok").forEach((p) => p.replaceWith(el(chip("ok", "Allowed"))));
    const dh = $("#dict-card .ch .end .pill, #dict-card .ch .end .badge");
    if (dh && /ready/i.test(dh.textContent)) dh.replaceWith(el(chip("ok", "Ready", true)));
  }

  // ---- 6 · Workers row grid
  if (ON.has(6)) {
    page.classList.add("p71c6");
    $$("#workers .wlist > li").forEach((li) => {
      const row = $(".wrow", li); if (!row) return;
      const kst = $(":scope > .kst", row), name = $(".wname", row);
      if (kst && name) name.appendChild(kst);
      const acts = $(".pacts", row);
      if (acts && !$(".p71-more", acts)) {
        const dash = $$("button", acts).find((b) => /Dashboard/.test(b.textContent));
        const why = dash?.getAttribute("title") || "";
        if (dash) dash.style.display = "none";
        acts.appendChild(el(`<button type="button" class="btn sm p71-more" aria-label="More actions: Dashboard${why ? " (" + why + ")" : ""}, Remove" title="Dashboard · Remove">⋯</button>`));
      }
    });
  }

  // ---- 7 · one on/off control
  if (ON.has(7)) {
    page.classList.add("p71c7");
    const lv = $("#set-live-l");
    const seg = lv && $(".seg", lv.nextElementSibling);
    if (seg) {
      const onNow = $$("button", seg)[0]?.getAttribute("aria-pressed") === "true";
      seg.replaceWith(el(`<button type="button" class="lswitch${onNow ? " on" : ""}" role="switch" aria-checked="${onNow}" aria-labelledby="set-live-l"><span class="ltrack" aria-hidden="true"><i></i></span><span class="lstate">${onNow ? "On" : "Off"}</span></button>`));
    }
  }

  // ---- 1 · regroup (A) / sidebar (B) / jump row (C)
  if (ON.has(1)) {
    const m = panel("machine");
    if (opt === "A" || opt === "B") {
      const secM = $("#sec-machine"), secW = $("#sec-workers"), gridM = secM?.nextElementSibling, gridW = $("#stsec-workers");
      const wc = workerCard(), workers = $("#workers");
      if (secM) secM.textContent = "Status";
      if (gridM && wc) { const hm = $(".hmcard", gridM); (hm || gridM.firstElementChild).after(wc); const mc = $("#p71-models"); if (mc) wc.after(mc); }
      if (secW) secW.textContent = "Workers";
      // Dictation → Connections
      const dict = $("#dict-card"), conn = panel("connections");
      if (dict && conn) {
        const h = el(`<h2 class="syssec p71-syssec" id="sec-dictation">Dictation</h2>`);
        const h2 = el(`<h2 class="syssec p71-syssec" id="sec-ha">Home Assistant</h2>`);
        conn.prepend(h, dict, h2);
        dict.style.gridColumn = "1/-1";
      }
      // Transcription card from the Settings rows
      const sc = settingsCard(), dl = sc && $("dl.kv", sc);
      if (dl && gridW) {
        const tc = card("p71-transcription", "Transcription", "how every new recording is handled", `<button type="button" class="btn sm" disabled>✓ Saved</button>`);
        const tdl = document.createElement("dl"); tdl.className = "kv"; tc.appendChild(tdl);
        for (const k of ["Live transcript by default", "Live latency", "Quiet speech", "Filter Whisper filler lines", "Link import"]) {
          const p = kvPair(dl, k); if (!p) continue;
          if (k === "Filter Whisper filler lines") p[0].firstElementChild ? (p[0].firstElementChild.textContent = "Filter filler lines") : (p[0].textContent = "Filter filler lines");
          p.forEach((n) => tdl.appendChild(n));
          if (k === "Quiet speech") { const doc = $("#set-quiet-doc"); if (doc) tdl.appendChild(doc); }
        }
        const ui = kvPair(dl, "Unload when idle"); if (ui) ui.forEach((n) => (n.style.display = "none"));
        const sh = el(`<h2 class="syssec p71-syssec" id="sec-models">Models &amp; transcription</h2>`);
        const g = document.createElement("div"); g.className = "stsec sysgrid"; g.id = "p71-stsec-models";
        g.appendChild(tc); const vc = $("#p71-voices"); if (vc) g.appendChild(vc);
        gridW.after(sh, g);
        const rh = $(".subh", sc); if (rh && /Retention/i.test(rh.textContent)) rh.style.display = "none";
        const t = $("#h-set"); if (t && !ON.has(8)) t.textContent = "Storage";
      }
      // what is left of Workers & models: Workers alone (full width)
      if (gridW && workers) workers.style.gridColumn = "1/-1";
    }
    if (opt === "B") {
      const bar = $(".stbar") || $(".sttabs")?.parentElement;
      if (bar && innerWidth > 700) bar.style.display = "none";
      const open = [...document.querySelectorAll(".stpanel")].find((p) => !p.hidden);
      const subs = { machine: ["Status", "Workers", "Models & transcription"], text: ["Wording", "Documents"], connections: ["Dictation", "Home Assistant"] };
      const wcnt = $("#sttab-machine .stcnt")?.textContent || "", dcnt = $("#sttab-dictionary .stcnt")?.textContent || "";
      const nav = el(`<nav class="p71-bnav" aria-label="System sections">${Object.entries(TABS).map(([id, l]) => `<button type="button" class="${id === openTab ? "on" : ""}">${l}${id === "machine" && wcnt ? `<span class="stcnt">${wcnt}</span>` : id === "dictionary" && dcnt ? `<span class="stcnt">${dcnt}</span>` : ""}</button>${id === openTab && subs[id] ? subs[id].map((s) => `<span>${s}</span>`).join("") : ""}`).join("")}</nav>`);
      const wrap = el(`<div class="p71-bwrap"></div>`);
      open.before(wrap); wrap.append(nav, open);
      wrap.style.marginTop = "14px";
    }
    if (opt === "C") {
      const bar = $(".sttabs")?.parentElement;
      if (bar && openTab === "machine") bar.appendChild(el(`<nav class="p71-jump" aria-label="On this tab"><span class="p71-sub">On this tab:</span>${["This machine", "Dictation", "Containers", "Workers", "Worker", "Models", "Voices"].map((t) => `<a href="#">${t}</a>`).join("")}</nav>`));
    }
  }

  // ---- 8 · Storage & access: one box, one button
  if (ON.has(8)) {
    const sc = settingsCard(), sp = panel("storage");
    page.classList.add("p71c8");
    if (sc && sp) {
      const acc = $(".access", sc);
      if (acc) {
        const offRow = $$("dt", acc).find((d) => /Network password/.test(d.textContent));
        const isOn = offRow && /On/.test(offRow.nextElementSibling.textContent) && !/Off/.test(offRow.nextElementSibling.textContent);
        const ac = card("p71-access", "Access password", "for the console and the API on the network", `${chip(isOn ? "ok" : "off", isOn ? "On" : "Off", true)}<button type="button" class="btn sm primary">${isOn ? "Change password" : "Set password"}</button>`);
        if (offRow) { const txt = offRow.nextElementSibling.textContent.trim(); offRow.style.display = "none"; offRow.nextElementSibling.style.display = "none"; ac.dataset.foot = txt; }
        $$(".subh", acc).forEach((h) => (h.style.display = "none"));
        $$("button[type=submit]", acc).forEach((b) => (b.style.display = "none"));
        ac.appendChild(acc);
        ac.appendChild(el(`<div class="p71-foot">${ac.dataset.foot || ""} This computer (loopback) is always trusted.</div>`));
        sc.after(ac);
      }
      const hist = $(".hist", sc);
      if (hist) {
        const dt = $$("dt", hist).find((d) => /Clear all history/.test(d.textContent));
        const dd = dt?.nextElementSibling;
        const btn = dd && $("button", dd);
        const txt = dd ? (() => { const k = dd.cloneNode(true); k.querySelectorAll("button").forEach((x) => x.remove()); return k.textContent.trim(); })() : "";
        const row = el(`<div class="p71-danger"><span><b style="color:var(--red)">Clear all history</b><br><span class="p71-sub">${txt}</span></span></div>`);
        if (btn) row.appendChild(btn);
        hist.replaceWith(row);
      }
      // Under the owner's 71-1 = C the behaviour rows stay on this tab: they get their own card (own Save), so each
      // card is one job and one button, and under 71-1b d each becomes its own tile.
      if (!ON.has(1)) {
        const dl = $("dl.kv", sc);
        const tc = card("p71-transcription", "Transcription defaults", "how every new recording is handled", `<button type="button" class="btn sm" disabled>✓ Saved</button>`);
        const tdl = document.createElement("dl"); tdl.className = "kv"; tc.appendChild(tdl);
        for (const k of ["Live transcript by default", "Live latency", "Quiet speech", "Filter Whisper filler lines", "Link import"]) {
          const p = kvPair(dl, k); if (!p) continue;
          p.forEach((n) => tdl.appendChild(n));
          if (k === "Quiet speech") { const doc = $("#set-quiet-doc"); if (doc) tdl.appendChild(doc); }
        }
        const ui = kvPair(dl, "Unload when idle"); if (ui) ui.forEach((n) => (n.style.display = "none"));
        sc.after(tc);
      }
      { const t = $("#h-set"); if (t) t.textContent = "Retention"; }
      $$(".subh", sc).forEach((h) => { if (/Retention/i.test(h.textContent)) h.style.display = "none"; });
    }
  }

  // ---- 9 · Text & documents tidy-up
  if (ON.has(9)) {
    const cu = cleanCard(), tm = $("#tmcard");
    if (cu && tm) { cu.style.display = "none"; tm.appendChild(el(`<div class="p71-foot">Clean up a finished recording from its <b>Clean up</b> tab · the original is kept.</div>`)); }
    const pr = $("#prompts"), body = pr && $(".prompts", pr);
    if (body) {
      // The prompt tabs re-render asynchronously: read each one after a short wait (UI clicks only, nothing saved).
      const tick = () => new Promise((r) => setTimeout(r, 250));
      window.__p71p = (async () => {
        const tabs = $$("[role=tab]", body), info = [];
        for (const t of tabs) { t.click(); await tick(); info.push([t.textContent.trim(), $(".pstate", body)?.textContent.trim() || "default", ($("textarea", body)?.value || "").length]); }
        tabs[0]?.click(); await tick();
        body.style.display = "none";
        const end = $(".ch .end", pr) || $(".ch", pr).appendChild(el(`<span class="end"></span>`));
        end.appendChild(el(`<button type="button" class="btn sm">Versions ${SVG_CHEV}</button>`));
        const rows = info.map(([l, b, n]) => `<div class="p71-sum"><b>${l}</b><span class="p71-sub">· ${b}${n ? ` · ${n.toLocaleString("en")} characters` : ""}</span><span class="end">${/default/i.test(b) ? "" : '<button type="button" class="btn sm">Reset to default</button>'}<button type="button" class="btn sm">Edit</button></span></div>`).join("");
        body.after(el(`<div>${rows}</div>`));
      })();
    }
  }

  // ---- 10 · phone section picker
  if (ON.has(10) && innerWidth <= 700) {
    const strip = $(".sttabs");
    if (strip) {
      const sel = $("[aria-selected=true]", strip);
      const cnt = $(".stcnt", sel)?.textContent || "";
      const label = (sel?.textContent || "").replace(cnt, "").trim();
      strip.style.display = "none";
      strip.after(el(`<button type="button" class="p71-picker" aria-haspopup="listbox">${label}${cnt ? `<span class="stcnt">${cnt}</span>` : ""}<svg class="i" viewBox="0 0 24 24"><path d="m6 9 6 6 6-6"/></svg></button>`));
    }
    page.classList.add("p71c10");
  }

  // ---- 11 · one empty pattern (Workers with only This Mac)
  if (ON.has(11)) {
    const w = $("#workers");
    const rows = w ? $$(".wlist > li", w).filter((li) => $(".wrow", li)) : [];
    const add = w && $$(".wlist > li.padd", w).find((li) => /Add worker/.test(li.textContent));
    if (w && rows.length === 1 && add) {
      const btn = $("button", add);
      add.replaceWith(el(`<li class="p71-empty"><b>Add another machine or a cloud service</b><span class="p71-sub">A second worker takes jobs when this Mac is busy or offline.</span></li>`));
      if (btn) { $(".wlist .p71-empty", w).appendChild(btn); }
    }
  }

  // ---- 2 · crumb (shared chrome: the System value only)
  if (ON.has(2)) {
    const c = $(".top .crumb");
    if (c) c.textContent = "/ " + TABS[openTab];
  }
  (window.__p71p || Promise.resolve()).then(() => { window.__S52_APPLIED = true; });
})();
