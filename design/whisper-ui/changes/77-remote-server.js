/**
 * #77 Remote server for Whisper Dictate (P8.1 item 6) — DESIGN PROTOTYPE for the console changes 77-1..77-5, injected
 * into the running console for review captures. Not production code (see mockups/p77-remote-server.md). The Mac
 * changes 77-6..77-13 are drawn by tools/p77-mac.cjs.
 *
 * window.__S77 = {
 *   chg:   "pairA" | "pairB" | "pairC"   77-1 — where "Pair a Mac" lives (A recommended: API keys card header)
 *          "keyrow"                      77-2 — key rows made by pairing (Mac glyph, "Paired Mac" chip, version, no Rotate)
 *          "remoteA" | "remoteB"         77-3 — Dictation card when this Mac's app sends elsewhere (B recommended)
 *          "deviceA" | "deviceB"         77-4 — the device name on Dictation entries (A recommended: in the meta line)
 *          "https"                       77-5 — Access password card: the HTTPS row with the certificate fingerprint
 *   state: pairing panel: "waiting" (default) | "paired" | "expired" | "http" | "loopback" | "cancelled" | "full"
 *          https row:     "on" (default) | "off"
 *          remoteB:       "ready" (default) | "unreachable"
 * }
 * Sets window.__S77_APPLIED = true when done. Reuses the app's .btn / .ak-* / .kv / .sub / .schip / .pill / .drow classes;
 * new classes are prefixed p77-.
 */
(function () {
  const S = window.__S77 || {};
  const $ = (q, r = document) => r.querySelector(q);
  const $$ = (q, r = document) => [...r.querySelectorAll(q)];
  const FP = "AB12 CD34 EF56 7890 1A2B 3C4D 5E6F 7A8B";
  const URL_ = "https://gpu-laptop.local:8443";
  const HOST = "gpu-laptop.local";
  const mac = (s = 14) => `<svg class="p77-mac" width="${s}" height="${s}" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><rect x="3" y="4" width="18" height="12" rx="2" fill="none" stroke="currentColor" stroke-width="2"/><path d="M9 20h6M12 16v4" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>`;
  const lock = `<svg width="13" height="13" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><rect x="5" y="10.5" width="14" height="10" rx="2" fill="none" stroke="currentColor" stroke-width="2"/><path d="M8 10.5V8a4 4 0 0 1 8 0v2.5" fill="none" stroke="currentColor" stroke-width="2"/></svg>`;
  const ext = `<svg width="11" height="11" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M14 4h6v6M20 4l-9 9M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg>`;
  const copyBtn = (lab = "Copy") => `<button type="button" class="btn sm ghost p77-copy">${lab}</button>`;

  const CSS = `
  .p77-mac { flex: none; vertical-align: -2px; }
  .p77-pair { margin: 12px 13px 0; padding: 12px 14px; border: 1px solid var(--primary-soft-border); background: var(--primary-soft); border-radius: var(--r-ctl); min-width: 0; }
  .p77-pair.bad { border-color: color-mix(in srgb, var(--red) 35%, var(--border)); background: var(--red-soft); }
  .p77-pair.done { border-color: color-mix(in srgb, var(--green) 35%, var(--border)); background: var(--green-soft); }
  .p77-pair.off { border-color: var(--border); background: var(--inset); }
  .p77-ph { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
  .p77-ph b { font-size: 12.5px; }
  .p77-ph .end { margin-left: auto; display: flex; gap: 8px; align-items: center; }
  .p77-left { font: 600 12px var(--sans); color: var(--text-2); font-variant-numeric: tabular-nums; }
  .p77-grid { display: grid; grid-template-columns: max-content minmax(0, 1fr); gap: 14px 28px; margin-top: 12px; align-items: start; }
  .p77-code { font: 600 30px/1 var(--mono); letter-spacing: .08em; color: var(--text); padding: 10px 14px; background: var(--surface); border: 1px solid var(--border); border-radius: var(--r-ctl); user-select: all; -webkit-user-select: all; font-feature-settings: normal; white-space: nowrap; }
  .p77-codeh { margin: 6px 0 0; font-size: 12px; color: var(--text-2); max-width: 300px; }
  .p77-kv { display: grid; grid-template-columns: max-content minmax(0, 1fr); gap: 6px 14px; font-size: 12px; align-items: center; margin: 0; }
  .p77-kv dt { color: var(--muted); font-weight: 600; }
  .p77-kv dd { margin: 0; display: flex; gap: 8px; align-items: center; flex-wrap: wrap; min-width: 0; color: var(--text); }
  .p77-kv code, .p77-fp { font: 12px var(--mono); color: var(--text); font-feature-settings: normal; overflow-wrap: anywhere; }
  .p77-fp { letter-spacing: .02em; }
  .p77-wait { display: inline-flex; align-items: center; gap: 7px; font-size: 12px; font-weight: 600; color: var(--text-2); }
  .p77-spin { width: 12px; height: 12px; border-radius: 50%; border: 2px solid color-mix(in srgb, var(--primary) 25%, transparent); border-top-color: var(--primary); }
  .p77-amber { color: var(--amber); font-weight: 500; }
  .p77-msg { margin: 8px 0 0; font-size: 12px; color: var(--text-2); }
  .p77-chip { display: inline-flex; align-items: center; gap: 5px; height: 20px; padding: 0 7px; border-radius: var(--r-pill); font-size: 11px; font-weight: 600; white-space: nowrap; background: var(--inset); color: var(--text-2); border: 1px solid var(--border); }
  .p77-seg { display: inline-flex; padding: 2px; border-radius: var(--r-ctl); background: var(--seg-track); gap: 2px; margin: 2px 0 6px; }
  .p77-seg span { padding: 4px 12px; border-radius: calc(var(--r-ctl) - 2px); font-size: 12px; font-weight: 600; color: var(--seg-text); }
  .p77-seg span.on { background: var(--surface); color: var(--text); box-shadow: var(--seg-active-shadow); }
  .p77-note { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; margin: 0; padding: 9px 13px; border-bottom: 1px solid var(--row); font-size: 12px; background: var(--primary-soft); color: var(--text); }
  .p77-note .sub { color: var(--text-2); }
  .p77-dim { opacity: .45; }
  .p77-dev { display: inline-flex; align-items: center; gap: 4px; }
  .p77-devchip { display: inline-flex; align-items: center; gap: 4px; height: 18px; padding: 0 6px; border-radius: var(--r-pill); font-size: 11px; font-weight: 600; background: var(--inset); color: var(--text-2); border: 1px solid var(--border); }
  .dk-meta > .p77-devchip { margin-left: 4px; }
  .dk-meta > .p77-devchip::before, .dk-meta > .p77-devchip::after { content: none !important; display: none !important; }
  .p77-fpw { display: inline-flex; gap: 5px; align-items: center; }
  #p-system .p77-https dd { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
  .p77-remote { flex-wrap: wrap; }
  @media (max-width: 700px) {
    .p77-remote .dtext { flex: 1 1 calc(100% - 52px); min-width: 0; }
    .p77-remote > span:last-child { margin-left: 46px !important; }
    .p77-grid { grid-template-columns: minmax(0, 1fr); gap: 12px; }
    .p77-code { font-size: 26px; text-align: center; }
    .p77-codeh { max-width: none; }
    .p77-kv { grid-template-columns: minmax(0, 1fr); gap: 2px 0; }
    .p77-kv dd { margin-bottom: 6px; }
    .p77-pair .btn, .p77-note .btn, .p77-https .btn { min-height: 44px; }
  }`;
  const st = document.createElement("style");
  st.textContent = CSS;
  document.head.appendChild(st);

  // ---------------------------------------------------------------- 77-1 the pairing panel (shared by A, B, C)
  function panel(state = "waiting") {
    const head = (title, right) => `<div class="p77-ph"><b>${mac(14)} ${title}</b><span class="end">${right}</span></div>`;
    if (state === "paired")
      return `<div class="p77-pair done" role="status">${head("Paired with Studio Mac", `<button type="button" class="btn sm">Done</button>`)}
        <p class="p77-msg">Key <b>“Whisper Dictate — Studio Mac”</b> was added below. That Mac can dictate to this machine now; revoke the key to stop it.</p></div>`;
    if (state === "expired" || state === "cancelled")
      return `<div class="p77-pair off" role="status">${head(state === "expired" ? "The code expired" : "Pairing cancelled", `<button type="button" class="btn sm ghost">Close</button><button type="button" class="btn sm primary">New code</button>`)}
        <p class="p77-msg">${state === "expired" ? "Codes work for 10 minutes and only once. Nothing was paired." : "The code no longer works. Nothing was paired."}</p></div>`;
    if (state === "loopback")
      return `<div class="p77-pair bad" role="alert">${head("Open this page by its network address first", `<button type="button" class="btn sm ghost">Close</button>`)}
        <p class="p77-msg">This page is open as <code>localhost</code>, so the other Mac couldn't use the address. Open it as <code>http://192.168.1.50:9000</code> or <code>${URL_}</code>, then pair.</p></div>`;
    if (state === "full")
      return `<div class="p77-pair bad" role="alert">${head("No room for another key", `<button type="button" class="btn sm ghost">Close</button>`)}
        <p class="p77-msg">You have 20 keys, the most allowed. Delete revoked keys, then pair again.</p></div>`;
    const http = state === "http";
    const url = http ? "http://192.168.1.50:9000" : URL_;
    return `<div class="p77-pair" role="group" aria-labelledby="p77-ph">
      ${head(`<span id="p77-ph">Pair Whisper Dictate on another Mac</span>`, `<span class="p77-left" aria-live="off">Expires in 9:41</span><button type="button" class="btn sm ghost">Cancel</button>`)}
      <div class="p77-grid">
        <div><div class="p77-code" aria-label="Pairing code K X P T, 7 M 3 Q">KXPT-7M3Q</div>
          <p class="p77-codeh">On the other Mac: Whisper Dictate → Settings → Server → <b>Pair with a code</b>. Works once, for 10 minutes.</p></div>
        <dl class="p77-kv">
          <dt>Server</dt><dd><code>${url}</code>${copyBtn()}</dd>
          <dt>Certificate</dt><dd>${http ? `<span class="p77-amber">None — plain http. The key travels unencrypted on this network. Run <code>make tls</code> for HTTPS.</span>` : `<span class="p77-fpw">${lock}<span class="p77-fp">${FP}</span></span><span class="sub">the Mac shows the same — compare before you trust it</span>`}</dd>
          <dt>Status</dt><dd><span class="p77-wait" role="status"><span class="p77-spin" aria-hidden="true"></span>Waiting for the Mac…</span></dd>
        </dl>
      </div></div>`;
  }

  function keysCard() { return $("#api-keys"); }

  function pairA() {
    const c = keysCard();
    const end = $(".ch .end", c);
    end.insertAdjacentHTML("afterbegin", `<button type="button" class="btn sm" id="p77-pairbtn" aria-expanded="true">${mac(13)} Pair a Mac</button>`);
    end.style.display = "flex"; end.style.gap = "8px";
    $(".ak-lead", c).insertAdjacentHTML("afterend", panel(S.state));
  }

  function pairB() {
    const c = keysCard();
    const b = $(".ch .end button", c);
    b.disabled = true; b.setAttribute("aria-expanded", "true");
    $(".ak-lead", c).insertAdjacentHTML("afterend", `<div class="ak-form" role="group" aria-labelledby="p77-nk"><div class="ak-formh"><b id="p77-nk">New key</b><span class="end"><button type="button" class="btn sm">Cancel</button></span></div>
      <div class="p77-seg" role="tablist"><span role="tab">Key for an app</span><span role="tab" class="on" aria-selected="true">${mac(12)} For Whisper Dictate on another Mac</span></div>
      <span class="sub">Name and scope are set for you: “Whisper Dictate — &lt;the Mac's name&gt;”, Transcription API only.</span>
      ${panel(S.state).replace('class="p77-pair"', 'class="p77-pair" style="margin:6px 0 0"')}</div>`);
  }

  function pairC() {
    const kv = $("#dict-card dl.kv");
    const dts = $$(":scope > dt", kv);
    const before = dts.find((d) => d.textContent.trim() === "Uninstall") || dts[dts.length - 1];
    before.insertAdjacentHTML("beforebegin", `<dt>Other Macs</dt><dd><span class="sub">Dictate to this machine from another Mac with its own key.</span><button type="button" class="btn sm">${mac(13)} Pair a Mac</button></dd>`);
    const dd = before.previousElementSibling;
    dd.insertAdjacentHTML("afterend", `<dt aria-hidden="true"></dt><dd>${panel(S.state).replace('class="p77-pair"', 'class="p77-pair" style="margin:0;flex:1"')}</dd>`);
  }

  // ---------------------------------------------------------------- 77-2 key rows made by pairing
  function keyrow() {
    for (const li of $$("#api-keys .ak-row")) {
      const name = $(".ak-name", li).textContent;
      if (!/^Whisper Dictate — /.test(name)) continue;
      const revoked = li.classList.contains("revoked");
      $(".ak-name", li).insertAdjacentHTML("beforebegin", `<span style="color:var(--text-2);display:inline-flex">${mac(15)}</span>`);
      $(".ak-l2", li).insertAdjacentHTML("beforeend", `<span class="p77-chip" title="Made by pairing: the Mac received the key, nobody saw it">Paired Mac</span>`);
      const l3 = $(".ak-l3", li);
      if (!revoked) l3.textContent = `${l3.textContent} · Whisper Dictate 0.2.0`;
      const rot = $$(".ak-acts button", li).find((x) => x.textContent.trim() === "Rotate");
      if (rot) rot.remove();
    }
  }

  // ---------------------------------------------------------------- 77-3 Dictation card when this Mac's app sends elsewhere
  function tileValue(text) {
    for (const el of $$("body *")) if (!el.children.length && /^Dictate /.test(el.textContent.trim()) && el.closest("[class*=tile], li, button")) { el.textContent = text; break; }
  }
  function remoteA() {
    const card = $("#dict-card");
    $(".ch", card).insertAdjacentHTML("afterend", `<p class="p77-note" role="note">${mac(14)}<span><b>This Mac's Whisper Dictate sends to ${HOST}.</b> <span class="sub">Its takes, history and clean-up are on that machine; the rows marked dim below don't apply to it.</span></span><a class="link" href="#">Open ${HOST} ${ext}</a></p>`);
    const kv = $("dl.kv", card);
    for (const dt of $$(":scope > dt", kv)) {
      const t = dt.textContent.trim();
      if (["Clean up", "Dictation history", "Live preview", "Assistant"].includes(t)) { dt.classList.add("p77-dim"); dt.nextElementSibling.classList.add("p77-dim"); }
    }
    tileValue(`Sends to ${HOST}`);
  }
  function remoteB() {
    const card = $("#dict-card");
    const off = S.state === "unreachable";
    // collapse: every row goes except Uninstall; one row says where it sends and where to manage it
    const kv = $("dl.kv", card);
    kv.style.display = "none";
    kv.insertAdjacentHTML("beforebegin", `<div class="drow p77-remote">
      <span class="dico" style="display:inline-flex;align-items:center;justify-content:center;color:var(--text-2)">${mac(18)}</span>
      <div class="dtext"><div class="dt1">Sends to ${HOST} ${off ? `<span class="schip warn" style="margin-left:8px">Can't reach it</span>` : `<span class="schip ok" style="margin-left:8px">Connected · paired</span>`}</div>
      <div class="sub">This Mac's Whisper Dictate uses <b>${URL_}</b>. Its shortcuts are in the app's own Settings; its clean-up, history and preview are on ${HOST}.${off ? " Takes made while it is away are kept on this Mac for Retry." : ""}</div></div>
      <span style="margin-left:auto;display:flex;gap:8px;align-items:center;flex-wrap:wrap"><a class="btn sm" href="#">Open ${HOST} ${ext}</a></span></div>`);
    tileValue(`Sends to ${HOST}`);
    const chip = $(".ch .schip", card);
    if (chip && off) { chip.className = chip.className.replace(/\b(ok|off|busy|bad)\b/, "warn"); chip.lastChild && (chip.textContent = "Can't reach server"); }
  }

  // ---------------------------------------------------------------- 77-4 the device on Dictation entries
  // [sample] the first, second and fifth takes came from the paired Studio Mac; the rest from this machine's own app.
  function device(opt) {
    const items = $$("#p-dictation li.dk-it");
    [0, 1, 4, 6].forEach((i) => {
      const li = items[i];
      if (!li) return;
      const span = $$(".dk-meta > span", li).find((s) => s.textContent.trim() === "Mac");
      if (!span) return;
      if (opt === "A") {
        span.classList.add("p77-dev");
        span.title = "Sent by Whisper Dictate — Studio Mac (paired key)";
        span.innerHTML = `${mac(12)}Studio Mac`;
      } else {
        $(".dk-meta", li).insertAdjacentHTML("beforeend", `<span class="p77-devchip" title="Sent by Whisper Dictate — Studio Mac (paired key)">${mac(11)}Studio Mac</span>`);
      }
    });
  }

  // ---------------------------------------------------------------- 77-5 HTTPS row with the fingerprint
  function https() {
    const card = $("section.sysaccess");
    const kv = $("dl.kv", card);
    const on = S.state !== "off";
    kv.insertAdjacentHTML("beforeend", `<dt class="p77-https-t">HTTPS</dt><dd class="p77-https" style="display:flex;gap:8px 10px;align-items:center;flex-wrap:wrap">${
      on
        ? `<span class="schip ok">On</span><code style="font:12px var(--mono)">${URL_}</code><span class="sub">·</span><span class="p77-fpw">${lock}<span class="p77-fp" aria-label="Certificate fingerprint ${FP}">${FP}</span></span>${copyBtn("Copy fingerprint")}<span class="sub" style="flex-basis:100%">Paired Macs check this fingerprint. <code>make tls FORCE=1</code> keeps it; <code>ROTATE_KEY=1</code> changes it and every Mac must approve it again.</span>`
        : `<span class="schip off">Off</span><span class="sub">plain http on the network — run <code>make tls</code> on this machine to add HTTPS for paired Macs and phones.</span>`
    }</dd>`);
  }

  try {
    const c = S.chg;
    if (c === "pairA") pairA();
    else if (c === "pairB") pairB();
    else if (c === "pairC") pairC();
    else if (c === "keyrow") keyrow();
    else if (c === "remoteA") remoteA();
    else if (c === "remoteB") remoteB();
    else if (c === "deviceA") device("A");
    else if (c === "deviceB") device("B");
    else if (c === "https") https();
  } catch (e) {
    console.log("p77 inject error", e && e.message);
  }
  window.__S77_APPLIED = true;
})();
