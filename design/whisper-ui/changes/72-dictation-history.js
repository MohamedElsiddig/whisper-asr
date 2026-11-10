/**
 * #72 Dictation history (P8.1 item 1) — DESIGN PROTOTYPE, injected into the running console for review captures.
 * Not production code: the build agent implements the approved option in React (see mockups/p72-dictation-history.md).
 *
 * window.__S72 = {
 *   opt:   "A-hist" (History: Source = Dictation) · "A-job" (job page: Dictation panel) · "B" (own Dictation page)
 *          · "C" (System → Dictation: Recent dictations) · "D" (Keep dictation history switch in the Dictation card),
 *   data:  [Dictation-like entries, all [sample]] (tools/p72-sample.cjs),
 *   expand: entry id opened in B, state: "list" | "menu" | "retx" | "copied" | "confirm" | "empty" | "off" | "error" | "loading",
 *   jobEntry: entry id shown on the job page (A-job)
 * }
 * Sets window.__S72_APPLIED = true when done. Every class is prefixed `p72-` except the app's own (.card, .ch, .btn,
 * .schip, .kv, .sempty, .serr, .menu, .confirm, .lswitch, .status, .dt) which are reused on purpose.
 */
(function () {
  const S = window.__S72 || {};
  const DATA = S.data || [];
  const $ = (q, r = document) => r.querySelector(q);
  const $$ = (q, r = document) => [...r.querySelectorAll(q)];
  const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const ic = (n, cls = "") => `<svg class="i ${cls}" aria-hidden="true" focusable="false"><use href="#i-${n}"/></svg>`;
  const MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const hm = (d) => `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
  const histDate = (iso) => { const d = new Date(iso); return `${d.getDate()} ${MON[d.getMonth()]} ${hm(d)}`; };
  const when = (iso) => {
    const d = new Date(iso), n = new Date();
    const day = (x) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
    const diff = Math.round((day(n) - day(d)) / 864e5);
    return diff === 0 ? hm(d) : diff === 1 ? `Yesterday ${hm(d)}` : `${d.getDate()} ${MON[d.getMonth()]} ${hm(d)}`;
  };
  const dur = (s) => `00:${s.toFixed(1).padStart(4, "0")}`;
  const LANG = { en: "English", ar: "Arabic" };
  const MODEL = { turbo: "Turbo", "large-v3": "Large-v3" };
  const appOf = (e) => e.app || (e.client === "linux" ? "Linux desktop" : "Unknown app");
  const clientOf = (e) => (e.client === "linux" ? "Linux" : "Mac");
  const modeOf = (e) => (e.mode === "translate" ? `Translate → ${LANG[e.target] || e.target}` : "Dictate");
  const copyOf = (e) => e.cleaned || e.translated || e.spoken;

  /** Overall state, one word + one reason (colour is never the only signal). */
  function stat(e) {
    const s = e.steps, t = s.transcribe, p = s.paste || {}, c = s.cleanup || {};
    if (e.running) return { tone: "busy", word: "Re-transcribing", why: `on ${e.running} · This Mac`, h: "running" };
    if (t.status === "failed") return { tone: "bad", word: "Failed", why: "worker offline · audio kept", h: "fail" };
    if (p.status === "failed" || p.status === "denied") return { tone: "warn", word: "Not pasted", why: `${p.error} · text kept`, h: "run" };
    if (p.status === "copied") return { tone: "ok", word: "Copied", why: "Accessibility off · paste with ⌘V", h: "ok" };
    if (c.status === "client-timeout") return { tone: "warn", word: "Pasted as spoken", why: `clean-up timed out (${c.sec} s)`, h: "run" };
    if (c.status === "refused") return { tone: "warn", word: "Pasted as spoken", why: `clean-up refused: ${c.reason}`, h: "run" };
    return { tone: "ok", word: "Pasted", why: "", h: "ok" };
  }

  /** Per-step strip: icon + word (+ small detail). */
  function steps(e, long = false) {
    const s = e.steps, out = [];
    const st = (tone, icon, word, sub) => `<li class="p72-st ${tone}">${ic(icon)}<b>${word}</b>${sub ? `<span>${esc(sub)}</span>` : ""}</li>`;
    if (s.transcribe.status === "ok") out.push(st("ok", "check", "Transcribed", long ? `${MODEL[e.model] || e.model} · ${s.transcribe.sec} s` : MODEL[e.model] || e.model));
    else out.push(st("bad", "x", "Not transcribed", "worker offline"));
    if (s.translate && s.translate.status === "ok") out.push(st("ok", "check", `Translated → ${LANG[e.target]}`, long && s.translate.sec ? `${s.translate.sec} s` : ""));
    const c = s.cleanup || {};
    if (c.status === "ok") out.push(st("ok", "check", "Cleaned up", long ? `${c.style} · ${c.sec} s` : c.style));
    if (c.status === "client-timeout") out.push(st("warn", "alert", "Clean-up timed out", `${c.sec} s`));
    if (c.status === "refused") out.push(st("warn", "alert", "Clean-up refused", c.reason));
    const p = s.paste || {};
    if (p.status === "pasted") out.push(st("ok", "check", "Pasted", e.app ? `into ${e.app}` : `via ${p.via}`));
    if (p.status === "copied") out.push(st("ok", "check", "Copied", long ? "Accessibility off — paste with ⌘V" : "Accessibility off"));
    if (p.status === "failed") out.push(st("warn", "alert", "Not pasted", p.error));
    return `<ul class="p72-steps${long ? " long" : ""}" aria-label="Steps">${out.join("")}</ul>`;
  }

  const CSS = `
  .p72-list { list-style: none; margin: 0; padding: 0; }
  .p72-it { display: grid; grid-template-columns: 128px minmax(0, 1100px) 250px minmax(max-content, 1fr); gap: 6px 18px; align-items: start; padding: 12px 13px; border-bottom: 1px solid var(--row); position: relative; }
  .p72-it:last-child { border-bottom: 0; }
  .p72-it.open { background: color-mix(in srgb, var(--primary-soft) 45%, transparent); }
  .p72-when { font: 500 12px var(--mono); color: var(--muted); padding-top: 3px; white-space: nowrap; }
  .p72-body { min-width: 0; display: grid; gap: 4px; }
  .p72-txt { all: unset; cursor: pointer; font-size: 13.5px; line-height: 1.45; color: var(--text); display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; border-radius: 4px; }
  .p72-txt:focus-visible { outline: 2px solid var(--primary); outline-offset: 2px; }
  .p72-txt[dir=rtl], .p72-t[dir=rtl] { font-family: var(--arabic); }
  .p72-txt.none, .p72-t.none { color: var(--muted); font-style: italic; }
  .p72-meta { font-size: 12px; color: var(--muted); display: flex; flex-wrap: wrap; gap: 4px 0; }
  .p72-meta > span + span::before { content: "·"; margin: 0 6px; color: var(--faint); }
  .p72-meta .gone { color: var(--amber); }
  .p72-steps { list-style: none; margin: 2px 0 0; padding: 0; display: flex; flex-wrap: wrap; gap: 4px 14px; font-size: 12px; }
  .p72-st { display: inline-flex; align-items: center; gap: 5px; color: var(--muted); }
  .p72-st b { font-weight: 600; color: var(--text-2); }
  .p72-st span { color: var(--muted); }
  .p72-st svg.i { width: 13px; height: 13px; stroke-width: 2.4; }
  .p72-st.ok svg { color: var(--green-ink); } .p72-st.warn svg, .p72-st.warn b { color: var(--amber); } .p72-st.bad svg, .p72-st.bad b { color: var(--red); }
  .p72-steps.long { flex-direction: column; gap: 6px; }
  .p72-stat { display: grid; gap: 3px; padding-top: 2px; min-width: 0; }
  .p72-stat small { font-size: 12px; color: var(--muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .p72-acts { display: flex; gap: 6px; align-items: center; position: relative; justify-self: end; }
  .p72-acts .menu { right: 0; top: calc(100% + 4px); min-width: 210px; z-index: 30; }
  .p72-det { grid-column: 2 / -1; margin-top: 6px; border: 1px solid var(--border); border-radius: var(--r-ctl); background: var(--surface); overflow: hidden; }
  .p72-det .kv { grid-template-columns: 130px minmax(0, 1fr); }
  .p72-det .kv dd { justify-content: space-between; flex-wrap: nowrap; align-items: flex-start; }
  .p72-t { font-size: 13px; line-height: 1.5; color: var(--text); min-width: 0; }
  .p72-tag { display: inline-flex; align-items: center; height: 18px; padding: 0 7px; margin-left: 8px; border-radius: 999px; font-size: 11px; font-weight: 600; background: var(--green-soft); color: var(--green-ink); vertical-align: 1px; }
  .p72-dacts { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; padding: 10px 13px; border-top: 1px solid var(--row); background: var(--inset); }
  .p72-dacts .sp { flex: 1; }
  .p72-dacts .p72-why { font-size: 12px; color: var(--muted); }
  .p72-retx { display: flex; gap: 10px 14px; align-items: center; flex-wrap: wrap; padding: 12px 13px; border-top: 1px solid var(--row); }
  .p72-retx label { display: inline-flex; align-items: center; gap: 8px; font-size: 12.5px; font-weight: 600; }
  .p72-retx .chk { font-weight: 500; }
  .p72-retx .p72-note { flex: 1 1 260px; font-size: 12px; color: var(--muted); }
  .p72-retx .cb { display: flex; gap: 8px; margin-left: auto; }
  .p72-ok { color: var(--green-ink) !important; border-color: color-mix(in srgb, var(--green) 60%, var(--btn-border)) !important; }
  .p72-foot { padding: 10px 13px; font-size: 12px; color: var(--muted); border-top: 1px solid var(--border); display: flex; gap: 12px; flex-wrap: wrap; }
  .p72-foot a { color: var(--primary); font-weight: 600; }
  .p72-hsub { display: block; font-size: 12px; color: var(--muted); margin-top: 2px; }
  #p-history .dt td .p72-snip { display: inline-block; max-width: 640px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; vertical-align: bottom; }
  .p72-jp .p72-head-why { font-size: 12px; color: var(--muted); }
  .p72-jp .p72-det { margin: 0; border: 0; border-radius: 0; }
  .p72-jp .p72-stepsrow { padding: 10px 13px; border-bottom: 1px solid var(--row); }
  .p72-c .p72-it { grid-template-columns: 108px minmax(0, 1000px) 230px minmax(max-content, 1fr); padding: 10px 13px; }
  .p72-c .p72-txt { -webkit-line-clamp: 1; }
  .p72-sfilt { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }
  .p72-navnew svg.i { width: 15px; height: 15px; }
  .p72-sk { display: grid; grid-template-columns: 128px minmax(0, 1fr) 250px 140px; gap: 18px; padding: 14px 13px; border-bottom: 1px solid var(--row); }
  .p72-sk .skel { height: 14px; border-radius: 4px; }
  @media (max-width: 700px) {
    .p72-it, .p72-c .p72-it { grid-template-columns: minmax(0, 1fr); gap: 6px; padding: 12px 14px; }
    .p72-when { grid-column: 1 / -1; padding: 0; order: -1; display: flex; justify-content: space-between; gap: 8px; }
    .p72-stat { display: none; }
    .p72-when .schip { font-family: var(--sans); }
    .p72-txt { -webkit-line-clamp: 3; font-size: 14px; }
    .p72-acts { justify-self: stretch; justify-content: flex-end; }
    .p72-acts > .btn:first-child { flex: 1; max-width: 200px; }
    .p72-meta > span + span::before { margin: 0 5px; }
    .p72-acts .btn, .p72-acts .iconbtn, .p72-dacts .btn, .p72-retx .btn, .p72 .ch .btn { min-height: 44px; height: 44px; }
    .p72-acts .iconbtn { width: 44px; }
    .p72-det { grid-column: 1 / -1; }
    .p72-det .kv { grid-template-columns: minmax(0, 1fr); }
    .p72-det .kv dd { flex-wrap: wrap; }
    .p72-retx .cb { width: 100%; } .p72-retx .cb .btn { flex: 1; }
    .p72-retx label { width: 100%; } .p72-retx select { flex: 1; height: 44px; }
    .p72-sk { grid-template-columns: 1fr 90px; }
    .p72-sk .skel:nth-child(n+3) { display: none; }
    .p72-steps:not(.long) { display: none; }
    #p-history .dt td .p72-snip { max-width: 100%; display: block; white-space: nowrap; }
    #p-history .dt td .p72-hsub { display: none; }
  }`;
  if (!$("#p72-css")) { const st = document.createElement("style"); st.id = "p72-css"; st.textContent = CSS; document.head.appendChild(st); }

  const menuHtml = (e) => `<div class="menu" role="menu" aria-label="More for this dictation">
      <button role="menuitem" type="button">${ic("restart")}Re-transcribe…</button>
      <button role="menuitem" type="button" ${e.steps.transcribe.status !== "ok" ? "disabled" : ""}>${ic("spark")}Re-run clean-up</button>
      <a role="menuitem" href="#">${ic("note")}Open recording</a>
      <hr><button role="menuitem" type="button" class="danger">${ic("x")}Delete</button></div>`;

  function textOf(e, cls = "p72-txt") {
    const t = copyOf(e);
    if (!t) return `<button type="button" class="${cls} none" aria-expanded="false">No text — the worker was offline. The ${e.audio_sec} s of audio is kept.</button>`;
    const rtl = /[؀-ۿ]/.test(t);
    return `<button type="button" class="${cls}" ${rtl ? 'dir="rtl"' : ""} aria-expanded="${S.expand === e.id}">${esc(t)}</button>`;
  }

  function detail(e) {
    const s = e.steps, c = s.cleanup || {};
    const rows = [];
    const row = (lab, txt, pasted, note) => {
      const rtl = /[؀-ۿ]/.test(txt || "");
      rows.push(`<dt>${lab}</dt><dd><span class="p72-t${txt ? "" : " none"}" ${rtl ? 'dir="rtl"' : ""}>${txt ? esc(txt) : esc(note)}${pasted ? '<span class="p72-tag">pasted</span>' : ""}</span>${txt ? `<button type="button" class="btn sm ghost">${ic("copy")}Copy</button>` : ""}</dd>`);
    };
    if (e.heard) row("Heard · Arabic", e.heard, false);
    row(e.mode === "translate" && e.target === "en" ? "Spoken → English" : "Spoken", e.spoken, e.delivered === "spoken", "nothing — the worker was offline");
    if (e.mode === "translate" && e.target !== "en") row(`Translated · ${LANG[e.target]}`, e.translated, e.delivered === "translated");
    if (e.steps.transcribe.status === "ok" && e.mode !== "translate") row("Cleaned up", e.cleaned, e.delivered === "cleaned", c.status === "client-timeout" ? `not cleaned — timed out after ${c.sec} s` : c.status === "refused" ? `not cleaned — refused: ${c.reason}` : "clean-up was off");
    rows.push(`<dt>Steps</dt><dd class="block">${steps(e, true)}</dd>`);
    rows.push(`<dt>Take</dt><dd><span class="sub">${appOf(e)} · Whisper Dictate ${e.client_version} on ${clientOf(e)} · ${e.audio_sec} s audio${e.audio_available ? "" : " · audio deleted after 7 days"}</span></dd>`);
    const noAudio = !e.audio_available;
    const acts = `<div class="p72-dacts">
        <button type="button" class="btn sm" ${noAudio ? "disabled" : ""} aria-expanded="${S.state === "retx"}">${ic("restart")}Re-transcribe…</button>
        <button type="button" class="btn sm" ${s.transcribe.status !== "ok" ? "disabled" : ""}>${ic("spark")}Re-run clean-up</button>
        ${e.job && S.opt !== "A-job" ? `<a class="btn sm ghost" href="#">Open recording</a>` : ""}
        ${noAudio ? `<span class="p72-why">Re-transcribe needs the audio — deleted after 7 days (Storage &amp; access → Retention)</span>` : ""}
        <span class="sp"></span>
        <button type="button" class="btn sm ghost danger">Delete</button></div>`;
    const retx = S.state === "retx" ? `<div class="p72-retx" role="group" aria-label="Re-transcribe">
        <label>Model <select class="sel"><option>Large-v3 · most accurate</option><option>Turbo · fast</option><option>Parakeet v2 · English only</option><option>Turbo · Arabic dialects · Arabic only</option></select></label>
        <label class="chk"><input type="checkbox" checked> Clean up again (light)</label>
        <span class="p72-note">Runs on This Mac from the kept audio. Nothing is pasted — the new text replaces this one, ready to copy.</span>
        <span class="cb"><button type="button" class="btn sm">Cancel</button><button type="button" class="btn sm primary">Re-transcribe</button></span></div>` : "";
    return `<div class="p72-det" role="region" aria-label="Dictation details"><dl class="kv">${rows.join("")}</dl>${acts}${retx}</div>`;
  }

  function item(e, { compact = false } = {}) {
    const st = stat(e);
    const open = !compact && S.expand === e.id;
    const failed = e.steps.transcribe.status === "failed";
    const copied = S.state === "copied" && e.id === S.on;
    const primary = failed
      ? `<button type="button" class="btn sm">${ic("restart")}Re-transcribe</button>`
      : `<button type="button" class="btn sm${copied ? " p72-ok" : ""}" aria-label="Copy: ${esc(copyOf(e)).slice(0, 40)}">${ic(copied ? "check" : "copy")}${copied ? "Copied" : "Copy"}</button>`;
    const meta = [appOf(e), clientOf(e), modeOf(e), `${e.audio_sec} s`].map((x) => `<span>${esc(x)}</span>`).join("") + (e.audio_available ? "" : `<span class="gone">audio deleted</span>`);
    return `<li class="p72-it${open ? " open" : ""}" data-id="${e.id}">
      <div class="p72-when"><span>${when(e.created_at)}</span><span class="schip ${st.tone} p72-phchip">${st.word}</span></div>
      <div class="p72-body">${textOf(e)}<div class="p72-meta">${meta}</div>${compact ? "" : steps(e)}</div>
      <div class="p72-stat"><span class="schip ${st.tone}">${st.word}</span>${st.why ? `<small title="${esc(st.why)}">${esc(st.why)}</small>` : ""}</div>
      <div class="p72-acts">${primary}<button type="button" class="iconbtn" aria-label="More for this dictation" aria-haspopup="menu" aria-expanded="${S.state === "menu" && e.id === S.on}">${ic("more")}</button>${S.state === "menu" && e.id === S.on ? menuHtml(e) : ""}</div>
      ${open ? detail(e) : ""}</li>`;
  }
  // the phone chip in the time line only shows on a phone (desktop has the status column)
  const phChipCss = document.createElement("style");
  phChipCss.textContent = ".p72-phchip { display: none !important; } @media (max-width: 700px) { .p72-phchip { display: inline-flex !important; } }";
  document.head.appendChild(phChipCss);

  function stateBody() {
    if (S.state === "empty") return `<div class="sempty"><div class="ic">${ic("mic")}</div><h3>No dictations yet</h3><p>Press <b>RightAlt</b> and speak. Every take is kept here — even when clean-up or paste fails.</p><a class="btn" href="#">Open Dictation settings</a></div>`;
    if (S.state === "off") return `<div class="sempty"><div class="ic">${ic("mic")}</div><h3>Dictation history is off</h3><p>New takes aren't kept. Turn on <b>Keep dictation history</b> in System → Dictation.</p><a class="btn" href="#">Open Dictation settings</a></div>`;
    if (S.state === "error") return `<div style="padding:13px"><div class="serr" role="alert"><span>Couldn't load dictations: the app didn't answer.</span><button type="button" class="btn sm">Try again</button></div></div>`;
    if (S.state === "loading") return `<div aria-busy="true"><span class="sr">Loading…</span>${[0, 1, 2, 3].map((i) => `<div class="p72-sk" aria-hidden="true"><div class="skel" style="width:70px"></div><div class="skel" style="width:${70 - i * 9}%"></div><div class="skel" style="width:120px"></div><div class="skel" style="width:110px"></div></div>`).join("")}</div>`;
    return `<ul class="p72-list">${DATA.map((e) => item(e)).join("")}</ul>`;
  }

  const confirmHtml = () => S.state === "confirm" ? `<div class="confirm" role="alertdialog" aria-labelledby="p72-cl-t" style="margin:13px">
      <p id="p72-cl-t"><b>Delete all ${DATA.length} dictations?</b> Their text and audio are deleted for good. Recordings, Live and other transcripts stay.</p>
      <div class="cbtns"><button type="button" class="btn sm" autofocus>Cancel</button><button type="button" class="btn sm dangerfill">Delete all</button></div></div>` : "";

  // ---------------------------------------------------------------- B · own Dictation page
  function optB() {
    const main = $("#p-history");
    const orig = main && $("section.card.srch", main);
    if (!orig) return;
    const card = document.createElement("section");
    card.className = "card p72 p72-b";
    card.setAttribute("aria-labelledby", "p72-h");
    // search + filters: History's own bar, cloned so it is pixel-identical, then retitled
    const bar = $(".sbar", orig).cloneNode(true);
    $$(".mean, .snote", bar).forEach((n) => n.remove());
    const inp = $("input", bar); if (inp) { inp.placeholder = "Search what you said and app names"; inp.value = ""; inp.setAttribute("aria-label", "Search dictations"); }
    const filt = $(".sfilt", orig).cloneNode(true);
    const seg = $(".seg", filt);
    if (seg) { const bs = $$("button", seg); ["All", "Mac", "Linux"].forEach((t, i) => bs[i] && (bs[i].textContent = t)); seg.setAttribute("aria-label", "Device"); }
    const sels = $$("select", filt);
    const opts = (sel, list) => { sel.innerHTML = list.map((t) => `<option>${t}</option>`).join(""); };
    if (sels[0]) opts(sels[0], ["Any time", "Today", "Last 7 days", "Last 30 days"]);
    if (sels[1]) { opts(sels[1], ["Any status", "Pasted or copied", "Needs a look", "Failed"]); sels[1].setAttribute("aria-label", "Status"); }
    if (sels[2]) { opts(sels[2], ["Dictate and translate", "Dictate", "Translate"]); sels[2].setAttribute("aria-label", "Mode"); }
    sels.slice(3).forEach((s) => s.remove());
    $$("label.sw-lab, .clr", filt).forEach((n) => n.remove());
    card.innerHTML = `<div class="ch"><h2 id="p72-h">Dictation history</h2><span class="note left">newest first · kept even when a step fails</span>
        <span class="end"><button type="button" class="btn sm ghost danger" aria-expanded="${S.state === "confirm"}">Clear dictation history…</button></span></div>`;
    card.appendChild(bar); card.appendChild(filt);
    card.insertAdjacentHTML("beforeend", confirmHtml() + stateBody() + (["list", "menu", "retx", "copied", "confirm"].includes(S.state || "list") ? `<div class="p72-foot"><span>Showing ${DATA.length} dictations</span><span>Kept by Storage &amp; access → Retention (audio 7 days)</span></div>` : ""));
    orig.style.display = "none";
    orig.after(card);
    // the page's name: sidebar item + phone tab + top bar
    const navIcon = `<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7h10M4 12h7M4 17h9"/><path d="M18 5v10"/><path d="M15.5 12.5a2.5 2.5 0 0 0 5 0"/><path d="M18 15v4"/></svg>`;
    const hist = $$(".nav a").find((a) => /History/.test(a.textContent));
    if (hist && !$(".p72-navnew")) {
      const a = hist.cloneNode(true); a.classList.add("p72-navnew"); a.innerHTML = navIcon + "Dictation"; a.setAttribute("aria-current", "page"); a.href = "#/dictation";
      hist.removeAttribute("aria-current"); hist.after(a);
    }
    const mh = $$(".mtabs a").find((a) => /History/.test(a.textContent));
    if (mh && !$(".mtabs .p72-navnew")) {
      const a = mh.cloneNode(true); a.classList.add("p72-navnew"); a.textContent = "Dictation"; a.setAttribute("aria-current", "page"); a.href = "#/dictation";
      mh.removeAttribute("aria-current"); mh.after(a);
    }
    const h1 = $("header.top h1"); if (h1) h1.textContent = "Dictation";
    const cr = $("header.top .crumb"); if (cr) cr.textContent = "/ every take";
  }

  // ---------------------------------------------------------------- A · History filter (Source = Dictation)
  function optAHist() {
    const main = $("#p-history");
    const orig = main && $("section.card.srch", main);
    if (!orig) return;
    const card = orig.cloneNode(true);
    const src = $$("select", card).find((s) => s.getAttribute("aria-label") === "Source");
    if (src) { src.insertAdjacentHTML("beforeend", "<option value=\"dictation\">Dictation</option>"); src.value = "dictation"; }
    const tb = $("table.dt tbody", card);
    const rowsHtml = DATA.map((e) => {
      const st = stat(e);
      const failed = e.steps.transcribe.status === "failed";
      const lang = e.language ? `${LANG[e.language]} (${e.language})` : "—";
      const sp = !failed ? `${Math.round((e.audio_sec / e.steps.transcribe.sec) * 10) / 10}×` : "—";
      const statusCell = `<span class="status ${st.h}"><span class="dot"></span>${st.word.toLowerCase()}${st.why ? `<span class="why">· ${esc(st.why)}</span>` : ""}</span>`;
      const t = copyOf(e);
      const rtl = /[؀-ۿ]/.test(t || "");
      return `<tr><td class="mono">${histDate(e.created_at)}</td>
        <td class="wrap"><div class="fcell"><a href="#"><span class="p72-snip" ${rtl ? 'dir="rtl" style="font-family:var(--arabic)"' : ""}>${t ? esc(t) : '<i style="color:var(--muted)">No text — worker offline, audio kept</i>'}</span></a></div>
          <small class="p72-hsub">${esc(appOf(e))} · ${clientOf(e)} · ${modeOf(e)}</small>
          ${e.audio_available ? "" : '<small class="mnote">audio deleted after 7 days</small>'}
          <small class="hmeta">${histDate(e.created_at)} · ${dur(e.audio_sec)} · ${esc(appOf(e))} · ${st.word.toLowerCase()}</small></td>
        <td class="num mono">${dur(e.audio_sec)}</td><td>${lang}</td><td class="muted">${MODEL[e.model] || "—"}</td><td class="muted">Dictation</td>
        <td class="num"><b>${sp}</b></td><td>${statusCell}</td>
        <td><div class="rowacts">${failed ? `<button type="button" class="btn sm ract">Re-transcribe</button>` : `<button type="button" class="btn sm ract">${ic("copy")}Copy</button><a class="btn sm" href="#">Open</a>`}
          <span class="mbtn"><button type="button" class="iconbtn" aria-label="More actions">${ic("more")}</button></span></div></td></tr>`;
    }).join("");
    if (tb) tb.innerHTML = rowsHtml;
    const sm = $(".smeta", card); if (sm) sm.innerHTML = `<span>${DATA.length} dictations · Source: Dictation</span>`;
    const tf = $(".tfoot", card); if (tf) tf.innerHTML = `<span class="note">Showing ${DATA.length} dictations</span>`;
    orig.style.display = "none";
    orig.after(card);
  }

  // ---------------------------------------------------------------- A · job page Dictation panel
  function optAJob() {
    const e = DATA.find((x) => x.id === (S.jobEntry || "smp-d2")) || DATA[1];
    const job = $("#p-job section.card.job");
    if (!job) return;
    const st = stat(e);
    const name = `Dictation · ${clientOf(e)} · ${hm(new Date(e.created_at))}`;
    // the job's name follows the plan (filename "Dictation · <Mac|Linux> · <local time>", HA precedent)
    const tw = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let n; (n = tw.nextNode());) if (n.nodeValue.includes("take.wav")) n.nodeValue = n.nodeValue.replace("take.wav", name);
    const saved = S.expand; S.expand = e.id;
    const card = document.createElement("section");
    card.className = "card p72 p72-jp";
    card.setAttribute("aria-labelledby", "p72-jh");
    card.innerHTML = `<div class="ch"><h2 id="p72-jh">Dictation</h2><span class="schip hd ${st.tone}">${st.word}</span><span class="p72-head-why">${esc(st.why)}</span>
        <span class="end"><button type="button" class="btn sm primary">${ic("copy")}Copy text</button></span></div>${detail(e)}`;
    S.expand = saved;
    job.before(card);
  }

  // ---------------------------------------------------------------- C · System → Dictation: Recent dictations
  function optC() {
    const dc = $("#dict-card");
    if (!dc) return;
    const card = document.createElement("section");
    card.className = "card p72 p72-c";
    card.setAttribute("aria-labelledby", "p72-ch");
    card.innerHTML = `<div class="ch"><h2 id="p72-ch">Recent dictations</h2><span class="note left">last 20 · newest first</span>
        <span class="end"><a class="btn sm" href="#">See all in History ›</a></span></div>
      <ul class="p72-list">${DATA.map((e) => item(e, { compact: true })).join("")}</ul>
      <div class="p72-foot"><span>⋯ has Re-run clean-up, Open recording and Delete · search every take in History → Source: Dictation</span></div>`;
    dc.after(card);
  }

  // ---------------------------------------------------------------- D · Keep dictation history switch
  function optD() {
    const dl = $("#dict-card dl.kv:not(.dict-rm)");
    if (!dl) return;
    const on = S.state !== "off";
    dl.insertAdjacentHTML("beforeend", `<dt id="p72-keep-l">Dictation history</dt><dd>
      <button type="button" role="switch" aria-checked="${on}" aria-labelledby="p72-keep-l p72-keep-w" class="lswitch${on ? " on" : ""}"><span class="ltrack" aria-hidden="true"><i></i></span><span id="p72-keep-w">Keep dictation history</span><span class="lstate" aria-hidden="true">${on ? "On" : "Off"}</span></button>
      <span class="sub">${on ? "every take, even when clean-up or paste fails · audio 7 days (Retention)" : "new takes aren't kept · the ones already kept stay until you clear them"}</span></dd>`);
  }

  ({ "A-hist": optAHist, "A-job": optAJob, B: optB, C: optC, D: optD }[S.opt] || (() => {}))();
  window.__S72_APPLIED = true;
})();
